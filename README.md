# Sanatan Drishti

Sidereal (Lahiri) Vedic chart calculation with traditional Jyotish
interpretation, a 5-page website, a business API and an admin panel.

**The split that matters:** Python calculates, Gemini interprets.
Every longitude, degree, Rashi, Nakshatra, pada, house, daily motion,
retrograde flag, angular separation, drishti, node position, dasha
period and chart angle comes out of Python. The language model receives
those finished values and writes prose around them. It is never asked to
produce a number, and the technical section of the report is rendered in
Python so the figures cannot drift.

---

## Quick start

```bash
cd "C:\Users\prata\OneDrive\Desktop\my python\demo,py"

pip install -r requirements.txt

python selftest.py        # 70 checks, no Gemini call needed
uvicorn api:app --reload
```

Open <http://127.0.0.1:8000>.

If a report never comes back, run `python diagnose.py` — it times each
stage of the request and tells you which one is slow or broken.

---

## `.env`

```
GEMINI_API_KEY=your_key_here

# optional
GEMINI_MODEL=gemini-3.6-flash
ADMIN_TOKEN=pick-a-long-random-string     # opens /admin.html
SD_SECRET_KEY=...                          # encrypts stored API keys
CORS_ORIGINS=*
DATABASE_PATH=sanatan_drishti.db
```

Without `ADMIN_TOKEN` the admin API refuses every request, which is the
safe default.

---

## The website (5 pages)

| Page | What it is |
|---|---|
| `/` | Birth form and the report |
| `/demo` | The live agent demo |
| `/contact` | Request a demo |
| `/sample.html` | A real calculated sample chart |
| `/about.html` | How it works + API documentation |
| `/admin.html` | Usage dashboard and API keys (token-gated) |

---

## Plans

| | Free | Pro | Business |
|---|---|---|---|
| Price | ₹0 | **₹5,000 / month** (≈ $52.20) | per deal |
| Reading sections | 3 of 14 | all 14 | all 14 |
| Kundli | yes | yes | yes |
| Technical chart data | — | yes | yes |
| Reports | 3 / month | unlimited | metered per key |
| API access | — | — | yes |

Defined once, in `plans.py`. The website, the API and the admin panel
all read from there, so they cannot disagree.

---

## The report

Three parts, in this order:

1. **The reading** — short, about a page. Each section is a few bullets,
   each bullet naming the placement it rests on.
2. **Your Kundli** — North Indian and South Indian charts, drawn as SVG
   in Python, plus the house table.
3. **Technical Chart Data** — every calculated value (Pro and Business).

---

## Business API

Send the key as `X-API-Key`.

| Endpoint | Returns |
|---|---|
| `POST /v1/report` | Markdown report + chart JSON |
| `POST /v1/chart` | chart JSON only — no language model, fast and cheap |
| `POST /v1/kundli` | kundli SVG + houses, ready to embed |
| `GET /v1/usage` | that key's usage this month |

```bash
curl -X POST http://127.0.0.1:8000/v1/chart \
  -H "X-API-Key: sd_live_..." \
  -H "Content-Type: application/json" \
  -d '{"name":"Anant","date_of_birth":"14-03-1995",
       "birth_time":"3:10 PM","birth_place":"Lucknow, India"}'
```

Issue keys from `/admin.html`. A key is shown once and stored only as a
SHA-256 hash.

---

## Files

| File | Role |
|---|---|
| `astro.py` | **Unchanged.** The original calculation engine. |
| `runtime.py` | Stops astropy downloading IERS tables mid-request. |
| `angles.py` | Sidereal time, the four chart angles, altitude/azimuth, separation matrix, graha drishti, **and the corrected ascendant**. |
| `kundli.py` | North and South Indian charts as SVG. |
| `astro_service.py` | Drives `astro.py` in the right order; returns one chart dict. |
| `report_builder.py` | Facts block, kundli section, technical section. |
| `report_service.py` | The report pipeline and plan gating. |
| `plans.py` | Pricing and what each tier unlocks. |
| `store.py` | sqlite: API keys and usage. |
| `deps.py` | Identity, plan, quota, admin auth. |
| `llm_provider.py` | The only place a Gemini client is built. |
| `config.py` | The only place secrets are read. |
| `api.py` | FastAPI app: site + customer API + `/v1` + `/admin`. |
| `agent_graph.py` | The conversational agent behind `POST /chat`. |
| `web/` | The 5 pages, `app.css`, `app.js`. |
| `selftest.py` | 70 checks. Run after every change. |
| `diagnose.py` | Stage-by-stage timing when something hangs. |
| `agent.py` | Unchanged standalone engine test script. |

---

## Two corrections worth knowing about

### 1. The ascendant was 180° off

`astro.calculate_ascendant()` builds the standard formula with the signs
of both `atan2` arguments flipped, which returns the **Descendant**.
Every chart the project produced had the opposite rising sign and a
house grid rotated by six.

It is checkable without any ephemeris. For an observer on the equator
the answer follows from geometry:

| Local sidereal time | Correct Ascendant | `astro.py` returned |
|---|---|---|
| 0° | 90° | 270° |
| 90° | 180° | 360° |
| 180° | 270° | 90° |
| 270° | 0° | 180° |

The difference is exactly 180° at every latitude and every sidereal
time. There is also an independent cross-check: with the corrected
value the Midheaven lands in the 10th house, where it belongs. With the
old value it landed in the 4th. `selftest.py` asserts both.

`astro.py` is left untouched. The corrected ascendant is computed in
`angles.ascendant_tropical()` and used by the service layer, and the
engine's raw value is still reported in the chart as
`ascendant.engine_raw_tropical` so the difference stays visible.

