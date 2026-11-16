"""
Low-precision planetary positions with no dependencies - used ONLY for
forward-looking transit scans (monthly Jupiter/Saturn/Rahu windows),
where a few tenths of a degree is immaterial, and as a fallback when the
astropy engine is unavailable.  Birth charts never use this module:
they use the real engine.

Method
------
* Planets: Keplerian elements and rates from E.M. Standish, "Keplerian
  Elements for Approximate Positions of the Major Planets" (JPL), valid
  1800-2050 AD, referred to the mean ecliptic & equinox of J2000.
  Geocentric longitude = heliocentric planet minus Earth-Moon barycentre.
* Moon: leading terms of Meeus ch.47 (accuracy ~0.1 deg).
* Rahu: mean node (same polynomial as astro.py).
* Sidereal Lahiri longitude of a J2000 longitude L is  L - 23.857056
  (the J2000 mean ayanamsa) plus nothing else - precession cancels
  because the ayanamsa is defined by the same precession.

Accuracy (measured, Stage 2): `tests/test_ephem_approx.py` compares this module
with the real engine on the 21 golden charts (1937-2021). Largest errors seen:
Sun 0.013, Mercury 0.017, Venus 0.015, Mars 0.015, Moon 0.061, Jupiter 0.124,
Saturn 0.185, Rahu 0.0005 degrees (same polynomial; mean vs true ayanamsa). The test asserts the published
bounds in ACCURACY_BOUNDS_DEG, which carry a safety margin over those maxima.
No golden chart exists after 2021, so accuracy in the forecast years is
extrapolated from the element set's stated 1800-2050 validity, not measured;
VALID_YEARS records that range and forecasts reaching beyond it are flagged.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Dict

from . import precision as P

VALID_YEARS = (1800, 2050)

# Upper bounds (degrees) asserted by tests/test_ephem_approx.py. Roughly 1.5-2x
# the worst error measured against the real engine, so a regression is caught
# without the test being brittle.
ACCURACY_BOUNDS_DEG = {
    "Sun": 0.03, "Mercury": 0.04, "Venus": 0.04, "Mars": 0.04,
    "Moon": 0.15, "Jupiter": 0.20, "Saturn": 0.30, "Rahu": 0.002, "Ketu": 0.002,
}

# a, e, I, L, long.peri, long.node  + rates per Julian century (deg, AU)
_EL = {
    "Mercury": (0.38709843, 0.20563661, 7.00559432, 252.25166724, 77.45771895, 48.33961819,
                0.00000000, 0.00002123, -0.00590158, 149472.67486623, 0.15940013, -0.12214182),
    "Venus": (0.72333566, 0.00677672, 3.39467605, 181.97909950, 131.60246718, 76.67984255,
              0.00000390, -0.00004107, -0.00078890, 58517.81538729, 0.00268329, -0.27769418),
    "Earth": (1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0.0,
              0.00000562, -0.00004392, -0.01294668, 35999.37306329, 0.32327364, 0.0),
    "Mars": (1.52371034, 0.09339410, 1.84969142, -4.55343205, -23.94362959, 49.55953891,
             0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343),
    "Jupiter": (5.20288700, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909,
                -0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106),
    "Saturn": (9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448,
               -0.00125060, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794),
}

LAHIRI_J2000_MEAN = P.lahiri_mean(P.J2000)


def _kepler(m_deg: float, e: float) -> float:
    m = math.radians(((m_deg + 180.0) % 360.0) - 180.0)
    E = m + e * math.sin(m)
    for _ in range(30):
        d = (E - e * math.sin(E) - m) / (1.0 - e * math.cos(E))
        E -= d
        if abs(d) < 1e-12:
            break
    return E


def _helio_xyz(name: str, t: float):
    a0, e0, i0, l0, w0, o0, da, de, di, dl, dw, do = _EL[name]
    a, e, i = a0 + da * t, e0 + de * t, i0 + di * t
    L, w_bar, om = l0 + dl * t, w0 + dw * t, o0 + do * t
    E = _kepler(L - w_bar, e)
    xp = a * (math.cos(E) - e)
    yp = a * math.sqrt(1.0 - e * e) * math.sin(E)
    w = math.radians(w_bar - om)
    O = math.radians(om)
    I = math.radians(i)
    cw, sw, cO, sO, cI = math.cos(w), math.sin(w), math.cos(O), math.sin(O), math.cos(I)
    x = (cw * cO - sw * sO * cI) * xp + (-sw * cO - cw * sO * cI) * yp
    y = (cw * sO + sw * cO * cI) * xp + (-sw * sO + cw * cO * cI) * yp
    return x, y


def _geocentric_lon_j2000(name: str, t: float) -> float:
    ex, ey = _helio_xyz("Earth", t)
    if name == "Sun":
        return P.norm360(math.degrees(math.atan2(-ey, -ex)))
    px, py = _helio_xyz(name, t)
    return P.norm360(math.degrees(math.atan2(py - ey, px - ex)))


def _moon_tropical_mean_date(t: float) -> float:
    r = math.radians
    Lp = 218.3164477 + 481267.88123421 * t
    D = r(297.8501921 + 445267.1114034 * t)
    M = r(357.5291092 + 35999.0502909 * t)
    Mp = r(134.9633964 + 477198.8675055 * t)
    F = r(93.2720950 + 483202.0175233 * t)
    lon = (Lp + 6.288774 * math.sin(Mp) + 1.274027 * math.sin(2 * D - Mp)
           + 0.658314 * math.sin(2 * D) + 0.213618 * math.sin(2 * Mp)
           - 0.185116 * math.sin(M) - 0.114332 * math.sin(2 * F)
           + 0.058793 * math.sin(2 * D - 2 * Mp) + 0.057066 * math.sin(2 * D - M - Mp)
           + 0.053322 * math.sin(2 * D + Mp) + 0.045758 * math.sin(2 * D - M)
           - 0.040923 * math.sin(M - Mp) - 0.034720 * math.sin(D)
           - 0.030383 * math.sin(M + Mp))
    return P.norm360(lon)


def mean_rahu_tropical(t: float) -> float:
    om = 125.04452 - 1934.136261 * t + 0.0020708 * t * t + t ** 3 / 450000.0
    return P.norm360(om)


def jd_from_datetime(dt: datetime) -> float:
    return P.julian_day(dt.year, dt.month,
                        dt.day + (dt.hour + (dt.minute + dt.second / 60.0) / 60.0) / 24.0)


def sidereal_positions(jd_tt: float) -> Dict[str, float]:
    """Lahiri sidereal longitudes of all nine grahas (approximate)."""
    t = (jd_tt - P.J2000) / 36525.0
    out: Dict[str, float] = {}
    for name in ("Sun", "Mercury", "Venus", "Mars", "Jupiter", "Saturn"):
        out[name] = P.norm360(_geocentric_lon_j2000(name, t) - LAHIRI_J2000_MEAN)
    ay = P.lahiri_mean(jd_tt)
    out["Moon"] = P.norm360(_moon_tropical_mean_date(t) - ay)
    rahu = P.norm360(mean_rahu_tropical(t) - ay)
    out["Rahu"] = rahu
    out["Ketu"] = P.norm360(rahu + 180.0)
    return out


def positions_at(dt: datetime) -> Dict[str, float]:
    """Sidereal longitudes at a (UT-ish) datetime; Delta-T applied."""
    jd = jd_from_datetime(dt)
    return sidereal_positions(P.jd_tt_from_ut(jd))
