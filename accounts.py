"""
Sanatan Drishti - accounts: sign in with a one-time code sent by e-mail.

All the state (codes, accounts, sessions) lives in the Supabase project and is
changed only by the database functions in docs/supabase_stage3.sql, which make
every limit atomic. This module does what the database should not: checks the
shape of the input, makes the codes and session tokens, hashes them, sends the
e-mail, and keeps a short in-memory cache of recently seen sessions.

What is stored, and what is not:

  * a one-time code is stored only as HMAC-SHA256(secret, identity | code)
  * a session token is stored only as HMAC-SHA256(secret, token)
  * the e-mail address is stored (it is the account), in a canonical form
  * nothing here logs a code, a token or a full address

Anti-enumeration: asking for a code answers the same way whether or not the
address already has an account, and whether or not a code was actually sent
(a resend inside the cool-down is answered identically).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from typing import Any, Dict, Optional

import config
import durable
import mailer

logger = logging.getLogger("sanatan_drishti.accounts")

SESSION_TOKEN = re.compile(r"^sdt_[A-Za-z0-9_\-]{43}$")
CODE_FORMAT = re.compile(r"^[0-9]{6}$")

_EMAIL = re.compile(
    r"^[a-z0-9._%+\-]{1,64}@"
    r"[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?)*"
    r"\.[a-z]{2,24}$"
)


class AuthInvalid(Exception):
    """The input is not an e-mail address / a six-digit code. `public` is safe to show."""

    def __init__(self, public: str):
        super().__init__(public)
        self.public = public


class AuthRejected(Exception):
    """The code did not work. `reason` is for logs and tests; the visitor sees one wording."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class AuthUnavailable(Exception):
    """Sign-in could not be completed right now (store or mail provider down)."""


# ----------------------------------------------------------------------
# Input handling
# ----------------------------------------------------------------------

def canonical_email(raw: Any) -> Optional[str]:
    """
    The one form an address is stored and compared in, or None if it is not an
    address. One mailbox must be one account, or the free allowance could be
    multiplied by typing name+1@, name+2@ ... or n.a.m.e@ at a provider that
    ignores them. So: lower case, "+tag" removed, and for Gmail the dots too.
    """

    if not isinstance(raw, str):
        return None

    value = raw.strip().lower()

    if not value or len(value) > 254 or not _EMAIL.match(value) or ".." in value:
        return None

    local, _, domain = value.partition("@")
    local = local.split("+", 1)[0]

    if domain in ("gmail.com", "googlemail.com"):
        domain = "gmail.com"
        local = local.replace(".", "")

    if not local or local.startswith(".") or local.endswith("."):
        return None

    return f"{local}@{domain}"


def delivery_address(raw: Any) -> Optional[str]:
    """Where the code is sent: the address as typed (lower case), once it is valid."""

    if canonical_email(raw) is None:
        return None
    return raw.strip().lower()


def domain_blocked(address: str) -> bool:
    return address.rpartition("@")[2] in config.BLOCKED_EMAIL_DOMAINS


# ----------------------------------------------------------------------
# Hashing
# ----------------------------------------------------------------------

def _hash(label: str, value: str) -> str:
    key = (config.SESSION_SECRET or "").encode("utf-8")
    return hmac.new(key, f"{label}|{value}".encode("utf-8"), hashlib.sha256).hexdigest()


def code_hash(kind: str, identity: str, code: str) -> str:
    return _hash("otp", f"{kind}|{identity}|{code}")


def token_hash(token: str) -> str:
    return _hash("session", token)


def ip_hash(ip: str) -> str:
    return _hash("ip", ip or "unknown")[:32]


def new_code() -> str:
    return f"{secrets.randbelow(10 ** 6):06d}"


def new_token() -> str:
    return "sdt_" + secrets.token_urlsafe(32)


# ----------------------------------------------------------------------
# Asking for a code
# ----------------------------------------------------------------------

