"""Source-specific downloaders. To add a source: implement `Downloader` and add it below.

Only sources with a real programmatic download are listed. re3data entries and
paper-supplied URLs are landing pages, so they are reported as 'open manually'
rather than downloaded.
"""

from .base import DownloadError, Downloader, FileInfo, Preview
from .github import GitHubDownloader
from .huggingface import HuggingFaceDownloader
from .kaggle import KaggleDownloader
from .zenodo import ZenodoDownloader

DOWNLOADERS: dict[str, Downloader] = {
    d.source: d
    for d in (HuggingFaceDownloader(), KaggleDownloader(), ZenodoDownloader(), GitHubDownloader())
}


def get_downloader(source: str | None) -> Downloader:
    if source not in DOWNLOADERS:
        raise DownloadError(
            f"no automatic download for source {source!r}; open the dataset page manually"
        )
    return DOWNLOADERS[source]


__all__ = ["DOWNLOADERS", "DownloadError", "Downloader", "FileInfo", "Preview", "get_downloader"]
