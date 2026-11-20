/* Sanatan Drishti - admin CRM, B2B clients and API keys, subscription orders (pre-Stage-5).
   Loaded by admin.html; the panel's own script hands over its header function after the admin
   token is accepted (window.SDCrm.load(headers)). The token never leaves that closure here
   either: it is only used through `headers()` for same-origin calls to /admin/crm/*.
   All values are rendered with textContent. */
(function () {
  "use strict";

  var headers = null;

  function el(tag, attrs, children) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) { return; }
      if (k === "text") { n.textContent = v; } else if (k === "cls") { n.className = v; }
      else if (k.indexOf("on") === 0 && typeof v === "function") { n.addEventListener(k.slice(2), v); }
      else { n.setAttribute(k, v === true ? "" : String(v)); }
    });
    (children || []).forEach(function (c) { if (c !== null && c !== undefined && c !== false) { n.appendChild(typeof c === "string" ? document.createTextNode(c) : c); } });
    return n;
  }
  function clear(n) { while (n && n.firstChild) { n.removeChild(n.firstChild); } return n; }
  function when(v) { return v ? new Date(v).toLocaleString() : "—"; }
  function msg(kind, text) { return el("div", { cls: "note note-" + (kind === "bad" ? "warn" : "info"), text: text }); }

  function call(method, url, body) {
    var h = headers({ "Accept": "application/json" });
    var opts = { method: method, headers: h, credentials: "same-origin" };
    if (body !== undefined) { h["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) { throw new Error(typeof d.detail === "string" ? d.detail : "HTTP " + r.status); }
        return d;
      });
    });
  }

  var STATUSES = ["new", "contacted", "interested", "converted", "closed"];

  // ---------------- leads ----------------

  function loadLeads() {
    var box = document.getElementById("crm-leads");
    if (!box) { return; }
    var q = (document.getElementById("crm-q") || {}).value || "";
    var st = (document.getElementById("crm-status") || {}).value || "";
    clear(box).appendChild(el("p", { cls: "small muted", text: "Loading…" }));
    call("GET", "/admin/crm/leads?limit=500" + (st ? "&status=" + encodeURIComponent(st) : "") + (q ? "&q=" + encodeURIComponent(q) : ""))
      .then(function (d) {
        clear(box);
        box.appendChild(el("p", { cls: "small muted", text: d.count + " lead(s). Website enquiries and meeting requests, newest first." }));
        if (!d.leads.length) { return; }
        var t = el("table", { cls: "adm-table" }, [el("tr", null, ["Received", "Type", "Name / company", "Contact", "Topic", "Status", ""].map(function (c) { return el("th", { text: c }); }))]);
        d.leads.forEach(function (lead) {
          var select = el("select", { "aria-label": "Lead status" }, STATUSES.map(function (s) { return el("option", { value: s, text: s, selected: s === lead.lead_status }); }));
          select.addEventListener("change", function () {
            call("POST", "/admin/crm/leads/" + lead.lead_kind + "/" + lead.id + "/status", { status: select.value })
              .then(function () { select.style.outline = "2px solid #2f6b3a"; })
              .catch(function (e) { alert(e.message); });
          });
          var detail = el("tr", { hidden: true }, [el("td", { colspan: "7" })]);
          var notesBtn = el("button", { cls: "btn btn-ghost btn-sm", type: "button", text: "Notes" + (lead.open_follow_ups ? " (" + lead.open_follow_ups + " due)" : "") });
          notesBtn.addEventListener("click", function () { detail.hidden = !detail.hidden; if (!detail.hidden) { notes(detail.firstChild, lead.lead_kind, lead.id); } });
          var convert = lead.client_id ? el("span", { cls: "small muted", text: "client #" + lead.client_id })
            : el("button", { cls: "btn btn-ghost btn-sm", type: "button", text: "Make client" });
          if (!lead.client_id) {
            convert.addEventListener("click", function () {
              call("POST", "/admin/crm/leads/" + lead.lead_kind + "/" + lead.id + "/convert", {})
                .then(function () { loadLeads(); loadClients(); }).catch(function (e) { alert(e.message); });
            });
          }
          t.appendChild(el("tr", null, [
            el("td", { text: when(lead.created_at) }), el("td", { text: lead.lead_kind }),
            el("td", null, [el("b", { text: lead.name || "—" }), el("br"), el("span", { cls: "small muted", text: lead.company || "" })]),
            el("td", null, [el("span", { text: lead.email || "" }), el("br"), el("span", { cls: "small", text: lead.phone || "" })]),
            el("td", null, [el("span", { text: lead.topic || "" }), el("br"), el("span", { cls: "small muted", text: (lead.message || "").slice(0, 160) })]),
            el("td", null, [select]), el("td", null, [notesBtn, " ", convert])]));
          t.appendChild(detail);
        });
        box.appendChild(el("div", { style: "overflow-x:auto" }, [t]));
      }).catch(function (e) { clear(box).appendChild(msg("bad", e.message)); });
  }

  function notes(cell, kind, id) {
    clear(cell).appendChild(el("p", { cls: "small muted", text: "Loading notes…" }));
    call("GET", "/admin/crm/leads/" + kind + "/" + id + "/notes").then(function (d) {
      clear(cell);
      d.notes.forEach(function (n) {
        var done = n.kind === "follow_up" && !n.done ? el("button", { cls: "btn btn-ghost btn-sm", type: "button", text: "Mark done" }) : null;
        if (done) { done.addEventListener("click", function () { call("POST", "/admin/crm/notes/" + n.id + "/done", {}).then(function () { notes(cell, kind, id); }); }); }
        cell.appendChild(el("div", { cls: "small", style: "border-left:3px solid #c8952b;padding:4px 10px;margin:6px 0" }, [
          el("b", { text: n.kind.replace("_", " ") + (n.due_at ? " · due " + when(n.due_at) : "") + (n.done ? " · done" : "") }),
          " — ", n.body, " ", el("span", { cls: "muted", text: "(" + when(n.created_at) + ")" }), " ", done]));
      });
      var kindSel = el("select", null, ["note", "follow_up", "call", "email"].map(function (k) { return el("option", { value: k, text: k.replace("_", " ") }); }));
      var body = el("input", { placeholder: "Write a note…", style: "min-width:260px" });
      var due = el("input", { type: "datetime-local", "aria-label": "Follow-up due" });
      var add = el("button", { cls: "btn btn-primary btn-sm", type: "button", text: "Add" });
      add.addEventListener("click", function () {
        if (!body.value.trim()) { return; }
        call("POST", "/admin/crm/leads/" + kind + "/" + id + "/notes", { kind: kindSel.value, body: body.value.trim(),
          due_at: due.value ? new Date(due.value).toISOString() : null }).then(function () { notes(cell, kind, id); loadLeads(); })
          .catch(function (e) { alert(e.message); });
      });
      cell.appendChild(el("div", { style: "display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:8px" }, [kindSel, body, due, add]));
    }).catch(function (e) { clear(cell).appendChild(msg("bad", e.message)); });
  }

  // ---------------- clients ----------------

  function loadClients() {
    var box = document.getElementById("crm-clients");
    if (!box) { return; }
    var q = (document.getElementById("crm-cq") || {}).value || "";
    clear(box).appendChild(el("p", { cls: "small muted", text: "Loading…" }));
    call("GET", "/admin/crm/clients" + (q ? "?q=" + encodeURIComponent(q) : "")).then(function (d) {
      clear(box);
      if (!d.clients.length) { box.appendChild(el("p", { cls: "small muted", text: "No B2B clients yet. Convert a lead or add one above." })); return; }
      var t = el("table", { cls: "adm-table" }, [el("tr", null, ["Client", "Contact", "API plan", "Keys", "Requests this month", "Integration", "Billing", "Paid", ""].map(function (c) { return el("th", { text: c }); }))]);
      d.clients.forEach(function (c) {
        var open = el("button", { cls: "btn btn-ghost btn-sm", type: "button", text: "Open" });
        open.addEventListener("click", function () { clientDetail(c.id); });
        t.appendChild(el("tr", null, [
          el("td", null, [el("b", { text: c.business_name }), el("br"), el("span", { cls: "small muted", text: c.category || "" })]),
          el("td", null, [el("span", { text: c.contact_name || "" }), el("br"), el("span", { cls: "small", text: (c.email || "") + " " + (c.phone || "") })]),
          el("td", { text: c.api_plan + (c.api_monthly_limit ? " · " + c.api_monthly_limit + "/month" : "") + " · " + c.api_rate_per_minute + "/min" }),
          el("td", { text: String(c.active_keys) }), el("td", { text: String(c.requests_this_month) }),
          el("td", { text: c.integration_status }), el("td", { text: c.billing_status }),
          el("td", { text: "₹" + c.paid_total_inr }), el("td", null, [open])]));
      });
      box.appendChild(el("div", { style: "overflow-x:auto" }, [t]));
    }).catch(function (e) { clear(box).appendChild(msg("bad", e.message)); });
  }

  function field(label, input) { return el("div", { cls: "field" }, [el("label", { text: label }), input]); }

  function clientDetail(id, freshKey) {
    var box = clear(document.getElementById("crm-client-detail"));
    box.hidden = false;
    box.appendChild(el("p", { cls: "small muted", text: "Loading client…" }));
    call("GET", "/admin/crm/clients/" + id).then(function (d) {
      var c = d.client;
      clear(box);
      box.appendChild(el("h2", { style: "font-size:1.15rem;margin-top:0", text: c.business_name + " (client #" + c.id + ")" }));
      var inputs = {};
      ["business_name", "contact_name", "email", "phone", "company", "category", "website", "api_plan"].forEach(function (k) {
        inputs[k] = el("input", { value: c[k] || "" });
      });
      inputs.api_monthly_limit = el("input", { type: "number", min: "0", value: c.api_monthly_limit });
      inputs.api_rate_per_minute = el("input", { type: "number", min: "1", value: c.api_rate_per_minute });
      inputs.integration_status = el("select", null, ["not_started", "in_progress", "live", "paused"].map(function (s) { return el("option", { value: s, text: s, selected: s === c.integration_status }); }));
      inputs.billing_status = el("select", null, ["none", "trial", "active", "overdue", "cancelled"].map(function (s) { return el("option", { value: s, text: s, selected: s === c.billing_status }); }));
      var grid = el("div", { cls: "row-2" });
      Object.keys(inputs).forEach(function (k) { grid.appendChild(field(k.replace(/_/g, " "), inputs[k])); });
      var save = el("button", { cls: "btn btn-primary btn-sm", type: "button", text: "Save client" });
      var saved = el("span", { cls: "small" });
      save.addEventListener("click", function () {
        var body = {};
        Object.keys(inputs).forEach(function (k) { var v = inputs[k].value; body[k] = /limit|per_minute/.test(k) ? parseInt(v || "0", 10) : v; });
        call("POST", "/admin/crm/clients/" + id, body).then(function () { saved.textContent = " Saved."; loadClients(); }).catch(function (e) { saved.textContent = " " + e.message; });
      });
      box.appendChild(grid);
      box.appendChild(el("div", null, [save, saved]));

      // keys
      box.appendChild(el("h3", { style: "font-size:1.05rem;margin-top:20px", text: "API keys" }));
      var newKeyBox = el("div");
      var issue = el("button", { cls: "btn btn-primary btn-sm", type: "button", text: "Issue a new key" });
      issue.addEventListener("click", function () {
        call("POST", "/admin/crm/clients/" + id + "/keys", {}).then(function (k) { clientDetail(id, k); })
          .catch(function (e) { alert(e.message); });
      });
      box.appendChild(el("div", null, [issue]));
      box.appendChild(newKeyBox);
      var kt = el("table", { cls: "adm-table" }, [el("tr", null, ["Key", "Label", "Plan", "Limits", "Status", "Created", "Last used", ""].map(function (x) { return el("th", { text: x }); }))]);
      d.keys.forEach(function (k) {
        var rotate = el("button", { cls: "btn btn-ghost btn-sm", type: "button", text: "Rotate" });
        var revoke = el("button", { cls: "btn btn-ghost btn-sm", type: "button", text: "Revoke" });
        rotate.addEventListener("click", function () {
          if (!confirmText("Rotate key " + k.prefix + "…? The old key stops working at once.")) { return; }
          call("POST", "/admin/crm/clients/" + id + "/keys/" + k.id + "/rotate", {}).then(function (n) { clientDetail(id, n); })
            .catch(function (e) { alert(e.message); });
        });
        revoke.addEventListener("click", function () {
          if (!confirmText("Revoke key " + k.prefix + "…? It stops working at once.")) { return; }
          call("POST", "/admin/crm/clients/" + id + "/keys/" + k.id + "/revoke", {}).then(function () { clientDetail(id); }).catch(function (e) { alert(e.message); });
        });
        kt.appendChild(el("tr", null, [el("td", { text: k.prefix + "…" }), el("td", { text: k.label }), el("td", { text: k.plan }),
          el("td", { text: (k.monthly_limit || "∞") + "/month · " + (k.rate_per_minute || "default") + "/min" }),
          el("td", { text: k.active ? "active" : "revoked" }), el("td", { text: when(k.created_at) }), el("td", { text: when(k.last_used_at) }),
          el("td", null, k.active ? [rotate, " ", revoke] : [])]));
      });
      if (freshKey) { showKey(newKeyBox, freshKey); }
      box.appendChild(el("div", { style: "overflow-x:auto" }, [kt]));

      // requests
      box.appendChild(el("h3", { style: "font-size:1.05rem;margin-top:20px", text: "Recent API requests" }));
      if (!d.recent_requests.length) { box.appendChild(el("p", { cls: "small muted", text: "No requests yet." })); }
      else {
        var rt = el("table", { cls: "adm-table" }, [el("tr", null, ["When", "Endpoint", "Result", "Key"].map(function (x) { return el("th", { text: x }); }))]);
        d.recent_requests.forEach(function (r) { rt.appendChild(el("tr", null, [el("td", { text: when(r.created_at) }), el("td", { text: r.endpoint }), el("td", { text: r.ok ? "ok" : ("error " + (r.error || "")) }), el("td", { text: "#" + r.key_id })])); });
        box.appendChild(el("div", { style: "overflow-x:auto" }, [rt]));
      }

      // billing
      box.appendChild(el("h3", { style: "font-size:1.05rem;margin-top:20px", text: "Billing" }));
      var amt = el("input", { type: "number", min: "0", step: "0.01", placeholder: "Amount ₹" });
      var ref = el("input", { placeholder: "Invoice / payment reference" });
      var per = el("input", { placeholder: "Period, e.g. Nov 2026" });
      var bst = el("select", null, ["pending", "paid", "failed", "refunded"].map(function (s) { return el("option", { value: s, text: s }); }));
      var addBill = el("button", { cls: "btn btn-primary btn-sm", type: "button", text: "Record" });
      addBill.addEventListener("click", function () {
        call("POST", "/admin/crm/clients/" + id + "/billing", { amount_inr: parseFloat(amt.value || "0"), reference: ref.value, period: per.value, status: bst.value })
          .then(function () { clientDetail(id); loadClients(); }).catch(function (e) { alert(e.message); });
      });
      box.appendChild(el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, [amt, ref, per, bst, addBill]));
      d.billing.forEach(function (b) { box.appendChild(el("div", { cls: "small", text: when(b.created_at) + " · ₹" + b.amount_inr + " · " + b.status + " · " + (b.reference || "") + " " + (b.period || "") })); });

      // notes
      box.appendChild(el("h3", { style: "font-size:1.05rem;margin-top:20px", text: "Notes and follow-ups" }));
      var cell = el("div");
      box.appendChild(cell);
      notes(cell, "client", id);
      (freshKey ? newKeyBox : box).scrollIntoView({ behavior: "smooth" });
    }).catch(function (e) { clear(box).appendChild(msg("bad", e.message)); });
  }

  function confirmText(text) { return window.confirm(text); }

  function showKey(box, k) {
    clear(box).appendChild(el("div", { cls: "note note-info", style: "margin:10px 0" }, [
      el("b", { text: "New key — copy it now, it cannot be shown again:" }), el("br"),
      el("code", { style: "user-select:all;word-break:break-all", text: k.api_key })]));
  }

  // ---------------- orders ----------------

  function loadOrders() {
    var box = document.getElementById("crm-orders");
    if (!box) { return; }
    var st = (document.getElementById("crm-ostatus") || {}).value || "";
    clear(box).appendChild(el("p", { cls: "small muted", text: "Loading…" }));
    Promise.all([call("GET", "/admin/crm/overview"), call("GET", "/admin/crm/orders" + (st ? "?status=" + st : ""))]).then(function (r) {
      var o = r[0], d = r[1];
      clear(box);
      box.appendChild(el("div", { cls: "adm-stats" }, [
        ["Accounts", o.accounts], ["New this week", o.accounts_last_7_days], ["Active Premium", o.active_subscriptions],
        ["Paid orders", o.orders_paid], ["Pending", o.orders_pending], ["Failed", o.orders_failed],
        ["Revenue (live)", "₹" + (o.revenue_paise / 100)], ["Test payments", "₹" + (o.test_revenue_paise / 100)],
        ["Reports generated", o.reports_generated], ["Open B2B leads", o.open_leads]
      ].map(function (s) { return el("div", { cls: "adm-stat" }, [el("span", { text: s[0] }), el("b", { text: String(s[1]) })]); })));
      var t = el("table", { cls: "adm-table" }, [el("tr", null, ["Created", "Customer", "Plan", "Amount", "Mode", "Status", "Method", "Valid until", "Order"].map(function (x) { return el("th", { text: x }); }))]);
      d.orders.forEach(function (x) {
        t.appendChild(el("tr", null, [el("td", { text: when(x.created_at) }), el("td", { text: x.email || ("#" + x.user_id) }), el("td", { text: x.plan_id }),
          el("td", { text: "₹" + (x.amount_paise / 100) }), el("td", { text: x.mode }), el("td", { text: x.status === "created" ? "pending" : x.status }),
          el("td", { text: x.method || "" }), el("td", { text: x.ends_at ? when(x.ends_at) : "—" }), el("td", { cls: "small", text: x.order_id })]));
      });
      box.appendChild(el("div", { style: "overflow-x:auto" }, [t]));
    }).catch(function (e) { clear(box).appendChild(msg("bad", e.message)); });
  }

  // ---------------- accounts (Stage 5) ----------------

  function loadUsers() {
    var box = document.getElementById("crm-users");
    if (!box) { return; }
    var q = ((document.getElementById("crm-uq") || {}).value || "").trim();
    clear(box).appendChild(el("p", { cls: "small muted", text: "Loading…" }));
    call("GET", "/admin/crm/users" + (q ? "?q=" + encodeURIComponent(q) : "")).then(function (d) {
      clear(box);
      if (!d.users.length) { box.appendChild(msg("info", q ? "No account matches." : "No accounts yet.")); return; }
      var t = el("table", { cls: "adm-table" }, [el("tr", null, ["#", "E-mail", "Status", "Joined", "Last seen", "Premium until", "Reports", "Paid (live)", ""].map(function (x) { return el("th", { text: x }); }))]);
      d.users.forEach(function (u) {
        var suspended = u.status === "suspended";
        var btn = el("button", { cls: "btn btn-sm btn-ghost", type: "button", style: suspended ? null : "color:#9b1c1c;border-color:#9b1c1c", text: suspended ? "Reactivate" : "Suspend" });
        btn.addEventListener("click", function () {
          var to = suspended ? "active" : "suspended";
          if (!confirmText((suspended ? "Reactivate " : "Suspend ") + (u.email || ("account #" + u.id)) + "?" +
            (suspended ? "" : " They are signed out everywhere immediately and cannot sign in until reactivated."))) { return; }
          btn.disabled = true;
          call("POST", "/admin/crm/users/" + u.id + "/status", { status: to }).then(loadUsers)
            .catch(function (e) { btn.disabled = false; alert(e.message); });
        });
        t.appendChild(el("tr", suspended ? { style: "opacity:.7" } : null, [
          el("td", { text: String(u.id) }), el("td", { text: u.email || "—" }),
          el("td", { text: suspended ? "Suspended" : "Active" }), el("td", { text: when(u.created_at) }),
          el("td", { text: when(u.last_seen_at) }), el("td", { text: u.premium_until ? when(u.premium_until) : "Free" }),
          el("td", { text: String(u.reports) }), el("td", { text: "₹" + (u.paid_paise / 100) }), el("td", null, [btn])]));
      });
      box.appendChild(el("div", { style: "overflow-x:auto" }, [t]));
    }).catch(function (e) { clear(box).appendChild(msg("bad", e.message)); });
  }

  // ---------------- business view (Stage 5) ----------------

  function num(n) { return Number(n || 0).toLocaleString("en-IN"); }
  function stat(label, value) { return el("div", { cls: "adm-stat" }, [el("span", { text: label }), el("b", { text: String(value) })]); }

  function loadBusiness() {
    var box = document.getElementById("crm-business"), fails = document.getElementById("crm-failures");
    if (!box) { return; }
    var days = (document.getElementById("crm-bdays") || {}).value || "30";
    clear(box).appendChild(el("p", { cls: "small muted", text: "Loading…" }));
    call("GET", "/admin/crm/business?days=" + days).then(function (b) {
      clear(box);
      var a = b.accounts, r = b.revenue, rep = b.reports, m = b.model;
      box.appendChild(el("h3", { text: "Customers and revenue" }));
      box.appendChild(el("div", { cls: "adm-stats" }, [
        stat("Accounts", num(a.total)), stat("New in period", num(a.new)), stat("Active Premium", num(a.active_subscriptions)),
        stat("Suspended", num(a.suspended)), stat("Revenue in period (live)", "₹" + num(r.live_paise_period / 100)),
        stat("Live payments in period", num(r.live_payments_period)), stat("Revenue all time (live)", "₹" + num(r.live_paise_all / 100)),
        stat("Test payments in period", "₹" + num(r.test_paise_period / 100)), stat("Failed orders in period", num(r.failed_orders_period))]));
      box.appendChild(el("h3", { text: "Reports" }));
      box.appendChild(el("div", { cls: "adm-stats" }, [stat("Generated", num(rep.generated)), stat("Failed (refunded)", num(rep.failed)),
        stat("Failure rate", rep.generated + rep.failed ? Math.round(100 * rep.failed / (rep.generated + rep.failed)) + "%" : "—")]));
      if (rep.by_type.length) {
        var t = el("table", { cls: "adm-table" }, [el("tr", null, ["Report", "Generated", "Failed"].map(function (x) { return el("th", { text: x }); }))]);
        rep.by_type.forEach(function (x) { t.appendChild(el("tr", null, [el("td", { text: x.report_type }), el("td", { text: num(x.generated) }), el("td", { text: num(x.failed) })])); });
        box.appendChild(el("div", { style: "overflow-x:auto" }, [t]));
      }
      box.appendChild(el("h3", { text: "AI model usage and cost" }));
      box.appendChild(el("div", { cls: "adm-stats" }, [stat("Model-written reports", num(m.calls)),
        stat("Input tokens", num(m.input_tokens + m.api_key_input_tokens)), stat("Output tokens", num(m.output_tokens + m.api_key_output_tokens)),
        stat("Business API calls", num(m.api_key_calls)), stat("Estimated cost", "$" + Number(m.estimated_cost_usd).toFixed(2))]));
      box.appendChild(el("p", { cls: "small muted", text: "Estimate at $" + m.prices.input_usd_per_million + " per million input and $" +
        m.prices.output_usd_per_million + " per million output tokens (settings SD_MODEL_INPUT_USD_PER_M / SD_MODEL_OUTPUT_USD_PER_M). Token counts are recorded from 21 Nov 2026." }));
      if (m.by_model.length) {
        var mt = el("table", { cls: "adm-table" }, [el("tr", null, ["Model", "Reports", "Input tokens", "Output tokens"].map(function (x) { return el("th", { text: x }); }))]);
        m.by_model.forEach(function (x) { mt.appendChild(el("tr", null, [el("td", { text: x.model }), el("td", { text: num(x.calls) }), el("td", { text: num(x.input_tokens) }), el("td", { text: num(x.output_tokens) })])); });
        box.appendChild(el("div", { style: "overflow-x:auto" }, [mt]));
      }
    }).catch(function (e) { clear(box).appendChild(msg("bad", e.message)); });
    if (fails) {
      call("GET", "/admin/crm/failures").then(function (f) {
        clear(fails);
        if (!f.failures.length) { fails.appendChild(msg("info", "No failed generations.")); return; }
        var t = el("table", { cls: "adm-table" }, [el("tr", null, ["When", "Report", "Account"].map(function (x) { return el("th", { text: x }); }))]);
        f.failures.forEach(function (x) { t.appendChild(el("tr", null, [el("td", { text: when(x.created_at) }), el("td", { text: x.report_type }), el("td", { text: "#" + x.user_id })])); });
        fails.appendChild(el("div", { style: "overflow-x:auto" }, [t]));
      }).catch(function (e) { clear(fails).appendChild(msg("bad", e.message)); });
    }
  }

  function wire() {
    var bind = function (id, ev, fn) { var n = document.getElementById(id); if (n && !n.dataset.wired) { n.dataset.wired = "1"; n.addEventListener(ev, fn); } };
    bind("crm-search", "click", loadLeads);
    bind("crm-status", "change", loadLeads);
    bind("crm-q", "keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); loadLeads(); } });
    bind("crm-csearch", "click", loadClients);
    bind("crm-ostatus", "change", loadOrders);
    bind("crm-usearch", "click", loadUsers);
    bind("crm-uq", "keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); loadUsers(); } });
    bind("crm-bdays", "change", loadBusiness);
    bind("crm-new-client", "submit", function (e) {
      e.preventDefault();
      var name = document.getElementById("crm-new-name").value.trim();
      if (!name) { return; }
      call("POST", "/admin/crm/clients", { business_name: name, contact_name: document.getElementById("crm-new-contact").value.trim(),
        email: document.getElementById("crm-new-email").value.trim(), phone: document.getElementById("crm-new-phone").value.trim() })
        .then(function (r) { e.target.reset(); loadClients(); clientDetail(r.id); }).catch(function (err) { alert(err.message); });
    });
  }

  window.SDCrm = {
    load: function (headerFn) {
      headers = headerFn;
      wire();
      loadLeads();
      loadClients();
      loadOrders();
      loadUsers();
      loadBusiness();
    }
  };
}());
