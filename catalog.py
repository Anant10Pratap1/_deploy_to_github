"""
Sanatan Drishti - THE report configuration (pre-Stage-5, Modules 3, 8 and 16).

One list describes every report and section the product offers. Everything else
loops over it:

  * the permission service (entitlements.py) decides access from these entries only
  * the report endpoint (app_routes.py) looks up the entry by id and runs its producer
  * the website builds its navigation, report cards, locks and counters from
    GET /api/app/state, which is this list evaluated for the signed-in account

So a report changes from free to premium, or a limit from 5 to 7, in exactly one
place, and the website, the API and the checks cannot disagree.

Access types
------------
  free     generated in full for every verified account; counts against the shared
           free-report allowance (FREE_REPORT_ALLOWANCE per account). The free reports are the Daily
           Horoscope, the Strength Analysis and Today's Panchang (the "minor daily details"),
           as in Module 16's REPORT_CONFIG and the master summary. Compatibility is premium
           there; Modules 3/7 had it free - one line below changes it back.
  limited  generated in full while the account's own lifetime counter has room
           (Kundli 5, matchmaking 5); a separate counter per entry
  preview  a list of details of an existing Kundli: the first `visible_limit` details
           for a free account, all of them for a premium account. The hidden ones are
           never sent to a free account's browser - only their count
  premium  generated only for an account with an active subscription; a free account
           sees the card blurred with an upgrade prompt and the server refuses the call
"""

from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional


def _int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return min(max(value, low), high)


# The limits: free reports, Kundli and matchmaking per account, and the details of a preview a
# free account sees. Free reports (decision of 20 Nov 2026, "hybrid A+C"; 5 from 21 Nov 2026): 5 complete reports per
# account in total, not per day - the calculation tools stay free, the written reports are a taste.
# SD_FREE_REPORT_PERIOD=day brings back a daily allowance (SD_FREE_REPORTS a day) without a deploy.
FREE_REPORT_ALLOWANCE = _int("SD_FREE_REPORTS", 5, 1, 100)
FREE_REPORT_PERIOD = "day" if os.getenv("SD_FREE_REPORT_PERIOD", "").strip().lower() == "day" else "life"
FREE_REPORTS_PER_DAY = FREE_REPORT_ALLOWANCE      # older name, kept for callers and tests
FREE_KUNDLI_LIMIT = _int("SD_FREE_KUNDLI_LIMIT", 5, 0, 100)
FREE_MATCHMAKING_LIMIT = _int("SD_FREE_MATCHMAKING_LIMIT", 5, 0, 100)
FREE_DETAIL_LIMIT = _int("SD_FREE_DETAIL_LIMIT", 3, 0, 20)
# A subscriber is not limited, but one account cannot run more than this many generations a day
# (protects the model budget from a leaked session or a script).
PREMIUM_DAILY_CAP = _int("SD_PREMIUM_DAILY_CAP", 60, 5, 1000)


@dataclass(frozen=True)
class Report:
    id: str
    name: str
    category: str                # daily | kundli | match | premium
    access: str                  # free | limited | preview | premium
    description: str
    icon: str                    # a short symbol the website shows on the card
    needs: str                   # birth | two_births | kundli
    counter: Optional[str] = None        # which allowance a generation spends
    period: str = "day"                  # day | life
    allowance: Optional[int] = None      # None = no own allowance
    visible_limit: Optional[int] = None  # previews: details a free account sees
    uses_model: bool = False             # writes text with the language model

    @property
    def premium_required(self) -> bool:
        return self.access == "premium"

    @property
    def endpoint(self) -> str:
        return f"/api/reports/generate#{self.id}"

    def as_dict(self) -> Dict:
        data = asdict(self)
        data["premium_required"] = self.premium_required
        data["endpoint"] = "/api/reports/generate"
        return data


