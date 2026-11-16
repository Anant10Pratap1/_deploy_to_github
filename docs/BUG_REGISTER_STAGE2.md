# Sanatan Drishti — bug registers after Stage 2

Status words are used strictly:

* **RESOLVED** — fixed, and a test that fails on the old behaviour passes now (named).
* **RESOLVED (not re-tested)** — fixed in code or configuration; no automated test can
  reach it from the sandbox, so the evidence is code reading plus the named check.
* **MITIGATED** — risk reduced, not removed.
* **OPEN** — not fixed. Each open item says what blocks it.

Mutation checks were run for the highest-risk fixes (the test was shown to fail when the fix was
removed): Kemadruma conjunction rule, Lakshmi trikona rule, mobile-nav idempotence, status-message
sanitizing, kundli stellium layout.

## A. Resolved

| ID | Stage 1 finding | Evidence |
|---|---|---|
| C1 | Quota/identity bypass via `X-Forwarded-For`; unmetered plan for a forged loopback address | `tests/test_security_identity.py`, `tests/test_security_ratelimit.py` |
| C2 | XSS from model output through `renderMarkdown`/`innerHTML`; no CSP | `tests/test_frontend_sanitizer.py` (known-payload corpus executed under Node), `tests/test_security_headers.py`, `tests/test_site.py` (status messages) |
| C3 | Placeholder admin token accepted | `tests/test_security_identity.py` |
| H2 | `chart_id` guessable → read/overwrite another person's report | `tests/test_security_chart_id.py` |
| H3 | Exception text and engine internals leaked to clients | Tool-call errors: `tests/test_security_netguard.py::WiredIn`, `tests/test_llm_reports.py::AgentToolErrors`. The global exception handler and the trimmed public `/api/health` need FastAPI: RESOLVED (not re-tested) until CI runs `tests/test_security_headers.py::HttpLevel` |
| H4 | Prompt-injection-driven SSRF through admin HTTP tools | `tests/test_security_netguard.py` |
| H5 | `.dockerignore` missed `.env.*` and `ml_data/` | file check in `tests/test_engine_integration.py`; **image contents not inspected here** (RESOLVED, not re-tested) |
| L1 | Single-call report: truncation, empty reply, safety block, missing sections accepted as success ("large report decoding failure") | `tests/test_llm_hardening.py`, `tests/test_llm_reports.py` (scripted fake models for every finish reason) |
| L2 | No output-token limit for any provider; retry chain could hold a worker for minutes | same files; `LLM_MAX_OUTPUT_TOKENS`, `LLM_TOTAL_DEADLINE_SECONDS` |
| L3 | Gemini key demanded even when another provider is active | `tests/test_llm_reports.py::SourceWiring` |
| L4 | Provider/tool error details sent to the model and clients | `tests/test_llm_reports.py::AgentToolErrors` |
| L5 | Name/place text pasted into the prompt unfiltered | `tests/test_birthinput.py` |
| L6 | No token metering | `tests/test_llm_reports.py::TokenMetering` |
| L7 | Identical concurrent requests each paid for a model call | `tests/test_llm_reports.py::Cache` |
| E1 | Guna Milan Mercury–Saturn, half-points, Bhakoot cancellation; no tests | `tests/test_guna_milan.py` |
| E2 | Numerology master numbers had no ruling planet | `tests/test_numerology.py` |
| E3 | CLI ascendant was the Descendant (180° error) | `tests/test_astro_pure.py` |
| E4 | Two-digit years parsed into the future; future dates accepted | `tests/test_birthinput.py` |
| E5 | Historical Indian time zones applied silently | `tests/test_birthinput.py` (warnings; the offset itself is still the IANA database's — see O5) |
| E6 | Forecast windows unlabelled approximate | `tests/test_ephem_approx.py` (measured bound on 21 golden charts) |
| E7 | Kemadruma yoga wrong on conjunctions; stellium labels off the diagram; yoga/horoscope/kundli untested | `tests/test_yoga_detection.py`, `tests/test_horoscope.py`, `tests/test_kundli.py` |
| F1 | Mobile menu opened and shut in one click on five pages | `tests/test_site.py::test_mobile_nav_is_idempotent` |
| F2 | Feedback stars unclickable (CSS class collision) | `tests/test_site.py::FeedbackPage` (static check; **not verified in a rendered browser** — see O9) |
| F3 | Sample page showed "undefined" (wrong field names) | `tests/test_site.py::test_sample_page_reads_fields_the_api_returns` (field names checked against `astro_service`'s output) |
| F4 | `/api/me` dead UI on the report page | `tests/test_site.py::test_no_dead_endpoint_or_placeholder_in_any_page` |
| F5 | 422 errors shown as "[object Object]" in demo (`SD.formatDetail`) | `tests/test_site.py` (Node). **Admin page not changed — see O8** |
| F6 | Stale `chart_id` sent to chat; groom/bride defaults swapped | code reading only (demo.html) — RESOLVED (not re-tested) |
| F7 | Canonical/Open-Graph URLs `yourdomain.com` / mixed hosts | `tests/test_site.py::ServedPages`, `::PageServing` (Host-header injection cases) |
| D1 | `usage` quota queries could not use an index | `tests/test_store_ops.py` (EXPLAIN QUERY PLAN + results equal old queries). Measured gain is modest: 18 → 6.4 ms for a key with 200,000 rows; negligible for ordinary visitors |
| D2 | No WAL, no busy timeout, no schema version, no backup/integrity tooling | `tests/test_store_ops.py` |
| D3 | `FREE_DAILY_REPORT_LIMIT=abc` crashed startup | checked by hand (`abc`, `-4` → 0; `5` → 5); RESOLVED (not re-tested) |
| D4 | Test run modified a tracked file (`ml_data/charts/abc123.json`) | file untracked, ignored, test redirected to a temp folder |
| D5 | Founder's contact details hard-coded | now overridable by `BUSINESS_CONTACT_EMAIL/PHONE` (defaults unchanged — they are on the public site on purpose) |
| L8 | **Found by the one live model test.** A full 14-section report did not finish inside the 45 s per-attempt limit on `gemini-3.6-flash` or `gemini-3.5-flash` (both 504); only the lite model answered, after 175 s, with 11 of 14 sections. Two default fallbacks (`gemini-2.0-flash`, `-lite`) return 404 and wasted round trips; attempts started with under 10 s of budget are refused by Google (HTTP 400). | `tests/test_llm_hardening.py::Deadline` (attempt ceiling, cap by time left, no attempt under 10 s, second-pass room), `::test_default_fallback_chain_has_no_retired_models`, `tests/test_llm_reports.py::SourceWiring::test_report_uses_the_long_report_time_budget`. Reports got longer time budgets (now per slice, 50 s per attempt inside 150 s, after L9); chat and horoscopes keep the short limits. **Fix is tested with scripted models only. A live re-test after deploy is NOT RUN (needs your approval).** If a custom `GEMINI_FALLBACK_MODELS` is set in the Render dashboard it overrides the new default and must be checked |
| L9 | One 14-section call is too slow (L8 evidence). Reports are now written as 3 parallel calls (5 + 5 + 4 sections), each validated on its own; a slice that fails leaves a named gap instead of discarding the rest; models used and token usage are summed; `REPORT_PARALLEL_GROUPS=1` restores the single call. | `tests/test_llm_reports.py::Splitting`, `::ParallelReport` (concurrency proven with a barrier that only opens when all three calls are in flight at once) |
| P1 | **"Customer bookings don't show in the admin panel."** Code path read end to end (form → `POST /api/book-meeting` → `meeting_bookings` table → `GET /admin/meeting-bookings` → Meetings tab): correct. Root cause found in the server logs: **every logged page visit in the last 30 days was served by a different server instance**, i.e. the free Render instance restarts between visits and its disk (where the SQLite file lives) starts empty each time. A booking saved on one instance is gone before you open the admin panel. | Evidence: Render logs (instance id differs on each visit), `Dockerfile` (`DATABASE_PATH=/data/...` is plain container storage), service plan `free` with no disk. **Partly fixed:** optional durable store for bookings, enquiries and feedback (`durable.py`, `docs/supabase_setup.sql`, `docs/DATA_STORAGE.md`); tested with a local HTTP imitation of Supabase (`tests/test_durable.py`, including "local database wiped, booking still there"). **It does nothing until you create the Supabase project, run the SQL and set two environment variables; real Supabase has NOT been tested.** Business API keys and the calls made with them were added to the same store afterwards (hash only; refuses with 503 rather than guessing when the store is down); settings and saved provider keys are still local, see O22. |
| P2 | Booking form told the customer only "Please check the form fields." for any refusal; no length limits on the boxes; no message for a sleeping server, rate limit or timeout. | `tests/test_site.py::BookingPage` (field names and limits match the API model; refusals name the field; script is valid JS) |

## B. Outstanding

Ordered by what matters to a paying customer.

| ID | Item | Severity | Why open / what is needed |
|---|---|---|---|
| O1 | **Render free instance has no disk.** API keys, usage, enquiries, feedback and meeting bookings are wiped on every restart/deploy (Stage 1 H1). | **CRITICAL for commercial use** | Needs a spending decision: paid instance + disk (`render.persistent.example.yaml`) or an external database. Not applied. **Do not take customers or issue API keys before this is decided.** |
| O2 | Dependencies unpinned; no lock file (Stage 1 H6). | HIGH | `pip` index is not reachable from my sandbox, so I cannot honestly produce a lock file. CI uploads the resolved versions of a green build as an artifact; commit that as `requirements.lock` and switch the Dockerfile to it. |
| O3 | **Real-model testing: one English report only (Stage 2 live test).** It returned a partial reading (11/14 sections, 175 s) — see L8 and `REPORT_DESIGN.md`. Hindi/Indic reports, chat, horoscopes, OpenAI and Anthropic providers are untested. | HIGH | Further real-provider tests need your explicit approval and a spend cap. Proposed: ≤ 20 calls, ≤ ₹200. |
| O21 | **Parallel report is implemented and unit-tested only (scripted models). Its real-world speed is NOT yet measured.** Expect up to 3× the Gemini requests per report (watch your Gemini rate limits). | HIGH | One live report after deploy will measure it (needs your go-ahead). `GEMINI_THINKING_LEVEL=low` is an untested further speed-up. |
| O22 | **Admin settings, saved provider keys, anonymous visitors' usage and the dashboard breakdowns still do not survive a restart on the free Render instance.** Business API keys and the calls made with them now can (see P1) once Supabase is connected: **until it is, do not issue business keys.** Not tested against real Supabase. | High (was CRITICAL) | Connect Supabase (re-run `docs/supabase_setup.sql`), then check `/admin/health` shows storage reachable; for everything else, the paid disk (`render.persistent.example.yaml`) or a full PostgreSQL port of `store.py` validated in CI. |
| O23 | **Pay-first (Razorpay) has only been tested against a local imitation of Razorpay**, and its web layer (`pay_routes.py`, deps changes, the report page) could not be run here because FastAPI is not installable in this environment; those HTTP-level tests run in CI/Docker. | High before taking real money | Do one Razorpay *test-mode* payment end to end (steps in `docs/PAY_FIRST.md`), run the suite where FastAPI is installed, then switch to live keys. |
| O4 | HTTP-level tests (FastAPI), astropy/erfa oracle tests and Swiss-Ephemeris comparison never executed anywhere (7 skips). CI will run them for the first time. | HIGH | Libraries unavailable in my sandbox. First CI run may expose failures — expect to fix some. |
| O5 | Pre-1955 Indian births use the IANA offset (not Bombay/Calcutta/railway time); only warned. | MEDIUM | A correct table needs a primary source per place/period; guessing would be worse than a warning. |
| O6 | Quota check and usage recording are not atomic: N simultaneous requests can pass the check together. | MEDIUM | Mitigated by per-identity rate limits and the model concurrency gate. Proper fix = reserve-then-commit usage row; needs a design decision on refunds when a model call fails. |
| O7 | Rate limits, the identical-request cache and the chart index are per process. A second worker/instance multiplies them. | MEDIUM | Fine for one instance. Needs Redis or database-backed counters before scaling out. |
| O8 | Admin page shows 422 errors as raw JSON; not audited line by line in Stage 2. | LOW | Uses its own fetch helper; one-line change to `SD.formatDetail`, not made because the admin page was out of the Batch D scope. |
| O9 | No rendered-browser test of any page (feedback stars, mobile menu, kundli layout on a phone). | MEDIUM | Needs a headless browser in CI (Playwright). |
| O10 | RAG: if the corpus folder is missing, reports are generated ungrounded with a log line only. Chat history sent by the client is untrusted by design (roles can be forged); prompt hardening mitigates, does not eliminate. | MEDIUM | Not changed in Stage 2. Needs: refuse/flag "ungrounded" in the response; server-side history. |
| O11 | Panchang (tithi/yoga/karana/vara) not implemented. | LOW (feature) | Not marketed anywhere in the current pages; add when scoped. |
| O12 | Dead payment/subscription code (~600 lines) and the `X-Subscription-Token` header plumbing remain. | LOW | Deliberately not deleted: removal is irreversible product direction; tag the commit first. |
| O13 | `api.py` is still one large file; `_run_report`/`_run_horoscope` duplicated. | LOW | Splitting without HTTP-level regression tests (O4) is the wrong order. |
| O14 | Docker container runs as root. | LOW | A non-root user breaks writes to a Render disk mounted as root; needs a test on the real host. |
| O15 | CORS default `*`. | LOW | No cookies/credentials are used (`allow_credentials=False`); set `CORS_ORIGINS` to your domains on go-live. |
| O16 | "14 reports" wording on business/faq/pricing pages versus 14 sections of one report. | DECISION | See `REPORT_DESIGN.md`; marketing copy deliberately **not** changed without your decision. |
| O17 | Hindi/Indic reports: static (non-model) sections remain English. | MEDIUM | Needs translated templates or one more model pass. |
| O18 | Keep-warm workflow pings Render every 10 minutes and ignores failures. | LOW | Becomes unnecessary on a paid instance. |
| O19 | Admin brute-force throttling and admin audit log not added. | MEDIUM | Not in Stage 2 scope list; token is long and compared in constant time. |
| O20 | `sanatan_drishti.db` in the working folder and the stray `_to_delete/` and `_sd_snapshot` archive in your OneDrive folder. | LOW | The database is git-ignored and docker-ignored. Deleting files in your OneDrive needs your action (the mount forbids deletes). |
