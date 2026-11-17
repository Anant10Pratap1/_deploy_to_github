"""
Sanatan Drishti - the content of every page, in one file.

Each entry is a page: its slug, its SEO title and description, any
structured data, and its body. build_site.py wraps these in the shared
head, navigation and footer and writes web/*.html.

Two rules held throughout:

  * Exactly one <h1> per page, then <h2> for real sections. The heading
    outline should read as a sensible table of contents on its own.

  * Nothing invented. There are no testimonials, no customer counts and
    no review stars anywhere in this file, because inventing them would
    be lying to the people who visit. The trust signals used instead are
    all things that can be checked: what the engine computes, what it
    does not, and where the line between calculation and interpretation
    falls.
"""

from __future__ import annotations

import build_site as shell
import plans


FREE = plans.FREE
PREMIUM = plans.PREMIUM
BUSINESS = plans.BUSINESS


# ======================================================================
# STRUCTURED DATA
# ======================================================================

ORGANISATION = {
    "@context": "https://schema.org",
    "@type": "Organization",
    "name": "Sanatan Drishti",
    "url": shell.BASE_URL,
    "description": shell.FOUNDED_DESCRIPTION,
    "areaServed": "Worldwide",
    "knowsAbout": [
        "Vedic astrology", "Jyotish", "Kundli", "Birth chart",
        "Vimshottari dasha", "Nakshatra", "Sidereal astrology",
    ],
}

WEBSITE = {
    "@context": "https://schema.org",
    "@type": "WebSite",
    "name": "Sanatan Drishti",
    "url": shell.BASE_URL,
}


def breadcrumb(name: str, path: str) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Home",
             "item": shell.BASE_URL},
            {"@type": "ListItem", "position": 2, "name": name,
             "item": f"{shell.BASE_URL}{path}"},
        ],
    }


SERVICE_SCHEMA = {
    "@context": "https://schema.org",
    "@type": "Service",
    "name": "Vedic birth chart report",
    "serviceType": "Astrology report",
    "provider": {"@type": "Organization", "name": "Sanatan Drishti"},
    "description": (
        "A sidereal Vedic birth chart calculated from ephemeris data, "
        "with North and South Indian kundli diagrams and a traditional "
        "Jyotish reading."
    ),
    "offers": [
        {
            "@type": "Offer",
            "name": FREE.name,
            "price": "0",
            "priceCurrency": "INR",
            "description": FREE.tagline,
        },
        {
            "@type": "Offer",
            "name": PREMIUM.name,
            "price": str(PREMIUM.price_inr_month),
            "priceCurrency": "INR",
            "description": PREMIUM.tagline,
        },
        {
            "@type": "Offer",
            "name": BUSINESS.name,
            "price": str(BUSINESS.price_inr_month),
            "priceCurrency": "INR",
            "description": BUSINESS.tagline,
        },
    ],
}


FAQ_ITEMS = [
    (
        "What is Sanatan Drishti?",
        "<p>An AI astrology and astronomical intelligence agent for "
        "businesses. It combines traditional Sanatani/Jyotish knowledge "
        "with real astronomical calculations, numerology and AI, and "
        "sits inside your own website, app or platform &mdash; as a "
        "chatbot, a REST API, or a white-label integration. It is built "
        "for astrology businesses, apps, portals and platforms, and is "
        "not sold as a personal subscription.</p>"
    ),
    (
        "What does Sanatan Drishti provide?",
        "<p>An AI astrology chatbot tuned to your business, 14 "
        "structured Kundali reports built from real calculated chart "
        "data, a REST API with your own secure key, North and South "
        "Indian kundli diagrams, and a Vimshottari dasha timeline "
        "&mdash; all white-label ready, with business customisation "
        "available.</p>"
    ),
    (
        "What are the 14 reports based on?",
        "<p>Real calculated chart data &mdash; planetary positions and "
        "degrees, Rashi, Nakshatra, Pada and Bhava, dasha periods and "
        "numerology &mdash; read through traditional Jyotish "
        "interpretation. A language model may interpret those numbers "
        "but is never allowed to invent them; if something was not "
        "calculated, the report says so rather than filling the gap.</p>"
    ),
    (
        "Does it provide Yoga analysis?",
        "<p><strong>Yes &mdash; live.</strong> Every chart is checked "
        "against a set of classical named yogas &mdash; the Panch "
        "Mahapurusha yogas, Gaja Kesari, Budhaditya, Chandra-Mangal, "
        "Lakshmi, Saraswati and Kemadruma &mdash; and only the ones a "
        "given chart genuinely forms are reported, shown alongside the "
        "Dasha, with a flag for any yoga tied to the planet currently "
        "running. Never a fixed list shown to every customer.</p>"
    ),
    (
        "Does it support marriage / Kundali matching?",
        "<p><strong>Yes &mdash; live.</strong> Two charts are compared "
        "using the classical 36-point Ashtakoot system (Varna, Vashya, "
        "Tara, Yoni, Graha Maitri, Gana, Bhakoot and Nadi), each scored "
        "from the calculated Moon sign and Nakshatra of both charts, "
        "with Nadi and Bhakoot dosha flagged where they apply. "
        '<a href="/demo">Try it on the live demo</a> or call it directly '
        "at <code>POST /v1/guna-milan</code>.</p>"
    ),
    (
        "What horoscope formats does it support?",
        "<p><strong>Yes &mdash; live.</strong> Daily, Monthly and "
        "Yearly horoscopes &mdash; no weekly horoscope, by design "
        "&mdash; are calculated from real planetary transits "
        "(Gochara) read against the customer's natal Moon sign, not "
        "a template. Each transit is checked against the classical "
        "favourable-house tables, Chandrashtama is flagged when it "
        "applies, and any named yoga active in the current Dasha is "
        "woven in, so the reading genuinely changes on every call "
        "&mdash; which is exactly what makes it worth a repeat "
        "purchase for the end customer. "
        '<a href="/demo">Try it on the live demo</a> or call it '
        "directly at <code>POST /v1/horoscope</code>.</p>"
    ),
    (
        "Which languages are supported?",
        "<p><strong>Yes &mdash; live.</strong> English plus 9 Indian "
        "languages: Hindi, Tamil, Telugu, Marathi, Malayalam, Kannada, "
        "Odia, Bengali and Gujarati. The chart itself never changes "
        "&mdash; every planet, sign, Nakshatra and dasha date is "
        "calculated once, the same way, in every language &mdash; only "
        "the written interpretation is produced in the language you "
        "ask for. Pass <code>language</code> "
        "(<code>hi</code>, <code>ta</code>, <code>te</code>, "
        "<code>mr</code>, <code>ml</code>, <code>kn</code>, "
        "<code>or</code>, <code>bn</code>, <code>gu</code>) to "
        "<code>POST /v1/report</code>, <code>/v1/horoscope</code> or "
        "<code>POST /chat</code>.</p>"
    ),
    (
        "Can it be customised for my business?",
        "<p>Yes. The first 3 customisations are free &mdash; for "
        "example how the agent presents itself, its prompts and FAQs, "
        "report structure, or workflow. Substantial additional "
        "development is scoped and quoted separately, in writing, "
        "before any work starts. We do not offer unlimited "
        "customisation.</p>"
    ),
    (
        "What is the pricing?",
        f"<p>{plans.BUSINESS.price_inr_display}/month, or "
        f"{plans.BUSINESS.price_inr_year_display}/year if billed "
        f"annually &mdash; a saving of {plans.BUSINESS.annual_savings_display} "
        f"({plans.BUSINESS.annual_discount_percent}% off the "
        f"{plans.BUSINESS.price_inr_year_full_display} full annual rate). "
        f'See the <a href="/pricing">full pricing</a>.</p>'
    ),
]

FAQ_SCHEMA = {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    "mainEntity": [
        {
            "@type": "Question",
            "name": question,
            "acceptedAnswer": {
                "@type": "Answer",
                "text": answer.replace("<p>", "").replace("</p>", " ")
                              .replace("<br>", " ").strip(),
            },
        }
        for question, answer in FAQ_ITEMS
    ],
}


# ======================================================================
# HOME
# ======================================================================

