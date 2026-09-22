"""
======================================================================
                    ASTRO-SANATAN v2
======================================================================

ASTRONOMY
    +
TRADITIONAL JYOTISH
    +
NUMEROLOGY
    +
TRADITIONAL SPIRITUAL GUIDANCE
    +
PRACTICAL / SCIENTIFIC ACTION FRAMEWORK

USER INPUT
----------------------------------------------------------------------
Name
Date of Birth
Time of Birth
Place of Birth

TIME FORMATS
----------------------------------------------------------------------
3:10 PM
3:10 AM
12:10 PM
12:10 AM
15:10
03:10

PACKAGES USED
----------------------------------------------------------------------
NumPy
Astropy
GeoPy
TimezoneFinder
tzdata

JPL EPHEMERIS
----------------------------------------------------------------------
NOT REQUIRED for this version.

IMPORTANT SCIENTIFIC BOUNDARY
----------------------------------------------------------------------
Astronomy:
    Scientific calculation of celestial coordinates and geometry.

Jyotish:
    Traditional interpretive framework.

Numerology:
    Traditional numerological framework.

Spiritual guidance:
    Traditional devotional/remedial suggestions.

The program does NOT scientifically establish that planets cause
personality, events, success, failure, health outcomes, or destiny.

Life-direction sections are therefore presented as:
    "Traditional interpretation"
rather than:
    "scientifically proven prediction."

======================================================================
"""

# ======================================================================
# IMPORTS
# ======================================================================

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np

import astropy.units as u

from astropy.time import Time

from astropy.coordinates import (
    EarthLocation,
    get_body,
    solar_system_ephemeris,
    GeocentricTrueEcliptic,
)

from geopy.geocoders import Nominatim

from timezonefinder import TimezoneFinder


# ======================================================================
# CONFIGURATION
# ======================================================================

PLANETS = [
    "sun",
    "moon",
    "mercury",
    "venus",
    "mars",
    "jupiter",
    "saturn",
]


# ======================================================================
# RASHI
# ======================================================================

SIGNS = [
    "Aries",
    "Taurus",
    "Gemini",
    "Cancer",
    "Leo",
    "Virgo",
    "Libra",
    "Scorpio",
    "Sagittarius",
    "Capricorn",
    "Aquarius",
    "Pisces",
]


SIGN_LORDS = {
    "Aries": "Mars",
    "Taurus": "Venus",
    "Gemini": "Mercury",
    "Cancer": "Moon",
    "Leo": "Sun",
    "Virgo": "Mercury",
    "Libra": "Venus",
    "Scorpio": "Mars",
    "Sagittarius": "Jupiter",
    "Capricorn": "Saturn",
    "Aquarius": "Saturn",
    "Pisces": "Jupiter",
}


# ======================================================================
# PLANETARY THEMES
# ======================================================================

PLANET_THEMES = {

    "Sun":
        "identity, vitality, authority, leadership, confidence",

    "Moon":
        "mind, emotions, habits, sensitivity, adaptability",

    "Mars":
        "energy, courage, initiative, competition, action",

    "Mercury":
        "communication, analysis, learning, commerce, logic",

    "Jupiter":
        "knowledge, wisdom, teaching, expansion, ethics",

    "Venus":
        "relationships, aesthetics, harmony, comfort, creativity",

    "Saturn":
        "discipline, responsibility, patience, structure, perseverance",

    "Rahu":
        "ambition, unconventionality, experimentation, amplification",

    "Ketu":
        "detachment, introspection, spirituality, investigation",
}


# ======================================================================
# NUMEROLOGY PLANETARY ASSOCIATIONS
# ======================================================================

NUMBER_PLANET = {

    1: "Sun",
    2: "Moon",
    3: "Jupiter",
    4: "Rahu",
    5: "Mercury",
    6: "Venus",
    7: "Ketu",
    8: "Saturn",
    9: "Mars",
}


# ======================================================================
# TRADITIONAL DEVOTIONAL ASSOCIATIONS
# ======================================================================

"""
These are traditional devotional/remedial associations.

Different Sampradayas, Jyotish traditions and regional practices
may use different associations.

Therefore the program labels them as TRADITIONAL GUIDANCE rather
than scientific causation.
"""

DEITY_GUIDANCE = {

    "Sun": {
        "deity": "Surya Deva",
        "practice":
            "Surya Namaskar and offering water to Surya at sunrise",
        "traditional_reason":
            "Sun is traditionally associated with vitality, authority "
            "and self-discipline."
    },

    "Moon": {
        "deity": "Shiva",
        "practice":
            "Prayer to Shiva and contemplative practices for mental steadiness",
        "traditional_reason":
            "Moon is traditionally associated with mind, emotions and mental patterns."
    },

    "Mars": {
        "deity": "Hanuman",
        "practice":
            "Hanuman worship, disciplined physical activity and service",
        "traditional_reason":
            "Mars is traditionally associated with courage, energy and action."
    },

    "Mercury": {
        "deity": "Ganesha",
        "practice":
            "Ganesha worship, study and disciplined communication",
        "traditional_reason":
            "Mercury is traditionally associated with intellect, communication and learning."
    },

    "Jupiter": {
        "deity": "Brihaspati / Vishnu",
        "practice":
            "Study of Dharma, respect for teachers and Vishnu/Brihaspati worship",
        "traditional_reason":
            "Jupiter is traditionally associated with wisdom, teachers, ethics and Dharma."
    },

    "Venus": {
        "deity": "Lakshmi",
        "practice":
            "Lakshmi worship, cleanliness, gratitude and responsible prosperity",
        "traditional_reason":
            "Venus is traditionally associated with harmony, relationships and prosperity."
    },

    "Saturn": {
        "deity": "Shani Deva",
        "practice":
            "Service to the disadvantaged, disciplined conduct and Shani worship",
        "traditional_reason":
            "Saturn is traditionally associated with discipline, responsibility and perseverance."
    },

    "Rahu": {
        "deity": "Durga",
        "practice":
            "Durga worship and disciplined avoidance of compulsive behaviour",
        "traditional_reason":
            "Rahu is traditionally associated with amplification, ambition and unconventionality."
    },

    "Ketu": {
        "deity": "Ganesha",
        "practice":
            "Ganesha worship, meditation and introspection",
        "traditional_reason":
            "Ketu is traditionally associated with detachment and spiritual investigation."
    },
}


# ======================================================================
# NAKSHATRAS
# ======================================================================

NAKSHATRAS = [

    "Ashwini",
    "Bharani",
    "Krittika",
    "Rohini",
    "Mrigashira",
    "Ardra",
    "Punarvasu",
    "Pushya",
    "Ashlesha",
    "Magha",
    "Purva Phalguni",
    "Uttara Phalguni",
    "Hasta",
    "Chitra",
    "Swati",
    "Vishakha",
    "Anuradha",
    "Jyeshtha",
    "Mula",
    "Purva Ashadha",
    "Uttara Ashadha",
    "Shravana",
    "Dhanishtha",
    "Shatabhisha",
    "Purva Bhadrapada",
    "Uttara Bhadrapada",
    "Revati",
]


NAKSHATRA_LORDS = [

    "Ketu",
    "Venus",
    "Sun",
    "Moon",
    "Mars",
    "Rahu",
    "Jupiter",
    "Saturn",
    "Mercury",
    "Ketu",
    "Venus",
    "Sun",
    "Moon",
    "Mars",
    "Rahu",
    "Jupiter",
    "Saturn",
    "Mercury",
    "Ketu",
    "Venus",
    "Sun",
    "Moon",
    "Mars",
    "Rahu",
    "Jupiter",
    "Saturn",
    "Mercury",
]


