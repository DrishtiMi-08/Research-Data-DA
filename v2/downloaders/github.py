"""GitHub repositories. A repo is often code, not data, so the preview is
deliberately detailed (file types, data-file count) and warns when it looks like
code only. Downloads the default branch as a zip and extracts it safely."""

import os
import re
import time
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import requests

from http_utils import get_with_retry

from .base import DownloadError, Downloader, FileInfo, Preview, ProgressCallback
from .safety import safe_join
from .summary import clean_text

URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")
API = "https://api.github.com/repos/{ref}"
CHUNK = 1024 * 1024
MAX_ARCHIVE_FILES = 100_000
ALLOWED_ARCHIVE_HOSTS = {"codeload.github.com"}


def _headers() -> dict:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _api_get(url: str, params: dict | None = None) -> dict:
    try:
        resp = get_with_retry(url, params=params, headers=_headers(), timeout=20)
    except requests.RequestException as e:
        raise DownloadError(f"GitHub request failed: {e}") from e
    if resp.status_code == 404:
        raise DownloadError("GitHub repository not found (deleted, renamed or private)")
    if resp.status_code in (403, 429) and resp.headers.get("X-RateLimit-Remaining") == "0":
        reset = resp.headers.get("X-RateLimit-Reset", "")
        wait = f" It resets in about {max(int(reset) - int(time.time()), 0) // 60 + 1} min." if reset.isdigit() else ""
        raise DownloadError(
            "GitHub API rate limit reached (60 calls/hour without a token)." + wait
            + " Set GITHUB_TOKEN in v2/.env for 5,000 calls/hour."
        )
    if resp.status_code >= 400:
        raise DownloadError(f"GitHub returned HTTP {resp.status_code}")
    return resp.json()


class GitHubDownloader(Downloader):
    source = "github"

    def parse_ref(self, url: str) -> str:
        m = URL_RE.match(url)
        if not m:
            raise DownloadError(f"not a GitHub repository URL: {url!r}")
        return f"{m.group(1)}/{m.group(2)}"

    def preview(self, ref: str) -> Preview:
        repo = _api_get(API.format(ref=ref))
        if repo.get("private"):
            raise DownloadError("repository is private")
        tree = _api_get(f"{API.format(ref=ref)}/git/trees/{repo['default_branch']}", {"recursive": "1"})
        files = [FileInfo(e["path"], e.get("size")) for e in tree.get("tree", []) if e.get("type") == "blob"]

        license_ = (repo.get("license") or {}).get("spdx_id") or (repo.get("license") or {}).get("name")
        notes = [
            "This is a code repository, not a curated dataset: check the file types below to see whether it "
            "actually contains data."
        ]
        if not license_:
            notes.append("No license is declared: by default all rights are reserved, so ask the authors before reusing it.")
        if repo.get("archived"):
            notes.append("Archived by its owner: read-only and probably no longer maintained.")
        if repo.get("fork"):
            notes.append("This repository is a fork of another repository.")
        if any(f.name.endswith(".gitattributes") for f in files):
            notes.append("May use Git LFS: large files can be tiny pointer files in the download, not the real data.")
        truncated = bool(tree.get("truncated"))
        if truncated:
            notes.append("GitHub truncated the file listing (very large repository): counts and size are lower bounds.")

        return Preview(
            source=self.source,
            ref=ref,
            files=files,
            total_bytes=sum(f.size or 0 for f in files),
            license=license_,
            size_is_lower_bound=truncated,
            notes=notes,
            title=repo.get("full_name"),
            description=clean_text(repo.get("description")),
            owner=(repo.get("owner") or {}).get("login"),
            updated=(repo.get("pushed_at") or "")[:10] or None,
            stats={"stars": repo.get("stargazers_count"), "forks": repo.get("forks_count")},
            tags=list(repo.get("topics") or [])[:12],
        )

    def download(self, ref: str, dest: Path, on_progress: ProgressCallback, max_bytes: int) -> None:
        zip_path = dest / ".repo.zip"
        done = 0
        try:
            # codeload serves the default branch as a zip WITHOUT counting against the
            # API rate limit (the api.github.com/.../zipball route does).
            archive_url = f"https://codeload.github.com/{ref}/zip/HEAD"
            with requests.get(archive_url, stream=True, timeout=60) as resp:
                if resp.status_code >= 400:
                    raise DownloadError(f"GitHub returned HTTP {resp.status_code} for the archive")
                if urlparse(resp.url).hostname not in ALLOWED_ARCHIVE_HOSTS:
                    raise DownloadError(f"unexpected archive host: {resp.url!r}")
                with open(zip_path, "wb") as out:
                    for chunk in resp.iter_content(CHUNK):
                        done += len(chunk)
                        if done > max_bytes:
                            raise DownloadError(f"exceeded the {max_bytes // 2**20} MB download limit")
                        out.write(chunk)
                        on_progress(done)
        except requests.RequestException as e:
            raise DownloadError(f"download failed: {e}") from e

        try:
            extracted = _safe_extract(zip_path, dest, max_bytes)
        finally:
            zip_path.unlink(missing_ok=True)
        on_progress(extracted)


def _safe_extract(zip_path: Path, dest: Path, max_bytes: int) -> int:
    """Extract without trusting the archive: no path escapes, no symlinks, and
    both the declared and the actual uncompressed sizes are capped (zip bombs)."""
    written = 0
    try:
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ARCHIVE_FILES:
                raise DownloadError(f"archive has {len(infos)} entries, over the {MAX_ARCHIVE_FILES} limit")
            if sum(i.file_size for i in infos) > max_bytes:
                raise DownloadError(f"archive would expand beyond the {max_bytes // 2**20} MB limit")
            for info in infos:
                if info.is_dir():
                    continue
                if (info.external_attr >> 16) & 0o170000 == 0o120000:  # symlink
                    continue
                _, _, rel = info.filename.partition("/")  # GitHub wraps everything in one top folder
                if not rel:
                    continue
                target = safe_join(dest, rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    while chunk := src.read(CHUNK):
                        written += len(chunk)
                        if written > max_bytes:
                            raise DownloadError(f"archive expanded beyond the {max_bytes // 2**20} MB limit")
                        out.write(chunk)
    except zipfile.BadZipFile as e:
        raise DownloadError(f"archive is not a valid zip: {e}") from e
    return written
