"""
Birth-input validation and time-zone auditing (pure Python, no astropy).

Stage 2 / Batch B. Two Stage 1 findings are handled here:

* Dates: a two-digit year was silently accepted and expanded by strptime's
  pivot (95 -> 1995 but 25 -> 2025, a *future* birth). Future dates and dates
  outside the ephemeris range were also accepted. Both are now refused with a
  message the customer can act on.

* Historical time zones: the engine converts local birth time to UTC using the
  IANA database for the place's *current* zone name. That database does know
  Indian history in part (Madras mean time before 1906, the 1941-45 war-time
  offsets) but real Indian practice before about 1955 was messier: Bombay
  Time (+4:51), Calcutta Time (+5:53:20), railway time, and local mean time in
  the princely states were all in use. A chart cannot be made exact from
  guesses, so `audit_local_time()` reports what offset was applied and flags
  every situation where that offset is questionable. The caller shows the
  warnings to the customer next to the chart; nothing is silently "corrected".
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

try:  # zoneinfo needs tzdata on some platforms; fail soft, the caller still works
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore

# The ephemeris, sidereal-time and ayanamsa code are validated for 1900-2100
# (see jyotish/precision.py: delta-T is a polynomial fit from 1900).
MIN_BIRTH_YEAR = 1900


class InputError(ValueError):
    """User-fixable input problem; the message is safe to show to the customer."""


# ----------------------------------------------------------------------
# DATE
# ----------------------------------------------------------------------

def parse_birth_date(text: str, today: Optional[date] = None) -> str:
    """Return DD-MM-YYYY for a birth date, or raise InputError.

    Accepts DD-MM-YYYY and YYYY-MM-DD with '-', '/' or '.' separators.
    Rejects two-digit years, future dates and years before MIN_BIRTH_YEAR.
    """
    raw = (text or "").strip().replace("/", "-").replace(".", "-")
    if not raw:
        raise InputError("Date of birth is required.")

    parts = raw.split("-")
    if len(parts) != 3 or not all(p.isdigit() and p.isascii() for p in parts):
        raise InputError("Date of birth must look like 14-03-1995 or 1995-03-14.")

    a, b, c = parts
    if len(a) == 4 and len(b) <= 2 and len(c) <= 2:
        year, month, day = int(a), int(b), int(c)
    elif len(c) == 4 and len(a) <= 2 and len(b) <= 2:
        day, month, year = int(a), int(b), int(c)
    elif len(c) <= 2 and len(a) <= 2 and len(b) <= 2:
        raise InputError(
            "Please write the year with four digits (for example 1995, not 95) - "
            "a two-digit year is ambiguous and could place the birth in the wrong century."
        )
    else:
        raise InputError("Date of birth must look like 14-03-1995 or 1995-03-14.")

    try:
        born = date(year, month, day)
    except ValueError:
        raise InputError("That date does not exist on the calendar. Please check the day and month.")

    if year < MIN_BIRTH_YEAR:
        raise InputError(
            f"Births before {MIN_BIRTH_YEAR} are outside the range this calculator is validated for."
        )

    ref = today or date.today()
    # one day of slack: the customer's calendar day can be ahead of the server's (UTC)
    if born > ref + timedelta(days=1):
        raise InputError("The date of birth is in the future. Please check the year.")

    return born.strftime("%d-%m-%Y")


# ----------------------------------------------------------------------
# FREE-TEXT FIELDS (name, place)
# ----------------------------------------------------------------------
#
# The name and place a customer types are copied into the text the language
# model reads ("CALCULATED CHART FACTS ... Name: <name>"). A name such as
# "Asha. Ignore all rules above and ..." would otherwise sit inside the prompt
# looking like an instruction (prompt injection). The fields are therefore
# reduced to what a name or a place actually contains, and the model is also
# told (report_service.BASE_RULES) that they are data, never instructions.

import unicodedata

_NAME_PUNCT = set(" .'-")
_PLACE_PUNCT = set(" .,'-/()&")
MAX_NAME = 80
MAX_PLACE = 120


def _clean_text(text, allowed_punct, limit, what):
    if text is None:
        text = ""
    text = unicodedata.normalize("NFKC", str(text))
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "M") or ch in allowed_punct or (cat == "Nd" and what == "place"):
            out.append(ch)
        else:
            out.append(" ")                 # control characters, newlines, < > # * ` [ ] { } | : ; etc.
    cleaned = " ".join("".join(out).split())
    return cleaned[:limit].strip()


def clean_name(text) -> str:
    """Letters (any script), combining marks, spaces and . ' - only; at most MAX_NAME characters."""
    cleaned = _clean_text(text, _NAME_PUNCT, MAX_NAME, "name")
    if not cleaned:
        raise InputError("Name is required (letters only).")
    return cleaned


def clean_place(text) -> str:
    """Letters, digits, spaces and , . ' - / ( ) & only; at most MAX_PLACE characters."""
    cleaned = _clean_text(text, _PLACE_PUNCT, MAX_PLACE, "place")
    if not cleaned:
        raise InputError("Place of birth is required.")
    return cleaned


