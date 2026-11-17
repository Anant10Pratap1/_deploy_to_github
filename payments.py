"""
Sanatan Drishti - each account's payments and plan status (Stage 3, Loop 6).

Razorpay remains the source of truth for whether an order is paid and whether its report was used
(see passes.py). This module keeps a copy against the ACCOUNT that paid, in the database
(docs/supabase_stage3_payments.sql), so the account can show its history and plan status, and so a
payment belongs to exactly one account.

Recording is best-effort by design: the money has already been taken, so a database that cannot be
reached at that moment must never stop the customer receiving what they paid for. A failure is logged
as an ERROR (with the order id, never an e-mail address) and the pass still works. Reading the history
fails soft too: the account page then says it cannot show it right now.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import config
import durable

logger = logging.getLogger("sanatan_drishti.payments")


class PaymentsUnavailable(Exception):
    """The store could not be reached."""


def enabled() -> bool:
    return config.accounts_are_configured()


def record(user_id: Any, order_id: str, payment_id: Optional[str], amount_paise: int) -> str:
    """
    Store a confirmed payment against its account. Returns recorded | exists | owner_mismatch |
    skipped | failed. Never raises: see the module note.
    """

    if not enabled() or user_id in (None, ""):
        return "skipped"

    try:
        result = durable.rpc("sd_payment_record", {
            "p_user_id": int(user_id), "p_order_id": order_id, "p_payment_id": payment_id,
            "p_amount_paise": int(amount_paise), "p_mode": config.payment_mode(),
            "p_valid_seconds": int(config.PASS_VALID_HOURS) * 3600,
        })
    except (durable.DurableError, ValueError, TypeError) as error:
        logger.error("a payment could not be recorded against its account (order %s): %s", order_id, error)
        return "failed"

    status = (result or {}).get("status") if isinstance(result, dict) else None

    if status == "owner_mismatch":
        logger.error("order %s is already recorded for a different account", order_id)

    return status if status in ("recorded", "exists", "owner_mismatch") else "failed"


def mark_used(order_id: str) -> bool:
    """The paid report of this order was delivered. Best-effort."""

    if not enabled():
        return False

    try:
        durable.rpc("sd_payment_mark_used", {"p_order_id": order_id})
        return True
    except durable.DurableError as error:
        logger.error("a delivered paid report could not be marked used in the database (order %s): %s",
                     order_id, error)
        return False


def history(user_id: Any, limit: int = 20) -> List[Dict[str, Any]]:
    try:
        rows = durable.rpc("sd_payment_history", {"p_user_id": int(user_id), "p_limit": int(limit)})
    except (durable.DurableError, ValueError, TypeError) as error:
        raise PaymentsUnavailable(str(error)) from None

    return rows if isinstance(rows, list) else []


def status(user_id: Any) -> Dict[str, Any]:
    try:
        data = durable.rpc("sd_payment_status", {"p_user_id": int(user_id)})
    except (durable.DurableError, ValueError, TypeError) as error:
        raise PaymentsUnavailable(str(error)) from None

    data = data if isinstance(data, dict) else {}

    return {
        "premium_active": bool(data.get("premium_active")),
        "premium_until": data.get("premium_until"),
        "paid_reports_available": int(data.get("paid_reports_available") or 0),
        "payments": int(data.get("payments") or 0),
        "total_inr": round(int(data.get("total_paise") or 0) / 100, 2),
    }