HOME_BODY = f"""
<section class="hero">
  <div class="mandala" aria-hidden="true"></div>
  <div class="mandala two" aria-hidden="true"></div>
  <div class="stars" aria-hidden="true"></div>
  <div class="wrap">
    <p class="eyebrow">Jyotish, calculated</p>
    <h1>Your birth chart, worked out<br>before it is interpreted</h1>
    <p class="lede">Sanatan Drishti computes your kundli from real
      astronomical ephemeris data &mdash; sidereal positions, Lahiri
      ayanamsa, whole-sign houses &mdash; and then reads it the
      traditional way. Every number in your report can be checked.
      None of them are guessed.</p>

    <div class="hero-actions">
      <a class="btn btn-gold" href="/report">Generate my chart &mdash; free</a>
      <a class="btn btn-ghost" href="/sample"
         style="color:var(--ivory);border-color:rgba(253,250,244,.4)">
        See a full sample</a>
    </div>

    <div class="hero-trust">
      <span><b>&#10003;</b> No account needed</span>
      <span><b>&#10003;</b> Both kundli styles</span>
      <span><b>&#10003;</b> Lahiri ayanamsa</span>
      <span><b>&#10003;</b> Free chart is the real one</span>
    </div>
  </div>
</section>

<section>
  <div class="wrap">
    <div class="center">
      <p class="eyebrow">The difference</p>
      <h2>Most astrology sites write first and calculate second</h2>
      <p class="lede">We do it the other way around. A deterministic
        Python engine produces the chart. Only then does the writing
        begin, and it is bound to what the engine produced.</p>
    </div>

    <div class="grid grid-3" style="margin-top:44px">
      <article class="card feature">
        <h3><span class="icon" aria-hidden="true">&#9737;</span> Real ephemeris</h3>
        <p>Planetary longitudes come from astronomical position data for
          your exact birth moment, not from a lookup table of
          approximate dates.</p>
      </article>

      <article class="card feature">
        <h3><span class="icon" aria-hidden="true">&#9779;</span> Sidereal, Lahiri</h3>
        <p>Tropical positions are converted with the Lahiri ayanamsa
          &mdash; the Indian standard &mdash; and placed in whole-sign
          houses, as classical Jyotish does.</p>
      </article>

      <article class="card feature">
        <h3><span class="icon" aria-hidden="true">&#9788;</span> A visible line</h3>
        <p>Every report separates what was <em>calculated</em> from what
          is <em>traditionally read into it</em>. You always know which
          you are looking at.</p>
      </article>
    </div>
  </div>
</section>

<section class="band">
  <div class="wrap">
    <div class="grid grid-2" style="gap:44px;align-items:center">
      <div>
        <p class="eyebrow">What you receive</p>
        <h2>A reading you can hold, and the numbers behind it</h2>
        <p>The reading is deliberately short &mdash; about a page. It is
          meant to be read, not waded through. Behind it sits your full
          kundli in both traditional styles, and, on Premium, every
          calculated value the engine produced.</p>
        <ul class="plan-foot" style="text-align:left;list-style:none;padding:0;
                   font-size:.95rem;color:var(--ink)">
          <li style="margin-bottom:9px">&#10003; North Indian and South
            Indian kundli, drawn as clean vector diagrams</li>
          <li style="margin-bottom:9px">&#10003; Lagna to the arc minute,
            with the sidereal time it was derived from</li>
          <li style="margin-bottom:9px">&#10003; Every graha with sign,
            degree, nakshatra, pada, house and motion</li>
          <li style="margin-bottom:9px">&#10003; Vimshottari dasha, with
            the period running now</li>
        </ul>
        <a class="btn btn-primary" href="/report">Start with the free chart</a>
      </div>

      <div class="card">
        <h3 style="margin-top:0">Free versus Personal Premium</h3>
        <div class="table-scroll">
        <table>
          <thead><tr><th>&nbsp;</th><th>Free</th><th>Premium</th></tr></thead>
          <tbody>
            <tr><td>Calculated chart</td><td>Yes</td><td>Yes</td></tr>
            <tr><td>Both kundli diagrams</td><td>Yes</td><td>Yes</td></tr>
            <tr><td>Reading sections</td><td>3 of 14</td><td>All 14</td></tr>
            <tr><td>Technical chart data</td><td>&mdash;</td><td>Yes</td></tr>
            <tr><td>Dasha timeline</td><td>&mdash;</td><td>Yes</td></tr>
            <tr><td>Reports per month</td><td>3</td><td>Unlimited</td></tr>
            <tr><td><strong>Price</strong></td>
                <td><strong>Free</strong></td>
                <td><strong>Demo</strong></td></tr>
          </tbody>
        </table>
        </div>
        <p class="tiny muted">This is a demonstration environment.</p>
        <a class="btn btn-ghost btn-block" href="/demo">Watch it work</a>
      </div>
    </div>
  </div>
</section>

<section>
  <div class="wrap">
    {shell.business_band()}
  </div>
</section>

<section class="band-dark">
  <div class="mandala" aria-hidden="true"
       style="width:520px;height:520px;top:-260px;left:-120px;opacity:.25"></div>
  <div class="stars" aria-hidden="true"></div>
  <div class="wrap center">
    <p class="eyebrow">Begin</p>
    <h2>Your chart takes about a minute</h2>
    <p class="lede">Name, date, time and place. The free report includes
      your full kundli and the first three sections of the reading.</p>
    <div class="hero-actions">
      <a class="btn btn-gold" href="/report">Generate my chart</a>
      <a class="btn btn-ghost" href="/how-it-works"
         style="color:var(--ivory);border-color:rgba(253,250,244,.4)">
        How it works</a>
    </div>
  </div>
</section>
"""


# ======================================================================
# HOW IT WORKS
# ======================================================================

HOW_BODY = """
<section class="tight">
  <div class="wrap-narrow">
    <p class="eyebrow">Method</p>
    <h1>How Sanatan Drishti calculates your chart</h1>
    <p class="lede">No part of this is a secret. If you know Jyotish you
      will recognise every step, and if you do not, this page is the
      short version of what happens between your birth details and your
      report.</p>
  </div>
</section>

<section class="tight">
  <div class="wrap-narrow">
    <h2>1. Your birth moment becomes a precise instant</h2>
    <p>Your birth place is resolved to coordinates, and the timezone
      that applied <em>at that place on that date</em> is looked up
      &mdash; which matters, because timezone rules have changed over
      the decades. Your local birth time is converted to Universal Time
      and then to a Julian Day, the continuous count astronomers use.</p>

    <h2>2. Planetary positions come from an ephemeris</h2>
    <p>For that instant, the geocentric position of each graha is
      computed from astronomical position data: the Sun, Moon, Mars,
      Mercury, Jupiter, Venus and Saturn, plus Rahu and Ketu as the mean
      lunar nodes. These are the same positions an astronomer would
      compute. Nothing is approximated from a table of dates.</p>

    <h2>3. Tropical becomes sidereal</h2>
    <p>Those positions are tropical &mdash; measured from the moving
      equinox. Jyotish works sidereal, measured against the fixed stars.
      The difference is the ayanamsa, currently around 24 degrees and
      growing by about fifty arc seconds a year. We use the Lahiri
      (Chitrapaksha) ayanamsa, the Indian government standard.</p>

    <h2>4. The Lagna is derived from your exact minute</h2>
    <p>The ascendant is the point of the ecliptic rising on the eastern
      horizon at your birth moment. It depends on the local sidereal
      time and the latitude of your birth place, and it moves about one
      degree every four minutes &mdash; which is why birth time matters
      more than any other input you give us.</p>

    <div class="card card-quiet">
      <h3>A correction worth knowing about</h3>
      <p>The original engine in this project returned the Descendant
        rather than the Ascendant &mdash; exactly 180 degrees out. It
        was found by testing the formula against equator cases where the
        right answer is known by geometry alone, and confirmed by
        checking that the corrected value puts the Midheaven in the
        tenth house, where it must be.</p>
      <p class="small muted">Charts generated before that fix were
        wrong. This is the kind of thing most sites would quietly
        correct. We would rather you knew it is the sort of thing we
        check for.</p>
    </div>

    <h2>5. Houses, nakshatras and dasha</h2>
    <p>Houses are whole-sign: the rashi holding the Lagna is the first
      house, the next rashi the second, and so on, as classical texts
      use. Each graha's nakshatra and pada come from its sidereal
      longitude. The Vimshottari dasha sequence starts from the Moon's
      nakshatra lord and is run forward to find the period operating
      now.</p>

    <h2>6. Only then is anything written</h2>
    <p>The calculated chart is handed to a language model as fixed
      facts, with instructions that it may interpret them and may not
      alter them. It cannot compute a position, adjust a degree, or
      invent a yoga that the engine did not find. If something was not
      calculated, the report says so rather than filling the gap.</p>

    <p>This is also why a busy moment at the model provider costs you
      the reading but never the chart: if the model cannot be reached,
      you still receive your complete calculated kundli.</p>

    <h2>What we do not do</h2>
    <ul>
      <li>No predictions of guaranteed events, and no dates for marriage
        or death.</li>
      <li>No medical, legal or financial advice.</li>
      <li>No remedies sold as forcing an outcome.</li>
      <li>No divisional charts or transit work that the engine does not
        actually compute &mdash; if it is not calculated, it is not in
        your report.</li>
    </ul>

    <div class="rule"><span>&#10058;</span></div>

    <div class="center">
      <a class="btn btn-primary" href="/report">Generate your chart</a>
    </div>
  </div>
</section>
"""


# ======================================================================
# FAQ
# ======================================================================

def _faq_html() -> str:
    blocks = []
    for question, answer in FAQ_ITEMS:
        blocks.append(
            f'<details class="faq"><summary>{question}</summary>'
            f'<div class="answer">{answer}</div></details>'
        )
    return "".join(blocks)


FAQ_BODY = f"""
<section class="tight">
  <div class="wrap-narrow">
    <p class="eyebrow">Questions</p>
    <h1>Frequently asked questions</h1>
    <p class="lede">What businesses reasonably want to know before
      putting Sanatan Drishti inside their own product.</p>
  </div>
</section>

<section class="tight">
  <div class="wrap-narrow">
    {_faq_html()}

    <div class="rule"><span>&#10058;</span></div>

    <div class="center">
      <h2>Still have questions?</h2>
      <p class="lede">See the agent work against a real chart on the
        live demo, or talk to us about your own use case.</p>
      <div class="hero-actions" style="justify-content:center">
        <a class="btn btn-primary" href="/demo">Try the live demo</a>
        <a class="btn btn-ghost" href="/book-meeting">Book a Meeting</a>
      </div>
    </div>
  </div>
</section>
"""


# ======================================================================
# PRICING
# ======================================================================

PRICING_BODY = f"""
<section class="tight">
  <div class="wrap center">
    <p class="eyebrow">Pricing</p>
    <h1>One plan. Built for businesses.</h1>
    <p class="lede">Sanatan Drishti is an AI astrology and astronomical
      intelligence agent for businesses &mdash; not a personal
      subscription. One straightforward price, billed monthly or
      annually.</p>
  </div>
</section>

<section class="tight">
  <div class="wrap">
    {shell.business_band()}
  </div>
</section>

<section class="band tight">
  <div class="wrap">
    <div class="center">
      <h2>What's included</h2>
      <p class="lede">Every capability below runs on your own calculated
        chart data &mdash; nothing here is generic or invented.</p>
    </div>

    <div class="card" style="margin-top:32px">
      <div class="table-scroll">
      <table>
        <thead>
          <tr><th>Feature</th><th>Business</th></tr>
        </thead>
        <tbody>
          <tr><td>AI astrology chatbot, tuned to your business</td><td>&#10003;</td></tr>
          <tr><td>14 personalised reports from calculated chart data</td><td>&#10003;</td></tr>
          <tr><td>REST API with your own secure key</td><td>&#10003;</td></tr>
          <tr><td>Full report as Markdown, chart as JSON</td><td>&#10003;</td></tr>
          <tr><td>Kundli SVG (North and South Indian), embeddable</td><td>&#10003;</td></tr>
          <tr><td>Vimshottari dasha timeline with dates</td><td>&#10003;</td></tr>
          <tr><td>Per-key usage metering and monthly limits</td><td>&#10003;</td></tr>
          <tr><td>White-label ready &mdash; your branding, your product</td><td>&#10003;</td></tr>
          <tr><td>First 3 customisations free</td><td>&#10003;</td></tr>
          <tr><td>Integration support while you build</td><td>&#10003;</td></tr>
        </tbody>
      </table>
      </div>
      <p class="small muted" style="margin-top:14px">Prices are charged
        in Indian rupees. The dollar figure is indicative and moves with
        the exchange rate (about {plans.INR_PER_USD:.2f} INR per USD,
        {plans.RATE_AS_OF}).</p>
    </div>
  </div>
</section>

<section class="tight">
  <div class="wrap-narrow">
    <h2 class="center">Pricing questions</h2>
    <details class="faq"><summary>Is the annual price really ₹45,000?</summary>
      <div class="answer"><p>Yes. Monthly billing is
        {plans.BUSINESS.price_inr_display}/month
        ({plans.BUSINESS.price_inr_year_full_display}/year if billed that
        way). Paying annually is
        {plans.BUSINESS.price_inr_year_display}/year &mdash; a saving of
        {plans.BUSINESS.annual_savings_display}
        ({plans.BUSINESS.annual_discount_percent}% off).</p></div></details>
    <details class="faq"><summary>What do the first 3 free customisations cover?</summary>
      <div class="answer"><p>How the agent presents itself, its prompts
        and FAQs, report structure, workflow, or how it fits your
        website or business requirements &mdash; the first three are on
        us. Substantial additional development is scoped and quoted
        separately, in writing, before any work starts.</p></div></details>
    <details class="faq"><summary>Is there a free trial?</summary>
      <div class="answer"><p>Try the full agent on the
        <a href="/demo">live demo</a> first, with no sign-up. When you're
        ready, <a href="/book-meeting">book a meeting</a> and we'll set
        you up.</p></div></details>
    <details class="faq"><summary>How do I pay?</summary>
      <div class="answer"><p><a href="/book-meeting">Book a meeting</a>
        or <a href="/contact">request a demo</a> and we'll confirm
        billing details with you directly.</p></div></details>
  </div>
</section>
"""


