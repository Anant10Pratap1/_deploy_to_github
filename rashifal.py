"""
Sanatan Drishti - Rashifal: today's Gochara for each of the 12 Moon signs, for visitors
without an account.

Pure lookup over positions the engine has already calculated (astro_service.compute_sky):
for every Moon sign, which house from it each graha is transiting, and whether that house is
classically favourable for that graha - the same table the members' horoscope uses
(horoscope.FAVORABLE_HOUSES_FROM_MOON, B.V. Raman, Hindu Predictive Astrology, ch. 34).
Chandrashtama (the Moon in the 8th from one's Moon sign) is flagged separately, as in the
member horoscope. No language model: the house themes are the standard bhava significations.
"""

from __future__ import annotations

from typing import Any, Dict, List

SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
         "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
RASHI = ["Mesha", "Vrishabha", "Mithuna", "Karka", "Simha", "Kanya",
         "Tula", "Vrishchika", "Dhanu", "Makara", "Kumbha", "Meena"]

DEVANAGARI = ["मेष", "वृषभ", "मिथुन", "कर्क", "सिंह", "कन्या", "तुला", "वृश्चिक", "धनु", "मकर", "कुंभ", "मीन"]
SIGN_LORD = ["Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Saturn", "Jupiter"]
SLUGS = [f"{r.lower()}-{s.lower()}" for r, s in zip(RASHI, SIGNS)]          # mesha-aries ... meena-pisces


def index_for_slug(slug: str):
    """mesha-aries, mesha or aries (any case) -> 0..11; None if unknown."""
    s = (slug or "").strip().lower()
    for i, (full, r, e) in enumerate(zip(SLUGS, RASHI, SIGNS)):
        if s in (full, r.lower(), e.lower()):
            return i
    return None


# Standard bhava significations, counted from the Moon sign.
HOUSE_THEME = {
    1: "self and health", 2: "money, family and speech", 3: "effort, courage and siblings",
    4: "home, comfort and mother", 5: "children, learning and creativity",
    6: "work, debts, rivals and health", 7: "partner and partnerships",
    8: "obstacles and sudden change", 9: "fortune, teachers and dharma",
    10: "career and reputation", 11: "gains and friends", 12: "expenses, rest and distance",
}

ORDER = ["sun", "moon", "mars", "mercury", "jupiter", "venus", "saturn", "rahu", "ketu"]


def _table() -> Dict[str, set]:
    try:
        import horoscope
        return horoscope.FAVORABLE_HOUSES_FROM_MOON
    except Exception:                     # astropy missing: the same table, kept in step by a test
        return {"sun": {3, 6, 10, 11}, "mars": {3, 6, 10, 11}, "mercury": {2, 4, 6, 8, 10, 11},
                "jupiter": {2, 5, 7, 9, 11}, "venus": {1, 2, 3, 4, 5, 8, 9, 11, 12},
                "saturn": {3, 6, 11}, "rahu": {3, 6, 11}, "ketu": {3, 6, 10, 11}}


def for_sign(moon_sign: str, planets: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Today's Gochara counted from one Moon sign. `planets` = compute_sky()["planets"]."""
    table = _table()
    start = SIGNS.index(moon_sign)
    by_key = {p["key"]: p for p in planets}
    rows, good, bad = [], [], []
    for key in ORDER:
        p = by_key[key]
        house = (SIGNS.index(p["sign"]) - start) % 12 + 1
        fav = None if key == "moon" else house in table[key]
        rows.append({"graha": p["name"], "key": key, "sign": p["sign"], "rashi": RASHI[SIGNS.index(p["sign"])],
                     "house": house, "theme": HOUSE_THEME[house], "favourable": fav,
                     "retrograde": bool(p.get("retrograde"))})
        if fav is True:
            good.append(p["name"])
        elif fav is False:
            bad.append(p["name"])
    moon_house = next(r["house"] for r in rows if r["key"] == "moon")
    return {"moon_sign": moon_sign, "rashi": RASHI[start],
            "moon_house": moon_house, "moon_theme": HOUSE_THEME[moon_house],
            "chandrashtama": moon_house == 8,
            "favourable": good, "unfavourable": bad,
            "score": f"{len(good)} of {len(good) + len(bad)} grahas in classically supportive houses",
            "transits": rows}


def all_signs(sky: Dict[str, Any]) -> Dict[str, Any]:
    return {"computed_at": sky["computed_at"], "ayanamsa": sky["ayanamsa"],
            "signs": [for_sign(s, sky["planets"]) for s in SIGNS],
            "method": ("Gochara from the Moon sign: each graha's transit house counted from your Moon sign, "
                       "judged by the classical favourable-house table (B.V. Raman, Hindu Predictive "
                       "Astrology, ch. 34); Rahu read like Saturn, Ketu like Mars; the Moon by Chandrashtama. "
                       "Positions are today's sidereal (Lahiri) longitudes. A traditional indication, not a "
                       "prediction.")}
