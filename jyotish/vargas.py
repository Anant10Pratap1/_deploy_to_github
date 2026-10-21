"""
Divisional charts (vargas) by the Parashari rules (BPHS ch. 6-7).

`varga_sign(lon, n)` returns the sign index 0-11 that a sidereal
longitude falls in for divisional chart Dn.  Boundaries are snapped
(precision.snap) so a longitude of 9.9999999999999 in a 10-degree cell
cannot flip by floating-point noise.
"""

from __future__ import annotations

from typing import Callable, Dict, List

from . import precision as P

SUPPORTED = [1, 2, 3, 4, 7, 9, 10, 12, 16, 20, 24, 27, 30, 40, 45, 60]

NAMES = {1: "Rashi", 2: "Hora", 3: "Drekkana", 4: "Chaturthamsa", 7: "Saptamsa",
         9: "Navamsa", 10: "Dasamsa", 12: "Dwadasamsa", 16: "Shodasamsa",
         20: "Vimshamsa", 24: "Siddhamsa", 27: "Bhamsa", 30: "Trimsamsa",
         40: "Khavedamsa", 45: "Akshavedamsa", 60: "Shashtiamsa"}

MEANING = {1: "the body and overall life", 2: "wealth", 3: "siblings and courage",
           4: "property and fortune", 7: "children", 9: "marriage, dharma, inner strength",
           10: "career and public standing", 12: "parents and lineage",
           16: "vehicles and comforts", 20: "spiritual practice", 24: "learning",
           27: "innate strengths and weaknesses", 30: "afflictions and character flaws",
           40: "maternal-line effects", 45: "paternal-line effects",
           60: "subtle past-life karma (needs a verified birth time)"}


def _movable(s): return s % 3 == 0
def _fixed(s): return s % 3 == 1
def _odd(s): return s % 2 == 0      # Aries (0) is an odd (masculine) sign


def _cell(deg: float, size: float, count: int) -> int:
    """Cell number of `deg` (0..30) when the sign is cut into `count` equal parts."""
    return max(0, min(count - 1, P.cell_index(deg, 30.0, count)))


# Trimsamsa boundaries: (upper bound deg, ruler sign index)
_TRIM_ODD = [(5, 0), (10, 10), (18, 8), (25, 2), (30, 6)]     # Mars, Saturn, Jupiter, Mercury, Venus
_TRIM_EVEN = [(5, 1), (12, 5), (20, 11), (25, 9), (30, 7)]    # Venus, Mercury, Jupiter, Saturn, Mars


def varga_sign(longitude: float, n: int) -> int:
    sign, deg = P.sign_position(longitude)
    if n == 1:
        return sign
    if n == 2:
        first_half = deg < 15.0
        sun_hora = (first_half and _odd(sign)) or (not first_half and not _odd(sign))
        return 4 if sun_hora else 3                       # Leo : Cancer
    if n == 3:
        return (sign + 4 * _cell(deg, 10.0, 3)) % 12
    if n == 4:
        return (sign + 3 * _cell(deg, 7.5, 4)) % 12
    if n == 7:
        start = sign if _odd(sign) else (sign + 6) % 12
        return (start + _cell(deg, 30.0 / 7.0, 7)) % 12
    if n == 9:
        return P.cell_index(P.norm360(longitude), 360.0, 108) % 12
    if n == 10:
        start = sign if _odd(sign) else (sign + 8) % 12
        return (start + _cell(deg, 3.0, 10)) % 12
    if n == 12:
        return (sign + _cell(deg, 2.5, 12)) % 12
    if n == 16:
        start = {0: 0, 1: 4, 2: 8}[sign % 3]
        return (start + _cell(deg, 30.0 / 16.0, 16)) % 12
    if n == 20:
        start = {0: 0, 1: 8, 2: 4}[sign % 3]
        return (start + _cell(deg, 1.5, 20)) % 12
    if n == 24:
        start = 4 if _odd(sign) else 3
        return (start + _cell(deg, 1.25, 24)) % 12
    if n == 27:
        start = {0: 0, 1: 3, 2: 6, 3: 9}[sign % 4]
        return (start + _cell(deg, 30.0 / 27.0, 27)) % 12
    if n == 30:
        table = _TRIM_ODD if _odd(sign) else _TRIM_EVEN
        for upper, ruler in table:
            if deg < upper:
                return ruler
        return table[-1][1]
    if n == 40:
        start = 0 if _odd(sign) else 6
        return (start + _cell(deg, 0.75, 40)) % 12
    if n == 45:
        start = {0: 0, 1: 4, 2: 8}[sign % 3]
        return (start + _cell(deg, 30.0 / 45.0, 45)) % 12
    if n == 60:
        return (sign + _cell(deg, 0.5, 60)) % 12
    raise ValueError(f"unsupported varga D{n}")


def varga_chart(chart: Dict, n: int) -> Dict:
    """Divisional lagna sign and every graha's divisional sign."""
    return {
        "varga": n,
        "name": NAMES[n],
        "lagna_sign": varga_sign(chart["asc"], n),
        "signs": {p: varga_sign(b["lon"], n) for p, b in chart["planets"].items()},
    }


def vargottama(chart: Dict) -> List[str]:
    """Grahas in the same sign in D1 and D9 (a classical strength marker)."""
    return [p for p, b in chart["planets"].items()
            if varga_sign(b["lon"], 1) == varga_sign(b["lon"], 9)]


def all_vargas(chart: Dict, which=None) -> Dict[int, Dict]:
    return {n: varga_chart(chart, n) for n in (which or SUPPORTED)}