# ======================================================================
# PAGE TABLE
# ======================================================================

PAGES = [
    {
        "slug": "index",
        "title": "Sanatan Drishti — Vedic Birth Chart & Kundli, Calculated",
        "description": (
            "Your Vedic birth chart calculated from real ephemeris "
            "data — Lahiri ayanamsa, whole-sign houses — with both "
            "kundli styles and a traditional Jyotish reading. Free."
        ),
        "schema": [ORGANISATION, WEBSITE, SERVICE_SCHEMA],
        "body": HOME_BODY,
    },
    {
        "slug": "how-it-works",
        "title": "How It Works — Ephemeris, Lahiri Ayanamsa & Whole-Sign Houses",
        "description": (
            "How your birth date, time and place become a sidereal "
            "Vedic chart: ephemeris positions, Lahiri ayanamsa, Lagna "
            "calculation, whole-sign houses and Vimshottari dasha."
        ),
        "schema": [breadcrumb("How It Works", "/how-it-works")],
        "body": HOW_BODY,
    },
    {
        "slug": "faq",
        "title": "FAQ — Reports, Yoga, Matching, Languages & Pricing | Sanatan Drishti",
        "description": (
            "What Sanatan Drishti provides, what the 14 reports are "
            "based on, Yoga analysis and marriage matching, supported "
            "horoscope formats and languages, customisation and "
            "pricing for businesses."
        ),
        "schema": [FAQ_SCHEMA, breadcrumb("FAQ", "/faq")],
        "body": FAQ_BODY,
    },
    {
        "slug": "pricing",
        "title": "Pricing — ₹5,000/month or ₹45,000/year | Sanatan Drishti Business",
        "description": (
            "Sanatan Drishti business pricing: ₹5,000/month, or "
            "₹45,000/year (save ₹15,000 — 25% off ₹60,000). AI "
            "chatbot, 14 reports, API access, first 3 customisations "
            "free."
        ),
        "schema": [SERVICE_SCHEMA, breadcrumb("Pricing", "/pricing")],
        "body": PRICING_BODY,
    },
]


# ======================================================================
# REPORT - the application itself
# ======================================================================

REPORT_BODY = f"""
<section class="tight">
  <div class="wrap-narrow center">
    <p class="eyebrow">Your chart</p>
    <h1>Generate your Vedic birth chart</h1>
    <p class="lede">Four details. Your kundli is calculated from
      astronomical data for that exact moment, then read in the
      traditional way.</p>
  </div>
</section>

<section class="tight">
  <div class="wrap-narrow">
    <h2 class="center" style="font-size:1.3rem">Your birth details</h2>
    <div class="card">
      {shell.birth_form("Generate my Sanatan Drishti report")}
      <div id="status" class="status"></div>
    </div>

    <p class="tiny muted center" style="margin-top:14px">
      <span id="plan-note">Demonstration &mdash; your full kundli and
      the complete reading.</span>
      <a href="/demo">Try the live agent</a>.
    </p>
  </div>
</section>

<section id="report-section" class="tight" style="display:none">
  <div class="wrap">
    <h2 class="center" style="font-size:1.3rem">Your report</h2>
    <div class="toolbar no-print">
      <button class="btn btn-ghost btn-sm" type="button" id="print">
        Print / Save PDF</button>
      <button class="btn btn-ghost btn-sm" type="button" id="copy">
        Copy text</button>
    </div>
    <div id="report-notes"></div>
    <div class="card doc" id="doc"></div>
    <div id="locked-area"></div>
  </div>
</section>
"""

REPORT_SCRIPTS = """
<script src="/static/pay.js"></script>
<script>
(function () {
  "use strict";

  var form    = document.getElementById("birth-form");
  var button  = document.getElementById("go");
  var status  = document.getElementById("status");
  var section = document.getElementById("report-section");
  var doc     = document.getElementById("doc");
  var notes   = document.getElementById("report-notes");
  var lockedArea = document.getElementById("locked-area");
  var raw = "";

  SD.fillTimeSelects(
    document.getElementById("time-hour"),
    document.getElementById("time-minute")
  );

  // Default to a readable time rather than 1:00 AM.
  document.getElementById("time-hour").value = "12";
  document.getElementById("time-minute").value = "0";

  // Notes the server attaches to this particular chart: how the birth time
  // was converted to UTC (war time, pre-1955 India, daylight-saving gaps).
  // Plain text only - never HTML.
  function showTimeNotes(data) {
    notes.innerHTML = "";
    var warnings = ((data.chart || {}).birth_profile || {}).time_warnings || [];
    warnings.forEach(function (w) {
      var box = document.createElement("div");
      box.className = "status " + (w.level === "info" ? "info" : "wait");
      box.textContent = w.message;
      notes.appendChild(box);
    });
  }

  // Tells a signed-in member how many free reports they have used, and a visitor
  // without an account that this is a preview.
  function showAccess(access) {
    if (!access) { return; }

    var box = document.createElement("div");
    box.className = "status info";

    if (access.kind === "guest") {
      box.appendChild(document.createTextNode(
        "This is your free preview. Create a free account to read every section " +
        "and get three free readings. "));
      var link = document.createElement("a");
      link.href = "/login";
      link.textContent = "Create a free account";
      box.appendChild(link);
    } else {
      box.textContent = "Free readings used: " + access.used + " of " + access.limit +
        (access.remaining > 0 ? " (" + access.remaining + " left)." : ". You have used all your free readings.");
    }

    notes.appendChild(box);
  }

  // The sections a free reading does not include are shown as locked blocks (shapes only, the
  // server never sent their text). The button takes the payment; paying unlocks the full reading.
  function showLocked(access) {
    lockedArea.innerHTML = "";

    if (!access || !access.unlock_required || !(access.locked_sections || []).length) { return; }

    var lead = document.createElement("p");
    lead.className = "small muted";
    lead.id = "unlock";
    lead.textContent = "Unlock the rest of your reading with one payment:";
    lockedArea.appendChild(lead);

    access.locked_sections.forEach(function (name) {
      lockedArea.appendChild(SD.lockedBlock({
        title: name,
        message: "Included in the complete reading.",
        button: "Unlock the complete reading",
        onClick: unlock
      }));
    });
  }

  function unlock() {
    SDPay.ready.then(function () {
      if (!SDPay.enabled()) {
        SD.say(status, "info", "Payments are not switched on yet. Please try again soon.");
        return;
      }
      SDPay.offer(status, formValues(), "", afterPay);
    });
  }

  window.addEventListener("hashchange", function () {
    if (window.location.hash === "#unlock") { unlock(); }
  });

  form.addEventListener("submit", function (event) {
    event.preventDefault();

    var birthTime = SD.readBirthTime(form);

    if (!birthTime) {
      SD.say(status, "err", "Please choose an hour, a minute and AM or PM.");
      return;
    }

    var payload = {
      name:          document.getElementById("name").value.trim(),
      date_of_birth: document.getElementById("dob").value,
      birth_time:    birthTime,
      birth_place:   document.getElementById("pob").value.trim()
    };

    if (!payload.name || !payload.date_of_birth || !payload.birth_place) {
      SD.say(status, "err", "Please fill in your name, date and place of birth.");
      return;
    }

    // Pay first, when the site is set up that way: the price and Razorpay
    // button replace the report until a payment has been made.
    SDPay.ready.then(function () {
      if (SDPay.mustPay()) { SDPay.offer(status, formValues(), "", afterPay); return; }
      run(payload);
    });
  });

  // What is typed in the boxes, so it can be put back after paying.
  function formValues() {
    return {
      name: document.getElementById("name").value,
      dob: document.getElementById("dob").value,
      pob: document.getElementById("pob").value,
      hour: document.getElementById("time-hour").value,
      minute: document.getElementById("time-minute").value,
      pm: document.getElementById("pm").checked
    };
  }

  // The payment window closed with a confirmed payment: start the report with what is typed.
  function afterPay() {
    var v = formValues();

    if (v.name && v.dob && v.pob) {
      form.requestSubmit();
    } else {
      SD.say(status, "info", "Payment received. Enter your birth details and press the button: " +
                             "your payment unlocks the complete reading.");
    }
  }

  function putBack(values) {
    document.getElementById("name").value = values.name || "";
    document.getElementById("dob").value = values.dob || "";
    document.getElementById("pob").value = values.pob || "";
    document.getElementById("time-hour").value = values.hour;
    document.getElementById("time-minute").value = values.minute;
    document.getElementById(values.pm ? "pm" : "am").checked = true;
  }

  function run(payload) {
    button.disabled = true;
    notes.innerHTML = "";
    lockedArea.innerHTML = "";
    SD.busy(status, "Looking up your birth place, computing the chart, " +
                    "then writing the reading\\u2026");
    section.style.display = "none";

    // One key per submission: if the same request is sent twice (a retry), the
    // server counts it once.
    SD.post("/api/report", payload, { "Idempotency-Key": SD.newKey() }, 120000)
      .then(function (data) {
        raw = data.report_markdown;
        doc.innerHTML = SD.renderMarkdown(raw);
        section.style.display = "block";
        status.className = "status";
        status.textContent = "";

        if (data.reading_unavailable) {
          SD.say(status, "wait",
            "Your chart is complete. The written reading could not be " +
            "generated just now \\u2014 submit again in a minute for it.");
        } else if (data.reading_complete === false) {
          SD.say(status, "wait",
            "Part of the written reading could not be completed " +
            "(see the note inside the report). Your chart is complete; " +
            "submit again for the full reading.");
        }

        showTimeNotes(data);
        showAccess(data.access);
        showLocked(data.access);
        section.scrollIntoView({ behavior: "smooth", block: "start" });
      })
      .catch(function (error) {
        if (error.reason === "login_required") {
          // Everything starts with a verified e-mail account.
          SD.say(status, "info", "Please sign in with your e-mail to get your free reading. ");
          var signIn = document.createElement("a");
          signIn.href = SD.signInUrl("/report");
          signIn.textContent = "Sign in or create a free account";
          status.appendChild(signIn);
        } else if (error.reason === "guest_preview_used" || error.reason === "guest_network_limit") {
          // A visitor without an account has had their preview: invite them to make one.
          SD.say(status, "info", error.message + " ");
          var link = document.createElement("a");
          link.href = "/login";
          link.textContent = "Create a free account";
          status.appendChild(link);
        } else if (error.reason === "free_reports_used" && !SDPay.enabled()) {
          SD.say(status, "info", error.message);
        } else if (error.status === 402 || error.status === 403) {
          // The server wants a payment (or this one was already used): offer to pay.
          SDPay.ready.then(function () {
            if (SD.getPass() && error.status === 403) { SD.setPass(null); }
            SDPay.offer(status, formValues(),
                        (error.status === 403 || error.reason === "free_reports_used") ? error.message : "",
                        afterPay);
          });
        } else {
          SD.say(status, "err", error.message);
        }
      })
      .finally(function () { button.disabled = false; });
  }

  // Back from Razorpay with a payment: put the details back and start the report.
  SDPay.ready.then(function () {
    var wantsUnlock = window.location.hash === "#unlock";
    return SDPay.handleReturn(status).then(function (result) { result.wantsUnlock = wantsUnlock; return result; });
  }).then(function (result) {
    if (result.paid) {
      if (result.values && result.values.name && result.values.dob) {
        putBack(result.values);
        form.requestSubmit();
      } else {
        SD.say(status, "info", "Payment received. Enter your birth details and press the button: " +
                               "your payment unlocks the complete reading.");
      }
    } else if (result.wantsUnlock) {
      unlock();                      // arrived from a locked section elsewhere on the site
    }
  });

  document.getElementById("print").addEventListener("click", function () {
    window.print();
  });

  document.getElementById("copy").addEventListener("click", function () {
    SD.copy(raw || doc.innerText, document.getElementById("copy"));
  });
})();
</script>
"""


