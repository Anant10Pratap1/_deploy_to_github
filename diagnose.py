"""
Sanatan Drishti - stage-by-stage diagnosis.

Run this when the website spins and nothing comes back:

    python diagnose.py
    python diagnose.py "Anant" "14-03-1995" "3:10 PM" "Lucknow, India"

It walks the exact request path one stage at a time and TIMES each one,
so you can see which stage is slow or broken instead of guessing:

    1. imports              are the packages installed
    2. configuration        is the Gemini key present (never printed)
    3. runtime hardening    is astropy's IERS auto-download disabled
    4. geocoding            Nominatim - needs internet, often the culprit
    5. ephemeris            astropy planetary positions
    6. sidereal time        the step that used to hang on an IERS download
    7. full chart           the whole deterministic pipeline
    8. kundli + technical   rendering
    9. Gemini               one real call to the model
"""

from __future__ import annotations

import sys
import time
import traceback
from typing import Any, Callable


WIDTH = 68

_failures = 0


def stage(number: int, title: str, fn: Callable[[], Any]) -> Any:
    """Run one stage, time it, report it, keep going."""

    global _failures

    print(f"\n{number}. {title}")
    print("   " + "-" * (WIDTH - 3))

    started = time.perf_counter()

    try:
        result = fn()

    except Exception as error:
        elapsed = time.perf_counter() - started
        _failures += 1
        print(f"   FAILED after {elapsed:6.2f}s")
        print(f"   {type(error).__name__}: {error}")
        print()
        for line in traceback.format_exc().splitlines()[-6:]:
            print(f"   | {line}")
        return None

    elapsed = time.perf_counter() - started

    flag = "  <-- SLOW" if elapsed > 5 else ""

    print(f"   ok, {elapsed:6.2f}s{flag}")

    if isinstance(result, str) and result:
        print(f"   {result}")

    return result


