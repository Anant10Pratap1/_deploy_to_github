"""
Sanatan Drishti - plans and pricing.

One place that defines what each tier costs and what it unlocks, so the
website, the API and the admin panel can never disagree with each other.

Currency note
-------------
The product is priced in Indian rupees. The dollar figure shown on the
pricing page is a CONVERSION for reference, not a separate price, and
it moves with the exchange rate. The rate below is a stored snapshot -
update USD_PER_INR_RATE in .env (or here) when it drifts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

import config


# ======================================================================
# EXCHANGE RATE
# ======================================================================

# INR per 1 USD. Snapshot taken 21 September 2026 (mid-market, Wise).
DEFAULT_INR_PER_USD = 95.78

# These used to be read from config.py. Removing the payment system
# removed those settings, and the references left behind raised
# AttributeError at import - which took the whole API down, because
# deps.py imports this module. They are constants here now: nothing is
# sold through the product any more, so the figures exist only for the
# legacy marketing pages that still quote them.
INR_PER_USD = DEFAULT_INR_PER_USD

RATE_AS_OF = "21 September 2026"


def inr_to_usd(amount_inr: float) -> float:
    return round(amount_inr / INR_PER_USD, 2)


def format_inr(amount: float) -> str:
    """Indian digit grouping: 5000 -> 5,000 ; 150000 -> 1,50,000."""

    whole = int(round(amount))

    text = str(whole)

    if len(text) <= 3:
        return f"₹{text}"

    head, tail = text[:-3], text[-3:]

    groups = []

    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]

    if head:
        groups.insert(0, head)

    return "₹" + ",".join(groups + [tail])


# ======================================================================
# WHAT EACH SECTION IS WORTH
# ======================================================================

ALL_SECTIONS = [
    "Birth Profile",
    "Lagna / Ascendant",
    "Personality",
    "Present Life",
    "Future / Destiny Themes",
    "Karma Yoga / Life Purpose",
    "Career",
    "Wealth",
    "Marriage",
    "Family",
    "Spiritual / Sanatan Guidance",
    "Cautions",
    "Strengths and Potential",
    "Dasha",
]

# The free tier gets a real, useful taste - enough to trust the
# calculation - and stops before the sections people actually buy.
FREE_SECTIONS = [
    "Birth Profile",
    "Lagna / Ascendant",
    "Personality",
]


# ======================================================================
# PLANS
# ======================================================================

@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    tagline: str
    price_inr_month: int
    reports_per_month: int          # 0 = unlimited
    sections: List[str]
    kundli: bool
    technical_chart: bool
    api_access: bool
    # "b2c" for individuals, "b2b" for businesses. The pricing page
    # keeps the two apart so nobody has to work out which is which.
    audience: str = "b2c"
    # Chat is a conversation, not a report - it gets its own, separate
    # daily allowance so a visitor (or a paying customer) can actually
    # talk to the agent without spending the monthly report quota one
    # message at a time. 0 = unlimited.
    chat_messages_per_day: int = 0
    # True when the price is a starting point that a conversation
    # customises, rather than a fixed self-serve amount.
    customisable: bool = False
    features: List[str] = field(default_factory=list)
    # Annual price actually charged, in rupees. 0 means this plan has no
    # separate annual option (billed monthly only). The "full" (12x
    # monthly, undiscounted) price and the saving are derived below so
    # the strikethrough figure on the pricing page can never drift out
    # of sync with the discounted price.
    price_inr_year: int = 0
    # The rule-based deep analysis (strengths, career / relationship factors,
    # timing windows) and its place in the chat agent's memory of the report.
    # False for the guest preview, where it would give away locked content.
    deep_analysis: bool = True

    @property
    def price_usd_month(self) -> float:
        return inr_to_usd(self.price_inr_month)

    @property
    def price_inr_display(self) -> str:
        return format_inr(self.price_inr_month)

    @property
    def price_usd_display(self) -> str:
        return f"${self.price_usd_month:,.2f}"

    @property
    def price_usd_year(self) -> float:
        return inr_to_usd(self.price_inr_year)

    @property
    def price_usd_year_display(self) -> str:
        return f"${self.price_usd_year:,.2f}"

    @property
    def price_inr_year_full(self) -> int:
        """12 months at the monthly rate, before the annual discount."""
        return self.price_inr_month * 12

    @property
    def price_inr_year_full_display(self) -> str:
        return format_inr(self.price_inr_year_full)

    @property
    def price_inr_year_display(self) -> str:
        return format_inr(self.price_inr_year)

    @property
    def annual_savings_inr(self) -> int:
        if not self.price_inr_year:
            return 0
        return self.price_inr_year_full - self.price_inr_year

    @property
    def annual_savings_display(self) -> str:
        return format_inr(self.annual_savings_inr)

    @property
    def annual_discount_percent(self) -> int:
        if not self.price_inr_year or not self.price_inr_year_full:
            return 0
        return round(self.annual_savings_inr / self.price_inr_year_full * 100)

    def as_dict(self) -> Dict:
        return {
            "id": self.id,
            "name": self.name,
            "tagline": self.tagline,
            "price_inr_month": self.price_inr_month,
            "price_inr_display": self.price_inr_display,
            "price_usd_month": self.price_usd_month,
            "price_usd_display": self.price_usd_display,
            "price_inr_year": self.price_inr_year,
            "price_inr_year_display": self.price_inr_year_display,
            "price_inr_year_full": self.price_inr_year_full,
            "price_inr_year_full_display": self.price_inr_year_full_display,
            "annual_savings_inr": self.annual_savings_inr,
            "annual_savings_display": self.annual_savings_display,
            "annual_discount_percent": self.annual_discount_percent,
            "reports_per_month": self.reports_per_month,
            "sections": self.sections,
            "locked_sections": [
                section for section in ALL_SECTIONS
                if section not in self.sections
            ],
            "kundli": self.kundli,
            "technical_chart": self.technical_chart,
            "api_access": self.api_access,
            "audience": self.audience,
            "customisable": self.customisable,
            "features": self.features,
        }


FREE = Plan(
    id="free",
    name="Free",
    tagline="See your real chart before you pay for anything.",
    price_inr_month=0,
    reports_per_month=3,
    chat_messages_per_day=15,
    audience="b2c",
    sections=FREE_SECTIONS,
    kundli=True,
    technical_chart=False,
    api_access=False,
    features=[
        "Accurate sidereal chart calculation",
        "North and South Indian kundli",
        "Birth Profile, Lagna and Personality",
        "3 reports per month",
    ],
)


PREMIUM = Plan(
    id="premium",
    name="Personal Premium",
    tagline="Your complete reading, and every number behind it.",
    price_inr_month=500,
    reports_per_month=0,
    chat_messages_per_day=0,
    sections=ALL_SECTIONS,
    kundli=True,
    technical_chart=True,
    api_access=False,
    audience="b2c",
    features=[
        "All 14 interpretation sections",
        "Full technical chart data",
        "Vimshottari dasha timeline with dates",
        "Graha drishti and complete angle tables",
        "Planetary positions on the horizon at your birth moment",
        "Unlimited reports for you and your family",
        "Printable, PDF-ready layout",
    ],
)

# The plan used to be called "pro". Old API keys and saved links still
# say pro, so the name keeps working and resolves to the same plan.
PRO = PREMIUM


BUSINESS = Plan(
    id="business",
    name="Business",
    tagline=(
        "The AI astrology and astronomical intelligence agent for "
        "astrology businesses, apps, portals and platforms."
    ),
    price_inr_month=5000,
    price_inr_year=45000,
    reports_per_month=0,
    chat_messages_per_day=0,
    sections=ALL_SECTIONS,
    kundli=True,
    technical_chart=True,
    api_access=True,
    audience="b2b",
    customisable=True,
    features=[
        "AI astrology chatbot, tuned to your business",
        "14 personalised reports from calculated chart data",
        "REST API with your own secure key",
        "Full report as Markdown, chart as JSON",
        "Kundli SVG (North and South Indian) you can embed directly",
        "Vimshottari dasha timeline with dates",
        "Per-key usage metering and monthly limits",
        "White-label ready - your branding, your product",
        "First 3 customisations free (presentation, prompts, FAQs, "
        "report structure, workflow)",
        "Integration support while you build",
    ],
)


# What a visitor to the public demo gets.
#
# FREE above was a paywall tier: three sections, then a payment page.
# There is no payment page any more, and a business evaluating the
# agent has to see the whole thing work - a truncated report
# demonstrates the paywall, not the product. So the demo tier is the
# complete report, with a monthly ceiling that exists only so one
# script cannot spend the model budget in an afternoon.
DEMO = Plan(
    id="demo",
    name="Public demo",
    tagline="The complete agent, for evaluation.",
    price_inr_month=0,
    reports_per_month=3,
    chat_messages_per_day=30,
    sections=ALL_SECTIONS,
    kundli=True,
    technical_chart=True,
    api_access=False,
    audience="b2c",
    features=[
        "Every interpretation section",
        "North and South Indian kundli",
        "Full technical chart data and dasha timeline",
        "30 chatbot questions per day",
    ],
)


# What one paid report buys (see passes.py). The price is not here: it comes
# from SD_REPORT_PRICE_INR. The pass is valid for a day; within it the customer
# gets one complete report (enforced by passes.py, not by a count in a
# database) and can ask the agent questions about it.
SINGLE = Plan(
    id="single_report",
    name="Single report",
    tagline="One complete reading, paid for once.",
    price_inr_month=0,
    reports_per_month=5,            # horoscopes etc. on the same pass; the report itself is one per payment
    chat_messages_per_day=30,
    sections=ALL_SECTIONS,
    kundli=True,
    technical_chart=True,
    api_access=False,
    audience="b2c",
    features=[
        "Every interpretation section",
        "North and South Indian kundli",
        "Full technical chart data and dasha timeline",
        "30 chatbot questions per day while the pass is valid",
    ],
)


# Signed-in account (see accounts.py, usage.py). The allowance is counted in the
# database (SD_FREE_REPORTS free readings per account), not by reports_per_month.
# A free reading shows FREE_SECTIONS and nothing else is written: the remaining sections are
# not generated at all (so there is nothing in the response to unlock by editing the page), and
# the rule-based deep analysis and the technical chart stay on the server. A payment
# (passes.py) unlocks the complete reading, the full chart data, compatibility matching,
# the yearly horoscope and the chat agent.
MEMBER = Plan(
    id="member",
    name="Free account",
    tagline="Your Kundli, today's horoscope and a first look at your reading, free for each verified account.",
    price_inr_month=0,
    reports_per_month=0,
    chat_messages_per_day=0,
    sections=FREE_SECTIONS,
    kundli=True,
    technical_chart=False,
    api_access=False,
    audience="b2c",
    deep_analysis=False,
    features=[
        "North and South Indian Kundli",
        "Today's and this month's horoscope",
        "Birth Profile, Lagna and Personality in every reading",
    ],
)

# A visitor without an account: three sections written, the rest not generated at
# all (so there is nothing to find in the response), and no deep analysis.
GUEST = Plan(
    id="guest_preview",
    name="Guest preview",
    tagline="Three sections of your reading, free without an account.",
    price_inr_month=0,
    reports_per_month=0,
    chat_messages_per_day=30,
    sections=FREE_SECTIONS,
    kundli=True,
    technical_chart=False,
    api_access=False,
    audience="b2c",
    deep_analysis=False,
    features=["Birth Profile, Lagna and Personality", "North and South Indian kundli"],
)

# The horoscope periods a free account may ask for. The yearly horoscope is locked.
FREE_HOROSCOPE_PERIODS = ("daily", "monthly")

# What a guest's response may carry of the calculated chart. An allow-list: a key
# added to the chart later stays out of a guest's response until it is listed here.
GUEST_CHART_KEYS = (
    "chart_id", "meta", "birth_profile", "ayanamsa", "ascendant", "planets", "houses", "kundli",
)


PLANS: Dict[str, Plan] = {
    DEMO.id: DEMO,
    SINGLE.id: SINGLE,
    MEMBER.id: MEMBER,
    GUEST.id: GUEST,
    FREE.id: FREE,
    PREMIUM.id: PREMIUM,
    BUSINESS.id: BUSINESS,
    # Legacy name, same plan.
    "pro": PREMIUM,
}


# The two self-serve plans an individual chooses between, and the one
# business plan, kept apart deliberately - a company evaluating the API
# should not have to read past personal pricing, and vice versa.
B2C_PLANS = [FREE, PREMIUM]

B2B_PLANS = [BUSINESS]


def get(plan_id: str | None) -> Plan:
    return PLANS.get((plan_id or "demo").lower(), DEMO)


def public_catalogue() -> Dict:
    return {
        "currency": {
            "inr_per_usd": INR_PER_USD,
            "as_of": RATE_AS_OF,
            "note": (
                "Prices are charged in Indian rupees. The dollar figure "
                "is an indicative conversion and moves with the rate."
            ),
        },
        "plans": [plan.as_dict() for plan in (FREE, PREMIUM, BUSINESS)],
        "b2c": [plan.as_dict() for plan in B2C_PLANS],
        "b2b": [plan.as_dict() for plan in B2B_PLANS],
    }
