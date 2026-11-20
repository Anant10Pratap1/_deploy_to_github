"""
Sanatan Drishti - daily timings: sunrise and sunset, Rahu Kaal, Yamaganda, Gulika Kaal,
Abhijit and Brahma muhurta, the day and night Choghadiya and the 24 Horas.

Pure Python (no astropy), so it is fast and unit-testable anywhere.

Sunrise and sunset
------------------
NOAA's solar position equations (Meeus, Astronomical Algorithms ch. 25, as used in the NOAA
solar calculator): apparent solar longitude, obliquity with nutation, declination and the
equation of time, iterated twice at the event time. An event is the moment the Sun's UPPER
LIMB touches the horizon with standard refraction (altitude -0.833 deg), the convention of
most published panchangs and almanacs. Accuracy is about one minute away from the polar
circles; beyond them the Sun may not rise or set and the timings are not defined.

The Vedic day
-------------
A panchang day runs from sunrise to the next sunrise, and its weekday (vara) is the civil
weekday of that sunrise. The daytime (sunrise -> sunset) and the night (sunset -> next
sunrise) are divided separately:

  * Rahu Kaal, Yamaganda, Gulika: one eighth of the daytime each; which eighth depends on
    the weekday (classical table below).
  * Choghadiya: 8 equal parts of the day and 8 of the night, named in fixed cycles that start
    from the weekday.
  * Hora: 12 equal parts of the day and 12 of the night; the first hora belongs to the lord of
    the weekday, the rest follow the Chaldean order (Saturn, Jupiter, Mars, Sun, Venus,
    Mercury, Moon).
  * Muhurta: 1/15 of the day or night. Abhijit is the 8th day muhurta (around local noon);
    Brahma muhurta is the 14th muhurta of the day's night, ending one muhurta before the next sunrise.

These are traditional conventions applied to astronomical times, not claims about causation.
"""

from __future__ import annotations

import math
from datetime import date as date_type, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

SUNRISE_ALTITUDE = -0.833          # degrees: upper limb, standard refraction

WEEKDAYS = ["Somavara", "Mangalavara", "Budhavara", "Guruvara", "Shukravara", "Shanivara", "Ravivara"]
WEEKDAY_LORD = ["Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Sun"]   # Python weekday() order

# Which eighth of the daytime (1..8), by Python weekday (Mon=0 .. Sun=6).
RAHU_KAAL_PART = [2, 7, 5, 6, 4, 3, 8]
YAMAGANDA_PART = [4, 3, 2, 1, 7, 6, 5]
GULIKA_PART = [6, 5, 4, 3, 2, 1, 7]

# Choghadiya: (name, nature). Day and night use different cycles.
CHOGHADIYA_NATURE = {"Amrit": "best", "Shubh": "good", "Labh": "good", "Chal": "neutral",
                     "Udveg": "inauspicious", "Kaal": "inauspicious", "Rog": "inauspicious"}
DAY_CYCLE = ["Udveg", "Chal", "Labh", "Amrit", "Kaal", "Shubh", "Rog"]
NIGHT_CYCLE = ["Shubh", "Amrit", "Chal", "Rog", "Kaal", "Labh", "Udveg"]
DAY_FIRST = ["Amrit", "Rog", "Labh", "Shubh", "Chal", "Kaal", "Udveg"]       # Mon..Sun
NIGHT_FIRST = ["Chal", "Kaal", "Udveg", "Amrit", "Rog", "Labh", "Shubh"]     # Mon..Sun

CHALDEAN = ["Saturn", "Jupiter", "Mars", "Sun", "Venus", "Mercury", "Moon"]


class TimingError(ValueError):
    """The Sun does not rise or set on that date at that latitude, or the input is invalid."""


# ----------------------------------------------------------------------
# Sunrise and sunset
# ----------------------------------------------------------------------

def _jd(when: datetime) -> float:
    return when.timestamp() / 86400.0 + 2440587.5


