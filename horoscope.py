"""
Sanatan Drishti - Gochara (transit) engine for the daily / monthly / yearly
horoscope.

Classical basis
----------------
Gochara-phala (results of transit) is judged from the natal Moon sign
(Chandra Lagna), not the ascendant. Each planet, transiting a given house
counted from the Moon, is classically read as favourable or unfavourable.
The house table used here is the standard one given in B.V. Raman's
"Hindu Predictive Astrology", Chapter 34 (Gochara):

    Sun      : 3, 6, 10, 11
    Mars     : 3, 6, 10, 11
    Mercury  : 2, 4, 6, 8, 10, 11
    Jupiter  : 2, 5, 7, 9, 11
    Venus    : 1, 2, 3, 4, 5, 8, 9, 11, 12
    Saturn   : 3, 6, 11

Rahu and Ketu are not in the classical table (which predates their being
tracked as separate transiting points in most popular references) - the
widely used convention, followed here, is to read Rahu like Saturn and
Ketu like Mars, since both node pairs sit opposite each other and the
node closer to Saturn's nature (shadow, obstruction, Capricorn/Aquarius
co-lord in modern use) takes the "malefic, slow" table and the other
takes the "malefic, quick" table.

The Moon's own transit is not judged against this table at all. It is
judged separately by Chandrashtama - the Moon transiting the 8th house
from its own natal position - which classical texts treat as an
across-the-board weak period regardless of the Moon's other qualities
that day.

Simplifications documented, not hidden:
- The observer location used for the transit ephemeris is the person's
  birth coordinates, not their current location (which this system does
  not collect). Gochara is reckoned from the *sign* the transiting planet
  occupies, seen geocentrically - the small topocentric shift from using
  birth coordinates instead of current coordinates never changes which
  sign, let alone which whole house-from-Moon, a slow planet sits in, and
  for the Moon itself (the fastest mover) the same is true across an
  entire day, which is the coarsest interval this module reports at.
- "Favourable" here means "classically read as a supportive transit
  house" - it is not a promise of any outcome, and horoscope_service.py's
  prompt rules keep the AI from turning it into one.

This module only calculates and looks up table membership. It never
produces English sentences about what the transit means - that is
horoscope_service.py's job, constrained to describe only what is
calculated here.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import astropy.units as u
from astropy.time import Time
from astropy.coordinates import EarthLocation

import astro


# ======================================================================
# CLASSICAL TABLES
# ======================================================================

# Favourable houses counted from the natal Moon sign (Chandra Lagna).
# B.V. Raman, Hindu Predictive Astrology, Ch. 34.
FAVORABLE_HOUSES_FROM_MOON: Dict[str, set] = {
    "sun": {3, 6, 10, 11},
    "mars": {3, 6, 10, 11},
    "mercury": {2, 4, 6, 8, 10, 11},
    "jupiter": {2, 5, 7, 9, 11},
    "venus": {1, 2, 3, 4, 5, 8, 9, 11, 12},
    "saturn": {3, 6, 11},
    "rahu": {3, 6, 11},        # read like Saturn
    "ketu": {3, 6, 10, 11},    # read like Mars
}

# What each period's reading actually focuses on. The Moon moves too fast
# to matter for a yearly outlook, and Jupiter/Saturn move too slowly to
# say anything new day to day.
PERIOD_FOCUS: Dict[str, List[str]] = {
    "daily": ["moon", "sun", "mercury"],
    "monthly": ["sun", "mercury", "venus", "mars"],
    "yearly": ["jupiter", "saturn", "rahu", "ketu"],
}


# ======================================================================
# TRANSIT CALCULATION
# ======================================================================

def _transit_positions(
    as_of: datetime,
    latitude: float,
    longitude: float,
) -> Dict[str, Dict[str, Any]]:
    """
    Sidereal transit positions, right now (or at `as_of`), for the seven
    classical planets plus Rahu/Ketu - same astropy + Lahiri pipeline
    astro_service.compute_chart() uses for a birth chart.
    """

    if as_of.tzinfo is not None:
        as_of = as_of.astimezone(timezone.utc).replace(tzinfo=None)

    astropy_time = Time(as_of.isoformat(), scale="utc")
    julian_day_tt = float(astropy_time.tt.jd)

    earth_location = EarthLocation.from_geodetic(
        lon=longitude * u.deg,
        lat=latitude * u.deg,
        height=0 * u.m,
    )

    ayanamsa = astro.calculate_lahiri_ayanamsa(julian_day_tt)

    positions: Dict[str, Dict[str, Any]] = {}

    for planet in astro.PLANETS:
        positions[planet] = astro.calculate_planet(
            planet, astropy_time, earth_location, ayanamsa,
        )

    rahu_tropical = astro.calculate_rahu(julian_day_tt)
    rahu_sidereal = astro.normalize_degree(rahu_tropical - ayanamsa)
    ketu_sidereal = astro.normalize_degree(rahu_sidereal + 180.0)

    rahu_sign, rahu_degree = astro.longitude_to_sign(rahu_sidereal)
    ketu_sign, ketu_degree = astro.longitude_to_sign(ketu_sidereal)

    positions["rahu"] = {
        "sign": rahu_sign,
        "degree": rahu_degree,
        "sidereal": rahu_sidereal,
        "nakshatra": astro.longitude_to_nakshatra(rahu_sidereal),
        "retrograde": True,
    }
    positions["ketu"] = {
        "sign": ketu_sign,
        "degree": ketu_degree,
        "sidereal": ketu_sidereal,
        "nakshatra": astro.longitude_to_nakshatra(ketu_sidereal),
        "retrograde": True,
    }

    return positions


def _house_from_moon(natal_moon_sign: str, transit_sign: str) -> int:
    """
    Whole-sign house count (1-12) from the natal Moon sign to the sign a
    planet is transiting through right now. The Moon's own sign is house
    1 of this reckoning (Chandra Lagna), same rule as an ascendant-based
    whole-sign chart, just anchored on the Moon instead of the Lagna.
    """

    start = astro.SIGNS.index(natal_moon_sign)
    target = astro.SIGNS.index(transit_sign)

    return ((target - start) % 12) + 1


def compute_gochara(
    natal_chart: Dict[str, Any],
    as_of: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Every classical planet's current transit house-from-Moon, and whether
    that house is classically favourable for that planet. Also flags
    Chandrashtama (Moon transiting the 8th from its own natal sign).
    """

    if as_of is None:
        as_of = datetime.now(timezone.utc)

    natal_moon_sign = natal_chart["planets"]["moon"]["sign"]

    birth_profile = natal_chart["birth_profile"]
    latitude = birth_profile["latitude"]
    longitude = birth_profile["longitude"]

    positions = _transit_positions(as_of, latitude, longitude)

    transits: Dict[str, Dict[str, Any]] = {}

    for planet, data in positions.items():
        house = _house_from_moon(natal_moon_sign, data["sign"])
        favorable_houses = FAVORABLE_HOUSES_FROM_MOON.get(planet)

        transits[planet] = {
            "sign": data["sign"],
            "degree": round(float(data["degree"]), 2),
            "nakshatra": data["nakshatra"],
            "retrograde": bool(data.get("retrograde")),
            "house_from_moon": house,
            "favorable": (
                None if favorable_houses is None else house in favorable_houses
            ),
        }

    chandrashtama = transits["moon"]["house_from_moon"] == 8

    return {
        "as_of": as_of.isoformat(),
        "natal_moon_sign": natal_moon_sign,
        "transits": transits,
        "chandrashtama": chandrashtama,
    }


