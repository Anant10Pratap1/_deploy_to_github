# Sanatan Drishti — B2B API Demo Portal

A separate client application that behaves like an external business integrating the Sanatan Drishti
API. It is **not** part of the Sanatan Drishti website. It has its own server and address, and it
calls the API over HTTPS the way a customer's system would.

```
Browser (this page)  ->  portal backend (holds the business token)  ->  Sanatan Drishti API
```

It provides:

- **API configuration:** base URL, business token, connection and authentication status, HTTP code
  and response time.
- **Customer birth details form:** name, date, time and place of birth, gender, English or Hindi.
- **"Generate astrology report":** validates the form, calls `POST /v1/astrology/report` and shows
  the API's real answer.
- **Response viewer:** status, HTTP code, duration, request ID, credits, the rendered report, and the
  formatted and raw JSON.
- **Testing dashboard:** 12 tests, each a real call with a PASS or FAIL verdict from the actual response.

Nothing is simulated. When the API fails, the portal shows the real error.

## Security model

- The business token stays in the portal backend: in the `SD_API_TOKEN` environment variable, or
  typed once into the form and kept in server memory. The browser never receives it, and the page
  JavaScript never contains it.
- Sanatan Drishti's own AI (Gemini) key never leaves the Sanatan Drishti server.
- Without `PORTAL_ACCESS_CODE`, the portal only answers requests from the same machine. On the
  internet it needs an access code, or strangers could spend the business's credits.

## Run locally

```bash
cd b2b_demo_portal
pip install -r requirements.txt
SD_API_BASE=https://sanatan-drishti.onrender.com SD_API_TOKEN=sd_live_... uvicorn app:app --port 8100
# open http://127.0.0.1:8100
```

You can also start it without the variables and enter the base URL and token in the form.

## Deploy on Render (optional)

Create a new Web Service from the same repository with these settings:

| Setting | Value |
| --- | --- |
| Root directory | `b2b_demo_portal` |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn app:app --host 0.0.0.0 --port $PORT` |
| Environment | `SD_API_BASE=https://sanatan-drishti.onrender.com`, `SD_API_TOKEN` (secret), `PORTAL_ACCESS_CODE` (secret) |

## Tests

`tests/e2e_b2b_portal.py` starts the Sanatan Drishti API and this portal as two separate processes,
then drives the portal in Chromium. It covers configuration, a report, Hindi, all 12 dashboard tests,
key revocation, the monthly limit, token leakage and the access code.
