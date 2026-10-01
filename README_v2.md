# v2 — Permissioned Download (what was built, why, and with what)

v1 finds datasets and classifies them `PUBLIC` / `RESTRICTED` / `NOT_FOUND`. v2 lets the user actually get the public ones, under the plan's guardrail: **nothing is downloaded without an explicit confirmation**. Code is in [`v2/`](v2/) (a copy of `v1/` plus the download layer); `v0/` and `v1/` are unchanged.

## The permission gate

```
POST /downloads/preview   metadata only: files, sizes, license, warnings. Creates a `previewed` request.
        |  the user reviews it
POST /downloads/confirm   explicit: lists the exact request ids AND acknowledge_terms=true
        |
worker: previewed -> confirmed -> running -> completed | failed        (or cancelled)
```

Why it is built this way:

- **Preview and download are separate code paths.** Preview only asks the source for a file list; it has no way to fetch contents (verified live: nothing appears on disk after a preview).
- **The gate is enforced in SQL, not just in the API.** The worker's single `UPDATE ... WHERE status='confirmed' AND confirmed_at >= now - 1h` is the only way into `running`. A request that is unconfirmed, cancelled, already running, or stale is refused before any call to a data source. This also makes confirming twice, or confirming and cancelling at the same time, safe.
- **Confirmations expire** (previews and confirmations are each valid for 1 hour), so a request left in a queue can't run unexpectedly hours later.
- **The user must acknowledge terms.** `acknowledge_terms` defaults to false and is required; the preview shows the license so there is something to review.
- **Only PUBLIC datasets qualify.** `RESTRICTED`, `NOT_FOUND`, and sources without a real download (GitHub repos, re3data entries, paper URLs) come back as "open the page manually" rather than being scraped.

## What was built

| Piece | Purpose |
|---|---|
| `downloaders/` (`huggingface.py`, `kaggle.py`, `zenodo.py`, `base.py`) | One class per source behind a `Downloader` interface (`parse_ref`, `preview`, `download`). Adding a source means adding one file and one registry line. |
| `downloaders/safety.py` | Path-traversal protection for remote file names, filesystem-safe folder names, disk-space check (payload + 20%). |
| `gate.py` | The gate rules as pure functions, so they are unit-tested independently of the database. |
| `download_service.py` | Preview and confirm/cancel logic. |
| `tasks.py` (`run_download`) | The worker step: claims the request through the gate, downloads, tracks progress, cleans up on failure. |
| `models.py` (`DownloadRequest`) + Alembic migration | Persistent request state, progress, saved path, error. |
| `api.py` | `/downloads/preview`, `/downloads/confirm`, `/downloads`, `/downloads/{id}`, `/downloads/{id}/cancel`, and `/ui`. Job results now include `dataset_id` and a `downloadable` flag. |
| `ui/` (`index.html`, `app.js`, `style.css`) | A small selection page: load a job's results, tick datasets, review previews, tick the acknowledgement box, confirm, watch progress. |
| `docker-compose.yml` | Bind-mounts `v2/downloads` so files appear on the host; `MAX_DOWNLOAD_MB` (default 2048). |

Safety details worth knowing:

- **Size limit:** a preview larger than the limit cannot be confirmed. HuggingFace and Zenodo stop mid-stream if the limit would be exceeded; Kaggle delivers one archive, so its limit is re-checked after unzipping and the data is deleted if over.
- **Integrity:** Zenodo downloads are checked against Zenodo's MD5; a mismatch deletes the file and fails the request.
- **Host allow-list:** Zenodo file links must point at `zenodo.org`; URLs are parsed with strict per-source patterns, so a look-alike domain is rejected.
- **No partial datasets:** each request downloads into its own folder (`downloads/<source>/<dataset>-<request id>`); on any failure the folder is removed. A previous good download is never touched.
- **UI safety:** dataset names and URLs come from papers and remote APIs, so the page renders them with `textContent` (never `innerHTML`), only makes `https://` links, and is served with a `Content-Security-Policy` of same-origin only. The API key is typed into the page and is not embedded in it.

## Tech used

Everything from v1 plus `huggingface_hub` (per-file downloads), the Kaggle client's file listing and download calls, `requests` streaming for Zenodo, and plain HTML/CSS/JS for the UI (no framework, no external assets).

## What testing showed

- **59 automated tests pass** (35 from v1 + 24 new): gate transitions, stale/expired/oversized handling, path traversal, URL parsing and look-alike rejection, Zenodo checksum/host/size checks, HuggingFace gated datasets, disk-space check.
- **Live gate check on the real stack** (`download_smoke.py`), all passing: preview moves no data; confirm without `acknowledge_terms` is rejected; a worker handed an *unconfirmed* request refuses it and downloads nothing; a cancelled request can't be confirmed; a request can't be confirmed twice; confirmed downloads from HuggingFace (5.7 MB) and Zenodo (67 KB, checksum verified) completed and the files appeared in `v2/downloads`.
- **A real bug found by that test:** Kaggle previewed the NASA battery dataset as 27.9 MB but the archive was 586 MB unzipped. The file list is paginated and was truncated, so the total was a partial sum. Fix: the preview now uses Kaggle's archive size (239 MB) and license from its dataset listing, flags the total as a lower bound, and explains that the unzipped size is larger.

## Known limitations

1. **The UI has not been exercised in a browser.** No browser tool was available in this session. I verified that the three files are served with the right headers, that `app.js` passes a Node syntax check, and that every API call the UI makes works (via the smoke test), but I have not clicked through it. Treat it as untested until you have.
2. **Kaggle sizes are approximate.** Datasets with hundreds of files get a lower-bound size (archive size), and the unzipped size can be 2-3x larger. Kaggle also has no mid-download stop, so an oversized dataset is downloaded and then deleted.
3. **Licenses are shown, not interpreted.** HuggingFace and Zenodo give a license id; Kaggle gives a free-text name (e.g. "Data files (c) Original Authors"); some are missing. The tool does not judge whether your intended use is allowed.
4. **Only three sources download automatically.** GitHub, re3data and paper-supplied URLs stay manual. Restricted datasets have no download path; that is what v3 (access-request drafting) is for.
5. **No user accounts.** One shared `API_KEY` protects the API; anyone holding it can confirm any request. There is no per-user ownership or audit trail beyond the request rows.
6. **Downloads run as root inside the container** and files on the host may be root-owned on some systems.
7. **Progress is coarse for HuggingFace and Kaggle** (per file / at the end); Zenodo streams byte-level progress.
8. **No resume or retry** of a failed download; a failed request is simply re-previewed and confirmed again.
9. **Old keys:** the Gemini, Kaggle and Groq keys pasted in chat should still be rotated.

## Running it

```
cd v2
docker compose up --build -d
python smoke_test.py "your topic" 6          # v1 flow: prints a job id and results
# open http://localhost:8000/ui?job=<job id>  (paste the API_KEY from v2/.env)
docker compose exec api python download_smoke.py   # live check of the gate + small real downloads
python -m pytest tests -q                    # 59 tests, no network
```
