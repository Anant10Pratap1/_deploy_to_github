"""
Vimshottari dasha, three levels (Maha -> Antar -> Pratyantar), plus the
Moon-nakshatra arithmetic done with explicit boundary handling.

Year length
-----------
Classical texts say "years" without fixing the day count.  Software
differs: 365.25 (most Indian software), 365.2425, or the sidereal year
365.256363.  The engine's existing dasha uses 365.2425, so that is the
default here, and `year_days` is a parameter.  The choice shifts a date
~100 years out by under 2 days per 20 years of dasha time; period
ORDER and PROPORTIONS are unaffected.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from . import precision as P
from .core import DASHA_SEQUENCE, DASHA_YEARS

DEFAULT_YEAR_DAYS = 365.2425
TOTAL = 120.0


def moon_balance(moon_sidereal: float) -> Dict:
    """Birth dasha lord and balance (years) from the Moon's sidereal longitude."""
    nk = P.nakshatra_position(moon_sidereal)
    lord = DASHA_SEQUENCE[nk["index"] % 9]
    years = DASHA_YEARS[lord]
    frac = min(max(nk["fraction_elapsed"], 0.0), 1.0)
    return {"lord": lord, "elapsed_fraction": frac, "years": years,
            "balance_years": years * (1.0 - frac), "nakshatra": nk}


def _rotate(lord: str) -> List[str]:
    i = DASHA_SEQUENCE.index(lord)
    return DASHA_SEQUENCE[i:] + DASHA_SEQUENCE[:i]


def _subdivide(parent_lord: str, start: datetime, duration_days: float,
               depth: int, level: int, year_days: float) -> List[Dict]:
    """Sub-periods of a parent period: proportional to each lord's years / 120."""
    out: List[Dict] = []
    cur = start
    for lord in _rotate(parent_lord):
        d = duration_days * DASHA_YEARS[lord] / TOTAL
        end = cur + timedelta(days=d)
        node = {"level": level, "lord": lord, "start": cur, "end": end, "days": d}
        if level < depth:
            node["children"] = _subdivide(lord, cur, d, depth, level + 1, year_days)
        out.append(node)
        cur = end
    return out


def timeline(birth: datetime, moon_sidereal: float, depth: int = 3,
             year_days: float = DEFAULT_YEAR_DAYS, horizon_years: float = 120.0) -> List[Dict]:
    """
    Mahadasha list from birth. The first mahadasha is the *balance* of the
    birth lord's period (its start is back-dated so sub-periods keep exact
    proportions, as all standard software does).
    """
    if depth < 1 or depth > 3:
        raise ValueError("depth must be 1..3")
    # Work on the true instant (UTC) and show every boundary in the birth's own zone: adding
    # days to a zone-aware local time is wall-clock arithmetic, which shifts a boundary by up
    # to an hour when the offset differs (daylight saving, wartime time).
    zone = birth.tzinfo
    if zone is not None:
        naive_utc = birth.astimezone(timezone.utc).replace(tzinfo=None)
        tl = timeline(naive_utc, moon_sidereal, depth, year_days, horizon_years)
        _to_zone(tl, zone)
        return tl
    mb = moon_balance(moon_sidereal)
    first = mb["lord"]
    full_days = mb["years"] * year_days
    first_start = birth - timedelta(days=full_days * mb["elapsed_fraction"])
    seq = _rotate(first)
    out: List[Dict] = []
    cur = first_start
    for lord in seq + seq:                 # 18 periods: more than 120 years
        d = DASHA_YEARS[lord] * year_days
        end = cur + timedelta(days=d)
        node = {"level": 1, "lord": lord, "start": cur, "end": end, "days": d}
        if depth > 1:
            node["children"] = _subdivide(lord, cur, d, depth, 2, year_days)
        out.append(node)
        cur = end
        if (cur - birth).days > horizon_years * year_days:
            break
    return out


def _to_zone(nodes: List[Dict], zone) -> None:
    for n in nodes:
        n["start"] = n["start"].replace(tzinfo=timezone.utc).astimezone(zone)
        n["end"] = n["end"].replace(tzinfo=timezone.utc).astimezone(zone)
        if "children" in n:
            _to_zone(n["children"], zone)


def find_period(tl: List[Dict], when: datetime, depth: int = 3) -> List[Dict]:
    """Chain [maha, antar, pratyantar] active at `when` (empty if outside)."""
    chain: List[Dict] = []
    level_nodes = tl
    while level_nodes and len(chain) < depth:
        hit = None
        for n in level_nodes:
            if n["start"] <= when < n["end"]:
                hit = n
                break
        if hit is None:
            break
        chain.append(hit)
        level_nodes = hit.get("children", [])
    return chain


def flatten(tl: List[Dict], level: int) -> List[Dict]:
    """All periods at a level (1,2,3) in time order."""
    out = []

    def walk(nodes):
        for n in nodes:
            if n["level"] == level:
                out.append(n)
            elif "children" in n:
                walk(n["children"])
    walk(tl)
    return out


def periods_between(tl: List[Dict], start: datetime, end: datetime, level: int = 2) -> List[Dict]:
    return [n for n in flatten(tl, level) if n["end"] > start and n["start"] < end]


def label(chain: List[Dict]) -> str:
    return "-".join(n["lord"] for n in chain)
