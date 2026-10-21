"""Test helpers: turn harvested engine fixtures into engine-shaped and ChartLite charts."""
import os, sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fixtures_engine import FIXTURES          # noqa: E402
from jyotish import core, precision as P      # noqa: E402


def lite(f, with_time=True):
    lons = {k.capitalize(): v[1] for k, v in f["pl"].items()}
    speeds = {k.capitalize(): v[2] for k, v in f["pl"].items()}
    extra = dict(jd=f["jd"], jd_tt=f["jdt"], lat=f["lat"], lon=f["lon"], name=f["name"])
    if with_time:
        y, mo, d = P.jd_to_calendar(f["jd"])
        frac = d - int(d)
        extra["birth"] = datetime(y, mo, int(d), int(frac * 24), int((frac * 24 % 1) * 60))
    return core.make_chart(f["asc_s"], lons, speeds, **extra)


def engine_shaped(f, name="Test Person"):
    """A dict shaped like astro_service.compute_chart output (the parts the deep layer reads)."""
    c = lite(f)
    planets = {}
    for p, b in c["planets"].items():
        planets[p.lower()] = {"name": p, "sidereal": b["lon"], "daily_motion": b["speed"],
                              "retrograde": b["retro"]}
    return {
        "planets": planets,
        "ascendant": {"sidereal_longitude": f["asc_s"]},
        "birth_profile": {"name": name, "date_of_birth": "28-11-1995", "birth_time_entered": "15:10",
                          "birth_place_entered": "Bulandshahr", "julian_day": f["jd"],
                          "julian_day_tt": f["jdt"], "latitude": f["lat"], "longitude": f["lon"],
                          "local_datetime": c["birth"].isoformat()},
    }
