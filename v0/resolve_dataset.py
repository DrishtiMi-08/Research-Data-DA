"""v0 Step 3: dataset name -> search Kaggle/HuggingFace/Zenodo/GitHub/paper
text -> classify as PUBLIC / RESTRICTED / NOT_FOUND.

Search order (all sources are tried; classification is based on the best
match found across all of them):
  1. Kaggle API
  2. HuggingFace Datasets
  3. Zenodo
  4. GitHub (companion-data repos)
  5. Direct URL for this dataset name inside the paper text itself

Synchronous, sequential, no caching -- v0 scope per PROJECT_PLAN.md.
"""

import difflib
import os
import re

import requests
from dotenv import load_dotenv

load_dotenv()

HF_SEARCH_URL = "https://huggingface.co/api/datasets"
ZENODO_SEARCH_URL = "https://zenodo.org/api/records"
GITHUB_SEARCH_URL = "https://api.github.com/search/repositories"
CROSSREF_WORKS_URL = "https://api.crossref.org/works"

URL_RE = re.compile(r"https?://[^\s)\]},\"']+")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _similarity(a: str, b: str) -> float:
    norm = lambda s: "".join(ch.lower() for ch in s if ch.isalnum())
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def _normalize(s: str) -> str:
    return "".join(ch.lower() for ch in s if ch.isalnum())


def _is_exact_match(name: str, title: str) -> bool:
    target = _normalize(name)
    return target in {_normalize(title), _normalize(title.split("/")[-1])}


# ---------- individual source searches ----------
# Each returns a list of {"source", "title", "url", "access", "similarity"}.
# access is one of "public", "restricted", "unknown".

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

    results = []
    for ds in datasets[:limit]:
        results.append(
            {
                "source": "kaggle",
                "title": ds.title,
                "url": f"https://www.kaggle.com/datasets/{ds.ref}",
                "access": "public",  # everything Kaggle serves via this API is public
                "similarity": _similarity(name, ds.title),
            }
        )
    return results


def _search_huggingface(name: str, limit: int = 3) -> list[dict]:
    try:
        resp = requests.get(
            HF_SEARCH_URL, params={"search": name, "limit": limit}, timeout=10
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"[resolve_dataset] HuggingFace search failed for {name!r}: {e}")
        return []

    results = []
    for item in resp.json():
        dataset_id = item.get("id", "")
        gated = item.get("gated", False)
        private = item.get("private", False)
        access = "restricted" if (gated or private) else "public"
        results.append(
            {
                "source": "huggingface",
                "title": dataset_id,
                "url": f"https://huggingface.co/datasets/{dataset_id}",
                "access": access,
                "similarity": _similarity(name, dataset_id),
            }
        )
    return results


def _search_zenodo(name: str, limit: int = 3) -> list[dict]:
    try:
        resp = requests.get(
            ZENODO_SEARCH_URL, params={"q": name, "size": limit}, timeout=10
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"[resolve_dataset] Zenodo search failed for {name!r}: {e}")
        return []

    results = []
    for hit in resp.json().get("hits", {}).get("hits", []):
        title = hit.get("metadata", {}).get("title", "")
        access_right = hit.get("metadata", {}).get("access_right", "open")
        url = hit.get("links", {}).get("self_html") or hit.get("links", {}).get("html", "")
        access = "public" if access_right == "open" else "restricted"
        results.append(
            {
                "source": "zenodo",
                "title": title,
                "url": url,
                "access": access,
                "similarity": _similarity(name, title),
            }
        )
    return results


def _search_github(name: str, limit: int = 3) -> list[dict]:
    headers = {}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        resp = requests.get(
            GITHUB_SEARCH_URL,
            params={"q": f'"{name}" dataset', "per_page": limit},
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"[resolve_dataset] GitHub search failed for {name!r}: {e}")
        return []

    results = []
    for repo in resp.json().get("items", [])[:limit]:
        results.append(
            {
                "source": "github",
                "title": repo.get("full_name", ""),
                "url": repo.get("html_url", ""),
                "access": "public",  # search only returns public repos
                "similarity": _similarity(name, repo.get("name", "")),
            }
        )
    return results


