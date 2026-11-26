"""
Sanatan Drishti - small persistent store (stdlib sqlite3, no new deps).

Holds what the admin panel and the B2B API need:

  api_keys   business keys, stored as a SHA-256 hash - the plaintext key
             is shown exactly once, when it is created, and is never
             recoverable from the database
  usage      one row per billable call, for metering and the dashboard
  reports    metadata only (who asked, which plan, did it succeed).
             The birth details and the report text are NOT stored.

Deliberately small. When this outgrows sqlite, the function signatures
here are the seam to swap in Postgres.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import config
import durable

logger = logging.getLogger("sanatan_drishti.store")


def _durable_failed(action: str, error: Exception) -> None:
    """The external store was configured but did not answer. Say so loudly (the
    data is then only in the local file, which a free host wipes on restart),
    and let the caller fall back so the visitor never sees an error."""
    logger.error(
        "DURABLE STORE UNAVAILABLE while trying to %s (%s) - using the local database; "
        "this record is NOT safe across a restart",
        action, error,
    )


class DurableUnavailable(RuntimeError):
    """
    Permanent storage is configured but did not answer, and this operation must
    not silently fall back to the local file: a business API key created or
    revoked only in a file that a free host wipes on restart would be wrong in
    the worst direction. api.py turns this into a 503 "try again" for the caller.
    """


_lock = threading.Lock()

_DB_PATH = Path(config.DATABASE_PATH).expanduser()


# 1 = original tables, 2 = Stage 2: token columns on usage + composite usage index.
SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS api_keys (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    key_hash    TEXT    NOT NULL UNIQUE,
    prefix      TEXT    NOT NULL,
    label       TEXT    NOT NULL,
    plan        TEXT    NOT NULL DEFAULT 'business',
    monthly_limit INTEGER NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT    NOT NULL,
    last_used_at TEXT
);

CREATE TABLE IF NOT EXISTS usage (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    key_id      INTEGER,
    identity    TEXT    NOT NULL,
    endpoint    TEXT    NOT NULL,
    plan        TEXT    NOT NULL,
    ok          INTEGER NOT NULL,
    error       TEXT,
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS usage_created_idx ON usage(created_at);
CREATE INDEX IF NOT EXISTS usage_identity_idx ON usage(identity);
-- Quota checks filter on identity and a created_at range (see _prefix_range).
CREATE INDEX IF NOT EXISTS usage_identity_created_idx ON usage(identity, created_at);

-- A customer's claim that they have paid. Creating a row here grants
-- NOTHING. Status goes created -> submitted -> verified, and only the
-- move to verified (by an admin, or by a gateway signature the server
-- checked) creates a subscription.
CREATE TABLE IF NOT EXISTS payment_intents (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    reference     TEXT    NOT NULL UNIQUE,
    plan_id       TEXT    NOT NULL,
    email         TEXT    NOT NULL,
    name          TEXT,
    amount_inr    INTEGER NOT NULL,
    method        TEXT    NOT NULL DEFAULT 'upi',
    status        TEXT    NOT NULL DEFAULT 'created',
    payer_reference TEXT,
    provider      TEXT,
    provider_order_id TEXT,
    provider_payment_id TEXT,
    note          TEXT,
    created_at    TEXT    NOT NULL,
    submitted_at  TEXT,
    decided_at    TEXT,
    decided_by    TEXT,
    -- The access token waits here between the moment a payment is
    -- verified and the moment the customer collects it, then the
    -- column is cleared. It is the one place a token exists in plain
    -- text, and only for that gap.
    pending_token TEXT
);

CREATE INDEX IF NOT EXISTS intent_status_idx ON payment_intents(status);

-- An active subscription. token_hash is the SHA-256 of the access
-- token given to the customer once; the token itself is never stored.
CREATE TABLE IF NOT EXISTS subscriptions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash  TEXT    NOT NULL UNIQUE,
    email       TEXT    NOT NULL,
    plan_id     TEXT    NOT NULL,
    reference   TEXT,
    source      TEXT    NOT NULL,
    started_at  TEXT    NOT NULL,
    expires_at  TEXT    NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS subscription_email_idx ON subscriptions(email);

-- Demo and business enquiries
CREATE TABLE IF NOT EXISTS enquiries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    email       TEXT    NOT NULL,
    company     TEXT,
    request_type TEXT   NOT NULL,
    message     TEXT,
    status      TEXT    NOT NULL DEFAULT 'new',
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS enquiry_created_idx ON enquiries(created_at);
CREATE INDEX IF NOT EXISTS enquiry_status_idx ON enquiries(status);

-- B2B customer feedback (star rating + free text). Never fabricated,
-- never edited by anyone but the person who submitted it - the admin
-- panel only reads this table.
CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    email       TEXT    NOT NULL,
    phone       TEXT,
    company     TEXT,
    feedback    TEXT    NOT NULL,
    rating      INTEGER NOT NULL,
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS feedback_created_idx ON feedback(created_at);

-- "Book a Meeting" requests from the contact/CTA flow. status goes
-- new -> contacted -> scheduled -> closed, moved by hand from the
-- admin panel - there is no automated email/SMS yet, so this table is
-- the only record a lead exists.
CREATE TABLE IF NOT EXISTS meeting_bookings (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT    NOT NULL,
    company             TEXT,
    email               TEXT    NOT NULL,
    phone               TEXT,
    website             TEXT,
    business_type       TEXT,
    requirement         TEXT,
    preferred_datetime  TEXT,
    message             TEXT,
    status              TEXT    NOT NULL DEFAULT 'new',
    created_at          TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS meeting_created_idx ON meeting_bookings(created_at);
CREATE INDEX IF NOT EXISTS meeting_status_idx ON meeting_bookings(status);

-- Integrations configured from the admin panel: model providers and
-- your own HTTP services. `secret_enc` is ciphertext produced by
-- vault.py - the plaintext key is never written here, and no endpoint
-- ever returns this column.
CREATE TABLE IF NOT EXISTS integrations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_key  TEXT    NOT NULL UNIQUE,
    provider_type TEXT    NOT NULL,
    label         TEXT    NOT NULL,
    config_json   TEXT    NOT NULL DEFAULT '{}',
    secret_enc    TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    last_test_at  TEXT,
    last_test_ok  INTEGER,
    last_test_message TEXT
);

CREATE INDEX IF NOT EXISTS integration_type_idx ON integrations(provider_type);

-- Small key/value settings the panel writes: which model is active,
-- an overridden system prompt, the revision counter the agent watches.
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _connect():
    with _lock:
        connection = sqlite3.connect(_DB_PATH, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            # Per-connection settings. (journal_mode=WAL is persistent and is
            # set once in init().)
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
            connection.commit()
        finally:
            connection.close()


_initialised = False


def ensure_schema() -> None:
    """
    Create any missing table, once per process.

    This exists because of a specific failure. The settings and
    integrations tables were added after the first deployments, and any
    code path that read them before init() had run - or against a
    database file created by an older build - raised a bare
    "no such table: settings" from sqlite. That surfaced as an
    unexplained HTTP 500 on /api/health, the one endpoint whose whole
    job is to still answer when something is wrong.

    CREATE TABLE IF NOT EXISTS is idempotent, so running it again costs
    nothing and closes the gap for good.
    """

    global _initialised

    if _initialised:
        return

    try:
        init()
        _initialised = True
    except Exception:
        # Deliberately quiet: the caller below falls back to a default,
        # and lifespan already logs a genuine database failure loudly.
        pass


def _resilient(fn, default):
    """
    Run a read, and if the table is not there yet, create the schema and
    try once more. Any second failure returns `default` rather than
    propagating - a missing settings row must never be able to take
    down the page that reports the system's health.
    """

    try:
        return fn()
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error).lower():
            raise
        ensure_schema()
        try:
            return fn()
        except Exception:
            return default


def init() -> None:
    global _initialised
    # On a cloud host DATABASE_PATH is usually somewhere like
    # /data/sanatan_drishti.db. If that folder does not exist yet,
    # sqlite3 fails with "unable to open database file", which reads
    # like a permissions problem and is not one. Create it first.
    parent = Path(_DB_PATH).expanduser().resolve().parent
    parent.mkdir(parents=True, exist_ok=True)

    with _connect() as connection:
        # WAL: readers no longer block the writer and a crash cannot leave a
        # half-written page. It needs a local disk (Render's persistent disk
        # is one); if the filesystem refuses, sqlite keeps its default mode.
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
        except sqlite3.DatabaseError:
            pass

        connection.executescript(SCHEMA)

        # feedback.phone was added after the first deployments -
        # CREATE TABLE IF NOT EXISTS is a no-op on a database that
        # already has the table, so an existing feedback table needs
        # this column added by hand, once.
        existing = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(feedback)")
        }
        if "phone" not in existing:
            connection.execute("ALTER TABLE feedback ADD COLUMN phone TEXT")

        # Stage 2: token metering. Additive and nullable, so an existing
        # database keeps every row it has and old rows simply show no tokens.
        usage_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(usage)")
        }
        for column, kind in (("model", "TEXT"), ("input_tokens", "INTEGER"),
                             ("output_tokens", "INTEGER")):
            if column not in usage_columns:
                connection.execute(f"ALTER TABLE usage ADD COLUMN {column} {kind}")

        # Record which schema this file is at. Migrations above are additive
        # and idempotent; the number lets a future migration (and an operator
        # reading `store.py check`) know where a database came from.
        # Never lowered: an older build opening a newer file must not
        # pretend the file is older than it is.
        current = connection.execute("PRAGMA user_version").fetchone()[0]
        if current < SCHEMA_VERSION:
            connection.execute(f"PRAGMA user_version = {int(SCHEMA_VERSION)}")

    _initialised = True

    # Admin settings and integrations live in permanent storage when it is configured
    # (docs/supabase_stage6_settings.sql); bring this instance's copy up to date.
    sync_settings(force=True)


# ======================================================================
# API KEYS
# ======================================================================

KEY_PREFIX = "sd_live_"


def hash_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def create_api_key(
    label: str,
    plan: str = "business",
    monthly_limit: int = 0,
) -> Dict[str, Any]:
    """
    Returns the PLAINTEXT key once. It is not stored and cannot be
    shown again - only its hash is kept.
    """

    plaintext = KEY_PREFIX + secrets.token_urlsafe(32)

    prefix = plaintext[: len(KEY_PREFIX) + 6]

    if durable.configured():
        try:
            saved = durable.insert("api_keys", {
                "key_hash": hash_key(plaintext), "prefix": prefix, "label": label,
                "plan": plan, "monthly_limit": monthly_limit, "active": 1, "created_at": _now(),
            })
        except durable.DurableError as error:
            logger.error("could not save a new API key to permanent storage (%s); key NOT created", error)
            raise DurableUnavailable("permanent key storage did not answer") from error

        _drop_key_caches()

        return {
            "id": saved["id"],
            "api_key": plaintext,
            "prefix": prefix,
            "label": label,
            "plan": plan,
            "monthly_limit": monthly_limit,
            "warning": "Copy this key now. It cannot be shown again.",
        }

    with _connect() as connection:
        cursor = connection.execute(
            "INSERT INTO api_keys "
            "(key_hash, prefix, label, plan, monthly_limit, active, created_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?)",
            (hash_key(plaintext), prefix, label, plan, monthly_limit, _now()),
        )
        key_id = cursor.lastrowid

    return {
        "id": key_id,
        "api_key": plaintext,
        "prefix": prefix,
        "label": label,
        "plan": plan,
        "monthly_limit": monthly_limit,
        "warning": "Copy this key now. It cannot be shown again.",
    }


_KEY_FRESH_SECONDS = 20.0          # a looked-up key is trusted this long without asking again
_KEY_STALE_SECONDS = 600.0         # ...and this long if permanent storage is down
_KEY_CACHE_MAX = 2000
_USED_TOUCH_SECONDS = 300.0        # last_used_at is refreshed at most this often

_cache_lock = threading.Lock()
_key_cache: Dict[str, tuple] = {}              # key hash -> (fetched at, row or None)
_keys_cache: tuple = (0.0, None)               # (fetched at, admin list)


def _drop_key_caches() -> None:
    global _keys_cache
    with _cache_lock:
        _key_cache.clear()
        _keys_cache = (0.0, None)


def _older_than(timestamp: Optional[str], seconds: float) -> bool:
    if not timestamp:
        return True
    try:
        then = datetime.fromisoformat(timestamp)
        if then.tzinfo is None:
            then = then.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - then).total_seconds() > seconds
    except ValueError:
        return True


def _lookup_durable(plaintext: str) -> Optional[Dict[str, Any]]:
    """The key's record from permanent storage, or None. Every request carrying a
    key comes through here, so answers are cached for a few seconds; if the store
    is down the last known answer is used for a while (a key revoked in that window
    keeps working until the store is back or the window ends), and with no answer
    at all the request is refused with DurableUnavailable rather than guessed at."""

    digest = hash_key(plaintext)
    now = time.monotonic()

    with _cache_lock:
        hit = _key_cache.get(digest)

    if hit and now - hit[0] < _KEY_FRESH_SECONDS:
        return dict(hit[1]) if hit[1] else None

    try:
        rows = durable.find("api_keys", [("key_hash", "eq", digest), ("active", "eq", 1)], limit=1)
    except durable.DurableError as error:
        if hit and now - hit[0] < _KEY_STALE_SECONDS:
            logger.error("permanent key storage unavailable (%s); using the last known answer", error)
            return dict(hit[1]) if hit[1] else None
        logger.error("permanent key storage unavailable (%s); refusing the request", error)
        raise DurableUnavailable("permanent key storage did not answer") from error

    row = rows[0] if rows else None

    if row is not None and _older_than(row.get("last_used_at"), _USED_TOUCH_SECONDS):
        stamp = _now()
        try:
            durable.update_where("api_keys", [("id", "eq", row["id"])], {"last_used_at": stamp})
            row["last_used_at"] = stamp
            global _keys_cache
            with _cache_lock:
                _keys_cache = (0.0, None)          # the admin list shows the new "last used" at once
        except durable.DurableError:
            pass                                   # a missed timestamp must never fail a customer's call

    with _cache_lock:
        if len(_key_cache) >= _KEY_CACHE_MAX:
            _key_cache.clear()
        _key_cache[digest] = (now, row)

    return dict(row) if row else None


def lookup_api_key(plaintext: str) -> Optional[Dict[str, Any]]:
    if not plaintext:
        return None

    if durable.configured():
        return _lookup_durable(plaintext)

    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM api_keys WHERE key_hash = ? AND active = 1",
            (hash_key(plaintext),),
        ).fetchone()

        if row is None:
            return None

        connection.execute(
            "UPDATE api_keys SET last_used_at = ? WHERE id = ?",
            (_now(), row["id"]),
        )

        return dict(row)


def list_api_keys() -> List[Dict[str, Any]]:
    global _keys_cache

    if durable.configured():
        now = time.monotonic()

        with _cache_lock:
            fetched, cached = _keys_cache

        if cached is not None and now - fetched < _KEY_FRESH_SECONDS:
            return [dict(row) for row in cached]

        try:
            rows = durable.find("api_keys", [], limit=1000)
        except durable.DurableError as error:
            if cached is not None and now - fetched < _KEY_STALE_SECONDS:
                logger.error("permanent key storage unavailable (%s); showing the last known list", error)
                return [dict(row) for row in cached]
            raise DurableUnavailable("permanent key storage did not answer") from error

        listed = [
            {k: row.get(k) for k in
             ("id", "prefix", "label", "plan", "monthly_limit", "active", "created_at", "last_used_at")}
            for row in rows
        ]

        with _cache_lock:
            _keys_cache = (now, listed)

        return [dict(row) for row in listed]

    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, prefix, label, plan, monthly_limit, active, "
            "created_at, last_used_at FROM api_keys ORDER BY id DESC"
        ).fetchall()

    return [dict(row) for row in rows]


def revoke_api_key(key_id: int) -> bool:
    """
    True only if this call actually changed something. Without the
    `active = 1` filter, revoking an already-revoked key still
    matches the row and reports success - harmless (the key stays
    dead either way), but a caller checking the return value can't
    tell 'just revoked' from 'was already revoked'.
    """
    if durable.configured():
        try:
            changed = durable.update_where(
                "api_keys", [("id", "eq", key_id), ("active", "eq", 1)], {"active": 0},
            )
        except durable.DurableError as error:
            logger.error("could not revoke an API key in permanent storage (%s)", error)
            raise DurableUnavailable("permanent key storage did not answer") from error

        _drop_key_caches()
        return changed > 0

    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE api_keys SET active = 0 WHERE id = ? AND active = 1",
            (key_id,),
        )
        return cursor.rowcount > 0


# ======================================================================
# USAGE
# ======================================================================

def record_usage(
    identity: str,
    endpoint: str,
    plan: str,
    ok: bool,
    key_id: Optional[int] = None,
    error: Optional[str] = None,
    model: Optional[str] = None,
    input_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
) -> None:
    def _count(value):
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None

    # Calls made with a business key are what a customer's monthly limit is
    # measured against, so they go to permanent storage when it is configured.
    # (Anonymous visitors' usage stays in the local file.)
    if durable.configured() and key_id is not None:
        try:
            durable.insert("usage", {
                "key_id": key_id, "identity": identity, "endpoint": endpoint, "plan": plan,
                "ok": 1 if ok else 0, "error": (error or "")[:500] or None, "created_at": _now(),
                "model": (model or "")[:120] or None,
                "input_tokens": _count(input_tokens), "output_tokens": _count(output_tokens),
            })
            return
        except durable.DurableError as failure:
            _durable_failed("record API key usage", failure)

    with _connect() as connection:
        connection.execute(
            "INSERT INTO usage "
            "(key_id, identity, endpoint, plan, ok, error, created_at, "
            "model, input_tokens, output_tokens) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key_id, identity, endpoint, plan, 1 if ok else 0,
             (error or "")[:500] or None, _now(),
             (model or "")[:120] or None, _count(input_tokens), _count(output_tokens)),
        )


def _prefix_range(prefix: str):
    """
    Bounds for "created_at starts with <prefix>" that an index can use.

    The old queries used `created_at LIKE '2026-11%'`. In SQLite a LIKE on a
    column with the default (binary) collation cannot use an index, so every
    quota check scanned the identity's whole history. ISO timestamps contain
    only digits and - T : + characters, all of which sort below '~', so the
    half-open range [prefix, prefix~) selects exactly the same rows.
    """
    return prefix, prefix + "~"


def _period_bounds(period: str):
    """('2026-11' or '2026-11-16') -> ISO start (inclusive) and end (exclusive), UTC."""
    if len(period) == 7:
        year, month = int(period[:4]), int(period[5:7])
        start = datetime(year, month, 1, tzinfo=timezone.utc)
        end = datetime(year + (month == 12), (month % 12) + 1, 1, tzinfo=timezone.utc)
    else:
        start = datetime.fromisoformat(period).replace(tzinfo=timezone.utc)
        end = start + timedelta(days=1)
    return start.isoformat(), end.isoformat()


def _durable_usage(identity: str, period: str, chat: Optional[bool]) -> int:
    """Successful calls by a business key in permanent storage; 0 for any other
    identity or when it is not configured or not answering (quota checks then use the
    local count alone: a missing count must not lock a paying customer out)."""

    if not (durable.configured() and identity.startswith("key:")):
        return 0

    start, end = _period_bounds(period)
    filters = [("identity", "eq", identity), ("ok", "eq", 1),
               ("created_at", "gte", start), ("created_at", "lt", end)]

    if chat is True:
        filters.append(("endpoint", "eq", "/chat"))
    elif chat is False:
        filters.append(("endpoint", "neq", "/chat"))

    try:
        return durable.count("usage", filters)
    except durable.DurableError as error:
        _durable_failed("count API key usage", error)
        return 0


def usage_this_month(identity: str, exclude_chat: bool = False) -> int:
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    chat_clause = " AND endpoint != '/chat'" if exclude_chat else ""

    with _connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM usage "
            "WHERE identity = ? AND ok = 1 AND created_at >= ? AND created_at < ?"
            + chat_clause,
            (identity, *_prefix_range(month)),
        ).fetchone()

    return int(row["n"]) + _durable_usage(identity, month, False if exclude_chat else None)


def key_month_summary(identity: str) -> Dict[str, int]:
    """Successful and failed calls this month for one business key (the admin's API keys tab).
    Only successful calls count against the key's monthly limit."""
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    out = {"ok": 0, "failed": 0}
    with _connect() as connection:
        for row in connection.execute(
                "SELECT ok, COUNT(*) AS n FROM usage WHERE identity = ? AND created_at >= ? "
                "AND created_at < ? GROUP BY ok", (identity, *_prefix_range(month))).fetchall():
            out["ok" if row["ok"] else "failed"] += int(row["n"])
    if durable.configured() and identity.startswith("key:"):
        start, end = _period_bounds(month)
        base = [("identity", "eq", identity), ("created_at", "gte", start), ("created_at", "lt", end)]
        try:
            out["ok"] += durable.count("usage", base + [("ok", "eq", 1)])
            out["failed"] += durable.count("usage", base + [("ok", "eq", 0)])
        except durable.DurableError as error:
            _durable_failed("count API key usage for the admin panel", error)
    return out


def usage_today(identity: str, exclude_chat: bool = False) -> int:
    """
    Successful calls by this identity since midnight UTC.

    The monthly figure above is what the plan is sold on. This one
    exists for a different reason: on a public site the language model
    is billed to whoever runs the server, so a daily ceiling stops one
    visitor - or one script - spending a month's model budget in an
    afternoon. It is off unless FREE_DAILY_REPORT_LIMIT is set.
    """

    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    chat_clause = " AND endpoint != '/chat'" if exclude_chat else ""

    with _connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM usage "
            "WHERE identity = ? AND ok = 1 AND created_at >= ? AND created_at < ?"
            + chat_clause,
            (identity, *_prefix_range(day)),
        ).fetchone()

    return int(row["n"]) + _durable_usage(identity, day, False if exclude_chat else None)


