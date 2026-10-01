import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from downloaders import DownloadError, get_downloader
from downloaders import huggingface as hf_mod
from downloaders import zenodo as zen_mod
from downloaders.safety import ensure_disk_space, safe_join, slug
from gate import CONFIRMATION_TTL, GateError, check_confirmable, check_runnable

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


# ---------- the permission gate ----------

def test_only_a_fresh_preview_can_be_confirmed():
    check_confirmable("previewed", NOW + timedelta(minutes=5), False, NOW)
    for status in ("confirmed", "running", "completed", "failed", "cancelled"):
        with pytest.raises(GateError):
            check_confirmable(status, NOW + timedelta(minutes=5), False, NOW)


def test_expired_or_oversized_preview_cannot_be_confirmed():
    with pytest.raises(GateError, match="expired"):
        check_confirmable("previewed", NOW - timedelta(seconds=1), False, NOW)
    with pytest.raises(GateError, match="limit"):
        check_confirmable("previewed", NOW + timedelta(minutes=5), True, NOW)


def test_worker_refuses_anything_not_confirmed():
    check_runnable("confirmed", NOW, NOW)
    for status in ("previewed", "cancelled", "running", "completed", "failed"):
        with pytest.raises(GateError):
            check_runnable(status, NOW, NOW)
    with pytest.raises(GateError):
        check_runnable("confirmed", None, NOW)


def test_stale_confirmation_is_refused():
    with pytest.raises(GateError, match="too old"):
        check_runnable("confirmed", NOW - CONFIRMATION_TTL - timedelta(seconds=1), NOW)


# ---------- path safety ----------

def test_safe_join_allows_nested_and_blocks_escape(tmp_path):
    assert safe_join(tmp_path, "a/b/c.csv").is_relative_to(tmp_path.resolve())
    for bad in ("../evil", "a/../../evil", "/etc/passwd", "..\\evil"):
        try:
            result = safe_join(tmp_path, bad)
        except DownloadError:
            continue
        assert result.is_relative_to(tmp_path.resolve()), bad  # backslash names stay inside on POSIX


def test_slug_is_filesystem_safe():
    assert slug("owner/name") == "owner__name"
    assert "/" not in slug("../../x") and ".." not in slug("../../x").split("__")[0:1]


def test_disk_space_check_refuses_impossible_sizes(tmp_path):
    with pytest.raises(DownloadError, match="disk space"):
        ensure_disk_space(tmp_path, 10**18)
    ensure_disk_space(tmp_path, None)


# ---------- source URL parsing ----------

@pytest.mark.parametrize(
    "source,url,ref",
    [
        ("huggingface", "https://huggingface.co/datasets/nyu-mll/glue", "nyu-mll/glue"),
        ("huggingface", "https://huggingface.co/datasets/squad", "squad"),
        ("kaggle", "https://www.kaggle.com/datasets/patrickfleith/nasa-battery-dataset", "patrickfleith/nasa-battery-dataset"),
        ("zenodo", "https://zenodo.org/records/1766868", "1766868"),
    ],
)
def test_parse_ref(source, url, ref):
    assert get_downloader(source).parse_ref(url) == ref


@pytest.mark.parametrize(
    "source,url",
    [
        ("huggingface", "https://evil.example/datasets/a/b"),
        ("kaggle", "https://www.kaggle.com/code/a/b"),
        ("zenodo", "https://zenodo.org.evil.example/records/1"),
    ],
)
def test_parse_ref_rejects_foreign_urls(source, url):
    with pytest.raises(DownloadError):
        get_downloader(source).parse_ref(url)


def test_unsupported_sources_are_not_downloaded():
    for source in ("re3data", "paper_url", None):
        with pytest.raises(DownloadError, match="open the dataset page manually"):
            get_downloader(source)


# ---------- Zenodo ----------

class FakeResp:
    def __init__(self, payload=None, chunks=(), status=200):
        self._payload, self._chunks, self.status_code = payload, chunks, status

    def json(self):
        return self._payload

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield from self._chunks

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def record(files, access="open"):
    return {"metadata": {"access_right": access, "license": {"id": "cc-by-4.0"}}, "files": files}


