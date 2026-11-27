"""v1 Step 3: dataset name -> search Kaggle / HuggingFace / Zenodo / re3data /
GitHub / the paper's own text -> classify as PUBLIC / RESTRICTED / NOT_FOUND.

Changes vs v0: re3data added (registry of research databases: gives real
open/restricted signals for things like ICSD); tries aliases and acronyms
when the primary name finds nothing; uses the URL / access note the LLM
extracted from the paper; every HTTP call retries with backoff; GitHub
shares a cross-worker rate budget.
"""

import difflib
import os
import re
import xml.etree.ElementTree as ET

import requests
from dotenv import load_dotenv

from contacts import access_phrases, find_emails
from dedup import extract_acronym
from http_utils import get_with_retry
from ratelimit import try_acquire

load_dotenv()

HF_SEARCH_URL = "https://huggingface.co/api/datasets"
ZENODO_SEARCH_URL = "https://zenodo.org/api/records"
GITHUB_SEARCH_URL = "https://api.github.com/search/repositories"
CROSSREF_WORKS_URL = "https://api.crossref.org/works"
RE3DATA_SEARCH_URL = "https://www.re3data.org/api/beta/repositories"
RE3DATA_REPO_URL = "https://www.re3data.org/api/beta/repository/{id}"

URL_RE = re.compile(r"https?://[^\s)\]},\"']+")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
RESTRICTIVE_NOTE_RE = re.compile(
    r"upon (reasonable )?request|on request|restricted|agreement|approval|permission|"
    r"not publicly|proprietary|confidential|embargo|\bfees?\b|licen[cs]e required|credential",
    re.IGNORECASE,
)
MIN_SIMILARITY = 0.5
# Curated sources are stronger evidence than "a repo whose name looks similar".
SOURCE_RANK = {"paper_url": 2, "re3data": 1, "huggingface": 1, "kaggle": 1, "zenodo": 1, "github": 0, "paper_text": 0}
BROWSER_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0 Safari/537.36"}


def _normalize(s: str) -> str:
    return "".join(ch.lower() for ch in s if ch.isalnum())


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _normalize(a), _normalize(b)).ratio()


def _is_exact_match(name: str, title: str) -> bool:
    return _normalize(name) in {_normalize(title), _normalize(title.split("/")[-1])}


# ---------- individual source searches ----------
# Each returns [{"source", "title", "url", "access"}]; access is
# "public" | "restricted" | "unknown". Scoring against the query happens later.

def _search_kaggle(name: str, limit: int = 3) -> list[dict]:
    try:
        import kaggle  # imported lazily; authenticates against env vars on import
    except Exception as e:
        print(f"[resolve_dataset] Kaggle unavailable: {e}")
        return []
    try:
        datasets = kaggle.api.dataset_list(search=name)
    except Exception as e:
        print(f"[resolve_dataset] Kaggle search failed for {name!r}: {e}")
        return []
    return [
        {
            "source": "kaggle",
            "title": ds.title,
            "url": f"https://www.kaggle.com/datasets/{ds.ref}",
            "access": "public",
        }
        for ds in datasets[:limit]
    ]


def _search_huggingface(name: str, limit: int = 3) -> list[dict]:
    try:
        resp = get_with_retry(HF_SEARCH_URL, params={"search": name, "limit": limit}, timeout=10)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"[resolve_dataset] HuggingFace search failed for {name!r}: {e}")
        return []
    results = []
    for item in resp.json():
        dataset_id = item.get("id", "")
        restricted = item.get("gated") or item.get("private")
        results.append(
            {
                "source": "huggingface",
                "title": dataset_id,
                "url": f"https://huggingface.co/datasets/{dataset_id}",
                "access": "restricted" if restricted else "public",
            }
        )
    return results


