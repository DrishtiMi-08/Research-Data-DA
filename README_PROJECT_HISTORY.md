# Research Data Discovery Agent: full project history

This file is the complete record, from the original plan up to the current state: what was planned, how it changed, every error and problem hit along the way (including ones that were fixed quietly and never discussed), what exists now, and the tech used. Each stage also has its own README; this one ties them together.

| File | Covers |
|---|---|
| `PROJECT_PLAN.md` | The original plan (written before any code) |
| `README_v0.md` | v0, the proof of concept |
| `README_v1.md`, `README_v1_fixes.md` | v1, the real backend, and the fixes to its weak spots |
| `README_v2.md`, `README_v2_fixes.md`, `README_v2_github_and_review.md`, `README_v2_papers_tab.md` | v2, permissioned downloads, and the changes made after using it |
| `README_PROJECT_HISTORY.md` | This file |

---

## 1. The initial plan

**Problem (from the capstone):** finding papers on a topic, reading them to work out which datasets they used, and then finding those datasets was slow and fully manual.

**Goal:** type a research topic and get papers → the datasets those papers used → where to get each dataset. Then download the public ones (only with permission), and draft access-request emails for the restricted ones (Gmail drafts only, never sent automatically).

**Core idea of the plan:** paper search is already solved, so reuse existing scholarly APIs for it. The real work is:
1. extracting which datasets a paper used,
2. resolving each dataset name to a real, accessible location,
3. drafting access requests for restricted data.

**Planned versions:**

| Version | Plan |
|---|---|
| v0 | One synchronous script: topic → papers → dataset names (LLM) → links. Prove the idea works. |
| v1 | Better extraction (full text), duplicate merging, real backend (job queue, database, caching, progress). |
| v2 | Permissioned download of public datasets. |
| v3 | Access-request email drafts for restricted datasets (Gmail drafts only). |
| v4 | Polish, deployment, demo. |

**Guardrails from the plan:** Gmail drafts only, never send; no download without explicit permission; show uncertainty instead of faking confidence; secrets never in git.

**Capstone topic used for testing throughout:** "synthesizing hybrid quantum machine learning and hardware security for EV battery".

---

## 2. How it progressed

### v0: proof of concept (`v0/`)

Built in the order the plan asked: **extraction first**, because it was the riskiest assumption.

1. **Dataset extraction** (`extract_datasets.py`). Abstract → LLM → JSON list of `{name, quote, is_novel}`. The prompt forbids inventing names; the `quote` makes every result checkable.
   - Tested on 3 abstracts from you: all returned `[]`, which was correct, since none names a dataset.
   - Positive control (the BERT abstract): returned exactly GLUE, MultiNLI, SQuAD v1.1 and SQuAD v2.0, and did not list BERT itself.
2. **Dataset resolution** (`resolve_dataset.py`). Name → search sources → link. First a naive version (HuggingFace + Zenodo). Then your full spec: Kaggle, HuggingFace, Zenodo, GitHub, and URLs in the paper, with three outcomes (PUBLIC / RESTRICTED / NOT_FOUND) and Crossref author lookup.
3. **Paper discovery** (`discover_papers.py`). Semantic Scholar, with OpenAlex as a fallback.
4. **Pipeline** (`pipeline.py`). Wires the three together and prints one table.
5. **API** (`api.py`). One synchronous `POST /search` endpoint.
6. **Swappable LLM layer** (`llm/`). Added when the Gemini free quota ran out: one interface, one file per provider, and a fallback order set in `.env` (Gemini, then Groq). You asked for it to be easy to remove or swap for a scalable provider.

### v1: real backend (`v1/`)

1. **Full text.** Find an open-access PDF, parse it, and keep only the data-availability section and dataset-related sentences.
2. **Duplicate merging** (`dedup.py`). Merges name variants of the same dataset ("OQMD" / "Open Quantum Materials Database (OQMD)"), deliberately conservatively.
3. **Backend.** Celery + Redis workers process papers in parallel. PostgreSQL stores jobs, a dataset registry (each dataset resolved once and reused), mentions and caches. Alembic manages the schema. Everything runs in Docker Compose.
4. **Result:** a 6-paper search went from 30+ minutes (v0) to about 60 seconds, and a repeat search reused everything from the cache.
5. **Fixing all weak spots** (when you asked to "fix all the weak spots and errors"):
   - re3data added as a source (gives real open/restricted information).
   - Resolution retries aliases, simplified names and acronyms.
   - Generic phrases like "a dataset of 706 compounds" are filtered out.
   - A failed extraction raises an error instead of being cached as "no datasets".
   - Caches for paper search and full text.
   - Rate limits shared across workers through Redis, and retry with backoff on every API call.
   - API-key authentication, live progress stream (SSE), no default database password.
   - The first automated test suite (35 tests).

