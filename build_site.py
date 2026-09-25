"""
Sanatan Drishti - static site generator.

Why a generator instead of nine hand-written HTML files
-------------------------------------------------------
Every page needs the same head block, the same navigation, the same
footer, and its own SEO metadata. Kept by hand across nine files, those
drift: a canonical tag goes stale, a nav link is missed, one page ends
up with two <h1>. Here the shell is written once and the metadata for
every page sits in one table you can read top to bottom.

Run it after editing anything in PAGES:

    python build_site.py

It writes web/*.html. Those files are what the server actually serves -
there is no build step at runtime and no framework.

The canonical URL and Open Graph tags need the real public address, so
set PUBLIC_BASE_URL in .env (for example https://sanatandrishti.com)
and re-run. Without it the generator falls back to a placeholder and
says so on stdout.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import config
import plans


WEB_DIR = Path(__file__).resolve().parent / "web"

BASE_URL = config.PUBLIC_BASE_URL or "https://sanatandrishti.example"

SITE_NAME = "Sanatan Drishti"

# Shown in the footer and in the Organization schema.
FOUNDED_DESCRIPTION = (
    "Sanatan Drishti calculates Vedic birth charts from astronomical "
    "ephemeris data and reads them in the traditional Jyotish manner."
)


# ======================================================================
# NAVIGATION
# ======================================================================

NAV = [
    ("/", "Home"),
    ("/demo", "Live Demo"),
    ("/report", "Reports"),
    ("/sample", "Sample"),
    ("/how-it-works", "How It Works"),
    ("/business", "Business / API"),
    ("/pricing", "Pricing"),
    ("/faq", "FAQ"),
]

FOOTER_COLUMNS = [
    ("The agent", [
        ("/demo", "Live demo"),
        ("/report", "Generate a report"),
        ("/sample", "See a sample"),
    ]),
    ("Understand", [
        ("/how-it-works", "How it works"),
        ("/faq", "Questions"),
    ]),
    ("Business", [
        ("/business", "API and integration"),
        ("/business#endpoints", "API reference"),
        ("/pricing", "Pricing"),
        ("/book-meeting", "Book a meeting"),
        ("/contact", "Request a demo"),
    ]),
]


# ======================================================================
# SHELL
# ======================================================================

def head(page: dict) -> str:
    slug = page["slug"]
    path = "/" if slug == "index" else f"/{slug}"
    canonical = f"{BASE_URL}{path}"

    title = page["title"]
    description = page["description"]

    schema = page.get("schema") or []
    if not isinstance(schema, list):
        schema = [schema]

    schema_tags = "".join(
        f'<script type="application/ld+json">'
        f'{json.dumps(item, separators=(",", ":"))}</script>'
        for item in schema
    )

    noindex = (
        '<meta name="robots" content="noindex, nofollow">'
        if page.get("noindex") else
        '<meta name="robots" content="index, follow, max-image-preview:large">'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(description)}">
{noindex}
<link rel="canonical" href="{canonical}">

<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{html.escape(description)}">
<meta property="og:url" content="{canonical}">
<meta property="og:locale" content="en_IN">

<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{html.escape(title)}">
<meta name="twitter:description" content="{html.escape(description)}">

<meta name="theme-color" content="#4a0f1f">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='22' fill='%234a0f1f'/><text y='72' x='50' text-anchor='middle' font-size='62' fill='%23e0b350'>&#2384;</text></svg>">
<link rel="stylesheet" href="/static/app.css">
{schema_tags}
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
"""


def nav(current_slug: str) -> str:
    links = []

    for path, label in NAV:
        slug = "index" if path == "/" else path.lstrip("/")
        current = ' aria-current="page"' if slug == current_slug else ""
        links.append(f'<a href="{path}"{current}>{label}</a>')

    links.append(
        '<a class="btn btn-primary btn-sm" href="/report">Get your chart</a>'
    )

    return f"""<header class="nav">
  <div class="nav-inner">
    <a class="brand" href="/">
      <span class="brand-mark" aria-hidden="true">&#2384;</span>
      <span>Sanatan Drishti<small>Jyotish &middot; calculated</small></span>
    </a>
    <button class="nav-toggle" type="button" aria-expanded="false"
            aria-label="Menu">&#9776;</button>
    <nav class="nav-links" aria-label="Main">
      {"".join(links)}
    </nav>
  </div>
</header>
"""


