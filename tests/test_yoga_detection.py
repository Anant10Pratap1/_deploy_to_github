"""
Stage 2 / Batch B: yoga_detection had no tests. Hand-built charts for each
rule (positive and negative) plus a brute-force cross-check on 20,000 random
placements, with the rules re-derived here from the classical text rather
than imported.
"""
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import stubs  # noqa: E402

astro = stubs.import_astro()
import yoga_detection as Y  # noqa: E402
from casecount import case  # noqa: E402

SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra", "Scorpio",
         "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
LORD = {"Aries": "Mars", "Taurus": "Venus", "Gemini": "Mercury", "Cancer": "Moon", "Leo": "Sun",
        "Virgo": "Mercury", "Libra": "Venus", "Scorpio": "Mars", "Sagittarius": "Jupiter",
        "Capricorn": "Saturn", "Aquarius": "Saturn", "Pisces": "Jupiter"}
NAMES = ["Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Rahu", "Ketu"]


def make_chart(asc_sign, sign_of, dasha_lord=None):
    """sign_of: {planet name: sign index 0..11}"""
    planets = {}
    for n in NAMES:
        si = sign_of[n]
        planets[n.lower()] = {"name": n, "sign": SIGNS[si], "house": (si - asc_sign) % 12 + 1}
    houses = [{"house": h + 1, "sign": SIGNS[(asc_sign + h) % 12], "lord": LORD[SIGNS[(asc_sign + h) % 12]]}
              for h in range(12)]
    return {"planets": planets, "houses": houses,
            "dasha": {"current": {"lord": dasha_lord} if dasha_lord else None}}


def base(**over):
    """A quiet chart: every graha in a different non-special place, then overrides (sign index)."""
    s = {"Sun": 4, "Moon": 7, "Mercury": 4, "Venus": 8, "Mars": 11, "Jupiter": 2, "Saturn": 5, "Rahu": 6, "Ketu": 0}
    s.update(over)
    return s


def names(chart):
    return {y["name"] for y in Y.compute_yogas(chart)["yogas"]}


class Mahapurusha(unittest.TestCase):
    def test_each_of_the_five_with_own_and_exaltation(self):
        # asc Aries: kendras are Aries(0), Cancer(3), Libra(6), Capricorn(9)
        cases = [("Mars", 0, "Ruchaka Yoga"), ("Mars", 9, "Ruchaka Yoga"),          # own Aries, exalted Capricorn
                 ("Mercury", 5, None),                                              # Virgo is house 6 from Aries: not kendra
                 ("Jupiter", 3, "Hamsa Yoga"),                                      # exalted Cancer, house 4
                 ("Venus", 6, "Malavya Yoga"),                                      # own Libra, house 7
                 ("Saturn", 6, "Sasa Yoga"),                                        # exalted Libra, house 7
                 ("Saturn", 9, "Sasa Yoga")]                                        # own Capricorn, house 10
        for planet, sign, want in cases:
            ch = make_chart(0, base(**{planet: sign}))
            got = names(ch)
            if want:
                case(self, want in got, f"{planet} in {SIGNS[sign]} -> {got}")
            else:
                case(self, not any(n.endswith("Yoga") and n in ("Bhadra Yoga",) for n in got), f"{planet} {got}")

    def test_mercury_bhadra_in_kendra_own_sign(self):
        # asc Gemini: Mercury in Gemini is house 1 (own, kendra)
        self.assertIn("Bhadra Yoga", names(make_chart(2, base(Mercury=2))))

    def test_dignified_but_not_in_kendra_is_not_a_yoga(self):
        ch = make_chart(0, base(Mars=7))     # Mars in own Scorpio = house 8
        self.assertNotIn("Ruchaka Yoga", names(ch))

    def test_in_kendra_but_not_dignified_is_not_a_yoga(self):
        ch = make_chart(0, base(Mars=3))     # Mars in Cancer (debilitated), house 4
        self.assertNotIn("Ruchaka Yoga", names(ch))

    def test_sun_moon_never_form_mahapurusha(self):
        ch = make_chart(4, base(Sun=4, Moon=3))
        self.assertFalse({"Ruchaka Yoga", "Bhadra Yoga", "Hamsa Yoga", "Malavya Yoga", "Sasa Yoga"} & names(ch) - {"Bhadra Yoga"})


class GajaKesari(unittest.TestCase):
    def test_kendra_relations(self):
        for dist in range(12):
            ch = make_chart(0, base(Moon=0, Jupiter=dist))
            want = dist in (0, 3, 6, 9)
            case(self, ("Gaja Kesari Yoga" in names(ch)) == want, dist)

    def test_symmetric_in_moon_and_jupiter(self):
        for m in range(12):
            for j in range(12):
                a = "Gaja Kesari Yoga" in names(make_chart(5, base(Moon=m, Jupiter=j)))
                case(self, a == (((j - m) % 12) in (0, 3, 6, 9)), (m, j))


