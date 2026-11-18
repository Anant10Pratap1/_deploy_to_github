"""
Stage 2 / Batch C: language-model hardening. NO network, NO paid calls: every
model is a fake that returns a scripted reply, so the retry, validation,
truncation, deadline and partial-report logic is tested exactly and for free.
(Real-provider behaviour is a separate, approval-gated test - see the Stage 2
test report.)
"""
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import llm_guard as G  # noqa: E402
import config  # noqa: E402
import llm_provider as P  # noqa: E402
import plans  # noqa: E402
from casecount import case  # noqa: E402

SECTIONS = list(plans.ALL_SECTIONS)
assert len(SECTIONS) == 14


class Reply:
    """Stand-in for a LangChain AIMessage."""
    def __init__(self, content="", finish="STOP", usage=None, tool_calls=None):
        self.content = content
        self.response_metadata = {"finish_reason": finish} if finish is not None else {}
        self.usage_metadata = usage if usage is not None else {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}
        self.tool_calls = tool_calls or []


def reading(n=14, titles=None, body="This is a traditionally read theme with enough words in it."):
    titles = titles or SECTIONS
    return "\n\n".join(f"## {i}. {titles[i - 1]}\n- **Label** - {body}" for i in range(1, n + 1))


# ----------------------------------------------------------------------
class Extraction(unittest.TestCase):
    def test_text_of_forms(self):
        self.assertEqual(G.text_of("abc"), "abc")
        self.assertEqual(G.text_of(None), "")
        self.assertEqual(G.text_of([{"type": "text", "text": "a"}, "b", {"type": "thinking", "text": "SECRET"},
                                    {"type": "tool_use", "name": "x"}]), "a\nb")
        self.assertEqual(G.text_of([]), "")

    def test_finish_reason_spellings(self):
        for meta, want in (({"finish_reason": "STOP"}, "stop"), ({"finish_reason": "MAX_TOKENS"}, "max_tokens"),
                           ({"stop_reason": "end_turn"}, "end_turn"), ({"finish_reason": "length"}, "length"),
                           ({"finishReason": "SAFETY"}, "safety"), ({}, ""), (None, "")):
            r = types.SimpleNamespace(response_metadata=meta)
            self.assertEqual(G.finish_reason(r), want, meta)

    def test_usage_variants(self):
        self.assertEqual(G.usage_of(Reply(usage={"input_tokens": 7, "output_tokens": 3})),
                         {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10})
        r = types.SimpleNamespace(usage_metadata=None, response_metadata={"token_usage": {"prompt_tokens": 5, "completion_tokens": 2}})
        self.assertEqual(G.usage_of(r), {"input_tokens": 5, "output_tokens": 2, "total_tokens": 7})
        self.assertEqual(G.usage_of(types.SimpleNamespace()), {"input_tokens": None, "output_tokens": None, "total_tokens": None})
        junk = Reply(usage={"input_tokens": "many", "output_tokens": True, "total_tokens": -4})
        self.assertEqual(G.usage_of(junk), {"input_tokens": None, "output_tokens": None, "total_tokens": None})


class Splitting(unittest.TestCase):
    def test_numbers_titles_and_bodies(self):
        secs = G.split_sections("preamble\n\n## 1. Birth Profile\nline a\n\n### 2) Lagna / Ascendant\nline b\n#### Cautions ##\nx")
        self.assertEqual([(s["number"], s["title"]) for s in secs],
                         [(None, ""), (1, "Birth Profile"), (2, "Lagna / Ascendant"), (None, "Cautions")])
        self.assertEqual(secs[1]["body"], "line a")

    def test_headings_inside_code_fences_are_ignored(self):
        secs = G.split_sections("## 1. A\n```\n## 2. not a heading\n```\nmore")
        self.assertEqual(len([s for s in secs if s["title"]]), 1)

    def test_bold_markup_and_case_tolerated(self):
        r = G.check_reading(Reply("## 1. **birth profile**\n" + "x" * 50), ["Birth Profile"])
        self.assertTrue(r.ok, r.problems)


