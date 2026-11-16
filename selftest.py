"""
Sanatan Drishti - self test.

Run this after any change:

    python selftest.py
    python selftest.py "Anant" "14-03-1995" "3:10 PM" "Lucknow, India"

Checks, in order:

  1. every astro.py function has the signature the service layer uses
  2. the ascendant formula, against cases that follow from geometry
  3. the full deterministic pipeline, including angles and the kundli
  4. report rendering
  5. plans and pricing arithmetic
  6. the FastAPI app and its routes
  7. the website leaks no secrets

Only step 3 needs the internet (the birth place is geocoded).
No Gemini key and no Gemini call is needed by any step.
"""

from __future__ import annotations

import inspect
import re
import sys
import traceback
from pathlib import Path


PASSED = 0
FAILED = 0


def check(label, fn):
    global PASSED, FAILED
    try:
        fn()
        PASSED += 1
        print(f"  [ok]   {label}")
    except Exception as error:
        FAILED += 1
        print(f"  [FAIL] {label}")
        print(f"         {type(error).__name__}: {error}")


def _assert(condition, message="assertion failed"):
    if not condition:
        raise AssertionError(message)


# ======================================================================
# 1. SIGNATURES
# ======================================================================

def test_signatures():

    import astro

    expected = {
        "create_birth_data": ["name", "date_text", "time_text", "place"],
        "calculate_numerology": ["name", "birth_datetime"],
        "calculate_lahiri_ayanamsa": ["julian_day_tt"],
        "calculate_planet": [
            "planet", "astropy_time", "earth_location", "ayanamsa",
        ],
        "calculate_ascendant": ["astropy_time", "latitude", "longitude"],
        "calculate_rahu": ["julian_day_tt"],
        "calculate_house": ["planet_longitude", "ascendant_longitude"],
        "calculate_aspects": ["planets"],
        "calculate_dasha": ["moon_longitude", "birth_datetime"],
        "determine_dominant_planet": ["planets", "numerology"],
        "longitude_to_sign": ["longitude"],
        "longitude_to_nakshatra": ["longitude"],
        "house_sign": ["ascendant_sign_index", "house_number"],
        "generate_life_themes": ["planets", "ascendant_sign", "numerology"],
        "generate_planet_interpretation": ["planet"],
        "generate_spiritual_guidance": ["dominant_planet", "numerology"],
        "generate_practical_actions": ["planets", "numerology"],
        "generate_future_framework": [
            "planets", "numerology", "ascendant_sign",
        ],
    }

    print("\n1. astro.py signatures")

    for name, params in expected.items():

        def one(name=name, params=params):
            actual = list(inspect.signature(getattr(astro, name)).parameters)
            _assert(actual == params, f"expected {params}, found {actual}")

        check(f"astro.{name}{tuple(params)}", one)


# ======================================================================
# 2. ASCENDANT FORMULA
# ======================================================================

def test_ascendant_formula():

    import angles

    print("\n2. ascendant formula (pure geometry, no ephemeris)")

    for case in angles.verify_formula():

        def one(case=case):
            _assert(
                case["ok"],
                f"LST {case['local_sidereal_time']}, "
                f"lat {case['latitude']}: expected {case['expected']}, "
                f"got {case['got']:.6f}",
            )

        check(
            f"LST {case['local_sidereal_time']:>5.0f}° at the equator "
            f"-> Asc {case['expected']:.0f}°",
            one,
        )

    def engine_matches():
        """
        Stage 2: astro.calculate_ascendant (used by the command-line tool)
        must now equal the service's corrected formula. The old check
        re-implemented the buggy expression inline and never called the
        real function, so it could not have caught a regression.
        """
        import astro

        class _TT:
            def __init__(self, jd):
                self.jd = jd

        class _Time:
            """Just enough of an astropy Time for calculate_ascendant."""
            def __init__(self, jd_ut):
                self.jd = jd_ut
                self.tt = _TT(jd_ut + 69.2 / 86400.0)

        for jd_ut, latitude, longitude in [
            (2460000.25, 26.8, 80.9), (2451545.0, -12.5, -77.0),
            (2440587.5, 51.5, 0.0), (2469807.3, 28.6, 77.2),
        ]:
            t = _Time(jd_ut)
            gmst, eps, _ = angles.apparent_sidereal_and_obliquity(t.jd, t.tt.jd)
            lst = angles.norm360(gmst + longitude)
            want = angles.ascendant_tropical(lst, latitude, eps)
            got = astro.calculate_ascendant(t, latitude, longitude)
            diff = abs((got - want + 180.0) % 360.0 - 180.0)
            _assert(diff < 1e-9,
                    f"astro.calculate_ascendant is {diff:.6f} deg from the "
                    f"verified formula at JD {jd_ut}")

    check("astro.calculate_ascendant agrees with the verified formula", engine_matches)


