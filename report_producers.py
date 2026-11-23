"""
Sanatan Drishti - what each catalog report produces (pre-Stage-5, Modules 3-6 and 15).

Every producer takes the request's inputs and returns one uniform, JSON-safe result:

    {"title", "subtitle", "basis", "blocks": [...], "chart_id"}

where each block is one of
    {"type": "kv",       "heading", "rows": [[label, value], ...]}
    {"type": "table",    "heading", "columns": [...], "rows": [[...], ...]}
    {"type": "list",     "heading", "items": [{"title", "text"}], "locked_count": n}
    {"type": "text",     "heading", "text"}
    {"type": "markdown", "heading", "markdown"}
    {"type": "svg",      "heading", "svg"}           (server-drawn Kundli diagrams only)

Every number comes from the calculation engine (astro_service.compute_chart, horoscope,
guna_milan, jyotish.*). The language model is used only where a report is defined as a
written reading (the horoscopes and the complete life reading), and only to interpret the
calculated facts it is given.

validate(report_id, result) returns the list of problems (empty = valid). A result with any
problem is not delivered and spends no allowance (entitlements.run).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

import catalog

SIGN_NAMES = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra", "Scorpio",
              "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
PLANET_ORDER = ["sun", "moon", "mars", "mercury", "jupiter", "venus", "saturn", "rahu", "ketu"]

# Panchang names (traditional, fixed lists).
TITHIS = ["Pratipada", "Dwitiya", "Tritiya", "Chaturthi", "Panchami", "Shashthi", "Saptami",
          "Ashtami", "Navami", "Dashami", "Ekadashi", "Dwadashi", "Trayodashi", "Chaturdashi"]
NITYA_YOGAS = ["Vishkambha", "Priti", "Ayushman", "Saubhagya", "Shobhana", "Atiganda", "Sukarma",
               "Dhriti", "Shula", "Ganda", "Vriddhi", "Dhruva", "Vyaghata", "Harshana", "Vajra",
               "Siddhi", "Vyatipata", "Variyana", "Parigha", "Shiva", "Siddha", "Sadhya", "Shubha",
               "Shukla", "Brahma", "Indra", "Vaidhriti"]
MOVABLE_KARANAS = ["Bava", "Balava", "Kaulava", "Taitila", "Gara", "Vanija", "Vishti"]
NAKSHATRAS = ["Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra", "Punarvasu", "Pushya",
              "Ashlesha", "Magha", "Purva Phalguni", "Uttara Phalguni", "Hasta", "Chitra", "Swati",
              "Vishakha", "Anuradha", "Jyeshtha", "Mula", "Purva Ashadha", "Uttara Ashadha", "Shravana",
              "Dhanishta", "Shatabhisha", "Purva Bhadrapada", "Uttara Bhadrapada", "Revati"]
VARAS = ["Somavara (Monday)", "Mangalavara (Tuesday)", "Budhavara (Wednesday)", "Guruvara (Thursday)",
         "Shukravara (Friday)", "Shanivara (Saturday)", "Ravivara (Sunday)"]

# Divisional charts in the order a reader meets them: D1, D9 and D10 first.
VARGA_ORDER = [1, 9, 10, 2, 3, 4, 7, 12, 16, 20, 24, 27, 30, 40, 45, 60]


class InputInvalid(Exception):
    """The inputs are not usable. `public` is safe to show."""

    def __init__(self, public: str):
        super().__init__(public)
        self.public = public


# ----------------------------------------------------------------------
# Inputs
# ----------------------------------------------------------------------

def _text(value: Any, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def birth_from(raw: Any, prefix: str = "") -> Dict[str, str]:
    """{"name", "date_of_birth", "birth_time", "birth_place"} or InputInvalid."""
    raw = raw if isinstance(raw, dict) else {}
    birth = {
        "name": _text(raw.get(prefix + "name"), 60),
        "date_of_birth": _text(raw.get(prefix + "date_of_birth"), 20),
        "birth_time": _text(raw.get(prefix + "birth_time"), 20),
        "birth_place": _text(raw.get(prefix + "birth_place"), 120),
    }
    missing = [label for key, label in (("name", "Name"), ("date_of_birth", "Date of birth"),
                                        ("birth_time", "Birth time"), ("birth_place", "Place of birth"))
               if not birth[key]]
    if missing:
        who = "the second person's " if prefix else ""
        raise InputInvalid(f"Please enter {who}{', '.join(missing).lower()}.")
    return birth


def _language(raw: Dict[str, Any]) -> str:
    value = raw.get("language") if isinstance(raw, dict) else None
    return value if isinstance(value, str) and len(value) <= 8 else "en"


def _chart(birth: Dict[str, str]) -> Dict[str, Any]:
    import astro_service
    try:
        return astro_service.compute_chart(birth["name"], birth["date_of_birth"], birth["birth_time"],
                                           birth["birth_place"])
    except astro_service.ChartError as error:
        raise InputInvalid(str(error)) from None


def _deg(value: Any) -> str:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "-"
    d = int(value)
    m = int(round((value - d) * 60))
    if m == 60:
        d, m = d + 1, 0
    return f"{d}°{m:02d}′"


def _section(chart: Dict[str, Any], section_id: str) -> Optional[Dict[str, Any]]:
    for section in (chart.get("deep") or {}).get("sections") or []:
        if section.get("id") == section_id:
            return section
    return None


def _result(title: str, subtitle: str, blocks: List[Dict[str, Any]], basis: str,
            chart: Optional[Dict[str, Any]] = None, **extra) -> Dict[str, Any]:
    out = {"title": title, "subtitle": subtitle, "basis": basis, "blocks": blocks,
           "chart_id": (chart or {}).get("chart_id"),
           "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    out.update(extra)
    return out


def _who(chart: Dict[str, Any]) -> str:
    bp = chart.get("birth_profile") or {}
    return f"{bp.get('name', '')} · {bp.get('date_of_birth', '')} {bp.get('birth_time', '')} · {bp.get('resolved_place') or bp.get('birth_place_entered', '')}"


# ----------------------------------------------------------------------
# Free reports
# ----------------------------------------------------------------------

def horoscope(inputs: Dict[str, Any], period: str = "daily") -> Dict[str, Any]:
    """A written horoscope from the calculated transits. Raises the model's error when no model
    could write it (the caller then spends nothing)."""
    import horoscope_service
    import astro_service
    birth = birth_from(inputs)
    try:
        out = horoscope_service.generate_horoscope(birth["name"], birth["date_of_birth"], birth["birth_time"],
                                                   birth["birth_place"], period=period,
                                                   language=_language(inputs))
    except astro_service.ChartError as error:
        raise InputInvalid(str(error)) from None
    chart = out.get("chart") or {}
    data = out.get("horoscope") or {}
    titles = {"daily": "Daily Horoscope", "monthly": "Monthly Horoscope", "yearly": "Yearly Horoscope"}
    blocks: List[Dict[str, Any]] = [
        {"type": "markdown", "heading": "Your reading", "markdown": out.get("horoscope_markdown") or ""},
    ]
    transits = data.get("focus_transits") or data.get("transits") or {}
    if isinstance(transits, dict) and transits:
        rows = []
        for planet, t in transits.items():
            if isinstance(t, dict):
                fav = t.get("favorable", t.get("favourable"))
                rows.append([str(planet).title(), t.get("sign", "-"), str(t.get("house_from_moon", "-")),
                             "Favourable" if fav else "Challenging" if fav is False else "-"])
        if rows:
            blocks.append({"type": "table", "heading": "Transits used (calculated)",
                           "columns": ["Planet", "Sign", "House from Moon", "Traditional verdict"],
                           "rows": rows})
    return _result(titles.get(period, "Horoscope"), _who(chart) if chart else birth["name"], blocks,
                   "calculated transits, written by the language model", chart,
                   model=out.get("model"), period=period, usage=out.get("usage"))


def strength(inputs: Dict[str, Any]) -> Dict[str, Any]:
    """Natal planetary strength (jyotish.strength - a documented, simplified Shadbala-style score,
    NOT a full classical Shadbala) combined with today's transits from the Moon."""
    import horoscope as horoscope_module
    from jyotish import core, strength as strength_module
    birth = birth_from(inputs)
    chart = _chart(birth)
    natal = strength_module.all_strengths(core.from_engine_chart(chart))
    gochara = horoscope_module.compute_gochara(chart)
    transits = gochara.get("transits") or {}

    rows, scored = [], []
    for key in PLANET_ORDER:
        name = key.title()
        n = natal.get(name)
        if not n:
            continue
        t = transits.get(key) or transits.get(name) or {}
        fav = t.get("favorable", t.get("favourable"))
        today_factor = 1.1 if fav is True else 0.9 if fav is False else 1.0
        today_score = max(0.0, min(1.0, n["score"] * today_factor))
        scored.append((today_score, name))
        rows.append([name, f"{round(n['score'] * 100)}%", n.get("dignity", "-"), str(n.get("house", "-")),
                     t.get("sign", "-"), str(t.get("house_from_moon", "-")),
                     "supports" if fav is True else "tests" if fav is False else "neutral",
                     f"{round(today_score * 100)}%"])
    scored.sort(reverse=True)
    strongest = ", ".join(n for _, n in scored[:3])
    weakest = ", ".join(n for _, n in scored[-2:])
    day = datetime.now(timezone.utc).astimezone().strftime("%d %B %Y")
    blocks = [
        {"type": "kv", "heading": f"Today, {day}", "rows": [
            ["Strongest planets today", strongest or "-"],
            ["Planets to handle with care", weakest or "-"],
            ["Moon sign (transits are read from it)", (chart.get("planets", {}).get("moon") or {}).get("sign", "-")],
        ]},
        {"type": "table", "heading": "Planetary strength (natal) and today's transit",
         "columns": ["Planet", "Natal strength", "Dignity", "House", "Transit sign", "House from Moon",
                     "Today's transit", "Today's strength"], "rows": rows},
        {"type": "text", "heading": "How this is calculated",
         "text": ("Natal strength combines dignity, exaltation distance, directional strength, house "
                  "(kendra) placement, natural strength, motion and aspects received, reduced by "
                  "combustion - a simplified score inspired by Shadbala, not the full classical "
                  "six-fold Shadbala. Today's strength raises or lowers it by 10% according to the "
                  "traditional favourable or unfavourable transit of that planet from the Moon sign. "
                  "Traditional indications, not certainties.")},
    ]
    return _result("Strength Analysis", _who(chart), blocks, "calculated", chart)


