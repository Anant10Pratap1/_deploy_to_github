"""
Sanatan Drishti - resilient place lookup.

Why this exists: the public Nominatim geocoder rate-limits (HTTP 429)
after a handful of quick requests, and the old code turned that into a
user-facing 502. This module wraps any geocoder callable with

  1. a persistent cache (a place that resolved once never hits the network
     again - birth places repeat constantly),
  2. exponential back-off retries on rate-limit / timeout / unavailable,
  3. an offline gazetteer of major Indian cities as a last resort, clearly
     flagged as approximate so the report can say so.

The geocoder is passed in, so this file has no third-party imports and is
unit-testable without a network.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Callable, Dict, Optional, Tuple

_LOCK = threading.RLock()
_MEM: Dict[str, Tuple[float, float, str, bool]] = {}
_RETRYABLE = ("GeocoderRateLimited", "GeocoderUnavailable", "GeocoderTimedOut",
              "GeocoderServiceError", "TimeoutError", "ConnectionError")

# (lat, lon) approximate to ~0.05 deg; all India (Asia/Kolkata).
GAZETTEER = {
    "delhi": (28.6139, 77.2090), "new delhi": (28.6139, 77.2090), "mumbai": (19.0760, 72.8777),
    "kolkata": (22.5726, 88.3639), "chennai": (13.0827, 80.2707), "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946), "hyderabad": (17.3850, 78.4867), "ahmedabad": (23.0225, 72.5714),
    "pune": (18.5204, 73.8567), "jaipur": (26.9124, 75.7873), "lucknow": (26.8467, 80.9462),
    "kanpur": (26.4499, 80.3319), "nagpur": (21.1458, 79.0882), "patna": (25.5941, 85.1376),
    "indore": (22.7196, 75.8577), "bhopal": (23.2599, 77.4126), "varanasi": (25.3176, 82.9739),
    "agra": (27.1767, 78.0081), "meerut": (28.9845, 77.7064), "bulandshahr": (28.4070, 77.8498),
    "ghaziabad": (28.6692, 77.4538), "noida": (28.5355, 77.3910), "gurgaon": (28.4595, 77.0266),
    "gurugram": (28.4595, 77.0266), "chandigarh": (30.7333, 76.7794), "amritsar": (31.6340, 74.8723),
    "ludhiana": (30.9010, 75.8573), "dehradun": (30.3165, 78.0322), "ranchi": (23.3441, 85.3096),
    "bhubaneswar": (20.2961, 85.8245), "guwahati": (26.1445, 91.7362),
    "thiruvananthapuram": (8.5241, 76.9366), "kochi": (9.9312, 76.2673), "coimbatore": (11.0168, 76.9558),
    "madurai": (9.9252, 78.1198), "visakhapatnam": (17.6868, 83.2185), "vijayawada": (16.5062, 80.6480),
    "surat": (21.1702, 72.8311), "vadodara": (22.3072, 73.1812), "rajkot": (22.3039, 70.8022),
    "jodhpur": (26.2389, 73.0243), "udaipur": (24.5854, 73.7125), "prayagraj": (25.4358, 81.8463),
    "allahabad": (25.4358, 81.8463), "gorakhpur": (26.7606, 83.3732), "aligarh": (27.8974, 78.0880),
    "moradabad": (28.8386, 78.7733), "bareilly": (28.3670, 79.4304), "haridwar": (29.9457, 78.1642),
    "ujjain": (23.1765, 75.7885), "nashik": (19.9975, 73.7898), "aurangabad": (19.8762, 75.3433),
    "raipur": (21.2514, 81.6296), "mathura": (27.4924, 77.6737), "jhansi": (25.4484, 78.5685),
    "ayodhya": (26.7922, 82.1998), "srinagar": (34.0837, 74.7973), "jammu": (32.7266, 74.8570),
    "shimla": (31.1048, 77.1734), "panaji": (15.4909, 73.8278), "mysuru": (12.2958, 76.6394),
    "mysore": (12.2958, 76.6394),
}


def _norm(place: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (place or "").lower())).strip()


def _cache_path() -> Optional[str]:
    explicit = os.environ.get("SD_GEOCACHE")
    if explicit == "0":
        return None
    if explicit:
        return explicit
    db = os.environ.get("DATABASE_PATH")
    if db:
        return os.path.join(os.path.dirname(db) or ".", "geocache.json")
    return None


def _load() -> None:
    path = _cache_path()
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for k, v in json.load(fh).items():
                    _MEM.setdefault(k, (float(v[0]), float(v[1]), str(v[2]), False))
        except (OSError, ValueError, IndexError):
            pass


def _save(key: str) -> None:
    path = _cache_path()
    if not path:
        return
    try:
        data = {}
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        lat, lon, addr, _ = _MEM[key]
        data[key] = [lat, lon, addr]
        if len(data) > 5000:                       # bounded
            for old in list(data)[: len(data) - 5000]:
                data.pop(old, None)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except (OSError, ValueError):
        pass


def _retryable(error: BaseException) -> bool:
    name = type(error).__name__
    text = str(error)
    return name in _RETRYABLE or "429" in text or "Too Many Requests" in text or "rate" in text.lower()


def locate(place: str, geocode: Callable[[str], object], attempts: int = 3,
           sleep: Callable[[float], None] = time.sleep) -> Tuple[float, float, str, bool]:
    """
    Returns (latitude, longitude, address, approximate).
    `geocode(place)` must return an object with .latitude/.longitude/.address,
    or None when nothing was found. `approximate` is True only for the
    offline gazetteer fallback.
    Raises ValueError if the place cannot be resolved at all.
    """
    key = _norm(place)
    if not key:
        raise ValueError("Place of birth is required.")
    with _LOCK:
        if not _MEM:
            _load()
        if key in _MEM:
            return _MEM[key]

    last: Optional[BaseException] = None
    for i in range(max(1, attempts)):
        try:
            loc = geocode(place)
            if loc is None:
                break                                  # a definite "not found" - do not retry
            result = (float(loc.latitude), float(loc.longitude), str(getattr(loc, "address", place)), False)
            with _LOCK:
                _MEM[key] = result
                _save(key)
            return result
        except Exception as error:                     # noqa: BLE001 - classified below
            if not _retryable(error):
                raise
            last = error
            if i < attempts - 1:
                sleep(1.5 * (2 ** i))

    # offline fallback: whole phrase, then the first comma-separated part, then any known city word
    candidates = [key, _norm(place.split(",")[0])] + key.split()
    for c in candidates:
        if c in GAZETTEER:
            lat, lon = GAZETTEER[c]
            return (lat, lon, f"{c.title()}, India (approximate - offline gazetteer)", True)
    if last is not None:
        raise ValueError("The place lookup service is busy right now. Please try again in a minute, "
                         "or enter a larger nearby city.") from last
    raise ValueError(f"Could not locate: {place}")