def usage_today_endpoint(identity: str, endpoint: str) -> int:
    """Successful calls to one endpoint by this identity since midnight UTC (local file only)."""

    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    with _connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM usage "
            "WHERE identity = ? AND ok = 1 AND endpoint = ? "
            "AND created_at >= ? AND created_at < ?",
            (identity, endpoint, *_prefix_range(day)),
        ).fetchone()

    return int(row["n"])


def chat_usage_today(identity: str) -> int:
    """
    Successful /chat calls by this identity since midnight UTC.

    Counted separately from usage_today/usage_this_month, which cover
    report generation (chart, full report, kundli, ...). A chat message
    is a much cheaper, much more frequent action than a full report, so
    it is metered on its own - see Plan.chat_messages_per_day.
    """

    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    with _connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM usage "
            "WHERE identity = ? AND ok = 1 AND endpoint = '/chat' "
            "AND created_at >= ? AND created_at < ?",
            (identity, *_prefix_range(day)),
        ).fetchone()

    return int(row["n"]) + _durable_usage(identity, day, True)


def summary() -> Dict[str, Any]:
    """Numbers for the admin dashboard."""

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = datetime.now(timezone.utc).strftime("%Y-%m")

    with _connect() as connection:

        def scalar(sql: str, args: tuple = ()) -> int:
            row = connection.execute(sql, args).fetchone()
            return int(row[0] or 0)

        total = scalar("SELECT COUNT(*) FROM usage")
        ok = scalar("SELECT COUNT(*) FROM usage WHERE ok = 1")
        failed = scalar("SELECT COUNT(*) FROM usage WHERE ok = 0")
        today_count = scalar(
            "SELECT COUNT(*) FROM usage WHERE created_at LIKE ?",
            (f"{today}%",),
        )
        month_count = scalar(
            "SELECT COUNT(*) FROM usage WHERE created_at LIKE ?",
            (f"{month}%",),
        )
        active_keys = scalar(
            "SELECT COUNT(*) FROM api_keys WHERE active = 1"
        )
        tokens_in = scalar(
            "SELECT COALESCE(SUM(input_tokens), 0) FROM usage "
            "WHERE created_at LIKE ?", (f"{month}%",),
        )
        tokens_out = scalar(
            "SELECT COALESCE(SUM(output_tokens), 0) FROM usage "
            "WHERE created_at LIKE ?", (f"{month}%",),
        )

        by_plan = [
            dict(row)
            for row in connection.execute(
                "SELECT plan, COUNT(*) AS n FROM usage "
                "GROUP BY plan ORDER BY n DESC"
            ).fetchall()
        ]

        daily = [
            dict(row)
            for row in connection.execute(
                "SELECT substr(created_at, 1, 10) AS day, "
                "COUNT(*) AS n FROM usage "
                "GROUP BY day ORDER BY day DESC LIMIT 14"
            ).fetchall()
        ]

        recent = [
            dict(row)
            for row in connection.execute(
                "SELECT identity, endpoint, plan, ok, error, created_at "
                "FROM usage ORDER BY id DESC LIMIT 25"
            ).fetchall()
        ]

    # Business-key calls and the keys themselves live in permanent storage when it
    # is configured; add them to the local (visitor) figures. The breakdowns below
    # (by plan, daily, recent, tokens) are still local only.
    key_usage_in = "local file"

    if durable.configured():
        try:
            day_start, day_end = _period_bounds(today)
            month_start, month_end = _period_bounds(month)
            active_keys += durable.count("api_keys", [("active", "eq", 1)])
            total += durable.count("usage", [])
            ok += durable.count("usage", [("ok", "eq", 1)])
            failed += durable.count("usage", [("ok", "eq", 0)])
            today_count += durable.count("usage", [("created_at", "gte", day_start), ("created_at", "lt", day_end)])
            month_count += durable.count("usage", [("created_at", "gte", month_start), ("created_at", "lt", month_end)])
            key_usage_in = "permanent storage"
        except durable.DurableError as error:
            _durable_failed("count business-key usage for the dashboard", error)
            key_usage_in = "local file (permanent storage not answering)"

    return {
        "business_key_storage": key_usage_in,
        "total_calls": total,
        "successful": ok,
        "failed": failed,
        "today": today_count,
        "this_month": month_count,
        "active_api_keys": active_keys,
        "input_tokens_this_month": tokens_in,
        "output_tokens_this_month": tokens_out,
        "by_plan": by_plan,
        "daily": list(reversed(daily)),
        "recent": recent,
    }


