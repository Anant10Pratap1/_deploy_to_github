/* Sanatan Drishti - pay first, then get the report (Razorpay).

   The server decides the price and checks the payment; this file only moves the
   customer to Razorpay's page and back. It stores no name, e-mail or phone
   number. What it keeps in this browser:
     - the signed pass (see SD.setPass in app.js), and
     - for the minute it takes to pay, the birth details just typed, in
       sessionStorage, so the report can start by itself when the customer
       returns. They are removed as soon as they are read.
*/
(function (global) {
  "use strict";

  var SD = global.SD;
  var SAVED = "sd_pending_report";
  var config = { enabled: false, required: false };

  var ready = fetch("/api/pay/config")
    .then(function (r) { return r.ok ? r.json() : config; })
    .then(function (c) { config = c || config; })
    .catch(function () { /* the site keeps working without payments */ });

  function parseHash() {
    var out = {};
    (global.location.hash || "").replace(/^#/, "").split("&").forEach(function (part) {
      var i = part.indexOf("=");
      if (i > 0) {
        try { out[part.slice(0, i)] = decodeURIComponent(part.slice(i + 1)); } catch (e) { /* ignore */ }
      }
    });
    return out;
  }

  function clearHash() {
    try { global.history.replaceState(null, "", global.location.pathname + global.location.search); }
    catch (e) { /* ignore */ }
  }

  function save(values) {
    try { global.sessionStorage.setItem(SAVED, JSON.stringify(values)); } catch (e) { /* ignore */ }
  }

  function takeSaved() {
    try {
      var raw = global.sessionStorage.getItem(SAVED);
      global.sessionStorage.removeItem(SAVED);
      return raw ? JSON.parse(raw) : null;
    } catch (e) { return null; }
  }

  function wait(ms) { return new Promise(function (resolve) { setTimeout(resolve, ms); }); }

  // A payment can take a few seconds to settle at the bank: try again with the
  // proof Razorpay gave us until the server sees the order as paid.
  function settle(proof, tries) {
    var parts = (proof || "").split(".");
    if (parts.length !== 3) return Promise.resolve(false);

    return SD.post("/api/pay/claim", {
      razorpay_order_id: parts[0], razorpay_payment_id: parts[1], razorpay_signature: parts[2]
    }, null, 30000).then(function (data) {
      if (data && data.status === "ok") { SD.setPass(data.pass, data.expires_at); return true; }
      if (tries > 1) return wait(4000).then(function () { return settle(proof, tries - 1); });
      return false;
    }).catch(function (error) {
      if (error.status >= 500 && tries > 1) return wait(4000).then(function () { return settle(proof, tries - 1); });
      return false;
    });
  }

  var SDPay = {
    ready: ready,

    // Is paying switched on at all (whether or not it is required)?
    enabled: function () {
      return !!config.enabled;
    },

    // Are accounts on? Then the free features need a sign-in and the rest is locked until a payment.
    accountsOn: function () {
      return !!config.accounts;
    },

    // Does this browser hold a pass that unlocks the paid features?
    unlocked: function () {
      return !!SD.getPass();
    },

    mustPay: function () {
      return !!(config.enabled && config.required && !SD.getPass());
    },

    save: save,

    // Called on page load. Resolves to {paid: true, values} when the customer has
    // just come back from paying, otherwise {paid: false}.
    handleReturn: function (statusEl) {
      var h = parseHash();
      if (!h.pass && !h.pending && !h.payment) return Promise.resolve({ paid: false });
      clearHash();

      if (h.pass) {
        SD.setPass(h.pass, h.expires);
        return Promise.resolve({ paid: true, values: takeSaved() });
      }

      if (h.pending) {
        SD.busy(statusEl, "Payment received — confirming it with the bank…");
        return settle(h.pending, 12).then(function (ok) {
          if (ok) return { paid: true, values: takeSaved() };
          SD.say(statusEl, "err", "We could not confirm your payment yet. If money was taken it is " +
            "safe: please wait a few minutes and reload this page, or contact us with your payment id.");
          return { paid: false };
        });
      }

      if (h.payment === "cancelled") {
        SD.say(statusEl, "wait", "Payment cancelled. Nothing was charged.");
      } else if (h.payment === "removed") {
        SD.say(statusEl, "err", "This order has been removed. Please contact us.");
      } else {
        SD.say(statusEl, "err", "We could not verify that payment, so no report was started. " +
          "If money was taken from your account, contact us and it will be put right.");
      }
      return Promise.resolve({ paid: false });
    },

    // Shows the price and a Pay button in place of the status line.
    //   onPaid: called once the payment is confirmed and the pass is saved (the page then starts
    //   the report). Without it, or if Razorpay's window cannot load, the customer is sent to
    //   Razorpay's own page and comes back with the pass (handleReturn).
    offer: function (statusEl, values, note, onPaid) {
      var price = config.price_inr ? "₹" + config.price_inr : "a small fee";
      SD.say(statusEl, "info", (note ? note + " " : "") + "A report is " + price + ". Pay securely with Razorpay " +
        "(UPI ID or scan a QR code, cards, netbanking) and your report appears right after.");

      var button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-primary btn-block";
      button.style.marginTop = "12px";
      button.textContent = "Pay " + price + " and get my report";
      statusEl.appendChild(button);

      // The offer appears under the form, often below the visible part of the page:
      // bring it into view so it is never mistaken for "nothing happened".
      try { statusEl.scrollIntoView({ behavior: "smooth", block: "center" }); } catch (e) { /* old browser */ }

      button.addEventListener("click", function () {
        button.disabled = true;

        SD.post("/api/pay/order", {}, null, 30000).then(function (order) {
          if (typeof onPaid === "function") {
            return loadCheckout().then(function (Razorpay) {
              openWindow(Razorpay, order, statusEl, button, onPaid);
            }, function () { redirectToRazorpay(order, values); });
          }
          redirectToRazorpay(order, values);
        }).catch(function (error) {
          button.disabled = false;
          SD.say(statusEl, "err", error.message + " ");

          // Payments belong to an account: a visitor who is not signed in is sent to sign in first.
          if (error.reason === "login_required" && SD.signInUrl) {
            var link = document.createElement("a");
            link.href = SD.signInUrl(global.location.pathname);
            link.textContent = "Sign in or create a free account";
            statusEl.appendChild(link);
          }
        });
      });
    }
  };

  // Razorpay's checkout script (allowed by the site's content policy). Loaded only when
  // someone is about to pay.
  var CHECKOUT_SRC = "https://checkout.razorpay.com/v1/checkout.js";
  var checkoutLoading = null;

  function loadCheckout() {
    if (global.Razorpay) { return Promise.resolve(global.Razorpay); }
    if (checkoutLoading) { return checkoutLoading; }

    checkoutLoading = new Promise(function (resolve, reject) {
      var tag = document.createElement("script");
      tag.src = CHECKOUT_SRC;
      tag.async = true;
      tag.onload = function () { global.Razorpay ? resolve(global.Razorpay) : reject(new Error("no checkout")); };
      tag.onerror = function () { checkoutLoading = null; reject(new Error("checkout did not load")); };
      document.head.appendChild(tag);
    });

    return checkoutLoading;
  }

  // The payment window: UPI (UPI ID, or scan a QR code on a computer; UPI apps on a phone),
  // cards and netbanking. The order and its price were made by the server.
  function openWindow(Razorpay, order, statusEl, button, onPaid) {
    var fields = order.fields || {};

    var checkout = new Razorpay({
      key: fields.key_id,
      order_id: fields.order_id,
      name: fields.name || "Sanatan Drishti",
      description: fields.description || "One complete Vedic astrology report",
      theme: { color: "#4a0f1f" },
      // Live: UPI Collect (typing a UPI ID) was retired by NPCI on 28 Feb 2026; Razorpay shows a
      // QR on a computer and the UPI apps on a phone. Test mode keeps the UPI ID box so the
      // test IDs success@razorpay / failure@razorpay can be used.
      config: config.mode === "live" ? { display: { hide: [{ method: "upi", flows: ["collect"] }] } } : undefined,
      handler: function (reply) {
        SD.busy(statusEl, "Payment received — confirming it with the bank…");
        var proof = [reply.razorpay_order_id, reply.razorpay_payment_id, reply.razorpay_signature].join(".");

        settle(proof, 12).then(function (ok) {
          if (ok) { onPaid(); return; }
          SD.say(statusEl, "err", "We could not confirm your payment yet. If money was taken it is " +
            "safe: please wait a few minutes and reload this page, or contact us with your payment id.");
        });
      },
      modal: {
        ondismiss: function () {
          button.disabled = false;
        }
      }
    });

    checkout.on("payment.failed", function (failure) {
      var reason = failure && failure.error && failure.error.description;
      button.disabled = false;
      SD.say(statusEl, "err", "The payment did not go through" + (reason ? " (" + reason + ")" : "") +
        ". Nothing was charged. You can try again." + (config.mode === "test"
          ? " Test mode: choose UPI and enter success@razorpay; real UPI apps and IDs do not work in test mode." : ""));
    });

    checkout.open();
  }

  // Fallback: Razorpay's own page (card, netbanking, UPI ID). The customer returns with the pass.
  function redirectToRazorpay(order, values) {
    save(values);

    var form = document.createElement("form");
    form.method = "POST";
    form.action = order.action;
    Object.keys(order.fields).forEach(function (name) {
      var input = document.createElement("input");
      input.type = "hidden";
      input.name = name;
      input.value = order.fields[name];
      form.appendChild(input);
    });
    document.body.appendChild(form);
    form.submit();
  }

  global.SDPay = SDPay;
})(window);
