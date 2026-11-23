"""
Sanatan Drishti - Premium subscriptions paid through Razorpay (pre-Stage-5, Modules 7 and 16).

The life of a payment
---------------------
  1. create_order / create_qr     the server takes the price from catalog.subscription_plans()
                                  (never from the browser), creates the Razorpay order (or a
                                  single-use UPI QR code) and records it against the signed-in
                                  account in sd_orders with status "created" (pending)
  2. the customer pays            Razorpay Checkout (UPI ID, UPI QR, apps, cards, netbanking)
                                  or scans the Razorpay QR with any UPI app
  3. confirm                      reached three ways, all ending in the same function:
                                    * verify_checkout - the browser hands back Razorpay's signed
                                      proof; the HMAC signature is checked first
                                    * status          - the page polls while waiting (QR flow,
                                      a closed browser, a refresh of the result page)
                                    * handle_webhook  - Razorpay calls the server (signature over
                                      the RAW body, checked with the webhook secret)
                                  Whatever the route, the server then ASKS RAZORPAY for the
                                  payments of that order and activates only for a payment that is
                                  captured, in INR, for exactly the recorded amount. A signature
                                  alone, or a "success" from the browser, unlocks nothing.
  4. activate                     sd_subscription_activate: one transaction, idempotent (the
                                  callback and the webhook may both arrive; the second changes
                                  nothing), a renewal starts when the current period ends.

Failed payments mark the order "failed" (never a paid one); a cancelled checkout leaves it
"created" until it is paid or abandoned.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional

import catalog
import config
import durable
import razorpay_client as rz

logger = logging.getLogger("sanatan_drishti.subscriptions")

QR_MINUTES = 15
WEBHOOK_EVENTS = {"payment.authorized", "payment.captured", "payment.failed", "order.paid", "qr_code.credited",
                  "qr_code.closed"}


class PaymentRefused(Exception):
    """`reason` for logs and tests, `public` for the customer, `status` the HTTP code."""

    def __init__(self, reason: str, public: str, status: int = 400):
        super().__init__(public)
        self.reason, self.public, self.status = reason, public, status


def enabled() -> bool:
    return bool(config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET and config.durable_is_configured())


def _require_enabled() -> None:
    if not enabled():
        raise PaymentRefused("not_configured", "Payments are not available right now.", 503)


def _plan(plan_id: Any) -> catalog.SubscriptionPlan:
    plan = catalog.subscription_plan(plan_id) if isinstance(plan_id, str) else None
    if plan is None:
        raise PaymentRefused("unknown_plan", "Please choose one of the plans shown.")
    return plan


def _rpc(function: str, args: Dict[str, Any]) -> Any:
    try:
        return durable.rpc(function, args)
    except durable.DurableError as error:
        logger.error("%s failed: %s", function, error)
        raise PaymentRefused("store", "Payments are not available right now. Please try again in a minute.",
                             503) from None


def create_order(user_id: int, plan_id: Any) -> Dict[str, Any]:
    _require_enabled()
    plan = _plan(plan_id)
    try:
        order = rz.create_order(plan.amount_paise, f"sub_{int(user_id)}_{int(time.time())}",
                                {"sd_product": "subscription", "sd_user": str(int(user_id)),
                                 "sd_plan": plan.id})
    except rz.RazorpayError as error:
        logger.error("Razorpay order could not be created: %s", error)
        raise PaymentRefused("razorpay", "The payment could not be started. Please try again.", 502) from None
    _rpc("sd_order_create", {"p_order_id": order["id"], "p_user_id": int(user_id), "p_plan_id": plan.id,
                             "p_amount_paise": plan.amount_paise, "p_mode": config.razorpay_mode(),
                             "p_qr_id": None})
    return {"order_id": order["id"], "amount": plan.amount_paise, "currency": "INR",
            "key_id": config.RAZORPAY_KEY_ID, "plan": plan.as_dict(), "status": "created",
            "mode": config.razorpay_mode()}


def create_qr(user_id: int, plan_id: Any) -> Dict[str, Any]:
    """A Razorpay single-use UPI QR for the plan. The QR id is recorded as the order of this payment."""
    _require_enabled()
    plan = _plan(plan_id)
    close_by = int(time.time()) + QR_MINUTES * 60
    try:
        qr = rz.create_qr(plan.amount_paise, f"Sanatan Drishti {plan.name}", close_by,
                          {"sd_product": "subscription", "sd_user": str(int(user_id)), "sd_plan": plan.id})
    except rz.RazorpayError as error:
        logger.error("Razorpay QR could not be created: %s", error)
        raise PaymentRefused("qr_unavailable",
                             "A UPI QR code could not be created for this account. Please use the "
                             "payment window instead - it also shows a UPI QR.", 502) from None
    _rpc("sd_order_create", {"p_order_id": qr["id"], "p_user_id": int(user_id), "p_plan_id": plan.id,
                             "p_amount_paise": plan.amount_paise, "p_mode": config.razorpay_mode(),
                             "p_qr_id": qr["id"]})
    return {"qr_id": qr["id"], "order_id": qr["id"], "image_url": qr.get("image_url"),
            "close_by": close_by, "amount": plan.amount_paise, "plan": plan.as_dict(), "status": "created"}


def _row(order_id: Any) -> Optional[Dict[str, Any]]:
    if not (rz.valid_order_id(order_id) or rz.valid_qr_id(order_id)):
        return None
    row = _rpc("sd_order_get", {"p_order_id": order_id})
    return row if isinstance(row, dict) else None


def _owned(user_id: int, order_id: Any) -> Dict[str, Any]:
    row = _row(order_id)
    if row is None or int(row.get("user_id") or -1) != int(user_id):
        raise PaymentRefused("not_found", "That payment was not found.", 404)
    return row


def _plan_months(plan_id: str) -> int:
    """A plan's length in calendar months (1 month = same day next month, in UTC)."""
    plan = catalog.subscription_plan(plan_id)
    if plan and plan.months:
        return plan.months
    return 12 if "year" in (plan_id or "") else 1