# ======================================================================
# PAYMENT INTENTS
#
# An intent is a record that someone SAYS they are paying. It is not
# money and it is not access. Only verify_intent() creates access, and
# only after a human or a verified gateway signature says the money
# arrived.
# ======================================================================

def create_intent(
    reference: str,
    plan_id: str,
    email: str,
    name: Optional[str],
    amount_inr: int,
    method: str = "upi",
    provider: Optional[str] = None,
    provider_order_id: Optional[str] = None,
) -> Dict[str, Any]:

    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO payment_intents
                (reference, plan_id, email, name, amount_inr, method,
                 status, provider, provider_order_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'created', ?, ?, ?)
            """,
            (reference, plan_id, email, name, amount_inr, method,
             provider, provider_order_id, _now()),
        )

    return get_intent(reference)


def get_intent(reference: str) -> Optional[Dict[str, Any]]:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM payment_intents WHERE reference = ?",
            (reference.strip().upper(),),
        ).fetchone()

    return dict(row) if row else None


def submit_intent_reference(
    reference: str,
    payer_reference: str,
    note: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    The customer tells us the UTR their bank showed. This records the
    claim and moves the intent to "submitted". It grants nothing.
    """

    with _connect() as connection:
        connection.execute(
            """
            UPDATE payment_intents
               SET payer_reference = ?, note = ?, status = 'submitted',
                   submitted_at = ?
             WHERE reference = ? AND status IN ('created', 'submitted')
            """,
            (payer_reference.strip(), note, _now(),
             reference.strip().upper()),
        )

    return get_intent(reference)


