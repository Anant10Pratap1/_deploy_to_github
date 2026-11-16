# Sanatan Drishti — production-readiness assessment (end of Stage 2, batches A–E)

**Verdict: ready for a controlled, demo-grade public launch once the CI run is green; not yet ready
to take paying customers or issue API keys.** Two things stand between the current state and a
defensible commercial launch, and both need a decision or approval from you rather than more code:

1. **Persistence (O1).** On Render's free instance every restart or deploy erases API keys, usage,
   enquiries and meeting bookings. A customer's key would simply stop working. Fix = paid instance
   with a disk (`render.persistent.example.yaml`) or an external database. Not applied.
2. **A real-model trial (O3).** All model handling is proven against scripted replies; nobody has
   yet watched a real provider produce a full 14-section reading in the languages you sell. This needs
   your approval and a spend cap.

Everything else below is verified or honestly labelled.

## Scorecard (0–10; Stage 1 → now)

| Area | Stage 1 | Now | Basis |
|---|---|---|---|
| Security | 3 | **7** | Both CRITICAL and all HIGH findings except persistence fixed with tests; per-process rate limits (O7), non-atomic quota (O6), no admin throttling (O19), no HTTP-level test yet (O4) |
| Backend architecture | 6 | 6.5 | Same shape; errors and identity hardened; `api.py` still one file (O13) |
| Frontend | 4 | 6.5 | XSS closed, dead UI removed, navigation/stars/sample/validation fixed; no rendered-browser tests (O9), admin page unaudited (O8) |
| Database | 5 | 6 | WAL, version, index-friendly queries, backup/check tooling, opt-in pruning; still ephemeral on the free host (O1) |
| AI integration | 5 | 7 | Output limits, validation, partial recovery, fallback with deadline, cache, metering; **never run against a real model** (O3) |
| Astronomy engine | 7 | 7 | Unchanged core; external oracle still never executed (O4) |
| Jyotish engine | 5 | 7 | Guna Milan, numerology, Kemadruma, CLI Lagna fixed; consumer modules now tested; no Panchang (O11), pre-1955 India only warned (O5) |
| Report generation | 4 | 6.5 | Validated, partial-safe, cached; 14-sections-vs-14-reports wording unresolved (O16) |
| Testing | 5 | 7 | 529 methods / 408k inputs, CI defined; 7 skips and everything HTTP/Docker/browser/live-model unexecuted |
| Deployment | 3 | 5.5 | CI, ignore rules, persistence blueprint, backup tooling; unpinned dependencies (O2), nothing deployed or verified on a live host |
| Performance | 4 | 4.5 | Query and gate improvements; **no load or latency test exists** |

These are my judgement of the evidence in this folder, not a measurement.

## Launch checklist

Do these in order. Items marked ☐ need you.

1. ☐ Push this repository to GitHub; confirm the CI run is green. Expect the first run to surface
   failures in the tests that could not run here (HTTP-level, astropy oracle). Send me the log and
   I will fix them.
2. ☐ Commit the `resolved-requirements` artifact of that green run as `requirements.lock`; I will then
   point the Dockerfile at it (O2).
3. ☐ Decide persistence (O1). Until then: demo only, no API keys issued to customers.
4. ☐ In the Render dashboard set `PUBLIC_BASE_URL`, `ADMIN_TOKEN` (≥ 24 random characters),
   `SD_SECRET_KEY`, the model key, and `CORS_ORIGINS` for your domain. Rotate any key that has ever
   been in a file you shared.
5. ☐ Approve a bounded real-model trial (proposal: ≤ 20 calls, ≤ ₹200: one full reading each in
   English and Hindi, one chat, one horoscope, one failure case). I will report tokens, latency and
   partial-reading rate, and adjust `LLM_MAX_OUTPUT_TOKENS` or split the report (`REPORT_DESIGN.md`).
6. ☐ Decide the "14 reports" wording (O16).
7. First deploy, then verify with real requests: `/api/health` is 200 and trimmed; a chart and a
   reading complete; `Content-Security-Policy` is present; the page source shows your real domain in
   `canonical`; after a restart the database is still there.
8. Take a backup (`python store.py backup /data/backups/launch.db`) before any plan or region change.

## Operating notes

* `python store.py check` — integrity, schema version, row counts.
* `python store.py backup <file>` — safe while the server runs; never overwrites.
* `python store.py prune <days>` — dry run; `--yes` deletes old `usage` rows only, never < 35 days.
* Logs: a reading that falls back, is truncated, or is served partial is logged with the model name and
  the reason; watch for "unusable reply" and "serving a partial reading".
* Cost control levers, in order of effect: `FREE_DAILY_REPORT_LIMIT`, `REPORT_CACHE_SECONDS`,
  `LLM_MAX_OUTPUT_TOKENS`, `LLM_TOTAL_DEADLINE_SECONDS`.
* Honest product statements the site can safely make: positions and the chart are calculated by
  astronomical software; interpretations are written by a language model from those numbers and are
  traditional indications, not predictions; forecasts are approximate and labelled so.
