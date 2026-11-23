"""
Stage 2 / Batch C, part 2: report assembly on top of scripted fake models
(no network, no spend), the report cache, token metering in the database, and
the agent's tool-error handling.
"""
import os
import re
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
    was_loaded = "report_service" in sys.modules
    for k in added:
        sys.modules[k] = fakes[k]
    try:
        import report_service
        return report_service
    finally:
        for k in added:
            sys.modules.pop(k, None)
        if added and not was_loaded:
            # This copy is wired to the fakes above; keep it for this module only, so later
            # tests that import report_service get the real one (the leak made the report
            # matrix's Complete Life Reading fail with "patched in test").
            sys.modules.pop("report_service", None)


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
        # The tests below that script one whole-reading reply exercise the single-call
        # path; ParallelReport turns the split back on.
        patch(config, "REPORT_PARALLEL_GROUPS", 1)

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


def asked_sections(messages):
    """The numbered headings the prompt asks the model to write: [(n, title), ...]."""
    return [(int(n), t.strip()) for n, t in re.findall(r"^## (\d+)\. (.+)$", messages[0].content, re.M)]


def writes(upto=None, finish="STOP", title=None, usage=None):
    """A scripted model that writes whatever sections its prompt asks for."""
    def outcome(messages):
        rows = asked_sections(messages)
        rows = rows if upto is None else rows[:upto]
        text = "\n\n".join(
            f"## {n}. {title(n, t) if title else t}\n- **Label** - A traditionally read theme with enough words."
            for n, t in rows
        )
        return Reply(text, finish=finish, usage=usage)
    return outcome


def fails_when(predicate, error="503 unavailable", otherwise=None):
    """Raise `error` for prompts whose requested sections satisfy `predicate`."""
    ok = otherwise or writes()
    def outcome(messages):
        return RuntimeError(error) if predicate([t for _, t in asked_sections(messages)]) else ok(messages)
    return outcome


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
        # Every reply is cut off after 8 headings (the 8th may be incomplete, so it is
        # dropped). The repair round asks again for the 7 missing sections only; that reply
        # is cut off too, so 6 of them are recovered and the last one stays missing.
        self.script = {n: [writes(upto=8, finish="MAX_TOKENS")] for n in ("m1", "m2", "m3")}
        r = self.run_report()
        md = r["report_markdown"]
        self.assertFalse(r["reading_complete"])
        self.assertEqual(r["missing_sections"], SECTIONS[-1:])
        for name in SECTIONS[:-1]:
            self.assertIn(name, md)
        self.assertIn("Part of this reading could not be completed", md)
        notice = md.split("could not be completed")[1].split("kundli below")[0]
        self.assertIn(SECTIONS[-1], notice)
        self.assertIn("KUNDLI", md)                                     # calculated parts still delivered

    def test_the_repair_round_asks_only_for_the_missing_sections_and_completes_the_reading(self):
        calls = []

        def model(messages):
            rows = asked_sections(messages)
            calls.append([t for _, t in rows])
            if len(rows) == len(SECTIONS):                              # the long request is cut off
                return writes(upto=11, finish="MAX_TOKENS")(messages)  # after 10 good sections
            return writes()(messages)                                   # a short request fits

        self.script = {n: [model] for n in ("m1", "m2", "m3")}
        r = self.run_report()
        self.assertTrue(r["reading_complete"])
        self.assertEqual(r["missing_sections"], [])
        self.assertEqual(calls[-1], SECTIONS[10:])                      # only what was missing
        self.assertEqual([int(n) for n in re.findall(r"^## (\d+)\. ", r["report_markdown"], re.M)][:14],
                         list(range(1, 15)))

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


class Splitting(unittest.TestCase):
    def test_fourteen_sections_split_five_five_four_in_order(self):
        groups = RS.split_groups(SECTIONS, 3)
        self.assertEqual([len(g) for g in groups], [5, 5, 4])
        self.assertEqual([s for g in groups for s in g], SECTIONS)

    def test_short_lists_and_one_part_are_never_split(self):
        self.assertEqual(RS.split_groups(plans.get("free").sections, 3), [plans.get("free").sections])
        self.assertEqual(RS.split_groups(SECTIONS, 1), [SECTIONS])
        self.assertEqual(RS.split_groups(SECTIONS[:5], 3), [SECTIONS[:5]])

    def test_every_split_is_balanced_and_complete(self):
        for total in range(1, 30):
            names = [f"s{i}" for i in range(total)]
            for parts in range(1, 7):
                with self.subTest(total=total, parts=parts):
                    groups = RS.split_groups(names, parts)
                    self.assertEqual([x for g in groups for x in g], names)
                    self.assertLessEqual(len(groups), parts)
                    sizes = [len(g) for g in groups]
                    self.assertLessEqual(max(sizes) - min(sizes), 1)
                    if len(groups) > 1:
                        self.assertGreaterEqual(min(sizes), 2)

    def test_prompt_lists_only_its_own_sections_and_notes(self):
        text = RS._sections_instruction(["Career", "Wealth"], part_of_longer=True)
        self.assertIn("## 1. Career", text)
        self.assertIn("## 2. Wealth", text)
        self.assertNotIn("Birth Profile", text)
        self.assertNotIn("Cautions", text)
        self.assertIn("one part of a longer reading", text)
        whole = RS._sections_instruction(SECTIONS)
        self.assertNotIn("one part of a longer reading", whole)
        for name in ("Birth Profile", "Present Life", "Future / Destiny Themes", "Dasha", "Cautions"):
            self.assertIn(f'- "{name}":', whole)