def _search_zenodo(name: str, limit: int = 3) -> list[dict]:
    try:
        resp = get_with_retry(ZENODO_SEARCH_URL, params={"q": name, "size": limit}, timeout=10)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"[resolve_dataset] Zenodo search failed for {name!r}: {e}")
        return []
    results = []
    for hit in resp.json().get("hits", {}).get("hits", []):
        meta = hit.get("metadata", {})
        results.append(
            {
                "source": "zenodo",
                "title": meta.get("title", ""),
                "url": hit.get("links", {}).get("self_html") or hit.get("links", {}).get("html", ""),
                "access": "public" if meta.get("access_right", "open") == "open" else "restricted",
            }
        )
    return results


def _search_github(name: str, limit: int = 3) -> list[dict]:
    if not try_acquire("github"):
        print(f"[resolve_dataset] GitHub at its rate budget, skipping {name!r}")
        return []
    headers = {}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        resp = get_with_retry(
            GITHUB_SEARCH_URL,
            params={"q": f'"{name}" dataset', "per_page": limit},
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"[resolve_dataset] GitHub search failed for {name!r}: {e}")
        return []
    return [
        {
            "source": "github",
            "title": repo.get("full_name", ""),
            "url": repo.get("html_url", ""),
            "access": "public",  # search only returns public repos
        }
        for repo in resp.json().get("items", [])[:limit]
    ]


def _xml_text(root: ET.Element, tag: str) -> str | None:
    for el in root.iter():
        if el.tag == tag or el.tag.endswith("}" + tag):
            if el.text and el.text.strip():
                return el.text.strip()
    return None


def _search_re3data(name: str, limit: int = 3) -> list[dict]:
    """re3data indexes research data repositories/databases and records whether
    access is open, restricted, or closed -- the signal Kaggle/HF can't give
    for curated scientific databases (OQMD, ICSD, ...)."""
    try:
        resp = get_with_retry(RE3DATA_SEARCH_URL, params={"query": name}, timeout=15)
        resp.raise_for_status()
        entries = [
            (r.findtext("id"), r.findtext("name") or "")
            for r in ET.fromstring(resp.content).findall("repository")[:limit]
        ]
    except (requests.RequestException, ET.ParseError) as e:
        print(f"[resolve_dataset] re3data search failed for {name!r}: {e}")
        return []

    scored = sorted(entries, key=lambda e: _similarity(name, e[1]), reverse=True)
    results = []
    for repo_id, title in scored[:1]:  # detail lookup only for the best name match
        if _similarity(name, title) <= MIN_SIMILARITY:
            continue
        try:
            detail = get_with_retry(RE3DATA_REPO_URL.format(id=repo_id), timeout=15)
            detail.raise_for_status()
            root = ET.fromstring(detail.content)
        except (requests.RequestException, ET.ParseError):
            continue
        access_type = (_xml_text(root, "databaseAccessType") or "").lower()
        results.append(
            {
                "source": "re3data",
                "title": _xml_text(root, "repositoryName") or title,
                "url": _xml_text(root, "repositoryURL"),
                "access": "public" if access_type == "open" else "restricted",
                "access_detail": _xml_text(root, "databaseAccessRestriction") or access_type or None,
            }
        )
    return results


SEARCH_SOURCES = (_search_kaggle, _search_huggingface, _search_zenodo, _search_re3data, _search_github)


def _check_url(url: str) -> str | None:
    """Return the final URL if it is reachable, else None."""
    try:
        resp = requests.get(url, stream=True, timeout=10, allow_redirects=True, headers=BROWSER_UA)
        final = resp.url if resp.status_code < 400 else None
        resp.close()
        return final
    except requests.RequestException:
        return None


def _find_url_in_text(name: str, text: str) -> dict | None:
    """Naive: the paper text has a URL, and the dataset's first word appears in it."""
    urls = URL_RE.findall(text or "")
    if urls and name.lower().split()[0] in text.lower():
        return {"source": "paper_text", "title": name, "url": urls[0], "access": "unknown"}
    return None


# ---------- Crossref + in-text contact information ----------

