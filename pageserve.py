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

import hashlib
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


# Module 15 root cause ("SD.formatDetail is not a function"): a browser kept an OLD copy of
# /static/app.js (cached before the site sent "Cache-Control: no-cache") and ran the NEW
# page against it; the new page calls a helper the old script does not have. Every page now
# names its scripts and styles with a fingerprint of their current content
# (/static/app.js?v=3f2a91c0), so a changed file has a new address that no cache can hold.
_ASSET = re.compile(r'(\b(?:src|href)=")/static/([A-Za-z0-9_\-]+\.(?:js|css))(")')


class AssetVersions:
    """Content fingerprints of the files in /static, re-read when a file changes."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._items: Dict[str, Tuple[int, int, str]] = {}

    def version(self, name: str) -> str | None:
        path = self.directory / name
        try:
            stat = path.stat()
        except OSError:
            return None
        hit = self._items.get(name)
        if hit and hit[0] == stat.st_mtime_ns and hit[1] == stat.st_size:
            return hit[2]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:10]
        self._items[name] = (stat.st_mtime_ns, stat.st_size, digest)
        return digest

    def stamp(self, html: str) -> str:
        def repl(match: "re.Match[str]") -> str:
            digest = self.version(match.group(2))
            if not digest:
                return match.group(0)
            return f"{match.group(1)}/static/{match.group(2)}?v={digest}{match.group(3)}"
        return _ASSET.sub(repl, html)


class PageCache:
    """Reads page files and substitutes the base address; re-reads when a file changes."""

    MAX_ENTRIES = 64

    def __init__(self) -> None:
        self._items: Dict[tuple, str] = {}
        self._assets: Dict[str, AssetVersions] = {}
        self._raws: Dict[str, Tuple[int, int, str]] = {}

    def _raw(self, path: Path, stat) -> str:
        hit = self._raws.get(str(path))
        if hit and hit[0] == stat.st_mtime_ns and hit[1] == stat.st_size:
            return hit[2]
        text = path.read_text(encoding="utf-8")
        self._raws[str(path)] = (stat.st_mtime_ns, stat.st_size, text)
        return text

    def render(self, path: Path, base: str) -> str:
        stat = path.stat()
        base = safe_base(base)
        assets = self._assets.setdefault(str(path.parent), AssetVersions(path.parent))
        stamp = tuple(assets.version(n) for n in sorted(set(m.group(2) for m in _ASSET.finditer(
            self._raw(path, stat)))))
        key = (str(path), stat.st_mtime_ns, stat.st_size, base, stamp)
        hit = self._items.get(key)
        if hit is not None:
            return hit
        text = assets.stamp(substitute(self._raw(path, stat), base))
        if len(self._items) >= self.MAX_ENTRIES:
            self._items.clear()          # bounded: a stream of odd Host headers cannot grow it
        self._items[key] = text
        return text
