"""
Public, no-account endpoints for the landing page (decision of 20 Nov 2026: "calculations
free, written reports a taste").

  GET  /api/public/sky      where the grahas are right now, with the method and the instant
  POST /api/public/kundli   a calculated Kundli (charts, planets, houses) from birth details

Both are pure calculation: no language model, no database, nothing stored. They return the
same numbers the signed-in chart returns, from the same engine (astro_service), so the
landing page never shows a value the product would not stand behind.

Abuse limits: the sky is cached for SKY_CACHE_SECONDS per observer and limited per visitor;
a custom observer is rounded to 0.01 degree so a script cannot defeat the cache. The public
Kundli is limited per visitor per hour (it geocodes and runs the full pipeline). A signed-in
account's saved charts, previews and written reports stay behind /api/reports/*.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

import deps
import plans

logger = logging.getLogger("sanatan_drishti.public")

router = APIRouter(tags=["public"])

SKY_CACHE_SECONDS = 60
limit_sky = deps.rate_limit("sky", 60, 60)                 # a page polls once a minute; room to spare
limit_public_kundli = deps.rate_limit("public_kundli", 10, 3600)

_sky_cache: Dict[Tuple[float, float], Tuple[float, Dict[str, Any]]] = {}
_sky_lock = threading.Lock()


def _engine():
    try:
        import astro_service
        return astro_service
    except Exception as error:                              # astropy missing or broken
        logger.error("engine unavailable for public route: %s", error)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The chart engine is temporarily unavailable. Please try again shortly.")


@router.get("/api/public/sky", dependencies=[Depends(limit_sky)])
def sky_now(lat: Optional[float] = Query(None, ge=-66, le=66),
            lon: Optional[float] = Query(None, ge=-180, le=180)) -> Dict[str, Any]:
    """The sidereal positions of the nine grahas, the Lagna and the Panchang at this minute."""

    engine = _engine()
    if (lat is None) != (lon is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give both lat and lon, or neither.")
    key = (round(lat, 2), round(lon, 2)) if lat is not None else (None, None)

    now = time.time()
    with _sky_lock:
        hit = _sky_cache.get(key)
        if hit and now - hit[0] < SKY_CACHE_SECONDS:
            return hit[1]

    try:
        data = engine.compute_sky(latitude=key[0], longitude=key[1])
    except engine.ChartError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error))
    data["cache_seconds"] = SKY_CACHE_SECONDS

    with _sky_lock:
        if len(_sky_cache) > 500:                            # bounded: oldest half goes
            for k, _ in sorted(_sky_cache.items(), key=lambda kv: kv[1][0])[:250]:
                _sky_cache.pop(k, None)
        _sky_cache[key] = (now, data)
    return data


def _default_key():
    return (None, None)


_warming = threading.Lock()


def warm_sky() -> bool:
    """
    Keep the default sky fresh in the background (called from /api/health, which the host and
    the keep-warm job hit every few seconds/minutes), so a visitor never waits for the first
    astropy run after a restart. At most one refresh at a time; never raises.
    """
    with _sky_lock:
        hit = _sky_cache.get(_default_key())
        if hit and time.time() - hit[0] < SKY_CACHE_SECONDS - 10:
            return False
    if not _warming.acquire(blocking=False):
        return False

    def run():
        try:
            import astro_service
            data = astro_service.compute_sky()
            data["cache_seconds"] = SKY_CACHE_SECONDS
            with _sky_lock:
                _sky_cache[_default_key()] = (time.time(), data)
        except Exception as error:                           # a warm-up must never hurt the health check
            logger.warning("sky warm-up failed: %s", error)
        finally:
            _warming.release()

    threading.Thread(target=run, name="sky-warm", daemon=True).start()
    return True


# ---------------- daily timings (Rahu Kaal, Choghadiya, Hora, Abhijit) ----------------

limit_panchang = deps.rate_limit("panchang", 60, 60)
_timing_cache: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
DEFAULT_TZ = "Asia/Kolkata"


def _time_zone_for(lat: float, lon: float) -> str:
    try:
        from timezonefinder import TimezoneFinder
        name = TimezoneFinder().timezone_at(lng=lon, lat=lat)
        if name:
            return name
    except Exception as error:
        logger.warning("time zone lookup failed: %s", error)
    raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The time zone for that place could not be found.")


@router.get("/api/public/panchang", dependencies=[Depends(limit_panchang)])
def panchang_today(lat: Optional[float] = Query(None, ge=-66, le=66),
                   lon: Optional[float] = Query(None, ge=-180, le=180)) -> Dict[str, Any]:
    """Today's sunrise, sunset, Rahu Kaal, Yamaganda, Gulika, Abhijit and Brahma muhurta, the
    Choghadiya and Hora tables, the period running now, and the day's usual good windows."""
    from datetime import datetime as _dt, timezone as _tz
    from zoneinfo import ZoneInfo
    import muhurta
    import astro_service

    if (lat is None) != (lon is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give both lat and lon, or neither.")
    if lat is None:
        obs = astro_service.SKY_DEFAULT_OBSERVER
        lat, lon, name, tz_name = obs["latitude"], obs["longitude"], obs["name"], DEFAULT_TZ
    else:
        lat, lon = round(lat, 2), round(lon, 2)
        name, tz_name = f"{lat:.2f}, {lon:.2f}", _time_zone_for(lat, lon)

    now = _dt.now(_tz.utc)
    local = now.astimezone(ZoneInfo(tz_name))
    day = local.date()
    try:
        # Before today's sunrise the Vedic day is still yesterday's.
        if now < muhurta.sun_times(day, lat, lon)["sunrise"]:
            from datetime import timedelta as _td
            day = day - _td(days=1)
        key = (lat, lon, day.isoformat())
        with _sky_lock:
            hit = _timing_cache.get(key)
        if hit:
            data = dict(hit[1])
        else:
            data = muhurta.day_timings(day, lat, lon, tz_name)
            data["good_windows"] = muhurta.good_windows(data)
            with _sky_lock:
                if len(_timing_cache) > 500:
                    _timing_cache.clear()
                _timing_cache[key] = (time.time(), data)
            data = dict(data)
    except muhurta.TimingError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error))
    data["observer"] = {"name": name, "latitude": lat, "longitude": lon}
    data["now"] = muhurta.current(data, now.astimezone(ZoneInfo(tz_name)))
    data["computed_at"] = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return data