def list_intents(status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    query = "SELECT * FROM payment_intents"
    params: tuple = ()

    if status:
        query += " WHERE status = ?"
        params = (status,)

    query += " ORDER BY id DESC LIMIT ?"
    params = params + (limit,)

    with _connect() as connection:
        rows = connection.execute(query, params).fetchall()

    return [dict(row) for row in rows]


def decide_intent(
    reference: str,
    approved: bool,
    decided_by: str,
    provider_payment_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Mark an intent verified or rejected. Caller creates the subscription."""

    with _connect() as connection:
        connection.execute(
            """
            UPDATE payment_intents
               SET status = ?, decided_at = ?, decided_by = ?,
                   provider_payment_id = COALESCE(?, provider_payment_id)
             WHERE reference = ?
            """,
            ("verified" if approved else "rejected", _now(), decided_by,
             provider_payment_id, reference.strip().upper()),
        )

    return get_intent(reference)


# ======================================================================
# SUBSCRIPTIONS
# ======================================================================

def create_subscription(
    token_hash: str,
    email: str,
    plan_id: str,
    started_at: str,
    expires_at: str,
    source: str,
    reference: Optional[str] = None,
) -> Dict[str, Any]:

    with _connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO subscriptions
                (token_hash, email, plan_id, reference, source,
                 started_at, expires_at, active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (token_hash, email, plan_id, reference, source,
             started_at, expires_at, _now()),
        )
        subscription_id = cursor.lastrowid

    return {
        "id": subscription_id,
        "email": email,
        "plan_id": plan_id,
        "expires_at": expires_at,
    }


def lookup_subscription(token_hash: str) -> Optional[Dict[str, Any]]:
    """
    Resolve an access token to a subscription, or None.

    Expiry is checked here rather than by a scheduled job, so a lapsed
    subscription stops working the moment it lapses.
    """

    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM subscriptions WHERE token_hash = ? AND active = 1",
            (token_hash,),
        ).fetchone()

    if not row:
        return None

    record = dict(row)

    if record["expires_at"] <= _now():
        return None

    return record


def list_subscriptions(limit: int = 100) -> List[Dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, email, plan_id, reference, source, started_at, "
            "expires_at, active, created_at FROM subscriptions "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    now = _now()

    return [
        {**dict(row), "expired": dict(row)["expires_at"] <= now}
        for row in rows
    ]


def revoke_subscription(subscription_id: int) -> bool:
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE subscriptions SET active = 0 WHERE id = ?",
            (subscription_id,),
        )
        return cursor.rowcount > 0


def subscription_stats() -> Dict[str, Any]:
    now = _now()

    with _connect() as connection:
        total = connection.execute(
            "SELECT COUNT(*) FROM subscriptions WHERE active = 1"
        ).fetchone()[0]

        live = connection.execute(
            "SELECT COUNT(*) FROM subscriptions "
            "WHERE active = 1 AND expires_at > ?",
            (now,),
        ).fetchone()[0]

        waiting = connection.execute(
            "SELECT COUNT(*) FROM payment_intents WHERE status = 'submitted'"
        ).fetchone()[0]

    return {
        "subscriptions_active": live,
        "subscriptions_total": total,
        "payments_awaiting_verification": waiting,
    }


def find_intent_by_order(provider_order_id: str) -> Optional[Dict[str, Any]]:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM payment_intents WHERE provider_order_id = ?",
            (provider_order_id,),
        ).fetchone()

    return dict(row) if row else None


def stash_pending_token(reference: str, token: str) -> None:
    """Hold the access token until the customer collects it."""
    with _connect() as connection:
        connection.execute(
            "UPDATE payment_intents SET pending_token = ? WHERE reference = ?",
            (token, reference.strip().upper()),
        )


def take_pending_token(reference: str) -> Optional[str]:
    """
    Hand the token over exactly once, then clear it. Returns None if it
    has already been collected.
    """

    with _connect() as connection:
        row = connection.execute(
            "SELECT pending_token FROM payment_intents WHERE reference = ?",
            (reference.strip().upper(),),
        ).fetchone()

        if row is None or not row["pending_token"]:
            return None

        token = row["pending_token"]

        connection.execute(
            "UPDATE payment_intents SET pending_token = NULL "
            "WHERE reference = ?",
            (reference.strip().upper(),),
        )

    return token


# ======================================================================
# ENQUIRIES (DEMO REQUESTS)
# ======================================================================

def create_enquiry(
    name: str,
    email: str,
    company: str,
    request_type: str,
    message: str,
    created_at: datetime,
) -> Dict[str, Any]:
    """Create a new demo/business enquiry."""
    if durable.configured():
        try:
            return durable.insert("enquiries", {
                "name": name, "email": email, "company": company,
                "request_type": request_type, "message": message,
                "status": "new", "created_at": created_at.isoformat(),
            })
        except durable.DurableError as error:
            _durable_failed("save an enquiry", error)

    with _connect() as connection:
        cursor = connection.execute(
            """INSERT INTO enquiries
            (name, email, company, request_type, message, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'new', ?)""",
            (name, email, company, request_type, message, created_at.isoformat())
        )
        enquiry_id = cursor.lastrowid

        return {
            "id": enquiry_id,
            "name": name,
            "email": email,
            "company": company,
            "request_type": request_type,
            "message": message,
            "status": "new",
            "created_at": created_at.isoformat(),
        }


def list_enquiries(limit: int = 100) -> List[Dict[str, Any]]:
    """List all enquiries, newest first."""
    if durable.configured():
        try:
            return durable.select("enquiries", limit)
        except durable.DurableError as error:
            _durable_failed("list enquiries", error)

    with _connect() as connection:
        rows = connection.execute(
            "SELECT * FROM enquiries ORDER BY created_at DESC LIMIT ?",
            (limit,)
        ).fetchall()

        return [dict(row) for row in rows]


def get_enquiry(enquiry_id: int) -> Optional[Dict[str, Any]]:
    """Get a specific enquiry."""
    if durable.configured():
        try:
            found = durable.get("enquiries", enquiry_id)
            if found:
                return found
        except durable.DurableError as error:
            _durable_failed("read an enquiry", error)

    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM enquiries WHERE id = ?",
            (enquiry_id,)
        ).fetchone()

        return dict(row) if row else None


def update_enquiry_status(enquiry_id: int, status: str) -> bool:
    """Update enquiry status (e.g., 'new' -> 'contacted' -> 'resolved')."""
    if durable.configured():
        try:
            if durable.set_status("enquiries", enquiry_id, status):
                return True
        except durable.DurableError as error:
            _durable_failed("update an enquiry", error)

    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE enquiries SET status = ? WHERE id = ?",
            (status, enquiry_id)
        )
        return cursor.rowcount > 0


# ======================================================================
# FEEDBACK
# ======================================================================

def create_feedback(
    name: str,
    email: str,
    company: Optional[str],
    feedback: str,
    rating: int,
    created_at: datetime,
    phone: Optional[str] = None,
) -> Dict[str, Any]:
    """Store one piece of customer feedback. rating is 1-5, never fabricated."""

    rating = max(1, min(5, int(rating)))

    if durable.configured():
        try:
            return durable.insert("feedback", {
                "name": name, "email": email, "phone": phone, "company": company,
                "feedback": feedback, "rating": rating, "created_at": created_at.isoformat(),
            })
        except durable.DurableError as error:
            _durable_failed("save feedback", error)

    with _connect() as connection:
        cursor = connection.execute(
            """INSERT INTO feedback
            (name, email, phone, company, feedback, rating, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (name, email, phone, company, feedback, rating, created_at.isoformat())
        )
        feedback_id = cursor.lastrowid

        return {
            "id": feedback_id,
            "name": name,
            "email": email,
            "phone": phone,
            "company": company,
            "feedback": feedback,
            "rating": rating,
            "created_at": created_at.isoformat(),
        }


def list_feedback(limit: int = 100) -> List[Dict[str, Any]]:
    """List all feedback, newest first."""
    if durable.configured():
        try:
            return durable.select("feedback", limit)
        except durable.DurableError as error:
            _durable_failed("list feedback", error)

    with _connect() as connection:
        rows = connection.execute(
            "SELECT * FROM feedback ORDER BY created_at DESC LIMIT ?",
            (limit,)
        ).fetchall()

        return [dict(row) for row in rows]


def feedback_average_rating() -> Optional[float]:
    """
    Average of stored ratings, or None if there is no feedback yet.

    Used only internally (e.g. the admin dashboard) - never surfaced on
    the public site as a testimonial or review score, per the rule that
    nothing here is ever presented as fabricated social proof.
    """

    if durable.configured():
        try:
            return durable.feedback_average()
        except durable.DurableError as error:
            _durable_failed("average the feedback ratings", error)

    def read():
        with _connect() as connection:
            row = connection.execute(
                "SELECT AVG(rating) AS avg_rating, COUNT(*) AS n FROM feedback"
            ).fetchone()
        if not row or not row["n"]:
            return None
        return round(float(row["avg_rating"]), 2)

    return _resilient(read, None)


# ======================================================================
# MEETING BOOKINGS ("Book a Meeting" CTA)
# ======================================================================

def create_meeting_booking(
    name: str,
    company: Optional[str],
    email: str,
    phone: Optional[str],
    website: Optional[str],
    business_type: Optional[str],
    requirement: Optional[str],
    preferred_datetime: Optional[str],
    message: Optional[str],
    created_at: datetime,
) -> Dict[str, Any]:
    """Create a new meeting booking request."""
    if durable.configured():
        try:
            return durable.insert("meeting_bookings", {
                "name": name, "company": company, "email": email, "phone": phone,
                "website": website, "business_type": business_type,
                "requirement": requirement, "preferred_datetime": preferred_datetime,
                "message": message, "status": "new", "created_at": created_at.isoformat(),
            })
        except durable.DurableError as error:
            _durable_failed("save a meeting booking", error)

    with _connect() as connection:
        cursor = connection.execute(
            """INSERT INTO meeting_bookings
            (name, company, email, phone, website, business_type,
             requirement, preferred_datetime, message, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?)""",
            (name, company, email, phone, website, business_type,
             requirement, preferred_datetime, message, created_at.isoformat())
        )
        booking_id = cursor.lastrowid

        return {
            "id": booking_id,
            "name": name,
            "company": company,
            "email": email,
            "phone": phone,
            "website": website,
            "business_type": business_type,
            "requirement": requirement,
            "preferred_datetime": preferred_datetime,
            "message": message,
            "status": "new",
            "created_at": created_at.isoformat(),
        }


def list_meeting_bookings(limit: int = 100) -> List[Dict[str, Any]]:
    """List all meeting bookings, newest first."""
    if durable.configured():
        try:
            return durable.select("meeting_bookings", limit)
        except durable.DurableError as error:
            _durable_failed("list meeting bookings", error)

    with _connect() as connection:
        rows = connection.execute(
            "SELECT * FROM meeting_bookings ORDER BY created_at DESC LIMIT ?",
            (limit,)
        ).fetchall()

        return [dict(row) for row in rows]


def get_meeting_booking(booking_id: int) -> Optional[Dict[str, Any]]:
    """Get a specific meeting booking."""
    if durable.configured():
        try:
            found = durable.get("meeting_bookings", booking_id)
            if found:
                return found
        except durable.DurableError as error:
            _durable_failed("read a meeting booking", error)

    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM meeting_bookings WHERE id = ?",
            (booking_id,)
        ).fetchone()

        return dict(row) if row else None


def update_meeting_booking_status(booking_id: int, status: str) -> bool:
    """Update booking status ('new' -> 'contacted' -> 'scheduled' -> 'closed')."""
    if durable.configured():
        try:
            if durable.set_status("meeting_bookings", booking_id, status):
                return True
        except durable.DurableError as error:
            _durable_failed("update a meeting booking", error)

    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE meeting_bookings SET status = ? WHERE id = ?",
            (status, booking_id)
        )
        return cursor.rowcount > 0