def _sun(jd: float):
    """(declination degrees, equation of time minutes) for a Julian Day (UT)."""
    t = (jd - 2451545.0) / 36525.0
    l0 = (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360.0
    m = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    mr = math.radians(m)
    c = (math.sin(mr) * (1.914602 - t * (0.004817 + 0.000014 * t))
         + math.sin(2 * mr) * (0.019993 - 0.000101 * t) + math.sin(3 * mr) * 0.000289)
    omega = math.radians(125.04 - 1934.136 * t)
    lam = math.radians(l0 + c - 0.00569 - 0.00478 * math.sin(omega))
    eps0 = 23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60.0) / 60.0
    eps = math.radians(eps0 + 0.00256 * math.cos(omega))
    decl = math.degrees(math.asin(math.sin(eps) * math.sin(lam)))
    y = math.tan(eps / 2) ** 2
    l0r = math.radians(l0)
    eot = 4 * math.degrees(y * math.sin(2 * l0r) - 2 * e * math.sin(mr)
                           + 4 * e * y * math.sin(mr) * math.cos(2 * l0r)
                           - 0.5 * y * y * math.sin(4 * l0r) - 1.25 * e * e * math.sin(2 * mr))
    return decl, eot


def _event(day: date_type, lat: float, lon: float, rising: bool) -> datetime:
    """Sunrise (rising) or sunset on the civil date `day` at this place, as a UTC datetime."""
    # Start from local solar noon of that date, then refine at the event time.
    guess = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc) - timedelta(hours=lon / 15.0)
    for _ in range(3):
        decl, eot = _sun(_jd(guess))
        latr, declr = math.radians(lat), math.radians(decl)
        cos_ha = ((math.sin(math.radians(SUNRISE_ALTITUDE)) - math.sin(latr) * math.sin(declr))
                  / (math.cos(latr) * math.cos(declr)))
        if cos_ha < -1 or cos_ha > 1:
            raise TimingError("The Sun does not rise or set on that date at this latitude.")
        ha = math.degrees(math.acos(cos_ha))
        noon_min = 720.0 - 4.0 * lon - eot
        minutes = noon_min - 4.0 * ha if rising else noon_min + 4.0 * ha
        base = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        guess = base + timedelta(minutes=minutes)
    return guess.replace(microsecond=0)


def sun_times(day: date_type, lat: float, lon: float) -> Dict[str, datetime]:
    """UTC sunrise and sunset for the place's local date `day` (lon east positive)."""
    rise = _event(day, lat, lon, True)
    sset = _event(day, lat, lon, False)
    return {"sunrise": rise, "sunset": sset}


# ----------------------------------------------------------------------
# The day's divisions
# ----------------------------------------------------------------------

def _span(start: datetime, end: datetime, tz: ZoneInfo) -> Dict[str, str]:
    return {"start": start.astimezone(tz).isoformat(timespec="minutes"),
            "end": end.astimezone(tz).isoformat(timespec="minutes")}


def _parts(start: datetime, end: datetime, n: int) -> List[datetime]:
    step = (end - start) / n
    return [start + step * i for i in range(n + 1)]


