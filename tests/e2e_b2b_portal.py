"""
The B2B API Demo Portal against a running Sanatan Drishti backend - two separate servers, driven in
Chromium like a person would.

    python3 tests/e2e_b2b_portal.py [shots_dir]

Real: the Sanatan Drishti API (uvicorn), its API-key authentication, quotas, rate limits, usage
metering in permanent storage (a real PostgreSQL behind the PostgREST stand-in, as in the other
suites), the astrology engine (offline ephemeris), and the portal as its OWN process on its own port
(b2b_demo_portal/app.py, started with subprocess) holding the business token server-side.

MOCKED: only the language model inside the Sanatan Drishti backend (no Gemini key in this sandbox).
Tests 10 and 11 therefore prove the AI path is wired end to end, not Gemini's own behaviour; the
same dashboard run against the live site is the real-Gemini check.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import offline_engine  # noqa: E402

offline_engine.load()

import accounts  # noqa: E402
import config  # noqa: E402
import test_accounts as TA  # noqa: E402
import test_llm_hardening as H  # noqa: E402

SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
results = []


def ok(label, condition, detail=""):
    results.append((label, bool(condition)))
    print(("PASS " if condition else "FAIL ") + label + ("" if condition or not detail else f"  -> {detail}"), flush=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return True
        except Exception:
            time.sleep(0.2)
    return False


def admin(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"X-Admin-Token": config.ADMIN_TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def wait_until(page, js, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        if page.evaluate(js):
            return True
        time.sleep(0.2)
    raise TimeoutError(js[:100])


def main():
    try:
        import httpx  # noqa: F401
    except ImportError:
        print("SKIP: httpx is not installed here (the portal needs it; it is in its requirements.txt)")
        return 0
    pg = TA.pg()
    if not pg.ok:
        print("SKIP: " + pg.reason)
        return 0
    shim = TA.RpcShim(pg)
    config.DURABLE_URL, config.DURABLE_KEY = shim.url, TA.SERVICE_KEY
    config.SESSION_SECRET = "s" * 48
    config.EMAIL_VERIFICATION = "off"
    config.RESEND_API_KEY = None
    config.ADMIN_TOKEN = "admin-token-for-the-portal-test-0123456789"
    accounts.reset_memory()
    import deps
    deps._is_local_dev_request = lambda request: False
    import llm_provider                                               # MOCK: the model only
    llm_provider.is_configured = lambda *a, **k: True
    hreply = type("Reply", (), {"content": "## Today\n" + "The Moon's transit is read classically. " * 12,
                                "usage_metadata": {"input_tokens": 800, "output_tokens": 300}})

    def model(messages, **kw):
        text = " ".join(str(getattr(m, "content", m)) for m in messages)
        return (H.Reply(H.reading()) if "## 1." in text or "14" in text else hreply()), "mock-model"

    llm_provider.invoke_active = model

    import store
    import tempfile
    store._DB_PATH = type(store._DB_PATH)(os.path.join(tempfile.mkdtemp(), "sd.db"))
    store._initialised = False
    store.init()

    import uvicorn
    import api
    sd_port = free_port()
    server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=sd_port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    sd = f"http://127.0.0.1:{sd_port}"

    key = admin(sd, "POST", "/admin/keys", {"label": "Demo Business Pvt Ltd", "plan": "business", "monthly_limit": 25})
    token = key["api_key"]

    portal_port = free_port()
    env = dict(os.environ, SD_API_BASE="", SD_API_TOKEN="")           # configured through the UI below
    portal = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1",
                               "--port", str(portal_port), "--log-level", "warning"],
                              cwd=os.path.join(ROOT, "b2b_demo_portal"), env=env)
    portal_url = f"http://127.0.0.1:{portal_port}"
    try:
        ok("the portal starts as its own process on its own port", wait_http(portal_url + "/portal/health"))
        from playwright.sync_api import sync_playwright
        with offline_engine.active(), sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            seen = []
            page.on("response", lambda r: seen.append(r) if "/portal/" in r.url else None)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(portal_url)
            page.wait_for_selector("#t-body tr", timeout=15000)
            ok("portal page loads with the 12 tests listed", page.locator("#t-body tr:not(.detail)").count() == 12)

            # ---- A. configure ----
            page.fill("#base-url", sd)
            page.fill("#api-token", token)
            page.click("#config-form button[type=submit]")
            wait_until(page, "() => document.getElementById('conn-badge').textContent.indexOf('authenticated') >= 0")
            ok("configuration saved; connection and authentication confirmed",
               "Connected · authenticated" in page.inner_text("#conn-badge")
               and "Authenticated" in page.inner_text("#kv-auth"), page.inner_text("#conn-kv"))
            ok("the token is cleared from the form and only a hint is shown",
               page.input_value("#api-token") == "" and token[-4:] in page.inner_text("#kv-token")
               and token not in page.inner_text("body"))
            ok("connection test shows HTTP status and response time",
               page.inner_text("#kv-status").strip() == "200" and "ms" in page.inner_text("#kv-time"))
            if SHOTS:
                page.screenshot(path=os.path.join(SHOTS, "portal-01-configured.png"))

            # ---- B/C. validation, then a real report ----
            page.fill("#c-name", "")
            page.click("#gen-btn")
            ok("portal validates the form before calling the API (empty name)",
               page.locator("#form-error").is_visible() and "customer name" in page.inner_text("#form-error"))
            page.fill("#c-name", "Test Customer")
            page.fill("#c-pob", "Delhi, India")                        # in the offline test atlas
            page.select_option("#c-lang", "English")
            page.click("#gen-btn")
            wait_until(page, "() => document.getElementById('r-code').textContent !== '—'", 60)
            ok("report generated through the API: Success, HTTP 200",
               "Success" in page.inner_text("#r-status") and page.inner_text("#r-code").strip() == "200",
               page.inner_text("#response-card")[:300])
            rid = page.inner_text("#r-id").strip()
            ok("the viewer shows the request ID, duration and credits",
               len(rid) >= 16 and " s" in page.inner_text("#r-time") and page.inner_text("#r-credits").startswith("1 "),
               (rid, page.inner_text("#r-time"), page.inner_text("#r-credits")))
            ok("the generated report is rendered", len(page.inner_text("#view-report")) > 800)
            page.click('.tab[data-view="formatted"]')
            formatted = page.inner_text("#view-formatted")
            ok("formatted JSON shows the envelope from the API",
               '"success": true' in formatted and '"request_id"' in formatted and '"credits_consumed": 1' in formatted)
            page.click('.tab[data-view="raw"]')
            ok("raw JSON is shown too", page.inner_text("#view-raw").startswith('{"success":true'))
            if SHOTS:
                page.click('.tab[data-view="report"]')
                page.screenshot(path=os.path.join(SHOTS, "portal-02-report.png"))

            # Hindi
            page.fill("#c-name", "Hindi Customer")
            page.select_option("#c-lang", "Hindi")
            page.click("#gen-btn")
            wait_until(page, "() => !document.getElementById('gen-btn').disabled", 60)
            ok("a Hindi report request is accepted (language hi)", '"language": "hi"' in page.inner_text("#view-formatted"))
            page.select_option("#c-lang", "English")

            # ---- E. the 12 tests ----
            page.click("#run-all")
            wait_until(page, "() => document.querySelectorAll('#t-body .pill.pass, #t-body .pill.fail').length === 12", 180)
            verdicts = page.evaluate("""() => [...document.querySelectorAll('#t-body tr:not(.detail)')].map(r =>
                [r.children[1].textContent, r.querySelector('.pill').textContent, r.children[3].textContent])""")
            for name, verdict, code in verdicts:
                ok(f"dashboard test '{name}': {verdict} (HTTP {code})", verdict == "PASS")
            if SHOTS:
                page.screenshot(path=os.path.join(SHOTS, "portal-03-tests.png"), full_page=True)

            # ---- the verdicts are real: revoke the key and the token tests flip ----
            admin(sd, "DELETE", f"/admin/keys/{key['id']}")
            store._drop_key_caches()
            time.sleep(0.3)
            page.click('[data-run="2"]')
            wait_until(page, "() => !document.querySelector('#t-2 .pill.run')")
            page.click('[data-run="3"]')
            wait_until(page, "() => !document.querySelector('#t-3 .pill.run')")
            ok("after the key is revoked in the admin panel, 'Valid API token' turns FAIL (401)",
               page.inner_text("#t-2 .pill") == "FAIL" and page.inner_text("#t-2 .code").strip() == "401")
            ok("...and 'Invalid API token' still PASSes", page.inner_text("#t-3 .pill") == "PASS")
            page.click("#test-conn")
            wait_until(page, "() => document.getElementById('conn-badge').textContent.indexOf('rejected') >= 0")
            ok("connection test now says the token is rejected", "token rejected" in page.inner_text("#conn-badge"))
            page.click("#gen-btn")
            wait_until(page, "() => !document.getElementById('gen-btn').disabled", 60)
            ok("a report with the revoked key shows the real 401 error, not a fake report",
               page.inner_text("#r-code").strip() == "401" and "unauthorized" in page.inner_text("#r-error"))

            # ---- monthly limit through the portal ----
            small = admin(sd, "POST", "/admin/keys", {"label": "Small plan", "plan": "business", "monthly_limit": 1})
            page.fill("#api-token", small["api_key"])
            page.click("#config-form button[type=submit]")
            wait_until(page, "() => document.getElementById('conn-badge').textContent.indexOf('authenticated') >= 0")
            page.fill("#c-name", "Limit One")
            page.click("#gen-btn")
            wait_until(page, "() => !document.getElementById('gen-btn').disabled", 60)
            first = page.inner_text("#r-code").strip()
            page.fill("#c-name", "Limit Two")
            page.click("#gen-btn")
            wait_until(page, "() => !document.getElementById('gen-btn').disabled", 60)
            ok("monthly limit: 1st report 200, 2nd refused with 429 monthly_limit_reached",
               first == "200" and page.inner_text("#r-code").strip() == "429"
               and "monthly_limit_reached" in page.inner_text("#r-error"), (first, page.inner_text("#r-error")))

            # ---- the token never reached the browser ----
            leaked = []
            for resp in seen:
                try:
                    text = resp.text()
                except Exception:
                    continue
                if token in text or small["api_key"] in text:
                    leaked.append(resp.url)
            ok("no portal response ever carried the business token back to the browser", not leaked, leaked)
            js = urllib.request.urlopen(portal_url + "/static/portal.js").read().decode()
            ok("the portal's JavaScript holds no token and calls only its own backend",
               "sd_live_" not in js and "X-API-Key" not in js)
            ok("no JavaScript errors in the portal", not errors, errors[:3])
            ok("admin key list counts this key's ok and failed calls",
               next(k for k in admin(sd, "GET", "/admin/keys")["keys"] if k["id"] == small["id"])["calls_this_month"] == 1)
            ok("Swagger UI and OpenAPI work on a local backend",
               wait_http(sd + "/docs") and "/v1/astrology/report" in urllib.request.urlopen(sd + "/v1/openapi.json").read().decode())
            # ---- a portal on the internet needs its own access code ----
            code_port = free_port()
            guarded = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1",
                                        "--port", str(code_port), "--log-level", "warning"],
                                       cwd=os.path.join(ROOT, "b2b_demo_portal"),
                                       env=dict(env, PORTAL_ACCESS_CODE="portal-test-code-123456"))
            try:
                wait_http(f"http://127.0.0.1:{code_port}/portal/health")
                gp = browser.new_page()
                gp.goto(f"http://127.0.0.1:{code_port}/")
                gp.wait_for_selector("#access-card:not([hidden])", timeout=10000)
                ok("with PORTAL_ACCESS_CODE set, the portal asks for it before anything else",
                   gp.locator("#t-body tr").count() == 0)
                gp.fill("#access-code", "portal-test-code-123456")
                gp.click("#access-form button[type=submit]")
                gp.wait_for_selector("#t-body tr", timeout=10000)
                ok("...and works once it is given", gp.locator("#access-card").is_hidden())
            finally:
                guarded.terminate()
            import importlib.util
            spec = importlib.util.spec_from_file_location("portal_app", os.path.join(ROOT, "b2b_demo_portal", "app.py"))
            portal_app = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(portal_app)
            outside = type("Req", (), {"client": type("C", (), {"host": "203.0.113.9"})()})()
            try:
                portal_app._guard(outside, None)
                refused = False
            except Exception as error:
                refused = getattr(error, "status_code", None) == 403
            ok("without an access code the portal refuses callers that are not on this machine", refused)
            browser.close()
    finally:
        portal.terminate()
        server.should_exit = True
        shim.stop()
    passed = sum(1 for _, v in results if v)
    print(f"\n{passed} of {len(results)} checks passed (model inside the API mocked; see the docstring)")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
