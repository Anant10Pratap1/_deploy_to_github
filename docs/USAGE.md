# Free reports: four per account, one preview for guests (Stage 3, Loop 4)

Needs sign-in to be switched on (see `docs/ACCOUNTS.md`) and `docs/supabase_stage3_usage.sql` run once in the Supabase
SQL editor, after `docs/supabase_stage3.sql`. It only adds things; running it again is safe. With sign-in off the report
endpoint behaves exactly as before.

## The rules (Stage 3, Loop 5 - replaces the Loop 4 table)

Everything starts with a verified e-mail account. With accounts on, a visitor who is not signed in gets no free
reading, Kundli, horoscope or chat: the server answers 401 with `X-SD-Reason: login_required`.

| Who | What they get |
|---|---|
| Signed in (verified e-mail), no payment | Their **Kundli** (`/api/chart`, cut to `plans.GUEST_CHART_KEYS`), **today's and this month's horoscope** (`SD_MEMBER_HOROSCOPES_PER_DAY`, default 10), and **`SD_FREE_REPORTS` free readings (default 5)** each showing only the three free sections. The other sections are **never written**, so they are not in the response to find |
| Signed in, holds a paid pass | The paid unlock: complete reading (one per payment), full chart data, compatibility matching, yearly horoscope, chat |
| Not signed in | Nothing free; asked to sign in. A payment cannot be started either (`/api/pay/order` needs a session) |
| Business API key / same-machine development | Unchanged |

Locked features answer 402 with `X-SD-Reason: premium_required` (yearly horoscope, compatibility, chat) or
`free_reports_used` (a fourth reading). The pages show those as blurred placeholder blocks with an unlock button; the
blur is presentation only - there is no locked content in the response.

## Stage 3, Loop 6: everything belongs to an account

* **No anonymous report generation.** On a public deployment (Render, `PUBLIC_BASE_URL`, `PUBLIC_DEPLOYMENT`) accounts are
  *required* (`config.accounts_are_required()`). If sign-in is not set up, the report, Kundli, horoscope, compatibility and chat
  endpoints answer 503 `accounts_unavailable` instead of letting anyone through. `SD_REQUIRE_ACCOUNTS=0` is the explicit,
  temporary switch-off while sign-in is being set up; `SD_REQUIRE_ACCOUNTS=1` turns the rule on anywhere. Same-machine
  development and business API keys are unaffected.
* **A payment belongs to the account that paid.** `/api/pay/order` needs a verified session; the account id is written on the
  Razorpay order (`sd_user`) and signed into the pass (`u`). A pass that does not match the signed-in account is ignored, like
  an expired one, so another account's pass, or one carried to a browser that is not signed in, opens nothing.
* **Payment history and plan status per account** live in `sd_payments` (`docs/supabase_stage3_payments.sql`, run it after the
  other two). `GET /api/account/plan` returns whether a paid unlock is active and until when, how many paid reports are still
  waiting, and the history; the account page shows it. Recording is best-effort (the money is already taken), and the history
  fails soft.
* **The free allowance** is counted per account in the database (`sd_report_ledger`), keyed by the canonical e-mail, so it is the
  same on every device, survives sign-out and sign-in, and a second session or a differently spelled address (dots, `+tags`)
  is the same account.
* Razorpay stays the source of truth for "paid" and "used"; the database copy is for showing history and status.

## Settings

`SD_FREE_REPORTS` (5), `SD_FREE_AI_RESPONSES` (10, AI Astrologer answers per account), `SD_PREMIUM_AI_PER_DAY` (50, Premium AI answers a day), `SD_MEMBER_HOROSCOPES_PER_DAY` (10), `SD_GUEST_REPORTS` / `SD_GUEST_IP_DAILY` (left from Loop 4, unused while accounts are on), `SD_USAGE_HOLD_SECONDS` (900). Values outside
their allowed range fall back to the default.

## Account page

`GET /api/account/usage` (session required, own rows only) feeds the counter and the history on `/account`. The history
stores the name typed on the form (shortened to 60 characters) so the list is readable. If you would rather it did not,
that is a one-line change.

## What is not verified

* The route layer (`api.py`, `deps.py`, `auth_routes.py`): its tests are in `tests/test_usage.py`, class `Routes`, and are
  skipped where FastAPI is not installed. Everything underneath it (the database, `usage.py`, the report writer with
  scripted models) was run. Please run the suite once on a machine that has FastAPI.
* Supabase's PostgREST layer and roles (as in `docs/ACCOUNTS.md`).
* The real report engine end to end (needs astropy and a model key); the guest preview was exercised with scripted models.
* Still open: the public `/api/chart`, free chat, horoscope and guna-milan return full data to anyone. Whether those
  should also sit behind the account is a product decision (see the Loop 4 report).
