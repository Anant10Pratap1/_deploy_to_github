"""
Sanatan Drishti - deterministic astrology service layer.

This module is the ONLY correct way to drive astro.py.

astro.py contains the calculation engine (astropy ephemeris + traditional
Jyotish tables). Its functions have very specific signatures and must be
called in a specific order - the same order astro.main() uses.  This module
reproduces that order exactly and returns one clean, JSON-safe dictionary.

Nothing here invents astronomical data.  Every number below comes out of
astro.py.  The language model is never asked to compute anything; it only
interprets the dictionary this module produces.
"""

from __future__ import annotations

from datetime import datetime, time as time_type, timezone
from typing import Any, Dict, List

# Must run BEFORE anything triggers an astropy time transform, so a
# request can never hang on an IERS download. See runtime.py.
import runtime

runtime.apply()

import astropy.units as u
from astropy.time import Time
from astropy.coordinates import EarthLocation

import angles as angles_module
import astro
import birthinput
import kundli
import yoga_detection


# ======================================================================
# CONSTANTS
# ======================================================================

# Mean motion of the lunar nodes, degrees per day.  Derived from the same
# polynomial astro.calculate_rahu() uses (-1934.136261 deg per Julian
# century).  The nodes are always retrograde in mean-node calculation.
NODE_DAILY_MOTION = -1934.136261 / 36525.0

ANALYSIS_PLANETS = [
    "Sun",
    "Moon",
    "Mercury",
    "Venus",
    "Mars",
    "Jupiter",
    "Saturn",
    "Rahu",
    "Ketu",
]


class ChartError(ValueError):
    """Raised for user-fixable input problems (bad date, unknown place)."""


# ======================================================================
# INPUT NORMALISATION
# ======================================================================

def normalise_date(date_text: str) -> str:
    """
    astro.create_birth_data() requires DD-MM-YYYY.

    HTML <input type="date"> sends YYYY-MM-DD, so accept both and also the
    common slash forms.
    """

    # Stage 2: validation lives in birthinput.py (pure, unit-tested without
    # astropy). Two-digit years, future dates and pre-1900 dates are refused.
    try:
        return birthinput.parse_birth_date(date_text)
    except birthinput.InputError as error:
        raise ChartError(str(error)) from error


def normalise_time(time_text: str) -> str:
    """
    astro.parse_birth_time() accepts '3:10 PM' and '15:10'.
    HTML <input type="time"> can send '15:10' or '15:10:00'.
    """

    text = " ".join((time_text or "").strip().split())

    if not text:
        raise ChartError("Time of birth is required.")

    upper = text.upper()

    if "AM" not in upper and "PM" not in upper:
        parts = text.split(":")
        if len(parts) == 3:
            text = ":".join(parts[:2])

    return text


def format_12h(value: Any) -> str:
    """
    Render a birth time as traditional 12-hour clock with AM/PM.

    Accepts a datetime, a time, or the raw text the customer typed.
    A birth chart is always read as "3:10 PM", never "15:10", so this
    is what appears on the report and in the kundli header.
    """

    if isinstance(value, datetime):
        return value.strftime("%I:%M %p").lstrip("0")

    if isinstance(value, time_type):
        return value.strftime("%I:%M %p").lstrip("0")

    text = " ".join(str(value or "").strip().split())

    if not text:
        return ""

    upper = text.upper()

    if "AM" in upper or "PM" in upper:
        try:
            parsed = datetime.strptime(upper, "%I:%M %p")
            return parsed.strftime("%I:%M %p").lstrip("0")
        except ValueError:
            return text

    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).strftime("%I:%M %p").lstrip("0")
        except ValueError:
            continue

    return text


def format_24h(value: Any) -> str:
    """The same instant on the 24-hour clock, kept alongside."""

    if isinstance(value, (datetime, time_type)):
        return value.strftime("%H:%M")

    text = " ".join(str(value or "").strip().split())
    upper = text.upper()

    if "AM" in upper or "PM" in upper:
        try:
            return datetime.strptime(upper, "%I:%M %p").strftime("%H:%M")
        except ValueError:
            return text

    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).strftime("%H:%M")
        except ValueError:
            continue

    return text


