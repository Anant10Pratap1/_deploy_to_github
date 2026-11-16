"""
Serving HTML pages with the site's real address filled in (pure Python).

Stage 2 / Batch D. Stage 1 found canonical and Open Graph URLs pointing at
"yourdomain.com" on some pages and at the onrender.com address on others:
the generator baked in whatever PUBLIC_BASE_URL happened to be when it ran.
Pages now contain the token ``__BASE_URL__`` and the server replaces it, per
request, with the configured public address (or, if none is configured, the
address the request arrived on).

The request address comes from the Host header, which a visitor controls, so
it is validated before it is written into a page: only a plain http(s) origin
is accepted, and anything else falls back to a safe default instead of being
inserted into the markup.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Tuple

BASE_TOKEN = "__BASE_URL__"
DEFAULT_BASE = "http://localhost:8000"

_ORIGIN = re.compile(r"^https?://[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?(?::\d{1,5})?$")


def safe_base(candidate: str, fallback: str = DEFAULT_BASE) -> str:
    """The candidate origin without a trailing slash, or the fallback if it is not a plain origin."""
    value = (candidate or "").strip().rstrip("/")
    return value if _ORIGIN.match(value) else fallback


def substitute(text: str, base: str) -> str:
    return text.replace(BASE_TOKEN, safe_base(base))


class PageCache:
    """Reads page files and substitutes the base address; re-reads when a file changes."""

    MAX_ENTRIES = 64

    def __init__(self) -> None:
        self._items: Dict[Tuple[str, int, int, str], str] = {}

    def render(self, path: Path, base: str) -> str:
        stat = path.stat()
        base = safe_base(base)
        key = (str(path), stat.st_mtime_ns, stat.st_size, base)
        hit = self._items.get(key)
        if hit is not None:
            return hit
        text = substitute(path.read_text(encoding="utf-8"), base)
        if len(self._items) >= self.MAX_ENTRIES:
            self._items.clear()          # bounded: a stream of odd Host headers cannot grow it
        self._items[key] = text
        return text
