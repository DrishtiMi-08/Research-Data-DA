# v3, slice 3: the React frontend (with sign-in screens)

The website for v3, in [`v3/web/`](v3/web/). With slice 2's backend, accounts now work end to end: sign up, verify by email, sign in, search, read results, review and confirm downloads, sign out. The old single-page UI at `/ui` still exists for admin use; this replaces it for users.

## Choices (approved before building)

| Area | Chosen | Alternatives | Why |
|---|---|---|---|
| Framework | Next.js 16 (App Router) | Vite + React, React Router v7 | Built for Vercel; routing and a dev proxy to the API built in |
| Language | TypeScript | JavaScript | Mismatches with the API caught at build time |
| Styling | Tailwind CSS 4 + shadcn/ui (Base UI flavour) | Material UI, Chakra, plain CSS | Accessible components whose code lives in the project |
| Server data | TanStack Query | SWR, plain fetch | Caching, retries, polling of search and download progress |
| Forms | react-hook-form + zod | Formik, hand-written | One place for validation rules |
| Tests | Playwright (real browser) + Vitest (units) | Cypress, Jest | Drives the real site against the real API |
| API access | Browser calls `/api/*`; Next.js forwards it to FastAPI (same origin) | CORS between two origins | The session cookie needs no cross-site settings |

## Screens

| Route | What it does |
|---|---|
| `/` | Landing page when signed out; the search form when signed in (topic, papers to read, papers you already know) |
| `/signup`, `/login` | Create an account / sign in. Google, GitHub and ORCID buttons appear only when configured |
| `/verify-email` | Opened from the emailed link; verifies and signs you in |
| `/forgot-password`, `/reset-password` | Reset by email; signs you out everywhere |
| `/jobs` | Your searches, newest first |
| `/jobs/[id]` | Live progress, then two tabs. **Research papers:** relevance, full text vs abstract only, datasets named, add a paper by DOI/title, upload a PDF. **Datasets:** status, source and link per dataset; select, preview (sizes, file types, license, warnings), acknowledge, confirm, and watch the download progress |
| `/downloads` | Your downloads and where they were saved |
| `/settings` | Your account, linked sign-in methods (link/unlink), sign out |

Protected pages send signed-out visitors to `/login?next=…` and back afterwards (only to paths on this site, so the `next` parameter can't redirect elsewhere).

## Changes made to the backend for the frontend

- The CSRF token is now also returned in sign-in and `/auth/me` responses, because in production the site and the API sit on different subdomains, where the site's scripts can't read the API's cookie.

## Testing

- **7 browser tests (Playwright) pass, twice in a row, on the real stack** (API and database in Docker, site on the Next.js dev server):
  1. sign-up form validation;
  2. sign up → verify through the emailed link → sign out → protected page redirects to sign-in → wrong password refused → sign in → back where you were going;
  3. an unverified account can't sign in;
  4. forgot password → reset through the emailed link → the other browser's session is signed out → old password refused, new one works;
  5. starting a search opens its results page and lists it in history;
  6. papers tab and datasets tab → preview → confirm stays disabled until the review box is ticked → a **real download** from Zenodo completes → it appears on the Downloads page;
  7. a second user opening the first user's search sees "Search not found".
  Test 6 seeds a finished search into the database instead of running a live one, because live searches depend on rate-limited external APIs.
- Vitest unit tests (formatting, the safe-link filter), TypeScript type check, ESLint, and the production build all pass. Backend: 112 tests still pass.
- I also looked at screenshots of the key screens, not just the test results (see "Problems hit").

## Problems hit

| Problem | Fix |
|---|---|
| Next.js 16 changed APIs since my training data (`middleware` → `proxy`, async request APIs, no `next lint`) | Read the docs bundled with the installed version before writing code |
| The scaffold enabled Cache Components / partial prefetching, which forces Suspense around client data queries | Turned off: this app is client-rendered behind sign-in and has no server data to cache |
| `vitest` 5 refused to install against the scaffold's `@types/node@20` | Matched the types to the installed Node (24) |
| Playwright's Chromium download stalled for 30+ minutes | Tests drive the Microsoft Edge already installed on Windows (set `PW_CHANNEL=chromium` to switch back) |
| Five browser tests failed after verification although the app worked (screenshot showed the signed-in page) | Page titles were `div`s, not headings. Made them real headings: better for screen readers too |
| Screenshots showed a serif fallback font everywhere | The layout named the font variable differently from the stylesheet; renamed |
| Two tests failed on ambiguous text (a name appearing twice; a check running before navigation finished) | Fixed the tests to target the exact element and wait for the new page |
| Next's generated route types were stale (`/jobs/[id]` unknown) | `npm run typecheck` now regenerates them first |

## Running it

```
cd v3
docker compose up -d          # API, worker, Postgres, Redis
cd web
npm install
npm run dev                   # http://localhost:3000
```

Without `RESEND_API_KEY`, verification and reset emails are printed to `docker compose logs api`; open the link from there.

Checks: `npm run typecheck`, `npm run lint`, `npm test`, `npm run test:e2e` (needs the Docker stack).

## Not done / limits

- **Google/GitHub/ORCID sign-in buttons** are built but hidden until credentials are configured. When they are, set `PUBLIC_API_URL=http://localhost:3000/api` for local use, so the provider redirects back through the site.
- **No strict Content-Security-Policy yet** on the site (Next.js needs per-request nonces for that); basic security headers are set. Slice 5.
- **Progress is polled every 2–3 seconds**, not streamed.
- **Downloaded files stay on the server.** Fine on your own machine; when hosted, users will need a "download to my computer" button. Slice 5.
- **Not tested on phones or in other browsers** (Firefox, Safari). Layout is responsive but unverified there.