# ======================================================================
# VIMSHOTTARI DASHA
# ======================================================================

DASHA_YEARS = {

    "Ketu": 7,
    "Venus": 20,
    "Sun": 6,
    "Moon": 10,
    "Mars": 7,
    "Rahu": 18,
    "Jupiter": 16,
    "Saturn": 19,
    "Mercury": 17,
}


DASHA_SEQUENCE = [
    "Ketu",
    "Venus",
    "Sun",
    "Moon",
    "Mars",
    "Rahu",
    "Jupiter",
    "Saturn",
    "Mercury",
]


# ======================================================================
# BASIC MATHEMATICS
# ======================================================================

def normalize_degree(value):

    return float(value % 360.0)


def angular_separation(
    longitude1,
    longitude2
):

    difference = np.abs(
        longitude1 - longitude2
    )

    difference = np.mod(
        difference,
        360.0
    )

    result = np.minimum(
        difference,
        360.0 - difference
    )

    return float(result)


def reduce_number(number):

    number = abs(
        int(number)
    )

    while (
        number > 9
        and number not in [11, 22, 33]
    ):

        number = sum(
            int(x)
            for x in str(number)
        )

    return number


def digit_sum(text):

    return sum(

        int(x)

        for x in text

        if x.isdigit()
    )


# ======================================================================
# TIME PARSER
# ======================================================================

def parse_birth_time(time_text):

    """
    Accepts:

        3:10 PM
        3:10 AM
        12:10 PM
        12:10 AM

    and:

        15:10
        03:10
    """

    time_text = time_text.strip()

    time_text = " ".join(
        time_text.split()
    )

    if not time_text:

        raise ValueError(
            "Time of birth cannot be empty."
        )

    upper = time_text.upper()

    # --------------------------------------------------------------
    # AM / PM
    # --------------------------------------------------------------

    if (
        "AM" in upper
        or "PM" in upper
    ):

        try:

            parsed = datetime.strptime(
                upper,
                "%I:%M %p"
            )

            return parsed.time()

        except ValueError:

            raise ValueError(
                "Invalid AM/PM time.\n"
                "Examples: 3:10 PM, 3:10 AM, "
                "12:00 PM, 12:00 AM"
            )

    # --------------------------------------------------------------
    # 24-HOUR
    # --------------------------------------------------------------

    try:

        parsed = datetime.strptime(
            time_text,
            "%H:%M"
        )

        return parsed.time()

    except ValueError:

        raise ValueError(
            "Invalid time.\n"
            "Use 3:10 PM, 3:10 AM or 15:10."
        )


# ======================================================================
# GEOCODING
# ======================================================================

def find_birth_place(place):

    geolocator = Nominatim(

        user_agent=
        "astro_sanatan_v2"
    )

    location = geolocator.geocode(

        place,

        exactly_one=True,

        timeout=20
    )

    if location is None:

        raise ValueError(
            f"Could not locate: {place}"
        )

    latitude = float(
        location.latitude
    )

    longitude = float(
        location.longitude
    )

    timezone_finder = (
        TimezoneFinder()
    )

    timezone_name = (

        timezone_finder.timezone_at(

            lat=latitude,

            lng=longitude
        )
    )

    if timezone_name is None:

        raise ValueError(
            "Timezone could not be determined."
        )

    return (

        latitude,

        longitude,

        timezone_name,

        location.address
    )


# ======================================================================
# BIRTH DATA
# ======================================================================

def create_birth_data(

    name,

    date_text,

    time_text,

    place
):

    # --------------------------------------------------------------
    # DATE
    # --------------------------------------------------------------

    try:

        date_object = datetime.strptime(

            date_text.strip(),

            "%d-%m-%Y"
        )

    except ValueError:

        raise ValueError(
            "Date must be DD-MM-YYYY."
        )

    # --------------------------------------------------------------
    # TIME
    # --------------------------------------------------------------

    time_object = parse_birth_time(
        time_text
    )

    # --------------------------------------------------------------
    # PLACE
    # --------------------------------------------------------------

    (
        latitude,
        longitude,
        timezone_name,
        resolved_place
    ) = find_birth_place(
        place
    )

    # --------------------------------------------------------------
    # LOCAL TIME
    # --------------------------------------------------------------

    local_datetime = datetime.combine(

        date_object.date(),

        time_object
    )

    local_datetime = (
        local_datetime.replace(

            tzinfo=ZoneInfo(
                timezone_name
            )
        )
    )

    # --------------------------------------------------------------
    # UTC
    # --------------------------------------------------------------

    utc_datetime = (

        local_datetime.astimezone(

            ZoneInfo("UTC")
        )
    )

    return {

        "name":
            name,

        "local_datetime":
            local_datetime,

        "utc_datetime":
            utc_datetime,

        "latitude":
            latitude,

        "longitude":
            longitude,

        "timezone":
            timezone_name,

        "resolved_place":
            resolved_place,
    }


# ======================================================================
# NUMEROLOGY
# ======================================================================

def calculate_numerology(

    name,

    birth_datetime
):

    # --------------------------------------------------------------
    # MOOLANK
    # --------------------------------------------------------------

    moolank = reduce_number(

        birth_datetime.day
    )

    # --------------------------------------------------------------
    # BHAGYANK
    # --------------------------------------------------------------

    date_string = (

        f"{birth_datetime.day:02d}"
        f"{birth_datetime.month:02d}"
        f"{birth_datetime.year:04d}"
    )

    bhagyank = reduce_number(

        digit_sum(
            date_string
        )
    )

    # --------------------------------------------------------------
    # NAME NUMBER
    # --------------------------------------------------------------

    chaldean = {

        "A": 1,
        "I": 1,
        "J": 1,
        "Q": 1,
        "Y": 1,

        "B": 2,
        "K": 2,
        "R": 2,

        "C": 3,
        "G": 3,
        "L": 3,
        "S": 3,

        "D": 4,
        "M": 4,
        "T": 4,

        "E": 5,
        "H": 5,
        "N": 5,
        "X": 5,

        "U": 6,
        "V": 6,
        "W": 6,

        "O": 7,
        "Z": 7,

        "F": 8,
        "P": 8,
    }

    total = 0

    for character in name.upper():

        if character in chaldean:

            total += chaldean[
                character
            ]

    name_number = (

        reduce_number(total)

        if total > 0

        else None
    )

    return {

        "moolank":
            moolank,

        "bhagyank":
            bhagyank,

        "name_number":
            name_number,

        "moolank_planet":
            NUMBER_PLANET.get(
                moolank
            ),

        "bhagyank_planet":
            NUMBER_PLANET.get(
                bhagyank
            ),

        "name_planet":
            NUMBER_PLANET.get(
                name_number
            ),
    }


# ======================================================================
# AYANAMSA
# ======================================================================

def calculate_lahiri_ayanamsa(
    julian_day_tt
):

    """
    Transparent Lahiri-style approximation.

    This is NOT being presented as equivalent to a dedicated
    Swiss Ephemeris Lahiri calculation.

    It is explicitly exposed so that we can later replace and
    cross-check it with a higher precision implementation.
    """

    years = (

        julian_day_tt
        - 2451545.0

    ) / 365.2425

    base = 23.85675

    rate = (
        50.290966
        / 3600.0
    )

    ayanamsa = (

        base
        + rate * years
    )

    return normalize_degree(
        ayanamsa
    )


# ======================================================================
# LONGITUDE → RASHI
# ======================================================================

def longitude_to_sign(
    longitude
):

    longitude = normalize_degree(
        longitude
    )

    index = int(
        longitude // 30.0
    )

    degree = (

        longitude
        - index * 30.0
    )

    return (
        SIGNS[index],
        degree
    )


