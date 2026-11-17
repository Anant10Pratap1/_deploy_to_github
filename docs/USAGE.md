# Free reports: four per account, one preview for guests (Stage 3, Loop 4)

Needs sign-in to be switched on (see `docs/ACCOUNTS.md`) and `docs/supabase_stage3_usage.sql` run once in the Supabase
SQL editor, after `docs/supabase_stage3.sql`. It only adds things; running it again is safe. With sign-in off the report
endpoint behaves exactly as before.

## The rules

| Who | What they get |
|---|---|
| Signed in (verified e-mail) | `SD_FREE_REPORTS` complete reports (default **4**), counted in the database per account |
| Not signed in (guest) | `SD_GUEST_REPORTS` preview (default **1**): the first three sections plus the kundli. The other eleven sections are **never written**, so they are not in the response to find |
| Holds a paid pass (Razorpay) | Unchanged: one complete report per payment. The pass is the paid upgrade after the free reports |
| Business API key / same-machine development | Unchanged |

Order of precedence for a request: pass, then signed-in member, then guest.

## How a report is counted

1. **Before** the report is written, one database call takes a place under a lock. Parallel requests cannot take more
   places than exist (tested: 12 parallel requests for an account with 4 places get exactly 4).
2. A complete, delivered reading **keeps** the place. A failure, a busy server, a chart without a written reading, or a
   partial reading **gives it back**. A refund never undoes a delivered report.
3. A reservation that is never finished (the server restarted mid-report) stops counting after `SD_USAGE_HOLD_SECONDS`
   (default 900), so a crash can never use up someone's report.
4. A retry of the **same request** (the page sends an `Idempotency-Key` with each submission) never takes a second
   place. A retry of a request that already finished is answered 409; it does not replay the report.
5. The counter is in the database, not the browser. Clearing cookies, a new device, or signing out and in changes
   nothing for an account. One mailbox is one account (Gmail dots, `+tags` and googlemail are folded together).

## Guests, and what this cannot prevent

A guest is recognised by an HttpOnly cookie (`sd_guest`, stored only as a keyed hash). Cookies can be cleared, so a
network address may also start at most `SD_GUEST_IP_DAILY` (default 5, 0 = off) guest previews a day. That number is
deliberately more than one: many real visitors share an address (colleges, mobile carriers). Someone who clears cookies
**and** changes network can get another preview. That costs three sections of model time; it does not give away the
paid part. If it is abused, lower `SD_GUEST_IP_DAILY`.

## What a guest response contains

The guest plan (`plans.GUEST`) asks the model for three sections only, skips the rule-based deep analysis, is not
registered for the chat agent, and returns the calculated chart through an **allow-list** (`plans.GUEST_CHART_KEYS`):
positions, houses, ascendant and the kundli. A key added to the chart later stays out of a guest response until someone
lists it. The response also carries `access`: the counter, `locked_sections` (names only) and `signup_required`.

## Answers the report endpoint gives

| Status | Header `X-SD-Reason` | Meaning |
|---|---|---|
| 402 | `free_reports_used` | A member used all their free reports; the page offers the Razorpay pass if it is switched on |
| 403 | `guest_preview_used` | The guest preview is used; the page invites sign-up |
| 429 | `guest_network_limit` | Too many guest previews from this network today |
| 409 | `duplicate_request` | The same request key was already used |
| 503 | none | The allowance could not be checked; nothing was used |

## Settings

`SD_FREE_REPORTS` (4), `SD_GUEST_REPORTS` (1), `SD_GUEST_IP_DAILY` (5), `SD_USAGE_HOLD_SECONDS` (900). Values outside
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
