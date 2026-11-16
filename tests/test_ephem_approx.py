"""
Stage 2 / Batch B: the approximate ephemeris used for forecasts. The module
docstring used to cite this test file but it did not exist; now the stated
bounds are measured against the real engine's golden charts, and the
forecast carries a precision statement.
"""
import os
import sys
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from casecount import case  # noqa: E402
from fixtures_engine import FIXTURES  # noqa: E402
from jyotish import ephem_approx as E, timing as T, insights as I  # noqa: E402


def sep(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


class MeasuredAgainstEngine(unittest.TestCase):
    def test_every_graha_within_published_bound_on_all_21_charts(self):
        worst = {}
        for f in FIXTURES:
            pos = E.sidereal_positions(f["jdt"])
            for key, (_tr, sid, _mot) in f["pl"].items():
                name = key.capitalize()
                d = sep(pos[name], sid)
                worst[name] = max(worst.get(name, 0.0), d)
                case(self, d <= E.ACCURACY_BOUNDS_DEG[name],
                     f"{f['name']} {name}: {d:.4f} > {E.ACCURACY_BOUNDS_DEG[name]}")
        self.assertEqual(set(worst), {"Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Rahu"})

    def test_ketu_is_opposite_rahu(self):
        for f in FIXTURES:
            pos = E.sidereal_positions(f["jdt"])
            case(self, sep(pos["Ketu"], pos["Rahu"] + 180.0) < 1e-9, f["name"])

    def test_bounds_are_not_vacuous(self):
        """A bound 10x looser than the worst observed error would hide regressions."""
        worst = {}
        for f in FIXTURES:
            pos = E.sidereal_positions(f["jdt"])
            for key, (_t, sid, _m) in f["pl"].items():
                worst[key.capitalize()] = max(worst.get(key.capitalize(), 0.0), sep(pos[key.capitalize()], sid))
        for name in ("Sun", "Moon", "Jupiter", "Saturn"):
            self.assertLess(E.ACCURACY_BOUNDS_DEG[name], 10 * max(worst[name], 0.01), name)

    def test_sign_of_jupiter_and_saturn_for_a_known_date(self):
        """Independent fact: on 2024-01-01 Jupiter was in sidereal Aries (Mesha), Saturn in Aquarius (Kumbha)."""
        pos = E.positions_at(datetime(2024, 1, 1, 12, 0))
        self.assertEqual(int(pos["Jupiter"] // 30), 0)
        self.assertEqual(int(pos["Saturn"] // 30), 10)

    def test_positions_always_in_range(self):
        for year in range(1850, 2051, 5):
            for month in (1, 4, 7, 10):
                for name, v in E.positions_at(datetime(year, month, 15)).items():
                    case(self, 0.0 <= v < 360.0, f"{year}-{month} {name}")


class ForecastPrecisionLabel(unittest.TestCase):
    def test_note_contents(self):
        n = T.precision_note(datetime(2026, 11, 1), 96)
        self.assertEqual(n["max_error_deg"], 0.30)
        self.assertIn("month", n["resolution"])
        self.assertFalse(n["beyond_validity"])                      # Nov 2026 + 96 months = Nov 2034
        self.assertIn("not predictions of fact", n["statement"])

    def test_horizon_past_2050_is_flagged(self):
        n = T.precision_note(datetime(2026, 11, 1), 360)            # to 2056
        self.assertTrue(n["beyond_validity"])
        self.assertIn("2050", n["statement"])
        self.assertFalse(T.precision_note(datetime(2040, 1, 1), 120)["beyond_validity"])   # ends 2050-01
        self.assertTrue(T.precision_note(datetime(2040, 1, 1), 133)["beyond_validity"])

    def test_custom_positions_function_is_not_labelled_approximate(self):
        n = T.precision_note(datetime(2026, 11, 1), 360, approximate=False)
        self.assertIsNone(n["max_error_deg"])
        self.assertFalse(n["beyond_validity"])
        self.assertEqual(n["positions"], "caller-supplied positions")

    def test_forecast_and_rendered_section_carry_the_label(self):
        import helpers
        chart = helpers.lite(FIXTURES[-1])
        f = T.forecast(chart, "career", datetime(2026, 11, 1), 24)
        self.assertIn("precision", f)
        self.assertEqual(f["precision"]["max_error_deg"], 0.30)
        ins = I.build(chart, now=datetime(2026, 11, 15), horizon_months=24)
        for area, fc in ins["forecast"].items():
            case(self, fc["precision"]["resolution"].startswith("calendar month"), area)
        texts = {s["id"]: s["text"] for s in I.sections(ins)}
        for area in ins["forecast"]:
            case(self, "Precision: Windows are month-level" in texts[f"timing_{area}"], area)

    def test_custom_positions_fn_marks_forecast_not_approximate(self):
        import helpers
        chart = helpers.lite(FIXTURES[-1])
        f = T.forecast(chart, "career", datetime(2026, 11, 1), 12, positions_fn=E.positions_at)
        self.assertIsNone(f["precision"]["max_error_deg"])


if __name__ == "__main__":
    unittest.main()
