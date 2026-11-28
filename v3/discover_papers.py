"""Topic / keywords (+ papers the user already knows) -> relevant papers.

Pipeline (no LLM required):
  1. Search the topic on every configured index (SEARCH_SOURCES: Semantic
     Scholar, OpenAlex, CORE), merge, pulling more candidates than needed.
  2. Look up any papers the user supplied (DOI or title) and add them as seeds.
  3. Score every candidate against the topic with sentence embeddings; keep
     the best as seeds.
  4. Citation expansion: fetch the references and the citing works of the
     seeds (OpenAlex), score those too.
  5. Keep candidates above a minimum relevance; a cross-encoder reorders the
     best RERANK_POOL against the topic and each of its facets (RERANK=off
     to disable). Return the top `limit`.

Paper dicts: {"title", "authors", "year", "doi", "text" (abstract), "url",
"venue", "found_by", "relevance", "openalex_id"}.
"""

import os
import re

from dotenv import load_dotenv

from http_utils import get_with_retry
from ratelimit import wait_turn

load_dotenv()

S2_SEARCH_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,abstract,authors,year,externalIds,venue,url"
S2_MIN_INTERVAL_S = 1.1
OPENALEX_URL = "https://api.openalex.org/works"
OPENALEX_SELECT = "id,title,doi,publication_year,abstract_inverted_index,authorships,primary_location,referenced_works"
CROSSREF_URL = "https://api.crossref.org/works"
CORE_SEARCH_URL = "https://api.core.ac.uk/v3/search/works/"
SOFTWARE_TITLE_RE = re.compile(r"^[\w.-]+/[\w.-]+: ")

CANDIDATE_MULTIPLIER = 3      # search this many times `limit` before reranking
SEED_COUNT = 6                # top candidates whose references/citations we follow
EXPANSION_PER_SEED = 40       # references + citations fetched per seed
FEEDBACK_PER_QUERY = 25       # results fetched per extra sub-topic query
MIN_RELEVANCE = float(os.environ.get("MIN_RELEVANCE", "0.35"))
RERANK_POOL = int(os.environ.get("RERANK_POOL", "150"))  # best embedding matches the cross-encoder reorders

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
    wait_turn("semantic_scholar", S2_MIN_INTERVAL_S)  # the key's terms: at most 1 request/second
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


def _core_paper(w: dict) -> dict:
    doi = (w.get("doi") or "").strip() or None
    links = {link.get("type"): link.get("url") for link in w.get("links") or []}
    journals = w.get("journals") or []
    return {
        "title": (w.get("title") or "").strip() or None,
        "authors": [a.get("name") for a in w.get("authors") or [] if a.get("name")],
        "year": w.get("yearPublished"),
        "doi": doi,
        "text": w.get("abstract") or "",
        "url": f"https://doi.org/{doi}" if doi else (links.get("display") or links.get("reader") or w.get("downloadUrl")),
        "venue": (journals[0].get("title") if journals else None) or (w.get("publisher") or None),
        "openalex_id": None,
    }


def _core_query(query: str) -> str:
    # CORE errors (HTTP 500) on quotes, field prefixes and brackets in a plain
    # search; our queries are keyword lists, so drop that syntax.
    return re.sub(r"\s+", " ", re.sub(r"[\"':()\[\]{}^~*?\\/]", " ", query)).strip()


def _discover_core(query: str, limit: int) -> list[dict]:
    """CORE (core.ac.uk): ~40M open-access papers from repositories. Works
    without a key (about 10 requests per short window); CORE_API_KEY gives a
    larger budget. Never raises: CORE is an extra source, not a required one."""
    headers = {"Authorization": f"Bearer {os.environ['CORE_API_KEY']}"} if os.environ.get("CORE_API_KEY") else {}
    try:
        resp = get_with_retry(CORE_SEARCH_URL, params={"q": _core_query(query), "limit": min(limit, 100)},
                              headers=headers, timeout=40, attempts=2)
    except Exception as e:
        print(f"[discover_papers] CORE unavailable: {type(e).__name__}")
        return []
    if resp.status_code != 200:
        print(f"[discover_papers] CORE {resp.status_code}")
        return []
    papers = []
    for w in resp.json().get("results") or []:
        p = _core_paper(w)
        # Code releases mirrored from GitHub to Zenodo ("owner/repo: v1.0") are not papers.
        if p["title"] and not SOFTWARE_TITLE_RE.match(p["title"]):
            papers.append(p)
    return papers


