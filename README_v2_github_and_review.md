# v2: GitHub downloads and a much richer review step

Two changes made after using v2 in a browser, plus one clarification. Code is in `v2/`.

## 1. GitHub is now a download source

GitHub was already a *search* source for resolution, but the first cut of v2 treated repos as landing pages and left them out of downloads. That was my call, made without asking, and it was wrong for this project. GitHub is now downloadable alongside Kaggle, HuggingFace and Zenodo (`downloaders/github.py`).

A repo is often code, not data, so the GitHub review step is deliberately blunt. In a real test, the top search hit for "NASA Battery Dataset" (`bnarms/NASA-Battery-Dataset`) contains **3 files: a notebook, a README and a text file, with no data**. The preview says so:

- "This is a code repository, not a curated dataset: check the file types to see whether it contains data."
- "None of the files have a common data-file extension..." (when that is true)
- "No license is declared: all rights are reserved by default." / archived / fork / possible Git LFS pointers / truncated listings.

How it downloads: the default branch as a zip from `codeload.github.com/<repo>/zip/HEAD`, then a **defensive extraction**: no path escapes, symlinks skipped, and both declared and actual uncompressed sizes capped (zip bombs). The archive host is allow-listed.

**GitHub rate limits (found the hard way):** without a token GitHub allows 60 API calls/hour. Each preview uses 2, so about 30 previews/hour. Downloads use `codeload`, which does not count against the limit. When the limit is hit, the error now says so and when it resets, instead of "HTTP 403". Setting `GITHUB_TOKEN` in `v2/.env` raises the limit to 5,000/hour (a fine-grained token with no extra permissions is enough for public repos).

## 2. The review step now shows what is actually inside

Before, the review card showed the first 10 file names, a size, and a license: too little to decide on. Now, for every source, it shows:

- **About:** listed title, description, owner/authors, last updated, popularity (downloads, votes, stars, likes...), tags, and a link to the dataset page.
- **Real totals:** total file count and size. Kaggle now lists up to 20,000 files (200 per page instead of 20, capped at 500 before). The NASA dataset that previewed as "500 files, 228 MB+" is really **7,575 files, 586 MB, of which 7,566 are CSV**.
- **What is inside:** file-type breakdown (files and bytes per extension), how many files look like data, largest files, top-level folders, and a sample of file names.
- **Warnings:** no license reported, looks like code only, incomplete listing, size limit exceeded, already downloaded before, and so on.

## 3. Clarifications from the same session

- **"559 MB of 228 MB" was a display bug.** 228 MB was Kaggle's *compressed* size (an estimate); 559 MB was the real unzipped size. On completion the request's total is now set to the actual size and the UI says "559 MB downloaded".
- **The download did reach the user's machine.** The path `/data/downloads/...` is the container's view of the host's `v2\downloads` folder (a bind mount). The UI now shows the host-side location instead. (Confirming a preview twice creates two separate downloads; that is by design, and each is a separate folder.)
- **Cache key bug avoided:** unrelated to this change, but noted: extraction results are cached per prompt + text.

## Testing

- 78 automated tests pass (adds: file summary, GitHub URL parsing, preview warnings, rate-limit message, safe extraction against traversal/symlinks/zip bombs/non-zip data, host allow-list, size limit, codeload usage).
- Live: Kaggle preview showed 7,575 files with the true size and metadata; GitHub preview showed the code-only and no-license warnings; HuggingFace and Zenodo downloads completed; a real GitHub download completed (3 files, 63,327 bytes, matching the preview) using no API quota.
- **Not verified in a browser:** the new review card layout. The JS passes a syntax check and the API returns every field it reads, but it hasn't been looked at. Hard-refresh the page (Ctrl+F5) to load the new script.

## Still true

- Kaggle downloads can't be size-limited mid-transfer (one archive), only checked after unzipping.
- A GitHub preview costs 2 API calls; without a token, heavy use will hit the hourly limit.
- Licenses are shown, not interpreted.