# ======================================================================
# SAMPLE
# ======================================================================

SAMPLE_BODY = """
<section class="tight">
  <div class="wrap-narrow center">
    <p class="eyebrow">Sample</p>
    <h1>What a Sanatan Drishti report looks like</h1>
    <p class="lede">This is a real chart for a real moment &mdash; 14
      July 1998, 3:10 PM, Lucknow &mdash; generated by the same engine
      that will generate yours. Nothing here is mocked up.</p>
  </div>
</section>

<section class="tight">
  <div class="wrap">
    <div class="card">
      <div id="sample-status" class="status info">
        <span class="spinner"></span>Calculating the sample chart&hellip;
      </div>
      <div class="doc" id="sample-doc"></div>
    </div>
  </div>
</section>

<section class="band tight">
  <div class="wrap-narrow">
    <h2>Reading the two diagrams</h2>
    <p>Both show the same chart. Which you prefer is usually a matter of
      where you grew up.</p>

    <div class="grid grid-2" style="margin-top:22px">
      <div class="card">
        <h3>North Indian</h3>
        <p>The diamond layout. <strong>Houses stay put</strong> and the
          rashi numbers move. The first house is always the top centre
          diamond, so you read a person's life areas in fixed positions.</p>
      </div>
      <div class="card">
        <h3>South Indian</h3>
        <p>The square grid. <strong>Rashis stay put</strong> and the
          Lagna moves. Aries is always the same cell, and the cell
          marked <em>La</em> tells you where the chart begins.</p>
      </div>
    </div>

    <div class="rule"><span>&#10058;</span></div>

    <div class="center">
      <h2>Now see your own</h2>
      <p class="lede">The free report gives you this same calculated
        chart with the first three sections of the reading.</p>
      <a class="btn btn-primary" href="/report">Generate my chart</a>
    </div>
  </div>
</section>
"""

SAMPLE_SCRIPTS = """
<script>
(function () {
  "use strict";

  var status = document.getElementById("sample-status");
  var target = document.getElementById("sample-doc");

  SD.post("/api/chart", {
    name: "Sample Chart",
    date_of_birth: "1998-07-14",
    birth_time: "15:10",
    birth_place: "Lucknow, India"
  }, null, 60000)
    .then(function (chart) {
      status.className = "status";
      status.innerHTML = "";

      var rows = (chart.houses || []).map(function (house) {
        // /api/chart returns {house, sign, lord, occupants:[names]}
        var names = (house.occupants || []).map(function (g) {
          return typeof g === "string" ? g : (g.name || "");
        }).join(", ");
        return "| " + house.house + " | " + house.sign + " | " +
               (names || "\\u2014") + " |";
      }).join("\\n");

      var markdown =
        "# \\uD83D\\uDD49 Sanatan Drishti\\n" +
        "### Sample calculated chart\\n\\n" +
        "**" + (chart.birth_profile ? chart.birth_profile.name : "Sample") +
        "** \\u00b7 " +
        (chart.birth_profile ? chart.birth_profile.date_of_birth : "") + " \\u00b7 " +
        (chart.birth_profile ? (chart.birth_profile.birth_time_12h ||
                                chart.birth_profile.birth_time_24h) : "") + " \\u00b7 " +
        (chart.birth_profile ? chart.birth_profile.birth_place_entered : "") + "\\n\\n" +
        "## Your Kundli\\n\\n" +
        '<div class="kundli-pair">' +
          "<figure>" + chart.kundli.north_indian_svg +
          "<figcaption>North Indian</figcaption></figure>" +
          "<figure>" + chart.kundli.south_indian_svg +
          "<figcaption>South Indian</figcaption></figure>" +
        "</div>\\n\\n" +
        "## Houses and grahas\\n\\n" +
        "| House | Rashi | Grahas |\\n|---|---|---|\\n" + rows + "\\n";

      target.innerHTML = SD.renderMarkdown(markdown);
    })
    .catch(function (error) {
      SD.say(status, "err",
        "The sample chart could not be calculated just now (" +
        error.message + "). The engine, not the page, is what failed \\u2014 " +
        "please try again shortly.");
    });
})();
</script>
"""


# ======================================================================
# BUSINESS / API
#
# Every endpoint below was read out of api.py before being described
# here. The auth header, the request body and the response keys are
# what the handlers actually do, not what would be nice.
# ======================================================================