class ParallelReport(ReportHarness):
    def setUp(self):
        super().setUp()
        self._patched.append((config, "REPORT_PARALLEL_GROUPS", config.REPORT_PARALLEL_GROUPS))
        config.REPORT_PARALLEL_GROUPS = 3

    def headings(self, markdown):
        return re.findall(r"^## (\d+)\. (.+)$", markdown, re.M)

    def test_three_calls_each_asked_only_for_its_slice_and_given_the_same_facts(self):
        self.script = {"m1": [writes()]}
        r = self.run_report()
        self.assertEqual(len(self.seen), 3)
        asked = sorted((asked_sections(m) for m in self.seen), key=lambda rows: rows[0][1])
        sizes = sorted(len(rows) for rows in asked)
        self.assertEqual(sizes, [4, 5, 5])
        union = [t for rows in asked for _, t in rows]
        self.assertEqual(sorted(union), sorted(SECTIONS))
        for rows in asked:
            self.assertEqual([n for n, _ in rows], list(range(1, len(rows) + 1)))     # numbered 1..k locally
        human = {m[1].content for m in self.seen}
        self.assertEqual(len(human), 1)                                              # identical facts to every slice
        self.assertIn("FACTS", human.pop())
        self.assertTrue(r["reading_complete"])

    def test_joined_reading_is_numbered_one_to_fourteen_in_order(self):
        self.script = {"m1": [writes(usage={"input_tokens": 1000, "output_tokens": 300, "total_tokens": 1300})]}
        r = self.run_report()
        found = self.headings(r["report_markdown"])
        self.assertEqual([int(n) for n, _ in found], list(range(1, 15)))
        self.assertEqual([t for _, t in found], SECTIONS)
        self.assertEqual(r["model"], "m1")
        self.assertEqual(r["usage"], {"input_tokens": 3000, "output_tokens": 900, "total_tokens": 3900})
        self.assertEqual(r["missing_sections"], [])
        self.assertNotIn("could not be completed", r["report_markdown"])
        self.assertIn("KUNDLI", r["report_markdown"])

    def test_the_slices_really_run_at_the_same_time(self):
        gate = threading.Barrier(3, timeout=10)
        inner = writes()

        def meets(messages):
            gate.wait()                    # raises BrokenBarrierError unless all three are in flight together
            return inner(messages)

        self.script = {"m1": [meets]}
        r = self.run_report()
        self.assertTrue(r["reading_complete"])

    def test_one_slice_failing_keeps_the_others_and_names_the_gap(self):
        one_down = fails_when(lambda titles: "Career" in titles)
        self.script = {n: [one_down] for n in ("m1", "m2", "m3")}
        r = self.run_report()
        md = r["report_markdown"]
        self.assertFalse(r["reading_complete"])
        self.assertEqual(r["missing_sections"], SECTIONS[5:10])
        self.assertEqual([int(n) for n, _ in self.headings(md)], [1, 2, 3, 4, 5, 11, 12, 13, 14])
        self.assertIn("Part of this reading could not be completed", md)
        notice = md.split("could not be completed")[1].split("kundli below")[0]
        for name in SECTIONS[5:10]:
            self.assertIn(name, notice)
        self.assertIn("KUNDLI", md)

    def test_a_slice_that_one_model_cannot_finish_moves_to_the_next_model(self):
        self.script = {"m1": [fails_when(lambda t: "Wealth" in t)], "m2": [writes()], "m3": [writes()]}
        r = self.run_report()
        self.assertTrue(r["reading_complete"])
        self.assertEqual(r["model"], "m1 + m2")                          # honest about which models wrote it

    def test_truncated_slice_keeps_its_clean_prefix(self):
        def last_slice_is_always_cut(messages):
            titles = [t for _, t in asked_sections(messages)]
            return writes(finish="MAX_TOKENS" if "Dasha" in titles else "STOP")(messages)

        self.script = {n: [last_slice_is_always_cut] for n in ("m1", "m2", "m3")}
        r = self.run_report()
        # The last slice is 'Spiritual, Cautions, Strengths, Dasha'. A reply cut off by the token
        # limit cannot be trusted for its final section, so that one is dropped and named.
        self.assertFalse(r["reading_complete"])
        self.assertEqual(r["missing_sections"], ["Dasha"])
        self.assertEqual([int(n) for n, _ in self.headings(r["report_markdown"])], list(range(1, 14)))
        self.assertIn("Dasha", r["report_markdown"].split("could not be completed")[1])

    def test_every_slice_failing_raises_so_the_api_serves_the_chart_only(self):
        self.script = {n: [RuntimeError("503 unavailable")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelUnavailable):
            self.run_report()

    def test_a_bad_key_is_reported_as_a_misconfiguration_not_hidden(self):
        self.script = {"m1": [RuntimeError("API key not valid")]}
        with self.assertRaises(P.ModelMisconfigured):
            self.run_report()

    def test_translated_headings_are_still_joined_in_order(self):
        self.script = {"m1": [writes(title=lambda n, t: f"अनुभाग {n}")]}
        r = self.run_report()
        self.assertTrue(r["reading_complete"])
        self.assertEqual([int(n) for n, _ in self.headings(r["report_markdown"])], list(range(1, 15)))

    def test_free_plan_is_a_single_call(self):
        free = plans.get("free")
        self.script = {"m1": [writes()]}
        r = self.run_report("free")
        self.assertEqual(len(self.seen), 1)
        self.assertTrue(r["reading_complete"])
        self.assertEqual([t for _, t in self.headings(r["report_markdown"])], free.sections)

    def test_each_slice_gets_the_report_time_budget(self):
        self.script = {"m1": [writes()]}
        self.run_report()
        for _, kw in self.calls:
            self.assertEqual(kw["timeout"], config.LLM_REPORT_ATTEMPT_SECONDS)
            self.assertEqual(kw["max_output_tokens"], config.LLM_MAX_OUTPUT_TOKENS)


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
