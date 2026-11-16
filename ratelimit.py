"""
Request-rate and concurrency limits (Stage 2, Batch A).

Pure Python, thread-safe, no framework import, injectable clock - so it is
fully unit-testable.

What it protects
----------------
* Unauthenticated engine endpoints (/api/chart, /api/guna-milan) trigger a
  place lookup against a third-party geocoder and real CPU work, with no
  other limit.
* Lead / feedback forms write to the database; without a limit one script
  fills the table.
* The admin token has no attempt limit; a patient attacker can guess.
* Report/chat calls are billed per model call. The monthly quota is checked
  BEFORE the call and recorded AFTER it, so N parallel requests all pass the
  check (a race). The concurrency gate closes that window.

Scope and honest limit
----------------------
State lives in this process. That is correct for a single Render instance
(the current deployment). If the service is ever scaled to several
instances, move these counters to a shared store (Redis / the database),
otherwise each instance enforces its own copy of the limit.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from contextlib import contextmanager
from typing import Callable, Deque, Dict, Tuple

_MAX_KEYS = 20000          # bound memory under a many-addresses flood


class SlidingWindow:
    """At most `limit` events per `window` seconds, per key."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._events: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def _trim(self, q: Deque[float], now: float, window: float) -> None:
        while q and now - q[0] >= window:
            q.popleft()

    def _evict_if_needed(self, now: float, window: float) -> None:
        if len(self._events) <= _MAX_KEYS:
            return
        for key in list(self._events):
            q = self._events[key]
            self._trim(q, now, window)
            if not q:
                del self._events[key]
        # Still too many live keys: drop the oldest-active ones rather than grow.
        if len(self._events) > _MAX_KEYS:
            for key in sorted(self._events, key=lambda k: self._events[k][-1])[
                    : len(self._events) - _MAX_KEYS]:
                del self._events[key]

    def hit(self, key: str, limit: int, window: float) -> Tuple[bool, float]:
        """Record an event if allowed. Returns (allowed, retry_after_seconds)."""
        now = self._clock()
        with self._lock:
            q = self._events.setdefault(key, deque())
            self._trim(q, now, window)
            if len(q) >= limit:
                return False, max(0.0, window - (now - q[0]))
            q.append(now)
            self._evict_if_needed(now, window)
            return True, 0.0

    def count(self, key: str, window: float) -> int:
        now = self._clock()
        with self._lock:
            q = self._events.get(key)
            if not q:
                return 0
            self._trim(q, now, window)
            return len(q)

    def record(self, key: str) -> None:
        """Record an event unconditionally (e.g. a failed login)."""
        now = self._clock()
        with self._lock:
            self._events.setdefault(key, deque()).append(now)

    def oldest_age(self, key: str) -> float:
        now = self._clock()
        with self._lock:
            q = self._events.get(key)
            return (now - q[0]) if q else 0.0

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._events.clear()
            else:
                self._events.pop(key, None)


class Busy(Exception):
    """A concurrency limit was reached."""

    def __init__(self, scope: str):
        super().__init__(scope)
        self.scope = scope            # "caller" | "server"


class ConcurrencyGate:
    """
    Limits simultaneous in-flight work: `per_key` for one caller and
    `overall` for the whole process.
    """

    def __init__(self, per_key: int = 2, overall: int = 8):
        self.per_key = per_key
        self.overall = overall
        self._by_key: Dict[str, int] = {}
        self._total = 0
        self._lock = threading.Lock()

    def acquire(self, key: str) -> None:
        with self._lock:
            if self._total >= self.overall:
                raise Busy("server")
            if self._by_key.get(key, 0) >= self.per_key:
                raise Busy("caller")
            self._by_key[key] = self._by_key.get(key, 0) + 1
            self._total += 1

    def release(self, key: str) -> None:
        with self._lock:
            n = self._by_key.get(key, 0)
            if n <= 1:
                self._by_key.pop(key, None)
            else:
                self._by_key[key] = n - 1
            self._total = max(0, self._total - 1)

    @contextmanager
    def slot(self, key: str):
        self.acquire(key)
        try:
            yield
        finally:
            self.release(key)

    @property
    def in_flight(self) -> int:
        with self._lock:
            return self._total
