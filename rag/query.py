"""
Sanatan Drishti - turns CALCULATED chart facts into RAG grounding text.

This never invents anything: every lookup key here comes straight out
of a `chart` (astro_service.compute_chart) or `horoscope_data`
(horoscope.compute_horoscope) dict that was already calculated
deterministically elsewhere. It just maps those calculated values onto
the matching self-authored reference documents in rag/docs/ (what a
Saturn-in-10th-house placement traditionally means, what Gajakesari
yoga traditionally means, what Moolank 7 traditionally means, ...).

Retrieval is deliberately STRUCTURED rather than one big bag-of-words
query: a single mixed query over-weights whichever sign name happens to
repeat most often (every planet carries a rashi) and starves out
smaller but important categories like yoga, dasha and numerology. Each
fact type is looked up in its own right category instead, in a fixed
priority order, so the most report-relevant material survives the
character budget first.
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import retriever


GRAHA_SLUGS = {
    "sun", "moon", "mars", "mercury", "jupiter", "venus", "saturn",
    "rahu", "ketu",
}


def _rashi_slug(sign: str) -> str:
    return sign.strip().lower()


def _dasha_slug(lord: str) -> str:
    return f"{lord.strip().lower()}-dasha"


def _add(bucket: List[retriever.Doc], seen: set, doc) -> None:
    if doc is None:
        return
    key = (doc.category, doc.slug)
    if key in seen:
        return
    seen.add(key)
    bucket.append(doc)


def _chart_docs(chart: Dict[str, Any]) -> List[retriever.Doc]:
    """The natal-chart part of grounding, shared by report + horoscope."""

    docs: List[retriever.Doc] = []
    seen: set = set()

    ascendant = chart.get("ascendant") or {}
    planets = chart.get("planets") or {}
    moon = planets.get("moon") or {}

    asc_sign = ascendant.get("sign")
    moon_sign = moon.get("sign")
    asc_nak = (ascendant.get("nakshatra") or {}).get("name")
    moon_nak = (moon.get("nakshatra") or {}).get("name")

    # Priority order matters: `_format()` below fills a character
    # budget and stops once it is spent, so whatever is added FIRST
    # survives truncation first. The grouped nakshatra documents are
    # the largest single files in the corpus (three nakshatras each,
    # ~800-900 words) - if they went first they could crowd out
    # everything else. Dasha, yoga and numerology are exactly what was
    # asked for by name, so they go first; rashi and nakshatra material
    # (already summarised in the facts block via sign/pada) goes last,
    # as useful but lower-priority colour.

    # 1. The mahadasha actually running now, plus the system overview.
    dasha = chart.get("dasha") or {}
    current = dasha.get("current") or {}
    lord = current.get("lord")
    if lord:
        _add(docs, seen, retriever.get(_dasha_slug(lord), category="dasha"))
        _add(docs, seen, retriever.get("vimshottari-overview", category="dasha"))

    # 2. Every named yoga this specific chart actually forms - never a
    #    yoga it does not form, matching the "only cite what the engine
    #    returned" rule already enforced in report_builder.py.
    yogas = (chart.get("yogas") or {}).get("yogas") or []
    for yoga in yogas:
        name = yoga.get("name")
        if not name:
            continue
        for doc in retriever.retrieve(f"{name} yoga", k=1, category="yogas"):
            _add(docs, seen, doc)

    # 3. Numerology - each distinct calculated number.
    numerology = chart.get("numerology") or {}
    seen_numbers: set = set()
    for key in ("moolank", "bhagyank", "name_number"):
        value = numerology.get(key)
        if value and value not in seen_numbers:
            seen_numbers.add(value)
            _add(docs, seen, retriever.get(f"number-{value}", category="numerology"))

    # 4. The dominant graha by engine score - one focused planet
    #    document rather than all nine.
    dominant = chart.get("dominant_planet")
    if isinstance(dominant, str) and dominant.lower() in GRAHA_SLUGS:
        _add(docs, seen, retriever.get(dominant.lower(), category="grahas"))

    # 5. Ascendant and Moon rashi - the two signs almost every section
    #    of the report refers back to.
    if asc_sign:
        _add(docs, seen, retriever.get(_rashi_slug(asc_sign), category="rashis"))
    if moon_sign and moon_sign != asc_sign:
        _add(docs, seen, retriever.get(_rashi_slug(moon_sign), category="rashis"))

    # 6. Birth nakshatra (drives the Dasha section) and Moon nakshatra -
    #    last: these are the largest documents in the corpus.
    for nak in (asc_nak, moon_nak):
        if not nak:
            continue
        for doc in retriever.retrieve(f"{nak} nakshatra", k=1, category="nakshatras"):
            _add(docs, seen, doc)

    return docs


def _format(docs: List[retriever.Doc], max_chars: int) -> str:
    if not docs:
        return ""

    parts = []
    budget = max_chars
    for doc in docs:
        chunk = f"### {doc.title}\n{doc.body}".strip()
        if len(chunk) > budget:
            chunk = chunk[:budget].rsplit(" ", 1)[0] + "…"
        parts.append(chunk)
        budget -= len(chunk)
        if budget <= 0:
            break

    return "\n\n".join(parts)


def grounding_for_report(chart: Dict[str, Any], max_chars: int = 16000) -> str:
    """The reference block used by report_service.generate_report()."""
    return _format(_chart_docs(chart), max_chars)


def grounding_for_horoscope(
    chart: Dict[str, Any],
    horoscope_data: Dict[str, Any],
    max_chars: int = 9000,
) -> str:
    """
    The reference block used by horoscope_service.generate_horoscope().
    Starts from the same natal grounding, then adds whichever transiting
    (Gochara) yogas are active this specific period and the transiting
    signs the horoscope actually names.
    """
    docs = _chart_docs(chart)
    seen = {(d.category, d.slug) for d in docs}

    horoscope_data = horoscope_data or {}

    for yoga in horoscope_data.get("active_yogas") or []:
        name = yoga.get("name")
        if not name:
            continue
        for doc in retriever.retrieve(f"{name} yoga", k=1, category="yogas"):
            _add(docs, seen, doc)

    for _planet, data in (horoscope_data.get("focus_transits") or {}).items():
        sign = (data or {}).get("sign")
        if sign:
            _add(docs, seen, retriever.get(_rashi_slug(sign), category="rashis"))

    return _format(docs, max_chars)


def grounding_for_guna_milan(
    groom_chart: Dict[str, Any],
    bride_chart: Dict[str, Any],
    guna_milan_result: Dict[str, Any],
    max_chars: int = 9000,
) -> str:
    """
    Reference block for a Guna Milan (Ashtakoot) interpretation: the
    overview plus whichever koota factors the calculated result actually
    scored, by name, and each side's Moon rashi/nakshatra.
    """
    docs: List[retriever.Doc] = []
    seen: set = set()

    _add(docs, seen, retriever.get("guna-milan-overview", category="guna-milan"))

    koota_name_to_slug = {
        "varna": "varna-koota", "vashya": "vashya-koota",
        "tara": "tara-koota", "yoni": "yoni-koota",
        "graha maitri": "graha-maitri-koota", "graha_maitri": "graha-maitri-koota",
        "gana": "gana-koota", "bhakoot": "bhakoot-koota",
        "nadi": "nadi-koota",
    }

    for koota in (guna_milan_result or {}).get("kootas") or []:
        name = str(koota.get("name") or "").strip().lower()
        slug = koota_name_to_slug.get(name)
        if slug:
            _add(docs, seen, retriever.get(slug, category="guna-milan"))

    for chart in (groom_chart, bride_chart):
        chart = chart or {}
        moon = (chart.get("planets") or {}).get("moon") or {}
        sign = moon.get("sign")
        if sign:
            _add(docs, seen, retriever.get(_rashi_slug(sign), category="rashis"))
        nak = (moon.get("nakshatra") or {}).get("name")
        if nak:
            for doc in retriever.retrieve(f"{nak} nakshatra", k=1, category="nakshatras"):
                _add(docs, seen, doc)

    return _format(docs, max_chars)
