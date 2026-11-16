"""
Golden tests: jyotish.precision and friends vs REAL output of the live
Sanatan Drishti engine (astropy ephemeris) for 21 births, including the
owner's. The fixtures were harvested from the running service.
"""
import unittest
import helpers
from casecount import case, close, angle_close
from fixtures_engine import FIXTURES
from jyotish import precision as P, dasha, ephem_approx as E, core

ARC = 1 / 3600.0


class GoldenAgainstEngine(unittest.TestCase):
    def test_fixture_count(self):
        self.assertEqual(len(FIXTURES), 21)

    def test_obliquity_vs_engine_mean(self):
        for f in FIXTURES:
            # engine uses Meeus IAU1976 mean obliquity; IAU2006 differs by < 0.06"
            close(self, P.mean_obliquity(f["jdt"]), f["eps"], 0.06 * ARC + 1e-6, f["name"])

    def test_gmst_vs_engine(self):
        for f in FIXTURES:
            # fixture JD has 6 decimals (+-0.043 s => +-0.65") plus IAU1982/2006 difference
            angle_close(self, P.gmst(f["jd"], f["jdt"]), f["gst"], 1.2 * ARC, f["name"])

    def test_lst_vs_engine(self):
        for f in FIXTURES:
            angle_close(self, P.gmst(f["jd"], f["jdt"]) + f["lon"], f["lst"], 1.2 * ARC, f["name"])

    def test_mean_ayanamsa_vs_engine_linear(self):
        worst = 0
        for f in FIXTURES:
            a = P.chart_angles_precise(f["jd"], f["lat"], f["lon"], f["jdt"])
            d = abs(a["ayanamsa_mean_deg"] - f["ay"]) / ARC
            worst = max(worst, d)
            case(self, d < 2.5, f"{f['name']}: mean ayanamsa differs {d:.2f}\" from engine's linear formula")
        self.assertGreater(worst, 0.5)   # the old formula really was off by arc-seconds

    def test_midheaven_vs_engine_within_nutation(self):
        for f in FIXTURES:
            a = P.chart_angles_precise(f["jd"], f["lat"], f["lon"], f["jdt"])
            dpsi = abs(a["nutation_longitude_deg"])
            # engine MC uses mean sidereal time & mean obliquity; the difference is
            # nutation-scale (a few arc-seconds), never more than 20".
            angle_close(self, a["mc_tropical_deg"], f["mc_t"], 20.0 * ARC, f["name"])

    def test_ascendant_vs_engine_within_nutation(self):
        for f in FIXTURES:
            a = P.chart_angles_precise(f["jd"], f["lat"], f["lon"], f["jdt"])
            angle_close(self, a["asc_sidereal_deg"], f["asc_s"], 12.0 * ARC, f["name"])

    def test_ascendant_from_mean_inputs_reproduces_engine(self):
        """With the engine's own (mean) inputs our formula reproduces its Ascendant to < 0.5 arcsec."""
        for f in FIXTURES:
            asc = P.ascendant_from_ramc(f["lst"], f["lat"], f["eps"])
            angle_close(self, asc, f["asc_t"], 0.5 * ARC, f["name"])
            angle_close(self, P.midheaven_from_ramc(f["lst"], f["eps"]), f["mc_t"], 0.5 * ARC, f["name"])

    def test_planets_sidereal_equals_tropical_minus_engine_ayanamsa(self):
        for f in FIXTURES:
            for name, (trop, sid, spd) in f["pl"].items():
                angle_close(self, trop - f["ay"], sid, 2e-6, f"{f['name']} {name}")
                case(self, abs(spd) < 16)

    def test_rahu_is_mean_node_polynomial(self):
        for f in FIXTURES:
            T = (f["jdt"] - 2451545.0) / 36525.0
            om = (125.04452 - 1934.136261 * T + 0.0020708 * T * T + T ** 3 / 450000.0) % 360
            angle_close(self, f["pl"]["rahu"][0], om, 2e-5, f["name"])

    def test_dasha_balance_matches_engine(self):
        for f in FIXTURES:
            mb = dasha.moon_balance(f["pl"]["moon"][1])
            self.assertEqual(mb["lord"], f["dasha"][0], f["name"])
            close(self, mb["balance_years"], f["dasha"][1], 1e-4, f["name"])

    def test_approx_ephemeris_error_bounds(self):
        bounds = {"Sun": 0.03, "Moon": 0.12, "Mercury": 0.04, "Venus": 0.04, "Mars": 0.04,
                  "Jupiter": 0.25, "Saturn": 0.30, "Rahu": 0.001}
        for f in FIXTURES:
            pos = E.sidereal_positions(f["jdt"])
            for name, (trop, sid, spd) in f["pl"].items():
                n = name.capitalize()
                angle_close(self, pos[n], sid, bounds[n] + 0.01, f"{f['name']} {n}")

    def test_owner_chart_known_facts(self):
        u = FIXTURES[-1]
        self.assertEqual(int(u["asc_s"] // 30), 0)        # Aries lagna
        self.assertEqual(int(u["pl"]["sun"][1] // 30), 7)   # Sun in Scorpio
        self.assertEqual(int(u["pl"]["mars"][1] // 30), 8)  # Mars in Sagittarius
        self.assertEqual(int(u["pl"]["moon"][1] // 30), 10) # Moon in Aquarius
        self.assertEqual(P.nakshatra_position(u["pl"]["moon"][1])["name"], "Dhanishtha")
        self.assertEqual(u["dasha"][0], "Mars")


if __name__ == "__main__":
    unittest.main()
