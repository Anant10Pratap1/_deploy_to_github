"""
Sanatan Drishti - who is really calling?

Pure functions (no web framework import) so the identity rules can be
unit-tested exactly as they run in production. `deps.py` adapts them to
FastAPI's Request.

Stage 1 finding C1: uvicorn's --proxy-headers took the LEFTMOST
X-Forwarded-For entry, which the visitor writes. A fresh value per
request gave a fresh identity (quota bypass), and "127.0.0.1" gave the
unmetered local-development plan. These functions replace that.

A "request-like" object needs only:
    .client.host   (str | None-able client)
    .headers.get(name, default)   (case-insensitive, as Starlette's is)
"""

from __future__ import annotations

import ipaddress
from typing import Any

import config

FORWARDING_HEADERS = (
    "x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip",
    "true-client-ip", "x-forwarded-host",
)

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _peer(request: Any) -> str:
    client = getattr(request, "client", None)
    return client.host if client else "unknown"


def client_ip(request: Any, hops: int | None = None) -> str:
    """
    The visitor's address, resistant to X-Forwarded-For forgery.

    request.client.host is the real socket peer (the reverse proxy, on a
    host like Render). With N trusted proxies we read the Nth entry from
    the RIGHT of X-Forwarded-For: the entries on the right were appended
    by our own proxies, anything the visitor prepends sits on the left
    and is ignored.

    Fail-safe: a missing, short or non-IP header falls back to the socket
    peer, which at worst makes visitors share an identity (stricter
    limits) and never lets one forge another.
    """
    n = config.TRUSTED_PROXY_HOPS if hops is None else hops
    peer = _peer(request)
    if n <= 0:
        return peer
    raw = request.headers.get("x-forwarded-for", "") or ""
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) < n:
        return peer
    candidate = parts[-n]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return peer


def client_id(request: Any, hops: int | None = None) -> str:
    return f"anon:{client_ip(request, hops)}"


def is_local_dev_request(request: Any, public: bool | None = None) -> bool:
    """
    True only for a request that (a) is not on a public deployment,
    (b) carries no forwarding header of any kind, and (c) comes from
    this same machine.

    (b) matters because a request that went through a proxy always has
    forwarding headers, so a "127.0.0.1" that came with them is a proxy
    address or a forgery, never the developer's own browser.
    """
    is_public = config.is_public_deployment() if public is None else public
    if is_public:
        return False
    for header in FORWARDING_HEADERS:
        if request.headers.get(header):
            return False
    return _peer(request) in LOCAL_HOSTS
