"""
Sanatan Drishti - pay first, then get the report. No database.

How it works
------------
1. The customer pays for ONE report on Razorpay. The price is set here on the
   server (config.REPORT_PRICE_INR); the browser cannot change it.
2. Razorpay sends the browser back with a signature. claim() checks the
   signature, then asks Razorpay itself whether that order is really paid, and
   only then signs a PASS: a small tamper-proof ticket that names the order
   and an expiry. The ticket is kept in the customer's browser.
3. A report request carries the pass. The server checks the signature and
   expiry (no lookup), then asks Razorpay whether the order was removed or
   already used. After a complete report is delivered it writes "used" onto
   the Razorpay order, so the same payment cannot buy a second report.

What is stored, and where
-------------------------
  * By us, on disk: nothing. No e-mail, no phone number, no payment record.
  * By us, in memory only (lost on restart): which orders were seen since the
    server started, for the admin's "active now" view.
  * By Razorpay: the payment, the customer's e-mail and phone (they collect
    these at checkout anyway) and three notes we put on the order:
        sd_product  "sanatan-report"   marks the order as ours
        sd_used     time a report was delivered
        sd_blocked  "removed <time>" (or "restored <time>") from the admin

The admin can see e-mail addresses only by asking Razorpay at that moment; the
addresses are held in memory for ten minutes and are never written or logged.

Honest limits (also in docs/PAY_FIRST.md)
-----------------------------------------
  * One server is assumed. Two servers could both deliver a report for the
    same order within the same few seconds.
  * If Razorpay cannot be reached, reports are refused (the "used" mark could
    not be checked) rather than given away.
  * If the "used" mark cannot be written after a report was delivered, this
    process still remembers it, but a restart in the next 24 h forgets it. It
    is logged as an ERROR and counted in /admin/health.
  * Razorpay's API is called as documented; it has not been run against a real
    Razorpay account from this build. Use test keys first.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import config
import payments
import razorpay_client as rz

logger = logging.getLogger("sanatan_drishti.passes")

PRODUCT = "sanatan-report"
NOTE_PRODUCT, NOTE_USED, NOTE_BLOCKED = "sd_product", "sd_used", "sd_blocked"
NOTE_USER = "sd_user"                 # the account that is paying (set when the order is made)

PASS_PREFIX = "sdp1"
MAX_PASS_LENGTH = 400
CLOCK_SKEW_SECONDS = 300

ORDER_CACHE_SECONDS = 20.0          # how long Razorpay's answer about an order is trusted
CONTACT_CACHE_SECONDS = 600.0       # e-mail lookups for the admin, memory only
REGISTRY_MAX = 500
CACHE_MAX = 500


class PassInvalid(Exception):
    """The pass or the payment proof is not acceptable. `public` is safe to show."""

    def __init__(self, public: str = "This access pass is not valid."):
        super().__init__(public)
        self.public = public


class PassRevoked(Exception):
    """The order was removed by the admin, or its report was already delivered."""

    def __init__(self, reason: str, public: str):
        super().__init__(reason)
        self.reason, self.public = reason, public


class PaymentPending(Exception):
    """Razorpay does not (yet) show the order as paid."""


class PaymentUnavailable(Exception):
    """Razorpay could not be asked, so nothing is granted."""


class PassBusy(Exception):
    """A report for this order is already being written."""


# ----------------------------------------------------------------------
# State kept in memory only
# ----------------------------------------------------------------------

_lock = threading.RLock()
_order_cache: Dict[str, tuple] = {}                 # order id -> (fetched at, order)
_contact_cache: Dict[str, tuple] = {}               # order id -> (fetched at, contact dict)
_registry: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_used_here: set = set()                             # delivered by this process
_blocked_here: set = set()                          # removed by the admin via this process
_unmarked: set = set()                              # delivered, but "used" could not be written
_in_flight: set = set()


def reset_memory() -> None:
    """For tests."""
    with _lock:
        _order_cache.clear(); _contact_cache.clear(); _registry.clear()
        _used_here.clear(); _blocked_here.clear(); _unmarked.clear(); _in_flight.clear()


def _now() -> float:
    return time.time()


def _iso(epoch: Optional[float]) -> Optional[str]:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat(timespec="seconds") if epoch else None


# ----------------------------------------------------------------------
# The pass: a signed ticket
# ----------------------------------------------------------------------

def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise ValueError("bad characters")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str) -> str:
    if not config.PASS_SECRET:
        raise PaymentUnavailable("passes are not configured")
    mac = hmac.new(config.PASS_SECRET.encode("utf-8"), f"{PASS_PREFIX}.{body}".encode("ascii"), hashlib.sha256)
    return _b64(mac.digest())


def _clean_user(value: Any) -> Optional[str]:
    text = str(value).strip() if value is not None else ""
    return text if text.isdigit() and len(text) <= 18 else None


def issue_pass(order_id: str, now: Optional[float] = None, user: Any = None) -> Dict[str, Any]:
    """A pass for one paid order. `user` is the account that paid; it is signed into the pass, so
    the pass works only for that account (deps.py checks it against the signed-in session)."""
    now = int(now if now is not None else _now())
    payload = {"o": order_id, "iat": now, "exp": now + config.PASS_VALID_HOURS * 3600}
    if _clean_user(user):
        payload["u"] = _clean_user(user)
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return {"pass": f"{PASS_PREFIX}.{body}.{_sign(body)}", "expires_at": _iso(payload["exp"]),
            "valid_hours": config.PASS_VALID_HOURS}


def read_pass(token: Any, now: Optional[float] = None) -> Dict[str, Any]:
    """The pass's claims, or PassInvalid. Checks the signature and expiry only."""

    now = now if now is not None else _now()

    if not config.PASS_SECRET:
        raise PassInvalid("Payments are not switched on for this site.")

    if not isinstance(token, str) or not token or len(token) > MAX_PASS_LENGTH:
        raise PassInvalid()

    parts = token.split(".")

    if len(parts) != 3 or parts[0] != PASS_PREFIX:
        raise PassInvalid()

    if not hmac.compare_digest(_sign(parts[1]), parts[2]):
        raise PassInvalid()

    try:
        claims = json.loads(_unb64(parts[1]).decode("utf-8"))
        order_id, issued, expires = claims["o"], int(claims["iat"]), int(claims["exp"])
    except (ValueError, KeyError, TypeError, binascii.Error, UnicodeDecodeError):
        raise PassInvalid() from None

    if not rz.valid_order_id(order_id) or expires - issued > 7 * 86400 or issued > now + CLOCK_SKEW_SECONDS:
        raise PassInvalid()

    if expires <= now:
        raise PassInvalid("This access pass has expired. Please buy a new report.")

    return {"order": order_id, "issued_at": issued, "expires_at": expires,
            "user": _clean_user(claims.get("u")) if isinstance(claims, dict) else None}