class Judging(unittest.TestCase):
    def test_complete_reading_ok(self):
        c = G.check_reading(Reply(reading()), SECTIONS)
        self.assertTrue(c.ok, c.problems)
        self.assertEqual(c.sections_missing, [])
        self.assertEqual(c.usage["total_tokens"], 150)

    def test_each_failure_mode_has_its_code(self):
        self.assertIn("empty", G.check_reading(Reply(""), SECTIONS).problems)
        self.assertIn("empty", G.check_reading(Reply("   \n "), SECTIONS).problems)
        self.assertIn("too_short", G.check_reading(Reply("ok"), SECTIONS).problems)
        self.assertIn("truncated", G.check_reading(Reply(reading(), finish="MAX_TOKENS"), SECTIONS).problems)
        self.assertIn("truncated", G.check_reading(Reply(reading(), finish="length"), SECTIONS).problems)
        for reason in ("SAFETY", "content_filter", "RECITATION", "PROHIBITED_CONTENT"):
            self.assertIn("blocked", G.check_reading(Reply(reading(), finish=reason), SECTIONS).problems, reason)
        c = G.check_reading(Reply(reading(10)), SECTIONS)
        self.assertEqual(c.sections_missing, SECTIONS[10:])
        self.assertIn("missing_sections", c.problems)

    def test_truncated_mid_section_drops_the_cut_section_from_the_partial(self):
        c = G.check_reading(Reply(reading(6), finish="MAX_TOKENS"), SECTIONS)
        self.assertTrue(c.usable_partial)
        self.assertEqual(c.sections_found, SECTIONS[:5])            # section 6 may be cut mid-sentence

    def test_missing_without_truncation_keeps_all_present_sections(self):
        c = G.check_reading(Reply(reading(6)), SECTIONS)
        self.assertTrue(c.usable_partial)
        self.assertEqual(c.sections_found, SECTIONS[:6])

    def test_gap_in_the_middle_gives_prefix_only(self):
        text = reading(14)
        text = text.replace("## 4. " + SECTIONS[3], "## REMOVED")
        c = G.check_reading(Reply(text), SECTIONS)
        self.assertIn("missing_sections", c.problems)
        self.assertEqual(c.sections_found, SECTIONS[:3])

    def test_blocked_is_never_a_usable_partial(self):
        self.assertFalse(G.check_reading(Reply(reading(8), finish="SAFETY"), SECTIONS).usable_partial)

    def test_nothing_usable_when_first_section_missing_or_empty(self):
        self.assertFalse(G.check_reading(Reply("## 1. Birth Profile\n"), SECTIONS).usable_partial)
        self.assertFalse(G.check_reading(Reply("just a paragraph " * 10), SECTIONS).usable_partial)

    def test_empty_section_body_flagged(self):
        text = reading(14).replace("- **Label** - This is a traditionally read theme with enough words in it.", "-", 1)
        c = G.check_reading(Reply(text), SECTIONS)
        self.assertIn("empty_sections", c.problems)
        self.assertEqual(c.sections_empty, [SECTIONS[0]])

    def test_extra_heading_and_order_are_warnings_not_rejections(self):
        text = reading(14) + "\n\n## Summary\nA closing summary the prompt forbade, with words."
        c = G.check_reading(Reply(text), SECTIONS)
        self.assertTrue(c.ok, c.problems)
        self.assertIn("unexpected_sections", c.warnings)

    def test_translated_titles_are_accepted_by_number(self):
        hindi = [f"शीर्षक {i}" for i in range(1, 15)]
        c = G.check_reading(Reply(reading(14, titles=hindi)), SECTIONS)
        self.assertTrue(c.ok, (c.problems, c.sections_missing))

    def test_fewer_sections_for_a_smaller_plan(self):
        free = SECTIONS[:5]
        self.assertTrue(G.check_reading(Reply(reading(5)), free).ok)
        self.assertIn("missing_sections", G.check_reading(Reply(reading(3)), free).problems)

    def test_chat_check(self):
        self.assertTrue(G.check_chat(Reply("Hello")).ok)
        self.assertIn("empty", G.check_chat(Reply("")).problems)
        self.assertTrue(G.check_chat(Reply("", tool_calls=[{"name": "t"}])).ok)         # a tool call is a valid turn
        self.assertIn("truncated", G.check_chat(Reply("Part of an ans", finish="length")).problems)
        self.assertIn("blocked", G.check_chat(Reply("x", finish="SAFETY")).problems)

    def test_truncation_notice_names_the_missing_sections(self):
        n = G.truncation_notice(["Career", "Dasha"])
        self.assertIn("Career, Dasha", n)
        self.assertIn("kundli below are complete", n)

    def test_random_garbage_never_crashes(self):
        import random
        rng = random.Random(3)
        alphabet = "#.\n 123abc*`)|##"
        for _ in range(2000):
            txt = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 120)))
            c = G.check_reading(Reply(txt, finish=rng.choice(["STOP", "length", "SAFETY", None])), SECTIONS)
            case(self, isinstance(c.problems, list), txt)