def search_sources() -> list[str]:
    """Paper indexes queried for every search, in merge order (earlier sources
    win when the same paper is found twice). SEARCH_SOURCES=s2,openalex,core."""
    wanted = [s.strip().lower() for s in os.environ.get("SEARCH_SOURCES", "s2,openalex,core").split(",")]
    return [s for s in dict.fromkeys(wanted) if s in ("s2", "openalex", "core")] or ["s2", "openalex"]


def _search(query: str, limit: int) -> list[dict]:
    """Query every configured index and merge. OpenAlex is also the fallback
    when Semantic Scholar is down even if not listed. Raises SearchUnavailable
    only when nothing at all could be searched."""
    sources = search_sources()
    results: list[dict] = []
    s2_down = True
    if "s2" in sources:
        found = _discover_s2(query, limit)
        s2_down = found is None
        for p in found or []:
            p["source"] = "Semantic Scholar"
        results += found or []
    if "core" in sources:
        for p in (found := _discover_core(query, limit)):
            p["source"] = "CORE"
        results += found
    if "openalex" in sources or s2_down:
        try:
            found = _discover_openalex(query, limit)
        except SearchUnavailable:
            if not results:
                raise
            found = []
        for p in found:
            p["source"] = "OpenAlex"
        results += found
    order = {"Semantic Scholar": 0, "OpenAlex": 1, "CORE": 2}
    results.sort(key=lambda p: order[p["source"]])  # stable: richer records win in _dedupe
    return results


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


# Words describing the research activity, not its subject ("synthesizing X for Y").
META_WORDS = {
    "synthesizing", "synthesising", "developing", "designing", "building", "exploring", "investigating", "leveraging",
    "applying", "implementing", "proposing", "evaluating", "integrating", "combining", "towards", "toward", "novel",
    "new", "approach", "approaches", "framework", "study", "analysis", "using", "based", "via", "project", "research",
}
ABBREVIATIONS = {
    "ev": "electric vehicle", "evs": "electric vehicles", "bms": "battery management system", "qml": "quantum machine learning",
    "ml": "machine learning", "dl": "deep learning", "soh": "state of health", "soc": "state of charge",
    "rul": "remaining useful life", "iot": "internet of things", "li-ion": "lithium-ion",
}
_LINK_RE = re.compile(r"\s(?:for|in|on|within|applied to|towards?)\s", re.IGNORECASE)
_SPLIT_RE = re.compile(r"\s(?:and|with|plus)\s|[,;&/]", re.IGNORECASE)


def _content(phrase: str) -> list[str]:
    return [w for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]*", phrase) if w.lower() not in META_WORDS | STOPWORDS]


def _split_facets(topic: str) -> tuple[list[list[str]], list[str]] | None:
    """("[methods] for [application]") -> (method word lists, application words)."""
    links = list(_LINK_RE.finditer(topic))
    if not links:
        return None
    split = links[-1]
    domain = _content(topic[split.end():])
    methods = [m for part in _SPLIT_RE.split(topic[:split.start()]) if (m := _content(part))]
    return (methods, domain) if domain and methods else None


def topic_facets(topic: str) -> list[str]:
    """One phrase per method, paired with the application ("hardware security EV battery")."""
    split = _split_facets(topic)
    return [f"{' '.join(m)} {' '.join(split[1])}" for m in split[0]] if split else []


def _facet_queries(topic: str, n: int = 6) -> list[str]:
    """LLM-free queries for "[methods] for [application]" descriptions: each
    method paired with the application, then a broader variant (method core +
    the application's head noun) and one with abbreviations spelled out.
    "hybrid quantum machine learning and hardware security for EV battery" ->
    "hybrid quantum machine learning EV battery", "hardware security EV battery",
    "quantum machine learning battery", ... Returns [] if there is no such split."""
    split = _split_facets(topic)
    if split is None:
        return []
    methods, domain = split
    domain_long = " ".join(ABBREVIATIONS.get(w.lower(), w) for w in domain)
    variants = []
    for m in methods:
        core = m[1:] if len(m) >= 4 else m  # "hybrid quantum machine learning" -> "quantum machine learning"
        variants.append([f"{' '.join(m)} {' '.join(domain)}", f"{' '.join(core)} {domain[-1]}", f"{' '.join(core)} {domain_long}"])
    ordered = [v[i] for i in range(3) for v in variants]  # every facet first, then broader forms
    return list(dict.fromkeys(q for q in ordered if len(q.split()) >= 2))[:n]


