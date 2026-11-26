"""
Sanatan Drishti - the consistent business endpoint (Stage 7, B2B API).

    POST /v1/astrology/report      one astrology report for one customer
    GET  /v1/openapi.json          the business API's OpenAPI document (public, business routes only)

Why a new route next to /v1/report
----------------------------------
/v1/report already works and is kept exactly as it is (existing integrations depend on its flat
request and response). Businesses evaluating the API asked for three things it does not give:

  * one envelope for every outcome: {"success": true|false, "request_id": ..., "data" | "error"}
  * the customer nested and named the way their CRM names it (time_of_birth, place_of_birth,
    gender) and the language by name ("English", "Hindi") as well as by code
  * what the call cost them: credits consumed, calls this month, the key's limit, what is left

The work underneath is the same function /v1/report uses (api._run_report): the real astrology
engine, then the configured model (Gemini on the live site) for the written reading, with the same
caching, slotting, fallbacks and metering. Nothing here is simulated: an engine or model failure
comes back as an error envelope with the real reason.

Gender is accepted and echoed back because businesses store it, but a Vedic birth chart does not
depend on it, so it does not change the calculation (said so in the docs).
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

import deps
import languages
import store

logger = logging.getLogger("sanatan_drishti.b2b")

# Error codes a client can switch on (the HTTP status says the same thing more coarsely).
ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    402: "payment_required",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    422: "invalid_request",
    429: "limit_reached",
    500: "server_error",
    502: "upstream_error",
    503: "service_unavailable",
    504: "timeout",
}

_NAMES = {name.lower(): code for code, name in languages.SUPPORTED_LANGUAGES.items()}


def request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "") or ""


def error_envelope(request: Request, status_code: int, message: str, code: Optional[str] = None,
                   details: Any = None, headers: Optional[Dict[str, str]] = None) -> JSONResponse:
    body: Dict[str, Any] = {
        "success": False,
        "request_id": request_id(request),
        "error": {"code": code or ERROR_CODES.get(status_code, "error"), "status": status_code,
                  "message": message},
    }
    if details:
        body["error"]["details"] = details
    return JSONResponse(status_code=status_code, content=body, headers=headers)


def _validation_details(error: RequestValidationError):
    out = []
    for item in error.errors():
        loc = [str(p) for p in item.get("loc", []) if p not in ("body",)]
        out.append({"field": ".".join(loc) or "body", "message": item.get("msg", "invalid value")})
    return out


class EnvelopeRoute(APIRoute):
    """Turns every error raised for this route - the API key check, the monthly limit, a bad
    body, the engine, the model - into the same {"success": false, ...} envelope."""

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def wrapped(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as error:
                details = _validation_details(error)
                first = details[0] if details else {"field": "body", "message": "invalid request"}
                return error_envelope(request, 422, f"{first['field']}: {first['message']}",
                                      details=details)
            except HTTPException as error:
                detail = error.detail
                message = detail if isinstance(detail, str) else str(detail)
                code = None
                if error.status_code == 429 and "per minute" in message:
                    code = "rate_limited"
                elif error.status_code == 429:
                    code = "monthly_limit_reached"
                elif error.status_code == 422 and message.lower().startswith("unsupported language"):
                    code = "unsupported_language"
                return error_envelope(request, error.status_code, message, code=code,
                                      headers=getattr(error, "headers", None))
            except store.DurableUnavailable:
                return error_envelope(request, 503, "The key database is temporarily unavailable. "
                                      "Nothing was charged. Please try again in a minute.",
                                      headers={"Retry-After": "30"})
            except Exception:                              # logged in full; no internals to the caller
                logger.exception("b2b request %s failed", request_id(request))
                return error_envelope(request, 500, "The report could not be produced because of a "
                                      "server error. Nothing was charged. Quote the request_id to support.")

        return wrapped


router = APIRouter(route_class=EnvelopeRoute)


class Customer(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, examples=["Test Customer"])
    date_of_birth: str = Field(..., min_length=6, max_length=20,
                               description="YYYY-MM-DD or DD-MM-YYYY", examples=["1995-05-15"])
    time_of_birth: str = Field(..., min_length=3, max_length=20,
                               description='24-hour "10:30" or "10:30 AM"', examples=["10:30"])
    place_of_birth: str = Field(..., min_length=2, max_length=200,
                                description="City, state, country", examples=["Meerut, Uttar Pradesh, India"])
    gender: Optional[str] = Field(default=None, pattern=r"^(?i:male|female|other|unspecified)$",
                                  description="Stored and echoed back; a Vedic chart does not depend on it.")


class ReportRequest(BaseModel):
    customer: Customer
    language: str = Field("English", max_length=20,
                          description='"English", "Hindi" (or a code: en, hi, ta, te, mr, ml, kn, or, bn, gu)')


def language_code(value: Optional[str]) -> str:
    text = (value or "en").strip()
    code = _NAMES.get(text.lower(), text.lower())
    return languages.normalise(code)                     # ValueError -> 422 unsupported_language


def _usage(principal: deps.Principal) -> Dict[str, Any]:
    used = store.usage_this_month(principal.id)
    limit = 0
    for row in store.list_api_keys():
        if row.get("id") == principal.key_id:
            limit = int(row.get("monthly_limit") or 0)
            break
    limit = limit or int(principal.plan.reports_per_month or 0)
    return {"calls_this_month": used, "monthly_limit": limit or None,
            "remaining_this_month": (max(0, limit - used) if limit else None)}


@router.post("/v1/astrology/report", tags=["business"], summary="Generate an astrology report for one customer")
def astrology_report(body: ReportRequest, request: Request,
                     principal: deps.Principal = Depends(deps.enforce_api_quota)):
    """
    Calculates the customer's sidereal (Lahiri) birth chart with the Sanatan Drishti engine, then
    writes the reading with the configured model. One successful, complete report = 1 credit.
    A repeat of the same request within a few minutes is served from cache and costs nothing; a
    reading that could not be completed is delivered with `reading_complete: false` and costs nothing.
    """
    import api                                            # lazy: api includes this router

    try:
        code = language_code(body.language)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None

    details = api.BirthDetails(
        name=body.customer.name.strip(),
        date_of_birth=body.customer.date_of_birth.strip(),
        birth_time=body.customer.time_of_birth.strip(),
        birth_place=body.customer.place_of_birth.strip(),
        language=code,
    )

    before = store.usage_this_month(principal.id)
    started = time.monotonic()
    try:
        result = api._run_report(details, principal, "/v1/astrology/report")
    except api.ChartError as error:                      # bad date, time or place: the caller's input
        raise HTTPException(status_code=422, detail=str(error)) from None
    took = int((time.monotonic() - started) * 1000)
    usage = _usage(principal)
    credits = max(0, usage["calls_this_month"] - before)

    logger.info("b2b report: request_id=%s key=%s ms=%s complete=%s credits=%s", request_id(request),
                principal.key_id, took, result.get("reading_complete", True), credits)

    return {
        "success": True,
        "request_id": request_id(request),
        "data": {
            "customer": {"name": details.name, "gender": (body.customer.gender or None) and body.customer.gender.lower()},
            "language": code,
            "report": result.get("report_markdown", ""),
            "sections": result.get("sections", []),
            "reading_complete": bool(result.get("reading_complete", True)),
            "reading_unavailable": bool(result.get("reading_unavailable", False)),
            "missing_sections": result.get("missing_sections", []),
            "model": result.get("model"),
            "chart": result.get("chart", {}),
        },
        "usage": dict(usage, credits_consumed=credits),
        "meta": {"processing_ms": took, "api_version": "2026-11-26"},
    }


# ----------------------------------------------------------------------
# The business API's OpenAPI document. The full /docs stays off on the public site (it lists
# admin and internal routes); this one lists only what a business can call with its key.
# ----------------------------------------------------------------------

_BUSINESS_PATHS = re.compile(r"^/(v1/|api/health$)")
_openapi_cache: Dict[str, Any] = {}


@router.get("/v1/openapi.json", include_in_schema=False)
def business_openapi(request: Request):
    if "doc" not in _openapi_cache:
        import copy
        import api
        full = copy.deepcopy(api.app.openapi())           # FastAPI's own builder (any version)
        paths = {p: v for p, v in full.get("paths", {}).items() if _BUSINESS_PATHS.match(p)}
        schemas = full.get("components", {}).get("schemas", {})
        keep, todo = set(), [paths]
        while todo:                                      # only the schemas these paths refer to
            node = todo.pop()
            if isinstance(node, dict):
                ref = node.get("$ref")
                if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
                    name = ref.rsplit("/", 1)[1]
                    if name not in keep and name in schemas:
                        keep.add(name)
                        todo.append(schemas[name])
                todo.extend(node.values())
            elif isinstance(node, list):
                todo.extend(node)
        doc = {
            "openapi": full.get("openapi", "3.1.0"),
            "info": {"title": "Sanatan Drishti Business API", "version": "1.0.0",
                     "description": "Vedic astrology for your product. Authenticate every call with "
                                    "the X-API-Key header. Full guide: /developers"},
            "paths": paths,
            "components": {"schemas": {k: schemas[k] for k in sorted(keep)},
                           "securitySchemes": {"ApiKey": {"type": "apiKey", "in": "header",
                                                          "name": "X-API-Key"}}},
            "security": [{"ApiKey": []}],
        }
        _openapi_cache["doc"] = doc
    return _openapi_cache["doc"]