def compute_horoscope(
    natal_chart: Dict[str, Any],
    period: str,
    as_of: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    The calculated facts a daily / monthly / yearly horoscope is written
    from: the relevant transits for that period, whether they're
    favourable, Chandrashtama, the dasha lord currently running, and any
    named yoga this chart forms that is active during the current dasha
    (a yoga only "speaks" during a dasha period connected to it, so a
    yoga not active this dasha is left out of a period-based reading).
    """

    period = (period or "daily").strip().lower()

    if period not in PERIOD_FOCUS:
        raise ValueError(
            "period must be one of: " + ", ".join(sorted(PERIOD_FOCUS))
        )

    gochara = compute_gochara(natal_chart, as_of=as_of)

    focus_planets = PERIOD_FOCUS[period]
    focus_transits = {
        planet: gochara["transits"][planet] for planet in focus_planets
    }

    yoga_data = natal_chart.get("yogas") or {}
    active_yogas = [
        yoga for yoga in (yoga_data.get("yogas") or [])
        if yoga.get("active_this_dasha")
    ]

    dasha = natal_chart.get("dasha") or {}
    current = dasha.get("current") or {}

    return {
        "period": period,
        "as_of": gochara["as_of"],
        "natal_moon_sign": gochara["natal_moon_sign"],
        "chandrashtama": gochara["chandrashtama"],
        "focus_transits": focus_transits,
        "all_transits": gochara["transits"],
        "current_dasha_lord": current.get("lord"),
        "active_yogas": active_yogas,
    }
