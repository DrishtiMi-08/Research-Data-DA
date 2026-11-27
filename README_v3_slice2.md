# v3, slice 2: user accounts (backend, database, tests)

Slice 2 adds accounts to v3: email + password, Google, GitHub and ORCID sign-in, private data per user, and the protections that come with it. The sign-in screens are part of slice 3 (the React frontend), so auth is fully end to end after slice 3. Code is in [`v3/`](v3/).

## Choices (approved before building)

| Area | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Password hashing | argon2id (`argon2-cffi`) | bcrypt, scrypt, PBKDF2 | Current best-practice first choice; bcrypt silently ignores bytes past 72 |
| OAuth | Authlib | httpx-oauth, hand-written | Maintained; verifies Google/ORCID ID tokens (signature, nonce) and the state parameter |
| Sessions | Random token in an httpOnly cookie, data in Redis | JWT in a cookie, JWT in browser storage | Instant sign-out and "sign out everywhere"; JWTs can't be revoked without extra machinery; browser storage is readable by injected scripts |
| CSRF | SameSite=Lax cookies + per-session CSRF token header + JSON-only auth bodies | SameSite alone | Defence in depth |
| Email | Resend; prints to the log when no key is set | Brevo, AWS SES, Gmail SMTP | Simplest free tier; dev needs no key |
| Account merging | Only on an email the provider says is verified | Always separate; merge on any email | Merging on unverified emails enables account takeover |

## What was built

| Piece | What it does |
|---|---|
| `models.py` | `users`, `oauth_accounts`, `email_tokens` tables; `jobs.user_id` and `download_requests.user_id` |
| `security.py` | argon2id hashing (with automatic rehash), Redis sessions (7-day sliding, 30-day cap), CSRF check, the `Principal` (who is calling), login throttling, daily search quota |
| `accounts.py` | Signup, single-use email tokens, sign-in, password reset, OAuth sign-in/linking/unlinking. Pure logic, no HTTP |
| `oauth_providers.py` | Google, GitHub, ORCID through Authlib; each is enabled only when its credentials are set |
| `auth_routes.py` | `/auth/signup`, `/verify-email`, `/verify-email/resend`, `/login`, `/logout`, `/me`, `/password/forgot`, `/password/reset`, `/providers`, `/oauth/{provider}/start`, `/oauth/{provider}/link`, `/oauth/{provider}/callback`, `DELETE /oauth/{provider}` |
| `mailer.py` | Sends through Resend, or prints the email to the API log in development |
| `api.py` | Every data route now needs a signed-in user (or the admin key). New `GET /jobs` lists your own searches |
| Alembic migration | `1ae2a1658108_v3_accounts` |

## Security properties (each one is tested)

- **No account enumeration.** Signup, resend and forgot-password give the same answer whether or not the email exists; the real owner gets a "someone tried to sign up" email instead. Failed sign-ins only say "invalid email or password", and an unknown email still costs one password check so timing doesn't leak it.
- **Email must be verified** before password sign-in. The verification link signs you in.
- **Throttling:** 5 failed sign-ins per email (30 per IP) in 15 minutes locks sign-in, even with the right password, until the window passes.
- **Password reset** links last 1 hour, work once, and sign you out everywhere. A too-weak new password is rejected *without* using up the link (a bug the first version of the test caught).
- **Tokens are stored hashed** (sessions in Redis and email tokens in Postgres), so a leaked database or Redis dump can't be replayed.
- **CSRF:** every state-changing call with the session cookie needs the `X-CSRF-Token` header; auth endpoints accept only JSON bodies.
- **Privacy between users:** searches, uploads and downloads are private. Another user's job id answers 404 (not 403), so ids can't be probed. Users can only download datasets that came up in their own searches. Downloads are saved per user (`downloads/user-<id>/...`).
- **OAuth account linking:** merges only on a provider-verified email. If that email was registered with a password but never verified, the password is removed and its sessions revoked (blocks "pre-account takeover"). Linking a provider needs a CSRF-protected request first. One provider account can't be linked to two users. You can't remove your last way to sign in.
- **Daily search quota** per user (default 20), because the free LLM and search quotas are shared.

## Tests

- **112 automated tests pass.** The 18 new account tests run against a real Postgres and Redis (a separate `research_test` database and Redis db 15, wiped before each test), not mocks. They're skipped, not failed, when those services aren't running.
- **Live check on the running stack** (`benchmark/auth_smoke.py`, real HTTP): signup, verification via the emailed link (read from the API log), sign-in, CSRF refusal, per-user job visibility, sign-out. All passed.
- **Regression:** the download permission-gate smoke test still passes with the new ownership rules.

## Problems hit

- Port 56379 is in a range Windows reserves (Hyper-V), so Redis couldn't be published for tests and the auth tests were silently skipped. Moved the dev ports to 25432/26379 (`docker-compose.override.yml`, local only).
- One OAuth linking test failed because the test skipped a step of the real flow, not because of an app bug. Fixed the test.

## Not done yet / needs from you

- **Sign-in screens:** slice 3 (React).
- **Live Google/GitHub/ORCID sign-in** needs OAuth credentials, each set as `*_CLIENT_ID` / `*_CLIENT_SECRET` in `v3/.env` (redirect URI: `http://localhost:8000/auth/oauth/<provider>/callback` for local use). Until then, `/auth/providers` reports none and the buttons stay hidden. The provider exchange itself is faked in tests.
- **Real email delivery** needs a `RESEND_API_KEY` (and a verified sending domain for anything beyond testing). Until then, emails appear in `docker compose logs api`.
- **Behind a proxy** (deployment), the per-IP throttle must read the real client IP from the proxy headers; set up in slice 5.
- **Hosted downloads:** on a server, downloaded datasets land on the server, not your PC. Serving them to the user (an authenticated file download) belongs to slice 5.