def footer() -> str:
    columns = []

    for heading, links in FOOTER_COLUMNS:
        items = "".join(
            f'<li><a href="{path}">{label}</a></li>' for path, label in links
        )
        columns.append(f"<div><h4>{heading}</h4><ul>{items}</ul></div>")

    contact = ""
    if config.CONTACT_EMAIL:
        contact = (
            f'<li><a href="mailto:{config.CONTACT_EMAIL}">'
            f'{config.CONTACT_EMAIL}</a></li>'
        )

    return f"""<footer class="footer">
  <div class="mandala" aria-hidden="true"></div>
  <div class="wrap">
    <div class="footer-grid">
      <div>
        <h4>Sanatan Drishti</h4>
        <p>Vedic birth charts calculated from real ephemeris data &mdash;
           sidereal positions, Lahiri ayanamsa, whole-sign houses &mdash;
           and read in the traditional way.</p>
        <ul>{contact}</ul>
      </div>
      {"".join(columns)}
    </div>

    <div class="disclaimer">
      <strong>What this is, plainly.</strong>
      The planetary positions in every report are astronomical
      calculations and can be checked against any ephemeris. Their
      meanings are traditional Jyotish interpretation, offered for
      reflection. Nothing here is medical, legal or financial advice,
      and no report predicts a guaranteed event.
    </div>

    <div class="footer-bottom">
      <span>&copy; 2026 Sanatan Drishti. All rights reserved.</span>
      <span>Charts calculated in India &middot; Prices in INR</span>
    </div>
  </div>
</footer>
"""


def tail(page: dict) -> str:
    scripts = page.get("scripts", "")
    return f"""<script src="/static/app.js"></script>
{scripts}
</body>
</html>
"""


# ======================================================================
# SHARED FRAGMENTS
# ======================================================================

def birth_form(button_label: str, form_id: str = "birth-form") -> str:
    """
    The birth-details form. Hour, minute and AM/PM are separate controls
    because that is how a birth certificate reads; app.js converts to
    24-hour before anything is sent.
    """

    return f"""<form class="birth" id="{form_id}" autocomplete="off" novalidate>
  <div class="field">
    <label for="name">Full name</label>
    <input id="name" name="name" required autocomplete="name"
           placeholder="e.g. Anant Pratap Singh">
  </div>

  <div class="row">
    <div class="field">
      <label for="dob">Date of birth</label>
      <input id="dob" name="dob" type="date" required>
    </div>

    <div class="field">
      <label for="time-hour">Time of birth</label>
      <div class="time-group">
        <select id="time-hour" data-time-hour required aria-label="Hour"></select>
        <select id="time-minute" data-time-minute required aria-label="Minute"></select>
        <div class="meridiem">
          <input type="radio" name="meridiem" id="am" value="AM"
                 data-time-meridiem checked>
          <label for="am">AM</label>
          <input type="radio" name="meridiem" id="pm" value="PM"
                 data-time-meridiem>
          <label for="pm">PM</label>
        </div>
      </div>
      <span class="hint">As exact as you can &mdash; the Lagna moves
        about one degree every four minutes.</span>
    </div>
  </div>

  <div class="field">
    <label for="pob">Place of birth</label>
    <input id="pob" name="pob" required autocomplete="off"
           placeholder="e.g. Lucknow, India">
    <span class="hint">City and country. We look up the coordinates and
      the historical timezone for that date.</span>
  </div>

  <button class="btn btn-primary btn-block" id="go" type="submit">
    {button_label}
  </button>
</form>"""


def plan_card(plan, featured: bool = False, cta: str = "", note: str = "") -> str:
    locked = [
        f'<li class="locked">{html.escape(section)}</li>'
        for section in plans.ALL_SECTIONS
        if section not in plan.sections
    ]

    features = "".join(
        f"<li>{html.escape(feature)}</li>" for feature in plan.features
    )

    # Free shows what it does not include, so the gap is honest and visible.
    locked_block = ""
    if locked and plan.id == "free":
        locked_block = (
            '<p class="small muted" style="margin:14px 0 6px">'
            "Not included:</p><ul>" + "".join(locked[:6]) +
            (f'<li class="locked">and {len(locked) - 6} more sections</li>'
             if len(locked) > 6 else "") + "</ul>"
        )

    price = (
        '<div class="price"><span class="amount">Free</span></div>'
        '<div class="price-usd">No card, no account</div>'
        if plan.price_inr_month == 0 else
        f'<div class="price"><span class="amount">{plan.price_inr_display}</span>'
        f'<span class="per">/ month</span></div>'
        f'<div class="price-usd">about {plan.price_usd_display} per month '
        f'&middot; charged in rupees</div>'
    )

    badge = '<span class="plan-badge">Most chosen</span>' if featured else ""

    return f"""<article class="plan{' featured' if featured else ''}">
  {badge}
  <span class="audience-tag tag-b2c">For individuals</span>
  <h3>{html.escape(plan.name)}</h3>
  <p class="plan-tag">{html.escape(plan.tagline)}</p>
  {price}
  <ul>{features}</ul>
  {locked_block}
  {cta}
  <p class="plan-foot">{note}</p>
</article>"""


