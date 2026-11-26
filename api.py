"""
Sanatan Drishti - FastAPI application.

Public site
    GET  /                      home + birth form
    GET  /pricing.html          plans
    GET  /sample.html           a worked example
    GET  /about.html            how it works
    GET  /admin.html            admin panel (token-gated)

Customer API (used by the website)
    GET  /api/health
    GET  /api/plans
    POST /api/chart             deterministic chart, no model
    POST /api/report            the report, gated by plan
    POST /api/enquiry           demo/business enquiry
    POST /api/feedback          star rating + free-text feedback
    POST /api/book-meeting      "Book a Meeting" CTA
    POST /api/guna-milan        36-point Ashtakoot marriage matching (demo)
    POST /api/horoscope         daily / monthly / yearly horoscope (demo)

Pay first (Razorpay, no database; see docs/PAY_FIRST.md)
    GET  /api/pay/config        is paying on, and the price
    POST /api/pay/order         start a payment for one report
    POST /pay/callback          Razorpay sends the customer back here
    POST /api/pay/claim         retry turning a settled payment into a pass

Business API (what you sell)
    POST /v1/report             full report               - X-API-Key
    POST /v1/chart              chart JSON                - X-API-Key
    POST /v1/kundli             kundli SVG only            - X-API-Key
    POST /v1/guna-milan         36-point marriage matching - X-API-Key
    POST /v1/horoscope          daily / monthly / yearly horoscope - X-API-Key
    GET  /v1/usage              this key's usage           - X-API-Key

Admin API (X-Admin-Token)
    GET    /admin/summary
    GET    /admin/keys
    POST   /admin/keys
    DELETE /admin/keys/{id}
    GET    /admin/enquiries
    GET    /admin/feedback
    GET    /admin/meeting-bookings
    PATCH  /admin/meeting-bookings/{id}
    GET    /admin/passes                who paid / who is here now
    POST   /admin/passes/block          remove an order
    POST   /admin/passes/unblock

The Gemini key is read in config.py, used in llm_provider.py, and is
never returned by any endpoint or written into a page.
"""

from __future__ import annotations

import json
import logging
import os
import traceback
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

import accounts
import auth_routes
import config
import deps
import durable
import pay_routes
import passes
import plans
import report_cache
import pageserve
import security_headers
import store
import usage

# One per process (see report_cache.py for what that does and does not cover).
_REPORT_CACHE = report_cache.ReportCache(config.REPORT_CACHE_SECONDS)


# The astronomy engine pulls in astropy, geopy and timezonefinder. If any
# of that is broken the SITE should still come up and say so, rather than
# the whole server refusing to start and leaving the browser with
# "this site can't be reached".
ENGINE_ERROR: str | None = None

try:
    from astro_service import ChartError
except Exception as _engine_error:            # pragma: no cover
    ENGINE_ERROR = f"{type(_engine_error).__name__}: {_engine_error}"

    class ChartError(ValueError):
        """Placeholder so the handlers below still resolve."""


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)

logger = logging.getLogger("sanatan_drishti")


BASE_DIR = Path(__file__).resolve().parent

WEB_DIR = BASE_DIR / "web"


def _detail(local: str, public: str) -> str:
    """Developer-friendly text on your own machine; a generic line on a
    public deployment, where error text can reveal paths, hosts and keys."""
    return public if config.is_public_deployment() else local


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """
    Startup work.

    `lifespan` rather than the older `@app.on_event("startup")`, which is
    deprecated and has been removed in recent FastAPI releases - on a new
    Python/FastAPI it raises at import and the server never starts, which
    the browser reports as "this site can't be reached".

    Nothing here is allowed to take the server down: if the runtime
    hardening or the database cannot be set up, that is logged and the
    site still comes up and says so on /api/health.
    """

    try:
        import runtime

        logger.info("runtime hardening: %s", runtime.apply())
    except Exception as error:
        logger.error("runtime hardening failed: %s", error)

    try:
        store.init()
    except Exception as error:
        logger.error("database init failed: %s", error)

    if ENGINE_ERROR:
        logger.error("ASTRONOMY ENGINE FAILED TO LOAD: %s", ENGINE_ERROR)
    else:
        logger.info("astronomy engine loaded")

    if config.ADMIN_TOKEN and config.admin_token_is_weak():
        admin_state = (
            f"CLOSED - ADMIN_TOKEN is shorter than "
            f"{config.ADMIN_TOKEN_MIN_LENGTH} characters and this is a "
            f"public deployment. Set a long random one and restart."
        )
    elif config.ADMIN_TOKEN:
        admin_state = "open"
    else:
        admin_state = "closed (no ADMIN_TOKEN)"

    logger.info(
        "gemini configured=%s model=%s | admin panel=%s",
        config.gemini_is_configured(),
        config.GEMINI_MODEL,
        admin_state,
    )

    if config.is_public_deployment():
        logger.info(
            "public deployment at %s | daily free report limit=%s",
            config.PUBLIC_BASE_URL,
            config.FREE_DAILY_REPORT_LIMIT or "off",
        )

    yield


# Interactive API docs list every endpoint and invite probing. They stay on
# for local development; on a public deployment they are off unless
# SD_ENABLE_DOCS=1 is set deliberately (Stage 1: /docs was public).
_DOCS_ON = (not config.is_public_deployment()) or os.getenv(
    "SD_ENABLE_DOCS", "").strip().lower() in ("1", "true", "yes", "on")

app = FastAPI(
    title=f"{config.APP_NAME} API",
    version=config.APP_VERSION,
    lifespan=lifespan,
    docs_url="/docs" if _DOCS_ON else None,
    redoc_url="/redoc" if _DOCS_ON else None,
    openapi_url="/openapi.json" if _DOCS_ON else None,
    description=(
        "Sidereal (Lahiri) Vedic chart calculation with traditional "
        "Jyotish interpretation. Astronomy is computed in Python; the "
        "language model only interprets the computed values."
    ),
)

# Content-Security-Policy: inline scripts the site itself ships are
# allow-listed by hash; anything injected is refused by the browser.
_PAGE_CSP = security_headers.build_csp(security_headers.collect_hashes(WEB_DIR))
_DOCS_PATHS = ("/docs", "/redoc")


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(_DOCS_PATHS):
        return response                      # Swagger UI needs its own CDN scripts
    for name, value in security_headers.headers_for(
            response.headers.get("content-type", ""),
            page_csp=_PAGE_CSP,
            public=config.is_public_deployment(),
            path=request.url.path).items():
        response.headers.setdefault(name, value)
    return response


_REQUEST_ID = __import__("re").compile(r"^[A-Za-z0-9._-]{8,64}$")


@app.middleware("http")
async def _request_id(request: Request, call_next):
    """
    Every response carries X-Request-ID (the caller's own, if it sent a sane one, else a new one),
    so a business can quote it when something goes wrong and it can be found in the server log.
    Calls made with a business key also get their per-minute rate-limit headers.
    """
    incoming = request.headers.get("x-request-id", "")
    request.state.request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    rate = getattr(request.state, "sd_rate", None)
    if rate:
        response.headers["X-RateLimit-Limit"] = str(rate[0])
        response.headers["X-RateLimit-Remaining"] = str(rate[1])
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
    # Without this a business's browser code cannot read these headers on a cross-origin answer.
    expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining", "Retry-After"],
)


# ======================================================================
# SCHEMAS
# ======================================================================

