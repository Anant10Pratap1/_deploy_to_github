"""
Sanatan Drishti - the signed-in app's API (pre-Stage-5): reports, subscriptions, payments.

    GET  /api/app/state                  account, plan, counters, navigation and every report with
                                         this account's access (the website renders from this)
    GET  /api/reports/access             the same report list (Module 16 name)
    POST /api/reports/generate           {report_id, input, idempotency_key[, kundli_ref]}
    GET  /api/reports/history            this account's generated reports
    GET  /api/reports/{ref}              reopen one of them (ownership checked in the database)

    GET  /api/payments/plans
    POST /api/payments/create-order      {plan_id}
    POST /api/payments/create-qr         {plan_id}
    POST /api/payments/verify            {razorpay_order_id, razorpay_payment_id, razorpay_signature}
    POST /api/payments/webhook           Razorpay -> server (signature over the raw body)
    GET  /api/payments/status/{order_id}
    GET  /api/payments/history
    GET  /api/subscription/status

Every route except the webhook and the plan list needs a signed-in account; the owner is
always taken from the session, never from the request. The permission decisions are made
by entitlements.py alone.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import accounts
import catalog
import config
import deps
import entitlements
import report_producers as producers
import subscriptions

logger = logging.getLogger("sanatan_drishti.app")

NO_STORE = {"Cache-Control": "no-store"}
IDEM = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")


def _json_post(request: Request) -> None:
    """CSRF guard for cookie-authenticated POSTs: JSON, and (when sent) an Origin of this site."""
    if request.method != "POST":
        return
    import auth_routes
    auth_routes._json_same_origin(request)


router = APIRouter(dependencies=[Depends(_json_post)])
webhook_router = APIRouter()


def _user(request: Request) -> Dict[str, Any]:
    user = accounts.user_from_request(request)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in to continue.",
                            headers={**NO_STORE, "X-SD-Reason": "login_required"})
    return user


def _unavailable(detail: str = "We could not complete that just now. Nothing was used. Please try again in a minute."):
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail,
                         headers={**NO_STORE, "Retry-After": "30", "X-SD-Reason": "unavailable"})


def _state(user: Dict[str, Any]) -> entitlements.State:
    try:
        return entitlements.load_state(user)
    except entitlements.StoreUnavailable:
        raise _unavailable()


# ----------------------------------------------------------------------
# State
# ----------------------------------------------------------------------

@router.get("/api/app/state", tags=["app"])
def app_state(request: Request):
    user = accounts.user_from_request(request)
    base = {"navigation": catalog.NAVIGATION, "dev_pages": catalog.DEV_PAGES,
            "plans": [p.as_dict() for p in catalog.subscription_plans()],
            "accounts_enabled": config.accounts_are_configured(),
            "payments_enabled": subscriptions.enabled(), "payment_mode": config.razorpay_mode()}
    if not user:
        return JSONResponse({**base, "authenticated": False,
                             "reports": [r.as_dict() for r in catalog.REPORTS]}, headers=NO_STORE)
    state = _state(user)
    info = accounts.account_info(state.user_id) or {}
    return JSONResponse({**base, "authenticated": True,
                         "user": {"email": user.get("email"), "member_since": user.get("created_at"),
                                  "email_verified": bool(info.get("email_verified")),
                                  "profile": info.get("profile") or {}},
                         "summary": entitlements.summary(state),
                         "reports": entitlements.evaluate_all(state)}, headers=NO_STORE)


@router.get("/api/reports/access", tags=["app"])
def reports_access(request: Request):
    state = _state(_user(request))
    return JSONResponse({"reports": entitlements.evaluate_all(state), "summary": entitlements.summary(state)},
                        headers=NO_STORE)


# ----------------------------------------------------------------------
# Generating
# ----------------------------------------------------------------------

class Generate(BaseModel):
    report_id: str = Field(max_length=40)
    input: Dict[str, Any] = Field(default_factory=dict)
    idempotency_key: Optional[str] = Field(default=None, max_length=64)
    kundli_ref: Optional[str] = Field(default=None, max_length=64)


INPUT_KEYS = ("name", "date_of_birth", "birth_time", "birth_place", "partner_name", "partner_date_of_birth",
              "partner_birth_time", "partner_birth_place", "language")


def _clean_input(raw: Dict[str, Any]) -> Dict[str, str]:
    return {k: str(raw[k]).strip()[:120] for k in INPUT_KEYS if isinstance(raw.get(k), (str, int, float))
            and str(raw[k]).strip()}


_REASON_STATUS = {"login_required": 401, "email_unverified": 403, "premium_required": 402,
                  "limit_reached": 402, "unknown_report": 404, "duplicate": 409}


def _model_error(error: BaseException) -> bool:
    try:
        import llm_provider
        return isinstance(error, (llm_provider.ModelUnavailable, llm_provider.ModelMisconfigured))
    except Exception:
        return False


@router.post("/api/reports/generate", tags=["app"],
             dependencies=[Depends(deps.rate_limit("app-generate", 30, 600))])
def reports_generate(body: Generate, request: Request):
    user = _user(request)
    state = _state(user)
    report = catalog.get(body.report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="That report does not exist.",
                            headers={"X-SD-Reason": "unknown_report"})

    idem = body.idempotency_key if body.idempotency_key and IDEM.match(body.idempotency_key) else None
    import secrets
    idem = idem or "auto_" + secrets.token_urlsafe(16)

    if report.needs == "kundli":
        source = entitlements.stored_report(state, body.kundli_ref or "") if body.kundli_ref else None
        if not source or source.get("report_type") != "kundli":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Generate your Kundli first, then open this section for it.",
                                headers={"X-SD-Reason": "kundli_required"})
        inputs = dict(source.get("input") or {})
        inputs["kundli_ref"] = source.get("ref")

        def producer(i, kind=report.id, premium=state.premium):
            chart = producers._chart(producers.birth_from(i))
            return producers.preview(kind, chart, premium)
    else:
        inputs = _clean_input(body.input)
        producer = producers.PRODUCERS[report.id]

    label = inputs.get("name", "")
    if report.needs == "two_births" and inputs.get("partner_name"):
        label = f"{label} & {inputs['partner_name']}"

    try:
        outcome = entitlements.run(report.id, state, idem, label, inputs, producer,
                                   lambda result: producers.validate(report.id, result))
    except entitlements.AccessDenied as denied:
        raise HTTPException(status_code=_REASON_STATUS.get(denied.reason, 402), detail=denied.public,
                            headers={**NO_STORE, "X-SD-Reason": denied.reason})
    except producers.InputInvalid as error:
        raise HTTPException(status_code=422, detail=error.public, headers={"X-SD-Reason": "input"})
    except entitlements.StoreUnavailable:
        raise _unavailable()
    except entitlements.GenerationFailed as failed:
        raise _unavailable(failed.public)
    except Exception as error:
        if _model_error(error):
            logger.warning("%s: the language model could not write it: %s", report.id, type(error).__name__)
            raise _unavailable("The written part of this report could not be generated right now (the "
                               "language model is busy). Nothing was used from your allowance. Please try "
                               "again in a minute.")
        logger.exception("%s failed", report.id)
        raise _unavailable("Something went wrong while generating this report. Nothing was used from your "
                           "allowance. Please try again.")

    try:
        after = entitlements.load_state(user)
        summary = entitlements.summary(after)
        access = entitlements.decide(report, after)
    except entitlements.StoreUnavailable:
        summary, access = None, None
    return JSONResponse({"ref": outcome["ref"], "report_id": report.id, "result": outcome["result"],
                         "spent": outcome["spent"], "summary": summary, "access": access}, headers=NO_STORE)


@router.get("/api/reports/history", tags=["app"])
def reports_history(request: Request):
    state = _state(_user(request))
    try:
        rows = entitlements.history(state, 100)
    except entitlements.StoreUnavailable:
        raise _unavailable()
    names = {r.id: r.name for r in catalog.REPORTS}
    return JSONResponse({"reports": [{**r, "name": names.get(r.get("report_type"), r.get("report_type"))}
                                     for r in rows]}, headers=NO_STORE)


@router.get("/api/reports/{ref}", tags=["app"])
def reports_open(ref: str, request: Request):
    state = _state(_user(request))
    try:
        row = entitlements.stored_report(state, ref)
    except entitlements.StoreUnavailable:
        raise _unavailable()
    if not row:
        raise HTTPException(status_code=404, detail="That report was not found.")
    return JSONResponse({"ref": row.get("ref"), "report_id": row.get("report_type"), "label": row.get("label"),
                         "created_at": row.get("created_at"), "result": row.get("result"),
                         "input": {k: v for k, v in (row.get("input") or {}).items() if k != "kundli_ref"}},
                        headers=NO_STORE)


# ----------------------------------------------------------------------
# AI Astrologer (its own allowance: astrologer.py)
# ----------------------------------------------------------------------

class AskTurn(BaseModel):
    role: str = Field("user", max_length=20)
    content: str = Field("", max_length=4000)


class Ask(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: List[AskTurn] = Field(default_factory=list, max_length=40)
    language: str = Field("en", max_length=10)
    kundli_ref: Optional[str] = Field(default=None, max_length=64)
    idempotency_key: Optional[str] = Field(default=None, max_length=64)
    mode: str = Field("quick", pattern=r"^(quick|detailed)$")


@router.get("/api/astrologer/allowance", tags=["app"])
def astrologer_allowance(request: Request):
    import astrologer
    state = _state(_user(request))
    return JSONResponse({"allowance": astrologer.allowance(state), "verified": state.verified}, headers=NO_STORE)


@router.post("/api/astrologer/ask", tags=["app"],
             dependencies=[Depends(deps.rate_limit("app-astrologer", 20, 60))])
def astrologer_ask(body: Ask, request: Request):
    import astrologer
    import languages
    user = _user(request)
    state = _state(user)
    try:
        languages.normalise(body.language)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    birth = None
    if body.kundli_ref:
        try:
            source = entitlements.stored_report(state, body.kundli_ref)
        except entitlements.StoreUnavailable:
            raise _unavailable()
        if source and source.get("report_type") == "kundli":
            birth = source.get("input") or None
    idem = body.idempotency_key if body.idempotency_key and IDEM.match(body.idempotency_key) else None
    try:
        out = astrologer.ask(state, body.message.strip(), [t.model_dump() for t in body.history],
                             body.language, birth, idem, mode=body.mode)
    except entitlements.AccessDenied as denied:
        return JSONResponse(status_code=_REASON_STATUS.get(denied.reason, 402),
                            content={"detail": denied.public, "reason": denied.reason,
                                     "allowance": astrologer.allowance(state)},
                            headers={**NO_STORE, "X-SD-Reason": denied.reason})
    except entitlements.StoreUnavailable:
        raise _unavailable()
    except astrologer.AnswerFailed as failed:
        raise _unavailable(failed.public)
    return JSONResponse(out, headers=NO_STORE)


# ----------------------------------------------------------------------
# Payments and subscriptions
# ----------------------------------------------------------------------

class PlanChoice(BaseModel):
    plan_id: str = Field(max_length=40)


class CheckoutProof(BaseModel):
    razorpay_order_id: str = Field(max_length=64)
    razorpay_payment_id: str = Field(max_length=64)
    razorpay_signature: str = Field(max_length=128)


def _refused(error: subscriptions.PaymentRefused):
    return HTTPException(status_code=error.status, detail=error.public,
                         headers={**NO_STORE, "X-SD-Reason": error.reason})


@router.get("/api/payments/plans", tags=["payments"])
def payments_plans():
    return JSONResponse({"plans": [p.as_dict() for p in catalog.subscription_plans()],
                         "enabled": subscriptions.enabled(), "mode": config.razorpay_mode(),
                         "key_id": config.RAZORPAY_KEY_ID if subscriptions.enabled() else None},
                        headers=NO_STORE)


@router.post("/api/payments/create-order", tags=["payments"],
             dependencies=[Depends(deps.rate_limit("pay-create", 20, 600))])
def payments_create_order(body: PlanChoice, request: Request):
    user = _user(request)
    try:
        return JSONResponse(subscriptions.create_order(int(user["user_id"]), body.plan_id), headers=NO_STORE)
    except subscriptions.PaymentRefused as error:
        raise _refused(error)


@router.post("/api/payments/create-qr", tags=["payments"],
             dependencies=[Depends(deps.rate_limit("pay-qr", 10, 600))])
def payments_create_qr(body: PlanChoice, request: Request):
    user = _user(request)
    try:
        return JSONResponse(subscriptions.create_qr(int(user["user_id"]), body.plan_id), headers=NO_STORE)
    except subscriptions.PaymentRefused as error:
        raise _refused(error)


@router.post("/api/payments/verify", tags=["payments"],
             dependencies=[Depends(deps.rate_limit("pay-verify", 30, 600))])
def payments_verify(body: CheckoutProof, request: Request):
    user = _user(request)
    try:
        return JSONResponse(subscriptions.verify_checkout(int(user["user_id"]), body.razorpay_order_id,
                                                          body.razorpay_payment_id, body.razorpay_signature),
                            headers=NO_STORE)
    except subscriptions.PaymentRefused as error:
        raise _refused(error)


@router.get("/api/payments/status/{order_id}", tags=["payments"],
            dependencies=[Depends(deps.rate_limit("pay-status", 120, 600))])
def payments_status(order_id: str, request: Request):
    user = _user(request)
    try:
        return JSONResponse(subscriptions.status(int(user["user_id"]), order_id), headers=NO_STORE)
    except subscriptions.PaymentRefused as error:
        raise _refused(error)


@router.get("/api/payments/history", tags=["payments"])
def payments_history(request: Request):
    user = _user(request)
    try:
        return JSONResponse({"payments": subscriptions.history(int(user["user_id"]))}, headers=NO_STORE)
    except subscriptions.PaymentRefused as error:
        raise _refused(error)


@router.get("/api/payments/receipt/{order_id}", tags=["payments"])
def payments_receipt(order_id: str, request: Request):
    user = _user(request)
    try:
        return JSONResponse(subscriptions.receipt(int(user["user_id"]), order_id), headers=NO_STORE)
    except subscriptions.PaymentRefused as error:
        raise _refused(error)


@router.get("/api/subscription/status", tags=["payments"])
def subscription_status(request: Request):
    user = _user(request)
    try:
        return JSONResponse(subscriptions.subscription_status(int(user["user_id"])), headers=NO_STORE)
    except subscriptions.PaymentRefused as error:
        raise _refused(error)


@webhook_router.post("/api/payments/webhook", tags=["payments"], include_in_schema=False)
async def payments_webhook(request: Request):
    raw = await request.body()
    if len(raw) > 256 * 1024:
        raise HTTPException(status_code=413, detail="Too large.")
    signature = request.headers.get("x-razorpay-signature")
    if not signature:
        raise HTTPException(status_code=400, detail="Missing webhook signature")
    from starlette.concurrency import run_in_threadpool
    try:
        result = await run_in_threadpool(subscriptions.handle_webhook, raw, signature,
                                         request.headers.get("x-razorpay-event-id"))
    except subscriptions.PaymentRefused as error:
        raise HTTPException(status_code=error.status, detail=error.public)
    return JSONResponse(result)