# ======================================================================
# LONGITUDE → NAKSHATRA
# ======================================================================

def longitude_to_nakshatra(
    longitude
):

    longitude = normalize_degree(
        longitude
    )

    size = (
        360.0 / 27.0
    )

    index = int(
        longitude // size
    )

    position = (

        longitude
        - index * size
    )

    pada_size = (
        size / 4.0
    )

    pada = int(
        position // pada_size
    ) + 1

    return {

        "name":
            NAKSHATRAS[index],

        "lord":
            NAKSHATRA_LORDS[index],

        "pada":
            pada,
    }


# ======================================================================
# RAHU
# ======================================================================

def calculate_rahu(
    julian_day_tt
):

    """
    Mean ascending lunar node.
    """

    T = (

        julian_day_tt
        - 2451545.0

    ) / 36525.0

    rahu = (

        125.04452

        - 1934.136261 * T

        + 0.0020708 * T * T

        + (T ** 3) / 450000.0
    )

    return normalize_degree(
        rahu
    )


# ======================================================================
# PLANET CALCULATION
# ======================================================================

def calculate_planet(

    planet,

    astropy_time,

    earth_location,

    ayanamsa
):

    # --------------------------------------------------------------
    # ASTRONOMICAL POSITION
    # --------------------------------------------------------------

    with solar_system_ephemeris.set(
        "builtin"
    ):

        coordinate = get_body(

            planet,

            astropy_time,

            location=earth_location
        )

    # --------------------------------------------------------------
    # ECLIPTIC COORDINATES
    # --------------------------------------------------------------

    ecliptic = (
        coordinate.transform_to(

            GeocentricTrueEcliptic(

                equinox=astropy_time
            )
        )
    )

    tropical_longitude = float(

        ecliptic.lon.to_value(
            u.deg
        )
    )

    ecliptic_latitude = float(

        ecliptic.lat.to_value(
            u.deg
        )
    )

    distance_au = float(

        coordinate.distance.to_value(
            u.au
        )
    )

    # --------------------------------------------------------------
    # EQUATORIAL COORDINATES
    # --------------------------------------------------------------

    right_ascension = float(

        coordinate.ra.to_value(
            u.deg
        )
    )

    declination = float(

        coordinate.dec.to_value(
            u.deg
        )
    )

    # --------------------------------------------------------------
    # SIDEREAL
    # --------------------------------------------------------------

    sidereal_longitude = normalize_degree(

        tropical_longitude
        - ayanamsa
    )

    sign, degree = (
        longitude_to_sign(
            sidereal_longitude
        )
    )

    nakshatra = (
        longitude_to_nakshatra(
            sidereal_longitude
        )
    )

    # --------------------------------------------------------------
    # DAILY MOTION
    # --------------------------------------------------------------

    delta = 0.01

    earlier = Time(

        astropy_time.jd - delta,

        format="jd",

        scale="utc"
    )

    later = Time(

        astropy_time.jd + delta,

        format="jd",

        scale="utc"
    )

    with solar_system_ephemeris.set(
        "builtin"
    ):

        earlier_coordinate = get_body(

            planet,

            earlier,

            location=earth_location
        )

        later_coordinate = get_body(

            planet,

            later,

            location=earth_location
        )

    earlier_ecliptic = (

        earlier_coordinate.transform_to(

            GeocentricTrueEcliptic(

                equinox=earlier
            )
        )
    )

    later_ecliptic = (

        later_coordinate.transform_to(

            GeocentricTrueEcliptic(

                equinox=later
            )
        )
    )

    earlier_longitude = float(

        earlier_ecliptic.lon.to_value(
            u.deg
        )
    )

    later_longitude = float(

        later_ecliptic.lon.to_value(
            u.deg
        )
    )

    movement = (

        later_longitude
        - earlier_longitude
    )

    if movement > 180:

        movement -= 360

    if movement < -180:

        movement += 360

    daily_motion = (

        movement
        / (
            2 * delta
        )
    )

    retrograde = (
        daily_motion < 0
    )

    return {

        "name":
            planet.title(),

        "tropical":
            tropical_longitude,

        "sidereal":
            sidereal_longitude,

        "sign":
            sign,

        "degree":
            degree,

        "latitude":
            ecliptic_latitude,

        "distance":
            distance_au,

        "ra":
            right_ascension,

        "declination":
            declination,

        "daily_motion":
            daily_motion,

        "retrograde":
            retrograde,

        "nakshatra":
            nakshatra,
    }


# ======================================================================
# ASCENDANT
# ======================================================================

def calculate_ascendant(

    astropy_time,

    latitude,

    longitude
):

    gst = astropy_time.sidereal_time(

        "apparent",

        "greenwich"
    )

    gst_deg = float(

        gst.to_value(
            u.deg
        )
    )

    lst_deg = normalize_degree(

        gst_deg
        + longitude
    )

    epsilon = np.radians(
        23.4392911
    )

    phi = np.radians(
        latitude
    )

    theta = np.radians(
        lst_deg
    )

    y = -np.cos(theta)

    x = (

        np.sin(theta)
        * np.cos(epsilon)

        + np.tan(phi)
        * np.sin(epsilon)
    )

    ascendant = np.degrees(

        np.arctan2(
            y,
            x
        )
    )

    return normalize_degree(
        ascendant
    )


# ======================================================================
# WHOLE SIGN HOUSE
# ======================================================================

def calculate_house(

    planet_longitude,

    ascendant_longitude
):

    planet_sign = int(

        normalize_degree(
            planet_longitude
        )
        // 30
    )

    ascendant_sign = int(

        normalize_degree(
            ascendant_longitude
        )
        // 30
    )

    return (

        (
            planet_sign
            - ascendant_sign
        )
        % 12
    ) + 1


# ======================================================================
# ASPECTS
# ======================================================================

def calculate_aspects(
    planets
):

    aspects = []

    aspect_definitions = {

        0:
            "Conjunction",

        60:
            "Sextile",

        90:
            "Square",

        120:
            "Trine",

        180:
            "Opposition",
    }

    names = list(
        planets.keys()
    )

    for i in range(
        len(names)
    ):

        for j in range(
            i + 1,
            len(names)
        ):

            first = planets[
                names[i]
            ]

            second = planets[
                names[j]
            ]

            separation = angular_separation(

                first["sidereal"],

                second["sidereal"]
            )

            nearest = min(

                aspect_definitions,

                key=lambda x:
                    abs(
                        separation - x
                    )
            )

            orb = abs(

                separation
                - nearest
            )

            if orb <= 6:

                aspects.append({

                    "planet1":
                        first["name"],

                    "planet2":
                        second["name"],

                    "separation":
                        separation,

                    "aspect":
                        aspect_definitions[
                            nearest
                        ],

                    "orb":
                        orb,
                })

    aspects.sort(

        key=lambda x:
            x["orb"]
    )

    return aspects


# ======================================================================
# HOUSE LORD
# ======================================================================

def house_sign(

    ascendant_sign_index,

    house_number
):

    index = (

        ascendant_sign_index
        + house_number
        - 1
    ) % 12

    return SIGNS[index]


# ======================================================================
# DOMINANT PLANET
# ======================================================================