# ======================================================================
# SETTINGS
# ======================================================================

# Admin settings (the agent's instructions, the WhatsApp number) and integrations (model
# providers and "your own services", credentials already vault-encrypted) used to exist
# only in the SQLite file, which a free host empties on every restart and deploy - so they
# silently went back to the defaults. With permanent storage configured, every change is
# written there first (sd_app_settings, docs/supabase_stage6_settings.sql) and the local
# file is a copy, refreshed when the server starts and at most once a minute after that.
# An integration is kept as one JSON value under "integration:<provider_key>".

INTEGRATION_PREFIX = "integration:"
SETTINGS_REFRESH_SECONDS = 60.0

_settings_state: Dict[str, Any] = {"status": "not_configured", "problem": "", "pulled_at": 0.0}
_settings_lock = threading.RLock()        # held by a refresh and by every write, so they never interleave

_INTEGRATION_FIELDS = ("provider_key", "provider_type", "label", "config_json", "secret_enc",
                       "enabled", "created_at", "updated_at", "last_test_at", "last_test_ok",
                       "last_test_message")


def settings_storage() -> Dict[str, Any]:
    """For the admin panel: where settings and integrations are kept. Never includes a key."""
    if not durable.configured():
        return {"permanent": False, "status": "not_configured",
                "detail": "local file only (lost on restart on a free host)"}
    state = dict(_settings_state)
    return {"permanent": state["status"] == "ok", "status": state["status"],
            "detail": state.get("problem") or ""}


