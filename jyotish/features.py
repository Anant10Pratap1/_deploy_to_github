"""
Chart -> numeric feature vector (fixed order, every value in 0..1 unless noted).

These are the inputs of the ML layer.  Every feature has a plain-English
meaning so a model weight can always be explained back to a user.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from . import core, strength as S

_SEVEN = core.SEVEN


def _link(chart: Dict, a: str, b: str) -> float:
    """
    Strength of the a-b connection 0..1: conjunction in the same sign
    (closer = stronger), mutual graha drishti (0.6), one-way drishti (0.35).
    """
    la, lb = core.lon(chart, a), core.lon(chart, b)
    sa, sb = core.sign_of(la), core.sign_of(lb)
    if sa == sb:
        d = core.angular_distance(la, lb)
        return max(0.5, 1.0 - d / 30.0)
    ab = core.aspects_sign(a, sa, sb)
    ba = core.aspects_sign(b, sb, sa)
    if ab and ba:
        return 0.6
    if ab or ba:
        return 0.35
    return 0.0


def link(chart: Dict, a: str, b: str) -> float:
    return _link(chart, a, b)


def extract(chart: Dict) -> Dict[str, float]:
    f: Dict[str, float] = {}
    st = S.all_strengths(chart)
    asc = chart["asc"]
    asc_sign = core.sign_of(asc)

    for p in core.PLANETS:
        f[f"str_{p}"] = st[p]["score"]
    for p in _SEVEN:
        h = st[p]["house"]
        f[f"{p}_kendra"] = 1.0 if h in core.KENDRA else 0.0
        f[f"{p}_trikona"] = 1.0 if h in core.TRIKONA else 0.0
        f[f"{p}_dusthana"] = 1.0 if h in core.DUSTHANA else 0.0
        f[f"{p}_upachaya"] = 1.0 if h in core.UPACHAYA else 0.0
        f[f"{p}_dignified"] = 1.0 if st[p]["dignity"] in ("exalted", "moolatrikona", "own") else 0.0
        f[f"{p}_debil"] = 1.0 if st[p]["dignity"] == "debilitated" else 0.0
    for h in range(1, 13):
        f[f"house_{h}"] = S.house_strength(chart, h, st)["score"]

    elems = {"fire": 0, "earth": 0, "air": 0, "water": 0}
    mods = {"movable": 0, "fixed": 0, "dual": 0}
    pts = list(_SEVEN) + ["Asc"]
    for p in pts:
        sg = asc_sign if p == "Asc" else core.planet_sign(chart, p)
        elems[core.SIGN_ELEMENT[sg]] += 1
        mods[core.SIGN_MODALITY[sg]] += 1
    for k, v in elems.items():
        f[f"elem_{k}"] = v / len(pts)
    for k, v in mods.items():
        f[f"mod_{k}"] = v / len(pts)
    for k in elems:
        f[f"lagna_{k}"] = 1.0 if core.SIGN_ELEMENT[asc_sign] == k else 0.0
    for k in mods:
        f[f"lagna_{k}"] = 1.0 if core.SIGN_MODALITY[asc_sign] == k else 0.0

    lagna_lord = core.SIGN_LORD[asc_sign]
    f["lagna_lord_str"] = st[lagna_lord]["score"]
    moon_sign_lord = core.SIGN_LORD[core.planet_sign(chart, "Moon")]
    f["moon_sign_lord_str"] = st[moon_sign_lord]["score"]
    f["sun_sign_lord_str"] = st[core.SIGN_LORD[core.planet_sign(chart, "Sun")]]["score"]

    pairs = [("Sun", "Mars"), ("Sun", "Saturn"), ("Sun", "Jupiter"), ("Sun", "Rahu"),
             ("Moon", "Mars"), ("Moon", "Saturn"), ("Moon", "Rahu"), ("Moon", "Jupiter"),
             ("Moon", "Venus"), ("Mars", "Saturn"), ("Mars", "Venus"), ("Mars", "Rahu"),
             ("Venus", "Saturn"), ("Venus", "Jupiter"), ("Mercury", "Saturn"),
             ("Mercury", "Jupiter"), ("Jupiter", "Saturn"), ("Venus", "Rahu")]
    for a, b in pairs:
        f[f"link_{a}_{b}"] = _link(chart, a, b)

    ben = sum(st[p]["score"] for p in core.NATURAL_BENEFIC)
    mal = sum(st[p]["score"] for p in ("Sun", "Mars", "Saturn"))
    f["benefic_balance"] = ben / (ben + mal) if (ben + mal) else 0.5
    f["n_retro"] = sum(1 for p in ("Mars", "Mercury", "Jupiter", "Venus", "Saturn")
                       if chart["planets"][p]["retro"]) / 5.0
    f["n_dignified"] = sum(f[f"{p}_dignified"] for p in _SEVEN) / 7.0
    f["n_debil"] = sum(f[f"{p}_debil"] for p in _SEVEN) / 7.0
    f["n_kendra"] = sum(f[f"{p}_kendra"] for p in _SEVEN) / 7.0
    f["n_dusthana"] = sum(f[f"{p}_dusthana"] for p in _SEVEN) / 7.0
    f["fire_malefics"] = sum(1 for p in ("Sun", "Mars")
                             if core.SIGN_ELEMENT[core.planet_sign(chart, p)] == "fire") / 2.0
    f["sun_in_leo_aries"] = 1.0 if core.planet_sign(chart, "Sun") in (4, 0) else 0.0
    f["mars_in_own_exalt"] = 1.0 if core.planet_sign(chart, "Mars") in (0, 7, 9) else 0.0
    f["sun_mars_both_strong"] = min(st["Sun"]["score"], st["Mars"]["score"])
    f["moon_waxing"] = (1.0 if ((core.lon(chart, "Moon") - core.lon(chart, "Sun")) % 360.0) < 180.0 else 0.0)
    f["moon_sun_sep"] = ((core.lon(chart, "Moon") - core.lon(chart, "Sun")) % 360.0) / 360.0
    return f


def names() -> List[str]:
    # names are chart-independent; build from a canonical dummy chart
    dummy = core.make_chart(0.0, {p: (i * 31.0 + 5.0) for i, p in enumerate(core.SEVEN)}
                            | {"Rahu": 200.0})
    return list(extract(dummy).keys())


def to_vector(feats: Dict[str, float], order: List[str]) -> List[float]:
    return [feats.get(k, 0.0) for k in order]