def expand_queries(topic: str, n: int = 6, use_llm: bool = False) -> list[str]:
    """Extra search queries for the topic. Privacy: the user's description goes
    to an LLM provider only when the user opted in for this search (use_llm)
    and the server allows it (QUERY_EXPANSION != "off"). Local facet queries
    (or keyword windows) are always added. Never includes the topic itself."""
    import json

    extra: list[str] = []
    if use_llm and os.environ.get("QUERY_EXPANSION", "llm").lower() != "off":
        try:
            from llm import generate_with_fallback

            reply = generate_with_fallback(QUERY_PROMPT.format(n=4, topic=topic.strip()))
            start, end = reply.find("["), reply.rfind("]")
            parsed = json.loads(reply[start:end + 1]) if start != -1 and end > start else []
            extra = [q.strip() for q in parsed if isinstance(q, str) and 2 <= len(q.split()) <= 10]
        except Exception as e:
            print(f"[discover_papers] LLM query expansion unavailable, using local queries: {type(e).__name__}")
    local = _facet_queries(topic, n) or _keyword_queries(topic, n)
    limit = n + len(extra)
    return [q for q in dict.fromkeys([*extra, *local]) if q.lower() != topic.strip().lower()][:limit]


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
    topic: str, limit: int = 20, expand: bool = True, known_papers: list[str] | None = None, use_llm: bool = False,
    trace: list | None = None,
) -> tuple[list[dict], list[str]]:
    """(papers sorted by relevance, queries/steps used). use_llm: the user agreed
    to send their description to the LLM provider for query expansion.
    trace: if given, receives every scored candidate (for the benchmark)."""
    steps = [f"search: {topic.strip()}"]
    want = limit * CANDIDATE_MULTIPLIER if expand else limit
    candidates = _search(topic, want)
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
        found = _search(query, FEEDBACK_PER_QUERY)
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
    if trace is not None:
        trace.extend(papers)
    kept =[p for p in papers if p["found_by"] == "added by user" or p["relevance"] >= MIN_RELEVANCE]
    kept.sort(key=lambda p: (p["found_by"] == "added by user", p["relevance"]), reverse=True)
    if os.environ.get("RERANK", "on").lower() != "off":
        kept, note = _rerank(topic, kept)
        if note:
            steps.append(note)
    steps.append(f"kept {min(len(kept), limit)} of {len(papers)} candidates with relevance >= {MIN_RELEVANCE}")
    return kept[:limit], steps


def _rerank(topic: str, ranked: list[dict]) -> tuple[list[dict], str | None]:
    """Reorder the best RERANK_POOL embedding matches with the cross-encoder,
    scored against the topic and each facet. Papers the user added stay first.
    `relevance` (shown to users, used for the threshold) is unchanged. If the
    model can't load, the embedding order is kept."""
    user = [p for p in ranked if p["found_by"] == "added by user"]
    rest = [p for p in ranked if p["found_by"] != "added by user"]
    pool, tail = rest[:RERANK_POOL], rest[RERANK_POOL:]
    if len(pool) < 2:
        return ranked, None
    try:
        from relevance import rerank_scores

        scores = rerank_scores([topic, *topic_facets(topic)], pool)
    except Exception as e:
        print(f"[discover_papers] reranker unavailable, keeping embedding order: {type(e).__name__}")
        return ranked, None
    order = sorted(range(len(pool)), key=lambda i: scores[i], reverse=True)
    return [*user, *(pool[i] for i in order), *tail], f"reranked the top {len(pool)} with a cross-encoder"


def discover_papers(topic: str, limit: int = 10) -> list[dict]:
    """Plain-topic search (no reranking), kept for the CLI pipeline."""
    return discover_papers_with_queries(topic, limit, expand=False)[0]