# ----------------------------------------------------------------------
class FakeResolved:
    label = "Test provider"
    key = "test"
    type = "google_gemini"
    source = "test"

    def __init__(self, model="m1", fallbacks="m2,m3", extra=None):
        self._v = {"model": model, "fallback_models": fallbacks, "api_key": "k", "temperature": "0.4"}
        self._v.update(extra or {})

    def get(self, k, default=None):
        return self._v.get(k, default)


class ChainHarness(unittest.TestCase):
    """Replaces the model builder with scripted fakes; no real network or sleep."""

    def setUp(self):
        import integrations
        self.integrations = integrations
        self._orig = (integrations.active_llm, P.build_chat_model, P._sleep, P._clock)
        self.calls = []                 # (model name, kwargs)
        self.script = {}                # model name -> list of outcomes (Reply or Exception)
        self.now = 0.0
        self.seen = []
        self.sleeps = []
        self.cost_per_call = 1.0
        resolved = FakeResolved()

        harness = self

        class FakeModel:
            def __init__(self, name):
                self.name = name

            def bind_tools(self, tools):
                return self

            def invoke(self, messages):
                harness.now += harness.cost_per_call
                harness.seen.append(messages)
                outcomes = harness.script[self.name]
                outcome = outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
                if callable(outcome):               # may look at the prompt, like a real model
                    outcome = outcome(messages)
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

        def fake_build(chosen, model_name=None, api_key=None, max_output_tokens=None, timeout=None):
            self.calls.append((model_name, {"max_output_tokens": max_output_tokens, "timeout": timeout, "api_key": api_key}))
            return FakeModel(model_name)

        integrations.active_llm = lambda: resolved
        P.build_chat_model = fake_build
        P._sleep = lambda s: (self.sleeps.append(s), setattr(self, "now", self.now + s))
        P._clock = lambda: self.now

    def tearDown(self):
        self.integrations.active_llm, P.build_chat_model, P._sleep, P._clock = self._orig

    def names(self):
        return [c[0] for c in self.calls]

    def validator(self, r):
        return G.check_reading(r, SECTIONS)


