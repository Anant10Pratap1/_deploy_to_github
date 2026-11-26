"""
Sanatan Drishti - durable storage for customer leads and business API keys (optional).

Why this exists. The application keeps its data in a SQLite file. On a free
Render instance that file lives on storage which is empty again after every
restart or deploy, so a customer's meeting booking could be gone before the
founder opened the admin panel. (Found in the Stage 2 follow-up: every page
visit in 30 days of logs was served by a different instance.)

What it does. Bookings, enquiries and feedback are written to, and read from, a
free Supabase project over plain HTTPS (PostgREST), when SUPABASE_URL and
SUPABASE_SERVICE_KEY are set. So are the business API keys (only their hashes)
and the calls made with them, which is what a monthly limit counts. Anonymous
visitors' usage, admin settings and saved model-provider keys stay in SQLite.

Design rules:

  * Opt-in. Not configured = every function here reports "not configured" and
    store.py behaves exactly as before.
  * Never take the site down. Every failure raises DurableError; store.py
    catches it, logs it loudly, and falls back to the local database, so a
    customer is never shown an error because the external store is unreachable.
  * The key is read in config.py only, is sent only in request headers, and is
    never logged, returned by an endpoint or placed in an exception message.
  * Standard library only (urllib), so it adds no dependency.
  * Table names are fixed (an allow-list), values travel as JSON, filters are
    built only from integers: nothing a visitor types reaches a URL.

The tables are created once with docs/supabase_setup.sql.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

import config

logger = logging.getLogger("sanatan_drishti.durable")

TIMEOUT_SECONDS = 8.0           # a paused free project can take a few seconds to answer
KEEPALIVE_EVERY_SECONDS = 6 * 3600

PREFIX = "sd_"

# Local table -> the columns that exist in the remote one (id is assigned there).
COLUMNS: Dict[str, List[str]] = {
    "meeting_bookings": [
        "name", "company", "email", "phone", "website", "business_type",
        "requirement", "preferred_datetime", "message", "status", "created_at",
    ],
    "enquiries": [
        "name", "email", "company", "request_type", "message", "status", "created_at",
    ],
    "feedback": [
        "name", "email", "phone", "company", "feedback", "rating", "created_at",
    ],
    # Business API keys: only the SHA-256 hash of a key is ever stored, never the key.
    "api_keys": [
        "key_hash", "prefix", "label", "plan", "monthly_limit", "active",
        "created_at", "last_used_at",
    ],
    # Metered calls made with a business key (anonymous visitors' usage stays local).
    "usage": [
        "key_id", "identity", "endpoint", "plan", "ok", "error", "created_at",
        "model", "input_tokens", "output_tokens",
    ],
}


class DurableError(Exception):
    """The external store could not do what was asked. Never contains the key."""


def configured() -> bool:
    return config.durable_is_configured()


# ----------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------

def _headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    key = config.DURABLE_KEY or ""
    headers = {
        "apikey": key,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "sanatan-drishti/durable",
    }
    # A legacy service_role key is a JWT and is also sent as a bearer token; the
    # newer "secret" keys are not JWTs and go in the apikey header alone.
    if key.startswith("eyJ"):
        headers["Authorization"] = "Bearer " + key
    if extra:
        headers.update(extra)
    return headers


def key_kind(key: Optional[str] = None) -> str:
    """
    What kind of Supabase key is configured: "secret", "service_role",
    "publishable", "anon" or "unknown". Looks only at the key's public prefix
    (or a JWT's unsigned role claim); never returns any part of the key.
    """
    key = config.DURABLE_KEY if key is None else key
    key = key or ""
    if key.startswith("sb_secret_"):
        return "secret"
    if key.startswith("sb_publishable_"):
        return "publishable"
    if key.startswith("eyJ") and key.count(".") == 2:
        try:
            part = key.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
            role = str(claims.get("role") or "")
        except Exception:
            role = ""
        if role in ("service_role", "anon"):
            return role
    return "unknown"


def key_shape_problem(key: Optional[str] = None) -> str:
    """
    Why the configured key cannot even be sent, or "" if it can. A key copied
    from a masked dashboard field carries the bullet characters (••••), and a
    paste can carry a line break; either makes every request fail before it
    leaves the server (urllib raises ValueError). Never returns any of the key.
    """
    key = config.DURABLE_KEY if key is None else key
    key = key or ""
    if not key:
        return ""
    if any(ch in key for ch in "•●*"):
        return ("SUPABASE_SERVICE_KEY contains masking dots: the hidden placeholder was"
                " copied instead of the key; reveal the key and use its copy button")
    if not key.isascii():
        return "SUPABASE_SERVICE_KEY contains non-ASCII characters; paste the key again"
    if any(ch.isspace() for ch in key):
        return "SUPABASE_SERVICE_KEY contains a space or line break; paste the key again"
    return ""


def _unreachable(prefix: str, error: BaseException) -> "DurableError":
    shape = key_shape_problem() if isinstance(error, ValueError) else ""
    return DurableError(f"{prefix} unreachable: {type(error).__name__}" + (f" ({shape})" if shape else ""))


def _key_hint(code: int) -> str:
    """A pointer to the usual cause of a 401/403, without any of the key."""
    if code not in (401, 403):
        return ""
    shape = key_shape_problem()
    if shape:
        return f" ({shape})"
    kind = key_kind()
    if kind in ("publishable", "anon"):
        return (f" (SUPABASE_SERVICE_KEY is the {kind} key; the server needs the"
                " secret / service_role key)")
    return ""


def _call(method: str, table: str, query: str = "", body: Any = None, prefer: str = "") -> Any:
    """One request. Returns the decoded JSON, or None for an empty body."""
    return _request(method, table, query, body, prefer)[0]


def _request(method: str, table: str, query: str = "", body: Any = None, prefer: str = ""):
    """One request. Returns (decoded JSON or None, response headers)."""

    if table not in COLUMNS:
        raise DurableError("unknown table")

    if not configured():
        raise DurableError("durable store is not configured")

    url = f"{config.DURABLE_URL}/rest/v1/{PREFIX}{table}" + (f"?{query}" if query else "")

    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        url, data=data, method=method,
        headers=_headers({"Prefer": prefer} if prefer else None),
    )

    last: Optional[BaseException] = None

    for attempt in range(2):                   # one retry, for a project that is just waking up
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                raw = response.read()
                return (json.loads(raw.decode("utf-8")) if raw else None), response.headers

        except urllib.error.HTTPError as error:
            # 4xx means our request is wrong or the key is refused: retrying will not help.
            code = error.code
            error.close()
            if code < 500:
                raise DurableError(f"{method} {PREFIX}{table} refused: HTTP {code}{_key_hint(code)}") from None
            last = DurableError(f"{method} {PREFIX}{table} failed: HTTP {code}")

        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            last = _unreachable(f"{method} {PREFIX}{table}", error)
            if key_shape_problem():
                break                              # a malformed key will not get better on retry

        if attempt == 0:
            time.sleep(0.5)

    raise last or DurableError("request failed")


# ----------------------------------------------------------------------
# Operations
# ----------------------------------------------------------------------

# Columns added by docs/supabase_stage4_access.sql that are READ (never written by insert(),
# so a project that has not run that file yet keeps working).
READ_ONLY_COLUMNS: Dict[str, List[str]] = {
    "api_keys": ["client_id", "rate_per_minute"],
    "enquiries": ["lead_status", "client_id"],
    "meeting_bookings": ["lead_status", "client_id"],
}


def _clean_row(table: str, row: Dict[str, Any]) -> Dict[str, Any]:
    """Only the known columns, plus the id."""
    out = {"id": row.get("id")}
    for column in COLUMNS[table]:
        out[column] = row.get(column)
    for column in READ_ONLY_COLUMNS.get(table, []):
        if column in row:
            out[column] = row.get(column)
    return out


def insert(table: str, record: Dict[str, Any]) -> Dict[str, Any]:
    """Store one row; returns it with the id the store assigned."""

    body = {column: record.get(column) for column in COLUMNS[table]}
    reply = _call("POST", table, body=body, prefer="return=representation")

    if not isinstance(reply, list) or not reply or not isinstance(reply[0], dict) or reply[0].get("id") is None:
        raise DurableError(f"POST {PREFIX}{table}: no row came back")

    return _clean_row(table, reply[0])


def select(table: str, limit: int = 100) -> List[Dict[str, Any]]:
    """Newest first."""

    limit = max(1, min(int(limit), 1000))
    reply = _call("GET", table, query=f"select=*&order=created_at.desc,id.desc&limit={limit}")

    if not isinstance(reply, list):
        raise DurableError(f"GET {PREFIX}{table}: unexpected reply")

    return [_clean_row(table, row) for row in reply if isinstance(row, dict)]


def get(table: str, row_id: int) -> Optional[Dict[str, Any]]:
    reply = _call("GET", table, query=f"select=*&id=eq.{int(row_id)}&limit=1")

    if not isinstance(reply, list):
        raise DurableError(f"GET {PREFIX}{table}: unexpected reply")

    return _clean_row(table, reply[0]) if reply and isinstance(reply[0], dict) else None


def set_status(table: str, row_id: int, status: str) -> bool:
    """True if a row with that id existed and was updated."""

    if "status" not in COLUMNS[table]:
        raise DurableError("this table has no status")

    reply = _call(
        "PATCH", table, query=f"id=eq.{int(row_id)}",
        body={"status": status}, prefer="return=representation",
    )

    return bool(isinstance(reply, list) and reply)


_OPERATORS = {"eq", "neq", "gt", "gte", "lt", "lte"}


def _filter_query(table: str, filters) -> List[tuple]:
    """[(column, operator, value), ...] -> PostgREST query pairs. Columns and
    operators come from fixed lists; the value is URL-encoded by the caller."""

    pairs: List[tuple] = []

    for column, operator, value in filters:
        if column != "id" and column not in COLUMNS[table]:
            raise DurableError("unknown column")
        if operator not in _OPERATORS:
            raise DurableError("unknown operator")
        pairs.append((column, f"{operator}.{value}"))

    return pairs


def find(table: str, filters, limit: int = 100, newest_first: bool = True) -> List[Dict[str, Any]]:
    """Rows matching every filter. Never includes columns outside COLUMNS."""

    limit = max(1, min(int(limit), 1000))
    pairs = [("select", "*"), ("order", "id.desc" if newest_first else "id.asc"), ("limit", str(limit))]
    pairs += _filter_query(table, filters)

    reply = _call("GET", table, query=urllib.parse.urlencode(pairs))

    if not isinstance(reply, list):
        raise DurableError(f"GET {PREFIX}{table}: unexpected reply")

    return [_clean_row(table, row) for row in reply if isinstance(row, dict)]


def count(table: str, filters) -> int:
    """How many rows match, counted by the database (not by downloading them)."""

    pairs = [("select", "id"), ("limit", "1")] + _filter_query(table, filters)
    _, headers = _request("GET", table, query=urllib.parse.urlencode(pairs), prefer="count=exact")

    total = (headers.get("Content-Range") or "").rpartition("/")[2]

    if not total.isdigit():
        raise DurableError(f"GET {PREFIX}{table}: no row count came back")

    return int(total)


def update_where(table: str, filters, fields: Dict[str, Any]) -> int:
    """Set `fields` on every row matching the filters; returns how many changed.
    Refuses an update with no filter."""

    if not filters:
        raise DurableError("refusing an update without a filter")

    body = {column: value for column, value in fields.items() if column in COLUMNS[table]}

    if not body:
        raise DurableError("nothing to update")

    reply = _call(
        "PATCH", table, query=urllib.parse.urlencode(_filter_query(table, filters)),
        body=body, prefer="return=representation",
    )

    return len(reply) if isinstance(reply, list) else 0


# ----------------------------------------------------------------------
# Database functions (accounts, sign-in codes, sessions)
# ----------------------------------------------------------------------

# Only these functions can be called, by name, from this module. They are
# defined in docs/supabase_stage3.sql and run as single atomic transactions.
RPC_FUNCTIONS = frozenset({
    "sd_otp_issue", "sd_otp_void", "sd_otp_verify", "sd_session_get",
    "sd_session_revoke", "sd_session_revoke_user", "sd_auth_cleanup",
    "sd_report_reserve", "sd_report_commit", "sd_report_refund",
    "sd_usage_summary", "sd_report_history", "sd_usage_cleanup",
    "sd_payment_record", "sd_payment_mark_used", "sd_payment_history", "sd_payment_status",
    # pre-Stage-5 (docs/supabase_stage4_access.sql)
    "sd_account_info",
    "sd_admin_orders",
    "sd_admin_overview",
    # Stage 6: admin settings and integrations (docs/supabase_stage6_settings.sql)
    "sd_setting_put",
    "sd_setting_delete",
    "sd_settings_all",
    # Stage 5 admin (docs/supabase_stage5_admin.sql)
    "sd_admin_users",
    "sd_admin_user_set_status",
    "sd_admin_business",
    "sd_admin_failures",
    "sd_b2b_billing_add",
    "sd_b2b_client_get",
    "sd_b2b_client_save",
    "sd_b2b_clients_list",
    "sd_b2b_key_link",
    "sd_crm_add_note",
    "sd_crm_convert",
    "sd_crm_leads",
    "sd_crm_note_done",
    "sd_crm_notes_for",
    "sd_crm_set_status",
    "sd_email_mark_verified",
    "sd_feature_cleanup",
    "sd_feature_commit",
    "sd_feature_counts",
    "sd_feature_get",
    "sd_feature_history",
    "sd_feature_refund",
    "sd_feature_reserve",
    "sd_order_create",
    "sd_order_fail",
    "sd_order_get",
    "sd_order_history",
    "sd_password_begin",
    "sd_password_finish",
    "sd_password_set",
    "sd_password_signup",
    "sd_profile_set",
    "sd_subscription_activate",
    "sd_subscription_status",
    "sd_webhook_seen",
})


def rpc(function: str, arguments: Dict[str, Any]) -> Any:
    """
    Call one database function and return its decoded JSON result.

    Never retried: repeating "issue a code" or "check a code" after a timeout
    could spend an attempt twice or hide a code that was in fact issued. A
    failure raises DurableError, which callers turn into a clear "try again".
    """

    if function not in RPC_FUNCTIONS:
        raise DurableError("unknown function")

    if not configured():
        raise DurableError("durable store is not configured")

    request = urllib.request.Request(
        f"{config.DURABLE_URL}/rest/v1/rpc/{function}",
        data=json.dumps(arguments).encode("utf-8"), method="POST", headers=_headers(),
    )

    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read()
            return json.loads(raw.decode("utf-8")) if raw else None

    except urllib.error.HTTPError as error:
        code = error.code
        error.close()
        raise DurableError(f"{function} failed: HTTP {code}{_key_hint(code)}") from None

    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        raise _unreachable(function, error) from None


def feedback_average() -> Optional[float]:
    """Average rating over the stored feedback, or None if there is none."""

    reply = _call("GET", "feedback", query="select=rating&limit=10000")

    if not isinstance(reply, list):
        raise DurableError("GET feedback: unexpected reply")

    ratings = [r["rating"] for r in reply if isinstance(r, dict) and isinstance(r.get("rating"), (int, float))]

    return round(sum(ratings) / len(ratings), 2) if ratings else None


def probe() -> Dict[str, Any]:
    """For the admin health page: is the store reachable, and does it hold the tables?
    Never raises, never includes the key or the URL."""

    if not configured():
        return {"configured": False, "reachable": False}

    try:
        for table in COLUMNS:
            _call("GET", table, query="select=id&limit=1")
        return {"configured": True, "reachable": True}
    except DurableError as error:
        return {"configured": True, "reachable": False, "problem": str(error)}


# ----------------------------------------------------------------------
# Keep a free project from being paused for inactivity
# ----------------------------------------------------------------------

_last_keepalive = 0.0
_keepalive_lock = threading.Lock()


def keepalive() -> bool:
    """
    Touch the store at most once every few hours, in the background.

    A free Supabase project is paused after about a week without activity, and a
    paused project refuses every request. The host's health check calls this
    often; the work is a time comparison unless a few hours have passed, and the
    request itself runs in a daemon thread so a slow answer can never delay the
    health response. Returns True if a touch was started.
    """

    global _last_keepalive

    if not configured():
        return False

    with _keepalive_lock:
        now = time.monotonic()
        if _last_keepalive and now - _last_keepalive < KEEPALIVE_EVERY_SECONDS:
            return False
        _last_keepalive = now

    def touch():
        try:
            _call("GET", "meeting_bookings", query="select=id&limit=1")
        except DurableError as error:
            logger.warning("durable store keep-alive failed: %s", error)

    threading.Thread(target=touch, name="durable-keepalive", daemon=True).start()
    return True