def _lookup_crossref_contact(doi: str | None) -> dict:
    """Crossref has no reliable "corresponding author" flag and almost never
    lists emails: returns names/affiliations and says so plainly."""
    if not doi:
        return {"authors": [], "note": "No DOI available, skipped Crossref lookup."}
    try:
        resp = get_with_retry(f"{CROSSREF_WORKS_URL}/{doi}", timeout=10)
        resp.raise_for_status()
    except requests.RequestException as e:
        return {"authors": [], "note": f"Crossref lookup failed: {e}"}
    authors = [
        {
            "name": f"{a.get('given', '')} {a.get('family', '')}".strip(),
            "affiliation": [x.get("name") for x in a.get("affiliation", [])],
            "email": a.get("email"),  # almost always absent in practice
        }
        for a in resp.json().get("message", {}).get("author", [])
    ]
    return {
        "authors": authors,
        "note": (
            "Crossref rarely publishes author emails. Names/affiliations are "
            "returned when available; an email usually requires the paper's "
            "PDF or corresponding-author footnote."
        ),
    }


def _find_other_contact_methods(text: str) -> list[str]:
    if not text:
        return []
    found = set(EMAIL_RE.findall(text))
    for phrase in ("upon request", "data sharing agreement", "data use agreement",
                   "request access", "contact the corresponding author"):
        if phrase in text.lower():
            found.add(f'mentions: "{phrase}"')
    return sorted(found)


def contact_info(paper_info: dict) -> dict:
    """Contact leads for one paper: Crossref authors, email addresses printed in
    the paper (first page first, corresponding authors marked), and how the paper
    says the data can be obtained. Depends only on the paper, so callers compute
    it per paper, not per dataset."""
    crossref = _lookup_crossref_contact(paper_info.get("doi"))
    text = paper_info.get("text", "")
    return {
        "authors": crossref["authors"],
        "note": crossref["note"],
        "emails": find_emails(paper_info.get("front_matter", ""), text),
        "access_phrases": access_phrases(text),
        "other_contact_methods": _find_other_contact_methods(text),
    }


# ---------- orchestration ----------

QUERY_DROP_WORDS = {"and", "or", "of", "the", "for", "in", "on", "with"}
ID_TOKEN_RE = re.compile(r"[A-Za-z]{0,3}\d{2,}")  # cell/sample ids like B0005; keeps QM9, CIFAR-10
PLURALS = {"datasets": "dataset", "databases": "database", "corpora": "corpus"}


def _simplify(name: str) -> str | None:
    """Search engines return nothing for over-specific names ('NASA B0005 and
    B0006 battery datasets'); a leaner query ('NASA battery dataset') finds the
    real thing. Returns None when simplification changes nothing useful."""
    tokens = []
    for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-]*", re.sub(r"\([^)]*\)", " ", name)):
        if t.lower() in QUERY_DROP_WORDS or ID_TOKEN_RE.fullmatch(t):
            continue
        tokens.append(PLURALS.get(t.lower(), t))
    simplified = " ".join(tokens)
    return simplified if len(tokens) >= 2 and simplified != name else None


DATASET_WORD_RE = re.compile(r"\b(datasets?|databases?|corpus|corpora|benchmarks?)\b", re.IGNORECASE)
MAX_QUOTE_PHRASE_WORDS = 10


def _expand_from_quote(name: str, quote: str) -> str | None:
    """A name can be a fragment of a longer phrase in the paper ('NASA B0005'
    from 'the NASA B0005 and B0006 battery datasets'). Rebuild a search query
    from the quote: from the name's first word through the next dataset noun."""
    if not quote or not name.strip():
        return None
    start = re.search(re.escape(name.split()[0]), quote, re.IGNORECASE)
    if not start:
        return None
    tail = quote[start.start():]
    noun = DATASET_WORD_RE.search(tail)
    if not noun or len(tail[: noun.end()].split()) > MAX_QUOTE_PHRASE_WORDS:
        return None
    return _simplify(tail[: noun.end()])


