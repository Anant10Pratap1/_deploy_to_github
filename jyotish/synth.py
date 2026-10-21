"""
Random but astronomically plausible charts - for test data and for
centring the trait scores on a population of births.

Constraints respected: Mercury is within 28 deg of the Sun, Venus within
48 deg, Ketu is exactly opposite Rahu, nodes retrograde, outer planets
retrograde about a third of the time (Jupiter ~30%, Saturn ~36%, Mars
~9%, Mercury ~19%, Venus ~7%), Ascendant uniform.  These are the
well-known sky-geometry facts; they are NOT chart-reading assumptions.
"""

from __future__ import annotations

import random
from typing import Dict, Optional

from . import core


def random_chart(rng: Optional[random.Random] = None) -> Dict:
    r = rng or random.Random()
    sun = r.uniform(0, 360)
    lons = {
        "Sun": sun,
        "Moon": r.uniform(0, 360),
        "Mars": r.uniform(0, 360),
        "Mercury": (sun + r.uniform(-28, 28)) % 360,
        "Jupiter": r.uniform(0, 360),
        "Venus": (sun + r.uniform(-48, 48)) % 360,
        "Saturn": r.uniform(0, 360),
        "Rahu": r.uniform(0, 360),
    }
    p_retro = {"Mars": 0.09, "Mercury": 0.19, "Jupiter": 0.30, "Venus": 0.07, "Saturn": 0.36}
    speeds = {"Sun": 0.9856, "Moon": 13.17, "Mars": 0.52, "Mercury": 1.2, "Jupiter": 0.083,
              "Venus": 1.2, "Saturn": 0.033, "Rahu": -0.0529}
    retro = {}
    for p, pr in p_retro.items():
        rv = r.random() < pr
        retro[p] = rv
        speeds[p] = -abs(speeds[p]) * r.uniform(0.2, 1.0) if rv else abs(speeds[p]) * r.uniform(0.2, 1.6)
    return core.make_chart(r.uniform(0, 360), lons, speeds, retro)
