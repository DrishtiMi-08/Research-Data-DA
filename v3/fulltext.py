"""v1: open-access full-text acquisition. Returns "" when no OA PDF is reachable
(closed papers fall back to the abstract upstream)."""

import io
import logging
import re

import xml.etree.ElementTree as ET

import requests
from pypdf import PdfReader

from http_utils import get_with_retry
from ratelimit import try_acquire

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


ARXIV_API = "http://export.arxiv.org/api/query"
ATOM = "{http://www.w3.org/2005/Atom}"


def _norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())


def find_arxiv_pdf(title: str | None) -> str | None:
    """Many journal/conference papers (IEEE especially) have a free arXiv
    preprint. Match on the exact normalised title only: a similar-but-different
    paper's PDF would feed the wrong datasets into extraction."""
    if not title or len(_norm(title)) < 20 or not try_acquire("arxiv"):
        return None
    words = re.findall(r"[A-Za-z0-9]+", title)[:12]
    try:
        resp = get_with_retry(
            ARXIV_API, params={"search_query": "ti:(" + " AND ".join(words) + ")", "max_results": 5}, timeout=20
        )
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
    except (requests.RequestException, ET.ParseError):
        return None
    for entry in root.findall(f"{ATOM}entry"):
        if _norm(entry.findtext(f"{ATOM}title") or "") == _norm(title):
            for link in entry.findall(f"{ATOM}link"):
                if link.get("title") == "pdf" and link.get("href", "").startswith(("http://arxiv.org/", "https://arxiv.org/")):
                    return link.get("href").replace("http://", "https://", 1)
    return None


def _download_pdf_text(url: str) -> str:
    resp = requests.get(url, timeout=30, headers=BROWSER_HEADERS)
    resp.raise_for_status()
    content = resp.content
    if len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF"):
        return ""  # oa_url may be an HTML landing page, not a PDF
    reader = PdfReader(io.BytesIO(content))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def read_pdf_file(path: str) -> str:
    """Text of a PDF the user uploaded. Same limits as downloaded PDFs."""
    with open(path, "rb") as f:
        content = f.read(MAX_PDF_BYTES + 1)
    if len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF"):
        return ""
    reader = PdfReader(io.BytesIO(content))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def guess_pdf_metadata(text: str) -> dict:
    """Best-effort DOI and title from a PDF's first page text.
    The DOI regex is reliable; the title guess (first long line) is not."""
    head = text[:4000]
    m = re.search(r"\b10\.\d{4,9}/[^\s\"<>]+", head)
    doi = m.group(0).rstrip(".,;)") if m else None
    if not doi:
        m = re.search(r"arXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", head, re.I)
        if m:
            doi = f"10.48550/arXiv.{m.group(1)}"  # arXiv registers DOIs under this prefix

    # Title: among the first lines, the longest one that reads like a heading
    # (mostly capitalised words, no sentence-ending period, no digits/addresses).
    def looks_like_heading(ln: str) -> bool:
        words = ln.split()
        if not (3 <= len(words) <= 30) or ln.endswith((".", ",", ";")):
            return False
        if re.search(r"\d|doi|http|@|©|issn|university|department|journal|proceedings|conference", ln, re.I):
            return False
        capitalised = sum(1 for w in words if w[:1].isupper() or w.lower() in {"a", "an", "and", "of", "for", "in", "on", "the", "to", "with", "via", "using", "from", "by"})
        return capitalised / len(words) >= 0.8

    # Titles often wrap over 2-3 lines: join consecutive heading-like lines into
    # one candidate; drop author lists (many commas) and pick the longest.
    lines = [ln.strip() for ln in head.splitlines()[:25]]
    blocks: list[list[str]] = [[]]
    for ln in lines:
        if looks_like_heading(ln) and ln.count(",") < 2:
            blocks[-1].append(ln)
        elif blocks[-1]:
            blocks.append([])
    candidates = [" ".join(b) for b in blocks if b and len(" ".join(b)) <= 250]
    title = max(candidates, key=len) if candidates else None
    return {"doi": doi, "title": title}


def fetch_fulltext(doi: str | None, title: str | None = None) -> tuple[str, str | None]:
    """Return (text, pdf_url_used). text is "" if no candidate could be read.
    Tries the paper's open-access locations first, then an arXiv preprint."""
    def candidates():
        urls = find_pdf_urls(doi)
        yield from urls
        arxiv = find_arxiv_pdf(title)  # only looked up if nothing above worked
        if arxiv and arxiv not in urls:
            yield arxiv

    for url in candidates():
        try:
            text = _download_pdf_text(url)
        except Exception as e:
            print(f"[fulltext] could not read {url}: {e}")
            continue
        if text.strip():
            return text, url
    return "", None
