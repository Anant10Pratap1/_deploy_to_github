"""
Sanatan Drishti - the ONE permission service (pre-Stage-5, Module 8).

Every report endpoint asks this module, and only this module, whether an account may
generate a report, and spends allowance only through it. It reads three things, all
from the database (never from the browser):

    the account          verified e-mail? (accounts.account_info)
    the subscription     an active paid plan? (sd_subscription_status)
    the usage counters   free reports (5 per account), Kundli and matchmaking for life (sd_feature_counts)

and evaluates the catalog (catalog.REPORTS) against them in a loop.

Spending allowance follows Module 15's success condition. run() takes a place BEFORE the
work starts (so parallel requests cannot overspend), runs the producer, validates what it
produced, and only then commits the place. Any failure - an exception, an empty or
malformed result, a reading the model could not finish - gives the place back. The same
idempotency key never takes a second place.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

import accounts
import catalog
import config
import durable

logger = logging.getLogger("sanatan_drishti.entitlements")

# The free daily allowance resets at midnight India time, the customers' day.
DAY_ZONE = ZoneInfo("Asia/Kolkata")
HOLD_SECONDS = 600


class AccessDenied(Exception):
    """`reason` is one of login_required | email_unverified | premium_required | limit_reached |
    unknown_report. `public` is the sentence the website shows."""

    def __init__(self, reason: str, public: str, decision: Optional[Dict[str, Any]] = None):
        super().__init__(public)
        self.reason, self.public, self.decision = reason, public, decision or {}


class StoreUnavailable(Exception):
    """The database could not be reached; nothing was spent."""


class GenerationFailed(Exception):
    """The producer finished but its result did not pass validation; nothing was spent."""

    def __init__(self, public: str, problems: List[str]):
        super().__init__(public)
        self.public, self.problems = public, problems


@dataclass
class State:
    user_id: int
    email: Optional[str]
    verified: bool
    premium: bool
    plan_id: Optional[str]
    premium_until: Optional[str]
    counts: Dict[str, int]
    day: str



def _words(n: int) -> str:
    """5 -> "five" (customer-facing counts up to twelve read as words)."""
    names = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]
    return names[n] if 0 <= n < len(names) else str(n)

def today(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(DAY_ZONE).strftime("%Y-%m-%d")


def load_state(user: Dict[str, Any], now: Optional[datetime] = None) -> State:
    """Everything a decision needs, read from the database. Raises StoreUnavailable."""

    user_id = int(user["user_id"])
    day = today(now)

    info = accounts.account_info(user_id)
    if info is None:
        raise StoreUnavailable("account")

    try:
        subscription = durable.rpc("sd_subscription_status", {"p_user_id": user_id}) or {}
        counts = durable.rpc("sd_feature_counts", {"p_user_id": user_id, "p_day": day,
                                                   "p_hold_seconds": HOLD_SECONDS}) or {}
    except durable.DurableError as error:
        logger.error("entitlements could not be read: %s", error)
        raise StoreUnavailable("store") from None

    verified = bool(info.get("email_verified")) or not config.email_verification_required()

    return State(
        user_id=user_id, email=user.get("email"), verified=verified,
        premium=bool(subscription.get("active")), plan_id=subscription.get("plan_id"),
        premium_until=subscription.get("ends_at"),
        counts={k: int(v) for k, v in counts.items() if isinstance(v, (int, float))},
        day=day,
    )


def decide(report: catalog.Report, state: State) -> Dict[str, Any]:
    """
    Module 16's get_report_access, for one catalog entry and one account:
      {"allowed", "blur", "reason", "counter", "used", "limit", "remaining", "visible_limit"}
    `blur` means: show the card locked. A preview is always allowed (it is the server that
    trims it), and is blurred beyond `visible_limit` for a free account.
    """

    out: Dict[str, Any] = {"id": report.id, "allowed": False, "blur": True, "reason": None,
                           "counter": report.counter, "used": None, "limit": None, "remaining": None,
                           "visible_limit": None}

    if not state.verified:
        out["reason"] = "email_unverified"
        return out

    if state.premium:
        used = state.counts.get("premium", 0) + state.counts.get("free_report", 0)
        out.update(allowed=True, blur=False, used=used, limit=catalog.PREMIUM_DAILY_CAP,
                   remaining=max(0, catalog.PREMIUM_DAILY_CAP - used))
        if used >= catalog.PREMIUM_DAILY_CAP and report.access != "preview":
            out.update(allowed=False, reason="limit_reached")
        return out

    if report.access == "premium":
        out["reason"] = "premium_required"
        return out

    if report.access == "preview":
        out.update(allowed=True, blur=True, visible_limit=report.visible_limit)
        return out

    used = state.counts.get(report.counter or "", 0)
    limit = report.allowance or 0
    out.update(used=used, limit=limit, remaining=max(0, limit - used))
    if used >= limit:
        out["reason"] = "limit_reached"
        return out

    out.update(allowed=True, blur=False)
    return out


def evaluate_all(state: State) -> List[Dict[str, Any]]:
    """The catalog, entry by entry, for this account (the website renders this list)."""
    rows = []
    for report in catalog.REPORTS:
        row = report.as_dict()
        row["access_now"] = decide(report, state)
        rows.append(row)
    return rows


def summary(state: State) -> Dict[str, Any]:
    """The dashboard's counters, from the database values."""
    return {
        "premium": state.premium, "plan_id": state.plan_id, "premium_until": state.premium_until,
        "verified": state.verified, "day": state.day,
        "free_reports": {"used": state.counts.get("free_report", 0), "limit": catalog.FREE_REPORT_ALLOWANCE,
                         "remaining": max(0, catalog.FREE_REPORT_ALLOWANCE - state.counts.get("free_report", 0)),
                         "period": "account" if catalog.FREE_REPORT_PERIOD == "life" else "day"},
        "kundli": {"used": state.counts.get("kundli", 0), "limit": catalog.FREE_KUNDLI_LIMIT,
                   "remaining": max(0, catalog.FREE_KUNDLI_LIMIT - state.counts.get("kundli", 0)),
                   "period": "account"},
        "matchmaking": {"used": state.counts.get("matchmaking", 0), "limit": catalog.FREE_MATCHMAKING_LIMIT,
                        "remaining": max(0, catalog.FREE_MATCHMAKING_LIMIT - state.counts.get("matchmaking", 0)),
                        "period": "account"},
        "free_report_ids": [r.id for r in catalog.REPORTS if r.access == "free"],
        "ai_chat": _ai_allowance(state),
    }


