"""
Sanatan Drishti - Devanagari names for the Hindi pages (rashi, graha, bhava themes, panchang).

Lookups only: every value shown on a Hindi page is still the calculated one, rendered with its
traditional Hindi name. An unknown name falls back to the original (never to a guess).
"""

from __future__ import annotations

from typing import Optional

GRAHA = {"sun": "सूर्य", "moon": "चंद्र", "mars": "मंगल", "mercury": "बुध", "jupiter": "गुरु",
         "venus": "शुक्र", "saturn": "शनि", "rahu": "राहु", "ketu": "केतु"}
GRAHA_BY_NAME = {"Sun": "सूर्य", "Moon": "चंद्र", "Mars": "मंगल", "Mercury": "बुध", "Jupiter": "गुरु",
                 "Venus": "शुक्र", "Saturn": "शनि", "Rahu": "राहु", "Ketu": "केतु"}

RASHI = ["मेष", "वृषभ", "मिथुन", "कर्क", "सिंह", "कन्या", "तुला", "वृश्चिक", "धनु", "मकर", "कुंभ", "मीन"]
SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
         "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]

HOUSE_THEME = {
    1: "स्वयं और स्वास्थ्य", 2: "धन, परिवार और वाणी", 3: "पराक्रम, साहस और भाई-बहन",
    4: "घर, सुख और माता", 5: "संतान, विद्या और रचनात्मकता", 6: "कार्य, ऋण, शत्रु और स्वास्थ्य",
    7: "जीवनसाथी और साझेदारी", 8: "बाधाएँ और अचानक परिवर्तन", 9: "भाग्य, गुरु और धर्म",
    10: "करियर और प्रतिष्ठा", 11: "लाभ और मित्र", 12: "व्यय, विश्राम और दूरी",
}

ORDINAL = {1: "पहले", 2: "दूसरे", 3: "तीसरे", 4: "चौथे", 5: "पाँचवें", 6: "छठे", 7: "सातवें",
           8: "आठवें", 9: "नौवें", 10: "दसवें", 11: "ग्यारहवें", 12: "बारहवें"}

MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त",
          "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]

VARA = {"Somavara": "सोमवार", "Mangalavara": "मंगलवार", "Budhavara": "बुधवार", "Guruvara": "गुरुवार",
        "Shukravara": "शुक्रवार", "Shanivara": "शनिवार", "Ravivara": "रविवार"}

PAKSHA = {"Shukla": "शुक्ल", "Krishna": "कृष्ण"}

TITHI = {"Pratipada": "प्रतिपदा", "Dwitiya": "द्वितीया", "Tritiya": "तृतीया", "Chaturthi": "चतुर्थी",
         "Panchami": "पंचमी", "Shashthi": "षष्ठी", "Saptami": "सप्तमी", "Ashtami": "अष्टमी",
         "Navami": "नवमी", "Dashami": "दशमी", "Ekadashi": "एकादशी", "Dwadashi": "द्वादशी",
         "Trayodashi": "त्रयोदशी", "Chaturdashi": "चतुर्दशी", "Purnima": "पूर्णिमा", "Amavasya": "अमावस्या"}

NAKSHATRA = {"Ashwini": "अश्विनी", "Bharani": "भरणी", "Krittika": "कृत्तिका", "Rohini": "रोहिणी",
             "Mrigashira": "मृगशिरा", "Ardra": "आर्द्रा", "Punarvasu": "पुनर्वसु", "Pushya": "पुष्य",
             "Ashlesha": "आश्लेषा", "Magha": "मघा", "Purva Phalguni": "पूर्वा फाल्गुनी",
             "Uttara Phalguni": "उत्तरा फाल्गुनी", "Hasta": "हस्त", "Chitra": "चित्रा", "Swati": "स्वाती",
             "Vishakha": "विशाखा", "Anuradha": "अनुराधा", "Jyeshtha": "ज्येष्ठा", "Mula": "मूल",
             "Purva Ashadha": "पूर्वाषाढ़ा", "Uttara Ashadha": "उत्तराषाढ़ा", "Shravana": "श्रवण",
             "Dhanishta": "धनिष्ठा", "Dhanishtha": "धनिष्ठा", "Shatabhisha": "शतभिषा", "Purva Bhadrapada": "पूर्वा भाद्रपद",
             "Uttara Bhadrapada": "उत्तरा भाद्रपद", "Revati": "रेवती"}

YOGA = {"Vishkambha": "विष्कुम्भ", "Priti": "प्रीति", "Ayushman": "आयुष्मान", "Saubhagya": "सौभाग्य",
        "Shobhana": "शोभन", "Atiganda": "अतिगण्ड", "Sukarma": "सुकर्मा", "Dhriti": "धृति", "Shula": "शूल",
        "Ganda": "गण्ड", "Vriddhi": "वृद्धि", "Dhruva": "ध्रुव", "Vyaghata": "व्याघात", "Harshana": "हर्षण",
        "Vajra": "वज्र", "Siddhi": "सिद्धि", "Vyatipata": "व्यतीपात", "Variyana": "वरीयान", "Parigha": "परिघ",
        "Shiva": "शिव", "Siddha": "सिद्ध", "Sadhya": "साध्य", "Shubha": "शुभ", "Shukla": "शुक्ल",
        "Brahma": "ब्रह्म", "Indra": "इन्द्र", "Vaidhriti": "वैधृति"}

KARANA = {"Bava": "बव", "Balava": "बालव", "Kaulava": "कौलव", "Taitila": "तैतिल", "Gara": "गर",
          "Vanija": "वणिज", "Vishti": "विष्टि", "Kimstughna": "किंस्तुघ्न", "Shakuni": "शकुनि",
          "Chatushpada": "चतुष्पद", "Naga": "नाग"}

WINDOW_SOURCE = {"Amrit choghadiya": "अमृत चौघड़िया", "Shubh choghadiya": "शुभ चौघड़िया",
                 "Labh choghadiya": "लाभ चौघड़िया", "Abhijit muhurta": "अभिजीत मुहूर्त"}


def sign(english: str) -> str:
    return RASHI[SIGNS.index(english)] if english in SIGNS else english


def vara(text: str) -> str:
    """'Shukravara (Friday)' or 'Shukravara' -> 'शुक्रवार'."""
    return VARA.get((text or "").split(" ")[0], text)


def lookup(table: dict, value: Optional[str]) -> str:
    return table.get(value or "", value or "")


def date(day: int, month: int, year: int) -> str:
    return f"{day} {MONTHS[month - 1]} {year}"
