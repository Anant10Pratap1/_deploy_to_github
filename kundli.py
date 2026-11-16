"""
Sanatan Drishti - traditional kundli diagrams.

Draws the birth chart the way it is drawn on paper, as SVG, in Python.
Deterministic: the diagram is generated from the same chart dict the
rest of the report uses, so it can never disagree with the tables.

Two traditional styles:

  North Indian (diamond)  - house positions are FIXED, the rashi moves.
                            House 1 is always the top-centre diamond.
  South Indian (square)   - rashi positions are FIXED, the Lagna moves
                            and is marked with a diagonal stroke.

The SVG uses `currentColor`, so it inherits the page's text colour and
works unchanged in light and dark themes.
"""

from __future__ import annotations

from typing import Any, Dict, List


# Short forms used inside the chart cells.
GRAHA_SHORT = {
    "Sun": "Su",
    "Moon": "Mo",
    "Mars": "Ma",
    "Mercury": "Me",
    "Jupiter": "Ju",
    "Venus": "Ve",
    "Saturn": "Sa",
    "Rahu": "Ra",
    "Ketu": "Ke",
}

SIGN_NUMBER = {
    "Aries": 1, "Taurus": 2, "Gemini": 3, "Cancer": 4,
    "Leo": 5, "Virgo": 6, "Libra": 7, "Scorpio": 8,
    "Sagittarius": 9, "Capricorn": 10, "Aquarius": 11, "Pisces": 12,
}

NUMBER_SIGN = {number: sign for sign, number in SIGN_NUMBER.items()}


# Pastel, colour-vision-checked fill per house (ColorBrewer Set3 lineage,
# reordered so no two numerically-adjacent houses - which are also the
# spatially-adjacent regions on both diagrams - share a red/green or
# near-identical hue). Decorative/secondary channel only: position and
# the "H<n>" / rashi number label remain the primary identifier, per the
# house always being labelled regardless of colour.
HOUSE_COLORS = {
    1:  "#8dd3c7",   # teal
    2:  "#fb8072",   # coral
    3:  "#80b1d3",   # blue
    4:  "#fdb462",   # orange
    5:  "#bebada",   # lavender
    6:  "#b3de69",   # green
    7:  "#fccde5",   # pink
    8:  "#ffed6f",   # yellow
    9:  "#bc80bd",   # purple
    10: "#ccebc5",   # mint
    11: "#f2b4bf",   # rose
    12: "#ffffb3",   # pale gold
}


# One-line plain-English meaning per house, used as a native SVG hover
# tooltip on the coloured region (<title>) - so what a house "means" is
# explained right where a reader is looking, not just in a glossary.
HOUSE_MEANINGS = {
    1:  "Self, body, personality and overall vitality",
    2:  "Wealth, family, speech and personal values",
    3:  "Courage, siblings, communication and short journeys",
    4:  "Home, mother, comfort, property and emotional roots",
    5:  "Children, intelligence, creativity and romance",
    6:  "Health, daily work, debts and obstacles",
    7:  "Marriage, partnerships and business dealings",
    8:  "Longevity, transformation and hidden matters",
    9:  "Fortune, father, higher learning and dharma",
    10: "Career, status, public reputation and authority",
    11: "Gains, income, elder siblings and aspirations",
    12: "Losses, expenses, foreign lands and spirituality",
}


# ======================================================================
# SHARED HELPERS
# ======================================================================

def _occupants(chart: Dict[str, Any]) -> Dict[int, List[str]]:
    """house number -> ['Su', 'Mo (R)', ...]"""

    by_house: Dict[int, List[str]] = {h: [] for h in range(1, 13)}

    for planet in chart["planets"].values():

        short = GRAHA_SHORT.get(planet["name"], planet["name"][:2])

        if planet.get("retrograde"):
            short += "ᴿ"          # small capital R

        by_house[planet["house"]].append(short)

    return by_house


def _house_signs(chart: Dict[str, Any]) -> Dict[int, int]:
    """house number -> rashi number (1..12)"""

    return {
        house["house"]: SIGN_NUMBER[house["sign"]]
        for house in chart["houses"]
    }


