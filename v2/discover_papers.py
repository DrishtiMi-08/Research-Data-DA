"""Topic / keywords -> papers.

1. An LLM turns the user's keywords into a few focused search queries (a long
   project description searched as one string matches badly everywhere).
2. Each query goes to Semantic Scholar, falling back to OpenAlex when S2 is
   rate-limited or down.
3. Results are merged round-robin (so every query contributes its best hits
   first) and de-duplicated by DOI / title.

Paper dicts: {"title", "authors", "year", "doi", "text" (abstract), "url", "venue", "found_by"}.
"""

import json
import os
import re

from dotenv import load_dotenv

from http_utils import get_with_retry

load_dotenv()

S2_SEARCH_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,abstract,authors,year,externalIds,venue,url"
OPENALEX_URL = "https://api.openalex.org/works"
MAX_QUERIES = 5

STOPWORDS = {"a", "an", "and", "or", "the", "of", "for", "in", "on", "to", "with", "using", "via", "by", "from"}

QUERY_PROMPT = '''A researcher describes their project below. Write {n} short academic \
search queries (3-6 words each) that together find the papers most relevant to \
it. Cover the distinct sub-topics; use the terms papers would use in titles and \
abstracts. Return ONLY a JSON array of strings.

Project: """{topic}"""'''


def expand_queries(topic: str, n: int = 4) -> list[str]:
    """LLM-generated search queries, always led by the user's own wording.
    Falls back to just the topic if no LLM is available or the reply is unusable."""
    from llm import generate_with_fallback  # lazy: keeps the CLI/tests free of LLM setup

    queries = [topic.strip()]
    try:
        reply = generate_with_fallback(QUERY_PROMPT.format(n=n, topic=topic.strip()))
        start, end = reply.find("["), reply.rfind("]")
        extra = json.loads(reply[start : end + 1]) if start != -1 and end > start else []
        queries += [q.strip() for q in extra if isinstance(q, str) and 2 <= len(q.split()) <= 10]
    except Exception as e:
        print(f"[discover_papers] query expansion unavailable, using the topic only: {e}")
    return list(dict.fromkeys(queries))[:MAX_QUERIES]


def _norm_title(title: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


# ---------- sources ----------

def _discover_s2(query: str, limit: int) -> list[dict] | None:
    """None means 'unavailable' (rate-limited or errored)."""
    headers = {}
    if os.environ.get("SEMANTIC_SCHOLAR_API_KEY"):
        headers["x-api-key"] = os.environ["SEMANTIC_SCHOLAR_API_KEY"]
    try:
        resp = get_with_retry(
            S2_SEARCH_URL,
            params={"query": query, "limit": limit, "fields": S2_FIELDS},
            headers=headers,
            timeout=20,
            attempts=2,
        )
    except Exception:
        return None
    if resp.status_code != 200:
        return None
    papers = []
    for item in resp.json().get("data") or []:
        doi = (item.get("externalIds") or {}).get("DOI")
        papers.append(
            {
                "title": item.get("title"),
                "authors": [a.get("name") for a in item.get("authors", [])],
                "year": item.get("year"),
                "doi": doi,
                "text": item.get("abstract") or "",
                "url": f"https://doi.org/{doi}" if doi else item.get("url"),
                "venue": item.get("venue") or None,
            }
        )
    return papers


def _openalex_works(params: dict) -> list[dict]:
    resp = get_with_retry(OPENALEX_URL, params=params, timeout=20)
    resp.raise_for_status()
    papers = []
    for w in resp.json().get("results", []):
        inverted = w.get("abstract_inverted_index") or {}
        positions = [(pos, word) for word, locs in inverted.items() for pos in locs]
        doi = w.get("doi")
        doi = doi.replace("https://doi.org/", "") if doi else None
        source = ((w.get("primary_location") or {}).get("source") or {})
        papers.append(
            {
                "title": w.get("title"),
                "authors": [a["author"]["display_name"] for a in w.get("authorships", [])],
                "year": w.get("publication_year"),
                "doi": doi,
                "text": " ".join(word for _, word in sorted(positions)),
                "url": f"https://doi.org/{doi}" if doi else w.get("id"),
                "venue": source.get("display_name"),
            }
        )
    return papers


def _discover_openalex(query: str, limit: int) -> list[dict]:
    """Requiring the query's content words in title/abstract is far more relevant
    than OpenAlex's plain `search`, which drifts to generic reviews."""
    terms = [t for t in re.findall(r"[A-Za-z0-9]+", query) if t.lower() not in STOPWORDS]
    papers: list[dict] = []
    if terms:
        papers = _openalex_works(
            {"filter": f"title_and_abstract.search:{' '.join(terms)},has_abstract:true", "per-page": limit}
        )
    if len(papers) < limit:  # strict filter too narrow: top up with plain search
        seen = {p["doi"] for p in papers if p["doi"]}
        extra = _openalex_works({"search": query, "per-page": limit, "filter": "has_abstract:true"})
        papers += [p for p in extra if p["doi"] not in seen][: limit - len(papers)]
    return papers


# ---------- orchestration ----------

def _merge(result_lists: list[tuple[str, list[dict]]], limit: int) -> list[dict]:
    seen: set[str] = set()
    merged: list[dict] = []
    depth = max((len(r) for _, r in result_lists), default=0)
    for i in range(depth):
        for query, results in result_lists:
            if i >= len(results):
                continue
            paper = results[i]
            keys = {k for k in (paper.get("doi") and paper["doi"].lower(), _norm_title(paper.get("title"))) if k}
            if not paper.get("title") or keys & seen:
                continue
            seen |= keys
            merged.append({**paper, "found_by": query})
            if len(merged) == limit:
                return merged
    return merged


def discover_papers_with_queries(topic: str, limit: int = 10, expand: bool = True) -> tuple[list[dict], list[str]]:
    queries = expand_queries(topic) if expand else [topic]
    per_query = max(limit // len(queries) + 3, 5)  # headroom for duplicates across queries
    s2_available = True
    results: list[tuple[str, list[dict]]] = []
    for query in queries:
        papers = _discover_s2(query, per_query) if s2_available else None
        if papers is None:
            if s2_available:
                print("[discover_papers] Semantic Scholar unavailable, using OpenAlex")
            s2_available = False
            papers = _discover_openalex(query, per_query)
        results.append((query, papers))
    return _merge(results, limit), queries


def discover_papers(topic: str, limit: int = 10) -> list[dict]:
    """Plain-topic search (no LLM), kept for the CLI pipeline."""
    return discover_papers_with_queries(topic, limit, expand=False)[0]
