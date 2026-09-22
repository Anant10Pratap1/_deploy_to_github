# Sanatan Drishti — SEO

Two halves. The on-page half is **built and working**. The off-page half
is a checklist of things only you can do, because they involve your
identity, your business and your relationships.

A caution before anything else: nobody can promise you a Google ranking,
and anyone who does is selling something. What this document gets you is
a site that is technically correct, honest, and easy for a search engine
to understand. Rankings follow from that plus time plus genuinely useful
content — not from tricks.

---

## Part 1 — On-page, already implemented

| Item | Where it lives | State |
|---|---|---|
| Unique title per page | `site_pages.py` → `PAGES[].title` | Done, all ≤ 62 chars |
| Meta description per page | `PAGES[].description` | Done, all ≤ 165 chars |
| One `<h1>` per page, `<h2>` sections | page bodies | Done, asserted in `selftest.py` |
| Semantic HTML | `<header> <nav> <main> <article> <section> <footer>` | Done |
| Canonical URLs | `build_site.py` → `head()` | Done, from `PUBLIC_BASE_URL` |
| Open Graph + Twitter cards | `build_site.py` → `head()` | Done, 6 tags per page |
| JSON-LD structured data | `site_pages.py` | Organization, WebSite, Service, Product, FAQPage, BreadcrumbList |
| `sitemap.xml` | `api.py` → `/sitemap.xml` | Generated live from `SITEMAP_PAGES` |
| `robots.txt` | `api.py` → `/robots.txt` | Allows public pages, blocks `/admin`, `/checkout`, `/api/`, `/v1/` |
| Clean URLs | `api.py` page routes | `/pricing` and `/pricing.html` both work |
| Mobile friendly | `web/app.css` | Verified: no horizontal overflow at 390px |
| Colour contrast | `web/app.css` | Verified: every text element meets WCAG AA |
| Fast | no framework, no web fonts, no images | One CSS file, one JS file, inline SVG |
| `noindex` on private pages | `admin`, `checkout` | Done |

### The one thing you must set

Canonical and Open Graph URLs are built from `PUBLIC_BASE_URL`. Until it
is set they use a placeholder, and `build_site.py` warns you on every
run.

```
PUBLIC_BASE_URL=https://yourdomain.com
```

Then rebuild the pages:

```
python build_site.py
```

**Do this before submitting anything to Google.** A canonical tag
pointing at the wrong domain is worse than none at all.

### Keywords actually used

Woven into real sentences, not stuffed: *Vedic birth chart, kundli,
Jyotish, sidereal astrology, Lahiri ayanamsa, whole-sign houses,
Vimshottari dasha, nakshatra, Lagna / ascendant, North Indian kundli,
South Indian kundli, birth chart API*.

Density is deliberately low. Search engines have been able to detect
keyword stuffing for roughly twenty years, and readers detect it faster.

---

## Part 2 — Search Console setup

1. **Buy and point your domain.** Nothing below works without it.
2. **Set `PUBLIC_BASE_URL`** in `.env`, re-run `python build_site.py`,
   rebuild Docker.
3. **Verify HTTPS works** and that `http://` redirects to `https://`.
   That is your host's or reverse proxy's job, not the app's.
4. **Google Search Console** → Add property → Domain property (needs a
   DNS TXT record) or URL prefix (needs an HTML tag or file).
   - For the HTML-tag method, add the tag to `build_site.py`'s `head()`
     so it appears on every page, then rebuild.
5. **Submit your sitemap**: Search Console → Sitemaps → `sitemap.xml`.
6. **Request indexing** for your five most important pages: `/`,
   `/report`, `/pricing`, `/business`, `/faq`.
7. **Bing Webmaster Tools** — takes ten minutes and imports directly
   from Search Console. Bing also feeds DuckDuckGo and several AI
   assistants.
8. **Check `/robots.txt` and `/sitemap.xml`** resolve on your real
   domain before you submit them.

Expect nothing for two to six weeks. Indexing is not instant and new
domains are treated cautiously.

---

## Part 3 — Off-page checklist

