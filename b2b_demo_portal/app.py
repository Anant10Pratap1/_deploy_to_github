"""
SANATAN DRISHTI - B2B API DEMO PORTAL (a separate client application)

This is what an external business's website looks like when it integrates Sanatan Drishti. It is
NOT part of the Sanatan Drishti site: it runs as its own server, on its own address, and talks to
the Sanatan Drishti API over HTTPS exactly as a customer's system would.

    Browser (this portal's page)  ->  this portal's backend  ->  Sanatan Drishti API

The business API token lives only in this backend (an environment variable, or typed once into the
configuration form, kept in server memory and never sent back to the browser). The browser never
sees it, and it never sees Sanatan Drishti's own Gemini key (that stays on the Sanatan Drishti
server). Every result shown is the API's real answer - status, body, request ID and timing - and
every test is PASS or FAIL from a real call. Nothing is simulated.

Run:
    pip install -r requirements.txt
    SD_API_BASE=https://sanatan-drishti.onrender.com SD_API_TOKEN=sd_live_... \\
        uvicorn app:app --port 8100
Optional:
    PORTAL_ACCESS_CODE=some-long-code   when the portal itself is on the internet: every call to
                                        this backend must carry it, so strangers cannot spend
                                        the business's API credits
"""

from __future__ import annotations

import hmac
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"

app = FastAPI(title="Sanatan Drishti - B2B API Demo Portal", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

_lock = threading.Lock()
_config: Dict[str, Any] = {
    "base_url": (os.getenv("SD_API_BASE") or "").strip().rstrip("/"),
    "token": (os.getenv("SD_API_TOKEN") or "").strip(),
    "token_source": "environment" if os.getenv("SD_API_TOKEN") else "",
}
ACCESS_CODE = (os.getenv("PORTAL_ACCESS_CODE") or "").strip()

REPORT_TIMEOUT = float(os.getenv("PORTAL_REPORT_TIMEOUT", "150"))
SHORT_TIMEOUT = 30.0
_URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?$")

SAMPLE_CUSTOMER = {"name": "Test Customer", "date_of_birth": "1995-05-15", "time_of_birth": "10:30",
                   "place_of_birth": "Meerut, Uttar Pradesh, India", "gender": "male"}


@app.middleware("http")
async def _headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; style-src 'self' https://fonts.googleapis.com; "
                                "font-src https://fonts.gstatic.com; script-src 'self'; frame-ancestors 'none'")
    return response


_LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}


def _guard(request: Request, code: Optional[str]) -> None:
    """With PORTAL_ACCESS_CODE set, every call must carry it. Without one, the portal only answers
    on this machine: on the internet, an open portal would let anyone spend the stored API token."""
    if ACCESS_CODE:
        if not (code and hmac.compare_digest(code.encode(), ACCESS_CODE.encode())):
            raise HTTPException(status_code=401, detail="Portal access code missing or wrong.")
        return
    host = request.client.host if request.client else ""
    if host not in _LOCAL:
        raise HTTPException(status_code=403, detail="This portal is reachable from outside this machine, so it "
                            "needs PORTAL_ACCESS_CODE set before it can be used.")


def _settings():
    with _lock:
        return _config["base_url"], _config["token"]


def _hint(token: str) -> str:
    return ("…" + token[-4:]) if len(token) >= 12 else ""


# ----------------------------------------------------------------------
# Talking to Sanatan Drishti
# ----------------------------------------------------------------------