def _settings_problem(error: Exception) -> str:
    text = str(error)
    if "HTTP 404" in text:
        return "missing_schema"
    return "unreachable"


def _local_settings_snapshot() -> Dict[str, str]:
    """The local settings and integrations in the remote shape {key: value}."""
    out: Dict[str, str] = {}
    with _connect() as connection:
        for row in connection.execute("SELECT key, value FROM settings").fetchall():
            out[row["key"]] = row["value"]
        for row in connection.execute("SELECT * FROM integrations").fetchall():
            item = {f: row[f] for f in _INTEGRATION_FIELDS if f in row.keys()}
            out[INTEGRATION_PREFIX + item["provider_key"]] = json.dumps(item, sort_keys=True)
    return out


def _mirror_into_local(remote: Dict[str, str]) -> None:
    """Make the local copy exactly what permanent storage holds."""
    now = _now()
    with _connect() as connection:
        connection.execute("DELETE FROM settings")
        connection.execute("DELETE FROM integrations")
        for key, value in remote.items():
            if key.startswith(INTEGRATION_PREFIX):
                try:
                    item = json.loads(value)
                except ValueError:
                    logger.error("integration %s in permanent storage is not valid JSON; skipped", key)
                    continue
                cols = [f for f in _INTEGRATION_FIELDS if f in item]
                if "provider_key" not in cols:
                    continue
                for required, fallback in (("provider_type", "custom"), ("label", item["provider_key"]),
                                           ("config_json", "{}"), ("created_at", now), ("updated_at", now)):
                    if required not in item or item[required] is None:
                        item[required] = fallback
                        if required not in cols:
                            cols.append(required)
                connection.execute(
                    f"INSERT INTO integrations ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                    [item[c] for c in cols],
                )
            else:
                connection.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                                   (key, value, now))


