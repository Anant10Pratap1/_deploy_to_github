"""
Graha strength - an *indicative* classical score in 0..1.

This is deliberately NOT a full Shadbala (which needs Ishta/Kashta,
Kala bala sub-parts such as Natonnata, Paksha, Tribhaga, Abda, Masa,
Vara, Hora, Ayana and Yuddha).  It combines the components that can be
computed exactly and defended from the chart's positions alone:

  sthana   dignity (exalt/own/friend/...) + uchcha-bala distance from the
           debilitation point + vargottama bonus
  dig      directional strength (distance from the powerless house)
  kendra   kendra / panapara / apoklima placement
  naisarg  natural strength (Sun strongest ... Saturn weakest)
  cheshta  retrogression / speed factor (non-luminaries)
  drik     benefic-minus-malefic aspect balance received
  combust  penalty for proximity to the Sun, orbs per BPHS tradition

Weights are fixed constants below (a classical-prior choice, not fitted),
so a reader can audit every number.
"""

from __future__ import annotations

from typing import Dict

from . import core, precision as P, vargas

WEIGHTS = {"sthana": 0.30, "dig": 0.12, "kendra": 0.12, "naisarg": 0.10,
           "cheshta": 0.12, "drik": 0.12, "uchcha": 0.12}


def uchcha_bala(planet: str, longitude: float) -> float:
    """0..1: 1 at the exaltation point, 0 at the debilitation point."""
    if planet not in core.EXALT:
        return 0.5
    s, d = core.DEBIL[planet]
    deb_point = s * 30.0 + d
    return abs(P.norm180(longitude - deb_point)) / 180.0


def dig_bala(planet: str, house: int) -> float:
    if planet not in core.DIG_BALA_HOUSE:
        return 0.5
    best = core.DIG_BALA_HOUSE[planet]
    worst = (best + 6 - 1) % 12 + 1
    diff = min((house - worst) % 12, (worst - house) % 12)
    return diff / 6.0


def kendradi_bala(house: int) -> float:
    if house in core.KENDRA:
        return 1.0
    if house in core.PANAPARA:
        return 0.55
    return 0.25


def cheshta_bala(planet: str, retro: bool, speed) -> float:
    if planet in ("Sun", "Moon"):
        return 0.6
    if planet in ("Rahu", "Ketu"):
        return 0.5
    base = 0.85 if retro else 0.5
    if speed is not None and not retro:
        # slow (near stationary) direct planets are treated as strong, fast ones as ordinary
        mean = {"Mercury": 1.2, "Venus": 1.2, "Mars": 0.52, "Jupiter": 0.083, "Saturn": 0.033}[planet]
        ratio = min(abs(speed) / mean, 2.0)
        base = max(0.25, min(0.75, 0.75 - 0.25 * ratio))
    return base


def combustion_factor(chart: Dict, planet: str) -> float:
    """1.0 = free; reduced linearly inside the combustion orb."""
    if planet in ("Sun", "Rahu", "Ketu"):
        return 1.0
    b = chart["planets"][planet]
    orb = COMB(planet, b["retro"])
    sep = core.angular_distance(b["lon"], core.lon(chart, "Sun"))
    if sep >= orb:
        return 1.0
    return 0.55 + 0.45 * (sep / orb)


def COMB(planet: str, retro: bool) -> float:
    if retro and planet in core.COMBUST_ORB_RETRO:
        return core.COMBUST_ORB_RETRO[planet]
    return core.COMBUST_ORB[planet]


def aspect_balance(chart: Dict, planet: str) -> float:
    """0..1: benefic aspects received push up, malefic push down (0.5 neutral)."""
    tgt = core.planet_sign(chart, planet)
    score = 0.0
    for q, b in chart["planets"].items():
        if q == planet:
            continue
        if core.aspects_sign(q, core.sign_of(b["lon"]), tgt):
            score += 0.25 if q in core.NATURAL_BENEFIC else -0.2
    # conjunctions (same sign, within 10 degrees) act too
    for q, b in chart["planets"].items():
        if q != planet and core.sign_of(b["lon"]) == tgt and \
           core.angular_distance(b["lon"], core.lon(chart, planet)) < 10.0:
            score += 0.2 if q in core.NATURAL_BENEFIC else -0.15
    return max(0.0, min(1.0, 0.5 + score))


def planet_strength(chart: Dict, planet: str, smap: Dict[str, int] | None = None) -> Dict:
    smap = smap or core.sign_map(chart)
    b = chart["planets"][planet]
    house = core.planet_house(chart, planet)
    dg = core.dignity(planet, b["lon"], smap)
    sthana = core.DIGNITY_SCORE[dg]
    if vargas.varga_sign(b["lon"], 1) == vargas.varga_sign(b["lon"], 9):
        sthana = min(1.0, sthana + 0.1)
    comps = {
        "sthana": sthana,
        "uchcha": uchcha_bala(planet, b["lon"]),
        "dig": dig_bala(planet, house),
        "kendra": kendradi_bala(house),
        "naisarg": core.NAISARGIKA.get(planet, 30.0) / 60.0,
        "cheshta": cheshta_bala(planet, b["retro"], b.get("speed")),
        "drik": aspect_balance(chart, planet),
    }
    raw = sum(WEIGHTS[k] * v for k, v in comps.items())
    comb = combustion_factor(chart, planet)
    total = max(0.0, min(1.0, raw * comb))
    return {"planet": planet, "score": total, "dignity": dg, "house": house,
            "components": comps, "combust_factor": comb}


def all_strengths(chart: Dict) -> Dict[str, Dict]:
    smap = core.sign_map(chart)
    return {p: planet_strength(chart, p, smap) for p in chart["planets"]}


def house_strength(chart: Dict, house: int, strengths: Dict[str, Dict] | None = None) -> Dict:
    """
    Bhava strength 0..1 : lord strength (45%), lord placement (15%),
    occupants (benefic +, malefic -) and aspects received (20% + 20%).
    """
    strengths = strengths or all_strengths(chart)
    asc = chart["asc"]
    lord = core.lord_of_house(asc, house)
    ls = strengths[lord]["score"]
    lh = strengths[lord]["house"]
    place = 1.0 if lh in core.KENDRA | core.TRIKONA else (0.2 if lh in core.DUSTHANA else 0.55)
    if lh == house:
        place = max(place, 0.8)
    tgt_sign = core.sign_in_house(asc, house)
    occ = 0.5
    asp = 0.5
    for p, b in chart["planets"].items():
        ps = core.sign_of(b["lon"])
        if ps == tgt_sign:
            occ += (0.15 if p in core.NATURAL_BENEFIC else -0.1) * (0.5 + strengths[p]["score"])
        if p != lord and core.aspects_sign(p, ps, tgt_sign) and ps != tgt_sign:
            asp += (0.15 if p in core.NATURAL_BENEFIC else -0.1) * (0.5 + strengths[p]["score"])
    occ = max(0.0, min(1.0, occ))
    asp = max(0.0, min(1.0, asp))
    score = 0.45 * ls + 0.15 * place + 0.2 * occ + 0.2 * asp
    return {"house": house, "sign": tgt_sign, "lord": lord, "score": max(0.0, min(1.0, score)),
            "lord_house": lh, "lord_strength": ls}