REPORTS: List[Report] = [
    # ---- the three designated free reports (one shared allowance: 3 per account) ----
    Report("horoscope", "Daily Horoscope", "daily", "free",
           "Today's reading from the planets' actual transits over your Moon sign.",
           "☀", "birth", counter="free_report", period=FREE_REPORT_PERIOD, allowance=FREE_REPORT_ALLOWANCE,
           uses_model=True),
    Report("strength", "Strength Analysis", "daily", "free",
           "Each planet's natal strength and how today's transits support or test it.",
           "⚖", "birth", counter="free_report", period=FREE_REPORT_PERIOD, allowance=FREE_REPORT_ALLOWANCE),
    Report("daily_details", "Today's Panchang", "daily", "free",
           "Tithi, nakshatra, yoga, karana and weekday for today - the minor daily details.",
           "✺", "birth", counter="free_report", period=FREE_REPORT_PERIOD, allowance=FREE_REPORT_ALLOWANCE),

    # ---- separately limited (own lifetime counters) ----
    Report("kundli", "Kundli Generation", "kundli", "limited",
           "Your complete birth chart: North and South Indian Kundli, every planet, house and dasha.",
           "◈", "birth", counter="kundli", period="life", allowance=FREE_KUNDLI_LIMIT),
    Report("matchmaking", "Matchmaking", "match", "limited",
           "Full Ashtakoot Guna Milan with all eight kootas and a Mangal dosha check for both charts.",
           "⚭", "two_births", counter="matchmaking", period="life", allowance=FREE_MATCHMAKING_LIMIT),

    # ---- previews of a generated Kundli (top three for free accounts) ----
    Report("kundli_charts", "Kundli Charts", "kundli", "preview",
           "Divisional charts (vargas) of your Kundli.", "▦", "kundli",
           visible_limit=FREE_DETAIL_LIMIT),
    Report("nakshatra", "Nakshatra Analysis", "kundli", "preview",
           "The nakshatra, pada and lord of your Moon, Lagna and every planet.", "✶", "kundli",
           visible_limit=FREE_DETAIL_LIMIT),
    Report("yoga", "Yoga Analysis", "kundli", "preview",
           "Named yogas your chart actually forms, checked against the calculated positions.", "☸",
           "kundli", visible_limit=FREE_DETAIL_LIMIT),

    # ---- premium ----
    Report("compatibility", "Compatibility", "match", "premium",
           "Moon-sign and nakshatra compatibility of two people, out of 36 gunas.",
           "♡", "two_births", counter="premium"),
    Report("full_reading", "Complete Life Reading", "premium", "premium",
           "All fourteen sections: personality, career, wealth, marriage, family, dasha and more.",
           "❖", "birth", counter="premium", uses_model=True),
    Report("dasha", "Dasha Timeline", "premium", "premium",
           "Your Vimshottari mahadasha and antardasha periods with dates.", "⧗", "birth",
           counter="premium"),
    Report("career", "Career and Wealth", "premium", "premium",
           "Natal career factors, suitable fields and timing windows for advancement and income.",
           "⚒", "birth", counter="premium"),
    Report("marriage", "Marriage and Relationships", "premium", "premium",
           "Natal relationship factors and timing windows for marriage and partnership.", "❦",
           "birth", counter="premium"),
    Report("numerology", "Numerology", "premium", "premium",
           "Moolank, Bhagyank and name number with their ruling planets.", "∑", "birth",
           counter="premium"),
    Report("remedies", "Remedies and Guidance", "premium", "premium",
           "Traditional practices and spiritual guidance drawn from your chart.", "☘", "birth",
           counter="premium"),
    Report("monthly_horoscope", "Monthly Horoscope", "premium", "premium",
           "This month's transits over your Moon sign.", "☾", "birth", counter="premium",
           uses_model=True),
    Report("yearly_horoscope", "Yearly Horoscope", "premium", "premium",
           "The slow planets' transits for the year ahead.", "♃", "birth", counter="premium",
           uses_model=True),
]

BY_ID: Dict[str, Report] = {r.id: r for r in REPORTS}


def get(report_id: str) -> Optional[Report]:
    return BY_ID.get(report_id)