def sync_settings(force: bool = False) -> None:
    """
    Refresh the local copy of settings and integrations from permanent storage.

    The first time a deployment connects (remote empty, local file not), the local
    values are copied up instead, so nothing already configured is lost. Never raises:
    a failure is logged, shown on the admin panel, and the local copy is used.
    """
    if not durable.configured():
        _settings_state.update(status="not_configured", problem="")
        return
    if force:
        _pull_settings()
        return
    # A routine refresh runs in the background, so no visitor's request ever waits on it.
    if time.monotonic() - _settings_state["pulled_at"] < SETTINGS_REFRESH_SECONDS:
        return
    if _settings_state.get("running"):
        return
    _settings_state["pulled_at"] = time.monotonic()
    threading.Thread(target=_pull_settings, name="settings-sync", daemon=True).start()


def _pull_settings() -> None:
    with _settings_lock:
        _settings_state["pulled_at"] = time.monotonic()
        _settings_state["running"] = True
        try:
            ensure_schema()
            remote = durable.rpc("sd_settings_all", {}) or {}
            if not isinstance(remote, dict):
                raise durable.DurableError("sd_settings_all returned an unexpected shape")
            if not remote:
                local = _local_settings_snapshot()
                for key, value in local.items():          # first connection: keep what exists
                    durable.rpc("sd_setting_put", {"p_key": key, "p_value": value})
                remote = local
            _mirror_into_local({k: str(v) for k, v in remote.items()})
            _settings_state.update(status="ok", problem="")
        except durable.DurableError as error:
            kind = _settings_problem(error)
            _settings_state.update(status=kind, problem=str(error)[:300])
            if kind == "missing_schema":
                logger.error("Admin settings are NOT permanent: run docs/supabase_stage6_settings.sql "
                             "in Supabase (%s)", error)
            else:
                _durable_failed("load admin settings", error)
        except Exception:                                   # never take the site down
            logger.exception("could not refresh admin settings from permanent storage")
        finally:
            _settings_state["running"] = False


def _push_setting(key: str, value: Optional[str], best_effort: bool = False) -> None:
    """
    Write one setting (or an integration's JSON) to permanent storage; None deletes it.

    A configured store that does not answer makes the admin's save fail with "try again"
    (DurableUnavailable -> HTTP 503) rather than pretend: a setting kept only in the local
    file would quietly revert on the next restart. When the table has not been created
    yet the save is kept locally and the admin panel says so (status "missing_schema").
    """
    if not durable.configured():
        return
    try:
        if value is None:
            durable.rpc("sd_setting_delete", {"p_key": key})
        else:
            durable.rpc("sd_setting_put", {"p_key": key, "p_value": value})
        if _settings_state["status"] != "ok":
            _settings_state.update(status="ok", problem="")
    except durable.DurableError as error:
        kind = _settings_problem(error)
        _settings_state.update(status=kind, problem=str(error)[:300])
        if kind == "missing_schema":
            logger.error("Admin setting %s saved locally only: run docs/supabase_stage6_settings.sql", key)
            return
        _durable_failed(f"save admin setting {key}", error)
        if not best_effort:
            raise DurableUnavailable("permanent storage did not answer") from None


def _push_integration(provider_key: str, best_effort: bool = False) -> None:
    with _connect() as connection:
        row = connection.execute("SELECT * FROM integrations WHERE provider_key = ?",
                                 (provider_key,)).fetchone()
    if row is None:
        _push_setting(INTEGRATION_PREFIX + provider_key, None, best_effort)
        return
    item = {f: row[f] for f in _INTEGRATION_FIELDS if f in row.keys()}
    _push_setting(INTEGRATION_PREFIX + provider_key, json.dumps(item, sort_keys=True), best_effort)


def get_setting(key: str, default: str = "") -> str:

    sync_settings()

    def read():
        with _connect() as connection:
            row = connection.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else default

    return _resilient(read, default)


def set_setting(key: str, value: str) -> None:
    ensure_schema()
    with _settings_lock:
        _set_setting_locked(key, value)


def _set_setting_locked(key: str, value: str) -> None:
    _push_setting(key, value)              # permanent storage first: a failure changes nothing
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (key, value, _now()),
        )


def all_settings() -> Dict[str, str]:

    sync_settings()

    def read():
        with _connect() as connection:
            rows = connection.execute(
                "SELECT key, value FROM settings"
            ).fetchall()
        return {row["key"]: row["value"] for row in rows}

    return _resilient(read, {})


# ======================================================================
# INTEGRATIONS
# ======================================================================
#
# Everything below stores `secret_enc` exactly as handed over - already
# encrypted by vault.py. Nothing here encrypts, decrypts or logs a
# credential, which keeps the crypto in one file.

def list_integrations() -> List[Dict[str, Any]]:

    sync_settings()

    def read():
        with _connect() as connection:
            rows = connection.execute(
                "SELECT * FROM integrations ORDER BY provider_key"
            ).fetchall()
        return [dict(row) for row in rows]

    return _resilient(read, [])