def _query_names(name: str, aliases, quote: str = "") -> list[str]:
    """Most specific first, then leaner variants (including one rebuilt from the
    paper's quote), bare acronyms last (acronyms match unrelated repos)."""
    names = [name, *aliases]
    simplified = [s for n in names if (s := _simplify(n))]
    from_quote = [s] if (s := _expand_from_quote(name, quote)) else []
    acronyms = [a for n in names if (a := extract_acronym(n))]
    return list(dict.fromkeys([*names, *simplified, *from_quote, *acronyms]))


def _score(candidates: list[dict], query: str) -> list[dict]:
    return [
        {**c, "similarity": _similarity(query, c["title"]), "exact": _is_exact_match(query, c["title"])}
        for c in candidates
    ]


def resolve_dataset(
    name: str,
    paper_info: dict,
    quote: str = "",
    *,
    url: str | None = None,
    access_note: str | None = None,
    aliases: tuple | list = (),
) -> dict:
    """Classify a dataset as PUBLIC / RESTRICTED / NOT_FOUND.

    url / access_note: what the paper itself says about obtaining the data
    (extracted by the LLM). aliases: other names seen for the same dataset,
    tried when `name` finds nothing.
    """
    text = paper_info.get("text", "")
    restrictive = bool(access_note and RESTRICTIVE_NOTE_RE.search(access_note))

    candidates: list[dict] = []
    if url:
        reachable = _check_url(url)
        if reachable:
            candidates.append(
                {"source": "paper_url", "title": name, "url": reachable,
                 "access": "restricted" if restrictive else "public",
                 "similarity": 1.0, "exact": True}
            )
    text_hit = _find_url_in_text(name, text)
    if text_hit:
        candidates.append({**text_hit, "similarity": 1.0, "exact": False})  # weak evidence: any URL near the name

    matched_query = None
    for query in _query_names(name, aliases, quote):
        found = []
        for search in SEARCH_SOURCES:
            found += _score(search(query), query)
        plausible = [c for c in found if c["similarity"] > MIN_SIMILARITY]
        if plausible:
            candidates += plausible
            matched_query = query
            break

    candidates.sort(key=lambda c: (c["exact"], SOURCE_RANK[c["source"]], c["similarity"]), reverse=True)
    # Only the strongest evidence tier decides the status: a weak public hit (a
    # GitHub repo with a similar name) must not override a curated source that
    # says the data is restricted. Within the top tier, a public copy wins.
    top_tier = [c for c in candidates if (c["exact"], SOURCE_RANK[c["source"]]) == (candidates[0]["exact"], SOURCE_RANK[candidates[0]["source"]])] if candidates else []
    public_hit = next((c for c in top_tier if c["access"] == "public"), None)
    restricted_hit = next((c for c in top_tier if c["access"] in ("restricted", "unknown")), None)

    base = {
        "dataset_name": name,
        "matched_query": matched_query,
        "access_note": access_note,
        "paper": {k: paper_info.get(k) for k in ("title", "authors", "year", "doi")},
    }

    if public_hit and not restrictive:
        return {**base, "status": "PUBLIC", "source": public_hit["source"], "url": public_hit["url"]}

    if restricted_hit or public_hit or restrictive:
        hit = restricted_hit or public_hit
        contact = contact_info(paper_info)
        return {
            **base,
            "status": "RESTRICTED",
            "source": hit["source"] if hit else None,
            "url": hit["url"] if hit else None,
            "corresponding_author_candidates": contact["authors"],
            "contact_note": contact["note"],
            "other_contact_methods": contact["other_contact_methods"],
        }

    contact = contact_info(paper_info)
    return {
        **base,
        "status": "NOT_FOUND",
        "quote": quote,
        "corresponding_author_candidates": contact["authors"],
        "contact_note": contact["note"],
        "message": (
            f'This dataset was mentioned in "{paper_info.get("title")}" but no '
            "public source was found. Here is the paper reference and author "
            "contact if you'd like to search manually or reach out directly."
        ),
    }
