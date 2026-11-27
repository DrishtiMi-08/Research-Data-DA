import io
import zipfile

import pytest

from downloaders import DownloadError, get_downloader
from downloaders import github as gh
from downloaders.base import FileInfo
from downloaders.summary import clean_text, summarize_files

# ---------- summary ----------

def test_summary_counts_types_sizes_and_data_files():
    files = [FileInfo("data/a.csv", 100), FileInfo("data/b.csv", 300), FileInfo("README.md", 10), FileInfo("run.py", 5), FileInfo("data/x.mat", 1000)]
    s = summarize_files(files)
    assert s["by_type"][0] == {"ext": ".mat", "files": 1, "bytes": 1000}  # sorted by size
    assert {"ext": ".csv", "files": 2, "bytes": 400} in s["by_type"]
    assert s["data_file_count"] == 3
    assert s["largest"][0] == {"name": "data/x.mat", "size": 1000}
    assert s["top_level"][0] == {"name": "data/", "files": 3}


def test_summary_flags_code_only_repositories():
    files = [FileInfo("Data Description.txt", 2834), FileInfo("Extract.ipynb", 60020), FileInfo("README.md", 473)]
    assert summarize_files(files)["data_file_count"] == 0  # the real bnarms/NASA-Battery-Dataset case


def test_summary_handles_unknown_sizes_and_many_types():
    files = [FileInfo(f"f{i}.ext{i}", None) for i in range(20)]
    s = summarize_files(files)
    assert len(s["by_type"]) == 8 and s["other_types"] == 12 and s["largest"] == []


def test_clean_text_strips_html_and_truncates():
    assert clean_text("<p>Hello &amp; <b>world</b></p>") == "Hello & world"
    assert clean_text("x" * 600).endswith("...") and len(clean_text("x" * 600)) == 503
    assert clean_text(None) is None and clean_text("<br>") is None


# ---------- GitHub ----------

def test_github_parse_ref():
    d = get_downloader("github")
    assert d.parse_ref("https://github.com/bnarms/NASA-Battery-Dataset") == "bnarms/NASA-Battery-Dataset"
    assert d.parse_ref("https://github.com/o/r.git") == "o/r"
    for bad in ("https://github.com/o", "https://github.com/o/r/issues", "https://gist.github.com/o/r", "https://github.com.evil.io/o/r"):
        with pytest.raises(DownloadError):
            d.parse_ref(bad)


class R:
    def __init__(self, payload=None, status=200, headers=None):
        self._p, self.status_code, self.headers = payload, status, headers or {}

    def json(self):
        return self._p


def fake_api(monkeypatch, repo, tree):
    def get(url, **kw):
        return R(tree if "/git/trees/" in url else repo)

    monkeypatch.setattr(gh, "get_with_retry", get)


REPO = {"full_name": "o/r", "default_branch": "main", "private": False, "description": "<b>Cells</b> data", "license": None,
        "owner": {"login": "o"}, "pushed_at": "2021-09-18T19:24:29Z", "stargazers_count": 31, "forks_count": 2, "topics": ["battery"],
        "archived": False, "fork": False}


def test_github_preview_warns_about_code_only_and_missing_license(monkeypatch):
    tree = {"tree": [{"type": "blob", "path": "a.ipynb", "size": 10}, {"type": "tree", "path": "d"}, {"type": "blob", "path": "README.md", "size": 5}]}
    fake_api(monkeypatch, REPO, tree)
    p = get_downloader("github").preview("o/r")
    assert (p.total_bytes, len(p.files), p.license) == (15, 2, None)
    assert p.description == "Cells data" and p.stats["stars"] == 31 and p.tags == ["battery"]
    text = " ".join(p.notes)
    assert "not a curated dataset" in text and "No license" in text


def test_github_preview_flags_truncated_trees_and_lfs(monkeypatch):
    tree = {"truncated": True, "tree": [{"type": "blob", "path": ".gitattributes", "size": 1}]}
    fake_api(monkeypatch, {**REPO, "license": {"spdx_id": "MIT"}}, tree)
    p = get_downloader("github").preview("o/r")
    assert p.size_is_lower_bound and p.license == "MIT" and any("LFS" in n for n in p.notes)


def test_github_private_and_rate_limit_and_missing(monkeypatch):
    fake_api(monkeypatch, {**REPO, "private": True}, {})
    with pytest.raises(DownloadError, match="private"):
        get_downloader("github").preview("o/r")

    monkeypatch.setattr(gh, "get_with_retry", lambda *a, **k: R(status=403, headers={"X-RateLimit-Remaining": "0"}))
    with pytest.raises(DownloadError, match="rate limit"):
        get_downloader("github").preview("o/r")

    monkeypatch.setattr(gh, "get_with_retry", lambda *a, **k: R(status=404))
    with pytest.raises(DownloadError, match="not found"):
        get_downloader("github").preview("o/r")


