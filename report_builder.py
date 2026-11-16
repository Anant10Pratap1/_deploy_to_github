"""
Sanatan Drishti - report assembly.

Responsibilities:

1. build_facts_block(chart)
   The deterministic chart, flattened into a compact block of FACTS for
   Gemini to interpret. Gemini never produces a number; it only reads
   these.

2. build_kundli_section(chart)
   The traditional kundli - North Indian and South Indian - plus the
   house grid. Pure Python, pure SVG.

3. build_technical_section(chart)
   Every calculated value, rendered in Python so the numbers the
   customer reads are exactly the numbers the engine produced.
"""

from __future__ import annotations

from typing import Any, Dict, List


REPORT_SECTIONS = [
    "Birth Profile",
    "Lagna / Ascendant",
    "Personality",
    "Present Life",
    "Future / Destiny Themes",
    "Karma Yoga / Life Purpose",
    "Career",
    "Wealth",
    "Marriage",
    "Family",
    "Spiritual / Sanatan Guidance",
    "Cautions",
    "Strengths and Potential",
    "Dasha",
]


DISPLAY_ORDER = [
    "sun", "moon", "mercury", "venus", "mars",
    "jupiter", "saturn", "rahu", "ketu",
]


# ======================================================================
# FORMATTING HELPERS
# ======================================================================

def _num_text(numerology: Dict[str, Any], kind: str) -> str:
    """'moolank' | 'bhagyank' | 'name' -> text; never prints 'None (None)'."""
    import numerology as _n

    if kind == "moolank":
        return _n.describe(numerology.get("moolank"), numerology.get("moolank_planet"))

    key = "name_number" if kind == "name" else kind
    root_key = f"{kind}_root"
    master_key = f"{kind}_is_master"

    return _n.describe(
        numerology.get(key),
        numerology.get(f"{kind}_planet"),
        numerology.get(root_key),
        bool(numerology.get(master_key)),
    )


def _deg(value: Any, places: int = 2) -> str:
    try:
        return f"{float(value):.{places}f}°"
    except (TypeError, ValueError):
        return "n/a"


def _signed(value: Any, places: int = 4) -> str:
    try:
        return f"{float(value):+.{places}f}°"
    except (TypeError, ValueError):
        return "n/a"


def _planet_line(planet: Dict[str, Any]) -> str:
    nakshatra = planet.get("nakshatra") or {}
    horizon = planet.get("horizon") or {}

    parts = [
        f"{planet.get('name'):<8}",
        f"{_deg(planet.get('sidereal')):>9}",
        f"{planet.get('sign', '?'):<12}",
        f"{_deg(planet.get('degree')):>7}",
        f"H{planet.get('house', '?'):<3}",
        f"{nakshatra.get('name', '?')} p{nakshatra.get('pada', '?')}",
    ]

    motion = planet.get("daily_motion")

    if motion is not None:
        parts.append(
            f"{_signed(motion)}/day {planet.get('motion', 'direct')}"
        )

    if horizon:
        parts.append(
            f"alt {_deg(horizon.get('altitude_deg'), 1)} "
            f"az {_deg(horizon.get('azimuth_deg'), 1)} "
            f"({horizon.get('compass', '?')}, "
            f"{'above' if horizon.get('above_horizon') else 'below'} horizon)"
        )

    return " | ".join(parts)


# ======================================================================
# FACTS BLOCK FOR THE MODEL
# ======================================================================

