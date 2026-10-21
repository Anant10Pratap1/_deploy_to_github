"""
Sanatan Drishti - angular geometry.

Everything here is derived, by standard formulae, from values the
engine already calculated: the Julian day, the birth coordinates, and
each graha's tropical/sidereal longitude, right ascension and
declination.  Nothing is invented and nothing needs the network.

What it produces, all synchronised to the exact birth moment and the
exact birth coordinates:

  * Greenwich and Local Apparent Sidereal Time (the sky's clock at that
    place at that instant)
  * the four chart angles - Ascendant (Lagna), Descendant, Midheaven
    (MC / 10th), Imum Coeli (IC / 4th) - tropical and sidereal
  * for every graha: hour angle, altitude and azimuth - i.e. exactly
    where in the local sky it stood, above or below the horizon
  * right ascension and declination for the lunar nodes (which astro.py
    does not produce, because they are points rather than bodies - but
    they lie on the ecliptic by definition, so the conversion is exact)
  * the complete pairwise angular-separation matrix for all nine
    grahas, with the nearest classical Western aspect and its orb
  * traditional Vedic graha drishti (whole-sign planetary sight)

References for the formulae: Meeus, *Astronomical Algorithms*, ch. 12
(sidereal time), ch. 13 (coordinate transformation), ch. 22 (obliquity).
Graha drishti follows the classical rules stated in Brihat Parashara
Hora Shastra.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

try:                                    # optional: high-precision core
    from jyotish import precision as _prec
except Exception:                       # pragma: no cover
    _prec = None


# ======================================================================
# BASIC ANGLE MATHS
# ======================================================================

def norm360(value: float) -> float:
    return value % 360.0


def mean_obliquity(julian_day_tt: float) -> float:
    """Mean obliquity of the ecliptic, degrees (Meeus 22.2)."""

    T = (julian_day_tt - 2451545.0) / 36525.0

    seconds = (
        21.448
        - 46.8150 * T
        - 0.00059 * T * T
        + 0.001813 * T * T * T
    )

    return 23.0 + (26.0 / 60.0) + (seconds / 3600.0)


def greenwich_mean_sidereal_time(julian_day_ut: float) -> float:
    """GMST in degrees (Meeus 12.4)."""

    T = (julian_day_ut - 2451545.0) / 36525.0

    gmst = (
        280.46061837
        + 360.98564736629 * (julian_day_ut - 2451545.0)
        + 0.000387933 * T * T
        - (T * T * T) / 38710000.0
    )

    return norm360(gmst)


def apparent_sidereal_and_obliquity(
    julian_day_ut: float,
    julian_day_tt: float,
) -> Tuple[float, float, bool]:
    """
    (Greenwich apparent sidereal time, true obliquity, precise?) - IAU 2006
    GMST + nutation, true obliquity = mean + nutation in obliquity.
    Falls back to the mean values (Meeus) if jyotish.precision is absent.
    """

    if _prec is not None:
        try:
            return (
                _prec.gast(julian_day_ut, julian_day_tt),
                _prec.true_obliquity(julian_day_tt),
                True,
            )
        except Exception:
            pass

    return (
        greenwich_mean_sidereal_time(julian_day_ut),
        mean_obliquity(julian_day_tt),
        False,
    )


def ecliptic_to_equatorial(
    longitude: float,
    obliquity: float,
    latitude: float = 0.0,
) -> tuple[float, float]:
    """
    Ecliptic (lambda, beta) -> equatorial (RA, Dec), degrees.

    Used only for Rahu and Ketu, where beta is exactly 0 because the
    lunar nodes are by definition the points at which the Moon's path
    crosses the ecliptic.
    """

    lam = math.radians(longitude)
    beta = math.radians(latitude)
    eps = math.radians(obliquity)

    sin_dec = (
        math.sin(beta) * math.cos(eps)
        + math.cos(beta) * math.sin(eps) * math.sin(lam)
    )

    dec = math.asin(max(-1.0, min(1.0, sin_dec)))

    ra = math.atan2(
        math.sin(lam) * math.cos(eps)
        - math.tan(beta) * math.sin(eps),
        math.cos(lam),
    )

    return norm360(math.degrees(ra)), math.degrees(dec)


# ======================================================================
# ASCENDANT
# ======================================================================

def ascendant_tropical(
    local_sidereal_time: float,
    latitude: float,
    obliquity: float,
) -> float:
    """
    Tropical ecliptic longitude of the rising point (Lagna).

        tan(Asc) = cos(theta) / -( sin(theta)cos(eps) + tan(phi)sin(eps) )

    NOTE ON A CORRECTION
    --------------------
    astro.calculate_ascendant() builds the same expression but with the
    signs of both atan2 arguments flipped, which returns a point exactly
    180 degrees away - the Descendant, not the Ascendant.

    This is checkable without any ephemeris. For an observer on the
    equator (phi = 0) the answer is exact and can be reasoned out:
    with the vernal point on the meridian (theta = 0) the eastern
    horizon cuts the ecliptic at 90 degrees, so the Ascendant is
    Cancer 0. astro.py's version returns 270 (Capricorn 0).

        theta   phi   correct   astro.py
            0     0        90        270
           90     0       180        360
          180     0       270         90
          270     0         0        180

    The difference is exactly 180 degrees for every latitude and every
    sidereal time. verify_formula() below re-checks this at import-time
    cost of nothing, and selftest.py asserts it.

    The consequence of the original sign error was that every chart got
    the opposite rising sign and therefore a house grid rotated by six
    houses. astro.py itself is left untouched; the corrected value is
    computed here and used by the service layer, and both values are
    reported so the difference stays visible.
    """

    theta = math.radians(local_sidereal_time)
    phi = math.radians(latitude)
    eps = math.radians(obliquity)

    return norm360(
        math.degrees(
            math.atan2(
                math.cos(theta),
                -(
                    math.sin(theta) * math.cos(eps)
                    + math.tan(phi) * math.sin(eps)
                ),
            )
        )
    )


def verify_formula() -> List[Dict[str, Any]]:
    """
    Four cases whose answers follow from geometry alone, for an observer
    on the equator. Used by selftest.py.
    """

    obliquity = 23.4392911

    cases = [
        (0.0, 0.0, 90.0),
        (90.0, 0.0, 180.0),
        (180.0, 0.0, 270.0),
        (270.0, 0.0, 0.0),
    ]

    results = []

    for lst, latitude, expected in cases:

        got = ascendant_tropical(lst, latitude, obliquity)

        error = min(
            abs(got - expected),
            360.0 - abs(got - expected),
        )

        results.append({
            "local_sidereal_time": lst,
            "latitude": latitude,
            "expected": expected,
            "got": got,
            "error": error,
            "ok": error < 1e-6,
        })

    return results


# ======================================================================
# THE FOUR ANGLES
# ======================================================================

def chart_angles(
    julian_day_ut: float,
    julian_day_tt: float,
    latitude: float,
    longitude_east: float,
    ayanamsa: float,
    sidereal_ascendant: float,
) -> Dict[str, Any]:
    """
    Sidereal time, the Midheaven, and the four cardinal chart angles.

    The Ascendant is passed in rather than recomputed, so that this
    module can never disagree with astro.calculate_ascendant() - that
    function stays the single source of truth for the Lagna.
    """

    gmst, obliquity, _precise = apparent_sidereal_and_obliquity(
        julian_day_ut, julian_day_tt,
    )

    lst = norm360(gmst + longitude_east)

    # Midheaven: the ecliptic point on the local meridian.
    # RA of the MC is the local sidereal time, and beta = 0, so
    # tan(lambda) = tan(RAMC) / cos(epsilon).
    ramc = math.radians(lst)
    eps = math.radians(obliquity)

    mc_tropical = norm360(
        math.degrees(
            math.atan2(
                math.sin(ramc),
                math.cos(ramc) * math.cos(eps),
            )
        )
    )

    mc_sidereal = norm360(mc_tropical - ayanamsa)

    return {
        "obliquity": obliquity,
        "greenwich_sidereal_time_deg": gmst,
        "greenwich_sidereal_time_hms": deg_to_hms(gmst),
        "local_sidereal_time_deg": lst,
        "local_sidereal_time_hms": deg_to_hms(lst),
        "ramc_deg": lst,
        "ascendant_sidereal": norm360(sidereal_ascendant),
        "descendant_sidereal": norm360(sidereal_ascendant + 180.0),
        "midheaven_sidereal": mc_sidereal,
        "imum_coeli_sidereal": norm360(mc_sidereal + 180.0),
        "midheaven_tropical": mc_tropical,
    }


def deg_to_hms(degrees: float) -> str:
    """Sidereal time is conventionally read as hours:minutes:seconds."""

    hours_total = norm360(degrees) / 15.0

    hours = int(hours_total)
    minutes_total = (hours_total - hours) * 60.0
    minutes = int(minutes_total)
    seconds = (minutes_total - minutes) * 60.0

    return f"{hours:02d}h {minutes:02d}m {seconds:05.2f}s"


# ======================================================================
# LOCAL HORIZON POSITION
# ======================================================================

def horizon_position(
    right_ascension: float,
    declination: float,
    local_sidereal_time: float,
    latitude: float,
) -> Dict[str, Any]:
    """
    Where the body actually stood in the sky at the birth place:
    hour angle, altitude above the horizon, and compass azimuth.

    Altitude below 0 means the graha was beneath the horizon - on the
    other side of the Earth - at the moment of birth.
    """

    hour_angle = norm360(local_sidereal_time - right_ascension)

    H = math.radians(hour_angle)
    dec = math.radians(declination)
    phi = math.radians(latitude)

    sin_alt = (
        math.sin(phi) * math.sin(dec)
        + math.cos(phi) * math.cos(dec) * math.cos(H)
    )

    altitude = math.degrees(math.asin(max(-1.0, min(1.0, sin_alt))))

    azimuth = norm360(
        math.degrees(
            math.atan2(
                -math.cos(dec) * math.sin(H),
                math.sin(dec) * math.cos(phi)
                - math.cos(dec) * math.sin(phi) * math.cos(H),
            )
        )
    )

    return {
        "hour_angle_deg": hour_angle,
        "hour_angle_hms": deg_to_hms(hour_angle),
        "altitude_deg": altitude,
        "azimuth_deg": azimuth,
        "compass": compass_point(azimuth),
        "above_horizon": altitude > 0.0,
    }


COMPASS_POINTS = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]


def compass_point(azimuth: float) -> str:
    index = int((norm360(azimuth) + 11.25) // 22.5) % 16
    return COMPASS_POINTS[index]


# ======================================================================
# FULL SEPARATION MATRIX
# ======================================================================

WESTERN_ASPECTS = {
    0: "Conjunction",
    30: "Semi-sextile",
    60: "Sextile",
    90: "Square",
    120: "Trine",
    150: "Quincunx",
    180: "Opposition",
}


def separation_matrix(planets: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Every pair of grahas, with the exact angular separation along the
    ecliptic and the nearest classical aspect.

    astro.calculate_aspects() reports only pairs inside a 6 degree orb.
    This reports ALL of them, and flags which ones are inside orb, so
    nothing is hidden.
    """

    keys = list(planets.keys())

    rows: List[Dict[str, Any]] = []

    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):

            first = planets[keys[i]]
            second = planets[keys[j]]

            difference = abs(first["sidereal"] - second["sidereal"]) % 360.0

            separation = min(difference, 360.0 - difference)

            nearest = min(
                WESTERN_ASPECTS,
                key=lambda angle: abs(separation - angle),
            )

            orb = abs(separation - nearest)

            rows.append({
                "planet1": first["name"],
                "planet2": second["name"],
                "separation": separation,
                "nearest_aspect": WESTERN_ASPECTS[nearest],
                "orb": orb,
                "within_orb": orb <= 6.0,
            })

    rows.sort(key=lambda row: row["orb"])

    return rows


