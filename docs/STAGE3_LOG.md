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

## Loop 4 - Free reports: four per account, one preview for guests

**Inspected:** `/api/report`, `deps.enforce_report_access`, `report_service.generate_report`, the plans, the report
page's script, `readResponse` in `web/app.js`.

**Changed / created**

* `docs/supabase_stage3_usage.sql` (new): table `sd_report_ledger` (counter and history in one) and functions
  `sd_report_reserve`, `sd_report_commit`, `sd_report_refund`, `sd_usage_summary`, `sd_report_history`,
  `sd_usage_cleanup`. Row level security on, service role only, additive.
* `usage.py` (new): reserve / commit / refund, guest cookie, retry keys, `run_guarded`, `access_summary`.
* `deps.py`: with sign-in on, an ordinary visitor becomes a `member` or `guest` principal (rate limited); passes, API
  keys and local development are untouched. `api.py`: `/api/report` runs through the ledger; `access` added to the
  response. `auth_routes.py`: `GET /api/account/usage`.
* `plans.py`: `MEMBER` and `GUEST` plans, `deep_analysis` flag, `GUEST_CHART_KEYS` allow-list. `report_service.py`: the
  guest preview asks the model for three sections only, skips the deep analysis and the chat index, filters the chart,
  and ends with a sign-up notice instead of the old paid-plan notice.
* `config.py`: `SD_FREE_REPORTS`, `SD_GUEST_REPORTS`, `SD_GUEST_IP_DAILY`, `SD_USAGE_HOLD_SECONDS`.
* Pages: the report page sends an `Idempotency-Key` and shows the counter, sign-up prompt or pay offer according to the
  server's reason; `/account` shows the counter and history; `web/app.js` exposes `error.reason` and `SD.newKey`.
* `docs/USAGE.md`, `.env.example`.

**Database changes:** one table, six functions, nothing existing altered.

**Tests:** `tests/test_usage.py`: 67 tests (60 executed, 7 skipped: route tests, FastAPI not installed). Whole suite:
832 run, 0 failed, 35 skipped. On a real PostgreSQL: four allowed and a fifth refused; the counter survives sign-out,
a new session and a restart; one mailbox spelled three ways is one allowance; refunds; stale reservations; retries;
12 parallel requests get exactly 4 places; 10 parallel retries of one request get 1; parallel guests get 1; the network
limit; history only shows the owner's rows; the store being down fails closed. The guest preview was generated with
scripted models and checked for what is asked of the model and what comes back. A browser check (desktop and mobile
widths, mocked API) covered the guest preview, the counter, the exhausted cases with payments on and off, a duplicate,
and the account page; no console errors. The concurrency tests passed six repeated runs.

**Outstanding:** the route layer is unrun here (needs FastAPI). Supabase, Resend and the real report engine are as in
Loop 3. **Not deployed.** Loop 3 and this loop's files must be pushed by you.

**Security implications:** the guest cookie and network address are stored only as keyed hashes. A guest cannot unlock
sections by editing the page, because they are never produced. Clearing cookies and changing network gives a guest
another preview (documented). The history keeps the name typed on the form.

**Decisions I need from you:** (1) should the public `/api/chart` (full chart including the deep and timing data), free
chat, horoscope and guna-milan also sit behind the account? Today anyone gets them, which is a way around the guest
preview for chart data. (2) Keep the name in report history, or store only the date? (3) Guest network limit 5 a day is
my choice; lower it if you see abuse.

**Approval needed before Loop 5:** none. Loop 10 (deploy) needs explicit approval.

## Loop 5 - free tier, locked premium content, payment tied to the account

**Built:**

* Mandatory e-mail account: with accounts configured, `/api/chart`, `/api/horoscope`, `/api/report`, `/api/guna-milan`
  and `/chat` refuse a visitor who is not signed in (401, `login_required`). The guest preview of Loop 4 is retired.
* Free tier: Kundli, today's and this month's horoscope (daily cap 10), and three free readings per account, each
  limited to Birth Profile, Lagna and Personality. `SD_FREE_REPORTS` default is now 3.
* Locked premium: yearly horoscope, compatibility, chat, the other reading sections, numerology, strengths, dasha,
  yogas, remedies and the full chart data. They are refused by the server (402 `premium_required`) or never produced;
  the pages show them as blurred placeholder shapes with an unlock button.
* Payment: `/api/pay/order` needs a signed-in account; `/api/pay/config` reports `accounts: true` and `required: false`
  (the free allowance comes first). Razorpay's checkout is unchanged and offers UPI (UPI ID and QR code), cards and
  netbanking; no dashboard change was made. A pass (24 hours, one complete reading) unlocks the premium features.
* Pages: `web/app.js` (`SD.lockedBlock`, `SD.signInUrl`), `web/app.css` (locked styles), `web/pay.js`
  (`accountsOn`, `unlocked`), report page (sign-in prompt, locked sections, `#unlock`), `web/demo.html` (locked tabs with a
  lock mark, sign-in and unlock messages, the pass sent with every call).

**Tests:** whole suite 849 run, 0 failed, 39 skipped (route tests need FastAPI). A browser check with a mocked API: 22
meaningful checks on the demo and report pages (locked tabs and blur, yearly horoscope and compatibility refused into
locked blocks, daily horoscope works, sign-in link for a visitor, unlock shows the price and starts exactly one order).

**Not verified:** the FastAPI route layer, Supabase, Resend, a real Razorpay payment on these new pages, and whether
the Razorpay test checkout shows both UPI ID and QR (it is Razorpay's page).

**Not deployed.**

### Loop 5 follow-up: UPI ID and QR code

A live test showed Razorpay's old hosted page offers UPI only as "Enter your VPA", with no QR code. The Pay button now
opens Razorpay's standard checkout window (UPI ID, UPI QR code on a computer or UPI apps on a phone, cards,
netbanking); if its script cannot load it falls back to the hosted page. `security_headers.py` allows
`checkout.razorpay.com` (script), `api.razorpay.com` (frame, connect) and `cdn.razorpay.com` (images), lets the payment
window use the Payment Request API, and `Cross-Origin-Opener-Policy` is now `same-origin-allow-popups` so a bank or UPI
app window can talk back. Tested with a stubbed Razorpay script; the real window is verified on the live site.

## Loop 6 - mandatory e-mail accounts, payments bound to the account

**Built:** no anonymous report generation (accounts are required on a public deployment, and a missing sign-in setup refuses
instead of allowing); a payment and its pass belong to the paying account (`sd_user` on the Razorpay order, `u` in the signed
pass, checked against the session); `payments.py` + `docs/supabase_stage3_payments.sql` (history, plan status, one payment one
account, idempotent); `GET /api/account/plan`; "Plan" and "Payments" on the account page; the Pay button sends a visitor who is
not signed in to sign in first. `SD_REQUIRE_ACCOUNTS` is the explicit temporary switch.

**Tests:** whole suite 871 run, 0 failed, 39 skipped (route tests need FastAPI). 22 new tests in `tests/test_account_payments.py`
(pass binding and forgery, the one-payment-one-account rule, per-account isolation, plan status, expiry, sign-out/sign-in,
a mailbox spelled another way, a database that is down, nothing recorded without accounts; the database ones ran on a real
PostgreSQL). Browser checks of the account page (paid, free, plan service down).

**Not verified:** the FastAPI route layer, Supabase's own API and policies, Resend, and a real payment bound to an account.

**Action needed after pushing:** the live site refuses reports until sign-in is set up (Supabase project, the three SQL files,
Resend, and their environment variables).
