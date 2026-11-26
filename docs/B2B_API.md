# Sanatan Drishti Business API

Vedic astrology for your product: birth charts calculated from real ephemeris data (sidereal,
Lahiri ayanamsa, whole-sign houses) and written readings in English, Hindi and eight other Indian
languages.

- **Base URL:** `https://sanatan-drishti.onrender.com`
- **Format:** JSON over HTTPS
- **Machine-readable spec:** `GET /v1/openapi.json` (OpenAPI 3, business endpoints only)

## How it works

```
Your website  ->  YOUR backend (holds the API key)  ->  Sanatan Drishti API
                                                       1. checks your API key
                                                       2. calculates the chart (astronomy engine)
                                                       3. writes the reading (AI, on our servers)
                                                       4. returns JSON
Your website  <-  YOUR backend  <-  JSON report
```

The planetary positions are astronomical calculations. The written reading is traditional Jyotish
interpretation produced by an AI model from those calculated values; it is offered for reflection
and does not predict guaranteed events. Present it to your customers that way.

## Authentication

Every business call carries your API key in a header:

```
X-API-Key: sd_live_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

`Authorization: Bearer sd_live_...` is accepted too.

- You receive the key **once**, when it is issued. We store only a hash of it and cannot show it again;
  if it is lost, ask for a new one (the old one is revoked).
- **Keep the key on your server.** Never put it in browser JavaScript, a mobile app or a public
  repository: anyone who has it can spend your credits. Call the API from your backend and pass the
  result to your page.
- A revoked or unknown key gets `401` immediately.

## Endpoints

| Method | Path | What it does | Uses AI | Credits |
| --- | --- | --- | --- | --- |
| POST | `/v1/astrology/report` | Full report for one customer (recommended) | yes | 1 |
| POST | `/v1/report` | Same report, older flat format | yes | 1 |
| POST | `/v1/chart` | Calculated chart only (planets, houses, nakshatras, dasha) | no | 1 |
| POST | `/v1/kundli` | Kundli chart image (SVG) | no | 1 |
| POST | `/v1/guna-milan` | 36-point Ashtakoot marriage matching | no | 1 |
| POST | `/v1/horoscope` | Daily / monthly / yearly horoscope from real transits | yes | 1 |
| GET | `/v1/usage` | This key's calls this month and its limit | no | 0 |
| GET | `/api/health` | Service status (no key needed) | no | 0 |

## Generate a report

`POST /v1/astrology/report`

```json
{
  "customer": {
    "name": "Test Customer",
    "date_of_birth": "1995-05-15",
    "time_of_birth": "10:30",
    "place_of_birth": "Meerut, Uttar Pradesh, India",
    "gender": "male"
  },
  "language": "English"
}
```

| Field | Required | Format |
| --- | --- | --- |
| `customer.name` | yes | 1-120 characters |
| `customer.date_of_birth` | yes | `YYYY-MM-DD` or `DD-MM-YYYY` |
| `customer.time_of_birth` | yes | `HH:MM` (24-hour) or `10:30 AM`, local time at the birthplace |
| `customer.place_of_birth` | yes | City, state, country. The time zone (including historical and daylight-saving rules) is worked out from the place. |
| `customer.gender` | no | `male`, `female`, `other`, `unspecified`. Echoed back for your records; a Vedic birth chart does not depend on it. |
| `language` | no (English) | `English`, `Hindi`, or a code: `en hi ta te mr ml kn or bn gu` |

**Success (200)**

```json
{
  "success": true,
  "request_id": "9f1c2d...",
  "data": {
    "customer": {"name": "Test Customer", "gender": "male"},
    "language": "en",
    "report": "## 1. Birth Profile\n...",
    "sections": ["..."],
    "reading_complete": true,
    "reading_unavailable": false,
    "missing_sections": [],
    "model": "gemini-3.6-flash",
    "chart": {"ascendant": {}, "planets": {}, "houses": {}, "dasha": {}, "...": "..."}
  },
  "usage": {"credits_consumed": 1, "calls_this_month": 12, "monthly_limit": 500, "remaining_this_month": 488},
  "meta": {"processing_ms": 21400, "api_version": "2026-11-26"}
}
```

Billing rules:

- A complete report costs 1 credit.
- The same request repeated within a few minutes is answered from cache and costs 0.
- If the AI could not complete every section, the report is still returned with
  `reading_complete: false` and the missing sections named, and it costs 0.
- If the AI is unavailable, you get the full calculated chart with `reading_unavailable: true`,
  and it costs 0.
- Failed calls (bad input, errors) are recorded for your support history but never charged.

A full report takes about 15-60 seconds (the AI writes 14 sections). Set your HTTP timeout to at
least 120 seconds.

## Errors

Every error from `/v1/astrology/report` (and every unknown `/v1/...` path) has the same shape:

```json
{
  "success": false,
  "request_id": "9f1c2d...",
  "error": {"code": "invalid_request", "status": 422, "message": "customer.date_of_birth: Field required",
            "details": [{"field": "customer.date_of_birth", "message": "Field required"}]}
}
```

| HTTP | `error.code` | Meaning | What to do |
| --- | --- | --- | --- |
| 401 | `unauthorized` | Missing, unknown or revoked key | Check the `X-API-Key` header |
| 404 | `not_found` | No such endpoint | Check the path |
| 422 | `invalid_request` | A field is missing or impossible (a date that does not exist, an unknown place) | Show `error.message` to the user |
| 422 | `unsupported_language` | Language not supported | Use one listed above |
| 429 | `rate_limited` | Too many requests this minute | Wait `Retry-After` seconds |
| 429 | `monthly_limit_reached` | The key used its monthly allowance | Ask us to raise the limit |
| 503 | `service_unavailable` | Temporary outage (AI provider or database) | Retry after `Retry-After`; nothing was charged |
| 500 | `server_error` | Unexpected error | Retry once; quote the `request_id` to support |

The other `/v1/*` endpoints return the same HTTP statuses with a `{"detail": "..."}` body.

## Limits, request IDs and headers

- **Per minute:** 60 requests per key by default (can differ per contract). Every keyed response
  carries `X-RateLimit-Limit` and `X-RateLimit-Remaining`; a `429` carries `Retry-After`.
- **Per month:** set per key. Check it any time with `GET /v1/usage`, or read the `usage` block of
  each report.
- **Request IDs:** every response carries `X-Request-ID`. Send your own `X-Request-ID` (8-64 characters:
  letters, digits, `.` `_` `-`) to link our logs to your order number. Quote it when you contact support.

## Integration steps

1. Ask Sanatan Drishti for a business key, with your business name and expected monthly volume.
2. Store the key as a secret on your server, for example in the `SANATAN_DRISHTI_API_KEY` environment variable.
3. Check the connection: `GET /api/health` and `GET /v1/usage` with the key. Both should return 200.
4. Collect name, date, time and place of birth (plus optional gender and language) in your own form.
5. From your backend, call `POST /v1/astrology/report` with a timeout of at least 120 seconds.
6. If `success` is `true`, show `data.report` (Markdown) and store `request_id`. If `false`, show
   `error.message` and log `request_id`.
7. Watch `usage.remaining_this_month`, and handle `429` by waiting `Retry-After` seconds.

## Examples

### cURL

```bash
curl -sS https://sanatan-drishti.onrender.com/v1/astrology/report \
  -H "X-API-Key: $SANATAN_DRISHTI_API_KEY" \
  -H "Content-Type: application/json" \
  --max-time 150 \
  -d '{"customer":{"name":"Test Customer","date_of_birth":"1995-05-15","time_of_birth":"10:30",
       "place_of_birth":"Meerut, Uttar Pradesh, India","gender":"male"},"language":"Hindi"}'
```

### Python (server side)

```python
import os
import requests

API = "https://sanatan-drishti.onrender.com"
KEY = os.environ["SANATAN_DRISHTI_API_KEY"]          # never hard-code it

def astrology_report(name, dob, tob, place, language="English", gender=None, order_id=None):
    reply = requests.post(
        f"{API}/v1/astrology/report",
        headers={"X-API-Key": KEY, **({"X-Request-ID": order_id} if order_id else {})},
        json={"customer": {"name": name, "date_of_birth": dob, "time_of_birth": tob,
                           "place_of_birth": place, "gender": gender}, "language": language},
        timeout=150,
    )
    body = reply.json()
    if not body.get("success"):
        raise RuntimeError(f"{body['error']['code']}: {body['error']['message']} "
                           f"(request {body['request_id']})")
    return body["data"]["report"], body["usage"]
```

### Node.js (server side, Node 18+)

```javascript
const API = "https://sanatan-drishti.onrender.com";

export async function astrologyReport(customer, language = "English") {
  const reply = await fetch(`${API}/v1/astrology/report`, {
    method: "POST",
    headers: { "X-API-Key": process.env.SANATAN_DRISHTI_API_KEY, "Content-Type": "application/json" },
    body: JSON.stringify({ customer, language }),
    signal: AbortSignal.timeout(150000),
  });
  const body = await reply.json();
  if (!body.success) {
    const retry = reply.headers.get("retry-after");
    throw new Error(`${body.error.code}: ${body.error.message} (request ${body.request_id}${retry ? `, retry in ${retry}s` : ""})`);
  }
  return body; // body.data.report, body.usage
}
```

## Demo client

`b2b_demo_portal/` is a working example client: a separate website, with its own backend holding
the key, a customer form, a response viewer and a 12-test dashboard. See its README.

## Support

Quote the `request_id` of the call. Sanatan Drishti never asks for your API key in email or chat.