### v2: permissioned download (`v2/`)

1. **The permission gate:** preview (metadata only) → you review → explicit confirm with a terms checkbox → the worker downloads. The worker independently refuses anything not confirmed in the last hour; this is enforced in the database, not just in the API.
2. **Downloaders** for HuggingFace, Kaggle and Zenodo. GitHub was added after you pointed out it was missing.
3. **Safety:** size limit, disk-space check, protection against file names escaping the download folder, checksum check (Zenodo), safe zip extraction (GitHub), deletion of partial downloads.
4. **Browser UI** at `http://localhost:8000/ui`.
5. **After you used it:**
   - richer review step (real file totals, file types, owner, popularity, licence, warnings);
   - search by keywords from the page;
   - a **Research papers** tab before the Datasets tab, as you described the flow;
   - LLM query expansion and up to 50 papers per search;
   - arXiv fallback for full text;
   - rows pointing to the same dataset merged.
6. **Final real run on your topic:** 20 papers read, 0 failures, about 2 minutes, 3 datasets (NASA battery from 2 papers, CIFAR-10, ImageNet). Test suite: 83 tests passing.

### v3 and later: not started

v3 (access-request drafts) was agreed as next, but you asked for this history first. v3 needs Google Cloud OAuth credentials only at the very end.

---

## 3. Every error and problem, and how it was handled

Grouped by area. "Not discussed" marks issues that were fixed silently during the work and never brought up in chat.

### LLM providers and quotas

| Problem | Cause | Fix |
|---|---|---|
| `404 NOT_FOUND` for `gemini-2.0-flash` | Google retired the model | Switched to `gemini-3.6-flash`, the model the error message named |
| `503 UNAVAILABLE` on the first calls of each run | Gemini overloaded; bursts of calls | Retry with backoff (1s, 2s, 4s); later the fallback provider takes over |
| `429 RESOURCE_EXHAUSTED` | Gemini free tier: 20 requests/day, later also 5/minute | Groq added as fallback; shared per-minute budget so parallel workers skip Gemini instead of all hitting 429 |
| Groq returned `404 model_not_found` | `llama-3.3-70b-versatile` retired | Listed Groq's live models; default is now `openai/gpt-oss-120b` (configurable) |
| Pipeline kept calling the LLM for every paper after the quota ran out | No early stop | Stops early when no provider is available; in v2 a paper waits and retries for a few minutes instead of failing |
| "Direct use of automatic function calling (AFC)..." warning on every Gemini call (not discussed) | Noisy SDK warning | Filtered from test output; harmless, still printed by the worker |
| An unparseable LLM reply was treated as "no datasets" and cached (not discussed) | Parse failure returned `[]` | Retry once, then raise an error; nothing is cached |
| Changing the extraction prompt would have kept serving old cached results (not discussed) | Cache keyed on text only | Cache key now includes the prompt |

### Paper discovery

| Problem | Cause | Fix |
|---|---|---|
| Semantic Scholar `429` almost every run | Unauthenticated shared pool | Automatic fallback to OpenAlex (still recommended: a free Semantic Scholar API key) |
| OpenAlex returned materials-science reviews for an EV battery topic | Its plain search drifts | Require the query's words in title/abstract; then LLM query expansion + merging in v2 |
| Only one dataset found for your topic | Test runs used just 6 papers | Search from the UI with 10–50 papers and several sub-queries |
| Some expanded queries drift off topic (open) | Broad sub-queries such as "hybrid quantum-classical neural networks" | Not fixed; about 8 of 20 papers were squarely on topic in the last run |

### Extraction

| Problem | Cause | Fix |
|---|---|---|
| Your abstracts returned no datasets | They genuinely name none, and were truncated | Full-text extraction in v1 |
| Generic phrases extracted ("a dataset of 706 compounds") | LLM over-extracts | Filter for determiner + no proper noun |
| "NASA B0005 and B0006 battery datasets" split into two rows, both NOT_FOUND | LLM split by cell ID; simplification then dropped "battery" | Prompt rule to keep IDs together; resolution rebuilds a query from the paper's quote |
| "Pearsonâs crystal data" looked garbled | **Not a bug**: the stored bytes were correct; PowerShell displayed UTF-8 wrongly | No change needed |

### Full text and PDFs

