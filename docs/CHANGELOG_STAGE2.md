# Sanatan Drishti — Stage 2 change log

Baseline: the Stage 1 audited state (git commit `40b0736`). Every change below
is a commit in this repository; `git show <hash>` is the exact diff. Nothing was
rebuilt from scratch and no existing endpoint was removed.

Test totals: Stage 1 baseline 157 test methods / 235,257 checked inputs →
now **529 test methods / 408,387 checked inputs, 0 failures, 7 skipped**
(see `TEST_RESULTS_STAGE2.md` for what the skips are).

## Batch A — critical security (commits 4d7159c, 0e4e27c, 99fb8f8)

| Change | Files |
|---|---|
| Visitor identity is the Nth entry from the *right* of `X-Forwarded-For`, N = `SD_TRUSTED_PROXY_HOPS`; uvicorn's own proxy-header handling is switched off. A forged header can no longer pick another identity or the unmetered plan. | `clientip.py`, `deps.py`, `Dockerfile`, `render.yaml` |
| "Local development" privileges require a loopback peer *and* a non-public deployment; `PUBLIC_DEPLOYMENT=true` is set in `render.yaml`. | `config.py`, `deps.py` |
| Placeholder secrets (`change-me…`, the `.env.example` admin token, `yourdomain.com`) count as unset and are refused. | `config.py` |
| Allow-list HTML sanitizer for everything rendered with `innerHTML` (model output, chat, stored reports) and a hash-based Content-Security-Policy with the other standard headers; API docs are off on a public deployment. | `web/app.js`, `security_headers.py`, `api.py` |
| `chart_id` is an unguessable capability identifier instead of a hash of name/date/time/place that anyone knowing those four facts could recompute (commit 99fb8f8, tests in `tests/test_security_chart_id.py`). | `rag/chart_index.py`, `api.py` |
| SSRF guard for admin-registered HTTP tools. | `netguard.py`, `integrations.py` |
| Rate limits per identity and a concurrency gate on model calls, so slow providers cannot starve `/api/health`. | `ratelimit.py`, `deps.py` |
| Public error answers are generic; details only in server logs; `/api/health` shows only what a monitor needs (503 when the engine failed to load). | `api.py` |

## Batch B — engine and Jyotish correctness (commits a7264e3 … 1ef2daf)

| Change | Files |
|---|---|
| Guna Milan: Mercury–Saturn friendship, neutral/enemy half-points, Bhakoot cancellation corrected against the project's own friendship table; first unit tests for the module. | `guna_milan.py`, `tests/test_guna_milan.py` |
| Numerology: master numbers 11/22/33 now map to a ruling planet and are shown in the report. | `numerology.py`, `report_builder.py` |
| CLI path returned the Descendant as the Lagna (180° error); now uses the verified formula. | `astro.py`, `angles.py` |
| Birth-date parsing: two-digit years and future dates are refused with an actionable message; years < 1900 refused. | `birthinput.py`, `astro_service.py` |
| Historical time zones: the offset actually applied is reported with warnings for pre-1955 India (Bombay/Calcutta/railway time), daylight-saving ambiguity, local-mean-time offsets. Nothing is silently "corrected". | `birthinput.py`, chart response `birth_profile.time_warnings`, demo/report pages |
| Forecast windows (`ephem_approx`) are labelled with their measured accuracy; bound measured against the 21 golden charts. | `jyotish/ephem_approx.py`, `jyotish/timing.py` |
| Kemadruma yoga: conjunction rule fixed; stellium labels no longer run off the kundli diagram. First tests for yoga detection, horoscope (Gochara) and kundli. | `yoga_detection.py`, `kundli.py`, tests |
| Golden fixtures carry a provenance note (captured before the precision upgrade). | `tests/fixtures_engine.py` |
| Name and place text are reduced to what a name/place contains (prompt-injection hygiene). | `birthinput.py` |

## Batch C — language-model engineering (commit cb1e97c)

| Change | Files |
|---|---|
| Output-token limits for all three providers (`LLM_MAX_OUTPUT_TOKENS`, `CHAT_MAX_OUTPUT_TOKENS`). | `config.py`, `llm_provider.py` |
| Every reply is judged: empty, too short, truncated, safety-blocked, sections missing/empty. A bad reply moves to the next model; it is no longer published as a finished reading. | `llm_guard.py`, `llm_provider.py` |
| Section matching is by heading *number* first, so translated reports validate. | `llm_guard.py` |
| A usable partial reading (clean prefix of sections) is shown with an honest notice and flagged `reading_complete=false`. | `report_service.py` |
| Total deadline across all attempts and fallbacks (`LLM_TOTAL_DEADLINE_SECONDS`). | `llm_provider.py` |
| Token usage (input/output/model) recorded per call for metering. | `store.py`, `report_service.py` |
| Identical-request cache with single-flight (concurrent duplicates make one model call). | `report_cache.py` |
| A non-Gemini active provider no longer needs a Gemini key. | `api.py` |
| Tool failures return fixed text to the model; details stay in server logs. The prompt states the facts block is data, not instructions. | `agent_graph.py`, `report_service.py` |
| Numeric env settings can never stop the server booting. | `config.py` |

## Batch D — front end (commit f2f0854)

| Change | Files |
|---|---|
| Report page: dead "access token" panel and `showUpsell` removed (no `/api/me` exists; tokens were ignored server-side). Time-zone warnings and partial-reading notice are shown. | `site_pages.py`, `web/report.html` |
| Mobile menu no longer opens and shuts in the same click (init is idempotent). | `web/app.js` |
| Feedback stars were unclickable (CSS class collision with the decorative `.stars` layer). | `web/feedback.html` |
| Sample page reads the fields the API actually returns. | `site_pages.py`, `web/sample.html` |
| 422 validation errors become readable sentences; status messages pass through the sanitizer; birth-date inputs have min/max. | `web/app.js` |
| Demo: stale `chart_id` cleared on each run; groom/bride defaults no longer swapped; warnings shown. | `web/demo.html` |
| Canonical/Open-Graph URLs are filled in per request from `PUBLIC_BASE_URL` (or a validated request origin); no more `yourdomain.com` / mixed hosts. | `pageserve.py`, `build_site.py`, `api.py`, all pages |

## Batch E — operations (this commit)

| Change | Files |
|---|---|
| SQLite: WAL journal, busy timeout, schema version (`PRAGMA user_version`), composite `(identity, created_at)` index, quota queries rewritten as index-usable ranges. | `store.py` |
| `python store.py check | backup <file> | prune <days> [--yes]`: integrity check, online backup, opt-in usage pruning (dry run by default, never < 35 days, usage rows only). Nothing runs automatically. | `store.py` |
| CI (`.github/workflows/ci.yml`): full suite, generated-pages-up-to-date check, secret scan, tracked-runtime-state check, resolved-dependency record, Docker build + health smoke test. Never deploys, never calls a paid model. | `.github/workflows/ci.yml` |
| `.gitignore` / `.dockerignore`: `.env.*`, SQLite WAL files, chart index, backups, logs, CI/BAT files kept out of the repo/image; a test artifact (`ml_data/charts/abc123.json`) is no longer tracked, and the test that wrote it now uses a temp folder. | `.gitignore`, `.dockerignore`, `tests/test_llm_reports.py` |
| `render.persistent.example.yaml`: ready-to-adopt blueprint with a persistent disk (not applied; needs a paid instance type — your decision). | new file |
| `FREE_DAILY_REPORT_LIMIT` parses safely; business contact details overridable by env. | `config.py`, `api.py`, `.env.example` |