def build_facts_block(chart: Dict[str, Any]) -> str:

    birth = chart["birth_profile"]
    ascendant = chart["ascendant"]
    planets = chart["planets"]
    angles = chart.get("angles", {})
    dasha = chart["dasha"]
    numerology = chart["numerology"]
    traditional = chart["traditional"]

    lines: List[str] = []

    lines.append("=== CALCULATED BIRTH DATA (astronomical) ===")
    lines.append(f"Name: {birth['name']}")
    lines.append(f"Date of birth: {birth['date_of_birth']}")
    lines.append(
        f"Time of birth: {birth['birth_time_12h']} "
        f"({birth['birth_time_24h']} local, {birth['timezone']})"
    )
    lines.append(f"Place: {birth['resolved_place']}")
    lines.append(
        f"Coordinates: {birth['latitude']}, {birth['longitude']}"
    )
    lines.append(f"UTC: {birth['utc_datetime']}")
    lines.append(f"Julian day: {birth['julian_day']}")
    lines.append(f"Lahiri ayanamsa: {_deg(chart['ayanamsa'])}")

    if angles:
        lines.append(
            f"Local sidereal time at birth: "
            f"{angles.get('local_sidereal_time_hms')}"
        )

    lines.append("")
    lines.append("=== CHART ANGLES (calculated) ===")
    lines.append(
        f"Lagna (Ascendant): {_deg(ascendant['sidereal_longitude'])} "
        f"= {ascendant['sign']} {_deg(ascendant['degree_in_sign'])}, "
        f"lord {ascendant['sign_lord']}, "
        f"nakshatra {ascendant['nakshatra']['name']} "
        f"pada {ascendant['nakshatra']['pada']}"
    )

    if angles:
        lines.append(
            f"Descendant (7th): "
            f"{_deg(angles.get('descendant_sidereal'))}"
        )
        lines.append(
            f"Midheaven / MC (10th): "
            f"{_deg(angles.get('midheaven_sidereal'))}"
        )
        lines.append(
            f"Imum Coeli / IC (4th): "
            f"{_deg(angles.get('imum_coeli_sidereal'))}"
        )

    lines.append("")
    lines.append("=== GRAHA POSITIONS (calculated) ===")
    lines.append(
        "name | sidereal long | rashi | deg in rashi | house | "
        "nakshatra+pada | daily motion | local sky position"
    )

    for key in DISPLAY_ORDER:
        if key in planets:
            lines.append(_planet_line(planets[key]))

    lines.append("")
    lines.append("=== HOUSES (whole sign from Lagna) ===")

    for house in chart["houses"]:
        lines.append(
            f"H{house['house']:<3} {house['sign']:<12} "
            f"lord {house['lord']:<8} "
            f"{', '.join(house['occupants']) or 'empty'}"
        )

    lines.append("")
    lines.append("=== ASPECTS WITHIN 6 DEGREE ORB (calculated) ===")

    if chart["aspects"]:
        for aspect in chart["aspects"]:
            lines.append(
                f"{aspect['planet1']} - {aspect['planet2']}: "
                f"{aspect['aspect']}, separation "
                f"{_deg(aspect['separation'])}, orb {_deg(aspect['orb'])}"
            )
    else:
        lines.append("None within 6 degrees.")

    drishti = chart.get("graha_drishti") or []

    if drishti:
        lines.append("")
        lines.append("=== TRADITIONAL GRAHA DRISHTI (whole sign) ===")

        for row in drishti:
            target = ", ".join(row["aspected_grahas"]) or "no graha"
            lines.append(
                f"{row['graha']} in H{row['from_house']} casts "
                f"{row['drishti']} drishti on H{row['to_house']} "
                f"({target})"
            )

    lines.append("")
    lines.append("=== VIMSHOTTARI DASHA (from the Moon) ===")
    lines.append(f"Birth nakshatra: {dasha.get('nakshatra')}")
    lines.append(f"Starting lord: {dasha.get('birth_lord')}")
    lines.append(
        f"Balance at birth: "
        f"{float(dasha.get('remaining_years', 0)):.2f} years"
    )

    current = dasha.get("current")

    if current:
        lines.append(
            f"RUNNING NOW: {current['lord']} mahadasha "
            f"({str(current['started'])[:10]} to "
            f"{str(current['ends'])[:10] if current['ends'] else 'end'})"
        )
    else:
        lines.append("RUNNING NOW: not determined.")

    lines.append("Upcoming:")

    for period in dasha.get("sequence", []):
        lines.append(
            f"  {period['lord']:<8} {float(period['years']):>5.2f} yrs "
            f"from {str(period['start'])[:10]}"
        )

    yoga_data = chart.get("yogas") or {}
    yogas_found = yoga_data.get("yogas") or []

    lines.append("")
    lines.append("=== NAMED YOGAS (calculated - only ones this chart actually forms) ===")
    if yogas_found:
        for yoga in yogas_found:
            active = " [ACTIVE THIS DASHA]" if yoga.get("active_this_dasha") else ""
            lines.append(
                f"{yoga['name']} ({yoga['category']}) - {yoga['planet']}"
                f"{active}: {yoga['meaning']}"
            )
    else:
        lines.append(
            "None of the checked classical yogas (Panch Mahapurusha, Gaja "
            "Kesari, Budhaditya, Chandra-Mangal, Lakshmi, Saraswati, "
            "Kemadruma) are formed in this chart. Do not invent one."
        )

    lines.append("")
    lines.append("=== NUMEROLOGY (calculated) ===")
    lines.append(
        f"Moolank {_num_text(numerology, 'moolank')}, "
        f"Bhagyank {_num_text(numerology, 'bhagyank')}, "
        f"Name number {_num_text(numerology, 'name')}"
    )
    lines.append(f"Dominant graha by engine score: {chart['dominant_planet']}")

    lines.append("")
    lines.append("=== TRADITIONAL NOTES FROM THE ENGINE ===")
    lines.append("(classical conventions, not scientific claims)")

    for theme in traditional["life_themes"]:
        lines.append(f"- [{theme['area']}] {theme['interpretation']}")

    guidance = traditional["spiritual_guidance"]

    lines.append(
        f"- [Devotional focus] {guidance['planet']}, "
        f"deity {guidance['deity']}, practice {guidance['practice']}"
    )

    for direction in traditional["future_framework"]:
        lines.append(f"- [Direction] {direction}")

    return "\n".join(lines)


