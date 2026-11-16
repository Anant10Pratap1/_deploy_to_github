"""
Stage 2 / Batch B: numerology (Stage 1 finding: master numbers 11/22/33 had
no ruling planet; moolank was not a single digit as documented).
"""
import ast
import os
import sys
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import numerology as N  # noqa: E402
from casecount import case  # noqa: E402


def digits_to_root(n):
    """Independent reference: digital root via the 9-modulus identity."""
    return 0 if n == 0 else 1 + (n - 1) % 9


class Reduction(unittest.TestCase):
    def test_single_digit_matches_digital_root_for_every_number(self):
        for n in range(1, 20000):
            case(self, N.single_digit(n) == digits_to_root(n), n)
            case(self, N.reduce_number(n, keep_master=False) == digits_to_root(n), n)

    def test_keep_master_only_for_11_22_33(self):
        for n in range(1, 5000):
            r = N.reduce_number(n)
            case(self, (r in N.MASTER_NUMBERS) or 1 <= r <= 9, n)
        self.assertEqual([N.reduce_number(n) for n in (11, 22, 33)], [11, 22, 33])
        self.assertEqual(N.reduce_number(29), 11)     # 2+9 = 11 stays master
        self.assertEqual(N.reduce_number(38), 11)
        self.assertEqual(N.reduce_number(44), 8)      # 44 is not a master number here
        self.assertEqual(N.reduce_number(0), 0)

    def test_negative_and_zero(self):
        self.assertEqual(N.reduce_number(-27), 9)
        self.assertIsNone(N.single_digit(0))
        self.assertIsNone(N.single_digit(None))


class Planets(unittest.TestCase):
    def test_every_possible_number_has_a_planet(self):
        for n in list(range(1, 10)) + [11, 22, 33]:
            case(self, N.planet_for(n) in set(N.NUMBER_PLANET.values()), n)

    def test_master_numbers_map_via_their_root(self):
        self.assertEqual(N.planet_for(11), "Moon")       # 11 -> 2
        self.assertEqual(N.planet_for(22), "Rahu")       # 22 -> 4
        self.assertEqual(N.planet_for(33), "Venus")      # 33 -> 6

    def test_table_is_the_standard_chaldean_vedic_assignment(self):
        self.assertEqual(N.NUMBER_PLANET, {1: "Sun", 2: "Moon", 3: "Jupiter", 4: "Rahu", 5: "Mercury",
                                           6: "Venus", 7: "Ketu", 8: "Saturn", 9: "Mars"})


