"""
Sanatan Drishti - password hashing and the password rules (standard library only).

A password is stored only as an scrypt hash with its own random salt:

    scrypt$<n>$<r>$<p>$<salt, base64>$<hash, base64>

scrypt (RFC 7914) is memory-hard, so guessing passwords from a stolen table costs
memory as well as time. The cost parameters are written into every hash, so they
can be raised later without breaking existing accounts (needs_rehash says when a
hash was made with weaker settings and should be replaced at the next sign-in).

Nothing here logs a password or a hash.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from typing import Any, Optional

# 2**14 x 8 x 1 = 16 MiB of memory per hash: about 50 ms on a small server.
N, R, P = 2 ** 14, 8, 1
DKLEN = 32
SALT_BYTES = 16
MAXMEM = 64 * 1024 * 1024

MIN_LENGTH = 8
MAX_LENGTH = 128

# The most common choices (and a few that are common in India). A short list on
# purpose: the length rule does most of the work; this stops the very worst.
_COMMON = frozenset("""
password password1 password123 12345678 123456789 1234567890 qwerty123 qwertyuiop
11111111 00000000 abcd1234 iloveyou admin123 welcome1 letmein1 sunshine princess
india123 bharat123 krishna123 jaishreeram om123456 sanatan123 drishti123 india@123
""".split())


class PasswordRejected(Exception):
    """The password does not meet the rules. `public` is safe to show."""

    def __init__(self, public: str):
        super().__init__(public)
        self.public = public


def check_rules(raw: Any, email: Optional[str] = None) -> str:
    """The password if it is acceptable; raises PasswordRejected otherwise."""

    if not isinstance(raw, str):
        raise PasswordRejected("Please enter a password.")
    if len(raw) < MIN_LENGTH:
        raise PasswordRejected(f"Use at least {MIN_LENGTH} characters.")
    if len(raw) > MAX_LENGTH:
        raise PasswordRejected(f"Use at most {MAX_LENGTH} characters.")
    if raw.strip() != raw:
        raise PasswordRejected("The password cannot start or end with a space.")
    if len(set(raw)) < 4:
        raise PasswordRejected("Use a password with more variety than that.")
    lowered = raw.lower()
    if lowered in _COMMON:
        raise PasswordRejected("That password is too common. Please choose another.")
    if email:
        local = email.split("@", 1)[0].lower()
        if len(local) >= 4 and local in lowered:
            raise PasswordRejected("Please do not use your e-mail address in the password.")
    return raw


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=N, r=R, p=P,
                            maxmem=MAXMEM, dklen=DKLEN)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: Any, stored: Any) -> bool:
    """True when the password matches the stored hash. Never raises."""

    if not isinstance(password, str) or not isinstance(stored, str) or len(password) > MAX_LENGTH:
        return False
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        n, r, p = int(n), int(r), int(p)
        if not (2 ** 10 <= n <= 2 ** 20 and 1 <= r <= 32 and 1 <= p <= 16):
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt), n=n, r=r, p=p,
                                maxmem=MAXMEM, dklen=len(expected))
    except Exception:
        return False
    return hmac.compare_digest(actual, expected)


def needs_rehash(stored: str) -> bool:
    try:
        scheme, n, r, p, _, _ = stored.split("$")
        return scheme != "scrypt" or (int(n), int(r), int(p)) < (N, R, P)
    except Exception:
        return True


# A fixed hash used when the address has no account, so a sign-in for an unknown address
# takes as long as one for a known address (the response time does not reveal accounts).
DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