# ======================================================================
# KUNDLI SECTION
# ======================================================================

def build_kundli_section(chart: Dict[str, Any]) -> str:

    kundli = chart.get("kundli") or {}
    ascendant = chart["ascendant"]
    birth = chart["birth_profile"]

    out: List[str] = []

    out.append("## Your Kundli")
    out.append("")
    out.append(
        f"**{birth['name']}** · {birth['date_of_birth']} · "
        f"{birth['birth_time_12h']} · {birth['resolved_place']}"
    )
    out.append("")
    out.append(
        f"**{ascendant['sign']} Lagna** at "
        f"{_deg(ascendant['degree_in_sign'])} · "
        f"Rashi chart (D-1), whole-sign houses, Lahiri ayanamsa"
    )
    out.append("")

    out.append('<div class="kundli-pair">')

    out.append('<figure>')
    out.append(kundli.get("north_indian_svg", ""))
    out.append("<figcaption>North Indian &mdash; houses fixed, rashi numbers shown</figcaption>")
    out.append("</figure>")

    out.append('<figure>')
    out.append(kundli.get("south_indian_svg", ""))
    out.append("<figcaption>South Indian &mdash; rashis fixed, La marks the Lagna</figcaption>")
    out.append("</figure>")

    out.append("</div>")
    out.append("")

    out.append(
        "_Su Sun · Mo Moon · Ma Mars · Me Mercury · "
        "Ju Jupiter · Ve Venus · Sa Saturn · Ra Rahu · "
        "Ke Ketu. A superscript ᴿ marks retrograde motion._"
    )
    out.append("")

    out.append("### Houses and their grahas")
    out.append("")
    out.append("| House | Rashi | Rashi lord | Grahas |")
    out.append("|---|---|---|---|")

    for house in chart["houses"]:
        out.append(
            f"| {house['house']} | {house['sign']} | {house['lord']} "
            f"| {', '.join(house['occupants']) or '—'} |"
        )

    return "\n".join(out)


# ======================================================================
# TECHNICAL SECTION
# ======================================================================

