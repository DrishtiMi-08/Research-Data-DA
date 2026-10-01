import hashlib
import re
from pathlib import Path
from urllib.parse import urlparse

import requests

from http_utils import get_with_retry

from .base import DownloadError, Downloader, FileInfo, Preview, ProgressCallback
from .safety import safe_join
from .summary import clean_text

URL_RE = re.compile(r"^https://zenodo\.org/(?:records?|deposit)/(\d+)/?$")
API = "https://zenodo.org/api/records/{ref}"
CHUNK = 1024 * 1024


class ZenodoDownloader(Downloader):
    source = "zenodo"

    def parse_ref(self, url: str) -> str:
        m = URL_RE.match(url)
        if not m:
            raise DownloadError(f"not a Zenodo record URL: {url!r}")
        return m.group(1)

    def _record(self, ref: str) -> dict:
        try:
            resp = get_with_retry(API.format(ref=ref), timeout=20)
            resp.raise_for_status()
        except requests.RequestException as e:
            raise DownloadError(f"Zenodo metadata lookup failed: {e}") from e
        record = resp.json()
        access = record.get("metadata", {}).get("access_right", "open")
        if access != "open":
            raise DownloadError(f"Zenodo record is {access!r}, not open access")
        return record

    def preview(self, ref: str) -> Preview:
        record = self._record(ref)
        files = [FileInfo(f["key"], f.get("size")) for f in record.get("files", [])]
        meta = record.get("metadata", {})
        license_ = (meta.get("license") or {}).get("id")
        stats = {k: (record.get("stats") or {}).get(k) for k in ("downloads", "views")}
        if meta.get("doi"):
            stats["doi"] = meta["doi"]
        creators = [c.get("name") for c in meta.get("creators", []) if c.get("name")]
        kind = (meta.get("resource_type") or {}).get("title")
        return Preview(
            source=self.source,
            ref=ref,
            files=files,
            total_bytes=sum(f.size or 0 for f in files),
            license=license_,
            title=meta.get("title"),
            description=clean_text(meta.get("description")),
            owner="; ".join(creators[:5]) + (f" (+{len(creators) - 5} more)" if len(creators) > 5 else "") or None,
            updated=meta.get("publication_date"),
            stats={k: v for k, v in stats.items() if v is not None},
            tags=[t for t in [kind, *meta.get("keywords", [])] if t][:12],
        )

    def download(self, ref: str, dest: Path, on_progress: ProgressCallback, max_bytes: int) -> None:
        record = self._record(ref)
        done = 0
        for f in record.get("files", []):
            url = f.get("links", {}).get("self", "")
            if urlparse(url).hostname != "zenodo.org":  # never follow a link off-platform
                raise DownloadError(f"unexpected download host for {f.get('key')!r}: {url!r}")
            target = safe_join(dest, f["key"])
            target.parent.mkdir(parents=True, exist_ok=True)

            md5 = hashlib.md5()
            try:
                with requests.get(url, stream=True, timeout=60) as resp:
                    resp.raise_for_status()
                    with open(target, "wb") as out:
                        for chunk in resp.iter_content(CHUNK):
                            done += len(chunk)
                            if done > max_bytes:
                                raise DownloadError(f"exceeded the {max_bytes // 2**20} MB download limit")
                            out.write(chunk)
                            md5.update(chunk)
                            on_progress(done)
            except requests.RequestException as e:
                raise DownloadError(f"download of {f['key']!r} failed: {e}") from e

            expected = (f.get("checksum") or "").removeprefix("md5:")
            if expected and md5.hexdigest() != expected:
                target.unlink(missing_ok=True)
                raise DownloadError(f"checksum mismatch for {f['key']!r}; file removed")
