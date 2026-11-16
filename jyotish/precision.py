"""
Sanatan Drishti - high-precision astronomical core (pure Python, stdlib only).

What this module adds on top of angles.py / astro.py, and why
--------------------------------------------------------------
The original engine used the *mean* obliquity and *mean* sidereal time
for the Ascendant and Midheaven, and a linear Lahiri ayanamsa.  Those
shortcuts are good to roughly 15-20 arc-seconds.  This module implements
the full chain, so the chart angles are good to a fraction of an
arc-second *given exact input time and place*:

  * IAU 2006 mean obliquity of the ecliptic (Capitaine et al. 2003)
  * Nutation in longitude and obliquity - the 63-term IAU 1980 series
    (Meeus, Astronomical Algorithms 2nd ed., Table 22.A); accurate to
    ~0.0003" in dpsi and ~0.0003" in deps, versus the full 1980 theory
  * Greenwich Mean Sidereal Time from the IAU 2006 expression
    (Earth Rotation Angle + precession-in-RA polynomial)
  * Greenwich/Local APPARENT sidereal time = GMST + dpsi * cos(true eps)
  * Lahiri (Chitrapaksha) ayanamsa defined exactly the way the Swiss
    Ephemeris defines it: value 23.245524743 deg at JD 2435553.5 (the
    1956 Indian Calendar Reform Committee epoch, mean), carried to the
    date with the IAU 2006 general precession in longitude p_A
  * Ascendant, Midheaven, Vertex-free angle set on the TRUE equator and
    ecliptic of date
  * Delta-T (TT - UT) from the Espenak-Meeus polynomials
  * degree <-> D:M:S, nakshatra / pada arithmetic with boundary guards
  * birth-time sensitivity: how many minutes until the Lagna, Navamsa
    etc. change sign - the honest "how much does the birth time
    matter" figure that astrologers rarely quote.

Nothing here needs astropy, numpy, or the network, so it is unit-testable
anywhere.  Every public function documents its units: angles in DEGREES,
Julian dates in days, T in Julian centuries (36525 d) from J2000.0.

Convention for sidereal longitudes (important)
----------------------------------------------
astropy's GeocentricTrueEcliptic gives longitudes referred to the TRUE
equinox of date (they contain nutation, dpsi, up to +/-17").  The
engine then subtracts a MEAN ayanamsa, so its sidereal values carry
dpsi (< 0.005 deg).  The Indian-panchang / Swiss Ephemeris convention
subtracts the *true* ayanamsa (mean + dpsi) so nutation cancels out.
`to_sidereal(trop_true, jd_tt)` does that and is the recommended path.
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

J2000 = 2451545.0
ARCSEC = 1.0 / 3600.0

# Swiss Ephemeris definition of the Lahiri ayanamsa (sidereal mode 1)
LAHIRI_T0_JD = 2435553.5
LAHIRI_AYAN_T0_TRUE = 23.250182778
LAHIRI_NUTATION_AT_T0 = 0.004658035  # SE subtracts this to get the mean value
LAHIRI_AYAN_T0_MEAN = LAHIRI_AYAN_T0_TRUE - LAHIRI_NUTATION_AT_T0


def norm360(x: float) -> float:
    r = math.fmod(x, 360.0)
    if r < 0.0:
        r += 360.0
    # fmod can return exactly 360.0 for tiny negative inputs after +360
    return 0.0 if r >= 360.0 else r


def norm180(x: float) -> float:
    """Signed angle in (-180, 180]."""
    r = norm360(x)
    return r - 360.0 if r > 180.0 else r


def centuries(jd: float) -> float:
    return (jd - J2000) / 36525.0


# ======================================================================
# TIME: Delta-T
# ======================================================================

def delta_t_seconds(decimal_year: float) -> float:
    """
    TT - UT in seconds (Espenak & Meeus polynomial fits, NASA GSFC).
    Uncertainty < 1 s over 1900-2020; a few seconds beyond.
    """
    y = decimal_year
    if y < 1600.0:
        if y >= 1000.0:
            u = (y - 1000.0) / 100.0
            return (1574.2 - 556.01 * u + 71.23472 * u ** 2 + 0.319781 * u ** 3
                    - 0.8503463 * u ** 4 - 0.005050998 * u ** 5 + 0.0083572073 * u ** 6)
        t = (y - 1820.0) / 100.0
        return -20.0 + 32.0 * t * t
    if y < 1700.0:
        t = y - 1600.0
        return 120.0 - 0.9808 * t - 0.01532 * t ** 2 + t ** 3 / 7129.0
    if y < 1800.0:
        t = y - 1700.0
        return (8.83 + 0.1603 * t - 0.0059285 * t ** 2 + 0.00013336 * t ** 3
                - t ** 4 / 1174000.0)
    if y < 1860.0:
        t = y - 1800.0
        return (13.72 - 0.332447 * t + 0.0068612 * t ** 2
                + 0.0041116 * t ** 3 - 0.00037436 * t ** 4
                + 0.0000121272 * t ** 5 - 0.0000001699 * t ** 6
                + 0.000000000875 * t ** 7)
    if y < 1900.0:
        t = y - 1860.0
        return (7.62 + 0.5737 * t - 0.251754 * t ** 2
                + 0.01680668 * t ** 3 - 0.0004473624 * t ** 4
                + t ** 5 / 233174.0)
    if y < 1920.0:
        t = y - 1900.0
        return (-2.79 + 1.494119 * t - 0.0598939 * t ** 2
                + 0.0061966 * t ** 3 - 0.000197 * t ** 4)
    if y < 1941.0:
        t = y - 1920.0
        return 21.20 + 0.84493 * t - 0.076100 * t ** 2 + 0.0020936 * t ** 3
    if y < 1961.0:
        t = y - 1950.0
        return 29.07 + 0.407 * t - t ** 2 / 233.0 + t ** 3 / 2547.0
    if y < 1986.0:
        t = y - 1975.0
        return 45.45 + 1.067 * t - t ** 2 / 260.0 - t ** 3 / 718.0
    if y < 2005.0:
        t = y - 2000.0
        return (63.86 + 0.3345 * t - 0.060374 * t ** 2
                + 0.0017275 * t ** 3 + 0.000651814 * t ** 4
                + 0.00002373599 * t ** 5)
    if y < 2050.0:
        t = y - 2000.0
        return 62.92 + 0.32217 * t + 0.005589 * t ** 2
    if y < 2150.0:
        return -20.0 + 32.0 * ((y - 1820.0) / 100.0) ** 2 - 0.5628 * (2150.0 - y)
    t = (y - 1820.0) / 100.0
    return -20.0 + 32.0 * t * t


def jd_to_decimal_year(jd: float) -> float:
    return 2000.0 + (jd - J2000) / 365.25


def jd_tt_from_ut(jd_ut: float) -> float:
    return jd_ut + delta_t_seconds(jd_to_decimal_year(jd_ut)) / 86400.0


def julian_day(year: int, month: int, day: float) -> float:
    """Gregorian (or Julian before 1582-10-15) calendar to JD (Meeus ch.7)."""
    y, m = year, month
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    if (year, month, day) >= (1582, 10, 15):
        b = 2 - a + a // 4
    else:
        b = 0
    return (math.floor(365.25 * (y + 4716)) + math.floor(30.6001 * (m + 1))
            + day + b - 1524.5)


def jd_to_calendar(jd: float) -> Tuple[int, int, float]:
    """Inverse of julian_day (Meeus ch.7): returns (year, month, day.fraction)."""
    jd = jd + 0.5
    z = math.floor(jd)
    f = jd - z
    if z < 2299161:
        a = z
    else:
        alpha = math.floor((z - 1867216.25) / 36524.25)
        a = z + 1 + alpha - math.floor(alpha / 4)
    b = a + 1524
    c = math.floor((b - 122.1) / 365.25)
    d = math.floor(365.25 * c)
    e = math.floor((b - d) / 30.6001)
    day = b - d - math.floor(30.6001 * e) + f
    month = e - 1 if e < 14 else e - 13
    year = c - 4716 if month > 2 else c - 4715
    return int(year), int(month), day


# ======================================================================
# OBLIQUITY, NUTATION, SIDEREAL TIME
# ======================================================================

def mean_obliquity(jd_tt: float) -> float:
    """IAU 2006 mean obliquity of the ecliptic, degrees."""
    t = centuries(jd_tt)
    arcsec = (84381.406 - 46.836769 * t - 0.0001831 * t ** 2
              + 0.00200340 * t ** 3 - 0.000000576 * t ** 4
              - 0.0000000434 * t ** 5)
    return arcsec * ARCSEC


# columns: D, M, M', F, Omega, dpsi (1e-4"), dpsi*T (1e-4"), deps (1e-4"), deps*T (1e-4")
_NUTATION_TERMS: List[Tuple[int, int, int, int, int, float, float, float, float]] = [
    (0, 0, 0, 0, 1, -171996, -174.2, 92025, 8.9),
    (-2, 0, 0, 2, 2, -13187, -1.6, 5736, -3.1),
    (0, 0, 0, 2, 2, -2274, -0.2, 977, -0.5),
    (0, 0, 0, 0, 2, 2062, 0.2, -895, 0.5),
    (0, 1, 0, 0, 0, 1426, -3.4, 54, -0.1),
    (0, 0, 1, 0, 0, 712, 0.1, -7, 0),
    (-2, 1, 0, 2, 2, -517, 1.2, 224, -0.6),
    (0, 0, 0, 2, 1, -386, -0.4, 200, 0),
    (0, 0, 1, 2, 2, -301, 0, 129, -0.1),
    (-2, -1, 0, 2, 2, 217, -0.5, -95, 0.3),
    (-2, 0, 1, 0, 0, -158, 0, 0, 0),
    (-2, 0, 0, 2, 1, 129, 0.1, -70, 0),
    (0, 0, -1, 2, 2, 123, 0, -53, 0),
    (2, 0, 0, 0, 0, 63, 0, 0, 0),
    (0, 0, 1, 0, 1, 63, 0.1, -33, 0),
    (2, 0, -1, 2, 2, -59, 0, 26, 0),
    (0, 0, -1, 0, 1, -58, -0.1, 32, 0),
    (0, 0, 1, 2, 1, -51, 0, 27, 0),
    (-2, 0, 2, 0, 0, 48, 0, 0, 0),
    (0, 0, -2, 2, 1, 46, 0, -24, 0),
    (2, 0, 0, 2, 2, -38, 0, 16, 0),
    (0, 0, 2, 2, 2, -31, 0, 13, 0),
    (0, 0, 2, 0, 0, 29, 0, 0, 0),
    (-2, 0, 1, 2, 2, 29, 0, -12, 0),
    (0, 0, 0, 2, 0, 26, 0, 0, 0),
    (-2, 0, 0, 2, 0, -22, 0, 0, 0),
    (0, 0, -1, 2, 1, 21, 0, -10, 0),
    (0, 2, 0, 0, 0, 17, -0.1, 0, 0),
    (2, 0, -1, 0, 1, 16, 0, -8, 0),
    (-2, 2, 0, 2, 2, -16, 0.1, 7, 0),
    (0, 1, 0, 0, 1, -15, 0, 9, 0),
    (-2, 0, 1, 0, 1, -13, 0, 7, 0),
    (0, -1, 0, 0, 1, -12, 0, 6, 0),
    (0, 0, 2, -2, 0, 11, 0, 0, 0),
    (2, 0, -1, 2, 1, -10, 0, 5, 0),
    (2, 0, 1, 2, 2, -8, 0, 3, 0),
    (0, 1, 0, 2, 2, 7, 0, -3, 0),
    (-2, 1, 1, 0, 0, -7, 0, 0, 0),
    (0, -1, 0, 2, 2, -7, 0, 3, 0),
    (2, 0, 0, 2, 1, -7, 0, 3, 0),
    (2, 0, 1, 0, 0, 6, 0, 0, 0),
    (-2, 0, 2, 2, 2, 6, 0, -3, 0),
    (-2, 0, 1, 2, 1, 6, 0, -3, 0),
    (2, 0, -2, 0, 1, -6, 0, 3, 0),
    (2, 0, 0, 0, 1, -6, 0, 3, 0),
    (0, -1, 1, 0, 0, 5, 0, 0, 0),
    (-2, -1, 0, 2, 1, -5, 0, 3, 0),
    (-2, 0, 0, 0, 1, -5, 0, 3, 0),
    (0, 0, 2, 2, 1, -5, 0, 3, 0),
    (-2, 0, 2, 0, 1, 4, 0, 0, 0),
    (-2, 1, 0, 2, 1, 4, 0, 0, 0),
    (0, 0, 1, -2, 0, 4, 0, 0, 0),
    (-1, 0, 1, 0, 0, -4, 0, 0, 0),
    (-2, 1, 0, 0, 0, -4, 0, 0, 0),
    (1, 0, 0, 0, 0, -4, 0, 0, 0),
    (0, 0, 1, 2, 0, 3, 0, 0, 0),
    (0, 0, -2, 2, 2, -3, 0, 0, 0),
    (-1, -1, 1, 0, 0, -3, 0, 0, 0),
    (0, 1, 1, 0, 0, -3, 0, 0, 0),
    (0, -1, 1, 2, 2, -3, 0, 0, 0),
    (2, -1, -1, 2, 2, -3, 0, 0, 0),
    (0, 0, 3, 2, 2, -3, 0, 0, 0),
    (2, -1, 0, 2, 2, -3, 0, 0, 0),
]


def _fundamental_arguments(t: float) -> Tuple[float, float, float, float, float]:
    """D, M, M', F, Omega in radians (Meeus ch.22, T in Julian centuries TT)."""
    d = 297.85036 + 445267.111480 * t - 0.0019142 * t ** 2 + t ** 3 / 189474.0
    m = 357.52772 + 35999.050340 * t - 0.0001603 * t ** 2 - t ** 3 / 300000.0
    mp = 134.96298 + 477198.867398 * t + 0.0086972 * t ** 2 + t ** 3 / 56250.0
    f = 93.27191 + 483202.017538 * t - 0.0036825 * t ** 2 + t ** 3 / 327270.0
    om = 125.04452 - 1934.136261 * t + 0.0020708 * t ** 2 + t ** 3 / 450000.0
    r = math.radians
    return r(d), r(m), r(mp), r(f), r(om)