def _public(row: Dict[str, Any], extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out = {"order_id": row.get("order_id"), "status": row.get("status"), "plan_id": row.get("plan_id"),
           "amount": row.get("amount_paise"), "currency": row.get("currency", "INR"),
           "method": row.get("method")}
    out.update(extra or {})
    return out


def confirm(row: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ask Razorpay what happened to this order (or QR) and record it. Activates the plan only for
    a captured INR payment of exactly the recorded amount (an authorized one is captured first).
    Returns the public status, mapped from Razorpay's payment states:
      created  - no payment attempt yet               (order: created)
      pending  - an attempt is created or authorized  (order: attempted)
      paid     - captured, verified, plan activated   (payment: captured / order: paid)
      failed   - every attempt failed                 (payment: failed)
    """

    if row.get("status") == "paid":
        status = _rpc("sd_subscription_status", {"p_user_id": int(row["user_id"])}) or {}
        return _public(row, {"premium_until": status.get("ends_at")})

    order_id = row["order_id"]
    try:
        payments = rz.qr_payments(order_id) if rz.valid_qr_id(order_id) else rz.order_payments(order_id)
    except rz.RazorpayError as error:
        logger.warning("payments of %s could not be read: %s", order_id, error)
        return _public(row, {"note": "Payment status could not be checked just now."})

    amount = int(row["amount_paise"])

    def exact(p):
        return int(p.get("amount") or 0) == amount and (p.get("currency") or "INR") == "INR"

    captured = [p for p in payments if p.get("status") == "captured" and exact(p)]
    if not captured:
        # Approved by the bank but not captured (the account's capture setting is manual, or
        # auto-capture has not run yet). Capture it here; Razorpay would otherwise refund it.
        for p in payments:
            if p.get("status") == "authorized" and exact(p):
                try:
                    done = rz.capture_payment(str(p.get("id")), amount, "INR")
                except rz.RazorpayError as error:
                    logger.warning("payment %s of %s could not be captured yet: %s", p.get("id"), order_id, error)
                    continue
                if done.get("status") == "captured":
                    logger.info("captured authorized payment %s of %s", p.get("id"), order_id)
                    captured = [{**p, **done}]
                    break
    if captured:
        payment = captured[0]
        result = _rpc("sd_subscription_activate", {
            "p_order_id": order_id, "p_payment_id": str(payment.get("id")), "p_amount_paise": amount,
            "p_months": _plan_months(row.get("plan_id")), "p_method": str(payment.get("method") or "")[:20]})
        state = (result or {}).get("status")
        if state in ("activated", "exists"):
            if state == "activated":
                logger.info("subscription activated for order %s", order_id)
            try:
                import accounts
                accounts.forget_account(int(row["user_id"]))
            except Exception:
                pass
            return _public({**row, "status": "paid", "method": payment.get("method")},
                           {"premium_until": result.get("ends_at")})
        logger.error("order %s could not be activated: %s", order_id, state)
        return _public(row, {"note": "The payment needs a manual check. Please contact us."})

    wrong_amount = [p for p in payments if p.get("status") == "captured"]
    if wrong_amount:
        logger.error("order %s has a captured payment of a different amount", order_id)
        return _public(row, {"note": "The payment amount did not match. Please contact us."})

    if payments and all(p.get("status") == "failed" for p in payments):
        reason = str(payments[0].get("error_description") or payments[0].get("error_reason") or "failed")
        _rpc("sd_order_fail", {"p_order_id": order_id, "p_payment_id": str(payments[0].get("id") or ""),
                               "p_reason": reason})
        return _public({**row, "status": "failed"}, {"reason": reason[:120]})

    if any(p.get("status") in ("created", "authorized", "pending") for p in payments):
        return _public({**row, "status": "pending"})       # an attempt is under way
    return _public(row)        # no attempt yet (or only failed ones on an open order): "created"


def verify_checkout(user_id: int, order_id: Any, payment_id: Any, signature: Any) -> Dict[str, Any]:
    """The browser's proof after Razorpay Checkout. The signature is necessary, not sufficient."""
    _require_enabled()
    if not rz.verify_signature(order_id if isinstance(order_id, str) else "",
                               payment_id if isinstance(payment_id, str) else "",
                               signature if isinstance(signature, str) else ""):
        raise PaymentRefused("bad_signature", "This payment could not be verified.", 400)
    return confirm(_owned(user_id, order_id))


def status(user_id: int, order_id: Any) -> Dict[str, Any]:
    _require_enabled()
    return confirm(_owned(user_id, order_id))


def handle_webhook(raw_body: bytes, signature: Any, event_id: Any) -> Dict[str, Any]:
    """A call from Razorpay. Raises PaymentRefused for a bad signature (HTTP 400)."""
    if not config.RAZORPAY_WEBHOOK_SECRET:
        raise PaymentRefused("webhook_off", "Webhook not configured.", 503)
    if not rz.verify_webhook_signature(raw_body, signature):
        raise PaymentRefused("bad_signature", "Invalid webhook signature.", 400)
    try:
        event = json.loads(bytes(raw_body).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise PaymentRefused("bad_body", "Malformed webhook body.", 400) from None

    name = event.get("event") if isinstance(event, dict) else None
    if name not in WEBHOOK_EVENTS:
        return {"received": True, "ignored": name}

    payload = event.get("payload") or {}
    payment = ((payload.get("payment") or {}).get("entity")) or {}
    order_id = payment.get("order_id") or ((payload.get("order") or {}).get("entity") or {}).get("id")
    qr = ((payload.get("qr_code") or {}).get("entity")) or {}
    if qr.get("id"):
        order_id = qr["id"]

    row = _row(order_id)
    if row is None:
        # An order this module did not create (for example a one-report pass): not ours.
        return {"received": True, "ignored": "unknown_order"}

    outcome = confirm(row)
    key = event_id if isinstance(event_id, str) and 0 < len(event_id) <= 100 else f"{name}:{order_id}:{payment.get('id')}"
    seen = _rpc("sd_webhook_seen", {"p_event_id": key, "p_event": name, "p_order_id": order_id})
    return {"received": True, "status": outcome.get("status"),
            "duplicate": (seen or {}).get("status") == "duplicate"}


def subscription_status(user_id: int) -> Dict[str, Any]:
    status_row = _rpc("sd_subscription_status", {"p_user_id": int(user_id)}) or {}
    return {"active": bool(status_row.get("active")), "plan_id": status_row.get("plan_id"),
            "ends_at": status_row.get("ends_at"), "subscriptions": int(status_row.get("subscriptions") or 0)}


def history(user_id: int) -> List[Dict[str, Any]]:
    rows = _rpc("sd_order_history", {"p_user_id": int(user_id), "p_limit": 50})
    out = []
    for r in rows if isinstance(rows, list) else []:
        out.append({"order_id": r.get("order_id"), "plan_id": r.get("plan_id"),
                    "amount_inr": round(int(r.get("amount_paise") or 0) / 100, 2), "status": r.get("status"),
                    "method": r.get("method"), "mode": r.get("mode"), "created_at": r.get("created_at"),
                    "starts_at": r.get("starts_at"), "ends_at": r.get("ends_at")})
    return out


def receipt(user_id: int, order_id: Any) -> Dict[str, Any]:
    """A payment receipt for one PAID order of this account, from the verified record only.
    It is a receipt, not a GST tax invoice (no GSTIN is configured)."""
    _require_enabled()
    row = _owned(user_id, order_id)
    if row.get("status") != "paid":
        raise PaymentRefused("not_paid", "A receipt is available once a payment is confirmed.", 404)
    plan = catalog.subscription_plan(str(row.get("plan_id") or ""))
    period = next((h for h in history(user_id) if h.get("order_id") == row.get("order_id")), {})
    return {"receipt_number": row.get("order_id"), "payment_id": row.get("payment_id"),
            "paid_at": row.get("updated_at") or row.get("created_at"), "plan_id": row.get("plan_id"),
            "plan_name": plan.name if plan else row.get("plan_id"),
            "amount_inr": round(int(row.get("amount_paise") or 0) / 100, 2), "currency": row.get("currency", "INR"),
            "method": row.get("method"), "mode": row.get("mode"),
            "starts_at": period.get("starts_at"), "ends_at": period.get("ends_at"),
            "seller": "Sanatan Drishti", "kind": "Payment receipt"}
