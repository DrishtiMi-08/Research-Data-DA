"""Turn a file list into the facts a person needs to decide whether to download."""

import html
import re
from collections import defaultdict
from pathlib import PurePosixPath

from .base import FileInfo

# Extensions that usually mean "actual data" (vs code/docs).
DATA_EXTS = {
    ".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".parquet", ".feather", ".arrow", ".xlsx", ".xls",
    ".mat", ".h5", ".hdf5", ".npy", ".npz", ".pkl", ".pickle", ".sqlite", ".db", ".dat",
    ".nc", ".tfrecord", ".zip", ".gz", ".tar", ".bz2", ".xz", ".7z", ".fits", ".las",
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".wav", ".mp3", ".mp4",
}
CODE_DOC_EXTS = {".py", ".ipynb", ".md", ".rst", ".r", ".m", ".js", ".ts", ".java", ".c", ".cpp", ".sh", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".gitignore", ".gitattributes"}
TOP_N = 8


def _ext(name: str) -> str:
    suffix = PurePosixPath(name).suffix.lower()
    return suffix or "(no extension)"


def summarize_files(files: list[FileInfo]) -> dict:
    by_type: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    top_level: dict[str, int] = defaultdict(int)
    data_files = 0
    for f in files:
        ext = _ext(f.name)
        by_type[ext][0] += 1
        by_type[ext][1] += f.size or 0
        parts = PurePosixPath(f.name).parts
        top_level[parts[0] + "/" if len(parts) > 1 else "(top level)"] += 1
        if ext in DATA_EXTS:
            data_files += 1

    types = sorted(by_type.items(), key=lambda kv: (-kv[1][1], -kv[1][0]))
    largest = sorted((f for f in files if f.size is not None), key=lambda f: f.size, reverse=True)[:5]
    return {
        "by_type": [{"ext": ext, "files": n, "bytes": b} for ext, (n, b) in types[:TOP_N]],
        "other_types": max(len(types) - TOP_N, 0),
        "largest": [{"name": f.name, "size": f.size} for f in largest],
        "top_level": [
            {"name": name, "files": n}
            for name, n in sorted(top_level.items(), key=lambda kv: -kv[1])[:TOP_N]
        ],
        "data_file_count": data_files,
    }


def clean_text(text: str | None, limit: int = 500) -> str | None:
    """Plain-text, length-limited version of a remote description (may contain HTML)."""
    if not text:
        return None
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] + ("..." if len(text) > limit else "") or None