class Conjunctions(unittest.TestCase):
    def test_budhaditya_and_chandra_mangal(self):
        self.assertIn("Budhaditya Yoga", names(make_chart(0, base(Sun=4, Mercury=4))))
        self.assertNotIn("Budhaditya Yoga", names(make_chart(0, base(Sun=4, Mercury=5))))
        self.assertIn("Chandra-Mangal Yoga", names(make_chart(0, base(Moon=1, Mars=1))))
        self.assertNotIn("Chandra-Mangal Yoga", names(make_chart(0, base(Moon=1, Mars=2))))

    def test_reported_house_is_the_shared_house(self):
        y = [x for x in Y.compute_yogas(make_chart(2, base(Sun=5, Mercury=5)))["yogas"] if x["name"] == "Budhaditya Yoga"][0]
        self.assertEqual(y["house"], 4)


class Lakshmi(unittest.TestCase):
    def test_positive(self):
        # asc Aries: 9th = Sagittarius, lord Jupiter. Jupiter in Cancer (exalted, house 4); lagna lord Mars in house 1.
        ch = make_chart(0, base(Jupiter=3, Mars=0))
        self.assertIn("Lakshmi Yoga", names(ch))

    def test_fails_when_lagna_lord_in_dusthana(self):
        ch = make_chart(0, base(Jupiter=3, Mars=5))          # Mars in Virgo = house 6
        self.assertNotIn("Lakshmi Yoga", names(ch))

    def test_fails_when_ninth_lord_not_dignified_or_misplaced(self):
        self.assertNotIn("Lakshmi Yoga", names(make_chart(0, base(Jupiter=1, Mars=0))))     # Taurus: not own/exalt
        self.assertNotIn("Lakshmi Yoga", names(make_chart(0, base(Jupiter=11, Mars=0))))    # own Pisces but house 12


class Saraswati(unittest.TestCase):
    def test_positive_and_negative(self):
        # asc Aries: allowed houses 1,2,4,5,7,9,10 -> signs 0,1,3,4,6,8,9
        ok = make_chart(0, base(Jupiter=8, Venus=1, Mercury=4))
        self.assertIn("Saraswati Yoga", names(ok))
        self.assertNotIn("Saraswati Yoga", names(make_chart(0, base(Jupiter=8, Venus=2, Mercury=4))))   # Venus in 3rd
        # Jupiter enemy sign (Venus's Taurus / Mercury's Gemini: lords Venus/Mercury are enemies of Jupiter) fails
        self.assertNotIn("Saraswati Yoga", names(make_chart(0, base(Jupiter=1, Venus=6, Mercury=4))))

    def test_dignity_applies_to_jupiter_only(self):
        ch = make_chart(0, base(Jupiter=3, Venus=0, Mercury=9))     # Venus in Aries (enemy lord Mars), Mercury in Capricorn
        self.assertIn("Saraswati Yoga", names(ch))


class Kemadruma(unittest.TestCase):
    def test_isolated_moon_not_in_kendra(self):
        # asc Aries; Moon in Taurus (house 2): nothing in Aries/Gemini, nothing with Moon.
        ch = make_chart(0, {"Sun": 5, "Moon": 1, "Mercury": 6, "Venus": 7, "Mars": 8, "Jupiter": 9, "Saturn": 10, "Rahu": 11, "Ketu": 5})
        y = [x for x in Y.compute_yogas(ch)["yogas"] if x["name"] == "Kemadruma Yoga"]
        self.assertEqual(len(y), 1)
        self.assertEqual(y[0]["house"], 2)

    def test_cancelled_by_planet_in_second_or_twelfth(self):
        for planet_sign in (0, 2):      # Aries (12th from Taurus), Gemini (2nd)
            ch = make_chart(0, {"Sun": 5, "Moon": 1, "Mercury": 6, "Venus": 7, "Mars": 8, "Jupiter": 9, "Saturn": 10, "Rahu": 11, "Ketu": 5, "Mars": planet_sign})
            case(self, "Kemadruma Yoga" not in names(ch), planet_sign)

    def test_stage2_fix_planet_with_moon_cancels(self):
        ch = make_chart(0, {"Sun": 5, "Moon": 1, "Mercury": 1, "Venus": 7, "Mars": 8, "Jupiter": 9, "Saturn": 10, "Rahu": 11, "Ketu": 5})
        self.assertNotIn("Kemadruma Yoga", names(ch))

    def test_sun_and_nodes_do_not_cancel(self):
        ch = make_chart(0, {"Sun": 0, "Moon": 1, "Mercury": 6, "Venus": 7, "Mars": 8, "Jupiter": 9, "Saturn": 10, "Rahu": 2, "Ketu": 1})
        self.assertIn("Kemadruma Yoga", names(ch))

    def test_moon_in_kendra_cancels(self):
        ch = make_chart(0, {"Sun": 5, "Moon": 3, "Mercury": 7, "Venus": 8, "Mars": 9, "Jupiter": 10, "Saturn": 11, "Rahu": 0 + 0, "Ketu": 6})
        # nobody in Gemini/Leo? Sun=Virgo, ok; Moon in Cancer = house 4 (kendra)
        self.assertNotIn("Kemadruma Yoga", names(ch))


