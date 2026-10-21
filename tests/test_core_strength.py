import random, unittest
import helpers
from casecount import case, close
from fixtures_engine import FIXTURES
from jyotish import core, strength as S, features as F, synth


class Dignity(unittest.TestCase):
    def test_exaltation_debilitation_tables(self):
        for p, (sign, deg) in core.EXALT.items():
            self.assertEqual(core.dignity(p, sign * 30 + deg), "exalted", p)
            ds, dd = core.DEBIL[p]
            self.assertEqual(ds, (sign + 6) % 12)
            self.assertEqual(core.dignity(p, ds * 30 + dd), "debilitated", p)
            for own in core.OWN[p]:
                d = core.dignity(p, own * 30 + 29.0)
                self.assertIn(d, ("own", "moolatrikona", "exalted"))

    def test_sign_lords_and_ownership_consistent(self):
        for p, signs in core.OWN.items():
            for s in signs:
                self.assertEqual(core.SIGN_LORD[s], p)
        self.assertEqual(sorted(core.SIGN_LORD), list(range(12)))

    def test_friend_tables_not_contradictory(self):
        for a, rel in core.FRIENDS.items():
            self.assertFalse(set(rel["friend"]) & set(rel["enemy"]), a)
            self.assertNotIn(a, rel["friend"]); self.assertNotIn(a, rel["enemy"])

    def test_compound_relation_range(self):
        rng = random.Random(2)
        for _ in range(1500):
            a, b = rng.sample(core.SEVEN, 2)
            r = core.compound_relation(a, b, rng.randrange(12), rng.randrange(12))
            case(self, r in ("great_friend", "friend", "neutral", "enemy", "great_enemy"))

    def test_houses_and_aspects(self):
        for s in range(12):
            self.assertTrue(core.aspects_sign("Mars", s, (s + 3) % 12))   # 4th
            self.assertTrue(core.aspects_sign("Mars", s, (s + 7) % 12))   # 8th
            self.assertTrue(core.aspects_sign("Jupiter", s, (s + 4) % 12))  # 5th
            self.assertTrue(core.aspects_sign("Saturn", s, (s + 9) % 12))   # 10th
            self.assertTrue(core.aspects_sign("Venus", s, (s + 6) % 12))    # 7th
            self.assertFalse(core.aspects_sign("Venus", s, (s + 3) % 12))
        for h in range(1, 13):
            self.assertEqual(core.house_of(15 + (h - 1) * 30 + 3, 15.0), h)

    def test_each_house_has_one_lord_and_lords_cover(self):
        rng = random.Random(9)
        for _ in range(300):
            asc = rng.uniform(0, 360)
            owned = sum(len(core.houses_ruled_by(p, asc)) for p in core.SEVEN)
            case(self, owned == 12)

    def test_make_chart_fills_ketu_and_normalises(self):
        c = core.make_chart(370.0, {"sun": 400.0, "Rahu": 10.0})
        self.assertAlmostEqual(c["asc"], 10.0)
        self.assertAlmostEqual(c["planets"]["Ketu"]["lon"], 190.0)
        self.assertAlmostEqual(c["planets"]["Sun"]["lon"], 40.0)

    def test_chara_karakas_are_a_permutation(self):
        rng = random.Random(1)
        for _ in range(300):
            ch = synth.random_chart(rng)
            ck = core.chara_karakas(ch)
            case(self, sorted(ck.values()) == sorted(core.SEVEN))

    def test_engine_adapter(self):
        eng = helpers.engine_shaped(FIXTURES[-1])
        c = core.from_engine_chart(eng)
        self.assertAlmostEqual(c["asc"], FIXTURES[-1]["asc_s"], 6)
        self.assertEqual(sorted(c["planets"]), sorted(core.PLANETS))
        self.assertIsNotNone(c["birth"])


