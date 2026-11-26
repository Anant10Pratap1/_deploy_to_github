/* B2B API Demo Portal - talks only to this portal's own backend (/portal/...).
   The business API token never reaches this script: it is posted once to the backend and only a
   hint ("…abcd") ever comes back. */
(function () {
  "use strict";

  var CODE = "";                                   // portal access code, memory only
  var $ = function (id) { return document.getElementById(id); };

  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function portal(method, path, body) {
    var headers = { "Content-Type": "application/json" };
    if (CODE) { headers["X-Portal-Code"] = CODE; }
    return fetch(path, { method: method, headers: headers, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (data) {
          if (r.status === 401 && data.detail && /access code/i.test(data.detail)) { showAccess(); }
          if (r.status === 403 && data.detail) { setBadge("Locked: set PORTAL_ACCESS_CODE", "bad"); $("kv-conn").textContent = data.detail; }
          return { status: r.status, data: data };
        });
      });
  }

  function showAccess() { $("access-card").hidden = false; }

  // ---------------- A. configuration ----------------
  function renderConfig(cfg) {
    if (!cfg || cfg.detail) { return; }
    if (cfg.base_url) { $("base-url").value = cfg.base_url; }
    $("kv-token").textContent = cfg.token_configured
      ? "configured " + (cfg.token_hint || "") + " (" + (cfg.token_source || "server") + ")" : "not configured";
    $("dev-link").href = (cfg.base_url || "") + "/developers";
    $("dev-link").textContent = (cfg.base_url || "") + "/developers";
  }

  function loadConfig() {
    return portal("GET", "/portal/config").then(function (r) {
      if (r.status === 200) { renderConfig(r.data); if (r.data.access_code_required && !CODE) { showAccess(); } }
    });
  }

  $("access-form").addEventListener("submit", function (e) {
    e.preventDefault();
    CODE = $("access-code").value.trim();
    start().then(function () { $("access-card").hidden = true; });
  });

  $("config-form").addEventListener("submit", function (e) {
    e.preventDefault();
    portal("POST", "/portal/config", { base_url: $("base-url").value.trim(), token: $("api-token").value.trim() || null })
      .then(function (r) {
        $("api-token").value = "";                 // never keep it in the page
        if (r.status !== 200) { $("kv-last").textContent = JSON.stringify(r.data); return; }
        renderConfig(r.data);
        testConnection();
      });
  });

  function setBadge(text, kind) { var b = $("conn-badge"); b.textContent = text; b.className = "badge " + (kind || ""); }

  function testConnection() {
    $("kv-conn").textContent = "testing…";
    return portal("POST", "/portal/connection-test").then(function (r) {
      var d = r.data || {};
      var h = d.health || {}, a = d.auth || {};
      $("kv-conn").innerHTML = d.connected ? '<span class="ok-text">Connected</span> (health ' + esc(h.status) + ")"
        : '<span class="bad-text">Not connected</span> ' + esc(h.error || ("HTTP " + h.status));
      $("kv-auth").innerHTML = d.authenticated ? '<span class="ok-text">Authenticated</span> as ' +
        esc((a.body || {}).key || "") : '<span class="bad-text">Not authenticated</span> ' +
        esc(((a.body || {}).error || {}).message || (a.body || {}).detail || a.error || ("HTTP " + a.status));
      $("kv-status").textContent = (a.status || "—") + "";
      $("kv-time").textContent = (a.duration_ms != null ? a.duration_ms + " ms" : "—");
      $("kv-last").textContent = JSON.stringify(a.body || h.body || {}, null, 0).slice(0, 400);
      setBadge(d.connected && d.authenticated ? "Connected · authenticated" : d.connected ? "Connected · token rejected" : "Not connected",
               d.connected && d.authenticated ? "ok" : "bad");
    });
  }
  $("test-conn").addEventListener("click", testConnection);

  // ---------------- B/C. customer + generate ----------------
  function customer() {
    return {
      name: $("c-name").value.trim(), date_of_birth: $("c-dob").value, time_of_birth: $("c-tob").value,
      place_of_birth: $("c-pob").value.trim(), gender: $("c-gender").value || null
    };
  }

  function validate(c) {
    var missing = [];
    if (!c.name) { missing.push("customer name"); }
    if (!c.date_of_birth) { missing.push("date of birth"); }
    if (!c.time_of_birth) { missing.push("time of birth"); }
    if (!c.place_of_birth) { missing.push("place of birth"); }
    if (c.date_of_birth && new Date(c.date_of_birth) > new Date()) { missing.push("a date of birth that is not in the future"); }
    return missing;
  }

  $("customer-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var c = customer(), problems = validate(c);
    if (problems.length) { $("form-error").hidden = false; $("form-error").textContent = "Please provide " + problems.join(", ") + "."; return; }
    $("form-error").hidden = true;
    var btn = $("gen-btn"); btn.disabled = true; btn.lastChild.textContent = " GENERATING… (the AI writes the reading, up to a minute)";
    resetViewer("Waiting for the Sanatan Drishti API…");
    portal("POST", "/portal/report", { customer: c, language: $("c-lang").value }).then(function (r) {
      showResponse(r);
    }).catch(function (err) {
      showResponse({ status: 0, data: { error: "The portal backend could not be reached: " + err } });
    }).then(function () { btn.disabled = false; btn.lastChild.textContent = " GENERATE ASTROLOGY REPORT"; });
  });

  // ---------------- D. viewer ----------------
  function resetViewer(text) {
    ["r-status", "r-code", "r-time", "r-id", "r-credits"].forEach(function (id) { $(id).textContent = "—"; });
    $("r-error").hidden = true; $("view-report").innerHTML = '<p class="muted">' + esc(text) + "</p>";
    $("view-formatted").textContent = ""; $("view-raw").textContent = "";
  }

  function markdown(md) {                         // small, safe renderer: everything is escaped first
    var out = [], list = false;
    esc(md).split("\n").forEach(function (line) {
      var m;
      if ((m = line.match(/^(#{1,3})\s+(.*)$/))) { if (list) { out.push("</ul>"); list = false; } out.push("<h3>" + m[2] + "</h3>"); return; }
      if ((m = line.match(/^\s*[-*]\s+(.*)$/))) { if (!list) { out.push("<ul>"); list = true; } out.push("<li>" + m[1] + "</li>"); return; }
      if (list) { out.push("</ul>"); list = false; }
      if (line.trim()) { out.push("<p>" + line + "</p>"); }
    });
    if (list) { out.push("</ul>"); }
    return out.join("").replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\|/g, " | ");
  }

  function showResponse(r) {
    var d = r.data || {};
    // portal-side validation failure, or the API's own answer relayed by the backend
    if (d.portal_validation) {
      $("r-status").innerHTML = '<span class="bad-text">Not sent</span>';
      $("r-error").hidden = false; $("r-error").textContent = d.error; return;
    }
    var body = d.body, ok = d.ok && body && body.success;
    $("r-status").innerHTML = ok ? '<span class="ok-text">Success</span>' : '<span class="bad-text">Failed</span>';
    $("r-code").textContent = d.status === null || d.status === undefined ? "no response" : d.status;
    $("r-time").textContent = d.duration_ms != null ? (d.duration_ms / 1000).toFixed(2) + " s" : "—";
    $("r-id").textContent = (body && body.request_id) || d.request_id || "—";
    $("r-credits").textContent = body && body.usage ? body.usage.credits_consumed + " (" + body.usage.calls_this_month +
      (body.usage.monthly_limit ? " of " + body.usage.monthly_limit : "") + " this month)" : "—";
    var raw = body === undefined ? d : body;
    $("view-raw").textContent = JSON.stringify(raw);
    $("view-formatted").textContent = JSON.stringify(raw, null, 2);
    if (ok) {
      var data = body.data || {};
      var note = data.reading_complete ? "" : '<p class="error">The reading came back incomplete (' +
        esc((data.missing_sections || []).join(", ")) + "). No credit was charged.</p>";
      $("view-report").innerHTML = note + '<p class="muted small">Model: ' + esc(data.model || "—") + " · language: " +
        esc(data.language) + "</p>" + markdown(data.report || "");
    } else {
      var err = (body && body.error) || {};
      $("r-error").hidden = false;
      $("r-error").textContent = (err.code ? err.code + ": " : "") + (err.message || d.error || (body && body.detail) || "Unknown error");
      $("view-report").innerHTML = '<p class="muted">No report: the API returned an error (shown above).</p>';
    }
  }

  document.querySelectorAll(".tab").forEach(function (t) {
    t.addEventListener("click", function () {
      document.querySelectorAll(".tab").forEach(function (x) { x.classList.toggle("on", x === t); });
      document.querySelectorAll(".view").forEach(function (v) { v.classList.toggle("on", v.id === "view-" + t.dataset.view); });
    });
  });

  // ---------------- E. tests ----------------
  var TESTS = [];

  function renderTests() {
    $("t-body").innerHTML = TESTS.map(function (t) {
      return '<tr id="t-' + t.id + '"><td>' + t.id + "</td><td>" + esc(t.name) + '</td><td class="exp">—</td><td class="code">—</td>' +
        '<td class="ms">—</td><td><span class="pill idle">not run</span></td><td><button class="btn sm ghost" data-run="' + t.id +
        '" type="button">Run</button></td></tr><tr class="detail" id="d-' + t.id + '" hidden><td colspan="7"><pre class="mono"></pre></td></tr>';
    }).join("");
    document.querySelectorAll("[data-run]").forEach(function (b) {
      b.addEventListener("click", function () { runTest(parseInt(b.dataset.run, 10)); });
    });
  }

  function runTest(id) {
    var row = $("t-" + id);
    row.querySelector(".pill").className = "pill run"; row.querySelector(".pill").textContent = "running";
    return portal("POST", "/portal/tests/" + id, { customer: customer() }).then(function (r) {
      var t = r.data || {};
      row.querySelector(".exp").textContent = t.expected || "";
      row.querySelector(".code").textContent = t.status === null || t.status === undefined ? "none" : t.status;
      row.querySelector(".ms").textContent = t.duration_ms != null ? t.duration_ms + " ms" : "—";
      var pill = row.querySelector(".pill");
      pill.className = "pill " + (t.result === "PASS" ? "pass" : "fail"); pill.textContent = t.result || "FAIL";
      var det = $("d-" + id); det.hidden = false;
      det.querySelector("pre").textContent = JSON.stringify({ request_id: t.request_id, note: t.note, error: t.error,
        headers: t.headers, response: t.body_preview }, null, 2);
      return t.result;
    });
  }

  $("run-all").addEventListener("click", function () {
    var btn = this, results = []; btn.disabled = true;
    TESTS.reduce(function (p, t) {
      return p.then(function () { return runTest(t.id).then(function (res) { results.push(res); summary(results); }); });
    }, Promise.resolve()).then(function () { btn.disabled = false; });
  });

  function summary(results) {
    var pass = results.filter(function (r) { return r === "PASS"; }).length;
    $("t-summary").innerHTML = '<span class="' + (pass === results.length ? "ok-text" : "bad-text") + '">' + pass + " of " +
      results.length + " passed</span>";
  }

  function start() {
    return loadConfig().then(function () {
      return portal("GET", "/portal/tests").then(function (r) { if (r.status === 200) { TESTS = r.data; renderTests(); } });
    }).then(function () { if ($("base-url").value && TESTS.length) { testConnection(); } });
  }
  start();
})();