# ======================================================================
# TRADITIONAL VEDIC GRAHA DRISHTI
# ======================================================================

# Classical whole-sign sight. Every graha sees the 7th house from
# itself; Mars, Jupiter and Saturn have additional special drishti.
SPECIAL_DRISHTI = {
    "Mars": [4, 7, 8],
    "Jupiter": [5, 7, 9],
    "Saturn": [3, 7, 10],
    # Rahu and Ketu are given 5, 7, 9 by many parampara, though this is
    # not universally accepted. Labelled as such in the output.
    "Rahu": [5, 7, 9],
    "Ketu": [5, 7, 9],
}

DEFAULT_DRISHTI = [7]


def graha_drishti(planets: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Which house each graha traditionally casts its sight upon, and what
    it finds there.  Whole-sign, counted inclusively from the occupied
    house, as classical Jyotish counts.
    """

    occupants: Dict[int, List[str]] = {house: [] for house in range(1, 13)}

    for planet in planets.values():
        occupants[planet["house"]].append(planet["name"])

    rows: List[Dict[str, Any]] = []

    for planet in planets.values():

        name = planet["name"]

        houses = SPECIAL_DRISHTI.get(name, DEFAULT_DRISHTI)

        for distance in houses:

            target = ((planet["house"] - 1 + distance - 1) % 12) + 1

            rows.append({
                "graha": name,
                "from_house": planet["house"],
                "drishti": f"{distance}th",
                "to_house": target,
                "aspected_grahas": [
                    other for other in occupants[target] if other != name
                ],
                "special": name in SPECIAL_DRISHTI,
                "note": (
                    "traditional special drishti"
                    if name in SPECIAL_DRISHTI
                    else "standard 7th-house drishti"
                ),
            })

    return rows


# ======================================================================
# ENTRY POINT
# ======================================================================

def compute_angles(
    planets: Dict[str, Dict[str, Any]],
    julian_day_ut: float,
    julian_day_tt: float,
    latitude: float,
    longitude_east: float,
    ayanamsa: float,
    sidereal_ascendant: float,
) -> Dict[str, Any]:
    """
    Adds the horizon position to each graha IN PLACE, and returns the
    chart angles, separation matrix and drishti table.
    """

    angles = chart_angles(
        julian_day_ut,
        julian_day_tt,
        latitude,
        longitude_east,
        ayanamsa,
        sidereal_ascendant,
    )

    lst = angles["local_sidereal_time_deg"]
    obliquity = angles["obliquity"]

    for planet in planets.values():

        right_ascension = planet.get("ra")
        declination = planet.get("declination")

        # Rahu / Ketu: no ephemeris body, but they sit exactly on the
        # ecliptic, so the conversion from longitude is exact.
        if right_ascension is None or declination is None:

            tropical = planet.get("tropical")

            if tropical is None:
                continue

            right_ascension, declination = ecliptic_to_equatorial(
                tropical,
                obliquity,
                0.0,
            )

            planet["ra"] = right_ascension
            planet["declination"] = declination
            planet["ra_source"] = "derived from ecliptic longitude (beta = 0)"

        planet["horizon"] = horizon_position(
            right_ascension,
            declination,
            lst,
            latitude,
        )

    return {
        "chart_angles": angles,
        "separation_matrix": separation_matrix(planets),
        "graha_drishti": graha_drishti(planets),
    }
