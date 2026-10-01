import re
import shutil
from pathlib import Path

from .base import DownloadError, Downloader, FileInfo, Preview, ProgressCallback
from .safety import dir_size
from .summary import clean_text

URL_RE = re.compile(r"^https://www\.kaggle\.com/datasets/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)/?$")
PAGE_SIZE = 200      # the API's maximum
MAX_LIST_PAGES = 100  # up to 20,000 files; bounds the metadata calls for huge datasets


class KaggleDownloader(Downloader):
    source = "kaggle"

    def parse_ref(self, url: str) -> str:
        m = URL_RE.match(url)
        if not m:
            raise DownloadError(f"not a Kaggle dataset URL: {url!r}")
        return m.group(1)

    @staticmethod
    def _api():
        import kaggle  # lazy: authenticates from env vars on import

        return kaggle.api

    def preview(self, ref: str) -> Preview:
        api = self._api()
        files: list[FileInfo] = []
        token, truncated = None, False
        try:
            for _ in range(MAX_LIST_PAGES):
                resp = api.dataset_list_files(ref, page_token=token, page_size=PAGE_SIZE)
                files += [FileInfo(f.name, f.total_bytes) for f in resp.files]
                token = resp.next_page_token
                if not token:
                    break
            else:
                truncated = True
        except Exception as e:
            raise DownloadError(f"Kaggle metadata lookup failed: {e}") from e

        listed = sum(f.size or 0 for f in files)
        meta = self._meta(api, ref)
        archive_bytes = meta.get("total_bytes")
        notes = []
        total = listed if files else None
        if truncated:
            # The file list is only partial, so the true total is unknown. The
            # compressed archive size is a floor for what will be transferred.
            total = max(listed, archive_bytes or 0)
            notes.append(
                f"The file list is incomplete (only the first {len(files)} files were listed); the download is "
                f"~{(archive_bytes or 0) // 2**20} MB compressed and will be larger once unzipped."
            )
        elif archive_bytes:
            notes.append(f"Kaggle sends this as one ~{archive_bytes // 2**20} MB compressed archive, which is then unzipped.")
        if not meta.get("license"):
            notes.append("Kaggle license terms are on the dataset page; check them before use.")

        stats = {
            "downloads": meta.get("downloads"),
            "votes": meta.get("votes"),
            "usability (0-1)": meta.get("usability"),
        }
        return Preview(
            source=self.source,
            ref=ref,
            files=files,
            total_bytes=total,
            license=meta.get("license"),
            size_is_lower_bound=truncated,
            notes=notes,
            title=meta.get("title"),
            description=clean_text(meta.get("subtitle")),
            owner=meta.get("owner"),
            updated=meta.get("updated"),
            stats={k: v for k, v in stats.items() if v is not None},
            tags=meta.get("tags", []),
        )

    @staticmethod
    def _meta(api, ref: str) -> dict:
        """Title, license, size, popularity from Kaggle's dataset listing (best effort)."""
        owner, slug_ = ref.split("/", 1)
        try:
            for d in api.dataset_list(search=slug_, user=owner):
                if d.ref == ref:
                    usability = getattr(d, "usability_rating", None)
                    return {
                        "title": (d.title or "").strip() or None,
                        "subtitle": getattr(d, "subtitle", None),
                        "owner": getattr(d, "owner_name", None) or owner,
                        "updated": d.last_updated.date().isoformat() if getattr(d, "last_updated", None) else None,
                        "downloads": getattr(d, "download_count", None),
                        "votes": getattr(d, "vote_count", None),
                        "usability": round(usability, 2) if usability is not None else None,
                        "license": d.license_name,
                        "total_bytes": d.total_bytes,
                        "tags": [t.name for t in (getattr(d, "tags", None) or []) if getattr(t, "name", None)][:12],
                    }
        except Exception:
            pass
        return {}

    def download(self, ref: str, dest: Path, on_progress: ProgressCallback, max_bytes: int) -> None:
        try:
            self._api().dataset_download_files(ref, path=str(dest), unzip=True, quiet=True)
        except Exception as e:
            raise DownloadError(f"Kaggle download failed: {e}") from e
        # Kaggle downloads one archive, so the cap can only be checked afterwards.
        size = dir_size(dest)
        if size > max_bytes:
            shutil.rmtree(dest, ignore_errors=True)
            raise DownloadError(f"downloaded {size // 2**20} MB, over the {max_bytes // 2**20} MB limit; removed")
        on_progress(size)
