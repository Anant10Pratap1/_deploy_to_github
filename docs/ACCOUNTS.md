# Accounts: sign in with an e-mail code (Stage 3, Loop 3)

A visitor enters an e-mail address, receives a six-digit code, types it, and is signed in. A new address becomes a new
account. No password. Mobile-number sign-in is not built yet (decided: later).

Status: built and tested against a **real PostgreSQL** (the SQL functions) and a local imitation of Resend. **Not yet
run against the real Supabase or Resend**, and the web routes (`auth_routes.py`) have **not been run at all** because
FastAPI cannot be installed where this was written. See "What is not verified".

## What you set up (once)

1. **Supabase**: a free project. Run `docs/supabase_setup.sql`, then `docs/supabase_stage3.sql`, in the SQL editor
   (both only add things; running them again is safe). On Render set `SUPABASE_URL` and `SUPABASE_SERVICE_KEY`
   (you enter the key yourself).
2. **Resend**: a free account at resend.com. Add and **verify a domain you own**, then create an API key. Without a
   verified domain Resend only delivers to your own address, so real customers would never receive a code.
3. **Render environment**: `RESEND_API_KEY`, `SD_MAIL_FROM` (e.g. `Sanatan Drishti <login@yourdomain.com>`),
   `SD_SESSION_SECRET` (32+ random characters, a different value from every other secret).

Until all of these are set, sign-in is off: `/api/auth/config` says `enabled: false`, `/login` says so, and the rest of
the site behaves exactly as before.

## How it works

| Step | What happens |
|---|---|
| Ask for a code | `POST /api/auth/request`. The address is normalised (lower case, `+tag` removed, Gmail dots removed), a six-digit code is made, **only its HMAC hash** is stored, and the code is e-mailed. The reply is identical whether or not the address has an account, and whether or not a code was actually sent. |
| Limits | A new code at most every 60 s per address, at most 5 per hour per address, plus 6 requests per 10 min per connection. The code lives 10 minutes, allows 5 guesses, works once, and a newer code cancels the older one. All counted inside one database function under a lock, so parallel requests cannot beat them. |
| Check the code | `POST /api/auth/verify`. Right code: the account is created if new, a session starts, and an HttpOnly cookie is set. Wrong, expired, used, locked: one identical message. |
| Session | 30 days. Only a hash of the session token is stored. Logout ends it in the database. Suspending an account ends all its sessions. |
| One mailbox, one account | `r.e.a.d.e.r+x@gmail.com` and `reader@googlemail.com` are the same account as `reader@gmail.com`. Otherwise the free allowance (`docs/USAGE.md`) could be multiplied by typing variations of one address. |

## Security notes

* Codes and tokens are stored only as HMAC-SHA256 hashes keyed with `SD_SESSION_SECRET`. Rotating that secret signs
  everyone out and invalidates pending codes (nothing else is lost).
* The service key is the only thing that can read these tables (row level security is on, no policies). The functions
  are executable by the service role only.
* The cookie is HttpOnly (script cannot read it), SameSite=Lax, Secure on the live site. Every POST must be same-origin
  JSON; CORS is not opened to credentials. That is the CSRF protection.
* Nothing logs a code, a token or a full address (tests check this). Addresses appear masked (`r***@example.com`).
* If the database or the mail provider fails the visitor gets a clear "try again", never a half-made account, and a code
  that could not be delivered does not count against their hourly allowance.
* Failure to look a session up means **not signed in**, never signed in.
* Throwaway-mail domains can be blocked with `SD_BLOCKED_EMAIL_DOMAINS`; there is no built-in list.

## What is not verified

* Supabase's own PostgREST layer and role setup. The SQL runs on a real PostgreSQL in the tests; Supabase adds PostgREST
  in front of it and the `anon` / `service_role` roles. The grant block in the SQL file does nothing on a plain
  PostgreSQL, so it has **not been exercised**.
* Resend itself (domain verification, delivery, spam folders).
* `auth_routes.py` and the cookie headers: the tests exist (`tests/test_accounts.py`, class `Routes`) but are skipped
  where FastAPI is not installed. The browser side was exercised against a mocked API.
* A small timing difference remains: an address inside its 60-second cool-down answers a little faster than one that
  sends mail. It reveals nothing about whether an account exists (every address gets a code), only that a code was just
  requested.
* The pages `/login` and `/account` exist but are not yet in the site navigation (Loop 6).
