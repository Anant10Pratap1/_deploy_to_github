# Sanatan Drishti — Stage 2 test, integration, security and performance results

Status words: **PASS** (executed, passed) · **FAIL** · **BLOCKED** (cannot run in my sandbox; named
reason) · **NOT RUN** (needs your approval or a live system). Nothing below is marked PASS unless
it was executed in this working copy.

Environment: Linux sandbox, Python 3.13, Node 22, no astropy / fastapi / pyswisseph / langchain
packages installed, PyPI not reachable, no live model access.

## 1. Automated suite

`python tests/run_all_tests.py` after the last change:

| Measure | Stage 1 baseline | Now |
|---|---|---|
| Test methods | 157 | **686** |
| Individually checked inputs | 235,257 | **408,387** |
| Failures / errors | 0 / 0 | **0 / 0** |
| Skipped | 4 | 7 |
| Wall time | 4.5 s | 12.1 s |

The suite was run after every batch; each batch was committed only with a green run.

The **7 skips are not passes**:

| Skipped | Why | Where it will run |
|---|---|---|
| astropy oracle tests (precision vs erfa/astropy) | astropy not installable here | CI (first execution anywhere — **BLOCKED**) |
| Swiss Ephemeris comparison | `pyswisseph` not installable here | CI only if added to requirements (not yet) |
| FastAPI HTTP-level checks (headers on real responses, health, page serving) | fastapi not installable here | CI (**BLOCKED**) |
| `Asia/Calcutta` alias test | this machine's tz database lacks the alias | CI / Docker |

## 2. What the new Stage 2 tests cover

| Area | File | Kind |
|---|---|---|
| Birth date/time/name/place validation, time-zone audit | `test_birthinput.py` | unit, boundary |
| Guna Milan, numerology | `test_guna_milan.py`, `test_numerology.py` | unit, property |
| Forecast approximation bound | `test_ephem_approx.py` | measured against 21 golden charts |
| Yoga detection, Gochara horoscope, kundli drawing | `test_yoga_detection.py`, `test_horoscope.py`, `test_kundli.py` | unit + independent re-derivation on 20,000 random charts (yogas) |
| LLM reply judgement, provider chain, deadline, cache, metering, prompt hygiene | `test_llm_hardening.py`, `test_llm_reports.py` | scripted fake models, real sqlite |
| Site files, generated-page freshness, served-page substitution, Host-header injection | `test_site.py` | static + Node executing the shipped `app.js` |
| Database settings, quota-query plan, backup, prune guards | `test_store_ops.py` | real sqlite files |
| Ignore files, deployment blueprints, CI file | `test_repo_hygiene.py` | static (asserts what the files say, not how hosts behave) |

Regression-sensitivity ("does the test fail without the fix?") was demonstrated for: Kemadruma
conjunction, Lakshmi trikona, kundli stellium label layout, mobile-nav idempotence, status-message
sanitizing, the old-vs-new quota-query results.

## 3. Integration results

| Check | Result |
|---|---|
| `report_service.generate_report` end to end with scripted models (clean reply, truncated, blocked, empty, partial prefix, fallback to 2nd/3rd model, deadline) | **PASS** |
| `astro_service` ↔ birth validation ↔ report builder (stubbed ephemeris) | **PASS** |
| Frontend field names vs `astro_service` output (static comparison) | **PASS** |
| `app.js` executed under Node: sanitizer, markdown, nav, status messages, 422 formatting, date limits | **PASS** |
| Every served page exists, has one `<h1>`, valid local links, canonical token, no dead endpoint | **PASS** |
| FastAPI app start-up, every endpoint via HTTP, schema match between frontend payloads and request models | **BLOCKED** (fastapi) — runs in CI |
| Docker build + container health + sample chart | **NOT RUN** this stage (Docker exists only on your Windows host; CI job `docker` is the first automated run) |
| Real Gemini report on the deployed site (English, 1 call) | **PARTIAL / FAIL on timing** — 11 of 14 sections after 175 s via `gemini-3.5-flash-lite`; primary and second model timed out at 45 s; `gemini-2.0-*` 404. Fixed in code (bug register L8), **fix not yet re-tested live** |
| Real Hindi report, chat, horoscope; OpenAI / Anthropic providers | **NOT RUN** — needs your approval and a spend cap |
| Rendered-browser checks (mobile menu on a phone, feedback stars, kundli on small screens) | **NOT RUN** |
| `selftest.py` (123 checks) | **BLOCKED** (needs astropy); added to CI as informational |

## 4. Security results

| Check | Result |
|---|---|
| Proxy-header spoofing cannot change identity or plan | **PASS** (`test_security_identity.py`) |
| Placeholder secrets refused | **PASS** |
| XSS payload corpus (50 payloads, also wrapped in markdown) rendered inert under Node | **PASS** |
| CSP: no `unsafe-inline`/eval for scripts, every shipped inline script hash-allowed, injected script not allowed | **PASS** |
| `chart_id` not derivable from birth details | **PASS** |
| SSRF: metadata service, loopback, private ranges, disguised spellings, DNS-to-private, redirects | **PASS** |
| Host-header injection into served pages | **PASS** (`test_site.py::PageServing`) |
| Hard-coded secret scan (patterns for Google, OpenAI-style, GitHub, private-key blocks, `sd_live_` keys) over tracked files | **PASS** — 0 hits (also a CI step) |
| SQL injection | **PASS** by review — all queries are parameterized; no new string-built SQL (the one f-string in `integrity_check` interpolates a fixed table list) |
| Dependency vulnerability scan (pip-audit) | **BLOCKED** (PyPI unreachable); not in CI yet — recommended addition |
| Penetration test of the deployed site | **NOT RUN** (no deployment; would need your approval) |
| HTTP-level header/response checks | **BLOCKED** (fastapi) — CI |

## 5. Performance results (measured here, in-process; not a load test)

| Measurement | Result |
|---|---|
| Full test suite | 8.2 s |
| Quota query for a visitor with ~100 usage rows (300,000-row table) | 0.03–0.10 ms (dominated by opening the connection) |
| Same query for a business key with 200,000 rows (≈15,000 this month) | 18 ms before → 6.4 ms now |
| Sanitizing a 108 KB report page, 20 repetitions in Node (incl. process start) | 107 ms total |
| Live latency of chart, report and chat; memory on a 512 MB instance; behaviour under concurrent users; cold start | **NOT RUN** — needs the real stack. Stage 1's worry (model calls holding workers and starving `/api/health`) is mitigated by the concurrency gate and the 150 s total deadline, but not load-tested |

## 6. Known gaps in this evidence

1. The strongest precision claims (positions to arcseconds) rest on internal consistency and textbook
   checks; the external oracle tests have never been executed anywhere.
2. Every model-facing automated test uses scripted replies. Real-model behaviour was observed once
   (one English report, see section 3); Indic output, chat and horoscopes are unmeasured.
3. A green suite here says the pure logic is right and the wiring was read; it does not say the web
   application starts. CI will say that for the first time.
