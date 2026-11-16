"""
Stage 2 / Batch B: kundli.py had no tests. Checks the geometry of both chart
styles against the traditional layout, that every graha appears exactly once,
that crowded houses stay inside their region, and that the SVG is
well-formed XML.
"""
import os
import random
import re
import sys
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import kundli as K  # noqa: E402
from casecount import case  # noqa: E402

SIGNS = list(K.SIGN_NUMBER)
NAMES = ["Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Rahu", "Ketu"]
SHORT = {v: k for k, v in K.GRAHA_SHORT.items()}
NS = {"s": "http://www.w3.org/2000/svg"}


def make_chart(asc_sign, planet_house, retro=("Rahu", "Ketu")):
    houses = [{"house": h + 1, "sign": SIGNS[(asc_sign + h) % 12]} for h in range(12)]
    planets = {n.lower(): {"name": n, "house": planet_house[n], "retrograde": n in retro} for n in NAMES}
    return {"planets": planets, "houses": houses, "ascendant": {"sign": SIGNS[asc_sign]}}


def spread(asc=0):
    return make_chart(asc, {n: i % 12 + 1 for i, n in enumerate(NAMES)})


def point_in_polygon(px, py, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def texts(svg):
    root = ET.fromstring(svg)
    out = []
    for t in root.iter("{http://www.w3.org/2000/svg}text"):
        out.append((float(t.get("x")), float(t.get("y")), (t.text or "").strip(), t.get("font-size")))
    return out


class Tables(unittest.TestCase):
    def test_sign_numbers_are_a_bijection_1_to_12(self):
        self.assertEqual(sorted(K.SIGN_NUMBER.values()), list(range(1, 13)))
        self.assertEqual(K.SIGN_NUMBER["Aries"], 1)
        self.assertEqual(K.SIGN_NUMBER["Pisces"], 12)
        self.assertEqual(K.NUMBER_SIGN[8], "Scorpio")

    def test_every_graha_has_a_two_letter_code(self):
        self.assertEqual(set(K.GRAHA_SHORT), set(NAMES))
        self.assertEqual(len(set(K.GRAHA_SHORT.values())), 9)
        self.assertTrue(all(len(v) == 2 for v in K.GRAHA_SHORT.values()))

    def test_house_tables_complete(self):
        for table in (K.HOUSE_COLORS, K.HOUSE_MEANINGS, K.NORTH_HOUSE_POLYGONS, K.NORTH_LAYOUT):
            self.assertEqual(set(table), set(range(1, 13)))
        for c in K.HOUSE_COLORS.values():
            self.assertRegex(c, r"^#[0-9a-f]{6}$")


class NorthGeometry(unittest.TestCase):
    def test_label_anchor_points_lie_inside_their_house_region(self):
        for h in range(1, 13):
            poly = K.NORTH_HOUSE_POLYGONS[h]
            for kind in ("centre", "number"):
                x, y = K.NORTH_LAYOUT[h][kind]
                case(self, point_in_polygon(x, y, poly), f"house {h} {kind} {(x, y)}")

    def test_regions_tile_the_square_without_gaps(self):
        def area(poly):
            return abs(sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
                           for i in range(len(poly)))) / 2
        total = sum(area(p) for p in K.NORTH_HOUSE_POLYGONS.values())
        self.assertAlmostEqual(total, 398 * 398, delta=398 * 398 * 0.002)

    def test_traditional_arrangement_house1_top_then_anticlockwise(self):
        c = {h: K.NORTH_LAYOUT[h]["centre"] for h in range(1, 13)}
        self.assertLess(c[1][1], 150)                      # house 1: top, centred
        self.assertAlmostEqual(c[1][0], 200, delta=1)
        self.assertLess(c[4][0], 150)                      # house 4: left
        self.assertGreater(c[7][1], 250)                   # house 7: bottom
        self.assertGreater(c[10][0], 250)                  # house 10: right
        for h in (2, 3):
            self.assertLess(c[h][0], 150)                  # 2, 3 upper-left
            self.assertLess(c[h][1], 150)
        for h in (5, 6):
            self.assertLess(c[h][0], 150)                  # 5, 6 lower-left
            self.assertGreater(c[h][1], 250)
        for h in (8, 9):
            self.assertGreater(c[h][0], 250)               # 8, 9 lower-right
            self.assertGreater(c[h][1], 250)
        for h in (11, 12):
            self.assertGreater(c[h][0], 250)               # 11, 12 upper-right
            self.assertLess(c[h][1], 150)

    def test_rashi_number_in_house_1_is_the_ascendant_and_increases_anticlockwise(self):
        for asc in range(12):
            chart = make_chart(asc, {n: 1 for n in NAMES})
            svg = K.north_indian_svg(chart)
            nums = {}
            for x, y, t, size in texts(svg):
                if size == "11":
                    for h in range(1, 13):
                        if (x, y) == tuple(float(v) for v in K.NORTH_LAYOUT[h]["number"]):
                            nums[h] = int(t)
            case(self, nums == {h: (asc + h - 1) % 12 + 1 for h in range(1, 13)}, asc)


