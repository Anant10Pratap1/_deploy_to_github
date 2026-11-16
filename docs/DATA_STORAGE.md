# Where Sanatan Drishti stores its data

## The short answer

Everything is stored in **one SQLite database file** (`sanatan_drishti.db`), created and managed by `store.py`.
Inside the Docker image its path is `/data/sanatan_drishti.db` (`DATABASE_PATH`). SQLite is a database engine
that lives in a single file on the server's own disk; there is no separate database server.

**On your current Render plan (Free, no disk) that file is erased every time the service restarts or redeploys.**
The server also restarts after periods of no traffic. Server logs for the 30 days before 16 Nov 2026 show every
logged page visit handled by a different instance, so in practice the file is usually empty.

## What is in the database

| Table | Holds | Lost on a free-host restart? |
|---|---|---|
| `meeting_bookings` | "Book a Meeting" requests | yes, unless permanent storage is connected |
| `enquiries` | demo / business enquiries | same |
| `feedback` | star ratings and comments | same |
| `api_keys`, `usage` | issued business API keys (hashed) and usage counts | **yes** |
| `settings`, integrations | admin-panel settings, saved model-provider keys (encrypted) | **yes** |
| `trait feedback`, payment tables | per-person trait ratings; payment code that is no longer used | yes |

Charts and readings are not stored in the database: they are calculated per request. A short-lived index of the
latest chart (for the chat feature) is kept as small JSON files under the ML folder, also on the same disk.

## Optional: permanent storage for leads (Supabase, free)

Set `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` on the web service after running `docs/supabase_setup.sql` once in
your Supabase project. Then **bookings, enquiries and feedback** are written to, and read from, Supabase. The admin
panel shows them from there, and they survive restarts. Details of the behaviour:

* If Supabase is unreachable, the site does not show customers an error: the record is saved to the local file and
  an ERROR line says "NOT safe across a restart". The admin Overview shows a red notice.
* Free Supabase projects are paused after about a week without activity. The server touches the project every few
  hours while it is running, and the repository's keep-warm workflow keeps the server running.
* **Not** covered: API keys, usage counts, settings and the saved provider keys remain in the local file. Do not issue
  business API keys on the free host. Moving those needs a full PostgreSQL port of `store.py`, which must be tested
  against a real PostgreSQL (planned for CI) before it is trusted with keys.
* Customer names, e-mail addresses and phone numbers are stored in your Supabase project. Keep the service key secret.

## Permanent storage for everything: paid disk

`render.persistent.example.yaml` describes the other route: a paid Render instance with a 1 GB disk mounted at
`/data`, which keeps the whole SQLite file across restarts and deploys. Not applied.

## Back-ups

`python store.py backup <file>` makes a consistent copy of the SQLite file; `python store.py check` verifies it.
These cover the local file only, not Supabase (use Supabase's own export for that).
