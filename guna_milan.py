"""
Sanatan Drishti - Guna Milan (Ashtakoot marriage matching).

Classical 8-koota (Ashtakoot) compatibility system, 36 points total, used
to compare a groom's and bride's charts for marriage matching. Every
koota below is computed from values astro_service.compute_chart() has
already produced (Moon sign, Moon degree-in-sign, Moon nakshatra, and the
sign lords in SIGN_LORDS below) - nothing here recomputes astronomy, it
only applies traditional Ashtakoot rules to numbers the engine calculated.

Sourcing note: the eight tables below (Varna, Vashya, Tara formula, Yoni,
Graha Maitri, Gana, Bhakoot, Nadi) were cross-checked against multiple
published Ashtakoot references while building this. Simplifications and
school-to-school variants are flagged where they occur:

  - Vashya koota: the five-group assignment (including the half-sign
    split of Sagittarius and Capricorn) is standard, but the scoring here
    is two-level (same group 2, otherwise 1). Published 5x5 matrices grade
    the pairs from 0 to 2 in half-point steps, and sources differ on some
    cells; this implementation does not pick one. Treat Vashya as +/-1.

  - Gana koota: sources differ on the Deva/Rakshasa and Manushya/Rakshasa
    cells (and some make it depend on which partner is which). This follows
    one common table, symmetric in the two partners.

  - Yoni koota: the 14-animal enmity list (7 pairs) is the standard
    classical table. Beyond "same animal" (4) and "enemy pair" (0),
    classical texts grade the remaining animal combinations into
    finer friend/neutral tiers that vary between sources; this
    implementation scores every non-same, non-enemy pair as 2 (a
    single "compatible" tier) rather than guessing at the finer
    3-vs-2-vs-1 split. This is a conservative middle score, not an
    invented one.

  - Nadi koota: scored strictly (different nadi = 8, same nadi = 0).
    Some texts allow a partial exception when the two nakshatras
    differ despite sharing a nadi; that exception is not applied
    here to avoid overstating compatibility on an unclear rule.

Anyone re-checking this against a specific school of Jyotish should
expect the same tables a working astrologer would recognise, with the
two notes above as the only intentional simplifications.
"""

from __future__ import annotations

from typing import Any, Dict

# Pure tables only (no astropy / geocoder import): the zodiac, the nakshatra
# list and the sign lords are the same ones astro.py uses - a test
# (tests/test_guna_milan.py) parses astro.py and fails if they ever diverge -
# so matching can be unit-tested and used without the heavy engine stack.
from jyotish import core as _core
from jyotish import precision as _P

SIGNS = list(_P.SIGNS)
NAKSHATRAS = list(_P.NAKSHATRAS)
SIGN_LORDS = {sign: _core.SIGN_LORD[i] for i, sign in enumerate(SIGNS)}


# ======================================================================
# 1. VARNA (1 point) - spiritual / temperament tier, by Moon sign
# ======================================================================

VARNA_BY_SIGN = {
    "Cancer": "Brahmin", "Scorpio": "Brahmin", "Pisces": "Brahmin",
    "Aries": "Kshatriya", "Leo": "Kshatriya", "Sagittarius": "Kshatriya",
    "Taurus": "Vaishya", "Virgo": "Vaishya", "Capricorn": "Vaishya",
    "Gemini": "Shudra", "Libra": "Shudra", "Aquarius": "Shudra",
}

VARNA_RANK = {"Brahmin": 4, "Kshatriya": 3, "Vaishya": 2, "Shudra": 1}


def _varna_koota(groom_sign: str, bride_sign: str) -> Dict[str, Any]:
    groom_varna = VARNA_BY_SIGN[groom_sign]
    bride_varna = VARNA_BY_SIGN[bride_sign]
    # Classical rule: full point when the groom's varna is equal to or
    # senior to the bride's; otherwise 0. (Not a modern value judgement -
    # this is the traditional Ashtakoot rule, reported as-is.)
    points = 1 if VARNA_RANK[groom_varna] >= VARNA_RANK[bride_varna] else 0
    return {
        "name": "Varna", "max": 1, "points": points,
        "groom": groom_varna, "bride": bride_varna,
    }


# ======================================================================
# 2. VASHYA (2 points) - mutual influence, by Moon sign (half-sign aware)
# ======================================================================

def _vashya_group(sign: str, degree_in_sign: float) -> str:
    if sign == "Sagittarius":
        return "Manav" if degree_in_sign < 15 else "Chatushpad"
    if sign == "Capricorn":
        return "Chatushpad" if degree_in_sign < 15 else "Jalchar"
    if sign in ("Gemini", "Virgo", "Libra", "Aquarius"):
        return "Manav"
    if sign == "Leo":
        return "Vanchar"
    if sign in ("Aries", "Taurus"):
        return "Chatushpad"
    if sign in ("Cancer", "Pisces"):
        return "Jalchar"
    if sign == "Scorpio":
        return "Keeta"
    return "Manav"           # unreachable with the 12 signs, kept safe