class BirthDetails(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    date_of_birth: str = Field(..., min_length=6, max_length=20,
                               description="DD-MM-YYYY or YYYY-MM-DD")
    birth_time: str = Field(..., min_length=3, max_length=20,
                            description='"3:10 PM" or "15:10"')
    birth_place: str = Field(..., min_length=2, max_length=200)
    language: str = Field(
        "en",
        max_length=10,
        description=(
            "en, hi, ta, te, mr, ml, kn, or, bn or gu - the language "
            "the written reading comes back in. Calculated values "
            "never change with language."
        ),
    )


class ReportResponse(BaseModel):
    report_markdown: str
    chart: dict
    plan: str
    sections: list
    model: str | None = None
    language: str = "en"

    # True when the model could not give a usable reply and we served the
    # calculated chart without the written reading. The chart itself is
    # still complete.
    reading_unavailable: bool = False

    # False when only some sections came back; missing_sections names them
    # and the report itself carries a notice in their place.
    reading_complete: bool = True
    missing_sections: list = []

    # Tokens the provider reported for this reply (None where unreported).
    usage: dict | None = None

    # For a signed-in member or a guest: the free-report counter and which sections
    # are locked (not generated at all). None for passes, business keys and local use.
    access: dict | None = None


class HoroscopeResponse(BaseModel):
    horoscope_markdown: str
    chart: dict
    horoscope: dict
    period: str
    model: str | None = None
    language: str = "en"

    # True when the model could not give a usable reply and we served the
    # calculated transits without the written reading. The transits
    # themselves are real.
    reading_unavailable: bool = False

    usage: dict | None = None


class NewKey(BaseModel):
    label: str = Field(..., min_length=1, max_length=120)
    plan: str = "business"
    monthly_limit: int = 0


class ChatTurn(BaseModel):
    # Bounded: history is replayed into the model on every turn, so an
    # unbounded turn is an unbounded bill (Stage 1 finding).
    role: str = Field("user", max_length=20)
    content: str = Field("", max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: str = Field("default", max_length=64)
    # The browser keeps the conversation and sends it back, so the
    # server stays stateless and a restart never loses a chat.
    history: list[ChatTurn] = Field(default_factory=list, max_length=40)
    language: str = Field(
        "en",
        description=(
            "en, hi, ta, te, mr, ml, kn, or, bn or gu - the language "
            "the agent replies in."
        ),
    )
    # Returned in chart["chart_id"] by /api/report and /api/chart. When
    # present, the agent answers from THAT person's own generated report.
    chart_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{16}$")


class ChatResponse(BaseModel):
    response: str
    model: str | None = None
    provider: str | None = None


class IntegrationSave(BaseModel):
    type: str
    label: str = ""
    enabled: bool = True
    values: dict = Field(default_factory=dict)


class AgentSettings(BaseModel):
    system_prompt: str | None = None


class WhatsAppSettings(BaseModel):
    number: str | None = None
    message: str | None = None


class EnquiryStatus(BaseModel):
    status: str = Field(..., min_length=1, max_length=40)


class FeedbackRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=32)
    company: str | None = Field(default=None, max_length=200)
    feedback: str = Field(..., min_length=1, max_length=4000)
    rating: int = Field(..., ge=1, le=5)


class TraitFeedbackRequest(BaseModel):
    chart_id: str = Field(..., pattern=r"^[0-9a-f]{16}$")
    # trait name -> how well the description fits the person, 0.0 .. 1.0
    ratings: dict[str, float] = Field(..., min_length=1, max_length=20)


class MeetingBookingRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    company: str | None = Field(default=None, max_length=200)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=32)
    website: str | None = Field(default=None, max_length=200)
    businessType: str | None = Field(default=None, max_length=100)
    requirement: str | None = Field(default=None, max_length=2000)
    preferredDateTime: str | None = Field(default=None, max_length=100)
    message: str | None = Field(default=None, max_length=4000)


class BookingStatus(BaseModel):
    status: str = Field(..., min_length=1, max_length=40)


class MatchingRequest(BaseModel):
    """Two birth detail sets for Guna Milan (Ashtakoot) marriage matching."""
    groom: BirthDetails
    bride: BirthDetails


class HoroscopeRequest(BaseModel):
    """Birth details plus which horoscope period to calculate."""
    name: str = Field(..., min_length=1, max_length=120)
    date_of_birth: str = Field(..., description="DD-MM-YYYY or YYYY-MM-DD")
    birth_time: str = Field(..., description='"3:10 PM" or "15:10"')
    birth_place: str = Field(..., min_length=2, max_length=200)
    period: str = Field(
        "daily",
        description='"daily", "monthly" or "yearly"',
    )
    language: str = Field(
        "en",
        description=(
            "en, hi, ta, te, mr, ml, kn, or, bn or gu - the language "
            "the written horoscope comes back in."
        ),
    )


# ======================================================================
# ERROR HANDLING
# ======================================================================

@app.exception_handler(ChartError)
async def chart_error_handler(request: Request, error: ChartError):
    """Bad birth details are the caller's problem, not a server crash."""

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": str(error)},
    )


from starlette.exceptions import HTTPException as _StarletteHTTPException  # noqa: E402


@app.exception_handler(_StarletteHTTPException)
async def http_error_handler(request: Request, error: _StarletteHTTPException):
    """Unchanged for the website. A business calling an endpoint that does not exist under /v1/
    gets the business API's JSON envelope (with the request ID) instead of a bare 404."""
    if error.status_code in (404, 405) and request.url.path.startswith("/v1/"):
        import b2b_api
        return b2b_api.error_envelope(
            request, error.status_code,
            f"No endpoint {request.method} {request.url.path}. See /developers for the list.")
    from fastapi.exception_handlers import http_exception_handler
    return await http_exception_handler(request, error)


@app.exception_handler(store.DurableUnavailable)
async def durable_unavailable_handler(request: Request, error: store.DurableUnavailable):
    """Permanent storage did not answer and the operation (an API key lookup, creation
    or revocation) cannot safely fall back to the local file. Ask the caller to retry."""

    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "The key database is temporarily unavailable, so this request was "
                           "not completed. Nothing was changed. Please try again in a minute."},
        headers={"Retry-After": "30"},
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, error: Exception):
    """
    Log the full traceback server-side and tell the caller what actually
    went wrong, instead of an unexplained 500.
    """

    # A short reference lets a user quote the failure and lets us find the
    # traceback, without the response itself carrying file paths, SQL, URLs
    # or key fragments that exception text can contain (Stage 1 finding).
    reference = uuid.uuid4().hex[:8]

    logger.error(
        "Unhandled error [ref %s] on %s %s\n%s",
        reference,
        request.method,
        request.url.path,
        "".join(traceback.format_exception(type(error), error, error.__traceback__)),
    )

    content = {
        "detail": f"Something went wrong on our side. Reference: {reference}.",
        "reference": reference,
    }

    if not config.is_public_deployment():
        # Same-machine development: the developer is the audience.
        content["debug"] = f"{type(error).__name__}: {error}"
        content["hint"] = (
            "Check the server console for the full traceback. Common "
            "causes: no internet for the place lookup, an unrecognised "
            "birth place, or a Gemini key / model problem. Run "
            "`python diagnose.py` to find out which."
        )

    # ServerErrorMiddleware sits outside the header middleware, so a 5xx
    # built here would otherwise miss the security headers.
    return JSONResponse(
        status_code=status.HTTP_502_BAD_GATEWAY,
        content=content,
        headers={**security_headers.BASE_HEADERS,
                 "Content-Security-Policy": security_headers.API_CSP},
    )