BUSINESS_BODY = f"""
<section class="hero" style="padding-block:clamp(48px,6vw,84px)">
  <div class="mandala" aria-hidden="true"></div>
  <div class="stars" aria-hidden="true"></div>
  <div class="wrap">
    <p class="eyebrow">For businesses</p>
    <h1>Put a real Jyotish engine<br>inside your own product</h1>
    <p class="lede">Your customers see your brand. Behind it, every
      chart is calculated from astronomical ephemeris data rather than
      guessed &mdash; which is the part that is hard to build and easy
      to get wrong.</p>
    <div class="hero-actions">
      <a class="btn btn-gold" href="/book-meeting">Book a Meeting</a>
      <a class="btn btn-ghost" href="#pricing"
         style="color:var(--ivory);border-color:rgba(253,250,244,.4)">
        See business pricing</a>
      <a class="btn btn-ghost" href="#endpoints"
         style="color:var(--ivory);border-color:rgba(253,250,244,.4)">
        Read the API reference</a>
    </div>
  </div>
</section>

<section class="tight">
  <div class="wrap">
    <div class="center">
      <h2>What you are actually buying</h2>
      <p class="lede">Not a reading. A calculation service, with the
        presentation layer already solved.</p>
    </div>

    <div class="grid grid-3" style="margin-top:38px">
      <article class="card feature">
        <h3><span class="icon" aria-hidden="true">&#123;&#125;</span> Chart as JSON</h3>
        <p>Every graha with sidereal longitude, sign, degree, nakshatra,
          pada, house, retrograde state. Lagna, Midheaven, sidereal
          time, dasha periods. Put it into your own templates.</p>
      </article>

      <article class="card feature">
        <h3><span class="icon" aria-hidden="true">&#9635;</span> Kundli as SVG</h3>
        <p>North and South Indian diagrams as clean vector markup you
          drop straight into a page. They scale, they print, and they
          inherit your own page background.</p>
      </article>

      <article class="card feature">
        <h3><span class="icon" aria-hidden="true">&#182;</span> Report as Markdown</h3>
        <p>The written reading, sectioned and ready to render or restyle.
          Or skip it entirely and write your own words around our
          numbers.</p>
      </article>
    </div>
  </div>
</section>

<section class="band tight" id="pricing">
  <div class="wrap">
    <div class="center">
      <p class="eyebrow">Business pricing</p>
      <h2>One straightforward price</h2>
      <p class="lede">{plans.BUSINESS.price_inr_display}/month, or
        {plans.BUSINESS.price_inr_year_display}/year if billed annually
        &mdash; a saving of {plans.BUSINESS.annual_savings_display}
        ({plans.BUSINESS.annual_discount_percent}% off). First 3
        customisations are free.</p>
    </div>

    <div style="margin-top:36px">
      {shell.business_band()}
    </div>

    <div class="grid grid-2" style="margin-top:26px;align-items:start">
      <div class="card">
        <h3>Included every month</h3>
        <ul style="list-style:none;padding:0">
          <li style="padding-left:26px;position:relative;margin-bottom:11px">
            <span style="position:absolute;left:3px;color:var(--gold-ink)">&#10022;</span>
            A secure API key, issued to you and revocable at any time</li>
          <li style="padding-left:26px;position:relative;margin-bottom:11px">
            <span style="position:absolute;left:3px;color:var(--gold-ink)">&#10022;</span>
            All four endpoints: report, chart, kundli and usage</li>
          <li style="padding-left:26px;position:relative;margin-bottom:11px">
            <span style="position:absolute;left:3px;color:var(--gold-ink)">&#10022;</span>
            Per-key usage metering you can query yourself</li>
          <li style="padding-left:26px;position:relative;margin-bottom:11px">
            <span style="position:absolute;left:3px;color:var(--gold-ink)">&#10022;</span>
            A monthly call limit set to whatever your volume needs</li>
          <li style="padding-left:26px;position:relative;margin-bottom:11px">
            <span style="position:absolute;left:3px;color:var(--gold-ink)">&#10022;</span>
            Integration support while you are building</li>
        </ul>
      </div>

      <div class="card">
        <h3>First 3 customisations, free</h3>
        <p>For example:</p>
        <ul style="list-style:none;padding:0">
          <li style="padding-left:26px;position:relative;margin-bottom:11px">
            <span style="position:absolute;left:3px;color:var(--gold-ink)">&#10022;</span>
            How the agent presents itself, and its prompts</li>
          <li style="padding-left:26px;position:relative;margin-bottom:11px">
            <span style="position:absolute;left:3px;color:var(--gold-ink)">&#10022;</span>
            Which report sections appear, and in what order</li>
          <li style="padding-left:26px;position:relative;margin-bottom:11px">
            <span style="position:absolute;left:3px;color:var(--gold-ink)">&#10022;</span>
            FAQs and workflow tailored to your business</li>
          <li style="padding-left:26px;position:relative;margin-bottom:11px">
            <span style="position:absolute;left:3px;color:var(--gold-ink)">&#10022;</span>
            Kundli styling &mdash; colours, labels, proportions</li>
        </ul>
        <p class="small muted">We do not offer unlimited customisation.
          Substantial additional development is scoped and quoted
          separately, in writing, before any work starts.</p>
        <a class="btn btn-gold btn-block" href="/book-meeting">Book a Meeting</a>
      </div>
    </div>
  </div>
</section>

<section class="tight" id="endpoints">
  <div class="wrap">
    <div class="center">
      <p class="eyebrow">API reference</p>
      <h2>Four endpoints, in plain language</h2>
      <p class="lede">Every request is JSON over HTTPS and carries your
        key in a header. There is no SDK to install and no OAuth dance.</p>
    </div>

    <div class="card" style="margin-top:34px">
      <h3>Authentication</h3>
      <p>Send your key on every request as the <code>X-API-Key</code>
        header. <code>Authorization: Bearer &lt;key&gt;</code> works too,
        if that suits your HTTP client better.</p>
      <pre><code>X-API-Key: sd_live_xxxxxxxxxxxxxxxxxxxx</code></pre>
      <p class="small muted">Keys are stored hashed, never in plain
        text, and are shown to you once when issued. A key is revocable
        the moment you ask.</p>

      <h3 style="margin-top:28px">The body every chart endpoint takes</h3>
      <p>The same four fields each time. Birth time accepts either
        <code>"3:10 PM"</code> or <code>"15:10"</code>, and the date
        accepts <code>YYYY-MM-DD</code> or <code>DD-MM-YYYY</code>. Add
        <code>"language"</code> (<code>hi</code>, <code>ta</code>,
        <code>te</code>, <code>mr</code>, <code>ml</code>,
        <code>kn</code>, <code>or</code>, <code>bn</code>,
        <code>gu</code> &mdash; default <code>en</code>) on
        <code>/v1/report</code> and <code>/v1/horoscope</code> to get
        the written interpretation back in that language. Calculated
        values never change with it.</p>
      <pre><code>{{
  "name": "Anant Pratap Singh",
  "date_of_birth": "1998-07-14",
  "birth_time": "3:10 PM",
  "birth_place": "Lucknow, India",
  "language": "hi"
}}</code></pre>
    </div>

    <div class="card" style="margin-top:22px">
      <div class="endpoint"><span class="method">POST</span> /v1/report</div>
      <h3>The full written report</h3>
      <p>Calculates the chart and returns the complete reading as
        Markdown, with the kundli diagrams and technical data embedded
        in it. This is the endpoint that costs you a language-model
        call, so it is the slowest of the four &mdash; typically a few
        seconds.</p>
      <p><strong>You get back:</strong>
        <code>report_markdown</code> (the whole report),
        <code>chart</code> (every calculated value, same shape as
        <code>/v1/chart</code>),
        <code>plan</code>, <code>sections</code> (which sections were
        included), <code>model</code> (which model wrote it), and
        <code>reading_unavailable</code>.</p>
      <p>That last flag matters: when Google's models are all busy, this
        endpoint still returns <strong>200 with your complete calculated
        chart</strong> and sets <code>reading_unavailable: true</code>
        rather than failing. Your customer sees their kundli either way.</p>
    </div>

    <div class="card" style="margin-top:22px">
      <div class="endpoint"><span class="method">POST</span> /v1/guna-milan</div>
      <h3>36-point marriage matching (Guna Milan)</h3>
      <p>Takes two birth-detail objects, <code>"groom"</code> and
        <code>"bride"</code>, each the same shape as every other
        endpoint&rsquo;s body. Calculates both charts and scores the
        classical Ashtakoot system between them &mdash; Varna, Vashya,
        Tara, Yoni, Graha Maitri, Gana, Bhakoot and Nadi.</p>
      <p><strong>You get back:</strong> <code>kootas</code> (all 8,
        each with its score and max), <code>total_points</code> out of
        <code>max_points</code> (36), <code>verdict</code>,
        <code>doshas</code> (<code>nadi_dosha</code>,
        <code>bhakoot_dosha</code>) and a <code>disclaimer</code>. No
        language model is involved &mdash; this one is deterministic,
        like <code>/v1/chart</code>.</p>
      <pre><code>{{
  "groom": {{ "name": "...", "date_of_birth": "...", "birth_time": "...", "birth_place": "..." }},
  "bride": {{ "name": "...", "date_of_birth": "...", "birth_time": "...", "birth_place": "..." }}
}}</code></pre>
    </div>

    <div class="card" style="margin-top:22px">
      <div class="endpoint"><span class="method">POST</span> /v1/horoscope</div>
      <h3>Daily, monthly or yearly horoscope</h3>
      <p>Same body as every other endpoint, plus
        <code>"period"</code> (<code>"daily"</code>,
        <code>"monthly"</code> or <code>"yearly"</code>, default
        <code>"daily"</code>). Calculates real transits (Gochara) for
        right now against the person&rsquo;s natal Moon sign, checks
        each against the classical favourable-house table, flags
        Chandrashtama, and folds in any named yoga active in the
        current dasha &mdash; then writes the reading. This is the one
        built to be called again and again: the facts change with the
        sky, not just the wording, which is what makes it worth a
        repeat call to your own customer.</p>
      <p><strong>You get back:</strong> <code>horoscope_markdown</code>,
        <code>chart</code>, <code>horoscope</code> (the raw calculated
        transits), <code>period</code>, <code>model</code> and
        <code>reading_unavailable</code> &mdash; same busy-model
        fallback behaviour as <code>/v1/report</code>.</p>
    </div>

    <div class="card" style="margin-top:22px">
      <div class="endpoint"><span class="method">POST</span> /v1/chart</div>
      <h3>The calculated chart, no language model</h3>
      <p>Pure astronomy and Jyotish structure. No model is involved, so
        it is fast, it is deterministic, and the same input always gives
        the same output.</p>
      <p><strong>You get back:</strong> <code>birth_profile</code>
        (resolved coordinates, timezone, both time formats),
        <code>ascendant</code>, <code>planets</code>,
        <code>houses</code>, <code>dasha</code>, <code>angles</code>,
        <code>separation_matrix</code>, <code>graha_drishti</code>,
        <code>numerology</code> and <code>kundli</code>.</p>
      <p>Use this one if you are writing your own interpretations and
        only need the numbers.</p>
    </div>

    <div class="card" style="margin-top:22px">
      <div class="endpoint"><span class="method">POST</span> /v1/kundli</div>
      <h3>Just the diagrams</h3>
      <p>A lighter response when all you want to show is the chart
        picture: <code>ascendant</code>, <code>houses</code>, and
        <code>kundli</code> containing
        <code>north_indian_svg</code>, <code>south_indian_svg</code> and
        a plain-text <code>text_grid</code> fallback.</p>
      <p>Drop either SVG string straight into your page. They carry no
        external references and no scripts.</p>
    </div>

    <div class="card" style="margin-top:22px">
      <div class="endpoint"><span class="method get">GET</span> /v1/usage</div>
      <h3>What you have used this month</h3>
      <p>No body. Returns <code>key</code> (its label),
        <code>plan</code>, <code>calls_this_month</code> and
        <code>monthly_limit</code> &mdash; the word
        <code>"unlimited"</code> when no limit is set.</p>
      <p>Poll it on your own dashboard, or check it before a bulk run.</p>
    </div>

    <div class="card" style="margin-top:22px">
      <h3>What the status codes mean</h3>
      <div class="table-scroll">
      <table>
        <thead><tr><th>Code</th><th>Meaning</th><th>What to do</th></tr></thead>
        <tbody>
          <tr><td><code>200</code></td><td>Success</td>
              <td>Check <code>reading_unavailable</code> on
                <code>/v1/report</code>.</td></tr>
          <tr><td><code>400</code></td><td>Birth details could not be used</td>
              <td>Usually an unrecognised place or an impossible date.
                The message says which.</td></tr>
          <tr><td><code>401</code></td><td>Key missing, invalid or revoked</td>
              <td>Check the <code>X-API-Key</code> header.</td></tr>
          <tr><td><code>429</code></td><td>Monthly limit reached</td>
              <td>Wait for the reset, or ask us to raise the limit.</td></tr>
          <tr><td><code>503</code></td><td>Engine or model unavailable</td>
              <td>Retry shortly. <code>/v1/chart</code> keeps working
                even when the model does not.</td></tr>
        </tbody>
      </table>
      </div>
    </div>

    <div class="card" style="margin-top:22px">
      <h3>A first call</h3>
      <pre><code>curl -X POST https://your-domain/v1/chart \\
  -H "X-API-Key: sd_live_xxxxxxxxxxxxxxxxxxxx" \\
  -H "Content-Type: application/json" \\
  -d '{{
        "name": "Anant Pratap Singh",
        "date_of_birth": "1998-07-14",
        "birth_time": "3:10 PM",
        "birth_place": "Lucknow, India"
      }}'</code></pre>
      <p class="small muted">An interactive reference for every endpoint
        is served at <code>/docs</code> on your own deployment.</p>
    </div>
  </div>
</section>

<section class="band-dark tight">
  <div class="mandala" aria-hidden="true"
       style="width:460px;height:460px;top:-230px;right:-110px;opacity:.26"></div>
  <div class="wrap center">
    <h2>Getting started</h2>
    <p class="lede">Tell us what you are building and the volume you
      expect. We issue a key, you integrate against it, and we agree the
      customisation scope in parallel.</p>
    <div class="hero-actions">
      <a class="btn btn-gold" href="/book-meeting">Book a Meeting</a>
      <a class="btn btn-ghost" href="/faq"
         style="color:var(--ivory);border-color:rgba(253,250,244,.4)">
        Read the FAQ first</a>
    </div>
    <p class="small" style="margin-top:20px;color:rgba(253,250,244,.66)">
      Business keys are issued from the admin panel. If you are the
      operator of this site, that is where you create and revoke them.</p>
  </div>
</section>
"""