# ======================================================================
# HELPERS
# ======================================================================

def _node_body(name: str, sidereal_longitude: float) -> Dict[str, Any]:
    """
    Build a planet-shaped record for Rahu or Ketu.

    Rahu/Ketu are mathematical points, not bodies, so there is no distance,
    declination or ecliptic latitude to report.  Those keys are omitted
    rather than filled with invented values.
    """

    sidereal_longitude = astro.normalize_degree(sidereal_longitude)

    sign, degree = astro.longitude_to_sign(sidereal_longitude)

    return {
        "name": name,
        "sidereal": sidereal_longitude,
        "sign": sign,
        "degree": degree,
        "nakshatra": astro.longitude_to_nakshatra(sidereal_longitude),
        "daily_motion": NODE_DAILY_MOTION,
        "retrograde": True,
        "body_type": "lunar node (calculated point, not a physical body)",
    }


def _current_dasha(dasha: Dict[str, Any]) -> Dict[str, Any] | None:
    """Locate the mahadasha that contains 'now' in the computed sequence."""

    sequence = dasha.get("sequence") or []

    if not sequence:
        return None

    reference = sequence[0]["start"]

    now = datetime.now(tz=reference.tzinfo) if reference.tzinfo else datetime.now()

    for index, period in enumerate(sequence):

        start = period["start"]

        if index + 1 < len(sequence):
            end = sequence[index + 1]["start"]
        else:
            end = None

        if start <= now and (end is None or now < end):
            return {
                "lord": period["lord"],
                "started": start,
                "ends": end,
                "years": period["years"],
            }

    return None


def _jsonable(value: Any) -> Any:
    """Recursively convert datetimes to ISO strings, round floats."""

    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}

    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]

    if isinstance(value, datetime):
        return value.isoformat()

    if isinstance(value, float):
        return round(value, 6)

    return value


# ======================================================================
# MAIN ENTRY POINT
# ======================================================================

