/* Sanatan Drishti - the login page and the signed-in app (pre-Stage-5).

   Everything the page shows comes from the server: the navigation, the report list, every
   lock, every counter (GET /api/app/state, evaluated by the server's permission service).
   This file only renders it. Nothing about access is decided here, and premium content is
   never sent to a free account in the first place - the blur over a locked card covers
   placeholder bars, not real data.

   All text from the server is inserted with textContent. The only markup inserted is the
   Kundli SVG the server draws from numbers, parsed as SVG and stripped of scripts and
   event handlers first. */
(function () {
  "use strict";

  // ------------------------------------------------------------------
  // Small helpers
  // ------------------------------------------------------------------

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (v === null || v === undefined || v === false) { return; }
        if (k === "text") { node.textContent = v; }
        else if (k === "cls") { node.className = v; }
        else if (k.indexOf("on") === 0 && typeof v === "function") { node.addEventListener(k.slice(2), v); }
        else { node.setAttribute(k, v === true ? "" : String(v)); }
      });
    }
    (children || []).forEach(function (c) {
      if (c === null || c === undefined || c === false) { return; }
      node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return node;
  }

  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } return node; }

  function detailText(detail, status) {
    if (typeof detail === "string") { return detail; }
    if (Array.isArray(detail)) {
      var parts = detail.map(function (d) {
        if (!d || typeof d !== "object") { return ""; }
        var loc = Array.isArray(d.loc) ? d.loc[d.loc.length - 1] : "";
        return (loc ? String(loc).replace(/_/g, " ") + ": " : "") + (d.msg || "is not valid");
      }).filter(Boolean);
      if (parts.length) { return parts.join(". "); }
    }
    return "The request could not be completed (HTTP " + status + ").";
  }

  function api(method, url, body) {
    var options = { method: method, credentials: "same-origin", headers: { "Accept": "application/json" } };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    return fetch(url, options).then(function (res) {
      return res.text().then(function (text) {
        var data = {};
        try { data = text ? JSON.parse(text) : {}; } catch (e) { data = { detail: text.slice(0, 200) }; }
        if (!res.ok) {
          var error = new Error(detailText(data.detail, res.status));
          error.status = res.status;
          error.reason = res.headers.get("X-SD-Reason") || "";
          throw error;
        }
        return data;
      });
    });
  }

  function newKey() {
    var a = new Uint8Array(12);
    (window.crypto || window.msCrypto).getRandomValues(a);
    return "k_" + Array.prototype.map.call(a, function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
  }

  function note(kind, text) { return el("div", { cls: "note note-" + kind, role: kind === "bad" ? "alert" : "status", text: text }); }

  function busy(button, on, label) {
    if (on) {
      button.dataset.label = button.textContent;
      button.disabled = true;
      clear(button).appendChild(el("span", { cls: "spinner" }));
      button.appendChild(document.createTextNode(" " + (label || "Please wait…")));
    } else {
      button.disabled = false;
      button.textContent = button.dataset.label || button.textContent;
    }
  }

  // ------------------------------------------------------------------
  // Login page
  // ------------------------------------------------------------------

  function loginPage() {
    var msg = document.getElementById("auth-msg");
    var next = "/app";
    try {
      var asked = new URLSearchParams(location.search).get("next");
      if (asked && /^\/[A-Za-z0-9_\-\/#]*$/.test(asked) && asked.indexOf("//") !== 0) { next = asked; }
    } catch (e) { /* keep /app */ }

    function show(name) {
      ["in", "up", "forgot", "verify"].forEach(function (n) {
        document.getElementById("form-" + n).classList.toggle("on", n === name);
      });
      document.getElementById("tab-in").setAttribute("aria-selected", String(name === "in"));
      document.getElementById("tab-up").setAttribute("aria-selected", String(name === "up"));
      clear(msg);
    }

    function say(kind, text) { clear(msg).appendChild(note(kind, text)); }

    Array.prototype.forEach.call(document.querySelectorAll("[data-tab]"), function (b) {
      b.addEventListener("click", function () { show(b.getAttribute("data-tab")); });
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-show]"), function (b) {
      b.addEventListener("click", function () { show(b.getAttribute("data-show")); });
    });

    var options = { enabled: true, password_reset: false };
    api("GET", "/api/auth/options").then(function (o) {
      options = o;
      if (!o.enabled) { document.getElementById("auth-off").hidden = false; }
    }).catch(function () { /* the forms still try */ });

    api("GET", "/api/auth/me").then(function (me) {
      if (me.authenticated && location.hash !== "#verify") { location.replace(next); }
      if (me.authenticated && location.hash === "#verify") { show("verify"); }
    }).catch(function () {});

    function done(result) {
      if (result && result.verified === false) {
        show("verify");
        say("info", result.code_sent ? "Account created. We sent a six-digit code to your e-mail."
          : "Account created. Confirm your e-mail to start: request a code below.");
        return;
      }
      location.replace(next);
    }

    document.getElementById("form-in").addEventListener("submit", function (e) {
      e.preventDefault();
      var button = e.target.querySelector("button[type=submit]");
      busy(button, true, "Signing in…");
      api("POST", "/api/auth/login", {
        email: document.getElementById("in-email").value.trim(),
        password: document.getElementById("in-pass").value
      }).then(function () { location.replace(next); })
        .catch(function (err) { busy(button, false); say("bad", err.message); });
    });

    document.getElementById("form-up").addEventListener("submit", function (e) {
      e.preventDefault();
      var p1 = document.getElementById("up-pass").value, p2 = document.getElementById("up-pass2").value;
      if (p1 !== p2) { say("bad", "The two passwords are not the same."); return; }
      var button = e.target.querySelector("button[type=submit]");
      busy(button, true, "Creating your account…");
      api("POST", "/api/auth/signup", { email: document.getElementById("up-email").value.trim(), password: p1 })
        .then(done)
        .catch(function (err) { busy(button, false); say("bad", err.message); });
    });

    document.getElementById("form-forgot").addEventListener("submit", function (e) {
      e.preventDefault();
      var button = e.target.querySelector("button[type=submit]");
      busy(button, true, "Sending…");
      api("POST", "/api/auth/password/forgot", { email: document.getElementById("fp-email").value.trim() })
        .then(function (r) {
          busy(button, false);
          say("ok", r.message || "If the address has an account, a code is on its way.");
          document.getElementById("fp-step2").hidden = false;
        })
        .catch(function (err) { busy(button, false); say(err.reason === "mail_unavailable" ? "warn" : "bad", err.message); });
    });

    document.getElementById("fp-reset").addEventListener("click", function (e) {
      var button = e.target;
      busy(button, true, "Saving…");
      api("POST", "/api/auth/password/reset", {
        email: document.getElementById("fp-email").value.trim(),
        code: document.getElementById("fp-code").value.trim(),
        password: document.getElementById("fp-pass").value
      }).then(function () { location.replace(next); })
        .catch(function (err) { busy(button, false); say("bad", err.message); });
    });

    document.getElementById("form-verify").addEventListener("submit", function (e) {
      e.preventDefault();
      var button = e.target.querySelector("button[type=submit]");
      busy(button, true, "Checking…");
      api("POST", "/api/auth/email/verify", { code: document.getElementById("vf-code").value.trim() })
        .then(function () { location.replace(next); })
        .catch(function (err) { busy(button, false); say("bad", err.message); });
    });

    document.getElementById("vf-resend").addEventListener("click", function () {
      api("POST", "/api/auth/email/resend", {}).then(function () { say("ok", "A new code is on its way."); })
        .catch(function (err) { say("bad", err.message); });
    });

    if (location.hash === "#signup") { show("up"); }
  }

  // ------------------------------------------------------------------
  // The app
  // ------------------------------------------------------------------

  var STATE = null;
  var view = null;

  function reportById(id) {
    var list = (STATE && STATE.reports) || [];
    for (var i = 0; i < list.length; i++) { if (list[i].id === id) { return list[i]; } }
    return null;
  }

  function loadState() {
    return api("GET", "/api/app/state").then(function (s) {
      if (!s.authenticated) { location.replace("/login?next=" + encodeURIComponent("/app" + location.hash)); return null; }
      STATE = s;
      document.getElementById("user-email").textContent = (s.user && s.user.email) || "";
      var badge = document.getElementById("plan-badge");
      var premium = s.summary && s.summary.premium;
      badge.className = "badge " + (premium ? "badge-premium" : "badge-free");
      badge.textContent = premium ? "★ Premium" : "Free plan";
      return s;
    });
  }

  function currentPage() { return (location.hash || "#dashboard").slice(1).split("?")[0] || "dashboard"; }

  // ---------------- navigation: permanent left sidebar, grouped ----------------
  var OPEN_GROUPS = {};
  function storeGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function storeSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  try { OPEN_GROUPS = JSON.parse(storeGet("sd-nav-open") || "{}") || {}; } catch (e) { OPEN_GROUPS = {}; }

  function navGroups() {
    var groups = [], byName = {};
    STATE.navigation.forEach(function (item) {
      var g = item.group || "More";
      if (!byName[g]) { byName[g] = { name: g, items: [] }; groups.push(byName[g]); }
      byName[g].items.push(item);
    });
    return groups;
  }

  function navLink(item, page) {
    var r = item.report ? reportById(item.report) : null;
    var locked = r && r.access_now && !r.access_now.allowed;
    var a = el("a", { href: "#" + item.id, "aria-current": item.id === page ? "page" : null, title: item.label }, [
      el("span", { cls: "ico", "aria-hidden": "true", text: item.icon }),
      el("span", { cls: "lbl", text: item.label }),
      item.page === "dev" ? el("span", { cls: "pill-dev", text: "soon" }) : null,
      locked ? el("span", { cls: "lock", title: "Locked on your plan", text: "🔒" }) : null
    ]);
    if (item.page === "logout") { a.addEventListener("click", function (e) { e.preventDefault(); logout(); }); }
    return a;
  }

  function renderNav() {
    var nav = clear(document.getElementById("side-nav"));
    var page = currentPage();
    navGroups().forEach(function (g, gi) {
      var active = g.items.some(function (i) { return i.id === page; });
      if (g.items.length === 1 && g.name === g.items[0].label) {          // a group that is one page
        nav.appendChild(el("div", { cls: "nav-group nav-single" }, [navLink(g.items[0], page)]));
        return;
      }
      var open = active || OPEN_GROUPS[g.name] !== false;          // open unless this person collapsed it
      var listId = "nav-g-" + gi;
      var head = el("button", { type: "button", cls: "nav-group-head", "aria-expanded": String(open), "aria-controls": listId }, [
        el("span", { text: g.name }), el("span", { cls: "chev", "aria-hidden": "true", text: "▾" })]);
      var list = el("div", { cls: "nav-group-items", id: listId }, g.items.map(function (i) { return navLink(i, page); }));
      if (!open) { list.hidden = true; }
      head.addEventListener("click", function () {
        var now = head.getAttribute("aria-expanded") !== "true";
        head.setAttribute("aria-expanded", String(now));
        list.hidden = !now;
        OPEN_GROUPS[g.name] = now;
        storeSet("sd-nav-open", JSON.stringify(OPEN_GROUPS));
      });
      nav.appendChild(el("div", { cls: "nav-group" + (active ? " has-active" : "") }, [head, list]));
    });
    var item = STATE.navigation.filter(function (n) { return n.id === page; })[0];
    var grp = item && item.group && item.group !== item.label ? item.group : "";
    document.getElementById("crumb-group").textContent = grp;
    document.querySelector(".crumbs .sep").hidden = !grp;
    document.getElementById("crumb-page").textContent = item ? item.label : (reportById(page) || {}).name || "";
    if (item) { document.title = item.label + " — Sanatan Drishti"; }
  }

  function closeDrawer() {
    var nav = document.getElementById("side-nav");
    nav.classList.remove("open");
    document.getElementById("nav-scrim").hidden = true;
    document.getElementById("nav-toggle").setAttribute("aria-expanded", "false");
  }

  // ---------------- top bar: search, notifications, language ----------------
  function setupTopbar() {
    var input = document.getElementById("top-search-input");
    var results = document.getElementById("search-results");
    var form = document.getElementById("top-search");
    function matches(q) {
      q = q.trim().toLowerCase();
      if (!q || !STATE) { return []; }
      var seen = {}, out = [];
      STATE.navigation.concat((STATE.reports || []).map(function (r) {
        return { id: r.id, label: r.name, icon: r.icon, group: "Reports", extra: r.description };
      })).forEach(function (i) {
        if (seen[i.id] || i.page === "logout") { return; }
        if ((i.label + " " + (i.group || "") + " " + (i.extra || "")).toLowerCase().indexOf(q) >= 0) { seen[i.id] = 1; out.push(i); }
      });
      return out.slice(0, 8);
    }
    function show() {
      var m = matches(input.value);
      clear(results);
      m.forEach(function (i, k) {
        var li = el("li", { role: "option", id: "sr-" + k }, [el("a", { href: "#" + i.id }, [
          el("span", { cls: "ico", "aria-hidden": "true", text: i.icon || "•" }), el("span", { text: i.label }),
          el("small", { text: i.group || "" })])]);
        results.appendChild(li);
      });
      if (input.value.trim() && !m.length) { results.appendChild(el("li", { cls: "none", text: "No section matches." })); }
      results.hidden = !input.value.trim();
      input.setAttribute("aria-expanded", String(!results.hidden));
    }
    input.addEventListener("input", show);
    input.addEventListener("focus", show);
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var m = matches(input.value);
      if (m.length) { location.hash = "#" + m[0].id; input.value = ""; results.hidden = true; input.blur(); }
    });
    results.addEventListener("click", function () { input.value = ""; results.hidden = true; });
    document.addEventListener("click", function (e) { if (!form.contains(e.target)) { results.hidden = true; } });
    document.getElementById("btn-search").addEventListener("click", function () {
      form.classList.toggle("open"); if (form.classList.contains("open")) { input.focus(); }
    });

    var bell = document.getElementById("btn-notes"), pop = document.getElementById("pop-notes");
    bell.addEventListener("click", function () {
      var open = pop.hidden;
      pop.hidden = !open;
      bell.setAttribute("aria-expanded", String(open));
      if (open) { renderNotes(); }
    });
    document.addEventListener("click", function (e) { if (!bell.parentNode.contains(e.target)) { pop.hidden = true; bell.setAttribute("aria-expanded", "false"); } });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { pop.hidden = true; results.hidden = true; closeDrawer(); }
    });

    var lang = document.getElementById("lang-select");
    lang.value = storeGet("sd-lang") || "en";
    AST.lang = lang.value;
    lang.addEventListener("change", function () {
      storeSet("sd-lang", lang.value);
      AST.lang = lang.value;
      var astLang = document.getElementById("ast-lang");
      if (astLang) { astLang.value = lang.value; }
    });
  }

  // Notifications: real account facts from the server's summary (nothing invented).
  function accountNotes() {
    var s = (STATE && STATE.summary) || {}, out = [];
    if (s.verified === false) { out.push(["warn", "Confirm your e-mail address to start generating reports.", "/login#verify"]); }
    if (s.premium && s.premium_until) {
      var days = Math.ceil((new Date(s.premium_until) - new Date()) / 864e5);
      out.push([days <= 5 ? "warn" : "info", "Premium is active until " + new Date(s.premium_until).toLocaleDateString() +
        (days <= 5 ? " (" + days + " day" + (days === 1 ? "" : "s") + " left)." : "."), "#subscription"]);
    }
    if (!s.premium && s.free_reports) {
      out.push([s.free_reports.remaining ? "info" : "warn", s.free_reports.remaining ? "You have " + s.free_reports.remaining +
        " free report" + (s.free_reports.remaining === 1 ? "" : "s") + " remaining." : "Your free reports are used. Upgrade to continue.", "#all_reports"]);
    }
    if (!s.premium && s.ai_chat) {
      out.push([s.ai_chat.remaining ? "info" : "warn", s.ai_chat.remaining + " of " + s.ai_chat.limit + " free AI Astrologer answers left.", "#astrologer"]);
    }
    return out;
  }
  function renderNotes() {
    var pop = clear(document.getElementById("pop-notes"));
    var notes = accountNotes();
    pop.appendChild(el("h3", { text: "Notifications" }));
    if (!notes.length) { pop.appendChild(el("p", { cls: "muted", text: "Nothing new." })); return; }
    pop.appendChild(el("ul", null, notes.map(function (n) {
      return el("li", { cls: "note-" + n[0] }, [el("a", { href: n[2], text: n[1] })]);
    })));
  }
  function refreshChrome() {
    var notes = accountNotes();
    document.getElementById("notes-dot").hidden = !notes.some(function (n) { return n[0] === "warn"; });
    var email = (STATE.user && STATE.user.email) || "";
    var name = (STATE.user && STATE.user.profile && STATE.user.profile.full_name) || email;
    document.getElementById("user-initial").textContent = (name || "☺").trim().charAt(0).toUpperCase();
  }

  function logout() {
    api("POST", "/api/auth/logout", {}).catch(function () {}).then(function () { location.replace("/login"); });
  }

  function route() {
    var page = currentPage();
    closeDrawer();
    if (!STATE) { return; }
    renderNav();
    refreshChrome();
    var item = STATE.navigation.filter(function (n) { return n.id === page; })[0];
    if (!item && reportById(page)) { item = { id: page, page: "report", report: page }; }   // reports not in the menu
    item = item || STATE.navigation[0];
    clear(view);
    window.scrollTo(0, 0);
    if (item.page === "dashboard") { return dashboard(); }
    if (item.page === "report") { return reportPage(reportById(item.report)); }
    if (item.page === "all_reports") { return allReports(); }
    if (item.page === "my_reports") { return myReports(); }
    if (item.page === "subscription") { return subscriptionPage(); }
    if (item.page === "astrologer") { return astrologerPage(); }
    if (item.page === "astronomy") { return astronomyPage(); }
    if (item.page === "timings") { return timingsPage(); }
    if (item.page === "dev") { return devPage(item); }
    if (item.page === "profile") { return profilePage(); }
    if (item.page === "logout") { return logout(); }
    return dashboard();
  }

  function stat(label, used, limit, foot) {
    var pct = limit ? Math.min(100, Math.round(100 * used / limit)) : 0;
    return el("div", { cls: "stat" }, [
      el("div", { cls: "label", text: label }),
      el("div", { cls: "value", text: used + "/" + limit }),
      el("div", { cls: "meter", role: "img", "aria-label": used + " of " + limit + " used" }, [el("span", { style: "width:" + pct + "%" })]),
      foot ? el("div", { cls: "muted", text: foot }) : null
    ]);
  }

  function reportCard(r) {
    var a = r.access_now || {};
    var locked = !a.allowed || (r.access === "premium" && a.blur);
    var tag = r.access === "free" ? ["tag-free", "Free"] : r.access === "limited" ? ["tag-limited", "Limited"]
      : r.access === "preview" ? ["tag-limited", a.blur ? "Top 3 free" : "Full"] : ["tag-premium", a.allowed ? "Premium" : "🔒 Premium"];
    var card = el("article", { cls: "card" + (locked && r.access === "premium" ? " locked" : "") }, [
      el("span", { cls: "tag " + tag[0], text: tag[1] }),
      el("div", { cls: "ico", "aria-hidden": "true", text: r.icon }),
      el("h3", { text: r.name }),
      el("div", { cls: "body" }, [el("p", { text: r.description })]),
      el("a", { cls: "btn btn-sm " + (locked ? "btn-gold" : "btn-primary"), href: "#" + r.id,
        text: locked ? (a.reason === "limit_reached" ? "Limit reached — upgrade" : "Unlock with Premium") : "Open" })
    ]);
    return card;
  }

  function numberWord(n) {
    var w = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
    return w[n] || String(n);
  }
  function freeLeftLine(s) {
    var f = s.free_reports || {};
    if (f.remaining > 0) { return "You have " + f.remaining + " free report" + (f.remaining === 1 ? "" : "s") + " remaining."; }
    return "You have exhausted your " + numberWord(f.limit) + " free report trials. Upgrade your plan to continue generating reports.";
  }
  function freePlanLine(s) {
    return "Your free plan: " + (s.free_reports && s.free_reports.limit) + " complete reports, " +
      ((s.ai_chat && s.ai_chat.limit) ? s.ai_chat.limit + " AI Astrologer answers, " : "") + "and Kundli and matchmaking to try.";
  }

  function dashboard() {
    var s = STATE.summary;
    var name = (STATE.user.profile && STATE.user.profile.full_name) || "";
    view.appendChild(el("div", { cls: "hello" }, [
      el("div", null, [el("h1", { text: "Namaste" + (name ? ", " + name : "") }),
        el("p", { cls: "muted", text: s.premium ? "Premium is active until " + new Date(s.premium_until).toLocaleDateString() + "."
          : freePlanLine(s) })])
    ]));
    if (!STATE.user.email_verified && STATE.summary && STATE.summary.verified === false) {
      view.appendChild(note("warn", "Please confirm your e-mail address to start generating reports."));
    }
    var freeIds = s.free_report_ids || [];
    view.appendChild(el("div", { cls: "stats" }, [
      el("div", { cls: "stat" }, [el("div", { cls: "label", text: "Free reports" }),
        el("div", { cls: "value", text: s.free_reports.remaining + " of " + s.free_reports.limit + " left" }),
        el("div", { cls: "muted", text: freeIds.length + " free report types: " + freeIds.map(function (id) { return (reportById(id) || {}).name || id; }).join(", ") }),
        el("div", { cls: "muted", text: (s.free_reports.period === "day" ? "Uses today: " : "Free reports used: ") + s.free_reports.used + "/" + s.free_reports.limit }),
        s.premium ? null : el("div", { cls: "free-left", text: freeLeftLine(s) })]),
      stat("Kundli Usage", s.kundli.used, s.kundli.limit, s.premium ? "Unlimited with Premium" : s.kundli.remaining + " left on your account"),
      stat("Matchmaking Usage", s.matchmaking.used, s.matchmaking.limit, s.premium ? "Unlimited with Premium" : s.matchmaking.remaining + " left on your account"),
      s.ai_chat ? stat("AI Astrologer", s.ai_chat.used, s.ai_chat.limit, s.ai_chat.premium
        ? s.ai_chat.remaining + " answers left today" : s.ai_chat.remaining + " free answers left") : null,
      el("div", { cls: "stat" }, [el("div", { cls: "label", text: "Subscription" }),
        el("div", { cls: "value", text: s.premium ? "Premium" : "Free" }),
        el("a", { href: "#subscription", text: s.premium ? "Payments and renewal" : "See plans" })])
    ]));
    view.appendChild(el("h2", { text: "Your free reports" }));
    view.appendChild(el("div", { cls: "cards" }, STATE.reports.filter(function (r) { return r.access === "free"; }).map(reportCard)));
    view.appendChild(el("h2", { text: "Kundli and matching", style: "margin-top:1.4em" }));
    view.appendChild(el("div", { cls: "cards" }, STATE.reports.filter(function (r) { return r.access === "limited" || r.access === "preview"; }).map(reportCard)));
    if (!s.premium) {
      view.appendChild(el("div", { cls: "upgrade-banner" }, [
        el("div", null, [el("h2", { text: "Unlock Your Complete Astrological Analysis" }),
          el("p", { text: "Complete life reading, dasha timeline, career, marriage, numerology, remedies and every chart detail." })]),
        el("a", { cls: "btn btn-gold", href: "#subscription", text: "Upgrade to Premium" })
      ]));
    }
    view.appendChild(el("h2", { text: "Premium reports" }));
    view.appendChild(el("div", { cls: "cards" }, STATE.reports.filter(function (r) { return r.access === "premium"; }).map(reportCard)));
  }

  function allReports() {
    view.appendChild(el("h1", { text: "All reports" }));
    view.appendChild(el("p", { cls: "muted", text: "Every report and section. Locked ones open with Premium." }));
    view.appendChild(el("div", { cls: "cards" }, STATE.reports.map(reportCard)));
  }

  // ---------------- report page ----------------

  var FIELDS = [["name", "Name", "text", "name"], ["date_of_birth", "Date of birth", "date", "bday"],
    ["birth_time", "Time of birth", "time", "off"], ["birth_place", "Place of birth (city, country)", "text", "off"]];

  function birthFields(prefix, values, heading) {
    var box = el("fieldset", { style: "border:0;padding:0;margin:0 0 .6em" }, [heading ? el("legend", { cls: "muted", text: heading }) : null]);
    var grid = el("div", { cls: "grid2" });
    FIELDS.forEach(function (f) {
      var id = "f-" + prefix + f[0];
      var value = values ? values[f[0]] || "" : "";
      grid.appendChild(el("div", { cls: "field" }, [el("label", { "for": id, text: f[1] }),
        el("input", { id: id, name: prefix + f[0], type: f[2], value: value, autocomplete: f[3], required: true })]));
    });
    box.appendChild(grid);
    return box;
  }

  function toDisplayDate(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
    return m ? m[3] + "-" + m[2] + "-" + m[1] : iso;
  }

  function toDisplayTime(hhmm) {
    var m = /^(\d{1,2}):(\d{2})/.exec(hhmm || "");
    if (!m) { return hhmm; }
    var h = parseInt(m[1], 10), ap = h >= 12 ? "PM" : "AM";
    return ((h % 12) || 12) + ":" + m[2] + " " + ap;
  }

  function profileValues() {
    var p = (STATE.user && STATE.user.profile) || {};
    return { name: p.full_name || "", date_of_birth: p.birth_date || "", birth_time: p.birth_time || "", birth_place: p.birth_place || "" };
  }

  function lockedBlock(title, message, buttonText, href) {
    var fake = el("div", { cls: "locked-fake", "aria-hidden": "true" });
    for (var i = 0; i < 4; i++) { fake.appendChild(el("span")); }
    return el("div", { cls: "locked-wrap" }, [fake, el("div", { cls: "locked-cover" }, [el("div", null, [
      el("div", { cls: "lock-ico", "aria-hidden": "true", text: "🔒" }),
      el("h4", { text: title }), el("p", { text: message }),
      el("a", { cls: "btn btn-gold btn-sm", href: href || "#subscription", text: buttonText || "Upgrade to Premium" })])])]);
  }

  function reportPage(r) {
    if (!r) { return dashboard(); }
    var a = r.access_now || {};
    view.appendChild(el("div", { cls: "report-head" }, [
      el("div", null, [el("h1", { text: r.name }), el("p", { cls: "muted", text: r.description })]),
      el("span", { cls: "tag " + (r.access === "free" ? "tag-free" : r.access === "premium" ? "tag-premium" : "tag-limited"),
        text: r.access === "free" ? "Free" : r.access === "premium" ? "Premium" : r.access === "preview" ? "Top 3 free" : "Limited" })
    ]));

    if (!a.allowed) {
      var msg = a.reason === "limit_reached"
        ? (r.counter === "kundli" ? "Your free Kundli generation limit is over. Upgrade your plan to continue."
          : r.counter === "matchmaking" ? "Your free matchmaking limit is over. Upgrade your plan to continue."
            : r.period === "life" ? "You have exhausted your " + numberWord(a.limit) + " free report trials. Upgrade your plan to continue generating reports."
              : "You have used today's free reports. Upgrade for unlimited reports.")
        : a.reason === "email_unverified" ? "Please confirm your e-mail address first."
          : "This report is part of Premium. Upgrade to unlock your complete analysis.";
      view.appendChild(el("div", { cls: "panel" }, [lockedBlock(r.name + " is locked", msg,
        a.reason === "email_unverified" ? "Confirm e-mail" : "Upgrade to Premium",
        a.reason === "email_unverified" ? "/login#verify" : "#subscription")]));
      return;
    }

    if (a.limit !== null && a.limit !== undefined && !STATE.summary.premium) {
      view.appendChild(note("info", "Used " + a.used + " of " + a.limit + (r.period === "life" ? " on your account." : " today.")));
    }

    var out = el("div", { id: "report-out" });
    var form = el("form", { cls: "panel", novalidate: true });

    if (r.needs === "kundli") {
      form.appendChild(el("p", { text: "Choose one of your generated Kundlis:" }));
      var select = el("select", { id: "kundli-ref" });
      form.appendChild(el("div", { cls: "field" }, [el("label", { "for": "kundli-ref", text: "Kundli" }), select]));
      api("GET", "/api/reports/history").then(function (h) {
        var kundlis = h.reports.filter(function (x) { return x.report_type === "kundli"; });
        if (!kundlis.length) {
          clear(form).appendChild(note("info", "Generate your Kundli first — then its charts, nakshatras and yogas open here."));
          form.appendChild(el("a", { cls: "btn btn-primary", href: "#kundli", text: "Generate a Kundli" }));
          return;
        }
        kundlis.forEach(function (k) {
          select.appendChild(el("option", { value: k.ref, text: (k.label || "Kundli") + " — " + new Date(k.created_at).toLocaleString() }));
        });
      }).catch(function (err) { form.appendChild(note("bad", err.message)); });
    } else {
      form.appendChild(birthFields("", profileValues(), r.needs === "two_births" ? "First person" : null));
      if (r.needs === "two_births") { form.appendChild(birthFields("partner_", null, "Second person")); }
    }

    var button = el("button", { cls: "btn btn-primary", type: "submit", text: "Generate " + r.name });
    form.appendChild(button);
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var body = { report_id: r.id, idempotency_key: newKey(), input: {} };
      if (r.needs === "kundli") {
        body.kundli_ref = (document.getElementById("kundli-ref") || {}).value;
      } else {
        Array.prototype.forEach.call(form.querySelectorAll("input[name]"), function (input) {
          var v = input.value.trim();
          if (input.type === "date") { v = toDisplayDate(v); }
          if (input.type === "time") { v = toDisplayTime(v); }
          body.input[input.name] = v;
        });
      }
      busy(button, true, r.uses_model ? "Calculating and writing (up to a minute)…" : "Calculating…");
      clear(out);
      api("POST", "/api/reports/generate", body).then(function (res) {
        busy(button, false);
        if (res.summary) { STATE.summary = res.summary; }
        renderResult(out, res.result, res.ref);
        loadState().then(function () { renderNav(); });
      }).catch(function (err) {
        busy(button, false);
        if (err.status === 401) { location.replace("/login?next=" + encodeURIComponent("/app#" + r.id)); return; }
        if (err.status === 402) {
          out.appendChild(lockedBlock("Upgrade to continue", err.message, "See plans"));
        } else {
          out.appendChild(note("bad", err.message));
        }
        loadState();
      });
    });
    view.appendChild(form);
    view.appendChild(out);
  }

  function safeSvg(markup) {
    try {
      var doc = new DOMParser().parseFromString(markup, "image/svg+xml");
      var svg = doc.documentElement;
      if (!svg || svg.nodeName.toLowerCase() !== "svg") { return null; }
      Array.prototype.forEach.call(svg.querySelectorAll("script, foreignObject, iframe, a"), function (n) { n.remove(); });
      Array.prototype.forEach.call(svg.querySelectorAll("*"), function (n) {
        Array.prototype.slice.call(n.attributes).forEach(function (at) {
          if (/^on/i.test(at.name) || /javascript:/i.test(at.value)) { n.removeAttribute(at.name); }
        });
      });
      return document.importNode(svg, true);
    } catch (e) { return null; }
  }

  // A deliberately small Markdown renderer: headings, lists, paragraphs, **bold**. Text only.
  function markdown(text) {
    var box = el("div", { cls: "md" });
    var list = null;
    function inline(parent, line) {
      line.split(/(\*\*[^*]+\*\*)/).forEach(function (part) {
        if (/^\*\*[^*]+\*\*$/.test(part)) { parent.appendChild(el("strong", { text: part.slice(2, -2) })); }
        else if (part) { parent.appendChild(document.createTextNode(part.replace(/[*_`]/g, ""))); }
      });
      return parent;
    }
    String(text || "").replace(/<[^>]*>/g, "").split(/\n/).forEach(function (raw) {
      var line = raw.trim();
      if (!line) { list = null; return; }
      var h = /^(#{1,4})\s+(.*)$/.exec(line);
      if (h) { list = null; box.appendChild(inline(el(h[1].length <= 2 ? "h2" : "h3"), h[2])); return; }
      var li = /^([-*•]|\d+\.)\s+(.*)$/.exec(line);
      if (li) {
        if (!list) { list = el("ul"); box.appendChild(list); }
        list.appendChild(inline(el("li"), li[2]));
        return;
      }
      if (/^-{3,}$/.test(line)) { list = null; box.appendChild(el("hr")); return; }
      list = null;
      box.appendChild(inline(el("p"), line));
    });
    return box;
  }

  function renderBlock(b) {
    var box = el("section", { cls: "block" }, [b.heading ? el("h3", { text: b.heading }) : null]);
    if (b.type === "kv") {
      var t = el("table", { cls: "kv" });
      (b.rows || []).forEach(function (row) { t.appendChild(el("tr", null, [el("th", { text: row[0] }), el("td", { text: row[1] })])); });
      box.appendChild(t);
    } else if (b.type === "table") {
      var tbl = el("table", { cls: "data" });
      tbl.appendChild(el("tr", null, (b.columns || []).map(function (c) { return el("th", { text: c }); })));
      (b.rows || []).forEach(function (row) { tbl.appendChild(el("tr", null, row.map(function (c) { return el("td", { text: c }); }))); });
      box.appendChild(el("div", { cls: "table-wrap" }, [tbl]));
    } else if (b.type === "list") {
      var items = el("div", { cls: "items" });
      (b.items || []).forEach(function (it) { items.appendChild(el("div", { cls: "item" }, [el("strong", { text: it.title }), el("span", { text: it.text })])); });
      box.appendChild(items);
      if (b.locked_count) {
        box.appendChild(lockedBlock(b.locked_count + " more detail" + (b.locked_count === 1 ? "" : "s") + " locked",
          "Free accounts see the first three. Premium shows every detail of your chart.", "Unlock all details"));
      }
    } else if (b.type === "text") {
      box.appendChild(el("p", { text: b.text }));
    } else if (b.type === "markdown") {
      box.appendChild(markdown(b.markdown));
    } else if (b.type === "svg") {
      var svg = safeSvg(b.svg);
      if (svg) { box.appendChild(el("div", { cls: "svg-wrap" }, [svg])); }
    }
    return box;
  }

  function renderResult(target, result, ref) {
    clear(target);
    if (!result) { target.appendChild(note("bad", "The report is empty.")); return; }
    var pdf = el("button", { cls: "btn btn-ghost btn-sm no-print", type: "button", text: "Save as PDF" });
    var panel = el("article", { cls: "panel" }, [
      el("div", { cls: "print-only print-brand" }, [el("strong", { text: "Sanatan Drishti" }), el("span", { text: " · Jyotish, calculated" })]),
      el("div", { cls: "report-head" }, [el("div", null, [el("h2", { text: result.title }), el("p", { cls: "muted", text: result.subtitle || "" })]),
        el("div", { style: "display:flex;gap:.6em;align-items:center;flex-wrap:wrap" }, [
          el("span", { cls: "muted", text: "Basis: " + (result.basis || "calculated") }), pdf])])
    ]);
    pdf.addEventListener("click", function () { printReport(panel); });
    var svgs = (result.blocks || []).filter(function (b) { return b.type === "svg"; });
    var rest = (result.blocks || []).filter(function (b) { return b.type !== "svg"; });
    if (rest.length) { panel.appendChild(renderBlock(rest[0])); }
    if (svgs.length) { panel.appendChild(el("div", { cls: "svg-row" }, svgs.map(renderBlock))); }
    rest.slice(1).forEach(function (b) { panel.appendChild(renderBlock(b)); });
    if (ref) { panel.appendChild(el("p", { cls: "muted no-print", text: "Saved to My Reports." })); }
    var when = result.generated_at ? new Date(result.generated_at) : new Date();
    panel.appendChild(el("p", { cls: "print-only print-foot", text: "Generated " + when.toLocaleString() +
      " · Planetary positions are astronomical calculations (sidereal, Lahiri). Rashi, nakshatra, house, dasha and remedial content are traditional Jyotish conventions, not scientific claims. · " + location.host }));
    target.appendChild(panel);
  }

  // "Save as PDF": the browser's own print-to-PDF, limited to this one report by the print stylesheet.
  function printReport(panel) {
    var title = document.title;
    var h = panel.querySelector("h2");
    document.title = "Sanatan Drishti - " + (h ? h.textContent : "Report");
    panel.classList.add("print-target");
    document.body.classList.add("is-printing");
    function done() {
      panel.classList.remove("print-target");
      document.body.classList.remove("is-printing");
      document.title = title;
      window.removeEventListener("afterprint", done);
    }
    window.addEventListener("afterprint", done);
    window.print();
    setTimeout(function () { if (document.body.classList.contains("is-printing") && !window.matchMedia("print").matches) { done(); } }, 1500);
  }

  function myReports() {
    view.appendChild(el("h1", { text: "My reports" }));
    var list = el("div", { cls: "items" }, [el("div", { cls: "loading" }, [el("span", { cls: "spinner dark" }), "Loading…"])]);
    var out = el("div");
    view.appendChild(list);
    view.appendChild(out);
    api("GET", "/api/reports/history").then(function (h) {
      clear(list);
      if (!h.reports.length) { list.appendChild(note("info", "No reports yet. Your generated reports are saved here.")); return; }
      h.reports.forEach(function (r) {
        var open = el("button", { cls: "btn btn-ghost btn-sm", type: "button", text: "Open" });
        open.addEventListener("click", function () {
          busy(open, true, "Opening…");
          api("GET", "/api/reports/" + encodeURIComponent(r.ref)).then(function (row) {
            busy(open, false);
            renderResult(out, row.result, null);
            out.scrollIntoView({ behavior: "smooth" });
          }).catch(function (err) { busy(open, false); out.appendChild(note("bad", err.message)); });
        });
        list.appendChild(el("div", { cls: "item", style: "display:flex;justify-content:space-between;gap:1em;align-items:center" }, [
          el("div", null, [el("strong", { text: r.name }), el("span", { cls: "muted", text: (r.label || "") + " · " + new Date(r.created_at).toLocaleString() })]),
          open]));
      });
    }).catch(function (err) { clear(list).appendChild(note("bad", err.message)); });
  }

  // ---------------- payments ----------------

  function rupees(paise) { return "₹" + (paise / 100).toLocaleString("en-IN"); }

  function loadCheckout() {
    return new Promise(function (resolve, reject) {
      if (window.Razorpay) { resolve(); return; }
      var s = document.createElement("script");
      s.src = "https://checkout.razorpay.com/v1/checkout.js";
      s.onload = function () { resolve(); };
      s.onerror = function () { reject(new Error("The payment window could not load. Check your connection and try again.")); };
      document.head.appendChild(s);
    });
  }

  function showPaid(target, res) {
    clear(target).appendChild(el("div", { cls: "success-burst panel" }, [el("div", { cls: "tick", text: "✓" }),
      el("h2", { text: "Payment successful — Premium is active" }),
      el("p", { text: res.premium_until ? "Active until " + new Date(res.premium_until).toLocaleDateString() + "." : "" }),
      el("a", { cls: "btn btn-primary", href: "#dashboard", text: "Go to your dashboard" })]));
    loadState();
  }

  function poll(orderId, target, until) {
    var started = Date.now();
    function tick() {
      api("GET", "/api/payments/status/" + encodeURIComponent(orderId)).then(function (res) {
        if (res.status === "paid") { showPaid(target, res); return; }
        if (res.status === "pending" && !target.querySelector(".pending-note")) {
          target.appendChild(el("p", { cls: "muted pending-note", text: "Payment started — waiting for the bank to confirm it…" }));
        }
        if (res.status === "failed") {
          clear(target).appendChild(note("bad", "The payment failed" + (res.reason ? ": " + res.reason : "") + ". Nothing was charged for Premium; you can try again."));
          var help = payHelp(orderId);
          if (help) { target.appendChild(help); }
          return;
        }
        if (Date.now() - started < (until || 15 * 60 * 1000)) { setTimeout(tick, 4000); }
        else {
          target.appendChild(note("warn", "Still waiting for the payment. If you paid, refresh this page in a minute."));
          var help = payHelp(orderId);
          if (help) { target.appendChild(help); }
        }
      }).catch(function () { setTimeout(tick, 6000); });
    }
    tick();
  }

  // UPI in Razorpay Checkout. Live: NPCI retired UPI Collect (typing a UPI ID) on 28 Feb 2026,
  // so the Collect flow is hidden and Razorpay shows a QR on a computer and the UPI apps on a
  // phone. Test: Razorpay's simulator only accepts its test UPI IDs (success@razorpay,
  // failure@razorpay), which need the UPI ID box, so it stays visible.
  function upiConfig() {
    if (STATE.payment_mode === "test") { return undefined; }
    return { display: { hide: [{ method: "upi", flows: ["collect"] }] } };
  }

  function testModeHelp() {
    return el("div", { cls: "note note-warn test-help" }, [
      el("strong", { text: "Test mode: use Razorpay's test details, not a real UPI ID or app." }),
      el("ol", null, [
        el("li", { text: "Click Pay, then choose UPI in the Razorpay window." }),
        el("li", null, ["Enter the UPI ID ", el("code", { text: "success@razorpay" }), " and pay. That simulates a successful payment."]),
        el("li", null, ["To check the failure path, use ", el("code", { text: "failure@razorpay" }), " instead."])
      ]),
      el("p", { cls: "muted", text: "Real UPI apps (Paytm, PhonePe, Google Pay) and real UPI IDs are rejected in test mode " +
        "(\"invalid UPI ID\"): no real money can move until the site is switched to live keys." })
    ]);
  }

  // "Need help?" with a WhatsApp link (web/whatsapp.js), shown after a failed or stuck
  // payment. The message names the order so support can look it up; nothing personal.
  function payHelp(orderId) {
    var wa = window.SDWhatsApp;
    if (!wa || !wa.link) { return null; }
    var text = "Namaste Sanatan Drishti, I need help with a payment" + (orderId ? " (order " + orderId + ")" : "") + ".";
    return el("p", { cls: "sd-wa-help" }, ["Need help with this payment? ",
      el("a", { href: wa.link(text), target: "_blank", rel: "noopener", text: "Chat with us on WhatsApp" }), "."]);
  }

  function payWithCheckout(plan, target, button) {
    busy(button, true, "Opening the payment window…");
    api("POST", "/api/payments/create-order", { plan_id: plan.id }).then(function (order) {
      return loadCheckout().then(function () {
        busy(button, false);
        var rzp = new window.Razorpay({
          key: order.key_id, order_id: order.order_id, amount: order.amount, currency: order.currency,
          name: "Sanatan Drishti", description: plan.name, prefill: { email: (STATE.user && STATE.user.email) || "" },
          theme: { color: "#4a0f1f" },
          config: upiConfig(),
          handler: function (proof) {
            clear(target).appendChild(el("div", { cls: "loading" }, [el("span", { cls: "spinner dark" }), "Verifying the payment with Razorpay…"]));
            api("POST", "/api/payments/verify", proof).then(function (res) {
              if (res.status === "paid") { showPaid(target, res); } else { poll(order.order_id, target, 5 * 60 * 1000); }
            }).catch(function (err) { clear(target).appendChild(note("bad", err.message)); });
          },
          modal: { ondismiss: function () { target.appendChild(note("info", "Payment window closed. Nothing was charged. You can try again any time.")); } }
        });
        rzp.on("payment.failed", function (resp) {
          var why = resp && resp.error && resp.error.description;
          clear(target).appendChild(note("bad", "Payment failed" + (why ? ": " + why : "") +
            ". Premium was not activated and nothing was charged. You can try again."));
          if (STATE.payment_mode === "test") { target.appendChild(testModeHelp()); }
          var help = payHelp(order.order_id);
          if (help) { target.appendChild(help); }
        });
        rzp.open();
      });
    }).catch(function (err) { busy(button, false); target.appendChild(note("bad", err.message)); });
  }

  function payWithQr(plan, target, button) {
    busy(button, true, "Creating a UPI QR…");
    api("POST", "/api/payments/create-qr", { plan_id: plan.id }).then(function (qr) {
      busy(button, false);
      clear(target).appendChild(el("div", { cls: "panel qr-box" }, [
        el("h3", { text: "Scan with any UPI app" }),
        el("img", { src: qr.image_url, alt: "Razorpay UPI QR code for " + rupees(qr.amount) }),
        el("p", { text: rupees(qr.amount) + " · " + plan.name + " · valid for 15 minutes" }),
        el("p", null, [el("a", { href: qr.image_url, target: "_blank", rel: "noopener", text: "Open the QR in a new tab" })]),
        el("div", { cls: "loading" }, [el("span", { cls: "spinner dark" }), "Waiting for your payment…"])
      ]));
      poll(qr.order_id, target);
    }).catch(function (err) { busy(button, false); target.appendChild(note("bad", err.message)); });
  }

  // ---------------- Astronomy: the live sky from the engine ----------------
  function astronomyPage() {
    view.appendChild(el("div", { cls: "page-head" }, [el("p", { cls: "eyebrow", text: "Astronomy" }),
      el("h1", { text: "Sky and planetary motion" }),
      el("p", { cls: "muted", text: "Where the nine grahas are right now, calculated by the Sanatan Drishti engine (sidereal, Lahiri ayanamsa): sign, degree, nakshatra, speed and direction." })]));
    var box = el("div", { cls: "panel" }, [el("div", { cls: "loading" }, [el("span", { cls: "spinner dark" }), "Calculating the sky…"])]);
    view.appendChild(box);
    api("GET", "/api/public/sky").then(function (sky) {
      clear(box);
      var retro = (sky.retrograde_now || []).length ? sky.retrograde_now.join(", ") : "none";
      box.appendChild(el("div", { cls: "chips" }, [
        chip("Computed", new Date(sky.computed_at).toLocaleString()),
        chip("Lagna at " + ((sky.observer && sky.observer.name) || "Ujjain"), sky.lagna ? sky.lagna.sign + " " + sky.lagna.dms : "–"),
        chip("Ayanamsa (Lahiri)", sky.ayanamsa ? sky.ayanamsa.dms : "–"),
        chip("Retrograde now", retro)]));
      var rows = sky.planets.map(function (p) {
        var speed = Number(p.daily_motion);
        return el("tr", null, [el("td", { cls: "graha", text: p.name }), el("td", { text: p.sign }),
          el("td", { cls: "num", text: p.dms }), el("td", { text: p.nakshatra + " · pada " + p.pada }),
          el("td", { cls: "num", text: (isFinite(speed) ? speed.toFixed(3) : "–") + "°/day" }),
          el("td", { text: p.retrograde ? "Retrograde ℞" : "Direct" })]);
      });
      box.appendChild(el("div", { cls: "table-wrap" }, [el("table", { cls: "data" }, [
        el("thead", null, [el("tr", null, ["Graha", "Sign", "Degree", "Nakshatra", "Speed", "Motion"].map(function (h) {
          return el("th", { scope: "col", text: h }); }))]),
        el("tbody", null, rows)])]));
      var pan = sky.panchang || {};
      box.appendChild(el("p", { cls: "muted", text: "Panchang at this moment: " + [pan.paksha && pan.tithi ? pan.paksha + " " + pan.tithi : null,
        pan.nakshatra ? "Moon in " + pan.nakshatra : null, pan.yoga ? pan.yoga + " yoga" : null, pan.karana ? pan.karana + " karana" : null]
        .filter(Boolean).join(" · ") + "." }));
      box.appendChild(el("p", { cls: "muted small", text: "Method: " + ((sky.method && sky.method.ephemeris) || "astronomical ephemeris") + "; Rahu and Ketu are the mean lunar nodes." }));
    }).catch(function (err) { clear(box).appendChild(note("bad", err.message)); });
  }

  function chip(label, value) { return el("span", { cls: "chip" }, [el("small", { text: label }), el("b", { text: value })]); }

  // ---------------- Muhurta and daily timings ----------------
  function timingsPage() {
    view.appendChild(el("div", { cls: "page-head" }, [el("p", { cls: "eyebrow", text: "Panchang and Calendar" }),
      el("h1", { text: "Muhurta and daily timings" }),
      el("p", { cls: "muted", text: "Sunrise and sunset, Rahu Kaal, Yamaganda, Gulika, Abhijit and Brahma muhurta, Choghadiya and Hora, for the current Vedic day." })]));
    var where = el("div", { cls: "row-actions" });
    var useHere = el("button", { cls: "btn btn-ghost btn-sm", type: "button", text: "Use my location" });
    where.appendChild(useHere);
    where.appendChild(el("span", { cls: "muted small", id: "timing-where", text: "Showing Ujjain (the classical reference) until you choose your location." }));
    view.appendChild(where);
    var box = el("div", { cls: "panel" });
    view.appendChild(box);
    function load(lat, lon) {
      clear(box).appendChild(el("div", { cls: "loading" }, [el("span", { cls: "spinner dark" }), "Calculating timings…"]));
      var q = lat === undefined ? "" : "?lat=" + lat.toFixed(3) + "&lon=" + lon.toFixed(3);
      api("GET", "/api/public/panchang" + q).then(function (p) {
        clear(box);
        function t(iso) { return String(iso || "").slice(11, 16); }
        function span(x) { return x ? t(x.start) + "–" + t(x.end) : "–"; }
        box.appendChild(el("div", { cls: "chips" }, [chip("Vedic day", p.date + " · " + p.vara + " (" + p.vara_lord + ")"),
          chip("Sunrise", t(p.sunrise)), chip("Sunset", t(p.sunset)), chip("Time zone", p.time_zone)]));
        var rows = [["Rahu Kaal", span(p.rahu_kaal), "avoid starting new work"], ["Yamaganda", span(p.yamaganda), "avoid"],
          ["Gulika Kaal", span(p.gulika_kaal), "avoid"], ["Abhijit muhurta", span(p.abhijit_muhurta), (p.abhijit_muhurta && p.abhijit_muhurta.note) || "auspicious"],
          ["Brahma muhurta", span(p.brahma_muhurta), "before sunrise: study, meditation"]];
        box.appendChild(el("h3", { text: "Muhurta" }));
        box.appendChild(el("table", { cls: "data" }, [el("tbody", null, rows.map(function (r) {
          return el("tr", null, [el("td", { cls: "graha", text: r[0] }), el("td", { cls: "num", text: r[1] }), el("td", { cls: "muted", text: r[2] })]); }))]));
        if ((p.good_windows || []).length) {
          box.appendChild(el("p", null, [el("strong", { text: "Good windows today: " }),
            p.good_windows.map(function (w) { return t(w.start) + "–" + t(w.end) + " (" + w.source + ")"; }).join(", ")]));
        }
        var ch = (p.choghadiya && p.choghadiya.day) || [];
        if (ch.length) {
          box.appendChild(el("h3", { text: "Day Choghadiya" }));
          box.appendChild(el("div", { cls: "chips" }, ch.map(function (c) {
            return el("span", { cls: "chip " + (c.nature === "best" || c.nature === "good" ? "chip-good" : c.nature === "inauspicious" ? "chip-bad" : "") },
              [el("small", { text: t(c.start) + "–" + t(c.end) }), el("b", { text: c.name })]); })));
        }
        if ((p.hora || []).length) {
          box.appendChild(el("h3", { text: "Hora (planetary hours)" }));
          box.appendChild(el("div", { cls: "chips" }, p.hora.slice(0, 12).map(function (h) {
            return el("span", { cls: "chip" }, [el("small", { text: t(h.start) + "–" + t(h.end) }), el("b", { text: h.lord })]); })));
        }
      }).catch(function (err) { clear(box).appendChild(note("bad", err.message)); });
    }
    useHere.addEventListener("click", function () {
      if (!navigator.geolocation) { document.getElementById("timing-where").textContent = "Location is not available in this browser."; return; }
      busy(useHere, true, "Locating…");
      navigator.geolocation.getCurrentPosition(function (pos) {
        busy(useHere, false);
        document.getElementById("timing-where").textContent = "Showing your location (" + pos.coords.latitude.toFixed(2) + ", " + pos.coords.longitude.toFixed(2) + ").";
        load(pos.coords.latitude, pos.coords.longitude);
      }, function () {
        busy(useHere, false);
        document.getElementById("timing-where").textContent = "Location was not shared, so Ujjain is shown.";
      }, { timeout: 10000, maximumAge: 600000 });
    });
    load();
  }

  // ---------------- modules in development ----------------
  function devPage(item) {
    var info = (STATE.dev_pages || {})[item.id] || { title: item.label, plan: [], now: "" };
    view.appendChild(el("div", { cls: "page-head" }, [el("p", { cls: "eyebrow", text: item.group || "" }),
      el("h1", { text: info.title }), el("span", { cls: "status-dev", text: "In development" })]));
    view.appendChild(el("div", { cls: "panel" }, [
      el("p", { text: "This module is being built and is not available yet. Nothing on this page is a working tool." }),
      info.plan.length ? el("h3", { text: "What it will include" }) : null,
      info.plan.length ? el("ul", null, info.plan.map(function (x) { return el("li", { text: x }); })) : null,
      info.now ? el("p", { cls: "muted", text: info.now }) : null]));
  }

  // ---------------- AI Astrologer ----------------
  // The conversation lives in this page's memory only (the server stores no message text).
  var AST = { turns: [], kundli: "", lang: "en", allowance: null, sending: false };
  var AST_LANGS = [["en", "English"], ["hi", "हिन्दी"], ["mr", "मराठी"], ["gu", "ગુજરાતી"], ["bn", "বাংলা"],
    ["ta", "தமிழ்"], ["te", "తెలుగు"], ["kn", "ಕನ್ನಡ"], ["ml", "മലയാളം"], ["or", "ଓଡ଼ିଆ"]];
  var AST_STARTERS = ["What does my current dasha mean for my career?", "Which planets are strongest in my chart?",
    "Is this a good month to start something new?", "Explain my Moon nakshatra in simple words."];

  // A small, safe renderer for the model's text: paragraphs, "- " / "1. " lists and **bold**.
  // Everything goes in as text nodes; no HTML from the model is ever parsed.
  function richText(text) {
    var box = el("div", { cls: "ast-rich" });
    var list = null;
    function inline(parent, line) {
      line.split(/(\*\*[^*]+\*\*)/g).forEach(function (part) {
        if (/^\*\*[^*]+\*\*$/.test(part)) { parent.appendChild(el("strong", { text: part.slice(2, -2) })); }
        else if (part) { parent.appendChild(document.createTextNode(part.replace(/^#+\s*/, ""))); }
      });
    }
    String(text || "").split(/\n/).forEach(function (raw) {
      var line = raw.trim();
      var item = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
      if (item) {
        if (!list) { list = el(/^\d/.test(line) ? "ol" : "ul"); box.appendChild(list); }
        var li = el("li"); inline(li, item[1]); list.appendChild(li); return;
      }
      list = null;
      if (!line) { return; }
      var p = el(/^#+\s/.test(line) ? "h4" : "p"); inline(p, line); box.appendChild(p);
    });
    return box;
  }

  function astCredits(a) {
    if (!a) { return el("span", { cls: "ast-credits", text: "…" }); }
    if (a.premium) {
      return el("span", { cls: "ast-credits ast-credits-premium" }, [el("b", { text: "Premium" }),
        " · " + a.remaining + " of " + a.limit + " answers left today"]);
    }
    return el("span", { cls: "ast-credits" + (a.remaining === 0 ? " ast-credits-out" : "") }, [
      el("b", { text: String(a.remaining) }), " of " + a.limit + " free answers left"]);
  }

  function astBubble(role, content, extraCls) {
    var mine = role === "user";
    return el("div", { cls: "ast-row " + (mine ? "ast-row-user" : "ast-row-ai") + (extraCls ? " " + extraCls : "") }, [
      mine ? null : el("div", { cls: "ast-avatar", "aria-hidden": "true", text: "ॐ" }),
      el("div", { cls: "ast-bubble " + (mine ? "ast-bubble-user" : "ast-bubble-ai") }, [
        el("span", { cls: "sr-only", text: mine ? "You said: " : "AI Astrologer: " }),
        mine ? el("p", { text: content }) : (typeof content === "string" ? richText(content) : content)])
    ]);
  }

  function astUpgrade(a) {
    return el("div", { cls: "ast-upgrade" }, [
      el("div", { cls: "ast-upgrade-ico", "aria-hidden": "true", text: "✦" }),
      el("div", null, [
        el("h3", { text: a && a.premium ? "Today's answers are used" : "Your free answers are used" }),
        el("p", { text: a && a.premium ? "Your Premium answers renew tomorrow (India time)."
          : "You have used all " + ((a && a.limit) || 10) + " free AI Astrologer responses. Upgrade your plan to continue your conversation." })]),
      a && a.premium ? null : el("a", { cls: "btn btn-gold", href: "#subscription", text: "Upgrade plan" })
    ]);
  }

  function astrologerPage() {
    var s = STATE.summary || {};
    AST.allowance = AST.allowance || s.ai_chat || null;

    var credits = el("div", { cls: "ast-credits-slot" }, [astCredits(AST.allowance)]);
    view.appendChild(el("section", { cls: "ast-hero" }, [
      el("div", { cls: "ast-hero-mark", "aria-hidden": "true", text: "ॐ" }),
      el("div", { cls: "ast-hero-text" }, [
        el("p", { cls: "ast-eyebrow", text: "Sanatan Drishti" }),
        el("h1", { cls: "ast-title", text: "AI Astrologer" }),
        el("p", { cls: "ast-sub", text: "Ask about your chart, dasha, transits or an auspicious time. Answers are grounded in your calculated chart and classical Jyotish references." })]),
      credits
    ]));

    if (s.verified === false) {
      view.appendChild(note("warn", "Please confirm your e-mail address to talk to the AI Astrologer."));
      return;
    }

    var kundliSel = el("select", { id: "ast-kundli" }, [el("option", { value: "", text: "General questions (no chart)" })]);
    var langSel = el("select", { id: "ast-lang" }, AST_LANGS.map(function (l) {
      return el("option", { value: l[0], text: l[1] });
    }));
    langSel.value = AST.lang;
    kundliSel.addEventListener("change", function () { AST.kundli = kundliSel.value; });
    langSel.addEventListener("change", function () { AST.lang = langSel.value; });
    api("GET", "/api/reports/history").then(function (h) {
      h.reports.filter(function (x) { return x.report_type === "kundli"; }).forEach(function (k) {
        kundliSel.appendChild(el("option", { value: k.ref, text: "My chart: " + (k.label || "Kundli") }));
      });
      if (AST.kundli) { kundliSel.value = AST.kundli; }
      else if (kundliSel.options.length > 1) { kundliSel.selectedIndex = 1; AST.kundli = kundliSel.value; }
    }).catch(function () { /* the chat works without a chart */ });

    var log = el("div", { cls: "ast-log", id: "ast-log", role: "log", "aria-live": "polite", "aria-label": "Conversation" });
    var shell = el("section", { cls: "ast-shell" }, [
      el("div", { cls: "ast-context" }, [
        el("label", { "for": "ast-kundli", text: "Answer for" }), kundliSel,
        el("label", { "for": "ast-lang", text: "Language" }), langSel]),
      log
    ]);
    view.appendChild(shell);

    function scrollDown() { log.scrollTop = log.scrollHeight; }

    log.appendChild(astBubble("assistant", "Namaste. I am your AI Astrologer. Choose your chart above and ask me anything about it: your dasha, a planet's placement, or a good time for something important."));
    AST.turns.forEach(function (t) { log.appendChild(astBubble(t.role, t.content)); });

    var starters = el("div", { cls: "ast-starters" }, AST_STARTERS.map(function (q) {
      var b = el("button", { type: "button", cls: "ast-chip", text: q });
      b.addEventListener("click", function () { input.value = q; send(); });
      return b;
    }));
    if (!AST.turns.length) { log.appendChild(starters); }

    var input = el("textarea", { id: "ast-input", rows: "1", maxlength: "2000", placeholder: "Ask the AI Astrologer…", "aria-label": "Your question" });
    var sendBtn = el("button", { type: "submit", cls: "ast-send", "aria-label": "Send" }, [el("span", { "aria-hidden": "true", text: "➤" })]);
    var error = el("div", { cls: "ast-error", role: "alert", hidden: "hidden" });
    var composer = el("form", { cls: "ast-composer" }, [input, sendBtn]);
    var footer = el("div", { cls: "ast-foot" }, [error, composer,
      el("p", { cls: "ast-fine", text: "Traditional Jyotish interpretation, for reflection. Your messages are not stored." })]);
    shell.appendChild(footer);

    function exhausted() {
      return AST.allowance && AST.allowance.remaining === 0;
    }
    function renderFooter() {
      if (exhausted()) { clear(footer).appendChild(astUpgrade(AST.allowance)); }
    }
    function setCredits(a) {
      if (a) { AST.allowance = a; if (STATE.summary) { STATE.summary.ai_chat = a; } }
      clear(credits).appendChild(astCredits(AST.allowance));
    }

    input.addEventListener("input", function () {
      input.style.height = "auto";
      input.style.height = Math.min(input.scrollHeight, 160) + "px";
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
    });
    composer.addEventListener("submit", function (e) { e.preventDefault(); send(); });

    function send() {
      var text = input.value.trim();
      if (!text || AST.sending || exhausted()) { return; }
      AST.sending = true;
      error.hidden = true;
      if (starters.parentNode) { starters.parentNode.removeChild(starters); }
      var history = AST.turns.slice(-20);
      AST.turns.push({ role: "user", content: text });
      log.appendChild(astBubble("user", text));
      input.value = ""; input.style.height = "auto";
      var typing = astBubble("assistant", el("div", { cls: "ast-typing", "aria-label": "The AI Astrologer is writing" },
        [el("span"), el("span"), el("span")]), "ast-row-typing");
      log.appendChild(typing);
      scrollDown();
      sendBtn.disabled = true;
      var slow = setTimeout(function () {
        if (typing.parentNode) {
          typing.querySelector(".ast-bubble").appendChild(el("p", { cls: "ast-slow",
            text: "Reading your chart… the AI service is busy, so this is taking a little longer." }));
          scrollDown();
        }
      }, 9000);
      api("POST", "/api/astrologer/ask", { message: text, history: history, language: AST.lang,
        kundli_ref: AST.kundli || null, idempotency_key: newKey() }).then(function (res) {
        typing.parentNode && typing.parentNode.removeChild(typing);
        AST.turns.push({ role: "assistant", content: res.reply });
        log.appendChild(astBubble("assistant", res.reply));
        setCredits(res.allowance);
      }).catch(function (err) {
        typing.parentNode && typing.parentNode.removeChild(typing);
        AST.turns.pop();                                   // not answered: not part of the conversation
        var asked = log.querySelectorAll(".ast-row-user");
        if (asked.length) { asked[asked.length - 1].classList.add("ast-row-failed"); }
        if (err.reason === "limit_reached") {
          setCredits({ premium: !!(AST.allowance && AST.allowance.premium), used: AST.allowance ? AST.allowance.limit : 10,
            limit: AST.allowance ? AST.allowance.limit : 10, remaining: 0 });
        } else {
          clear(error).appendChild(document.createTextNode(err.message + " "));
          var retry = el("button", { type: "button", cls: "ast-retry", text: "Try again" });
          retry.addEventListener("click", function () {
            var failed = log.querySelector(".ast-row-failed");
            if (failed) { failed.parentNode.removeChild(failed); }
            input.value = text; send();
          });
          error.appendChild(retry);
          error.hidden = false;
        }
      }).then(function () {
        clearTimeout(slow);
        AST.sending = false;
        sendBtn.disabled = false;
        renderFooter();
        scrollDown();
      });
    }

    renderFooter();
    api("GET", "/api/astrologer/allowance").then(function (r) { setCredits(r.allowance); renderFooter(); }).catch(function () {});
    setTimeout(scrollDown, 0);
  }

  function subscriptionPage() {
    var s = STATE.summary;
    view.appendChild(el("h1", { text: "Subscription and payments" }));
    view.appendChild(el("div", { cls: "panel" }, [
      el("p", null, ["Your plan: ", el("strong", { text: s.premium ? "Premium" : "Free" }),
        s.premium ? " — active until " + new Date(s.premium_until).toLocaleDateString() : ""]),
      STATE.payment_mode === "test" ? testModeHelp() : null
    ]));
    var target = el("div", { id: "pay-out" });
    if (!STATE.payments_enabled) {
      view.appendChild(note("warn", "Payments are not available right now."));
    } else {
      view.appendChild(el("div", { cls: "plans" }, STATE.plans.map(function (plan, i) {
        var checkout = el("button", { cls: "btn btn-primary", type: "button", text: s.premium ? "Extend — pay " + rupees(plan.amount_paise) : "Pay " + rupees(plan.amount_paise) });
        var qr = el("button", { cls: "btn btn-ghost", type: "button", text: "Pay by UPI QR" });
        checkout.addEventListener("click", function () { payWithCheckout(plan, target, checkout); });
        qr.addEventListener("click", function () { payWithQr(plan, target, qr); });
        return el("div", { cls: "plan" + (i === 0 ? " best" : "") }, [
          el("h3", { text: plan.name }), el("div", { cls: "price", text: rupees(plan.amount_paise) }),
          el("p", { cls: "muted", text: (plan.months ? (plan.months === 12 ? "1 year" : plan.months + (plan.months === 1 ? " month" : " months")) : plan.days + " days") + " of Premium: every report and every chart detail, unlimited Kundli and matchmaking." }),
          el("div", { style: "display:flex;gap:.6em;flex-wrap:wrap" }, [checkout, qr]),
          el("p", { cls: "muted", text: "UPI ID, UPI QR, cards and netbanking through Razorpay." })]);
      })));
    }
    view.appendChild(target);
    view.appendChild(el("h2", { text: "Payment history", style: "margin-top:1.4em" }));
    var hist = el("div", { cls: "panel" }, [el("div", { cls: "loading" }, [el("span", { cls: "spinner dark" }), "Loading…"])]);
    view.appendChild(hist);
    api("GET", "/api/payments/history").then(function (h) {
      clear(hist);
      if (!h.payments.length) { hist.appendChild(el("p", { cls: "muted", text: "No payments yet." })); return; }
      var t = el("table", { cls: "data" }, [el("tr", null, ["Date", "Plan", "Amount", "Status", "Valid until", ""].map(function (c) { return el("th", { text: c }); }))]);
      h.payments.forEach(function (p) {
        var rc = null;
        if (p.status === "paid") {
          rc = el("button", { cls: "btn btn-ghost btn-sm", type: "button", text: "Receipt" });
          rc.addEventListener("click", function () { showReceipt(p.order_id, rc); });
        }
        t.appendChild(el("tr", null, [el("td", { text: new Date(p.created_at).toLocaleString() }), el("td", { text: p.plan_id }),
          el("td", { text: "₹" + p.amount_inr }), el("td", null, [el("span", { cls: "status-pill st-" + p.status,
            text: p.status === "created" ? "pending" : p.status })]),
          el("td", { text: p.ends_at ? new Date(p.ends_at).toLocaleDateString() : "—" }), el("td", null, [rc])]));
      });
      hist.appendChild(el("div", { cls: "table-wrap" }, [t]));
    }).catch(function (err) { clear(hist).appendChild(note("bad", err.message)); });
  }

  // A printable payment receipt, built from the server's verified record.
  function showReceipt(orderId, button) {
    busy(button, true, "Opening…");
    api("GET", "/api/payments/receipt/" + encodeURIComponent(orderId)).then(function (r) {
      busy(button, false);
      clear(view);
      var d = function (x) { return x ? new Date(x).toLocaleDateString() : "—"; };
      var printBtn = el("button", { cls: "btn btn-primary", type: "button", text: "Print / Save as PDF" });
      printBtn.addEventListener("click", function () {
        var art = document.getElementById("receipt");
        art.classList.add("print-target"); document.body.classList.add("is-printing");
        var done = function () { art.classList.remove("print-target"); document.body.classList.remove("is-printing");
          window.removeEventListener("afterprint", done); };
        window.addEventListener("afterprint", done);
        window.print();
        setTimeout(done, 1500);
      });
      view.appendChild(el("article", { cls: "panel receipt", id: "receipt" }, [
        el("div", { cls: "report-head" }, [el("div", null, [el("h1", { text: r.kind }),
          el("p", { cls: "muted", text: r.seller + (r.mode === "test" ? " · TEST MODE — no real money moved" : "") })]),
          el("span", { cls: "status-pill st-paid", text: "Paid" })]),
        el("table", { cls: "kv" }, [["Receipt number", r.receipt_number], ["Razorpay payment ID", r.payment_id || "—"],
          ["Paid on", d(r.paid_at)], ["Plan", r.plan_name], ["Period", d(r.starts_at) + " to " + d(r.ends_at)],
          ["Amount", "₹" + Number(r.amount_inr).toLocaleString("en-IN", { minimumFractionDigits: 2 }) + " " + r.currency],
          ["Method", r.method || "—"], ["Account", (STATE.user && STATE.user.email) || ""]].map(function (row) {
          return el("tr", null, [el("th", { text: row[0] }), el("td", { text: String(row[1]) })]); })),
        el("p", { cls: "muted small", text: "A payment receipt, not a GST tax invoice." }),
        el("div", { cls: "row-actions no-print" }, [printBtn, el("a", { cls: "btn btn-ghost", href: "#subscription", text: "Back to payments" })])]));
    }).catch(function (err) { busy(button, false); view.appendChild(note("bad", err.message)); });
  }

  // ---------------- profile ----------------

  function profilePage() {
    view.appendChild(el("h1", { text: "My profile" }));
    var p = (STATE.user && STATE.user.profile) || {};
    var form = el("form", { cls: "panel", novalidate: true }, [
      el("p", null, ["Signed in as ", el("strong", { text: STATE.user.email || "" }),
        STATE.user.email_verified ? " · e-mail confirmed" : " · e-mail not confirmed yet"]),
      el("h3", { text: "Your birth details (used to fill the report forms)" }),
      el("div", { cls: "grid2" }, [
        el("div", { cls: "field" }, [el("label", { "for": "p-name", text: "Name" }), el("input", { id: "p-name", value: p.full_name || "" })]),
        el("div", { cls: "field" }, [el("label", { "for": "p-date", text: "Date of birth" }), el("input", { id: "p-date", type: "date", value: /^\d{4}-/.test(p.birth_date || "") ? p.birth_date : "" })]),
        el("div", { cls: "field" }, [el("label", { "for": "p-time", text: "Time of birth" }), el("input", { id: "p-time", type: "time", value: /^\d{2}:\d{2}$/.test(p.birth_time || "") ? p.birth_time : "" })]),
        el("div", { cls: "field" }, [el("label", { "for": "p-place", text: "Place of birth" }), el("input", { id: "p-place", value: p.birth_place || "" })])
      ])
    ]);
    var save = el("button", { cls: "btn btn-primary", type: "submit", text: "Save" });
    var msg = el("div");
    form.appendChild(save);
    form.appendChild(msg);
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      busy(save, true, "Saving…");
      var date = document.getElementById("p-date").value, time = document.getElementById("p-time").value;
      api("POST", "/api/account/profile", { full_name: document.getElementById("p-name").value.trim(),
        birth_date: date, birth_time: time, birth_place: document.getElementById("p-place").value.trim(), language: "en" })
        .then(function () { busy(save, false); clear(msg).appendChild(note("ok", "Saved.")); return loadState(); })
        .catch(function (err) { busy(save, false); clear(msg).appendChild(note("bad", err.message)); });
    });
    view.appendChild(form);

    var pw = el("form", { cls: "panel", novalidate: true }, [el("h3", { text: "Change password" }),
      el("div", { cls: "grid2" }, [
        el("div", { cls: "field" }, [el("label", { "for": "pw-old", text: "Current password" }), el("input", { id: "pw-old", type: "password", autocomplete: "current-password" })]),
        el("div", { cls: "field" }, [el("label", { "for": "pw-new", text: "New password" }), el("input", { id: "pw-new", type: "password", autocomplete: "new-password" })])])]);
    var change = el("button", { cls: "btn btn-ghost", type: "submit", text: "Change password" });
    var pwmsg = el("div");
    pw.appendChild(change);
    pw.appendChild(pwmsg);
    pw.addEventListener("submit", function (e) {
      e.preventDefault();
      busy(change, true, "Saving…");
      api("POST", "/api/auth/password/change", { current_password: document.getElementById("pw-old").value,
        new_password: document.getElementById("pw-new").value })
        .then(function () { busy(change, false); clear(pwmsg).appendChild(note("ok", "Password changed. Other devices were signed out.")); })
        .catch(function (err) { busy(change, false); clear(pwmsg).appendChild(note("bad", err.message)); });
    });
    view.appendChild(pw);
  }

  // ------------------------------------------------------------------
  // Start
  // ------------------------------------------------------------------

  function startApp() {
    view = document.getElementById("view");
    var toggle = document.getElementById("nav-toggle");
    toggle.addEventListener("click", function () {
      var nav = document.getElementById("side-nav");
      var open = !nav.classList.contains("open");
      nav.classList.toggle("open", open);
      document.getElementById("nav-scrim").hidden = !open;
      toggle.setAttribute("aria-expanded", String(open));
      if (open) { var first = nav.querySelector("a,button"); if (first) { first.focus(); } }
    });
    document.getElementById("nav-scrim").addEventListener("click", closeDrawer);
    setupTopbar();
    window.addEventListener("hashchange", route);
    loadState().then(function (s) { if (s) { route(); } }).catch(function (err) {
      clear(view).appendChild(note("bad", err.message || "The dashboard could not load. Please refresh."));
    });
  }

  if (document.getElementById("form-in")) { loginPage(); }
  if (document.getElementById("side-nav")) { startApp(); }
}());
