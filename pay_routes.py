"""
Sanatan Drishti - the web endpoints for pay-first reports (Razorpay).

All the logic is in passes.py; this module only turns it into HTTP. It is kept
apart from api.py so the payment surface can be read, reviewed and switched off
(by not setting the Razorpay variables) on its own. See docs/PAY_FIRST.md.

    GET  /api/pay/config           is paying on, and how much
    POST /api/pay/order            start a payment for one report
    POST /pay/callback             Razorpay sends the customer back here
    POST /api/pay/claim            retry turning a settled payment into a pass
    GET  /admin/passes             who is here now, who paid lately   (admin)
    POST /admin/passes/block       remove a customer                  (admin)
    POST /admin/passes/unblock     restore one                        (admin)
"""

from __future__ import annotations

import urllib.parse
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import config
import deps
import passes

router = APIRouter()

RAZORPAY_CHECKOUT_URL = "https://api.razorpay.com/v1/checkout/embedded"
PAY_FIELDS = ("razorpay_order_id", "razorpay_payment_id", "razorpay_signature")
MAX_CALLBACK_BYTES = 8192


class PayProof(BaseModel):
    """What Razorpay hands the browser after a payment."""

    razorpay_order_id: str = Field(max_length=64)
    razorpay_payment_id: str = Field(max_length=64)
    razorpay_signature: str = Field(max_length=128)


class OrderRef(BaseModel):
    order_id: str = Field(max_length=64)


def _payments_off() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Paid reports are not switched on yet.",
    )


@router.get("/api/pay/config", tags=["pay"])
def pay_config():
    """What the page needs to know: is paying switched on, and how much. No keys."""

    on = config.payments_are_configured()
    accounts_on = config.accounts_are_configured()

    return {
        "enabled": on,
        # With accounts on, the free allowance comes first and payment is the upgrade, so the
        # page must not ask for money before the visitor has signed in and used it.
        "required": bool(on and config.REQUIRE_PAYMENT_FOR_REPORT and not config.accounts_are_required()),
        "accounts": config.accounts_are_required(),
        "accounts_ready": accounts_on,
        "price_inr": config.REPORT_PRICE_INR if on else None,
        "mode": config.payment_mode(),
        "valid_hours": config.PASS_VALID_HOURS,
    }


@router.post("/api/pay/order", tags=["pay"], dependencies=[Depends(deps.limit_pay)])
def pay_order(request: Request, member: Optional[deps.Principal] = Depends(deps.require_account_to_pay)):
    """Start a payment for one report. The amount is fixed here, not by the browser."""

    if not config.payments_are_configured():
        raise _payments_off()

    try:
        started = passes.start_checkout(
            "sd" + uuid.uuid4().hex[:20],
            user_id=(member.claims.get("user_id") if member is not None else None),
        )
    except passes.PaymentUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The payment service did not answer. Nothing was charged. Please try again in a minute.",
            headers={"Retry-After": "15"},
        )

    base = config.PUBLIC_BASE_URL or str(request.base_url).rstrip("/")

    # The browser posts these fields to Razorpay's hosted checkout, which sends the
    # customer back to callback_url. (The key id is public by design.)
    return {
        "action": RAZORPAY_CHECKOUT_URL,
        "fields": {
            "key_id": config.RAZORPAY_KEY_ID,
            "order_id": started["order_id"],
            "name": "Sanatan Drishti",
            "description": "One complete Vedic astrology report",
            "callback_url": base + "/pay/callback",
            "cancel_url": base + "/report.html#payment=cancelled",
        },
        "amount_inr": started["amount"] / 100,
        "mode": config.payment_mode(),
    }


@router.post("/pay/callback", include_in_schema=False)
async def pay_callback(request: Request):
    """
    Razorpay sends the customer here after checkout (a form POST).

    Nothing in the request is trusted until passes.claim has checked the
    signature and asked Razorpay whether the order is paid. The pass goes back
    to the page in the URL fragment (#...), which browsers never send to any
    server and which does not appear in logs. The redirect target is fixed.
    """

    declared = request.headers.get("content-length") or ""
    fields = {name: "" for name in PAY_FIELDS}

    # No length, or too long: refuse before reading anything (a chunked body of
    # any size would otherwise be read in full).
    if not declared.isdigit() or int(declared) > MAX_CALLBACK_BYTES:
        outcome = {"status": "invalid"}
    else:
        parsed = urllib.parse.parse_qs(
            (await request.body()).decode("utf-8", "replace"),
            keep_blank_values=True, max_num_fields=40,
        )
        fields = {name: (parsed.get(name) or [""])[0] for name in PAY_FIELDS}
        outcome = await run_in_threadpool(passes.claim_outcome, *(fields[n] for n in PAY_FIELDS))

    return RedirectResponse(
        "/report.html#" + passes.return_fragment(outcome, fields),
        status_code=status.HTTP_303_SEE_OTHER,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.post("/api/pay/claim", tags=["pay"], dependencies=[Depends(deps.limit_pay)])
def pay_claim(proof: PayProof):
    """Retry turning a completed payment into a pass (used while a payment settles)."""

    outcome = passes.claim_outcome(
        proof.razorpay_order_id, proof.razorpay_payment_id, proof.razorpay_signature
    )

    if outcome["status"] == "ok":
        return outcome
    if outcome["status"] == "pending":
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=outcome)
    if outcome["status"] == "unavailable":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="We could not confirm your payment just now. Please try again in a minute.",
            headers={"Retry-After": "15"},
        )
    raise HTTPException(
        status_code=(status.HTTP_403_FORBIDDEN if outcome["status"] == "removed"
                     else status.HTTP_400_BAD_REQUEST),
        detail=outcome["detail"],
    )


# ---- admin: who has paid, who is here now, remove someone --------------

@router.get("/admin/passes", tags=["admin"])
def admin_passes(_: deps.Principal = Depends(deps.require_admin)):
    """Active passes (server memory) and recent payments (read from Razorpay).
    E-mail addresses are fetched from Razorpay for this view only and are not stored."""

    return passes.overview()


def _admin_block(order_id: str, blocked: bool) -> dict:
    try:
        return passes.block(order_id) if blocked else passes.unblock(order_id)
    except passes.PassInvalid as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.public)
    except passes.PaymentUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Razorpay did not answer, so nothing was changed. Try again.",
        )


@router.post("/admin/passes/block", tags=["admin"])
def admin_block_pass(body: OrderRef, _: deps.Principal = Depends(deps.require_admin)):
    """Remove an order: its pass stops working (within seconds) and the mark is
    kept on the Razorpay order, so it survives restarts. Refund in Razorpay if due."""

    return _admin_block(body.order_id, True)


@router.post("/admin/passes/unblock", tags=["admin"])
def admin_unblock_pass(body: OrderRef, _: deps.Principal = Depends(deps.require_admin)):
    return _admin_block(body.order_id, False)