def _vashya_koota(groom_sign, groom_degree, bride_sign, bride_degree):
    groom_group = _vashya_group(groom_sign, groom_degree)
    bride_group = _vashya_group(bride_sign, bride_degree)
    points = 2 if groom_group == bride_group else 1
    return {
        "name": "Vashya", "max": 2, "points": points,
        "groom": groom_group, "bride": bride_group,
    }


# ======================================================================
# 3. TARA (3 points) - Nakshatra-count luck, formula-based
# ======================================================================

FAVOURABLE_TARA_REMAINDERS = {1, 2, 4, 6, 8, 0}   # 0 stands in for 9


def _tara_count(from_index: int, to_index: int) -> int:
    return ((to_index - from_index) % 27) + 1


def _tara_koota(groom_nak_index: int, bride_nak_index: int):
    groom_to_bride = _tara_count(groom_nak_index, bride_nak_index) % 9
    bride_to_groom = _tara_count(bride_nak_index, groom_nak_index) % 9

    groom_ok = groom_to_bride in FAVOURABLE_TARA_REMAINDERS
    bride_ok = bride_to_groom in FAVOURABLE_TARA_REMAINDERS

    if groom_ok and bride_ok:
        points = 3.0
    elif groom_ok or bride_ok:
        points = 1.5
    else:
        points = 0.0

    return {"name": "Tara", "max": 3, "points": points}


# ======================================================================
# 4. YONI (4 points) - instinctive / physical compatibility
# ======================================================================

YONI_BY_NAKSHATRA = {
    "Ashwini": "Horse", "Bharani": "Elephant", "Krittika": "Goat",
    "Rohini": "Serpent", "Mrigashira": "Serpent", "Ardra": "Dog",
    "Punarvasu": "Cat", "Pushya": "Goat", "Ashlesha": "Cat",
    "Magha": "Rat", "Purva Phalguni": "Rat", "Uttara Phalguni": "Cow",
    "Hasta": "Buffalo", "Chitra": "Tiger", "Swati": "Buffalo",
    "Vishakha": "Tiger", "Anuradha": "Deer", "Jyeshtha": "Deer",
    "Mula": "Dog", "Purva Ashadha": "Monkey", "Uttara Ashadha": "Mongoose",
    "Shravana": "Monkey", "Dhanishtha": "Lion", "Shatabhisha": "Horse",
    "Purva Bhadrapada": "Lion", "Uttara Bhadrapada": "Cow", "Revati": "Elephant",
}

# The seven classical Yoni-Vaira (enemy) pairs - each of the 14 animals
# appears in exactly one pair.
YONI_ENEMIES = {
    frozenset(("Horse", "Buffalo")),
    frozenset(("Elephant", "Lion")),
    frozenset(("Goat", "Monkey")),
    frozenset(("Serpent", "Mongoose")),
    frozenset(("Dog", "Deer")),
    frozenset(("Cat", "Rat")),
    frozenset(("Cow", "Tiger")),
}


def _yoni_koota(groom_nakshatra: str, bride_nakshatra: str):
    groom_animal = YONI_BY_NAKSHATRA[groom_nakshatra]
    bride_animal = YONI_BY_NAKSHATRA[bride_nakshatra]

    if groom_animal == bride_animal:
        points = 4
    elif frozenset((groom_animal, bride_animal)) in YONI_ENEMIES:
        points = 0
    else:
        points = 2          # see module docstring: conservative middle tier

    return {
        "name": "Yoni", "max": 4, "points": points,
        "groom": groom_animal, "bride": bride_animal,
    }


# ======================================================================
# 5. GRAHA MAITRI (5 points) - friendship of the Moon-sign lords
# ======================================================================

# Naisargika (natural) friendship table, Parashari.
#
# Stage 2 correction: Mercury's friends were {Sun, Venus, Saturn}. In the
# Parashari table Mercury regards Saturn as NEUTRAL (Saturn regards Mercury
# as a friend - the relation is not mutual). That error scored Gemini/Virgo
# against Capricorn/Aquarius one point too high on Graha Maitri and
# wrongly "cancelled" some Bhakoot doshas. Anything not listed as a friend
# or an enemy is neutral.
PLANET_FRIENDS = {
    "Sun": {"Moon", "Mars", "Jupiter"},
    "Moon": {"Sun", "Mercury"},
    "Mars": {"Sun", "Moon", "Jupiter"},
    "Mercury": {"Sun", "Venus"},
    "Jupiter": {"Sun", "Moon", "Mars"},
    "Venus": {"Mercury", "Saturn"},
    "Saturn": {"Mercury", "Venus"},
}
PLANET_ENEMIES = {
    "Sun": {"Saturn", "Venus"},
    "Moon": set(),
    "Mars": {"Mercury"},
    "Mercury": {"Moon"},
    "Jupiter": {"Mercury", "Venus"},
    "Venus": {"Sun", "Moon"},
    "Saturn": {"Sun", "Moon", "Mars"},
}