def business_band() -> str:
    plan = plans.BUSINESS

    features = "".join(
        f"<li>{html.escape(feature)}</li>" for feature in plan.features
    )

    annual_block = ""
    if plan.price_inr_year:
        annual_block = f"""<div class="annual-price">
          <s class="was">{plan.price_inr_year_full_display}/year</s>
          <span class="now">{plan.price_inr_year_display}<span class="per">&nbsp;/ year</span></span>
          <span class="save-badge">SAVE {plan.annual_savings_display} &mdash;
            {plan.annual_discount_percent}% OFF</span>
        </div>
        <div class="price-usd">about {plan.price_usd_year_display} per year
          &middot; billed annually</div>"""

    return f"""<div class="business-band">
  <div class="mandala" aria-hidden="true"
       style="width:360px;height:360px;top:-160px;right:-90px;opacity:.3"></div>
  <div class="inner">
    <span class="audience-tag tag-b2b">For businesses</span>
    <h2>Business &amp; API</h2>
    <p class="lede">{html.escape(plan.tagline)}</p>

    <div class="grid grid-2" style="margin-top:26px;align-items:start">
      <div>
        <div class="price">
          <span class="amount">{plan.price_inr_display}</span>
          <span class="per">/ month</span>
        </div>
        <div class="price-usd">about {plan.price_usd_display} per month
          &middot; billed monthly</div>
        {annual_block}
        <ul>{features}</ul>
        <p class="small muted" style="margin-top:14px">First 3
          customisations are free. Substantial additional development is
          quoted separately, in writing, before any work starts.</p>
      </div>
      <div>
        <h3>Get started</h3>
        <p>Tell us about your business and we will set up a working call
          against the live agent &mdash; reports, Yoga analysis, marriage
          matching, horoscope, languages, and how it sits inside your
          product.</p>
        <a class="btn btn-gold btn-block" href="/book-meeting">Book a Meeting</a>
        <a class="btn btn-ghost btn-block" href="/contact"
           style="margin-top:10px">Request a Demo</a>
      </div>
    </div>
  </div>
</div>"""


# ======================================================================
# WRITE
# ======================================================================

def render(page: dict) -> str:
    return (
        head(page)
        + nav(page["slug"])
        + '<main id="main">'
        + page["body"]
        + "</main>"
        + footer()
        + tail(page)
    )


# Pages this generator must not touch.
#
# HAND_WRITTEN are richer than a generated page can be - the agent demo,
# the enquiry form and the control panel are applications, not marketing
# copy, and regenerating them would replace working software with a
# static page.
#
# RETIRED belonged to the payment system. Their definitions may still
# sit in site_pages.py, but writing them out would put a pricing table
# and a checkout flow back on a site that cannot take payments.
HAND_WRITTEN = {"index", "admin", "demo", "contact", "book-meeting", "feedback"}

# "checkout" belonged to the retired payment system - there is no
# checkout flow any more. "pricing" is back in service, rewritten as
# the B2B-only pricing page (Sanatan Drishti sells to businesses, not
# individual subscriptions - see plans.py).
RETIRED = {"checkout"}


def build(pages: list) -> None:
    WEB_DIR.mkdir(parents=True, exist_ok=True)

    if not config.PUBLIC_BASE_URL:
        print("  ! PUBLIC_BASE_URL is not set in .env - canonical and")
        print("    Open Graph URLs use a placeholder. Set it and re-run")
        print("    before submitting the site to Google Search Console.")
        print()

    written = 0

    for page in pages:

        slug = page["slug"]

        if slug in RETIRED:
            print(f"  - {slug + '.html':22} skipped (payment page, retired)")
            continue

        if slug in HAND_WRITTEN:
            print(f"  - {slug + '.html':22} skipped (hand-written app page)")
            continue

        target = WEB_DIR / f"{slug}.html"
        target.write_text(render(page), encoding="utf-8", newline="\n")
        written += 1

        h1_count = len(re.findall(r"<h1\b", page["body"], re.I))
        flag = "  " if h1_count == 1 else " !"
        print(f"{flag} {target.name:22} {len(page['body']):6,d} bytes  "
              f"h1x{h1_count}  {page['title'][:46]}")

    print()
    print(f"  {written} generated, "
          f"{len(HAND_WRITTEN | RETIRED & {p['slug'] for p in pages})} left alone.")


if __name__ == "__main__":
    from site_pages import PAGES

    print("=" * 72)
    print(f"  Building {SITE_NAME} -> {WEB_DIR}")
    print(f"  Base URL: {BASE_URL}")
    print("=" * 72)

    build(PAGES)

    print("=" * 72)
