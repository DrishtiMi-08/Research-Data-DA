import re
import shutil
from pathlib import Path

from .base import DownloadError

DISK_HEADROOM = 1.2  # need 20% more free space than the payload


def safe_join(dest: Path, name: str) -> Path:
    """Resolve `name` inside `dest`, refusing anything that would escape it
    (remote file names are untrusted: '../../etc/x', absolute paths, drive letters)."""
    target = (dest / name).resolve()
    root = dest.resolve()
    if root != target and root not in target.parents:
        raise DownloadError(f"refusing file name that escapes the download folder: {name!r}")
    return target


def slug(ref: str) -> str:
    """Filesystem-safe folder name for a dataset identifier."""
    return re.sub(r"[^A-Za-z0-9._-]+", "__", ref).strip("_.") or "dataset"


def dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def ensure_disk_space(path: Path, needed_bytes: int | None) -> None:
    if not needed_bytes:
        return
    free = shutil.disk_usage(path).free
    if free < needed_bytes * DISK_HEADROOM:
        raise DownloadError(
            f"not enough disk space: need ~{int(needed_bytes * DISK_HEADROOM) // 2**20} MB, "
            f"{free // 2**20} MB free"
        )
