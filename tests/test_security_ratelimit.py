"""
Stage 2 / Batch A: rate limits, concurrency gate, error scrubbing wiring.

The limiter classes are pure Python and tested directly with a fake clock.
The FastAPI wiring is checked statically here (FastAPI is not importable in
every sandbox) and exercised over HTTP in tests/test_security_headers.py's
HttpLevel class where FastAPI is installed.
"""
import os
import re
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import ratelimit  # noqa: E402
from casecount import case  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class SlidingWindowTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.w = ratelimit.SlidingWindow(self.clock)

    def test_allows_up_to_limit_then_refuses(self):
        for i in range(5):
            self.assertTrue(self.w.hit("a", 5, 60)[0], i)
        ok, retry = self.w.hit("a", 5, 60)
        self.assertFalse(ok)
        self.assertGreater(retry, 0)
        self.assertLessEqual(retry, 60)

    def test_window_slides_not_resets_on_boundary(self):
        for _ in range(5):
            self.w.hit("a", 5, 60)
        self.clock.advance(59)
        self.assertFalse(self.w.hit("a", 5, 60)[0])
        self.clock.advance(1.01)                       # first events age out
        self.assertTrue(self.w.hit("a", 5, 60)[0])

    def test_keys_are_independent(self):
        for _ in range(5):
            self.w.hit("a", 5, 60)
        self.assertFalse(self.w.hit("a", 5, 60)[0])
        self.assertTrue(self.w.hit("b", 5, 60)[0])

    def test_refused_hits_do_not_extend_the_block(self):
        for _ in range(3):
            self.w.hit("a", 3, 60)
        for _ in range(100):
            self.w.hit("a", 3, 60)                      # hammering while blocked
        self.clock.advance(60.1)
        self.assertTrue(self.w.hit("a", 3, 60)[0])

    def test_retry_after_is_accurate(self):
        self.w.hit("a", 1, 60)
        self.clock.advance(20)
        ok, retry = self.w.hit("a", 1, 60)
        self.assertFalse(ok)
        self.assertAlmostEqual(retry, 40, delta=0.01)

    def test_count_record_reset(self):
        for _ in range(4):
            self.w.record("x")
        self.assertEqual(self.w.count("x", 60), 4)
        self.clock.advance(61)
        self.assertEqual(self.w.count("x", 60), 0)
        self.w.record("x")
        self.w.reset("x")
        self.assertEqual(self.w.count("x", 60), 0)

    def test_memory_is_bounded_under_address_flood(self):
        old = ratelimit._MAX_KEYS
        ratelimit._MAX_KEYS = 500
        try:
            for i in range(3000):
                self.w.hit(f"ip{i}", 5, 60)
                self.clock.advance(0.001)
            self.assertLessEqual(len(self.w._events), 500)
            # and an abuser still cannot dodge by flooding: the active key remains limited
            for _ in range(5):
                self.w.hit("abuser", 5, 60)
            self.assertFalse(self.w.hit("abuser", 5, 60)[0])
        finally:
            ratelimit._MAX_KEYS = old

    def test_thread_safety_never_exceeds_limit(self):
        w = ratelimit.SlidingWindow()                   # real clock
        allowed = []

        def worker():
            for _ in range(50):
                allowed.append(w.hit("shared", 30, 600)[0])

        threads = [threading.Thread(target=worker) for _ in range(16)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sum(allowed), 30)


