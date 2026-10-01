"""v1: open-access full-text acquisition. Returns "" when no OA PDF is reachable
(closed papers fall back to the abstract upstream)."""

import io
import logging
import re

import requests
from pypdf import PdfReader

from http_utils import get_with_retry

logging.getLogger("pypdf").setLevel(logging.ERROR)  # font-encoding warnings are noise

OPENALEX_WORK_URL = "https://api.openalex.org/works/doi:{doi}"
ARXIV_DOI_RE = re.compile(r"10\.48550/arxiv\.(.+)", re.IGNORECASE)
MAX_PDF_BYTES = 15 * 1024 * 1024
BROWSER_HEADERS = {
    # Many publishers 403 obvious bots; repositories don't care. Identify as a browser.
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/pdf,*/*",
}


def find_pdf_urls(doi: str | None) -> list[str]:
    """Candidate PDF URLs, best first: arXiv, then every OpenAlex OA location.
    Repository copies (institutional, PMC, arXiv) often work when the publisher
    copy is blocked, so all locations are tried, not just the 'best' one."""
    if not doi:
        return []
    urls: list[str] = []
    m = ARXIV_DOI_RE.match(doi)
    if m:
        urls.append(f"https://arxiv.org/pdf/{m.group(1)}")
    try:
        resp = get_with_retry(OPENALEX_WORK_URL.format(doi=doi), timeout=15)
        resp.raise_for_status()
    except requests.RequestException:
        return urls
    work = resp.json()
    locations = [work.get("best_oa_location") or {}, *(work.get("locations") or [])]
    for loc in locations:
        if loc.get("is_oa") and loc.get("pdf_url"):
            urls.append(loc["pdf_url"])
    oa_url = (work.get("open_access") or {}).get("oa_url")
    if oa_url:
        urls.append(oa_url)
    return list(dict.fromkeys(urls))  # de-duplicate, keep order


def _download_pdf_text(url: str) -> str:
    resp = requests.get(url, timeout=30, headers=BROWSER_HEADERS)
    resp.raise_for_status()
    content = resp.content
    if len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF"):
        return ""  # oa_url may be an HTML landing page, not a PDF
    reader = PdfReader(io.BytesIO(content))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def fetch_fulltext(doi: str | None) -> tuple[str, str | None]:
    """Return (text, pdf_url_used). text is "" if no candidate could be read."""
    for url in find_pdf_urls(doi):
        try:
            text = _download_pdf_text(url)
        except Exception as e:
            print(f"[fulltext] could not read {url}: {e}")
            continue
        if text.strip():
            return text, url
    return "", None