def day_timings(day: date_type, lat: float, lon: float, tz_name: str,
                now: Optional[datetime] = None) -> Dict[str, Any]:
    """Every timing of the Vedic day that begins at sunrise on the local date `day`."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise TimingError("Latitude or longitude out of range.")
    tz = ZoneInfo(tz_name)
    today = sun_times(day, lat, lon)
    tomorrow = sun_times(day + timedelta(days=1), lat, lon)
    rise, sset, next_rise = today["sunrise"], today["sunset"], tomorrow["sunrise"]
    wd = rise.astimezone(tz).weekday()

    day_eighths = _parts(rise, sset, 8)

    def eighth(part: int) -> Dict[str, str]:
        return _span(day_eighths[part - 1], day_eighths[part], tz)

    day_muhurtas = _parts(rise, sset, 15)
    night = next_rise - sset
    # Brahma muhurta of this Vedic day: the 14th muhurta of its night, i.e. the one that ends
    # one night-muhurta before the NEXT sunrise (the upcoming one, not this morning's).
    night_muhurta = night / 15
    brahma = _span(next_rise - 2 * night_muhurta, next_rise - night_muhurta, tz)

    def chog(start, end, first, cycle):
        bounds = _parts(start, end, 8)
        i0 = cycle.index(first)
        out = []
        for i in range(8):
            name = cycle[(i0 + i) % 7]
            out.append(dict(_span(bounds[i], bounds[i + 1], tz), name=name, nature=CHOGHADIYA_NATURE[name]))
        return out

    day_chog = chog(rise, sset, DAY_FIRST[wd], DAY_CYCLE)
    night_chog = chog(sset, next_rise, NIGHT_FIRST[wd], NIGHT_CYCLE)

    horas = []
    first = CHALDEAN.index(WEEKDAY_LORD[wd])
    day_h, night_h = _parts(rise, sset, 12), _parts(sset, next_rise, 12)
    for i in range(24):
        a, b = (day_h[i], day_h[i + 1]) if i < 12 else (night_h[i - 12], night_h[i - 11])
        horas.append(dict(_span(a, b, tz), lord=CHALDEAN[(first + i) % 7], part="day" if i < 12 else "night"))

    abhijit = _span(day_muhurtas[7], day_muhurtas[8], tz)
    out: Dict[str, Any] = {
        "date": day.isoformat(),
        "time_zone": tz_name,
        "vara": WEEKDAYS[wd], "vara_lord": WEEKDAY_LORD[wd],
        "sunrise": rise.astimezone(tz).isoformat(timespec="minutes"),
        "sunset": sset.astimezone(tz).isoformat(timespec="minutes"),
        "next_sunrise": next_rise.astimezone(tz).isoformat(timespec="minutes"),
        "day_length_minutes": round((sset - rise).total_seconds() / 60),
        "night_length_minutes": round(night.total_seconds() / 60),
        "rahu_kaal": eighth(RAHU_KAAL_PART[wd]),
        "yamaganda": eighth(YAMAGANDA_PART[wd]),
        "gulika_kaal": eighth(GULIKA_PART[wd]),
        "abhijit_muhurta": dict(abhijit, note=("Traditionally not used on Budhavara (Wednesday)."
                                               if wd == 2 else "")),
        "brahma_muhurta": brahma,
        "choghadiya": {"day": day_chog, "night": night_chog},
        "hora": horas,
        "method": {
            "sunrise": "NOAA solar equations; upper limb on the horizon with standard refraction (-0.833 deg)",
            "day": "Day = sunrise to sunset, night = sunset to the next sunrise, vara = weekday of sunrise",
            "divisions": "Rahu Kaal, Yamaganda, Gulika = 1/8 of the day by weekday; Choghadiya = 1/8 of day or "
                         "night; Hora = 1/12; muhurta = 1/15",
        },
    }
    if now is not None:
        out["now"] = current(out, now)
    return out


def current(timings: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    """Which choghadiya and hora `now` falls in, and whether Rahu Kaal is running."""
    def inside(span):
        return datetime.fromisoformat(span["start"]) <= now < datetime.fromisoformat(span["end"])

    chog = next((c for c in timings["choghadiya"]["day"] + timings["choghadiya"]["night"] if inside(c)), None)
    hora = next((h for h in timings["hora"] if inside(h)), None)
    return {"choghadiya": chog, "hora": hora, "rahu_kaal_now": inside(timings["rahu_kaal"])}


def good_windows(timings: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Daytime windows usually chosen for starting something: the Amrit, Shubh and Labh
    choghadiyas and Abhijit, with any overlap with Rahu Kaal, Yamaganda or Gulika removed.
    A general daily guide - event-specific muhurta (marriage, griha pravesh) needs the
    nakshatra, tithi and lagna rules as well, and is not claimed here.
    """
    bad = [timings[k] for k in ("rahu_kaal", "yamaganda", "gulika_kaal")]
    cands = [dict(c, source=c["name"] + " choghadiya") for c in timings["choghadiya"]["day"]
             if c["nature"] in ("best", "good")]
    if not timings["abhijit_muhurta"]["note"]:
        cands.append(dict(timings["abhijit_muhurta"], source="Abhijit muhurta"))
    windows = []
    for c in cands:
        pieces = [(datetime.fromisoformat(c["start"]), datetime.fromisoformat(c["end"]))]
        for b in bad:
            bs, be = datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"])
            nxt = []
            for s, e in pieces:
                if be <= s or bs >= e:
                    nxt.append((s, e))
                    continue
                if s < bs:
                    nxt.append((s, bs))
                if be < e:
                    nxt.append((be, e))
            pieces = nxt
        for s, e in pieces:
            if (e - s).total_seconds() >= 15 * 60:
                windows.append({"start": s.isoformat(timespec="minutes"), "end": e.isoformat(timespec="minutes"),
                                "source": c["source"]})
    windows.sort(key=lambda w: w["start"])
    return windows
