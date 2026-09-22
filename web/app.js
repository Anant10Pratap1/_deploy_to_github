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

  SD.authHeaders = function () {
    var token = SD.getToken();
    return token ? { "X-Subscription-Token": token } : {};
  };

  /* ==================================================================
     FETCH
     ================================================================== */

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

  function readResponse(res) {
    return res.text().then(function (text) {
      var data;
      try { data = text ? JSON.parse(text) : {}; }
      catch (e) { data = { detail: text.slice(0, 300) }; }

      if (!res.ok) {
        var detail = data && data.detail ? data.detail : ("HTTP " + res.status);
        if (typeof detail !== "string") detail = JSON.stringify(detail);
        var error = new Error(detail);
        error.status = res.status;
        error.payload = data;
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
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function inline(s) {
    return esc(s)
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, '<a href="$2">$1</a>')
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

    return out.join("\n");
  };

  /* ==================================================================
     SMALL UI HELPERS
     ================================================================== */

  SD.mobileNav = function () {
    var toggle = document.querySelector(".nav-toggle");
    var links = document.querySelector(".nav-links");
    if (!toggle || !links) return;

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

  SD.say = function (element, kind, html) {
    if (!element) return;
    element.className = "status " + (kind || "info");
    element.innerHTML = html;
  };

  SD.busy = function (element, message) {
    SD.say(element, "info", '<span class="spinner"></span>' + message);
  };

  document.addEventListener("DOMContentLoaded", function () {
    SD.mobileNav();
    SD.wireCopyButtons();
  });

  global.SD = SD;

})(window);