# ======================================================================
# CHECKOUT
# ======================================================================

CHECKOUT_BODY = """
<section class="tight">
  <div class="wrap-narrow center">
    <p class="eyebrow">Subscribe</p>
    <h1>Unlock your complete reading</h1>
    <p class="lede" id="plan-summary">Loading plan details&hellip;</p>
  </div>
</section>

<section class="tight">
  <div class="wrap">

    <!-- STEP 1 : who this is for -->
    <div id="step-start" class="card" style="max-width:620px;margin:0 auto">
      <h2 style="margin-top:0">Start your subscription</h2>
      <p class="small muted">We need an email so we can confirm your
        payment and send your access token. No password, no account to
        manage.</p>

      <form id="start-form" autocomplete="on" novalidate>
        <div class="field">
          <label for="email">Email address</label>
          <input id="email" type="email" required autocomplete="email"
                 placeholder="you@example.com">
        </div>
        <div class="field">
          <label for="buyer-name">Name <span class="hint">(optional)</span></label>
          <input id="buyer-name" autocomplete="name" placeholder="Your name">
        </div>
        <button class="btn btn-primary btn-block" type="submit" id="start-btn">
          Continue to payment</button>
      </form>
      <div id="start-status" class="status"></div>
    </div>

    <!-- STEP 2 : pay -->
    <div id="step-pay" style="display:none">
      <div class="checkout-grid">
        <div>
          <div class="card">
            <h2 style="margin-top:0">Pay by UPI</h2>
            <p>Scan this with any UPI app, or tap the button on your
              phone. The amount and reference are already filled in.</p>

            <div class="qr-box" id="qr-box"></div>

            <p class="center" style="margin-top:18px">
              <a class="btn btn-gold" id="upi-link" href="#">
                Open my UPI app</a>
            </p>

            <p class="label" style="margin-top:22px">Or pay to this UPI ID</p>
            <div class="copyable">
              <span id="upi-vpa" style="flex:1"></span>
              <button class="btn btn-ghost btn-sm" type="button" id="copy-vpa">
                Copy</button>
            </div>

            <p class="label" style="margin-top:18px">Your payment reference</p>
            <div class="copyable">
              <span id="reference" style="flex:1"></span>
              <button class="btn btn-ghost btn-sm" type="button" id="copy-ref">
                Copy</button>
            </div>
            <p class="tiny muted">Quote this if you contact us about the
              payment. Keep it &mdash; you need it in the next step.</p>

            <div id="bank-block"></div>
            <div id="card-block"></div>
          </div>
        </div>

        <div>
          <div class="card card-quiet">
            <h3 style="margin-top:0">How this works</h3>
            <ol class="steps">
              <li><strong>Pay</strong>
                <span class="small muted">Using the QR, the button, or
                  the UPI ID.</span></li>
              <li><strong>Tell us the reference</strong>
                <span class="small muted">Your payment app shows a UTR or
                  transaction id. Paste it below.</span></li>
              <li><strong>We confirm it</strong>
                <span class="small muted">Against our own account. This
                  is a person checking, not a guess.</span></li>
              <li><strong>Collect your token</strong>
                <span class="small muted">Come back here with your
                  reference and email to pick it up.</span></li>
            </ol>

            <div class="status wait" style="margin-top:0">
              <strong>Why not instant?</strong><br>
              A plain UPI address cannot tell our server that money
              arrived &mdash; your bank tells us, not the internet. We
              would rather confirm the payment properly than switch your
              access on because a browser said so.
            </div>
          </div>

          <div class="card" style="margin-top:22px">
            <h3 style="margin-top:0">I have paid</h3>
            <form id="submit-form" novalidate>
              <div class="field">
                <label for="utr">Transaction / UTR reference</label>
                <input id="utr" required placeholder="e.g. 412345678901"
                       autocomplete="off">
                <span class="hint">The reference number your UPI app or
                  bank shows for this payment.</span>
              </div>
              <button class="btn btn-primary btn-block" type="submit"
                      id="submit-btn">Submit for confirmation</button>
            </form>
            <div id="submit-status" class="status"></div>
          </div>
        </div>
      </div>
    </div>

    <!-- STEP 3 : collect the token -->
    <div id="step-collect" class="card" style="display:none;max-width:620px;margin:26px auto 0">
      <h2 style="margin-top:0">Collect your access token</h2>
      <p class="small muted">Once your payment is confirmed, your token
        appears here. Bookmark this page, or come back to
        <code>/checkout</code> any time with your reference and email.</p>

      <form id="collect-form" novalidate>
        <div class="field">
          <label for="collect-ref">Payment reference</label>
          <input id="collect-ref" required placeholder="SD-XXXXXXXX">
        </div>
        <div class="field">
          <label for="collect-email">Email you paid with</label>
          <input id="collect-email" type="email" required
                 placeholder="you@example.com">
        </div>
        <button class="btn btn-primary btn-block" type="submit">
          Check and collect</button>
      </form>
      <div id="collect-status" class="status"></div>
      <div id="token-result"></div>
    </div>

    <p class="center small muted" style="margin-top:26px">
      <a href="#" id="show-collect">Already paid? Collect your access token</a>
    </p>
  </div>
</section>
"""

CHECKOUT_SCRIPTS = """
<script>
(function () {
  "use strict";

  var params  = new URLSearchParams(location.search);
  var planId  = params.get("plan") || "premium";
  var current = null;

  var stepStart   = document.getElementById("step-start");
  var stepPay     = document.getElementById("step-pay");
  var stepCollect = document.getElementById("step-collect");

  /* ---- plan summary ---- */
  SD.get("/api/plans").then(function (catalogue) {
    var plan = catalogue.plans.filter(function (p) { return p.id === planId; })[0];
    if (!plan) return;
    document.getElementById("plan-summary").innerHTML =
      "<strong>" + plan.name + "</strong> \\u2014 " +
      "All 14 sections, the full technical " +
      "chart data and unlimited reports, for thirty days.";
  }).catch(function () {});

  /* ---- step 1: create the intent ---- */
  document.getElementById("start-form").addEventListener("submit", function (e) {
    e.preventDefault();

    var email = document.getElementById("email").value.trim();
    var box = document.getElementById("start-status");

    if (!email || email.indexOf("@") === -1) {
      SD.say(box, "err", "Please enter a valid email address.");
      return;
    }

    document.getElementById("start-btn").disabled = true;
    SD.busy(box, "Preparing your payment\\u2026");

    SD.post("/api/checkout", {
      plan_id: planId,
      email: email,
      name: document.getElementById("buyer-name").value.trim() || null,
      method: "upi"
    })
      .then(function (data) {
        current = data;
        box.className = "status"; box.innerHTML = "";
        showPayment(data);
      })
      .catch(function (error) {
        SD.say(box, "err", error.message);
      })
      .finally(function () {
        document.getElementById("start-btn").disabled = false;
      });
  });

  function showPayment(data) {
    stepStart.style.display = "none";
    stepPay.style.display = "block";

    document.getElementById("qr-box").innerHTML =
      data.upi_qr_svg +
      '<p class="tiny muted" style="margin:14px 0 0">' +
      data.amount_inr_display + " to " + data.upi.payee_name + "</p>";

    var link = document.getElementById("upi-link");
    link.setAttribute("href", data.upi_uri);

    document.getElementById("upi-vpa").textContent = data.upi.vpa;
    document.getElementById("reference").textContent = data.reference;

    document.getElementById("copy-vpa").addEventListener("click", function () {
      SD.copy(data.upi.vpa, this);
    });
    document.getElementById("copy-ref").addEventListener("click", function () {
      SD.copy(data.reference, this);
    });

    if (data.bank_transfer) {
      var b = data.bank_transfer;
      document.getElementById("bank-block").innerHTML =
        '<div class="pay-method" style="margin-top:22px">' +
          "<h4>Bank transfer</h4>" +
          '<table style="margin:6px 0">' +
            "<tr><td>Account name</td><td><strong>" + b.account_name + "</strong></td></tr>" +
            "<tr><td>Account number</td><td><strong>" + b.account_number + "</strong></td></tr>" +
            (b.ifsc ? "<tr><td>IFSC</td><td><strong>" + b.ifsc + "</strong></td></tr>" : "") +
            (b.bank ? "<tr><td>Bank</td><td>" + b.bank + "</td></tr>" : "") +
            (b.branch ? "<tr><td>Branch</td><td>" + b.branch + "</td></tr>" : "") +
          "</table>" +
          '<p class="tiny muted">Use reference <strong>' + data.reference +
          "</strong> on the transfer.</p>" +
        "</div>";
    }

    if (data.razorpay_order) {
      document.getElementById("card-block").innerHTML =
        '<div class="pay-method" style="margin-top:18px">' +
        "<h4>Card, net banking or wallet</h4>" +
        "<p class=\\"small\\">Available on this site \\u2014 activation is " +
        "immediate once the server has verified the payment.</p></div>";
    }

    stepPay.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  /* ---- step 2: submit the UTR ---- */
  document.getElementById("submit-form").addEventListener("submit", function (e) {
    e.preventDefault();

    var utr = document.getElementById("utr").value.trim();
    var box = document.getElementById("submit-status");

    if (utr.length < 4) {
      SD.say(box, "err", "Please enter the reference your payment app showed.");
      return;
    }
    if (!current) { SD.say(box, "err", "Start the payment first."); return; }

    document.getElementById("submit-btn").disabled = true;
    SD.busy(box, "Recording your payment reference\\u2026");

    SD.post("/api/checkout/" + current.reference + "/submit",
            { payer_reference: utr })
      .then(function (data) {
        SD.say(box, "ok",
          "<strong>Thank you.</strong> " + data.message +
          "<br><br>Your reference is <strong>" + current.reference +
          "</strong>. Come back to this page with it and your email to " +
          "collect your access token once the payment is confirmed.");
        document.getElementById("collect-ref").value = current.reference;
        document.getElementById("collect-email").value =
          document.getElementById("email").value.trim();
        stepCollect.style.display = "block";
      })
      .catch(function (error) { SD.say(box, "err", error.message); })
      .finally(function () {
        document.getElementById("submit-btn").disabled = false;
      });
  });

  /* ---- step 3: collect the token ---- */
  document.getElementById("show-collect").addEventListener("click", function (e) {
    e.preventDefault();
    stepCollect.style.display = "block";
    stepCollect.scrollIntoView({ behavior: "smooth", block: "center" });
  });

  document.getElementById("collect-form").addEventListener("submit", function (e) {
    e.preventDefault();

    var reference = document.getElementById("collect-ref").value.trim().toUpperCase();
    var email = document.getElementById("collect-email").value.trim();
    var box = document.getElementById("collect-status");
    var result = document.getElementById("token-result");

    result.innerHTML = "";
    SD.busy(box, "Checking\\u2026");

    SD.post("/api/checkout/" + reference + "/claim", { email: email })
      .then(function (data) {
        if (!data.access_token) {
          SD.say(box, "wait", data.message);
          return;
        }

        SD.setToken(data.access_token);
        box.className = "status"; box.innerHTML = "";

        result.innerHTML =
          '<div class="status ok"><strong>Your subscription is active.</strong>' +
          "<br>This token is shown once. It has been saved in this " +
          "browser already \\u2014 keep a copy somewhere safe too.</div>" +
          '<div class="token-box">' + data.access_token + "</div>" +
          '<button class="btn btn-ghost btn-sm" type="button" data-copy="' +
          data.access_token + '">Copy token</button> ' +
          '<a class="btn btn-primary btn-sm" href="/report">' +
          "Generate my full report</a>";

        SD.wireCopyButtons(result);
      })
      .catch(function (error) { SD.say(box, "err", error.message); });
  });

  if (params.get("reference")) {
    document.getElementById("collect-ref").value = params.get("reference");
    stepCollect.style.display = "block";
  }
})();
</script>
"""