# ----------------------------------------------------------------------
# Asking Razorpay
# ----------------------------------------------------------------------

def _order(order_id: str, fresh: bool = False) -> Dict[str, Any]:
    now = time.monotonic()

    with _lock:
        hit = _order_cache.get(order_id)

    if hit and not fresh and now - hit[0] < ORDER_CACHE_SECONDS:
        return hit[1]

    try:
        order = rz.fetch_order(order_id)
    except rz.RazorpayError as error:
        logger.error("could not ask Razorpay about an order (%s)", error)
        raise PaymentUnavailable(str(error)) from error

    with _lock:
        if len(_order_cache) >= CACHE_MAX:
            _order_cache.clear()
        _order_cache[order_id] = (now, order)

    return order


def _forget(order_id: str) -> None:
    with _lock:
        _order_cache.pop(order_id, None)


def _notes(order: Dict[str, Any]) -> Dict[str, str]:
    notes = order.get("notes")
    return {str(k): str(v) for k, v in notes.items()} if isinstance(notes, dict) else {}


def _is_blocked(notes: Dict[str, str]) -> bool:
    """Removed = the note says "removed ...". Restoring writes "restored ..." rather than
    deleting the note, because Razorpay's docs do not say whether a PATCH of notes merges
    (a deleted key would then come back) or replaces."""
    return notes.get(NOTE_BLOCKED, "").startswith("removed")