def nutation(jd_tt: float) -> Tuple[float, float]:
    """
    (delta_psi, delta_epsilon) in DEGREES - nutation in longitude and in
    obliquity, IAU 1980 series (63 terms).
    """
    t = centuries(jd_tt)
    d, m, mp, f, om = _fundamental_arguments(t)
    dpsi = 0.0
    deps = 0.0
    for (cd, cm, cmp_, cf, com, s0, s1, c0, c1) in _NUTATION_TERMS:
        arg = cd * d + cm * m + cmp_ * mp + cf * f + com * om
        dpsi += (s0 + s1 * t) * math.sin(arg)
        deps += (c0 + c1 * t) * math.cos(arg)
    # units are 0.0001 arc-second
    return dpsi * 1e-4 * ARCSEC, deps * 1e-4 * ARCSEC


def true_obliquity(jd_tt: float) -> float:
    return mean_obliquity(jd_tt) + nutation(jd_tt)[1]


def earth_rotation_angle(jd_ut: float) -> float:
    """IAU 2000 Earth Rotation Angle, degrees."""
    tu = jd_ut - J2000
    era = 0.7790572732640 + 1.00273781191135448 * tu
    return norm360((era - math.floor(era)) * 360.0)


def gmst(jd_ut: float, jd_tt: float | None = None) -> float:
    """
    Greenwich Mean Sidereal Time, degrees (IAU 2006: ERA + polynomial).
    jd_tt defaults to jd_ut + Delta-T(jd_ut).
    """
    if jd_tt is None:
        jd_tt = jd_tt_from_ut(jd_ut)
    t = centuries(jd_tt)
    poly_arcsec = (0.014506 + 4612.156534 * t + 1.3915817 * t ** 2
                   - 0.00000044 * t ** 3 - 0.000029956 * t ** 4
                   - 0.0000000368 * t ** 5)
    return norm360(earth_rotation_angle(jd_ut) + poly_arcsec * ARCSEC)