# ======================================================================
# PUBLIC INFO
# ======================================================================

def _memory_mb() -> float | None:
    """
    How much memory this process is actually using, in MB.

    Worth reporting because the small free tiers cap at 512 MB and this
    app imports astropy, numpy and timezonefinder. When a host kills the
    container the log says nothing useful - it just stops. This number,
    checked once after a report has been generated, is the difference
    between knowing and guessing.

    Linux only; returns None anywhere else rather than pretending.
    """
    try:
        with open("/proc/self/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except Exception:
        pass
    return None


def _agent_health() -> dict:
    """
    Never allowed to fail: health is what you read WHEN something is
    wrong, so it must answer even with no provider configured at all.
    """

    try:
        import agent_graph
        described = agent_graph.describe()
        return {
            "ready": described["ready"],
            "provider": described.get("provider"),
            "model": described.get("model"),
            "tools": described.get("tools", []),
        }
    except Exception as error:
        logger.warning("agent health check failed: %s: %s", type(error).__name__, error)
        return {"ready": False, "error": _detail(
            f"{type(error).__name__}: {error}", "unavailable")}


@app.get("/api/health")
def health():
    """
    Liveness + readiness.

    Public callers (load balancers, uptime monitors, anyone) get only what a
    monitor needs. The server path, raw engine error, admin-panel state and
    memory figure were removed from the public answer (Stage 1 finding):
    they help an attacker and do nothing for a monitor. The full detail
    stays available on a developer's own machine.

    An engine that failed to load answers 503, so a host's health check
    stops routing traffic to a build that cannot calculate a chart.
    """
    engine_ok = ENGINE_ERROR is None

    # Keeps a free external database from being paused for inactivity. Cheap:
    # a clock check unless hours have passed, and the work runs in a background thread.
    durable.keepalive()

    # Keeps the landing page's live sky computed in the background, so no visitor waits for
    # the first astropy run after a restart (the free instance restarts several times a day).
    if engine_ok:
        try:
            import public_routes as _public
            _public.warm_sky()
        except Exception:
            logger.exception("sky warm-up could not start")

    body = {
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "status": "ok" if engine_ok else "degraded",
        "engine_ok": engine_ok,
        "interpretation_configured": _interpretation_ready(),
    }

    if not config.is_public_deployment():
        body.update(_health_detail())
    else:
        body["agent_ready"] = bool(_agent_health().get("ready"))

    return JSONResponse(
        status_code=200 if engine_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=body,
    )


def _interpretation_ready() -> bool:
    """True when ANY model provider is configured (never raises)."""
    try:
        import llm_provider
        return bool(llm_provider.is_configured())
    except Exception:
        return config.gemini_is_configured()


def _health_detail() -> dict:
    """Operational detail: for the developer's own machine and the admin panel only."""
    return {
        "engine_error": ENGINE_ERROR,
        "gemini_configured": config.gemini_is_configured(),
        "interpretation_configured": _interpretation_ready(),
        "gemini_model": config.GEMINI_MODEL,
        "agent": _agent_health(),
        "admin_panel": bool(config.ADMIN_TOKEN),
        "public_base_url": config.PUBLIC_BASE_URL,
        # Where bookings/enquiries/feedback are kept. "local file" on a free host
        # means they are lost on restart (see durable.py); never shows the key or URL.
        "lead_storage": (
            durable.probe() if config.durable_is_configured()
            else {"configured": False, "reachable": False, "kind": "local file (lost on restart on a free host)"}
        ),
        # Where the admin panel's own settings and integrations are kept (docs/supabase_stage6_settings.sql).
        "settings_storage": store.settings_storage(),
        # Pay-first: whether Razorpay is switched on, test or live, never any key.
        "payments": passes.health(),
        # Accounts: whether e-mail sign-in is switched on (no secrets).
        "accounts": accounts.status(),
        "memory_mb": _memory_mb(),
        "web_dir": str(WEB_DIR),
        "pages_present": sorted(
            page for page in PAGES
            if (WEB_DIR / f"{page}.html").is_file()
        ),
    }


@app.get("/admin/health", tags=["admin"])
def admin_health(_: deps.Principal = Depends(deps.require_admin)):
    """Full health detail, behind the admin token."""
    return {
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "status": "ok" if ENGINE_ERROR is None else "degraded",
        "engine_ok": ENGINE_ERROR is None,
        **_health_detail(),
    }


def _require_engine() -> None:
    if ENGINE_ERROR:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_detail(
                f"The astronomy engine failed to load: {ENGINE_ERROR}. "
                f"Run `python start.py` in the project folder to see the "
                f"full reason.",
                "The chart engine is temporarily unavailable. "
                "Please try again shortly.",
            ),
        )


@app.get("/api/plans")
def plan_catalogue():
    # Payment plans removed - no longer available
    return {"plans": []}


# ======================================================================
# CUSTOMER API
# ======================================================================

# What a free account is told is locked on the chart page (see web/demo.html). Everything
# listed is simply absent from the response, not hidden by the page.
MEMBER_LOCKED_FEATURES = ["numerology", "dasha", "yoga", "remedies", "technical", "compat", "reading", "chat"]


@app.post("/api/chart", dependencies=[Depends(deps.limit_engine)])
def chart(
    details: BirthDetails,
    principal: deps.Principal = Depends(deps.enforce_account_access),
):
    """
    The calculated chart and Kundli. With accounts on, a signed-in account receives the
    Kundli-level chart (plans.GUEST_CHART_KEYS); the dasha timeline, yogas, numerology and the
    rule-based analysis are part of the paid unlock and are not sent. A pass, a business
    key and same-machine development get the whole chart, as before.
    """

    _require_engine()

    import astro_service

    result = astro_service.compute_chart(
        details.name,
        details.date_of_birth,
        details.birth_time,
        details.birth_place,
    )

    if principal.kind == "member":
        result = {key: result[key] for key in plans.GUEST_CHART_KEYS if key in result}
        result["access"] = {"kind": "member", "locked_features": MEMBER_LOCKED_FEATURES}

    return result


def _guna_milan_result(request: "MatchingRequest") -> dict:
    _require_engine()

    import astro_service
    import guna_milan

    groom_chart = astro_service.compute_chart(
        request.groom.name, request.groom.date_of_birth,
        request.groom.birth_time, request.groom.birth_place,
    )
    bride_chart = astro_service.compute_chart(
        request.bride.name, request.bride.date_of_birth,
        request.bride.birth_time, request.bride.birth_place,
    )

    return guna_milan.compute_guna_milan(groom_chart, bride_chart)


@app.post("/api/guna-milan", tags=["demo"], dependencies=[Depends(deps.limit_engine), Depends(deps.enforce_premium_access)])
def guna_milan_demo(request: MatchingRequest):
    """
    Public demo: 36-point Ashtakoot marriage matching. No key required -
    same deterministic engine as /v1/guna-milan, so a business can show
    this working before they ever get an API key.
    """
    return _guna_milan_result(request)


def _unavailable_reason(error: Exception) -> str:
    """Customer-facing sentence for a reading that could not be produced."""

    import llm_provider

    if isinstance(error, llm_provider.InvalidModelOutput):
        return (
            "The language model answered, but its reply was incomplete or "
            "unusable, so it was not shown rather than show you a broken "
            "reading."
        )

    return (
        "The language models are all busy or not answering at the moment."
    )


