"""
Sanatan Drishti - a small Razorpay client (orders, payments, signature check).

Standard library only. The key id and secret are read from config.py, are sent
only as HTTP Basic credentials to api.razorpay.com, and never appear in a log
line, an exception message or a response.

What it does for the pay-first flow:

  create_order        one order per purchase, amount fixed by the server
  fetch_order         status, amount paid and our notes (used / removed marks)
  set_order_notes     writes those marks back onto the order, so Razorpay - not
                      a database of ours - is the record
  order_payments      the customer's e-mail / phone, fetched only when the
                      admin asks to see them
  list_orders / list_payments   the admin's "who paid" view
  verify_signature    the check that a payment really came from Razorpay

Ids are validated against a strict pattern before they are put in a URL.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

import config

logger = logging.getLogger("sanatan_drishti.razorpay")

API_BASE = "https://api.razorpay.com/v1"
TIMEOUT_SECONDS = 10.0

ORDER_ID = re.compile(r"^order_[A-Za-z0-9]{8,32}$")
PAYMENT_ID = re.compile(r"^pay_[A-Za-z0-9]{8,32}$")
SIGNATURE = re.compile(r"^[0-9a-f]{64}$")


class RazorpayError(Exception):
    """Razorpay could not do what was asked. Never contains a credential."""


def valid_order_id(value: Any) -> bool:
    return isinstance(value, str) and bool(ORDER_ID.match(value))


def valid_payment_id(value: Any) -> bool:
    return isinstance(value, str) and bool(PAYMENT_ID.match(value))


def verify_signature(order_id: str, payment_id: str, signature: str,
                     secret: Optional[str] = None) -> bool:
    """
    Razorpay signs a completed checkout as HMAC-SHA256(order_id + "|" + payment_id)
    with the account's key secret. Compared in constant time. False for anything
    malformed - it never raises.
    """

    secret = secret if secret is not None else config.RAZORPAY_KEY_SECRET

    if not (secret and valid_order_id(order_id) and valid_payment_id(payment_id)
            and isinstance(signature, str) and SIGNATURE.match(signature)):
        return False

    expected = hmac.new(
        secret.encode("utf-8"), f"{order_id}|{payment_id}".encode("utf-8"), hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(expected, signature)


def _auth_header() -> str:
    pair = f"{config.RAZORPAY_KEY_ID}:{config.RAZORPAY_KEY_SECRET}".encode("utf-8")
    return "Basic " + base64.b64encode(pair).decode("ascii")


def _request(method: str, path: str, query: Optional[Dict[str, Any]] = None,
             body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:

    if not (config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET):
        raise RazorpayError("payments are not configured")

    url = API_BASE + path + ("?" + urllib.parse.urlencode(query) if query else "")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        url, data=data, method=method,
        headers={
            "Authorization": _auth_header(),
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "sanatan-drishti/razorpay",
        },
    )

    # Only reads are repeated: repeating a POST could create two orders.
    attempts = 2 if method == "GET" else 1
    last: Optional[RazorpayError] = None

    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                raw = response.read()
                parsed = json.loads(raw.decode("utf-8")) if raw else {}
                if not isinstance(parsed, dict):
                    raise RazorpayError(f"{method} {path.split('/')[1]}: unexpected reply")
                return parsed

        except urllib.error.HTTPError as error:
            code = error.code
            error.close()
            if code < 500:
                raise RazorpayError(f"{method} {path.split('/')[1]} refused: HTTP {code}") from None
            last = RazorpayError(f"{method} {path.split('/')[1]} failed: HTTP {code}")

        except RazorpayError:
            raise

        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            last = RazorpayError(f"{method} {path.split('/')[1]} unreachable: {type(error).__name__}")

        if attempt + 1 < attempts:
            time.sleep(0.4)

    raise last or RazorpayError("request failed")


# ----------------------------------------------------------------------
# Operations
# ----------------------------------------------------------------------

def create_order(amount_paise: int, receipt: str, notes: Dict[str, str]) -> Dict[str, Any]:
    order = _request("POST", "/orders", body={
        "amount": int(amount_paise), "currency": "INR",
        "receipt": receipt[:40], "notes": notes,
    })
    if not valid_order_id(order.get("id")):
        raise RazorpayError("POST orders: no order id came back")
    return order


def fetch_order(order_id: str) -> Dict[str, Any]:
    if not valid_order_id(order_id):
        raise RazorpayError("bad order id")
    return _request("GET", f"/orders/{order_id}")


def set_order_notes(order_id: str, notes: Dict[str, str]) -> Dict[str, Any]:
    """Send the COMPLETE notes (Razorpay's docs do not say whether a PATCH merges or
    replaces, so the caller always sends everything it wants to keep)."""
    if not valid_order_id(order_id):
        raise RazorpayError("bad order id")
    return _request("PATCH", f"/orders/{order_id}", body={"notes": notes})


def order_payments(order_id: str) -> List[Dict[str, Any]]:
    if not valid_order_id(order_id):
        raise RazorpayError("bad order id")
    reply = _request("GET", f"/orders/{order_id}/payments")
    items = reply.get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def list_orders(count: int = 100, skip: int = 0) -> List[Dict[str, Any]]:
    reply = _request("GET", "/orders", query={"count": max(1, min(int(count), 100)),
                                              "skip": max(0, int(skip))})
    items = reply.get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def list_payments(count: int = 100, skip: int = 0) -> List[Dict[str, Any]]:
    reply = _request("GET", "/payments", query={"count": max(1, min(int(count), 100)),
                                                "skip": max(0, int(skip))})
    items = reply.get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []
