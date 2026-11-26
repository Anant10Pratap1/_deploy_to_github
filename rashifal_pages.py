"""
Sanatan Drishti - the 12 daily Rashifal pages (/rashifal/mesha-aries ... /rashifal/meena-pisces)
and their index (/rashifal), rendered on the server so search engines read the whole content.

Every sentence is assembled from calculated values (rashifal.for_sign over the live sky, and
muhurta.day_timings for the day's Panchang timings). Nothing is written by a language model and
nothing is invented: a page says what the transits are today, which house from the Moon sign
each falls in, and what the classical table says about that house. Every value is HTML-escaped.
"""

from __future__ import annotations

import html
import json
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import rashifal as R

IST = ZoneInfo("Asia/Kolkata")
ORDINAL = {1: "1st", 2: "2nd", 3: "3rd"}


def _o(n: int) -> str:
    return ORDINAL.get(n, f"{n}th")


def e(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _head(title: str, description: str, canonical: str, ld: List[Dict[str, Any]], lang: str = "en",
          alternates: Optional[Dict[str, str]] = None) -> str:
    def block(x: Dict[str, Any]) -> str:
        text = json.dumps(x, ensure_ascii=False).replace("</", "<\\/")      # cannot close the script tag
        return '<script type="application/ld+json">' + text + "</script>"

    lds = "".join(block(x) for x in ld)
    alt = "".join(f'<link rel="alternate" hreflang="{e(k)}" href="{e(v)}">' for k, v in (alternates or {}).items())
    locale = "hi_IN" if lang == "hi" else "en_IN"
    return f"""<!DOCTYPE html>
<html lang="{e(lang)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<meta name="robots" content="index, follow, max-image-preview:large">
<link rel="canonical" href="{e(canonical)}">
{alt}
<meta property="og:type" content="article">
<meta property="og:site_name" content="Sanatan Drishti">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:locale" content="{locale}">
<meta name="twitter:card" content="summary">
<meta name="theme-color" content="#2e0812">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100' rx='22' fill='%234a0f1f'/><text y='72' x='50' text-anchor='middle' font-size='62' fill='%23e0b350'>&#2384;</text></svg>">
<link rel="stylesheet" href="/static/landing.css">
{lds}
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="lp-nav">
  <div class="lp-wrap lp-nav-inner">
    <a class="lp-brand" href="/" aria-label="Sanatan Drishti home">
      <span class="lp-mark" aria-hidden="true">&#2384;</span>
      <span class="lp-brand-text">Sanatan Drishti<small>Jyotish &middot; calculated</small></span>
    </a>
    <button class="lp-toggle" type="button" aria-expanded="false" aria-controls="lp-menu">
      <span class="lp-visually-hidden">Menu</span><span aria-hidden="true">&#9776;</span>
    </button>
    <nav class="lp-menu" id="lp-menu" aria-label="Main">
      <a href="/#sky">Sky now</a><a href="/#kundli">Free Kundli</a><a href="/#panchang">Panchang</a>
      <a href="/rashifal">Rashifal</a><a href="/kundli-milan">Kundli Milan</a><a class="lp-nav-ai" href="/app#astrologer">&#10022; AI Astrologer</a><a href="/#reports">Reports</a><a href="/how-it-works">About</a>
      <a class="lp-signin" href="/login">Sign in</a>
      <a class="lp-btn lp-btn-gold lp-btn-sm" href="/login#signup">Get started</a>
    </nav>
  </div>
</header>
<main id="main">
"""


def _foot(base: str) -> str:
    links = "".join(f'<a href="{e(base)}/rashifal/{e(s)}">{e(r)} ({e(en)})</a>'
                    for s, r, en in zip(R.SLUGS, R.RASHI, R.SIGNS))
    return f"""</main>
<footer class="lp-footer">
  <div class="lp-wrap lp-footer-grid">
    <div>
      <p class="lp-brand-text">Sanatan Drishti<small>Jyotish &middot; calculated</small></p>
      <p class="lp-fine">Planetary positions are astronomical calculations. Rashi, house and transit verdicts are traditional Jyotish conventions applied to those numbers, not predictions or scientific claims.</p>
    </div>
    <nav aria-label="Daily Rashifal">{links}</nav>
  </div>
</footer>
<script src="/static/nav.js"></script>
<script src="/static/whatsapp.js"></script>
</body>
</html>
"""


def _when(sky: Dict[str, Any]):
    at = datetime.fromisoformat(sky["computed_at"].replace("Z", "+00:00")).astimezone(IST)
    return at, f"{at.day} {at:%B %Y}", f"{at:%H:%M}"


def sign_page(i: int, sky: Dict[str, Any], timings: Optional[Dict[str, Any]], base: str) -> str:
    s = R.for_sign(R.SIGNS[i], sky["planets"])
    at, day, hhmm = _when(sky)
    rashi, en, dev = R.RASHI[i], R.SIGNS[i], R.DEVANAGARI[i]
    url = f"{base}/rashifal/{R.SLUGS[i]}"
    rows = {t["key"]: t for t in s["transits"]}
    moon = rows["moon"]
    good = [t for t in s["transits"] if t["favourable"] is True]
    bad = [t for t in s["transits"] if t["favourable"] is False]
    good_areas = sorted({t["theme"] for t in good})
    care_areas = sorted({t["theme"] for t in bad})

    title = f"{rashi} ({en}) Rashifal Today, {day} | {dev} राशिफल | Sanatan Drishti"
    description = (f"{rashi} ({en}) daily rashifal for {day}: the Moon in {moon['rashi']}, your {_o(moon['house'])} "
                   f"house. {s['score'].capitalize()}. Calculated sidereal transits, Lahiri ayanamsa.")
    ld = [{"@context": "https://schema.org", "@type": "Article", "headline": f"{rashi} ({en}) Rashifal for {day}",
           "inLanguage": "en-IN", "datePublished": at.date().isoformat(), "dateModified": sky["computed_at"],
           "author": {"@type": "Organization", "name": "Sanatan Drishti"},
           "publisher": {"@type": "Organization", "name": "Sanatan Drishti"},
           "mainEntityOfPage": url, "about": f"{en} Moon sign daily transits (Gochara)"},
          {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
              {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{base}/"},
              {"@type": "ListItem", "position": 2, "name": "Rashifal", "item": f"{base}/rashifal"},
              {"@type": "ListItem", "position": 3, "name": f"{rashi} ({en})", "item": url}]}]

    lead = (f"Today the Moon moves through {e(moon['rashi'])} ({e(moon['sign'])}), the {_o(moon['house'])} house from "
            f"{e(rashi)}: {e(moon['theme'])}. {e(s['score'].capitalize())}.")
    chandra = ('<p class="lp-warn"><strong>Chandrashtama today.</strong> The Moon is in the 8th house from '
               f'{e(rashi)}, which tradition treats as a day for caution: avoid starting important work if it can wait.</p>'
               if s["chandrashtama"] else "")
    areas = ""
    if good_areas:
        areas += f"<p><strong>Supported today:</strong> {e('; '.join(good_areas))}.</p>"
    if care_areas:
        areas += f"<p><strong>Needs care:</strong> {e('; '.join(care_areas))}.</p>"

    trs = []
    notes = []
    for t in s["transits"]:
        verdict = ("Supportive" if t["favourable"] is True else "Challenging" if t["favourable"] is False
                   else ("Chandrashtama" if t["house"] == 8 else "Moon: see above"))
        cls = "lp-verdict-good" if t["favourable"] is True else "lp-verdict-bad" if t["favourable"] is False else "lp-muted"
        retro = " (retrograde)" if t["retrograde"] and t["key"] not in ("rahu", "ketu") else ""
        r_mark = (' <abbr class="lp-retro-mark" title="retrograde">R</abbr>'
                  if t["retrograde"] and t["key"] not in ("rahu", "ketu") else "")
        trs.append(f'<tr><td class="lp-graha">{e(t["graha"])}{r_mark}</td>'
                   f'<td>{e(t["rashi"])}<span class="lp-hide-sm"> ({e(t["sign"])})</span></td>'
                   f'<td>{t["house"]}</td><td class="{cls}">{e(verdict)}</td><td class="lp-hide-sm">{e(t["theme"])}</td></tr>')
        if t["key"] != "moon":
            judgement = ("a classically supportive position" if t["favourable"]
                         else "a position the classical table treats as challenging")
            notes.append(f"<li><strong>{e(t['graha'])}</strong>{e(retro)} in {e(t['rashi'])} is your {_o(t['house'])} "
                         f"house ({e(t['theme'])}): {judgement}.</li>")

    pan = ""
    if timings:
        p = sky.get("panchang") or {}
        hm = lambda iso: e(str(iso)[11:16])                                   # noqa: E731
        span = lambda x: f"{hm(x['start'])}&ndash;{hm(x['end'])}"            # noqa: E731
        wins = ", ".join(f"{hm(w['start'])}&ndash;{hm(w['end'])} ({e(w['source'])})" for w in timings.get("good_windows") or [])
        pan = f"""
    <section class="lp-section" aria-labelledby="pan-h" style="padding-top:8px">
      <h2 id="pan-h">Today's Panchang</h2>
      <p class="lp-fine">Timings for Ujjain, India (IST). The tithi and nakshatra are the same everywhere at this moment; sunrise-based timings differ by a few minutes across India. <a href="/#panchang">Timings for your own location</a>.</p>
      <div class="lp-table-wrap"><table class="lp-table"><tbody>
        <tr><td>Weekday</td><td>{e(timings['vara'])}</td></tr>
        <tr><td>Tithi</td><td>{e(p.get('paksha', ''))} {e(p.get('tithi', ''))}</td></tr>
        <tr><td>Nakshatra</td><td>{e(p.get('nakshatra', ''))}</td></tr>
        <tr><td>Yoga / Karana</td><td>{e(p.get('yoga', ''))} / {e(p.get('karana', ''))}</td></tr>
        <tr><td>Sunrise / Sunset</td><td>{hm(timings['sunrise'])} / {hm(timings['sunset'])}</td></tr>
        <tr><td>Rahu Kaal</td><td>{span(timings['rahu_kaal'])}</td></tr>
        <tr><td>Abhijit muhurta</td><td>{span(timings['abhijit_muhurta'])}{(' &middot; ' + e(timings['abhijit_muhurta']['note'])) if timings['abhijit_muhurta'].get('note') else ''}</td></tr>
        <tr><td>Good windows</td><td>{wins or '&ndash;'}</td></tr>
      </tbody></table></div>
    </section>"""

    others = "".join(f'<a class="lp-rashi-btn" href="/rashifal/{e(R.SLUGS[j])}"><b>{e(R.RASHI[j])}</b><small>{e(R.SIGNS[j])}</small></a>'
                     for j in range(12) if j != i)

    body = f"""
<section class="lp-section lp-rashifal" style="padding-top:36px">
  <div class="lp-wrap lp-narrow">
    <nav class="lp-fine" aria-label="Breadcrumb"><a href="/">Home</a> &rsaquo; <a href="/rashifal">Rashifal</a> &rsaquo; {e(rashi)} &middot; <a href="/hi/rashifal/{e(R.SLUGS[i])}" hreflang="hi" lang="hi">हिंदी में पढ़ें</a></nav>
    <p class="lp-eyebrow lp-eyebrow-dark">Daily Rashifal &middot; {e(dev)} राशिफल</p>
    <h1>{e(rashi)} ({e(en)}) Rashifal for {e(day)}</h1>
    <p class="lp-sub">For people whose <strong>Moon sign</strong> is {e(rashi)}. Ruled by {e(R.SIGN_LORD[i])}. Calculated at {e(hhmm)} IST from the planets' sidereal positions (Lahiri ayanamsa).</p>
    <p>{lead}</p>
    {chandra}
    {areas}
    <div class="lp-table-wrap"><table class="lp-table lp-wrap-cells">
      <caption class="lp-visually-hidden">Today's transits counted from {e(rashi)}</caption>
      <thead><tr><th scope="col">Graha</th><th scope="col">Transiting</th><th scope="col">House</th><th scope="col">Verdict</th><th scope="col" class="lp-hide-sm">Area of life</th></tr></thead>
      <tbody>{''.join(trs)}</tbody>
    </table></div>
    <h2 style="margin-top:28px">Graha by graha</h2>
    <ul>{''.join(notes)}</ul>
    <div class="lp-upsell">
      <p>This page reads only your Moon sign. Your personal horoscope also weighs your own dasha and the yogas in your chart.</p>
      <a class="lp-btn lp-btn-gold lp-btn-sm" href="/#kundli">Find your Moon sign: free Kundli</a>
    </div>
  </div>
</section>
<div class="lp-wrap lp-narrow">{pan}
  <section class="lp-section" style="padding-top:8px" aria-labelledby="m-h">
    <h2 id="m-h">How this is calculated</h2>
    <p class="lp-fine">{e(R.all_signs(sky)['method'])} Positions at {e(sky['computed_at'])} (UTC); Lahiri ayanamsa {e(sky['ayanamsa']['dms'])}. The Moon changes sign about every 2&frac14; days, so this page can change during the day.</p>
  </section>
  <section class="lp-section" style="padding-top:8px" aria-labelledby="o-h">
    <h2 id="o-h">Rashifal for the other signs</h2>
    <div class="lp-rashi-picker">{others}</div>
  </section>
</div>
"""
    alts = {"en-IN": url, "hi-IN": f"{base}/hi/rashifal/{R.SLUGS[i]}", "x-default": url}
    return _head(title, description, url, ld, "en", alts) + body + _foot(base)


def index_page(sky: Dict[str, Any], base: str) -> str:
    at, day, hhmm = _when(sky)
    title = f"Rashifal Today, {day}: All 12 Moon Signs | आज का राशिफल | Sanatan Drishti"
    description = (f"Daily rashifal for {day} for all 12 Moon signs, from calculated sidereal transits (Lahiri). "
                   "Mesha to Meena: which house each graha transits from your Moon sign, and the classical verdict.")
    url = f"{base}/rashifal"
    cards = []
    for i in range(12):
        s = R.for_sign(R.SIGNS[i], sky["planets"])
        flag = ' &middot; <span class="lp-verdict-bad">Chandrashtama</span>' if s["chandrashtama"] else ""
        cards.append(f'<a class="lp-report" href="/rashifal/{e(R.SLUGS[i])}" style="text-decoration:none">'
                     f'<span class="lp-report-ico" aria-hidden="true">{e(R.DEVANAGARI[i][:1])}</span>'
                     f'<h3>{e(R.RASHI[i])} ({e(R.SIGNS[i])}) &middot; {e(R.DEVANAGARI[i])}</h3>'
                     f'<p>Moon in your {_o(s["moon_house"])} house; {e(s["score"])}{flag}.</p></a>')
    ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"Rashifal for {day}",
           "inLanguage": "en-IN", "dateModified": sky["computed_at"], "url": url,
           "hasPart": [{"@type": "Article", "url": f"{base}/rashifal/{s}"} for s in R.SLUGS]}]
    body = f"""
<section class="lp-section lp-rashifal" style="padding-top:36px">
  <div class="lp-wrap">
    <p class="lp-eyebrow lp-eyebrow-dark">आज का राशिफल &middot; updated through the day &middot; <a href="/hi/rashifal" hreflang="hi" lang="hi">हिंदी में</a></p>
    <h1>Rashifal for {e(day)}</h1>
    <p class="lp-sub">Choose your <strong>Moon sign</strong>. Each page shows where the nine grahas are transiting from it right now (calculated at {e(hhmm)} IST), with the classical verdict for each house. Not sure of your Moon sign? <a href="/#kundli">Generate your free Kundli</a>.</p>
    <div class="lp-report-grid">{''.join(cards)}</div>
  </div>
</section>
"""
    alts = {"en-IN": url, "hi-IN": f"{base}/hi/rashifal", "x-default": url}
    return _head(title, description, url, ld, "en", alts) + body + _foot(base)


# =====================================================================================
# Hindi edition: /hi/rashifal and /hi/rashifal/<slug> (same calculation, Hindi wording)
# =====================================================================================

def _head_hi_nav(html_head: str) -> str:
    """Swap the English menu for a Hindi one on the Hindi pages."""
    en_menu = '''      <a href="/#sky">Sky now</a><a href="/#kundli">Free Kundli</a><a href="/#panchang">Panchang</a>
      <a href="/rashifal">Rashifal</a><a href="/kundli-milan">Kundli Milan</a><a class="lp-nav-ai" href="/app#astrologer">&#10022; AI Astrologer</a><a href="/#reports">Reports</a><a href="/how-it-works">About</a>
      <a class="lp-signin" href="/login">Sign in</a>
      <a class="lp-btn lp-btn-gold lp-btn-sm" href="/login#signup">Get started</a>'''
    hi_menu = '''      <a href="/#sky">आज का आकाश</a><a href="/#kundli">मुफ़्त कुंडली</a><a href="/#panchang">पंचांग</a>
      <a href="/hi/rashifal">राशिफल</a><a href="/hi/kundli-milan">कुंडली मिलान</a><a class="lp-nav-ai" href="/app#astrologer">&#10022; AI ज्योतिषी</a><a href="/rashifal" hreflang="en" lang="en">English</a>
      <a class="lp-signin" href="/login">साइन इन</a>
      <a class="lp-btn lp-btn-gold lp-btn-sm" href="/login#signup">शुरू करें</a>'''
    return html_head.replace(en_menu, hi_menu).replace("Skip to content", "मुख्य सामग्री पर जाएँ")


