"""
The AI Astrologer's answer path (astrologer.py): the member's chart arrives as calculated facts,
the model is asked once (no tool round-trips) with short timeouts, and the Vimshottari dasha the
facts quote is the engine's.

Runs on the offline ephemeris (tests/offline_engine); no network, no model.
"""

import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import offline_engine  # noqa: E402

BIRTH = {"name": "Test Person", "date_of_birth": "15-05-1990", "birth_time": "10:00 AM", "birth_place": "Delhi, India"}
NOW = datetime(2026, 11, 21, tzinfo=timezone.utc)


class Dasha(unittest.TestCase):
    """The facts quote the engine's own three-level timeline (report_producers.dasha_timeline)."""

    @classmethod
    def setUpClass(cls):
        offline_engine.load()

    def chain(self, when):
        import report_producers as producers
        with offline_engine.active():
            chart = producers._chart(producers.birth_from(BIRTH))
        return producers.dasha_timeline(chart, when)["chain"]

    def test_mahadasha_antardasha_pratyantardasha_follow_vimshottari(self):
        maha, antar, praty = self.chain(NOW)
        # Rahu Mahadasha (2012-2030); Rahu 2.7y, Jupiter 2.4y, Saturn 2.85y, Mercury 2.55y, Ketu 1.05y,
        # Venus 3y -> Sun antardasha from Aug 2026 (0.9y); its 4th pratyantar (Rahu) runs over 21 Nov 2026.
        self.assertEqual((maha["lord"], maha["start"].year, maha["end"].year), ("Rahu", 2012, 2030))
        self.assertEqual((antar["lord"], antar["start"].strftime("%Y-%m"), antar["end"].strftime("%Y-%m")),
                         ("Sun", "2026-08", "2027-07"))
        self.assertEqual(praty["lord"], "Rahu")
        self.assertEqual([c["lord"] for c in antar["children"]][:4], ["Sun", "Moon", "Mars", "Rahu"])

    def test_the_birth_mahadasha_is_back_dated_so_its_antardashas_keep_their_proportions(self):
        from datetime import datetime as _dt
        maha, antar, _ = self.chain(_dt(1994, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(maha["lord"], "Sun")
        self.assertLess(maha["start"].year, 1990)          # starts before birth: only the balance is lived
        self.assertEqual(antar["lord"], "Venus")            # the last antardasha of a Sun period


class Facts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        offline_engine.load()

    def test_chart_facts_carry_the_calculated_chart(self):
        import astrologer
        with offline_engine.active():
            facts = astrologer.chart_facts(BIRTH, NOW)
            import report_producers as producers
            chart = producers._chart(producers.birth_from(BIRTH))
        self.assertTrue(facts.startswith("CHART FACTS"))
        self.assertIn(f"Lagna (Ascendant): {chart['ascendant']['sign']}", facts)
        for key in ("sun", "moon", "mars", "mercury", "jupiter", "venus", "saturn", "rahu", "ketu"):
            p = chart["planets"][key]
            self.assertIn(f"{p['name']}: {p['sign']}", facts)
            self.assertIn(f"house {p['house']}", facts)
        self.assertIn("Mahadasha", facts)
        self.assertIn("Antardasha", facts)
        self.assertIn("Today's transits counted from the Moon sign", facts)

    def test_no_birth_or_a_bad_one_gives_no_facts(self):
        import astrologer
        with offline_engine.active():
            self.assertEqual(astrologer.chart_facts(None), "")
            self.assertEqual(astrologer.chart_facts(dict(BIRTH, birth_place="Atlantis")), "")


class OneFastCall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        offline_engine.load()

    def test_one_model_call_with_facts_short_timeouts_and_no_tools(self):
        import astrologer
        import llm_provider
        seen = {}

        class Reply:
            content = "Saturn in your 7th house steadies partnerships."
            usage_metadata = {"input_tokens": 1500, "output_tokens": 180}

        def fake(messages, tools=None, **kw):
            seen.update(messages=messages, tools=tools, **kw)
            return Reply(), "gemini-test"

        saved = llm_provider.invoke_active
        llm_provider.invoke_active = fake
        try:
            with offline_engine.active():
                out = astrologer._agent_answer("How is my marriage life?", [
                    {"role": "user", "content": "Namaste"}, {"role": "assistant", "content": "Namaste! Ask away."}],
                    "hi", BIRTH)
        finally:
            llm_provider.invoke_active = saved
        self.assertEqual({k: out[k] for k in ("text", "model", "usage")},
                         {"text": "Saturn in your 7th house steadies partnerships.", "model": "gemini-test",
                          "usage": {"input_tokens": 1500, "output_tokens": 180}})
        self.assertEqual(set(out["timing"]), {"prepare_ms", "model_ms"})
        self.assertEqual(seen["temperature"], 0.25)                       # the central SD_AI_TEMPERATURE
        self.assertEqual(seen["max_output_tokens"], astrologer.MODES["quick"]["tokens"])   # quick is the default
        self.assertIsNone(seen["tools"])                                  # no tool round-trips
        self.assertEqual(seen["attempt_timeout"], astrologer.ANSWER_ATTEMPT_SECONDS)
        self.assertLessEqual(seen["attempt_timeout"], 20)
        self.assertLessEqual(seen["deadline_seconds"], 60)
        self.assertEqual(seen["thinking_level"], "low")
        msgs = seen["messages"]
        self.assertIn("never recalculate", msgs[0].content.lower())        # the astrologer's own rules
        self.assertNotIn("calculate_birth_chart", msgs[0].content)        # not the tool-centred prompt
        self.assertEqual(len(msgs), 4)                                    # system, 2 history turns, question
        last = msgs[-1].content
        self.assertIn("CHART FACTS", last)
        self.assertIn("FOCUS for this question", last)                    # marriage -> 7th house etc.
        self.assertIn("7th house (marriage, partners)", last)
        self.assertIn("QUESTION: How is my marriage life?", last)
        self.assertIn("Hindi", last)                                      # the language instruction

    def test_without_a_chart_the_question_still_goes_in_one_call(self):
        import astrologer
        import llm_provider
        seen = {}

        class Reply:
            content = "Jupiter is the guru of the planets."

        def fake(messages, tools=None, **kw):
            seen["messages"] = messages
            return Reply(), "m"

        saved = llm_provider.invoke_active
        llm_provider.invoke_active = fake
        try:
            out = astrologer._agent_answer("What does Jupiter signify?", [], "en", None)
        finally:
            llm_provider.invoke_active = saved
        self.assertEqual(out["text"], "Jupiter is the guru of the planets.")
        self.assertNotIn("CHART FACTS", seen["messages"][-1].content)


class Provider(unittest.TestCase):
    def test_thinking_level_is_passed_only_when_asked(self):
        import integrations
        import llm_provider as P
        calls = []

        class Model:
            def invoke(self, messages):
                return type("R", (), {"content": "ok"})()

        def build(chosen, model_name=None, api_key=None, max_output_tokens=None, timeout=None, **extra):
            calls.append(extra)
            return Model()

        resolved = type("Res", (), {"type": "google_gemini", "label": "Gemini",
                                     "get": lambda self, k, d=None: {"model": "gemini-x", "fallback_models": ""}.get(k, d)})()
        saved = (integrations.active_llm, P.build_chat_model)
        integrations.active_llm, P.build_chat_model = (lambda: resolved), build
        try:
            P.invoke_active(["hi"])
            P.invoke_active(["hi"], thinking_level="low")
        finally:
            integrations.active_llm, P.build_chat_model = saved
        self.assertEqual(calls, [{}, {"thinking_level": "low"}])

    def test_temperature_reaches_the_model_only_when_set(self):
        import integrations
        import llm_provider as P
        calls = []

        class Model:
            def invoke(self, messages):
                return type("R", (), {"content": "ok"})()

        def build(chosen, model_name=None, api_key=None, max_output_tokens=None, timeout=None, **extra):
            calls.append(extra)
            return Model()

        resolved = type("Res", (), {"type": "google_gemini", "label": "Gemini",
                                     "get": lambda self, k, d=None: {"model": "gemini-x", "fallback_models": ""}.get(k, d)})()
        saved = (integrations.active_llm, P.build_chat_model)
        integrations.active_llm, P.build_chat_model = (lambda: resolved), build
        try:
            P.invoke_active(["hi"], temperature=0.25)
        finally:
            integrations.active_llm, P.build_chat_model = saved
        self.assertEqual(calls, [{"temperature": 0.25}])

    def test_prefer_puts_the_fast_model_first_and_keeps_the_rest_as_fallbacks(self):
        import integrations
        import llm_provider as P
        tried = []

        class Model:
            def __init__(self, name):
                self.name = name

            def invoke(self, messages):
                if self.name == "lite":
                    raise RuntimeError("504 DEADLINE_EXCEEDED")
                return type("R", (), {"content": "ok"})()

        def build(chosen, model_name=None, **kw):
            tried.append(model_name)
            return Model(model_name)

        chain = {"model": "flash", "fallback_models": "flash-old,lite"}
        resolved = type("Res", (), {"type": "google_gemini", "label": "Gemini",
                                     "get": lambda self, k, d=None: chain.get(k, d)})()
        saved = (integrations.active_llm, P.build_chat_model)
        integrations.active_llm, P.build_chat_model = (lambda: resolved), build
        try:
            _, used = P.invoke_active(["hi"], prefer=["lite", "not-in-chain"])
        finally:
            integrations.active_llm, P.build_chat_model = saved
        self.assertEqual(tried, ["lite", "flash"])            # lite first; on failure, the usual order
        self.assertEqual(used, "flash")

    def test_quick_answers_prefer_the_configured_fast_models(self):
        import astrologer
        import llm_provider
        seen = {}

        def fake(messages, **kw):
            seen.update(kw)
            return type("R", (), {"content": "ok", "usage_metadata": {}})(), "m"

        saved = llm_provider.invoke_active
        llm_provider.invoke_active = fake
        try:
            astrologer._agent_answer("When will my career improve?", [], "en", None, "quick")
            import config
            self.assertEqual(seen["prefer"], config.AI_QUICK_MODELS)
            astrologer._agent_answer("When will my career improve?", [], "en", None, "detailed")
            self.assertIsNone(seen["prefer"])
        finally:
            llm_provider.invoke_active = saved


class Modes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        offline_engine.load()

    def test_detailed_mode_allows_a_longer_answer_and_more_reference(self):
        import astrologer
        self.assertLess(astrologer.MODES["quick"]["tokens"], astrologer.MODES["detailed"]["tokens"])
        self.assertGreaterEqual(astrologer.MODES["quick"]["tokens"], 500)   # never so short it cuts off
        with offline_engine.active():
            q = astrologer.build_messages("Career?", [], "en", BIRTH, "quick")
            d = astrologer.build_messages("Career?", [], "en", BIRTH, "detailed")
        self.assertIn("100-180 words", q[0].content)
        self.assertIn("250-450 words", d[0].content)

    def test_focus_picks_the_houses_the_question_is_about(self):
        import astrologer
        import report_producers as producers
        with offline_engine.active():
            chart = producers._chart(producers.birth_from(BIRTH))
        career = "\n".join(astrologer.question_focus("Will I get a promotion at my job?", chart))
        self.assertIn("10th house (career, status)", career)
        asc = astrologer.SIGN_ORDER.index(chart["ascendant"]["sign"])
        self.assertIn(f"10th house (career, status): {astrologer.SIGN_ORDER[(asc + 9) % 12]}", career)
        lord = astrologer.SIGN_LORDS[(asc + 9) % 12]
        lord_house = next(p["house"] for p in chart["planets"].values() if p["name"] == lord)
        self.assertIn(f"lord {lord} in house {lord_house}", career)
        self.assertEqual(astrologer.question_focus("What does Jupiter signify?", chart), [])

    def test_follow_up_questions_reuse_the_calculated_chart(self):
        import astrologer
        import report_producers as producers
        astrologer._CHARTS.clear()
        calls = []
        real = producers._chart

        def counting(b):
            calls.append(b)
            return real(b)
        producers._chart = counting
        try:
            with offline_engine.active():
                astrologer.chart_facts(BIRTH, NOW)
                astrologer.chart_facts(dict(BIRTH, birth_place="delhi, india"), NOW)
                astrologer.chart_facts(dict(BIRTH, name="Someone Else"), NOW)
        finally:
            producers._chart = real
        self.assertEqual(len(calls), 2)                     # same birth reused; a different person is not


if __name__ == "__main__":
    unittest.main()