def request_login_code(raw_email: Any, ip: str = "") -> None:
    """
    Send a code to the address. Returns None whatever happened to the address
    (sent, cool-down, hourly limit, blocked domain): the caller answers every
    case the same way. Raises AuthInvalid for something that is not an address
    and AuthUnavailable when the store or the mail provider failed.
    """

    identity = canonical_email(raw_email)

    if identity is None:
        raise AuthInvalid("Please enter a valid e-mail address.")

    if not config.accounts_are_configured():
        raise AuthUnavailable("sign-in is not switched on")

    if domain_blocked(identity):
        return                                     # answered like any other request

    code = new_code()

    try:
        issued = durable.rpc("sd_otp_issue", {
            "p_kind": "email", "p_identity": identity,
            "p_code_hash": code_hash("email", identity, code),
            "p_ttl_seconds": config.OTP_TTL_SECONDS,
            "p_resend_seconds": config.OTP_RESEND_SECONDS,
            "p_max_per_hour": config.OTP_MAX_PER_HOUR,
            "p_ip_hash": ip_hash(ip),
        })
    except durable.DurableError as error:
        logger.error("sign-in code could not be stored: %s", error)
        raise AuthUnavailable("store") from None

    if not isinstance(issued, dict) or issued.get("status") != "sent":
        return                                     # cool-down or hourly limit: nothing is sent

    try:
        mailer.send_login_code(
            delivery_address(raw_email), code, max(1, config.OTP_TTL_SECONDS // 60)
        )
    except mailer.MailError:
        # The visitor never got a code: do not count it against their allowance.
        try:
            durable.rpc("sd_otp_void", {"p_id": issued.get("id")})
        except durable.DurableError:
            pass
        raise AuthUnavailable("mail") from None


# ----------------------------------------------------------------------
# Checking a code
# ----------------------------------------------------------------------

def verify_login_code(raw_email: Any, raw_code: Any) -> Dict[str, Any]:
    """
    Returns {"token", "user_id", "is_new", "max_age"} on success. Raises
    AuthInvalid for a malformed address or code (no attempt is spent),
    AuthRejected when the code is wrong/expired/used up/the account is
    suspended, AuthUnavailable when the store failed.
    """

    identity = canonical_email(raw_email)

    if identity is None:
        raise AuthInvalid("Please enter a valid e-mail address.")

    code = raw_code.strip() if isinstance(raw_code, str) else ""

    if not CODE_FORMAT.match(code):
        raise AuthInvalid("The code is six digits.")

    if not config.accounts_are_configured():
        raise AuthUnavailable("sign-in is not switched on")

    token = new_token()
    max_age = config.SESSION_DAYS * 86400

    try:
        result = durable.rpc("sd_otp_verify", {
            "p_kind": "email", "p_identity": identity,
            "p_code_hash": code_hash("email", identity, code),
            "p_max_attempts": config.OTP_MAX_ATTEMPTS,
            "p_session_hash": token_hash(token), "p_session_seconds": max_age,
        })
    except durable.DurableError as error:
        logger.error("sign-in code could not be checked: %s", error)
        raise AuthUnavailable("store") from None

    status = result.get("status") if isinstance(result, dict) else None

    if status != "ok":
        raise AuthRejected(status if isinstance(status, str) else "unknown")

    return {"token": token, "user_id": result.get("user_id"),
            "is_new": bool(result.get("is_new")), "max_age": max_age}


# ----------------------------------------------------------------------
# Sessions
# ----------------------------------------------------------------------

_CACHE_SECONDS = 15.0
_cache: Dict[str, tuple] = {}
_cache_lock = threading.Lock()
_CACHE_MAX = 2000


def _cache_get(key: str):
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] > time.monotonic():
            return True, hit[1]
        _cache.pop(key, None)
    return False, None


def _cache_put(key: str, value) -> None:
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX:
            _cache.clear()
        _cache[key] = (time.monotonic() + _CACHE_SECONDS, value)


def reset_memory() -> None:
    """For tests."""
    with _cache_lock:
        _cache.clear()


def user_for_token(token: Any) -> Optional[Dict[str, Any]]:
    """
    The signed-in user for a session token, or None (unknown, expired, revoked,
    suspended, malformed, or the store is unreachable: a failure never signs
    anybody in). Cached for a few seconds, so a revoked session stops working
    within that time.
    """

    if not isinstance(token, str) or not SESSION_TOKEN.match(token) or not config.accounts_are_configured():
        return None

    key = token_hash(token)
    hit, value = _cache_get(key)

    if hit:
        return value

    try:
        row = durable.rpc("sd_session_get", {"p_token_hash": key})
    except durable.DurableError as error:
        logger.error("session could not be looked up: %s", error)
        return None

    user = row if isinstance(row, dict) and row.get("user_id") is not None else None
    _cache_put(key, user)
    return user


COOKIE_NAME = "sd_session"


def user_from_request(request: Any) -> Optional[Dict[str, Any]]:
    """The signed-in user for a web request (cookie only), or None."""
    try:
        return user_for_token(request.cookies.get(COOKIE_NAME))
    except Exception:                                  # a request object without cookies
        return None


def end_session(token: Any) -> None:
    """Sign out. Safe to call with anything; never raises."""

    if not isinstance(token, str) or not SESSION_TOKEN.match(token):
        return

    key = token_hash(token)

    with _cache_lock:
        _cache.pop(key, None)

    try:
        durable.rpc("sd_session_revoke", {"p_token_hash": key})
    except durable.DurableError as error:
        logger.error("session could not be revoked: %s", error)
        # Keep it out of the cache so the next lookup asks the store.


def end_all_sessions(user_id: int) -> None:
    """Used when an account is suspended."""

    reset_memory()
    try:
        durable.rpc("sd_session_revoke_user", {"p_user_id": int(user_id)})
    except durable.DurableError as error:
        logger.error("sessions could not be revoked: %s", error)
        raise AuthUnavailable("store") from None


def cleanup() -> None:
    """Remove old codes and long-expired sessions. Never raises."""
    try:
        durable.rpc("sd_auth_cleanup", {})
    except durable.DurableError as error:
        logger.warning("sign-in housekeeping failed: %s", error)


def status() -> Dict[str, Any]:
    """For /api/health: is sign-in switched on. No secrets."""
    return {"configured": config.accounts_are_configured()}
