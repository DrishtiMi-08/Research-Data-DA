# v0 — Thin Vertical Slice (what was built, why, and with what)

Goal (from `PROJECT_PLAN.md`): prove that **topic → papers → extracted dataset names → links** works end to end, as a single synchronous script, before building any infrastructure. Everything lives in [`v0/`](v0/).

## Build order and reasoning

The plan says to start with Step 2 because dataset extraction is the riskiest assumption. If an LLM can't reliably pull dataset names out of paper text, nothing downstream matters.

| Step | File | What it does | Why it was done this way |
|---|---|---|---|
| 2 (first) | `extract_datasets.py` | Abstract → LLM → JSON list of `{name, quote, is_novel}` | Tested first. The prompt forbids inventing names and only counts datasets the paper *used*. The `quote` field makes every extraction checkable by eye. |
| 3 | `resolve_dataset.py` | Dataset name → Kaggle, HuggingFace, Zenodo, GitHub, in-paper URL → `PUBLIC` / `RESTRICTED` / `NOT_FOUND` | Follows the resolution spec. `NOT_FOUND` deliberately does not guess; it keeps the quote and paper reference so the user decides. |
| 1 | `discover_papers.py` | Topic → Semantic Scholar (fallback OpenAlex) → papers | Search is a commodity, so it is used as a component. OpenAlex is a fallback because Semantic Scholar's free pool often returns 429. |
| 4 | `pipeline.py` | Wires 1 → 2 → 3, prints one table | One paper or dataset failing is logged and skipped so a run still completes. It stops early only when no LLM is reachable. |
| 5 | `api.py` | `POST /search` (FastAPI), synchronous | Left blocking on purpose: the slowness motivates the v1 async rework. |
| — | `llm/` | Provider-agnostic LLM layer with fallback chain | Added after Gemini's free daily quota (20 requests) ran out mid-test. See below. |

## Design decisions worth knowing

- **LLM layer is swappable.** `llm/` defines one `LLMProvider` interface, one file per vendor, and an ordered chain set by `LLM_PROVIDERS` in `.env`. Removing Groq is one env edit. Swapping Gemini for a paid or scalable vendor means adding one file. No other module imports a vendor SDK.
- **Exact matches beat partial matches.** A first version ranked by string similarity and resolved `GLUE` to `LexGLUE`, a different dataset. An exact-name rule now ranks first (`GLUE` → `nyu-mll/glue`).
- **Restricted detection uses real signals**: HuggingFace `gated`/`private` flags and Zenodo `access_right`. It was tested against a real gated HuggingFace dataset and a real restricted Zenodo record.
- **Secrets stay out of git.** `.env` is git-ignored and `.env.example` lists every variable.

## Tech used

Python 3.13 (venv), `google-genai` (Gemini), Groq via plain `requests` (OpenAI-compatible API), `requests`, `python-dotenv`, `kaggle`, FastAPI + uvicorn. External APIs: Semantic Scholar, OpenAlex, Crossref, Kaggle, HuggingFace, Zenodo, GitHub. No queue, cache, or database (v1 scope).

## What testing showed

- **Extraction does not hallucinate.** Three EV/quantum abstracts that name no dataset returned `[]`. A BERT abstract returned exactly GLUE, MultiNLI, SQuAD v1.1 and SQuAD v2.0.
- **Full pipeline runs end to end** on the topic "quantum machine learning EV battery". One run found two dataset mentions: one `PUBLIC` (a GitHub companion repo) and one `NOT_FOUND` (NASA prognostics battery data). Another run, on off-topic materials-science papers, correctly extracted QM9, Materials Project, OQMD and ICSD.
- **`POST /search` works** mechanically.

## Known limitations (carry into v1)

1. **Abstracts rarely name datasets** in this domain. Most abstracts yielded nothing. Full-text and data-availability parsing (v1) is the highest-value improvement.
2. **Search quality varies.** When Semantic Scholar rate-limits, the OpenAlex fallback returned off-topic papers. A free Semantic Scholar API key should fix this.
3. **Crossref returns author names but no emails and no "corresponding author" flag.** Stage 7 must get contacts from paper text or PDFs.
4. **Restricted classification is a small test** (two real cases). A public hit on any source outranks a restricted one.
5. **Resolution confidence is heuristic.** A name match is not proof it is the same dataset. The v0 result table shows no confidence score yet.
6. **Free LLM tiers are tight** (Gemini: 20 requests/day). Caching (v1) would remove repeat calls.
7. **No duplicate collapsing** across papers yet. That is v1 entity resolution.
8. **Rotate the API keys** that were pasted in chat during development (Gemini, Kaggle, Groq).
