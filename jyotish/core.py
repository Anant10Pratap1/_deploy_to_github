"""
Sanatan Drishti - classical Jyotish tables and the canonical chart shape.

Everything here is a *rule from the classical texts* (Brihat Parashara
Hora Shastra conventions) expressed as data.  Nothing is learned and
nothing is invented: the learned/ML layers sit on top, in traits.py and
ml.py, and always report what part of an answer is rule and what part is
calibration.

Canonical chart ("ChartLite")
-----------------------------
    {
      "asc": <sidereal lagna longitude, deg>,
      "planets": {"Sun": {"lon": deg, "speed": deg/day, "retro": bool}, ... 9 grahas},
      "jd": <Julian day UT>, "jd_tt": <Julian day TT>,        # optional
      "lat": .., "lon": ..,                                    # optional
      "birth": datetime (naive local) ,                        # optional
      "gender": "female" | "male" | None                       # optional
    }
`from_engine_chart(chart)` converts the dict produced by
astro_service.compute_chart into this shape (tolerant of missing keys).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import precision as P

SIGNS = P.SIGNS
PLANETS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]
SEVEN = PLANETS[:7]

SIGN_LORD = {
    0: "Mars", 1: "Venus", 2: "Mercury", 3: "Moon", 4: "Sun", 5: "Mercury",
    6: "Venus", 7: "Mars", 8: "Jupiter", 9: "Saturn", 10: "Saturn", 11: "Jupiter",
}
SIGN_ELEMENT = ["fire", "earth", "air", "water"] * 3          # Aries fire ... Pisces water
SIGN_MODALITY = ["movable", "fixed", "dual"] * 4
SIGN_GENDER = ["odd", "even"] * 6   # Aries odd(masculine) ...

EXALT = {"Sun": (0, 10.0), "Moon": (1, 3.0), "Mars": (9, 28.0), "Mercury": (5, 15.0),
         "Jupiter": (3, 5.0), "Venus": (11, 27.0), "Saturn": (6, 20.0)}
DEBIL = {p: ((s + 6) % 12, d) for p, (s, d) in EXALT.items()}
OWN = {"Sun": [4], "Moon": [3], "Mars": [0, 7], "Mercury": [2, 5],
       "Jupiter": [8, 11], "Venus": [1, 6], "Saturn": [9, 10]}
MOOLATRIKONA = {"Sun": (4, 0, 20), "Moon": (1, 4, 30), "Mars": (0, 0, 12),
                "Mercury": (5, 16, 20), "Jupiter": (8, 0, 10),
                "Venus": (6, 0, 15), "Saturn": (10, 0, 20)}

FRIENDS = {
    "Sun": {"friend": ["Moon", "Mars", "Jupiter"], "enemy": ["Venus", "Saturn"]},
    "Moon": {"friend": ["Sun", "Mercury"], "enemy": []},
    "Mars": {"friend": ["Sun", "Moon", "Jupiter"], "enemy": ["Mercury"]},
    "Mercury": {"friend": ["Sun", "Venus"], "enemy": ["Moon"]},
    "Jupiter": {"friend": ["Sun", "Moon", "Mars"], "enemy": ["Mercury", "Venus"]},
    "Venus": {"friend": ["Mercury", "Saturn"], "enemy": ["Sun", "Moon"]},
    "Saturn": {"friend": ["Mercury", "Venus"], "enemy": ["Sun", "Moon", "Mars"]},
}

NATURAL_BENEFIC = {"Jupiter", "Venus", "Mercury", "Moon"}
NATURAL_MALEFIC = {"Sun", "Mars", "Saturn", "Rahu", "Ketu"}

# special aspects: houses counted from the planet, inclusive (7 = opposite)
ASPECT_HOUSES = {"Sun": [7], "Moon": [7], "Mercury": [7], "Venus": [7],
                 "Mars": [4, 7, 8], "Jupiter": [5, 7, 9], "Saturn": [3, 7, 10],
                 "Rahu": [5, 7, 9], "Ketu": [5, 7, 9]}

DIG_BALA_HOUSE = {"Jupiter": 1, "Mercury": 1, "Sun": 10, "Mars": 10,
                  "Saturn": 7, "Moon": 4, "Venus": 4}
NAISARGIKA = {"Sun": 60.0, "Moon": 51.43, "Venus": 42.85, "Jupiter": 34.28,
              "Mercury": 25.7, "Mars": 17.14, "Saturn": 8.57}
COMBUST_ORB = {"Moon": 12.0, "Mars": 17.0, "Mercury": 14.0,
               "Jupiter": 11.0, "Venus": 10.0, "Saturn": 15.0}
COMBUST_ORB_RETRO = {"Mercury": 12.0, "Venus": 8.0}

KENDRA = {1, 4, 7, 10}
TRIKONA = {1, 5, 9}
DUSTHANA = {6, 8, 12}
UPACHAYA = {3, 6, 10, 11}
PANAPARA = {2, 5, 8, 11}

KARAKA_THEMES = {
    "Sun": "soul, authority, father, status, government, vitality",
    "Moon": "mind, emotions, mother, public, nourishment",
    "Mars": "energy, courage, siblings, land, competition, engineering",
    "Mercury": "intellect, speech, trade, analysis, skills",
    "Jupiter": "wisdom, teachers, children, wealth, guidance",
    "Venus": "love, spouse, art, comfort, luxury",
    "Saturn": "discipline, delay, service, longevity, karma",
    "Rahu": "ambition, foreign, technology, unconventional gains",
    "Ketu": "detachment, research, spirituality, loss/release",
}

DASHA_SEQUENCE = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"]
DASHA_YEARS = {"Ketu": 7, "Venus": 20, "Sun": 6, "Moon": 10, "Mars": 7,
               "Rahu": 18, "Jupiter": 16, "Saturn": 19, "Mercury": 17}
assert sum(DASHA_YEARS.values()) == 120


# ----------------------------------------------------------------------
# basic geometry
# ----------------------------------------------------------------------

def sign_of(lon: float) -> int:
    return P.sign_position(lon)[0]


def house_of(lon: float, asc: float) -> int:
    """Whole-sign house 1-12 of a longitude for a given lagna longitude."""
    return (sign_of(lon) - sign_of(asc)) % 12 + 1


def sign_in_house(asc: float, house: int) -> int:
    return (sign_of(asc) + house - 1) % 12


def lord_of_house(asc: float, house: int) -> str:
    return SIGN_LORD[sign_in_house(asc, house)]


def houses_ruled_by(planet: str, asc: float) -> List[int]:
    return [h for h in range(1, 13) if lord_of_house(asc, h) == planet]


def angular_distance(a: float, b: float) -> float:
    return abs(P.norm180(a - b))


def aspects_sign(planet: str, planet_sign: int, target_sign: int) -> bool:
    """Does `planet` (in planet_sign) cast graha-drishti on target_sign?"""
    n = (target_sign - planet_sign) % 12 + 1
    return n in ASPECT_HOUSES.get(planet, [7])


# ----------------------------------------------------------------------
# dignity
# ----------------------------------------------------------------------

def naisargika_relation(planet: str, other: str) -> str:
    if planet not in FRIENDS or other not in FRIENDS or planet == other:
        return "neutral"
    if other in FRIENDS[planet]["friend"]:
        return "friend"
    if other in FRIENDS[planet]["enemy"]:
        return "enemy"
    return "neutral"


def compound_relation(planet: str, other: str, planet_sign: int, other_sign: int) -> str:
    """Panchadha maitri: natural + temporary (tatkalika) friendship."""
    nat = naisargika_relation(planet, other)
    d = (other_sign - planet_sign) % 12 + 1
    temp = "friend" if d in (2, 3, 4, 10, 11, 12) else "enemy"
    table = {("friend", "friend"): "great_friend", ("friend", "enemy"): "neutral",
             ("neutral", "friend"): "friend", ("neutral", "enemy"): "enemy",
             ("enemy", "friend"): "neutral", ("enemy", "enemy"): "great_enemy"}
    return table[(nat, temp)]


def dignity(planet: str, lon: float, other_signs: Optional[Dict[str, int]] = None) -> str:
    """
    One of: exalted, moolatrikona, own, great_friend, friend, neutral,
    enemy, great_enemy, debilitated. Nodes use the sign-lord relation
    in the natural scheme only (they have no classical own/exaltation
    agreed by all schools, so they return 'neutral' unless in a
    friendly/hostile lord's sign by natural relation).
    """
    sign, deg = P.sign_position(lon)
    if planet in EXALT:
        if EXALT[planet][0] == sign:
            return "exalted"
        if DEBIL[planet][0] == sign:
            return "debilitated"
        mt = MOOLATRIKONA[planet]
        if mt[0] == sign and mt[1] <= deg < mt[2]:
            return "moolatrikona"
        if sign in OWN[planet]:
            return "own"
    lord = SIGN_LORD[sign]
    if planet not in FRIENDS:
        rel = {"friend": "friend", "enemy": "enemy"}.get(
            naisargika_relation("Saturn" if planet == "Rahu" else "Mars", lord), "neutral")
        return rel
    if other_signs and lord in other_signs:
        return compound_relation(planet, lord, sign, other_signs[lord])
    return naisargika_relation(planet, lord)


DIGNITY_SCORE = {"exalted": 1.0, "moolatrikona": 0.9, "own": 0.85, "great_friend": 0.75,
                 "friend": 0.62, "neutral": 0.5, "enemy": 0.32, "great_enemy": 0.2,
                 "debilitated": 0.08}


# ----------------------------------------------------------------------
# adapter from the live engine
# ----------------------------------------------------------------------

def _cap(name: str) -> str:
    return name[:1].upper() + name[1:].lower()


def make_chart(asc: float, lons: Dict[str, float], speeds: Optional[Dict[str, float]] = None,
               retro: Optional[Dict[str, bool]] = None, **extra: Any) -> Dict[str, Any]:
    """Build a ChartLite from bare longitudes (Rahu/Ketu filled in if only one given)."""
    lons = {_cap(k): float(v) % 360.0 for k, v in lons.items()}
    if "Rahu" in lons and "Ketu" not in lons:
        lons["Ketu"] = (lons["Rahu"] + 180.0) % 360.0
    if "Ketu" in lons and "Rahu" not in lons:
        lons["Rahu"] = (lons["Ketu"] + 180.0) % 360.0
    speeds = speeds or {}
    retro = retro or {}
    planets = {}
    for p in PLANETS:
        if p not in lons:
            continue
        sp = speeds.get(p, -0.0529539 if p in ("Rahu", "Ketu") else None)
        planets[p] = {
            "lon": lons[p],
            "speed": sp,
            "retro": bool(retro.get(p, (sp is not None and sp < 0) or p in ("Rahu", "Ketu"))),
        }
    chart = {"asc": float(asc) % 360.0, "planets": planets}
    chart.update(extra)
    return chart


def from_engine_chart(chart: Dict[str, Any]) -> Dict[str, Any]:
    """Convert astro_service.compute_chart output to ChartLite."""
    pl = chart.get("planets", {})
    lons, speeds, retro = {}, {}, {}
    for key, body in pl.items():
        name = _cap(body.get("name", key))
        lons[name] = body.get("sidereal", body.get("sidereal_longitude"))
        speeds[name] = body.get("daily_motion")
        retro[name] = bool(body.get("retrograde")) or name in ("Rahu", "Ketu")
    bp = chart.get("birth_profile", {})
    asc = chart.get("ascendant", {}).get("sidereal_longitude")
    extra: Dict[str, Any] = {
        "jd": bp.get("julian_day"), "jd_tt": bp.get("julian_day_tt"),
        "lat": bp.get("latitude"), "lon": bp.get("longitude"),
        "birth": _naive(bp.get("local_datetime")),
        "name": bp.get("name"),
    }
    return make_chart(asc, lons, speeds, retro, **extra)


def _naive(value: Any):
    from datetime import datetime
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=None)
    except ValueError:
        return None


def lon(chart: Dict[str, Any], planet: str) -> float:
    return chart["planets"][planet]["lon"]


def planet_sign(chart: Dict[str, Any], planet: str) -> int:
    return sign_of(lon(chart, planet))


def planet_house(chart: Dict[str, Any], planet: str) -> int:
    return house_of(lon(chart, planet), chart["asc"])


def sign_map(chart: Dict[str, Any]) -> Dict[str, int]:
    return {p: sign_of(b["lon"]) for p, b in chart["planets"].items()}


def chara_karakas(chart: Dict[str, Any]) -> Dict[str, str]:
    """
    Jaimini chara karakas from degree-within-sign of the seven grahas
    (Atmakaraka highest ... Darakaraka lowest; Pitri/Putra karaka are
    omitted - the 7-karaka scheme is used).  Returns {role: planet}.
    """
    degs = sorted(((P.sign_position(chart["planets"][p]["lon"])[1], p) for p in SEVEN),
                  reverse=True)
    roles = ["Atmakaraka", "Amatyakaraka", "Bhratrikaraka", "Matrikaraka",
             "Putrakaraka", "Gnatikaraka", "Darakaraka"]
    return {r: p for r, (_, p) in zip(roles, degs)}