class Strengths(unittest.TestCase):
    def test_bounds_over_random_charts(self):
        rng = random.Random(33)
        for _ in range(400):
            ch = synth.random_chart(rng)
            st = S.all_strengths(ch)
            for p, v in st.items():
                case(self, 0.0 <= v["score"] <= 1.0, f"{p} {v['score']}")
                for k, c in v["components"].items():
                    case(self, 0.0 <= c <= 1.0, f"{p}.{k}={c}")
            for h in range(1, 13):
                hs = S.house_strength(ch, h, st)
                case(self, 0.0 <= hs["score"] <= 1.0)

    def test_dignity_ordering_all_else_equal(self):
        """Same planet, same house, same aspects: exalted must outscore debilitated."""
        for p in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
            es, ed = core.EXALT[p]
            ds, dd = core.DEBIL[p]
            base = {q: 100.0 + 40 * i for i, q in enumerate(core.SEVEN)}
            base.pop(p)
            a = core.make_chart(es * 30.0 + 1.0, dict(base, **{p: es * 30 + ed}), {p: 0.5}, {})
            b = core.make_chart(es * 30.0 + 1.0, dict(base, **{p: ds * 30 + dd}), {p: 0.5}, {})
            sa, sb = S.planet_strength(a, p), S.planet_strength(b, p)
            case(self, sa["components"]["sthana"] > sb["components"]["sthana"], p)
            case(self, sa["components"]["uchcha"] > sb["components"]["uchcha"], p)

    def test_combustion_lowers_strength(self):
        base = {"Sun": 100.0, "Moon": 10.0, "Mars": 200.0, "Mercury": 250.0, "Jupiter": 300.0,
                "Venus": 50.0, "Saturn": 330.0, "Rahu": 20.0}
        far = core.make_chart(10.0, base, {}, {})
        near = core.make_chart(10.0, dict(base, Mercury=105.0), {}, {})
        self.assertLess(S.combustion_factor(near, "Mercury"), 1.0)
        self.assertEqual(S.combustion_factor(far, "Mercury"), 1.0)

    def test_dig_bala_extremes(self):
        self.assertEqual(S.dig_bala("Sun", 10), 1.0)
        self.assertEqual(S.dig_bala("Sun", 4), 0.0)
        self.assertEqual(S.dig_bala("Jupiter", 1), 1.0)
        self.assertEqual(S.dig_bala("Saturn", 7), 1.0)
        self.assertEqual(S.dig_bala("Moon", 10), 0.0)

    def test_owner_sun_and_mars_lead_the_classical_ranking(self):
        """Regression pin on the owner's chart as computed (not a claim about astrology)."""
        ch = helpers.lite(FIXTURES[-1])
        st = S.all_strengths(ch)
        top2 = sorted(core.SEVEN, key=lambda p: -st[p]["score"])[:2]
        self.assertEqual(set(top2), {"Sun", "Mars"})


class Features(unittest.TestCase):
    def test_names_stable_bounded_deterministic(self):
        names = F.names()
        self.assertEqual(len(names), len(set(names)))
        rng = random.Random(90)
        for _ in range(300):
            ch = synth.random_chart(rng)
            x = F.extract(ch)
            case(self, list(x) == names)
            case(self, all(0.0 <= v <= 1.0 for v in x.values()),
                 [k for k, v in x.items() if not 0 <= v <= 1])
            case(self, F.extract(ch) == x, "deterministic")

    def test_link_symmetry_and_range(self):
        rng = random.Random(4)
        for _ in range(400):
            ch = synth.random_chart(rng)
            a, b = rng.sample(core.SEVEN, 2)
            l1, l2 = F.link(ch, a, b), F.link(ch, b, a)
            case(self, 0.0 <= l1 <= 1.0)
            case(self, (l1 > 0) == (l2 > 0), "link existence symmetric")

    def test_fixture_features_bounded(self):
        for f in FIXTURES:
            x = F.extract(helpers.lite(f))
            case(self, all(0 <= v <= 1 for v in x.values()), f["name"])


if __name__ == "__main__":
    unittest.main()