The rule throughout: **earn links, never buy them.** Paid link networks,
PBNs, comment spam and "1000 backlinks for ₹500" services are the
fastest route to a manual penalty, and recovering from one takes longer
than starting over.

### 3.1 Business listings (do these first)

Consistency matters more than volume. Use **exactly** the same business
name, address and phone number everywhere — Google cross-references
them.

- [ ] **Google Business Profile** — the single highest-value listing for
      an India-based service. Verify it properly.
- [ ] **Bing Places**
- [ ] **JustDial**, **IndiaMART**, **Sulekha** — the major Indian
      directories; real traffic, not just links
- [ ] **India Business Directory / TradeIndia** if you pursue the B2B side
- [ ] Your state or city chamber-of-commerce directory if you are a
      registered business

### 3.2 Social profiles

Each one is a legitimate branded link and a place customers check for
signs of life. An abandoned profile is worse than none.

- [ ] X / Twitter
- [ ] Instagram — charts and diagrams suit it well
- [ ] YouTube — even a handful of short explainers
- [ ] LinkedIn company page — matters for the B2B product specifically
- [ ] Facebook page
- [ ] Pinterest — kundli diagrams perform unusually well there

Put the same one-line description and the same URL on every one.

### 3.3 Content that earns links on its own

This is where the actual work is. Astrology sites that rank do it by
publishing reference material people cite. Suggested pieces, each a real
article rather than a keyword page:

- [ ] "How to find your exact birth time when your certificate is
      missing" — genuinely useful, widely searched
- [ ] "Lahiri versus other ayanamsas, and why the difference matters"
- [ ] "Reading a North Indian kundli" / "Reading a South Indian kundli"
      — two pieces, each with your own SVG diagrams
- [ ] "What Vimshottari dasha actually tracks"
- [ ] "Whole-sign versus Placidus houses in Vedic astrology"
- [ ] A public, honest accuracy note: which ephemeris, which ayanamsa,
      which node convention, and what your engine does not compute

That last one is unusual, which is exactly why it attracts links. The
ascendant correction documented on `/how-it-works` is the kind of
transparency other practitioners notice and cite.

### 3.4 Legitimate outreach

- [ ] **Jyotish forums and communities** — participate as a
      practitioner, link only where it genuinely answers a question
- [ ] **Developer channels for the API** — a "how we compute sidereal
      positions" write-up on a dev blog earns technical links the
      astrology audience never will
- [ ] **Astrology software comparison pages** — ask to be listed; many
      maintainers accept accurate submissions
- [ ] **Guest posts** on established astrology sites, written properly
- [ ] **HARO-style journalist requests** on astrology or wellbeing
      stories
- [ ] **Local press** if you are a registered Indian business launching
      something

### 3.5 Never do these

- Buy backlinks, in any quantity, from anyone
- Private blog networks
- Comment or forum spam
- Hidden text, doorway pages, cloaking
- Fake reviews or invented testimonials *(the site deliberately ships
  with none — do not add any)*
- Scraped or spun content
- Exact-match anchor text repeated across every link

### 3.6 Measure

- [ ] Search Console: impressions, clicks, average position, weekly
- [ ] Which queries actually bring people — usually not the ones you
      expected
- [ ] Core Web Vitals (should be excellent; there is almost nothing on
      these pages)
- [ ] Index coverage — watch for pages dropping out
- [ ] Conversion: free report → subscription

---

## Part 4 — Technical checks before launch

- [ ] `PUBLIC_BASE_URL` set, pages rebuilt
- [ ] HTTPS with a valid certificate; HTTP redirects to it
- [ ] One canonical hostname — pick `www` or bare, redirect the other
- [ ] `/sitemap.xml` and `/robots.txt` both resolve
- [ ] A real 404 page rather than a raw error
- [ ] Open Graph preview checked by pasting a link into WhatsApp
- [ ] Mobile check on an actual phone, not just a narrow browser window
- [ ] Every page loads with JavaScript disabled enough to be read
      *(the marketing pages are static HTML; only `/report`,
      `/checkout` and `/admin` need scripting, which is correct —
      those are applications, not documents)*
