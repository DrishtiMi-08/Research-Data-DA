# v3 — Search sources & query fix (between slice 4 and slice 5)

Why this step: the benchmark found **0 of your 4 indexed papers**. You asked why we don't search
Google Scholar. The answer (below) led to adding CORE, and the benchmark diagnosis showed the
real problem was **the search queries**, not the number of sources.

## Why not Google Scholar
Google Scholar has no API, and its terms forbid automated access; it blocks scripted requests with CAPTCHAs.
Paid scrapers (e.g. SerpAPI, ~$75/month) work around this, but they break the free-hosting plan and
still violate the terms. The legal, free alternatives cover the same publishers: Nature, ScienceDirect,
IEEE, Springer and MDPI are all indexed by OpenAlex and Semantic Scholar. CORE adds open-access
repositories (theses, preprints, institutional copies).

## What changed
1. **Every search now queries all sources and merges them.**
   - Before: Semantic Scholar was used, with OpenAlex only as a fallback (the earlier README said "both";
     that was wrong).
   - Now: Semantic Scholar + OpenAlex + **CORE**.
   - Duplicates are merged, and the richest record wins.
   - If one source is down or out of budget, the others still answer.
   - Configure with `SEARCH_SOURCES=s2,openalex,core`. The search cache key includes the source list.
2. **CORE integration** (`api.core.ac.uk/v3/search/works`):
   - Works without a key (about 10 requests per short window); `CORE_API_KEY` raises the limit.
   - Quotes and field syntax are stripped from queries, because CORE returns HTTP 500 on them.
   - Code releases mirrored from GitHub to Zenodo (`owner/repo: v1.0`) are dropped.
   - A CORE failure never fails the search.
3. **Facet queries replace keyword windows.**
   - "*X* and *Y* for *Z*" becomes "X Z", "Y Z", then broader forms ("quantum machine learning battery")
     and forms with abbreviations spelled out ("electric vehicle").
   - Words describing the research activity ("synthesizing", "novel", "framework") are dropped.
   - With the AI opt-in, the AI's queries come first and the local ones are kept after them.
4. **Semantic Scholar key + 1 request/second spacing**, shared across worker processes through Redis.
   This is what the key's terms require.
5. **Benchmark diagnosis**: for each missed paper, the benchmark now says whether it was *never
   retrieved* (a query problem) or *retrieved but ranked out* (a ranking problem), and which source found it.
6. **Benchmark answer key**: your two extra PDFs were added for the dataset half only.
   - EnerNet: CALCE + NASA.
   - Severson 2019: the MIT dataset.
   - `s66.pdf` is a scanned image with no text layer, so it can't be read without OCR.

## Results (topic: "synthesizing hybrid quantum machine learning and hardware security for EV battery", top 30)

| | Before | After, no AI | After, AI opt-in |
|---|---|---|---|
| Indexed papers found (of 4) | 0 | **2** | 2 |
| All papers found (of 6) | 0 | **3** | 2 |
| Candidates examined | 483 | 656 | 777 |

- **CORE** found "QML for Battery Health and Thermal Risk" (#8). Before this step, the benchmark had marked
  that paper as not findable by any search engine.
- **Semantic Scholar** (now with your key) found the EV Mobile Charging paper.
- **AI expansion didn't help on this topic.** It added more candidates, which pushed the MDPI paper from #25 to #47, below the cut.

**Datasets** (your PDFs): **6 of 7**, with no wrong datasets.
- All of NASA, CALCE and MIT were found where they are named.
- The miss: Severson 2019 names its dataset only by link ("available at https://data.matr.io/1").
  The extractor looks for dataset *names*, so a link-only dataset is skipped.

## What still limits search quality (honest list)
- **Ranking, not retrieval, is now the main blocker.**
  - Sivakumar is retrieved but ranked #73, and MDPI #25–#47.
  - The reranker compares each paper to the *whole* topic, and "hardware security" pulls unrelated
    papers up. Scoring each paper against its best-matching facet would likely fix this.
- **CORE's anonymous limit was hit** in these runs ("CORE 429"). The Valizadeh review, which CORE
  ranks #1 for a focused query, was lost because of it. A free CORE key fixes this.
- **JIMAT paper**: not in any index we can reach; only upload or "papers you know" can surface it.
- **Single benchmark topic**: these heuristics were tuned on one topic, so treat the numbers as
  indicative, not proven.

## Tests
- `pytest`: **139 passed**. New:
  - CORE mapping, sanitising and failure handling
  - source merging and fallback
  - the `SEARCH_SOURCES` setting
  - facet queries
  - AI + local query merging
  - request spacing, with and without Redis
