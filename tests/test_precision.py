import math, random, unittest
import helpers  # noqa: F401  (sets sys.path)
from casecount import case, close, angle_close
from jyotish import precision as P

ARC = 1.0 / 3600.0


class MeeusVectors(unittest.TestCase):
    """Worked examples published in Meeus, Astronomical Algorithms 2nd ed."""

    def test_nutation_example_22a(self):
        # 1987 April 10, 0h TD (JDE 2446895.5): dpsi = -3.788", deps = +9.443"
        dpsi, deps = P.nutation(2446895.5)
        close(self, dpsi / ARC, -3.788, 0.01, "dpsi")
        close(self, deps / ARC, 9.443, 0.01, "deps")

    def test_mean_obliquity_example(self):
        # Meeus 22.a: eps0 = 23d26'27.407" (IAU 1976); IAU 2006 differs by < 0.05"
        close(self, P.mean_obliquity(2446895.5) / ARC, 23 * 3600 + 26 * 60 + 27.407, 0.06)

    def test_gmst_example_12a(self):
        # 1987 April 10 0h UT: GMST = 13h10m46.3668s ; apparent 13h10m46.1351s
        jd = 2446895.5
        close(self, P.gmst_meeus(jd) / 15.0 * 3600, 13 * 3600 + 10 * 60 + 46.3668, 0.001)
        close(self, P.gmst(jd) / 15.0 * 3600, 13 * 3600 + 10 * 60 + 46.3668, 0.01)
        close(self, P.gast(jd) / 15.0 * 3600, 13 * 3600 + 10 * 60 + 46.1351, 0.01)

    def test_gmst_example_12b(self):
        # 1987 April 10 19h21m00s UT -> GMST 8h34m57.0896s
        jd = 2446896.30625
        close(self, P.gmst_meeus(jd) / 15.0 * 3600, 8 * 3600 + 34 * 60 + 57.0896, 0.001)
        close(self, P.gmst(jd) / 15.0 * 3600, 8 * 3600 + 34 * 60 + 57.0896, 0.01)

    def test_julian_day_examples_ch7(self):
        close(self, P.julian_day(2000, 1, 1.5), 2451545.0, 1e-9)
        close(self, P.julian_day(1987, 1, 27.0), 2446822.5, 1e-9)
        close(self, P.julian_day(1987, 6, 19.5), 2446966.0, 1e-9)
        close(self, P.julian_day(1988, 1, 27.0), 2447187.5, 1e-9)
        close(self, P.julian_day(1900, 1, 1.0), 2415020.5, 1e-9)
        close(self, P.julian_day(1600, 1, 1.0), 2305447.5, 1e-9)
        close(self, P.julian_day(1957, 10, 4.81), 2436116.31, 1e-9)
        close(self, P.julian_day(333, 1, 27.5), 1842713.0, 1e-9)

    def test_calendar_roundtrip_ch7(self):
        self.assertEqual(P.jd_to_calendar(2436116.31)[:2], (1957, 10))
        y, m, d = P.jd_to_calendar(2436116.31)
        close(self, d, 4.81, 1e-6)
        y, m, d = P.jd_to_calendar(1842713.0)
        self.assertEqual((y, m), (333, 1))
        close(self, d, 27.5, 1e-6)

    def test_ascendant_equator_cases(self):
        for ramc, exp in [(0, 90), (90, 180), (180, 270), (270, 0)]:
            angle_close(self, P.ascendant_from_ramc(ramc, 0.0, 23.4392911), exp, 1e-9)

    def test_mc_equator_cases(self):
        for ramc, exp in [(0, 0), (90, 90), (180, 180), (270, 270)]:
            angle_close(self, P.midheaven_from_ramc(ramc, 23.4392911), exp, 1e-9)

    def test_lahiri_values(self):
        # Swiss Ephemeris: Lahiri mean at J2000 = 23.85706 (true ~ 23.8532)
        close(self, P.lahiri_mean(2451545.0), 23.857056, 5e-4)
        # defined value at epoch 1956-03-21 (JD 2435553.5): 23.250182778 true => mean 23.245525
        close(self, P.lahiri_mean(2435553.5), 23.245524743, 1e-9)
        # annual precession ~50.29"/yr
        rate = (P.lahiri_mean(2451545.0 + 36525) - P.lahiri_mean(2451545.0)) / 100.0
        close(self, rate / ARC, 50.29, 0.05)


