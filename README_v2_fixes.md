# v2 fixes

Found by using the UI on a real job (first real-world use of v2 after `README_v2.md` was written).

## Fragment names resolved as NOT_FOUND

**Symptom:** the UI listed `NASA B0005` and `NASA B0006` as two `NOT_FOUND` datasets.

**Cause:** the paper says "the NASA B0005 and B0006 battery datasets". The LLM split that phrase into two entries, one per cell ID. Query simplification drops ID-like tokens, which left just "NASA", and the word "battery" was lost entirely, so no source had anything to match.

**Fixes** (all in `v2/`):

1. **Extraction prompt:** a new rule keeps IDs of cells, samples or subsets together as one dataset name, exactly as written in the text.
2. **Resolution uses the paper's quote:** `_expand_from_quote` rebuilds a search query from the quote, from the name's first word through the next dataset noun ("NASA B0005" + that quote -> "NASA battery dataset"). This protects against any fragment name, whatever the LLM does.
3. **Cache key includes the prompt:** cached extractions are now keyed on prompt + text, so changing the prompt can't keep serving results made by the old one. (Before this, the stale split result would have been re-served from the cache.)

**Result:** the same job now returns one dataset, `NASA B0005 and B0006 battery datasets`, `PUBLIC`, linked to the Kaggle NASA battery dataset.

**Tests:** 61 pass (2 new: quote-based query rebuilding, and the fragment name resolving through it).

## Status of the UI

The user's screenshot shows the results page loading and rendering a job in a browser (API key + job ID -> dataset table with status badges). The preview, confirm and progress steps of the UI have not yet been confirmed in a browser; their API calls were verified by `download_smoke.py`.

## Still true

- Two datasets a paper names separately but that live in one source collection can still appear as separate rows (they resolve to the same URL). Merging by resolved URL is not implemented.
