"""Topic / keywords (+ papers the user already knows) -> relevant papers.

Pipeline (no LLM required):
  1. Search the topic on Semantic Scholar, falling back to OpenAlex, pulling
     more candidates than needed.
  2. Look up any papers the user supplied (DOI or title) and add them as seeds.
  3. Score every candidate against the topic with sentence embeddings; keep
     the best as seeds.
  4. Citation expansion: fetch the references and the citing works of the
     seeds (OpenAlex), score those too.
  5. Return the top `limit` by relevance above a minimum score.

Paper dicts: {"title", "authors", "year", "doi", "text" (abstract), "url",
"venue", "found_by", "relevance", "openalex_id"}.
"""

import os
import re

from dotenv import load_dotenv

from http_utils import get_with_retry

load_dotenv()

S2_SEARCH_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,abstract,authors,year,externalIds,venue,url"
OPENALEX_URL = "https://api.openalex.org/works"
OPENALEX_SELECT = "id,title,doi,publication_year,abstract_inverted_index,authorships,primary_location,referenced_works"
CROSSREF_URL = "https://api.crossref.org/works"

CANDIDATE_MULTIPLIER = 3      # search this many times `limit` before reranking
SEED_COUNT = 6                # top candidates whose references/citations we follow
EXPANSION_PER_SEED = 40       # references + citations fetched per seed
FEEDBACK_PER_QUERY = 25       # results fetched per extra sub-topic query
MIN_RELEVANCE = float(os.environ.get("MIN_RELEVANCE", "0.35"))

DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+", re.IGNORECASE)


class SearchUnavailable(Exception):
    """Every paper-search provider is unavailable; the message says what to do."""


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _openalex_params(extra: dict) -> dict:
    """Polite-pool identification (faster, separate rate budget) and optional key."""
    params = dict(extra)
    if os.environ.get("OPENALEX_MAILTO"):
        params["mailto"] = os.environ["OPENALEX_MAILTO"]
    if os.environ.get("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    return params


# OpenAlex keyless requests draw on a small daily budget shared by the whole
# network; a key is free and gives a private budget. The polite pool (mailto)
# only identifies us and does not change the budget.


# ---------- sources ----------

def _s2_paper(item: dict) -> dict:
    doi = (item.get("externalIds") or {}).get("DOI")
    return {
        "title": item.get("title"),
        "authors": [a.get("name") for a in item.get("authors", [])],
        "year": item.get("year"),
        "doi": doi,
        "text": item.get("abstract") or "",
        "url": f"https://doi.org/{doi}" if doi else item.get("url"),
        "venue": item.get("venue") or None,
        "openalex_id": None,
    }


def _discover_s2(query: str, limit: int) -> list[dict] | None:
    """None means 'unavailable' (rate-limited or errored)."""
    headers = {}
    if os.environ.get("SEMANTIC_SCHOLAR_API_KEY"):
        headers["x-api-key"] = os.environ["SEMANTIC_SCHOLAR_API_KEY"]
    try:
        resp = get_with_retry(
            S2_SEARCH_URL,
            params={"query": query, "limit": min(limit, 100), "fields": S2_FIELDS},
            headers=headers, timeout=20, attempts=2,
        )
    except Exception:
        return None
    if resp.status_code != 200:
        return None
    return [_s2_paper(item) for item in resp.json().get("data") or []]


def _openalex_paper(w: dict) -> dict:
    inverted = w.get("abstract_inverted_index") or {}
    positions = [(pos, word) for word, locs in inverted.items() for pos in locs]
    doi = w.get("doi")
    doi = doi.replace("https://doi.org/", "") if doi else None
    source = ((w.get("primary_location") or {}).get("source") or {})
    return {
        "title": w.get("title"),
        "authors": [a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author")],
        "year": w.get("publication_year"),
        "doi": doi,
        "text": " ".join(word for _, word in sorted(positions)),
        "url": f"https://doi.org/{doi}" if doi else w.get("id"),
        "venue": source.get("display_name"),
        "openalex_id": (w.get("id") or "").rsplit("/", 1)[-1] or None,
        "_refs": [r.rsplit("/", 1)[-1] for r in (w.get("referenced_works") or [])],
    }


def _openalex_works(params: dict) -> list[dict]:
    resp = get_with_retry(OPENALEX_URL, params=_openalex_params({"select": OPENALEX_SELECT, **params}), timeout=25)
    if resp.status_code == 429 and "budget" in resp.text.lower():
        raise SearchUnavailable(
            "OpenAlex's free daily request budget for this network is used up (resets at midnight UTC). "
            "Set OPENALEX_API_KEY in .env (free) to get your own budget."
        )
    if resp.status_code != 200:
        print(f"[discover_papers] OpenAlex {resp.status_code}: {resp.text[:120]}")
        return []
    return [_openalex_paper(w) for w in resp.json().get("results", [])]


def _discover_openalex(query: str, limit: int) -> list[dict]:
    return _openalex_works({"search": query, "per-page": min(limit, 100), "filter": "has_abstract:true"})


def _openalex_by_ids(ids: list[str]) -> list[dict]:
    papers: list[dict] = []
    for i in range(0, len(ids), 50):
        papers += _openalex_works({"filter": "ids.openalex:" + "|".join(ids[i:i + 50]), "per-page": 50})
    return papers


def _openalex_citing(openalex_id: str, limit: int) -> list[dict]:
    return _openalex_works({"filter": f"cites:{openalex_id}", "per-page": min(limit, 50), "sort": "cited_by_count:desc"})


# ---------- user-supplied papers ----------

def lookup_paper(reference: str) -> dict | None:
    """Resolve a DOI, a doi.org URL, or a title to a paper dict (OpenAlex, then
    Crossref for DOIs OpenAlex lacks). Returns None if nothing matches well."""
    reference = reference.strip()
    m = DOI_RE.search(reference)
    if m:
        doi = m.group(0).rstrip(".,;)")
        resp = get_with_retry(f"{OPENALEX_URL}/doi:{doi}", params=_openalex_params({"select": OPENALEX_SELECT}), timeout=25)
        if resp.status_code == 200:
            return _openalex_paper(resp.json())
        resp = get_with_retry(f"{CROSSREF_URL}/{doi}", timeout=25)
        if resp.status_code == 200:
            msg = resp.json().get("message", {})
            return {
                "title": (msg.get("title") or [None])[0],
                "authors": [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in msg.get("author", [])],
                "year": ((msg.get("issued") or {}).get("date-parts") or [[None]])[0][0],
                "doi": doi,
                "text": re.sub(r"<[^>]+>", " ", msg.get("abstract") or "").strip(),
                "url": f"https://doi.org/{doi}",
                "venue": (msg.get("container-title") or [None])[0],
                "openalex_id": None,
            }
        return None

    candidates = _openalex_works({"search": reference, "per-page": 5})
    target = _norm(reference)
    for p in candidates:
        if _norm(p.get("title")) == target:
            return p
    return candidates[0] if candidates and target and _norm(candidates[0].get("title")).startswith(target[:40]) else None


STOPWORDS = {
    "a", "an", "and", "or", "the", "of", "for", "in", "on", "to", "with", "using", "via", "by", "from", "based",
    "approach", "framework", "towards", "toward", "novel", "new", "study", "analysis", "system", "systems",
}


def _keywords(text: str, n: int = 6) -> list[str]:
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]+", text)
             if w.lower() not in STOPWORDS and (len(w) > 2 or w.isupper())]  # keep acronyms like EV
    return list(dict.fromkeys(words))[:n]