def call_api(method: str, path: str, *, token: Optional[str] = "__configured__", json_body: Any = None,
             timeout: float = SHORT_TIMEOUT) -> Dict[str, Any]:
    """One real HTTP call to the Sanatan Drishti API. Returns what came back, never raises."""
    base, configured = _settings()
    if not base:
        return {"ok": False, "status": None, "error": "No API base URL configured.", "duration_ms": 0,
                "body": None, "request_id": None, "headers": {}}
    headers = {"Accept": "application/json", "User-Agent": "sd-b2b-demo-portal/1.0",
               "X-Request-ID": "portal-" + secrets.token_hex(8)}
    use = configured if token == "__configured__" else token
    if use:
        headers["X-API-Key"] = use
    started = time.monotonic()
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            reply = client.request(method, base + path, headers=headers, json=json_body)
        took = int((time.monotonic() - started) * 1000)
        try:
            body = reply.json()
        except ValueError:
            body = {"non_json_body": reply.text[:2000]}
        keep = {k: v for k, v in reply.headers.items()
                if k.lower() in ("x-request-id", "x-ratelimit-limit", "x-ratelimit-remaining", "retry-after",
                                 "content-type")}
        return {"ok": 200 <= reply.status_code < 300, "status": reply.status_code, "duration_ms": took,
                "body": body, "request_id": reply.headers.get("x-request-id"), "headers": keep, "error": None}
    except httpx.TimeoutException:
        return {"ok": False, "status": None, "duration_ms": int((time.monotonic() - started) * 1000),
                "body": None, "request_id": headers["X-Request-ID"], "headers": {},
                "error": f"Timed out after {int(timeout)} s waiting for the Sanatan Drishti API."}
    except httpx.HTTPError as error:
        return {"ok": False, "status": None, "duration_ms": int((time.monotonic() - started) * 1000),
                "body": None, "request_id": headers["X-Request-ID"], "headers": {},
                "error": f"Could not reach the API: {type(error).__name__}: {error}"}


# ----------------------------------------------------------------------
# Portal endpoints (what the portal's own page calls)
# ----------------------------------------------------------------------

class ConfigIn(BaseModel):
    base_url: str = Field(..., max_length=200)
    token: Optional[str] = Field(default=None, max_length=200)


class CustomerIn(BaseModel):
    name: str = Field("", max_length=120)
    date_of_birth: str = Field("", max_length=20)
    time_of_birth: str = Field("", max_length=20)
    place_of_birth: str = Field("", max_length=200)
    gender: Optional[str] = Field(default=None, max_length=20)


class ReportIn(BaseModel):
    customer: CustomerIn
    language: str = Field("English", max_length=20)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/portal/config")
def get_config(request: Request, x_portal_code: Optional[str] = Header(default=None)):
    _guard(request, x_portal_code)
    base, token = _settings()
    return {"base_url": base, "token_configured": bool(token), "token_hint": _hint(token),
            "token_source": _config.get("token_source") or None, "access_code_required": bool(ACCESS_CODE)}


@app.post("/portal/config")
def set_config(body: ConfigIn, request: Request, x_portal_code: Optional[str] = Header(default=None)):
    _guard(request, x_portal_code)
    base = body.base_url.strip().rstrip("/")
    if not _URL.match(base):
        raise HTTPException(status_code=422, detail="The API base URL must look like https://host (no path).")
    with _lock:
        _config["base_url"] = base
        if body.token and body.token.strip():
            _config["token"] = body.token.strip()
            _config["token_source"] = "entered in this portal (server memory only)"
    return get_config(request, x_portal_code)


@app.post("/portal/connection-test")
def connection_test(request: Request, x_portal_code: Optional[str] = Header(default=None)):
    _guard(request, x_portal_code)
    health = call_api("GET", "/api/health", token=None)
    auth = call_api("GET", "/v1/usage")
    return {"connected": health["status"] == 200, "authenticated": auth["status"] == 200,
            "health": health, "auth": auth}


def _missing(customer: CustomerIn):
    names = {"name": "Customer name", "date_of_birth": "Date of birth", "time_of_birth": "Time of birth",
             "place_of_birth": "Place of birth"}
    return [label for field, label in names.items() if not getattr(customer, field).strip()]