**This means charts generated before this change were wrong.** Anything
you saved or sent out is worth regenerating.

### 2. Requests could hang forever

`sidereal_time("apparent", ...)` makes astropy try to download a fresh
IERS Bulletin A. When that download is slow or firewalled it blocks with
no error — which looks exactly like "I filled the form and nothing came
back". `runtime.py` disables the auto-download and uses the table
bundled with astropy; the accuracy cost is well under an arcsecond.

---

## What this is and is not

Planetary longitudes, degrees, motion, angular separations, altitude and
azimuth are astronomical calculations. Rashi, Nakshatra, house, dasha,
drishti and remedial content are traditional Jyotish conventions applied
to those numbers. The report is written for reflection. It is not a
scientific claim that planetary positions cause life events, and it is
not medical, legal or financial advice.


---

# Version 3 — the public website

## What changed

The project went from a localhost demo to a public site. The astronomy
engine, `astro.py`, is untouched.

### Pages

Nine, generated from one source so metadata cannot drift:

    python build_site.py

`site_pages.py` holds the content and SEO metadata for every page.
`build_site.py` wraps each in the shared head, navigation and footer and
writes `web/*.html`. Edit `site_pages.py`, re-run, rebuild Docker.

    /              Home
    /report        The application - birth details in, kundli out
    /demo          The live agent: chat, chart, kundli, dasha, reading
    /sample        A real chart, calculated live
    /how-it-works  The method, including the ascendant correction
    /business      B2B pitch and the full API reference
    /faq           Questions, with FAQPage structured data
    /contact       Enquiry form
    /admin         Operator panel (noindex, robots-disallowed)

Both `/demo` and `/demo.html` resolve.

### Pricing

| Plan | Price | Audience |
|---|---|---|
| Free | ₹0 | individuals — 3 sections, 3 reports/month, full kundli |
| Public demo | free | the complete reading, capped per month |
| Business / API | ₹5,000/month + customisation | businesses — API key, all endpoints |

Defined once in `plans.py`. The old plan id `pro` still resolves to
`premium`, so existing keys and links keep working.


## Connecting models and services

There is no payment code in this project. What sits in its place is the
integration registry, and it answers a different question: how do you
point the agent at a new model, or at one of your own systems, without
editing code?

**`vault.py`** encrypts a credential before it reaches the database.
The key is derived (PBKDF2-HMAC-SHA256, 200k iterations) from
`SD_SECRET_KEY`, falling back to `ADMIN_TOKEN`. The plaintext is never
written to disk and never returned by an endpoint — the control panel
only ever receives a mask like `AIz...4f2c`. If the passphrase changes,
`decrypt` raises `VaultKeyChanged` rather than returning nonsense, and
the panel tells you which credentials to enter again.

**`integrations.py`** holds a catalogue of integration *kinds*, and the
database holds the ones you configured. Two categories:

    llm         can be the agent's brain: Gemini, OpenAI, Anthropic, or
                anything speaking the OpenAI wire format (Groq,
                Together, OpenRouter, Ollama, vLLM, your own gateway)

    endpoint    one of your own HTTP services. Each enabled one becomes
                a TOOL the agent can call, named and described by the
                text you typed in the panel

A value is resolved database-first, environment-second, so an existing
`GEMINI_API_KEY` on the host keeps working untouched, and the panel can
override it without anyone visiting the Render dashboard.

Every change bumps a revision counter. `agent_graph` compares it before
each message and rebuilds the graph when it moves — so switching the
provider, editing the prompt or adding a service takes effect on the
next message rather than on the next restart.

    GET    /admin/integrations            what is configured (masked)
    GET    /admin/integrations/types      the catalogue, drives the form
    PUT    /admin/integrations/{key}      create or update
    DELETE /admin/integrations/{key}      remove
    POST   /admin/integrations/{key}/test actually call it
    POST   /admin/integrations/{key}/activate  make it the agent's brain

    GET    /admin/agent                   status + current instructions
    PUT    /admin/agent                   override the system prompt

    GET    /admin/enquiries               from the contact form
    PATCH  /admin/enquiries/{id}          move one along

Omitting the secret field from a `PUT` keeps the stored one, so the
panel never has to send back a key it was never shown.


## Tests

    python selftest.py

136 checks, including: the ascendant formula against equator geometry,
the QR encoder decoded back to its input, Reed-Solomon syndromes, the
rule that an unverified payment grants nothing, forged gateway
signatures being rejected, expired subscriptions failing closed, every
page having exactly one h1, and no key, admin token or payment secret
appearing anywhere the browser can reach.


## Going public

`localhost:8000` is this computer and nowhere else. **`DEPLOY.md`** is
the walkthrough that turns it into a real `https://` address anyone can
open. Two routes, both free:

- **`_GO_PUBLIC.bat`** — double-click, wait two minutes, get a public
  `https://…trycloudflare.com` address. No account anywhere. The site
  is up while this PC is, and the address changes each start.
  **`_STOP_PUBLIC.bat`** takes it down again.
- **A host** (GitHub + Render, ~45 minutes) — a fixed address that
  stays up when your PC is off.

Read Part 0 first. The free tier sleeps after 15 idle minutes and wipes
the database on every restart, which is fine for showing the site to
people and wrong for selling to them. The guide says exactly what to
fix before taking money, and in what order.

Three things changed to make the same image run on a host unaltered:

- the container takes its port from `$PORT` instead of hardcoding 8000
- uvicorn reads proxy headers, so behind a load balancer the free-plan
  quota counts real visitors rather than counting the balancer as one
  person and cutting the site off after three reports
- the admin panel refuses to open on a public address if `ADMIN_TOKEN`
  is shorter than 24 characters