# ---------- safe extraction ----------

def make_zip(path, entries, symlink=None):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink[0])
            info.external_attr = (0o120777 << 16)
            zf.writestr(info, symlink[1])


def test_extract_strips_top_folder_and_writes_files(tmp_path):
    z = tmp_path / "r.zip"
    make_zip(z, {"o-r-abc/data/a.csv": b"1,2\n", "o-r-abc/README.md": b"hi"})
    out = tmp_path / "out"
    out.mkdir()
    assert gh._safe_extract(z, out, 10**6) == 6
    assert (out / "data" / "a.csv").read_bytes() == b"1,2\n" and (out / "README.md").exists()


def test_extract_refuses_path_traversal(tmp_path):
    z = tmp_path / "r.zip"
    make_zip(z, {"o-r-abc/../../evil.txt": b"x"})
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(DownloadError, match="escapes"):
        gh._safe_extract(z, out, 10**6)
    assert not (tmp_path / "evil.txt").exists()


def test_extract_skips_symlinks(tmp_path):
    z = tmp_path / "r.zip"
    make_zip(z, {"o-r-abc/ok.txt": b"ok"}, symlink=("o-r-abc/link", "/etc/passwd"))
    out = tmp_path / "out"
    out.mkdir()
    gh._safe_extract(z, out, 10**6)
    assert (out / "ok.txt").exists() and not (out / "link").exists()


def test_extract_refuses_zip_bombs(tmp_path):
    z = tmp_path / "r.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("o-r-abc/big.bin", b"\0" * 5_000_000)  # tiny on disk, big when expanded
    out = tmp_path / "out"
    out.mkdir()
    assert z.stat().st_size < 50_000
    with pytest.raises(DownloadError, match="limit"):
        gh._safe_extract(z, out, 1_000_000)


def test_extract_rejects_non_zip(tmp_path):
    z = tmp_path / "r.zip"
    z.write_bytes(b"<html>not a zip</html>")
    with pytest.raises(DownloadError, match="not a valid zip"):
        gh._safe_extract(z, tmp_path, 10**6)


class Stream:
    def __init__(self, data, url):
        self._data, self.url, self.status_code = data, url, 200

    def iter_content(self, n):
        yield self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_github_download_end_to_end_and_host_check(monkeypatch, tmp_path):
    buf = io.BytesIO()
    make_zip(buf, {"o-r-abc/d.csv": b"a,b\n"})
    monkeypatch.setattr(gh.requests, "get", lambda *a, **k: Stream(buf.getvalue(), "https://codeload.github.com/o/r/zip/main"))
    progress = []
    get_downloader("github").download("o/r", tmp_path, progress.append, 10**6)
    assert (tmp_path / "d.csv").read_bytes() == b"a,b\n" and not (tmp_path / ".repo.zip").exists() and progress[-1] == 4

    monkeypatch.setattr(gh.requests, "get", lambda *a, **k: Stream(b"x", "https://evil.example/o/r.zip"))
    with pytest.raises(DownloadError, match="unexpected archive host"):
        get_downloader("github").download("o/r", tmp_path, lambda n: None, 10**6)


def test_github_download_uses_codeload_not_the_rate_limited_api(monkeypatch, tmp_path):
    seen = []
    buf = io.BytesIO()
    make_zip(buf, {"o-r-abc/d.csv": b"x"})

    def get(url, **kw):
        seen.append(url)
        return Stream(buf.getvalue(), url)

    monkeypatch.setattr(gh.requests, "get", get)
    get_downloader("github").download("o/r", tmp_path, lambda n: None, 10**6)
    assert seen == ["https://codeload.github.com/o/r/zip/HEAD"]


def test_github_rate_limit_message_says_when_it_resets(monkeypatch):
    now = 1_000_000
    monkeypatch.setattr(gh.time, "time", lambda: now)
    monkeypatch.setattr(
        gh, "get_with_retry",
        lambda *a, **k: R(status=403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(now + 600)}),
    )
    with pytest.raises(DownloadError, match=r"resets in about 11 min.*GITHUB_TOKEN"):
        get_downloader("github").preview("o/r")


def test_github_download_stops_at_the_size_limit(monkeypatch, tmp_path):
    monkeypatch.setattr(gh.requests, "get", lambda *a, **k: Stream(b"x" * 100, "https://codeload.github.com/o/r/zip/main"))
    with pytest.raises(DownloadError, match="limit"):
        get_downloader("github").download("o/r", tmp_path, lambda n: None, 10)
