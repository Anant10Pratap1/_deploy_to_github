"""
Sanatan Drishti - sends the sign-in code by e-mail (Resend).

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


def send_login_code(to_address: str, code: str, minutes: int, url: Optional[str] = None) -> None:
    """Deliver one sign-in code. Raises MailError on any failure."""

    if not (config.RESEND_API_KEY and config.MAIL_FROM):
        raise MailError("mail is not configured")

    subject = "Your Sanatan Drishti sign-in code"
    text = (
        f"Your sign-in code is {code}\n\n"
        f"It works for {minutes} minutes and can be used once.\n"
        "If you did not ask for it, you can ignore this message; nobody can "
        "sign in without the code.\n\n"
        "Sanatan Drishti"
    )
    html = (
        '<div style="font-family:Georgia,serif;max-width:420px;margin:auto;padding:24px;'
        'color:#2a1f14">'
        '<p style="margin:0 0 12px">Your Sanatan Drishti sign-in code:</p>'
        f'<p style="font-size:32px;letter-spacing:6px;margin:0 0 16px"><strong>{code}</strong></p>'
        f'<p style="margin:0 0 8px">It works for {minutes} minutes and can be used once.</p>'
        '<p style="margin:0;color:#6b5a48;font-size:13px">If you did not ask for it, '
        "ignore this message; nobody can sign in without the code.</p></div>"
    )

    body = json.dumps({
        "from": config.MAIL_FROM, "to": [to_address],
        "subject": subject, "text": text, "html": html,
    }).encode("utf-8")

    request = urllib.request.Request(
        RESEND_URL, data=body, method="POST",
        headers={
            "Authorization": "Bearer " + config.RESEND_API_KEY,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "sanatan-drishti/mailer",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            response.read()
        logger.info("sign-in code sent to %s", masked(to_address))

    except urllib.error.HTTPError as error:
        status = error.code
        error.close()
        logger.warning("mail provider refused a message to %s: HTTP %s", masked(to_address), status)
        raise MailError(f"mail provider refused the message: HTTP {status}") from None

    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        logger.warning("mail provider unreachable for %s: %s", masked(to_address), type(error).__name__)
        raise MailError(f"mail provider unreachable: {type(error).__name__}") from None