def _relation(a: str, b: str) -> str:
    if b in PLANET_FRIENDS.get(a, set()):
        return "friend"
    if b in PLANET_ENEMIES.get(a, set()):
        return "enemy"
    return "neutral"


def _graha_maitri_koota(groom_sign: str, bride_sign: str):
    groom_lord = SIGN_LORDS[groom_sign]
    bride_lord = SIGN_LORDS[bride_sign]

    if groom_lord == bride_lord:
        points = 5
    else:
        a_to_b = _relation(groom_lord, bride_lord)
        b_to_a = _relation(bride_lord, groom_lord)
        pair = {a_to_b, b_to_a}

        # Classical scale (Stage 2: neutral+enemy used to score 1, not 0.5):
        #   friend/friend 5 | friend/neutral 4 | neutral/neutral 3
        #   friend/enemy 1  | neutral/enemy 0.5 | enemy/enemy 0
        if pair == {"friend"}:
            points = 5
        elif pair == {"friend", "neutral"}:
            points = 4
        elif pair == {"neutral"}:
            points = 3
        elif pair == {"friend", "enemy"}:
            points = 1
        elif pair == {"neutral", "enemy"}:
            points = 0.5
        else:                 # {"enemy"}: each regards the other as an enemy
            points = 0

    return {
        "name": "Graha Maitri", "max": 5, "points": points,
        "groom_lord": groom_lord, "bride_lord": bride_lord,
    }


# ======================================================================
# 6. GANA (6 points) - temperament, by nakshatra
# ======================================================================

GANA_BY_NAKSHATRA = {
    "Ashwini": "Deva", "Mrigashira": "Deva", "Punarvasu": "Deva",
    "Pushya": "Deva", "Hasta": "Deva", "Swati": "Deva",
    "Anuradha": "Deva", "Shravana": "Deva", "Revati": "Deva",

    "Bharani": "Manushya", "Rohini": "Manushya", "Ardra": "Manushya",
    "Purva Phalguni": "Manushya", "Uttara Phalguni": "Manushya",
    "Purva Ashadha": "Manushya", "Uttara Ashadha": "Manushya",
    "Purva Bhadrapada": "Manushya", "Uttara Bhadrapada": "Manushya",

    "Krittika": "Rakshasa", "Ashlesha": "Rakshasa", "Magha": "Rakshasa",
    "Chitra": "Rakshasa", "Vishakha": "Rakshasa", "Jyeshtha": "Rakshasa",
    "Mula": "Rakshasa", "Dhanishtha": "Rakshasa", "Shatabhisha": "Rakshasa",
}


def _gana_koota(groom_nakshatra: str, bride_nakshatra: str):
    groom_gana = GANA_BY_NAKSHATRA[groom_nakshatra]
    bride_gana = GANA_BY_NAKSHATRA[bride_nakshatra]

    if groom_gana == bride_gana:
        points = 6
    elif {groom_gana, bride_gana} == {"Deva", "Manushya"}:
        points = 5
    elif {groom_gana, bride_gana} == {"Manushya", "Rakshasa"}:
        points = 1
    else:                      # Deva-Rakshasa
        points = 0

    return {
        "name": "Gana", "max": 6, "points": points,
        "groom": groom_gana, "bride": bride_gana,
    }


# ======================================================================
# 7. BHAKOOT (7 points) - Moon-sign distance
# ======================================================================

def _bhakoot_koota(groom_sign: str, bride_sign: str):
    groom_index = SIGNS.index(groom_sign)
    bride_index = SIGNS.index(bride_sign)

    forward = ((bride_index - groom_index) % 12) + 1     # 1-12
    backward = ((groom_index - bride_index) % 12) + 1

    dosha_distances = {2, 12, 5, 9, 6, 8}
    has_dosha = forward in dosha_distances or backward in dosha_distances

    cancelled = False
    if has_dosha:
        groom_lord = SIGN_LORDS[groom_sign]
        bride_lord = SIGN_LORDS[bride_sign]
        if groom_lord == bride_lord or (
            bride_lord in PLANET_FRIENDS.get(groom_lord, set())
            and groom_lord in PLANET_FRIENDS.get(bride_lord, set())
        ):
            cancelled = True

    points = 7 if (not has_dosha or cancelled) else 0

    return {
        "name": "Bhakoot", "max": 7, "points": points,
        "dosha": has_dosha, "cancelled": cancelled,
    }