def _foot_hi(base: str) -> str:
    import hindi as H
    links = "".join(f'<a href="{e(base)}/hi/rashifal/{e(s)}">{e(H.RASHI[k])} राशिफल</a>' for k, s in enumerate(R.SLUGS))
    return f"""</main>
<footer class="lp-footer" lang="hi">
  <div class="lp-wrap lp-footer-grid">
    <div>
      <p class="lp-brand-text">सनातन दृष्टि<small>Jyotish &middot; calculated</small></p>
      <p class="lp-fine">ग्रहों की स्थितियाँ खगोलीय गणना हैं। राशि, भाव और गोचर के फल पारंपरिक ज्योतिष के नियम हैं जो इन अंकों पर लागू किए गए हैं; ये भविष्यवाणी या वैज्ञानिक दावे नहीं हैं।</p>
    </div>
    <nav aria-label="दैनिक राशिफल">{links}</nav>
  </div>
</footer>
<script src="/static/nav.js"></script>
<script src="/static/whatsapp.js"></script>
</body>
</html>
"""


def _when_hi(sky: Dict[str, Any]):
    import hindi as H
    at = datetime.fromisoformat(sky["computed_at"].replace("Z", "+00:00")).astimezone(IST)
    return at, H.date(at.day, at.month, at.year), f"{at:%H:%M}"