| Problem | Cause | Fix |
|---|---|---|
| Publisher PDFs `403 Forbidden` (Wiley, ScienceDirect, MDPI) | Bot blocking | Try every open-access copy, browser User-Agent, then arXiv by exact title. MDPI still blocks |
| Hundreds of "fontTools is required..." warnings flooded the log (not discussed) | pypdf font warnings | Silenced the pypdf logger; installed fonttools |
| Most papers are still abstract-only (open) | Paywalls, no preprint | Not fixed; 14 of 20 papers in the last run |

### Resolution (finding where a dataset lives)

| Problem | Cause | Fix |
|---|---|---|
| SQuAD resolved to Portuguese/Spanish forks | HuggingFace search ranking | Kaggle added, which returned the right mirrors |
| GLUE resolved to LexGLUE (a different dataset) | Short partial matches scored higher | Exact name matches always rank first |
| Always returned a "best" match, even an unrelated one | No minimum quality | Similarity threshold; otherwise NOT_FOUND |
| Almost everything NOT_FOUND in v1 | Curated scientific databases aren't on Kaggle/HF | re3data added (ICSD → RESTRICTED, Materials Project → PUBLIC) |
| A GitHub repo with a similar name could override a curated "restricted" source | Ranking flaw, **found by a unit test** | Only the strongest evidence tier decides the status |
| "the QM9 dataset" not merged with "QM9" | Leading "the" not stripped, **found by a unit test** | Fixed in normalization |
| Over-specific names found nothing ("NASA B0005 and B0006 battery datasets") | Search engines need lean queries | Query simplification |
| Crossref gives no author emails or "corresponding author" flag (open) | Crossref's data | Contacts come from emails and phrases in the paper text instead; stated in output |
| OQMD still NOT_FOUND (open) | No free source indexes it | Not fixed |
| ImageNet resolved to a GitHub repo that is code (open) | Real ImageNet needs registration | The download review now flags code-only repositories |
| Zenodo read timeout | Slow server | Retry with backoff; a failing source never stops the others |

### Downloads (v2)

| Problem | Cause | Fix |
|---|---|---|
| Kaggle preview said 27.9 MB, real size 586 MB, **found by the live test** | File list paginated and truncated | Use Kaggle's archive size and flag the total as a lower bound; later list up to 20,000 files (true count: 7,575) |
| `dataset_view` doesn't exist in the Kaggle client (not discussed) | API differs from docs | Read size, licence and stats from the dataset listing instead |
| HuggingFace downloads left `.cache` folders (not discussed) | Hub bookkeeping files | Deleted after download |
| "559 MB of 228 MB" in the UI | Compressed estimate vs real unzipped size | Total updated to the real size; UI says "559 MB downloaded" |
| Download looked missing from your PC | UI showed the container path `/data/downloads/...` | UI shows the location on your machine; files were in `v2\downloads` all along |
| Two identical NASA copies | Confirmed twice (by design, each confirm is a separate download) | Duplicate deleted at your request |
| GitHub left out of downloads | **My decision, made without asking; wrong** | GitHub downloader added |
| GitHub `403` during the live test | Unauthenticated limit (60 calls/hour) used up | Downloads use `codeload.github.com` (no quota); clear error message with reset time |

### Backend and infrastructure

| Problem | Cause | Fix |
|---|---|---|
| A 6-paper v0 run took 30+ minutes | Everything sequential | Celery workers in parallel (v1) |
| Background test output stayed empty for many minutes (not discussed) | Python buffers output when redirected | Unbuffered runs (`-u`), and timing each step on its own to find the slow part |
| Waited too long on stalled background runs, then a stale wakeup message arrived after the work was done (not discussed) | My polling approach | Stopped the runs, timed components individually, reran smaller tests |
| Alembic `ModuleNotFoundError: No module named 'db'` | App folder not on Alembic's import path | `prepend_sys_path = .` in `alembic.ini` |
| `ast.parse` failed on `api.py` with an invisible character (not discussed) | PowerShell's `-Encoding utf8` writes a byte-order mark | Stripped it from 10 files; later edits written without it |
| Several inline PowerShell commands failed or were blocked (not discussed) | Quoting errors and the tool's protected-path checks | Moved code into script files; deleted folders by name instead of wildcards |
| Text replacements silently missed (not discussed) | Windows line endings vs the pattern | Re-applied with the edit tool and verified |
| `git` not found in PowerShell (not discussed) | Git isn't on PATH | Not fixed; **nothing has been committed yet** |
| Compose comments in `v2` still said `v1/.env` (not discussed) | Copied from v1 | Fixed |
| Celery warns it runs as root (not discussed, open) | Default container user | Not fixed; fine for local use |
| `failed to connect to the docker API` | Docker Desktop wasn't running | Start Docker Desktop first; optionally enable "start on sign-in" |

