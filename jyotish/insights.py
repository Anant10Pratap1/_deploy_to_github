"""
Assembles everything the jyotish package knows about one chart into a
single structured object ("insights"), and renders it as plain-text
sections (used by the PDF/web report and indexed by the RAG layer).

Layers, and which is which
--------------------------
  CALCULATED   positions, houses, dignities, dasha dates, sensitivity of
               the Lagna to birth-time error      (astronomy / arithmetic)
  RULE-BASED   strengths, yogas-lite, significators, career fields,
               relationship factors, timing windows (classical Jyotish
               rules turned into scores)
  LEARNED      calibration of trait scores from labelled feedback and the
               owner's self-ratings; always labelled with its sample size

Every statement in the text carries its basis in plain words, so the
chatbot can quote reasons rather than conclusions.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from . import (core, dasha as D, features as F, learning, precision as P,
               strength as S, timing, vargas)

CAREER_FIELDS = {
    "Sun": ["government and administration", "leadership and management", "politics and public office",
            "medicine and healthcare leadership", "energy and power sector"],
    "Moon": ["public-facing and service roles", "hospitality and food", "nursing and care",
             "psychology and counselling", "travel and liquids/water-related trade"],
    "Mars": ["engineering and technical operations", "defence, police and security", "sports and fitness",
             "surgery and emergency services", "real estate, construction and manufacturing",
             "entrepreneurship and competitive sales"],
    "Mercury": ["IT, software and analytics", "writing, media and communication", "trade, accounts and finance",
                "teaching and training", "consulting and intermediary roles"],
    "Jupiter": ["teaching, law and advisory", "banking, finance and wealth management",
                "counselling and mentoring", "education and publishing", "consulting and strategy"],
    "Venus": ["arts, design and entertainment", "fashion, beauty and luxury", "hospitality and events",
              "diplomacy and client relations", "creative industries"],
    "Saturn": ["infrastructure and heavy industry", "operations, logistics and process roles",
               "civil service and institutions", "mining, agriculture and land", "long-horizon systems and labour management"],
    "Rahu": ["technology, startups and innovation", "foreign-linked business and aviation",
             "media, research and unconventional fields", "data, internet and telecom"],
    "Ketu": ["research and deep specialisation", "healing, spirituality and occult sciences",
             "back-end engineering and technical craft"],
}


def dominant_planets(chart: Dict, strengths: Optional[Dict[str, Dict]] = None) -> List[Dict]:
    """
    Which grahas rule this chart's character - from the chart itself
    (not numerology): strength 50%, being lagna lord 15%, lordship of
    angle/trine houses 20%, being the Moon's sign lord 5%, luminary
    bonus 5%, number of other grahas it aspects/joins 5%.
    """
    strengths = strengths or S.all_strengths(chart)
    asc = chart["asc"]
    lagna_lord = core.lord_of_house(asc, 1)
    moon_lord = core.SIGN_LORD[core.planet_sign(chart, "Moon")]
    rows = []
    for p in core.SEVEN:
        owned = core.houses_ruled_by(p, asc)
        good = sum(1 for h in owned if h in core.KENDRA | core.TRIKONA)
        bad = sum(1 for h in owned if h in core.DUSTHANA and h not in core.KENDRA | core.TRIKONA)
        links = sum(1 for q in core.SEVEN if q != p and F.link(chart, p, q) > 0)
        sc = (0.50 * strengths[p]["score"] + (0.15 if p == lagna_lord else 0.0)
              + 0.20 * min(1.0, good / 2.0) - 0.05 * bad + (0.05 if p == moon_lord else 0.0)
              + (0.05 if p in ("Sun", "Moon") else 0.0) + 0.05 * min(1.0, links / 4.0))
        rows.append({"planet": p, "score": max(0.0, sc), "strength": strengths[p]["score"],
                     "houses_ruled": owned, "house": strengths[p]["house"],
                     "dignity": strengths[p]["dignity"], "lagna_lord": p == lagna_lord})
    rows.sort(key=lambda r: -r["score"])
    return rows


def relationship_profile(chart: Dict, strengths: Dict[str, Dict], gender: Optional[str] = None) -> Dict:
    asc = chart["asc"]
    h7 = S.house_strength(chart, 7, strengths)
    lord7 = h7["lord"]
    venus = strengths["Venus"]
    sig_extra = "Jupiter" if gender == "female" else None
    kar = chara = core.chara_karakas(chart)["Darakaraka"]
    tgt7 = core.sign_in_house(asc, 7)
    afflict, benefic = [], []
    for p in ("Mars", "Saturn", "Rahu", "Ketu", "Sun"):
        sp = core.planet_sign(chart, p)
        if sp == tgt7 or core.aspects_sign(p, sp, tgt7):
            afflict.append(p)
    for p in ("Jupiter", "Venus", "Mercury", "Moon"):
        sp = core.planet_sign(chart, p)
        if sp == tgt7 or core.aspects_sign(p, sp, tgt7):
            benefic.append(p)
    mars_h = core.planet_house(chart, "Mars")
    mangal = mars_h in (1, 2, 4, 7, 8, 12)
    mars_sign = core.planet_sign(chart, "Mars")
    mangal_mitigated = mangal and (mars_sign in (0, 7, 9) or mars_h in (2, 12) and mars_sign in (2, 5, 6))
    venus_afflict = [p for p in ("Saturn", "Rahu", "Ketu", "Mars", "Sun") if F.link(chart, p, "Venus") > 0]
    d9_venus = vargas.varga_sign(core.lon(chart, "Venus"), 9)
    d9_lagna = vargas.varga_sign(chart["asc"], 9)
    d9_7 = (d9_lagna + 6) % 12
    d9_7_lord = core.SIGN_LORD[d9_7]
    slow = ("Saturn" in afflict or "Rahu" in afflict or "Saturn" in venus_afflict
            or "Rahu" in venus_afflict)
    rating = 0.4 * h7["score"] + 0.3 * venus["score"] + 0.15 * strengths[lord7]["score"] + \
        0.15 * (len(benefic) / 4.0) - 0.08 * len(afflict) - (0.05 if mangal and not mangal_mitigated else 0.0)
    rating = max(0.0, min(1.0, rating + 0.1))
    pct = None
    return {
        "seventh_house_sign": P.SIGNS[tgt7], "seventh_lord": lord7,
        "seventh_lord_house": h7["lord_house"], "seventh_strength": h7["score"],
        "venus_strength": venus["score"], "venus_dignity": venus["dignity"],
        "venus_house": venus["house"], "darakaraka": kar,
        "darakaraka_dignity": strengths[kar]["dignity"],
        "extra_significator": sig_extra,
        "afflicting_7th": afflict, "supporting_7th": benefic,
        "venus_connected_to": venus_afflict,
        "mangal_dosha": mangal, "mangal_mitigated": bool(mangal_mitigated),
        "navamsa_7th_sign": P.SIGNS[d9_7], "navamsa_7th_lord": d9_7_lord,
        "navamsa_venus_sign": P.SIGNS[d9_venus],
        "slow_formation_indicator": bool(slow),
        "overall": rating,
    }


_REL_POP: List[float] = []


def relationship_percentile(score: float, n: int = 250, seed: int = 7) -> float:
    """Where a relationship-supportiveness score sits among random plausible charts."""
    if not _REL_POP:
        import random as _r
        from . import synth
        rng = _r.Random(seed)
        for _ in range(n):
            ch = synth.random_chart(rng)
            _REL_POP.append(relationship_profile(ch, S.all_strengths(ch))["overall"])
        _REL_POP.sort()
    return sum(1 for v in _REL_POP if v <= score) / len(_REL_POP)


def career_profile(chart: Dict, strengths: Dict[str, Dict], dom: List[Dict]) -> Dict:
    asc = chart["asc"]
    h10 = S.house_strength(chart, 10, strengths)
    lord10 = h10["lord"]
    occ10 = [p for p in core.PLANETS if core.planet_house(chart, p) == 10]
    ak = core.chara_karakas(chart)["Amatyakaraka"]
    weights: Dict[str, float] = {}
    why: Dict[str, List[str]] = {}

    def add(p: str, w: float, reason: str) -> None:
        weights[p] = weights.get(p, 0.0) + w
        why.setdefault(p, []).append(reason)

    add(lord10, 1.0 * (0.5 + strengths[lord10]["score"]), f"{lord10} rules the 10th house")
    for p in occ10:
        add(p, 0.8, f"{p} occupies the 10th house")
    add(ak, 0.7, f"{ak} is the Amatyakaraka (Jaimini career significator)")
    for d in dom[:2]:
        add(d["planet"], 0.6 * (0.5 + d["strength"]), f"{d['planet']} is among the chart's dominant planets")
    add("Saturn", 0.3 * strengths["Saturn"]["score"] + 0.1, "Saturn is the natural significator of work")
    add("Sun", 0.25 * strengths["Sun"]["score"], "Sun is the natural significator of status")
    ranked = sorted(weights.items(), key=lambda kv: -kv[1])
    fields = []
    for p, w in ranked[:4]:
        fields.append({"planet": p, "weight": w, "because": why[p], "fields": CAREER_FIELDS[p][:4]})

    # employment vs independent lean (rule-based, mild)
    indep = (0.35 * strengths["Mars"]["score"] + 0.25 * strengths["Sun"]["score"]
             + 0.15 * strengths["Rahu"]["score"]
             + 0.25 * (1.0 if core.planet_house(chart, lord10) in (1, 3, 10, 11) else 0.3))
    service = (0.4 * strengths["Saturn"]["score"] + 0.3 * S.house_strength(chart, 6, strengths)["score"]
               + 0.3 * (1.0 if core.planet_house(chart, lord10) in (6, 2, 5, 9) else 0.3))
    lean = "independent / leadership-track" if indep > service + 0.05 else \
        ("structured employment / institutional track" if service > indep + 0.05 else "balanced - both are open")
    return {
        "tenth_sign": P.SIGNS[core.sign_in_house(asc, 10)], "tenth_lord": lord10,
        "tenth_lord_house": h10["lord_house"], "tenth_strength": h10["score"],
        "tenth_occupants": occ10, "amatyakaraka": ak, "ranked_fields": fields,
        "independent_score": indep, "service_score": service, "lean": lean,
        "d10_lagna": P.SIGNS[vargas.varga_sign(chart["asc"], 10)],
        "d10_tenth_sign": P.SIGNS[(vargas.varga_sign(chart["asc"], 10) + 9) % 12],
    }


def birth_time_sensitivity(chart: Dict) -> Optional[Dict]:
    if not all(chart.get(k) is not None for k in ("jd", "lat", "lon")):
        return None
    jd = chart["jd"]
    jdt = chart.get("jd_tt") or P.jd_tt_from_ut(jd)
    a = P.chart_angles_precise(jd, chart["lat"], chart["lon"], jdt)
    ramc = a["last_deg"]
    eps = a["true_obliquity_deg"]
    ay = a["ayanamsa_true_deg"]
    out = {"asc_rate_deg_per_min": P.ascendant_rate_deg_per_min(ramc, chart["lat"], eps)}
    for name, div in (("rashi", 30.0), ("navamsa", 30.0 / 9.0), ("dasamsa", 3.0), ("shashtiamsa", 0.5)):
        out[name] = P.minutes_to_boundary(a["asc_sidereal_deg"], ramc, chart["lat"], eps, ay, div)
    return out


def astronomy_audit(chart: Dict, engine_asc: Optional[float] = None) -> Optional[Dict]:
    if not all(chart.get(k) is not None for k in ("jd", "lat", "lon")):
        return None
    jd = chart["jd"]
    jdt = chart.get("jd_tt") or P.jd_tt_from_ut(jd)
    a = P.chart_angles_precise(jd, chart["lat"], chart["lon"], jdt)
    audit = {k: a[k] for k in ("nutation_longitude_deg", "nutation_obliquity_deg", "true_obliquity_deg",
                               "gast_deg", "last_deg", "ayanamsa_true_deg", "asc_sidereal_deg",
                               "mc_sidereal_deg", "asc_tropical_deg", "mc_tropical_deg")}
    audit["asc_vs_engine_arcsec"] = P.norm180(a["asc_sidereal_deg"] - chart["asc"]) * 3600.0
    return audit


def build(chart: Dict, now: Optional[datetime] = None, horizon_months: int = 96,
          gender: Optional[str] = None, use_learning: bool = True,
          positions_fn=None) -> Dict[str, Any]:
    """The whole thing. `chart` is a ChartLite (core.from_engine_chart)."""
    now = now or datetime.now()
    gender = gender or chart.get("gender")
    st = S.all_strengths(chart)
    dom = dominant_planets(chart, st)
    ins: Dict[str, Any] = {"generated": now}

    asc_sign = core.sign_of(chart["asc"])
    moon_nk = P.nakshatra_position(core.lon(chart, "Moon"))
    ins["summary"] = {
        "lagna": P.SIGNS[asc_sign], "lagna_lord": core.SIGN_LORD[asc_sign],
        "moon_sign": P.SIGNS[core.planet_sign(chart, "Moon")], "moon_nakshatra": moon_nk["name"],
        "moon_pada": moon_nk["pada"], "sun_sign": P.SIGNS[core.planet_sign(chart, "Sun")],
        "vargottama": vargas.vargottama(chart),
    }
    ins["strengths"] = {p: {"score": v["score"], "dignity": v["dignity"], "house": v["house"]}
                        for p, v in st.items()}
    ins["dominant"] = dom
    ins["houses"] = [S.house_strength(chart, h, st) for h in range(1, 13)]
    ins["traits"] = (learning.personalize(chart) if use_learning
                     else __import__("jyotish.traits", fromlist=["x"]).TraitModel().predict(chart))
    ins["relationship"] = relationship_profile(chart, st, gender)
    ins["relationship"]["overall_percentile"] = relationship_percentile(ins["relationship"]["overall"])
    ins["career"] = career_profile(chart, st, dom)

    birth = chart.get("birth")
    if birth is not None:
        tl = D.timeline(birth, core.lon(chart, "Moon"), depth=3)
        ins["dasha_now"] = [{"level": n["level"], "lord": n["lord"], "start": n["start"], "end": n["end"]}
                            for n in D.find_period(tl, now, depth=3)]
        ins["dasha_next_mahadashas"] = [{"lord": n["lord"], "start": n["start"], "end": n["end"]}
                                        for n in tl if n["end"] > now][:4]
        kw = {"positions_fn": positions_fn} if positions_fn else {}
        start = datetime(now.year, now.month, 1)
        ins["forecast"] = {}
        for area in ("career", "marriage", "wealth", "relocation", "education", "children"):
            f = timing.forecast(chart, area, start, horizon_months, tl=tl, **kw)
            cur = f["rows"][0] if f["rows"] else None
            scores = sorted(r["score"] for r in f["rows"]) or [0.0]
            ins["forecast"][area] = {
                "label": f["label"], "windows": f["windows"],
                "now_score": cur["score"] if cur else None,
                "now_percentile": (sum(1 for s in scores if s <= cur["score"]) / len(scores)) if cur else None,
                "months": horizon_months,
                "precision": f["precision"],
            }
    ins["birth_time_sensitivity"] = birth_time_sensitivity(chart)
    ins["astronomy_audit"] = astronomy_audit(chart)
    return ins


# ----------------------------------------------------------------------
# Rendering
# ----------------------------------------------------------------------

def _d(x: Any) -> str:
    return x.strftime("%d %b %Y") if isinstance(x, datetime) else str(x)


def _m(x: Any) -> str:
    return x.strftime("%b %Y") if isinstance(x, datetime) else str(x)


def _pct_word(p: Optional[float]) -> str:
    if p is None:
        return "unknown"
    if p >= 0.85:
        return "among the more supportive months of the next few years"
    if p >= 0.6:
        return "moderately supportive"
    if p >= 0.35:
        return "neutral"
    return "a quieter-than-average stretch"


def sections(ins: Dict[str, Any]) -> List[Dict[str, str]]:
    """List of {id, title, text} - the unit the RAG index stores."""
    out: List[Dict[str, str]] = []
    s = ins["summary"]
    out.append({"id": "overview", "title": "Chart overview", "text": (
        f"Lagna (rising sign) {s['lagna']}, ruled by {s['lagna_lord']}. Moon in {s['moon_sign']}, "
        f"{s['moon_nakshatra']} nakshatra pada {s['moon_pada']}. Sun in {s['sun_sign']}. "
        + (f"Vargottama (same sign in D1 and D9): {', '.join(s['vargottama'])}." if s["vargottama"] else
           "No graha is vargottama."))})

    dom = ins["dominant"]
    top = dom[:3]
    out.append({"id": "dominant", "title": "Ruling and dominant planets", "text": (
        "Ranked by the chart itself (strength, lordship of angle/trine houses, lagna lordship): "
        + "; ".join(f"{d['planet']} (score {d['score']:.2f}, {d['dignity'].replace('_', ' ')}, "
                    f"house {d['house']}, rules {', '.join(map(str, d['houses_ruled']))})" for d in top)
        + f". The two ruling planets of this chart are {top[0]['planet']} and {top[1]['planet']}.")})

    tr = ins["traits"]
    lines = []
    for k, v in sorted(tr.items(), key=lambda kv: -kv[1]["score"]):
        reasons = "; ".join(r["reason"] for r in v["reasons"][:2]) or "no strong indicators"
        extra = ""
        if "self_report" in v:
            extra = f" (you rated yourself {v['self_report']:.2f}; blended with rules)"
        lines.append(f"{v['label']}: {v['band']} ({v['score']:.2f}){extra}. Basis: {reasons}.")
    out.append({"id": "traits", "title": "Character and temperament", "text": " ".join(lines)})

    r = ins["relationship"]
    rel = [f"Seventh house falls in {r['seventh_house_sign']}, ruled by {r['seventh_lord']} placed in house "
           f"{r['seventh_lord_house']}; seventh-house strength {r['seventh_strength']:.2f}. "
           f"Venus (relationship significator) is {r['venus_dignity'].replace('_', ' ')} in house {r['venus_house']} "
           f"with strength {r['venus_strength']:.2f}. The Darakaraka (spouse significator by degree) is {r['darakaraka']}."]
    if r["afflicting_7th"]:
        rel.append(f"Challenging influences on the 7th house: {', '.join(r['afflicting_7th'])}.")
    if r["supporting_7th"]:
        rel.append(f"Supportive influences on the 7th house: {', '.join(r['supporting_7th'])}.")
    rel.append("Mangal dosha (Mars in 1/2/4/7/8/12): " + ("present" + (", but traditionally mitigated by Mars's sign"
               if r["mangal_mitigated"] else "") if r["mangal_dosha"] else "not present") + ".")
    rel.append(f"Navamsa (marriage chart): 7th sign {r['navamsa_7th_sign']}, lord {r['navamsa_7th_lord']}; "
               f"Venus in {r['navamsa_venus_sign']}.")
    if r["slow_formation_indicator"]:
        rel.append("Saturn or Rahu influences the 7th house or Venus; the tradition associates this with "
                   "partnerships that form later or more deliberately, not with their absence.")
    pct = r.get("overall_percentile")
    rel.append(f"Overall rule-based relationship-supportiveness: {r['overall']:.2f}"
               + (f", which is around the {round(pct * 100)}th percentile among randomly generated charts." if pct is not None else "."))
    out.append({"id": "relationship", "title": "Relationships and marriage - natal factors", "text": " ".join(rel)})

    c = ins["career"]
    cl = [f"Tenth house in {c['tenth_sign']}, ruled by {c['tenth_lord']} (placed in house {c['tenth_lord_house']}); "
          f"tenth-house strength {c['tenth_strength']:.2f}. Amatyakaraka (career significator) is {c['amatyakaraka']}."]
    if c["tenth_occupants"]:
        cl.append(f"Planets in the 10th house: {', '.join(c['tenth_occupants'])}.")
    for fld in c["ranked_fields"]:
        cl.append(f"{fld['planet']} points to {', '.join(fld['fields'][:3])} because " + "; ".join(fld["because"][:2]) + ".")
    cl.append(f"Working style: the chart leans toward {c['lean']} (independent score {c['independent_score']:.2f} vs "
              f"structured-employment score {c['service_score']:.2f}).")
    out.append({"id": "career", "title": "Career - natal factors and suitable fields", "text": " ".join(cl)})

    if "dasha_now" in ins:
        dn = ins["dasha_now"]
        nm = ("Mahadasha", "Antardasha", "Pratyantar")
        txt = ["Current Vimshottari period: " + ", ".join(
            f"{nm[i]} {n['lord']} ({_d(n['start'])} to {_d(n['end'])})" for i, n in enumerate(dn)) + "."]
        txt.append("Upcoming Mahadashas: " + "; ".join(
            f"{n['lord']} from {_m(n['start'])} to {_m(n['end'])}" for n in ins["dasha_next_mahadashas"]) + ".")
        out.append({"id": "dasha", "title": "Dasha timeline", "text": " ".join(txt)})

    for area, f in ins.get("forecast", {}).items():
        lines = [f"Timing indications for {f['label']} over the next {f['months']} months. "
                 f"The current month is {_pct_word(f['now_percentile'])}."]
        for i, w in enumerate(f["windows"][:5], 1):
            lines.append(f"Window {i}: {_m(w['start'])} to {_m(w['end'])} (peak {_m(w['peak_month'])}, score "
                         f"{w['peak_score']:.2f}); dasha {w['dasha']}. Why: " + "; ".join(w["reasons"][:3]) + ".")
        if not f["windows"]:
            lines.append("No clearly standout window was found.")
        if f.get("precision"):
            lines.append("Precision: " + f["precision"]["statement"])
        out.append({"id": f"timing_{area}", "title": f"Timing - {f['label']}", "text": " ".join(lines)})

    bs = ins.get("birth_time_sensitivity")
    if bs:
        def mm(d):
            return f"{min(d['earlier'], d['later']):.1f}"
        out.append({"id": "reliability", "title": "How much the birth time matters", "text": (
            f"The Lagna advances about {abs(bs['asc_rate_deg_per_min']):.2f} degrees per minute here. A birth-time error of "
            f"about {mm(bs['rashi'])} minutes would change the rising sign, about {mm(bs['navamsa'])} minutes the "
            f"Navamsa lagna, about {mm(bs['dasamsa'])} minutes the Dasamsa (career) lagna, and about "
            f"{mm(bs['shashtiamsa'])} minutes the D60. Readings that rely on divisional charts are only as reliable "
            f"as the recorded birth time.")})
    au = ins.get("astronomy_audit")
    if au:
        out.append({"id": "astronomy", "title": "Astronomical calculation notes", "text": (
            f"Nutation in longitude {au['nutation_longitude_deg'] * 3600:+.2f} arcsec, true obliquity "
            f"{au['true_obliquity_deg']:.5f} deg, local apparent sidereal time {au['last_deg']:.5f} deg, "
            f"true Lahiri ayanamsa {au['ayanamsa_true_deg']:.5f} deg. Refined Ascendant {au['asc_sidereal_deg']:.4f} deg "
            f"(differs from the base engine by {au['asc_vs_engine_arcsec']:+.1f} arcsec, which is the nutation correction); "
            f"Midheaven {au['mc_sidereal_deg']:.4f} deg sidereal.")})
    return out


def render_text(ins: Dict[str, Any]) -> str:
    return "\n\n".join(f"{s['title'].upper()}\n{s['text']}" for s in sections(ins))