def gmst_meeus(jd_ut: float) -> float:
    """Meeus 12.4 (IAU 1982) - kept for cross-checking gmst()."""
    t = centuries(jd_ut)
    return norm360(280.46061837 + 360.98564736629 * (jd_ut - J2000)
                   + 0.000387933 * t * t - t ** 3 / 38710000.0)


def gast(jd_ut: float, jd_tt: float | None = None) -> float:
    """Greenwich APPARENT sidereal time, degrees = GMST + dpsi*cos(true eps)."""
    if jd_tt is None:
        jd_tt = jd_tt_from_ut(jd_ut)
    dpsi, deps = nutation(jd_tt)
    eps = mean_obliquity(jd_tt) + deps
    return norm360(gmst(jd_ut, jd_tt) + dpsi * math.cos(math.radians(eps)))


def last(jd_ut: float, longitude_east: float, jd_tt: float | None = None) -> float:
    """Local apparent sidereal time = RAMC, degrees."""
    return norm360(gast(jd_ut, jd_tt) + longitude_east)


# ======================================================================
# AYANAMSA
# ======================================================================

def general_precession_longitude(jd_tt: float) -> float:
    """
    IAU 2006 accumulated general precession in longitude p_A since
    J2000.0, in DEGREES (Capitaine, Wallace & Chapront 2003).
    """
    t = centuries(jd_tt)
    arcsec = (5028.796195 * t + 1.1054348 * t ** 2 + 0.00007964 * t ** 3
              - 0.000023857 * t ** 4 - 0.0000000383 * t ** 5)
    return arcsec * ARCSEC


