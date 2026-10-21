import random, unittest
from datetime import datetime, timedelta
import helpers
from casecount import case, close
from fixtures_engine import FIXTURES
from jyotish import vargas as V, dasha as D, core, precision as P


class VargaRules(unittest.TestCase):
    def test_known_navamsa_starts(self):
        # movable signs start from themselves, fixed from the 9th, dual from the 5th
        for sign, start in [(0, 0), (1, 9), (2, 6), (3, 3), (4, 0), (5, 9), (6, 6), (7, 3),
                            (8, 0), (9, 9), (10, 6), (11, 3)]:
            self.assertEqual(V.varga_sign(sign * 30 + 0.01, 9), start, sign)

    def test_navamsa_cell_edges(self):
        for k in range(108):
            lon = k * (360.0 / 108.0)
            self.assertEqual(V.varga_sign(lon, 9), k % 12, k)
            self.assertEqual(V.varga_sign(lon + 1e-4, 9), k % 12, k)
            self.assertEqual(V.varga_sign(lon - 1e-4, 9), (k - 1) % 12, k)

    def test_dasamsa_rules(self):
        self.assertEqual(V.varga_sign(0.5, 10), 0)         # Aries (odd) starts from itself
        self.assertEqual(V.varga_sign(30.5, 10), 9)        # Taurus (even) starts from 9th = Capricorn
        self.assertEqual(V.varga_sign(3.5, 10), 1)

    def test_hora(self):
        self.assertEqual(V.varga_sign(10, 2), 4)    # odd sign, first half -> Sun's Leo
        self.assertEqual(V.varga_sign(20, 2), 3)    # odd sign, second half -> Moon's Cancer
        self.assertEqual(V.varga_sign(40, 2), 3)    # even sign, first half -> Cancer
        self.assertEqual(V.varga_sign(50, 2), 4)

    def test_drekkana_trine_rule(self):
        for s in range(12):
            self.assertEqual(V.varga_sign(s * 30 + 5, 3), s)
            self.assertEqual(V.varga_sign(s * 30 + 15, 3), (s + 4) % 12)
            self.assertEqual(V.varga_sign(s * 30 + 25, 3), (s + 8) % 12)

    def test_trimsamsa_table(self):
        odd = [(2, 0), (7, 10), (14, 8), (21, 2), (28, 6)]
        even = [(2, 1), (8, 5), (15, 11), (22, 9), (28, 7)]
        for deg, exp in odd:
            self.assertEqual(V.varga_sign(deg, 30), exp, deg)
        for deg, exp in even:
            self.assertEqual(V.varga_sign(30 + deg, 30), exp, deg)

    def test_shashtiamsa(self):
        self.assertEqual(V.varga_sign(0.2, 60), 0)
        self.assertEqual(V.varga_sign(0.7, 60), 1)
        self.assertEqual(V.varga_sign(29.9, 60), 59 % 12)

    def test_all_divisions_in_range_and_cover_all_signs(self):
        rng = random.Random(11)
        for n in V.SUPPORTED:
            seen = set()
            for _ in range(1500):
                lon = rng.uniform(0, 360)
                s = V.varga_sign(lon, n)
                case(self, 0 <= s < 12, f"D{n} {lon}")
                seen.add(s)
            case(self, len(seen) >= (2 if n == 2 else 10 if n == 30 else 12), f"D{n} coverage {seen}")

    def test_d1_matches_sign_and_wrap_invariance(self):
        rng = random.Random(5)
        for _ in range(2000):
            lon = rng.uniform(0, 360)
            case(self, V.varga_sign(lon, 1) == int(lon // 30))
            for n in (9, 10, 12, 60):
                case(self, V.varga_sign(lon, n) == V.varga_sign(lon + 360.0, n) or abs(lon % 30) < 1e-6)

    def test_equal_division_cells_have_correct_width(self):
        # moving by one cell width must advance the divisional sign by exactly 1 (for equal-cell vargas)
        rng = random.Random(21)
        for n, width in [(9, 30 / 9), (12, 2.5), (10, 3.0), (7, 30 / 7), (60, 0.5), (27, 30 / 27)]:
            for _ in range(300):
                sign = rng.randrange(12)
                cell = rng.randrange(n - 1)
                lon = sign * 30 + cell * width + width / 2
                a, b = V.varga_sign(lon, n), V.varga_sign(lon + width, n)
                case(self, (b - a) % 12 == 1, f"D{n} sign {sign} cell {cell}")

    def test_vargottama_definition(self):
        c = core.make_chart(0, {"Sun": 1.0, "Moon": 40.0, "Mars": 100, "Mercury": 200, "Jupiter": 250,
                                "Venus": 300, "Saturn": 350, "Rahu": 10})
        v = V.vargottama(c)
        self.assertIn("Sun", v)          # 1 deg Aries: navamsa Aries == rashi Aries

    def test_unsupported_raises(self):
        with self.assertRaises(ValueError):
            V.varga_sign(10, 5)


class Vimshottari(unittest.TestCase):
    def setUp(self):
        self.birth = datetime(1995, 11, 28, 15, 10)

    def test_total_cycle_and_order(self):
        self.assertEqual(sum(core.DASHA_YEARS.values()), 120)
        tl = D.timeline(self.birth, 300.82)
        seq = [n["lord"] for n in tl[:9]]
        self.assertEqual(seq, core.DASHA_SEQUENCE[core.DASHA_SEQUENCE.index(seq[0]):] +
                         core.DASHA_SEQUENCE[:core.DASHA_SEQUENCE.index(seq[0])])

    def test_structure_counts_and_partition(self):
        rng = random.Random(3)
        for _ in range(60):
            moon = rng.uniform(0, 360)
            tl = D.timeline(self.birth, moon, depth=3)
            for maha in tl[:9]:
                case(self, len(maha["children"]) == 9)
                total = sum(a["days"] for a in maha["children"])
                close(self, total, maha["days"], 1e-6, "antar sum")
                for i, a in enumerate(maha["children"]):
                    case(self, len(a["children"]) == 9)
                    close(self, sum(p["days"] for p in a["children"]), a["days"], 1e-6, "pratyantar sum")
                    if i:
                        case(self, a["start"] == maha["children"][i - 1]["end"], "antar continuity")
                    case(self, a["children"][0]["start"] == a["start"] and a["children"][-1]["end"] == a["end"])
                case(self, maha["children"][0]["lord"] == maha["lord"], "antar starts with maha lord")
            for a, b in zip(tl, tl[1:]):
                case(self, a["end"] == b["start"], "maha continuity")

    def test_birth_inside_first_period_and_balance(self):
        rng = random.Random(8)
        for _ in range(500):
            moon = rng.uniform(0, 360)
            tl = D.timeline(self.birth, moon, depth=1)
            mb = D.moon_balance(moon)
            case(self, tl[0]["start"] <= self.birth < tl[0]["end"], "birth in first mahadasha")
            remaining = (tl[0]["end"] - self.birth).total_seconds() / 86400 / D.DEFAULT_YEAR_DAYS
            close(self, remaining, mb["balance_years"], 1e-6, "balance")
            case(self, 0 <= mb["balance_years"] <= mb["years"])

    def test_find_period_consistency(self):
        tl = D.timeline(self.birth, 300.82)
        rng = random.Random(4)
        for _ in range(800):
            t = self.birth + timedelta(days=rng.uniform(0, 365.25 * 100))
            chain = D.find_period(tl, t)
            case(self, len(chain) == 3)
            for n in chain:
                case(self, n["start"] <= t < n["end"])
            case(self, chain[1] in chain[0]["children"] and chain[2] in chain[1]["children"])

    def test_known_owner_periods(self):
        u = FIXTURES[-1]
        tl = D.timeline(self.birth, u["pl"]["moon"][1], depth=1)
        self.assertEqual([n["lord"] for n in tl[:4]], ["Mars", "Rahu", "Jupiter", "Saturn"])
        self.assertEqual(tl[1]["start"].date().isoformat()[:4], "1998")
        self.assertEqual(tl[2]["start"].year, 2016)
        chain = D.find_period(D.timeline(self.birth, u["pl"]["moon"][1]), datetime(2026, 10, 20))
        self.assertEqual(D.label(chain), "Jupiter-Venus-Saturn")

    def test_year_length_parameter_shifts_dates_only(self):
        a = D.timeline(self.birth, 300.82, depth=1, year_days=365.25)
        b = D.timeline(self.birth, 300.82, depth=1, year_days=365.2425)
        self.assertEqual([n["lord"] for n in a], [n["lord"] for n in b])
        self.assertNotEqual(a[3]["start"], b[3]["start"])

    def test_bad_depth(self):
        with self.assertRaises(ValueError):
            D.timeline(self.birth, 10.0, depth=4)

    def test_fixtures_balance_in_range(self):
        for f in FIXTURES:
            mb = D.moon_balance(f["pl"]["moon"][1])
            case(self, 0 < mb["balance_years"] <= mb["years"])


if __name__ == "__main__":
    unittest.main()