# Navigation (Module 2): built by the website from this list, in this order. `page` is the
# view the single-page app opens; `report` ties a page to a catalog entry.
NAVIGATION: List[Dict[str, str]] = [
    # group, then items. Every item opens a real page: a catalogue report, a built page, or a
    # "dev" page that says plainly the module is in development (no pretend buttons).
    {"id": "dashboard", "label": "Dashboard", "icon": "⌂", "page": "dashboard", "group": "Dashboard"},

    {"id": "kundli", "label": "Kundli Generation", "icon": "◈", "page": "report", "report": "kundli", "group": "Astrology"},
    {"id": "kundli_charts", "label": "Kundli Charts", "icon": "▦", "page": "report", "report": "kundli_charts", "group": "Astrology"},
    {"id": "nakshatra", "label": "Nakshatra Analysis", "icon": "✶", "page": "report", "report": "nakshatra", "group": "Astrology"},
    {"id": "dasha", "label": "Vimshottari Dasha", "icon": "⧗", "page": "report", "report": "dasha", "group": "Astrology"},
    {"id": "yoga", "label": "Yoga Analysis", "icon": "☸", "page": "report", "report": "yoga", "group": "Astrology"},
    {"id": "strength", "label": "Strength Analysis", "icon": "⚖", "page": "report", "report": "strength", "group": "Astrology"},
    {"id": "horoscope", "label": "Daily Horoscope", "icon": "☀", "page": "report", "report": "horoscope", "group": "Astrology"},
    {"id": "monthly_horoscope", "label": "Monthly Horoscope", "icon": "☾", "page": "report", "report": "monthly_horoscope", "group": "Astrology"},
    {"id": "yearly_horoscope", "label": "Yearly Horoscope", "icon": "♄", "page": "report", "report": "yearly_horoscope", "group": "Astrology"},

    {"id": "astrologer", "label": "AI Astrologer", "icon": "✦", "page": "astrologer", "group": "AI Astrologer"},

    {"id": "matchmaking", "label": "Matchmaking", "icon": "⚭", "page": "report", "report": "matchmaking", "group": "Kundli Matching"},
    {"id": "compatibility", "label": "Compatibility", "icon": "♡", "page": "report", "report": "compatibility", "group": "Kundli Matching"},

    {"id": "full_reading", "label": "Complete Life Reading", "icon": "❖", "page": "report", "report": "full_reading", "group": "Reports"},
    {"id": "career", "label": "Career and Wealth", "icon": "♛", "page": "report", "report": "career", "group": "Reports"},
    {"id": "marriage", "label": "Marriage and Relationships", "icon": "❦", "page": "report", "report": "marriage", "group": "Reports"},
    {"id": "remedies", "label": "Remedies and Guidance", "icon": "☘", "page": "report", "report": "remedies", "group": "Reports"},
    {"id": "all_reports", "label": "All Reports", "icon": "▤", "page": "all_reports", "group": "Reports"},
    {"id": "my_reports", "label": "My Reports", "icon": "☰", "page": "my_reports", "group": "Reports"},

    {"id": "numerology", "label": "Numerology", "icon": "№", "page": "report", "report": "numerology", "group": "Numerology"},

    {"id": "astronomy", "label": "Sky and Planetary Motion", "icon": "☉", "page": "astronomy", "group": "Astronomy"},

    {"id": "daily_details", "label": "Today's Panchang", "icon": "✺", "page": "report", "report": "daily_details", "group": "Panchang and Calendar"},
    {"id": "timings", "label": "Muhurta and Timings", "icon": "◷", "page": "timings", "group": "Panchang and Calendar"},
    {"id": "festivals", "label": "Festivals and Calendar", "icon": "❁", "page": "dev", "group": "Panchang and Calendar"},

    {"id": "wellness", "label": "Yoga and Wellness", "icon": "❀", "page": "dev", "group": "Yoga and Wellness"},

    {"id": "vedas", "label": "Vedas and Upanishads", "icon": "॥", "page": "dev", "group": "Sanatan Knowledge"},
    {"id": "gita", "label": "Bhagavad Gita", "icon": "☙", "page": "dev", "group": "Sanatan Knowledge"},

    {"id": "profile", "label": "My Profile", "icon": "☺", "page": "profile", "group": "My Account"},
    {"id": "subscription", "label": "Subscription and Payments", "icon": "₹", "page": "subscription", "group": "My Account"},
    {"id": "settings", "label": "Settings", "icon": "⚙", "page": "dev", "group": "My Account"},
    {"id": "logout", "label": "Logout", "icon": "⏻", "page": "logout", "group": "My Account"},
]