# ======================================================================
# ADMIN
#
# noindex, and disallowed in robots.txt. The token is held in a
# JavaScript variable for the life of the page and is never written to
# localStorage, so closing the tab ends the session.
# ======================================================================

ADMIN_BODY = """
<section class="tight">
  <div class="wrap">

    <div id="gate" class="card" style="max-width:460px;margin:40px auto">
      <h1 style="font-size:1.6rem;margin-top:0">Admin</h1>
      <p class="small muted">This panel verifies payments, issues API
        keys and shows usage. Your token is held for this tab only.</p>
      <form id="gate-form" novalidate>
        <div class="field">
          <label for="admin-token">Admin token</label>
          <input id="admin-token" type="password" required
                 autocomplete="current-password">
        </div>
        <button class="btn btn-primary btn-block" type="submit">Open panel</button>
      </form>
      <div id="gate-status" class="status"></div>
    </div>

    <div id="panel" style="display:none">
      <h2 style="font-size:1.9rem">Admin panel</h2>

      <div class="grid grid-4" id="stats" style="margin-bottom:30px"></div>

      <h2>Payments awaiting verification</h2>
      <p class="small muted">Check each against your own bank or UPI
        statement before approving. This table shows what the customer
        typed, which is a claim, not proof.</p>
      <div class="card"><div id="payments">Loading&hellip;</div></div>

      <h2 style="margin-top:38px">Active subscriptions</h2>
      <div class="card"><div id="subscriptions">Loading&hellip;</div></div>

      <h2 style="margin-top:38px">Business API keys</h2>
      <div class="card">
        <form id="key-form" class="row" style="align-items:end" novalidate>
          <div class="field" style="margin-bottom:0">
            <label for="key-label">Label</label>
            <input id="key-label" required placeholder="Acme Astrology Pvt Ltd">
          </div>
          <div class="field" style="margin-bottom:0">
            <label for="key-limit">Monthly limit <span class="hint">(0 = unlimited)</span></label>
            <input id="key-limit" type="number" min="0" value="0">
          </div>
          <div class="field" style="margin-bottom:0">
            <button class="btn btn-primary btn-block" type="submit">Issue key</button>
          </div>
        </form>
        <div id="key-status" class="status"></div>
        <div id="keys" style="margin-top:20px">Loading&hellip;</div>
      </div>

      <h2 style="margin-top:38px">Usage</h2>
      <div class="card"><div id="usage">Loading&hellip;</div></div>
    </div>
  </div>
</section>
"""

ADMIN_SCRIPTS = """
<script>
(function () {
  "use strict";

  // Held in memory only. Never localStorage: an admin token in browser
  // storage outlives the tab and the person using it.
  var TOKEN = "";

  function headers() { return { "X-Admin-Token": TOKEN }; }

  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  document.getElementById("gate-form").addEventListener("submit", function (e) {
    e.preventDefault();
    TOKEN = document.getElementById("admin-token").value;
    var box = document.getElementById("gate-status");

    SD.busy(box, "Checking\\u2026");

    SD.get("/admin/summary", headers())
      .then(function () {
        document.getElementById("gate").style.display = "none";
        document.getElementById("panel").style.display = "block";
        document.getElementById("admin-token").value = "";
        loadAll();
      })
      .catch(function (error) {
        TOKEN = "";
        SD.say(box, "err", error.message);
      });
  });

  function loadAll() {
    loadSummary(); loadPayments(); loadSubscriptions(); loadKeys();
  }

  function stat(label, value, note) {
    return '<div class="card" style="padding:20px">' +
      '<p class="eyebrow" style="margin-bottom:6px">' + label + "</p>" +
      '<p style="font-family:var(--serif);font-size:2rem;color:var(--wine);' +
      'margin:0;line-height:1">' + value + "</p>" +
      (note ? '<p class="tiny muted" style="margin:4px 0 0">' + note + "</p>" : "") +
      "</div>";
  }

  function loadSummary() {
    Promise.all([
      SD.get("/admin/summary", headers()),
      SD.get("/admin/subscriptions", headers())
    ]).then(function (both) {
      var summary = both[0], subs = both[1].stats || {};

      document.getElementById("stats").innerHTML =
        stat("Active subscriptions", subs.subscriptions_active || 0) +
        stat("Awaiting verification", subs.payments_awaiting_verification || 0,
             "needs your check") +
        stat("Calls today", (summary.today !== undefined ? summary.today :
             (summary.calls_today || 0))) +
        stat("Calls this month", (summary.this_month !== undefined ?
             summary.this_month : (summary.calls_this_month || 0)));

      document.getElementById("usage").innerHTML =
        "<pre><code>" + esc(JSON.stringify(summary, null, 2)) + "</code></pre>";
    }).catch(function (error) {
      document.getElementById("usage").innerHTML =
        '<p class="status err">' + esc(error.message) + "</p>";
    });
  }

  function loadPayments() {
    SD.get("/admin/payments", headers()).then(function (data) {
      var waiting = data.awaiting_verification || [];
      var target = document.getElementById("payments");

      if (!waiting.length) {
        target.innerHTML = '<p class="muted">Nothing waiting.</p>';
      } else {
        var rows = waiting.map(function (p) {
          return "<tr>" +
            "<td><code>" + esc(p.reference) + "</code></td>" +
            "<td>" + esc(p.email) + "</td>" +
            "<td>" + esc(p.plan_id) + "</td>" +
            '<td class="num">\\u20b9' + esc(p.amount_inr) + "</td>" +
            "<td><code>" + esc(p.payer_reference) + "</code></td>" +
            "<td>" + esc((p.submitted_at || "").slice(0, 16).replace("T", " ")) + "</td>" +
            '<td style="white-space:nowrap">' +
              '<button class="btn btn-primary btn-sm" data-approve="' +
                esc(p.reference) + '">Approve</button> ' +
              '<button class="btn btn-ghost btn-sm" data-reject="' +
                esc(p.reference) + '">Reject</button>' +
            "</td></tr>";
        }).join("");

        target.innerHTML =
          '<div class="table-scroll"><table><thead><tr>' +
          "<th>Reference</th><th>Email</th><th>Plan</th>" +
          '<th class="num">Amount</th><th>Their UTR</th><th>Submitted</th>' +
          "<th>Decision</th></tr></thead><tbody>" + rows +
          "</tbody></table></div>";

        target.querySelectorAll("[data-approve]").forEach(function (button) {
          button.addEventListener("click", function () {
            decide(button.getAttribute("data-approve"), true, target);
          });
        });
        target.querySelectorAll("[data-reject]").forEach(function (button) {
          button.addEventListener("click", function () {
            decide(button.getAttribute("data-reject"), false, target);
          });
        });
      }
    }).catch(function (error) {
      document.getElementById("payments").innerHTML =
        '<p class="status err">' + esc(error.message) + "</p>";
    });
  }

  function decide(reference, approve, target) {
    SD.post("/admin/payments/" + reference + "/decide",
            { approve: approve }, headers())
      .then(function (data) {
        if (data.access_token) {
          var note = document.createElement("div");
          note.className = "status ok";
          note.innerHTML =
            "<strong>" + esc(reference) + " approved.</strong> " +
            "Access token for " + esc(data.email) + " \\u2014 shown once:" +
            '<div class="token-box">' + esc(data.access_token) + "</div>" +
            '<button class="btn btn-ghost btn-sm" data-copy="' +
            esc(data.access_token) + '">Copy token</button>' +
            '<p class="tiny" style="margin-top:8px">The customer can also ' +
            "collect this themselves on the checkout page.</p>";
          target.parentNode.insertBefore(note, target);
          SD.wireCopyButtons(note);
        }
        loadPayments(); loadSubscriptions(); loadSummary();
      })
      .catch(function (error) { alert(error.message); });
  }

  function loadSubscriptions() {
    SD.get("/admin/subscriptions", headers()).then(function (data) {
      var list = data.subscriptions || [];
      var target = document.getElementById("subscriptions");

      if (!list.length) {
        target.innerHTML = '<p class="muted">No subscriptions yet.</p>';
        return;
      }

      var rows = list.map(function (s) {
        return "<tr>" +
          "<td>" + esc(s.email) + "</td>" +
          "<td>" + esc(s.plan_id) + "</td>" +
          "<td>" + esc(s.source) + "</td>" +
          "<td>" + esc((s.expires_at || "").slice(0, 10)) + "</td>" +
          "<td>" + (s.expired ? "expired" : (s.active ? "active" : "revoked")) + "</td>" +
          '<td><button class="btn btn-ghost btn-sm" data-revoke="' + s.id +
            '">Revoke</button></td></tr>';
      }).join("");

      target.innerHTML =
        '<div class="table-scroll"><table><thead><tr><th>Email</th>' +
        "<th>Plan</th><th>Source</th><th>Expires</th><th>State</th>" +
        "<th></th></tr></thead><tbody>" + rows + "</tbody></table></div>";

      target.querySelectorAll("[data-revoke]").forEach(function (button) {
        button.addEventListener("click", function () {
          SD.del("/admin/subscriptions/" + button.getAttribute("data-revoke"),
                 headers())
            .then(loadSubscriptions)
            .catch(function (e) { alert(e.message); });
        });
      });
    }).catch(function (error) {
      document.getElementById("subscriptions").innerHTML =
        '<p class="status err">' + esc(error.message) + "</p>";
    });
  }

  function loadKeys() {
    SD.get("/admin/keys", headers()).then(function (data) {
      var keys = data.keys || [];
      var target = document.getElementById("keys");

      if (!keys.length) {
        target.innerHTML = '<p class="muted">No API keys issued yet.</p>';
        return;
      }

      var rows = keys.map(function (k) {
        return "<tr><td>" + esc(k.label) + "</td>" +
          "<td><code>" + esc(k.prefix) + "\\u2026</code></td>" +
          "<td>" + esc(k.plan) + "</td>" +
          '<td class="num">' + (k.monthly_limit || "unlimited") + "</td>" +
          "<td>" + (k.active ? "active" : "revoked") + "</td>" +
          '<td><button class="btn btn-ghost btn-sm" data-revoke-key="' + k.id +
          '">Revoke</button></td></tr>';
      }).join("");

      target.innerHTML =
        '<div class="table-scroll"><table><thead><tr><th>Label</th>' +
        '<th>Prefix</th><th>Plan</th><th class="num">Limit</th>' +
        "<th>State</th><th></th></tr></thead><tbody>" + rows +
        "</tbody></table></div>";

      target.querySelectorAll("[data-revoke-key]").forEach(function (button) {
        button.addEventListener("click", function () {
          SD.del("/admin/keys/" + button.getAttribute("data-revoke-key"),
                 headers())
            .then(loadKeys).catch(function (e) { alert(e.message); });
        });
      });
    }).catch(function (error) {
      document.getElementById("keys").innerHTML =
        '<p class="status err">' + esc(error.message) + "</p>";
    });
  }

  document.getElementById("key-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var box = document.getElementById("key-status");

    SD.busy(box, "Issuing\\u2026");

    SD.post("/admin/keys", {
      label: document.getElementById("key-label").value.trim(),
      plan: "business",
      monthly_limit: parseInt(document.getElementById("key-limit").value, 10) || 0
    }, headers())
      .then(function (data) {
        var key = data.api_key || data.key || "";
        SD.say(box, "ok",
          "<strong>Key issued. It is shown once.</strong>" +
          '<div class="token-box">' + esc(key) + "</div>" +
          '<button class="btn btn-ghost btn-sm" data-copy="' + esc(key) +
          '">Copy key</button>');
        SD.wireCopyButtons(box);
        document.getElementById("key-label").value = "";
        loadKeys();
      })
      .catch(function (error) { SD.say(box, "err", error.message); });
  });
})();
</script>
"""


