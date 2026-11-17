# Stage 3 implementation log

Scope: the Stage 3 brief (accounts, free usage, guest preview, booking, admin, production readiness). Worked in loops,
each reported here. **Decisions made by the owner (2026-11-16):** hosted Supabase database accepted; e-mail provider
Resend; mobile-number sign-in later; the Razorpay pass stays as the paid upgrade after the free reports.

## Loop 1 - Inspect (gap analysis)

| Area | Found | Verdict |
|---|---|---|
| Accounts / sign-in / sessions | none (access was anonymous, API keys, or the Razorpay pass) | missing |
| `/api/report` | returns the whole reading in one response | guest locking must be built in the backend |
| Bookings | `/api/book-meeting`, `meeting_bookings`, admin list + status update. Stored in local SQLite (wiped on every Render deploy) unless Supabase is configured; no user owner, no "my bookings" | partial, not durable |
| Admin | keys, integrations, enquiries, feedback, bookings, paid customers | no users, usage, reports, analytics or audit log |
| E-mail / SMS | no sender anywhere | missing |
| Subscriptions | table defined, nothing drives it | unused |
| Database | SQLite on a host with no disk | cannot satisfy Stage 3 persistence |

Not inspected in depth yet (to be done in the loop that touches them): the report section structure, the booking page's
front end, the admin page's existing tabs.

## Loop 2 - Plan

Database: Supabase Postgres via the existing durable layer. Every sensitive step is one database function (atomic).
Order: 3 sign-in, 4 usage + guest, 5 preview, 6 booking, 7 admin, 8 integration, 9 testing, 10 deployment.

## Loop 3 - Sign-in by e-mail code

**Inspected:** `durable.py`, `deps.py`, `razorpay_client.py` (as the pattern), `site_pages.py` / `build_site.py`, CORS
settings, CSP hashing.

**Changed / created**

* `docs/supabase_stage3.sql` (new): `sd_users`, `sd_identities`, `sd_otp_challenges`, `sd_sessions` (row level security
  on) and functions `sd_otp_issue`, `sd_otp_void`, `sd_otp_verify`, `sd_session_get`, `sd_session_revoke`,
  `sd_session_revoke_user`, `sd_auth_cleanup`. Additive only.
* `accounts.py`, `mailer.py`, `auth_routes.py` (new); `durable.py` (+`rpc`, allow-listed, never retried); `config.py`
  (accounts settings); `api.py` (router, health line).
* `web/auth.js`, `/login`, `/account` pages (via `site_pages.py`, `build_site.py`).
* `docs/ACCOUNTS.md`, `.env.example`.

**Database changes:** four new tables, seven functions. Nothing existing is altered.

**Tests:** `tests/test_accounts.py`: 79 tests, 66 executed and passing, 13 skipped (web routes; FastAPI not installed).
Whole suite: 765 run, 0 failed, 28 skipped (was 686 run / 15 skipped). The database tests run on a real PostgreSQL
started by the test. The concurrency tests (parallel wrong guesses, parallel use of the right code, parallel first
sign-ins, parallel code requests) held across repeated runs. One intermittent failure was found and fixed; it was a
race in the test (e-mails arrive in any order), not in the product. One expectation of mine was wrong (a trailing
newline is trimmed, not rejected); the test now states that.

**Outstanding:** see "What is not verified" in `docs/ACCOUNTS.md`. Nothing is deployed to Render for this loop yet (the
code is only in the working copy), and the pay-first Razorpay test key secret is still not on Render.

**Security implications:** new cookie-based session, handled as described in `docs/ACCOUNTS.md`. Needs Supabase and
Resend credentials that only the owner can create.

**Approval needed before Loop 4:** no new spending. Loop 4 (usage counters, guest) needs only the same Supabase.
Loop 10 (deploy) needs explicit approval.