def lahiri_mean(jd_tt: float) -> float:
    """
    MEAN Lahiri ayanamsa, degrees, Swiss-Ephemeris definition.
    (The linear formula in astro.py agrees to ~0.001 deg near 2000.)
    """
    return (LAHIRI_AYAN_T0_MEAN
            + general_precession_longitude(jd_tt)
            - general_precession_longitude(LAHIRI_T0_JD))


def lahiri_true(jd_tt: float) -> float:
    """TRUE Lahiri ayanamsa = mean + nutation in longitude."""
    return lahiri_mean(jd_tt) + nutation(jd_tt)[0]


def to_sidereal(tropical_true: float, jd_tt: float) -> float:
    """
    True-equinox-of-date tropical longitude (e.g. astropy
    GeocentricTrueEcliptic) -> Lahiri sidereal longitude, with nutation
    cancelling exactly as in the Swiss Ephemeris.
    """
    return norm360(tropical_true - lahiri_true(jd_tt))


def to_tropical(sidereal: float, jd_tt: float) -> float:
    return norm360(sidereal + lahiri_true(jd_tt))


# ======================================================================
# CHART ANGLES
# ======================================================================

def ascendant_from_ramc(ramc_deg: float, latitude: float, obliquity_deg: float) -> float:
    """
    Ecliptic longitude of the eastern horizon / ecliptic intersection.
    tan(Asc) = cos(RAMC) / -(sin(RAMC) cos(eps) + tan(phi) sin(eps))
    Valid for |latitude| < 90 - the polar degenerate case is clamped.
    """
    phi = math.radians(max(-89.9999, min(89.9999, latitude)))
    th = math.radians(ramc_deg)
    eps = math.radians(obliquity_deg)
    y = math.cos(th)
    x = -(math.sin(th) * math.cos(eps) + math.tan(phi) * math.sin(eps))
    return norm360(math.degrees(math.atan2(y, x)))


