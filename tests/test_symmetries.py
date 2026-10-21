"""Symmetry / metamorphic tests: transformations whose effect on the output is known exactly."""
import random, unittest
from datetime import datetime
import helpers
from casecount import case, close, angle_close
from jyotish import core, vargas as V, precision as P, synth, strength as S, features as F, dasha as D, traits as T


class RotationSymmetry(unittest.TestCase):
    def test_varga_shift_when_longitude_rotated_by_whole_signs(self):
        rng = random.Random(1)
        rules = {6: {1: 6, 3: 6, 4: 6, 7: 6, 9: 6, 10: 6, 12: 6, 60: 6, 2: 0, 16: 0, 20: 0, 24: 0, 40: 0, 45: 0},
                 1: {1: 1, 3: 1, 4: 1, 12: 1, 60: 1, 9: 9}}
        for k, table in rules.items():
            for _ in range(500):
                lon = rng.uniform(0, 360)
                for n, shift in table.items():
                    a, b = V.varga_sign(lon, n), V.varga_sign(lon + 30.0 * k, n)
                    case(self, (b - a) % 12 == shift % 12, f"D{n} rotate {k} signs: {a}->{b}, want +{shift}")

    def test_houses_invariant_under_common_rotation(self):
        rng = random.Random(2)
        for _ in range(400):
            ch = synth.random_chart(rng)
            k = rng.randrange(1, 12) * 30.0
            rot = core.make_chart(ch["asc"] + k, {p: b["lon"] + k for p, b in ch["planets"].items()},
                                  {p: b["speed"] for p, b in ch["planets"].items()},
                                  {p: b["retro"] for p, b in ch["planets"].items()})
            for p in core.PLANETS:
                case(self, core.planet_house(ch, p) == core.planet_house(rot, p))
            for a, b in [("Sun", "Mars"), ("Moon", "Saturn"), ("Venus", "Rahu"), ("Jupiter", "Moon")]:
                close(self, F.link(ch, a, b), F.link(rot, a, b), 1e-9, "link invariant")

    def test_wrap_by_360_changes_nothing(self):
        rng = random.Random(3)
        for _ in range(200):
            ch = synth.random_chart(rng)
            shifted = core.make_chart(ch["asc"] + 360, {p: b["lon"] - 360 for p, b in ch["planets"].items()},
                                      {p: b["speed"] for p, b in ch["planets"].items()},
                                      {p: b["retro"] for p, b in ch["planets"].items()})
            a, b = F.extract(ch), F.extract(shifted)
            case(self, max(abs(a[k] - b[k]) for k in a) < 1e-6, "features unchanged by 360-degree wrap")


class MetamorphicAstronomy(unittest.TestCase):
    def test_finite_difference_of_ascendant_matches_rate(self):
        rng = random.Random(4)
        for _ in range(400):
            jd = rng.uniform(2430000, 2470000); lat, lon = rng.uniform(-60, 60), rng.uniform(-180, 180)
            a0 = P.chart_angles_precise(jd, lat, lon)
            a1 = P.chart_angles_precise(jd + 1.0 / 1440.0, lat, lon)            # one minute later
            rate = P.ascendant_rate_deg_per_min(a0["last_deg"], lat, a0["true_obliquity_deg"])
            moved = P.norm180(a1["asc_tropical_deg"] - a0["asc_tropical_deg"])
            close(self, moved, rate, max(0.02, abs(rate) * 0.05), f"lat {lat}")

    def test_longitude_shift_equals_time_shift(self):
        """Moving east by x degrees is the same as waiting x/360.9856 days (same LAST)."""
        rng = random.Random(5)
        for _ in range(300):
            jd = rng.uniform(2430000, 2470000); lat = rng.uniform(-60, 60); lon = rng.uniform(-170, 170)
            dx = rng.uniform(0.1, 9.0)
            a = P.chart_angles_precise(jd, lat, lon + dx)
            b = P.chart_angles_precise(jd + dx / 360.98564736629, lat, lon)
            angle_close(self, a["last_deg"], b["last_deg"], 2e-4, "LAST")
            angle_close(self, a["asc_tropical_deg"], b["asc_tropical_deg"], 5e-3, "ascendant")

    def test_sidereal_day_period(self):
        rng = random.Random(6)
        for _ in range(300):
            jd = rng.uniform(2430000, 2470000)
            sd = 360.0 / 360.98564736629
            angle_close(self, P.gmst(jd + sd), P.gmst(jd), 2e-6, "one sidereal day")

    def test_equator_symmetry_of_ascendant(self):
        """phi -> -phi swaps rising with setting of the opposite point: Asc(phi) = Dsc(-phi) at RAMC+180."""
        rng = random.Random(7)
        for _ in range(500):
            ramc, lat = rng.uniform(0, 360), rng.uniform(-60, 60)
            a = P.ascendant_from_ramc(ramc, lat, 23.44)
            b = P.ascendant_from_ramc(ramc + 180.0, -lat, 23.44)
            angle_close(self, a, b + 180.0, 1e-8)


class DashaInvariants(unittest.TestCase):
    def test_period_lengths_exact(self):
        rng = random.Random(8)
        for _ in range(300):
            yd = rng.choice([365.25, 365.2425, 365.256363])
            moon = rng.uniform(0, 360)
            tl = D.timeline(datetime(1990, 1, 1), moon, depth=2, year_days=yd)
            for m in tl[:9]:
                close(self, m["days"], core.DASHA_YEARS[m["lord"]] * yd, 1e-9)
                for a in m["children"]:
                    close(self, a["days"], m["days"] * core.DASHA_YEARS[a["lord"]] / 120.0, 1e-9)
            span = (tl[8]["end"] - tl[0]["start"]).total_seconds() / 86400.0
            close(self, span, 120 * yd, 1e-3)

    def test_moon_longitude_shift_by_one_nakshatra_advances_lord(self):
        seq = core.DASHA_SEQUENCE
        for k in range(27):
            lon = k * 360 / 27 + 1.0
            self.assertEqual(D.moon_balance(lon)["lord"], seq[k % 9])


class TraitMonotonicity(unittest.TestCase):
    def test_raising_sun_strength_inputs_does_not_lower_leadership_prior_on_average(self):
        """Move the Sun into its own sign (Leo) keeping everything else: leadership prior should rise on average."""
        rng = random.Random(9)
        up = down = 0
        for _ in range(250):
            ch = synth.random_chart(rng)
            base = {p: b["lon"] for p, b in ch["planets"].items()}
            sp = {p: b["speed"] for p, b in ch["planets"].items()}
            rt = {p: b["retro"] for p, b in ch["planets"].items()}
            leo = dict(base, Sun=4 * 30 + 15.0)
            hi = core.make_chart(ch["asc"], leo, sp, rt)
            m = T.TraitModel()
            a, b = m.predict(ch)["leadership"]["score"], m.predict(hi)["leadership"]["score"]
            up += b > a; down += b < a
        self.assertGreater(up, down)


if __name__ == "__main__":
    unittest.main()
