"""
Security response headers and Content-Security-Policy (Stage 2, Batch A).

Pure Python (no FastAPI import) so it can be unit-tested anywhere.

Why hashes and not 'unsafe-inline':
  The site's pages carry a few small inline <script> blocks. Allowing
  'unsafe-inline' would let ANY injected script run, which defeats the
  point of a CSP. Instead each inline script the site itself ships is
  allow-listed by its SHA-256, computed from the files on disk at
  start-up. A script an attacker manages to inject has a different hash
  and is refused by the browser, even if the HTML sanitizer were ever
  bypassed. There are no inline event handlers (onclick=...) in the
  pages, and the CSP forbids them.

JSON-LD blocks (<script type="application/ld+json">) are data, not code,
and are not governed by script-src.
"""
from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import Dict, Iterable, List

_SCRIPT_RE = re.compile(
    r"<script\b([^>]*)>(.*?)</script\s*>", re.I | re.S)
_SRC_RE = re.compile(r"\bsrc\s*=", re.I)
_TYPE_RE = re.compile(r"""\btype\s*=\s*["']?([^"'\s>]+)""", re.I)

_EXECUTABLE_TYPES = {"", "text/javascript", "application/javascript", "module"}


def script_hash(body: str) -> str:
    digest = hashlib.sha256(body.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


def inline_script_hashes(html: str) -> List[str]:
    """CSP source expressions for every executable inline script."""
    out: List[str] = []
    for attrs, body in _SCRIPT_RE.findall(html):
        if _SRC_RE.search(attrs):
            continue                                  # external, covered by 'self'
        m = _TYPE_RE.search(attrs)
        kind = (m.group(1).lower() if m else "")
        if kind not in _EXECUTABLE_TYPES:
            continue                                  # JSON-LD etc: data
        if not body.strip():
            continue
        h = script_hash(body)
        if h not in out:
            out.append(h)
    return out


def collect_hashes(web_dir: Path) -> List[str]:
    hashes: List[str] = []
    if web_dir and Path(web_dir).is_dir():
        for path in sorted(Path(web_dir).glob("*.html")):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            for h in inline_script_hashes(text):
                if h not in hashes:
                    hashes.append(h)
    return hashes


def build_csp(script_hashes: Iterable[str] = ()) -> str:
    scripts = " ".join(["'self'", *script_hashes])
    directives = [
        "default-src 'self'",
        f"script-src {scripts}",
        "script-src-attr 'none'",             # no onclick= style handlers, ever
        "style-src 'self' 'unsafe-inline'",   # style attributes are used; styles cannot run code
        "img-src 'self' data:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        # The "Pay" button posts to Razorpay's hosted checkout (see passes.py).
        "form-action 'self' https://api.razorpay.com",
        "frame-ancestors 'none'",
    ]
    return "; ".join(directives)


# For JSON / plain responses: nothing may load or run at all.
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"

BASE_HEADERS: Dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}

HSTS = "max-age=31536000; includeSubDomains"


def headers_for(content_type: str, *, page_csp: str, public: bool,
                path: str = "") -> Dict[str, str]:
    """Headers to add to one response."""
    h = dict(BASE_HEADERS)
    ctype = (content_type or "").lower()
    if ctype.startswith("text/html"):
        h["Content-Security-Policy"] = page_csp
    else:
        h["Content-Security-Policy"] = API_CSP
    if public:
        h["Strict-Transport-Security"] = HSTS
    if path.startswith("/static/"):
        # The site's own scripts and styles change with every release. "no-cache" lets a
        # browser keep a copy but check it (ETag) before using it, so a visitor never runs
        # a page against an old script that lacks what the new page calls.
        h["Cache-Control"] = "no-cache"
    return h