### Security and secrets

| Issue | Handling |
|---|---|
| Gemini, Kaggle and Groq keys were pasted in chat | Stored only in git-ignored `.env` files. **Rotate all three keys.** |
| Database password and API key | Generated randomly into `v2/.env`; never shown in chat |
| Untrusted text from papers and APIs shown in the UI | Rendered as plain text, `https://` links only, strict Content-Security-Policy |
| Untrusted archives and file names | Path-escape checks, symlinks skipped, zip-bomb limits, host allow-lists |

---

## 4. What exists now

```
Research-Data-DA/
├── PROJECT_PLAN.md, README*.md     plan and documentation
├── v0/   proof of concept (synchronous script + one endpoint)
├── v1/   real backend: Celery, Redis, Postgres, caching, tests
└── v2/   current version: v1 + permissioned downloads + browser UI
    ├── api.py               REST API and the UI routes
    ├── tasks.py             background workers (search, papers, downloads)
    ├── discover_papers.py   paper search + LLM query expansion
    ├── fulltext.py, sections.py   PDFs and dataset-relevant passages
    ├── extract_datasets.py  LLM extraction
    ├── dedup.py, registry.py      duplicate merging, dataset registry, caches
    ├── resolve_dataset.py   finding where each dataset lives
    ├── gate.py, download_service.py, downloaders/   permission gate and downloads
    ├── llm/                 swappable LLM providers
    ├── ui/                  browser page
    ├── alembic/             4 database migrations
    ├── tests/               83 automated tests
    └── downloads/           your downloaded data (NASA battery dataset, 559 MB)
```

**How to run v2:**

1. Start **Docker Desktop**.
2. In `v2`, run `docker compose up -d`.
3. Open `http://localhost:8000/ui` and paste the `API_KEY` from `v2\.env`.

**API endpoints (v2):**

| Endpoint | Purpose |
|---|---|
| `POST /search` | Start a search |
| `GET /jobs/{id}`, `/jobs/{id}/events` | Status and live progress |
| `GET /jobs/{id}/papers` | Papers found |
| `GET /jobs/{id}/results` | Datasets found |
| `POST /downloads/preview` | Preview a download (metadata only) |
| `POST /downloads/confirm` | Confirm downloads |
| `GET /downloads`, `GET /downloads/{id}`, `POST /downloads/{id}/cancel` | Download status and cancelling |
| `GET /health` | Health check (no key needed) |

---

## 5. Tech stack

| Area | Used |
|---|---|
| Language | Python 3.13 locally, 3.12 in containers; plain HTML/CSS/JavaScript for the UI |
| API | FastAPI, Uvicorn, Pydantic |
| Background jobs | Celery with Redis 7 as broker; Redis also holds the shared rate limits |
| Database | PostgreSQL 16, SQLAlchemy 2.0, psycopg 3, Alembic migrations |
| LLMs | Google Gemini (`google-genai`), Groq (`openai/gpt-oss-120b`), behind a provider interface |
| Paper search | Semantic Scholar API, OpenAlex API |
| Full text | OpenAlex open-access locations, arXiv API, `pypdf` + `fonttools` |
| Dataset sources | Kaggle (`kaggle` client), HuggingFace (API + `huggingface_hub`), Zenodo API, GitHub API + codeload, re3data API |
| Author metadata | Crossref API |
| Containers | Docker, Docker Compose (api, worker, postgres, redis) |
| Testing | pytest (83 tests), plus live check scripts (`smoke_test.py`, `download_smoke.py`, `search_check.py`) |
| Other | `requests`, `python-dotenv` |

---

## 6. Open items

1. **Coverage:** most papers are read from the abstract only, and some search results drift off topic. A box for adding papers you already know about would help, as would comparing the tool against the papers and datasets you found by hand.
2. **Browser check:** the latest UI changes (papers tab, review layout) haven't been checked by me in a browser.
3. **Rotate keys:** the Gemini, Kaggle and Groq keys that were pasted in chat.
4. **Git:** nothing has been committed, and `git` isn't on PATH in PowerShell.
5. **Next version:** v3, access-request drafts for restricted datasets. Contact finding, drafting and review need no setup. Gmail drafts need a Google Cloud OAuth client (`credentials.json`) at the end.
