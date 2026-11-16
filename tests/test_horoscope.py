"""
Stage 2 / Batch B: horoscope.py (Gochara) had no tests. The astropy-backed
transit ephemeris is replaced by a fixed table of positions, so everything
else (house-from-Moon arithmetic, classical favourable tables, Chandrashtama,
period focus, yoga filtering) is tested exactly.
"""
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import stubs  # noqa: E402

stubs.import_astro()
H = stubs.import_with_stubs("horoscope")
astro = sys.modules["astro"]
from casecount import case  # noqa: E402

SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra", "Scorpio",
         "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
KEYS = ["sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn", "rahu", "ketu"]


def fake_positions(signs):
    """signs: {key: sign index}"""
    out = {}
    for k in KEYS:
        out[k] = {"sign": SIGNS[signs[k]], "degree": 12.3456, "sidereal": signs[k] * 30 + 12.3456,
                  "nakshatra": {"name": "Ashwini", "pada": 1}, "retrograde": k in ("rahu", "ketu")}
    return out


def natal(moon_sign=0, yogas=None, dasha_lord="Jupiter"):
    chart = {"planets": {"moon": {"sign": SIGNS[moon_sign]}},
             "birth_profile": {"latitude": 28.4, "longitude": 77.8}}
    if yogas is not None:
        chart["yogas"] = {"yogas": yogas}
    if dasha_lord:
        chart["dasha"] = {"current": {"lord": dasha_lord}}
    return chart


class Patched(unittest.TestCase):
    def setUp(self):
        self._orig = H._transit_positions
        self.positions = {k: 0 for k in KEYS}
        H._transit_positions = lambda as_of, lat, lon: fake_positions(self.positions)

    def tearDown(self):
        H._transit_positions = self._orig


class Tables(unittest.TestCase):
    def test_classical_gochara_table_matches_raman_ch34(self):
        want = {"sun": {3, 6, 10, 11}, "mars": {3, 6, 10, 11}, "mercury": {2, 4, 6, 8, 10, 11},
                "jupiter": {2, 5, 7, 9, 11}, "venus": {1, 2, 3, 4, 5, 8, 9, 11, 12}, "saturn": {3, 6, 11}}
        for k, v in want.items():
            self.assertEqual(H.FAVORABLE_HOUSES_FROM_MOON[k], v, k)

    def test_node_convention_documented_and_present(self):
        self.assertEqual(H.FAVORABLE_HOUSES_FROM_MOON["rahu"], H.FAVORABLE_HOUSES_FROM_MOON["saturn"])
        self.assertEqual(H.FAVORABLE_HOUSES_FROM_MOON["ketu"], H.FAVORABLE_HOUSES_FROM_MOON["mars"])
        self.assertNotIn("moon", H.FAVORABLE_HOUSES_FROM_MOON)          # judged by Chandrashtama instead

    def test_all_houses_in_range(self):
        for k, v in H.FAVORABLE_HOUSES_FROM_MOON.items():
            self.assertTrue(v and all(1 <= h <= 12 for h in v), k)

    def test_period_focus_planets_exist_and_periods_differ(self):
        for period, planets in H.PERIOD_FOCUS.items():
            for p in planets:
                self.assertIn(p, KEYS)
        self.assertNotIn("moon", H.PERIOD_FOCUS["yearly"])
        self.assertNotIn("jupiter", H.PERIOD_FOCUS["daily"])
        self.assertEqual(set(H.PERIOD_FOCUS), {"daily", "monthly", "yearly"})


class HouseFromMoon(unittest.TestCase):
    def test_all_144_pairs(self):
        for m in range(12):
            for t in range(12):
                case(self, H._house_from_moon(SIGNS[m], SIGNS[t]) == (t - m) % 12 + 1, (m, t))

    def test_same_sign_is_first_and_wraparound(self):
        self.assertEqual(H._house_from_moon("Pisces", "Pisces"), 1)
        self.assertEqual(H._house_from_moon("Pisces", "Aries"), 2)
        self.assertEqual(H._house_from_moon("Aries", "Pisces"), 12)
        self.assertEqual(H._house_from_moon("Cancer", "Aquarius"), 8)

    def test_unknown_sign_raises(self):
        with self.assertRaises(ValueError):
            H._house_from_moon("Aries", "Ophiuchus")