def build_technical_section(chart: Dict[str, Any]) -> str:

    birth = chart["birth_profile"]
    ascendant = chart["ascendant"]
    planets = chart["planets"]
    angles = chart.get("angles", {})
    dasha = chart["dasha"]
    meta = chart["meta"]

    out: List[str] = []

    out.append("## Technical Chart Data")
    out.append("")
    out.append(
        "_Computed by the Sanatan Drishti Python engine. These are "
        "astronomical measurements and the traditional Jyotish "
        "classification of those measurements._"
    )
    out.append("")

    # --- settings ----------------------------------------------------
    out.append("### Calculation settings")
    out.append("")
    out.append(f"- **Ephemeris:** {meta['engine']}")
    out.append(
        f"- **Ayanamsa:** {meta['ayanamsa_system']} — "
        f"{_deg(chart['ayanamsa'], 4)}"
    )
    out.append(f"- **House system:** {meta['house_system']}")
    out.append(f"- **Dasha system:** {meta['dasha_system']}")
    out.append(
        f"- **Birth (local):** {birth['date_of_birth']} "
        f"{birth['birth_time_12h']} ({birth['birth_time_24h']}) "
        f"{birth['timezone']}"
    )
    out.append(f"- **Birth (UTC):** {birth['utc_datetime']}")
    out.append(f"- **Julian day (UT):** {birth['julian_day']}")
    out.append(
        f"- **Location:** {birth['resolved_place']} "
        f"(lat {birth['latitude']}, lon {birth['longitude']})"
    )

    if angles:
        out.append(
            f"- **Local sidereal time:** "
            f"{angles.get('local_sidereal_time_hms')} "
            f"({_deg(angles.get('local_sidereal_time_deg'), 4)})"
        )
        out.append(
            f"- **Greenwich sidereal time:** "
            f"{angles.get('greenwich_sidereal_time_hms')}"
        )
        out.append(
            f"- **Obliquity of the ecliptic:** "
            f"{_deg(angles.get('obliquity'), 4)}"
        )

    out.append("")

    # --- angles ------------------------------------------------------
    out.append("### The four chart angles")
    out.append("")
    out.append("| Angle | Sidereal longitude | Rashi |")
    out.append("|---|---|---|")

    def _rashi_of(longitude: Any) -> str:
        try:
            from astro import SIGNS
            value = float(longitude) % 360.0
            return f"{SIGNS[int(value // 30)]} {_deg(value % 30)}"
        except Exception:
            return "—"

    rows = [
        ("Ascendant (Lagna, 1st)", ascendant["sidereal_longitude"]),
        ("Descendant (7th)", angles.get("descendant_sidereal")),
        ("Midheaven (MC, 10th)", angles.get("midheaven_sidereal")),
        ("Imum Coeli (IC, 4th)", angles.get("imum_coeli_sidereal")),
    ]

    for label, value in rows:
        if value is None:
            continue
        out.append(f"| {label} | {_deg(value, 4)} | {_rashi_of(value)} |")

    out.append("")
    out.append(
        f"- **Lagna nakshatra:** {ascendant['nakshatra']['name']}, "
        f"pada {ascendant['nakshatra']['pada']}, "
        f"lord {ascendant['nakshatra']['lord']}"
    )
    out.append(f"- **Lagna lord:** {ascendant['sign_lord']}")
    out.append("")

    # --- planets -----------------------------------------------------
    out.append("### Graha positions")
    out.append("")
    out.append(
        "| Graha | Sidereal | Rashi | Deg in rashi | House | Nakshatra | "
        "Pada | Nak. lord | Daily motion | Motion |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|---|")

    for key in DISPLAY_ORDER:

        planet = planets.get(key)

        if not planet:
            continue

        nakshatra = planet.get("nakshatra") or {}
        motion = planet.get("daily_motion")

        out.append(
            f"| {planet.get('name')} "
            f"| {_deg(planet.get('sidereal'), 4)} "
            f"| {planet.get('sign', '—')} "
            f"| {_deg(planet.get('degree'))} "
            f"| {planet.get('house', '—')} "
            f"| {nakshatra.get('name', '—')} "
            f"| {nakshatra.get('pada', '—')} "
            f"| {nakshatra.get('lord', '—')} "
            f"| {_signed(motion) + '/day' if motion is not None else 'n/a'} "
            f"| {planet.get('motion', '—')} |"
        )

    out.append("")

    # --- local sky ---------------------------------------------------
    if any(p.get("horizon") for p in planets.values()):

        out.append("### Position in the sky at the birth place")
        out.append("")
        out.append(
            "_Where each graha actually stood, seen from the birth "
            "coordinates at the birth moment. Negative altitude means it "
            "was below the horizon._"
        )
        out.append("")
        out.append(
            "| Graha | Right ascension | Declination | Hour angle | "
            "Altitude | Azimuth | Direction | |"
        )
        out.append("|---|---|---|---|---|---|---|---|")

        for key in DISPLAY_ORDER:

            planet = planets.get(key)
            horizon = (planet or {}).get("horizon")

            if not horizon:
                continue

            out.append(
                f"| {planet.get('name')} "
                f"| {_deg(planet.get('ra'), 3)} "
                f"| {_deg(planet.get('declination'), 3)} "
                f"| {horizon.get('hour_angle_hms')} "
                f"| {_deg(horizon.get('altitude_deg'))} "
                f"| {_deg(horizon.get('azimuth_deg'))} "
                f"| {horizon.get('compass')} "
                f"| {'above' if horizon.get('above_horizon') else 'below'} |"
            )

        out.append("")

    # --- houses ------------------------------------------------------
    out.append("### Houses (whole sign from Lagna)")
    out.append("")
    out.append("| House | Rashi | Rashi lord | Grahas |")
    out.append("|---|---|---|---|")

    for house in chart["houses"]:
        out.append(
            f"| {house['house']} | {house['sign']} | {house['lord']} "
            f"| {', '.join(house['occupants']) or '—'} |"
        )

    out.append("")

    # --- separations -------------------------------------------------
    matrix = chart.get("separation_matrix") or []

    if matrix:
        out.append("### Angular separations (all pairs)")
        out.append("")
        out.append("| Pair | Separation | Nearest aspect | Orb | In orb |")
        out.append("|---|---|---|---|---|")

        for row in matrix:
            out.append(
                f"| {row['planet1']} – {row['planet2']} "
                f"| {_deg(row['separation'], 3)} "
                f"| {row['nearest_aspect']} "
                f"| {_deg(row['orb'], 3)} "
                f"| {'yes' if row['within_orb'] else '—'} |"
            )

        out.append("")

    # --- drishti -----------------------------------------------------
    drishti = chart.get("graha_drishti") or []

    if drishti:
        out.append("### Traditional graha drishti")
        out.append("")
        out.append(
            "_Classical whole-sign sight. Every graha sees the 7th from "
            "itself; Mars, Jupiter and Saturn have additional drishti. "
            "Rahu and Ketu are given 5/7/9 by many parampara, which is "
            "not universally accepted._"
        )
        out.append("")
        out.append("| Graha | From house | Drishti | Onto house | Sees |")
        out.append("|---|---|---|---|---|")

        for row in drishti:
            out.append(
                f"| {row['graha']} | {row['from_house']} "
                f"| {row['drishti']} | {row['to_house']} "
                f"| {', '.join(row['aspected_grahas']) or '—'} |"
            )

        out.append("")

    # --- dasha -------------------------------------------------------
    out.append("### Vimshottari dasha")
    out.append("")
    out.append(f"- **Moon nakshatra at birth:** {dasha.get('nakshatra')}")
    out.append(f"- **Starting mahadasha lord:** {dasha.get('birth_lord')}")
    out.append(
        f"- **Balance at birth:** "
        f"{float(dasha.get('remaining_years', 0)):.2f} years"
    )

    current = dasha.get("current")

    if current:
        out.append(
            f"- **Running now:** {current['lord']} "
            f"({str(current['started'])[:10]} → "
            f"{str(current['ends'])[:10] if current['ends'] else 'end'})"
        )

    out.append("")
    out.append("| Mahadasha lord | Years | Begins |")
    out.append("|---|---|---|")

    for period in dasha.get("sequence", []):
        out.append(
            f"| {period['lord']} | {float(period['years']):.2f} "
            f"| {str(period['start'])[:10]} |"
        )

    out.append("")

    # --- named yogas (sits beside Dasha - both are chart-rule outputs)
    out.append("### Named yogas")
    out.append("")

    yoga_data = chart.get("yogas") or {}
    yogas_found = yoga_data.get("yogas") or []

    if yogas_found:
        out.append("| Yoga | Category | Planet(s) | This Dasha |")
        out.append("|---|---|---|---|")
        for yoga in yogas_found:
            active = "Yes" if yoga.get("active_this_dasha") else "—"
            out.append(
                f"| {yoga['name']} | {yoga['category']} "
                f"| {yoga['planet']} | {active} |"
            )
    else:
        out.append(
            "- None of the checked classical yogas (Panch Mahapurusha, "
            "Gaja Kesari, Budhaditya, Chandra-Mangal, Lakshmi, "
            "Saraswati, Kemadruma) are formed in this chart."
        )

    out.append("")

    # --- numerology --------------------------------------------------
    numerology = chart["numerology"]

    out.append("### Numerology")
    out.append("")
    out.append(f"- **Moolank:** {_num_text(numerology, 'moolank')}")
    out.append(f"- **Bhagyank:** {_num_text(numerology, 'bhagyank')}")
    out.append(f"- **Name number:** {_num_text(numerology, 'name')}")
    out.append("")

    out.append("---")
    out.append("")
    out.append(f"_{meta['disclaimer']}_")

    return "\n".join(out)