def midheaven_from_ramc(ramc_deg: float, obliquity_deg: float) -> float:
    """tan(MC) = tan(RAMC) / cos(eps), quadrant-correct via atan2."""
    th = math.radians(ramc_deg)
    eps = math.radians(obliquity_deg)
    return norm360(math.degrees(math.atan2(math.sin(th), math.cos(th) * math.cos(eps))))


def chart_angles_precise(jd_ut: float, latitude: float, longitude_east: float,
                         jd_tt: float | None = None) -> Dict[str, float]:
    """
    Full-precision angle set (all degrees):
      tropical (true equinox of date) and sidereal (Lahiri, nutation-free)
      Ascendant, Midheaven, Descendant, IC; plus LAST, true obliquity,
      nutation components and the true/mean ayanamsa used.
    """
    if jd_tt is None:
        jd_tt = jd_tt_from_ut(jd_ut)
    dpsi, deps = nutation(jd_tt)
    eps_mean = mean_obliquity(jd_tt)
    eps_true = eps_mean + deps
    ramc = norm360(gmst(jd_ut, jd_tt) + dpsi * math.cos(math.radians(eps_true))
                   + longitude_east)
    asc_t = ascendant_from_ramc(ramc, latitude, eps_true)
    mc_t = midheaven_from_ramc(ramc, eps_true)
    ay_true = lahiri_mean(jd_tt) + dpsi
    return {
        "jd_ut": jd_ut,
        "jd_tt": jd_tt,
        "nutation_longitude_deg": dpsi,
        "nutation_obliquity_deg": deps,
        "mean_obliquity_deg": eps_mean,
        "true_obliquity_deg": eps_true,
        "gmst_deg": gmst(jd_ut, jd_tt),
        "gast_deg": norm360(ramc - longitude_east),
        "last_deg": ramc,
        "ayanamsa_mean_deg": ay_true - dpsi,
        "ayanamsa_true_deg": ay_true,
        "asc_tropical_deg": asc_t,
        "mc_tropical_deg": mc_t,
        "dsc_tropical_deg": norm360(asc_t + 180.0),
        "ic_tropical_deg": norm360(mc_t + 180.0),
        "asc_sidereal_deg": norm360(asc_t - ay_true),
        "mc_sidereal_deg": norm360(mc_t - ay_true),
        "dsc_sidereal_deg": norm360(asc_t + 180.0 - ay_true),
        "ic_sidereal_deg": norm360(mc_t + 180.0 - ay_true),
    }


