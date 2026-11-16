"""
Sanatan Drishti - durable storage for customer leads (optional).

Why this exists. The application keeps its data in a SQLite file. On a free
Render instance that file lives on storage which is empty again after every
restart or deploy, so a customer's meeting booking could be gone before the
founder opened the admin panel. (Found in the Stage 2 follow-up: every page
visit in 30 days of logs was served by a different instance.)

What it does. Bookings, enquiries and feedback are written to, and read from, a
free Supabase project over plain HTTPS (PostgREST), when SUPABASE_URL and
SUPABASE_SERVICE_KEY are set. Nothing else moves: API keys, usage counts and
settings stay in SQLite for now.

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


def _call(method: str, table: str, query: str = "", body: Any = None, prefer: str = "") -> Any:
    """One request. Returns the decoded JSON, or None for an empty body."""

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
                return json.loads(raw.decode("utf-8")) if raw else None

        except urllib.error.HTTPError as error:
            # 4xx means our request is wrong or the key is refused: retrying will not help.
            code = error.code
            error.close()
            if code < 500:
                raise DurableError(f"{method} {PREFIX}{table} refused: HTTP {code}") from None
            last = DurableError(f"{method} {PREFIX}{table} failed: HTTP {code}")

        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            last = DurableError(f"{method} {PREFIX}{table} unreachable: {type(error).__name__}")

        if attempt == 0:
            time.sleep(0.5)

    raise last or DurableError("request failed")


# ----------------------------------------------------------------------
# Operations
# ----------------------------------------------------------------------

def _clean_row(table: str, row: Dict[str, Any]) -> Dict[str, Any]:
    """Only the known columns, plus the id."""
    out = {"id": row.get("id")}
    for column in COLUMNS[table]:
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