def _is_paid(order: Dict[str, Any]) -> bool:
    amount = order.get("amount")
    return (order.get("status") == "paid" and isinstance(amount, int) and amount > 0
            and order.get("amount_paid") == amount and order.get("currency") == "INR")


def start_checkout(receipt: str, user_id: Any = None) -> Dict[str, Any]:
    """Create a Razorpay order for one report. The amount comes from config only.
    `user_id` is the signed-in account that is paying; it is written onto the order so the payment
    and the pass it earns belong to that account and no other."""

    if not config.payments_are_configured():
        raise PaymentUnavailable("payments are not configured")

    try:
        notes = {NOTE_PRODUCT: PRODUCT}
        if _clean_user(user_id):
            notes[NOTE_USER] = _clean_user(user_id)
        order = rz.create_order(config.REPORT_PRICE_INR * 100, receipt, notes)
    except rz.RazorpayError as error:
        logger.error("could not create a Razorpay order (%s)", error)
        raise PaymentUnavailable(str(error)) from error

    return {"order_id": order["id"], "amount": order.get("amount"), "currency": "INR"}


def claim(order_id: Any, payment_id: Any, signature: Any) -> Dict[str, Any]:
    """Turn a completed Razorpay checkout into a pass."""

    if not config.payments_are_configured():
        raise PassInvalid("Payments are not switched on for this site.")

    if not rz.verify_signature(order_id, payment_id, signature):
        raise PassInvalid("The payment could not be verified.")

    order = _order(order_id, fresh=True)
    notes = _notes(order)

    if notes.get(NOTE_PRODUCT) != PRODUCT:
        raise PassInvalid("The payment could not be verified.")      # an order that is not ours

    if _is_blocked(notes) or order_id in _blocked_here:
        raise PassRevoked("removed", "This order has been removed. Please contact support.")

    if not _is_paid(order):
        raise PaymentPending("payment not confirmed yet")

    owner = _clean_user(notes.get(NOTE_USER))
    token = issue_pass(order_id, user=owner)
    _note_seen(order_id, issued=True)

    # Keep a copy against the account (history, plan status). Idempotent, best-effort: see payments.py.
    if owner:
        payments.record(owner, order_id, str(payment_id), int(order.get("amount") or 0))

    return token


def claim_outcome(order_id: Any, payment_id: Any, signature: Any) -> Dict[str, Any]:
    """claim(), described as plain data instead of exceptions (for the web layer)."""

    try:
        return {"status": "ok", **claim(order_id, payment_id, signature)}
    except PassInvalid as error:
        return {"status": "invalid", "detail": error.public}
    except PassRevoked as error:
        return {"status": "removed", "detail": error.public}
    except PaymentPending:
        return {"status": "pending"}
    except PaymentUnavailable:
        return {"status": "unavailable"}


def return_fragment(outcome: Dict[str, Any], proof: Dict[str, str]) -> str:
    """The #fragment the customer's browser is sent back with. A fragment is never
    sent to any server and does not appear in logs. `proof` is only echoed back for
    a payment that is still settling, so the page can retry with it."""

    from urllib.parse import quote

    status = outcome.get("status")

    if status == "ok":
        return "pass=" + quote(outcome["pass"], safe="") + "&expires=" + quote(outcome["expires_at"], safe="")

    if status in ("pending", "unavailable"):
        joined = ".".join(proof.get(k, "") for k in
                          ("razorpay_order_id", "razorpay_payment_id", "razorpay_signature"))
        return "pending=" + quote(joined, safe="")

    return "payment=" + ("removed" if status == "removed" else "failed")


