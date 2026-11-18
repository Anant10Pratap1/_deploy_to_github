"""
Sanatan Drishti - sends sign-in, confirmation and password-reset codes by e-mail (Resend or Brevo).

Standard library only. The API key is read from config.py, is sent only as a
bearer token to api.resend.com, and never appears in a log line, an exception
message or a response. The e-mail address is never logged in full, and the
code is never logged at all.

One request, never repeated: a retry after a timeout could send two codes.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Optional

import config

logger = logging.getLogger("sanatan_drishti.mailer")

RESEND_URL = "https://api.resend.com/emails"
TIMEOUT_SECONDS = 10.0


class MailError(Exception):
    """The mail provider did not accept the message. Never contains the key or the address."""


def masked(address: str) -> str:
    """a***@example.com - safe to put in a log line."""
    local, _, domain = (address or "").partition("@")
    return (local[:1] + "***@" + domain) if local and domain else "***"


BREVO_URL = "https://api.brevo.com/v3/smtp/email"

# What each kind of code is for, in the words the e-mail uses.
PURPOSES = {
    "login": ("Your Sanatan Drishti sign-in code", "Your sign-in code is"),
    "verify": ("Confirm your Sanatan Drishti e-mail address", "Your confirmation code is"),
    "reset": ("Reset your Sanatan Drishti password", "Your password reset code is"),
}


def _sender():
    """(display name, address) from SD_MAIL_FROM: 'Sanatan Drishti <login@x.com>' or 'login@x.com'."""
    raw = config.MAIL_FROM or ""
    if "<" in raw and raw.endswith(">"):
        name, _, address = raw[:-1].partition("<")
        return name.strip().strip('"') or "Sanatan Drishti", address.strip()
    return "Sanatan Drishti", raw.strip()


def _post(url: str, body: dict, headers: dict, to_address: str) -> None:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "User-Agent": "sanatan-drishti/mailer", **headers},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            response.read()
    except urllib.error.HTTPError as error:
        status = error.code
        error.close()
        logger.warning("mail provider refused a message to %s: HTTP %s", masked(to_address), status)
        raise MailError(f"mail provider refused the message: HTTP {status}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        logger.warning("mail provider unreachable for %s: %s", masked(to_address), type(error).__name__)
        raise MailError(f"mail provider unreachable: {type(error).__name__}") from None


def send(to_address: str, subject: str, text: str, html: str) -> None:
    """Deliver one message through whichever provider is configured (Resend first, then Brevo).
    One request, never repeated. Raises MailError on any failure."""

    if not config.mail_is_configured():
        raise MailError("mail is not configured")

    if config.RESEND_API_KEY:
        _post(RESEND_URL, {"from": config.MAIL_FROM, "to": [to_address], "subject": subject,
                           "text": text, "html": html},
              {"Authorization": "Bearer " + config.RESEND_API_KEY}, to_address)
    else:
        name, address = _sender()
        _post(BREVO_URL, {"sender": {"name": name, "email": address}, "to": [{"email": to_address}],
                          "subject": subject, "textContent": text, "htmlContent": html},
              {"api-key": config.BREVO_API_KEY}, to_address)


def send_code(to_address: str, code: str, minutes: int, purpose: str = "login") -> None:
    """Deliver a six-digit code (sign-in, address confirmation or password reset)."""

    subject, lead = PURPOSES.get(purpose, PURPOSES["login"])
    text = (
        f"{lead} {code}\n\n"
        f"It works for {minutes} minutes and can be used once.\n"
        "If you did not ask for it, you can ignore this message.\n\n"
        "Sanatan Drishti"
    )
    html = (
        '<div style="font-family:Georgia,serif;max-width:420px;margin:auto;padding:24px;'
        'color:#2a1f14">'
        f'<p style="margin:0 0 12px">{lead}</p>'
        f'<p style="font-size:32px;letter-spacing:6px;margin:0 0 16px"><strong>{code}</strong></p>'
        f'<p style="margin:0 0 8px">It works for {minutes} minutes and can be used once.</p>'
        '<p style="margin:0;color:#6b5a48;font-size:13px">If you did not ask for it, '
        "you can ignore this message.</p></div>"
    )
    send(to_address, subject, text, html)
    logger.info("%s code sent to %s", purpose, masked(to_address))


def send_login_code(to_address: str, code: str, minutes: int, url: Optional[str] = None) -> None:
    """Deliver one sign-in code. Raises MailError on any failure."""
    send_code(to_address, code, minutes, "login")