def sign_page_hi(i: int, sky: Dict[str, Any], timings: Optional[Dict[str, Any]], base: str) -> str:
    import hindi as H
    s = R.for_sign(R.SIGNS[i], sky["planets"])
    at, day, hhmm = _when_hi(sky)
    rashi = H.RASHI[i]
    url = f"{base}/hi/rashifal/{R.SLUGS[i]}"
    en_url = f"{base}/rashifal/{R.SLUGS[i]}"
    rows = {t["key"]: t for t in s["transits"]}
    moon = rows["moon"]
    good = [t for t in s["transits"] if t["favourable"] is True]
    bad = [t for t in s["transits"] if t["favourable"] is False]
    total = len(good) + len(bad)

    title = f"{rashi} राशिफल आज, {day} | {R.RASHI[i]} ({R.SIGNS[i]}) | सनातन दृष्टि"
    description = (f"{rashi} राशि का आज का राशिफल ({day}): चंद्रमा {H.sign(moon['sign'])} राशि में, आपके "
                   f"{H.ORDINAL[moon['house']]} भाव में। {total} में से {len(good)} ग्रह अनुकूल भावों में। "
                   "ग्रहों की वास्तविक सायन-निरयण (लाहिड़ी) गणना पर आधारित।")
    ld = [{"@context": "https://schema.org", "@type": "Article", "headline": f"{rashi} राशिफल, {day}",
           "inLanguage": "hi-IN", "datePublished": at.date().isoformat(), "dateModified": sky["computed_at"],
           "author": {"@type": "Organization", "name": "Sanatan Drishti"},
           "publisher": {"@type": "Organization", "name": "Sanatan Drishti"}, "mainEntityOfPage": url},
          {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
              {"@type": "ListItem", "position": 1, "name": "होम", "item": f"{base}/"},
              {"@type": "ListItem", "position": 2, "name": "राशिफल", "item": f"{base}/hi/rashifal"},
              {"@type": "ListItem", "position": 3, "name": f"{rashi} राशिफल", "item": url}]}]

    lead = (f"आज चंद्रमा {e(H.sign(moon['sign']))} राशि से गुज़र रहा है, जो {e(rashi)} से "
            f"{e(H.ORDINAL[moon['house']])} भाव है: {e(H.HOUSE_THEME[moon['house']])}। "
            f"{total} में से {len(good)} ग्रह शास्त्रीय रूप से अनुकूल भावों में हैं।")
    chandra = ('<p class="lp-warn"><strong>आज चंद्राष्टम है।</strong> चंद्रमा आपकी राशि से आठवें भाव में है, '
               'जिसे परंपरा में सावधानी का दिन माना जाता है: कोई महत्वपूर्ण कार्य टाला जा सके तो आज शुरू न करें।</p>'
               if s["chandrashtama"] else "")
    areas = ""
    if good:
        areas += "<p><strong>आज अनुकूल:</strong> " + e("; ".join(sorted({H.HOUSE_THEME[t["house"]] for t in good}))) + "।</p>"
    if bad:
        areas += "<p><strong>सावधानी रखें:</strong> " + e("; ".join(sorted({H.HOUSE_THEME[t["house"]] for t in bad}))) + "।</p>"

    trs, notes = [], []
    for t in s["transits"]:
        name = H.GRAHA[t["key"]]
        verdict = ("अनुकूल" if t["favourable"] is True else "प्रतिकूल" if t["favourable"] is False
                   else ("चंद्राष्टम" if t["house"] == 8 else "ऊपर देखें"))
        cls = "lp-verdict-good" if t["favourable"] is True else "lp-verdict-bad" if t["favourable"] is False else "lp-muted"
        r_mark = (' <abbr class="lp-retro-mark" title="वक्री">व</abbr>'
                  if t["retrograde"] and t["key"] not in ("rahu", "ketu") else "")
        trs.append(f'<tr><td class="lp-graha">{e(name)}{r_mark}</td><td>{e(H.sign(t["sign"]))}</td>'
                   f'<td>{t["house"]}</td><td class="{cls}">{e(verdict)}</td>'
                   f'<td class="lp-hide-sm">{e(H.HOUSE_THEME[t["house"]])}</td></tr>')
        if t["key"] != "moon":
            judgement = "शास्त्रीय रूप से अनुकूल स्थिति" if t["favourable"] else "शास्त्रीय तालिका के अनुसार प्रतिकूल स्थिति"
            retro = " (वक्री)" if r_mark else ""
            notes.append(f"<li><strong>{e(name)}</strong>{retro} {e(H.sign(t['sign']))} राशि में, आपके "
                         f"{e(H.ORDINAL[t['house']])} भाव ({e(H.HOUSE_THEME[t['house']])}) में है: {judgement}।</li>")

    pan = ""
    if timings:
        p = sky.get("panchang") or {}
        hm = lambda iso: e(str(iso)[11:16])                                   # noqa: E731
        span = lambda x: f"{hm(x['start'])}&ndash;{hm(x['end'])}"            # noqa: E731
        wins = ", ".join(f"{hm(w['start'])}&ndash;{hm(w['end'])} ({e(H.lookup(H.WINDOW_SOURCE, w['source']))})"
                         for w in timings.get("good_windows") or [])
        abhijit_note = " &middot; बुधवार को परंपरा में प्रयोग नहीं होता" if timings["abhijit_muhurta"].get("note") else ""
        pan = f"""
    <section class="lp-section" aria-labelledby="pan-h" style="padding-top:8px">
      <h2 id="pan-h">आज का पंचांग</h2>
      <p class="lp-fine">समय उज्जैन (भारतीय मानक समय) के अनुसार। तिथि और नक्षत्र इस क्षण पूरे विश्व में एक ही हैं; सूर्योदय पर आधारित समय भारत में स्थान के अनुसार कुछ मिनट बदलते हैं। <a href="/#panchang">अपने स्थान का समय देखें</a>।</p>
      <div class="lp-table-wrap"><table class="lp-table lp-wrap-cells"><tbody>
        <tr><td>वार</td><td>{e(H.vara(timings['vara']))}</td></tr>
        <tr><td>तिथि</td><td>{e(H.lookup(H.PAKSHA, p.get('paksha')))} {e(H.lookup(H.TITHI, p.get('tithi')))}</td></tr>
        <tr><td>नक्षत्र</td><td>{e(H.lookup(H.NAKSHATRA, p.get('nakshatra')))}</td></tr>
        <tr><td>योग / करण</td><td>{e(H.lookup(H.YOGA, p.get('yoga')))} / {e(H.lookup(H.KARANA, p.get('karana')))}</td></tr>
        <tr><td>सूर्योदय / सूर्यास्त</td><td>{hm(timings['sunrise'])} / {hm(timings['sunset'])}</td></tr>
        <tr><td>राहु काल</td><td>{span(timings['rahu_kaal'])}</td></tr>
        <tr><td>अभिजीत मुहूर्त</td><td>{span(timings['abhijit_muhurta'])}{abhijit_note}</td></tr>
        <tr><td>शुभ समय</td><td>{wins or '&ndash;'}</td></tr>
      </tbody></table></div>
    </section>"""

    others = "".join(f'<a class="lp-rashi-btn" href="/hi/rashifal/{e(R.SLUGS[j])}"><b>{e(H.RASHI[j])}</b><small>{e(R.RASHI[j])}</small></a>'
                     for j in range(12) if j != i)
    body = f"""
<section class="lp-section lp-rashifal" style="padding-top:36px" lang="hi">
  <div class="lp-wrap lp-narrow">
    <nav class="lp-fine" aria-label="ब्रेडक्रम्ब"><a href="/">होम</a> &rsaquo; <a href="/hi/rashifal">राशिफल</a> &rsaquo; {e(rashi)} &middot; <a href="/rashifal/{e(R.SLUGS[i])}" hreflang="en" lang="en">Read in English</a></nav>
    <p class="lp-eyebrow lp-eyebrow-dark">दैनिक राशिफल &middot; {e(R.RASHI[i])} ({e(R.SIGNS[i])})</p>
    <h1>{e(rashi)} राशिफल: {e(day)}</h1>
    <p class="lp-sub">जिनकी <strong>चंद्र राशि</strong> {e(rashi)} है, उनके लिए। राशि स्वामी: {e(H.GRAHA_BY_NAME[R.SIGN_LORD[i]])}। गणना {e(hhmm)} बजे (IST), ग्रहों की निरयण स्थिति (लाहिड़ी अयनांश) से।</p>
    <p>{lead}</p>
    {chandra}
    {areas}
    <div class="lp-table-wrap"><table class="lp-table lp-wrap-cells">
      <caption class="lp-visually-hidden">{e(rashi)} से आज का गोचर</caption>
      <thead><tr><th scope="col">ग्रह</th><th scope="col">राशि</th><th scope="col">भाव</th><th scope="col">फल</th><th scope="col" class="lp-hide-sm">जीवन का क्षेत्र</th></tr></thead>
      <tbody>{''.join(trs)}</tbody>
    </table></div>
    <h2 style="margin-top:28px">ग्रहवार विवरण</h2>
    <ul>{''.join(notes)}</ul>
    <div class="lp-upsell">
      <p>यह पृष्ठ केवल आपकी चंद्र राशि देखता है। आपकी व्यक्तिगत कुंडली आपकी दशा और योगों को भी ध्यान में रखती है।</p>
      <a class="lp-btn lp-btn-gold lp-btn-sm" href="/#kundli">अपनी चंद्र राशि जानें: मुफ़्त कुंडली</a>
    </div>
  </div>
</section>
<div class="lp-wrap lp-narrow" lang="hi">{pan}
  <section class="lp-section" style="padding-top:8px" aria-labelledby="m-h">
    <h2 id="m-h">गणना कैसे की गई</h2>
    <p class="lp-fine">चंद्र राशि से गोचर: हर ग्रह का भाव आपकी चंद्र राशि से गिना गया है और शास्त्रीय अनुकूल-भाव तालिका (बी.वी. रमन, हिंदू प्रेडिक्टिव एस्ट्रोलॉजी, अध्याय 34) से परखा गया है; राहु को शनि की तरह और केतु को मंगल की तरह पढ़ा गया है; चंद्रमा को चंद्राष्टम से। स्थितियाँ {e(sky['computed_at'])} (UTC) की हैं; लाहिड़ी अयनांश {e(sky['ayanamsa']['dms'])}। चंद्रमा लगभग सवा दो दिन में राशि बदलता है, इसलिए यह पृष्ठ दिन में बदल सकता है। यह पारंपरिक संकेत है, भविष्यवाणी नहीं।</p>
  </section>
  <section class="lp-section" style="padding-top:8px" aria-labelledby="o-h">
    <h2 id="o-h">अन्य राशियों का राशिफल</h2>
    <div class="lp-rashi-picker">{others}</div>
  </section>
</div>
"""
    alts = {"en-IN": en_url, "hi-IN": url, "x-default": en_url}
    return _head_hi_nav(_head(title, description, url, ld, "hi", alts)) + body + _foot_hi(base)