class Chain(ChainHarness):
    def test_first_model_clean_is_used_and_nothing_else_is_called(self):
        self.script = {"m1": [Reply(reading())]}
        r, name = P.invoke_active(["x"], validator=self.validator)
        self.assertEqual(name, "m1")
        self.assertEqual(self.names(), ["m1"])

    def test_truncated_reply_moves_to_the_next_model(self):
        self.script = {"m1": [Reply(reading(7), finish="MAX_TOKENS")], "m2": [Reply(reading())]}
        r, name = P.invoke_active(["x"], validator=self.validator)
        self.assertEqual(name, "m2")
        self.assertEqual(self.names(), ["m1", "m2"])

    def test_empty_and_blocked_replies_move_on(self):
        self.script = {"m1": [Reply("")], "m2": [Reply(reading(), finish="SAFETY")], "m3": [Reply(reading())]}
        _, name = P.invoke_active(["x"], validator=self.validator)
        self.assertEqual(name, "m3")

    def test_without_validator_behaviour_is_unchanged(self):
        self.script = {"m1": [Reply("")]}
        _, name = P.invoke_active(["x"])
        self.assertEqual(name, "m1")

    def test_all_unusable_raises_invalid_output_carrying_best_partial(self):
        self.script = {"m1": [Reply("")], "m2": [Reply(reading(9), finish="MAX_TOKENS")], "m3": [Reply(reading(4))]}
        with self.assertRaises(P.InvalidModelOutput) as cm:
            P.invoke_active(["x"], validator=self.validator)
        e = cm.exception
        self.assertIsInstance(e, P.ModelUnavailable)               # so api serves the chart-only fallback
        resp, name, check = e.best
        self.assertEqual(name, "m2")                                # 8 clean sections beats 4
        self.assertEqual(len(check.sections_found), 8)
        self.assertEqual(len(self.calls), 3 * P.config.LLM_PASSES)  # three models x every pass
        self.assertEqual(self.sleeps, [P.backoff_seconds(n) for n in range(1, P.config.LLM_PASSES)])

    def test_nothing_usable_has_no_partial(self):
        self.script = {"m1": [Reply("")], "m2": [Reply("")], "m3": [Reply("")]}
        with self.assertRaises(P.InvalidModelOutput) as cm:
            P.invoke_active(["x"], validator=self.validator)
        self.assertTrue(not cm.exception.best or not cm.exception.best[2].usable_partial)

    def test_second_pass_can_succeed(self):
        self.script = {"m1": [Reply(""), Reply(reading())], "m2": [RuntimeError("503 UNAVAILABLE")], "m3": [RuntimeError("503")]}
        _, name = P.invoke_active(["x"], validator=self.validator)
        self.assertEqual(name, "m1")
        self.assertEqual(len(self.sleeps), 1)

    def test_permanent_error_stops_at_once(self):
        self.script = {"m1": [RuntimeError("API key not valid")]}
        with self.assertRaises(P.ModelMisconfigured):
            P.invoke_active(["x"], validator=self.validator)
        self.assertEqual(self.names(), ["m1"])

    def test_missing_model_is_skipped_and_not_retried(self):
        self.script = {"m1": [RuntimeError("404 model is not found")], "m2": [RuntimeError("503")], "m3": [RuntimeError("503")]}
        with self.assertRaises(P.ModelUnavailable):
            P.invoke_active(["x"])
        self.assertEqual(self.names().count("m1"), 1)
        self.assertEqual(self.names().count("m2"), P.config.LLM_PASSES)

    def test_every_model_missing_is_a_misconfiguration(self):
        self.script = {n: [RuntimeError("404 not found")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelMisconfigured):
            P.invoke_active(["x"])

    def test_output_limit_and_key_are_passed_to_every_model(self):
        self.script = {"m1": [RuntimeError("503")], "m2": [Reply(reading())]}
        P.invoke_active(["x"], validator=self.validator, max_output_tokens=4321, api_key="customer-key")
        for _, kw in self.calls:
            self.assertEqual(kw["max_output_tokens"], 4321)
            self.assertEqual(kw["api_key"], "customer-key")

    def test_no_provider_configured(self):
        self.integrations.active_llm = lambda: None
        with self.assertRaises(P.ModelMisconfigured):
            P.invoke_active(["x"])


FREE_TIER_429 = RuntimeError(
    "Error calling model 'gemini-3.6-flash' (RESOURCE_EXHAUSTED): 429 RESOURCE_EXHAUSTED. "
    "{'error': {'code': 429, 'message': 'You exceeded your current quota, please check your plan and "
    "billing details. Quota exceeded for metric: generativelanguage.googleapis.com/"
    "generate_content_free_tier_requests, limit: 5, model: gemini-3.6-flash, description: Generate "
    "content requests per minute limit exceeded on Free Tier. Please retry in 46.20802206s.', "
    "'details': [{'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier'}, "
    "{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '46s'}]}}")

DAILY_429 = RuntimeError(
    "429 RESOURCE_EXHAUSTED. Quota exceeded for metric: generate_content_free_tier_requests, "
    "quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier, check your plan and billing details")


class RateLimits(ChainHarness):
    """Module 15: Google's per-minute limit is temporary, not a misconfiguration (live logs, 17 Nov 2026)."""

    def test_the_live_per_minute_429_is_classified_as_rate_limited_not_permanent(self):
        self.assertEqual(P._classify(FREE_TIER_429), "rate_limited")
        self.assertAlmostEqual(P.retry_after(FREE_TIER_429), 46.20802206)

    def test_a_per_day_quota_is_its_own_kind(self):
        self.assertEqual(P._classify(DAILY_429), "quota_day")

    def test_a_bad_key_is_still_permanent(self):
        self.assertEqual(P._classify(RuntimeError("400 API key not valid. API_KEY_INVALID")), "permanent")

    def test_a_rate_limited_model_does_not_stop_the_chain(self):
        self.script = {"m1": [FREE_TIER_429], "m2": [Reply(reading())]}
        _, name = P.invoke_active(["x"], validator=self.validator)
        self.assertEqual(name, "m2")

    def test_the_wait_the_provider_asks_for_is_honoured_within_the_budget(self):
        self.script = {"m1": [FREE_TIER_429, Reply(reading())], "m2": [RuntimeError("503")], "m3": [RuntimeError("503")]}
        _, name = P.invoke_active(["x"], validator=self.validator, deadline_seconds=150.0)
        self.assertEqual(name, "m1")
        self.assertEqual(len(self.sleeps), 1)
        self.assertAlmostEqual(self.sleeps[0], 46.20802206)

    def test_a_wait_longer_than_the_budget_falls_back_to_normal_backoff(self):
        self.script = {"m1": [FREE_TIER_429, Reply(reading())], "m2": [RuntimeError("503")], "m3": [RuntimeError("503")]}
        _, name = P.invoke_active(["x"], validator=self.validator, deadline_seconds=30.0)
        self.assertEqual(name, "m1")
        self.assertEqual(self.sleeps, [P.backoff_seconds(1)])

    def test_backoff_grows_exponentially_and_is_capped(self):
        self.assertEqual([P.backoff_seconds(n) for n in (1, 2, 3)], [2.0, 4.0, 8.0])
        self.assertEqual(P.backoff_seconds(1, 500.0), P.config.LLM_MAX_BACKOFF_SECONDS)

    def test_a_model_out_of_daily_quota_is_not_retried_this_request(self):
        self.script = {"m1": [DAILY_429], "m2": [RuntimeError("503")], "m3": [RuntimeError("503")]}
        with self.assertRaises(P.ModelUnavailable):
            P.invoke_active(["x"])
        self.assertEqual(self.names().count("m1"), 1)

    def test_every_model_out_of_daily_quota_is_reported_as_a_misconfiguration(self):
        self.script = {n: [DAILY_429] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelMisconfigured) as cm:
            P.invoke_active(["x"])
        self.assertIn("quota", str(cm.exception))


class Deadline(ChainHarness):
    def test_deadline_stops_further_attempts(self):
        self.cost_per_call = 60.0                                   # each model call "takes" 60 s
        self.script = {n: [RuntimeError("503 unavailable")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelUnavailable) as cm:
            P.invoke_active(["x"], deadline_seconds=100.0)
        self.assertEqual(len(self.calls), 2)                        # 60 s + 60 s exceeds 100 s: third never starts
        self.assertIn("time budget", str(cm.exception))

    def test_per_attempt_timeout_never_exceeds_time_left(self):
        self.cost_per_call = 40.0
        self.script = {n: [RuntimeError("503")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelUnavailable):
            P.invoke_active(["x"], deadline_seconds=100.0)
        timeouts = [kw["timeout"] for _, kw in self.calls]
        self.assertEqual(timeouts[0], min(config.GEMINI_TIMEOUT_SECONDS, 100.0))
        for t in timeouts:
            self.assertLessEqual(t, config.GEMINI_TIMEOUT_SECONDS)
        self.assertLessEqual(timeouts[-1], 100.0 - 40.0 * (len(timeouts) - 1))

    def test_default_budget_comes_from_config(self):
        self.cost_per_call = config.LLM_TOTAL_DEADLINE_SECONDS + 1
        self.script = {n: [RuntimeError("503")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelUnavailable):
            P.invoke_active(["x"])
        self.assertEqual(len(self.calls), 1)

    # --- Stage 2 live-test fixes -------------------------------------

    def test_attempt_timeout_raises_the_per_attempt_ceiling(self):
        self.cost_per_call = 1.0
        self.script = {"m1": [Reply(reading())]}
        P.invoke_active(["x"], validator=self.validator, deadline_seconds=220.0, attempt_timeout=100.0)
        self.assertEqual(self.calls[0][1]["timeout"], 100.0)

    def test_attempt_timeout_is_still_capped_by_time_left(self):
        self.cost_per_call = 50.0
        self.script = {n: [RuntimeError("503")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelUnavailable):
            P.invoke_active(["x"], deadline_seconds=120.0, attempt_timeout=100.0)
        timeouts = [kw["timeout"] for _, kw in self.calls]
        self.assertEqual(timeouts[0], 100.0)
        self.assertEqual(timeouts[1], 70.0)                         # 120 s budget - 50 s spent

    def test_default_ceiling_is_unchanged_without_attempt_timeout(self):
        self.script = {"m1": [Reply(reading())]}
        P.invoke_active(["x"], validator=self.validator)
        self.assertEqual(self.calls[0][1]["timeout"], min(config.GEMINI_TIMEOUT_SECONDS, config.LLM_TOTAL_DEADLINE_SECONDS))

    def test_no_attempt_starts_with_under_ten_seconds_left(self):
        # Google answers 400 to a deadline below 10 s; the live test saw it at 6 s and 5 s.
        self.cost_per_call = 45.0
        self.script = {n: [RuntimeError("503")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelUnavailable) as cm:
            P.invoke_active(["x"], deadline_seconds=100.0, attempt_timeout=45.0)
        # call 1 at t=0 (100 left), call 2 at t=45 (55 left), call 3 would start at t=90 with 10 s left
        for _, kw in self.calls:
            self.assertGreaterEqual(kw["timeout"], P.MIN_ATTEMPT_SECONDS)
        self.assertIn("time budget", str(cm.exception))

    def test_attempt_with_exactly_nine_seconds_left_is_not_made(self):
        self.cost_per_call = 91.0
        self.script = {n: [RuntimeError("503")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelUnavailable):
            P.invoke_active(["x"], deadline_seconds=100.0)
        self.assertEqual(len(self.calls), 1)                        # 9 s left after the first: stop

    def test_second_pass_needs_room_for_the_pause_and_one_attempt(self):
        self.cost_per_call = 1.0
        self.script = {n: [RuntimeError("503")] for n in ("m1", "m2", "m3")}
        with self.assertRaises(P.ModelUnavailable):
            P.invoke_active(["x"], deadline_seconds=3 + P.MIN_ATTEMPT_SECONDS + 1.0)
        self.assertEqual(len(self.calls), 3)                        # first pass only
        self.assertEqual(self.sleeps, [])

    def test_report_budget_defaults_allow_a_long_generation(self):
        self.assertGreater(config.LLM_REPORT_ATTEMPT_SECONDS, config.GEMINI_TIMEOUT_SECONDS)
        self.assertGreater(config.LLM_REPORT_DEADLINE_SECONDS, config.LLM_REPORT_ATTEMPT_SECONDS)
        self.assertGreaterEqual(config.LLM_REPORT_ATTEMPT_SECONDS, P.MIN_ATTEMPT_SECONDS)

    def test_default_fallback_chain_has_no_retired_models(self):
        # gemini-2.0-* answered 404 in the live test and only wasted round trips.
        if os.getenv("GEMINI_FALLBACK_MODELS"):
            self.skipTest("fallback chain overridden by the environment")
        for name in config.GEMINI_FALLBACK_MODELS:
            self.assertNotIn("2.0", name)
            self.assertNotIn("2.5", name)
        self.assertTrue(config.GEMINI_FALLBACK_MODELS)


class ProviderKwargs(unittest.TestCase):
    """build_chat_model must always set an explicit output limit and timeout."""

    def setUp(self):
        self.made = {}
        outer = self

        def maker(label):
            class Fake:
                def __init__(self, **kw):
                    outer.made[label] = kw
            return Fake

        self._saved = (P.ChatGoogleGenerativeAI, P.GEMINI_ADAPTER, sys.modules.get("langchain_openai"),
                       sys.modules.get("langchain_anthropic"))
        P.ChatGoogleGenerativeAI = maker("gemini")
        P.GEMINI_ADAPTER = True
        sys.modules["langchain_openai"] = types.SimpleNamespace(ChatOpenAI=maker("openai"))
        sys.modules["langchain_anthropic"] = types.SimpleNamespace(ChatAnthropic=maker("anthropic"))

    def tearDown(self):
        P.ChatGoogleGenerativeAI, P.GEMINI_ADAPTER = self._saved[0], self._saved[1]
        for name, old in (("langchain_openai", self._saved[2]), ("langchain_anthropic", self._saved[3])):
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old

    def test_gemini(self):
        P.build_chat_model(FakeResolved(), max_output_tokens=1234, timeout=9.0)
        self.assertEqual(self.made["gemini"]["max_output_tokens"], 1234)
        self.assertEqual(self.made["gemini"]["timeout"], 9.0)

    def test_defaults_come_from_config(self):
        P.build_chat_model(FakeResolved())
        self.assertEqual(self.made["gemini"]["max_output_tokens"], config.LLM_MAX_OUTPUT_TOKENS)
        self.assertEqual(self.made["gemini"]["timeout"], config.GEMINI_TIMEOUT_SECONDS)

    def test_openai_and_anthropic_use_max_tokens(self):
        r = FakeResolved(extra={})
        r.type = "openai"
        P.build_chat_model(r, max_output_tokens=777)
        self.assertEqual(self.made["openai"]["max_tokens"], 777)
        r2 = FakeResolved()
        r2.type = "anthropic"
        P.build_chat_model(r2, max_output_tokens=888)
        self.assertEqual(self.made["anthropic"]["max_tokens"], 888)       # the adapter's own default is small

    def test_legacy_get_llm_signature_accepts_the_limit(self):
        import inspect
        self.assertIn("max_output_tokens", inspect.signature(P.get_llm).parameters)


class ConfigParsing(unittest.TestCase):
    def test_junk_env_values_cannot_stop_the_server_booting(self):
        for value in ("abc", "-5", "", "  ", "1e999999", "nan"):
            os.environ["LLM_MAX_OUTPUT_TOKENS"] = value
            try:
                self.assertEqual(config._env_number("LLM_MAX_OUTPUT_TOKENS", 8192, int, 256, 65536), 8192, value)
            finally:
                os.environ.pop("LLM_MAX_OUTPUT_TOKENS", None)

    def test_valid_values_and_bounds(self):
        os.environ["X_TEST_N"] = "1000"
        try:
            self.assertEqual(config._env_number("X_TEST_N", 5, int, 1, 2000), 1000)
            self.assertEqual(config._env_number("X_TEST_N", 5, int, 1, 999), 5)
        finally:
            os.environ.pop("X_TEST_N", None)

    def test_defaults(self):
        self.assertGreaterEqual(config.LLM_MAX_OUTPUT_TOKENS, 4096)
        self.assertLess(config.CHAT_MAX_OUTPUT_TOKENS, config.LLM_MAX_OUTPUT_TOKENS)
        self.assertLess(config.LLM_TOTAL_DEADLINE_SECONDS, 2 * 3 * config.GEMINI_TIMEOUT_SECONDS)


if __name__ == "__main__":
    unittest.main()