def get_integration(provider_key: str) -> Optional[Dict[str, Any]]:

    sync_settings()

    def read():
        with _connect() as connection:
            row = connection.execute(
                "SELECT * FROM integrations WHERE provider_key = ?",
                (provider_key,),
            ).fetchone()
        return dict(row) if row else None

    return _resilient(read, None)


def save_integration(
    provider_key: str,
    provider_type: str,
    label: str,
    config_json: str,
    secret_enc: Optional[str],
    enabled: int = 1,
) -> None:
    """Create or replace one integration, keeping its created_at."""

    ensure_schema()
    with _settings_lock:
        _save_integration_locked(provider_key, provider_type, label, config_json, secret_enc, enabled)


def _save_integration_locked(provider_key, provider_type, label, config_json, secret_enc, enabled) -> None:
    now = _now()

    with _connect() as connection:
        before = connection.execute("SELECT * FROM integrations WHERE provider_key = ?",
                                    (provider_key,)).fetchone()
        before = dict(before) if before else None

    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO integrations (
                provider_key, provider_type, label, config_json,
                secret_enc, enabled, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider_key) DO UPDATE SET
                provider_type = excluded.provider_type,
                label         = excluded.label,
                config_json   = excluded.config_json,
                secret_enc    = excluded.secret_enc,
                enabled       = excluded.enabled,
                updated_at    = excluded.updated_at
            """,
            (
                provider_key, provider_type, label, config_json,
                secret_enc, enabled, now, now,
            ),
        )

    try:
        _push_integration(provider_key)
    except DurableUnavailable:
        _restore_integration(provider_key, before)          # nothing changed, as the 503 says
        raise


def _restore_integration(provider_key: str, before: Optional[Dict[str, Any]]) -> None:
    with _connect() as connection:
        connection.execute("DELETE FROM integrations WHERE provider_key = ?", (provider_key,))
        if before:
            cols = [c for c in before if c != "id"]
            connection.execute(
                f"INSERT INTO integrations ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                [before[c] for c in cols],
            )


def delete_integration(provider_key: str) -> bool:
    with _settings_lock:
        _push_setting(INTEGRATION_PREFIX + provider_key, None)   # permanent storage first
        with _connect() as connection:
            cursor = connection.execute(
                "DELETE FROM integrations WHERE provider_key = ?",
                (provider_key,),
            )
            return cursor.rowcount > 0


def set_integration_enabled(provider_key: str, enabled: bool) -> bool:
    with _settings_lock:
        return _set_enabled_locked(provider_key, enabled)


def _set_enabled_locked(provider_key: str, enabled: bool) -> bool:
    with _connect() as connection:
        before = connection.execute("SELECT * FROM integrations WHERE provider_key = ?",
                                    (provider_key,)).fetchone()
        before = dict(before) if before else None
        cursor = connection.execute(
            "UPDATE integrations SET enabled = ?, updated_at = ? "
            "WHERE provider_key = ?",
            (1 if enabled else 0, _now(), provider_key),
        )
        changed = cursor.rowcount > 0
    if changed:
        try:
            _push_integration(provider_key)
        except DurableUnavailable:
            _restore_integration(provider_key, before)
            raise
    return changed


def record_integration_test(
    provider_key: str, ok: bool, message: str
) -> None:
    """Remember the last connectivity test so the panel can show it."""

    with _settings_lock, _connect() as connection:
        connection.execute(
            """
            UPDATE integrations
               SET last_test_at = ?, last_test_ok = ?, last_test_message = ?
             WHERE provider_key = ?
            """,
            (_now(), 1 if ok else 0, message[:500], provider_key),
        )
    _push_integration(provider_key, best_effort=True)       # a test result is not worth a 503


# ======================================================================
# OPERATIONS: backup, integrity check, optional pruning
# ======================================================================
#
#   python store.py check                      integrity + schema version
#   python store.py backup  <file>             consistent copy, safe while running
#   python store.py prune   <days>             DRY RUN: counts usage rows older than <days>
#   python store.py prune   <days> --yes       deletes them (usage rows only)
#
# Nothing here runs automatically. Deleting rows is a decision for the
# operator (billing disputes need history), so pruning is opt-in and only
# touches the `usage` table.

def integrity_check() -> Dict[str, Any]:
    with _connect() as connection:
        result = connection.execute("PRAGMA integrity_check").fetchall()
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("api_keys", "usage", "enquiries", "feedback", "meeting_bookings")
        }
    messages = [row[0] for row in result]
    return {"ok": messages == ["ok"], "messages": messages,
            "schema_version": version, "journal_mode": mode, "rows": counts}


def backup_to(destination) -> Dict[str, Any]:
    """
    Write a consistent copy of the database to `destination` using SQLite's
    online backup API (safe while the server is writing). Refuses to
    overwrite an existing file and to write onto the live database.
    """
    dest = Path(destination).expanduser().resolve()
    if dest == Path(_DB_PATH).expanduser().resolve():
        raise ValueError("The backup destination is the live database.")
    if dest.exists():
        raise FileExistsError(f"{dest} already exists; choose a new name.")
    dest.parent.mkdir(parents=True, exist_ok=True)

    with _lock:
        source = sqlite3.connect(_DB_PATH, timeout=10)
        try:
            target = sqlite3.connect(dest)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()

    check = sqlite3.connect(dest)
    try:
        ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        check.close()
    if not ok:
        raise RuntimeError("The backup was written but failed its integrity check.")
    return {"path": str(dest), "bytes": dest.stat().st_size}


def prune_usage(older_than_days: int, dry_run: bool = True) -> Dict[str, Any]:
    """
    Delete (or, by default, only count) `usage` rows older than N days.
    Never touches keys, enquiries, feedback or bookings. Needs N >= 35 so the
    current and previous month, which quotas and invoices read, always stay.
    """
    days = int(older_than_days)
    if days < 35:
        raise ValueError("Refusing to prune usage newer than 35 days.")
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")

    with _connect() as connection:
        n = connection.execute(
            "SELECT COUNT(*) FROM usage WHERE created_at < ?", (cutoff,)).fetchone()[0]
        if not dry_run and n:
            connection.execute("DELETE FROM usage WHERE created_at < ?", (cutoff,))
    return {"cutoff": cutoff, "rows": int(n), "deleted": 0 if dry_run else int(n),
            "dry_run": dry_run}


def _main(argv) -> int:                                    # pragma: no cover - thin CLI
    import json
    usage = __doc__ and "usage: python store.py check | backup <file> | prune <days> [--yes]"
    if len(argv) < 2:
        print(usage); return 2
    init()
    cmd = argv[1]
    if cmd == "check":
        report = integrity_check(); print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1
    if cmd == "backup" and len(argv) == 3:
        print(json.dumps(backup_to(argv[2]), indent=2)); return 0
    if cmd == "prune" and len(argv) in (3, 4):
        print(json.dumps(prune_usage(int(argv[2]), dry_run="--yes" not in argv), indent=2))
        return 0
    print(usage); return 2


if __name__ == "__main__":                                 # pragma: no cover
    import sys
    sys.exit(_main(sys.argv))