class RandomisedProperties(unittest.TestCase):
    N = 2500

    def setUp(self):
        self.rng = random.Random(1995)

    def test_nutation_bounds_and_smoothness(self):
        for _ in range(self.N):
            jd = self.rng.uniform(2400000, 2500000)
            dpsi, deps = P.nutation(jd)
            case(self, abs(dpsi / ARC) < 20.0, f"dpsi {dpsi / ARC}")
            case(self, abs(deps / ARC) < 11.0, f"deps {deps / ARC}")
            d2, e2 = P.nutation(jd + 1.0)
            case(self, abs(d2 - dpsi) / ARC < 1.5, "dpsi jump per day")

    def test_obliquity_range_and_trend(self):
        for _ in range(self.N):
            jd = self.rng.uniform(2415020, 2488070)  # 1900-2100
            e = P.mean_obliquity(jd)
            case(self, 23.40 < e < 23.46, f"obliquity {e}")
            case(self, P.mean_obliquity(jd + 3652.5) < e, "obliquity decreasing")

    def test_sidereal_time_rate_and_agreement(self):
        for _ in range(self.N):
            jd = self.rng.uniform(2415020, 2488070)
            g1, g2 = P.gmst(jd), P.gmst(jd + 1.0 / 24.0)
            close(self, (g2 - g1) % 360.0, 15.0410686, 1e-4, "hourly rate")
            d = abs((P.gmst(jd) - P.gmst_meeus(jd) + 180) % 360 - 180) / ARC
            case(self, d < 1.0, f"IAU2006 vs IAU1982 GMST differ {d}\"")
            ga = P.gast(jd)
            d = abs((ga - P.gmst(jd) + 180) % 360 - 180) / ARC
            case(self, d < 17.5, "equation of the equinoxes bounded")

    def test_calendar_roundtrip(self):
        for _ in range(self.N):
            y = self.rng.randint(1600, 2400)
            m = self.rng.randint(1, 12)
            d = self.rng.uniform(1, 28.99)
            jd = P.julian_day(y, m, d)
            y2, m2, d2 = P.jd_to_calendar(jd)
            case(self, (y2, m2) == (y, m), f"{y}-{m}")
            close(self, d2, d, 1e-5, "day")

    def test_ascendant_lies_on_horizon(self):
        """Independent geometric check: at the Ascendant the body has altitude 0 and is rising."""
        for _ in range(self.N):
            lat = self.rng.uniform(-66, 66)
            ramc = self.rng.uniform(0, 360)
            eps = 23.4392911
            asc = P.ascendant_from_ramc(ramc, lat, eps)
            lam, e, ph, th = map(math.radians, (asc, eps, lat, ramc))
            ra = math.atan2(math.sin(lam) * math.cos(e), math.cos(lam))
            dec = math.asin(math.sin(e) * math.sin(lam))
            h = th - ra
            alt = math.asin(math.sin(ph) * math.sin(dec) + math.cos(ph) * math.cos(dec) * math.cos(h))
            case(self, abs(math.degrees(alt)) < 1e-6, f"altitude {math.degrees(alt)}")
            # rising => hour angle in the eastern half: sin(H) < 0
            case(self, math.sin(h) < 1e-9, "Ascendant is on the eastern horizon")

    def test_mc_on_meridian(self):
        for _ in range(self.N):
            ramc = self.rng.uniform(0, 360)
            eps = self.rng.uniform(23.3, 23.5)
            mc = P.midheaven_from_ramc(ramc, eps)
            lam, e = math.radians(mc), math.radians(eps)
            ra = math.degrees(math.atan2(math.sin(lam) * math.cos(e), math.cos(lam))) % 360
            angle_close(self, ra, ramc, 1e-7, "RA of MC == RAMC")

    def test_full_angles_consistency(self):
        for _ in range(self.N // 5):
            jd = self.rng.uniform(2415020, 2488070)
            lat, lon = self.rng.uniform(-60, 60), self.rng.uniform(-180, 180)
            a = P.chart_angles_precise(jd, lat, lon)
            angle_close(self, a["dsc_tropical_deg"], a["asc_tropical_deg"] + 180, 1e-9)
            angle_close(self, a["ic_sidereal_deg"], a["mc_sidereal_deg"] + 180, 1e-9)
            angle_close(self, a["asc_tropical_deg"] - a["ayanamsa_true_deg"], a["asc_sidereal_deg"], 1e-9)
            angle_close(self, a["last_deg"], a["gast_deg"] + lon, 1e-9)
            case(self, 0 <= a["asc_sidereal_deg"] < 360)
            case(self, 23.0 < a["true_obliquity_deg"] < 23.9)

    def test_normalisers(self):
        for _ in range(self.N):
            x = self.rng.uniform(-1e5, 1e5)
            n = P.norm360(x)
            case(self, 0.0 <= n < 360.0, f"norm360({x})={n}")
            m = P.norm180(x)
            case(self, -180.0 < m <= 180.0, f"norm180({x})={m}")
            close(self, math.cos(math.radians(n)), math.cos(math.radians(x)), 1e-9)
        case(self, P.norm360(-1e-18) < 360.0)
        case(self, P.norm360(360.0) == 0.0)

    def test_dms_roundtrip_and_carry(self):
        for _ in range(self.N):
            x = self.rng.uniform(0, 360)
            d, m, s = P.to_dms(x, 3)
            case(self, 0 <= m < 60 and 0 <= s < 60, f"{x}: {d} {m} {s}")
            close(self, d + m / 60 + s / 3600, x, 0.0006 / 3600 * 2, "dms")
        self.assertEqual(P.to_dms(29.99999999999, 2), (30, 0, 0.0))
        self.assertEqual(P.to_dms(10.5, 2), (10, 30, 0.0))

    def test_sign_and_nakshatra_boundaries(self):
        for k in range(12):
            idx, deg = P.sign_position(k * 30.0)
            self.assertEqual(idx, k); self.assertEqual(deg, 0.0)
            idx, deg = P.sign_position(k * 30.0 - 1e-6)
            self.assertEqual(idx, (k - 1) % 12)
        for k in range(27):
            lon = k * (360.0 / 27.0)
            nk = P.nakshatra_position(lon)
            self.assertEqual(nk["index"], k, lon)
            self.assertEqual(nk["pada"], 1)
            nk2 = P.nakshatra_position(lon - 1e-6)
            self.assertEqual(nk2["index"], (k - 1) % 27)
        for _ in range(self.N):
            lon = self.rng.uniform(0, 360)
            nk = P.nakshatra_position(lon)
            case(self, 0 <= nk["index"] < 27 and 1 <= nk["pada"] <= 4)
            case(self, 0 <= nk["fraction_elapsed"] <= 1.0 + 1e-12)
            idx, deg = P.sign_position(lon)
            case(self, 0 <= deg < 30 and abs(idx * 30 + deg - lon) < 1e-9)
            # pada x nakshatra tile the 108 navamsa padas of the zodiac
            flat = nk["index"] * 4 + nk["pada"] - 1
            case(self, flat == int(lon // (360.0 / 108.0)) % 108 or abs(lon % (360.0 / 108.0)) < 1e-9)

    def test_delta_t_continuity(self):
        y = 1600.0
        while y < 2150:
            a, b = P.delta_t_seconds(y - 1e-6), P.delta_t_seconds(y + 1e-6)
            case(self, abs(a - b) < 3.0, f"Delta-T jump at {y}: {a} vs {b}")
            y += 0.5
        close(self, P.delta_t_seconds(2000.0), 63.8, 0.5)
        close(self, P.delta_t_seconds(1900.0), -2.8, 0.5)
        close(self, P.delta_t_seconds(1995.9), 61.0, 1.5)

    def test_lahiri_monotone_and_true_mean_relation(self):
        for _ in range(self.N):
            jd = self.rng.uniform(2415020, 2488070)
            case(self, P.lahiri_mean(jd + 365.25) > P.lahiri_mean(jd), "increasing")
            close(self, P.lahiri_true(jd) - P.lahiri_mean(jd), P.nutation(jd)[0], 1e-12)
            trop = self.rng.uniform(0, 360)
            angle_close(self, P.to_tropical(P.to_sidereal(trop, jd), jd), trop, 1e-9)


class BirthTimeSensitivity(unittest.TestCase):
    def test_rate_and_boundaries(self):
        rng = random.Random(7)
        for _ in range(150):
            lat = rng.uniform(-55, 55)
            jd = rng.uniform(2430000, 2470000)
            a = P.chart_angles_precise(jd, lat, rng.uniform(-180, 180))
            rate = P.ascendant_rate_deg_per_min(a["last_deg"], lat, a["true_obliquity_deg"])
            case(self, 0.05 < abs(rate) < 3.0, f"asc rate {rate} at lat {lat}")
            b = P.minutes_to_boundary(a["asc_sidereal_deg"], a["last_deg"], lat,
                                      a["true_obliquity_deg"], a["ayanamsa_true_deg"], 30.0)
            m = min(b["earlier"], b["later"])
            case(self, 0 < m <= 360, f"minutes to sign change {m}")
            # moving the clock by just under the margin must NOT change the sign; just over must
            sign0 = int(a["asc_sidereal_deg"] // 30)

            def sign_at(mins):
                ramc = a["last_deg"] + P.EARTH_SIDEREAL_RATE * mins
                asc = P.ascendant_from_ramc(ramc, lat, a["true_obliquity_deg"])
                return int(((asc - a["ayanamsa_true_deg"]) % 360) // 30)
            if b["later"] <= b["earlier"]:
                case(self, sign_at(b["later"] * 0.99) == sign0, "inside margin (later)")
                case(self, sign_at(b["later"] * 1.01 + 0.01) != sign0, "outside margin (later)")
            else:
                case(self, sign_at(-b["earlier"] * 0.99) == sign0, "inside margin (earlier)")
                case(self, sign_at(-b["earlier"] * 1.01 - 0.01) != sign0, "outside margin (earlier)")


if __name__ == "__main__":
    unittest.main()
