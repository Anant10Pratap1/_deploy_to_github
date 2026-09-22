"""
Sanatan Drishti - encryption for stored credentials.

Why this exists
---------------
The admin panel lets you paste an API key for Gemini, OpenAI, or your
own model endpoint, and that key has to survive a restart. Writing it
into the database in plain text would mean that anyone who ever gets a
copy of the .db file - a backup, a support ticket, a laptop - gets every
key you have ever added.

So credentials are encrypted before they touch the database, with a key
derived from a passphrase that lives only in the environment.

The passphrase
--------------
    SD_SECRET_KEY   preferred: a dedicated secret, set once and left alone
    ADMIN_TOKEN     fallback, so the panel works with no extra setup

The fallback is a convenience with a real consequence: change
ADMIN_TOKEN and every stored credential becomes unreadable. That is not
data loss you can silently ignore, so decrypt failures are reported as
`needs_reentry` in the admin panel rather than being swallowed - you are
told which integrations to paste again.

Set SD_SECRET_KEY on a real deployment and you can rotate the admin
token freely.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
from typing import Optional

import config


logger = logging.getLogger("sanatan_drishti.vault")


class VaultLocked(RuntimeError):
    """No passphrase is configured, so nothing can be encrypted."""


class VaultKeyChanged(RuntimeError):
    """The stored value cannot be read with the current passphrase."""


# The salt is constant rather than per-row. It is not a secret and does
# not need to be: its job is to stop one precomputed table from working
# against every deployment, and a fixed application salt does that. The
# strength here comes from the passphrase, which is a 40-character
# random token, not from the salt.
_SALT = b"sanatan-drishti/credential-vault/v1"

_ITERATIONS = 200_000

_PREFIX = "sdv1:"


try:
    from cryptography.fernet import Fernet, InvalidToken
    _CRYPTO_AVAILABLE = True
except Exception:                                    # pragma: no cover
    Fernet = None                                    # type: ignore
    InvalidToken = Exception                         # type: ignore
    _CRYPTO_AVAILABLE = False


def _passphrase() -> Optional[str]:
    """
    The secret the encryption key is derived from. Never logged, never
    returned by an endpoint.
    """

    dedicated = os.getenv("SD_SECRET_KEY", "").strip()

    if dedicated:
        return dedicated

    if config.ADMIN_TOKEN:
        return config.ADMIN_TOKEN

    return None


def is_available() -> bool:
    """True when credentials can actually be stored."""
    return _CRYPTO_AVAILABLE and _passphrase() is not None


def status() -> dict:
    """
    What the admin panel shows about the vault itself. Contains no
    secret material - only whether one is present.
    """

    return {
        "available": is_available(),
        "cryptography_installed": _CRYPTO_AVAILABLE,
        "passphrase_set": _passphrase() is not None,
        "dedicated_secret": bool(os.getenv("SD_SECRET_KEY", "").strip()),
        "note": (
            "Using ADMIN_TOKEN as the encryption passphrase. Set "
            "SD_SECRET_KEY to rotate the admin token without losing "
            "stored credentials."
            if not os.getenv("SD_SECRET_KEY", "").strip()
            else "Using the dedicated SD_SECRET_KEY."
        ),
    }


def _fernet() -> "Fernet":

    if not _CRYPTO_AVAILABLE:
        raise VaultLocked(
            "The 'cryptography' package is not installed, so credentials "
            "cannot be stored securely. Run: pip install cryptography"
        )

    passphrase = _passphrase()

    if not passphrase:
        raise VaultLocked(
            "No encryption passphrase. Set SD_SECRET_KEY (preferred) or "
            "ADMIN_TOKEN before storing credentials."
        )

    derived = hashlib.pbkdf2_hmac(
        "sha256",
        passphrase.encode("utf-8"),
        _SALT,
        _ITERATIONS,
        dklen=32,
    )

    return Fernet(base64.urlsafe_b64encode(derived))


def encrypt(plaintext: str) -> str:
    """Encrypt one secret for storage. Returns an opaque string."""

    if plaintext is None:
        raise ValueError("Nothing to encrypt.")

    token = _fernet().encrypt(plaintext.encode("utf-8"))

    return _PREFIX + token.decode("ascii")


def decrypt(stored: str) -> str:
    """
    Read one stored secret back.

    Raises VaultKeyChanged when the passphrase no longer matches - which
    is the case worth reporting clearly, because the fix is to paste the
    credential again rather than to debug anything.
    """

    if not stored:
        return ""

    if not stored.startswith(_PREFIX):
        # Written before the vault existed, or hand-edited into the
        # database. Treat it as plain text so nothing breaks, but say so
        # once, because it should be re-saved through the panel.
        logger.warning("credential stored without encryption - re-save it")
        return stored

    try:
        return _fernet().decrypt(
            stored[len(_PREFIX):].encode("ascii")
        ).decode("utf-8")

    except InvalidToken as error:
        raise VaultKeyChanged(
            "This credential was encrypted with a different passphrase. "
            "If ADMIN_TOKEN was changed, set SD_SECRET_KEY to the old "
            "value or enter the credential again."
        ) from error


def mask(plaintext: str) -> str:
    """
    A recognisable, useless fragment - enough to tell two keys apart in
    the panel, not enough to be worth stealing.
    """

    if not plaintext:
        return ""

    if len(plaintext) <= 8:
        return "*" * len(plaintext)

    return f"{plaintext[:3]}...{plaintext[-4:]}"
