"""
Run the REAL chart pipeline (astro_service.compute_chart: houses, aspects, dasha,
numerology, kundli, yogas, deep analysis) where astropy and geopy are not installed.

Only the two things that need those packages are replaced:

  * the planetary positions come from jyotish.ephem_approx (an analytic ephemeris
    accurate to a fraction of a degree, already tested against the real engine's
    golden fixtures), instead of astropy's builtin ephemeris;
  * the birth place is looked up in a small fixed table instead of OpenStreetMap.

Everything downstream of the positions is the production code, unchanged. That is
what the report, entitlement and API tests need: the real structure of a chart, so
code written against it is exercised on what the server really returns. The
numbers are approximate, so no test here asserts an astronomical value.

Usage:
    import offline_engine
    with offline_engine.active():
        chart = astro_service.compute_chart("Test Person", "15-05-1990", "10:00 AM", "Lucknow, India")
"""
from __future__ import annotations

import contextlib
import importlib
import sys
import types
from datetime import datetime
from zoneinfo import ZoneInfo

import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import stubs  # noqa: F401,E402  (registers inert stand-ins for astropy / geopy / timezonefinder)

PLACES = {
    "lucknow": (26.8467, 80.9462, "Asia/Kolkata", "Lucknow, Uttar Pradesh, India"),
    "delhi": (28.6139, 77.2090, "Asia/Kolkata", "New Delhi, Delhi, India"),
    "mumbai": (19.0760, 72.8777, "Asia/Kolkata", "Mumbai, Maharashtra, India"),
    "varanasi": (25.3176, 82.9739, "Asia/Kolkata", "Varanasi, Uttar Pradesh, India"),
    "chennai": (13.0827, 80.2707, "Asia/Kolkata", "Chennai, Tamil Nadu, India"),
    "london": (51.5074, -0.1278, "Europe/London", "London, England, United Kingdom"),
}


class _FakeTime:
    """Just enough of astropy.time.Time for compute_chart: .jd and .tt.jd."""

    def __init__(self, value, scale="utc", format=None):
        from jyotish import ephem_approx, precision
        if isinstance(value, (int, float)):
            self.jd = float(value)
        else:
            dt = datetime.fromisoformat(str(value))
            self.jd = ephem_approx.jd_from_datetime(dt)
        self.tt = types.SimpleNamespace(jd=precision.jd_tt_from_ut(self.jd))


class _FakeLocation:
    @staticmethod
    def from_geodetic(lon=None, lat=None, height=None):
        return types.SimpleNamespace(lon=lon, lat=lat)


class _Quantity(float):
    def __mul__(self, other):
        return _Quantity(float(self))

    __rmul__ = __mul__


def _place(text: str):
    key = (text or "").split(",")[0].strip().lower()
    if key not in PLACES:
        raise ValueError(f"Place '{text}' is not in the offline table ({', '.join(sorted(PLACES))}).")
    return PLACES[key]


@contextlib.contextmanager
def active():
    import astro
    import astro_service
    import horoscope as horoscope_module
    from jyotish import ephem_approx

    saved = {
        "Time": getattr(astro_service, "Time", None),
        "EarthLocation": getattr(astro_service, "EarthLocation", None),
        "u": getattr(astro_service, "u", None),
        "find_birth_place": astro.find_birth_place,
        "calculate_planet": astro.calculate_planet,
        "calculate_ascendant": astro.calculate_ascendant,
        "h_Time": getattr(horoscope_module, "Time", None),
        "h_EarthLocation": getattr(horoscope_module, "EarthLocation", None),
        "h_u": getattr(horoscope_module, "u", None),
    }

    def find_birth_place(place):
        lat, lon, tz, resolved = _place(place)
        return lat, lon, tz, resolved

    def calculate_planet(planet, astropy_time, earth_location, ayanamsa):
        name = planet.title()
        now = ephem_approx.sidereal_positions(astropy_time.tt.jd)
        before = ephem_approx.sidereal_positions(astropy_time.tt.jd - 0.5)
        after = ephem_approx.sidereal_positions(astropy_time.tt.jd + 0.5)
        sidereal = now[name]
        motion = (after[name] - before[name] + 540.0) % 360.0 - 180.0
        sign, degree = astro.longitude_to_sign(sidereal)
        return {
            "name": name,
            "tropical": astro.normalize_degree(sidereal + ayanamsa),
            "sidereal": sidereal,
            "sign": sign,
            "degree": degree,
            "latitude": 0.0,
            "distance": 1.0,
            "ra": astro.normalize_degree(sidereal + ayanamsa),
            "declination": 0.0,
            "daily_motion": motion,
            "retrograde": motion < 0,
            "nakshatra": astro.longitude_to_nakshatra(sidereal),
        }

    def calculate_ascendant(astropy_time, latitude, longitude):
        import angles
        gmst, obliquity, _ = angles.apparent_sidereal_and_obliquity(astropy_time.jd, astropy_time.tt.jd)
        return angles.ascendant_tropical(angles.norm360(gmst + longitude), latitude, obliquity)

    astro_service.Time = _FakeTime
    astro_service.EarthLocation = _FakeLocation
    astro_service.u = types.SimpleNamespace(deg=_Quantity(1.0), m=_Quantity(1.0))
    astro.find_birth_place = find_birth_place
    astro.calculate_planet = calculate_planet
    astro.calculate_ascendant = calculate_ascendant
    horoscope_module.Time = _FakeTime
    horoscope_module.EarthLocation = _FakeLocation
    horoscope_module.u = astro_service.u
    try:
        yield astro_service
    finally:
        astro_service.Time = saved["Time"]
        astro_service.EarthLocation = saved["EarthLocation"]
        astro_service.u = saved["u"]
        astro.find_birth_place = saved["find_birth_place"]
        astro.calculate_planet = saved["calculate_planet"]
        astro.calculate_ascendant = saved["calculate_ascendant"]
        horoscope_module.Time = saved["h_Time"]
        horoscope_module.EarthLocation = saved["h_EarthLocation"]
        horoscope_module.u = saved["h_u"]


def load():
    """Import astro_service with the stand-ins in place (astropy missing)."""
    for name in ("astro", "astro_service", "horoscope"):
        if name in sys.modules:
            continue
        try:
            importlib.import_module(name)
        except Exception:
            stubs.import_with_stubs(name)
    return sys.modules["astro_service"]


def chart(name="Test Person", dob="15-05-1990", tob="10:00 AM", place="Lucknow, India"):
    service = load()
    with active():
        return service.compute_chart(name, dob, tob, place)