class BruteForceCrossCheck(unittest.TestCase):
    """Rules re-derived independently from the docstring text, compared on random charts."""

    def expected(self, asc, s):
        house = {n: (s[n] - asc) % 12 + 1 for n in NAMES}
        out = set()
        exalt = {"Mars": 9, "Mercury": 5, "Jupiter": 3, "Venus": 11, "Saturn": 6}
        own = {"Mars": {0, 7}, "Mercury": {2, 5}, "Jupiter": {8, 11}, "Venus": {1, 6}, "Saturn": {9, 10}}
        label = {"Mars": "Ruchaka Yoga", "Mercury": "Bhadra Yoga", "Jupiter": "Hamsa Yoga",
                 "Venus": "Malavya Yoga", "Saturn": "Sasa Yoga"}
        for p in label:
            if house[p] in (1, 4, 7, 10) and (s[p] == exalt[p] or s[p] in own[p]):
                out.add(label[p])
        if (house["Jupiter"] - house["Moon"]) % 12 in (0, 3, 6, 9):
            out.add("Gaja Kesari Yoga")
        if s["Sun"] == s["Mercury"]:
            out.add("Budhaditya Yoga")
        if s["Moon"] == s["Mars"]:
            out.add("Chandra-Mangal Yoga")
        # Lakshmi
        lord9 = LORD[SIGNS[(asc + 8) % 12]]
        lagna_lord = LORD[SIGNS[asc]]
        l9sign = s[lord9]
        dign9 = (l9sign in own.get(lord9, set()) or l9sign == exalt.get(lord9)
                 or (lord9 == "Sun" and l9sign == 4) or (lord9 == "Sun" and l9sign == 0)
                 or (lord9 == "Moon" and l9sign in (3, 1)))
        if dign9 and house[lord9] in (1, 4, 7, 10, 5, 9) and house[lagna_lord] not in (6, 8, 12):
            out.add("Lakshmi Yoga")
        # Saraswati
        okh = {1, 4, 7, 10, 5, 9, 2}
        friends_j = {"Sun", "Moon", "Mars", "Jupiter"}
        jup_ok = (s["Jupiter"] in own["Jupiter"] or s["Jupiter"] == 3 or LORD[SIGNS[s["Jupiter"]]] in friends_j)
        if all(house[p] in okh for p in ("Jupiter", "Venus", "Mercury")) and jup_ok:
            out.add("Saraswati Yoga")
        # Kemadruma
        mh = house["Moon"]
        around = {mh % 12 + 1, (mh - 2) % 12 + 1, mh}
        if not any(house[p] in around for p in ("Mercury", "Venus", "Mars", "Jupiter", "Saturn")) and mh not in (1, 4, 7, 10):
            out.add("Kemadruma Yoga")
        return out

    def test_20000_random_charts(self):
        rng = random.Random(2026)
        for i in range(20000):
            asc = rng.randrange(12)
            s = {n: rng.randrange(12) for n in NAMES}
            want = self.expected(asc, s)
            got = names(make_chart(asc, s))
            case(self, got == want, f"asc={SIGNS[asc]} {s}: got {sorted(got)} want {sorted(want)}")


class ResultShape(unittest.TestCase):
    def test_active_this_dasha_and_counts(self):
        ch = make_chart(0, base(Jupiter=3, Mars=0, Moon=0), dasha_lord="Jupiter")
        r = Y.compute_yogas(ch)
        self.assertEqual(r["current_dasha_lord"], "Jupiter")
        self.assertEqual(r["count"], len(r["yogas"]))
        by = {y["name"]: y for y in r["yogas"]}
        self.assertTrue(by["Gaja Kesari Yoga"]["active_this_dasha"])       # Moon/Jupiter involves Jupiter
        self.assertFalse(by["Ruchaka Yoga"]["active_this_dasha"])          # Mars only
        self.assertIn("never a fixed list", r["disclaimer"])

    def test_missing_dasha_is_tolerated(self):
        ch = make_chart(0, base())
        ch["dasha"] = {}
        self.assertIsNone(Y.compute_yogas(ch)["current_dasha_lord"])
        ch.pop("dasha")
        self.assertIsNone(Y.compute_yogas(ch)["current_dasha_lord"])

    def test_every_yoga_has_name_category_meaning(self):
        rng = random.Random(5)
        for _ in range(500):
            ch = make_chart(rng.randrange(12), {n: rng.randrange(12) for n in NAMES})
            for y in Y.compute_yogas(ch)["yogas"]:
                case(self, all(y.get(k) for k in ("name", "category", "planet", "meaning")), y)


if __name__ == "__main__":
    unittest.main()
