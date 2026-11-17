/* Sanatan Drishti - sign in with an e-mail code (login and account pages).

   The code is checked by the server, which then sets a session cookie that this
   script cannot read (HttpOnly). Nothing here stores a token, a code or an
   address in the browser. All messages are written with textContent, never as
   markup, so nothing the server or the visitor typed can inject HTML.
*/
(function (global) {
  "use strict";

  var doc = global.document;

  function $(id) { return doc.getElementById(id); }

  function say(element, kind, text) {
    if (!element) return;
    element.className = "status " + (kind || "info");
    element.textContent = text;
  }

  function post(url, body) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    }).then(function (reply) {
      return reply.json().catch(function () { return {}; }).then(function (data) {
        if (reply.ok) return data;
        var detail = data && typeof data.detail === "string" ? data.detail : "";
        var error = new Error(detail || "Something went wrong. Please try again.");
        error.status = reply.status;
        throw error;
      });
    });
  }

  function me() {
    return fetch("/api/auth/me", { credentials: "same-origin", cache: "no-store" })
      .then(function (reply) { return reply.json(); })
      .catch(function () { return { authenticated: false }; });
  }

  // Only a path on this site: never an address that would send the visitor elsewhere.
  function safeNext(fallback) {
    var raw = "";
    try { raw = new global.URLSearchParams(global.location.search).get("next") || ""; } catch (e) { raw = ""; }
    return /^\/[A-Za-z0-9\/_\-.]*(\?[A-Za-z0-9=&_\-.]*)?$/.test(raw) && raw.indexOf("//") !== 0 ? raw : fallback;
  }

  /* ------------------------------ login page ------------------------------ */

  function loginPage() {
    var emailForm = $("email-form"), codeForm = $("code-form");
    var emailBox = $("email"), codeBox = $("code");
    var emailStatus = $("email-status"), codeStatus = $("code-status");
    var resendButton = $("resend-btn"), shown = $("sent-to");
    var resendSeconds = 60, timer = null, address = "";

    function showStep(step) {
      emailForm.parentNode.style.display = step === "email" ? "" : "none";
      codeForm.parentNode.style.display = step === "code" ? "" : "none";
      if (step === "code") { codeBox.value = ""; codeBox.focus(); }
      else { emailBox.focus(); }
    }

    function countdown(seconds) {
      var left = seconds;
      resendButton.disabled = true;
      clearInterval(timer);
      function tick() {
        if (left <= 0) {
          clearInterval(timer);
          resendButton.disabled = false;
          resendButton.textContent = "Send a new code";
          return;
        }
        resendButton.textContent = "Send a new code in " + left + "s";
        left -= 1;
      }
      tick();
      timer = setInterval(tick, 1000);
    }

    function requestCode(button, statusBox) {
      button.disabled = true;
      say(statusBox, "info", "Sending…");
      return post("/api/auth/request", { email: address })
        .then(function (data) {
          resendSeconds = data.resend_seconds || resendSeconds;
          shown.textContent = address;
          say(statusBox, "ok", data.message || "A code is on its way.");
          showStep("code");
          countdown(resendSeconds);
        })
        .catch(function (error) {
          say(statusBox, "err", error.message);
        })
        .then(function () {
          if (button !== resendButton) button.disabled = false;
        });
    }

    fetch("/api/auth/config", { credentials: "same-origin" })
      .then(function (reply) { return reply.json(); })
      .then(function (config) {
        resendSeconds = config.resend_seconds || resendSeconds;
        if (!config.enabled) {
          emailForm.parentNode.style.display = "none";
          say($("login-off"), "wait", "Sign-in is not switched on yet. Please check back soon.");
        }
      })
      .catch(function () { /* the form's own errors will explain */ });

    me().then(function (state) {
      if (state && state.authenticated) global.location.replace(safeNext("/account"));
    });

    emailForm.addEventListener("submit", function (event) {
      event.preventDefault();
      address = (emailBox.value || "").trim();
      if (!address) { say(emailStatus, "err", "Please enter your e-mail address."); return; }
      requestCode($("email-btn"), emailStatus);
    });

    resendButton.addEventListener("click", function () {
      requestCode(resendButton, codeStatus);
    });

    $("change-email").addEventListener("click", function (event) {
      event.preventDefault();
      clearInterval(timer);
      say(codeStatus, "", "");
      showStep("email");
    });

    codeForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var code = (codeBox.value || "").replace(/\s+/g, "");
      if (!/^[0-9]{6}$/.test(code)) { say(codeStatus, "err", "The code is six digits."); return; }

      var button = $("code-btn");
      button.disabled = true;
      say(codeStatus, "info", "Checking…");

      post("/api/auth/verify", { email: address, code: code })
        .then(function () {
          say(codeStatus, "ok", "You are signed in.");
          global.location.replace(safeNext("/account"));
        })
        .catch(function (error) {
          say(codeStatus, "err", error.message);
          button.disabled = false;
          codeBox.select();
        });
    });
  }

  /* ----------------------------- account page ----------------------------- */

  function accountPage() {
    var box = $("account-status");

    me().then(function (state) {
      if (!state || !state.authenticated) {
        global.location.replace("/login?next=/account");
        return;
      }

      $("account-email").textContent = state.user.email || "";

      var since = state.user.member_since ? new Date(state.user.member_since) : null;
      $("account-since").textContent = since && !isNaN(since)
        ? since.toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" })
        : "";

      $("account-card").style.display = "";
      showUsage();
      showPlan();
    });

    // How many of the free reports are used, and the account's own report history.
    function showUsage() {
      fetch("/api/account/usage", { credentials: "same-origin", cache: "no-store" })
        .then(function (reply) {
          if (!reply.ok) throw new Error("unavailable");
          return reply.json();
        })
        .then(function (data) {
          $("usage-count").textContent = data.used + " of " + data.limit + " used";
          $("usage-left").textContent = data.remaining > 0
            ? "(" + data.remaining + " left)"
            : "(all used — a single report can be bought on the report page)";

          var list = $("report-history");
          list.textContent = "";

          (data.reports || []).forEach(function (row) {
            var item = doc.createElement("li");
            var when = row.at ? new Date(row.at) : null;
            var date = when && !isNaN(when)
              ? when.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" })
              : "";
            var kept = row.state === "consumed";
            item.textContent = (row.label || "Report") + (date ? " — " + date : "") +
              (kept ? "" : " (not counted: it could not be completed)");
            list.appendChild(item);
          });

          $("history-empty").style.display = (data.reports || []).length ? "none" : "";
        })
        .catch(function () {
          $("usage-count").textContent = "Could not be loaded just now.";
          $("usage-left").textContent = "";
        });
    }

    // The plan (is a paid unlock active, until when) and the account's own payments.
    function showPlan() {
      fetch("/api/account/plan", { credentials: "same-origin", cache: "no-store" })
        .then(function (reply) {
          if (!reply.ok) throw new Error("unavailable");
          return reply.json();
        })
        .then(function (data) {
          var until = data.premium_until ? new Date(data.premium_until) : null;
          var untilText = until && !isNaN(until)
            ? until.toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })
            : "";

          $("plan-status").textContent = data.premium_active ? "Paid unlock active" : "Free account";
          $("plan-detail").textContent = data.premium_active
            ? "(until " + untilText + (data.paid_reports_available > 0
                ? "; " + data.paid_reports_available + " paid report waiting)" : "; paid report used)")
            : "(buy a report on the report page to unlock every section)";

          var list = $("payment-history");
          list.textContent = "";

          (data.payments || []).forEach(function (row) {
            var item = doc.createElement("li");
            var when = row.paid_at ? new Date(row.paid_at) : null;
            var date = when && !isNaN(when)
              ? when.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" })
              : "";
            item.textContent = "\u20B9" + row.amount_inr + (date ? " \u2014 " + date : "") +
              (row.mode === "test" ? " (test payment)" : "") +
              (row.report_used ? " \u2014 report delivered" : (row.active ? " \u2014 report available" : " \u2014 expired"));
            list.appendChild(item);
          });

          $("payments-empty").style.display = (data.payments || []).length ? "none" : "";
        })
        .catch(function () {
          $("plan-status").textContent = "Could not be loaded just now.";
          $("plan-detail").textContent = "";
        });
    }

    $("logout-btn").addEventListener("click", function () {
      var button = this;
      button.disabled = true;
      post("/api/auth/logout", {})
        .then(function () { global.location.replace("/login"); })
        .catch(function (error) {
          say(box, "err", error.message);
          button.disabled = false;
        });
    });
  }

  doc.addEventListener("DOMContentLoaded", function () {
    if ($("email-form")) loginPage();
    if ($("account-card")) accountPage();
  });

  global.SDAuth = { safeNext: safeNext };
})(window);