@app.post("/portal/report")
def generate_report(body: ReportIn, request: Request, x_portal_code: Optional[str] = Header(default=None)):
    """Validate, then send the customer to Sanatan Drishti and hand back its real answer."""
    _guard(request, x_portal_code)
    missing = _missing(body.customer)
    if missing:
        return JSONResponse(status_code=422, content={"portal_validation": "failed",
                                                      "error": "Please fill in: " + ", ".join(missing)})
    payload = {"customer": {k: v for k, v in body.customer.model_dump().items() if v},
               "language": body.language}
    return call_api("POST", "/v1/astrology/report", json_body=payload, timeout=REPORT_TIMEOUT)


# ----------------------------------------------------------------------
# The testing dashboard: each test is a real call and a real verdict
# ----------------------------------------------------------------------

def _envelope_code(result):
    body = result.get("body") or {}
    return ((body.get("error") or {}) if isinstance(body, dict) else {}).get("code")


def _customer(override: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    c = dict(SAMPLE_CUSTOMER)
    for k, v in (override or {}).items():
        if k in c and isinstance(v, str) and v.strip():
            c[k] = v.strip()
    return c


def _verdict(passed: bool, expected: str, result: Dict[str, Any], note: str = "") -> Dict[str, Any]:
    body = result.get("body")
    return {"result": "PASS" if passed else "FAIL", "expected": expected, "status": result.get("status"),
            "duration_ms": result.get("duration_ms"), "request_id": result.get("request_id"),
            "error": result.get("error"), "note": note, "headers": result.get("headers"),
            "body_preview": body if not isinstance(body, dict) or len(str(body)) < 1500
            else {k: (v if len(str(v)) < 300 else str(v)[:300] + "…") for k, v in body.items()}}


def t_health(c):
    r = call_api("GET", "/api/health", token=None)
    ok = r["status"] == 200 and (r["body"] or {}).get("status") == "ok"
    return _verdict(ok, '200 and "status": "ok"', r, f"engine_ok={(r['body'] or {}).get('engine_ok')}")


def t_valid_token(c):
    r = call_api("GET", "/v1/usage")
    return _verdict(r["status"] == 200, "200 with this key's usage", r)


def t_invalid_token(c):
    r = call_api("GET", "/v1/usage", token="sd_live_" + secrets.token_urlsafe(24))
    return _verdict(r["status"] == 401, "401 Invalid or revoked API key", r)


def t_missing_token(c):
    r = call_api("GET", "/v1/usage", token=None)
    return _verdict(r["status"] == 401, "401 asking for the X-API-Key header", r)


def t_valid_birth(c):
    cust = _customer(c)
    r = call_api("POST", "/v1/chart", json_body={"name": cust["name"], "date_of_birth": cust["date_of_birth"],
                                                 "birth_time": cust["time_of_birth"],
                                                 "birth_place": cust["place_of_birth"]})
    body = r["body"] if isinstance(r["body"], dict) else {}
    ok = r["status"] == 200 and bool(body.get("planets") or body.get("chart") or body.get("ascendant"))
    return _verdict(ok, "200 with the calculated chart (planets, ascendant)", r, "engine only, no AI")


def t_missing_birth(c):
    r = call_api("POST", "/v1/astrology/report", json_body={"customer": {"name": "No Details"}, "language": "English"})
    ok = r["status"] == 422 and _envelope_code(r) == "invalid_request"
    return _verdict(ok, "422 invalid_request naming the missing fields", r)


def t_invalid_datetime(c):
    cust = dict(_customer(c), date_of_birth="1995-02-31", time_of_birth="25:61")
    r = call_api("POST", "/v1/astrology/report", json_body={"customer": cust, "language": "English"})
    ok = r["status"] == 422 and _envelope_code(r) == "invalid_request"
    return _verdict(ok, "422 invalid_request (impossible date/time)", r)


def t_language(c):
    r = call_api("POST", "/v1/astrology/report", json_body={"customer": _customer(c), "language": "Klingon"})
    ok = r["status"] == 422 and _envelope_code(r) == "unsupported_language"
    return _verdict(ok, "422 unsupported_language", r)


def t_endpoint(c):
    r = call_api("GET", "/v1/this-endpoint-does-not-exist")
    ok = r["status"] == 404 and _envelope_code(r) == "not_found"
    return _verdict(ok, "404 not_found", r)


def t_ai(c):
    cust = _customer(c)
    r = call_api("POST", "/v1/horoscope", json_body={"name": cust["name"], "date_of_birth": cust["date_of_birth"],
                                                     "birth_time": cust["time_of_birth"],
                                                     "birth_place": cust["place_of_birth"], "period": "daily"},
                 timeout=REPORT_TIMEOUT)
    body = r["body"] if isinstance(r["body"], dict) else {}
    ok = r["status"] == 200 and not body.get("reading_unavailable") and len(body.get("horoscope_markdown") or "") > 200
    return _verdict(ok, "200 with a model-written horoscope (reading_unavailable false)", r,
                    f"model={body.get('model')}")


def t_report(c):
    r = call_api("POST", "/v1/astrology/report", json_body={"customer": _customer(c), "language": "English"},
                 timeout=REPORT_TIMEOUT)
    body = r["body"] if isinstance(r["body"], dict) else {}
    data = body.get("data") or {}
    ok = (r["status"] == 200 and body.get("success") is True and len(data.get("report") or "") > 500
          and data.get("reading_complete") is True)
    return _verdict(ok, "200 success with a complete written report", r,
                    f"model={data.get('model')} credits={((body.get('usage') or {}).get('credits_consumed'))}")


def t_usage(c):
    r = call_api("GET", "/v1/usage")
    body = r["body"] if isinstance(r["body"], dict) else {}
    h = {k.lower(): v for k, v in (r.get("headers") or {}).items()}
    ok = (r["status"] == 200 and isinstance(body.get("calls_this_month"), int)
          and "x-ratelimit-limit" in h and "x-ratelimit-remaining" in h)
    return _verdict(ok, "200 with calls_this_month, monthly_limit and X-RateLimit headers", r,
                    f"per-minute limit={h.get('x-ratelimit-limit')} remaining={h.get('x-ratelimit-remaining')}")


TESTS = [
    (1, "Backend health", t_health),
    (2, "Valid API token", t_valid_token),
    (3, "Invalid API token", t_invalid_token),
    (4, "Missing API token", t_missing_token),
    (5, "Valid birth details", t_valid_birth),
    (6, "Missing birth details", t_missing_birth),
    (7, "Invalid date/time", t_invalid_datetime),
    (8, "Unsupported language", t_language),
    (9, "Invalid endpoint", t_endpoint),
    (10, "Gemini / AI integration", t_ai),
    (11, "Report generation", t_report),
    (12, "API usage and rate limits", t_usage),
]


class TestIn(BaseModel):
    customer: Optional[Dict[str, Any]] = None


@app.get("/portal/tests")
def list_tests(request: Request, x_portal_code: Optional[str] = Header(default=None)):
    _guard(request, x_portal_code)
    return [{"id": n, "name": name} for n, name, _ in TESTS]


@app.post("/portal/tests/{test_id}")
def run_test(test_id: int, body: TestIn, request: Request, x_portal_code: Optional[str] = Header(default=None)):
    _guard(request, x_portal_code)
    for n, name, fn in TESTS:
        if n == test_id:
            try:
                out = fn(body.customer)
            except Exception as error:                 # a crash in a test is a FAIL, shown as such
                out = {"result": "FAIL", "expected": "", "status": None, "error": f"{type(error).__name__}: {error}"}
            return dict(out, id=n, name=name)
    raise HTTPException(status_code=404, detail="No such test.")


@app.get("/portal/health")
def portal_health():
    return {"portal": "ok"}
