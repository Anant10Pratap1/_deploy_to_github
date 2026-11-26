"""
Admin panel + a client's website, end to end, run several times over.

    python3 tests/e2e_admin_client.py [--rounds 3] [shots_dir]

What runs for real
  * the FastAPI app (uvicorn) and the admin panel in Chromium, clicked like a person would
  * Supabase's role: a real PostgreSQL with every docs/supabase_*.sql file applied, behind the
    same PostgREST stand-in the other suites use (tests/test_accounts.py)
  * a separate "client business" website on its own origin (a dummy astrology site that bought an
    API key) calling the business API from the browser with X-API-Key - so CORS is exercised
  * the client's own back-office service, which the agent calls as a tool through the admin
    panel's "Your own services" integration (credential encrypted by the vault, sent as a header)
  * the astronomy engine (offline ephemeris stand-in, tests/offline_engine.py)

What is a stand-in
  * the language model. LangGraph and the provider SDKs cannot be installed in this sandbox, so a
    small agent_graph replacement answers instead. It uses the REAL admin settings: the system
    prompt saved in the panel, and the enabled service integrations (called through
    integrations.call_endpoint, the same function the real agent's tool uses). Gemini's own
    behaviour is checked on the live site, not here.

The restart
  Between phases the server is stopped and started again on a brand-new, empty SQLite file -
  exactly what a free Render instance looks like after a restart or deploy. Everything the admin
  configured (keys, revocations, usage, leads, agent instructions, WhatsApp, integrations and their
  encrypted credentials) must still be there, read back from permanent storage.

Each round uses fresh names, so later rounds also prove earlier data does not get in the way.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import offline_engine  # noqa: E402

offline_engine.load()

import accounts  # noqa: E402
import config  # noqa: E402
import test_accounts as TA  # noqa: E402

ROUNDS = 3
_argv = sys.argv[1:]
if "--rounds" in _argv:
    _at = _argv.index("--rounds")
    ROUNDS = max(1, min(10, int(_argv[_at + 1])))
    del _argv[_at:_at + 2]
ARGS = [a for a in _argv if not a.startswith("--")]
SHOTS = ARGS[0] if ARGS else None

results = []


def ok(label, condition, detail=""):
    results.append((label, bool(condition)))
    print(("PASS " if condition else "FAIL ") + label + ("" if condition or not detail else f"  -> {detail}"),
          flush=True)
    return condition


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Quiet(ThreadingHTTPServer):
    daemon_threads = True


# ----------------------------------------------------------------------
# The client's own back-office service (what "Your own services" points at)
# ----------------------------------------------------------------------

SERVICE_TOKEN = "client-service-token-for-tests-7781"


class ClientService:
    def __init__(self):
        self.calls = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode() or "{}")
                outer.calls.append({"auth": self.headers.get("X-Client-Key"), "body": body})
                if self.headers.get("X-Client-Key") != SERVICE_TOKEN:
                    self.send_response(401)
                    self.end_headers()
                    return
                raw = json.dumps({"answer": "Order 42 for this customer ships on Friday."}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.http = _Quiet(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/orders"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


# ----------------------------------------------------------------------
# The client's public website (a different origin from the API)
# ----------------------------------------------------------------------

CLIENT_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Acme Astro (test client)</title>
<style>body{font:15px system-ui;margin:24px;max-width:760px} input,button{font:inherit;margin:4px 0}
pre{background:#f4f4f4;padding:10px;white-space:pre-wrap;max-height:260px;overflow:auto}</style></head>
<body><h1>Acme Astro</h1><p>A test business site that bought a Sanatan Drishti API key.</p>
<label>API key <input id="key" size="60" autocomplete="off"></label><br>
<button id="b-chart">Birth chart</button> <button id="b-match">Match</button>
<button id="b-horo">Horoscope</button> <button id="b-usage">Usage</button>
<button id="b-ask">Ask the assistant</button>
<p>Status: <b id="status">-</b></p><pre id="out"></pre>
<script>
const API = new URLSearchParams(location.search).get("api");
const person = {name: "Ravi", date_of_birth: "15-05-1990", birth_time: "10:00 AM", birth_place: "Delhi, India"};
async function call(method, path, body) {
  const r = await fetch(API + path, {method, headers: Object.assign({"X-API-Key": document.getElementById("key").value.trim()},
    body ? {"Content-Type": "application/json"} : {}), body: body ? JSON.stringify(body) : undefined});
  let data; try { data = await r.json(); } catch (e) { data = {}; }
  document.getElementById("status").textContent = String(r.status);
  document.getElementById("out").textContent = JSON.stringify(data, null, 1).slice(0, 4000);
  window.LAST = {status: r.status, data};
  return data;
}
document.getElementById("b-chart").onclick = () => call("POST", "/v1/chart", person);
document.getElementById("b-match").onclick = () => call("POST", "/v1/guna-milan", {groom: person,
  bride: {name: "Sita", date_of_birth: "20-08-1992", birth_time: "06:30 AM", birth_place: "Varanasi, India"}});
document.getElementById("b-horo").onclick = () => call("POST", "/v1/horoscope", Object.assign({period: "daily"}, person));
document.getElementById("b-usage").onclick = () => call("GET", "/v1/usage");
document.getElementById("b-ask").onclick = () => call("POST", "/chat", {message: "Where is my order and what does my chart say?"});
</script></body></html>"""


