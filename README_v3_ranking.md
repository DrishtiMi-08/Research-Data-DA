# v3 — Ranking fix (cross-encoder reranker) + a worker import bug

This step follows `README_v3_search_sources.md`. After the query fix, your papers were being
*found* but *ranked out* of the top 30. This step fixes the ranking. While testing it, I found and
fixed a bug that made searches crash inside the Docker worker.

## The ranking problem
- Every candidate was ranked by one number: embedding similarity to the **whole** topic.
- With a broad project ("hybrid quantum ML **and hardware security** for EV battery"), a paper that matches only
  one part (quantum ML for batteries) scores lower than vaguer papers that touch every word.
- Sivakumar's anomaly-detection paper was retrieved but ranked #73–#110.

## What I tried (offline, same 618 candidates, top 30)

| Variant | Your papers in top 30 | Ranks |
|---|---|---|
| Embedding vs whole topic (before) | 3 | 7, 12, 25, 78 |
| Embedding, best of topic and each facet | 2 | 6, 10, 31, 110 |
| Embedding, mean of topic and best facet | 3 | 6, 9, 22, 80 |
| Cross-encoder vs topic | 3 | 1, 4, 6, 45 |
| **Cross-encoder, best of topic and each facet (chosen)** | **4** | **2, 4, 5, 24** |

A cross-encoder reads the query and the paper **together**, which judges relevance much better than
comparing two separate embeddings. It's too slow to run on all ~600 candidates, so it reorders only the
best 150. Each paper gets its best score over the topic and each of its facets, so a paper only has to
match one part of a broad project.

## Alternatives considered

| Option | Quality | Speed (CPU) | Privacy / cost |
|---|---|---|---|
| **`cross-encoder/ms-marco-MiniLM-L-6-v2` (chosen)** | 4/4 of the papers search finds land in the top 30 | ~30 s per search (150 papers × 3 queries); ~80 s model load once per worker | runs locally, free, sends nothing out |
| BGE reranker base (278M) | probably slightly better | 3–4× slower: tight on the free Oracle VM | local, free |
| LLM reranking (Gemini/Groq) | good | uses up free-tier rate limits | sends paper text **and your topic** to Google/Groq |
| Facet-aware embedding only | no gain | instant | local |

Settings:
- `RERANK=off` turns the reranker off.
- `RERANK_POOL` (default 150) is how many candidates it reorders.
- `RERANK_MODEL` swaps the model.

If the model can't load, the search falls back to the embedding order. The displayed relevance
score is unchanged; only the order changes.

## End-to-end results (real APIs, with your Semantic Scholar + CORE keys)

| | Before this step | After |
|---|---|---|
| Indexed papers found (of 4) | 2 | **3** |
| All papers found (of 6) | 3 | **4** |
| Ranks of your papers | #8, #13 | **#1, #3, #4, #18** |
| Search time | 3–5 min | ~6 min (network dominates; the reranker adds ~30 s) |

Still missed:
- **Valizadeh review**: a general "ML in Li-ion batteries" review. No query mentions it without
  quantum or security terms, so it's never retrieved. It's arguably the least on-topic of the six.
- **JIMAT paper**: not in any index; use "papers you know" or upload it.

## Bug found and fixed: searches crashed inside the Docker worker
- **Symptom:** in your dev database, 3 searches had failed with
  `paper discovery failed: No module named 'relevance'`.
- **Cause:** Celery puts the app folder on Python's import path only while it loads `tasks.py`. Modules
  imported later inside a task (the embedding scorer is imported lazily, so the model loads only when
  needed) then couldn't be found.
- **Why the tests missed it:** the benchmark runs outside Docker, and the browser tests only check that a
  search *starts*.
- **Fix:** `ENV PYTHONPATH=/app` in the Dockerfile.
- **Verified by:**
  - the new start-up model warm-up, which now succeeds in all 4 worker processes
  - a real search through the API and worker (see below)

## Bug found and fixed: a Docker search ran at 1000%+ CPU without finishing
- **Symptom:** the first real search through Docker after the import fix sat in "discovering" for over 30 minutes,
  with the worker at ~1100% CPU.
- **Cause:** my first model warm-up loaded the models in a **background thread**, and the search then used
  them from the **main thread**. PyTorch then runs two OpenMP thread pools per process (14 threads each on this
  14-core laptop), and they spin against each other.
- **Fixes:**
  - The warm-up now runs in each worker process's main thread. Celery's start-up allowance was raised from 4 s
    to 300 s to fit it.
  - Each process gets a fair share of the CPU: `cores / WORKER_CONCURRENCY` torch threads (`TORCH_THREADS`
    overrides).
  - The tokenizer's own thread pool is off.
  - Worker concurrency is now one setting (`WORKER_CONCURRENCY`, default 4).
- **Verified:** models load in ~25 s at start, the idle worker sits at ~0% CPU, and a full search (discovery,
  rerank, then reading 10 papers with dataset extraction) completed inside Docker. The papers took 12–48 s
  each, about 1½ minutes of work in total. The job's timestamps span hours only because the laptop slept
  during the run.

## Bug found and fixed: a dropped Gemini connection failed the paper
- **Symptom:** in that run, one paper failed with `RemoteProtocolError` (Gemini closed the connection).
- **Cause:** network-level errors weren't treated as "provider unavailable", so the paper failed instead of
  retrying or falling back to Groq.
- **Fix:** Gemini now retries network errors with backoff (1, 2, 4 s), then hands over to Groq, which
  already handled them.
- **Tests:** two new tests in `test_llm_network.py`.

## Also added
- **Model warm-up:** each worker process loads the embedding model and the reranker in the
  background at start, so the first search after a restart doesn't wait ~1–2 minutes.
- **`--dump`** option on the benchmark: it saves all scored candidates, so ranking ideas can be
  compared offline in seconds instead of re-searching each time.

## Tests
`pytest`: **144 passed**. New tests:
- Gemini network-error retry and fallback to Groq
- the rerank reorders its pool, keeps papers you added first, and doesn't touch candidates beyond the pool
- it falls back when the model fails
- `RERANK=off` turns it off