def determine_dominant_planet(

    planets,

    numerology
):

    """
    This is NOT a scientific measure.

    It is simply a transparent traditional synthesis score
    used to choose a devotional focus for the report.

    Points:
        Moolank planet       +2
        Bhagyank planet      +2
        Name planet          +1
        Lagna lord placement +1
    """

    scores = {

        planet: 0

        for planet in
        [
            "Sun",
            "Moon",
            "Mars",
            "Mercury",
            "Jupiter",
            "Venus",
            "Saturn",
            "Rahu",
            "Ketu",
        ]
    }

    for key in [
        "moolank_planet",
        "bhagyank_planet",
    ]:

        planet = numerology[
            key
        ]

        if planet in scores:

            scores[
                planet
            ] += 2

    name_planet = numerology[
        "name_planet"
    ]

    if name_planet in scores:

        scores[
            name_planet
        ] += 1

    return max(

        scores,

        key=scores.get
    ), scores


# ======================================================================
# TRADITIONAL LIFE THEMES
# ======================================================================

def generate_life_themes(

    planets,

    ascendant_sign,

    numerology
):

    themes = []

    ascendant_lord = (
        SIGN_LORDS[
            ascendant_sign
        ]
    )

    themes.append({

        "area":
            "Core orientation",

        "interpretation":

            f"Traditional Jyotish places "
            f"the Lagna in {ascendant_sign}, "
            f"whose traditional lord is "
            f"{ascendant_lord}. "
            f"This becomes the starting point "
            f"for the chart's traditional reading.",

        "basis":

            f"Lagna = {ascendant_sign}; "
            f"Lagna lord = {ascendant_lord}."
    })

    # --------------------------------------------------------------
    # CAREER
    # --------------------------------------------------------------

    tenth_house_sign = (
        house_sign(

            SIGNS.index(
                ascendant_sign
            ),

            10
        )
    )

    tenth_lord = (
        SIGN_LORDS[
            tenth_house_sign
        ]
    )

    career_text = (

        f"Traditional career analysis begins "
        f"with the 10th house. "
        f"For this whole-sign framework, "
        f"the 10th house is {tenth_house_sign}, "
        f"ruled by {tenth_lord}."
    )

    tenth_planets = [

        planet["name"]

        for planet in planets.values()

        if planet["house"] == 10
    ]

    if tenth_planets:

        career_text += (

            " Planets occupying the 10th house: "
            + ", ".join(
                tenth_planets
            )
            + "."
        )

    themes.append({

        "area":
            "Career / public role",

        "interpretation":
            career_text,

        "basis":
            f"10th house = {tenth_house_sign}; "
            f"10th lord = {tenth_lord}; "
            f"occupants = "
            f"{', '.join(tenth_planets) if tenth_planets else 'none'}."
    })

    # --------------------------------------------------------------
    # EDUCATION
    # --------------------------------------------------------------

    fifth_sign = (
        house_sign(

            SIGNS.index(
                ascendant_sign
            ),

            5
        )
    )

    fifth_lord = (
        SIGN_LORDS[
            fifth_sign
        ]
    )

    themes.append({

        "area":
            "Education / creativity",

        "interpretation":

            f"Traditional 5th-house analysis "
            f"uses {fifth_sign} and its lord "
            f"{fifth_lord}.",

        "basis":
            f"5th house = {fifth_sign}; "
            f"lord = {fifth_lord}."
    })

    # --------------------------------------------------------------
    # RELATIONSHIPS
    # --------------------------------------------------------------

    seventh_sign = (
        house_sign(

            SIGNS.index(
                ascendant_sign
            ),

            7
        )
    )

    seventh_lord = (
        SIGN_LORDS[
            seventh_sign
        ]
    )

    themes.append({

        "area":
            "Relationships / partnerships",

        "interpretation":

            f"Traditional 7th-house analysis "
            f"uses {seventh_sign} and its lord "
            f"{seventh_lord}.",

        "basis":
            f"7th house = {seventh_sign}; "
            f"lord = {seventh_lord}."
    })

    # --------------------------------------------------------------
    # FINANCE
    # --------------------------------------------------------------

    second_sign = (
        house_sign(

            SIGNS.index(
                ascendant_sign
            ),

            2
        )
    )

    second_lord = (
        SIGN_LORDS[
            second_sign
        ]
    )

    eleventh_sign = (
        house_sign(

            SIGNS.index(
                ascendant_sign
            ),

            11
        )
    )

    eleventh_lord = (
        SIGN_LORDS[
            eleventh_sign
        ]
    )

    themes.append({

        "area":
            "Finance / resources",

        "interpretation":

            f"Traditional financial analysis "
            f"examines the 2nd house "
            f"({second_sign}, lord {second_lord}) "
            f"and 11th house "
            f"({eleventh_sign}, lord {eleventh_lord}).",

        "basis":
            f"2nd = {second_sign}; "
            f"11th = {eleventh_sign}."
    })

    # --------------------------------------------------------------
    # SPIRITUALITY
    # --------------------------------------------------------------

    ninth_sign = (
        house_sign(

            SIGNS.index(
                ascendant_sign
            ),

            9
        )
    )

    ninth_lord = (
        SIGN_LORDS[
            ninth_sign
        ]
    )

    twelfth_sign = (
        house_sign(

            SIGNS.index(
                ascendant_sign
            ),

            12
        )
    )

    twelfth_lord = (
        SIGN_LORDS[
            twelfth_sign
        ]
    )

    themes.append({

        "area":
            "Dharma / spirituality",

        "interpretation":

            f"Traditional spiritual analysis "
            f"examines the 9th house "
            f"({ninth_sign}, lord {ninth_lord}) "
            f"and 12th house "
            f"({twelfth_sign}, lord {twelfth_lord}).",

        "basis":
            f"9th = {ninth_sign}; "
            f"12th = {twelfth_sign}."
    })

    return themes


# ======================================================================
# PLANET-BY-PLANET TRADITIONAL INTERPRETATION
# ======================================================================

def generate_planet_interpretation(
    planet
):

    name = planet["name"]

    house = planet["house"]

    sign = planet["sign"]

    nakshatra = planet[
        "nakshatra"
    ]

    lord = SIGN_LORDS[
        sign
    ]

    interpretation = (

        f"{name} is traditionally interpreted "
        f"in {sign}, House {house}, "
        f"in {nakshatra['name']} Nakshatra "
        f"(Nakshatra lord: {nakshatra['lord']}). "
        f"The sign is traditionally ruled by "
        f"{lord}. "
        f"Traditional themes of {name}: "
        f"{PLANET_THEMES.get(name, '')}."
    )

    if planet["retrograde"]:

        interpretation += (

            " The astronomical calculation "
            "indicates apparent retrograde motion "
            "at the selected birth time."
        )

    return interpretation


# ======================================================================
# SPIRITUAL GUIDANCE
# ======================================================================

def generate_spiritual_guidance(

    dominant_planet,

    numerology
):

    guidance = DEITY_GUIDANCE[
        dominant_planet
    ]

    return {

        "planet":
            dominant_planet,

        "deity":
            guidance["deity"],

        "practice":
            guidance["practice"],

        "reason":
            guidance["traditional_reason"],
    }


# ======================================================================
# PRACTICAL / SCIENTIFIC ACTION PLAN
# ======================================================================