# What each in-development module will hold (shown on its page; nothing on it is clickable).
DEV_PAGES: Dict[str, Dict[str, Any]] = {
    "festivals": {"title": "Festivals and Calendar", "plan": [
        "Hindu calendar month by month (amanta and purnimanta), with tithi at sunrise for your city",
        "Festival dates (Ekadashi, Purnima, Amavasya, Navratri, Diwali and more) calculated, not copied",
        "Your own festival list with reminders"],
        "now": "Today's tithi, nakshatra, yoga, karana and timings are already live under Today's Panchang and Muhurta and Timings."},
    "wellness": {"title": "Yoga and Wellness", "plan": [
        "Daily practice suggestions (asana, pranayama, meditation) for the day's Panchang",
        "Practices traditionally linked to the planets strong or weak in your chart",
        "Guided routines, clearly marked as traditional practice and not medical advice"],
        "now": "Your planetary strengths are already available in Strength Analysis."},
    "vedas": {"title": "Vedas and Upanishads", "plan": [
        "An introduction to the four Vedas and the principal Upanishads",
        "Selected passages with transliteration and translation, and their sources",
        "Search across the library"],
        "now": "The AI Astrologer already draws on the classical Jyotish reference library."},
    "gita": {"title": "Bhagavad Gita", "plan": [
        "All 18 chapters with Sanskrit, transliteration and translation",
        "A verse for the day",
        "Search by theme"],
        "now": "Ask the AI Astrologer about a theme in the meantime."},
    "settings": {"title": "Settings", "plan": [
        "Default language for reports and the AI Astrologer",
        "Chart style (North or South Indian) and default location for timings",
        "E-mail preferences"],
        "now": "Your name and birth details are under My Profile; plan and payments under Subscription and Payments."},
}


def filter_details(details: List, is_premium: bool, visible_limit: int = FREE_DETAIL_LIMIT) -> Dict:
    """Module 16, section 3: what a preview may send. A free account gets the first
    `visible_limit` details and only the COUNT of the rest - never their content."""
    if is_premium:
        return {"visible": list(details), "locked_count": 0}
    visible = list(details)[:max(0, visible_limit)]
    return {"visible": visible, "locked_count": max(0, len(details) - len(visible))}


# Subscription plans (Module 7). Prices are settings, not code: SD_PREMIUM_MONTH_INR and
# SD_PREMIUM_YEAR_INR (0 = that option is not offered). The server takes the amount from here -
# never from the browser.
@dataclass(frozen=True)
class SubscriptionPlan:
    id: str
    name: str
    days: int            # approximate length, for display only
    price_inr: int
    months: int = 0      # the real length: calendar months, added in UTC by the database

    @property
    def amount_paise(self) -> int:
        return self.price_inr * 100

    def as_dict(self) -> Dict:
        return {"id": self.id, "name": self.name, "days": self.days, "months": self.months,
                "price_inr": self.price_inr, "amount_paise": self.amount_paise}


def subscription_plans() -> List[SubscriptionPlan]:
    month = _int("SD_PREMIUM_MONTH_INR", 500, 0, 1_000_000)
    year = _int("SD_PREMIUM_YEAR_INR", 0, 0, 10_000_000)
    plans = []
    if month:
        plans.append(SubscriptionPlan("premium_month", "Premium - 1 month", 30, month, months=1))
    if year:
        plans.append(SubscriptionPlan("premium_year", "Premium - 1 year", 365, year, months=12))
    return plans


def subscription_plan(plan_id: str) -> Optional[SubscriptionPlan]:
    return next((p for p in subscription_plans() if p.id == plan_id), None)
