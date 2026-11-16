"""
Sanatan Drishti - classical named-Yoga detection.

Rule-based detection of specific, well-documented Vedic yogas from a
chart astro_service.compute_chart() has already produced. Every yoga
below only checks a chart's actual planetary positions against its
classical formation rule - nothing here is a fixed list applied to
every customer; a yoga is only reported when the calculated chart
genuinely satisfies it.

Sourcing note: rules were cross-checked against classical/published
references while building this.

  - Panch Mahapurusha Yogas (Ruchaka/Bhadra/Hamsa/Malavya/Sasa): the
    planet is in its own sign or exaltation sign AND in a kendra
    (1st/4th/7th/10th) from the Lagna. This is the universally agreed
    core rule.

  - Gaja Kesari Yoga: Moon and Jupiter in mutual kendra (the house
    count between them, either direction, is 1/4/7/10).

  - Budhaditya Yoga / Chandra-Mangal Yoga: Sun+Mercury, and Moon+Mars,
    conjunct in the same house.

  - Lakshmi Yoga: the 9th lord in its own or exaltation sign, placed
    in a kendra or trikona house, with the Lagna lord not fallen into
    a dusthana (6th/8th/12th). Classical sources vary on the exact
    combination of lagna-lord and 9th-lord conditions; this is the
    commonly cited core version, not every variant.

  - Saraswati Yoga (Phaladeepika 6.26): Jupiter, Venus and Mercury all
    in a kendra, trikona, or the 2nd house from Lagna, with Jupiter
    specifically in exaltation, own, or a friendly sign. The
    dignity requirement is on Jupiter only, per the classical source -
    not imposed on Venus/Mercury, which some modern calculators add.

  - Kemadruma Yoga: no planet (other than the Sun and the nodes) in the 2nd
    or 12th house from the Moon, and none sharing the Moon's house. (Stage 2
    fix: a planet conjunct the Moon used to be ignored, so the yoga was
    reported for a Moon that was not isolated.) Implemented with the single most commonly
    cited cancellation (Moon itself in a kendra from Lagna); other
    cancellation rules exist across texts and are not all applied
    here.

Each result also says whether it involves the planet currently running
as Mahadasha lord, so it can be shown "beside the Dasha" rather than as
a disconnected list.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import astro

KENDRA = {1, 4, 7, 10}
TRIKONA = {1, 5, 9}
DUSTHANA = {6, 8, 12}

EXALTATION_SIGN = {
    "Sun": "Aries", "Moon": "Taurus", "Mars": "Capricorn",
    "Mercury": "Virgo", "Jupiter": "Cancer", "Venus": "Pisces",
    "Saturn": "Libra",
}

OWN_SIGNS = {
    "Sun": {"Leo"}, "Moon": {"Cancer"},
    "Mars": {"Aries", "Scorpio"}, "Mercury": {"Gemini", "Virgo"},
    "Jupiter": {"Sagittarius", "Pisces"}, "Venus": {"Taurus", "Libra"},
    "Saturn": {"Capricorn", "Aquarius"},
}

# Naisargika (natural) friendship - same table as guna_milan.py's
# Graha Maitri koota, reused here for Saraswati Yoga's "friendly sign"
# test on Jupiter.
PLANET_FRIENDS = {
    "Sun": {"Moon", "Mars", "Jupiter"},
    "Moon": {"Sun", "Mercury"},
    "Mars": {"Sun", "Moon", "Jupiter"},
    "Mercury": {"Sun", "Venus", "Saturn"},
    "Jupiter": {"Sun", "Moon", "Mars"},
    "Venus": {"Mercury", "Saturn"},
    "Saturn": {"Mercury", "Venus"},
}

MAHAPURUSHA = {
    "Mars": ("Ruchaka Yoga", "courage, command, physical strength"),
    "Mercury": ("Bhadra Yoga", "intellect, business acumen, communication"),
    "Jupiter": ("Hamsa Yoga", "wisdom, ethics, respect"),
    "Venus": ("Malavya Yoga", "comfort, beauty, artistic and material ease"),
    "Saturn": ("Sasa Yoga", "discipline, authority, endurance"),
}


def _house_of(chart: Dict[str, Any], planet_key: str) -> int:
    return chart["planets"][planet_key]["house"]


def _sign_of(chart: Dict[str, Any], planet_key: str) -> str:
    return chart["planets"][planet_key]["sign"]


def _kendra_distance(house_a: int, house_b: int) -> int:
    """1-12 count from house_a to house_b."""
    return ((house_b - house_a) % 12) + 1


def _is_dignified(planet: str, sign: str) -> bool:
    return sign in OWN_SIGNS.get(planet, set()) or sign == EXALTATION_SIGN.get(planet)


def _friendly_or_better(planet: str, sign: str) -> bool:
    if _is_dignified(planet, sign):
        return True
    sign_lord = astro.SIGN_LORDS[sign]
    return sign_lord in PLANET_FRIENDS.get(planet, set()) or sign_lord == planet


def _mahapurusha_yogas(chart: Dict[str, Any]) -> List[Dict[str, Any]]:
    found = []
    for planet, (name, theme) in MAHAPURUSHA.items():
        key = planet.lower()
        house = _house_of(chart, key)
        sign = _sign_of(chart, key)
        if house in KENDRA and _is_dignified(planet, sign):
            found.append({
                "name": name,
                "category": "Panch Mahapurusha",
                "planet": planet,
                "house": house,
                "sign": sign,
                "meaning": theme,
            })
    return found


def _gaja_kesari_yoga(chart: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    moon_house = _house_of(chart, "moon")
    jupiter_house = _house_of(chart, "jupiter")
    forward = _kendra_distance(moon_house, jupiter_house)
    backward = _kendra_distance(jupiter_house, moon_house)
    if forward in KENDRA or backward in KENDRA:
        return {
            "name": "Gaja Kesari Yoga",
            "category": "Raja",
            "planet": "Moon/Jupiter",
            "meaning": "reputation, wisdom, steady rise in standing",
        }
    return None


def _conjunction_yoga(chart, a, b, name, category, meaning):
    if _house_of(chart, a) == _house_of(chart, b):
        return {
            "name": name, "category": category,
            "planet": f"{a.title()}/{b.title()}",
            "house": _house_of(chart, a),
            "meaning": meaning,
        }
    return None


def _lakshmi_yoga(chart: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    houses = chart["houses"]
    ninth_lord = houses[8]["lord"]          # houses[8] is the 9th house
    ninth_lord_key = ninth_lord.lower()
    ninth_lord_house = _house_of(chart, ninth_lord_key)
    ninth_lord_sign = _sign_of(chart, ninth_lord_key)

    lagna_lord = houses[0]["lord"]
    lagna_lord_key = lagna_lord.lower()
    lagna_lord_house = _house_of(chart, lagna_lord_key)

    ninth_lord_dignified = _is_dignified(ninth_lord, ninth_lord_sign)
    ninth_lord_well_placed = ninth_lord_house in (KENDRA | TRIKONA)
    lagna_lord_not_fallen = lagna_lord_house not in DUSTHANA

    if ninth_lord_dignified and ninth_lord_well_placed and lagna_lord_not_fallen:
        return {
            "name": "Lakshmi Yoga",
            "category": "Wealth",
            "planet": ninth_lord,
            "house": ninth_lord_house,
            "meaning": "wealth, virtue, and standing that build steadily",
        }
    return None


def _saraswati_yoga(chart: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed_houses = KENDRA | TRIKONA | {2}

    jupiter_house = _house_of(chart, "jupiter")
    venus_house = _house_of(chart, "venus")
    mercury_house = _house_of(chart, "mercury")
    jupiter_sign = _sign_of(chart, "jupiter")

    if (
        jupiter_house in allowed_houses
        and venus_house in allowed_houses
        and mercury_house in allowed_houses
        and _friendly_or_better("Jupiter", jupiter_sign)
    ):
        return {
            "name": "Saraswati Yoga",
            "category": "Learning",
            "planet": "Jupiter/Venus/Mercury",
            "meaning": "learning, the arts, eloquence and scholarship",
        }
    return None


def _kemadruma_yoga(chart: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    moon_house = _house_of(chart, "moon")
    second_from_moon = ((moon_house - 1 + 1) % 12) + 1
    twelfth_from_moon = ((moon_house - 1 - 1) % 12) + 1

    occupied = False
    for key, planet in chart["planets"].items():
        if key in ("moon", "rahu", "ketu"):
            continue
        if planet["name"] == "Sun":
            continue
        # A planet in the 2nd or 12th from the Moon, or sharing the Moon's
        # house, breaks the Moon's isolation (Sun and the nodes do not count).
        if planet["house"] in (second_from_moon, twelfth_from_moon, moon_house):
            occupied = True
            break

    if occupied:
        return None

    # Commonly cited cancellation: Moon itself in a kendra from Lagna.
    if moon_house in KENDRA:
        return None

    return {
        "name": "Kemadruma Yoga",
        "category": "Caution",
        "planet": "Moon",
        "house": moon_house,
        "meaning": (
            "isolation of the Moon - effort needed to build steady "
            "support systems; classically softened when other yogas "
            "in the chart are strong"
        ),
    }


def compute_yogas(chart: Dict[str, Any]) -> Dict[str, Any]:
    """
    chart is a full dict from astro_service.compute_chart(). Returns
    every classical yoga the chart's actual positions satisfy, plus
    which of them involve the planet currently running as Mahadasha
    lord (so this can sit directly beside the Dasha section).
    """

    found: List[Dict[str, Any]] = []
    found.extend(_mahapurusha_yogas(chart))

    for maybe in (
        _gaja_kesari_yoga(chart),
        _conjunction_yoga(chart, "sun", "mercury", "Budhaditya Yoga",
                           "Intellect", "sharp intellect, recognition through ideas"),
        _conjunction_yoga(chart, "moon", "mars", "Chandra-Mangal Yoga",
                           "Wealth", "drive and resourcefulness that build assets"),
        _lakshmi_yoga(chart),
        _saraswati_yoga(chart),
        _kemadruma_yoga(chart),
    ):
        if maybe:
            found.append(maybe)

    current_dasha_lord = (chart.get("dasha", {}).get("current") or {}).get("lord")

    for yoga in found:
        involved = {p.strip() for p in yoga["planet"].split("/")}
        yoga["active_this_dasha"] = current_dasha_lord in involved

    return {
        "current_dasha_lord": current_dasha_lord,
        "yogas": found,
        "count": len(found),
        "disclaimer": (
            "Each yoga above is reported only because this chart's "
            "calculated planetary positions satisfy its classical "
            "formation rule - never a fixed list shown to every "
            "customer. Offered for traditional reflection, not a "
            "guarantee of outcome."
        ),
    }
