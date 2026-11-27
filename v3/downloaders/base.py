from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


class DownloadError(Exception):
    """A download can't proceed (gated, too big, unsupported, integrity failure...)."""


@dataclass
class FileInfo:
    name: str
    size: int | None = None


@dataclass
class Preview:
    """What a download WOULD fetch. Built from metadata calls only -- no data is transferred."""

    source: str
    ref: str
    files: list[FileInfo]
    total_bytes: int | None
    license: str | None = None
    size_is_lower_bound: bool = False
    notes: list[str] = field(default_factory=list)
    # Context for the human reviewing the download (all optional, all untrusted text):
    title: str | None = None
    description: str | None = None
    owner: str | None = None
    updated: str | None = None
    stats: dict = field(default_factory=dict)  # e.g. {"downloads": 123, "stars": 4}
    tags: list[str] = field(default_factory=list)


ProgressCallback = Callable[[int], None]  # called with cumulative bytes downloaded


class Downloader(ABC):
    source: str

    @abstractmethod
    def parse_ref(self, url: str) -> str:
        """Turn a dataset page URL into this source's identifier, or raise DownloadError."""

    @abstractmethod
    def preview(self, ref: str) -> Preview:
        """Metadata only. Must never download dataset contents."""

    @abstractmethod
    def download(self, ref: str, dest: Path, on_progress: ProgressCallback, max_bytes: int) -> None:
        """Download into `dest` (already created). Must stop and raise DownloadError
        rather than exceed `max_bytes`."""