PAGES += [
    {
        "slug": "report",
        "title": "Generate Your Vedic Birth Chart & Kundli | Sanatan Drishti",
        "description": (
            "Enter your date, time and place of birth for a sidereal "
            "Vedic chart with North and South Indian kundli and a "
            "traditional Jyotish reading. Free."
        ),
        "schema": [breadcrumb("Reports", "/report")],
        "body": REPORT_BODY,
        "scripts": REPORT_SCRIPTS,
    },
    {
        "slug": "sample",
        "title": "Sample Kundli & Reading — A Worked Example | Sanatan Drishti",
        "description": (
            "A real calculated Vedic chart with both kundli diagrams, "
            "houses and grahas — generated live by the same engine that "
            "produces your report."
        ),
        "schema": [breadcrumb("Sample", "/sample")],
        "body": SAMPLE_BODY,
        "scripts": SAMPLE_SCRIPTS,
    },
    {
        "slug": "business",
        "title": "AI Astrology Agent for Business — API, Reports & Pricing",
        "description": (
            "Put the Sanatan Drishti AI astrology and astronomical "
            "intelligence agent inside your product. REST API, 14 "
            "reports, white-label. From ₹5,000/month or ₹45,000/year."
        ),
        "schema": [
            breadcrumb("Business / API", "/business"),
            {
                "@context": "https://schema.org",
                "@type": "Product",
                "name": "Sanatan Drishti Business API",
                "description": BUSINESS.tagline,
                "brand": {"@type": "Brand", "name": "Sanatan Drishti"},
                "offers": {
                    "@type": "Offer",
                    "price": str(BUSINESS.price_inr_month),
                    "priceCurrency": "INR",
                    "availability": "https://schema.org/InStock",
                },
            },
        ],
        "body": BUSINESS_BODY,
    },
    {
        "slug": "checkout",
        "title": "Subscribe — Personal Premium | Sanatan Drishti",
        "description": (
            "Subscribe to Sanatan Drishti Personal Premium. Pay by UPI "
            "or bank transfer; access opens once the payment is "
            "confirmed."
        ),
        # A checkout page has nothing to offer a search engine, and
        # payment references should never turn up in a search result.
        "noindex": True,
        "body": CHECKOUT_BODY,
        "scripts": CHECKOUT_SCRIPTS,
    },
    {
        "slug": "admin",
        "title": "Admin — Sanatan Drishti",
        "description": "Operator panel.",
        "noindex": True,
        "body": ADMIN_BODY,
        "scripts": ADMIN_SCRIPTS,
    },
]


# ======================================================================
# ACCOUNTS (Stage 3): sign in with an e-mail code
# ======================================================================

LOGIN_BODY = """
<section class="tight">
  <div class="wrap-narrow center">
    <p class="eyebrow">Your account</p>
    <h1>Sign in or create an account</h1>
    <p class="lede">Enter your e-mail address and we send you a six-digit
      code. No password to remember. A new address becomes a new account.</p>
  </div>
</section>

<section class="tight">
  <div class="wrap">
    <div id="login-off" class="status"></div>

    <div class="card" style="max-width:480px;margin:0 auto">
      <form id="email-form" novalidate>
        <div class="field">
          <label for="email">E-mail address</label>
          <input id="email" type="email" required autocomplete="email"
                 inputmode="email" maxlength="254" placeholder="you@example.com">
        </div>
        <button class="btn btn-primary btn-block" type="submit" id="email-btn">
          Send me a code</button>
        <div id="email-status" class="status" role="status" aria-live="polite"></div>
      </form>
    </div>

    <div class="card" style="max-width:480px;margin:0 auto;display:none">
      <form id="code-form" novalidate>
        <p class="small muted" style="margin-top:0">We sent a code to
          <strong id="sent-to"></strong>.
          <a href="#" id="change-email">Use a different address</a></p>
        <div class="field">
          <label for="code">Six-digit code</label>
          <input id="code" required autocomplete="one-time-code" inputmode="numeric"
                 pattern="[0-9]*" maxlength="8" placeholder="123456">
        </div>
        <button class="btn btn-primary btn-block" type="submit" id="code-btn">
          Sign in</button>
        <div id="code-status" class="status" role="status" aria-live="polite"></div>
        <p class="center" style="margin:16px 0 0">
          <button class="btn btn-ghost btn-sm" type="button" id="resend-btn" disabled>
            Send a new code</button></p>
      </form>
    </div>

    <p class="center tiny muted" style="margin-top:22px">The code works once and
      for a few minutes. We keep your e-mail address to recognise your account
      and nothing else. We do not send marketing mail from this sign-in.</p>
  </div>
</section>
"""

ACCOUNT_BODY = """
<section class="tight">
  <div class="wrap-narrow center">
    <p class="eyebrow">Your account</p>
    <h1>Your account</h1>
  </div>
</section>

<section class="tight">
  <div class="wrap">
    <div id="account-card" class="card" style="max-width:520px;margin:0 auto;display:none">
      <p class="label" style="margin-top:0">Verified e-mail</p>
      <p style="font-size:1.1rem;margin-top:4px"><strong id="account-email"></strong></p>

      <p class="label">Member since</p>
      <p style="margin-top:4px" id="account-since"></p>

      <p class="label">Free reports</p>
      <p style="margin-top:4px"><strong id="usage-count">&hellip;</strong>
        <span id="usage-left"></span></p>

      <p class="label">Plan</p>
      <p style="margin-top:4px"><strong id="plan-status">&hellip;</strong>
        <span id="plan-detail"></span></p>

      <p class="label">Payments</p>
      <ul id="payment-history" style="margin-top:4px;padding-left:18px"></ul>
      <p id="payments-empty" style="margin-top:4px;display:none">No payments yet.</p>

      <p class="label">Your reports</p>
      <ul id="report-history" style="margin-top:4px;padding-left:18px"></ul>
      <p id="history-empty" style="margin-top:4px;display:none">No reports yet.</p>

      <p style="margin-top:16px"><a class="btn btn-primary" href="/report">Get a report</a></p>

      <button class="btn btn-ghost" type="button" id="logout-btn">Sign out</button>
      <div id="account-status" class="status" role="status" aria-live="polite"></div>
    </div>
  </div>
</section>
"""

AUTH_SCRIPTS = '<script src="/static/auth.js"></script>'

PAGES += [
    {
        "slug": "login",
        "title": "Sign in — Sanatan Drishti",
        "description": "Sign in to Sanatan Drishti with a one-time code sent to your e-mail.",
        "noindex": True,
        "body": LOGIN_BODY,
        "scripts": AUTH_SCRIPTS,
    },
    {
        "slug": "account",
        "title": "Your account — Sanatan Drishti",
        "description": "Your Sanatan Drishti account.",
        "noindex": True,
        "body": ACCOUNT_BODY,
        "scripts": AUTH_SCRIPTS,
    },
]
