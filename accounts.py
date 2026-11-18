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
import passwords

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
# E-mail and password (pre-Stage-5)
# ----------------------------------------------------------------------
#
# Sign-up creates the account and signs it in at once. When e-mail verification is required
# (config.email_verification_required) the account is created UNVERIFIED and a six-digit code
# is e-mailed; generating reports waits until the code is confirmed. When it is off (no mail
# provider yet - the custom domain is deferred) the account works immediately, and the number of
# accounts one network can create per day is limited instead.
#
# Anti-enumeration: a wrong password and an unknown address get the same answer, and take the
# same time (an unknown address is checked against a dummy hash).


class AuthExists(Exception):
    """Sign-up for an address that already has an account."""


def _open_session_values():
    token = new_token()
    return token, token_hash(token), config.SESSION_DAYS * 86400


def signup_with_password(raw_email: Any, raw_password: Any, ip: str = "") -> Dict[str, Any]:
    """
    Returns {"token", "user_id", "max_age", "verified", "code_sent"}. Raises AuthInvalid (bad
    address), passwords.PasswordRejected (weak password), AuthExists, AuthRejected("ip_limited"),
    AuthUnavailable.
    """

    identity = canonical_email(raw_email)
    if identity is None:
        raise AuthInvalid("Please enter a valid e-mail address.")
    if domain_blocked(identity):
        raise AuthInvalid("Please use a permanent e-mail address.")
    password = passwords.check_rules(raw_password, identity)

    if not config.accounts_are_configured():
        raise AuthUnavailable("sign-in is not switched on")

    verified = not config.email_verification_required()
    token, session_hash, max_age = _open_session_values()

    try:
        result = durable.rpc("sd_password_signup", {
            "p_identity": identity, "p_password_hash": passwords.hash_password(password),
            "p_session_hash": session_hash, "p_session_seconds": max_age,
            "p_ip_hash": ip_hash(ip), "p_ip_daily_limit": config.SIGNUPS_PER_NETWORK_DAY,
            "p_verified": verified,
        })
    except durable.DurableError as error:
        logger.error("account could not be created: %s", error)
        raise AuthUnavailable("store") from None

    status = result.get("status") if isinstance(result, dict) else None
    if status == "exists":
        raise AuthExists()
    if status == "ip_limited":
        raise AuthRejected("ip_limited")
    if status != "ok":
        raise AuthUnavailable("reply")

    code_sent = False
    if not verified:
        try:
            send_verification_code(raw_email, ip)
            code_sent = True
        except AuthUnavailable:
            logger.warning("account created but the confirmation code could not be sent")

    return {"token": token, "user_id": result.get("user_id"), "max_age": max_age,
            "verified": verified, "code_sent": code_sent}


def login_with_password(raw_email: Any, raw_password: Any) -> Dict[str, Any]:
    """Returns {"token", "user_id", "max_age"}. Raises AuthInvalid, AuthRejected("bad"|"locked"|
    "suspended"|"no_password"), AuthUnavailable."""

    identity = canonical_email(raw_email)
    if identity is None:
        raise AuthInvalid("Please enter a valid e-mail address.")
    if not isinstance(raw_password, str) or not raw_password:
        raise AuthInvalid("Please enter your password.")
    if not config.accounts_are_configured():
        raise AuthUnavailable("sign-in is not switched on")

    try:
        begin = durable.rpc("sd_password_begin", {"p_identity": identity})
    except durable.DurableError as error:
        logger.error("sign-in could not be checked: %s", error)
        raise AuthUnavailable("store") from None

    status = begin.get("status") if isinstance(begin, dict) else None
    if status == "locked":
        raise AuthRejected("locked")
    if status == "suspended":
        raise AuthRejected("suspended")

    stored = begin.get("password_hash") if status == "ok" else passwords.DUMMY_HASH
    ok = passwords.verify_password(raw_password, stored) and status == "ok"

    if status in ("none", "no_password"):
        # Same work and the same failure counting as a wrong password for a real account.
        user_id = None
    else:
        user_id = begin.get("user_id")

    token, session_hash, max_age = _open_session_values()
    try:
        finish = durable.rpc("sd_password_finish", {
            "p_identity": identity, "p_user_id": user_id, "p_ok": bool(ok and user_id is not None),
            "p_session_hash": session_hash, "p_session_seconds": max_age,
            "p_max_failures": config.LOGIN_MAX_FAILURES, "p_lock_seconds": config.LOGIN_LOCK_SECONDS,
        })
    except durable.DurableError as error:
        logger.error("sign-in could not be recorded: %s", error)
        raise AuthUnavailable("store") from None

    outcome = finish.get("status") if isinstance(finish, dict) else None
    if outcome == "ok":
        if passwords.needs_rehash(stored):
            try:
                durable.rpc("sd_password_set", {"p_user_id": int(user_id),
                                                "p_password_hash": passwords.hash_password(raw_password),
                                                "p_keep_session_hash": None, "p_revoke_others": False})
            except durable.DurableError:
                pass
        return {"token": token, "user_id": user_id, "max_age": max_age}
    if outcome == "locked":
        raise AuthRejected("locked")
    if status == "no_password":
        raise AuthRejected("no_password")
    raise AuthRejected("bad")