def panchang(inputs: Dict[str, Any]) -> Dict[str, Any]:
    """Today's Panchang from the Sun's and Moon's calculated sidereal longitudes."""
    import horoscope as horoscope_module
    birth = birth_from(inputs)
    chart = _chart(birth)
    bp = chart.get("birth_profile") or {}
    now = datetime.now(timezone.utc)
    positions = horoscope_module._transit_positions(now, float(bp.get("latitude") or 23.18),
                                                    float(bp.get("longitude") or 75.78))
    sun = float(positions["sun"]["sidereal"])
    moon = float(positions["moon"]["sidereal"])
    details = panchang_from(sun, moon, now)
    moon_sign = (chart.get("planets", {}).get("moon") or {}).get("sign")
    transit_moon_sign = positions["moon"].get("sign")
    chandra = None
    if moon_sign in SIGN_NAMES and transit_moon_sign in SIGN_NAMES:
        house = (SIGN_NAMES.index(transit_moon_sign) - SIGN_NAMES.index(moon_sign)) % 12 + 1
        chandra = f"{house} from your Moon sign" + (" (Chandrashtama - traditionally a day for caution)"
                                                     if house == 8 else "")
    rows = [["Weekday (vara)", details["vara"]],
            ["Tithi", f"{details['paksha']} {details['tithi']} (tithi {details['tithi_number']} of 30)"],
            ["Nakshatra of the Moon", f"{details['nakshatra']} pada {details['nakshatra_pada']}"],
            ["Yoga (nitya)", f"{details['yoga']} (yoga {details['yoga_number']} of 27)"],
            ["Karana", details["karana"]],
            ["Moon's sign today", transit_moon_sign or "-"]]
    if chandra:
        rows.append(["Moon today, counted from your Moon", chandra])
    blocks = [{"type": "kv", "heading": "Today's Panchang", "rows": rows}]
    timings = _day_timings_block(bp, now)
    if timings:
        blocks.extend(timings)
    blocks += [
        {"type": "text", "heading": "How this is calculated",
         "text": ("From the Sun's and Moon's sidereal (Lahiri) longitudes at "
                  f"{now.strftime('%H:%M')} UTC: tithi = Moon minus Sun in 12° steps; nitya yoga = Sun "
                  "plus Moon in 13°20′ steps; karana = half-tithis (6° steps); nakshatra = Moon in "
                  "13°20′ steps. The weekday is the civil weekday in India; a traditional Panchang "
                  "counts the day from sunrise, so in the hours before sunrise it may show the "
                  "previous day. The timings use sunrise and sunset at your birth place (Sun's upper "
                  "limb with standard refraction): Rahu Kaal, Yamaganda and Gulika are eighths of the "
                  "daytime by weekday, Choghadiya eighths of the day and night, muhurta fifteenths.")},
    ]
    return _result("Today's Panchang", _who(chart), blocks, "calculated", chart, panchang=details)


