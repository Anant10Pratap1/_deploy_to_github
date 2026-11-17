/* ====================================================================
   Sanatan Drishti - shared front-end helpers.

   No API key, no admin token, no payment secret. Everything here talks
   only to this site's own endpoints on the same origin, so there is no
   base URL to configure and nothing to leak.
   ==================================================================== */

(function (global) {
  "use strict";

  var SD = {};

  /* ==================================================================
     BIRTH TIME

     The form asks for hour, minute and AM/PM because that is how people
     know their birth time - a birth certificate says "3:10 PM", not
     "15:10". The engine wants 24-hour, so the conversion happens here,
     in one place, with the two cases that catch everyone out:

         12 AM  ->  00   (midnight)
         12 PM  ->  12   (noon)

     Every other hour is just +12 for PM.
     ================================================================== */

  SD.to24Hour = function (hour12, minute, meridiem) {
    var h = parseInt(hour12, 10);
    var m = parseInt(minute, 10);

    if (isNaN(h) || isNaN(m) || h < 1 || h > 12 || m < 0 || m > 59) {
      return null;
    }

    var upper = String(meridiem || "").toUpperCase();
    if (upper !== "AM" && upper !== "PM") return null;

    if (upper === "AM") {
      h = (h === 12) ? 0 : h;
    } else {
      h = (h === 12) ? 12 : h + 12;
    }

    return String(h).padStart(2, "0") + ":" + String(m).padStart(2, "0");
  };

  SD.to12Hour = function (time24) {
    var parts = String(time24 || "").split(":");
    if (parts.length < 2) return "";

    var h = parseInt(parts[0], 10);
    var m = parseInt(parts[1], 10);
    if (isNaN(h) || isNaN(m)) return "";

    var meridiem = h >= 12 ? "PM" : "AM";
    var display = h % 12;
    if (display === 0) display = 12;

    return display + ":" + String(m).padStart(2, "0") + " " + meridiem;
  };

  /** Fill an hour select (1-12) and a minute select (00-59). */
  SD.fillTimeSelects = function (hourEl, minuteEl) {
    var i, option;

    if (hourEl && !hourEl.options.length) {
      for (i = 1; i <= 12; i++) {
        option = document.createElement("option");
        option.value = String(i);
        option.textContent = String(i);
        hourEl.appendChild(option);
      }
    }

    if (minuteEl && !minuteEl.options.length) {
      for (i = 0; i <= 59; i++) {
        option = document.createElement("option");
        option.value = String(i);
        option.textContent = String(i).padStart(2, "0");
        minuteEl.appendChild(option);
      }
    }
  };

  /** Read hour/minute/AM-PM out of a form and return "HH:MM". */
  SD.readBirthTime = function (form) {
    var hour = form.querySelector("[data-time-hour]");
    var minute = form.querySelector("[data-time-minute]");
    var checked = form.querySelector("[data-time-meridiem]:checked");

    if (!hour || !minute || !checked) return null;

    return SD.to24Hour(hour.value, minute.value, checked.value);
  };

  /* ==================================================================
     ACCESS TOKEN

     A subscriber's token unlocks their full report. It is kept in this
     browser only and sent as a header to this site's own API. It is
     never put in a URL, where it would end up in server logs and
     browser history.
     ================================================================== */

  var TOKEN_KEY = "sd_access_token";

  SD.getToken = function () {
    try {
      return global.localStorage.getItem(TOKEN_KEY) || "";
    } catch (e) {
      return "";
    }
  };

  SD.setToken = function (token) {
    try {
      if (token) global.localStorage.setItem(TOKEN_KEY, token);
      else global.localStorage.removeItem(TOKEN_KEY);
    } catch (e) {
      /* private window, or storage disabled - the page still works,
         the token just is not remembered between visits. */
    }
  };

  /* A paid report pass (see /pay). Kept in this browser only and sent as a
     header to this site's own API; never in a URL. It holds no name, e-mail or
     phone number - only an order number, signed by the server. An expired pass
     is dropped here, so it can never get in the way. */
  var PASS_KEY = "sd_report_pass";

  SD.getPass = function () {
    try {
      var saved = JSON.parse(global.localStorage.getItem(PASS_KEY) || "null");
      if (saved && saved.pass && Date.parse(saved.expires) > Date.now()) return saved;
      global.localStorage.removeItem(PASS_KEY);
    } catch (e) { /* storage disabled or unreadable: no pass */ }
    return null;
  };

  SD.setPass = function (pass, expires) {
    try {
      if (pass) global.localStorage.setItem(PASS_KEY, JSON.stringify({ pass: pass, expires: expires }));
      else global.localStorage.removeItem(PASS_KEY);
    } catch (e) { /* private window: the pass is simply not remembered */ }
  };

  SD.authHeaders = function () {
    var token = SD.getToken();
    var headers = token ? { "X-Subscription-Token": token } : {};
    var pass = SD.getPass();
    if (pass) headers["X-Report-Pass"] = pass.pass;
    return headers;
  };

  /* ==================================================================
     FETCH
     ================================================================== */

  /* A random key for one request. Sent as Idempotency-Key, it lets the server
     recognise a retry of the SAME request and not count it twice; a new
     submission gets a new key. Not secret, not stored. */
  SD.newKey = function () {
    var bytes = new Uint8Array(18), text = "";
    if (global.crypto && global.crypto.getRandomValues) {
      global.crypto.getRandomValues(bytes);
    } else {
      for (var i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
    }
    for (var j = 0; j < bytes.length; j++) text += ("0" + bytes[j].toString(16)).slice(-2);
    return "k" + text;
  };

  /* A path on this site to come back to after signing in. */
  SD.signInUrl = function (next) {
    var safe = /^\/[A-Za-z0-9\/_\-.]*$/.test(next || "") && (next || "").indexOf("//") !== 0 ? next : "/account";
    return "/login?next=" + safe;
  };

  /* A locked (paid) block: the shape of what a payment opens, blurred, with a button over it.
     It is built from placeholder bars and the words given, never from real report data, and
     only with textContent, so nothing typed or received can inject markup.
       options: { title, message, button, onClick | href } */
  SD.lockedBlock = function (options) {
    var doc = global.document, o = options || {};
    var box = doc.createElement("div");
    box.className = "locked";

    var body = doc.createElement("div");
    body.className = "locked-body";
    body.setAttribute("aria-hidden", "true");
    ["h", "m", "", "s", "m", "", "s"].forEach(function (kind) {
      var bar = doc.createElement("div");
      bar.className = "bar" + (kind ? " " + kind : "");
      body.appendChild(bar);
    });
    box.appendChild(body);

    var cover = doc.createElement("div");
    cover.className = "locked-cover";
    var title = doc.createElement("strong");
    title.textContent = "\uD83D\uDD12 " + (o.title || "Locked");
    cover.appendChild(title);

    if (o.message) {
      var text = doc.createElement("p");
      text.textContent = o.message;
      cover.appendChild(text);
    }

    if (o.href || o.onClick) {
      var action = doc.createElement(o.href ? "a" : "button");
      action.className = "btn btn-primary btn-sm";
      action.textContent = o.button || "Unlock";
      if (o.href) { action.href = o.href; } else {
        action.type = "button";
        action.addEventListener("click", o.onClick);
      }
      cover.appendChild(action);
    }

    box.appendChild(cover);
    return box;
  };

  SD.post = function (url, body, headers, timeoutMs) {
    var controller = new AbortController();
    var limit = timeoutMs || 120000;
    var timer = setTimeout(function () { controller.abort(); }, limit);

    return fetch(url, {
      method: "POST",
      headers: Object.assign(
        { "Content-Type": "application/json" },
        SD.authHeaders(),
        headers || {}
      ),
      body: JSON.stringify(body),
      signal: controller.signal
    })
      .then(readResponse)
      .catch(function (error) {
        if (error.name === "AbortError") {
          var timeout = new Error(
            "The server did not answer within " +
            Math.round(limit / 1000) + " seconds. Your chart is fine — " +
            "it is the written reading that needs the language model."
          );
          timeout.status = 503;
          throw timeout;
        }
        throw error;
      })
      .finally(function () { clearTimeout(timer); });
  };

  SD.get = function (url, headers) {
    return fetch(url, {
      headers: Object.assign({}, SD.authHeaders(), headers || {})
    }).then(readResponse);
  };

  SD.del = function (url, headers) {
    return fetch(url, {
      method: "DELETE",
      headers: Object.assign({}, SD.authHeaders(), headers || {})
    }).then(readResponse);
  };

  /* FastAPI answers a failed validation (HTTP 422) with a list such as
     [{"loc":["body","date_of_birth"],"msg":"Field required"}]. Showing that
     as JSON text is useless to a customer, so it becomes a sentence. */
  var FIELD_LABELS = {
    name: "Name", date_of_birth: "Date of birth", birth_time: "Birth time",
    birth_place: "Place of birth", email: "Email", language: "Language",
    message: "Message", question: "Question",
    company: "Company", phone: "Phone number", website: "Website",
    businessType: "Business type", requirement: "Requirement",
    preferredDateTime: "Preferred meeting time"
  };

  SD.formatDetail = function (detail) {
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      var parts = detail.map(function (item) {
        if (typeof item === "string") return item;
        if (!item || typeof item !== "object") return "";
        var loc = Array.isArray(item.loc) ? item.loc : [];
        var field = loc.length ? String(loc[loc.length - 1]) : "";
        var label = FIELD_LABELS[field] || field.replace(/_/g, " ");
        var msg = item.msg ? String(item.msg) : "is not valid";
        return label ? label + ": " + msg : msg;
      }).filter(Boolean);
      if (parts.length) return parts.join(". ");
    }
    if (detail && typeof detail === "object" && typeof detail.message === "string") {
      return detail.message;
    }
    try { return JSON.stringify(detail); } catch (e) { return "The request could not be completed."; }
  };

  function readResponse(res) {
    return res.text().then(function (text) {
      var data;
      try { data = text ? JSON.parse(text) : {}; }
      catch (e) { data = { detail: text.slice(0, 300) }; }

      if (!res.ok) {
        var detail = data && data.detail ? data.detail : ("HTTP " + res.status);
        detail = SD.formatDetail(detail);
        var error = new Error(detail);
        error.status = res.status;
        error.payload = data;
        // Why the server said no, when it says (for example the free reports are used up).
        error.reason = res.headers.get("X-SD-Reason") || "";
        throw error;
      }
      return data;
    });
  }

  /* ==================================================================
     MARKDOWN
     Small on purpose: headings, lists, tables, rules, bold/italic, and
     raw <svg>/<div>/<figure> passed through so the kundli can render.
     ================================================================== */

  function esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  /* ------------------------------------------------------------------
     HTML SANITIZER  (Stage 2, Batch A: Stage 1 finding H-XSS)

     Model output, chat answers and stored reports reach the page through
     innerHTML. The model can be steered by a visitor's own text (prompt
     injection) and a stored report is rendered for whoever opens it, so
     the rendered markup is untrusted. This is an ALLOW-LIST sanitizer:
     only the tags and attributes the product actually uses survive
     (headings, lists, tables, links, and the kundli's inline SVG).
     Everything else - script, iframe, event handlers, javascript: URLs,
     style tricks - is removed or turned into visible text.

     It works on the string, not on a DOM, so it behaves identically in
     the browser and under Node (tests/test_frontend_sanitizer.py).
     ------------------------------------------------------------------ */

  var SAFE_TAGS = {
    a: 1, b: 1, strong: 1, i: 1, em: 1, u: 1, p: 1, br: 1, hr: 1,
    h1: 1, h2: 1, h3: 1, h4: 1, h5: 1, h6: 1, ul: 1, ol: 1, li: 1,
    table: 1, thead: 1, tbody: 1, tr: 1, th: 1, td: 1, div: 1, span: 1,
    figure: 1, figcaption: 1, blockquote: 1, code: 1, pre: 1, small: 1,
    sup: 1, sub: 1,
    svg: 1, g: 1, rect: 1, path: 1, text: 1, title: 1, circle: 1,
    line: 1, polygon: 1, polyline: 1, ellipse: 1, tspan: 1
  };
  var VOID_TAGS = { br: 1, hr: 1 };
  var SVG_SELF_CLOSING = {
    rect: 1, path: 1, circle: 1, line: 1, polygon: 1, polyline: 1, ellipse: 1
  };
  var DROP_WITH_CONTENT = {
    script: 1, style: 1, iframe: 1, object: 1, embed: 1, noscript: 1,
    template: 1, textarea: 1, select: 1, frameset: 1, applet: 1
  };
  var SAFE_ATTRS = {
    "class": 1, title: 1, "aria-label": 1, "aria-hidden": 1, role: 1,
    href: 1, viewbox: 1, width: 1, height: 1, x: 1, y: 1, d: 1, fill: 1,
    stroke: 1, "stroke-width": 1, "stroke-opacity": 1, "fill-opacity": 1,
    opacity: 1, "font-size": 1, "font-weight": 1, "font-family": 1,
    "text-anchor": 1, "dominant-baseline": 1, cx: 1, cy: 1, r: 1, rx: 1,
    ry: 1, x1: 1, y1: 1, x2: 1, y2: 1, points: 1, transform: 1,
    xmlns: 1, style: 1, colspan: 1, rowspan: 1
  };
  var SAFE_STYLE_PROPS = {
    "max-width": 1, width: 1, height: 1, color: 1, "text-align": 1
  };
  var MAX_DEPTH = 40;

  function decodeEntities(v) {
    return v
      .replace(/&#x([0-9a-f]+);?/gi, function (_, h) {
        var n = parseInt(h, 16); return n < 0x110000 ? String.fromCodePoint(n) : "";
      })
      .replace(/&#(\d+);?/g, function (_, d) {
        var n = parseInt(d, 10); return n < 0x110000 ? String.fromCodePoint(n) : "";
      })
      .replace(/&(lt|gt|quot|apos|amp|colon|tab|newline);?/gi, function (_, n) {
        return { lt: "<", gt: ">", quot: '"', apos: "'", amp: "&",
                 colon: ":", tab: "\t", newline: "\n" }[n.toLowerCase()];
      });
  }

  function safeUrl(raw) {
    var v = decodeEntities(String(raw)).replace(/[\u0000-\u0020\u007f-\u009f\u200b-\u200f\u2028\u2029\ufeff]/g, "");
    if (!v) return null;
    if (/^(https?:|mailto:|tel:)/i.test(v)) return v;
    if (/^[\/\\]{2}/.test(v) || /^[\/\\][\/\\]/.test(v)) return null;   // //host, /\host: off-site
    if (/^[#\/?]/.test(v)) return v;                                    // same-site
    if (!/^[a-z][a-z0-9+.\-]*:/i.test(v)) return v;                     // relative, no scheme
    return null;
  }

  function safeStyle(raw) {
    var out = [];
    decodeEntities(String(raw)).split(";").forEach(function (decl) {
      var at = decl.indexOf(":");
      if (at < 1) return;
      var prop = decl.slice(0, at).trim().toLowerCase();
      var val = decl.slice(at + 1).trim();
      if (SAFE_STYLE_PROPS[prop] && /^[\w\s.%#(),\-]+$/.test(val) &&
          !/url\(|expression|javascript|@import/i.test(val)) {
        out.push(prop + ":" + val);
      }
    });
    return out.join(";");
  }

  function safeAttr(tag, name, raw) {
    name = name.toLowerCase();
    if (!SAFE_ATTRS[name]) return null;
    var v = decodeEntities(String(raw));
    if (name === "href") {
      if (tag !== "a") return null;
      return safeUrl(v);
    }
    if (name === "style") { v = safeStyle(v); return v || null; }
    if (name === "xmlns") {
      return v === "http://www.w3.org/2000/svg" ? v : null;
    }
    if (name === "class") return /^[\w\- ]{1,120}$/.test(v) ? v : null;
    if (name === "fill" || name === "stroke") {
      return /^[#\w\s.,%()\-+]+$/.test(v) && !/url\(/i.test(v) ? v : null;
    }
    if (v.length > 2000) return null;
    return v;
  }

  var TAG_RE = new RegExp(
    "<(\\/?)([a-zA-Z][a-zA-Z0-9:-]*)" +
    "((?:\\s+[^\\s\"'<>\\/=]+(?:\\s*=\\s*(?:\"[^\"]*\"|'[^']*'|[^\\s\"'=<>`]+))?)*)" +
    "\\s*(\\/?)>", "g");
  var ATTR_RE = /([^\s"'<>\/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;

  function escText(t) {
    return t
      .replace(/&(?!(?:[a-zA-Z][a-zA-Z0-9]{1,31}|#\d{1,7}|#x[0-9a-fA-F]{1,6});)/g, "&amp;")
      .replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  SD.sanitizeHtml = function (html) {
    html = String(html == null ? "" : html);
    var out = [];
    var stack = [];
    var last = 0;
    var m;
    TAG_RE.lastIndex = 0;

    while ((m = TAG_RE.exec(html)) !== null) {
      out.push(escText(html.slice(last, m.index)));
      last = TAG_RE.lastIndex;

      var closing = m[1] === "/";
      var tag = m[2].toLowerCase();

      if (DROP_WITH_CONTENT[tag]) {
        if (!closing) {                                  // skip to its closer
          var closer = new RegExp("</" + tag + "\\s*>", "ig");
          closer.lastIndex = last;
          var c = closer.exec(html);
          last = c ? closer.lastIndex : html.length;
          TAG_RE.lastIndex = last;
        }
        continue;
      }
      if (!SAFE_TAGS[tag]) continue;                      // tag gone, text stays

      if (closing) {
        if (VOID_TAGS[tag] || SVG_SELF_CLOSING[tag]) continue;
        var at = stack.lastIndexOf(tag);
        if (at === -1) continue;                          // stray closer
        while (stack.length > at) out.push("</" + stack.pop() + ">");
        continue;
      }

      var attrs = "";
      var seen = {};
      var a;
      ATTR_RE.lastIndex = 0;
      while ((a = ATTR_RE.exec(m[3] || "")) !== null) {
        var name = a[1].toLowerCase();
        if (seen[name]) continue;
        var rawVal = a[2] !== undefined ? a[2] : a[3] !== undefined ? a[3]
                   : a[4] !== undefined ? a[4] : "";
        var val = safeAttr(tag, name, rawVal);
        if (val === null) continue;
        seen[name] = 1;
        attrs += " " + (name === "viewbox" ? "viewBox" : name) + '="' + esc(val) + '"';
      }
      if (tag === "a") attrs += ' rel="noopener noreferrer"';

      if (VOID_TAGS[tag]) { out.push("<" + tag + attrs + ">"); continue; }
      if (SVG_SELF_CLOSING[tag]) { out.push("<" + tag + attrs + "/>"); continue; }
      if (stack.length >= MAX_DEPTH) continue;
      stack.push(tag);
      out.push("<" + tag + attrs + ">");
    }

    out.push(escText(html.slice(last)));
    while (stack.length) out.push("</" + stack.pop() + ">");
    return out.join("");
  };

  function inline(s) {
    return esc(s)
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, function (_, label, href) {
        var url = safeUrl(href);
        return url ? '<a href="' + esc(url) + '">' + label + "</a>" : label;
      })
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[\s(])\*([^*]+)\*/g, "$1<em>$2</em>")
      .replace(/(^|[\s(])_([^_]+)_/g, "$1<em>$2</em>")
      .replace(/&amp;(mdash|middot|hellip|times|nbsp);/g, "&$1;");
  }

  function isTableRow(l) { return /^\|.*\|\s*$/.test(l); }
  function isDivider(l)  { return /^\|[\s:|-]+\|\s*$/.test(l); }
  function cells(l) {
    return l.replace(/^\||\|\s*$/g, "").split("|").map(function (c) {
      return c.trim();
    });
  }

  var RAW_OPEN = /^\s*<(svg|div|figure)\b/i;

  function rawBlockEnd(tag) {
    return new RegExp("</" + tag + ">\\s*$", "i");
  }

  SD.renderMarkdown = function (md) {
    var lines = String(md || "").replace(/\r/g, "").split("\n");
    var out = [];
    var i = 0;

    while (i < lines.length) {
      var line = lines[i];

      if (!line.trim()) { i++; continue; }

      var raw = RAW_OPEN.exec(line);
      if (raw) {
        var tag = raw[1].toLowerCase();
        var depth = 0;
        var buf = [];
        var closer = rawBlockEnd(tag);
        var opener = new RegExp("<" + tag + "\\b", "ig");
        while (i < lines.length) {
          var current = lines[i];
          buf.push(current);
          depth += (current.match(opener) || []).length;
          depth -= (current.match(new RegExp("</" + tag + ">", "ig")) || []).length;
          i++;
          if (depth <= 0 && closer.test(current)) break;
          if (depth <= 0 && buf.length > 1) break;
        }
        out.push(buf.join("\n"));
        continue;
      }

      if (/^---+$/.test(line.trim())) { out.push("<hr>"); i++; continue; }

      var h = /^(#{1,4})\s+(.*)$/.exec(line);
      if (h) {
        var lvl = h[1].length;
        out.push("<h" + lvl + ">" + inline(h[2]) + "</h" + lvl + ">");
        i++; continue;
      }

      if (isTableRow(line) && i + 1 < lines.length && isDivider(lines[i + 1])) {
        var head = cells(line);
        var rows = [];
        i += 2;
        while (i < lines.length && isTableRow(lines[i])) {
          rows.push(cells(lines[i])); i++;
        }
        var t = '<div class="table-scroll"><table><thead><tr>';
        head.forEach(function (c) { t += "<th>" + inline(c) + "</th>"; });
        t += "</tr></thead><tbody>";
        rows.forEach(function (r) {
          t += "<tr>";
          r.forEach(function (c) { t += "<td>" + inline(c) + "</td>"; });
          t += "</tr>";
        });
        out.push(t + "</tbody></table></div>");
        continue;
      }

      if (/^\s*[-*•]\s+/.test(line)) {
        var items = [];
        while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
          items.push(inline(lines[i].replace(/^\s*[-*•]\s+/, "")));
          i++;
        }
        out.push("<ul><li>" + items.join("</li><li>") + "</li></ul>");
        continue;
      }

      var para = [];
      while (i < lines.length && lines[i].trim() &&
             !/^(#{1,4}\s|\s*[-*•]\s|\|)/.test(lines[i]) &&
             !RAW_OPEN.test(lines[i]) &&
             !/^-{3,}$/.test(lines[i].trim())) {
        para.push(lines[i].trim()); i++;
      }
      if (para.length) out.push("<p>" + inline(para.join(" ")) + "</p>");
    }

    return SD.sanitizeHtml(out.join("\n"));
  };

  /* ==================================================================
     SMALL UI HELPERS
     ================================================================== */

  SD.mobileNav = function () {
    var toggle = document.querySelector(".nav-toggle");
    var links = document.querySelector(".nav-links");
    if (!toggle || !links) return;

    // Idempotent: several pages also call this from their own script, and a
    // second listener would toggle the menu open and straight back shut.
    if (toggle.getAttribute("data-nav-ready") === "1") return;
    toggle.setAttribute("data-nav-ready", "1");

    toggle.addEventListener("click", function () {
      var open = links.classList.toggle("open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });

    links.addEventListener("click", function (event) {
      if (event.target.tagName === "A") {
        links.classList.remove("open");
        toggle.setAttribute("aria-expanded", "false");
      }
    });
  };

  SD.copy = function (text, button) {
    var done = function () {
      if (!button) return;
      var original = button.textContent;
      button.textContent = "Copied";
      setTimeout(function () { button.textContent = original; }, 1600);
    };

    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () {});
      return;
    }

    var area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try { document.execCommand("copy"); done(); } catch (e) {}
    document.body.removeChild(area);
  };

  SD.wireCopyButtons = function (root) {
    (root || document).querySelectorAll("[data-copy]").forEach(function (button) {
      button.addEventListener("click", function () {
        SD.copy(button.getAttribute("data-copy"), button);
      });
    });
  };

  /* Status messages often contain text that came from the server (an error
     message) or from the visitor. The markup is passed through the same
     allow-list sanitizer as model output, so a message can use <strong>,
     <a> or the spinner <span>, but never a script or an event handler. */
  SD.say = function (element, kind, html) {
    if (!element) return;
    element.className = "status " + (kind || "info");
    element.innerHTML = SD.sanitizeHtml(html);
  };

  SD.busy = function (element, message) {
    SD.say(element, "info", '<span class="spinner"></span>' + message);
  };

  /* Birth dates: no future dates, nothing before the range the engine is
     validated for (1900). The server enforces the same rule; this just stops
     a customer finding out only after the request. */
  SD.limitBirthDates = function (root) {
    var d = new Date();
    var today = d.getFullYear() + "-" +
      String(d.getMonth() + 1).padStart(2, "0") + "-" +
      String(d.getDate()).padStart(2, "0");
    (root || document).querySelectorAll('input[type="date"]').forEach(function (el) {
      if (!el.getAttribute("min")) el.setAttribute("min", "1900-01-01");
      if (!el.getAttribute("max")) el.setAttribute("max", today);
    });
  };

  document.addEventListener("DOMContentLoaded", function () {
    SD.limitBirthDates();
    SD.mobileNav();
    SD.wireCopyButtons();
  });

  global.SD = SD;

})(window);
