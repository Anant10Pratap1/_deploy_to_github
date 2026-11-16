"""
Stage 2 / Batch C, part 2: report assembly on top of scripted fake models
(no network, no spend), the report cache, token metering in the database, and
the agent's tool-error handling.
"""
import os
import sys
import tempfile
import threading
import time
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import config  # noqa: E402
import llm_guard as G  # noqa: E402
import llm_provider as P  # noqa: E402
import plans  # noqa: E402
import report_cache as RC  # noqa: E402
from casecount import case  # noqa: E402
from test_llm_hardening import Reply, reading, SECTIONS, FakeResolved, ChainHarness  # noqa: E402


# ----------------------------------------------------------------------
def import_report_service():
    """report_service needs langchain_core and astro_service (astropy); fake just those two, then restore."""
    if "report_service" in sys.modules:
        return sys.modules["report_service"]

    class Msg:
        def __init__(self, content=""):
            self.content = content

    fakes = {
        "langchain_core": types.ModuleType("langchain_core"),
        "langchain_core.messages": types.SimpleNamespace(HumanMessage=Msg, SystemMessage=Msg),
    }
    astro_service = types.ModuleType("astro_service")

    class ChartError(ValueError):
        pass

    astro_service.ChartError = ChartError
    astro_service.compute_chart = lambda *a, **k: (_ for _ in ()).throw(AssertionError("patched in test"))
    fakes["astro_service"] = astro_service

    added = [k for k in fakes if k not in sys.modules]
    for k in added:
        sys.modules[k] = fakes[k]
    try:
        import report_service
        return report_service
    finally:
        for k in added:
            sys.modules.pop(k, None)


RS = import_report_service()


def fake_chart(cid="abc123"):
    return {"birth_profile": {"name": "Test Person"}, "chart_id": cid,
            "deep": {"sections": [{"id": "overview", "title": "t", "text": "x"}]}}


class ReportHarness(ChainHarness):
    def setUp(self):
        super().setUp()
        self._patched = []
        # generate_report indexes the chart for chat, which writes a JSON file
        # under the ML directory. Keep it out of the repository's ml_data/.
        self._ml_dir = tempfile.mkdtemp()
        self._old_ml = os.environ.get("SD_ML_DIR")
        os.environ["SD_ML_DIR"] = self._ml_dir

        def patch(obj, name, value):
            self._patched.append((obj, name, getattr(obj, name)))
            setattr(obj, name, value)

        patch(RS.astro_service, "compute_chart", lambda *a, **k: fake_chart())
        patch(RS.report_builder, "build_facts_block", lambda c: "FACTS")
        patch(RS.report_builder, "build_kundli_section", lambda c: "KUNDLI")
        patch(RS.report_builder, "build_technical_section", lambda c: "TECHNICAL")
        patch(RS.deep, "facts_block", lambda c, include_timing=True: "DEEP")
        patch(RS.deep, "markdown_section", lambda c, include_timing=True: "")
        patch(RS.rag_query, "grounding_for_report", lambda c: "")

    def tearDown(self):
        for obj, name, old in reversed(self._patched):
            setattr(obj, name, old)
        if self._old_ml is None:
            os.environ.pop("SD_ML_DIR", None)
        else:
            os.environ["SD_ML_DIR"] = self._old_ml
        super().tearDown()

    def run_report(self, plan="pro"):
        return RS.generate_report("Test Person", "14-03-1995", "3:10 PM", "Delhi", plan_id=plan)


