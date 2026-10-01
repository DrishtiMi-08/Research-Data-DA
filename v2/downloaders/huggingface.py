import re
import shutil
from pathlib import Path

import requests

from http_utils import get_with_retry

from .base import DownloadError, Downloader, FileInfo, Preview, ProgressCallback
from .safety import safe_join
from .summary import clean_text

URL_RE = re.compile(r"^https://huggingface\.co/datasets/([A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)?)/?$")
API = "https://huggingface.co/api/datasets/{ref}"


class HuggingFaceDownloader(Downloader):
    source = "huggingface"

    def parse_ref(self, url: str) -> str:
        m = URL_RE.match(url)
        if not m:
            raise DownloadError(f"not a HuggingFace dataset URL: {url!r}")
        return m.group(1)

    def _info(self, ref: str) -> dict:
        try:
            resp = get_with_retry(API.format(ref=ref), params={"blobs": "true"}, timeout=20)
            resp.raise_for_status()
        except requests.RequestException as e:
            raise DownloadError(f"HuggingFace metadata lookup failed: {e}") from e
        info = resp.json()
        if info.get("gated") or info.get("private"):
            raise DownloadError("dataset is gated/private on HuggingFace; access must be requested on its page")
        return info

    def preview(self, ref: str) -> Preview:
        info = self._info(ref)
        files = [FileInfo(s["rfilename"], s.get("size")) for s in info.get("siblings", [])]
        sizes = [f.size for f in files]
        card = info.get("cardData") or {}
        license_ = card.get("license")
        if isinstance(license_, list):
            license_ = ", ".join(license_)
        tags = [*card.get("task_categories", []), *card.get("tags", [])]
        stats = {"downloads": info.get("downloads"), "likes": info.get("likes")}
        if card.get("size_categories"):
            stats["rows (approx.)"] = ", ".join(card["size_categories"])
        return Preview(
            source=self.source,
            ref=ref,
            files=files,
            total_bytes=sum(sizes) if all(s is not None for s in sizes) else None,
            license=license_,
            title=ref,
            description=clean_text(info.get("description")),
            owner=info.get("author"),
            updated=(info.get("lastModified") or "")[:10] or None,
            stats={k: v for k, v in stats.items() if v is not None},
            tags=list(dict.fromkeys(tags))[:12],
        )

    def download(self, ref: str, dest: Path, on_progress: ProgressCallback, max_bytes: int) -> None:
        from huggingface_hub import hf_hub_download

        done = 0
        for f in self.preview(ref).files:  # re-read: the file list may have changed since the preview
            if f.size is not None and done + f.size > max_bytes:
                raise DownloadError(f"would exceed the {max_bytes // 2**20} MB download limit")
            safe_join(dest, f.name)  # validates the name; hf_hub_download writes under local_dir
            hf_hub_download(repo_id=ref, filename=f.name, repo_type="dataset", local_dir=str(dest))
            done += f.size or 0
            on_progress(done)
        shutil.rmtree(dest / ".cache", ignore_errors=True)  # hub bookkeeping, not dataset content
