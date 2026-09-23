"""
Sanatan Drishti - supported output languages.

Every astronomical fact - planet, sign, nakshatra, degree, house, dasha
date - is calculated once, in Python, and never changes with language.
What this module controls is the language the WRITTEN interpretation
comes back in: the report, the horoscope, the chat reply.

A language model instructed to "write entirely in <language>, in the
way that language's own astrology writing normally presents planet and
Rashi names, and never change a calculated number" is translating the
interpretation, not recalculating anything - the same "calculate in
Python, interpret via AI" boundary the rest of this codebase holds for
English. This module only builds that instruction and validates the
requested language code; it never writes or translates a word itself.
"""

from __future__ import annotations

SUPPORTED_LANGUAGES = {
    "en": "English",
    "hi": "Hindi",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
    "ml": "Malayalam",
    "kn": "Kannada",
    "or": "Odia",
    "bn": "Bengali",
    "gu": "Gujarati",
}


def normalise(language: str | None) -> str:
    """
    Return a valid, lowercase language code, defaulting to English.

    Raises ValueError (the caller turns this into a 422, same pattern
    as horoscope.py's bad-period check) for anything not supported.
    """

    code = (language or "en").strip().lower()

    if code not in SUPPORTED_LANGUAGES:
        raise ValueError(
            f"Unsupported language '{language}'. Supported: "
            + ", ".join(f"{k} ({v})" for k, v in SUPPORTED_LANGUAGES.items())
        )

    return code


def instruction(language: str) -> str:
    """
    The prompt fragment telling the model which language to answer in.
    Empty string for English, since the rest of every prompt in this
    codebase is already written in English and needs no extra rule.
    """

    if language not in SUPPORTED_LANGUAGES:
        language = "en"

    if language == "en":
        return ""

    name = SUPPORTED_LANGUAGES[language]

    return (
        f"\n\nLANGUAGE\n\n"
        f"Write your entire answer in {name}, in natural, fluent {name} "
        f"the way a native speaker would write it - not a literal, "
        f"word-for-word translation. Keep planet names, Rashi and "
        f"Nakshatra names, and every calculated number exactly as given "
        f"in the facts, written the way {name} astrology writing "
        f"normally presents them. Never change a calculated value while "
        f"writing in {name}."
    )