class ConcurrencyGateTests(unittest.TestCase):
    def test_per_caller_limit(self):
        g = ratelimit.ConcurrencyGate(per_key=2, overall=10)
        g.acquire("u"); g.acquire("u")
        with self.assertRaises(ratelimit.Busy) as cm:
            g.acquire("u")
        self.assertEqual(cm.exception.scope, "caller")
        g.acquire("other")                               # someone else is unaffected

    def test_overall_limit(self):
        g = ratelimit.ConcurrencyGate(per_key=5, overall=3)
        for i in range(3):
            g.acquire(f"u{i}")
        with self.assertRaises(ratelimit.Busy) as cm:
            g.acquire("u99")
        self.assertEqual(cm.exception.scope, "server")

    def test_release_frees_slot_and_context_manager_releases_on_error(self):
        g = ratelimit.ConcurrencyGate(per_key=1, overall=5)
        with self.assertRaises(RuntimeError):
            with g.slot("u"):
                self.assertEqual(g.in_flight, 1)
                raise RuntimeError("boom")
        self.assertEqual(g.in_flight, 0)
        with g.slot("u"):                                # usable again
            pass

    def test_failed_acquire_leaks_nothing(self):
        g = ratelimit.ConcurrencyGate(per_key=1, overall=1)
        g.acquire("a")
        for _ in range(20):
            with self.assertRaises(ratelimit.Busy):
                g.acquire("b")
        g.release("a")
        self.assertEqual(g.in_flight, 0)
        g.acquire("b")

    def test_race_parallel_requests_bounded(self):
        """The Stage 1 race: N parallel callers must not all get through."""
        g = ratelimit.ConcurrencyGate(per_key=2, overall=100)
        started = threading.Barrier(12)
        got, lock = [], threading.Lock()

        def worker():
            started.wait()
            try:
                g.acquire("same-visitor")
                with lock:
                    got.append(1)
            except ratelimit.Busy:
                pass

        threads = [threading.Thread(target=worker) for _ in range(12)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(got), 2)


def src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class WiringStatic(unittest.TestCase):
    api = src("api.py")
    deps = src("deps.py")

    def _route_has(self, route_decl, dep):
        m = re.search(re.escape(route_decl) + r"[^\n]*", self.api)
        self.assertIsNotNone(m, f"route not found: {route_decl}")
        self.assertIn(dep, m.group(0), route_decl)

    def test_open_endpoints_are_rate_limited(self):
        self._route_has('@app.post("/api/chart"', "deps.limit_engine")
        self._route_has('@app.post("/api/guna-milan"', "deps.limit_engine")
        self._route_has('@app.post("/chat"', "deps.limit_chat_burst")
        self._route_has('@app.post("/api/trait-feedback"', "deps.limit_trait_feedback")
        for r in ('@app.post("/api/enquiry"', '@app.post("/api/feedback"', '@app.post("/api/book-meeting"'):
            self._route_has(r, "deps.limit_form")

    def test_llm_calls_hold_a_slot(self):
        self.assertEqual(self.api.count("with deps.llm_slot(principal):"), 2)
        self.assertEqual(self.api.count("except HTTPException:\n        raise"), 2)

    def test_admin_token_is_throttled_and_compared_as_bytes(self):
        self.assertIn("_ADMIN_FAILS", self.deps)
        self.assertIn("ADMIN_FAIL_LIMIT", self.deps)
        self.assertIn("x_admin_token.encode(\"utf-8\")", self.deps)

    def test_input_sizes_are_bounded(self):
        a = self.api
        self.assertIn('history: list[ChatTurn] = Field(default_factory=list, max_length=40)', a)
        self.assertIn('content: str = Field("", max_length=4000)', a)
        self.assertGreaterEqual(a.count('pattern=r"^[0-9a-f]{16}$"'), 2)
        self.assertIn('message: str | None = Field(default=None, max_length=4000)', a)

    def test_error_text_is_not_returned_in_public(self):
        a = self.api
        self.assertNotIn('"detail": f"{type(error).__name__}: {error}"', a)
        self.assertIn("Reference: {reference}", a)
        self.assertIn('if not config.is_public_deployment():\n        # Same-machine development', a)
        self.assertEqual(a.count("Check GEMINI_API_KEY and GEMINI_MODEL in .env.\","), 2)   # only inside _detail(local, public)
        self.assertIn("def _detail(local: str, public: str)", a)

    def test_health_is_minimal_in_public_and_503_when_engine_failed(self):
        a = self.api
        body = a.split("def health():")[1].split("def _health_detail")[0]
        self.assertIn("status.HTTP_503_SERVICE_UNAVAILABLE", body)
        self.assertNotIn('"web_dir"', body)
        self.assertNotIn("engine_error", body.split("body.update")[0])
        self.assertIn('@app.get("/admin/health"', a)


if __name__ == "__main__":
    unittest.main()