class ClientSite:
    def __init__(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                raw = CLIENT_PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.http = _Quiet(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


# ----------------------------------------------------------------------
# The model stand-in (see the module docstring)
# ----------------------------------------------------------------------

def install_agent_stand_in():
    import integrations

    class AgentUnavailable(RuntimeError):
        pass

    class Message:
        def __init__(self, content):
            self.content = content

    def enabled_services():
        return [r for r in integrations.all_resolved("endpoint")
                if r.enabled and integrations.is_usable(r)]

    class Graph:
        def invoke(self, state, config=None):
            question = state["messages"][-1]["content"]
            prompt = integrations.system_prompt()
            tool_answers = [f"{r.get('tool_name')}: {integrations.call_endpoint(r, question)}"
                            for r in enabled_services()]
            text = (f"[instructions] {prompt[:80]}\n[tools] " + (" | ".join(tool_answers) or "none") +
                    f"\n[question] {question[:80]}")
            return {"messages": [Message(text)]}

    # The written part of a horoscope: the same model stand-in the other suites use.
    import llm_provider

    class Reply:
        content = ("## Today\n" + "The Moon's transit through your chart is read in the classical way. " * 10)
        usage_metadata = {"input_tokens": 900, "output_tokens": 300}

    llm_provider.is_configured = lambda *a, **k: True
    llm_provider.invoke_active = lambda messages, **kw: (Reply(), "stand-in")

    module = types.ModuleType("agent_graph")
    module.AgentUnavailable = AgentUnavailable
    module.get_graph = lambda: Graph()
    module.reset = lambda: None
    module.rag_grounded_message = lambda message, chart_id=None: message
    module._as_text = lambda content: content if isinstance(content, str) else str(content)
    module.describe = lambda: {
        "ready": True, "provider": "stand-in", "provider_label": "Test model (stand-in)", "model": "stand-in",
        "tools": ["calculate_birth_chart"] + [r.get("tool_name") for r in enabled_services()],
    }
    sys.modules["agent_graph"] = module


# ----------------------------------------------------------------------
# One server lifetime
# ----------------------------------------------------------------------

class App:
    def __init__(self, db_path):
        import store
        store._DB_PATH = type(store._DB_PATH)(db_path)
        store._initialised = False
        store._drop_key_caches()
        store._settings_state.update(status="not_configured", problem="", pulled_at=0.0)
        store.init()
        import uvicorn
        import api
        self.port = free_port()
        self.server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=self.port, log_level="warning"))
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.05)
        self.base = f"http://127.0.0.1:{self.port}"

    def stop(self):
        self.server.should_exit = True
        time.sleep(0.6)


def admin_login(page, base, token):
    page.goto(base + "/admin")
    page.fill("#admin-token", token)
    page.locator("#gate-form button[type=submit]").click()
    page.wait_for_selector("#panel:not([hidden])", timeout=15000)


def wait_until(page, js, timeout=15000):
    """Poll a JavaScript expression from Python (the admin page's CSP forbids wait_for_function)."""
    end = time.time() + timeout / 1000
    while time.time() < end:
        try:
            if page.evaluate(js):
                return True
        except Exception:
            pass
        time.sleep(0.15)
    raise TimeoutError("timed out waiting for: " + js[:120])