def main() -> None:

    argv = sys.argv[1:]

    if len(argv) == 4:
        name, dob, tob, pob = argv
    else:
        name, dob, tob, pob = (
            "Test Person", "14-03-1995", "3:10 PM", "Lucknow, India",
        )

    print("=" * WIDTH)
    print("  SANATAN DRISHTI - DIAGNOSIS")
    print("=" * WIDTH)
    print(f"  {name} | {dob} | {tob} | {pob}")

    # ------------------------------------------------------------------

    def check_imports():
        missing = []

        for module in [
            "astropy", "numpy", "geopy", "timezonefinder",
            "fastapi", "pydantic", "dotenv",
            "langchain_core", "langchain_google_genai", "langgraph",
        ]:
            try:
                __import__(module)
            except ImportError:
                missing.append(module)

        if missing:
            raise ImportError(
                "not installed: " + ", ".join(missing)
                + "  ->  pip install -r requirements.txt"
            )

        return "all packages present"

    stage(1, "Imports", check_imports)

    # ------------------------------------------------------------------

    def check_config():
        import config

        if not config.gemini_is_configured():
            raise RuntimeError(
                "GEMINI_API_KEY not found. Put it in a .env file next "
                "to this script. (The key itself is never printed.)"
            )

        return (
            f"key present ({len(config.GEMINI_API_KEY)} chars), "
            f"model {config.GEMINI_MODEL}"
        )

    stage(2, "Configuration", check_config)

    # ------------------------------------------------------------------

    def check_runtime():
        import runtime

        applied = runtime.apply()

        from astropy.utils import iers

        if iers.conf.auto_download:
            raise RuntimeError(
                "astropy IERS auto-download is STILL ON. A request can "
                "hang for minutes waiting on it."
            )

        return f"IERS auto-download off; {applied.get('notes') or 'clean'}"

    stage(3, "Runtime hardening", check_runtime)

    # ------------------------------------------------------------------

    def check_geocoding():
        import astro

        latitude, longitude, timezone_name, resolved = (
            astro.find_birth_place(pob)
        )

        return f"{resolved} ({latitude:.4f}, {longitude:.4f}) {timezone_name}"

    stage(4, "Geocoding the birth place (needs internet)", check_geocoding)

    # ------------------------------------------------------------------

    holder = {}

    def check_ephemeris():
        import astro
        import astropy.units as u
        from astropy.time import Time
        from astropy.coordinates import EarthLocation

        birth = astro.create_birth_data(name, dob, tob, pob)

        holder["birth"] = birth

        astropy_time = Time(
            birth["utc_datetime"].replace(tzinfo=None).isoformat(),
            scale="utc",
        )

        holder["time"] = astropy_time

        location = EarthLocation.from_geodetic(
            lon=birth["longitude"] * u.deg,
            lat=birth["latitude"] * u.deg,
            height=0 * u.m,
        )

        ayanamsa = astro.calculate_lahiri_ayanamsa(float(astropy_time.tt.jd))

        sun = astro.calculate_planet("sun", astropy_time, location, ayanamsa)

        return (
            f"Sun {sun['sign']} {sun['degree']:.2f} deg, "
            f"ayanamsa {ayanamsa:.4f} deg"
        )

    stage(5, "Ephemeris (astropy planetary positions)", check_ephemeris)

    # ------------------------------------------------------------------

    def check_sidereal():
        import astropy.units as u

        astropy_time = holder.get("time")

        if astropy_time is None:
            raise RuntimeError("skipped - stage 5 did not complete")

        gst = astropy_time.sidereal_time("apparent", "greenwich")

        return f"apparent GST {float(gst.to_value(u.deg)):.4f} deg"

    stage(
        6,
        "Apparent sidereal time  (the stage that used to hang)",
        check_sidereal,
    )

    # ------------------------------------------------------------------

    def check_chart():
        import astro_service

        chart = astro_service.compute_chart(name, dob, tob, pob)

        holder["chart"] = chart

        ascendant = chart["ascendant"]

        current = (chart["dasha"].get("current") or {}).get("lord", "?")

        return (
            f"Lagna {ascendant['sign']} "
            f"{ascendant['degree_in_sign']:.2f} deg, "
            f"Moon {chart['planets']['moon']['sign']}, "
            f"mahadasha {current}"
        )

    stage(7, "Full deterministic chart", check_chart)

    # ------------------------------------------------------------------

    def check_rendering():
        import report_builder

        chart = holder.get("chart")

        if chart is None:
            raise RuntimeError("skipped - stage 7 did not complete")

        kundli = report_builder.build_kundli_section(chart)
        technical = report_builder.build_technical_section(chart)
        facts = report_builder.build_facts_block(chart)

        return (
            f"kundli {len(kundli)} chars, "
            f"technical {len(technical)} chars, "
            f"facts {len(facts)} chars"
        )

    stage(8, "Kundli and technical rendering", check_rendering)

    # ------------------------------------------------------------------

    def check_gemini():
        import llm_provider

        llm = llm_provider.get_llm()

        response = llm.invoke(
            "Reply with exactly: OK"
        )

        text = response.content

        if isinstance(text, list):
            text = " ".join(
                item.get("text", "") for item in text
                if isinstance(item, dict)
            )

        return f"model replied: {str(text).strip()[:60]}"

    stage(9, "Gemini (one real API call)", check_gemini)

    # ------------------------------------------------------------------

    print()
    print("=" * WIDTH)

    if _failures:
        print(f"  {_failures} stage(s) failed - the first failure above is")
        print("  the reason the website returns nothing.")
    else:
        print("  All stages passed. The report path is healthy.")
        print("  If the page still hangs, it is the browser or the port:")
        print("    - is uvicorn still running in the terminal?")
        print("    - open http://127.0.0.1:8000/api/health in a tab")
        print("    - check the browser console (F12) for a network error")

    print("=" * WIDTH)

    sys.exit(1 if _failures else 0)


if __name__ == "__main__":
    main()
