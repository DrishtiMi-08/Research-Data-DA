# v3 — Slice 4: access-request drafts + privacy hardening

Slice 4 of v3 (personal use, up to ~10 people). Slices 1–3 are in their own READMEs.
This slice does two things:

1. For restricted (or unfound) datasets, it finds **who to ask** and builds an
   **editable email draft**. The draft opens in Gmail or your own mail app. The site never sends it.
2. It makes sure **user data is never leaked**. Each guarantee is enforced in code and
   checked by an automated test.

## What you can do now

| Where | What |
|---|---|
| Search → **Datasets** tab → **Request access** (on RESTRICTED / NOT_FOUND rows) | See the emails printed in each paper that used the dataset, with the corresponding author marked and where each address was found. Also shows any "available upon request" wording. Pick a recipient (or someone else, or decide later), then enter your name, affiliation and purpose → **Create draft**. |
| The draft | Edit to / subject / message → **Open in Gmail** (Gmail compose URL), **Open in mail app** (`mailto:`), **Copy**, **I sent it**, **Delete**. Statuses: draft → opened → sent. |
| **Access requests** (new nav item) | All your drafts with their status; each can still be edited. |
| **New search** | New checkbox **"Use AI to suggest extra search phrases"**, **off by default**. It says plainly that ticking it sends the description to Gemini/Groq. |
| Search page | **Delete this search…** (two-step confirm). |
| **Account** | **Delete my account…** (type `delete my account` + your password). |
| **Privacy** (footer link, public) | What is stored, what leaves the server and to whom, what never happens, deletion, limits. |

### How contacts are found (never guessed)
- When a paper is read, the **first page** (first 3,000 characters of the full text) is
  kept apart from the passages sent to the LLM, and is **never sent to the LLM**.
- `contacts.find_emails()` collects email addresses printed there and in the paper text:
  - An address is marked **corresponding author** when a "Correspondence:",
    "*Corresponding author", "E-mail:" or "Contact:" marker sits just before it.
  - Publisher and role addresses (`permissions@mdpi.com`, `info@springernature.com`,
    `noreply@…`) are dropped.
  - Tested on real first-page text from your papers: MDPI (`ruairi.defrein@tudublin.ie`),
    JIMAT (`m.akrom@dsn.dinus.ac.id`) and Springer Nature (two author addresses, no marker).
- If no address is printed, the UI says so and lists the author names. It never makes up an address.

### How the draft is written
It comes from a **fixed template** on the server (not an LLM): greeting, who you are, which
paper you read, your purpose, the request (use only for this research, cite, will sign a
DUA), the dataset page link, and a sign-off. Your name, affiliation and purpose never go to an AI service.

## Privacy: how "user data is never leaked" is ensured