class Gochara(Patched):
    def test_favourable_flag_for_every_planet_and_every_house(self):
        for planet in ("sun", "mercury", "venus", "mars", "jupiter", "saturn", "rahu", "ketu"):
            for offset in range(12):
                self.positions = {k: 0 for k in KEYS}
                self.positions[planet] = offset                       # natal Moon in Aries(0)
                g = H.compute_gochara(natal(0))
                t = g["transits"][planet]
                case(self, t["house_from_moon"] == offset + 1, (planet, offset))
                case(self, t["favorable"] == ((offset + 1) in H.FAVORABLE_HOUSES_FROM_MOON[planet]), (planet, offset))

    def test_moon_is_not_judged_by_table_but_chandrashtama(self):
        for offset in range(12):
            self.positions = {k: 0 for k in KEYS}
            self.positions["moon"] = offset
            g = H.compute_gochara(natal(0))
            case(self, g["transits"]["moon"]["favorable"] is None, offset)
            case(self, g["chandrashtama"] == (offset == 7), offset)

    def test_chandrashtama_relative_to_the_natal_moon_not_to_aries(self):
        self.positions = {k: 0 for k in KEYS}
        self.positions["moon"] = 11               # transit Pisces
        self.assertTrue(H.compute_gochara(natal(4))["chandrashtama"])      # natal Leo -> Pisces is the 8th
        self.assertFalse(H.compute_gochara(natal(0))["chandrashtama"])

    def test_output_shape_and_rounding(self):
        g = H.compute_gochara(natal(3), as_of=datetime(2026, 11, 15, 6, 0, tzinfo=timezone.utc))
        self.assertEqual(g["natal_moon_sign"], "Cancer")
        self.assertTrue(g["as_of"].startswith("2026-11-15T06:00"))
        self.assertEqual(set(g["transits"]), set(KEYS))
        self.assertEqual(g["transits"]["sun"]["degree"], 12.35)
        self.assertTrue(g["transits"]["rahu"]["retrograde"])
        self.assertFalse(g["transits"]["sun"]["retrograde"])

    def test_default_as_of_is_now_utc(self):
        before = datetime.now(timezone.utc)
        g = H.compute_gochara(natal(0))
        stamp = datetime.fromisoformat(g["as_of"])
        self.assertGreaterEqual(stamp, before)
        self.assertIsNotNone(stamp.tzinfo)

    def test_birth_coordinates_are_what_is_passed_to_the_ephemeris(self):
        seen = {}
        H._transit_positions = lambda as_of, lat, lon: (seen.update(lat=lat, lon=lon) or fake_positions(self.positions))
        H.compute_gochara(natal(0))
        self.assertEqual((seen["lat"], seen["lon"]), (28.4, 77.8))


class Horoscope(Patched):
    def test_rejects_unknown_period(self):
        for bad in ("hourly", "week", "daily,monthly", "yearly "[:-1] + "x"):
            with self.assertRaises(ValueError, msg=bad):
                H.compute_horoscope(natal(0), bad)

    def test_period_is_case_and_space_insensitive_and_defaults_to_daily(self):
        self.assertEqual(H.compute_horoscope(natal(0), " Monthly ")["period"], "monthly")
        self.assertEqual(H.compute_horoscope(natal(0), None)["period"], "daily")
        self.assertEqual(H.compute_horoscope(natal(0), "")["period"], "daily")

    def test_focus_transits_follow_the_period(self):
        for period, planets in H.PERIOD_FOCUS.items():
            r = H.compute_horoscope(natal(0), period)
            self.assertEqual(set(r["focus_transits"]), set(planets), period)
            self.assertEqual(set(r["all_transits"]), set(KEYS))

    def test_only_active_yogas_are_kept(self):
        yogas = [{"name": "A", "active_this_dasha": True}, {"name": "B", "active_this_dasha": False},
                 {"name": "C"}]
        r = H.compute_horoscope(natal(0, yogas=yogas), "daily")
        self.assertEqual([y["name"] for y in r["active_yogas"]], ["A"])

    def test_missing_yogas_and_dasha_are_tolerated(self):
        r = H.compute_horoscope(natal(0, yogas=None, dasha_lord=None), "yearly")
        self.assertEqual(r["active_yogas"], [])
        self.assertIsNone(r["current_dasha_lord"])
        chart = natal(0)
        chart["dasha"] = {"current": None}
        self.assertIsNone(H.compute_horoscope(chart, "daily")["current_dasha_lord"])

    def test_dasha_lord_passed_through(self):
        self.assertEqual(H.compute_horoscope(natal(0, dasha_lord="Saturn"), "daily")["current_dasha_lord"], "Saturn")

    def test_chandrashtama_surfaces_in_daily_reading(self):
        self.positions = {k: 0 for k in KEYS}
        self.positions["moon"] = 7
        self.assertTrue(H.compute_horoscope(natal(0), "daily")["chandrashtama"])


class NaiveVersusAwareTimes(unittest.TestCase):
    """_transit_positions normalises an aware datetime to naive UTC before building an astropy Time."""

    def test_source_does_the_conversion(self):
        import inspect
        src = inspect.getsource(H._transit_positions)
        self.assertIn("astimezone(timezone.utc)", src)


if __name__ == "__main__":
    unittest.main()