def compute_chart(
    name: str,
    date_of_birth: str,
    birth_time: str,
    birth_place: str,
) -> Dict[str, Any]:
    """
    Run the full deterministic pipeline and return one JSON-safe dict.

    Raises ChartError for bad input (caller should return HTTP 422),
    and lets genuine engine failures propagate (HTTP 502/500).
    """

    # Reduced to what a name / place contains before anything else sees them:
    # they are later copied into a language-model prompt (see birthinput).
    try:
        name = birthinput.clean_name(name)
        birth_place = birthinput.clean_place(birth_place)
    except birthinput.InputError as error:
        raise ChartError(str(error)) from error

    date_text = normalise_date(date_of_birth)
    time_text = normalise_time(birth_time)

    # ------------------------------------------------------------------
    # 1. Birth data (date, time, geocoding, timezone, UTC)
    # ------------------------------------------------------------------

    try:
        birth = astro.create_birth_data(
            name.strip(),
            date_text,
            time_text,
            birth_place.strip(),
        )
    except ValueError as error:
        raise ChartError(str(error)) from error

    # Which UTC offset was applied, and is it believable for this date and
    # place (war time, pre-1955 India, DST gaps)? Reported, never hidden.
    time_audit = birthinput.audit_local_time(
        birth["local_datetime"].replace(tzinfo=None),
        birth["timezone"],
        birth["longitude"],
    )

    # ------------------------------------------------------------------
    # 2. Time scales
    # ------------------------------------------------------------------

    astropy_time = Time(
        birth["utc_datetime"].replace(tzinfo=None).isoformat(),
        scale="utc",
    )

    julian_day = float(astropy_time.jd)
    julian_day_tt = float(astropy_time.tt.jd)

    # ------------------------------------------------------------------
    # 3. Observer location
    # ------------------------------------------------------------------

    earth_location = EarthLocation.from_geodetic(
        lon=birth["longitude"] * u.deg,
        lat=birth["latitude"] * u.deg,
        height=0 * u.m,
    )

    # ------------------------------------------------------------------
    # 4. Ayanamsa (tropical -> sidereal offset, Lahiri)
    # ------------------------------------------------------------------

    ayanamsa = astro.calculate_lahiri_ayanamsa(julian_day_tt)

    # ------------------------------------------------------------------
    # 5. Numerology
    # ------------------------------------------------------------------

    numerology = astro.calculate_numerology(
        birth["name"],
        birth["local_datetime"],
    )

    # ------------------------------------------------------------------
    # 6. Planets (ephemeris)
    # ------------------------------------------------------------------

    planets: Dict[str, Dict[str, Any]] = {}

    for planet in astro.PLANETS:
        planets[planet] = astro.calculate_planet(
            planet,
            astropy_time,
            earth_location,
            ayanamsa,
        )

    # ------------------------------------------------------------------
    # 7. Ascendant / Lagna
    #
    # astro.calculate_ascendant() used to have a sign error that returned
    # the Descendant instead of the Ascendant - exactly 180 degrees off.
    # Fixed in Stage 2: it now delegates to angles.ascendant_tropical()
    # (see the note there and the four geometric test cases in
    # angles.verify_formula() that selftest.py asserts).
    #
    # Both values are still computed and compared, so any future
    # divergence between the CLI engine and this service is visible.
    # ------------------------------------------------------------------

    engine_ascendant = astro.calculate_ascendant(
        astropy_time,
        birth["latitude"],
        birth["longitude"],
    )

    # Apparent sidereal time and true obliquity (IAU 2006 + nutation);
    # the ayanamsa above is the matching TRUE Lahiri value, so the
    # Ascendant and the planets share one consistent reference frame.
    _gmst, _obliquity, _precise = angles_module.apparent_sidereal_and_obliquity(
        julian_day, julian_day_tt,
    )
    _lst = angles_module.norm360(_gmst + birth["longitude"])

    tropical_ascendant = angles_module.ascendant_tropical(
        _lst,
        birth["latitude"],
        _obliquity,
    )

    sidereal_ascendant = astro.normalize_degree(
        tropical_ascendant - ayanamsa
    )

    ascendant_sign, ascendant_degree = astro.longitude_to_sign(
        sidereal_ascendant
    )

    # ------------------------------------------------------------------
    # 8. Rahu / Ketu (mean nodes, converted to sidereal)
    # ------------------------------------------------------------------

    rahu_tropical = astro.calculate_rahu(julian_day_tt)

    rahu_sidereal = astro.normalize_degree(rahu_tropical - ayanamsa)

    planets["rahu"] = _node_body("Rahu", rahu_sidereal)
    planets["ketu"] = _node_body("Ketu", rahu_sidereal + 180.0)

    planets["rahu"]["tropical"] = rahu_tropical
    planets["ketu"]["tropical"] = astro.normalize_degree(
        rahu_tropical + 180.0
    )

    # ------------------------------------------------------------------
    # 9. Whole-sign houses
    # ------------------------------------------------------------------

    for planet in planets.values():
        planet["house"] = astro.calculate_house(
            planet["sidereal"],
            sidereal_ascendant,
        )
        planet["house_sign"] = astro.longitude_to_sign(
            planet["sidereal"]
        )[0]
        planet["sign_lord"] = astro.SIGN_LORDS[planet["sign"]]
        planet["motion"] = (
            "retrograde" if planet.get("retrograde") else "direct"
        )

    # ------------------------------------------------------------------
    # 9b. Angles: sidereal time, MC/IC/Asc/Desc, and every graha's
    #     actual position in the local sky at the birth coordinates.
    #     This also fills in RA/Dec for Rahu and Ketu.
    # ------------------------------------------------------------------

    angle_data = angles_module.compute_angles(
        planets,
        julian_day,
        julian_day_tt,
        birth["latitude"],
        birth["longitude"],
        ayanamsa,
        sidereal_ascendant,
    )

    # ------------------------------------------------------------------
    # 10. Aspects / conjunctions (angular separation based)
    # ------------------------------------------------------------------

    aspects = astro.calculate_aspects(planets)

    conjunctions = [
        aspect for aspect in aspects if aspect["aspect"] == "Conjunction"
    ]

    # ------------------------------------------------------------------
    # 11. Vimshottari dasha from the Moon
    # ------------------------------------------------------------------

    dasha = astro.calculate_dasha(
        planets["moon"]["sidereal"],
        birth["local_datetime"],
    )

    dasha["current"] = _current_dasha(dasha)

    # ------------------------------------------------------------------
    # 12. Traditional synthesis (all deterministic, from astro.py)
    # ------------------------------------------------------------------

    dominant_planet, dominance_scores = astro.determine_dominant_planet(
        planets,
        numerology,
    )

    life_themes = astro.generate_life_themes(
        planets,
        ascendant_sign,
        numerology,
    )

    planet_interpretations = {
        planet["name"]: astro.generate_planet_interpretation(planet)
        for planet in planets.values()
    }

    spiritual_guidance = astro.generate_spiritual_guidance(
        dominant_planet,
        numerology,
    )

    practical_actions = astro.generate_practical_actions(
        planets,
        numerology,
    )

    future_framework = astro.generate_future_framework(
        planets,
        numerology,
        ascendant_sign,
    )

    # ------------------------------------------------------------------
    # 13. House map (which sign rules each house from this Lagna)
    # ------------------------------------------------------------------

    ascendant_index = astro.SIGNS.index(ascendant_sign)

    houses: List[Dict[str, Any]] = []

    for house_number in range(1, 13):

        sign = astro.house_sign(ascendant_index, house_number)

        houses.append({
            "house": house_number,
            "sign": sign,
            "lord": astro.SIGN_LORDS[sign],
            "occupants": [
                planet["name"]
                for planet in planets.values()
                if planet["house"] == house_number
            ],
        })

    # ------------------------------------------------------------------
    # 14. Assemble
    # ------------------------------------------------------------------

    chart = {

        "meta": {
            "engine": "astro.py (astropy builtin ephemeris)",
            "ayanamsa_system": "Lahiri (sidereal, true ayanamsa - Swiss Ephemeris definition)",
            "precision": {
                "sidereal_time": "IAU 2006 GMST + nutation (apparent)",
                "obliquity": "IAU 2006 mean + IAU 1980 nutation (true)",
                "nutation_series": "IAU 1980, 63 terms",
            },
            "house_system": "Whole sign",
            "dasha_system": "Vimshottari (Moon nakshatra)",
            "generated_at": datetime.now(timezone.utc),
            "disclaimer": (
                "Planetary longitudes, degrees, motion and angular "
                "separations are astronomical calculations. The Rashi, "
                "Nakshatra, house, dasha and remedial content are "
                "traditional Jyotish conventions applied to those "
                "numbers, not scientific claims about causation."
            ),
        },

        "birth_profile": {
            "name": birth["name"],
            "date_of_birth": date_text,
            "birth_time": format_12h(birth["local_datetime"]),
            "birth_time_12h": format_12h(birth["local_datetime"]),
            "birth_time_24h": format_24h(birth["local_datetime"]),
            "birth_time_entered": time_text,
            "birth_place_entered": birth_place.strip(),
            "resolved_place": birth["resolved_place"],
            "latitude": birth["latitude"],
            "longitude": birth["longitude"],
            "timezone": birth["timezone"],
            "utc_offset": time_audit["utc_offset"],
            "utc_offset_name": time_audit["utc_offset_name"],
            "time_warnings": time_audit["warnings"],
            "local_datetime": birth["local_datetime"],
            "utc_datetime": birth["utc_datetime"],
            "julian_day": julian_day,
            "julian_day_tt": julian_day_tt,
        },

        "ayanamsa": ayanamsa,

        "ascendant": {
            "sidereal_longitude": sidereal_ascendant,
            "tropical_longitude": tropical_ascendant,
            "sign": ascendant_sign,
            "degree_in_sign": ascendant_degree,
            "sign_lord": astro.SIGN_LORDS[ascendant_sign],
            "nakshatra": astro.longitude_to_nakshatra(sidereal_ascendant),
            "engine_raw_tropical": engine_ascendant,
            "engine_agrees": abs(
                (engine_ascendant - tropical_ascendant + 180.0) % 360.0 - 180.0
            ) < 1e-6,
            "correction": (
                "astro.calculate_ascendant() used to return the Descendant "
                "(sign error, exactly 180 degrees off). It now delegates to "
                "angles.ascendant_tropical(), whose formula is checked "
                "against four cases that follow from geometry alone, so "
                "the command-line engine and this service agree; "
                "engine_agrees records that they do."
            ),
        },

        "planets": planets,

        "houses": houses,

        "aspects": aspects,

        "conjunctions": conjunctions,

        "angles": angle_data["chart_angles"],

        "separation_matrix": angle_data["separation_matrix"],

        "graha_drishti": angle_data["graha_drishti"],

        "numerology": numerology,

        "dominant_planet": dominant_planet,

        "dominance_scores": dominance_scores,

        "dasha": dasha,

        "traditional": {
            "life_themes": life_themes,
            "planet_interpretations": planet_interpretations,
            "spiritual_guidance": spiritual_guidance,
            "practical_actions": practical_actions,
            "future_framework": future_framework,
        },
    }

    chart = _jsonable(chart)

    # Diagrams last: they are drawn FROM the finished chart, so they can
    # never disagree with the tables above.
    chart["kundli"] = kundli.build(chart)

    # Named-yoga detection, sitting beside the Dasha it cross-references -
    # every yoga here is checked against this chart's actual positions,
    # never a fixed list shown to every customer.
    chart["yogas"] = yoga_detection.compute_yogas(chart)

    # Deep analysis (strengths, traits, career/relationship factors, dasha +
    # transit timing windows) and the per-person RAG registration. This is
    # an addition: it never raises, and the chart above is complete without it.
    try:
        import deep
        deep.attach(chart)
    except Exception:
        import logging
        logging.getLogger("sanatan_drishti.deep").exception("deep analysis unavailable")

    return chart