| Risk | What stops it | Test that proves it |
|---|---|---|
| Another user reads my drafts / searches / contacts | Every route checks the owner and answers **404** (not 403), so it doesn't even confirm the item exists | `test_drafts_are_private`, e2e "private to its owner", `test_auth` ownership tests |
| Admin API key used to read drafts | Draft routes require a **signed-in user**; the admin key gets 403 | `test_admin_key_cannot_read_drafts` |
| The site emails authors (or anyone) on my behalf | There is **no send code** in the draft flow; mail is handed to *your* client by the browser | `test_drafts_never_leave_the_server` (blocks all outbound HTTP and the mailer during create/edit/mark-sent) |
| My name / purpose / draft sent to an AI | Template drafts; the first page (where emails are) is **never** in LLM input | `test_template_contains_only_what_the_user_gave`, `test_drafts_never_leave_the_server` |
| My project description sent to Gemini/Groq without asking | AI query expansion is **opt-in per search, off by default**; server kill switch `QUERY_EXPANSION=off` overrides the opt-in | `test_expand_queries_uses_llm_only_with_opt_in_then_falls_back`, `test_ai_expansion_is_off_unless_the_user_opts_in`, e2e "off unless ticked" |
| My unpublished PDF ends up in shared caches | Uploaded PDFs are read directly: **not** stored in the full-text cache, and **not** in the extraction cache (fixed this slice) | `test_uploaded_pdf_leaves_nothing_in_shared_caches` |
| Titles/text of my uploaded PDF in server logs | Worker and registry logs now print **ids and error types only** (fixed this slice) | code review (log lines in `tasks.py`, `registry.py`) |
| Sign-in / reset links written to logs in production | Mailer **refuses to start** with `APP_ENV=production` and no `RESEND_API_KEY` | `test_production_refuses_to_log_account_emails` |
| Responses cached by a shared computer or proxy | All API responses carry `Cache-Control: no-store` | `test_api_answers_are_not_cacheable` |
| Data stays after I leave | **Delete search** removes rows + uploaded PDFs; **Delete account** removes every row the user owns, the upload and download folders on disk, and **all sessions** (other users' files untouched) | `test_delete_search_removes_rows_and_uploads`, `test_delete_account_removes_everything`, two e2e deletion tests |
| Stolen session / password database | Sessions: random token, only its **SHA-256** stored, httpOnly cookie + CSRF token. Passwords: **argon2id**. Email tokens: stored hashed, single use | slice-2 auth tests |
| Mail-link injection (extra recipients / headers) | The recipient goes into links only if it is a plain address (no `?`, `&`, `,`, spaces) | `compose.test.ts` |
| Tracking | No analytics or ad scripts; fonts are self-hosted by Next.js | — |

### Limits (also stated on the Privacy page)
- Whoever runs the server can technically access its database and disk.
- Once something reaches an outside service (OpenAlex, Semantic Scholar, Gemini/Groq,
  Resend, Gmail), that service's own retention policy applies. **Free-tier Gemini may use
  what it receives**, which is why sending your topic to it is opt-in. Paper passages
  (including passages of PDFs you upload) are always sent, because that is how datasets are
  found. The upload box warns about this.
- The Gmail link carries the draft in its URL, so it is saved in your browser history.
- Shared caches of **published** papers, and the shared list of dataset names, are kept after
  account deletion. They don't record who searched.
- Backups (if the operator keeps them) hold deleted data until they expire.

## What changed

**Backend (`v3/`)**
- New: `contacts.py` (email finder), `access_requests.py` (contacts + draft CRUD, no send path),
  `data_deletion.py` (search/account deletion incl. files).
- `models.py`: `AccessRequest`, `Job.ai_query_expansion`, `FulltextCache.front_matter`.
  Migration `4e01713d606c` (with `server_default=false` so existing rows migrate). It was
  applied, rolled back and re-applied.
- `api.py`:
  - `DELETE /jobs/{id}`
  - `ai_query_expansion` on `/search`
  - `Cache-Control: no-store` middleware
  - mailer production check at startup
- `auth_routes.py`: `POST /auth/account/delete`.
- `mailer.py`: production guard.
- `discover_papers.py`: LLM expansion only with `use_llm=True`.
- `registry.py` / `sections.py` / `resolve_dataset.py`: first page kept separately;
  uploads skip both shared caches; ids-only logs.
- `tasks.py`: ids-only logs.

**Frontend (`v3/web/`)**
- New:
  - `components/access-request.tsx`
  - `lib/compose.ts` (+ tests)
  - `app/requests/page.tsx`
  - `app/privacy/page.tsx`
- Updated:
  - `datasets-panel.tsx`: Access column
  - `job-view.tsx`: delete search
  - `search-form.tsx`: AI opt-in
  - `papers-panel.tsx`: upload disclosure
  - `settings/page.tsx`: delete account
  - `nav.tsx`, `layout.tsx`: footer privacy link

## Test results

| Suite | Result |
|---|---|
| Backend `pytest` (real Postgres + Redis) | **128 passed** (new: `test_contacts.py` ×7, `test_privacy.py` ×9) |
| Frontend unit (`vitest`) | **8 passed** (new: `compose.test.ts` ×4) |
| Browser (`playwright`, Edge) | **11 passed** (new: `privacy.spec.ts` ×4) |
| `tsc --noEmit`, `eslint` | clean |

Run them:
```powershell
cd v3; ..\.venv\Scripts\python.exe -m pytest tests -q
cd web; npm test; npm run typecheck; npm run lint; npx playwright test
```
After pulling this slice, apply the migration once:
`docker compose up -d --build; docker compose run --rm api alembic upgrade head`

## Next: slice 5 (deploy)
Oracle Cloud Always Free VM (API, worker, Postgres, Redis) + Vercel (frontend). Before
starting I'll bring the alternatives and ask for a yes. The slice covers:
- HTTPS and HSTS, plus a Content-Security-Policy
- trusting the proxy's client-IP header so login throttling works behind it
- a "download to my computer" endpoint for finished datasets
- backups
- `APP_ENV=production` secrets (Resend, OAuth apps, Semantic Scholar/OpenAlex keys)