QUERY_PROMPT = '''A researcher describes their project below. Write {n} short academic \
search queries (3-6 words each) that together find the papers most relevant to \
it. Cover the distinct sub-topics; use the terms papers would use in titles and \
abstracts. Return ONLY a JSON array of strings.

Project: """{topic}"""'''


def _keyword_queries(topic: str, n: int = 4) -> list[str]:
    """LLM-free fallback: sliding windows over the topic's content words
    ("quantum machine learning EV battery", "hardware security EV battery", ...)."""
    kw = _keywords(topic, 12)
    if len(kw) <= 4:
        return []
    windows = [" ".join(kw[i:i + 4]) for i in range(0, len(kw) - 3, 2)]
    return list(dict.fromkeys(windows))[:n]


def expand_queries(topic: str, n: int = 4, use_llm: bool = False) -> list[str]:
    """Extra search queries for the topic. Privacy: the user's description goes
    to an LLM provider only when the user opted in for this search (use_llm)
    and the server allows it (QUERY_EXPANSION != "off"); otherwise a local
    keyword-window heuristic is used. Never includes the topic itself."""
    import json

    extra: list[str] = []
    if use_llm and os.environ.get("QUERY_EXPANSION", "llm").lower() != "off":
        try:
            from llm import generate_with_fallback

            reply = generate_with_fallback(QUERY_PROMPT.format(n=n, topic=topic.strip()))
            start, end = reply.find("["), reply.rfind("]")
            parsed = json.loads(reply[start:end + 1]) if start != -1 and end > start else []
            extra = [q.strip() for q in parsed if isinstance(q, str) and 2 <= len(q.split()) <= 10]
        except Exception as e:
            print(f"[discover_papers] LLM query expansion unavailable, using keyword windows: {e}")
    if not extra:
        extra = _keyword_queries(topic, n)
    return [q for q in dict.fromkeys(extra) if q.lower() != topic.strip().lower()][:n]