def _record_success(principal, endpoint: str, result) -> None:
    """Meter a finished call, including the tokens the provider reported."""

    usage = (result or {}).get("usage") or {}

    # A reading that came back with sections missing is delivered (with a
    # notice) but is not billed against the customer's allowance; the tokens
    # are still recorded, because the provider charged us for them.
    complete = (result or {}).get("reading_complete", True)

    store.record_usage(
        principal.id, endpoint, principal.plan_id, bool(complete), principal.key_id,
        None if complete else "partial reading delivered",
        model=(result or {}).get("model"),
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
    )


def _run_horoscope(
    request: "HoroscopeRequest",
    principal: deps.Principal,
    endpoint: str,
):
    _require_engine()

    import horoscope_service
    import llm_provider

    # Any configured provider counts, not only a Gemini key: an operator who
    # runs the site on OpenAI or their own model has no GEMINI_API_KEY.
    if not principal.api_key and not llm_provider.is_configured():
        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, "no model provider configured",
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The interpretation service is not configured on the "
                "server. The calculated transits still require it, so "
                "try again once a model provider is set up."
            ),
        )

    try:
        with deps.llm_slot(principal):
            result = horoscope_service.generate_horoscope(
                request.name,
                request.date_of_birth,
                request.birth_time,
                request.birth_place,
                period=request.period,
                api_key=principal.api_key,
                language=request.language,
            )

    except HTTPException:
        raise          # a busy slot (429/503) is not a failed horoscope

    except llm_provider.ModelUnavailable as error:
        logger.warning(
            "no usable model reply - serving horoscope facts only: %s",
            error,
        )

        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, f"model unavailable - facts only: {error}",
        )

        result = horoscope_service.generate_horoscope_facts_only(
            request.name,
            request.date_of_birth,
            request.birth_time,
            request.birth_place,
            period=request.period,
            reason=_unavailable_reason(error),
        )
        result["reading_unavailable"] = True
        return result

    except llm_provider.ModelMisconfigured as error:
        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, f"model misconfigured: {error}",
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_detail(
                f"The interpretation service rejected the request: "
                f"{error}. Check GEMINI_API_KEY and GEMINI_MODEL in .env.",
                "The interpretation service is unavailable right now. "
                "Please try again later.",
            ),
        ) from error

    except ValueError as error:
        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, f"bad period: {error}",
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error

    except Exception as error:
        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, f"{type(error).__name__}: {error}",
        )
        raise

    _record_success(principal, endpoint, result)

    return result


@app.post("/api/horoscope", response_model=HoroscopeResponse, tags=["demo"])
def horoscope_demo(
    request: HoroscopeRequest,
    principal: deps.Principal = Depends(deps.enforce_horoscope_access),
):
    """
    Public demo: daily / monthly / yearly horoscope, calculated from real
    transits (Gochara) against the natal Moon, then written up by the
    same model the business API uses. This is the feature meant to bring
    a customer back - the transits genuinely change every time it is
    called again.
    """
    deps.require_free_horoscope_period(principal, request.period)
    return HoroscopeResponse(**_run_horoscope(request, principal, "/api/horoscope"))


def _run_report(
    details: BirthDetails,
    principal: deps.Principal,
    endpoint: str,
):
    _require_engine()

    import report_service
    import llm_provider

    if not principal.api_key and not llm_provider.is_configured():
        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, "no model provider configured",
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The interpretation service is not configured on the "
                "server. /api/chart still returns the full calculated "
                "chart."
            ),
        )

    def _generate():
        with deps.llm_slot(principal):
            return report_service.generate_report(
                details.name,
                details.date_of_birth,
                details.birth_time,
                details.birth_place,
                plan_id=principal.plan_id,
                api_key=principal.api_key,
                language=details.language,
            )

    try:
        # An identical request from the same caller within a few minutes is
        # answered from memory (and not billed again); two arriving together
        # share one model call. Only complete readings are cached.
        key = report_cache.make_key(
            principal.id, principal.plan_id, details.language, details.name,
            details.date_of_birth, details.birth_time, details.birth_place,
        )
        result, from_cache = _REPORT_CACHE.get_or_compute(
            key, _generate,
            cacheable=lambda r: bool(r.get("reading_complete", True)),
        )

        if from_cache:
            return result

    except HTTPException:
        raise          # a busy slot (429/503) is not a failed report

    except llm_provider.ModelUnavailable as error:
        # Google is busy. That is their infrastructure, not our maths -
        # so serve the chart rather than an error page. The customer
        # asked for their kundli; the kundli does not need Gemini.
        logger.warning("no usable model reply - serving chart only: %s", error)

        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, f"model unavailable - chart only: {error}",
        )

        result = report_service.generate_chart_only(
            details.name,
            details.date_of_birth,
            details.birth_time,
            details.birth_place,
            plan_id=principal.plan_id,
            reason=_unavailable_reason(error),
        )
        result["reading_unavailable"] = True
        return result

    except llm_provider.ModelMisconfigured as error:
        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, f"model misconfigured: {error}",
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_detail(
                f"The interpretation service rejected the request: "
                f"{error}. Check GEMINI_API_KEY and GEMINI_MODEL in .env.",
                "The interpretation service is unavailable right now. "
                "Please try again later.",
            ),
        ) from error

    except ValueError as error:
        # Birth details the engine cannot use (an impossible date, an unknown place) and an
        # unsupported language both land here; the log used to call all of them "bad language".
        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, f"invalid input: {error}",
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error

    except Exception as error:
        store.record_usage(
            principal.id, endpoint, principal.plan_id, False,
            principal.key_id, f"{type(error).__name__}: {error}",
        )
        raise

    _record_success(principal, endpoint, result)

    return result


def _allowance_error(error: Exception) -> HTTPException:
    """The answer when the free-report allowance says no. Nothing was used."""

    if isinstance(error, usage.UsageExhausted):
        if error.scope == "user":
            return HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=(f"You have used your {error.limit} free readings. "
                        "One payment unlocks the complete reading."),
                headers={"X-SD-Reason": "free_reports_used"},
            )
        if error.scope == "guest":
            return HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Please sign in with your e-mail to get your free reading.",
                headers={"X-SD-Reason": "guest_preview_used"},
            )
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=("Too many previews have been started from this network today. "
                    "Create a free account to continue."),
            headers={"X-SD-Reason": "guest_network_limit", "Retry-After": "3600"},
        )

    if isinstance(error, usage.UsageDuplicate):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("This report is already being written. Please wait for it."
                    if error.state == "reserved"
                    else "This request was already completed. Start a new report to try again."),
            headers={"X-SD-Reason": "duplicate_request"},
        )

    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="We could not check your free-report allowance just now. Nothing was used. Please try again in a minute.",
        headers={"Retry-After": "15"},
    )


