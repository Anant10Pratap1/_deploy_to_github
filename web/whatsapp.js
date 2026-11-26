/*
 * Sanatan Drishti - WhatsApp click-to-chat, on every page.
 *
 * The number is the one in the admin panel (Settings -> WhatsApp), falling back to
 * WHATSAPP_NUMBER on the server; it comes from /api/site, so changing it needs no code
 * change. If no number is configured, nothing is shown.
 *
 * Public pages get a floating "Chat on WhatsApp" button. The member app (/app) gets a
 * WhatsApp icon in its top bar instead, so nothing floats over the AI Astrologer's
 * message box. The opening message names the page the visitor is on (in Hindi on /hi/
 * pages) and never includes anything personal: no email, no birth details.
 *
 * window.SDWhatsApp.link(text) gives other scripts a wa.me link (used by the payment
 * help in the member app).
 */
(function () {
  "use strict";

  var KEY = "sd-wa";
  var path = location.pathname || "/";
  var hindi = path.indexOf("/hi/") === 0 || path === "/hi";

  function digitsOf(number) {
    var d = String(number || "").replace(/\D/g, "");
    if (d.length === 10) { d = "91" + d; }          // an Indian number saved without +91
    return d.length >= 11 && d.length <= 15 ? d : "";
  }

  function topic() {
    if (/^\/(hi\/)?kundli-milan/.test(path)) { return hindi ? "कुंडली मिलान" : "Kundli Milan"; }
    if (/^\/(hi\/)?rashifal/.test(path)) { return hindi ? "राशिफल" : "the daily Rashifal"; }
    if (/^\/pricing/.test(path)) { return "plans and payment"; }
    if (/^\/sample/.test(path)) { return "the sample report"; }
    if (/^\/faq/.test(path)) { return "a question the FAQ did not answer"; }
    if (/^\/app/.test(path)) {
      var page = document.getElementById("crumb-page");
      var name = page && page.textContent ? page.textContent.trim() : "";
      return name ? "my account (" + name + ")" : "my account";
    }
    return "";
  }

  function greeting() {
    var t = topic();
    if (hindi) {
      return "नमस्ते सनातन दृष्टि, मेरा एक प्रश्न है" + (t ? " (" + t + ")" : "") + "।";
    }
    return "Namaste Sanatan Drishti, I have a question" + (t ? " about " + t : "") + ".";
  }

  function link(digits, text) {
    return "https://wa.me/" + digits + "?text=" + encodeURIComponent(text || greeting());
  }

  // WhatsApp's own glyph shape, drawn here (no image request, works offline).
  var ICON = '<svg viewBox="0 0 32 32" width="22" height="22" aria-hidden="true" focusable="false">' +
    '<path fill="currentColor" d="M16 3C9 3 3.3 8.6 3.3 15.6c0 2.4.7 4.7 1.9 6.7L3 29l6.9-2.2a12.8 12.8 0 0 0 6.1 1.5' +
    'c7 0 12.7-5.6 12.7-12.6S23 3 16 3zm0 22.9c-2 0-3.9-.6-5.5-1.6l-.4-.2-4.1 1.3 1.3-4-.3-.4a10.3 10.3 0 0 1-1.6-5.4' +
    'C5.4 9.9 10.2 5.2 16 5.2s10.5 4.7 10.5 10.4S21.8 25.9 16 25.9zm5.8-7.8c-.3-.2-1.9-.9-2.2-1s-.5-.2-.7.2-.8 1-1 1.2' +
    '-.4.2-.7.1a8.6 8.6 0 0 1-2.5-1.6 9.5 9.5 0 0 1-1.8-2.2c-.2-.3 0-.5.1-.7l.5-.6.3-.5c.1-.2 0-.4 0-.6l-1-2.4c-.3-.6-.5-.5' +
    '-.7-.5h-.6a1.2 1.2 0 0 0-.9.4 3.7 3.7 0 0 0-1.1 2.7 6.4 6.4 0 0 0 1.4 3.4 14.6 14.6 0 0 0 5.6 4.9c2.1.9 2.9 1 4 .8' +
    'a3.3 3.3 0 0 0 2.2-1.5c.3-.7.3-1.3.2-1.5-.1-.1-.3-.2-.6-.4z"/></svg>';

  var CSS =
    ".sd-wa-float{position:fixed;right:18px;bottom:18px;z-index:900;display:inline-flex;align-items:center;gap:8px;" +
    "padding:12px 16px;border-radius:999px;background:#1f8f4e;color:#fff;font:600 15px/1.1 system-ui,-apple-system,Segoe UI,sans-serif;" +
    "text-decoration:none;box-shadow:0 6px 20px rgba(0,0,0,.28);border:1px solid rgba(255,255,255,.18)}" +
    ".sd-wa-float:hover{background:#18763f}.sd-wa-float:focus-visible{outline:3px solid #D4AF63;outline-offset:3px}" +
    ".sd-wa-float svg{flex:none}" +
    "@media (max-width:600px){.sd-wa-float{right:14px;bottom:14px;padding:13px}.sd-wa-float .sd-wa-text{display:none}}" +
    ".icon-btn.sd-wa-top{color:#25D366}" +
    ".sd-wa-help{margin-top:10px}.sd-wa-help a{color:inherit;font-weight:600}" +
    "@media print{.sd-wa-float,.sd-wa-top{display:none!important}}";

  function addStyle() {
    if (document.getElementById("sd-wa-style")) { return; }
    var s = document.createElement("style");
    s.id = "sd-wa-style";
    s.textContent = CSS;
    document.head.appendChild(s);
  }

  function show(digits) {
    window.SDWhatsApp = { digits: digits, link: function (text) { return link(digits, text); } };
    if (path.indexOf("/admin") === 0 || document.querySelector(".sd-wa-float, .sd-wa-top")) { return; }
    addStyle();
    var a = document.createElement("a");
    a.target = "_blank";
    a.rel = "noopener";
    a.href = link(digits);
    // The message is built when clicked, so it names the page the member is on by then.
    a.addEventListener("click", function () { a.href = link(digits); });
    var help = document.querySelector('.topbar a.icon-btn[href="/faq"]');
    if (help) {                                    // member app: icon in the top bar
      a.className = "icon-btn sd-wa-top";
      a.setAttribute("aria-label", "Chat with us on WhatsApp");
      a.title = "Chat with us on WhatsApp";
      a.innerHTML = ICON;
      help.parentNode.insertBefore(a, help);
    } else {                                       // public pages: floating button
      a.className = "sd-wa-float";
      a.setAttribute("aria-label", hindi ? "व्हाट्सऐप पर बात करें" : "Chat with us on WhatsApp");
      a.innerHTML = ICON + '<span class="sd-wa-text">' + (hindi ? "व्हाट्सऐप" : "WhatsApp") + "</span>";
      document.body.appendChild(a);
    }
    document.dispatchEvent(new CustomEvent("sd-whatsapp-ready"));
  }

  function cached() {
    try { return sessionStorage.getItem(KEY); } catch (e) { return null; }
  }

  function start() {
    var hit = cached();
    if (hit !== null) { if (hit) { show(hit); } return; }
    fetch("/api/site", { credentials: "same-origin" }).then(function (r) {
      return r.ok ? r.json() : null;
    }).then(function (site) {
      var digits = digitsOf(site && site.whatsapp && site.whatsapp.number);
      try { sessionStorage.setItem(KEY, digits); } catch (e) { /* private mode: fetch again next page */ }
      if (digits) { show(digits); }
    }).catch(function () { /* no button rather than a broken one */ });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
