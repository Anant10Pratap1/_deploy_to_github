"""
Sanatan Drishti - numerology (Moolank, Bhagyank, name number).

Pure Python, no astronomy imports, so it is unit-testable anywhere.
astro.py re-exports these names, so existing callers are unchanged.

Stage 2 corrections (Stage 1 finding on master numbers)
-------------------------------------------------------
* NUMBER_PLANET only covers 1-9. reduce_number() kept 11, 22 and 33 as
  "master numbers", so a person born on the 11th or 22nd (about 7% of
  people), or whose date or name total reduced to 11/22/33, got NO ruling
  planet - the report printed "None" or an empty bracket.
* Moolank is the day of birth reduced to a SINGLE digit 1-9 (the site's own
  tooltip says exactly that). 11 -> 2, 22 -> 4, 29 -> 2. Master numbers are
  a Pythagorean-system idea for life-path and name numbers, not for a day.
* Bhagyank and the name number still keep 11/22/33 when they arise (the
  value shown is unchanged), but the planet now comes from the single-digit
  root, and both roots and master flags are returned so a reader sees why.
* Names are scored with the Chaldean letter table. Letters outside A-Z (for
  example Devanagari) cannot be scored; the count of ignored letters is
  returned instead of silently skewing the number.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

MASTER_NUMBERS = (11, 22, 33)

NUMBER_PLANET: Dict[int, str] = {
    1: "Sun",
    2: "Moon",
    3: "Jupiter",
    4: "Rahu",
    5: "Mercury",
    6: "Venus",
    7: "Ketu",
    8: "Saturn",
    9: "Mars",
}

CHALDEAN: Dict[str, int] = {
    "A": 1, "I": 1, "J": 1, "Q": 1, "Y": 1,
    "B": 2, "K": 2, "R": 2,
    "C": 3, "G": 3, "L": 3, "S": 3,
    "D": 4, "M": 4, "T": 4,
    "E": 5, "H": 5, "N": 5, "X": 5,
    "U": 6, "V": 6, "W": 6,
    "O": 7, "Z": 7,
    "F": 8, "P": 8,
}


def digit_sum(text: str) -> int:
    return sum(int(ch) for ch in str(text) if ch.isdigit())


def reduce_number(number: int, keep_master: bool = True) -> int:
    """
    Repeated digit sum down to 1-9. With keep_master (the historical
    behaviour) 11, 22 and 33 are returned as they are; 0 stays 0.
    """
    number = abs(int(number))
    while number > 9 and not (keep_master and number in MASTER_NUMBERS):
        number = sum(int(ch) for ch in str(number))
    return number


def single_digit(number: Optional[int]) -> Optional[int]:
    """The 1-9 root of any number (11 -> 2, 22 -> 4, 33 -> 6), None for None/0."""
    if not number:
        return None
    return reduce_number(number, keep_master=False)


def planet_for(number: Optional[int]) -> Optional[str]:
    root = single_digit(number)
    return NUMBER_PLANET.get(root) if root else None


def calculate_numerology(name: str, birth_datetime) -> Dict[str, Any]:
    moolank = reduce_number(birth_datetime.day, keep_master=False)

    date_string = (
        f"{birth_datetime.day:02d}"
        f"{birth_datetime.month:02d}"
        f"{birth_datetime.year:04d}"
    )
    bhagyank = reduce_number(digit_sum(date_string))

    total = 0
    counted = 0
    ignored = 0
    for ch in (name or "").upper():
        if ch in CHALDEAN:
            total += CHALDEAN[ch]
            counted += 1
        elif ch.isalpha():
            ignored += 1          # a letter we cannot score (non-Latin script)

    name_number = reduce_number(total) if total > 0 else None

    return {
        "moolank": moolank,
        "bhagyank": bhagyank,
        "name_number": name_number,
        "moolank_planet": planet_for(moolank),
        "bhagyank_planet": planet_for(bhagyank),
        "name_planet": planet_for(name_number),
        # why a number looks the way it does
        "bhagyank_root": single_digit(bhagyank),
        "name_root": single_digit(name_number),
        "bhagyank_is_master": bhagyank in MASTER_NUMBERS,
        "name_is_master": name_number in MASTER_NUMBERS,
        "name_letters_counted": counted,
        "name_letters_ignored": ignored,
    }


def describe(value: Optional[int], planet: Optional[str], root: Optional[int] = None,
             is_master: bool = False) -> str:
    """
    Human-readable text for one number, used by the report and the model's
    fact block so a missing value never prints as "None (None)" and a master
    number is shown with the root that selects its planet.

        describe(6, "Venus")                  -> "6 (Venus)"
        describe(33, "Venus", 6, True)        -> "33, a master number, read as 6 (Venus)"
        describe(None, None)                  -> "not calculated"
    """
    if value is None:
        return "not calculated (no letters this method can score)"
    if is_master and root is not None:
        return f"{value}, a master number, read as {root} ({planet})"
    return f"{value} ({planet})"