def _report_with_allowance(
    details: BirthDetails,
    request: Request,
    response: Response,
    principal: deps.Principal,
) -> ReportResponse:
    """
    A report for a signed-in member (one of their free reports) or a guest (the one
    limited preview). The place is taken first, in one database call; it is kept
    only when a complete reading was delivered.
    """

    idem = usage.clean_idempotency_key(request.headers.get("Idempotency-Key"))
    ip = deps.client_ip(request)
    guest_token = None

    try:
        if principal.kind == "guest":
            guest_token = request.cookies.get(usage.GUEST_COOKIE)

            if not isinstance(guest_token, str) or not usage.GUEST_TOKEN.match(guest_token):
                guest_token = usage.new_guest_token()

            ticket = usage.reserve_for_guest(
                guest_token, idem, ip, plan=principal.plan_id,
                language=details.language, label=details.name,
            )
        else:
            ticket = usage.reserve_for_user(
                int(principal.claims["user_id"]), idem, ip, plan=principal.plan_id,
                language=details.language, label=details.name,
            )

    except (usage.UsageExhausted, usage.UsageDuplicate, usage.UsageUnavailable) as error:
        raise _allowance_error(error) from None

    if guest_token:
        response.set_cookie(
            usage.GUEST_COOKIE, guest_token, max_age=60 * 60 * 24 * 365,
            httponly=True, samesite="lax", secure=not deps._is_local_dev_request(request), path="/",
        )

    # A failure or a busy server (429/503) gives the place back; so does a chart without
    # a reading. Only a complete delivered reading keeps it (usage.run_guarded).
    result, kept = usage.run_guarded(ticket, lambda: _run_report(details, principal, "/api/report"))

    result = dict(result)
    result["access"] = usage.access_summary(
        principal.kind == "guest", ticket, kept, plans.ALL_SECTIONS, principal.plan.sections,
        preview=principal.plan.id in (plans.GUEST.id, plans.MEMBER.id),
    )
    return ReportResponse(**result)


@app.post("/api/report", response_model=ReportResponse)
def report(
    details: BirthDetails,
    request: Request,
    response: Response,
    principal: deps.Principal = Depends(deps.enforce_report_access),
):
    if principal.kind in ("member", "guest"):
        return _report_with_allowance(details, request, response, principal)

    if principal.kind != "pass":
        return ReportResponse(**_run_report(details, principal, "/api/report"))

    # A paid pass is good for ONE complete report. One report at a time per
    # order (two tabs cannot both spend one payment); the entitlement is
    # looked at again inside the slot in case another request just finished;
    # and the payment is marked used only when a complete reading was
    # delivered, so a chart-only fallback or a model failure costs the
    # customer nothing.
    order = principal.claims["order"]

    try:
        with passes.report_slot(order):
            passes.check_entitlement(order, for_report=True)
            result = _run_report(details, principal, "/api/report")

            if result.get("reading_complete", True) and not result.get("reading_unavailable"):
                passes.consume(order)

            return ReportResponse(**result)

    except passes.PassBusy:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Your report is already being written. Please wait for it to finish.",
            headers={"Retry-After": "10"},
        )
    except passes.PassRevoked as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=error.public)
    except passes.PaymentUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="We could not confirm your payment just now. Nothing was used. Please try again in a minute.",
            headers={"Retry-After": "15"},
        )


# ======================================================================
# BUSINESS API - this is the product you sell
# ======================================================================

@app.post("/v1/report", response_model=ReportResponse, tags=["business"])
def v1_report(
    details: BirthDetails,
    principal: deps.Principal = Depends(deps.enforce_api_quota),
):
    """Full Sanatan Drishti report. Requires a business API key."""

    return ReportResponse(**_run_report(details, principal, "/v1/report"))


@app.post("/v1/chart", tags=["business"])
def v1_chart(
    details: BirthDetails,
    principal: deps.Principal = Depends(deps.enforce_api_quota),
):
    """Deterministic chart JSON. No language model involved."""

    _require_engine()

    import astro_service

    result = astro_service.compute_chart(
        details.name,
        details.date_of_birth,
        details.birth_time,
        details.birth_place,
    )

    store.record_usage(
        principal.id, "/v1/chart", principal.plan_id, True, principal.key_id
    )

    return result


@app.post("/v1/kundli", tags=["business"])
def v1_kundli(
    details: BirthDetails,
    principal: deps.Principal = Depends(deps.enforce_api_quota),
):
    """Just the kundli diagrams, ready to drop into your own page."""

    _require_engine()

    import astro_service

    chart_data = astro_service.compute_chart(
        details.name,
        details.date_of_birth,
        details.birth_time,
        details.birth_place,
    )

    store.record_usage(
        principal.id, "/v1/kundli", principal.plan_id, True, principal.key_id
    )

    return {
        "ascendant": chart_data["ascendant"],
        "houses": chart_data["houses"],
        "kundli": chart_data["kundli"],
    }


@app.post("/v1/guna-milan", tags=["business"])
def v1_guna_milan(
    request: MatchingRequest,
    principal: deps.Principal = Depends(deps.enforce_api_quota),
):
    """36-point Ashtakoot marriage matching. Requires a business API key."""

    result = _guna_milan_result(request)

    store.record_usage(
        principal.id, "/v1/guna-milan", principal.plan_id, True, principal.key_id
    )

    return result


@app.post("/v1/horoscope", response_model=HoroscopeResponse, tags=["business"])
def v1_horoscope(
    request: HoroscopeRequest,
    principal: deps.Principal = Depends(deps.enforce_api_quota),
):
    """
    Daily / monthly / yearly horoscope, calculated from real transits.
    Requires a business API key. Built to be called again and again -
    the calculated facts change with the sky, not just the wording.
    """
    return HoroscopeResponse(
        **_run_horoscope(request, principal, "/v1/horoscope")
    )


@app.get("/v1/usage", tags=["business"])
def v1_usage(principal: deps.Principal = Depends(deps.require_api_key)):

    # The limit the admin set on THIS key (API keys tab / CRM) is the one that is enforced
    # (deps.enforce_quota), so it is the one to report; the plan's default applies only
    # when the key has none. Reporting the plan's figure told a client "unlimited" while
    # their 8th call was being refused.
    key_limit = 0
    for row in store.list_api_keys():
        if row.get("id") == principal.key_id:
            key_limit = int(row.get("monthly_limit") or 0)
            break

    return {
        "key": principal.label,
        "plan": principal.plan_id,
        "calls_this_month": store.usage_this_month(principal.id),
        "monthly_limit": key_limit or principal.plan.reports_per_month or "unlimited",
    }


# ======================================================================
# ADMIN API
# ======================================================================

@app.get("/admin/summary", tags=["admin"])
def admin_summary(_: deps.Principal = Depends(deps.require_admin)):
    return store.summary()


@app.get("/admin/keys", tags=["admin"])
def admin_list_keys(_: deps.Principal = Depends(deps.require_admin)):
    keys = store.list_api_keys()
    for key in keys:                       # this month: billable (ok) and failed calls per key
        summary = store.key_month_summary(f"key:{key['id']}")
        key["calls_this_month"], key["failed_this_month"] = summary["ok"], summary["failed"]
    return {"keys": keys}


@app.post("/admin/keys", tags=["admin"])
def admin_create_key(
    body: NewKey,
    _: deps.Principal = Depends(deps.require_admin),
):
    return store.create_api_key(body.label, body.plan, body.monthly_limit)


@app.delete("/admin/keys/{key_id}", tags=["admin"])
def admin_revoke_key(
    key_id: int,
    _: deps.Principal = Depends(deps.require_admin),
):
    if not store.revoke_api_key(key_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No such key.",
        )

    return {"revoked": key_id}


# ======================================================================
# PAY FIRST (Razorpay, no database) - the endpoints live in pay_routes.py;
# the logic in passes.py; the explanation in docs/PAY_FIRST.md.
# ======================================================================

app.include_router(pay_routes.router)


# ======================================================================
# ACCOUNTS (Stage 3) - sign in with an e-mail code. Endpoints in
# auth_routes.py, logic in accounts.py, tables in docs/supabase_stage3.sql.
# ======================================================================

app.include_router(auth_routes.router)

# Pre-Stage-5: the signed-in app (reports, subscriptions, payments) and the admin CRM.
import app_routes  # noqa: E402
import crm_routes  # noqa: E402