def check_entitlement(order_id: str, *, for_report: bool) -> None:
    """Raise unless this order may still be used. for_report=True also refuses an
    order whose report was already delivered (chat and the like need only 'not removed')."""

    if order_id in _blocked_here:
        raise PassRevoked("removed", "This pass has been removed. Please contact support.")

    order = _order(order_id)
    notes = _notes(order)

    if notes.get(NOTE_PRODUCT) != PRODUCT or _is_blocked(notes):
        raise PassRevoked("removed", "This pass has been removed. Please contact support.")

    if not _is_paid(order):
        raise PassRevoked("unpaid", "This order has not been paid.")

    if for_report and (notes.get(NOTE_USED) or order_id in _used_here):
        raise PassRevoked("used", "This payment has already been used for a report. "
                                  "Please buy another to get a new one.")

    _note_seen(order_id, used=False)


@contextmanager
def report_slot(order_id: str):
    """One report at a time per order, so two tabs cannot both spend one payment."""

    with _lock:
        if order_id in _in_flight:
            raise PassBusy()
        _in_flight.add(order_id)

    try:
        yield
    finally:
        with _lock:
            _in_flight.discard(order_id)


def consume(order_id: str) -> bool:
    """Record that a complete report was delivered. True if Razorpay now holds the mark."""

    with _lock:
        _used_here.add(order_id)

    _note_seen(order_id, used=True)
    payments.mark_used(order_id)

    try:
        order = _order(order_id, fresh=True)
        notes = _notes(order)
        notes[NOTE_USED] = _iso(_now()) or "1"
        rz.set_order_notes(order_id, notes)
        _forget(order_id)
        with _lock:
            _unmarked.discard(order_id)
        return True
    except (PaymentUnavailable, rz.RazorpayError) as error:
        with _lock:
            _unmarked.add(order_id)
        logger.error("report delivered but the 'used' mark could not be written to Razorpay "
                     "for order %s (%s); this server remembers it until a restart", order_id, error)
        return False


def health() -> Dict[str, Any]:
    with _lock:
        pending = len(_unmarked)
    return {"configured": config.payments_are_configured(), "mode": config.payment_mode(),
            "require_payment": config.REQUIRE_PAYMENT_FOR_REPORT, "used_marks_pending": pending}


# ----------------------------------------------------------------------
# Admin: who is here, who paid, remove someone
# ----------------------------------------------------------------------

def _note_seen(order_id: str, issued: bool = False, used: Optional[bool] = None) -> None:
    now = _now()
    with _lock:
        row = _registry.pop(order_id, None) or {"first_seen": now, "reports": 0}
        row["last_seen"] = now
        row["expires_at"] = now + config.PASS_VALID_HOURS * 3600
        if used:
            row["reports"] += 1
        _registry[order_id] = row
        while len(_registry) > REGISTRY_MAX:
            _registry.popitem(last=False)


def _mask_phone(value: Any) -> Optional[str]:
    digits = re.sub(r"\D", "", str(value or ""))
    return ("•••• " + digits[-4:]) if len(digits) >= 4 else None


def _contact(order_id: str) -> Dict[str, Any]:
    """E-mail / masked phone for one order, asked of Razorpay and held in memory briefly."""

    now = time.monotonic()

    with _lock:
        hit = _contact_cache.get(order_id)

    if hit and now - hit[0] < CONTACT_CACHE_SECONDS:
        return hit[1]

    try:
        items = rz.order_payments(order_id)
    except rz.RazorpayError:
        return {"email": None, "phone": None, "lookup": "Razorpay did not answer"}

    paid = [p for p in items if p.get("status") == "captured"] or items
    latest = max(paid, key=lambda p: p.get("created_at") or 0) if paid else {}
    info = {"email": latest.get("email") or None, "phone": _mask_phone(latest.get("contact")),
            "payment_id": latest.get("id"), "lookup": "ok"}

    with _lock:
        if len(_contact_cache) >= CACHE_MAX:
            _contact_cache.clear()
        _contact_cache[order_id] = (now, info)

    return info


