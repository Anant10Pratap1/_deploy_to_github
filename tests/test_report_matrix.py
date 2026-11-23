"""
Report-by-report matrix: every report in the catalogue, generated for several births (different
places, a leap day, India's wartime clock, a London daylight-saving birth), checked with the
same validator the app uses, plus invalid inputs. Model-written sections are mocked here (the
model's own behaviour is covered by test_llm_reports / test_astrologer); everything calculated
comes from the real engine on the offline ephemeris.

Writes tests/report_matrix.md (report x birth -> PASS/FAIL).
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import offline_engine  # noqa: E402

BIRTHS = {
    "Delhi 1990": {"name": "Asha", "date_of_birth": "15-05-1990", "birth_time": "10:00 AM", "birth_place": "Delhi, India"},
    "Mumbai leap day": {"name": "Ravi", "date_of_birth": "29-02-2000", "birth_time": "11:59 PM", "birth_place": "Mumbai, India"},
    "Chennai 1943": {"name": "Meena", "date_of_birth": "10-03-1943", "birth_time": "06:15 AM", "birth_place": "Chennai, India"},
    "London BST": {"name": "Tom", "date_of_birth": "15-07-1985", "birth_time": "02:30 PM", "birth_place": "London, UK"},
    "Lucknow midnight": {"name": "Neha", "date_of_birth": "01-01-2001", "birth_time": "12:00 AM", "birth_place": "Lucknow, India"},
}
PARTNER = {"partner_name": "Kiran", "partner_date_of_birth": "20-08-1992", "partner_birth_time": "06:30 AM",
           "partner_birth_place": "Varanasi, India"}


def fake_model_text(*a, **k):
    raise AssertionError("not used")


class Matrix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        offline_engine.load()
        cls.rows = []

    @classmethod
    def tearDownClass(cls):
        names = list(BIRTHS)
        lines = ["# Report matrix (offline ephemeris; model text mocked)", "",
                 "| Report | " + " | ".join(names) + " |", "| --- |" + " --- |" * len(names)]
        by = {}
        for rid, birth, status in cls.rows:
            by.setdefault(rid, {})[birth] = status
        for rid, cells in by.items():
            lines.append(f"| {rid} | " + " | ".join(cells.get(n, "-") for n in names) + " |")
        with open(os.path.join(HERE, "report_matrix.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def produce(self, report, inputs):
        import report_producers as RP
        if report.needs == "kundli":
            chart = RP._chart(RP.birth_from(inputs))
            return RP.preview(report.id, chart, True)
        return RP.PRODUCERS[report.id](inputs)

    def test_every_report_for_every_birth(self):
        import catalog
        import report_producers as RP
        import llm_provider

        class Reply:
            # A written section long enough for the report validators, in the shape they expect.
            content = ("## Overview\n" + "Your chart's calculated placements are read here in the classical way. " * 12 +
                       "\n## Guidance\n" + "Steady effort under the running dasha brings results. " * 12)
            usage_metadata = {"input_tokens": 1000, "output_tokens": 400}

        import test_llm_hardening as H                  # the same model stand-in the model tests use
        saved = llm_provider.invoke_active

        def model(messages, **kw):
            # The Complete Life Reading asks for its 14 numbered sections; the others take prose.
            text = " ".join(str(getattr(m, "content", m)) for m in messages)
            return (H.Reply(H.reading()) if "## 1." in text or "14" in text and "section" in text.lower()
                    else Reply()), "mock-model"
        llm_provider.invoke_active = model
        failures = []
        try:
            with offline_engine.active():
                for report in catalog.REPORTS:
                    for label, birth in BIRTHS.items():
                        inputs = dict(birth, **(PARTNER if report.needs == "two_births" else {}))
                        try:
                            out = self.produce(report, inputs)
                            problems = RP.validate(report.id, out) if report.needs != "kundli" else []
                            ok = bool(out) and not problems and (out.get("blocks") or out.get("details") or out.get("visible"))
                            status = "PASS" if ok else f"FAIL ({','.join(problems) or 'empty'})"
                        except Exception as error:                      # recorded, then asserted below
                            status = f"FAIL ({type(error).__name__}: {str(error)[:60]})"
                        self.rows.append((report.id, label, status))
                        if status != "PASS":
                            failures.append(f"{report.id} / {label}: {status}")
        finally:
            llm_provider.invoke_active = saved
        self.assertEqual(failures, [], "\n".join(failures))
        self.assertEqual(len({r[0] for r in self.rows}), len(catalog.REPORTS))

    def test_invalid_inputs_are_refused_with_a_message(self):
        import catalog
        import report_producers as RP
        bad = [({"date_of_birth": "31-02-1990"}, "does not exist"), ({"date_of_birth": "01-01-2199"}, "future"),
               ({"birth_time": ""}, "birth time"), ({"birth_place": ""}, "place of birth"), ({"name": ""}, "name")]
        with offline_engine.active():
            for report in catalog.REPORTS:
                if report.needs == "kundli":
                    continue
                for change, words in bad:
                    inputs = dict(BIRTHS["Delhi 1990"], **change)
                    if report.needs == "two_births":
                        inputs.update(PARTNER)
                    with self.assertRaises(RP.InputInvalid, msg=f"{report.id} {change}") as caught:
                        RP.PRODUCERS[report.id](inputs)
                    self.assertIn(words, str(caught.exception).lower(), f"{report.id} {change}")


if __name__ == "__main__":
    unittest.main()