# ======================================================================
# DEGREES, SIGNS, NAKSHATRAS
# ======================================================================

SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra",
         "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]

NAKSHATRAS = [
    "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra",
    "Punarvasu", "Pushya", "Ashlesha", "Magha", "Purva Phalguni",
    "Uttara Phalguni", "Hasta", "Chitra", "Swati", "Vishakha", "Anuradha",
    "Jyeshtha", "Mula", "Purva Ashadha", "Uttara Ashadha", "Shravana",
    "Dhanishtha", "Shatabhisha", "Purva Bhadrapada", "Uttara Bhadrapada",
    "Revati",
]

NAK_SPAN = 360.0 / 27.0          # 13 deg 20'
PADA_SPAN = NAK_SPAN / 4.0       # 3 deg 20'
_EDGE = 1e-9                      # snap tolerance (deg) for exact boundaries


def snap(x: float, step: float) -> float:
    """Snap x to the nearest multiple of `step` when within _EDGE (kills 29.999999999)."""
    k = round(x / step)
    return k * step if abs(x - k * step) < _EDGE else x


def cell_index(value: float, span: float, count: int) -> int:
    """
    Index of the equal cell (0..count-1 for 0 <= value < span) that `value`
    falls in, computed in cell units so exact boundaries (40.0 deg is the
    start of Rohini) cannot be lost to floating-point division by 13.3333...
    """
    u = value * count / span
    r = round(u)
    if abs(u - r) < _EDGE * count / span:
        u = float(r)
    return int(math.floor(u))