def _stack(items: List[str], x: float, y: float, size: float = 13.0) -> str:
    """
    Centre a short stack of graha labels on (x, y).

    Up to four labels stand in one column. Five or more (a stellium) are laid
    out in two columns, so a house holding all nine grahas still fits inside
    the smallest region (a 100 x 100 South Indian cell or a North Indian corner
    triangle) instead of running out of it.
    """

    if not items:
        return ""

    step = size + 2.0

    columns = 1 if len(items) <= 4 else 2
    rows = -(-len(items) // columns)          # ceiling division

    start = y - (rows - 1) * step / 2.0
    offsets = (0.0,) if columns == 1 else (-17.0, 17.0)

    parts = []

    for index, item in enumerate(items):
        row, col = divmod(index, columns)
        parts.append(
            f'<text x="{x + offsets[col]:.1f}" y="{start + row * step:.1f}" '
            f'font-size="{size}" text-anchor="middle" '
            f'dominant-baseline="middle" fill="currentColor" '
            f'font-family="ui-sans-serif, system-ui, sans-serif">'
            f'{item}</text>'
        )

    return "\n".join(parts)


def _number(value: int, x: float, y: float) -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="11" '
        f'text-anchor="middle" dominant-baseline="middle" '
        f'fill="currentColor" opacity="0.55" '
        f'font-family="ui-sans-serif, system-ui, sans-serif">'
        f'{value}</text>'
    )


# ======================================================================
# NORTH INDIAN (DIAMOND)
# ======================================================================

# House-region polygons for the coloured fill, in the same 400 x 400 box.
# The diamond (outer square + both diagonals + the rhombus joining the
# four edge midpoints) splits the square into 4 kite quadrilaterals
# (houses 1/4/7/10, each pointing at an edge midpoint) and 8 corner
# triangles (the rest, two per corner).
NORTH_HOUSE_POLYGONS = {
    1:  [(200, 1),   (100, 100), (200, 200), (300, 100)],
    2:  [(1, 1),     (200, 1),   (100, 100)],
    3:  [(1, 1),     (100, 100), (1, 200)],
    4:  [(1, 200),   (100, 300), (200, 200), (100, 100)],
    5:  [(1, 399),   (1, 200),   (100, 300)],
    6:  [(1, 399),   (100, 300), (200, 399)],
    7:  [(200, 399), (300, 300), (200, 200), (100, 300)],
    8:  [(399, 399), (200, 399), (300, 300)],
    9:  [(399, 399), (300, 300), (399, 200)],
    10: [(399, 200), (300, 100), (200, 200), (300, 300)],
    11: [(399, 1),   (399, 200), (300, 100)],
    12: [(399, 1),   (300, 100), (200, 1)],
}


def _house_fills() -> str:
    """Coloured fill for every house region (drawn under the grid lines)."""

    parts = []

    for house, points in NORTH_HOUSE_POLYGONS.items():
        path_d = "M" + " L".join(f"{x} {y}" for x, y in points) + " Z"
        colour = HOUSE_COLORS[house]
        meaning = HOUSE_MEANINGS[house]
        parts.append(
            f'<g><title>House {house} \u2014 {meaning}</title>'
            f'<path d="{path_d}" fill="{colour}" fill-opacity="0.62" '
            f'stroke="none"/></g>'
        )

    return "\n".join(parts)


# Centre of each house region, and where its rashi number sits,
# in a 400 x 400 box.
NORTH_LAYOUT = {
    1:  {"centre": (200, 110), "number": (200, 48)},
    2:  {"centre": (100, 48),  "number": (140, 24)},
    3:  {"centre": (48, 100),  "number": (24, 140)},
    4:  {"centre": (108, 200), "number": (52, 200)},
    5:  {"centre": (48, 300),  "number": (24, 260)},
    6:  {"centre": (100, 352), "number": (140, 376)},
    7:  {"centre": (200, 290), "number": (200, 352)},
    8:  {"centre": (300, 352), "number": (260, 376)},
    9:  {"centre": (352, 300), "number": (376, 260)},
    10: {"centre": (292, 200), "number": (348, 200)},
    11: {"centre": (352, 100), "number": (376, 140)},
    12: {"centre": (300, 48),  "number": (260, 24)},
}


def north_indian_svg(chart: Dict[str, Any]) -> str:

    occupants = _occupants(chart)
    signs = _house_signs(chart)

    body: List[str] = []

    # Coloured house fills, painted first so the grid draws on top.
    body.append(_house_fills())

    # Frame: outer square, both diagonals, inner diamond.
    body.append(
        '<rect x="1" y="1" width="398" height="398" fill="none" '
        'stroke="currentColor" stroke-width="1.6"/>'
    )
    body.append(
        '<path d="M1 1 L399 399 M399 1 L1 399 '
        'M200 1 L399 200 L200 399 L1 200 Z" '
        'fill="none" stroke="currentColor" stroke-width="1" '
        'opacity="0.8"/>'
    )

    for house in range(1, 13):

        layout = NORTH_LAYOUT[house]

        body.append(_number(signs[house], *layout["number"]))

        body.append(_stack(occupants[house], *layout["centre"]))

    ascendant = chart["ascendant"]

    return (
        '<svg viewBox="0 0 400 400" width="100%" '
        'style="max-width:400px;height:auto;color:inherit" '
        'xmlns="http://www.w3.org/2000/svg" '
        f'role="img" aria-label="North Indian kundli, '
        f'{ascendant["sign"]} Lagna">\n'
        + "\n".join(body)
        + "\n</svg>"
    )