def generate_practical_actions(

    planets,

    numerology
):

    actions = []

    # --------------------------------------------------------------
    # SUN
    # --------------------------------------------------------------

    if (

        numerology[
            "moolank_planet"
        ] == "Sun"

        or

        numerology[
            "bhagyank_planet"
        ] == "Sun"
    ):

        actions.append(

            "Practical focus: develop consistent "
            "routine, leadership responsibility, "
            "measurable goals and accountability."
        )

    # --------------------------------------------------------------
    # MARS
    # --------------------------------------------------------------

    if (

        numerology[
            "moolank_planet"
        ] == "Mars"

        or

        numerology[
            "bhagyank_planet"
        ] == "Mars"
    ):

        actions.append(

            "Practical focus: channel energy "
            "through structured exercise, "
            "disciplined execution and controlled "
            "decision-making."
        )

    # --------------------------------------------------------------
    # MERCURY
    # --------------------------------------------------------------

    if (

        numerology[
            "moolank_planet"
        ] == "Mercury"

        or

        numerology[
            "bhagyank_planet"
        ] == "Mercury"
    ):

        actions.append(

            "Practical focus: strengthen "
            "communication, analytical reasoning, "
            "writing, data skills and continuous learning."
        )

    # --------------------------------------------------------------
    # JUPITER
    # --------------------------------------------------------------

    if (

        numerology[
            "moolank_planet"
        ] == "Jupiter"

        or

        numerology[
            "bhagyank_planet"
        ] == "Jupiter"
    ):

        actions.append(

            "Practical focus: education, mentorship, "
            "ethical decision-making and long-term "
            "knowledge development."
        )

    # --------------------------------------------------------------
    # VENUS
    # --------------------------------------------------------------

    if (

        numerology[
            "moolank_planet"
        ] == "Venus"

        or

        numerology[
            "bhagyank_planet"
        ] == "Venus"
    ):

        actions.append(

            "Practical focus: relationship quality, "
            "financial discipline, creativity and "
            "balanced lifestyle."
        )

    # --------------------------------------------------------------
    # SATURN
    # --------------------------------------------------------------

    if (

        numerology[
            "moolank_planet"
        ] == "Saturn"

        or

        numerology[
            "bhagyank_planet"
        ] == "Saturn"
    ):

        actions.append(

            "Practical focus: patience, systems, "
            "long-term consistency and completing "
            "difficult tasks without abandoning them."
        )

    # --------------------------------------------------------------
    # DEFAULT
    # --------------------------------------------------------------

    if not actions:

        actions.append(

            "Practical focus: use measurable goals, "
            "evidence-based decisions, disciplined "
            "learning and regular self-review."
        )

    return actions


# ======================================================================
# FUTURE / LIFE DIRECTION
# ======================================================================

def generate_future_framework(

    planets,

    numerology,

    ascendant_sign
):

    """
    This deliberately does NOT claim scientifically certain
    future events.

    It produces a traditional Jyotish-oriented direction
    framework based on:
        Lagna
        10th house
        Jupiter
        Saturn
        Sun
        Moon
        Numerology

    It is NOT an objective prediction engine.
    """

    tenth_house_planets = [

        planet["name"]

        for planet in planets.values()

        if planet["house"] == 10
    ]

    directions = []

    directions.append(

        f"Traditional career direction starts "
        f"with the {ascendant_sign} Lagna and "
        f"the 10th house."
    )

    if tenth_house_planets:

        directions.append(

            "The 10th house contains: "
            + ", ".join(
                tenth_house_planets
            )
            + ". Traditional Jyotish gives "
            "these planets importance when "
            "interpreting public role and career."
        )

    jupiter = planets[
        "jupiter"
    ]

    saturn = planets[
        "saturn"
    ]

    directions.append(

        f"Jupiter is in {jupiter['sign']} "
        f"and Saturn is in {saturn['sign']}. "
        f"Traditional interpretation considers "
        f"both when assessing long-term development, "
        f"learning, responsibility and growth."
    )

    directions.append(

        "For an evidence-based life decision, "
        "use this traditional interpretation only "
        "as a reflective framework. Combine it with "
        "skills, opportunities, finances, education, "
        "measurable performance and real-world feedback."
    )

    return directions


# ======================================================================
# DASHA
# ======================================================================

def calculate_dasha(

    moon_longitude,

    birth_datetime
):

    nakshatra = (
        longitude_to_nakshatra(
            moon_longitude
        )
    )

    starting_lord = (
        nakshatra["lord"]
    )

    nakshatra_size = (
        360.0 / 27.0
    )

    position = (

        normalize_degree(
            moon_longitude
        )
        % nakshatra_size
    )

    completed_fraction = (

        position
        / nakshatra_size
    )

    remaining_fraction = (

        1
        - completed_fraction
    )

    remaining_years = (

        DASHA_YEARS[
            starting_lord
        ]
        * remaining_fraction
    )

    start_index = (
        DASHA_SEQUENCE.index(
            starting_lord
        )
    )

    sequence = []

    current_date = birth_datetime

    first_years = remaining_years

    sequence.append({

        "lord":
            starting_lord,

        "years":
            first_years,

        "start":
            current_date,
    })

    current_date = (

        current_date
        + timedelta(
            days=first_years * 365.2425
        )
    )

    for offset in range(
        1,
        len(DASHA_SEQUENCE)
    ):

        lord = (

            DASHA_SEQUENCE[
                (
                    start_index
                    + offset
                )
                % len(DASHA_SEQUENCE)
            ]
        )

        years = DASHA_YEARS[
            lord
        ]

        sequence.append({

            "lord":
                lord,

            "years":
                years,

            "start":
                current_date,
        })

        current_date = (

            current_date
            + timedelta(
                days=years * 365.2425
            )
        )

    return {

        "birth_lord":
            starting_lord,

        "nakshatra":
            nakshatra["name"],

        "remaining_years":
            remaining_years,

        "sequence":
            sequence,
    }


# ======================================================================
# REPORT
# ======================================================================

