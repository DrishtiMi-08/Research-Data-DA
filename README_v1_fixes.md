# v1 fixes — closing out the v1 limitations list

`README_v1.md` ended with a list of known weak spots. This file records what was done about each one, why, and what is still open. Code is in [`v1/`](v1/). `README_v1.md` is left as originally written, except that one item in it (the "garbled name") turned out not to be a real bug (see below).

## Fixed

| Weak spot (from README_v1) | Fix | Where |
|---|---|---|
| Resolution returned `NOT_FOUND` for almost everything | Added **re3data** (a registry of research databases with open/restricted/closed access metadata). ICSD now resolves to `RESTRICTED` (fee required) with its real URL; Materials Project to `PUBLIC`. Added **query simplification** (search engines return nothing for over-specific names): "NASA B0005 and B0006 battery datasets" now resolves through "NASA battery dataset" to a public Kaggle dataset. | `resolve_dataset.py` |
| Name variant used as the query changed the result | Resolution tries the primary name, then every alias, then simplified forms, then bare acronyms last (acronyms match unrelated repos). Registry re-resolves a `NOT_FOUND` dataset when a new alias appears, and after 7 days. | `resolve_dataset.py`, `registry.py` |
| A weak public hit could override stronger evidence | Only the strongest evidence tier decides status: a curated source (re3data/HF/Kaggle/Zenodo) saying "restricted" is no longer overridden by a GitHub repo with a similar name. Found by a unit test. | `resolve_dataset.py` |
| Generic phrases extracted as datasets ("a dataset of 706 compounds") | `is_generic_name` filter: leading determiner and no capitalised word after it ("the Penn Treebank" is kept). | `extract_datasets.py` |
| Failed extraction cached as "no datasets" | `extract_datasets` retries once, then **raises** `ExtractionParseError` instead of returning `[]`, so nothing is cached and the paper is marked failed. | `extract_datasets.py`, `registry.py`, `tasks.py` |
| Extracted `url` / `access_note` unused | Passed into resolution: a reachable URL becomes a `paper_url` candidate; a restrictive note ("upon request", "data use agreement", ...) makes the dataset `RESTRICTED` even when no source page is found. | `resolve_dataset.py` |
| Contact info tied to the first paper that resolved a dataset | Contact leads (Crossref authors, emails/phrases in the paper text) are now stored **per mention** for non-public datasets, and computed from abstract + data-availability passages, where emails usually are. | `models.py` (`Mention.contact`), `tasks.py` |
| Only extraction was cached | Added caches for **full-text passages** (per DOI; short TTL for misses) and **paper discovery** (per topic+limit, 24h). A repeat job now skips the rate-limited scholarly APIs. | `registry.py`, new tables |
| Discovery quality when Semantic Scholar rate-limits | OpenAlex fallback now requires the topic's words in title/abstract (was plain `search`, which drifted to generic reviews). | `discover_papers.py` |
| Publisher PDFs returning 403 | Tries every open-access location OpenAlex lists (repository, arXiv, PMC copies), with a browser User-Agent. | `fulltext.py` |
| Gemini 5 requests/min hit by parallel workers | **Redis-backed per-minute budget** shared across workers; an exhausted provider is skipped so the chain falls to the next instead of wasting a 429. Same mechanism budgets GitHub search. | `ratelimit.py`, `llm/__init__.py` |
| No retry/backoff on the free APIs | Shared `get_with_retry` (honours `Retry-After`, retries 429/5xx and network errors) used by every external GET. | `http_utils.py` |
| Not production-hardened | **API-key auth** (`X-API-Key`, constant-time compare; `/health` open); Postgres password has **no default** (compose refuses to start without one); **SSE** progress at `GET /jobs/{id}/events`; input length limits. | `api.py`, `docker-compose.yml` |
| No tests | **35 pytest tests** (dedup, generic filter, parse failures, section extraction, rate limiter, retry, resolution rules). Two of them found real bugs while being written (leading "the" not stripped in dedup; the ranking flaw above). | `v1/tests/` |

## Not a bug

"Pearsonâs crystal data" in `README_v1.md` looked like a PDF text-encoding problem. The database bytes are correct UTF-8 (`e2 80 99`, a normal "’"); PowerShell 5.1 mis-decoded the JSON when displaying it. No code change needed.

## Verified on the running stack

- Auth: 401 without the key, `/health` open.
- End-to-end job with SSE progress: 6/6 papers, 0 failed.
- The NASA battery dataset went `NOT_FOUND` -> `PUBLIC` after query simplification.
- A repeat job returned almost instantly (discovery + extraction + resolution cached).

## Still open (honest list)

1. **Some real datasets are not in any free source.** OQMD (a public database at oqmd.org) is still `NOT_FOUND`: Kaggle, HuggingFace, Zenodo, re3data and GitHub don't index it under a similar name. A Wikidata "official website" lookup would likely catch it, but it can't distinguish open from restricted, so it was left out rather than guessed.
2. **Full text is often unreachable.** In the test topic, 0 of 11 papers had readable open-access full text (many are 2025-26 IEEE papers; MDPI blocks downloads with a 403 even with a browser User-Agent). Abstract-only extraction finds few datasets in this domain.
3. **Crossref still has no author emails or corresponding-author flag.** Contact leads are names/affiliations plus whatever emails appear in the abstract and data-availability text.
4. **Query simplification can over-match.** "NASA B0005 and B0006 battery datasets" resolves to the whole NASA battery collection, which contains those cells. `matched_query` is stored in the resolution so a human can see which query matched, but there is no confidence score yet.
5. **Rate limiter uses fixed one-minute windows**, so a burst across a window boundary can briefly exceed the budget; real 429s are still handled by the chain.
6. **No systematic quality evaluation.** Results were checked by hand on a handful of datasets, not against a labelled set.
7. **Semantic Scholar is still often rate-limited** without an API key; get a free one and set `SEMANTIC_SCHOLAR_API_KEY`.
8. **Rotate the keys** pasted in chat (Gemini, Kaggle, Groq). New local secrets (`POSTGRES_PASSWORD`, `API_KEY`) were generated into the git-ignored `v1/.env`.

## Running the checks

```
cd v1
pip install -r requirements-dev.txt
python -m pytest tests -q            # 35 tests, no network needed
docker compose up --build -d
python smoke_test.py "your topic" 6  # submits a job, streams progress, prints results
python debug_sources.py "dataset name"   # raw per-source candidates and scores
```