# ======================================================================
# 8. NADI (8 points) - constitutional type, by nakshatra
# ======================================================================

NADI_BY_NAKSHATRA = {
    "Ashwini": "Aadi", "Ardra": "Aadi", "Punarvasu": "Aadi",
    "Uttara Phalguni": "Aadi", "Hasta": "Aadi", "Jyeshtha": "Aadi",
    "Mula": "Aadi", "Shatabhisha": "Aadi", "Purva Bhadrapada": "Aadi",

    "Bharani": "Madhya", "Mrigashira": "Madhya", "Pushya": "Madhya",
    "Purva Phalguni": "Madhya", "Chitra": "Madhya", "Anuradha": "Madhya",
    "Purva Ashadha": "Madhya", "Dhanishtha": "Madhya",
    "Uttara Bhadrapada": "Madhya",

    "Krittika": "Antya", "Rohini": "Antya", "Ashlesha": "Antya",
    "Magha": "Antya", "Swati": "Antya", "Vishakha": "Antya",
    "Uttara Ashadha": "Antya", "Shravana": "Antya", "Revati": "Antya",
}


def _nadi_koota(groom_nakshatra: str, bride_nakshatra: str):
    groom_nadi = NADI_BY_NAKSHATRA[groom_nakshatra]
    bride_nadi = NADI_BY_NAKSHATRA[bride_nakshatra]
    points = 0 if groom_nadi == bride_nadi else 8
    return {
        "name": "Nadi", "max": 8, "points": points,
        "groom": groom_nadi, "bride": bride_nadi,
        "dosha": groom_nadi == bride_nadi,
    }


# ======================================================================
# VERDICT
# ======================================================================

def _verdict(total: float) -> str:
    if total < 18:
        return "Not recommended without a detailed reading"
    if total < 25:
        return "Workable, with attention to the flagged kootas"
    if total < 33:
        return "Good compatibility"
    return "Excellent compatibility"


# ======================================================================
# PUBLIC ENTRY POINT
# ======================================================================

def compute_guna_milan(
    groom_chart: Dict[str, Any],
    bride_chart: Dict[str, Any],
) -> Dict[str, Any]:
    """
    groom_chart / bride_chart are full dicts from
    astro_service.compute_chart(). Only the Moon's sign, degree-in-sign
    and nakshatra are used - every koota is derived from those, exactly
    as classical Ashtakoot matching does.
    """

    groom_moon = groom_chart["planets"]["moon"]
    bride_moon = bride_chart["planets"]["moon"]

    groom_sign = groom_moon["sign"]
    bride_sign = bride_moon["sign"]
    groom_nakshatra = groom_moon["nakshatra"]["name"]
    bride_nakshatra = bride_moon["nakshatra"]["name"]
    groom_nak_index = NAKSHATRAS.index(groom_nakshatra)
    bride_nak_index = NAKSHATRAS.index(bride_nakshatra)

    kootas = [
        _varna_koota(groom_sign, bride_sign),
        _vashya_koota(groom_sign, groom_moon["degree"], bride_sign, bride_moon["degree"]),
        _tara_koota(groom_nak_index, bride_nak_index),
        _yoni_koota(groom_nakshatra, bride_nakshatra),
        _graha_maitri_koota(groom_sign, bride_sign),
        _gana_koota(groom_nakshatra, bride_nakshatra),
        _bhakoot_koota(groom_sign, bride_sign),
        _nadi_koota(groom_nakshatra, bride_nakshatra),
    ]

    total = round(sum(k["points"] for k in kootas), 1)

    nadi_dosha = kootas[7]["dosha"]
    bhakoot_dosha = kootas[6]["dosha"] and not kootas[6]["cancelled"]

    return {
        "groom": {
            "moon_sign": groom_sign,
            "moon_nakshatra": groom_nakshatra,
        },
        "bride": {
            "moon_sign": bride_sign,
            "moon_nakshatra": bride_nakshatra,
        },
        "kootas": kootas,
        "total_points": total,
        "max_points": 36,
        "verdict": _verdict(total),
        "doshas": {
            "nadi_dosha": nadi_dosha,
            "bhakoot_dosha": bhakoot_dosha,
        },
        "disclaimer": (
            "Ashtakoot (36-point) matching applied to the calculated Moon "
            "sign and Nakshatra of each chart. This is one traditional "
            "compatibility method among several Jyotish uses, offered for "
            "reflection - not a medical, legal or financial judgement, and "
            "not a substitute for a full reading that also considers both "
            "full charts, not only the Moon."
        ),
    }