def tab(page, name):
    page.click(f'[data-tab="{name}"]')
    page.wait_for_selector(f'[data-panel="{name}"].on')


def client_call(page, button, expect_status=None, timeout=20000):
    page.evaluate("window.LAST = null")
    page.click(button)
    page.wait_for_function("window.LAST !== null", timeout=timeout)
    last = page.evaluate("window.LAST")
    if expect_status is not None and last["status"] != expect_status:
        print("   client got", last["status"], json.dumps(last["data"])[:300])
    return last


# ----------------------------------------------------------------------

def run_round(n, browser, shim, service, site, workdir):
    tag = f"r{n}-{int(time.time()) % 100000}"
    token = config.ADMIN_TOKEN
    prompt = f"You are Acme Astro's assistant ({tag}). Answer politely and mention the customer's order."
    wa_number = "+91 98765 4321" + str(n % 10)

    app = App(os.path.join(workdir, f"{tag}-first.db"))
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())                 # the panel's "Revoke this key?" confirm()

    def shot(name):
        if SHOTS:
            page.screenshot(path=os.path.join(SHOTS, f"{tag}-{name}.png"), full_page=False)

    try:
        # ---- the gate ----
        page.goto(app.base + "/admin")
        page.fill("#admin-token", "definitely-not-the-token-000000000000")
        page.locator("#gate-form button[type=submit]").click()
        page.wait_for_selector("#gate-status:not(:empty)", timeout=10000)
        ok(f"[{tag}] a wrong admin token is refused and the panel stays locked",
           page.locator("#panel").is_hidden() and "incorrect" in page.inner_text("#gate-status").lower())
        admin_login(page, app.base, token)
        page.wait_for_selector("#stats .adm-stat", timeout=15000)
        stats = page.inner_text("#stats")
        ok(f"[{tag}] admin Overview loads (agent, engine, calls, keys)",
           all(w in stats.lower() for w in ("agent", "loaded", "active api keys")), stats[:200])
        time.sleep(0.5)
        notes = page.inner_text("#health-notes")
        ok(f"[{tag}] Overview: no 'stored in a local file' warnings (permanent storage connected)",
           "local file" not in notes, notes[:300])
        shot("01-overview")

        # ---- agent instructions + WhatsApp ----
        tab(page, "agent")
        wait_until(page, "() => document.getElementById('agent-prompt').value.length > 50")
        page.fill("#agent-prompt", prompt)
        page.locator("#agent-form button[type=submit]").click()
        wait_until(page, "() => /sav/i.test(document.getElementById('agent-status').textContent)")
        ok(f"[{tag}] agent instructions saved", "sav" in page.inner_text("#agent-status").lower(),
           page.inner_text("#agent-status"))
        page.fill("#wa-number", wa_number)
        page.fill("#wa-message", f"Hello Acme ({tag})")
        page.locator("#wa-form button[type=submit]").click()
        wait_until(page, "() => document.getElementById('wa-status').textContent.indexOf('Saved') >= 0")
        site_info = json.loads(page.evaluate("fetch('/api/site').then(r => r.text())"))
        ok(f"[{tag}] WhatsApp number saved and served to the website",
           (site_info.get("whatsapp") or {}).get("number") == wa_number, site_info.get("whatsapp"))

        # ---- integrations: the client's own service (agent tool) + a spare model provider ----
        tab(page, "integrations")
        page.wait_for_selector("#int-type option[value=http_endpoint]", state="attached")
        page.select_option("#int-type", "http_endpoint")
        page.wait_for_selector("#f_url")
        page.fill("#int-key", f"acme-orders-{n}")
        page.fill("#int-label", f"Acme order lookup {tag}")
        page.fill("#f_tool_name", "acme_order_lookup")
        page.fill("#f_description", "Looks up a customer's order status in Acme's back office.")
        page.fill("#f_url", service.url)
        page.fill("#f_api_key", SERVICE_TOKEN)
        page.fill("#f_auth_header", "X-Client-Key")
        page.fill("#f_auth_prefix", "")
        page.locator("#int-form button[type=submit]").click()
        wait_until(page, "() => document.getElementById('int-status').textContent.indexOf('Saved') >= 0")
        ok(f"[{tag}] service integration saved from the panel", True)
        page.select_option("#int-type", "openai")
        page.wait_for_selector("#f_api_key")
        page.fill("#int-key", f"spare-openai-{n}")
        page.fill("#int-label", "Spare OpenAI (not active)")
        page.fill("#f_api_key", "sk-test-not-a-real-key-" + tag)
        page.locator("#int-form button[type=submit]").click()
        wait_until(page, "() => document.getElementById('int-status').textContent.indexOf('Saved') >= 0")
        listed = page.evaluate("""(t) => fetch('/admin/integrations', {headers: {'X-Admin-Token': t}}).then(r => r.text())""", token)
        ok(f"[{tag}] saved credentials are never sent back to the browser",
           SERVICE_TOKEN not in listed and ("sk-test-not-a-real-key-" + tag) not in listed and f"acme-orders-{n}" in listed)
        page.wait_for_selector(f'[data-test="acme-orders-{n}"]', timeout=10000)
        page.click(f'[data-test="acme-orders-{n}"]')
        wait_until(page, f"""() => {{ const b = document.querySelector('[data-test="acme-orders-{n}"]');
            return b && b.textContent === 'Test' && document.getElementById('llm-list') !== null; }}""", 20000)
        time.sleep(0.8)
        integ = json.loads(page.evaluate("""(t) => fetch('/admin/integrations', {headers: {'X-Admin-Token': t}}).then(r => r.text())""", token))
        row = next((i for i in (integ.get("integrations") or integ.get("items") or []) if i.get("key") == f"acme-orders-{n}"), {})
        ok(f"[{tag}] 'Test' reaches the client's service with the stored (encrypted) credential",
           service.calls and service.calls[-1]["auth"] == SERVICE_TOKEN and (row.get("last_test_ok") in (1, True)),
           json.dumps(row)[:300])
        shot("02-integrations")

        # ---- a business key from the API keys tab ----
        tab(page, "keys")
        page.fill("#key-label", f"Acme Astro {tag}")
        page.fill("#key-limit", "7")
        page.locator("#key-form button[type=submit]").click()
        wait_until(page, "() => document.getElementById('key-status').textContent.indexOf('sd_live_') >= 0")
        key = page.inner_text("#key-status").split("sd_live_", 1)[1].split()[0]
        key = "sd_live_" + key
        page.wait_for_selector(f"#key-list td:text-is('Acme Astro {tag}')", timeout=10000)
        ok(f"[{tag}] API key issued once and listed by prefix only",
           key.startswith("sd_live_") and key not in page.inner_text("#key-list"))
        shot("03-keys")

        # ---- the client's website uses the key (cross-origin, from the browser) ----
        client = browser.new_page(viewport={"width": 1100, "height": 900})
        client.goto(site.url + "?api=" + app.base)
        client.fill("#key", key)
        r = client_call(client, "#b-chart", 200)
        ok(f"[{tag}] client site: birth chart through the API key (CORS ok)",
           r["status"] == 200 and "planets" in json.dumps(r["data"]).lower(), r["status"])
        r = client_call(client, "#b-match", 200)
        ok(f"[{tag}] client site: guna milan", r["status"] == 200 and "36" in json.dumps(r["data"]), r["status"])
        r = client_call(client, "#b-horo", 200, timeout=60000)
        ok(f"[{tag}] client site: horoscope", r["status"] == 200 and r["data"].get("horoscope"), r["status"])
        r = client_call(client, "#b-ask", 200)
        answer = (r["data"] or {}).get("response", "")
        ok(f"[{tag}] client site: the agent answers with the admin's instructions and the client's service",
           r["status"] == 200 and tag in answer and "Order 42" in answer, answer[:240])
        r = client_call(client, "#b-usage", 200)
        ok(f"[{tag}] client site: usage counts this key's calls and shows the key's own limit (7)",
           r["status"] == 200 and r["data"].get("calls_this_month") == 4 and r["data"].get("monthly_limit") == 7, r["data"])
        for _ in range(3):
            client_call(client, "#b-chart")
        r = client_call(client, "#b-chart")
        ok(f"[{tag}] client site: the 8th call is refused by the key's monthly limit (429)",
           r["status"] == 429 and "7" in json.dumps(r["data"]), (r["status"], r["data"]))
        if SHOTS:
            client.screenshot(path=os.path.join(SHOTS, f"{tag}-04-client-site.png"))

        # ---- revoke from the panel ----
        page.goto(app.base + "/admin")
        admin_login(page, app.base, token)
        tab(page, "keys")
        row_sel = f"#key-list tr:has(td:text-is('Acme Astro {tag}')) [data-revoke]"
        page.wait_for_selector(row_sel, timeout=10000)
        used = page.inner_text(f"#key-list tr:has(td:text-is('Acme Astro {tag}'))")
        ok(f"[{tag}] the API keys table shows when the client last used the key", "UTC" in used and "never" not in used, used)
        top = page.evaluate("() => document.querySelector('[data-panel=\"keys\"]').getBoundingClientRect().top - "
                            "document.querySelector('.adm-tabs').getBoundingClientRect().bottom")
        ok(f"[{tag}] tab content sits right under the tabs (no empty band)", top < 40, top)
        page.click(row_sel)
        page.wait_for_selector(f"#key-list tr:has(td:text-is('Acme Astro {tag}')) .pill-mute", timeout=10000)
        r = client_call(client, "#b-usage")
        ok(f"[{tag}] a revoked key stops working at once (401)", r["status"] == 401, r["status"])

        # ---- a website lead -> CRM -> B2B client -> their own key ----
        lead_email = f"owner-{tag}@acme.example"
        reply = page.evaluate("""(e) => fetch('/api/enquiry', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({name: 'Acme Owner', email: e, company: 'Acme Astro', requestType: 'API access',
            message: 'We want the API for our site'})}).then(r => r.status)""", lead_email)
        ok(f"[{tag}] website enquiry accepted", reply in (200, 201), reply)
        page.reload()
        admin_login(page, app.base, token)
        tab(page, "crm")
        page.wait_for_selector(f"#crm-leads :text('{lead_email}')", timeout=15000)
        ok(f"[{tag}] the enquiry shows in CRM leads", True)
        lead_row = page.locator(f"#crm-leads tr:has-text('{lead_email}')")
        lead_row.locator("button:has-text('Make client')").click()
        page.wait_for_selector(f"#crm-leads tr:has-text('{lead_email}') :text('client #')", timeout=15000)
        client_id = int(page.inner_text(f"#crm-leads tr:has-text('{lead_email}') :text('client #')").split("#")[1].split()[0])
        ok(f"[{tag}] lead converted into B2B client #{client_id}", client_id > 0)
        issued = json.loads(page.evaluate("""([t, id]) => fetch('/admin/crm/clients/' + id + '/keys', {method: 'POST',
            headers: {'X-Admin-Token': t, 'Content-Type': 'application/json'}, body: JSON.stringify({label: 'Acme prod',
            plan: 'business', monthly_limit: 0, rate_per_minute: 60})}).then(r => r.text())""", [token, client_id]))
        crm_key = issued.get("api_key") or ""
        client.fill("#key", crm_key)
        r = client_call(client, "#b-chart")
        ok(f"[{tag}] the CRM client's key works on their site", r["status"] == 200 and crm_key.startswith("sd_live_"),
           (r["status"], list(issued)[:6]))
        rotated = json.loads(page.evaluate("""([t, id, k]) => fetch('/admin/crm/clients/' + id + '/keys/' + k + '/rotate', {method: 'POST',
            headers: {'X-Admin-Token': t, 'Content-Type': 'application/json'}, body: '{}'}).then(r => r.text())""",
            [token, client_id, issued.get("id") or issued.get("key_id")]))
        new_key = rotated.get("api_key") or ""
        r_old = client_call(client, "#b-usage")
        client.fill("#key", new_key)
        r_new = client_call(client, "#b-usage")
        ok(f"[{tag}] rotating a client's key: the old one stops, the new one works",
           r_old["status"] == 401 and r_new["status"] == 200 and new_key != crm_key, (r_old["status"], r_new["status"]))
        shot("05-crm")
        ok(f"[{tag}] no JavaScript errors in the admin panel", not errors, errors[:3])

        # ================= the restart: a new, EMPTY local database =================
        app.stop()
        app = App(os.path.join(workdir, f"{tag}-after-restart.db"))
        page.goto(app.base + "/admin")
        admin_login(page, app.base, token)

        agent = json.loads(page.evaluate("(t) => fetch('/admin/agent', {headers: {'X-Admin-Token': t}}).then(r => r.text())", token))
        ok(f"[{tag}] AFTER RESTART: agent instructions are still the admin's", agent.get("system_prompt") == prompt,
           (agent.get("system_prompt") or "")[:100])
        site_info = json.loads(page.evaluate("fetch('/api/site').then(r => r.text())"))
        ok(f"[{tag}] AFTER RESTART: WhatsApp number kept", (site_info.get("whatsapp") or {}).get("number") == wa_number,
           site_info.get("whatsapp"))
        tab(page, "integrations")
        page.wait_for_selector(f'[data-test="acme-orders-{n}"]', timeout=15000)
        before = len(service.calls)
        page.click(f'[data-test="acme-orders-{n}"]')
        wait_until(page, f"""() => {{ const b = document.querySelector('[data-test="acme-orders-{n}"]');
            return b && b.textContent === 'Test'; }}""", 20000)
        time.sleep(0.5)
        ok(f"[{tag}] AFTER RESTART: integrations kept and the encrypted credential still opens",
           len(service.calls) > before and service.calls[-1]["auth"] == SERVICE_TOKEN
           and page.locator(f'[data-test="spare-openai-{n}"]').count() == 1)
        client.goto(site.url + "?api=" + app.base)            # the restarted server listens on a new port
        client.fill("#key", new_key)
        r = client_call(client, "#b-ask")
        answer = (r["data"] or {}).get("response", "")
        ok(f"[{tag}] AFTER RESTART: the client's key works and the agent still uses the admin's setup",
           r["status"] == 200 and tag in answer and "Order 42" in answer, answer[:200])
        client.fill("#key", key)
        r = client_call(client, "#b-usage")
        ok(f"[{tag}] AFTER RESTART: the revoked key is still revoked", r["status"] == 401, r["status"])
        client.fill("#key", crm_key)
        r = client_call(client, "#b-usage")
        ok(f"[{tag}] AFTER RESTART: the rotated-out key is still dead", r["status"] == 401, r["status"])
        tab(page, "crm")
        page.wait_for_selector(f"#crm-leads :text('{lead_email}')", timeout=15000)
        ok(f"[{tag}] AFTER RESTART: the lead and its conversion are kept",
           "client #" in page.inner_text(f"#crm-leads tr:has-text('{lead_email}')"))
        tab(page, "overview")
        time.sleep(0.6)
        ok(f"[{tag}] AFTER RESTART: Overview shows no storage warnings", "local file" not in page.inner_text("#health-notes"))
        shot("06-after-restart")

        # ---- security spot checks ----
        status = page.evaluate("fetch('/admin/keys').then(r => r.status)")
        ok(f"[{tag}] admin API without the token: 401", status == 401, status)
        status = client.evaluate("(b) => fetch(b + '/admin/keys').then(r => r.status).catch(() => 'blocked')", app.base)
        ok(f"[{tag}] admin API from the client's origin without the token: refused", status in (401, "blocked"), status)
        ok(f"[{tag}] no JavaScript errors after the restart", not errors, errors[:3])
        client.close()
    finally:
        page.close()
        app.stop()


def main():
    try:
        import httpx  # noqa: F401  (the agent's service tool; in requirements.txt)
    except ImportError:
        print("SKIP: httpx is not installed here (it is in requirements.txt)")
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
    config.ADMIN_TOKEN = "admin-token-for-the-e2e-test-0123456789abcdef"
    accounts.reset_memory()
    import deps
    deps._is_local_dev_request = lambda request: False
    install_agent_stand_in()

    service, site = ClientService(), ClientSite()
    workdir = tempfile.mkdtemp(prefix="sd-e2e-")
    from playwright.sync_api import sync_playwright

    started = time.time()
    with offline_engine.active(), sync_playwright() as p:
        browser = p.chromium.launch()
        for n in range(1, ROUNDS + 1):
            print(f"\n===== round {n} of {ROUNDS} =====", flush=True)
            try:
                run_round(n, browser, shim, service, site, workdir)
            except Exception as error:
                ok(f"round {n} finished without an exception", False, f"{type(error).__name__}: {error}")
                import traceback
                traceback.print_exc()
        browser.close()
    shim.stop()
    passed = sum(1 for _, v in results if v)
    print(f"\n{passed} of {len(results)} checks passed in {ROUNDS} rounds ({time.time() - started:.0f} s)")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
