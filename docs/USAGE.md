# Free reports: four per account, one preview for guests (Stage 3, Loop 4)

Needs sign-in to be switched on (see `docs/ACCOUNTS.md`) and `docs/supabase_stage3_usage.sql` run once in the Supabase
SQL editor, after `docs/supabase_stage3.sql`. It only adds things; running it again is safe. With sign-in off the report
endpoint behaves exactly as before.

## The rules (Stage 3, Loop 5 - replaces the Loop 4 table)

Everything starts with a verified e-mail account. With accounts on, a visitor who is not signed in gets no free
reading, Kundli, horoscope or chat: the server answers 401 with `X-SD-Reason: login_required`.

| Who | What they get |
|---|---|
| Signed in (verified e-mail), no payment | Their **Kundli** (`/api/chart`, cut to `plans.GUEST_CHART_KEYS`), **today's and this month's horoscope** (`SD_MEMBER_HOROSCOPES_PER_DAY`, default 10), and **`SD_FREE_REPORTS` free readings (default 3)** each showing only the three free sections. The other sections are **never written**, so they are not in the response to find |
| Signed in, holds a paid pass | The paid unlock: complete reading (one per payment), full chart data, compatibility matching, yearly horoscope, chat |
| Not signed in | Nothing free; asked to sign in. A payment cannot be started either (`/api/pay/order` needs a session) |
| Business API key / same-machine development | Unchanged |

Locked features answer 402 with `X-SD-Reason: premium_required` (yearly horoscope, compatibility, chat) or
`free_reports_used` (a fourth reading). The pages show those as blurred placeholder blocks with an unlock button; the
blur is presentation only - there is no locked content in the response.

The pass is a signed token kept in the buyer's browser for `SD_PASS_HOURS` (24); it is not stored against the account.

## Settings

`SD_FREE_REPORTS` (3), `SD_MEMBER_HOROSCOPES_PER_DAY` (10), `SD_GUEST_REPORTS` / `SD_GUEST_IP_DAILY` (left from Loop 4, unused while accounts are on), `SD_USAGE_HOLD_SECONDS` (900). Values outside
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
