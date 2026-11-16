"""
Stage 2 / Batch B: pure functions in astro.py, tested without astropy (the
heavy packages are stubbed only if absent - see tests/stubs.py).

* calculate_ascendant: the Stage 1 finding that the command-line engine
  returned the Descendant (180 degrees off).
* house / sign / nakshatra / pada boundaries.
"""
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import stubs  # noqa: E402

astro = stubs.import_astro()
import angles  # noqa: E402
from casecount import case, angle_close  # noqa: E402
from fixtures_engine import FIXTURES  # noqa: E402


class _TT:
    def __init__(self, jd):
        self.jd = jd


class FakeTime:
    """Just enough of an astropy Time for calculate_ascendant."""
    def __init__(self, jd_ut, jd_tt):
        self.jd = jd_ut
        self.tt = _TT(jd_tt)


class AscendantIsNotTheDescendant(unittest.TestCase):
    def test_equator_geometry_four_cases(self):
        """LST theta at the equator: Asc = 90, 180, 270, 0 (pure geometry, no ephemeris)."""
        for lst, expected in ((0, 90), (90, 180), (180, 270), (270, 0)):
            got = angles.ascendant_tropical(lst, 0.0, 23.4392911)
            angle_close(self, got, expected, 1e-6)

    def test_matches_independent_precision_module_for_all_21_births(self):
        """Second, independently written implementation (jyotish.precision) agrees to a micro-arcsecond-ish."""
        from jyotish import precision as P
        for f in FIXTURES:
            t = FakeTime(f["jd"], f["jdt"])
            got = astro.calculate_ascendant(t, f["lat"], f["lon"])
            want = P.chart_angles_precise(f["jd"], f["lat"], f["lon"], f["jdt"])["asc_tropical_deg"]
            angle_close(self, got, want, 1e-6, f["name"])

    def test_matches_recorded_engine_output_within_nutation(self):
        """
        The fixtures were captured from the service with MEAN sidereal time and obliquity;
        the engine now uses apparent values; nutation moves the rising degree by up to ~25 arcsec at mid latitudes.
        """
        for f in FIXTURES:
            t = FakeTime(f["jd"], f["jdt"])
            got = astro.calculate_ascendant(t, f["lat"], f["lon"])
            angle_close(self, got, f["asc_t"], 40.0 / 3600.0, f["name"])

    def test_formula_reproduces_recorded_output_from_the_recorded_inputs(self):
        """Feeding the engine's own recorded LST and obliquity gives back its recorded Ascendant."""
        for f in FIXTURES:
            angle_close(self, angles.ascendant_tropical(f["lst"], f["lat"], f["eps"]),
                        f["asc_t"], 0.5 / 3600.0, f["name"])

    def test_is_not_180_degrees_away_from_the_fixtures(self):
        for f in FIXTURES:
            t = FakeTime(f["jd"], f["jdt"])
            got = astro.calculate_ascendant(t, f["lat"], f["lon"])
            d = abs((got - (f["asc_t"] + 180.0) + 180.0) % 360.0 - 180.0)
            case(self, d > 1.0, f["name"])

    def test_sidereal_ascendant_sign_matches_fixtures(self):
        """The Lagna sign (what a person actually sees) matches the service for every fixture."""
        for f in FIXTURES:
            t = FakeTime(f["jd"], f["jdt"])
            sid = astro.normalize_degree(astro.calculate_ascendant(t, f["lat"], f["lon"]) - f["ay"])
            case(self, int(sid // 30) == int(f["asc_s"] // 30), f["name"])

    def test_midheaven_falls_in_the_tenth_house(self):
        """Independent cross-check: with a correct Lagna the MC sits near the 10th."""
        for f in FIXTURES:
            if abs(f["lat"]) > 60:
                continue
            asc_sign = int(astro.normalize_degree(
                astro.calculate_ascendant(FakeTime(f["jd"], f["jdt"]), f["lat"], f["lon"]) - f["ay"]) // 30)
            mc_sign = int(astro.normalize_degree(f["mc_t"] - f["ay"]) // 30)
            house = (mc_sign - asc_sign) % 12 + 1
            case(self, house in (9, 10, 11), f"{f['name']}: MC in house {house}")

    def test_range(self):
        import random
        rng = random.Random(7)
        for _ in range(500):
            jd = rng.uniform(2415020, 2488070)
            v = astro.calculate_ascendant(FakeTime(jd, jd + 0.0008), rng.uniform(-65, 65), rng.uniform(-180, 180))
            case(self, 0.0 <= v < 360.0, v)


class SignsHousesNakshatras(unittest.TestCase):
    def test_normalize_degree(self):
        for x, want in ((0, 0), (360, 0), (-1, 359), (725.5, 5.5), (359.9999, 359.9999)):
            angle_close(self, astro.normalize_degree(x), want, 1e-9)

    def test_sign_boundaries(self):
        names = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra",
                 "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
        for i, name in enumerate(names):
            s, d = astro.longitude_to_sign(i * 30 + 0.0001)
            case(self, s == name and abs(d - 0.0001) < 1e-6, name)
            s, _ = astro.longitude_to_sign(i * 30 + 29.9999)
            case(self, s == name, name + " end")
        self.assertEqual(astro.longitude_to_sign(360.0)[0], "Aries")

    def test_whole_sign_houses(self):
        for asc_sign in range(12):
            for planet_sign in range(12):
                h = astro.calculate_house(planet_sign * 30 + 10, asc_sign * 30 + 25)
                case(self, h == (planet_sign - asc_sign) % 12 + 1, f"{asc_sign}/{planet_sign}")

    def test_nakshatra_and_pada_boundaries(self):
        width = 360 / 27
        for i in range(27):
            start = i * width
            for k in range(4):
                lon = start + k * width / 4 + 0.001
                n = astro.longitude_to_nakshatra(lon)
                case(self, n["name"] == astro.NAKSHATRAS[i] and n["pada"] == k + 1, f"{i}/{k}")
        self.assertEqual(astro.longitude_to_nakshatra(0.0)["name"], "Ashwini")
        self.assertEqual(astro.longitude_to_nakshatra(359.99)["name"], "Revati")
        self.assertEqual(astro.longitude_to_nakshatra(359.99)["pada"], 4)

    def test_nakshatra_lords_follow_vimshottari_cycle(self):
        cycle = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"]
        for i in range(27):
            lon = i * 360 / 27 + 1.0
            case(self, astro.longitude_to_nakshatra(lon)["lord"] == cycle[i % 9], i)


if __name__ == "__main__":
    unittest.main()
