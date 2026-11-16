"""
Outbound-URL safety (Stage 2, Batch A: server-side request forgery).

The control panel lets an administrator point the agent at an HTTP service
(`http_endpoint`) or a model gateway (`openai_compatible`). The agent - and so
indirectly any visitor who can steer it by prompt injection - then makes
requests to that address from inside the server's network. Without a guard,
a mistyped, phished or compromised configuration can aim those requests at
the cloud metadata service (169.254.169.254), the loopback interface, or
other services on the private network.

Policy
------
* Only http / https. No credentials in the URL. A host name is required.
* Link-local (incl. cloud metadata), multicast, reserved, unspecified and
  'this network' addresses are ALWAYS refused.
* Loopback and private ranges (10/8, 172.16/12, 192.168/16, fc00::/7, CGNAT)
  are refused on a public deployment, because there the only legitimate
  target is another public service. On a developer's own machine they are
  allowed, since pointing at a local Ollama/vLLM is a supported use.
  SD_ALLOW_PRIVATE_ENDPOINTS=1 overrides this deliberately.
* A public deployment requires https (SD_ALLOW_HTTP_ENDPOINTS=1 overrides).
* EVERY address the name resolves to must pass, not just the first, and the
  check handles IPv4-mapped IPv6 and the decimal/hex/octal spellings of
  127.0.0.1 because it judges the resolved address, not the text.

Known limit: a name can change its answer between this check and the
connection (DNS rebinding). Redirects are disabled by the callers so a
checked URL cannot bounce to an unchecked one; closing the rebinding window
fully needs connecting to the vetted IP, which is listed as a follow-up.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
from typing import Callable, Iterable, List
from urllib.parse import urlsplit

import config


class UnsafeURL(ValueError):
    """Raised when an outbound URL fails the policy. The message is safe to show an admin."""


_ALWAYS_BLOCKED_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
_BLOCKED_SUFFIXES = (".localhost", ".internal", ".local", ".localdomain", ".lan", ".home.arpa")

_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_NUMERIC_LABEL = re.compile(r"^(?:0x[0-9a-f]+|[0-9]+)$", re.I)


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


# Cloud metadata endpoints that sit outside link-local: never reachable.
_METADATA_NETS = tuple(ipaddress.ip_network(n) for n in (
    "169.254.169.254/32",     # AWS / GCP / Azure / most clouds
    "169.254.170.2/32",       # AWS ECS task credentials
    "fd00:ec2::254/128",      # AWS IPv6 metadata
    "100.100.100.200/32",     # Alibaba Cloud (inside CGNAT space)
    "192.0.0.192/32",         # Oracle Cloud
))


def _classify(ip: ipaddress._BaseAddress) -> str:
    """'ok' | 'private' | 'blocked'."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _classify(ip.ipv4_mapped)
        if ip.sixtofour is not None:
            return _classify(ip.sixtofour)
        if ip.teredo is not None:
            return "blocked"
    if any(ip in net for net in _METADATA_NETS if net.version == ip.version):
        return "blocked"
    if ip.is_unspecified:
        return "blocked"
    # Loopback is judged before 'reserved': Python reports ::1 as reserved
    # (it lies inside ::/8), but it is simply loopback.
    if ip.is_loopback:
        return "private"
    if ip.is_link_local or ip.is_multicast or ip.is_reserved:
        return "blocked"
    if ip.is_private or (isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT):
        return "private"
    if not ip.is_global:
        return "blocked"
    return "ok"


def _default_resolver(host: str, port: int) -> List[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def check_url(url: str, *, resolve: bool = True, public: bool | None = None,
              resolver: Callable[[str, int], Iterable[str]] | None = None) -> str:
    """Return the URL unchanged if it is acceptable, else raise UnsafeURL."""
    if public is None:
        public = config.is_public_deployment()
    allow_private = (not public) or _flag("SD_ALLOW_PRIVATE_ENDPOINTS")
    allow_http = (not public) or _flag("SD_ALLOW_HTTP_ENDPOINTS")

    raw = (url or "").strip()
    if not raw:
        raise UnsafeURL("No URL was given.")
    if any(ord(c) < 0x21 or ord(c) == 0x7F for c in raw):
        raise UnsafeURL("The URL contains spaces or control characters.")

    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        raise UnsafeURL("The URL could not be parsed.")

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise UnsafeURL("Only http:// and https:// addresses are allowed.")
    if scheme == "http" and not allow_http:
        raise UnsafeURL("A public deployment must use https:// for outbound services.")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UnsafeURL("Put credentials in the key field, not in the URL.")

    host = (parts.hostname or "").strip().rstrip(".").lower()
    if not host:
        raise UnsafeURL("The URL has no host name.")
    if host in _ALWAYS_BLOCKED_NAMES or host.endswith(_BLOCKED_SUFFIXES):
        if not allow_private:
            raise UnsafeURL("Local and internal host names are not allowed on a public deployment.")

    port = port or (443 if scheme == "https" else 80)

    # Literal IP in the URL: judge it directly (no DNS involved).
    literal = None
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        pass

    if literal is not None:
        addresses = [str(literal)]
    elif resolve:
        try:
            addresses = list((resolver or _default_resolver)(host, port))
        except (socket.gaierror, OSError, UnicodeError):
            raise UnsafeURL("The host name could not be resolved.")
        if not addresses:
            raise UnsafeURL("The host name did not resolve to any address.")
    else:
        # Syntactic check only (saving a setting). Numeric spellings that
        # are not a plain dotted quad (2130706433, 0x7f.1, 0177.0.0.1) are
        # IP addresses in disguise - refuse them rather than guess.
        if all(_NUMERIC_LABEL.match(p) for p in host.split(".")):
            raise UnsafeURL("Use a host name or a normal IP address.")
        return raw

    for text in addresses:
        try:
            ip = ipaddress.ip_address(text.split("%")[0])
        except ValueError:
            raise UnsafeURL("The host resolved to an unreadable address.")
        verdict = _classify(ip)
        if verdict == "blocked":
            raise UnsafeURL("That address is not allowed (link-local, reserved or metadata range).")
        if verdict == "private" and not allow_private:
            raise UnsafeURL("Private and loopback addresses are not allowed on a public deployment.")
    return raw
