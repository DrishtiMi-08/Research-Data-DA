# v3, slice 1: benchmark, relevance, and getting the papers the search can't find

v3 is the "personal, up to ~10 users" product. Slice 1 attacks the problem you reported: the papers returned were mostly off-topic, and the papers you actually used were missing. Code is in [`v3/`](v3/) (a copy of v2 plus the changes below; v0–v2 untouched).

## The benchmark (your six papers)

`v3/benchmark/papers.json` holds the six papers you sent, which datasets each really used, and whether search engines index it at all. `v3/benchmark/run_benchmark.py` runs the discovery code against the capstone topic and reports which of them come back. Every later change is judged against it.

| Paper | Datasets used | Indexed by search engines? |
|---|---|---|
| Mutua & de Fréin, Appl. Sci. 2025 (MDPI) | NASA PCoE **and CALCE** (CALCE only in the body) | yes |
| Anggita & Akrom, JIMAT 2025 | MIT Battery Degradation Dataset | **no** (OpenAlex has the DOI record but no searchable text) |
| Mutua & de Fréin, SAML-25 workshop | NASA PCoE | **no** |
| Mutua & de Fréin, UPEC 2025 (IEEE) | none (synthetic) | yes |
| Valizadeh & Amirhosseini, SN Comput. Sci. 2024 | none (review) | yes |
| Sivakumar et al., ICEPE 2025 (IEEE) | none (own hardware) | yes |

So search can at best find 4 of 6; the other two need the known-paper box or a PDF upload.

## What changed, and why

| Change | Why |
|---|---|
| **Embedding reranker** (`relevance.py`): every candidate's title+abstract and your project description are embedded with a small sentence-embedding model on CPU; cosine similarity is the relevance score; candidates under a cutoff are dropped. | Deterministic, free, no API, same answer every run. Replaces "take whatever the search engine returns in its order". |
| **Citation expansion**: the references and the citing works of the best hits (and of your known papers) are fetched from OpenAlex and scored too. | This is how researchers actually find related work; the Mutua & de Fréin papers cite each other. |
| **Sub-topic queries**: an LLM writes 4 short queries from the description (one call per search, cached); without an LLM, keyword windows over the description are used. | A long description searched as one string matches badly. (A first attempt that built queries from the top hits' titles made recall *worse*, 1/4 vs 2/4, and was removed.) |
| **Known-paper box**: DOIs, doi.org links or titles typed at search time (or added to a running job) are looked up (OpenAlex, then Crossref), always kept, and used as seeds for citation expansion. | Only way to reach papers like the JIMAT one that search can't surface. |
| **PDF upload**: a PDF is read in full, its DOI (including arXiv IDs) and title are guessed from the first page, metadata is completed from OpenAlex when the DOI is known, and datasets are extracted from the whole text. Size cap, PDF signature check, server-chosen file names. | Publishers like MDPI block automated downloads (both PDF and HTML return 403), so the only way to read their full text is the copy you already have. CALCE is only findable this way. |
| **OpenAlex budget handling**: keyless OpenAlex requests now count against a small daily budget shared by everyone on your network's IP; the code detects "budget exhausted" and fails fast with a message instead of retrying for minutes. Supports `OPENALEX_API_KEY` and the polite pool. | Found the hard way: the budget ran out mid-benchmark. |

## Measured

- Plain topic search (no reranking): **0 of 4** indexed papers found; results were generic reviews.
- Rerank + citation expansion: **2 of 4** found (Appl. Sci. #6, ICEPE #22 of 30); the whole list became quantum-ML / battery / security papers.
- Rerank + citation expansion + sub-topic queries: **not yet measurable**; the OpenAlex budget ran out. Rerun once a key is in `.env`.
- Live, on the Docker stack: adding the UPEC paper by DOI worked; uploading an arXiv PDF worked end to end (full text read, QM9 and MP-crystals extracted, the figshare link taken from the paper's own text, both resolved PUBLIC).
- 94 automated tests pass (new: dedupe, DOI/title lookup, orchestration with faked network and embeddings, upload validation, PDF metadata guessing).

## Honest limits

- Dead ends tried: MDPI HTML pages (403 like the PDFs), CORE (placeholder full text, 10 requests/minute), pseudo-relevance feedback (hurt recall).
- The relevance score is a similarity between short texts; a true hit with an abstract phrased very differently from your description scores low (ICEPE ranked #22).
- A search now takes 1–2 minutes (several hundred candidates embedded and fetched) and far more API calls than before; the shared keyless OpenAlex budget can't sustain it. Keys are required for real use.
- Guessed PDF titles are a fallback; when the DOI is found, OpenAlex supplies the real metadata.
- The browser UI changes (known-papers box, add/upload controls) are wired and syntax-checked but not clicked through by me.

## Needs from you

- `OPENALEX_API_KEY` (free) and `SEMANTIC_SCHOLAR_API_KEY` (free) in `v3/.env`, then `python benchmark/run_benchmark.py` for the final numbers.
- Drop your six PDFs into `v3/uploads/benchmark/` if you want the dataset-recall half of the benchmark (NASA / CALCE / MIT) measured automatically; the script for that is the next step.