class SouthGeometry(unittest.TestCase):
    def test_traditional_rashi_positions(self):
        L = K.SOUTH_LAYOUT
        self.assertEqual(L[12], (0, 0))      # Pisces top-left
        self.assertEqual(L[1], (1, 0))       # Aries second from left on top
        self.assertEqual(L[3], (3, 0))       # Gemini top-right
        self.assertEqual(L[6], (3, 3))       # Virgo bottom-right
        self.assertEqual(L[9], (0, 3))       # Sagittarius bottom-left
        self.assertEqual(len(set(L.values())), 12)
        for col, row in L.values():
            self.assertTrue(col in (0, 3) or row in (0, 3))   # perimeter only
        # going 1..12 walks the ring clockwise with no jumps
        order = [L[n] for n in range(1, 13)]
        for a, b in zip(order, order[1:] + order[:1]):
            self.assertEqual(abs(a[0] - b[0]) + abs(a[1] - b[1]), 1)

    def test_lagna_marker_sits_on_the_ascendant_sign_only(self):
        for asc in range(12):
            svg = K.south_indian_svg(make_chart(asc, {n: 1 for n in NAMES}))
            self.assertEqual(svg.count(">La</text>"), 1, asc)
            col, row = K.SOUTH_LAYOUT[asc + 1]
            self.assertIn(f'M{col * 100} {row * 100} L{col * 100 + 100} {row * 100 + 100}', svg)

    def test_planet_lands_in_the_cell_of_its_sign(self):
        for asc in (0, 5, 11):
            for house in range(1, 13):
                chart = make_chart(asc, {n: 1 for n in NAMES})
                chart["planets"]["jupiter"]["house"] = house
                sign_number = (asc + house - 1) % 12 + 1
                col, row = K.SOUTH_LAYOUT[sign_number]
                found = [(x, y) for x, y, t, _ in texts(K.south_indian_svg(chart)) if t == "Ju"]
                self.assertEqual(len(found), 1)
                x, y = found[0]
                case(self, col * 100 < x < col * 100 + 100 and row * 100 < y < row * 100 + 100, (asc, house))


