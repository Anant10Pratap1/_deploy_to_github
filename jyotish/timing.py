"""
Life-area timing: which periods the tradition marks as favourable for a
theme (career change, marriage/partnership, wealth, education, children,
relocation), from two classical signals combined:

  1. DASHA  - is the running Maha/Antar/Pratyantar lord connected to the
              houses and significators of that theme?
  2. TRANSIT - the K.N. Rao "double transit" idea: Jupiter AND Saturn
              both influencing (by position or graha drishti) the sign of
              the theme's house or the sign of its lord.

Each signal is a number in 0..1; the monthly score is a fixed blend.
The output is a ranked set of windows with the reasons spelled out - it
is a traditional timing INDICATION, not a prediction of fact, and the
backtest tools in ml.py exist precisely so that a user can check how
often such windows coincided with their real events.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from . import core, dasha as D, ephem_approx, precision as P, strength as S

# area -> {houses: {house: weight}, karakas: [...], label}
AREAS: Dict[str, Dict] = {
    "career": {"label": "career advancement / job change",
               "houses": {10: 1.0, 6: 0.5, 2: 0.4, 11: 0.6}, "karakas": ["Sun", "Saturn", "Mercury"]},
    "marriage": {"label": "marriage / committed partnership",
                 "houses": {7: 1.0, 2: 0.4, 11: 0.4, 5: 0.3}, "karakas": ["Venus", "Jupiter"]},
    "wealth": {"label": "income and savings growth",
               "houses": {2: 1.0, 11: 1.0, 5: 0.4, 9: 0.4}, "karakas": ["Jupiter", "Venus"]},
    "education": {"label": "study / skills / examinations",
                  "houses": {4: 0.7, 5: 1.0, 9: 0.7}, "karakas": ["Mercury", "Jupiter"]},
    "children": {"label": "children / creative projects",
                 "houses": {5: 1.0, 9: 0.4, 2: 0.3}, "karakas": ["Jupiter"]},
    "relocation": {"label": "foreign travel / relocation",
                   "houses": {12: 1.0, 9: 0.6, 3: 0.4, 4: 0.3}, "karakas": ["Rahu", "Moon"]},
}

DASHA_W = 0.55
TRANSIT_W = 0.45
LEVEL_W = (0.35, 0.40, 0.25)


def relevance(chart: Dict, planet: str, area: str,
              strengths: Optional[Dict[str, Dict]] = None, _depth: int = 0) -> Tuple[float, List[str]]:
    """0..1 connection of `planet` with the houses/significators of `area`, with reasons."""
    spec = AREAS[area]
    strengths = strengths or S.all_strengths(chart)
    asc = chart["asc"]
    psign = core.planet_sign(chart, planet)
    phouse = core.planet_house(chart, planet)
    score = 0.0
    why: List[str] = []
    for h, w in spec["houses"].items():
        if planet in core.PLANETS[:7] and core.lord_of_house(asc, h) == planet:
            score += 0.5 * w
            why.append(f"rules house {h}")
        if phouse == h:
            score += 0.35 * w
            why.append(f"sits in house {h}")
        tgt = core.sign_in_house(asc, h)
        if psign != tgt and core.aspects_sign(planet, psign, tgt):
            score += 0.2 * w
            why.append(f"aspects house {h}")
    if planet in spec["karakas"]:
        score += 0.35
        why.append(f"natural significator ({core.KARAKA_THEMES[planet].split(',')[0]})")
    if planet in ("Rahu", "Ketu") and _depth == 0:
        disp = core.SIGN_LORD[psign]
        dscore, dwhy = relevance(chart, disp, area, strengths, 1)
        if dscore > 0:
            score += 0.5 * dscore
            why.append(f"acts through its dispositor {disp} ({'; '.join(dwhy[:2])})")
    score = min(1.0, score)
    strength = strengths[planet]["score"]
    final = score * (0.6 + 0.4 * strength)
    return min(1.0, final), why


def dasha_score(chart: Dict, area: str, chain: List[Dict],
                strengths: Dict[str, Dict], cache: Dict) -> Tuple[float, List[str]]:
    total = 0.0
    notes: List[str] = []
    for lvl, node in enumerate(chain):
        key = (area, node["lord"])
        if key not in cache:
            cache[key] = relevance(chart, node["lord"], area, strengths)
        r, why = cache[key]
        total += LEVEL_W[lvl] * r
        if r > 0.3 and why:
            nm = ("Mahadasha", "Antardasha", "Pratyantar")[lvl]
            notes.append(f"{nm} {node['lord']}: {', '.join(why[:3])}")
    wsum = sum(LEVEL_W[: len(chain)]) or 1.0
    return total / wsum, notes


def _supports(planet: str, planet_sign: int, targets: List[int]) -> bool:
    for t in targets:
        if planet_sign == t or core.aspects_sign(planet, planet_sign, t):
            return True
    return False


def transit_score(chart: Dict, area: str, positions: Dict[str, float]) -> Tuple[float, List[str]]:
    spec = AREAS[area]
    asc = chart["asc"]
    primary = max(spec["houses"], key=lambda h: spec["houses"][h])
    targets = [core.sign_in_house(asc, primary)]
    lord = core.lord_of_house(asc, primary)
    targets.append(core.planet_sign(chart, lord))
    # secondary houses count too, at lower weight via the 'secondary' flag below
    secondary = [core.sign_in_house(asc, h) for h, w in spec["houses"].items() if h != primary and w >= 0.5]
    jp = _supports("Jupiter", core.sign_of(positions["Jupiter"]), targets)
    sa = _supports("Saturn", core.sign_of(positions["Saturn"]), targets)
    jp2 = _supports("Jupiter", core.sign_of(positions["Jupiter"]), secondary) if secondary else False
    sa2 = _supports("Saturn", core.sign_of(positions["Saturn"]), secondary) if secondary else False
    jv = 1.0 if jp else (0.4 if jp2 else 0.0)
    sv = 1.0 if sa else (0.4 if sa2 else 0.0)
    score = 0.35 * jv + 0.25 * sv + 0.40 * jv * sv
    why = []
    jsig = P.SIGNS[core.sign_of(positions["Jupiter"])]
    ssig = P.SIGNS[core.sign_of(positions["Saturn"])]
    if jp:
        why.append(f"transit Jupiter in {jsig} influences house {primary} or its lord")
    elif jp2:
        why.append(f"transit Jupiter in {jsig} touches a supporting house")
    if sa:
        why.append(f"transit Saturn in {ssig} influences house {primary} or its lord")
    elif sa2:
        why.append(f"transit Saturn in {ssig} touches a supporting house")
    if jp and sa:
        why.append("double transit (Jupiter + Saturn) present")
    # nodal axis on the primary house sign
    for node in ("Rahu", "Ketu"):
        if core.sign_of(positions[node]) == targets[0]:
            score = min(1.0, score + 0.1)
            why.append(f"{node} transits the sign of house {primary}")
    return min(1.0, score), why


def month_starts(start: datetime, months: int) -> List[datetime]:
    y, m = start.year, start.month
    out = []
    for _ in range(months):
        out.append(datetime(y, m, 1))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def scan(chart: Dict, area: str, start: datetime, months: int = 120,
         positions_fn: Callable[[datetime], Dict[str, float]] = ephem_approx.positions_at,
         tl: Optional[List[Dict]] = None) -> List[Dict]:
    """Monthly scores over a horizon. Needs chart['birth'] (naive local datetime)."""
    birth = chart.get("birth")
    if birth is None:
        raise ValueError("chart needs a 'birth' datetime for dasha timing")
    moon = core.lon(chart, "Moon")
    tl = tl or D.timeline(birth, moon, depth=3)
    strengths = S.all_strengths(chart)
    cache: Dict = {}
    rows = []
    for ms in month_starts(start, months):
        mid = ms + timedelta(days=14)
        chain = D.find_period(tl, mid, depth=3)
        if not chain:
            continue
        ds, dnotes = dasha_score(chart, area, chain, strengths, cache)
        ts, tnotes = transit_score(chart, area, positions_fn(mid))
        rows.append({"month": ms, "score": DASHA_W * ds + TRANSIT_W * ts,
                     "dasha_score": ds, "transit_score": ts,
                     "dasha": D.label(chain), "reasons": dnotes + tnotes})
    return rows


def windows(rows: List[Dict], top_quantile: float = 0.8, min_len: int = 1,
            max_windows: int = 6) -> List[Dict]:
    """Merge consecutive high-scoring months into windows, ranked by peak score."""
    if not rows:
        return []
    scores = sorted(r["score"] for r in rows)
    thr = scores[min(len(scores) - 1, int(top_quantile * len(scores)))]
    out: List[Dict] = []
    cur: List[Dict] = []

    def flush():
        if len(cur) >= min_len:
            peak = max(cur, key=lambda r: r["score"])
            out.append({
                "start": cur[0]["month"], "end": _month_end(cur[-1]["month"]),
                "months": len(cur), "peak_month": peak["month"],
                "peak_score": peak["score"], "mean_score": sum(r["score"] for r in cur) / len(cur),
                "dasha": peak["dasha"], "reasons": peak["reasons"][:5],
            })
    prev_month = None
    for r in rows:
        if r["score"] >= thr:
            if cur and prev_month is not None and _months_between(prev_month, r["month"]) > 1:
                flush()
                cur = []
            cur.append(r)
            prev_month = r["month"]
        else:
            if cur:
                flush()
                cur = []
                prev_month = None
    if cur:
        flush()
    out.sort(key=lambda w: -w["peak_score"])
    return out[:max_windows]


def _months_between(a: datetime, b: datetime) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def _month_end(d: datetime) -> datetime:
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return datetime(y, m, 1) - timedelta(days=1)


def precision_note(start: datetime, months: int, approximate: bool = True) -> Dict:
    """
    What a customer (and the language model) may and may not conclude from a
    forecast. `approximate` is False only when a caller supplies its own,
    higher-precision positions_fn.
    """
    end_year = start.year + (start.month - 1 + months) // 12
    beyond = approximate and end_year > ephem_approx.VALID_YEARS[1]
    note = {
        "resolution": "calendar month (planet positions sampled on the 15th)",
        "positions": ("approximate Keplerian elements, accurate to about 0.2 degrees for Jupiter/Saturn"
                      if approximate else "caller-supplied positions"),
        "max_error_deg": (max(ephem_approx.ACCURACY_BOUNDS_DEG[p] for p in ("Jupiter", "Saturn"))
                          if approximate else None),
        "valid_years": list(ephem_approx.VALID_YEARS) if approximate else None,
        "beyond_validity": bool(beyond),
        "statement": (
            "Windows are month-level indications. A planet that changes sign within about two weeks of "
            "the 15th can place a window one month early or late, so treat the edges of a window as "
            "approximate. They are traditional timing indications, not predictions of fact."
            + (" Part of this horizon lies beyond the 2050 limit of the position model, so later "
               "windows are less reliable." if beyond else "")),
    }
    return note


def forecast(chart: Dict, area: str, start: datetime, months: int = 120, **kw) -> Dict:
    rows = scan(chart, area, start, months, **kw)
    return {"area": area, "label": AREAS[area]["label"], "rows": rows,
            "windows": windows(rows), "start": start, "months": months,
            "precision": precision_note(start, months, approximate="positions_fn" not in kw)}