def print_report(

    birth,

    numerology,

    planets,

    aspects,

    ascendant,

    ayanamsa,

    julian_day,

    dasha,

    dominant_planet,

    scores
):

    asc_sign, asc_degree = (
        longitude_to_sign(
            ascendant
        )
    )

    # ================================================================
    # HEADER
    # ================================================================

    print()

    print("=" * 100)

    print(
        "                    ASTRO-SANATAN v2"
    )

    print(
        "     ASTRONOMY • TRADITIONAL JYOTISH • NUMEROLOGY"
    )

    print("=" * 100)


    # ================================================================
    # 1. BIRTH INFORMATION
    # ================================================================

    print()
    print(
        "1. BIRTH INFORMATION"
    )

    print("-" * 100)

    print(
        f"Name                 : "
        f"{birth['name']}"
    )

    print(
        f"Local Birth Time     : "
        f"{birth['local_datetime'].strftime('%d-%m-%Y %I:%M:%S %p %Z')}"
    )

    print(
        f"UTC                  : "
        f"{birth['utc_datetime'].strftime('%Y-%m-%d %H:%M:%S UTC')}"
    )

    print(
        f"Resolved Place       : "
        f"{birth['resolved_place']}"
    )

    print(
        f"Latitude             : "
        f"{birth['latitude']:.8f}°"
    )

    print(
        f"Longitude            : "
        f"{birth['longitude']:.8f}°"
    )

    print(
        f"Timezone             : "
        f"{birth['timezone']}"
    )

    print(
        f"Julian Date          : "
        f"{julian_day:.8f}"
    )


    # ================================================================
    # 2. NUMEROLOGY
    # ================================================================

    print()
    print(
        "2. NUMEROLOGY"
    )

    print("-" * 100)

    print(
        f"Moolank              : "
        f"{numerology['moolank']}"
    )

    print(
        f"Moolank Planet       : "
        f"{numerology['moolank_planet']}"
    )

    print(
        f"Bhagyank             : "
        f"{numerology['bhagyank']}"
    )

    print(
        f"Bhagyank Planet      : "
        f"{numerology['bhagyank_planet']}"
    )

    print(
        f"Name Number          : "
        f"{numerology['name_number']}"
    )

    print(
        f"Name Number Planet   : "
        f"{numerology['name_planet']}"
    )


    # ================================================================
    # 3. KUNDALI / LAGNA
    # ================================================================

    print()
    print(
        "3. KUNDALI STRUCTURE"
    )

    print("-" * 100)

    print(
        f"Lagna                : "
        f"{asc_sign}"
    )

    print(
        f"Lagna Degree         : "
        f"{asc_degree:.6f}°"
    )

    print(
        f"Lagna Lord           : "
        f"{SIGN_LORDS[asc_sign]}"
    )


    # ================================================================
    # 4. ASTRONOMICAL PLANETARY DATA
    # ================================================================

    print()
    print(
        "4. ASTRONOMICAL + SIDEREAL PLANETARY DATA"
    )

    print("-" * 100)

    print(

        f"{'BODY':<10}"
        f"{'TROPICAL°':>13}"
        f"{'SIDEREAL°':>13}"
        f"{'RASHI':<15}"
        f"{'LAT°':>10}"
        f"{'DIST(AU)':>12}"
        f"{'DEC°':>10}"
        f"{'MOTION':>12}"
    )

    print("-" * 100)


    for planet in planets.values():

        motion = (

            "RETROGRADE"

            if planet[
                "retrograde"
            ]

            else "DIRECT"
        )

        print(

            f"{planet['name']:<10}"

            f"{planet['tropical']:>13.6f}"

            f"{planet['sidereal']:>13.6f}"

            f"{planet['sign']:<15}"

            f"{planet['latitude']:>10.5f}"

            f"{planet['distance']:>12.7f}"

            f"{planet['declination']:>10.5f}"

            f"{motion:>12}"
        )


    # ================================================================
    # 5. DETAILED KUNDALI PLANET ANALYSIS
    # ================================================================

    print()
    print(
        "5. PLANET-BY-PLANET KUNDALI ANALYSIS"
    )

    print("-" * 100)


    for planet in planets.values():

        print()

        print(
            f"◆ {planet['name']}"
        )

        print(
            f"  Rashi              : "
            f"{planet['sign']}"
        )

        print(
            f"  Sidereal Longitude : "
            f"{planet['sidereal']:.6f}°"
        )

        print(
            f"  Degree in Rashi    : "
            f"{planet['degree']:.6f}°"
        )

        print(
            f"  House              : "
            f"{planet['house']}"
        )

        print(
            f"  Nakshatra          : "
            f"{planet['nakshatra']['name']}"
        )

        print(
            f"  Nakshatra Pada     : "
            f"{planet['nakshatra']['pada']}"
        )

        print(
            f"  Nakshatra Lord     : "
            f"{planet['nakshatra']['lord']}"
        )

        print(
            f"  Ecliptic Latitude  : "
            f"{planet['latitude']:.6f}°"
        )

        print(
            f"  Declination        : "
            f"{planet['declination']:.6f}°"
        )

        print(
            f"  Distance           : "
            f"{planet['distance']:.8f} AU"
        )

        print(
            f"  Daily Motion       : "
            f"{planet['daily_motion']:.6f}°/day"
        )

        print(
            f"  Motion State       : "
            f"{'Retrograde' if planet['retrograde'] else 'Direct'}"
        )

        print(
            f"  Right Ascension    : "
            f"{planet['ra']:.6f}°"
        )


    # ================================================================
    # 6. HOUSE MAP
    # ================================================================

    print()
    print(
        "6. WHOLE-SIGN HOUSE MAP"
    )

    print("-" * 100)

    asc_index = (
        SIGNS.index(
            asc_sign
        )
    )

    for house_number in range(
        1,
        13
    ):

        sign = house_sign(

            asc_index,

            house_number
        )

        lord = SIGN_LORDS[
            sign
        ]

        occupants = [

            p["name"]

            for p in planets.values()

            if p["house"] == house_number
        ]

        occupant_text = (

            ", ".join(
                occupants
            )

            if occupants

            else "None"
        )

        print(

            f"House {house_number:>2}"
            f" → {sign:<15}"
            f" → Lord: {lord:<10}"
            f" → Planets: {occupant_text}"
        )


    # ================================================================
    # 7. RAHU / KETU
    # ================================================================

    print()
    print(
        "7. RAHU / KETU"
    )

    print("-" * 100)

    rahu_tropical = calculate_rahu(

        Time(
            birth[
                "utc_datetime"
            ]
            .replace(
                tzinfo=None
            )
            .isoformat(),

            scale="utc"
        ).tt.jd
    )

    rahu_sidereal = normalize_degree(

        rahu_tropical
        - ayanamsa
    )

    ketu_sidereal = normalize_degree(

        rahu_sidereal
        + 180
    )

    rahu_sign, rahu_degree = (
        longitude_to_sign(
            rahu_sidereal
        )
    )

    ketu_sign, ketu_degree = (
        longitude_to_sign(
            ketu_sidereal
        )
    )

    rahu_house = calculate_house(

        rahu_sidereal,

        ascendant
    )

    ketu_house = calculate_house(

        ketu_sidereal,

        ascendant
    )

    print(

        f"Rahu  : "
        f"{rahu_sign} "
        f"{rahu_degree:.5f}° "
        f"House {rahu_house}"
    )

    print(

        f"Ketu  : "
        f"{ketu_sign} "
        f"{ketu_degree:.5f}° "
        f"House {ketu_house}"
    )


    # ================================================================
    # 8. ANGULAR RELATIONSHIPS
    # ================================================================

    print()
    print(
        "8. PLANETARY ANGULAR RELATIONSHIPS"
    )

    print("-" * 100)

    if not aspects:

        print(
            "No listed classical aspect within 6° orb."
        )

    else:

        for aspect in aspects:

            print(

                f"{aspect['planet1']:<10}"
                f" ↔ "
                f"{aspect['planet2']:<10}"
                f" | Separation: "
                f"{aspect['separation']:.4f}°"
                f" | {aspect['aspect']}"
                f" | Orb: "
                f"{aspect['orb']:.4f}°"
            )


    # ================================================================
    # 9. DASHA
    # ================================================================

    print()
    print(
        "9. VIMSHOTTARI DASHA"
    )

    print("-" * 100)

    print(
        f"Birth Nakshatra     : "
        f"{dasha['nakshatra']}"
    )

    print(
        f"Starting Mahadasha  : "
        f"{dasha['birth_lord']}"
    )

    print(
        f"Remaining at Birth  : "
        f"{dasha['remaining_years']:.2f} years"
    )

    print()

    print(
        "Traditional sequence:"
    )

    for item in dasha[
        "sequence"
    ]:

        print(

            f"  {item['lord']:<10}"
            f" | Approx. duration: "
            f"{item['years']:.2f} years"
            f" | Starts: "
            f"{item['start'].strftime('%d-%m-%Y')}"
        )


    # ================================================================
    # 10. TRADITIONAL LIFE THEMES
    # ================================================================

    print()
    print(
        "10. TRADITIONAL LIFE-THEME ANALYSIS"
    )

    print("-" * 100)

    themes = generate_life_themes(

        planets,

        asc_sign,

        numerology
    )

    for theme in themes:

        print()

        print(
            f"◆ {theme['area']}"
        )

        print(
            f"  {theme['interpretation']}"
        )

        print(
            f"  WHY: {theme['basis']}"
        )


    # ================================================================
    # 11. PLANETARY INTERPRETATION
    # ================================================================

    print()
    print(
        "11. TRADITIONAL PLANETARY INTERPRETATION"
    )

    print("-" * 100)

    for planet in planets.values():

        print()

        print(
            f"◆ {planet['name']}"
        )

        print(
            f"  {generate_planet_interpretation(planet)}"
        )


    # ================================================================
    # 12. WHAT IS HAPPENING RIGHT NOW?
    # ================================================================

    print()
    print(
        "12. WHAT IS HAPPENING IN THE CHART?"
    )

    print("-" * 100)

    print(
        "The following section identifies the "
        "calculated structural factors rather "
        "than inventing an event."
    )

    print()

    print(
        f"Current chart framework:"
    )

    print(
        f"  Lagna       : {asc_sign}"
    )

    print(
        f"  Moon Rashi  : "
        f"{planets['moon']['sign']}"
    )

    print(
        f"  Moon Nakshatra : "
        f"{planets['moon']['nakshatra']['name']}"
    )

    print(
        f"  Mahadasha   : "
        f"{dasha['birth_lord']}"
    )

    print(
        f"  Saturn      : "
        f"{planets['saturn']['sign']}, "
        f"House {planets['saturn']['house']}"
    )

    print(
        f"  Jupiter     : "
        f"{planets['jupiter']['sign']}, "
        f"House {planets['jupiter']['house']}"
    )

    print()

    print(
        "Traditional interpretation should be "
        "derived from these factors together, "
        "rather than from one planet in isolation."
    )


    # ================================================================
    # 13. LIFE DIRECTION
    # ================================================================

    print()
    print(
        "13. TRADITIONAL LIFE-DIRECTION FRAMEWORK"
    )

    print("-" * 100)

    future_framework = generate_future_framework(

        planets,

        numerology,

        asc_sign
    )

    for item in future_framework:

        print(
            "  • " + item
        )

    print()

    print(
        "IMPORTANT:"
    )

    print(
        "This section describes traditional "
        "interpretive tendencies. It is not a "
        "scientifically established prediction "
        "of specific future events."
    )


    # ================================================================
    # 14. DOMINANT PLANET
    # ================================================================

    print()
    print(
        "14. TRADITIONAL DOMINANT-PLANET SYNTHESIS"
    )

    print("-" * 100)

    print(
        f"Dominant Planet      : "
        f"{dominant_planet}"
    )

    print()

    print(
        "Transparent traditional score:"
    )

    for planet, score in sorted(

        scores.items(),

        key=lambda x:
            (-x[1], x[0])
    ):

        print(
            f"  {planet:<10} : {score}"
        )

    print()

    print(
        "This score is a programmatic synthesis "
        "device, not a scientifically validated "
        "measure of planetary influence."
    )


    # ================================================================
    # 15. GOD / DEVOTIONAL GUIDANCE
    # ================================================================

    print()
    print(
        "15. TRADITIONAL SPIRITUAL GUIDANCE"
    )

    print("-" * 100)

    spiritual = generate_spiritual_guidance(

        dominant_planet,

        numerology
    )

    print(

        f"Primary Traditional Devotional Focus:"
    )

    print(

        f"  Planet : "
        f"{spiritual['planet']}"
    )

    print(

        f"  Deity  : "
        f"{spiritual['deity']}"
    )

    print()

    print(

        f"Traditional reasoning:"
    )

    print(

        f"  {spiritual['reason']}"
    )

    print()

    print(

        f"Suggested traditional practice:"
    )

    print(

        f"  {spiritual['practice']}"
    )

    print()

    print(
        "This is a traditional devotional "
        "association. It is not a scientific "
        "claim that worship changes planetary "
        "physics or guarantees an outcome."
    )


    # ================================================================
    # 16. PRACTICAL / SCIENTIFIC RESOLUTION
    # ================================================================

    print()
    print(
        "16. PRACTICAL / SCIENTIFIC ACTION FRAMEWORK"
    )

    print("-" * 100)

    actions = generate_practical_actions(

        planets,

        numerology
    )

    for action in actions:

        print(
            "  • " + action
        )

    print()

    print(
        "Scientific principle:"
    )

    print(
        "  If a life problem involves career, "
        "finance, relationships, learning, "
        "stress, physical performance or "
        "decision-making, use measurable evidence, "
        "professional advice where appropriate, "
        "experimentation and feedback."
    )

    print()

    print(
        "The astronomy calculations themselves "
        "do not provide a scientifically established "
        "mechanism for predicting those outcomes."
    )


    # ================================================================
    # 17. SPIRITUAL + PRACTICAL RESOLUTION
    # ================================================================

    print()
    print(
        "17. SPIRITUAL + PRACTICAL RESOLUTION"
    )

    print("-" * 100)

    print(
        f"Traditional spiritual direction:"
    )

    print(
        f"  {spiritual['deity']}"
    )

    print()

    print(
        f"Traditional practice:"
    )

    print(
        f"  {spiritual['practice']}"
    )

    print()

    print(
        "Practical direction:"
    )

    for action in actions:

        print(
            f"  {action}"
        )

    print()

    print(
        "The intended philosophy is:"
    )

    print(
        "  Spiritual practice + disciplined action "
        "+ self-observation + evidence-based decisions."
    )


    # ================================================================
    # 18. WHY DID I GET THIS RESULT?
    # ================================================================

    print()
    print(
        "18. WHY DID I GET THIS RESULT?"
    )

    print("-" * 100)

    print(
        "INPUT"
    )

    print(
        "  Name + Date + Time + Place"
    )

    print(
        "      ↓"
    )

    print(
        "GEOGRAPHICAL RESOLUTION"
    )

    print(
        "  Place → Latitude + Longitude"
    )

    print(
        "      ↓"
    )

    print(
        "TIME RESOLUTION"
    )

    print(
        "  Local AM/PM time → Timezone → UTC"
    )

    print(
        "      ↓"
    )

    print(
        "ASTRONOMICAL ENGINE"
    )

    print(
        "  UTC → Julian Date → celestial coordinates"
    )

    print(
        "      ↓"
    )

    print(
        "SIDEREAL TRANSFORMATION"
    )

    print(
        "  Tropical longitude → Ayanamsa → Sidereal longitude"
    )

    print(
        "      ↓"
    )

    print(
        "KUNDALI ENGINE"
    )

    print(
        "  Sidereal longitude → Rashi + Nakshatra + House"
    )

    print(
        "      ↓"
    )

    print(
        "RELATIONSHIP ENGINE"
    )

    print(
        "  Angular separation → listed planetary relationships"
    )

    print(
        "      ↓"
    )

    print(
        "DASHA ENGINE"
    )

    print(
        "  Moon Nakshatra → traditional Vimshottari sequence"
    )

    print(
        "      ↓"
    )

    print(
        "NUMEROLOGY ENGINE"
    )

    print(
        "  Date + Name → Moolank + Bhagyank + Name Number"
    )

    print(
        "      ↓"
    )

    print(
        "TRADITIONAL RULE ENGINE"
    )

    print(
        "  Houses + Lords + Planets + Nakshatras + Dashas"
    )

    print(
        "      ↓"
    )

    print(
        "TRADITIONAL SPIRITUAL GUIDANCE"
    )

    print(
        "  Planetary association → devotional focus"
    )

    print(
        "      ↓"
    )

    print(
        "PRACTICAL ACTION FRAMEWORK"
    )

    print(
        "  Interpretation → measurable real-world actions"
    )


    # ================================================================
    # 19. SCIENTIFIC BOUNDARY
    # ================================================================

    print()
    print(
        "19. SCIENTIFIC BOUNDARY"
    )

    print("-" * 100)

    print(
        "SCIENTIFICALLY CALCULATED:"
    )

    print(
        "  • Birth coordinates"
    )

    print(
        "  • Timezone conversion"
    )

    print(
        "  • UTC"
    )

    print(
        "  • Julian Date"
    )

    print(
        "  • Planetary celestial coordinates"
    )

    print(
        "  • Longitude"
    )

    print(
        "  • Latitude"
    )

    print(
        "  • Declination"
    )

    print(
        "  • Right Ascension"
    )

    print(
        "  • Distance"
    )

    print(
        "  • Apparent retrograde/direct motion"
    )

    print(
        "  • Angular separation"
    )

    print()

    print(
        "TRADITIONAL INTERPRETATION:"
    )

    print(
        "  • Rashi"
    )

    print(
        "  • Nakshatra"
    )

    print(
        "  • Houses"
    )

    print(
        "  • Planetary lordship"
    )

    print(
        "  • Vimshottari Dasha"
    )

    print(
        "  • Numerology"
    )

    print(
        "  • Spiritual/remedial associations"
    )

    print()

    print(
        "NOT SCIENTIFICALLY ESTABLISHED:"
    )

    print(
        "  • That planetary positions cause personality"
    )

    print(
        "  • That planetary positions determine destiny"
    )

    print(
        "  • That a particular deity changes astronomical forces"
    )

    print(
        "  • That this program can guarantee future events"
    )

    print(
        "  • That astronomical precision validates "
        "astrological predictions"
    )


    # ================================================================
    # 20. FINAL SYNTHESIS
    # ================================================================

    print()
    print(
        "20. FINAL SYNTHESIS"
    )

    print("-" * 100)

    print(
        f"Traditional Lagna          : {asc_sign}"
    )

    print(
        f"Moon Rashi                : "
        f"{planets['moon']['sign']}"
    )

    print(
        f"Moon Nakshatra            : "
        f"{planets['moon']['nakshatra']['name']}"
    )

    print(
        f"Traditional Mahadasha     : "
        f"{dasha['birth_lord']}"
    )

    print(
        f"Numerology Moolank        : "
        f"{numerology['moolank']}"
    )

    print(
        f"Numerology Bhagyank       : "
        f"{numerology['bhagyank']}"
    )

    print(
        f"Traditional Dominant Planet : "
        f"{dominant_planet}"
    )

    print(
        f"Traditional Devotional Focus: "
        f"{spiritual['deity']}"
    )

    print()

    print(
        "The chart should be read as an integrated "
        "system rather than by looking at one planet "
        "alone."
    )

    print()

    print("=" * 100)

    print(
        "                    REPORT COMPLETE"
    )

    print("=" * 100)

    print()