app.include_router(app_routes.router)
app.include_router(app_routes.webhook_router)
app.include_router(crm_routes.router)

# Stage 5 (20 Nov 2026): public calculation endpoints for the landing page (no account).
import public_routes  # noqa: E402

app.include_router(public_routes.router)

# Stage 7 (26 Nov 2026): the consistent business endpoint and its public OpenAPI document.
import b2b_api  # noqa: E402

app.include_router(b2b_api.router)


@app.get("/developers", include_in_schema=False)
def developers_page():
    """The business API guide (docs/B2B_API.md rendered as a page) - public, no secrets."""
    return FileResponse(WEB_DIR / "developers.html", media_type="text/html")


# ======================================================================
# THE AGENT
# ======================================================================

@app.post("/chat", response_model=ChatResponse, dependencies=[Depends(deps.limit_chat_burst)])
def chat(
    request: ChatRequest,
    principal: deps.Principal = Depends(deps.enforce_chat_access),
):
    """
    One conversational turn with the agent.

    Which model answers is whatever the admin panel has activated -
    Gemini, OpenAI, Anthropic, or your own endpoint. This handler does
    not know and does not need to.
    """

    import agent_graph
    import languages

    try:
        lang = languages.normalise(request.language)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error

    try:
        graph = agent_graph.get_graph()

    except agent_graph.AgentUnavailable as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_detail(
                str(error),
                "The assistant is not available right now.",
            ),
        )

    history = [
        {"role": turn.role, "content": turn.content}
        for turn in request.history[-20:]
        if turn.content
    ]

    messages = []

    for turn in history:
        messages.append({
            "role": "assistant" if turn["role"] in ("assistant", "ai")
                    else "user",
            "content": turn["content"],
        })

    # The admin's system prompt is compiled once per configuration
    # revision (see agent_graph._compile), so a per-request language
    # choice is carried as an instruction on the user's own turn
    # instead of rebuilding the whole graph on every message.
    #
    # RAG grounding is folded in the same way: rag_grounded_message()
    # retrieves matching reference material from the classical corpus
    # and prepends it, so every chat turn is grounded by default rather
    # than only when the model happens to call lookup_reference.
    user_content = (
        agent_graph.rag_grounded_message(request.message, request.chart_id)
        + languages.instruction(lang)
    )

    messages.append({"role": "user", "content": user_content})

    try:
        result = graph.invoke(
            {"messages": messages},
            # Without a limit, a model that keeps retrying a failing
            # tool call runs until LangGraph raises
            # GraphRecursionError, which surfaced as an unexplained 500.
            config={"recursion_limit": 12},
        )

    except Exception as error:

        import llm_provider

        if isinstance(error, llm_provider.ModelMisconfigured):
            logger.error("chat: model misconfigured: %s", error)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_detail(
                    str(error),
                    "The assistant is unavailable right now. "
                    "Please try again later.",
                ),
            )

        if isinstance(error, llm_provider.ModelUnavailable):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "The model is busy right now. Try that again in a "
                    "moment - the chart engine itself is unaffected."
                ),
            )

        logger.exception("chat failed")

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_detail(
                f"The agent could not answer: {type(error).__name__}",
                "The assistant could not answer that. Please try again.",
            ),
        )

    store.record_usage(
        principal.id, "/chat", principal.plan_id, True, principal.key_id
    )

    described = agent_graph.describe()

    return ChatResponse(
        response=agent_graph._as_text(result["messages"][-1].content),
        model=described.get("model"),
        provider=described.get("provider_label") or described.get("provider"),
    )


@app.post("/api/trait-feedback", tags=["demo"], dependencies=[Depends(deps.limit_trait_feedback)])
def trait_feedback(request: TraitFeedbackRequest):
    """
    Teach the trait model: the person rates how well each trait fits them.

    Stored as a self-report label against the chart behind `chart_id`
    (one record per chart_id - a newer submission replaces the older
    one). It immediately personalises that person's own scores. It only
    moves the shared model once enough DIFFERENT charts are labelled
    (see jyotish/traits.py), and a leave-one-out check must show an
    improvement before any learned feature weight is used.
    """

    from jyotish import learning, traits
    from rag import chart_index

    entry = chart_index.get(request.chart_id)
    chart_snapshot = (entry or {}).get("meta", {}).get("chart")

    if not chart_snapshot:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That report is no longer available. Generate it again, then rate it.",
        )

    ratings = {}
    for name, value in request.ratings.items():
        if name not in traits.TRAITS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown trait: {name}",
            )
        if not 0.0 <= float(value) <= 1.0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Rating for {name} must be between 0 and 1.",
            )
        ratings[name] = float(value)

    # De-duplicate by the server-side person key, not by the report
    # capability: regenerating a report gives a new chart_id, and the same
    # person must still count as one chart in the shared model.
    person_key = (entry or {}).get("meta", {}).get("person_key") or request.chart_id

    learning.add_label(
        chart_snapshot, ratings, source="user_feedback",
        chart_id=person_key,
    )
    report = learning.retrain_throttled()

    return {
        "status": "received",
        "message": "Thank you - this refines your own scores right away.",
        "labelled_charts": report.get("n_samples"),
    }


@app.get("/api/agent", tags=["demo"])
def agent_status():
    """
    What the agent is running on. Safe for the public demo page: it
    names the provider and model, never a credential.
    """

    import agent_graph

    try:
        described = agent_graph.describe()
    except Exception as error:
        return {"ready": False, "detail": str(error)}

    return {
        "ready": described["ready"],
        "provider": described.get("provider_label"),
        "model": described.get("model"),
        "capabilities": described.get("tools", []),
        "engine": "ok" if not ENGINE_ERROR else "unavailable",
    }


# ======================================================================
# DEMO ENQUIRIES
# ======================================================================

class EnquiryRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: EmailStr
    company: str | None = Field(default=None, max_length=200)
    requestType: str = Field(..., min_length=1, max_length=60)
    message: str | None = Field(default=None, max_length=4000)


@app.post("/api/enquiry", tags=["demo"], dependencies=[Depends(deps.limit_form)])
def submit_enquiry(request: EnquiryRequest):
    """
    Submit a demo request or business enquiry.

    This creates a simple record that can be reviewed in the admin panel.
    """
    try:
        store.create_enquiry(
            name=request.name,
            email=str(request.email),
            company=request.company or "Not provided",
            request_type=request.requestType,
            message=request.message or "",
            created_at=datetime.now(timezone.utc),
        )

        logger.info(
            "enquiry received: %s (%s) - %s",
            request.name, request.email, request.requestType
        )

        return {
            "status": "received",
            "message": "Thank you for your enquiry. We will contact you soon."
        }
    except Exception as error:
        logger.error("failed to save enquiry: %s", error)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save enquiry. Please try again later.",
        )


# ======================================================================
# FEEDBACK
# ======================================================================

@app.post("/api/feedback", tags=["demo"], dependencies=[Depends(deps.limit_form)])
def submit_feedback(request: FeedbackRequest):
    """
    Submit customer feedback: name, email, company, free-text feedback
    and a 1-5 star rating. Stored exactly as submitted - nothing here
    is ever turned into a testimonial, review or rating displayed
    elsewhere on the site.
    """
    try:
        store.create_feedback(
            name=request.name,
            email=str(request.email),
            company=request.company,
            feedback=request.feedback,
            rating=request.rating,
            created_at=datetime.now(timezone.utc),
            phone=request.phone,
        )

        logger.info(
            "feedback received: %s (%s, %s) - %s/5",
            request.name, request.email, request.phone or "no phone",
            request.rating,
        )

        return {
            "status": "received",
            "message": "Thank you for your feedback.",
        }
    except Exception as error:
        logger.error("failed to save feedback: %s", error)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save feedback. Please try again later.",
        )


