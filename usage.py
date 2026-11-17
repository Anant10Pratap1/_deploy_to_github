"""
Sanatan Drishti - the free report allowance (Stage 3, Loop 4).

The rules this module enforces, with the database doing the counting
(docs/supabase_stage3_usage.sql):

  * every verified account has SD_FREE_REPORTS (three) free readings
  * a visitor with no account has SD_GUEST_REPORTS (one) limited preview
  * a place in the allowance is taken BEFORE the report is written, in one
    database call under a lock, so parallel requests cannot take more places
    than exist
  * a report that is delivered keeps its place; a failure, a busy server or a
    chart without a written reading gives the place back
  * a retry of the same request (same Idempotency-Key) never takes a second place
  * nothing about the counter lives in the browser: clearing cookies, a new
    device, logging out and in again change nothing for an account

A guest is recognised by an HttpOnly cookie. Cookies can be cleared, so a
network (IP address) may also start only SD_GUEST_IP_DAILY guest reports a day.
That is a deliberate compromise, not a fingerprint: many real visitors share one
address (a college, a mobile carrier), so the network limit is more generous than
the per-guest one. Someone who clears cookies and changes network can get another
preview; the preview is three sections and costs three sections of model time.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import accounts
import config
import durable

logger = logging.getLogger("sanatan_drishti.usage")

GUEST_COOKIE = "sd_guest"
GUEST_TOKEN = re.compile(r"^sdg_[A-Za-z0-9_\-]{43}$")
IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class UsageExhausted(Exception):
    """No free place is left. `scope` is user | guest | guest_network."""

    def __init__(self, scope: str, used: int = 0, limit: int = 0):
        super().__init__(scope)
        self.scope, self.used, self.limit = scope, used, limit


class UsageDuplicate(Exception):
    """This retry key was already used. `state` is consumed (finished) or reserved (still running)."""

    def __init__(self, state: str, ref: str):
        super().__init__(state)
        self.state, self.ref = state, ref


class UsageUnavailable(Exception):
    """The store could not be reached. Nothing was reserved."""


@dataclass(frozen=True)
class Ticket:
    ref: str
    owner_kind: str
    owner_id: str
    used: int
    limit: int


def new_guest_token() -> str:
    return "sdg_" + secrets.token_urlsafe(32)


def guest_owner_id(token: str) -> str:
    key = (config.SESSION_SECRET or "").encode("utf-8")
    return hmac.new(key, f"guest|{token}".encode("utf-8"), hashlib.sha256).hexdigest()


def clean_idempotency_key(raw: Any) -> str:
    """The browser's retry key, or a fresh random one (no retry protection) if it is missing or odd."""
    if isinstance(raw, str) and IDEMPOTENCY_KEY.match(raw):
        return raw
    return "auto_" + secrets.token_urlsafe(18)


def clean_label(raw: Any) -> str:
    """The name typed on the form, shortened and stripped of control characters, for the history."""
    text = _CONTROL.sub(" ", raw if isinstance(raw, str) else "").strip()
    return text[:60]


def _reserve(owner_kind: str, owner_id: str, user_id: Optional[int], idem: str, limit: int,
             ip: str, plan: str, language: str, label: str) -> Ticket:

    if limit <= 0:
        raise UsageExhausted("guest" if owner_kind == "guest" else "user", 0, 0)

    ref = "rpt_" + secrets.token_urlsafe(18)

    try:
        reply = durable.rpc("sd_report_reserve", {
            "p_owner_kind": owner_kind, "p_owner_id": owner_id, "p_user_id": user_id,
            "p_idem": idem, "p_ref": ref, "p_limit": limit,
            "p_ip_hash": accounts.ip_hash(ip) if owner_kind == "guest" else None,
            "p_ip_limit": config.GUEST_IP_DAILY_LIMIT, "p_hold_seconds": config.USAGE_HOLD_SECONDS,
            "p_plan": plan, "p_language": (language or "")[:16], "p_label": clean_label(label),
        })
    except durable.DurableError as error:
        logger.error("a report place could not be reserved: %s", error)
        raise UsageUnavailable("store") from None

    status = reply.get("status") if isinstance(reply, dict) else None

    if status == "ok":
        return Ticket(reply["ref"], owner_kind, owner_id, int(reply.get("used", 0)), limit)
    if status == "exhausted":
        raise UsageExhausted("guest" if owner_kind == "guest" else "user",
                             int(reply.get("used", 0)), limit)
    if status == "ip_limited":
        raise UsageExhausted("guest_network", 0, config.GUEST_IP_DAILY_LIMIT)
    if status == "duplicate":
        raise UsageDuplicate(str(reply.get("state")), str(reply.get("ref")))

    logger.error("unexpected reply reserving a report place: %r", status)
    raise UsageUnavailable("reply")


def reserve_for_user(user_id: int, idem: str, ip: str = "", plan: str = "member",
                     language: str = "", label: str = "") -> Ticket:
    return _reserve("user", str(int(user_id)), int(user_id), idem, config.FREE_REPORTS_PER_USER,
                    ip, plan, language, label)