# ======================================================================
# MAIN
# ======================================================================

def main():

    print()

    print("=" * 100)

    print(
        "                    ASTRO-SANATAN v2"
    )

    print(
        "      Astronomy + Traditional Jyotish + Numerology"
    )

    print("=" * 100)

    print()

    print(
        "Enter birth information."
    )

    print()


    # --------------------------------------------------------------
    # NAME
    # --------------------------------------------------------------

    name = input(
        "Name: "
    ).strip()


    # --------------------------------------------------------------
    # DATE
    # --------------------------------------------------------------

    date_text = input(

        "Date of Birth (DD-MM-YYYY): "
    ).strip()


    # --------------------------------------------------------------
    # TIME
    # --------------------------------------------------------------

    print()

    print(
        "Time examples:"
    )

    print(
        "  3:10 PM"
    )

    print(
        "  3:10 AM"
    )

    print(
        "  12:00 PM"
    )

    print(
        "  12:00 AM"
    )

    print(
        "  15:10"
    )

    print()

    time_text = input(

        "Time of Birth: "
    ).strip()


    # --------------------------------------------------------------
    # PLACE
    # --------------------------------------------------------------

    place = input(

        "Place of Birth: "
    ).strip()


    try:

        # ----------------------------------------------------------
        # BIRTH DATA
        # ----------------------------------------------------------

        birth = create_birth_data(

            name,

            date_text,

            time_text,

            place
        )


        # ----------------------------------------------------------
        # ASTROPY TIME
        # ----------------------------------------------------------

        astropy_time = Time(

            birth[
                "utc_datetime"
            ]
            .replace(
                tzinfo=None
            )
            .isoformat(),

            scale="utc"
        )


        # ----------------------------------------------------------
        # JULIAN DATE
        # ----------------------------------------------------------

        julian_day = float(

            astropy_time.jd
        )

        julian_day_tt = float(

            astropy_time.tt.jd
        )


        # ----------------------------------------------------------
        # EARTH LOCATION
        # ----------------------------------------------------------

        earth_location = (

            EarthLocation.from_geodetic(

                lon=(

                    birth[
                        "longitude"
                    ]
                    * u.deg
                ),

                lat=(

                    birth[
                        "latitude"
                    ]
                    * u.deg
                ),

                height=(
                    0 * u.m
                )
            )
        )


        # ----------------------------------------------------------
        # AYANAMSA
        # ----------------------------------------------------------

        ayanamsa = (

            calculate_lahiri_ayanamsa(

                julian_day_tt
            )
        )


        # ----------------------------------------------------------
        # NUMEROLOGY
        # ----------------------------------------------------------

        numerology = (

            calculate_numerology(

                birth[
                    "name"
                ],

                birth[
                    "local_datetime"
                ]
            )
        )


        # ----------------------------------------------------------
        # PLANETS
        # ----------------------------------------------------------

        planets = {}


        for planet in PLANETS:

            planets[
                planet
            ] = calculate_planet(

                planet,

                astropy_time,

                earth_location,

                ayanamsa
            )


        # ----------------------------------------------------------
        # ASCENDANT
        # ----------------------------------------------------------

        tropical_ascendant = (

            calculate_ascendant(

                astropy_time,

                birth[
                    "latitude"
                ],

                birth[
                    "longitude"
                ]
            )
        )


        sidereal_ascendant = (

            normalize_degree(

                tropical_ascendant
                - ayanamsa
            )
        )


        # ----------------------------------------------------------
        # HOUSE ASSIGNMENT
        # ----------------------------------------------------------

        for planet in planets.values():

            planet["house"] = (

                calculate_house(

                    planet[
                        "sidereal"
                    ],

                    sidereal_ascendant
                )
            )


        # ----------------------------------------------------------
        # ASPECTS
        # ----------------------------------------------------------

        aspects = (

            calculate_aspects(

                planets
            )
        )


        # ----------------------------------------------------------
        # DASHA
        # ----------------------------------------------------------

        dasha = (

            calculate_dasha(

                planets[
                    "moon"
                ][
                    "sidereal"
                ],

                birth[
                    "local_datetime"
                ]
            )
        )


        # ----------------------------------------------------------
        # DOMINANT PLANET
        # ----------------------------------------------------------

        dominant_planet, scores = (

            determine_dominant_planet(

                planets,

                numerology
            )
        )


        # ----------------------------------------------------------
        # REPORT
        # ----------------------------------------------------------

        print_report(

            birth=birth,

            numerology=numerology,

            planets=planets,

            aspects=aspects,

            ascendant=sidereal_ascendant,

            ayanamsa=ayanamsa,

            julian_day=julian_day,

            dasha=dasha,

            dominant_planet=dominant_planet,

            scores=scores
        )


    except Exception as error:

        print()

        print("=" * 100)

        print(
            "PROGRAM ERROR"
        )

        print("=" * 100)

        print()

        print(
            type(error).__name__
            + " : "
            + str(error)
        )

        print()

        print(
            "Check:"
        )

        print(
            "1. Astropy is installed."
        )

        print(
            "2. NumPy is installed."
        )

        print(
            "3. GeoPy is installed."
        )

        print(
            "4. TimezoneFinder is installed."
        )

        print(
            "5. tzdata is installed."
        )

        print(
            "6. Internet is available for geocoding."
        )

        print(
            "7. Date format is DD-MM-YYYY."
        )

        print(
            "8. Time format is 3:10 PM, "
            "3:10 AM or 15:10."
        )

        print()

        print("=" * 100)


# ======================================================================
# PROGRAM START
# ======================================================================

if __name__ == "__main__":

    main()