# ======================================================================
# BOOK A MEETING
# ======================================================================
#
# There is no automated email/SMS provider configured yet (see the
# admin panel's Integrations tab to add one later). Until then, a new
# booking is (1) saved to the database, where the admin panel's
# Meetings tab reads it, and (2) logged loudly on the server so it is
# never silently missed. It is never faked as "emailed" or "texted"
# when nothing was actually sent.

# The founder's published business contact. Both can be overridden per
# deployment (BUSINESS_CONTACT_EMAIL / BUSINESS_CONTACT_PHONE) so a resold
# or white-labelled instance does not advertise someone else's details.
BUSINESS_CONTACT_EMAIL = (os.getenv("BUSINESS_CONTACT_EMAIL") or "").strip() or "pratapsingh.anant@gmail.com"
BUSINESS_CONTACT_PHONE = (os.getenv("BUSINESS_CONTACT_PHONE") or "").strip() or "+91 7454951900"


@app.post("/api/book-meeting", tags=["demo"], dependencies=[Depends(deps.limit_form)])
def submit_meeting_booking(request: MeetingBookingRequest):
    """Submit a "Book a Meeting" request from the site's CTA / contact flow."""
    try:
        booking = store.create_meeting_booking(
            name=request.name,
            company=request.company,
            email=str(request.email),
            phone=request.phone,
            website=request.website,
            business_type=request.businessType,
            requirement=request.requirement,
            preferred_datetime=request.preferredDateTime,
            message=request.message,
            created_at=datetime.now(timezone.utc),
        )

        logger.info(
            "MEETING BOOKING #%s received - name=%s email=%s company=%s "
            "phone=%s website=%s business_type=%s preferred=%s "
            "requirement=%s | review in the admin panel or notify %s / %s",
            booking["id"], request.name, request.email,
            request.company or "not provided",
            request.phone or "not provided",
            request.website or "not provided",
            request.businessType or "not specified",
            request.preferredDateTime or "not specified",
            (request.requirement or request.message or "")[:200],
            BUSINESS_CONTACT_EMAIL, BUSINESS_CONTACT_PHONE,
        )

        return {
            "status": "received",
            "message": (
                "Thank you - your meeting request has been received. "
                "We will get back to you shortly to confirm a time."
            ),
        }
    except Exception as error:
        logger.error("failed to save meeting booking: %s", error)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save your request. Please try again later.",
        )


# ======================================================================
# ADMIN - INTEGRATIONS
# ======================================================================
#
# The whole point of this section: adding a model provider or one of
# your own services is a form in the browser, not a code change and a
# redeploy. Every route is behind require_admin, and NONE of them ever
# returns a stored credential - only a mask like "AIz...4f2c".

@app.get("/admin/integrations", tags=["admin"])
def admin_integrations(_: deps.Principal = Depends(deps.require_admin)):

    import integrations
    import vault

    return {
        "integrations": integrations.public_list(),
        "active_llm": store.get_setting(integrations.ACTIVE_LLM, ""),
        "vault": vault.status(),
    }


@app.get("/admin/integrations/types", tags=["admin"])
def admin_integration_types(_: deps.Principal = Depends(deps.require_admin)):
    """The catalogue the panel builds its forms from."""

    import integrations

    return {
        "types": [
            spec.public() for spec in integrations.PROVIDER_TYPES.values()
        ]
    }


@app.put("/admin/integrations/{provider_key}", tags=["admin"])
def admin_save_integration(
    provider_key: str,
    body: IntegrationSave,
    _: deps.Principal = Depends(deps.require_admin),
):
    """
    Create or update one integration.

    Leave the secret field out of `values` to keep the one already
    stored - the panel never has to send back a key it was not shown.
    """

    import integrations
    import vault

    if not vault.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Credentials cannot be stored because no encryption "
                "passphrase is set. Set SD_SECRET_KEY (or ADMIN_TOKEN) "
                "and restart."
            ),
        )

    try:
        result = integrations.save(
            provider_key=provider_key,
            provider_type=body.type,
            label=body.label,
            values=body.values,
            enabled=body.enabled,
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        )

    import agent_graph
    agent_graph.reset()

    logger.info("integration saved: %s (%s)", provider_key, body.type)

    return result


@app.delete("/admin/integrations/{provider_key}", tags=["admin"])
def admin_delete_integration(
    provider_key: str,
    _: deps.Principal = Depends(deps.require_admin),
):
    import integrations

    if not integrations.delete(provider_key):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No such integration.",
        )

    import agent_graph
    agent_graph.reset()

    return {"deleted": provider_key}


@app.post("/admin/integrations/{provider_key}/test", tags=["admin"])
def admin_test_integration(
    provider_key: str,
    _: deps.Principal = Depends(deps.require_admin),
):
    """Actually call it. A key that looks right but is not works here."""

    import integrations

    return integrations.test(provider_key)


@app.post("/admin/integrations/{provider_key}/activate", tags=["admin"])
def admin_activate_integration(
    provider_key: str,
    _: deps.Principal = Depends(deps.require_admin),
):
    """Make this model the agent's brain, from the next message on."""

    import integrations

    try:
        chosen = integrations.activate(provider_key)

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        )

    import agent_graph
    agent_graph.reset()

    logger.info("active model is now %s", provider_key)

    return {
        "active": chosen.key,
        "label": chosen.label,
        "model": chosen.get("model"),
    }


# ======================================================================
# ADMIN - AGENT CONFIGURATION
# ======================================================================

@app.get("/admin/agent", tags=["admin"])
def admin_agent(_: deps.Principal = Depends(deps.require_admin)):

    import agent_graph
    import agent_prompt
    import integrations

    return {
        "status": agent_graph.describe(),
        "system_prompt": integrations.system_prompt(),
        "default_prompt": agent_prompt.SYSTEM_PROMPT,
        "overridden": bool(
            store.get_setting(integrations.SYSTEM_PROMPT, "").strip()
        ),
    }


@app.put("/admin/agent", tags=["admin"])
def admin_save_agent(
    body: AgentSettings,
    _: deps.Principal = Depends(deps.require_admin),
):
    """
    Save an instruction override. Send an empty string to go back to
    the built-in prompt - the default is never lost.
    """

    import agent_graph
    import integrations

    if body.system_prompt is not None:
        integrations.set_system_prompt(body.system_prompt)

    agent_graph.reset()

    return {"saved": True, "status": agent_graph.describe()}


@app.get("/admin/whatsapp", tags=["admin"])
def admin_whatsapp(_: deps.Principal = Depends(deps.require_admin)):
    """The WhatsApp inquiry button's current number/message, and where
    it is coming from (this admin panel, or the WHATSAPP_NUMBER env
    var, or nowhere - in which case the button is hidden site-wide)."""

    import integrations

    configured = store.get_setting(integrations.WHATSAPP_NUMBER, "").strip()

    return {
        **integrations.whatsapp_config(),
        "source": "admin" if configured else (
            "environment" if config.WHATSAPP_NUMBER else "none"
        ),
    }