class WholeReport(ReportHarness):
    def test_clean_reading_is_complete_and_carries_usage(self):
        self.script = {"m1": [Reply(reading(), usage={"input_tokens": 900, "output_tokens": 1500})]}
        r = self.run_report()
        self.assertTrue(r["reading_complete"])
        self.assertEqual(r["missing_sections"], [])
        self.assertEqual(r["usage"]["total_tokens"], 2400)
        self.assertEqual(r["model"], "m1")
        for name in SECTIONS:
            self.assertIn(name, r["report_markdown"])
        self.assertIn("KUNDLI", r["report_markdown"])
        self.assertNotIn("could not be completed", r["report_markdown"])

    def test_truncated_first_model_falls_through_to_a_complete_second(self):
        self.script = {"m1": [Reply(reading(9), finish="MAX_TOKENS")], "m2": [Reply(reading())]}
        r = self.run_report()
        self.assertEqual(r["model"], "m2")
        self.assertTrue(r["reading_complete"])

    def test_every_model_truncates_gives_clean_partial_with_notice(self):
        self.script = {n: [Reply(reading(8), finish="MAX_TOKENS")] for n in ("m1", "m2", "m3")}
        r = self.run_report()
        md = r["report_markdown"]
        self.assertFalse(r["reading_complete"])
        self.assertEqual(r["missing_sections"], SECTIONS[7:])           # 8th may be cut, so 1-7 kept
        for name in SECTIONS[:7]:
            self.assertIn(name, md)
        self.assertNotIn("## 8. " + SECTIONS[7], md)                    # the possibly cut-off section is dropped
        self.assertIn("Part of this reading could not be completed", md)
        notice = md.split("could not be completed")[1].split("kundli below")[0]
        for name in SECTIONS[7:]:
            self.assertIn(name, notice)
        self.assertIn("KUNDLI", md)                                     # calculated parts still delivered

    def test_nothing_usable_raises_so_the_api_serves_the_chart_only(self):
        self.script = {n: [Reply("")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelUnavailable):
            self.run_report()

    def test_blocked_reply_is_never_published(self):
        self.script = {n: [Reply(reading(), finish="SAFETY")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.InvalidModelOutput):
            self.run_report()

    def test_smaller_plan_only_requires_its_own_sections(self):
        free = plans.get("free")
        self.script = {"m1": [Reply(reading(len(free.sections), titles=free.sections))]}
        r = self.run_report("free")
        self.assertTrue(r["reading_complete"])

    def test_translated_headings_do_not_cause_a_false_failure(self):
        hindi = [f"अनुभाग {i}" for i in range(1, 15)]
        self.script = {"m1": [Reply(reading(14, titles=hindi))]}
        r = self.run_report()
        self.assertTrue(r["reading_complete"])
        self.assertEqual(r["model"], "m1")

    def test_output_limit_reaches_the_model_builder(self):
        self.script = {"m1": [Reply(reading())]}
        self.run_report()
        self.assertEqual(self.calls[0][1]["max_output_tokens"], config.LLM_MAX_OUTPUT_TOKENS)


class SourceWiring(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
            return fh.read()

    def test_horoscope_validates_and_limits(self):
        s = self.read("horoscope_service.py")
        self.assertIn("validator=lambda candidate: llm_guard.check_reading(candidate, None", s)
        self.assertIn("max_output_tokens=", s)

    def test_chat_validates_limits_and_has_a_shorter_deadline(self):
        s = self.read("agent_graph.py")
        for needle in ("validator=llm_guard.check_chat", "max_output_tokens=config.CHAT_MAX_OUTPUT_TOKENS",
                       "deadline_seconds=min(config.LLM_TOTAL_DEADLINE_SECONDS, 60.0)"):
            self.assertIn(needle, s)

    def test_report_uses_the_long_report_time_budget(self):
        s = self.read("report_service.py")
        self.assertIn("deadline_seconds=config.LLM_REPORT_DEADLINE_SECONDS", s)
        self.assertIn("attempt_timeout=config.LLM_REPORT_ATTEMPT_SECONDS", s)

    def test_api_no_longer_requires_a_gemini_key_for_other_providers(self):
        a = self.read("api.py")
        self.assertIn("llm_provider.is_configured()", a)
        self.assertEqual(a.count("if not config.gemini_is_configured():"), 0)
        self.assertNotIn("Google's Gemini models are all returning 503", a)
        self.assertIn("_record_success(principal, endpoint, result)", a)
        self.assertIn("_REPORT_CACHE.get_or_compute", a)

    def test_response_models_expose_completeness_and_usage(self):
        a = self.read("api.py")
        for needle in ("reading_complete: bool = True", "missing_sections: list = []", "usage: dict | None = None"):
            self.assertIn(needle, a)


class AgentToolErrors(unittest.TestCase):
    """agent_graph needs langchain/langgraph; check the source rather than import it."""

    def setUp(self):
        with open(os.path.join(ROOT, "agent_graph.py"), encoding="utf-8") as fh:
            self.src = fh.read()

    def test_internal_errors_go_through_the_sanitising_helper(self):
        self.assertGreaterEqual(self.src.count('_tool_failure("engine_error", error)'), 4)
        self.assertIn('_tool_failure("error", error)', self.src)
        self.assertNotIn('"error_type": type(error).__name__', self.src)

    def test_tool_failure_helper_behaviour(self):
        import json
        ns = {}
        start = self.src.index("def _tool_failure")
        end = self.src.index("def _as_text")
        exec("import json, logging\nlogger = logging.getLogger('t')\n" + self.src[start:end], ns)
        out = json.loads(ns["_tool_failure"]("engine_error", RuntimeError("/srv/app/secret.py line 3: password=hunter2")))
        self.assertEqual(out["status"], "engine_error")
        self.assertNotIn("hunter2", json.dumps(out))
        self.assertNotIn("/srv", json.dumps(out))
        self.assertIn("could not", out["message"])


# ----------------------------------------------------------------------
class Cache(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self._clock = RC._clock
        RC._clock = lambda: self.now

    def tearDown(self):
        RC._clock = self._clock

    def test_second_identical_call_is_served_from_memory(self):
        c = RC.ReportCache(900)
        calls = []
        k = RC.make_key("ip:1", "free", "en", "A", "01-01-1990", "3:10 PM", "Delhi")
        v1, hit1 = c.get_or_compute(k, lambda: calls.append(1) or {"x": 1})
        v2, hit2 = c.get_or_compute(k, lambda: calls.append(1) or {"x": 2})
        self.assertEqual((hit1, hit2, v2, len(calls)), (False, True, {"x": 1}, 1))

    def test_expiry(self):
        c = RC.ReportCache(900)
        k = ("a",)
        c.get_or_compute(k, lambda: 1)
        self.now += 899
        self.assertTrue(c.get_or_compute(k, lambda: 2)[1])
        self.now += 2
        v, hit = c.get_or_compute(k, lambda: 3)
        self.assertEqual((v, hit), (3, False))

    def test_different_identity_or_input_never_shares_a_result(self):
        base = ("ip:1", "free", "en", "Asha", "01-01-1990", "3:10 PM", "Delhi")
        keys = {RC.make_key(*base)}
        for i in range(len(base)):
            changed = list(base)
            changed[i] = changed[i] + "x"
            keys.add(RC.make_key(*changed))
        self.assertEqual(len(keys), len(base) + 1)

    def test_key_ignores_case_and_spacing_but_not_identity(self):
        a = RC.make_key("ip:1", "Free", "EN", " Asha  Rao ", "01-01-1990", "3:10 pm", "NEW DELHI")
        b = RC.make_key("ip:1", "free", "en", "asha rao", "01-01-1990", "3:10 PM", "new delhi")
        self.assertEqual(a, b)
        self.assertNotEqual(a, RC.make_key("ip:2", "free", "en", "asha rao", "01-01-1990", "3:10 PM", "new delhi"))

    def test_errors_and_uncacheable_results_are_not_stored(self):
        c = RC.ReportCache(900)
        k = ("e",)
        with self.assertRaises(RuntimeError):
            c.get_or_compute(k, lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        self.assertEqual(len(c), 0)
        c.get_or_compute(k, lambda: {"reading_complete": False}, cacheable=lambda r: r["reading_complete"])
        self.assertEqual(len(c), 0)
        v, hit = c.get_or_compute(k, lambda: {"reading_complete": True}, cacheable=lambda r: r["reading_complete"])
        self.assertFalse(hit)
        self.assertTrue(c.get_or_compute(k, lambda: {"reading_complete": False})[1])

    def test_ttl_zero_disables_the_cache(self):
        c = RC.ReportCache(0)
        calls = []
        for _ in range(3):
            c.get_or_compute(("k",), lambda: calls.append(1))
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(c), 0)

    def test_bounded_size_evicts_oldest(self):
        c = RC.ReportCache(900, max_entries=3)
        for i in range(10):
            c.get_or_compute((i,), lambda i=i: i)
        self.assertEqual(len(c), 3)
        self.assertTrue(c.get_or_compute((9,), lambda: -1)[1])
        self.assertFalse(c.get_or_compute((0,), lambda: -1)[1])

    def test_concurrent_identical_requests_make_one_model_call(self):
        RC._clock = time.monotonic
        c = RC.ReportCache(900)
        calls = []
        gate = threading.Event()

        def compute():
            calls.append(1)
            gate.wait(2)
            return "report"

        results = []
        threads = [threading.Thread(target=lambda: results.append(c.get_or_compute(("same",), compute))) for _ in range(8)]
        for t in threads:
            t.start()
        time.sleep(0.2)
        gate.set()
        for t in threads:
            t.join(5)
        self.assertEqual(len(calls), 1)
        self.assertEqual(sorted(hit for _, hit in results), [False] + [True] * 7)
        self.assertEqual({v for v, _ in results}, {"report"})

    def test_failed_leader_lets_the_next_caller_retry(self):
        RC._clock = time.monotonic
        c = RC.ReportCache(900)
        with self.assertRaises(RuntimeError):
            c.get_or_compute(("r",), lambda: (_ for _ in ()).throw(RuntimeError("x")))
        self.assertEqual(c.get_or_compute(("r",), lambda: "ok"), ("ok", False))


# ----------------------------------------------------------------------
class TokenMetering(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        import store
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "t.db")
        self.store = store
        self._saved = (store._DB_PATH, store._initialised)
        store._DB_PATH = Path(self.db)

    def tearDown(self):
        self.store._DB_PATH, self.store._initialised = self._saved

    def test_fresh_database_has_token_columns_and_records_them(self):
        s = self.store
        s.init()
        s.record_usage("ip:1", "/api/report", "free", True, None, None, model="m1", input_tokens=900, output_tokens=1500)
        s.record_usage("ip:1", "/api/report", "free", True, None, None, model="m1", input_tokens=100, output_tokens=None)
        stats = s.summary()
        self.assertEqual(stats["input_tokens_this_month"], 1000)
        self.assertEqual(stats["output_tokens_this_month"], 1500)

    def test_old_database_is_migrated_without_losing_rows(self):
        import sqlite3
        con = sqlite3.connect(self.db)
        con.executescript("""
            CREATE TABLE usage (id INTEGER PRIMARY KEY AUTOINCREMENT, key_id INTEGER, identity TEXT NOT NULL,
              endpoint TEXT NOT NULL, plan TEXT NOT NULL, ok INTEGER NOT NULL, error TEXT, created_at TEXT NOT NULL);
            INSERT INTO usage (identity, endpoint, plan, ok, created_at) VALUES ('ip:old','/api/report','free',1,'2026-01-01T00:00:00');
        """)
        con.commit()
        con.close()
        self.store.init()
        con = sqlite3.connect(self.db)
        cols = {r[1] for r in con.execute("PRAGMA table_info(usage)")}
        self.assertTrue({"model", "input_tokens", "output_tokens"} <= cols)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM usage WHERE identity='ip:old'").fetchone()[0], 1)
        con.close()
        self.store.init()                        # idempotent

    def test_garbage_token_values_are_stored_as_null(self):
        s = self.store
        s.init()
        s.record_usage("ip:2", "/x", "free", True, None, None, model="m", input_tokens=-5, output_tokens="lots")
        s.record_usage("ip:2", "/x", "free", True, None, None, model="m", input_tokens=True, output_tokens=2.9)
        import sqlite3
        rows = sqlite3.connect(self.db).execute("SELECT input_tokens, output_tokens FROM usage ORDER BY id").fetchall()
        self.assertEqual(rows, [(None, None), (None, 2)])

    def test_old_call_signature_still_works(self):
        s = self.store
        s.init()
        s.record_usage("ip:3", "/x", "free", True, None, None)
        s.record_usage("ip:3", "/x", "free", False, None, "err")          # failures are never billed
        self.assertEqual(s.usage_this_month("ip:3"), 1)


if __name__ == "__main__":
    unittest.main()
