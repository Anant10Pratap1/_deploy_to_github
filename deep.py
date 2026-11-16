"""
Sanatan Drishti - deep analysis glue.

Connects the engine's chart dict (astro_service.compute_chart) to the
jyotish package (strengths, traits, timing, precision audit) and to the
per-person RAG index (rag/chart_index.py).

Everything here is defensive: the deep layer is an ADDITION. If anything
in it fails, the chart, report and chat behave exactly as they did
before it existed, and the failure is logged.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger("sanatan_drishti.deep")


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    return value


def chart_id_of(chart: Dict[str, Any]) -> str:
    from rag import chart_index
    bp = chart.get("birth_profile", {})
    return chart_index.chart_id_for(
        bp.get("name", ""), bp.get("date_of_birth", ""),
        bp.get("birth_time_entered", bp.get("birth_time_24h", "")),
        bp.get("birth_place_entered", ""),
    )


def analyse(chart: Dict[str, Any], gender: Optional[str] = None,
            now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    try:
        from jyotish import core, insights
        lite = core.from_engine_chart(chart)
        if gender:
            lite["gender"] = gender
        return insights.build(lite, now=now, gender=gender)
    except Exception:
        logger.exception("deep analysis failed - continuing without it")
        return None


def attach(chart: Dict[str, Any], gender: Optional[str] = None,
           now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Adds chart['chart_id'] and chart['deep']; registers the sections for chat RAG."""
    ins = analyse(chart, gender, now)
    if ins is None:
        return None
    try:
        from jyotish import core, insights, learning
        from rag import chart_index
        sections = insights.sections(ins)
        # The id sent to the browser is a random per-report capability, NOT a
        # hash of the birth details (which anyone who knows them could
        # recompute). The deterministic person key stays server-side, for
        # de-duplicating feedback labels.
        cid = chart_index.new_chart_id()
        lite = core.from_engine_chart(chart)
        chart_index.register(cid, sections, meta={
            "generated": datetime.utcnow().isoformat(),
            "chart": learning._chart_snapshot(lite),
            "person_key": chart_id_of(chart),
        })
        chart["chart_id"] = cid
        chart["deep"] = _plain({
            "sections": sections,
            "dominant": ins["dominant"][:3],
            "traits": {k: {"label": v["label"], "score": v["score"], "band": v["band"],
                           "source": v.get("source")} for k, v in ins["traits"].items()},
            "relationship": ins["relationship"],
            "career": {k: ins["career"][k] for k in ("tenth_sign", "tenth_lord", "lean", "ranked_fields")},
            "forecast": {a: {"label": f["label"], "windows": f["windows"][:4],
                             "precision": f.get("precision")}
                         for a, f in ins.get("forecast", {}).items()},
            "birth_time_sensitivity": ins.get("birth_time_sensitivity"),
            "astronomy_audit": ins.get("astronomy_audit"),
            "basis": ("Strengths, traits, windows and career fields are rule-based Jyotish scores; trait "
                      "scores can be blended with the owner's self-ratings. Timing windows are traditional "
                      "indications (dasha + Jupiter/Saturn transits), not predictions of fact."),
        })
        return ins
    except Exception:
        logger.exception("could not attach deep analysis")
        return None


def facts_block(chart: Dict[str, Any], include_timing: bool = True) -> str:
    deep = chart.get("deep")
    if not deep:
        return ""
    parts = []
    for s in deep["sections"]:
        if not include_timing and s["id"].startswith("timing_"):
            continue
        parts.append(f"{s['title'].upper()}\n{s['text']}")
    return "\n\n".join(parts)


def markdown_section(chart: Dict[str, Any], include_timing: bool = True) -> str:
    deep = chart.get("deep")
    if not deep:
        return ""
    lines = ["## Deep Analysis", "",
             "_Calculated and rule-based layers: chart-derived strengths, dominant planets, natal factors for "
             "career and relationships, and dasha + transit timing windows. Timing is a traditional indication, "
             "not a guarantee._", ""]
    for s in deep["sections"]:
        if not include_timing and s["id"].startswith("timing_"):
            continue
        lines += [f"### {s['title']}", "", s["text"], ""]
    return "\n".join(lines)