def reserve_for_guest(guest_token: str, idem: str, ip: str = "", plan: str = "guest_preview",
                      language: str = "", label: str = "") -> Ticket:
    return _reserve("guest", guest_owner_id(guest_token), None, idem, config.GUEST_REPORTS,
                    ip, plan, language, label)


def commit(ticket: Ticket, outcome: str, sections: int = 0, model: Optional[str] = None) -> None:
    """A usable report was delivered: the place is used. Raises UsageUnavailable if it could
    not be recorded (the caller logs it; the report was delivered and is not taken back)."""
    try:
        durable.rpc("sd_report_commit", {"p_ref": ticket.ref, "p_outcome": outcome,
                                         "p_sections": int(sections), "p_model": model})
    except durable.DurableError as error:
        logger.error("a delivered report could not be recorded as used: %s", error)
        raise UsageUnavailable("store") from None


def refund(ticket: Ticket, outcome: str) -> None:
    """Give the place back. Never raises: a place that cannot be given back right now stops
    counting by itself after SD_USAGE_HOLD_SECONDS."""
    try:
        durable.rpc("sd_report_refund", {"p_ref": ticket.ref, "p_outcome": outcome})
    except durable.DurableError as error:
        logger.error("a report place could not be given back (it expires on its own): %s", error)


def delivered(result: Dict[str, Any]) -> bool:
    """A complete, written reading (not a chart-only fallback, not a partial one)."""
    return bool(result.get("reading_complete", True)) and not result.get("reading_unavailable")


def run_guarded(ticket: Ticket, run) -> tuple:
    """
    Run the report for a place already taken. Returns (result, kept):

      * run() raises (model down, server busy, bad input...)   -> the place is given back, error re-raised
      * a complete reading was delivered                        -> the place is used for good (kept = True)
      * a chart without a reading, or a partial reading         -> the place is given back (kept = False)

    If a delivered report cannot be recorded as used (the store is down just then) it is
    tried once more; after that it is logged, the customer keeps the report, and the place
    stops counting by itself after SD_USAGE_HOLD_SECONDS, which errs on the customer's side.
    """

    try:
        result = run()
    except BaseException:
        refund(ticket, "failed")
        raise

    if delivered(result):
        for attempt in (1, 2):
            try:
                commit(ticket, "delivered", len(result.get("sections") or []), result.get("model"))
                break
            except UsageUnavailable:
                if attempt == 2:
                    logger.error("report %s was delivered but could not be recorded as used", ticket.ref)
        return result, True

    refund(ticket, "chart_only" if result.get("reading_unavailable") else "partial")
    return result, False


def access_summary(guest: bool, ticket: Ticket, kept: bool, all_sections, preview_sections,
                   preview: bool | None = None) -> Dict[str, Any]:
    """
    What the page needs to show the counter and which sections are locked.
    ticket.used already counts this report; when it was given back it does not count.

    `preview` says the reading shows only the free sections (true for a guest, and for a member
    on the free plan); it defaults to `guest` so the Loop 4 callers behave as before. A member's
    locked sections are unlocked by paying (`unlock_required`), a guest's by signing up.
    """

    used = ticket.used if kept else max(0, ticket.used - 1)
    preview = guest if preview is None else preview

    return {
        "kind": "guest" if guest else "member",
        "used": used,
        "limit": ticket.limit,
        "remaining": max(0, ticket.limit - used),
        "locked_sections": [n for n in all_sections if n not in preview_sections] if preview else [],
        "signup_required": guest,
        "unlock_required": bool(preview and not guest),
    }


def summary(user_id: int) -> Dict[str, int]:
    try:
        reply = durable.rpc("sd_usage_summary", {
            "p_owner_kind": "user", "p_owner_id": str(int(user_id)),
            "p_limit": config.FREE_REPORTS_PER_USER, "p_hold_seconds": config.USAGE_HOLD_SECONDS,
        })
    except durable.DurableError as error:
        logger.error("usage could not be read: %s", error)
        raise UsageUnavailable("store") from None

    if not isinstance(reply, dict):
        raise UsageUnavailable("reply")

    return {"used": int(reply.get("used", 0)), "limit": int(reply.get("limit", 0)),
            "remaining": int(reply.get("remaining", 0))}


def history(user_id: int, limit: int = 20) -> List[Dict[str, Any]]:
    try:
        reply = durable.rpc("sd_report_history", {"p_user_id": int(user_id), "p_limit": int(limit)})
    except durable.DurableError as error:
        logger.error("report history could not be read: %s", error)
        raise UsageUnavailable("store") from None

    return [row for row in reply if isinstance(row, dict)] if isinstance(reply, list) else []


def cleanup() -> None:
    try:
        durable.rpc("sd_usage_cleanup", {"p_hold_seconds": config.USAGE_HOLD_SECONDS})
    except durable.DurableError as error:
        logger.warning("usage housekeeping failed: %s", error)