# ======================================================================
# THE SKY NOW (public landing page)
# ======================================================================

# Ujjain: the meridian of classical Indian astronomy (Surya Siddhanta). Used as the
# default observer for the public "sky now" panel; any lat/lon can be passed.
SKY_DEFAULT_OBSERVER = {"name": "Ujjain, India", "latitude": 23.1765, "longitude": 75.7885}


def _dms(value: float) -> str:
    """12.5 -> 12°30′00″ (degrees within the sign)."""
    total = int(round(float(value) * 3600))
    d, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{d}°{m:02d}′{s:02d}″"


def compute_sky(when_utc: datetime | None = None, latitude: float | None = None,
                longitude: float | None = None, place_name: str | None = None) -> Dict[str, Any]:
    """
    Where the grahas are at one instant, for one observer: the same steps and the same
    functions compute_chart() uses for a birth chart (astropy builtin ephemeris, true
    Lahiri ayanamsa, IAU 2006 apparent sidereal time for the Lagna, mean nodes), so a
    chart cast for that instant and place shows exactly these numbers. No birth data,
    no geocoding, no language model.
    """

    when = (when_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    if latitude is None or longitude is None:
        latitude, longitude = SKY_DEFAULT_OBSERVER["latitude"], SKY_DEFAULT_OBSERVER["longitude"]
        place_name = place_name or SKY_DEFAULT_OBSERVER["name"]
    latitude, longitude = float(latitude), float(longitude)
    if not (-66.0 <= latitude <= 66.0) or not (-180.0 <= longitude <= 180.0):
        # Above the polar circles the Lagna is undefined for part of the day.
        raise ChartError("Latitude must be between -66 and 66 and longitude between -180 and 180.")

    astropy_time = Time(when.replace(tzinfo=None).isoformat(), scale="utc")
    julian_day = float(astropy_time.jd)
    julian_day_tt = float(astropy_time.tt.jd)
    earth_location = EarthLocation.from_geodetic(lon=longitude * u.deg, lat=latitude * u.deg, height=0 * u.m)
    ayanamsa = astro.calculate_lahiri_ayanamsa(julian_day_tt)

    bodies: Dict[str, Dict[str, Any]] = {}
    for planet in astro.PLANETS:
        bodies[planet] = astro.calculate_planet(planet, astropy_time, earth_location, ayanamsa)
    rahu = astro.normalize_degree(astro.calculate_rahu(julian_day_tt) - ayanamsa)
    bodies["rahu"] = _node_body("Rahu", rahu)
    bodies["ketu"] = _node_body("Ketu", rahu + 180.0)

    gmst, obliquity, _precise = angles_module.apparent_sidereal_and_obliquity(julian_day, julian_day_tt)
    lagna = astro.normalize_degree(
        angles_module.ascendant_tropical(angles_module.norm360(gmst + longitude), latitude, obliquity) - ayanamsa)
    lagna_sign, lagna_degree = astro.longitude_to_sign(lagna)

    planets = []
    for key in ("sun", "moon", "mars", "mercury", "jupiter", "venus", "saturn", "rahu", "ketu"):
        body = bodies[key]
        nak = body.get("nakshatra") or astro.longitude_to_nakshatra(body["sidereal"])
        planets.append({
            "key": key, "name": body.get("name", key.title()),
            "sidereal_longitude": round(float(body["sidereal"]), 4),
            "sign": body["sign"], "degree": round(float(body["degree"]), 4), "dms": _dms(body["degree"]),
            "nakshatra": nak["name"], "pada": nak["pada"], "nakshatra_lord": nak.get("lord"),
            "retrograde": bool(body.get("retrograde")),
            "daily_motion": round(float(body.get("daily_motion") or 0.0), 4),
            "house_from_lagna": astro.calculate_house(body["sidereal"], lagna),
        })

    import report_producers  # pure functions only; no model, no database
    panchang = report_producers.panchang_from(bodies["sun"]["sidereal"], bodies["moon"]["sidereal"], when)

    return {
        "computed_at": when.isoformat().replace("+00:00", "Z"),
        "observer": {"name": place_name or f"{latitude:.4f}, {longitude:.4f}",
                     "latitude": round(latitude, 4), "longitude": round(longitude, 4)},
        "julian_day_ut": round(julian_day, 6),
        "ayanamsa": {"system": "Lahiri (true: mean + nutation)", "degrees": round(float(ayanamsa), 6),
                     "dms": _dms(ayanamsa)},
        "lagna": {"sign": lagna_sign, "degree": round(float(lagna_degree), 4), "dms": _dms(lagna_degree),
                  "sidereal_longitude": round(float(lagna), 4)},
        "planets": planets,
        "moon": {"rashi": bodies["moon"]["sign"], "nakshatra": planets[1]["nakshatra"], "pada": planets[1]["pada"]},
        "retrograde_now": [p["name"] for p in planets if p["retrograde"] and p["key"] not in ("rahu", "ketu")],
        "panchang": panchang,
        "method": {
            "ephemeris": "astropy builtin solar-system ephemeris (geocentric, apparent, true equinox of date)",
            "zodiac": "sidereal; tropical longitude minus the true Lahiri ayanamsa",
            "lagna": "IAU 2006 apparent sidereal time and true obliquity at the observer",
            "nodes": "mean lunar node (Rahu); Ketu opposite",
            "houses": "whole sign from the Lagna",
            "panchang": "from the Sun's and Moon's sidereal longitudes at this instant",
        },
    }


# ======================================================================
# SMALL CLI SELF-TEST
# ======================================================================

if __name__ == "__main__":

    import json
    import sys

    argv = sys.argv[1:]

    if len(argv) == 4:
        name, dob, tob, pob = argv
    else:
        name, dob, tob, pob = (
            "Test User",
            "14-03-1995",
            "15:10",
            "Lucknow, India",
        )

    print(json.dumps(compute_chart(name, dob, tob, pob), indent=2))