def _ai_allowance(state: State) -> Dict[str, Any]:
    import astrologer                    # imported here: astrologer builds on this module
    return astrologer.allowance(state)


_MESSAGES = {
    "email_unverified": "Please confirm your e-mail address first - enter the code we sent you.",
    "premium_required": "This report is part of Premium. Upgrade to unlock your complete analysis.",
    "unknown_report": "That report does not exist.",
}


def _limit_message(report: catalog.Report) -> str:
    if report.counter == "kundli":
        return "Your free Kundli generation limit is over. Upgrade your plan to continue."
    if report.counter == "matchmaking":
        return "Your free matchmaking limit is over. Upgrade your plan to continue."
    if report.counter == "free_report":
        if catalog.FREE_REPORT_PERIOD == "life":
            return (f"You have exhausted your {_words(catalog.FREE_REPORT_ALLOWANCE)} free report trials. "
                    "Upgrade your plan to continue generating reports.")
        return ("You have used today's free reports. They renew tomorrow, or upgrade to Premium "
                "for unlimited reports.")
    return "You have reached today's limit. Please try again tomorrow."


def require(report_id: str, state: State) -> Dict[str, Any]:
    """The decision for a generation, or AccessDenied."""
    report = catalog.get(report_id)
    if report is None:
        raise AccessDenied("unknown_report", _MESSAGES["unknown_report"])
    decision = decide(report, state)
    if decision["allowed"]:
        return decision
    reason = decision["reason"] or "premium_required"
    public = _limit_message(report) if reason == "limit_reached" else _MESSAGES.get(reason, _MESSAGES["premium_required"])
    raise AccessDenied(reason, public, decision)


# ----------------------------------------------------------------------
# Spending allowance
# ----------------------------------------------------------------------

def _counter_for(report: catalog.Report, state: State):
    """(counter, period, limit) a generation of this report spends for this account."""
    if state.premium:
        return "premium", state.day, catalog.PREMIUM_DAILY_CAP
    if report.access == "preview":
        return "preview", state.day, -1                 # recorded, not limited
    period = "life" if report.period == "life" else state.day
    return report.counter or "free_report", period, int(report.allowance or 0)