def to_dms(deg: float, places: int = 2) -> Tuple[int, int, float]:
    """Non-negative degrees -> (d, m, s) with s rounded to `places`, carrying correctly."""
    deg = abs(deg)
    d = int(deg)
    rem = (deg - d) * 60.0
    m = int(rem)
    s = round((rem - m) * 60.0, places)
    if s >= 60.0:
        s = 0.0
        m += 1
    if m >= 60:
        m = 0
        d += 1
    return d, m, s


def format_dms(deg: float, places: int = 2) -> str:
    d, m, s = to_dms(deg, places)
    return f"{d}°{m:02d}′{s:0{3 + places if places else 2}.{places}f}″"


def sign_position(longitude: float) -> Tuple[int, float]:
    """(sign_index 0-11, degrees within sign 0 <= x < 30)."""
    lon = norm360(longitude)
    idx = cell_index(lon, 360.0, 12) % 12
    deg = lon - idx * 30.0
    if deg < 0.0:                    # lon was snapped up to a boundary from just below
        deg = 0.0
    return idx, max(0.0, min(deg, 30.0 - 1e-12))


def nakshatra_position(longitude: float) -> Dict[str, float]:
    """Nakshatra index, pada (1-4), and degrees elapsed in nakshatra / pada."""
    lon = norm360(longitude)
    pada_flat = cell_index(lon, 360.0, 108) % 108
    idx, pada = pada_flat // 4, pada_flat % 4 + 1
    into = max(0.0, lon - idx * NAK_SPAN)
    if into > NAK_SPAN:
        into = NAK_SPAN
    return {
        "index": idx,
        "name": NAKSHATRAS[idx],
        "pada": pada,
        "deg_into_nakshatra": into,
        "fraction_elapsed": into / NAK_SPAN,
        "deg_into_pada": max(0.0, into - (pada - 1) * PADA_SPAN),
    }


# ======================================================================
# BIRTH-TIME SENSITIVITY
# ======================================================================

EARTH_SIDEREAL_RATE = 360.98564736629 / 1440.0   # deg of RAMC per minute of time


def ascendant_rate_deg_per_min(ramc: float, latitude: float, obliquity: float,
                               dt_minutes: float = 0.5) -> float:
    """Numerical d(Asc)/dt in degrees per minute of clock time."""
    a1 = ascendant_from_ramc(ramc - EARTH_SIDEREAL_RATE * dt_minutes, latitude, obliquity)
    a2 = ascendant_from_ramc(ramc + EARTH_SIDEREAL_RATE * dt_minutes, latitude, obliquity)
    return norm180(a2 - a1) / (2.0 * dt_minutes)


def minutes_to_boundary(asc_sidereal: float, ramc: float, latitude: float,
                        obliquity: float, ay_true: float, divisor: float = 30.0,
                        limit_min: float = 360.0) -> Dict[str, float]:
    """
    Minutes of birth-time error that would push the Ascendant across the
    nearest `divisor`-degree boundary (30 = sign, 30/9 = navamsa, 0.5 =
    D60 shashtiamsa).  Returns {'earlier': m, 'later': m} (minutes), found
    by stepping then bisecting on the true rising-degree function.
    """
    n_cells = int(round(360.0 / divisor))
    base_cell = cell_index(norm360(asc_sidereal), 360.0, n_cells) % n_cells

    def cell_at(minutes: float) -> int:
        a = ascendant_from_ramc(ramc + EARTH_SIDEREAL_RATE * minutes, latitude, obliquity)
        s = norm360(a - ay_true)
        return cell_index(s, 360.0, n_cells) % n_cells

    def search(sign: int) -> float:
        lo, step = 0.0, 0.25
        m = 0.0
        while abs(m) < limit_min:
            m += sign * step
            if cell_at(m) != base_cell:
                hi = m
                break
            lo = m
        else:
            return float("inf")
        for _ in range(50):
            mid = (lo + hi) / 2.0
            if cell_at(mid) == base_cell:
                lo = mid
            else:
                hi = mid
        return abs((lo + hi) / 2.0)

    return {"earlier": search(-1), "later": search(+1)}