class Calculation(unittest.TestCase):
    def test_every_birth_day_gets_a_single_digit_moolank_and_a_planet(self):
        for day in range(1, 32):
            r = N.calculate_numerology("Test Name", datetime(2000, 1, day))
            case(self, 1 <= r["moolank"] <= 9 and r["moolank_planet"] is not None, day)
            case(self, r["moolank"] == digits_to_root(day), day)

    def test_no_planet_is_ever_none_for_a_computed_number(self):
        """The exact Stage 1 bug, over every date in a century and varied names."""
        names = ["Anant Pratap Singh", "A", "Bb", "Zzz", "Mohammed Ali", "Lakshmi", "Q"]
        checked = 0
        for year in range(1925, 2026, 3):
            for month in range(1, 13):
                for day in (1, 11, 22, 28, 29, 30, 31):
                    try:
                        dt = datetime(year, month, day)
                    except ValueError:
                        continue
                    for name in names:
                        r = N.calculate_numerology(name, dt)
                        ok = r["moolank_planet"] and r["bhagyank_planet"] and r["name_planet"]
                        case(self, bool(ok), f"{name} {dt.date()} -> {r}")
                        checked += 1
        self.assertGreater(checked, 5000)

    def test_hand_worked_example(self):
        # 28-11-1995 -> day 28 -> 2+8=10 -> 1 ; digits 2+8+1+1+1+9+9+5=36 -> 9
        r = N.calculate_numerology("Anant", datetime(1995, 11, 28))
        self.assertEqual((r["moolank"], r["moolank_planet"]), (1, "Sun"))
        self.assertEqual((r["bhagyank"], r["bhagyank_planet"]), (9, "Mars"))
        # ANANT = 1+5+1+5+4 = 16 -> 7
        self.assertEqual((r["name_number"], r["name_planet"]), (7, "Ketu"))

    def test_born_on_the_11th_and_22nd(self):
        r = N.calculate_numerology("Ravi", datetime(1990, 3, 11))
        self.assertEqual((r["moolank"], r["moolank_planet"]), (2, "Moon"))
        r = N.calculate_numerology("Ravi", datetime(1990, 3, 22))
        self.assertEqual((r["moolank"], r["moolank_planet"]), (4, "Rahu"))
        r = N.calculate_numerology("Ravi", datetime(1990, 3, 29))
        self.assertEqual(r["moolank"], 2)                # 29 -> 11 -> 2 for a day-of-birth number

    def test_master_bhagyank_keeps_value_and_gets_planet(self):
        # 29-01-2001: 2+9+0+1+2+0+0+1 = 15 -> 6 ; find a real master: 02-09-1999: 0+2+0+9+1+9+9+9=39 -> 12 -> 3
        # 20-09-1990: 2+0+0+9+1+9+9+0 = 30 -> 3 ; 10-10-1990: 1+0+1+0+1+9+9+0 = 21 -> 3
        # 29-12-1990: 2+9+1+2+1+9+9+0 = 33 -> master 33
        r = N.calculate_numerology("Test", datetime(1990, 12, 29))
        self.assertEqual(r["bhagyank"], 33)
        self.assertTrue(r["bhagyank_is_master"])
        self.assertEqual(r["bhagyank_root"], 6)
        self.assertEqual(r["bhagyank_planet"], "Venus")

    def test_name_number_and_ignored_letters(self):
        r = N.calculate_numerology("Anant", datetime(2000, 1, 1))
        self.assertEqual((r["name_letters_counted"], r["name_letters_ignored"]), (5, 0))
        r = N.calculate_numerology("अनंत", datetime(2000, 1, 1))     # Devanagari: cannot be scored
        self.assertIsNone(r["name_number"])
        self.assertIsNone(r["name_planet"])
        self.assertGreater(r["name_letters_ignored"], 0)
        r = N.calculate_numerology("Anant अ", datetime(2000, 1, 1))
        self.assertEqual(r["name_letters_ignored"], 1)

    def test_spaces_punctuation_case_and_empty(self):
        a = N.calculate_numerology("Anant Pratap-Singh", datetime(2000, 1, 1))["name_number"]
        b = N.calculate_numerology("ANANTPRATAPSINGH", datetime(2000, 1, 1))["name_number"]
        self.assertEqual(a, b)
        r = N.calculate_numerology("", datetime(2000, 1, 1))
        self.assertIsNone(r["name_number"])
        r = N.calculate_numerology(None, datetime(2000, 1, 1))
        self.assertIsNone(r["name_number"])

    def test_chaldean_table_has_no_nine_and_covers_26_letters(self):
        self.assertEqual(set(N.CHALDEAN), set("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        self.assertNotIn(9, set(N.CHALDEAN.values()))
        for v in range(1, 9):
            self.assertIn(v, set(N.CHALDEAN.values()))

    def test_backwards_compatible_keys(self):
        r = N.calculate_numerology("Anant", datetime(1995, 11, 28))
        for key in ("moolank", "bhagyank", "name_number", "moolank_planet",
                    "bhagyank_planet", "name_planet"):
            self.assertIn(key, r)


class Display(unittest.TestCase):
    def test_describe(self):
        self.assertEqual(N.describe(6, "Venus"), "6 (Venus)")
        self.assertEqual(N.describe(33, "Venus", 6, True), "33, a master number, read as 6 (Venus)")
        self.assertEqual(N.describe(None, None), "not calculated (no letters this method can score)")

    def test_report_text_never_prints_none(self):
        import stubs
        R = stubs.import_with_stubs("report_builder")
        cases = [("Test", datetime(1990, 12, 29)), ("अनंत", datetime(2000, 1, 1)), ("", datetime(2000, 1, 1)),
                 ("Anant", datetime(1995, 11, 28))]
        for name, dob in cases:
            r = N.calculate_numerology(name, dob)
            for kind in ("moolank", "bhagyank", "name"):
                text = R._num_text(r, kind)
                case(self, "None" not in text, (name, kind, text))
        r = N.calculate_numerology("Test", datetime(1990, 12, 29))
        self.assertEqual(R._num_text(r, "bhagyank"), "33, a master number, read as 6 (Venus)")
        self.assertEqual(R._num_text(r, "moolank"), "2 (Moon)")
        self.assertTrue(R._num_text(N.calculate_numerology("अनंत", datetime(2000, 1, 1)), "name").startswith("not calculated"))


class AstroPyDelegates(unittest.TestCase):
    """astro.py (not importable without astropy) must use this module, not a copy."""

    def test_astro_no_longer_defines_its_own_numerology(self):
        with open(os.path.join(ROOT, "astro.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        defined = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        assigned = {t.id for n in tree.body if isinstance(n, ast.Assign)
                    for t in n.targets if isinstance(t, ast.Name)}
        self.assertNotIn("calculate_numerology", defined)
        self.assertNotIn("reduce_number", defined)
        self.assertNotIn("digit_sum", defined)
        self.assertNotIn("NUMBER_PLANET", assigned)
        imports = {a.name for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "numerology"
                   for a in n.names}
        self.assertEqual(imports, {"NUMBER_PLANET", "reduce_number", "digit_sum", "calculate_numerology"})


if __name__ == "__main__":
    unittest.main()