# ======================================================================
# 3. PIPELINE
# ======================================================================

REQUIRED_PLANET_KEYS = [
    "name", "sidereal", "sign", "degree", "house",
    "nakshatra", "daily_motion", "retrograde", "motion", "horizon",
]

GRAHAS = [
    "sun", "moon", "mercury", "venus", "mars",
    "jupiter", "saturn", "rahu", "ketu",
]


def test_pipeline(name, dob, tob, pob):

    import astro_service

    print("\n3. deterministic pipeline (needs internet for geocoding)")

    chart = astro_service.compute_chart(name, dob, tob, pob)

    check("AM/PM birth time present", lambda: _assert(
        ("AM" in chart["birth_profile"]["birth_time_12h"])
        or ("PM" in chart["birth_profile"]["birth_time_12h"])
    ))

    check("24-hour birth time kept alongside", lambda: _assert(
        ":" in chart["birth_profile"]["birth_time_24h"]
    ))

    for key in GRAHAS:

        def one(key=key):
            planet = chart["planets"][key]
            missing = [k for k in REQUIRED_PLANET_KEYS if k not in planet]
            _assert(not missing, f"missing keys: {missing}")
            _assert(1 <= planet["house"] <= 12)
            _assert(1 <= planet["nakshatra"]["pada"] <= 4)
            _assert(-90.0 <= planet["horizon"]["altitude_deg"] <= 90.0)
            _assert(0.0 <= planet["horizon"]["azimuth_deg"] < 360.0)

        check(f"graha '{key}' complete, with local sky position", one)

    check("12 houses mapped", lambda: _assert(len(chart["houses"]) == 12))

    check("Rahu/Ketu exactly 180° apart", lambda: _assert(
        abs(
            (chart["planets"]["ketu"]["sidereal"]
             - chart["planets"]["rahu"]["sidereal"]) % 360 - 180
        ) < 0.001
    ))

    check("four chart angles present", lambda: _assert(
        all(
            chart["angles"].get(k) is not None
            for k in ("ascendant_sidereal", "descendant_sidereal",
                      "midheaven_sidereal", "imum_coeli_sidereal")
        )
    ))

    check("Descendant is opposite the Ascendant", lambda: _assert(
        abs(
            (chart["angles"]["descendant_sidereal"]
             - chart["angles"]["ascendant_sidereal"]) % 360 - 180
        ) < 1e-6
    ))

    def mc_in_tenth():
        """
        Independent cross-check of the corrected ascendant: the
        Midheaven must land in the 10th whole-sign house. With the old
        (180 degrees wrong) ascendant it landed in the 4th.
        """
        ascendant_index = int(
            chart["ascendant"]["sidereal_longitude"] // 30
        )
        mc_index = int(chart["angles"]["midheaven_sidereal"] // 30)

        house = ((mc_index - ascendant_index) % 12) + 1

        _assert(
            house in (9, 10, 11),
            f"Midheaven landed in house {house}; expected 10 "
            f"(9 or 11 at extreme latitude)",
        )

    check("Midheaven falls in the 10th house", mc_in_tenth)

    check("local sidereal time computed", lambda: _assert(
        "h " in chart["angles"]["local_sidereal_time_hms"]
    ))

    check("separation matrix covers all 36 pairs", lambda: _assert(
        len(chart["separation_matrix"]) == 36,
        f"found {len(chart['separation_matrix'])}",
    ))

    check("graha drishti computed", lambda: _assert(
        len(chart["graha_drishti"]) >= 9
    ))

    check("dasha has 9 mahadashas", lambda: _assert(
        len(chart["dasha"]["sequence"]) == 9
    ))

    check("current mahadasha located", lambda: _assert(
        chart["dasha"].get("current") is not None
    ))

    check("kundli diagrams generated", lambda: _assert(
        chart["kundli"]["north_indian_svg"].startswith("<svg")
        and chart["kundli"]["south_indian_svg"].startswith("<svg")
    ))

    def every_graha_on_the_chart():
        import kundli
        svg = chart["kundli"]["north_indian_svg"]
        for planet in chart["planets"].values():
            short = kundli.GRAHA_SHORT[planet["name"]]
            _assert(short in svg, f"{planet['name']} missing from the kundli")

    check("every graha appears in the kundli", every_graha_on_the_chart)

    return chart


# ======================================================================
# 4. RENDERING
# ======================================================================

def test_rendering(chart):

    import report_builder

    print("\n4. report rendering")

    facts = report_builder.build_facts_block(chart)
    technical = report_builder.build_technical_section(chart)
    kundli_section = report_builder.build_kundli_section(chart)

    check("facts block substantial", lambda: _assert(len(facts) > 2000))
    check("technical section substantial",
          lambda: _assert(len(technical) > 3000))
    check("kundli section contains both charts", lambda: _assert(
        kundli_section.count("<svg") == 2
    ))
    check("technical section lists all nine grahas", lambda: _assert(
        all(graha in technical for graha in [
            "Sun", "Moon", "Mercury", "Venus", "Mars",
            "Jupiter", "Saturn", "Rahu", "Ketu",
        ])
    ))
    check("technical section reports altitude/azimuth", lambda: _assert(
        "Altitude" in technical and "Azimuth" in technical
    ))
    check("facts block carries the running mahadasha", lambda: _assert(
        "RUNNING NOW" in facts
    ))

    return technical


# ======================================================================
# 5. PLANS
# ======================================================================

def test_plans():

    import plans

    print("\n5. plans and pricing")

    check("the public demo tier exists", lambda: _assert(
        plans.get("demo").id == "demo",
        "anonymous visitors resolve to it",
    ))

    check("the demo tier is the COMPLETE reading", lambda: _assert(
        len(plans.DEMO.sections) == len(plans.ALL_SECTIONS)
        and plans.DEMO.technical_chart,
        f"got {len(plans.DEMO.sections)} of {len(plans.ALL_SECTIONS)}",
    ))

    check("the demo tier still has a monthly ceiling", lambda: _assert(
        plans.DEMO.reports_per_month > 0,
        "an uncapped demo spends the model budget",
    ))

    check("an unknown plan falls back to demo, not to nothing",
          lambda: _assert(plans.get("nonsense").id == "demo"))

    check("Business is ₹5,000 a month + customisation", lambda: _assert(
        plans.BUSINESS.price_inr_month == 5000
        and plans.BUSINESS.customisable is True,
        f"got {plans.BUSINESS.price_inr_month}",
    ))

    check("B2C and B2B are separated", lambda: _assert(
        plans.PREMIUM.audience == "b2c"
        and plans.BUSINESS.audience == "b2b"
        and plans.FREE.audience == "b2c"
    ))

    check("the old 'pro' name still resolves", lambda: _assert(
        plans.get("pro").id == "premium"
    ))

    check("Indian digit grouping", lambda: _assert(
        plans.format_inr(5000) == "₹5,000"
        and plans.format_inr(150000) == "₹1,50,000",
        plans.format_inr(150000),
    ))

    check("USD conversion is sane", lambda: _assert(
        2 <= plans.PREMIUM.price_usd_month <= 20
        and 30 <= plans.BUSINESS.price_usd_month <= 120,
        f"got {plans.PREMIUM.price_usd_month} / "
        f"{plans.BUSINESS.price_usd_month}",
    ))

    check("free plan is genuinely limited", lambda: _assert(
        len(plans.FREE.sections) == 3
        and not plans.FREE.technical_chart
        and plans.FREE.reports_per_month > 0
    ))

    check("Pro unlocks all 14 sections", lambda: _assert(
        len(plans.PRO.sections) == 14
        and plans.PRO.technical_chart
        and plans.PRO.reports_per_month == 0
    ))

    check("free plan still gets the kundli", lambda: _assert(
        plans.FREE.kundli
    ))

    check("catalogue serialises", lambda: _assert(
        len(plans.public_catalogue()["plans"]) == 3
    ))


# ======================================================================
# 6. API
# ======================================================================

def test_api():

    print("\n6. FastAPI application")

    try:
        import api
    except ModuleNotFoundError as error:
        print(f"  [skip] {error}")
        print("         run: pip install -r requirements.txt")
        return

    routes = {getattr(r, "path", "") for r in api.app.routes}

    for path in [
        "/", "/api/health", "/api/plans", "/api/report", "/api/chart",
        "/v1/report", "/v1/chart", "/v1/kundli", "/v1/usage",
        "/admin/summary", "/admin/keys", "/chat",
        "/pricing.html", "/sample.html", "/about.html", "/admin.html",
    ]:
        check(f"route {path}", lambda path=path: _assert(path in routes))

    import config

    check("API key not exposed by /api/health", lambda: _assert(
        (config.GEMINI_API_KEY or "__none__") not in str(api.health())
    ))


# ======================================================================
# 7. WEBSITE
# ======================================================================

def test_website():

    import config

    print("\n7. website")

    web = Path(__file__).resolve().parent / "web"

    pages = ["index", "pricing", "sample", "about", "admin"]

    for page in pages:
        check(f"{page}.html exists",
              lambda page=page: _assert((web / f"{page}.html").is_file()))

    check("app.css exists", lambda: _assert((web / "app.css").is_file()))
    check("app.js exists", lambda: _assert((web / "app.js").is_file()))

    everything = "\n".join(
        path.read_text(encoding="utf-8")
        for path in web.glob("*")
        if path.is_file()
    )

    check("no Gemini key anywhere in the site", lambda: _assert(
        not config.GEMINI_API_KEY or config.GEMINI_API_KEY not in everything
    ))

    check("no admin token in the site", lambda: _assert(
        not config.ADMIN_TOKEN or config.ADMIN_TOKEN not in everything
    ))

    check("browser never calls Google directly", lambda: _assert(
        "generativelanguage" not in everything
        and "googleapis.com" not in everything
    ))

    check("report page posts to our own API", lambda: _assert(
        '"/api/report"' in (web / "report.html").read_text(encoding="utf-8")
    ))

    check("no payment secret reaches the browser", lambda: _assert(
        "RAZORPAY_KEY_SECRET" not in everything
        and "RAZORPAY_WEBHOOK_SECRET" not in everything
        and "key_secret" not in everything.lower()
    ))

    check("admin token is never put in browser storage", lambda: _assert(
        # A comment saying "never localStorage" is fine; a call is not.
        not re.search(
            r"(localStorage|sessionStorage)\s*\.\s*(set|get)Item",
            (web / "admin.html").read_text(encoding="utf-8"),
        )
    ))

    check("every page is present", lambda: _assert(
        all((web / f"{name}.html").is_file() for name in [
            "index", "report", "pricing", "sample", "how-it-works",
            "business", "faq", "checkout", "admin",
        ])
    ))

    check("admin and checkout are noindex", lambda: _assert(
        all(
            'content="noindex' in (web / f"{name}.html").read_text(encoding="utf-8")
            for name in ("admin", "checkout")
        )
    ))

    check("public pages carry canonical + Open Graph", lambda: _assert(
        all(
            'rel="canonical"' in (web / f"{name}.html").read_text(encoding="utf-8")
            and 'property="og:title"' in (web / f"{name}.html").read_text(encoding="utf-8")
            for name in ("index", "pricing", "business", "faq", "report")
        )
    ))

    check("each page has exactly one h1", lambda: _assert(
        all(
            (web / f"{name}.html").read_text(encoding="utf-8").count("<h1") == 1
            for name in ["index", "report", "pricing", "sample",
                         "how-it-works", "business", "faq", "checkout", "admin"]
        )
    ))

    check("birth form offers hour, minute and AM/PM", lambda: _assert(
        all(
            marker in (web / "report.html").read_text(encoding="utf-8")
            for marker in ("data-time-hour", "data-time-minute",
                           "data-time-meridiem", 'value="AM"', 'value="PM"')
        )
    ))

    check("no hardcoded localhost in the site", lambda: _assert(
        "localhost" not in everything and "127.0.0.1" not in everything,
    ))




def test_agent_stack():
    """
    The credential vault and the integration registry.

    These replaced the payment tests. They matter more: a leak here
    publishes every API key the operator has ever pasted into the
    control panel.
    """

    import json
    import integrations
    import store
    import vault

    print("\n8. credential vault and integrations")

    check("an encryption passphrase is configured", lambda: _assert(
        vault.is_available(),
        "set SD_SECRET_KEY or ADMIN_TOKEN",
    ))

    sample = "sk-test-DO-NOT-USE-0123456789abcdef"

    check("a secret survives a round trip", lambda: _assert(
        vault.decrypt(vault.encrypt(sample)) == sample,
    ))

    check("the ciphertext does not contain the secret", lambda: _assert(
        sample not in vault.encrypt(sample),
    ))

    def wrong_passphrase_is_detected():
        import os
        encrypted = vault.encrypt(sample)
        keep = os.environ.get("SD_SECRET_KEY")
        os.environ["SD_SECRET_KEY"] = "a-different-passphrase-entirely-xyz"
        try:
            vault.decrypt(encrypted)
            raise AssertionError("decrypted with the wrong passphrase")
        except vault.VaultKeyChanged:
            pass
        finally:
            if keep is None:
                os.environ.pop("SD_SECRET_KEY", None)
            else:
                os.environ["SD_SECRET_KEY"] = keep

    check("a changed passphrase is reported, not ignored",
          wrong_passphrase_is_detected)

    check("the mask reveals only the ends", lambda: _assert(
        vault.mask(sample).startswith("sk-")
        and vault.mask(sample).endswith(sample[-4:])
        and sample not in vault.mask(sample),
        vault.mask(sample),
    ))

    check("every provider type declares its fields", lambda: _assert(
        all(
            spec.fields and spec.category in ("llm", "endpoint")
            for spec in integrations.PROVIDER_TYPES.values()
        ),
    ))

    check("every LLM provider has exactly one secret field", lambda: _assert(
        all(
            len([f for f in spec.fields if f.secret]) == 1
            for spec in integrations.PROVIDER_TYPES.values()
            if spec.category == "llm"
        ),
    ))

    def public_list_hides_secrets():
        store.init()
        blob = json.dumps(integrations.public_list())
        for row in store.list_integrations():
            encrypted = row.get("secret_enc")
            if not encrypted:
                continue
            try:
                plaintext = vault.decrypt(encrypted)
            except Exception:
                continue
            if plaintext and plaintext in blob:
                raise AssertionError(
                    f"integration {row['provider_key']} leaks its key"
                )

    check("the admin listing never contains a key",
          public_list_hides_secrets)

    check("an unknown provider type is refused", lambda: _assert(
        _raises(ValueError, integrations.save,
                "x", "no_such_type", "x", {}),
    ))

    check("a bad reference name is refused", lambda: _assert(
        _raises(ValueError, integrations.save,
                "has spaces!", "google_gemini", "x", {"api_key": "k"}),
    ))

    check("the system prompt falls back to the built-in one", lambda: _assert(
        len(integrations.system_prompt()) > 400,
    ))


def _raises(exception, fn, *args, **kwargs) -> bool:
    try:
        fn(*args, **kwargs)
        return False
    except exception:
        return True


def test_seo_assets():
    """
    Read api.py as text rather than importing it: this suite has to run
    in environments where FastAPI is not installed, and the thing being
    checked is what the file declares.
    """

    from pathlib import Path

    print("\n11. SEO")

    source = Path(__file__).resolve().parent / "api.py"
    text = source.read_text(encoding="utf-8")

    sitemap_block = text[text.index("SITEMAP_PAGES = ["):]
    sitemap_block = sitemap_block[:sitemap_block.index("]")]

    check("sitemap lists the public pages", lambda: _assert(
        all(f'("{path}"' in sitemap_block
            for path in ("/", "/report", "/pricing", "/business", "/faq"))
    ))

    check("sitemap excludes admin and checkout", lambda: _assert(
        '("/admin"' not in sitemap_block and '("/checkout"' not in sitemap_block
    ))

    check("business endpoints check the key before the quota", lambda: _assert(
        # Quota first told a keyless caller they had used up a free plan
        # they were never on. The key check has to come first.
        "enforce_api_quota" in text
        and text.index("def v1_report") < text.index("def v1_usage")
        and "Depends(deps.enforce_quota)" not in
            text[text.index("def v1_report"):text.index("# ADMIN API")]
    ))

    check("robots.txt disallows admin and checkout", lambda: _assert(
        '"Disallow: /admin"' in text and '"Disallow: /checkout"' in text
    ))

    check("robots.txt advertises the sitemap", lambda: _assert(
        "Sitemap: {base}/sitemap.xml" in text
    ))

    import config

    check("base URL is configurable, not hardcoded", lambda: _assert(
        config.public_base_url("https://example.com/") == "https://example.com"
    ))

    check("canonical URLs follow PUBLIC_BASE_URL", lambda: _assert(
        "PUBLIC_BASE_URL" in Path(
            source.parent / "build_site.py").read_text(encoding="utf-8")
    ))


# ======================================================================
# MAIN
# ======================================================================

def test_deployment():
    """
    The things that are only wrong once the site has a public address.

    Every check here corresponds to a way the site could be live and
    quietly broken - or live and quietly unsafe - in a way that no
    amount of clicking around on localhost would reveal.
    """

    import fnmatch
    import os
    import shutil
    import sys
    import tempfile
    from pathlib import Path

    print("\n12. Public deployment")

    here = Path(__file__).resolve().parent

    # ---- the container has to listen where the host tells it to ----

    dockerfile = (here / "Dockerfile").read_text(encoding="utf-8")

    check("Dockerfile takes its port from $PORT", lambda: _assert(
        '--port "${PORT}"' in dockerfile
    ))

    check("Dockerfile CMD is shell form, so $PORT expands", lambda: _assert(
        "CMD uvicorn" in dockerfile and 'CMD ["uvicorn"' not in dockerfile
    ))

    check("uvicorn does not trust forwarded headers itself", lambda: _assert(
        # Stage 2 (C1): uvicorn's proxy-headers mode took the leftmost,
        # visitor-controlled X-Forwarded-For entry. Identity is now
        # resolved in clientip.py from the right-hand, proxy-written side.
        "--no-proxy-headers" in dockerfile
        and "--forwarded-allow-ips" not in dockerfile
        and "--proxy-headers" not in dockerfile.replace("--no-proxy-headers", "")
    ))

    check("proxy hops are configured, not assumed", lambda: _assert(
        "SD_TRUSTED_PROXY_HOPS" in dockerfile
    ))

    compose = (here / "docker-compose.yml").read_text(encoding="utf-8")

    check("compose does not override the start command", lambda: _assert(
        'command: ["uvicorn"' not in compose
    ))

    # ---- nothing secret can reach a public repository ----

    patterns = [
        line.strip()
        for line in (here / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    def ignored(name):
        return any(fnmatch.fnmatch(name, p) or p == name for p in patterns)

    check(".gitignore excludes .env", lambda: _assert(ignored(".env")))

    check(".gitignore excludes .env backups", lambda: _assert(
        ignored(".env.bak.165146")
    ))

    check(".gitignore excludes the database", lambda: _assert(
        ignored("sanatan_drishti.db")
    ))

    check(".gitignore keeps .env.example", lambda: _assert(
        "!.env.example" in (here / ".gitignore").read_text(encoding="utf-8")
    ))

    render = (here / "render.yaml").read_text(encoding="utf-8")

    check("render.yaml holds no secret value", lambda: _assert(
        "sync: false" in render
        and not any(marker in render
                    for marker in ("AIza", "sd_live_", "rzp_live", "rzp_test"))
    ))

    check("render.yaml declares itself public and sets proxy hops", lambda: _assert(
        "key: PUBLIC_DEPLOYMENT" in render
        and "key: SD_TRUSTED_PROXY_HOPS" in render
        and "key: FORWARDED_ALLOW_IPS" not in render
    ))

    # ---- the admin panel on a public address ----

    saved = {k: os.environ.get(k) for k in
             ("ADMIN_TOKEN", "PUBLIC_BASE_URL", "PUBLIC_DEPLOYMENT",
              "DATABASE_PATH")}

    # ---- the tunnel: public without a domain or an account ----

    check("the tunnel is behind a profile, not on by default",
          lambda: _assert(
              'profiles: ["public"]' in compose
              and "cloudflare/cloudflared" in compose
          ))

    check("the tunnel reaches the app over the docker network",
          lambda: _assert("--url http://sanatan-drishti:8000" in compose))

    check("going public turns on the public-deployment rules",
          lambda: _assert("PUBLIC_DEPLOYMENT" in compose))

    go_public = (here / "_GO_PUBLIC.bat").read_text(
        encoding="utf-8", errors="replace"
    )

    check("_GO_PUBLIC sets PUBLIC_DEPLOYMENT before starting",
          lambda: _assert(
              "set PUBLIC_DEPLOYMENT=true" in go_public
              and go_public.index("set PUBLIC_DEPLOYMENT=true")
              < go_public.index("docker compose --profile public up")
          ))

    check("_GO_PUBLIC tells the app how many proxies are in front",
          lambda: _assert("set SD_TRUSTED_PROXY_HOPS=1" in go_public
                          and "set FORWARDED_ALLOW_IPS=*" not in go_public))

    check("_GO_PUBLIC replaces a weak admin token before exposing it",
          lambda: _assert(
              "ADMIN_TOKEN" in go_public
              and "RandomNumberGenerator" in go_public
              and go_public.index("RandomNumberGenerator")
              < go_public.index("docker compose --profile public up")
          ))

    check("_GO_PUBLIC checks the public address actually answers",
          lambda: _assert("/api/health" in go_public))

    check("there is a way back to private",
          lambda: _assert(
              (here / "_STOP_PUBLIC.bat").is_file()
              and "compose stop tunnel" in
              (here / "_STOP_PUBLIC.bat").read_text(
                  encoding="utf-8", errors="replace"
              )
          ))

    def reload_config(token, public):
        # Set them to "" rather than deleting them. config.py calls
        # load_dotenv(), which fills in any name that is ABSENT from the
        # environment - so deleting ADMIN_TOKEN here would quietly hand
        # the test the real one out of .env, and the "no token at all"
        # case would never actually be tested. An empty string counts
        # as present, so dotenv leaves it alone.
        os.environ["ADMIN_TOKEN"] = token or ""
        os.environ["PUBLIC_BASE_URL"] = public or ""
        os.environ.setdefault("PUBLIC_DEPLOYMENT", "")
        sys.modules.pop("config", None)
        import config
        return config

    def reload_tunnel_config(token):
        """Public via the tunnel: exposed, but the address is unknown."""
        os.environ["ADMIN_TOKEN"] = token or ""
        os.environ["PUBLIC_BASE_URL"] = ""
        os.environ["PUBLIC_DEPLOYMENT"] = "true"
        sys.modules.pop("config", None)
        import config
        return config

    try:
        check("a short admin token still works on localhost", lambda: _assert(
            reload_config("short-token", None).admin_token_is_weak() is False
        ))

        check("a short admin token is refused in public", lambda: _assert(
            reload_config(
                "short-token", "https://example.onrender.com"
            ).admin_token_is_weak() is True
        ))

        check("the length rule is exactly at the boundary", lambda: _assert(
            reload_config(
                "a" * 23, "https://example.onrender.com"
            ).admin_token_is_weak() is True
            and reload_config(
                "a" * 24, "https://example.onrender.com"
            ).admin_token_is_weak() is False
        ))

        check("no admin token is closed, not weak", lambda: _assert(
            reload_config("", "https://example.onrender.com")
            .admin_token_is_weak() is False
        ))

        # The hole this closes: a tunnel hands out its address at start,
        # so PUBLIC_BASE_URL is empty while the whole internet can
        # already reach the admin panel. Being exposed is what matters,
        # not whether the address is known.
        check("a tunnel counts as public even with no known address",
              lambda: _assert(
                  reload_tunnel_config("a" * 24).is_public_deployment() is True
              ))

        check("a short token is refused behind the tunnel too",
              lambda: _assert(
                  reload_tunnel_config("short-token").admin_token_is_weak()
                  is True
              ))

        check("a strong token still opens the panel behind the tunnel",
              lambda: _assert(
                  reload_tunnel_config("a" * 24).admin_token_is_weak() is False
              ))

        os.environ["PUBLIC_DEPLOYMENT"] = ""

        # ---- the daily ceiling ----

        temp = tempfile.mkdtemp()
        nested = Path(temp) / "data" / "deep" / "sd.db"
        os.environ["DATABASE_PATH"] = str(nested)
        sys.modules.pop("config", None)
        sys.modules.pop("store", None)
        import store as fresh_store

        check("init creates a missing database folder", lambda: _assert(
            (fresh_store.init(), nested.is_file())[1]
        ))

        fresh_store.record_usage("anon:1.2.3.4", "/api/report", "free", True)
        fresh_store.record_usage("anon:1.2.3.4", "/api/report", "free", True)
        fresh_store.record_usage("anon:1.2.3.4", "/api/report", "free", False)
        fresh_store.record_usage("anon:9.9.9.9", "/api/report", "free", True)

        check("usage_today counts this identity's successes only",
              lambda: _assert(fresh_store.usage_today("anon:1.2.3.4") == 2))

        check("usage_today does not leak across identities",
              lambda: _assert(fresh_store.usage_today("anon:9.9.9.9") == 1))

        check("usage_today is zero for a first-time visitor",
              lambda: _assert(fresh_store.usage_today("anon:0.0.0.0") == 0))

        shutil.rmtree(temp, ignore_errors=True)

        deps_text = (here / "deps.py").read_text(encoding="utf-8")

        check("the daily ceiling applies to anonymous visitors only",
              lambda: _assert(
                  "FREE_DAILY_REPORT_LIMIT" in deps_text
                  and 'principal.kind == "anonymous"' in deps_text
              ))

        check("the admin panel fails closed on a weak token",
              lambda: _assert("admin_token_is_weak" in deps_text))

    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        sys.modules.pop("config", None)
        sys.modules.pop("store", None)


def test_rag_corpus():
    """
    The RAG reference corpus (rag/docs/) and the retrieval module built
    on top of it (rag/retriever.py, rag/query.py). Pure stdlib + numpy,
    so this runs in any environment, including one with no astropy or
    FastAPI installed.
    """

    print("\n13. RAG reference corpus")

    import rag.retriever as rag_retriever
    rag_retriever._load_index.cache_clear()

    stats = rag_retriever.stats()

    check("reference corpus loads", lambda: _assert(bool(stats)))

    check("every expected category is present", lambda: _assert(
        set(stats) == {
            "bhavas", "dasha", "grahas", "guna-milan", "nakshatras",
            "numerology", "rashis", "yogas",
        },
        f"got categories {sorted(stats)}",
    ))

    check("at least 50 reference documents (the 50-60 target)", lambda: _assert(
        sum(stats.values()) >= 50, f"got {sum(stats.values())}",
    ))

    check("every graha has its own document", lambda: _assert(
        stats.get("grahas") == 9, f"got {stats.get('grahas')}",
    ))

    check("every bhava (house) has its own document", lambda: _assert(
        stats.get("bhavas") == 12, f"got {stats.get('bhavas')}",
    ))

    check("every rashi (sign) has its own document", lambda: _assert(
        stats.get("rashis") == 12, f"got {stats.get('rashis')}",
    ))

    check("every ashtakoot has its own document", lambda: _assert(
        stats.get("guna-milan") == 9, f"got {stats.get('guna-milan')}",
    ))

    check("every numerology number 1-9 has its own document", lambda: _assert(
        {rag_retriever.get(f"number-{n}", category="numerology") is not None
         for n in range(1, 10)} == {True},
    ))

    check("exact slug lookup works (get)", lambda: _assert(
        rag_retriever.get("saturn", category="grahas") is not None
        and rag_retriever.get("saturn", category="grahas").title.lower().startswith("saturn")
    ))

    check("digits are not dropped by the tokenizer", lambda: _assert(
        # A prior version of the word regex silently dropped digits,
        # making every numerology document look equally relevant to
        # "number 7" - guard against that regressing.
        rag_retriever.retrieve("number 7 numerology", k=1)
        and rag_retriever.retrieve("number 7 numerology", k=1)[0].slug == "number-7"
    ))

    check("search respects the category filter", lambda: _assert(
        all(d.category == "yogas"
            for d in rag_retriever.retrieve("Jupiter", k=5, category="yogas"))
    ))

    check("unmatched query degrades to an empty list, not an error", lambda: _assert(
        # Pure gibberish with no overlap at all with the corpus
        # vocabulary - a query built from ordinary English words will
        # legitimately score >0 against *something* in a 75-document
        # corpus, which is correct TF-IDF behaviour, not a bug.
        rag_retriever.retrieve("xqzptmv wjklbnf qzxvbm fpjklqz", k=3) == []
    ))

    check("retrieve_block never exceeds its character budget", lambda: _assert(
        len(rag_retriever.retrieve_block("Saturn Jupiter dasha yoga", k=6, max_chars=500)) <= 520
    ))

    import rag.query as rag_query

    mock_chart = {
        "ascendant": {"sign": "Leo", "nakshatra": {"name": "Magha"}},
        "planets": {
            "moon": {"name": "Moon", "sign": "Taurus", "house": 10,
                     "nakshatra": {"name": "Rohini"}},
        },
        "dasha": {"current": {"lord": "Jupiter"}, "nakshatra": "Magha"},
        "yogas": {"yogas": [{"name": "Gajakesari Yoga"}]},
        "numerology": {"moolank": 7, "bhagyank": 3, "name_number": 1},
        "dominant_planet": "Saturn",
    }

    report_block = rag_query.grounding_for_report(mock_chart)

    check("grounding_for_report grounds the running dasha lord", lambda: _assert(
        "Jupiter Mahadasha" in report_block
    ))

    check("grounding_for_report grounds a named yoga", lambda: _assert(
        "Gajakesari Yoga" in report_block
    ))

    check("grounding_for_report never invents a yoga the chart did not form", lambda: _assert(
        "Budhaditya" not in report_block and "Chandra-Mangal" not in report_block
    ))

    check("grounding_for_report degrades to empty text for an empty chart", lambda: _assert(
        rag_query.grounding_for_report({}) == ""
    ))

    guna_result = {"kootas": [
        {"name": "Nadi", "points": 0, "max": 8},
        {"name": "Bhakoot", "points": 7, "max": 7},
    ]}
    guna_block = rag_query.grounding_for_guna_milan(mock_chart, mock_chart, guna_result)

    check("grounding_for_guna_milan grounds only the kootas actually scored", lambda: _assert(
        "Nadi Koota" in guna_block and "Bhakoot Koota" in guna_block
        and "Varna Koota" not in guna_block
    ))


def main():

    argv = sys.argv[1:]

    if len(argv) == 4:
        name, dob, tob, pob = argv
    else:
        name, dob, tob, pob = (
            "Test Person", "14-03-1995", "3:10 PM", "Lucknow, India",
        )

    print("=" * 70)
    print("  SANATAN DRISHTI SELF TEST")
    print("=" * 70)
    print(f"  {name} | {dob} | {tob} | {pob}")

    test_signatures()
    test_ascendant_formula()

    chart = None

    try:
        chart = test_pipeline(name, dob, tob, pob)
    except Exception:
        global FAILED
        FAILED += 1
        print("  [FAIL] pipeline raised")
        traceback.print_exc()

    if chart:
        test_rendering(chart)

    test_plans()
    test_api()
    test_website()
    test_agent_stack()
    test_seo_assets()
    test_deployment()
    test_rag_corpus()

    print()
    print("=" * 70)
    print(f"  {PASSED} passed, {FAILED} failed")
    print("=" * 70)

    if chart:
        print()
        print("  Lagna       :", chart["ascendant"]["sign"],
              f"{chart['ascendant']['degree_in_sign']:.2f}°")
        print("  Moon        :", chart["planets"]["moon"]["sign"],
              chart["planets"]["moon"]["nakshatra"]["name"])
        print("  Mahadasha   :",
              (chart["dasha"].get("current") or {}).get("lord", "?"))
        print("  Sidereal t. :",
              chart["angles"]["local_sidereal_time_hms"])
        print()
        import kundli
        print(kundli.text_grid(chart))

    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