# ======================================================================
# SOUTH INDIAN (SQUARE)
# ======================================================================

# Fixed rashi positions, 4 x 4 grid. (column, row), 0-indexed.
SOUTH_LAYOUT = {
    12: (0, 0), 1: (1, 0), 2: (2, 0), 3: (3, 0),
    11: (0, 1), 4: (3, 1),
    10: (0, 2), 5: (3, 2),
    9: (0, 3), 8: (1, 3), 7: (2, 3), 6: (3, 3),
}


def south_indian_svg(chart: Dict[str, Any]) -> str:

    occupants = _occupants(chart)
    signs = _house_signs(chart)

    # rashi number -> house number
    house_of_sign = {sign: house for house, sign in signs.items()}

    ascendant_sign = SIGN_NUMBER[chart["ascendant"]["sign"]]

    cell = 100.0

    body: List[str] = []

    body.append(
        '<rect x="1" y="1" width="398" height="398" fill="none" '
        'stroke="currentColor" stroke-width="1.6"/>'
    )

    for sign_number, (column, row) in SOUTH_LAYOUT.items():

        x = column * cell
        y = row * cell

        house_here = house_of_sign[sign_number]

        body.append(
            f'<g><title>House {house_here} \u2014 '
            f'{HOUSE_MEANINGS[house_here]}</title>'
            f'<rect x="{x:.0f}" y="{y:.0f}" width="{cell:.0f}" '
            f'height="{cell:.0f}" fill="{HOUSE_COLORS[house_here]}" '
            f'fill-opacity="0.62" stroke="currentColor" '
            f'stroke-width="1" stroke-opacity="0.8"/></g>'
        )

        # Lagna marker: the traditional diagonal across the rising sign.
        if sign_number == ascendant_sign:
            body.append(
                f'<path d="M{x:.0f} {y:.0f} L{x + cell:.0f} '
                f'{y + cell:.0f}" stroke="currentColor" '
                f'stroke-width="1" opacity="0.45"/>'
            )
            body.append(
                f'<text x="{x + cell - 10:.0f}" y="{y + cell - 8:.0f}" '
                f'font-size="10" text-anchor="end" fill="currentColor" '
                f'opacity="0.7" font-weight="600" '
                f'font-family="ui-sans-serif, system-ui, sans-serif">'
                f'La</text>'
            )

        house = house_here

        body.append(_number(sign_number, x + 14, y + 13))

        body.append(
            f'<text x="{x + cell - 12:.0f}" y="{y + 13:.0f}" '
            f'font-size="9" text-anchor="end" fill="currentColor" '
            f'opacity="0.45" '
            f'font-family="ui-sans-serif, system-ui, sans-serif">'
            f'H{house}</text>'
        )

        body.append(
            _stack(occupants[house], x + cell / 2, y + cell / 2 + 6)
        )

    body.append(
        '<text x="200" y="196" font-size="13" text-anchor="middle" '
        'fill="currentColor" opacity="0.5" '
        'font-family="ui-sans-serif, system-ui, sans-serif">'
        'Rashi</text>'
    )
    body.append(
        '<text x="200" y="215" font-size="11" text-anchor="middle" '
        'fill="currentColor" opacity="0.4" '
        'font-family="ui-sans-serif, system-ui, sans-serif">'
        'D-1</text>'
    )

    return (
        '<svg viewBox="0 0 400 400" width="100%" '
        'style="max-width:400px;height:auto;color:inherit" '
        'xmlns="http://www.w3.org/2000/svg" '
        f'role="img" aria-label="South Indian kundli, '
        f'{chart["ascendant"]["sign"]} Lagna">\n'
        + "\n".join(body)
        + "\n</svg>"
    )


# ======================================================================
# TEXT FALLBACK (for terminals, plain text, and the API)
# ======================================================================

def text_grid(chart: Dict[str, Any]) -> str:
    """A plain-text house table, for contexts that cannot render SVG."""

    occupants = _occupants(chart)

    lines = ["House  Rashi          Grahas"]
    lines.append("-" * 44)

    for house in chart["houses"]:

        number = house["house"]

        lines.append(
            f"{number:>2}     "
            f"{house['sign']:<14} "
            f"{' '.join(occupants[number]) or '-'}"
        )

    return "\n".join(lines)


def build(chart: Dict[str, Any]) -> Dict[str, str]:
    """Both diagrams plus the text fallback."""

    return {
        "north_indian_svg": north_indian_svg(chart),
        "south_indian_svg": south_indian_svg(chart),
        "text_grid": text_grid(chart),
    }