def index_page_hi(sky: Dict[str, Any], base: str) -> str:
    import hindi as H
    at, day, hhmm = _when_hi(sky)
    title = f"आज का राशिफल, {day}: सभी 12 राशियाँ | सनातन दृष्टि"
    description = (f"{day} का दैनिक राशिफल, मेष से मीन तक सभी 12 चंद्र राशियों के लिए: हर ग्रह आपकी राशि से "
                   "किस भाव में है और शास्त्रीय फल क्या है। वास्तविक निरयण (लाहिड़ी) गणना पर आधारित।")
    url = f"{base}/hi/rashifal"
    cards = []
    for k in range(12):
        s = R.for_sign(R.SIGNS[k], sky["planets"])
        good = len(s["favourable"])
        total = good + len(s["unfavourable"])
        flag = ' &middot; <span class="lp-verdict-bad">चंद्राष्टम</span>' if s["chandrashtama"] else ""
        cards.append(f'<a class="lp-report" href="/hi/rashifal/{e(R.SLUGS[k])}" style="text-decoration:none">'
                     f'<span class="lp-report-ico" aria-hidden="true">{e(H.RASHI[k][:1])}</span>'
                     f'<h3>{e(H.RASHI[k])} राशिफल &middot; {e(R.RASHI[k])} ({e(R.SIGNS[k])})</h3>'
                     f'<p>चंद्रमा आपके {e(H.ORDINAL[s["moon_house"]])} भाव में; {total} में से {good} ग्रह अनुकूल{flag}।</p></a>')
    ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"राशिफल, {day}",
           "inLanguage": "hi-IN", "dateModified": sky["computed_at"], "url": url,
           "hasPart": [{"@type": "Article", "url": f"{base}/hi/rashifal/{s}"} for s in R.SLUGS]}]
    body = f"""
<section class="lp-section lp-rashifal" style="padding-top:36px" lang="hi">
  <div class="lp-wrap">
    <p class="lp-eyebrow lp-eyebrow-dark">दैनिक राशिफल &middot; दिन भर अद्यतन &middot; <a href="/rashifal" hreflang="en" lang="en">English</a></p>
    <h1>आज का राशिफल: {e(day)}</h1>
    <p class="lp-sub">अपनी <strong>चंद्र राशि</strong> चुनें। हर पृष्ठ बताता है कि नौ ग्रह अभी आपकी राशि से किस भाव में गोचर कर रहे हैं ({e(hhmm)} बजे IST की गणना), और उस भाव का शास्त्रीय फल। अपनी चंद्र राशि नहीं जानते? <a href="/#kundli">मुफ़्त कुंडली बनाएँ</a>।</p>
    <div class="lp-report-grid">{''.join(cards)}</div>
  </div>
</section>
"""
    alts = {"en-IN": f"{base}/rashifal", "hi-IN": url, "x-default": f"{base}/rashifal"}
    return _head_hi_nav(_head(title, description, url, ld, "hi", alts)) + body + _foot_hi(base)