class Contents(unittest.TestCase):
    def test_every_graha_appears_exactly_once_in_both_styles(self):
        rng = random.Random(11)
        for _ in range(300):
            chart = make_chart(rng.randrange(12), {n: rng.randint(1, 12) for n in NAMES})
            for svg in (K.north_indian_svg(chart), K.south_indian_svg(chart)):
                labels = [re.sub("ᴿ", "", t) for _, _, t, _ in texts(svg) if re.sub("ᴿ", "", t) in SHORT]
                case(self, sorted(labels) == sorted(K.GRAHA_SHORT.values()), labels)

    def test_retrograde_marker_only_on_retrograde_planets(self):
        chart = make_chart(0, {n: 1 for n in NAMES}, retro=("Saturn", "Rahu", "Ketu"))
        labels = [t for _, _, t, _ in texts(K.north_indian_svg(chart))]
        for code in ("Saᴿ", "Raᴿ", "Keᴿ"):
            self.assertIn(code, labels)
        for code in ("Su", "Mo", "Ma", "Me", "Ju", "Ve"):
            self.assertIn(code, labels)
            self.assertNotIn(code + "ᴿ", labels)

    def test_unknown_planet_name_falls_back_to_two_letters(self):
        chart = spread()
        chart["planets"]["x"] = {"name": "Uranus", "house": 3, "retrograde": False}
        self.assertIn("Ur", [t for _, _, t, _ in texts(K.north_indian_svg(chart))])

    def test_text_grid_lists_every_house_and_planet(self):
        grid = K.text_grid(spread(2))
        lines = grid.splitlines()
        self.assertEqual(len(lines), 2 + 12)
        self.assertIn("Gemini", lines[2])
        self.assertIn("Su", lines[2])
        empty = make_chart(0, {n: 1 for n in NAMES})
        self.assertIn(" -", K.text_grid(empty).splitlines()[3])

    def test_build_returns_all_three(self):
        out = K.build(spread())
        self.assertEqual(set(out), {"north_indian_svg", "south_indian_svg", "text_grid"})


class Robustness(unittest.TestCase):
    def test_svgs_are_well_formed_xml_for_every_ascendant(self):
        for asc in range(12):
            for fn in (K.north_indian_svg, K.south_indian_svg):
                ET.fromstring(fn(spread(asc)))

    def test_aria_label_names_the_lagna(self):
        self.assertIn('aria-label="North Indian kundli, Scorpio Lagna"', K.north_indian_svg(spread(7)))
        self.assertIn('aria-label="South Indian kundli, Scorpio Lagna"', K.south_indian_svg(spread(7)))

    def test_no_scripts_or_event_handlers_in_output(self):
        for svg in (K.north_indian_svg(spread()), K.south_indian_svg(spread())):
            self.assertNotRegex(svg.lower(), r"<script|\son\w+=|javascript:")

    def test_stellium_stays_inside_its_region(self):
        """All nine grahas in one house (the worst case) must remain inside the house's region."""
        for h in range(1, 13):
            chart = make_chart(0, {n: h for n in NAMES})
            north = K.north_indian_svg(chart)
            poly = K.NORTH_HOUSE_POLYGONS[h]
            pts = [(x, y) for x, y, t, _ in texts(north) if re.sub("ᴿ", "", t) in SHORT]
            self.assertEqual(len(pts), 9)
            for x, y in pts:
                case(self, point_in_polygon(x, y, poly), f"north house {h}: {(x, y)}")
            south = K.south_indian_svg(chart)
            col, row = K.SOUTH_LAYOUT[(0 + h - 1) % 12 + 1]
            for x, y, t, _ in texts(south):
                if re.sub("ᴿ", "", t) in SHORT:
                    case(self, col * 100 + 8 < x < col * 100 + 92 and row * 100 + 16 < y < row * 100 + 92,
                         f"south house {h}: {(x, y)}")

    def test_up_to_four_planets_stay_in_a_single_column(self):
        svg = f'<svg xmlns="http://www.w3.org/2000/svg">{K._stack(["Su", "Mo", "Ma", "Me"], 100, 100)}</svg>'
        self.assertEqual({x for x, _, _, _ in texts(svg)}, {100.0})
        svg5 = f'<svg xmlns="http://www.w3.org/2000/svg">{K._stack(list("abcde"), 100, 100)}</svg>'
        self.assertEqual({x for x, _, _, _ in texts(svg5)}, {83.0, 117.0})
        self.assertEqual(K._stack([], 1, 1), "")


if __name__ == "__main__":
    unittest.main()
