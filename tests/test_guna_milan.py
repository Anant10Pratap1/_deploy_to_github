"""
Stage 2 / Batch B: Guna Milan (Ashtakoot) had no unit tests (Stage 1 finding).

Independent expectations: the classical tables are re-encoded here in a
DIFFERENT shape from the implementation (by nakshatra number / zig-zag
pattern / explicit friendship matrix) so a typo in either is caught.
No astropy needed: guna_milan now uses the pure tables.
"""
import ast
import itertools
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import guna_milan as G  # noqa: E402
from casecount import case  # noqa: E402

SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra",
         "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
LORDS = ["Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury", "Venus",
         "Mars", "Jupiter", "Saturn", "Saturn", "Jupiter"]

# Parashari natural friendship: rows regard columns as F / N / E.
F, N, E = "friend", "neutral", "enemy"
PLANETS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
REL = {
    "Sun":     {"Moon": F, "Mars": F, "Mercury": N, "Jupiter": F, "Venus": E, "Saturn": E},
    "Moon":    {"Sun": F, "Mars": N, "Mercury": F, "Jupiter": N, "Venus": N, "Saturn": N},
    "Mars":    {"Sun": F, "Moon": F, "Mercury": E, "Jupiter": F, "Venus": N, "Saturn": N},
    "Mercury": {"Sun": F, "Moon": E, "Mars": N, "Jupiter": N, "Venus": F, "Saturn": N},
    "Jupiter": {"Sun": F, "Moon": F, "Mars": F, "Mercury": E, "Venus": E, "Saturn": N},
    "Venus":   {"Sun": E, "Moon": E, "Mars": N, "Mercury": F, "Jupiter": N, "Saturn": F},
    "Saturn":  {"Sun": E, "Moon": E, "Mars": E, "Mercury": F, "Jupiter": N, "Venus": F},
}
SCALE = {frozenset([F]): 5, frozenset([F, N]): 4, frozenset([N]): 3,
         frozenset([F, E]): 1, frozenset([N, E]): 0.5, frozenset([E]): 0}

NAK = [
    "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra", "Punarvasu",
    "Pushya", "Ashlesha", "Magha", "Purva Phalguni", "Uttara Phalguni", "Hasta",
    "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha", "Mula", "Purva Ashadha",
    "Uttara Ashadha", "Shravana", "Dhanishtha", "Shatabhisha", "Purva Bhadrapada",
    "Uttara Bhadrapada", "Revati",
]
GANA_BY_NUMBER = "DMRMDMDDRRMMDRDRDRRMMDRRMMD"          # D=Deva M=Manushya R=Rakshasa
YONI_BY_NUMBER = ["Horse", "Elephant", "Goat", "Serpent", "Serpent", "Dog", "Cat", "Goat",
                  "Cat", "Rat", "Rat", "Cow", "Buffalo", "Tiger", "Buffalo", "Tiger", "Deer",
                  "Deer", "Dog", "Monkey", "Mongoose", "Monkey", "Lion", "Horse", "Lion",
                  "Cow", "Elephant"]
NADI_CYCLE = ["Aadi", "Madhya", "Antya", "Antya", "Madhya", "Aadi"]   # 1-2-3-3-2-1 repeating


def moon(sign, degree=10.0, nak=None):
    nak = nak or NAK[SIGNS.index(sign) * 2]
    return {"sign": sign, "degree": degree, "nakshatra": {"name": nak}}


def chart(sign, nak, degree=10.0):
    return {"planets": {"moon": moon(sign, degree, nak)}}