def _issue_code(raw_email: Any, ip: str, purpose: str) -> None:
    identity = canonical_email(raw_email)
    if identity is None:
        raise AuthInvalid("Please enter a valid e-mail address.")
    if not config.mail_is_configured():
        raise AuthUnavailable("mail")
    if not config.accounts_are_configured():
        raise AuthUnavailable("sign-in is not switched on")
    if domain_blocked(identity):
        return
    code = new_code()
    try:
        issued = durable.rpc("sd_otp_issue", {
            "p_kind": "email", "p_identity": identity,
            "p_code_hash": code_hash("email", identity, code),
            "p_ttl_seconds": config.OTP_TTL_SECONDS, "p_resend_seconds": config.OTP_RESEND_SECONDS,
            "p_max_per_hour": config.OTP_MAX_PER_HOUR, "p_ip_hash": ip_hash(ip),
        })
    except durable.DurableError as error:
        logger.error("a code could not be stored: %s", error)
        raise AuthUnavailable("store") from None
    if not isinstance(issued, dict) or issued.get("status") != "sent":
        return
    try:
        mailer.send_code(delivery_address(raw_email), code, max(1, config.OTP_TTL_SECONDS // 60), purpose)
    except mailer.MailError:
        try:
            durable.rpc("sd_otp_void", {"p_id": issued.get("id")})
        except durable.DurableError:
            pass
        raise AuthUnavailable("mail") from None


def send_verification_code(raw_email: Any, ip: str = "") -> None:
    _issue_code(raw_email, ip, "verify")


def request_password_reset(raw_email: Any, ip: str = "") -> None:
    """E-mails a reset code if the address has an account (answered the same way either way).
    Raises AuthUnavailable("mail") while no mail provider is set up."""
    identity = canonical_email(raw_email)
    if identity is None:
        raise AuthInvalid("Please enter a valid e-mail address.")
    if not config.mail_is_configured():
        raise AuthUnavailable("mail")
    try:
        begin = durable.rpc("sd_password_begin", {"p_identity": identity})
    except durable.DurableError as error:
        logger.error("password reset could not be checked: %s", error)
        raise AuthUnavailable("store") from None
    if isinstance(begin, dict) and begin.get("status") in ("ok", "no_password", "locked"):
        _issue_code(raw_email, ip, "reset")


def _check_code(identity: str, code: str, session_hash: str, max_age: int) -> Dict[str, Any]:
    try:
        result = durable.rpc("sd_otp_verify", {
            "p_kind": "email", "p_identity": identity,
            "p_code_hash": code_hash("email", identity, code),
            "p_max_attempts": config.OTP_MAX_ATTEMPTS,
            "p_session_hash": session_hash, "p_session_seconds": max_age,
        })
    except durable.DurableError as error:
        logger.error("a code could not be checked: %s", error)
        raise AuthUnavailable("store") from None
    status = result.get("status") if isinstance(result, dict) else None
    if status != "ok":
        raise AuthRejected(status if isinstance(status, str) else "unknown")
    return result


def confirm_email(user: Dict[str, Any], raw_code: Any) -> None:
    """The signed-in account confirms its address with the e-mailed code."""
    identity = canonical_email(user.get("email"))
    code = raw_code.strip() if isinstance(raw_code, str) else ""
    if identity is None or not CODE_FORMAT.match(code):
        raise AuthInvalid("The code is six digits.")
    _, session_hash, _ = _open_session_values()
    result = _check_code(identity, code, session_hash, 60)       # a one-minute session nobody holds
    if int(result.get("user_id")) != int(user["user_id"]):
        raise AuthRejected("bad")
    try:
        durable.rpc("sd_email_mark_verified", {"p_user_id": int(user["user_id"])})
    except durable.DurableError as error:
        raise AuthUnavailable("store") from error
    forget_account(user["user_id"])


def reset_password(raw_email: Any, raw_code: Any, raw_password: Any) -> Dict[str, Any]:
    """Set a new password with an e-mailed reset code. Signs every other session out and returns
    a new signed-in session {"token", "user_id", "max_age"}."""
    identity = canonical_email(raw_email)
    code = raw_code.strip() if isinstance(raw_code, str) else ""
    if identity is None:
        raise AuthInvalid("Please enter a valid e-mail address.")
    if not CODE_FORMAT.match(code):
        raise AuthInvalid("The code is six digits.")
    password = passwords.check_rules(raw_password, identity)
    token, session_hash, max_age = _open_session_values()
    result = _check_code(identity, code, session_hash, max_age)
    user_id = int(result["user_id"])
    try:
        durable.rpc("sd_password_set", {"p_user_id": user_id, "p_password_hash": passwords.hash_password(password),
                                        "p_keep_session_hash": session_hash, "p_revoke_others": True})
        durable.rpc("sd_email_mark_verified", {"p_user_id": user_id})   # the code proved the address
    except durable.DurableError as error:
        raise AuthUnavailable("store") from error
    reset_memory()
    return {"token": token, "user_id": user_id, "max_age": max_age}


def change_password(user: Dict[str, Any], current_token: str, raw_old: Any, raw_new: Any) -> None:
    """Change the password of the signed-in account. Other sessions are signed out."""
    identity = canonical_email(user.get("email"))
    if identity is None:
        raise AuthInvalid("This account has no e-mail address.")
    password = passwords.check_rules(raw_new, identity)
    try:
        begin = durable.rpc("sd_password_begin", {"p_identity": identity})
    except durable.DurableError as error:
        raise AuthUnavailable("store") from error
    status = begin.get("status") if isinstance(begin, dict) else None
    if status == "ok" and not passwords.verify_password(raw_old, begin.get("password_hash")):
        raise AuthRejected("bad")
    if status not in ("ok", "no_password"):
        raise AuthRejected(status or "unknown")
    try:
        durable.rpc("sd_password_set", {"p_user_id": int(user["user_id"]),
                                        "p_password_hash": passwords.hash_password(password),
                                        "p_keep_session_hash": token_hash(current_token) if current_token else None,
                                        "p_revoke_others": True})
    except durable.DurableError as error:
        raise AuthUnavailable("store") from error
    reset_memory()


_INFO_SECONDS = 30.0
_info: Dict[int, tuple] = {}


def account_info(user_id: int) -> Optional[Dict[str, Any]]:
    """{"email_verified", "has_password", "profile", "preferences", ...} for an account, cached briefly.
    None when the store cannot be reached."""
    key = int(user_id)
    with _cache_lock:
        hit = _info.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    try:
        info = durable.rpc("sd_account_info", {"p_user_id": key})
    except durable.DurableError as error:
        logger.error("account details could not be read: %s", error)
        return None
    if not isinstance(info, dict):
        return None
    with _cache_lock:
        if len(_info) > _CACHE_MAX:
            _info.clear()
        _info[key] = (time.monotonic() + _INFO_SECONDS, info)
    return info


def forget_account(user_id: int) -> None:
    with _cache_lock:
        _info.pop(int(user_id), None)


def save_profile(user_id: int, fields: Dict[str, Any], preferences: Optional[Dict[str, Any]] = None) -> None:
    def text(name, limit):
        value = fields.get(name)
        return value.strip()[:limit] if isinstance(value, str) and value.strip() else None
    try:
        durable.rpc("sd_profile_set", {
            "p_user_id": int(user_id), "p_full_name": text("full_name", 80),
            "p_birth_date": text("birth_date", 20), "p_birth_time": text("birth_time", 20),
            "p_birth_place": text("birth_place", 120), "p_language": text("language", 16),
            "p_preferences": preferences if isinstance(preferences, dict) else None,
        })
    except durable.DurableError as error:
        raise AuthUnavailable("store") from error
    forget_account(user_id)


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
        _info.clear()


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
