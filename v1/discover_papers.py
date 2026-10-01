"""v1 Step 1: topic string -> papers (Semantic Scholar, falling back to OpenAlex).

Returns paper dicts shaped for resolve_dataset()'s `paper_info`:
{"title", "authors", "year", "doi", "text"} where `text` is the abstract.
"""

import os
import re

from dotenv import load_dotenv

from http_utils import get_with_retry

load_dotenv()

S2_SEARCH_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,abstract,authors,year,externalIds"
OPENALEX_URL = "https://api.openalex.org/works"

STOPWORDS = {"a", "an", "and", "or", "the", "of", "for", "in", "on", "to", "with", "using", "via", "by", "from"}


def _discover_s2(topic: str, limit: int) -> list[dict] | None:
    """None means 'unavailable, use the fallback' (rate-limited or errored)."""
    headers = {}
    api_key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY")
    if api_key:
        headers["x-api-key"] = api_key
    try:
        resp = get_with_retry(
            S2_SEARCH_URL,
            params={"query": topic, "limit": limit, "fields": S2_FIELDS},
            headers=headers,
            timeout=20,
            attempts=2,
        )
    except Exception:
        return None
    if resp.status_code != 200:
        return None

    return [
        {
            "title": item.get("title"),
            "authors": [a.get("name") for a in item.get("authors", [])],
            "year": item.get("year"),
            "doi": (item.get("externalIds") or {}).get("DOI"),
            "text": item.get("abstract") or "",
        }
        for item in resp.json().get("data", [])
    ]


def _openalex_works(params: dict) -> list[dict]:
    resp = get_with_retry(OPENALEX_URL, params=params, timeout=20)
    resp.raise_for_status()
    papers = []
    for w in resp.json().get("results", []):
        inverted = w.get("abstract_inverted_index") or {}
        positions = [(pos, word) for word, locs in inverted.items() for pos in locs]
        doi = w.get("doi")
        papers.append(
            {
                "title": w.get("title"),
                "authors": [a["author"]["display_name"] for a in w.get("authorships", [])],
                "year": w.get("publication_year"),
                "doi": doi.replace("https://doi.org/", "") if doi else None,
                "text": " ".join(word for _, word in sorted(positions)),
            }
        )
    return papers


def _discover_openalex(topic: str, limit: int) -> list[dict]:
    """Requiring the topic's content words in title/abstract is far more
    relevant than OpenAlex's plain `search`, which drifts to generic reviews."""
    terms = [t for t in re.findall(r"[A-Za-z0-9]+", topic) if t.lower() not in STOPWORDS]
    papers: list[dict] = []
    if terms:
        papers = _openalex_works(
            {
                "filter": f"title_and_abstract.search:{' '.join(terms)},has_abstract:true",
                "per-page": limit,
            }
        )
    if len(papers) < limit:  # strict filter too narrow: top up with plain search
        seen = {p["doi"] for p in papers if p["doi"]}
        extra = _openalex_works({"search": topic, "per-page": limit, "filter": "has_abstract:true"})
        papers += [p for p in extra if p["doi"] not in seen][: limit - len(papers)]
    return papers


def discover_papers(topic: str, limit: int = 10) -> list[dict]:
    papers = _discover_s2(topic, limit)
    if papers is None:
        print("[discover_papers] Semantic Scholar unavailable, falling back to OpenAlex")
        papers = _discover_openalex(topic, limit)
    return papers