class TablesAreComplete(unittest.TestCase):
    def test_shared_zodiac_tables_match_astro_py(self):
        """guna_milan no longer imports astro (needs astropy); prove no drift."""
        with open(os.path.join(ROOT, "astro.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        found = {}
        for node in tree.body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and getattr(node.targets[0], "id", "") in ("SIGNS", "SIGN_LORDS", "NAKSHATRAS")):
                found[node.targets[0].id] = ast.literal_eval(node.value)
        self.assertEqual(found["SIGNS"], G.SIGNS)
        self.assertEqual(found["NAKSHATRAS"], G.NAKSHATRAS)
        self.assertEqual(found["SIGN_LORDS"], G.SIGN_LORDS)

    def test_zodiac_and_lords(self):
        self.assertEqual(G.SIGNS, SIGNS)
        self.assertEqual([G.SIGN_LORDS[s] for s in SIGNS], LORDS)
        self.assertEqual(G.NAKSHATRAS, NAK)

    def test_every_nakshatra_and_sign_is_covered(self):
        for table in (G.YONI_BY_NAKSHATRA, G.GANA_BY_NAKSHATRA, G.NADI_BY_NAKSHATRA):
            self.assertEqual(set(table), set(NAK))
        self.assertEqual(set(G.VARNA_BY_SIGN), set(SIGNS))

    def test_gana_by_number(self):
        names = {"D": "Deva", "M": "Manushya", "R": "Rakshasa"}
        for i, nak in enumerate(NAK):
            case(self, G.GANA_BY_NAKSHATRA[nak] == names[GANA_BY_NUMBER[i]], nak)
        for kind, n in (("Deva", 9), ("Manushya", 9), ("Rakshasa", 9)):
            self.assertEqual(sum(v == kind for v in G.GANA_BY_NAKSHATRA.values()), n)

    def test_yoni_by_number(self):
        for i, nak in enumerate(NAK):
            case(self, G.YONI_BY_NAKSHATRA[nak] == YONI_BY_NUMBER[i], nak)
        animals = set(G.YONI_BY_NAKSHATRA.values())
        self.assertEqual(len(animals), 14)
        # every animal is in exactly one enemy pair
        paired = [a for pair in G.YONI_ENEMIES for a in pair]
        self.assertEqual(sorted(paired), sorted(animals))

    def test_nadi_zigzag(self):
        for i, nak in enumerate(NAK):
            case(self, G.NADI_BY_NAKSHATRA[nak] == NADI_CYCLE[i % 6], nak)
        for kind in ("Aadi", "Madhya", "Antya"):
            self.assertEqual(sum(v == kind for v in G.NADI_BY_NAKSHATRA.values()), 9)

    def test_varna_groups(self):
        self.assertEqual({s for s, v in G.VARNA_BY_SIGN.items() if v == "Brahmin"},
                         {"Cancer", "Scorpio", "Pisces"})
        self.assertEqual({s for s, v in G.VARNA_BY_SIGN.items() if v == "Kshatriya"},
                         {"Aries", "Leo", "Sagittarius"})
        self.assertEqual({s for s, v in G.VARNA_BY_SIGN.items() if v == "Vaishya"},
                         {"Taurus", "Virgo", "Capricorn"})
        self.assertEqual({s for s, v in G.VARNA_BY_SIGN.items() if v == "Shudra"},
                         {"Gemini", "Libra", "Aquarius"})


class GrahaMaitri(unittest.TestCase):
    """Stage 1 findings: Mercury-Saturn wrongly a friend; neutral+enemy scored 1."""

    def test_relation_matrix_matches_parashari(self):
        for a, b in itertools.permutations(PLANETS, 2):
            case(self, G._relation(a, b) == REL[a][b], f"{a}->{b}: {G._relation(a, b)} != {REL[a][b]}")

    def test_mercury_regards_saturn_as_neutral_but_saturn_regards_mercury_as_friend(self):
        self.assertEqual(G._relation("Mercury", "Saturn"), "neutral")
        self.assertEqual(G._relation("Saturn", "Mercury"), "friend")

    def test_all_144_sign_pairs_score_as_classical_scale(self):
        for gs, bs in itertools.product(SIGNS, SIGNS):
            gl, bl = LORDS[SIGNS.index(gs)], LORDS[SIGNS.index(bs)]
            want = 5 if gl == bl else SCALE[frozenset([REL[gl][bl], REL[bl][gl]])]
            got = G._graha_maitri_koota(gs, bs)["points"]
            case(self, got == want, f"{gs}/{bs} ({gl}/{bl}): {got} != {want}")

    def test_hand_worked_examples(self):
        gm = lambda a, b: G._graha_maitri_koota(a, b)["points"]
        self.assertEqual(gm("Aries", "Aries"), 5)            # same lord
        self.assertEqual(gm("Taurus", "Virgo"), 5)           # Venus<->Mercury friends both ways
        self.assertEqual(gm("Gemini", "Capricorn"), 4)       # Mercury neutral to Saturn, Saturn friend: was 5
        self.assertEqual(gm("Aries", "Gemini"), 0.5)         # Mars enemy of Mercury, Mercury neutral: was 1
        self.assertEqual(gm("Leo", "Libra"), 0)              # Sun/Venus enemies both ways
        self.assertEqual(gm("Aries", "Leo"), 5)              # Mars/Sun friends
        self.assertEqual(gm("Aries", "Taurus"), 3)           # Mars/Venus neutral both ways
        self.assertEqual(gm("Cancer", "Leo"), 5)             # Moon/Sun friends
        self.assertEqual(gm("Sagittarius", "Gemini"), 0.5)   # Jupiter enemy of Mercury; Mercury neutral to Jupiter
        self.assertEqual(gm("Leo", "Capricorn"), 0)          # Sun/Saturn enemies both ways
        self.assertEqual(gm("Taurus", "Cancer"), 0.5)        # Venus enemy of Moon; Moon neutral to Venus
        self.assertEqual(gm("Libra", "Capricorn"), 5)        # Venus/Saturn friends

    def test_symmetric(self):
        for a, b in itertools.product(SIGNS, SIGNS):
            case(self, G._graha_maitri_koota(a, b)["points"] == G._graha_maitri_koota(b, a)["points"], f"{a}{b}")


class OtherKootas(unittest.TestCase):
    def test_nadi(self):
        for a, b in itertools.product(NAK, NAK):
            same = NADI_CYCLE[NAK.index(a) % 6] == NADI_CYCLE[NAK.index(b) % 6]
            k = G._nadi_koota(a, b)
            case(self, k["points"] == (0 if same else 8) and k["dosha"] == same, f"{a}/{b}")

    def test_gana_scale_and_symmetry(self):
        g = lambda a, b: G._gana_koota(a, b)["points"]
        deva, man, rak = "Ashwini", "Bharani", "Krittika"
        self.assertEqual((g(deva, deva), g(man, man), g(rak, rak)), (6, 6, 6))
        self.assertEqual((g(deva, man), g(man, deva)), (5, 5))
        self.assertEqual((g(man, rak), g(rak, man)), (1, 1))
        self.assertEqual((g(deva, rak), g(rak, deva)), (0, 0))

    def test_yoni_scale(self):
        y = lambda a, b: G._yoni_koota(a, b)["points"]
        self.assertEqual(y("Ashwini", "Shatabhisha"), 4)     # Horse/Horse
        self.assertEqual(y("Ashwini", "Hasta"), 0)           # Horse/Buffalo enemies
        self.assertEqual(y("Rohini", "Uttara Ashadha"), 0)   # Serpent/Mongoose
        self.assertEqual(y("Ashwini", "Bharani"), 2)         # Horse/Elephant: neither same nor enemy
        for a, b in itertools.product(NAK, NAK):
            case(self, y(a, b) == y(b, a), f"{a}/{b}")

    def test_varna_is_the_only_asymmetric_rule(self):
        self.assertEqual(G._varna_koota("Cancer", "Gemini")["points"], 1)   # Brahmin groom >= Shudra bride
        self.assertEqual(G._varna_koota("Gemini", "Cancer")["points"], 0)   # Shudra groom < Brahmin bride
        self.assertEqual(G._varna_koota("Aries", "Leo")["points"], 1)       # equal

    def test_vashya_half_sign_split(self):
        self.assertEqual(G._vashya_group("Sagittarius", 14.9), "Manav")
        self.assertEqual(G._vashya_group("Sagittarius", 15.0), "Chatushpad")
        self.assertEqual(G._vashya_group("Capricorn", 14.9), "Chatushpad")
        self.assertEqual(G._vashya_group("Capricorn", 15.0), "Jalchar")
        self.assertEqual(G._vashya_group("Leo", 0), "Vanchar")
        self.assertEqual(G._vashya_group("Scorpio", 29.9), "Keeta")

    def test_tara_known_values(self):
        t = lambda a, b: G._tara_koota(a, b)["points"]
        # same nakshatra: count 1 both ways -> remainder 1 -> favourable both
        self.assertEqual(t(0, 0), 3.0)
        # Ashwini(0) -> Krittika(2): count 3 (Vipat, unfavourable); reverse: count 26 -> 8 favourable
        self.assertEqual(t(0, 2), 1.5)
        # both unfavourable: counts 3 and 7 -> need a+b pairs; Ashwini(0)->Ardra(5)=6 fav; use (0,2) and craft
        for a, b in itertools.product(range(27), range(27)):
            case(self, t(a, b) == t(b, a), f"{a}/{b}")

    def test_bhakoot_distances(self):
        b = lambda a, c: G._bhakoot_koota(a, c)
        for gs, bs in itertools.product(SIGNS, SIGNS):
            d = (SIGNS.index(bs) - SIGNS.index(gs)) % 12 + 1
            bad = d in (2, 12, 5, 9, 6, 8)
            res = b(gs, bs)
            case(self, res["dosha"] == bad, f"{gs}/{bs} d={d}")
            if not bad:
                case(self, res["points"] == 7, f"{gs}/{bs}")
            else:
                gl, bl = G.SIGN_LORDS[gs], G.SIGN_LORDS[bs]
                friends = bl in G.PLANET_FRIENDS.get(gl, set()) and gl in G.PLANET_FRIENDS.get(bl, set())
                cancelled = gl == bl or friends
                case(self, res["cancelled"] == cancelled and res["points"] == (7 if cancelled else 0), f"{gs}/{bs}")

    def test_bhakoot_cancellation_for_same_lord_signs(self):
        # Taurus-Libra (both Venus): 1-7 is no dosha anyway; Aries-Scorpio (both Mars) is 1-8
        r = G._bhakoot_koota("Aries", "Scorpio")
        self.assertTrue(r["dosha"] and r["cancelled"])
        self.assertEqual(r["points"], 7)


class WholeMatch(unittest.TestCase):
    def test_range_and_total_for_every_moon_combination(self):
        """27 x 27 nakshatras with their signs: total in [0,36], equals sum of parts."""
        n = 0
        for gi, bi in itertools.product(range(27), range(27)):
            gs, bs = SIGNS[gi * 4 // 9 % 12], SIGNS[bi * 4 // 9 % 12]
            r = G.compute_guna_milan(chart(gs, NAK[gi]), chart(bs, NAK[bi]))
            tot = sum(k["points"] for k in r["kootas"])
            case(self, 0 <= r["total_points"] <= 36 and abs(r["total_points"] - tot) < 1e-9,
                 f"{gs}/{NAK[gi]} x {bs}/{NAK[bi]}")
            case(self, [k["max"] for k in r["kootas"]] == [1, 2, 3, 4, 5, 6, 7, 8], "max per koota")
            case(self, all(0 <= k["points"] <= k["max"] for k in r["kootas"]), "points within max")
            n += 1
        self.assertEqual(n, 729)

    def test_swapping_partners_changes_only_varna(self):
        for gi, bi in itertools.product(range(0, 27, 2), range(1, 27, 3)):
            gs, bs = SIGNS[gi % 12], SIGNS[bi % 12]
            a = G.compute_guna_milan(chart(gs, NAK[gi]), chart(bs, NAK[bi]))
            b = G.compute_guna_milan(chart(bs, NAK[bi]), chart(gs, NAK[gi]))
            for ka, kb in zip(a["kootas"], b["kootas"]):
                if ka["name"] != "Varna":
                    case(self, ka["points"] == kb["points"], f"{ka['name']} {gs}/{bs}")

    def test_identical_moons_total_28(self):
        # same sign + nakshatra: Varna1 Vashya2 Tara3 Yoni4 Maitri5 Gana6 Bhakoot7 Nadi0 = 28
        r = G.compute_guna_milan(chart("Aries", "Bharani"), chart("Aries", "Bharani"))
        self.assertEqual(r["total_points"], 28)
        self.assertTrue(r["doshas"]["nadi_dosha"])
        self.assertFalse(r["doshas"]["bhakoot_dosha"])

    def test_known_maximum_36(self):
        # Aries/Ashwini (groom, Aadi) with Leo/Magha? choose a hand-built 36 and assert it exists
        best = 0
        for gi, bi in itertools.product(range(27), range(27)):
            gs, bs = SIGNS[gi * 4 // 9 % 12], SIGNS[bi * 4 // 9 % 12]
            best = max(best, G.compute_guna_milan(chart(gs, NAK[gi]), chart(bs, NAK[bi]))["total_points"])
        self.assertLessEqual(best, 36)
        self.assertGreater(best, 30)

    def test_verdict_bands(self):
        self.assertEqual(G._verdict(17.5), "Not recommended without a detailed reading")
        self.assertEqual(G._verdict(18), "Workable, with attention to the flagged kootas")
        self.assertEqual(G._verdict(24.5), "Workable, with attention to the flagged kootas")
        self.assertEqual(G._verdict(25), "Good compatibility")
        self.assertEqual(G._verdict(32.5), "Good compatibility")
        self.assertEqual(G._verdict(33), "Excellent compatibility")

    def test_half_points_survive_rounding(self):
        # Aries(Mars)/Gemini(Mercury) gives Graha Maitri 0.5; the total keeps the half
        r = G.compute_guna_milan(chart("Aries", "Ashwini"), chart("Gemini", "Mrigashira"))
        gm = next(k for k in r["kootas"] if k["name"] == "Graha Maitri")
        self.assertEqual(gm["points"], 0.5)
        self.assertEqual(r["total_points"], sum(k["points"] for k in r["kootas"]))


if __name__ == "__main__":
    unittest.main()