def zfile(key, data, url="https://zenodo.org/api/records/1/files/x/content", md5=None):
    return {"key": key, "size": len(data), "checksum": "md5:" + (md5 or hashlib.md5(data).hexdigest()), "links": {"self": url}}


def patch_zenodo(monkeypatch, rec, data):
    monkeypatch.setattr(zen_mod, "get_with_retry", lambda *a, **k: FakeResp(rec))
    monkeypatch.setattr(zen_mod.requests, "get", lambda *a, **k: FakeResp(chunks=[data]))


def test_zenodo_preview(monkeypatch):
    patch_zenodo(monkeypatch, record([zfile("a.csv", b"12345")]), b"")
    p = get_downloader("zenodo").preview("1")
    assert (p.total_bytes, p.license, p.files[0].name) == (5, "cc-by-4.0", "a.csv")


def test_zenodo_refuses_non_open_records(monkeypatch):
    patch_zenodo(monkeypatch, record([], access="restricted"), b"")
    with pytest.raises(DownloadError, match="restricted"):
        get_downloader("zenodo").preview("1")


def test_zenodo_download_verifies_checksum(monkeypatch, tmp_path):
    data = b"hello,world\n"
    patch_zenodo(monkeypatch, record([zfile("d/a.csv", data)]), data)
    progress = []
    get_downloader("zenodo").download("1", tmp_path, progress.append, 10**6)
    assert (tmp_path / "d" / "a.csv").read_bytes() == data and progress[-1] == len(data)


def test_zenodo_checksum_mismatch_removes_file(monkeypatch, tmp_path):
    patch_zenodo(monkeypatch, record([zfile("a.csv", b"data", md5="0" * 32)]), b"data")
    with pytest.raises(DownloadError, match="checksum"):
        get_downloader("zenodo").download("1", tmp_path, lambda n: None, 10**6)
    assert not (tmp_path / "a.csv").exists()


def test_zenodo_refuses_off_platform_links(monkeypatch, tmp_path):
    patch_zenodo(monkeypatch, record([zfile("a.csv", b"x", url="https://evil.example/a.csv")]), b"x")
    with pytest.raises(DownloadError, match="unexpected download host"):
        get_downloader("zenodo").download("1", tmp_path, lambda n: None, 10**6)


def test_zenodo_refuses_path_traversal_names(monkeypatch, tmp_path):
    patch_zenodo(monkeypatch, record([zfile("../../evil.txt", b"x")]), b"x")
    with pytest.raises(DownloadError, match="escapes"):
        get_downloader("zenodo").download("1", tmp_path, lambda n: None, 10**6)


def test_zenodo_stops_at_the_size_limit(monkeypatch, tmp_path):
    patch_zenodo(monkeypatch, record([zfile("a.bin", b"x" * 100)]), b"x" * 100)
    with pytest.raises(DownloadError, match="limit"):
        get_downloader("zenodo").download("1", tmp_path, lambda n: None, 10)


# ---------- HuggingFace ----------

def test_hf_preview_sums_sizes_and_reads_license(monkeypatch):
    info = {"siblings": [{"rfilename": "a.parquet", "size": 10}, {"rfilename": "b.parquet", "size": 5}],
            "cardData": {"license": ["mit", "apache-2.0"]}}
    monkeypatch.setattr(hf_mod, "get_with_retry", lambda *a, **k: FakeResp(info))
    p = get_downloader("huggingface").preview("x/y")
    assert (p.total_bytes, p.license) == (15, "mit, apache-2.0")


def test_hf_refuses_gated_datasets(monkeypatch):
    monkeypatch.setattr(hf_mod, "get_with_retry", lambda *a, **k: FakeResp({"gated": "manual", "siblings": []}))
    with pytest.raises(DownloadError, match="gated"):
        get_downloader("huggingface").preview("x/y")