def run(report_id: str, state: State, idem: str, label: str, inputs: Dict[str, Any],
        producer: Callable[[Dict[str, Any]], Dict[str, Any]],
        validator: Callable[[Dict[str, Any]], List[str]]) -> Dict[str, Any]:
    """
    Generate a report for an account under the rules above. Returns
    {"ref", "result", "decision", "spent"}. Raises AccessDenied, StoreUnavailable,
    GenerationFailed, or whatever the producer raised (the place is given back first).
    """

    report = catalog.get(report_id)
    decision = require(report_id, state)
    counter, period, limit = _counter_for(report, state)
    ref = "rep_" + secrets.token_urlsafe(18)

    try:
        reply = durable.rpc("sd_feature_reserve", {
            "p_user_id": state.user_id, "p_counter": counter, "p_period": period,
            "p_report_type": report.id, "p_limit": limit, "p_idem": idem, "p_ref": ref,
            "p_hold_seconds": HOLD_SECONDS, "p_label": (label or "")[:80], "p_input": inputs,
        })
    except durable.DurableError as error:
        logger.error("a %s place could not be reserved: %s", counter, error)
        raise StoreUnavailable("store") from None

    status = reply.get("status") if isinstance(reply, dict) else None
    if status == "exhausted":
        raise AccessDenied("limit_reached", _limit_message(report), decision)
    if status == "duplicate":
        raise AccessDenied("duplicate", "This request is already being processed or was completed.",
                           {"ref": reply.get("ref"), "state": reply.get("state")})
    if status != "ok":
        raise StoreUnavailable("reply")

    try:
        result = producer(inputs)
    except BaseException:
        _refund(ref)
        raise

    problems = validator(result) if result is not None else ["empty"]
    if problems:
        _refund(ref)
        logger.warning("%s for user %s failed validation: %s", report.id, state.user_id, ",".join(problems))
        raise GenerationFailed("The report could not be completed this time, so nothing was used from "
                               "your allowance. Please try again in a minute.", problems)

    # The model's token counts go to the admin's cost view only, not to the customer's copy.
    usage = result.pop("usage", None) if isinstance(result, dict) else None
    summary_row = {"title": result.get("title"), "report": report.id}
    if result.get("model"):
        summary_row["model"] = str(result.get("model"))[:80]
    if isinstance(usage, dict):
        for key in ("input_tokens", "output_tokens"):
            value = usage.get(key)
            if isinstance(value, int) and value >= 0:
                summary_row[key] = value
    spent = True
    for attempt in (1, 2):
        try:
            durable.rpc("sd_feature_commit", {"p_ref": ref, "p_summary": summary_row, "p_result": result})
            break
        except durable.DurableError as error:
            if attempt == 2:
                # Delivered but not recorded: the place stops counting after HOLD_SECONDS,
                # which errs on the customer's side.
                logger.error("report %s delivered but not recorded as used: %s", ref, error)
                spent = False

    return {"ref": ref, "result": result, "decision": decision, "spent": spent}


def _refund(ref: str) -> None:
    try:
        durable.rpc("sd_feature_refund", {"p_ref": ref})
    except durable.DurableError as error:
        logger.error("a place could not be given back (it expires on its own): %s", error)


def stored_report(state: State, ref: str) -> Optional[Dict[str, Any]]:
    """A report this account generated earlier (ownership is part of the lookup)."""
    if not isinstance(ref, str) or not ref.startswith("rep_") or len(ref) > 64:
        return None
    try:
        row = durable.rpc("sd_feature_get", {"p_user_id": state.user_id, "p_ref": ref})
    except durable.DurableError as error:
        logger.error("a stored report could not be read: %s", error)
        raise StoreUnavailable("store") from None
    return row if isinstance(row, dict) else None


def history(state: State, limit: int = 50) -> List[Dict[str, Any]]:
    try:
        rows = durable.rpc("sd_feature_history", {"p_user_id": state.user_id, "p_limit": int(limit)})
    except durable.DurableError as error:
        logger.error("report history could not be read: %s", error)
        raise StoreUnavailable("store") from None
    # AI Astrologer answers share the ledger (their own counters) but are not reports.
    return ([r for r in rows if isinstance(r, dict) and r.get("report_type") != "ai_astrologer"]
            if isinstance(rows, list) else [])