def _day_timings_block(bp: Dict[str, Any], now: datetime) -> Optional[List[Dict[str, Any]]]:
    """Sunrise, sunset, Rahu Kaal, Yamaganda, Gulika, Abhijit, Brahma muhurta and the day's good
    windows for the account's own place (its birth place), from muhurta.py. None if the place has
    no usable coordinates or time zone, or the Sun does not rise there that day."""
    try:
        import muhurta
        from datetime import timedelta
        from zoneinfo import ZoneInfo
        lat, lon, tz_name = float(bp["latitude"]), float(bp["longitude"]), str(bp["timezone"])
        day = now.astimezone(ZoneInfo(tz_name)).date()
        if now < muhurta.sun_times(day, lat, lon)["sunrise"]:
            day -= timedelta(days=1)
        t = muhurta.day_timings(day, lat, lon, tz_name, now=now.astimezone(ZoneInfo(tz_name)))
    except Exception:
        return None

    def hm(iso: str) -> str:
        return iso[11:16]

    def span(s: Dict[str, str]) -> str:
        return f"{hm(s['start'])}-{hm(s['end'])}"

    place = bp.get("resolved_place") or bp.get("birth_place_entered") or "your place"
    rows = [["Sunrise / sunset", f"{hm(t['sunrise'])} / {hm(t['sunset'])}"],
            ["Rahu Kaal", span(t["rahu_kaal"])], ["Yamaganda", span(t["yamaganda"])],
            ["Gulika Kaal", span(t["gulika_kaal"])],
            ["Abhijit muhurta", span(t["abhijit_muhurta"]) + (" - " + t["abhijit_muhurta"]["note"]
                                                              if t["abhijit_muhurta"]["note"] else "")],
            ["Brahma muhurta (before tomorrow's sunrise)", span(t["brahma_muhurta"])]]
    windows = muhurta.good_windows(t)
    if windows:
        rows.append(["Good windows today", ", ".join(f"{hm(w['start'])}-{hm(w['end'])} ({w['source']})"
                                                     for w in windows)])
    chog = [[span(c), c["name"], c["nature"]] for c in t["choghadiya"]["day"] + t["choghadiya"]["night"]]
    return [{"type": "kv", "heading": f"Today's timings for {place} ({t['time_zone']})", "rows": rows},
            {"type": "table", "heading": "Choghadiya (8 by day, 8 by night)",
             "columns": ["Time", "Choghadiya", "Nature"], "rows": chog}]


