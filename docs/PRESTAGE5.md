# Pre-Stage-5 — accounts, free plan, Premium, Razorpay, CRM

What was built, how to switch it on, and how it was tested. Stage 5 waits for the live checks
at the end.

## What a visitor sees

* `https://sanatan-drishti.onrender.com/` — the **login page** (e-mail + password: sign in,
  create account, forgot password). A signed-in visitor goes straight to `/app`. The old home
  page is at `/home`.
* `/app` — the dashboard: counters from the database ("3 Free Reports Available", "Kundli
  Usage 2/5", "Matchmaking Usage 1/5"), plan badge, and a right-hand menu built from
  `catalog.NAVIGATION` (14 sections; a drawer on phones).
* `/admin` — the control panel (admin token), now with **CRM leads**, **B2B clients**
  (API keys: issue, rotate, revoke, per-client limits, request history, billing, notes) and
  **Subscriptions** (every order, paid / pending / failed, revenue).

## The rules (catalog.py — the single source of truth)

| Report | Free account | Premium |
|---|---|---|
| Daily Horoscope, Strength Analysis, Today's Panchang ("minor daily details") | full; together 5 a day | unlimited* |
| Kundli generation | 5 per account, then *"Your free Kundli generation limit is over. Upgrade your plan to continue."* | unlimited* |
| Matchmaking | 5 per account (its own counter) | unlimited* |
| Kundli Charts, Nakshatra, Yoga | first 3 details; the rest are **not sent** (only their count) | all details |
| Compatibility, Complete Life Reading, Dasha, Career, Marriage, Numerology, Remedies, Monthly / Yearly horoscope | locked card, server refuses (402) | full |

\* a safety cap of 60 generations a day per account (`SD_PREMIUM_DAILY_CAP`).

Module 16 and the master summary list Compatibility as premium and "minor daily details" as
free; Modules 3/7 had Compatibility free. It is one line in `catalog.py` to change back.

A generation takes a place **before** it runs, keeps it only when the result passed
validation and was saved, and gives it back on any failure (`entitlements.run`). The same
retry key never spends twice. Counters live in the database, so they survive sign-out,
another device and a server restart.

## Switching it on (Render + Supabase)

1. Supabase project **sanatan-drishti** (free, Singapore, organisation *Sanatan Drishti*):
   SQL editor → paste `docs/supabase_all.sql` → Run (safe to run again).
2. Render → Environment:
   * `SUPABASE_URL` = `https://gvlyurhermtlgsjgxdsc.supabase.co`
   * `SUPABASE_SERVICE_KEY` = the project's **service_role / secret** key (Supabase → Project
     Settings → API keys). Secret — never in code or chat.
   * `SD_SESSION_SECRET` = Render "Generate" (random).
   * `SD_EMAIL_VERIFICATION` = `off` until a mail provider exists (the domain is deferred).
   * `RAZORPAY_WEBHOOK_SECRET` = the secret you type when creating the webhook (step 3).
3. Razorpay Dashboard (test mode) → Settings → Webhooks → Add: URL
   `https://sanatan-drishti.onrender.com/api/payments/webhook`, events `payment.captured`,
   `payment.failed`, `order.paid`, `qr_code.credited`, secret = step 2's value.
4. Optional: Settings → **QR codes** must be enabled on the Razorpay account for "Pay by UPI QR";
   if it is not, the button says so and the payment window (which also shows a UPI QR) is used.

## Payments

`POST /api/payments/create-order` (price from settings, never the browser) →
Razorpay Checkout (UPI ID, UPI QR, apps, cards, netbanking) → `POST /api/payments/verify`
(HMAC signature) → the server **asks Razorpay** for the order's payments and activates only a
captured INR payment of exactly the recorded amount. `POST /api/payments/create-qr` makes a
genuine single-use Razorpay UPI QR (15 minutes); the page polls
`GET /api/payments/status/{id}`. `POST /api/payments/webhook` checks the signature over the raw
body; duplicates change nothing. Renewals start when the current period ends.

## "SD.formatDetail is not a function"

`SD.formatDetail` has been defined in `web/app.js` since Stage 2 and every page that calls it
loads it; the error was not reproducible on the live site. It happens when a browser runs a new
page against an **old cached** `app.js` (cached before the site sent `Cache-Control: no-cache`).
Fix at the root: every page now names its scripts and styles by content fingerprint
(`/static/app.js?v=3f2a91c0`, `pageserve.AssetVersions`), so a changed file always has a new
address. Regression tests: `FrontEndContract` (every `SD.*` helper a page calls exists in
`app.js`; fingerprints change with content).

## Module 15 — retries

* Google's per-minute limit (free tier: 5 requests/minute/model, "retry in 46s") was treated as a
  permanent error and stopped the whole chain (seen in the live logs, 17 Nov). It is now
  `rate_limited`: the next model is tried, and the wait Google names is honoured within the time
  budget. A per-day quota skips that model for the request.
* Exponential backoff between passes (2 s, 4 s, …), 3 passes, capped by the time budget.
* Repair stage: sections no model finished are asked for again, once, on their own.
* A report that still fails validation is not delivered and spends nothing.

## Tests

* `python tests/run_all_tests.py` — unit, database (real PostgreSQL) and HTTP route tests.
* `python tests/ui_prestage5.py <folder>` — the real app in Chromium (desktop + phone): sign-up,
  dashboard, free report, locked report, Kundli, top-3 preview, reopen after refresh, UPI QR
  payment → Premium, premium report, sign-out/in, admin CRM → client → API key.

Not verifiable here: real Supabase, real Razorpay (test mode), Gemini on the live key, real
e-mail. Those are the live checks after deployment.