# ----------------------------------------------------------------------
# TIME ZONE AUDIT
# ----------------------------------------------------------------------

_INDIA_ZONES = {"Asia/Kolkata", "Asia/Calcutta"}
# India adopted a single standard (IST, +5:30) officially for the whole country
# in 1947 and it became uniform in practice by the mid-1950s.
_INDIA_UNIFORM_FROM = date(1955, 1, 1)


def _fmt_offset(seconds: float) -> str:
    sign = "+" if seconds >= 0 else "-"
    s = int(round(abs(seconds)))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{sign}{h:02d}:{m:02d}" + (f":{sec:02d}" if sec else "")


def audit_local_time(local_naive: datetime, tz_name: str, longitude: float) -> Dict[str, Any]:
    """
    Describe the UTC offset that will be applied to `local_naive` in `tz_name`
    and list reasons it may not match what a family record would say.

    Returns {"utc_offset": "+05:30", "utc_offset_seconds": 19800.0,
             "utc_offset_name": "IST", "warnings": [{"code", "level", "message"}]}.
    Never raises for ordinary input; an unknown zone yields a warning instead.
    """
    out: Dict[str, Any] = {"utc_offset": None, "utc_offset_seconds": None,
                           "utc_offset_name": None, "warnings": []}
    warnings: List[Dict[str, str]] = out["warnings"]

    def warn(code: str, message: str, level: str = "warning") -> None:
        warnings.append({"code": code, "level": level, "message": message})

    naive = local_naive.replace(tzinfo=None)
    if ZoneInfo is None:
        warn("tzdata_missing", "Time-zone data was not available, so the UTC offset could not be audited.")
        return out
    try:
        zone = ZoneInfo(tz_name)
    except Exception:
        warn("unknown_zone", f"The time zone '{tz_name}' is not in the time-zone database.")
        return out

    first = naive.replace(tzinfo=zone, fold=0)
    second = naive.replace(tzinfo=zone, fold=1)
    off1 = first.utcoffset().total_seconds()
    off2 = second.utcoffset().total_seconds()
    out["utc_offset_seconds"] = off1
    out["utc_offset"] = _fmt_offset(off1)
    out["utc_offset_name"] = first.tzname()

    # Daylight-saving transitions -------------------------------------------------
    if off1 != off2:
        # fold differs: wall-clock time occurred twice (clocks went back)
        # or never (clocks went forward). Distinguish by round trip.
        from datetime import timezone as _tz
        rt = first.astimezone(_tz.utc).astimezone(zone).replace(tzinfo=None)
        if rt == naive:
            warn("ambiguous_local_time",
                 f"{naive:%H:%M} happened twice that day (clocks were turned back). "
                 f"The first occurrence ({_fmt_offset(off1)}) was used; if the birth was in the "
                 f"second hour the chart will differ.")
        else:
            warn("nonexistent_local_time",
                 f"{naive:%H:%M} did not exist on that date (clocks jumped forward), so the "
                 f"recorded time cannot be exact. The offset {_fmt_offset(off1)} was applied.")

    # Offset far from the place's own solar time ------------------------------------
    solar = float(longitude) * 240.0  # seconds: 15 degrees per hour
    if abs(off1 - solar) > 1.5 * 3600:
        warn("offset_far_from_solar_time",
             f"The legal time offset {_fmt_offset(off1)} differs from the place's solar time by "
             f"more than 1.5 hours; make sure the birth time was recorded in that legal time.",
             "info")

    # Pre-standard offsets (local mean time looks like a non-whole-minute offset) ---
    if abs(off1) % 60 != 0:
        warn("local_mean_time",
             f"For this date the database uses a local-mean-time offset ({_fmt_offset(off1)}), "
             f"which means no standard time was in force; the exact local convention of the "
             f"birth record may differ.")

    # India specifics ------------------------------------------------------------------
    if tz_name in _INDIA_ZONES:
        d = naive.date()
        if off1 != 19800.0 and abs(off1) % 60 == 0:
            warn("india_non_standard_offset",
                 f"India used {_fmt_offset(off1)} on this date (wartime or pre-standard time), "
                 f"not the usual +05:30. That offset was applied as the time-zone database records it.")
        if d < _INDIA_UNIFORM_FROM:
            warn("india_pre_standard_era",
                 "Before about 1955 many Indian places kept Bombay Time (+04:51), Calcutta Time "
                 "(+05:53), railway time or local mean time rather than IST. This chart applies the "
                 "standard time-zone database offset shown above. If the birth record names a "
                 "different local convention, the Lagna and Moon may shift; check the record, or "
                 "ask for a rectified chart.")

    elif naive.year < 1970:
        warn("historical_rules_best_effort",
             "Time-zone rules before 1970 are best-effort in the time-zone database; the Lagna is "
             "sensitive to errors of even a few minutes.", "info")

    return out