def _find_url_in_text(name: str, text: str) -> dict | None:
    """Naive check: does the paper text contain a URL, with this dataset's
    name also appearing somewhere in the same text?"""
    if not text:
        return None
    urls = URL_RE.findall(text)
    if not urls:
        return None
    first_word = name.lower().split()[0]
    if first_word in text.lower():
        return {
            "source": "paper_text",
            "title": name,
            "url": urls[0],
            "access": "unknown",  # can't tell if it's a direct download without visiting it
            "similarity": 1.0,
        }
    return None


# ---------- Crossref: corresponding-author contact ----------

def _lookup_crossref_contact(doi: str | None) -> dict:
    """Best-effort author info via Crossref.

    Crossref's schema has no reliable "corresponding author" flag and almost
    never includes email addresses -- this returns names/affiliations and
    says so plainly rather than guessing an email that isn't there.
    """
    if not doi:
        return {"authors": [], "note": "No DOI available, skipped Crossref lookup."}

    try:
        resp = requests.get(f"{CROSSREF_WORKS_URL}/{doi}", timeout=10)
        resp.raise_for_status()
    except requests.RequestException as e:
        return {"authors": [], "note": f"Crossref lookup failed: {e}"}

    message = resp.json().get("message", {})
    authors = []
    for author in message.get("author", []):
        authors.append(
            {
                "name": f"{author.get('given', '')} {author.get('family', '')}".strip(),
                "affiliation": [a.get("name") for a in author.get("affiliation", [])],
                "email": author.get("email"),  # almost always absent in practice
            }
        )

    return {
        "authors": authors,
        "note": (
            "Crossref rarely publishes author emails directly. Names/"
            "affiliations are returned when available; an email usually "
            "requires checking the paper's PDF or corresponding-author "
            "footnote instead."
        ),
    }


def _find_other_contact_methods(text: str) -> list[str]:
    """Naive scan of the paper text for emails / access-request language."""
    if not text:
        return []
    found = set(EMAIL_RE.findall(text))
    for phrase in [
        "upon request",
        "data sharing agreement",
        "data use agreement",
        "request access",
        "contact the corresponding author",
    ]:
        if phrase in text.lower():
            found.add(f'mentions: "{phrase}"')
    return sorted(found)


# ---------- orchestration ----------

def resolve_dataset(name: str, paper_info: dict, quote: str = "") -> dict:
    """Search all sources for `name` and classify as PUBLIC / RESTRICTED / NOT_FOUND.

    paper_info: {"title": str, "authors": list[str], "year": int,
                 "doi": str | None, "text": str}. `text` is whatever text we
    have (abstract or full text), used for the in-text URL check and the
    other-contact-methods scan.
    """
    text = paper_info.get("text", "")

    all_candidates: list[dict] = []
    for search_fn in (_search_kaggle, _search_huggingface, _search_zenodo, _search_github):
        all_candidates.extend(search_fn(name))
    text_hit = _find_url_in_text(name, text)
    if text_hit:
        all_candidates.append(text_hit)

    # Only trust candidates that plausibly match the name we searched for.
    # Exact matches (full title, or the part after "owner/") always outrank
    # partial ones, so "lex-glue" can't beat "nyu-mll/glue" for the query "GLUE".
    plausible = [c for c in all_candidates if c["similarity"] > 0.5]
    plausible.sort(key=lambda c: (_is_exact_match(name, c["title"]), c["similarity"]), reverse=True)

    public_hit = next((c for c in plausible if c["access"] == "public"), None)
    restricted_hit = next(
        (c for c in plausible if c["access"] in ("restricted", "unknown")), None
    )

    base = {
        "dataset_name": name,
        "paper": {
            "title": paper_info.get("title"),
            "authors": paper_info.get("authors"),
            "year": paper_info.get("year"),
            "doi": paper_info.get("doi"),
        },
    }

    if public_hit:
        return {
            **base,
            "status": "PUBLIC",
            "source": public_hit["source"],
            "url": public_hit["url"],
        }

    if restricted_hit:
        contact = _lookup_crossref_contact(paper_info.get("doi"))
        return {
            **base,
            "status": "RESTRICTED",
            "url": restricted_hit["url"],
            "corresponding_author_candidates": contact["authors"],
            "contact_note": contact["note"],
            "other_contact_methods": _find_other_contact_methods(text),
        }

    contact = _lookup_crossref_contact(paper_info.get("doi"))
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