def panchang_from(sun: float, moon: float, when: datetime) -> Dict[str, Any]:
    """The five limbs from two sidereal longitudes (degrees). Pure; unit-tested."""
    elong = (moon - sun) % 360.0
    tithi_index = int(elong // 12.0)                         # 0..29
    paksha = "Shukla" if tithi_index < 15 else "Krishna"
    within = tithi_index % 15
    if tithi_index == 14:
        tithi_name = "Purnima"
    elif tithi_index == 29:
        tithi_name = "Amavasya"
    else:
        tithi_name = TITHIS[within]
    yoga_index = int(((sun + moon) % 360.0) // (360.0 / 27))
    karana_index = int(elong // 6.0)                          # 0..59
    if karana_index == 0:
        karana = "Kimstughna"
    elif karana_index >= 57:
        karana = ["Shakuni", "Chatushpada", "Naga"][karana_index - 57]
    else:
        karana = MOVABLE_KARANAS[(karana_index - 1) % 7]
    nak_index = int((moon % 360.0) // (360.0 / 27))
    pada = int(((moon % 360.0) % (360.0 / 27)) // (360.0 / 108)) + 1
    india = when.astimezone(timezone.utc).timestamp() + 5.5 * 3600
    weekday = datetime.fromtimestamp(india, tz=timezone.utc).weekday()
    return {"tithi_number": tithi_index + 1, "tithi": tithi_name, "paksha": paksha,
            "yoga_number": yoga_index + 1, "yoga": NITYA_YOGAS[yoga_index], "karana": karana,
            "nakshatra": NAKSHATRAS[nak_index], "nakshatra_pada": pada, "vara": VARAS[weekday]}


# ----------------------------------------------------------------------
# Kundli and its previews
# ----------------------------------------------------------------------

def kundli(inputs: Dict[str, Any]) -> Dict[str, Any]:
    birth = birth_from(inputs)
    chart = _chart(birth)
    asc = chart.get("ascendant") or {}
    k = chart.get("kundli") or {}
    planets = chart.get("planets") or {}
    rows = []
    for key in PLANET_ORDER:
        p = planets.get(key)
        if not p:
            continue
        nak = p.get("nakshatra") or {}
        rows.append([p.get("name", key.title()), p.get("sign", "-"), _deg(p.get("degree")),
                     str(p.get("house", "-")), f"{nak.get('name', '-')} {nak.get('pada', '')}".strip(),
                     "R" if p.get("retrograde") else ""])
    dasha = chart.get("dasha") or {}
    current = None
    now = datetime.now(timezone.utc)
    for period in dasha.get("sequence") or []:
        try:
            start = datetime.fromisoformat(str(period.get("start")))
        except ValueError:
            continue
        if start <= now:
            current = period
    blocks: List[Dict[str, Any]] = [
        {"type": "kv", "heading": "Lagna and Moon", "rows": [
            ["Lagna (Ascendant)", f"{asc.get('sign', '-')} {_deg(asc.get('degree_in_sign'))}"],
            ["Lagna lord", asc.get("sign_lord", "-")],
            ["Lagna nakshatra", f"{(asc.get('nakshatra') or {}).get('name', '-')} pada {(asc.get('nakshatra') or {}).get('pada', '-')}"],
            ["Moon sign (Rashi)", (planets.get("moon") or {}).get("sign", "-")],
            ["Janma nakshatra", ((planets.get("moon") or {}).get("nakshatra") or {}).get("name", "-")],
            ["Ayanamsa (Lahiri)", _deg(chart.get("ayanamsa"))],
            ["Running mahadasha", (current or {}).get("lord", "-")],
        ]},
    ]
    if k.get("north_indian_svg"):
        blocks.append({"type": "svg", "heading": "North Indian Kundli", "svg": k["north_indian_svg"]})
    if k.get("south_indian_svg"):
        blocks.append({"type": "svg", "heading": "South Indian Kundli", "svg": k["south_indian_svg"]})
    blocks.append({"type": "table", "heading": "Planets", "columns": ["Graha", "Sign", "Degree", "House",
                                                                        "Nakshatra", "Retro"], "rows": rows})
    blocks.append({"type": "table", "heading": "Houses (whole sign)", "columns": ["House", "Sign", "Lord", "Occupants"],
                   "rows": [[str(h.get("house")), h.get("sign", "-"), h.get("lord", "-"),
                             ", ".join(h.get("occupants") or []) or "-"] for h in chart.get("houses") or []]})
    return _result("Kundli", _who(chart), blocks, "calculated", chart)


def kundli_details(kind: str, chart: Dict[str, Any]) -> List[Dict[str, str]]:
    """All the details of one preview, in the designated order (the first three are the ones a free
    account sees)."""
    if kind == "kundli_charts":
        from jyotish import core, vargas
        core_chart = core.from_engine_chart(chart)
        items = []
        for n in VARGA_ORDER:
            if n not in vargas.SUPPORTED:
                continue
            v = vargas.varga_chart(core_chart, n)
            signs = "; ".join(f"{p} {SIGN_NAMES[s]}" for p, s in v["signs"].items())
            items.append({"title": f"D{n} {v['name']}",
                          "text": f"Lagna {SIGN_NAMES[v['lagna_sign']]}. {signs}."})
        return items
    if kind == "nakshatra":
        planets = chart.get("planets") or {}
        asc = chart.get("ascendant") or {}
        items = []
        moon = planets.get("moon") or {}
        if moon:
            n = moon.get("nakshatra") or {}
            items.append({"title": f"Janma nakshatra (Moon): {n.get('name', '-')} pada {n.get('pada', '-')}",
                          "text": f"Ruled by {n.get('lord', '-')}. The Moon is in {moon.get('sign', '-')} "
                                  f"{_deg(moon.get('degree'))}; the Vimshottari dasha starts from this nakshatra's lord."})
        n = asc.get("nakshatra") or {}
        items.append({"title": f"Lagna nakshatra: {n.get('name', '-')} pada {n.get('pada', '-')}",
                      "text": f"Ruled by {n.get('lord', '-')}. Lagna in {asc.get('sign', '-')} {_deg(asc.get('degree_in_sign'))}."})
        for key in ["sun", "mars", "mercury", "jupiter", "venus", "saturn", "rahu", "ketu"]:
            p = planets.get(key)
            if not p:
                continue
            n = p.get("nakshatra") or {}
            items.append({"title": f"{p.get('name', key.title())}: {n.get('name', '-')} pada {n.get('pada', '-')}",
                          "text": f"Nakshatra lord {n.get('lord', '-')}; {p.get('name', key.title())} in "
                                  f"{p.get('sign', '-')} {_deg(p.get('degree'))}, house {p.get('house', '-')}."})
        return items
    if kind == "yoga":
        items = []
        for y in (chart.get("yogas") or {}).get("yogas") or []:
            where = ", ".join(str(x) for x in (y.get("planet"), f"house {y['house']}" if y.get("house") else None,
                                                 y.get("sign")) if x)
            items.append({"title": f"{y.get('name', 'Yoga')} ({y.get('category', 'yoga')})",
                          "text": f"{y.get('meaning', '').capitalize()}. Formed by {where}."
                                  + (" Active in the current dasha." if y.get("active_this_dasha") else "")})
        return items
    raise ValueError(kind)


def preview(kind: str, chart: Dict[str, Any], premium: bool) -> Dict[str, Any]:
    """A preview of a generated Kundli: the server cuts it to what the plan allows."""
    report = catalog.get(kind)
    details = kundli_details(kind, chart)
    cut = catalog.filter_details(details, premium, report.visible_limit or catalog.FREE_DETAIL_LIMIT)
    empty_note = {"yoga": "No named yoga's classical formation rule is met by this chart's positions."}
    blocks: List[Dict[str, Any]] = [{"type": "list", "heading": report.name, "items": cut["visible"],
                                     "locked_count": cut["locked_count"]}]
    if not details and kind in empty_note:
        blocks.append({"type": "text", "heading": "Result", "text": empty_note[kind]})
    if kind == "yoga":
        blocks.append({"type": "text", "heading": "About these yogas",
                       "text": (chart.get("yogas") or {}).get("disclaimer", "")})
    return _result(report.name, _who(chart), blocks, "calculated", chart,
                   locked_count=cut["locked_count"], total=len(details))


# ----------------------------------------------------------------------
# Matching
# ----------------------------------------------------------------------

DOSHA_HOUSES = (1, 2, 4, 7, 8, 12)


def mangal_dosha(chart: Dict[str, Any]) -> Dict[str, Any]:
    """Mars in house 1, 2, 4, 7, 8 or 12 counted from the Lagna and from the Moon - the common
    traditional rule. Cancellations (exceptions) differ between traditions and are not applied."""
    planets = chart.get("planets") or {}
    mars = planets.get("mars") or {}
    moon = planets.get("moon") or {}
    from_lagna = mars.get("house")
    from_moon = None
    if mars.get("sign") in SIGN_NAMES and moon.get("sign") in SIGN_NAMES:
        from_moon = (SIGN_NAMES.index(mars["sign"]) - SIGN_NAMES.index(moon["sign"])) % 12 + 1
    return {"from_lagna": from_lagna, "from_moon": from_moon,
            "present_from_lagna": from_lagna in DOSHA_HOUSES,
            "present_from_moon": from_moon in DOSHA_HOUSES}


def _match(inputs: Dict[str, Any]):
    import guna_milan
    first = birth_from(inputs, "")
    second = birth_from(inputs, "partner_")
    a, b = _chart(first), _chart(second)
    result = guna_milan.compute_guna_milan(a, b)
    return a, b, result


def compatibility(inputs: Dict[str, Any]) -> Dict[str, Any]:
    a, b, m = _match(inputs)
    am, bm = a["planets"]["moon"], b["planets"]["moon"]
    blocks = [{"type": "kv", "heading": "Compatibility", "rows": [
        ["Guna score", f"{m.get('total_points')} of {m.get('max_points', 36)}"],
        ["Traditional verdict", m.get("verdict", "-")],
        [f"{a['birth_profile']['name']} - Moon", f"{am['sign']}, {am['nakshatra']['name']}"],
        [f"{b['birth_profile']['name']} - Moon", f"{bm['sign']}, {bm['nakshatra']['name']}"],
    ]}]
    return _result("Compatibility", f"{a['birth_profile']['name']} and {b['birth_profile']['name']}",
                   blocks, "calculated", a)


def matchmaking(inputs: Dict[str, Any]) -> Dict[str, Any]:
    a, b, m = _match(inputs)
    rows = [[k.get("name", "-"), str(k.get("points", "-")), str(k.get("max", "-")),
             f"{k.get('groom', '-')} / {k.get('bride', '-')}"]
            for k in m.get("kootas") or []]
    da, db = mangal_dosha(a), mangal_dosha(b)

    def dosha_text(d):
        parts = []
        parts.append(f"from Lagna: house {d['from_lagna']} ({'dosha' if d['present_from_lagna'] else 'no dosha'})")
        parts.append(f"from Moon: house {d['from_moon']} ({'dosha' if d['present_from_moon'] else 'no dosha'})")
        return "; ".join(parts)

    blocks = [
        {"type": "kv", "heading": "Result", "rows": [
            ["Total gunas", f"{m.get('total_points')} of {m.get('max_points', 36)}"],
            ["Traditional verdict", m.get("verdict", "-")],
            [f"Mangal dosha - {a['birth_profile']['name']}", dosha_text(da)],
            [f"Mangal dosha - {b['birth_profile']['name']}", dosha_text(db)],
        ]},
        {"type": "table", "heading": "Ashtakoot (eight kootas)", "columns": ["Koota", "Points", "Out of", "Basis"],
         "rows": rows},
        {"type": "text", "heading": "How this is calculated",
         "text": ("Every koota is derived from the two Moons' calculated signs, degrees and nakshatras, "
                  "as classical Ashtakoot matching does. Mangal dosha uses the common rule (Mars in house "
                  "1, 2, 4, 7, 8 or 12 from the Lagna or the Moon); the many traditional cancellations "
                  "are not applied, so discuss a dosha with a practitioner before drawing conclusions.")},
    ]
    return _result("Matchmaking", f"{a['birth_profile']['name']} and {b['birth_profile']['name']}",
                   blocks, "calculated", a)


# ----------------------------------------------------------------------
# Premium
# ----------------------------------------------------------------------

def full_reading(inputs: Dict[str, Any]) -> Dict[str, Any]:
    import report_service
    import astro_service
    birth = birth_from(inputs)
    try:
        out = report_service.generate_report(birth["name"], birth["date_of_birth"], birth["birth_time"],
                                             birth["birth_place"], plan_id="premium", language=_language(inputs))
    except astro_service.ChartError as error:
        raise InputInvalid(str(error)) from None
    chart = out.get("chart") or {}
    return _result("Complete Life Reading", _who(chart) if chart else birth["name"],
                   [{"type": "markdown", "heading": "Your reading", "markdown": out.get("report_markdown") or ""}],
                   "calculated chart, written by the language model", chart,
                   model=out.get("model"), reading_complete=bool(out.get("reading_complete")),
                   missing_sections=out.get("missing_sections") or [], usage=out.get("usage"))


def dasha_timeline(chart: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    """
    The Vimshottari timeline of a calculated chart, three levels deep (jyotish.dasha: Maha ->
    Antar -> Pratyantar), anchored on the true birth instant and shown in the birth time zone.
    {"maha": [...], "chain": [maha, antar, pratyantar] running at `now`, "birth": {...}}.
    """
    from zoneinfo import ZoneInfo
    from jyotish import dasha as D
    bp = chart.get("birth_profile") or {}
    moon = ((chart.get("planets") or {}).get("moon") or {}).get("sidereal")
    local = bp.get("local_datetime")
    if moon is None or not local:
        return {"maha": [], "chain": [], "birth": {}}
    birth = local if isinstance(local, datetime) else datetime.fromisoformat(str(local))
    try:
        birth = birth.astimezone(ZoneInfo(bp.get("timezone"))) if bp.get("timezone") else birth
    except Exception:
        pass
    timeline = D.timeline(birth, float(moon), depth=3)
    when = now or datetime.now(timezone.utc)
    chain = D.find_period(timeline, when.astimezone(birth.tzinfo) if birth.tzinfo else when, depth=3)
    return {"maha": timeline, "chain": chain, "birth": D.moon_balance(float(moon))}


def _day(value: datetime) -> str:
    return value.strftime("%d %b %Y")


def dasha(inputs: Dict[str, Any]) -> Dict[str, Any]:
    chart = _chart(birth_from(inputs))
    d = chart.get("dasha") or {}
    t = dasha_timeline(chart)
    chain = t["chain"]
    running = [n["lord"] for n in chain]
    now_line = " / ".join(f"{n['lord']} ({lvl}, {_day(n['start'])} to {_day(n['end'])})"
                          for n, lvl in zip(chain, ("Mahadasha", "Antardasha", "Pratyantardasha")))
    birth = t["birth"]
    kv = [["Birth nakshatra", d.get("nakshatra", "-")],
          ["Dasha at birth", d.get("birth_lord", "-")],
          ["Balance at birth", f"{float(d.get('remaining_years', 0)):.2f} years of {birth.get('years', '-')}"
           + (f" ({100 * (1 - birth['elapsed_fraction']):.1f}% of the nakshatra still to run)" if birth else "")],
          ["Running now", now_line or "-"]]
    maha_rows = []
    for n in t["maha"][:9]:
        mark = "◆ now" if chain and n is chain[0] else ""
        maha_rows.append([n["lord"], f"{n['days'] / 365.2425:.2f}", _day(n["start"]), _day(n["end"]), mark])
    # The first Mahadasha starts before birth (only its balance is lived): show the birth date instead.
    bp = chart.get("birth_profile") or {}
    if maha_rows and bp.get("local_datetime"):
        maha_rows[0][1] = f"{float(d.get('remaining_years', 0)):.2f}"
        maha_rows[0][2] = _day(datetime.fromisoformat(str(bp["local_datetime"])))
    blocks = [{"type": "kv", "heading": "Vimshottari dasha", "rows": kv},
              {"type": "table", "heading": "Mahadasha periods", "columns": ["Lord", "Years", "Starts", "Ends", ""],
               "rows": maha_rows}]
    if chain:
        antar = [[n["lord"], _day(n["start"]), _day(n["end"]), "◆ now" if len(chain) > 1 and n is chain[1] else ""]
                 for n in chain[0].get("children") or []]
        blocks.append({"type": "table", "heading": f"Antardashas of {chain[0]['lord']} Mahadasha",
                       "columns": ["Antardasha", "Starts", "Ends", ""], "rows": antar})
    if len(chain) > 1:
        praty = [[n["lord"], _day(n["start"]), _day(n["end"]), "◆ now" if len(chain) > 2 and n is chain[2] else ""]
                 for n in chain[1].get("children") or []]
        blocks.append({"type": "table", "heading": f"Pratyantardashas of {chain[0]['lord']}-{chain[1]['lord']}",
                       "columns": ["Pratyantardasha", "Starts", "Ends", ""], "rows": praty})
    s = _section(chart, "dasha")
    if s:
        blocks.append({"type": "text", "heading": s["title"], "text": s["text"]})
    blocks.append({"type": "text", "heading": "How this is calculated",
                   "text": ("Vimshottari dasha from the Moon's sidereal (Lahiri) longitude: its nakshatra gives the "
                            "first lord, the part of the nakshatra still to run gives the balance, then the nine "
                            "lords follow in the fixed order Ketu 7, Venus 20, Sun 6, Moon 10, Mars 7, Rahu 18, "
                            "Jupiter 16, Saturn 19, Mercury 17 years (120 in all; a year = 365.2425 days). "
                            "Antardashas and pratyantardashas divide each period in the same proportions. "
                            "Dates are counted on the true birth instant and shown in the birth time zone.")})
    return _result("Dasha Timeline", _who(chart), blocks, "calculated", chart, running=running)


def _deep_report(inputs: Dict[str, Any], title: str, ids: List[str]) -> Dict[str, Any]:
    chart = _chart(birth_from(inputs))
    blocks = [{"type": "text", "heading": s["title"], "text": s["text"]}
              for s in (_section(chart, i) for i in ids) if s and s.get("text")]
    return _result(title, _who(chart), blocks, "calculated (rule-based analysis)", chart)


def career(inputs):
    return _deep_report(inputs, "Career and Wealth", ["career", "timing_career", "timing_wealth"])


def marriage(inputs):
    return _deep_report(inputs, "Marriage and Relationships", ["relationship", "timing_marriage"])


def numerology(inputs: Dict[str, Any]) -> Dict[str, Any]:
    chart = _chart(birth_from(inputs))
    n = chart.get("numerology") or {}
    rows = [["Moolank (birth number)", f"{n.get('moolank', '-')} - {n.get('moolank_planet', '-')}"],
            ["Bhagyank (life path / destiny)", f"{n.get('bhagyank', '-')} - {n.get('bhagyank_planet', '-')}"
             + (" (master number)" if n.get("bhagyank_is_master") else "")],
            ["Name number", f"{n.get('name_number', '-')} - {n.get('name_planet', '-')}"
             + (" (master number)" if n.get("name_is_master") else "")],
            ["Letters counted in the name", str(n.get("name_letters_counted", "-"))]]
    blocks = [{"type": "kv", "heading": "Your numbers", "rows": rows},
              {"type": "text", "heading": "System used",
               "text": "Moolank from the day of birth, Bhagyank from the full date; the name number uses "
                       "the letter values of the numerology module (numerology.py), applied to the Latin "
                       "spelling of the name as typed. A different spelling gives a different number."}]
    return _result("Numerology", _who(chart), blocks, "calculated", chart)


def remedies(inputs: Dict[str, Any]) -> Dict[str, Any]:
    chart = _chart(birth_from(inputs))
    t = chart.get("traditional") or {}
    g = t.get("spiritual_guidance") or {}
    blocks = []
    if g:
        blocks.append({"type": "kv", "heading": "Spiritual guidance", "rows": [
            ["Planet", g.get("planet", "-")], ["Deity", g.get("deity", "-")],
            ["Practice", g.get("practice", "-")], ["Why", g.get("reason", "-")]]})
    actions = t.get("practical_actions") or []
    if actions:
        blocks.append({"type": "list", "heading": "Practical focus",
                       "items": [{"title": f"{i + 1}.", "text": a} for i, a in enumerate(actions)],
                       "locked_count": 0})
    blocks.append({"type": "text", "heading": "Note",
                   "text": "Traditional practices offered for reflection, not prescriptions or guarantees."})
    return _result("Remedies and Guidance", _who(chart), blocks, "calculated (traditional rules)", chart)


# ----------------------------------------------------------------------
# Registry and validation
# ----------------------------------------------------------------------

PRODUCERS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "horoscope": lambda i: horoscope(i, "daily"),
    "strength": strength,
    "daily_details": panchang,
    "kundli": kundli,
    "matchmaking": matchmaking,
    "compatibility": compatibility,
    "full_reading": full_reading,
    "dasha": dasha,
    "career": career,
    "marriage": marriage,
    "numerology": numerology,
    "remedies": remedies,
    "monthly_horoscope": lambda i: horoscope(i, "monthly"),
    "yearly_horoscope": lambda i: horoscope(i, "yearly"),
}


def _block_ok(block: Dict[str, Any]) -> bool:
    kind = block.get("type")
    if kind == "kv":
        return bool(block.get("rows"))
    if kind == "table":
        return bool(block.get("rows")) and bool(block.get("columns"))
    if kind in ("text",):
        return bool((block.get("text") or "").strip())
    if kind == "markdown":
        return len((block.get("markdown") or "").strip()) >= 80
    if kind == "svg":
        return str(block.get("svg", "")).lstrip().startswith("<svg")
    if kind == "list":
        return isinstance(block.get("items"), list)
    return False


def validate(report_id: str, result: Any) -> List[str]:
    """Module 15's quality gate: the problems with a result (empty list = deliver it)."""
    problems: List[str] = []
    if not isinstance(result, dict):
        return ["not_a_result"]
    blocks = result.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        return ["no_content"]
    if not result.get("title"):
        problems.append("no_title")
    bad = [i for i, b in enumerate(blocks) if not isinstance(b, dict) or not _block_ok(b)]
    if bad:
        problems.append("empty_block:" + ",".join(str(i) for i in bad))
    report = catalog.get(report_id)
    if report and report.uses_model:
        if not result.get("model"):
            problems.append("no_model_reading")
        if report_id == "full_reading" and not result.get("reading_complete"):
            problems.append("reading_incomplete:" + ",".join(result.get("missing_sections") or []))
    if report_id == "kundli" and not any(b.get("type") == "svg" for b in blocks):
        problems.append("no_kundli_diagram")
    return problems
