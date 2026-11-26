# B2B API integration — audit, fixes and test results (26 Nov 2026)

## What was audited

| Part | Finding |
| --- | --- |
| Backend | FastAPI app (`api.py`) served by uvicorn. Docker is used for the image; Render runs it (free plan). |
| Business auth | `X-API-Key` or `Authorization: Bearer`. Only SHA-256 hashes are stored, in Supabase when configured. Keys are checked on every call (20 s cache), and a revoked key fails at once. |
| Key lifecycle | Issue (shown once), label, monthly limit, revoke, per-minute rate limit, rotate (CRM), last used. All of it already existed. |
| Usage | Each `/v1` call is recorded with ok or failed. Only ok calls count against the limit. |
| Engine | `astro_service` / `jyotish` compute the chart. The model only writes the reading (`report_service` -> `llm_provider.invoke_active`, Gemini 3.6-flash with fallbacks). The model key stays in `config`, read from the environment. |
| Health | `GET /api/health` is unchanged and public, without internal detail. |
| Swagger | `/docs` is off on the public site (a Stage 1 security decision, kept). A business-only spec was added at `/v1/openapi.json`. |

## Bugs found and fixed

1. **Unknown business endpoint.** It returned a bare `{"detail":"Not Found"}`. Unknown `/v1/...`
   paths now return the JSON error envelope with a request ID. Website 404s are unchanged.
2. **No request IDs.** Nothing tied a failed call to a log line. Every response now carries
   `X-Request-ID`, and the caller's own ID is echoed back if it's safe.
3. **Headers hidden from browsers.** CORS didn't expose response headers, so a browser on another
   site couldn't read the request ID or the rate-limit headers. They're now exposed.
4. **No rate-limit headers.** The per-minute limit existed, but clients couldn't see how much was
   left. `X-RateLimit-Limit` and `X-RateLimit-Remaining` are now on every keyed response.
5. **Misleading usage log.** An impossible date or an unknown place was logged as "bad language".
   It's now logged as "invalid input".
6. **Admin couldn't see per-key activity.** The API keys tab showed no usage per key. It now shows
   this month's ok calls, failed calls and calls left.
7. **Inconsistent request and response shape.** Errors came back as `detail` strings with no
   envelope, and there was no credit information. Added `POST /v1/astrology/report`, described
   below. `/v1/report` is unchanged.
8. **Portal status styling.** In the demo portal, the status value was styled like a label.
   Found by the end-to-end test and fixed.

Fixed earlier in this project:

- `/v1/usage` reported the plan's limit instead of the key's own limit.
- The 429 message named the plan instead of the key's limit.
- The auth prefix for business services was sent wrongly.
- Settings were lost on restart.

## What was added

- `b2b_api.py`:
  - `POST /v1/astrology/report`: a nested `customer`, language by name or code, optional
    `gender` (echoed back), and the envelope `{success, request_id, data, usage, meta}` or
    `{success:false, request_id, error{code,status,message,details}}`.
  - `credits_consumed` is measured, not assumed. A cache hit, a partial reading or a chart-only
    fallback costs 0.
  - `GET /v1/openapi.json`: business routes only.
- `/developers`: the public API guide, generated from `docs/B2B_API.md`.
- `b2b_demo_portal/`: the separate client application, described in its README.

## Automated tests

| Suite | Kind | Result |
| --- | --- | --- |
| `tests/run_all_tests.py` (incl. new `test_b2b_api.py`, 16 tests) | unit + integration; **model mocked** | 1,062 run, 0 failures |
| `tests/e2e_b2b_portal.py` | real API server + portal as a separate process + Chromium; **model inside the API mocked** | 37 / 37 |
| `tests/e2e_admin_client.py` (2 rounds) | admin panel + client site + restart on an empty disk; model mocked | 70 / 70 |
| `tests/ui_prestage5.py` | whole website in Chromium | 90 / 90 |

The 12 dashboard tests all passed against the local API:

1. health
2. valid token
3. invalid token (401)
4. missing token (401)
5. valid birth details (200)
6. missing details (422)
7. invalid date/time (422)
8. unsupported language (422)
9. invalid endpoint (404)
10. AI integration
11. report generation
12. usage and rate-limit headers

They aren't hard-coded. When the key is revoked, "Valid API token" turns FAIL with 401.

### Not yet tested live

- **Real Gemini through the API.** Tests 10 and 11 ran with the model mocked, because this
  sandbox has no Gemini key and can't reach onrender.com. The live site reports the agent and the
  interpretation as configured (`/api/health`, `/api/agent`). The real check is to run the portal's
  dashboard against `https://sanatan-drishti.onrender.com` with a real business key, after this
  code is deployed.
- **Real geocoding.** Places are resolved by the offline atlas in tests. The live site geocodes real
  place names such as "Meerut, Uttar Pradesh, India".

## Security findings

| Finding | Status |
| --- | --- |
| Business token in browser JavaScript | The portal keeps it server-side; its responses and JS were checked automatically. Docs tell businesses to call from their backend. |
| Gemini key exposure | Never in any response; checked by a test. |
| Key storage | Hash only, shown once, revocable. |
| Unauthorized `/v1` and admin access | 401, tested. |
| Rate limiting | Per key per minute (429 + Retry-After), plus a monthly limit. Both tested. |
| CORS `*` on the API | Acceptable because auth is a header key, not cookies (`allow_credentials=False`). Businesses should still call from their backend. |
| Public demo portal | Without `PORTAL_ACCESS_CODE` it refuses non-local callers, so it can't spend credits for strangers. |
| Interactive `/docs` on the public site | Kept off; the business spec is public instead. |
| Request ID header | Only `[A-Za-z0-9._-]{8,64}` is echoed back; anything else is replaced. |

## Remaining issues

- On the free Render plan, a cold start takes 30-60 s and the first call can time out. A paid
  instance, or the existing keep-warm workflow, avoids this.
- A full report takes 15-60 s (one model call writing 14 sections). Businesses need a timeout of
  120 s or more; this is documented.
- Gender is accepted but has no effect on the calculation, and the docs say so.
- `/v1/chart`, `/v1/report` and the other older endpoints keep their flat `{"detail": ...}` errors
  for compatibility. Only the new endpoint uses the envelope.
