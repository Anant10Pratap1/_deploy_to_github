"""
Sanatan Drishti - runtime hardening.

Import this BEFORE astro.py anywhere that runs a real request.

Why this file exists
--------------------
Two things in the calculation path reach out to the internet in the
middle of a request and can hang it for minutes:

1. astropy's IERS tables.
   `astropy_time.sidereal_time("apparent", "greenwich")` - used by
   astro.calculate_ascendant() - wants Earth-orientation data. On first
   use astropy tries to DOWNLOAD a fresh IERS Bulletin A. If that
   download is slow, firewalled or the server is down, the HTTP request
   blocks with no error, which looks exactly like "I filled the form and
   nothing comes back".

   We turn auto-download off and use the table bundled with astropy.
   The cost is sub-arcsecond accuracy on the ascendant - far below the
   precision a birth time is ever known to.

2. Nominatim geocoding.
   astro.find_birth_place() already passes timeout=20, but geopy's
   global default is applied in a few other paths, so it is pinned here
   too.
"""

from __future__ import annotations

import logging


logger = logging.getLogger("sanatan_drishti.runtime")

_applied = False


def apply() -> dict:
    """Idempotent. Returns a small report of what was applied."""

    global _applied

    result = {
        "iers_auto_download": None,
        "geopy_timeout": None,
        "notes": [],
    }

    if _applied:
        result["notes"].append("already applied")
        return result

    # ------------------------------------------------------------------
    # 1. astropy IERS: never block a web request on a download
    # ------------------------------------------------------------------

    try:
        from astropy.utils import iers

        iers.conf.auto_download = False

        # Do not raise just because the bundled table is older than the
        # birth date / today. Accuracy impact is negligible here.
        iers.conf.auto_max_age = None

        # Some astropy versions also consult this during transforms.
        try:
            iers.conf.iers_degraded_accuracy = "ignore"
        except Exception:
            pass

        result["iers_auto_download"] = False

    except Exception as error:
        result["notes"].append(f"iers config skipped: {error}")

    # ------------------------------------------------------------------
    # 2. geopy global timeout
    # ------------------------------------------------------------------

    try:
        from geopy.geocoders import options

        options.default_timeout = 20
        options.default_user_agent = "sanatan_drishti/2.1"

        result["geopy_timeout"] = 20

    except Exception as error:
        result["notes"].append(f"geopy config skipped: {error}")

    _applied = True

    return result