@router.get("/api/public/rashifal", dependencies=[Depends(limit_sky)])
def rashifal_today() -> Dict[str, Any]:
    """Today's Gochara for all 12 Moon signs, from the (cached) live sky. Calculation only."""
    import rashifal
    sky = sky_now(lat=None, lon=None)
    return rashifal.all_signs(sky)


@router.get("/api/public/catalog")
def public_catalog() -> Dict[str, Any]:
    """The report library and the plans, as sold: names, what each contains, free or premium,
    and the server's prices. The landing page lists exactly this, so it cannot drift."""
    import catalog
    reports = [{"id": r.id, "name": r.name, "category": r.category, "access": r.access,
                "description": r.description, "icon": r.icon, "visible_limit": r.visible_limit}
               for r in catalog.REPORTS]
    return {"reports": reports,
            "free": {"reports": catalog.FREE_REPORT_ALLOWANCE,
                     "period": "account" if catalog.FREE_REPORT_PERIOD == "life" else "day",
                     "kundli": catalog.FREE_KUNDLI_LIMIT, "matchmaking": catalog.FREE_MATCHMAKING_LIMIT,
                     "visible_details": catalog.FREE_DETAIL_LIMIT},
            "plans": [{"id": p.id, "name": p.name, "price_inr": p.price_inr, "months": p.months}
                      for p in catalog.subscription_plans()]}


class PublicBirth(BaseModel):
    name: str = Field("", max_length=120)
    date_of_birth: str = Field(..., min_length=6, max_length=20, description="DD-MM-YYYY or YYYY-MM-DD")
    birth_time: str = Field(..., min_length=3, max_length=20, description='"3:10 PM" or "15:10"')
    birth_place: str = Field(..., min_length=2, max_length=200)


@router.post("/api/public/kundli", dependencies=[Depends(deps.limit_engine), Depends(limit_public_kundli)])
def public_kundli(details: PublicBirth) -> Dict[str, Any]:
    """
    The calculated Kundli a visitor may see without an account: the chart, the planets
    (sign, degree, house, nakshatra, retrograde), the houses, the Lagna, and how it was
    computed (place, time zone, UTC). The same subset a free account's chart contains;
    dasha, yogas, numerology and written readings are not part of it.
    """

    engine = _engine()
    try:
        chart = engine.compute_chart(details.name.strip() or "Visitor", details.date_of_birth,
                                     details.birth_time, details.birth_place)
    except engine.ChartError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error))
    result = {key: chart[key] for key in plans.GUEST_CHART_KEYS if key in chart}
    moon = (chart.get("planets") or {}).get("moon") or {}
    result["moon"] = {"rashi": moon.get("sign"), "nakshatra": (moon.get("nakshatra") or {}).get("name"),
                      "pada": (moon.get("nakshatra") or {}).get("pada")}
    result["access"] = {"kind": "public",
                        "more": "Create a free account to save this chart and read 3 complete reports."}
    return result