# ---------- orchestration ----------

def _dedupe(papers: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for p in papers:
        if not p.get("title"):
            continue
        keys = {k for k in ((p.get("doi") or "").lower(), _norm(p.get("title")), p.get("openalex_id")) if k}
        if keys & seen:
            continue
        seen |= keys
        out.append(p)
    return out


def _rescore(topic: str, papers: list[dict]) -> None:
    from relevance import score_papers  # lazy: loads the embedding model on first use

    for p, s in zip(papers, score_papers(topic, papers)):
        p["relevance"] = round(float(s), 3)


def _expand_citations(seeds: list[dict]) -> list[dict]:
    """References + citing works of the seeds. Seeds found via Semantic Scholar
    have no OpenAlex id; look them up by DOI first."""
    expanded: list[dict] = []
    for seed in seeds:
        if not seed.get("openalex_id") and seed.get("doi"):
            resolved = lookup_paper(seed["doi"])
            if resolved:
                seed["openalex_id"], seed["_refs"] = resolved.get("openalex_id"), resolved.get("_refs", [])
        if not seed.get("openalex_id"):
            continue
        refs = seed.get("_refs") or []
        if refs:
            found = _openalex_by_ids(refs[:EXPANSION_PER_SEED])
            for p in found:
                p["found_by"] = f"cited by: {seed['title'][:60]}"
            expanded += found
        citing = _openalex_citing(seed["openalex_id"], EXPANSION_PER_SEED)
        for p in citing:
            p["found_by"] = f"cites: {seed['title'][:60]}"
        expanded += citing
    return expanded


def discover_papers_with_queries(
    topic: str, limit: int = 20, expand: bool = True, known_papers: list[str] | None = None, use_llm: bool = False
) -> tuple[list[dict], list[str]]:
    """(papers sorted by relevance, queries/steps used). use_llm: the user agreed
    to send their description to the LLM provider for query expansion."""
    steps = [f"search: {topic.strip()}"]
    want = limit * CANDIDATE_MULTIPLIER if expand else limit
    candidates = _discover_s2(topic, want)
    if candidates is None:
        print("[discover_papers] Semantic Scholar unavailable, using OpenAlex")
        candidates = _discover_openalex(topic, want)
    for p in candidates:
        p["found_by"] = "search"

    seeds: list[dict] = []
    for ref in known_papers or []:
        paper = lookup_paper(ref)
        if paper:
            paper["found_by"] = "added by user"
            seeds.append(paper)
            steps.append(f"known paper: {paper['title'][:60]}")
        else:
            steps.append(f"known paper not found: {ref[:60]}")

    papers = _dedupe([*seeds, *candidates])
    if not expand:
        papers = papers[:limit]
        for p in papers:
            p.pop("_refs", None)
        return papers, steps

    _rescore(topic, papers)
    ranked = sorted(papers, key=lambda p: p["relevance"], reverse=True)
    auto_seeds = [p for p in ranked if p["found_by"] == "search"][:SEED_COUNT]

    # Sub-topic searches: a long project description matches badly as one string.
    feedback = []
    for query in expand_queries(topic, use_llm=use_llm):
        found = _discover_s2(query, FEEDBACK_PER_QUERY)
        if found is None:
            found = _discover_openalex(query, FEEDBACK_PER_QUERY)
        for p in found:
            p["found_by"] = f"search: {query[:60]}"
        feedback += found
        steps.append(f"search: {query}")

    expansion = _expand_citations([*seeds, *auto_seeds])
    if expansion:
        steps.append(f"citation expansion from {len(seeds) + len(auto_seeds)} seed papers: {len(expansion)} candidates")
    if feedback or expansion:
        papers = _dedupe([*ranked, *feedback, *expansion])
        new = [p for p in papers if "relevance" not in p]
        if new:
            _rescore(topic, new)

    for p in papers:
        p.pop("_refs", None)
    kept = [p for p in papers if p["found_by"] == "added by user" or p["relevance"] >= MIN_RELEVANCE]
    kept.sort(key=lambda p: (p["found_by"] == "added by user", p["relevance"]), reverse=True)
    steps.append(f"kept {min(len(kept), limit)} of {len(papers)} candidates with relevance >= {MIN_RELEVANCE}")
    return kept[:limit], steps


def discover_papers(topic: str, limit: int = 10) -> list[dict]:
    """Plain-topic search (no reranking), kept for the CLI pipeline."""
    return discover_papers_with_queries(topic, limit, expand=False)[0]
