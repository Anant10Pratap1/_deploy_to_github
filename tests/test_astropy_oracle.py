"""
Oracle tests - activate automatically where the reference libraries exist:

  * astropy       (present inside the Docker image):  sidereal time, nutation
  * pyswisseph    (pip install pyswisseph):             Lahiri ayanamsa, nutation, houses

Neither is installed in the environment where this suite was authored, so
these tests are SKIPPED there and have not been executed by the author.
Tolerances are deliberately conservative; a failure here is real
information about the precision module, not noise.
"""
import random, unittest
import helpers
from casecount import case, close, angle_close
from jyotish import precision as P

ARC = 1 / 3600.0

try:
    import astropy.units as u
    from astropy.time import Time
    HAVE_ASTROPY = True
except Exception:
    HAVE_ASTROPY = False

try:
    import swisseph as swe
    HAVE_SWE = True
except Exception:
    HAVE_SWE = False


@unittest.skipUnless(HAVE_ASTROPY, "astropy not installed")
class AstropyOracle(unittest.TestCase):
    def test_sidereal_time_vs_astropy(self):
        rng = random.Random(1)
        for _ in range(300):
            jd = rng.uniform(2420000, 2480000)
            t = Time(jd, format="jd", scale="ut1")
            for kind, mine in (("mean", P.gmst(jd)), ("apparent", P.gast(jd))):
                ref = t.sidereal_time(kind, "greenwich").to_value(u.deg)
                angle_close(self, mine, ref, 0.15 * ARC * 15 / 15 + 0.1 * ARC, f"{kind} @ {jd}")

    def test_true_obliquity_and_nutation_vs_erfa(self):
        import erfa
        rng = random.Random(2)
        for _ in range(300):
            jd = rng.uniform(2420000, 2480000)
            dpsi, deps = erfa.nut06a(jd, 0.0)
            mdpsi, mdeps = P.nutation(jd)
            close(self, mdpsi / ARC, dpsi * 206264.80624709636, 0.05, "dpsi")
            close(self, mdeps / ARC, deps * 206264.80624709636, 0.05, "deps")
            close(self, P.mean_obliquity(jd) / ARC, erfa.obl06(jd, 0.0) * 206264.80624709636, 0.001, "obl06")


@unittest.skipUnless(HAVE_SWE, "pyswisseph not installed")
class SwissEphemerisOracle(unittest.TestCase):
    def test_lahiri_ayanamsa_vs_swiss(self):
        swe.set_sid_mode(swe.SIDM_LAHIRI)
        rng = random.Random(3)
        for _ in range(300):
            jd = rng.uniform(2420000, 2480000)
            ref_true = swe.get_ayanamsa_ut(jd)
            jdt = P.jd_tt_from_ut(jd)
            angle_close(self, P.lahiri_true(jdt), ref_true, 0.5 * ARC, f"jd {jd}")

    def test_ascendant_vs_swiss_houses(self):
        rng = random.Random(4)
        for _ in range(300):
            jd = rng.uniform(2420000, 2480000)
            lat, lon = rng.uniform(-60, 60), rng.uniform(-180, 180)
            cusps, ascmc = swe.houses(jd, lat, lon, b"W")
            a = P.chart_angles_precise(jd, lat, lon)
            angle_close(self, a["asc_tropical_deg"], ascmc[0], 1.0 * ARC, "asc")
            angle_close(self, a["mc_tropical_deg"], ascmc[1], 1.0 * ARC, "mc")


if __name__ == "__main__":
    unittest.main()