@app.put("/admin/whatsapp", tags=["admin"])
def admin_save_whatsapp(
    body: WhatsAppSettings,
    _: deps.Principal = Depends(deps.require_admin),
):
    """
    Set the WhatsApp click-to-chat number for business inquiries - the
    number a visitor reaches when they click "Inquire on WhatsApp" on
    the live demo or contact page. Send an empty/omitted number to turn
    the button off again.

    This is exactly what makes the agent resellable without a code
    change: whoever we hand an API key and an admin token to sets THEIR
    OWN WhatsApp number here, and every page they deploy picks it up
    from GET /api/site.
    """

    import integrations

    integrations.set_whatsapp(body.number, body.message)

    return {"saved": True, **integrations.whatsapp_config()}


# ======================================================================
# ADMIN - ENQUIRIES
# ======================================================================

@app.get("/admin/enquiries", tags=["admin"])
def admin_enquiries(
    limit: int = 100,
    _: deps.Principal = Depends(deps.require_admin),
):
    return {"enquiries": store.list_enquiries(limit=min(limit, 500))}


@app.patch("/admin/enquiries/{enquiry_id}", tags=["admin"])
def admin_update_enquiry(
    enquiry_id: int,
    body: EnquiryStatus,
    _: deps.Principal = Depends(deps.require_admin),
):
    if not store.update_enquiry_status(enquiry_id, body.status):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No such enquiry.",
        )

    return {"id": enquiry_id, "status": body.status}


# ======================================================================
# ADMIN - FEEDBACK
# ======================================================================

@app.get("/admin/feedback", tags=["admin"])
def admin_feedback(
    limit: int = 100,
    _: deps.Principal = Depends(deps.require_admin),
):
    return {
        "feedback": store.list_feedback(limit=min(limit, 500)),
        "average_rating": store.feedback_average_rating(),
    }


# ======================================================================
# ADMIN - MEETING BOOKINGS
# ======================================================================

@app.get("/admin/meeting-bookings", tags=["admin"])
def admin_meeting_bookings(
    limit: int = 100,
    _: deps.Principal = Depends(deps.require_admin),
):
    return {"bookings": store.list_meeting_bookings(limit=min(limit, 500))}


@app.patch("/admin/meeting-bookings/{booking_id}", tags=["admin"])
def admin_update_meeting_booking(
    booking_id: int,
    body: BookingStatus,
    _: deps.Principal = Depends(deps.require_admin),
):
    if not store.update_meeting_booking_status(booking_id, body.status):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No such booking.",
        )

    return {"id": booking_id, "status": body.status}


@app.get("/robots.txt", include_in_schema=False)
def robots(request: Request):
    base = config.public_base_url(str(request.base_url))

    lines = [
        "User-agent: *",
        "Allow: /",
        # No value in indexing these, and the admin page should never
        # appear in a search result.
        "Disallow: /admin",
        "Disallow: /admin.html",
        "Disallow: /checkout",
        "Disallow: /checkout.html",
        "Disallow: /api/",
        "Disallow: /v1/",
        "",
        f"Sitemap: {base}/sitemap.xml",
        "",
    ]

    return Response("\n".join(lines), media_type="text/plain")


# path, change frequency, priority
SITEMAP_PAGES = [
    ("/", "weekly", "1.0"),
    ("/demo", "weekly", "0.9"),
    ("/contact", "monthly", "0.8"),
    ("/report", "weekly", "0.9"),
    ("/sample", "monthly", "0.8"),
    ("/how-it-works", "monthly", "0.7"),
    ("/business", "monthly", "0.8"),
    ("/faq", "monthly", "0.6"),
    ("/book-meeting", "monthly", "0.8"),
    ("/feedback", "monthly", "0.3"),
    # Stage 5: the daily Rashifal pages (recalculated through the day).
    ("/rashifal", "daily", "0.9"),
    ("/hi/rashifal", "daily", "0.9"),
    # The free Kundli Milan calculator.
    ("/kundli-milan", "monthly", "0.9"),
    ("/hi/kundli-milan", "monthly", "0.9"),
] + [(f"/rashifal/{slug}", "daily", "0.8") for slug in __import__("rashifal").SLUGS] \
  + [(f"/hi/rashifal/{slug}", "daily", "0.8") for slug in __import__("rashifal").SLUGS]


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap(request: Request):
    base = config.public_base_url(str(request.base_url))
    today = datetime.now(timezone.utc).date().isoformat()

    entries = "".join(
        f"<url><loc>{base}{path}</loc>"
        f"<lastmod>{today}</lastmod>"
        f"<changefreq>{freq}</changefreq>"
        f"<priority>{priority}</priority></url>"
        for path, freq, priority in SITEMAP_PAGES
    )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{entries}"
        "</urlset>"
    )

    return Response(xml, media_type="application/xml")


@app.get("/api/site", tags=["site"])
def site_settings(request: Request):
    """
    Public, non-secret settings the front end needs: the canonical base
    URL, which payment methods are live, and the price of each plan.
    """

    import integrations

    return {
        "base_url": config.public_base_url(str(request.base_url)),
        "app": config.APP_NAME,
        "tagline": config.SITE_TAGLINE,
        "contact_email": config.CONTACT_EMAIL,
        "business_name": config.BUSINESS_NAME,
        "created_by": "Anant Pratap Singh",
        "created_by_title": "Founder & CEO, Sanatan Drishti",
        "business_contact_email": BUSINESS_CONTACT_EMAIL,
        "business_contact_phone": BUSINESS_CONTACT_PHONE,
        # Click-to-chat WhatsApp inquiry link - admin-configurable per
        # deployment (Settings -> WhatsApp), None/hidden if never set.
        "whatsapp": integrations.whatsapp_config(),
    }


# ======================================================================
# WEB PAGES
# ======================================================================

# Clean URLs: /pricing as well as /pricing.html, so links can be
# tidy without breaking anything that already points at the .html form.
PAGES = [
    "index",
    "demo",
    "contact",
    "report",
    "sample",
    "how-it-works",
    "business",
    "pricing",
    "faq",
    "book-meeting",
    "feedback",
    "admin",
    # pre-Stage-5: the login page, the signed-in app and the old account page (all three were
    # written earlier but never routed, so /login answered 404), and the home page's new address.
    "login",
    "app",
    "account",
    "home",
]


if WEB_DIR.is_dir():

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    _pages = pageserve.PageCache()

    def _html(name: str, request: Request):
        path = WEB_DIR / f"{'index' if name == 'home' else name}.html"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Page not found.")
        base = config.public_base_url(str(request.base_url))
        return HTMLResponse(_pages.render(path, base))

    @app.get("/", include_in_schema=False)
    def index(request: Request):
        """Stage 5 (20 Nov 2026): a visitor meets the public landing page (live sky, free Kundli,
        report library, plans) - value before signup. A signed-in account goes to its dashboard.
        Sign-in lives at /login."""
        if config.accounts_are_configured():
            import accounts as _accounts
            from fastapi.responses import RedirectResponse
            if _accounts.user_from_request(request):
                return RedirectResponse("/app", status_code=303)
        return _html("index", request)

    def _page(name: str):
        def handler(request: Request):
            return _html(name, request)

        return handler

    for page in PAGES:
        app.add_api_route(
            f"/{page}.html",
            _page(page),
            methods=["GET"],
            include_in_schema=False,
            name=f"page_{page}",
        )
        if page != "index":
            app.add_api_route(
                f"/{page}",
                _page(page),
                methods=["GET"],
                include_in_schema=False,
                name=f"clean_{page}",
            )


if __name__ == "__main__":

    import uvicorn

    uvicorn.run("api:app", host="127.0.0.1", port=8000, reload=True)
