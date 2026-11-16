"""
Short-lived in-process cache with single-flight, so an identical report
request is paid for once.

Stage 2 / Batch C. Before this, a double-click, a refresh, or a retry after a
dropped connection each triggered another full model call (and another unit of
the customer's quota). Now the second identical request, from the same
caller, within REPORT_CACHE_SECONDS gets the first request's result, and two
requests that arrive at the same moment share one model call.

Scope and limits (be honest about them):
* per process and in memory only - lost on restart, not shared between
  instances; it is NOT durable report storage (that belongs with the
  database work in Stage 2 Phase 8);
* keyed by the caller's identity as well as the inputs, so one customer can
  never be handed another customer's report or chart_id;
* only complete, successful readings are stored (never partials, errors or
  chart-only fallbacks).
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, Optional, Tuple

_MAX_ENTRIES = 256

_clock = time.monotonic


def make_key(identity: str, plan: str, language: str, name: str, dob: str,
             birth_time: str, place: str) -> Tuple[str, ...]:
    def n(v: Any) -> str:
        return " ".join(str(v or "").split()).casefold()
    return (str(identity), n(plan), n(language), n(name), n(dob), n(birth_time), n(place))


class ReportCache:
    def __init__(self, ttl_seconds: float, max_entries: int = _MAX_ENTRIES):
        self.ttl = float(ttl_seconds)
        self.max_entries = max_entries
        self._data: "OrderedDict[Tuple[str, ...], Tuple[float, Any]]" = OrderedDict()
        self._locks: Dict[Tuple[str, ...], threading.Lock] = {}
        self._guard = threading.Lock()
        self.hits = 0
        self.misses = 0

    def _get(self, key) -> Optional[Any]:
        with self._guard:
            item = self._data.get(key)
            if item is None:
                return None
            stored_at, value = item
            if _clock() - stored_at > self.ttl:
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return value

    def _put(self, key, value) -> None:
        with self._guard:
            self._data[key] = (_clock(), value)
            self._data.move_to_end(key)
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)

    def get_or_compute(self, key, compute: Callable[[], Any],
                       cacheable: Callable[[Any], bool] = lambda v: True) -> Tuple[Any, bool]:
        """
        Returns (value, from_cache). With ttl <= 0 the cache is off and this just
        calls `compute`. Exceptions from `compute` propagate and are never cached.
        """
        if self.ttl <= 0:
            return compute(), False

        cached = self._get(key)
        if cached is not None:
            with self._guard:
                self.hits += 1
            return cached, True

        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())

        try:
            with lock:
                cached = self._get(key)          # another thread may have just finished
                if cached is not None:
                    with self._guard:
                        self.hits += 1
                    return cached, True

                with self._guard:
                    self.misses += 1
                value = compute()
                if cacheable(value):
                    self._put(key, value)
                return value, False
        finally:
            with self._guard:
                # drop the lock object once nobody is waiting on it
                if key in self._locks and not self._locks[key].locked():
                    self._locks.pop(key, None)

    def clear(self) -> None:
        with self._guard:
            self._data.clear()
            self._locks.clear()
            self.hits = self.misses = 0

    def __len__(self) -> int:
        with self._guard:
            return len(self._data)
