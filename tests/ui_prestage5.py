"""
End-to-end browser test of the signed-in app (pre-Stage-5): the REAL app served by uvicorn,
real PostgreSQL (every SQL file applied), the Razorpay stand-in, the real chart pipeline on
the offline ephemeris, driven by Playwright (Chromium) at desktop and phone sizes.

    python tests/ui_prestage5.py [screenshot-folder]

Needs: PostgreSQL binaries, FastAPI + uvicorn, Playwright with Chromium. Prints one line per
check and exits non-zero on the first failure. Not part of run_all_tests (it starts a browser).
"""
import os
from shutil import which as shutil_which
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import offline_engine  # noqa: E402

offline_engine.load()

import accounts  # noqa: E402
import config  # noqa: E402
import razorpay_client as rz  # noqa: E402
import test_accounts as TA  # noqa: E402
import test_passes as TP  # noqa: E402

SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
PASSWORD = "Jyotish-Test-2026"
results = []


def ok(label, condition, detail=""):
    results.append((label, bool(condition)))
    print(("PASS " if condition else "FAIL ") + label + (f"  ({detail})" if detail and not condition else ""))
    if not condition:
        raise SystemExit(1)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main():
    pg = TA.pg()
    if not pg.ok:
        print("SKIP: " + pg.reason)
        return 0
    shim = TA.RpcShim(pg)
    fake = TP.FakeRazorpay()

    config.DURABLE_URL, config.DURABLE_KEY = shim.url, TA.SERVICE_KEY
    config.SESSION_SECRET = "s" * 48
    config.EMAIL_VERIFICATION = "off"
    config.RESEND_API_KEY = None
    config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET = TP.KEY_ID, TP.KEY_SECRET
    config.PASS_SECRET = "p" * 40
    config.ADMIN_TOKEN = "admin-token-for-the-browser-test-0123"
    rz.API_BASE = fake.url
    accounts.reset_memory()

    import deps
    deps._is_local_dev_request = lambda request: False

    import uvicorn
    import api
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    base = f"http://127.0.0.1:{port}"

    from playwright.sync_api import sync_playwright

    with offline_engine.active(), sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            run(page, base, fake, errors)
        except Exception:
            print("FAILED at:", page.url)
            print("VIEW:", page.inner_text("body")[:800])
            print("JS ERRORS:", errors[:5])
            if SHOTS:
                page.screenshot(path=os.path.join(SHOTS, "zz-failure.png"))
            raise
        browser.close()

    server.should_exit = True
    shim.stop()
    fake.close()
    print(f"\n{sum(1 for _, v in results if v)} of {len(results)} checks passed")
    return 0