def active_now(limit: int = 25) -> List[Dict[str, Any]]:
    """Orders whose pass was issued or used since this server started and has not expired."""

    now = _now()

    with _lock:
        rows = [(oid, dict(r)) for oid, r in reversed(_registry.items()) if r["expires_at"] > now]

    out = []

    for index, (order_id, row) in enumerate(rows):
        contact = _contact(order_id) if index < limit else {"email": None, "lookup": "not looked up"}
        out.append({
            "order_id": order_id, "email": contact.get("email"), "phone": contact.get("phone"),
            "first_seen": _iso(row["first_seen"]), "last_seen": _iso(row["last_seen"]),
            "reports": row["reports"], "removed": order_id in _blocked_here,
            "lookup": contact.get("lookup"),
        })

    return out


def recent_payments(limit: int = 50) -> List[Dict[str, Any]]:
    """The latest paid report orders, read from Razorpay (so they survive any restart)."""

    try:
        orders = {o.get("id"): o for o in rz.list_orders(100)}
        payments = rz.list_payments(max(1, min(int(limit), 100)))
    except rz.RazorpayError as error:
        raise PaymentUnavailable(str(error)) from error

    rows = []

    for payment in payments:
        order = orders.get(payment.get("order_id"))
        if not order or _notes(order).get(NOTE_PRODUCT) != PRODUCT:
            continue
        notes = _notes(order)
        order_id = order["id"]
        rows.append({
            "order_id": order_id, "payment_id": payment.get("id"),
            "email": payment.get("email") or None, "phone": _mask_phone(payment.get("contact")),
            "amount_inr": (payment.get("amount") or 0) / 100, "status": payment.get("status"),
            "paid_at": _iso(payment.get("created_at")),
            "report_delivered": bool(notes.get(NOTE_USED)) or order_id in _used_here,
            "removed": _is_blocked(notes) or order_id in _blocked_here,
        })

    return rows


def overview() -> Dict[str, Any]:
    now_rows = active_now()
    emails = {r["email"] for r in now_rows if r["email"]}
    result = {
        "storage": "No database. Payments live at Razorpay; this list of active passes is "
                   "server memory and resets on restart.",
        "active_passes": len(now_rows), "active_emails": len(emails), "active": now_rows,
        "recent_payments": [], "recent_error": None, **health(),
    }
    try:
        result["recent_payments"] = recent_payments()
    except PaymentUnavailable:
        result["recent_error"] = "Razorpay did not answer, so the payment list is missing."
    return result


def _set_block(order_id: str, blocked: bool) -> Dict[str, Any]:
    if not rz.valid_order_id(order_id):
        raise PassInvalid("That is not an order id.")

    try:
        order = rz.fetch_order(order_id)
        notes = _notes(order)

        if notes.get(NOTE_PRODUCT) != PRODUCT:
            raise PassInvalid("That order is not a Sanatan Drishti report order.")

        stamp = _iso(_now()) or ""
        notes[NOTE_BLOCKED] = ("removed " if blocked else "restored ") + stamp

        rz.set_order_notes(order_id, notes)
    except rz.RazorpayError as error:
        raise PaymentUnavailable(str(error)) from error

    with _lock:
        (_blocked_here.add if blocked else _blocked_here.discard)(order_id)
    _forget(order_id)
    logger.warning("admin %s order %s", "removed" if blocked else "restored", order_id)
    return {"order_id": order_id, "removed": blocked}


def block(order_id: str) -> Dict[str, Any]:
    return _set_block(order_id, True)


def unblock(order_id: str) -> Dict[str, Any]:
    return _set_block(order_id, False)
