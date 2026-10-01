"""v0 Step 1: topic string -> Semantic Scholar -> top papers.

Returns paper dicts shaped for resolve_dataset()'s `paper_info`:
{"title", "authors", "year", "doi", "text"} where `text` is the abstract.
"""

import os
import time

import requests
from dotenv import load_dotenv

load_dotenv()

S2_SEARCH_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
FIELDS = "title,abstract,authors,year,externalIds"


OPENALEX_URL = "https://api.openalex.org/works"


def _discover_openalex(topic: str, limit: int) -> list[dict]:
    resp = requests.get(
        OPENALEX_URL,
        params={"search": topic, "per-page": limit, "filter": "has_abstract:true"},
        timeout=20,
    )
    resp.raise_for_status()

    papers = []
    for w in resp.json().get("results", []):
        inverted = w.get("abstract_inverted_index") or {}
        positions = [(pos, word) for word, locs in inverted.items() for pos in locs]
        abstract = " ".join(word for _, word in sorted(positions))
        doi = w.get("doi")
        papers.append(
            {
                "title": w.get("title"),
                "authors": [
                    a["author"]["display_name"] for a in w.get("authorships", [])
                ],
                "year": w.get("publication_year"),
                "doi": doi.replace("https://doi.org/", "") if doi else None,
                "text": abstract,
            }
        )
    return papers


def discover_papers(topic: str, limit: int = 10) -> list[dict]:
    headers = {}
    api_key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY")
    if api_key:
        headers["x-api-key"] = api_key

    resp = None
    for attempt in range(3):
        resp = requests.get(
            S2_SEARCH_URL,
            params={"query": topic, "limit": limit, "fields": FIELDS},
            headers=headers,
            timeout=20,
        )
        if resp.status_code != 429:
            break
        time.sleep(2 ** (attempt + 1))  # unauthenticated pool is heavily shared
    if resp.status_code == 429:
        print("[discover_papers] Semantic Scholar rate-limited, falling back to OpenAlex")
        return _discover_openalex(topic, limit)
    resp.raise_for_status()

    papers = []
    for item in resp.json().get("data", []):
        papers.append(
            {
                "title": item.get("title"),
                "authors": [a.get("name") for a in item.get("authors", [])],
                "year": item.get("year"),
                "doi": (item.get("externalIds") or {}).get("DOI"),
                "text": item.get("abstract") or "",
            }
        )
    return papers