def run(page, base, fake, errors):
    if True:

        def shot(name):  # noqa
            if SHOTS:
                page.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=False)

        # ---- Stage 5: the root is the public landing page (value before signup) ----
        page.goto(base + "/")
        ok("root shows the public landing page", "Ancient Vedic wisdom" in page.inner_text("h1"))
        page.wait_for_selector("#sky-table tbody tr td.lp-graha", timeout=20000)
        ok("live sky lists the nine grahas from the engine", page.locator("#sky-table tbody tr").count() == 9)
        ok("only five rows show until expanded", page.locator("#sky-table tbody tr.lp-extra").first.is_hidden())
        page.click("#sky-more")
        ok("'show all' reveals the other four", page.locator("#sky-table tbody tr.lp-extra").first.is_visible())
        ok("the wheel draws every graha", page.locator("#wheel svg g.lp-planet").count() == 9)
        ok("lagna, moon nakshatra, tithi and ayanamsa chips are filled",
           all(page.inner_text(f'#sky-chips [data-k="{k}"]').strip() not in ("", "…", "–")
               for k in ("lagna", "moon", "tithi", "ayanamsa")))
        page.wait_for_selector("#pan-now .lp-now-card", timeout=15000)
        ok("today's timings: sunrise, Rahu Kaal and Abhijit are filled",
           all(":" in page.inner_text(f'#pan-grid [data-t="{k}"]') for k in ("sunrise", "rahu_kaal", "abhijit_muhurta")))
        ok("today's timings: 8 day choghadiyas and 24 horas",
           page.locator("#chog-day li").count() == 8 and page.locator("#hora-list li").count() == 24)
        page.click('.lp-rashi-btn[data-sign="Leo"]')
        page.wait_for_selector("#rashi-out .lp-rashi-card", timeout=10000)
        ok("rashifal: a visitor picks Simha and sees nine transits",
           page.locator("#rashi-out tbody tr").count() == 9 and "Simha" in page.inner_text("#rashi-out h3"))
        page.wait_for_selector("#report-grid .lp-report", timeout=10000)
        import catalog as _catalog
        ok("the report library is the server's catalogue", page.locator("#report-grid .lp-report").count() == len(_catalog.REPORTS))
        ok("the free allowance shown is the server's", page.inner_text('[data-free="reports"]').strip() == str(_catalog.FREE_REPORT_ALLOWANCE))
        shot("00-landing")
        page.wait_for_selector("a.sd-wa-float", timeout=10000)
        wa = page.get_attribute("a.sd-wa-float", "href") or ""
        ok("WhatsApp: a floating chat button on the landing page, to the configured number",
           wa.startswith("https://wa.me/917454951900?text=") and "Namaste" in wa.replace("%20", " "), wa[:80])
        ok("WhatsApp: the button opens in a new tab and has an accessible name",
           page.get_attribute("a.sd-wa-float", "target") == "_blank"
           and "WhatsApp" in (page.get_attribute("a.sd-wa-float", "aria-label") or ""))
        page.fill("#k-date", "1990-05-15")
        page.fill("#k-time", "10:00")
        page.fill("#k-place", "Lucknow, India")
        page.click("#k-submit")
        page.wait_for_selector("#kundli-out .lp-result", timeout=20000)
        ok("a visitor casts a Kundli without an account",
           page.locator("#kundli-out .lp-result tbody tr").count() == 9 and page.locator("#kundli-out img.lp-chart-img").count() == 1)
        ok("the Kundli shows its time zone and UTC conversion", "UTC time" in page.inner_text("#kundli-out"))
        page.fill("#k-place", "Atlantis")
        page.click("#k-submit")
        page.wait_for_selector("#k-error:not([hidden])", timeout=10000)
        ok("an unknown place is explained, not crashed", page.locator("#k-error").is_visible())
        shot("00b-kundli")
        page.set_viewport_size({"width": 375, "height": 800})
        page.goto(base + "/")
        page.wait_for_selector("#sky-table tbody tr td.lp-graha", timeout=20000)
        ok("landing: no sideways scrolling on a phone",
           page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
        page.click(".lp-toggle")
        ok("landing: the phone menu opens", page.locator("#lp-menu").is_visible())
        page.set_viewport_size({"width": 1280, "height": 900})
        ok("no JavaScript errors on the landing page", not errors, "; ".join(errors[:3]))

        # ---- Kundli Milan: free 36-guna matching, English and Hindi ----
        def fill_match(page):
            for p_, d, t, pl in (("b", "1990-05-15", "10:00", "Delhi, India"), ("g", "1992-08-20", "06:30", "Lucknow, India")):
                page.fill(f"#{p_}-date", d)
                page.fill(f"#{p_}-time", t)
                page.fill(f"#{p_}-place", pl)
        page.goto(base + "/kundli-milan")
        page.click("#m-submit")
        ok("milan: an empty form asks for both births", page.locator("#m-error").is_visible())
        fill_match(page)
        page.click("#m-submit")
        page.wait_for_selector("#milan-out .lp-milan-score", timeout=20000)
        out = page.inner_text("#milan-out")
        score = page.inner_text("#milan-out .lp-milan-score b")
        ok("milan: a visitor matches two charts without an account",
           page.locator("#milan-out tbody tr").count() == 8 and "of 36" in out, out[:120])
        api_total = page.evaluate("""() => fetch('/api/public/guna-milan', {method: 'POST',
            headers: {'Content-Type': 'application/json'}, body: JSON.stringify({
            boy: {name: '', date_of_birth: '1990-05-15', birth_time: '10:00', birth_place: 'Delhi, India'},
            girl: {name: '', date_of_birth: '1992-08-20', birth_time: '06:30', birth_place: 'Lucknow, India'}})})
            .then(r => r.json()).then(j => j.total_points)""")
        ok("milan: the score shown is the engine's", float(score) == float(api_total), f"{score} vs {api_total}")
        ok("milan: doshas and Mangal dosha are reported", "Nadi" in out and "Mangal dosha" in out)
        shot("00c-milan")
        page.goto(base + "/hi/kundli-milan")
        page.wait_for_selector("a.sd-wa-float", timeout=10000)
        from urllib.parse import unquote as _unq
        ok("WhatsApp: Hindi pages open the chat in Hindi, naming the page",
           "नमस्ते" in _unq(page.get_attribute("a.sd-wa-float", "href") or "")
           and "कुंडली मिलान" in _unq(page.get_attribute("a.sd-wa-float", "href") or ""))
        fill_match(page)
        page.click("#m-submit")
        page.wait_for_selector("#milan-out .lp-milan-score", timeout=20000)
        out = page.inner_text("#milan-out")
        ok("milan (Hindi): the result is in Hindi", "में से 36 गुण" in out and "नाड़ी" in out and "Varna" not in out, out[:120])
        page.set_viewport_size({"width": 375, "height": 800})
        ok("milan: no sideways scrolling on a phone",
           page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
        shot("00d-milan-hi-phone")
        page.set_viewport_size({"width": 1280, "height": 900})
        ok("no JavaScript errors on the Kundli Milan pages", not errors, "; ".join(errors[:3]))

        # ---- sign-in lives at /login ----
        page.goto(base + "/login")
        ok("/login shows the login page", page.locator("#form-in").is_visible())
        shot("01-login")

        # ---- sign up ----
        page.click("#tab-up")
        page.fill("#up-email", "member@example.test")
        page.fill("#up-pass", PASSWORD)
        page.fill("#up-pass2", PASSWORD)
        page.click("#form-up button[type=submit]")
        page.wait_for_url("**/app**", timeout=15000)
        page.wait_for_selector(".stats")
        ok("sign-up lands on the dashboard", "Namaste" in page.inner_text("#view"))
        text = page.inner_text("#view")
        ok("dashboard shows the counters from the database",
           "5 of 5 left" in text and "3 free report types" in text and "0/5" in text and "Unlock Your Complete Astrological Analysis" in text, text[:300])
        nav = page.inner_text("#side-nav")
        for label in ("Dashboard", "Daily Horoscope", "Strength Analysis", "Compatibility", "Kundli Generation",
                      "Kundli Charts", "Nakshatra Analysis", "Yoga Analysis", "Matchmaking", "All Reports",
                      "My Reports", "Subscription and Payments", "My Profile", "Logout"):
            ok(f"navigation has {label}", label in nav)
        shot("02-dashboard")

        # ---- a free report ----
        page.goto(base + "/app#strength")
        page.wait_for_selector("#f-name")
        page.fill("#f-name", "Test Person")
        page.fill("#f-date_of_birth", "1990-05-15")
        page.fill("#f-birth_time", "10:00")
        page.fill("#f-birth_place", "Lucknow, India")
        page.click("form.panel button[type=submit]")
        page.wait_for_selector("#report-out article", timeout=30000)
        out = page.inner_text("#report-out")
        ok("strength analysis generates and shows its tables", "Planetary strength" in out and "Saved to My Reports" in out, out[:200])
        shot("03-strength")

        # ---- a premium report is locked, with no content ----
        page.goto(base + "/app#dasha")
        page.wait_for_selector(".locked-cover")
        ok("premium report shows the lock and upgrade", "Upgrade to Premium" in page.inner_text("#view"))
        ok("no birth form is offered for a locked report", page.locator("#f-name").count() == 0)
        shot("04-locked")

        # ---- Kundli, then its nakshatra preview (top 3) ----
        page.goto(base + "/app#kundli")
        page.wait_for_selector("#f-name")
        page.fill("#f-name", "Test Person")
        page.fill("#f-date_of_birth", "1990-05-15")
        page.fill("#f-birth_time", "10:00")
        page.fill("#f-birth_place", "Lucknow, India")
        page.click("form.panel button[type=submit]")
        page.wait_for_selector("#report-out svg", timeout=30000)
        ok("Kundli shows the North and South Indian charts", page.locator("#report-out svg").count() >= 2)
        shot("05-kundli")
        # ---- Save as PDF: the print stylesheet keeps only this report ----
        ok("every report has a Save as PDF button", page.locator("#report-out button:has-text('Save as PDF')").count() == 1)
        import subprocess, tempfile
        page.evaluate("document.querySelector('#report-out article').classList.add('print-target');"
                      "document.body.classList.add('is-printing')")
        page.emulate_media(media="print")
        pdf_path = os.path.join(tempfile.mkdtemp(), "kundli.pdf")
        page.pdf(path=pdf_path, format="A4", print_background=True)
        page.emulate_media(media="screen")
        page.evaluate("document.querySelector('#report-out article').classList.remove('print-target');"
                      "document.body.classList.remove('is-printing')")
        with open(pdf_path, "rb") as fh:
            head = fh.read(5)
        text = subprocess.run(["pdftotext", "-layout", pdf_path, "-"], capture_output=True, text=True).stdout \
            if shutil_which("pdftotext") else ""
        ok("the PDF is a real PDF with the report and its branding", head == b"%PDF-"
           and (not text or ("Sanatan Drishti" in text and "Generated" in text)), text[:200])
        ok("the PDF leaves out the app's menu and buttons",
           not text or ("Subscription and Payments" not in text and "Save as PDF" not in text), text[:300])
        page.goto(base + "/app#nakshatra")
        page.wait_for_selector("#kundli-ref option", state="attached")
        page.click("form.panel button[type=submit]")
        page.wait_for_selector("#report-out .item", timeout=30000)
        ok("a free account sees three nakshatra details", page.locator("#report-out .item").count() == 3)
        ok("and a locked block for the rest", page.locator("#report-out .locked-cover").count() == 1)
        shot("06-nakshatra-preview")

        # ---- My Reports reopens a saved report after a refresh ----
        page.goto(base + "/app#my_reports")
        page.reload()
        page.wait_for_selector("#view .item button")
        page.locator("#view .item button").last.click()
        page.wait_for_selector("#view article")
        ok("a saved report reopens after a refresh", "Strength Analysis" in page.inner_text("#view article"))

        # ---- AI Astrologer: ten free answers, then the upgrade card ----
        import astrologer as _ast

        def _answer(message, history, language, birth, mode="quick"):
            time.sleep(0.6)
            return {"text": "**Saturn** is transiting your tenth house.\n- Career: steady effort pays.\n- Timing: after the "
                            "next new Moon." + (" (from your saved chart)" if birth else ""), "model": "ui-test", "usage": {}}
        _ast._agent_answer = _answer
        page.goto(base + "/app#astrologer")
        page.wait_for_selector(".ast-title")
        ok("AI Astrologer page shows its branding", page.inner_text(".ast-title").strip().lower() == "ai astrologer")
        page.wait_for_selector(".ast-credits b:text-is('10')", timeout=10000)
        ok("AI Astrologer shows 10 free answers left", "10 free answers left" in page.inner_text(".ast-credits").replace("of 10 ", "10 "))
        page.wait_for_selector("#ast-kundli option:nth-child(2)", state="attached", timeout=10000)
        page.locator(".ast-chip").first.click()
        page.wait_for_selector(".ast-row-typing", timeout=5000)
        ok("a typing indicator shows while the answer is written", page.locator(".ast-typing").count() == 1)
        page.wait_for_selector(".ast-row-ai:not(.ast-row-typing) strong", timeout=15000)
        last = page.locator(".ast-bubble-ai").last.inner_text()
        ok("the answer appears, formatted, using the saved chart",
           "Saturn" in last and page.locator(".ast-bubble-ai").last.locator("li").count() == 2 and "saved chart" in last, last[:80])
        ok("one answer used: 9 left", page.inner_text(".ast-credits b").strip() == "9")
        shot("06b-astrologer")
        page.evaluate("""async () => { for (let i = 0; i < 9; i++) { await fetch('/api/astrologer/ask', {method: 'POST',
            credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({message: 'more'})}); } }""")
        page.reload()
        page.wait_for_selector(".ast-upgrade", timeout=10000)
        ok("after ten answers the upgrade option replaces the input",
           page.locator(".ast-composer").count() == 0 and "Upgrade plan" in page.inner_text(".ast-upgrade")
           and "all 10 free AI Astrologer responses" in page.inner_text(".ast-upgrade"))
        page.set_viewport_size({"width": 375, "height": 800})
        page.reload()
        page.wait_for_selector(".ast-upgrade", timeout=10000)
        time.sleep(0.6)
        ok("AI Astrologer: no sideways scrolling on a phone",
           page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"),
           page.evaluate("""() => [...document.querySelectorAll('body *')].filter(e => { const r = e.getBoundingClientRect();
             return r.right > innerWidth + 1 && getComputedStyle(e).position !== 'fixed'; }).slice(0, 6)
             .map(e => (e.id || e.className || e.tagName) + ':' + Math.round(e.getBoundingClientRect().right)).join(' | ')"""))
        shot("06c-astrologer-phone")
        page.set_viewport_size({"width": 1280, "height": 900})

        # ---- every sidebar item opens a real page (loop) ----
        page.goto(base + "/app#dashboard")
        page.wait_for_selector("#side-nav a")
        page.wait_for_selector(".topbar a.sd-wa-top", timeout=10000)
        ok("WhatsApp: the member app has a top-bar WhatsApp icon and nothing floating over the page",
           page.locator(".topbar a.sd-wa-top").count() == 1 and page.locator("a.sd-wa-float").count() == 0)
        ids = page.eval_on_selector_all("#side-nav a", "els => els.map(a => a.getAttribute('href').slice(1))")
        dead = []
        for nav_id in ids:
            if nav_id == "logout":
                continue
            page.goto(base + "/app#" + nav_id)
            page.wait_for_timeout(250)
            cur = page.get_attribute("#side-nav a[aria-current=page]", "href") or ""
            heading = page.locator("#view h1, #view h2").first.inner_text(timeout=8000) if page.locator("#view h1, #view h2").count() else ""
            if cur != "#" + nav_id or not heading.strip():
                dead.append(f"{nav_id}:{cur}:{heading[:20]}")
        ok("every sidebar item opens its page and is highlighted", not dead and len(ids) >= 25, "; ".join(dead) + f" ({len(ids)} items)")
        page.goto(base + "/app#vedas")
        page.wait_for_selector(".status-dev")
        ok("a module in development says so and has no buttons", "In development" in page.inner_text("#view")
           and page.locator("#view button, #view .btn").count() == 0)
        page.goto(base + "/app#astronomy")
        page.wait_for_selector("#view table.data tbody tr", timeout=15000)
        ok("Astronomy shows the nine grahas from the engine", page.locator("#view table.data tbody tr").count() == 9)
        page.goto(base + "/app#timings")
        page.wait_for_selector("#view .chip", timeout=15000)
        ok("Muhurta and Timings shows Rahu Kaal and Choghadiya", "Rahu Kaal" in page.inner_text("#view") and "Choghadiya" in page.inner_text("#view"))
        page.fill("#top-search-input", "dasha")
        page.wait_for_selector("#search-results a")
        page.press("#top-search-input", "Enter")
        page.wait_for_timeout(300)
        ok("top search finds a section and Enter opens it", page.url.endswith("#dasha"))
        page.click("#btn-notes")
        ok("notifications open with real account facts", page.locator("#pop-notes li").count() >= 1 and "free" in page.inner_text("#pop-notes").lower())
        page.click("#btn-notes")
        page.select_option("#lang-select", "hi")
        page.goto(base + "/app#astrologer")
        page.wait_for_selector("#ast-lang")
        ok("the language choice carries to the AI Astrologer", page.eval_on_selector("#ast-lang", "e => e.value") == "hi")
        page.select_option("#lang-select", "en")
        page.set_viewport_size({"width": 1280, "height": 900})
        ok("desktop: the sidebar is on the left and always visible, no menu button",
           page.evaluate("document.getElementById('side-nav').getBoundingClientRect().left < 5 && getComputedStyle(document.getElementById('nav-toggle')).display === 'none'"))
        page.set_viewport_size({"width": 375, "height": 800})
        page.click("#nav-toggle")
        page.wait_for_timeout(350)
        ok("phone: the menu button opens the sidebar as a drawer", page.evaluate("document.getElementById('side-nav').getBoundingClientRect().left >= 0"))
        page.click("#side-nav a[href='#dashboard']")
        page.wait_for_timeout(350)
        ok("phone: choosing a section closes the drawer", page.evaluate("document.getElementById('side-nav').getBoundingClientRect().right <= 1"))
        page.set_viewport_size({"width": 1280, "height": 900})

        # ---- Subscription: UPI QR, pay at "Razorpay", the page notices ----
        page.goto(base + "/app#subscription")
        page.wait_for_selector(".plan")
        ok("test mode explains Razorpay's test UPI IDs",
           "success@razorpay" in page.inner_text("#view") and "failure@razorpay" in page.inner_text("#view"))
        ok("plans show the server's price", "₹" in page.inner_text(".plan"))
        page.click("text=Pay by UPI QR")
        page.wait_for_selector(".qr-box")
        ok("a Razorpay QR code is shown", page.locator(".qr-box img").get_attribute("src").startswith("https://rzp.io/"))
        shot("07-qr")
        qr_id = list(fake.qrs)[-1]
        fake.pay_qr(qr_id)
        page.wait_for_selector(".success-burst", timeout=20000)
        ok("payment success shows and Premium activates", "Premium is active" in page.inner_text("#view"))
        page.wait_for_function("document.getElementById('plan-badge').textContent.indexOf('Premium') >= 0", timeout=10000)
        shot("08-paid")

        # ---- after payment: the preview is complete, premium opens ----
        page.goto(base + "/app#nakshatra")
        page.wait_for_selector("#kundli-ref option", state="attached")
        page.click("form.panel button[type=submit]")
        page.wait_for_selector("#report-out .item", timeout=30000)
        ok("Premium sees every nakshatra detail", page.locator("#report-out .item").count() >= 8
           and page.locator("#report-out .locked-cover").count() == 0)
        page.goto(base + "/app#dasha")
        page.wait_for_selector("#f-name")
        page.fill("#f-name", "Test Person")
        page.fill("#f-date_of_birth", "1990-05-15")
        page.fill("#f-birth_time", "10:00")
        page.fill("#f-birth_place", "Lucknow, India")
        page.click("form.panel button[type=submit]")
        page.wait_for_selector("#report-out article", timeout=30000)
        ok("a premium report generates after payment", "Mahadasha periods" in page.inner_text("#report-out"))
        page.goto(base + "/app#subscription")
        page.wait_for_selector(".status-pill")
        ok("payment history shows the paid order", "paid" in page.inner_text(".status-pill"))

        # ---- sign out, sign back in: entitlements stay ----
        page.goto(base + "/app#logout")
        page.wait_for_url("**/login**", timeout=10000)
        page.fill("#in-email", "member@example.test")
        page.fill("#in-pass", PASSWORD)
        page.click("#form-in button[type=submit]")
        page.wait_for_url("**/app**", timeout=15000)
        page.wait_for_selector(".stats")
        ok("signed back in, Premium is still active", "Premium" in page.inner_text("#plan-badge"))

        # ---- admin: an enquiry from the website reaches the CRM; a client gets an API key ----
        import urllib.request
        import json as _json
        req = urllib.request.Request(base + "/api/enquiry", data=_json.dumps({
            "name": "Client Contact", "email": "contact@example.com", "company": "Astro Portal",
            "requestType": "api", "message": "We would like API access."}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req).read()
        page.goto(base + "/admin")
        page.fill("#admin-token", config.ADMIN_TOKEN)
        page.click("#gate-form button[type=submit]")
        page.wait_for_selector("#panel:not([hidden])")
        page.click('[data-tab="crm"]')
        page.wait_for_selector("#crm-leads table")
        ok("the website enquiry is in the CRM", "Astro Portal" in page.inner_text("#crm-leads"))
        page.select_option("#crm-leads select", "interested")
        page.wait_for_timeout(600)
        page.click("#crm-leads >> text=Make client")
        page.click('[data-tab="clients"]')
        page.wait_for_selector("#crm-clients table")
        page.click("#crm-clients >> text=Open")
        page.wait_for_selector("#crm-client-detail >> text=Issue a new key")
        page.click("#crm-client-detail >> text=Issue a new key")
        page.wait_for_selector("#crm-client-detail code", timeout=10000)
        key = page.inner_text("#crm-client-detail code")
        ok("an API key is issued once and shown", key.startswith("sd_"))
        check = urllib.request.Request(base + "/v1/usage", headers={"X-API-Key": key})
        ok("the issued key authenticates", urllib.request.urlopen(check).status == 200)
        page.click('[data-tab="subs"]')
        page.wait_for_selector("#crm-orders table")
        ok("the paid subscription is in the admin orders", "paid" in page.inner_text("#crm-orders"))
        shot("11-admin-crm")
        page.click('[data-tab="accounts"]')
        page.wait_for_selector("#crm-users table", timeout=10000)
        ok("admin Accounts lists the member with Premium and a Suspend button",
           "member@example.test" in page.inner_text("#crm-users") and page.locator("#crm-users button:has-text('Suspend')").count() >= 1)
        page.click('[data-tab="business"]')
        page.wait_for_selector("#crm-business .adm-stats", timeout=10000)
        biz = page.inner_text("#crm-business").lower()
        ok("admin Business shows revenue, reports and model cost", "revenue in period" in biz and "estimated cost" in biz and "generated" in biz, biz[:400])
        shot("12-admin-business")

        # ---- phone size ----
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(base + "/app#dashboard")
        page.wait_for_selector(".stats")
        ok("on a phone the menu is a button", page.locator("#nav-toggle").is_visible())
        page.click("#nav-toggle")
        page.wait_for_timeout(400)
        ok("the menu opens as a right-hand panel", page.locator("#side-nav.open").count() == 1)
        width = page.evaluate("document.documentElement.scrollWidth")
        ok("no sideways scrolling on a phone", width <= 392, str(width))
        shot("09-phone-menu")
        page.goto(base + "/")
        shot("10-phone-login")

        ok("no JavaScript errors on any page", not errors, "; ".join(errors[:3]))


if __name__ == "__main__":
    sys.exit(main())
