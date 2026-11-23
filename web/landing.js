/* Sanatan Drishti - public landing page (Stage 5, 20 Nov 2026).
   Talks only to this site's /api/public/* endpoints. Every value shown comes from the
   engine's response; when a request fails the page says so instead of showing placeholders.
   Text from the server is always set with textContent; never parsed as HTML. */
(function () {
  "use strict";

  var SVG = "http://www.w3.org/2000/svg";
  var GLYPH = { sun: "Su", moon: "Mo", mars: "Ma", mercury: "Me", jupiter: "Ju", venus: "Ve", saturn: "Sa", rahu: "Ra", ketu: "Ke" };
  var SIGN_SHORT = ["Mesha", "Vrishabha", "Mithuna", "Karka", "Simha", "Kanya", "Tula", "Vrishchika", "Dhanu", "Makara", "Kumbha", "Meena"];
  var VISIBLE_ROWS = 5;
  var FREE_REPORTS = 5;                       // replaced by the server's number once the catalogue loads                       // the rest behind "Show all nine grahas"

  function $(id) { return document.getElementById(id); }
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    if (attrs) { Object.keys(attrs).forEach(function (k) {
      if (k === "text") { n.textContent = attrs[k]; } else if (k === "cls") { n.className = attrs[k]; } else { n.setAttribute(k, attrs[k]); }
    }); }
    (kids || []).forEach(function (c) { if (c) { n.appendChild(typeof c === "string" ? document.createTextNode(c) : c); } });
    return n;
  }
  function svg(tag, attrs, text) {
    var n = document.createElementNS(SVG, tag);
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    if (text !== undefined) { n.textContent = text; }
    return n;
  }
  function clear(n) { while (n.firstChild) { n.removeChild(n.firstChild); } }

  function getJSON(url, options) {
    return fetch(url, Object.assign({ credentials: "same-origin", headers: { "Accept": "application/json" } }, options || {}))
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (body) {
          if (!r.ok) {
            var d = body && body.detail;
            var msg = typeof d === "string" ? d : Array.isArray(d) && d[0] && d[0].msg ? d[0].msg
              : r.status === 429 ? "Too many requests from this connection. Please wait a minute and try again."
                : "Something went wrong. Please try again.";
            var e = new Error(msg); e.status = r.status; throw e;
          }
          return body;
        });
      });
  }

  // ---------------- navigation ----------------
  var toggle = document.querySelector(".lp-toggle"), menu = $("lp-menu");
  if (toggle && menu) {
    toggle.addEventListener("click", function () {
      var open = menu.classList.toggle("open");
      toggle.setAttribute("aria-expanded", String(open));
    });
    menu.addEventListener("click", function (e) {
      if (e.target.tagName === "A") { menu.classList.remove("open"); toggle.setAttribute("aria-expanded", "false"); }
    });
  }

  // ---------------- the wheel ----------------
  function point(lon, r) {
    var t = (180 + lon) * Math.PI / 180;      // 0° Mesha at nine o'clock, signs anticlockwise
    return [r * Math.cos(t), -r * Math.sin(t)];
  }

  function drawWheel(sky) {
    var box = $("wheel");
    if (!box) { return; }
    clear(box);
    var gold = "#e0b350", faint = "rgba(224,179,80,.28)", ivory = "#fdfaf4";
    var s = svg("svg", { viewBox: "-210 -210 420 420", "aria-hidden": "true", focusable: "false" });
    s.appendChild(svg("circle", { cx: 0, cy: 0, r: 196, fill: "rgba(28,5,11,.55)", stroke: gold, "stroke-width": 1.2 }));
    s.appendChild(svg("circle", { cx: 0, cy: 0, r: 150, fill: "none", stroke: gold, "stroke-width": 0.9 }));
    s.appendChild(svg("circle", { cx: 0, cy: 0, r: 140, fill: "none", stroke: faint, "stroke-width": 0.8 }));
    s.appendChild(svg("circle", { cx: 0, cy: 0, r: 46, fill: "none", stroke: faint, "stroke-width": 0.8 }));
    for (var i = 0; i < 12; i++) {
      var a = point(i * 30, 150), b = point(i * 30, 196);
      s.appendChild(svg("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], stroke: gold, "stroke-width": 0.9 }));
      var lab = point(i * 30 + 15, 173);
      var t = svg("text", { x: lab[0], y: lab[1] + 4, "text-anchor": "middle", fill: ivory, "font-size": 11.5, "font-family": "Georgia, serif", opacity: 0.9 }, SIGN_SHORT[i]);
      s.appendChild(t);
    }
    for (var n = 0; n < 27; n++) {
      var p1 = point(n * 360 / 27, 140), p2 = point(n * 360 / 27, 150);
      s.appendChild(svg("line", { x1: p1[0], y1: p1[1], x2: p2[0], y2: p2[1], stroke: gold, "stroke-width": 0.7, opacity: 0.8 }));
    }
    // Lagna for the observer
    var lg = sky.lagna.sidereal_longitude, l1 = point(lg, 46), l2 = point(lg, 198);
    s.appendChild(svg("line", { x1: l1[0], y1: l1[1], x2: l2[0], y2: l2[1], stroke: gold, "stroke-width": 1.6, "stroke-dasharray": "5 4" }));
    var ll = point(lg, 34);
    s.appendChild(svg("text", { x: ll[0], y: ll[1] + 4, "text-anchor": "middle", fill: gold, "font-size": 11, "font-weight": 700, "font-family": "system-ui, sans-serif" }, "Asc"));
    // planets: spread the ones that sit close together onto inner rings
    var placed = sky.planets.slice().sort(function (x, y) { return x.sidereal_longitude - y.sidereal_longitude; });
    var rings = [];
    placed.forEach(function (p) {
      var ring = 0;
      while (rings.some(function (q) { return q.ring === ring && Math.abs(((p.sidereal_longitude - q.lon + 540) % 360) - 180) < 9; })) { ring++; }
      rings.push({ ring: ring, lon: p.sidereal_longitude });
      var r = 118 - ring * 26, c = point(p.sidereal_longitude, r), tick = point(p.sidereal_longitude, 140);
      var g = svg("g", { "class": "lp-planet" });
      g.appendChild(svg("line", { x1: c[0], y1: c[1], x2: tick[0], y2: tick[1], stroke: faint, "stroke-width": 0.8 }));
      g.appendChild(svg("circle", { cx: c[0], cy: c[1], r: 13, fill: p.key === "sun" || p.key === "moon" ? gold : "#4a0f1f", stroke: gold, "stroke-width": 1.2 }));
      g.appendChild(svg("text", { x: c[0], y: c[1] + 4, "text-anchor": "middle", "font-size": 10.5, "font-weight": 700, "font-family": "system-ui, sans-serif",
        fill: p.key === "sun" || p.key === "moon" ? "#1c050b" : ivory }, GLYPH[p.key] + (p.retrograde && p.key !== "rahu" && p.key !== "ketu" ? "ᴿ" : "")));
      var title = svg("title", {}, p.name + ": " + p.sign + " " + p.dms + (p.retrograde ? " (retrograde)" : ""));
      g.appendChild(title);
      s.appendChild(g);
    });
    box.appendChild(s);
    var when = new Date(sky.computed_at);
    $("wheel-time").textContent = when.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
    $("wheel-time").setAttribute("datetime", sky.computed_at);
  }

  // ---------------- the sky table ----------------
  function setChip(key, text) {
    var b = document.querySelector('#sky-chips [data-k="' + key + '"]');
    if (b) { b.textContent = text; }
  }

  function renderSky(sky) {
    drawWheel(sky);
    $("sky-place").textContent = sky.observer.name;
    setChip("lagna", sky.lagna.sign + " " + sky.lagna.dms);
    setChip("moon", sky.moon.nakshatra + " " + sky.moon.pada);
    setChip("tithi", sky.panchang.paksha + " " + sky.panchang.tithi);
    setChip("ayanamsa", sky.ayanamsa.dms);
    setChip("retro", sky.retrograde_now.length ? sky.retrograde_now.join(", ") : "None");

    var table = $("sky-table"), body = table.querySelector("tbody");
    clear(body);
    sky.planets.forEach(function (p, i) {
      var tr = el("tr", i >= VISIBLE_ROWS ? { cls: "lp-extra" } : null, [
        el("td", { cls: "lp-graha", text: p.name }),
        el("td", { text: p.sign }),
        el("td", { cls: "lp-deg", text: p.dms }),
        el("td", { text: p.nakshatra + " · " + p.pada }),
        el("td", null, [p.retrograde ? el("span", { cls: "lp-retro", text: "Retrograde" }) : el("span", { cls: "lp-direct", text: "Direct" })]),
        el("td", { cls: "lp-hide-sm", text: String(p.house_from_lagna) })
      ]);
      body.appendChild(tr);
    });
    var more = $("sky-more");
    more.hidden = sky.planets.length <= VISIBLE_ROWS;
    var when = new Date(sky.computed_at);
    $("sky-stamp").textContent = "Calculated " + when.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" })
      + " (" + sky.computed_at.replace("T", " ").replace("Z", " UTC") + ") · Julian Day " + sky.julian_day_ut.toFixed(5)
      + " · Panchang: " + sky.panchang.yoga + " yoga, " + sky.panchang.karana + " karana, " + sky.panchang.vara;
  }

  function skyError(message) {
    var body = $("sky-table").querySelector("tbody");
    clear(body);
    body.appendChild(el("tr", null, [el("td", { colspan: "6", cls: "lp-muted", text: "Live positions are unavailable right now. " + message })]));
    var wheel = $("wheel");
    clear(wheel);
    wheel.appendChild(el("p", { cls: "lp-wheel-wait", text: "The live sky could not be calculated just now." }));
    ["lagna", "moon", "tithi", "ayanamsa", "retro"].forEach(function (k) { setChip(k, "–"); });
  }

  var observer = null;                         // {lat, lon} once the visitor shares a location
  function loadSky() {
    var url = "/api/public/sky" + (observer ? "?lat=" + observer.lat + "&lon=" + observer.lon : "");
    loadPanchang();
    return getJSON(url).then(renderSky).catch(function (e) { skyError(e.message); });
  }

  // ---------------- today's timings ----------------
  function t(iso) { return String(iso || "").slice(11, 16); }        // the place's local clock time
  function span(s) { return s ? t(s.start) + "–" + t(s.end) : "–"; }
  var NATURE = { best: "good", good: "good", neutral: "", inauspicious: "bad" };

  function nowCard(label, main, sub, warn) {
    return el("div", { cls: "lp-now-card" + (warn ? " lp-now-warn" : "") },
      [el("span", { text: label }), el("b", { text: main }), sub ? el("small", { text: sub }) : null]);
  }

  function renderPanchang(p) {
    $("pan-place").textContent = p.observer.name;
    $("pan-day").textContent = p.vara + " (" + p.vara_lord + "), " + p.date + " · " + p.time_zone;
    ["sunrise", "sunset"].forEach(function (k) {
      var b = document.querySelector('#pan-grid [data-t="' + k + '"]'); if (b) { b.textContent = t(p[k]); }
    });
    ["rahu_kaal", "yamaganda", "gulika_kaal", "abhijit_muhurta", "brahma_muhurta"].forEach(function (k) {
      var b = document.querySelector('#pan-grid [data-t="' + k + '"]');
      if (b) { b.textContent = span(p[k]); if (p[k] && p[k].note) { b.title = p[k].note; } }
    });
    var now = $("pan-now");
    clear(now);
    var c = p.now && p.now.choghadiya, h = p.now && p.now.hora;
    now.appendChild(nowCard("Choghadiya now", c ? c.name : "–", c ? c.nature + " · until " + t(c.end) : ""));
    now.appendChild(nowCard("Hora now", h ? h.lord : "–", h ? "until " + t(h.end) : ""));
    now.appendChild(p.now && p.now.rahu_kaal_now
      ? nowCard("Rahu Kaal", "Running now", "until " + t(p.rahu_kaal.end), true)
      : nowCard("Rahu Kaal", span(p.rahu_kaal), "not running now"));

    var wins = $("pan-windows");
    clear(wins);
    (p.good_windows || []).forEach(function (w) {
      wins.appendChild(el("li", null, [t(w.start) + "–" + t(w.end), el("small", { text: w.source })]));
    });
    if (!wins.firstChild) { wins.appendChild(el("li", { cls: "lp-muted", text: "No window of 15 minutes or more today." })); }

    function fill(id, rows, label) {
      var ol = $(id);
      clear(ol);
      rows.forEach(function (r) {
        var running = p.now && ((p.now.choghadiya && p.now.choghadiya.start === r.start && r.name) || (p.now.hora && p.now.hora.start === r.start && r.lord));
        ol.appendChild(el("li", running ? { cls: "now" } : null, [
          el("span", { cls: "t", text: t(r.start) + "–" + t(r.end) }),
          el("span", { cls: NATURE[r.nature] || "", text: label(r) })]));
      });
    }
    fill("chog-day", p.choghadiya.day, function (r) { return r.name; });
    fill("chog-night", p.choghadiya.night, function (r) { return r.name; });
    fill("hora-list", p.hora, function (r) { return r.lord; });
    $("pan-method").textContent = "Sunrise: " + p.method.sunrise + ". " + p.method.day + ". " + p.method.divisions + ".";
  }

  function loadPanchang() {
    var url = "/api/public/panchang" + (observer ? "?lat=" + observer.lat + "&lon=" + observer.lon : "");
    return getJSON(url).then(renderPanchang).catch(function (e) {
      var now = $("pan-now");
      clear(now);
      now.appendChild(el("p", { cls: "lp-muted", text: "Today's timings are unavailable right now. " + e.message }));
    });
  }

  $("sky-more").addEventListener("click", function () {
    var table = $("sky-table"), all = table.classList.toggle("lp-all");
    this.setAttribute("aria-expanded", String(all));
    this.textContent = all ? "Show fewer" : "Show all nine grahas";
  });

  var here = $("sky-here");
  if (here) {
    if (!("geolocation" in navigator)) { here.hidden = true; }
    here.addEventListener("click", function () {
      here.textContent = "Finding you…";
      navigator.geolocation.getCurrentPosition(function (pos) {
        var lat = Math.round(pos.coords.latitude * 100) / 100, lon = Math.round(pos.coords.longitude * 100) / 100;
        if (Math.abs(lat) > 66) { here.textContent = "Lagna is undefined this close to the pole"; return; }
        observer = { lat: lat, lon: lon };
        here.textContent = "Use my location";
        loadSky();
      }, function () { here.textContent = "Location not shared"; }, { maximumAge: 600000, timeout: 10000 });
    });
  }

  loadSky();
  setInterval(function () { if (!document.hidden) { loadSky(); } }, 60000);

  // ---------------- rashifal ----------------
  var RASHI = ["Mesha", "Vrishabha", "Mithuna", "Karka", "Simha", "Kanya", "Tula", "Vrishchika", "Dhanu", "Makara", "Kumbha", "Meena"];
  var SIGN_EN = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"];
  var rashiData = null, rashiPick = null;
  function storedRashi() { try { return localStorage.getItem("sd-rashi"); } catch (e) { return null; } }
  function rememberRashi(s) { try { localStorage.setItem("sd-rashi", s); } catch (e) { /* private mode */ } }

  function renderRashi() {
    var out = $("rashi-out");
    if (!out || !rashiData) { return; }
    clear(out);
    var s = rashiData.signs.filter(function (x) { return x.moon_sign === rashiPick; })[0];
    if (!s) { out.appendChild(el("p", { cls: "lp-muted", text: "Choose your Moon sign above." })); return; }
    Array.prototype.forEach.call(document.querySelectorAll(".lp-rashi-btn"), function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-sign") === s.moon_sign));
    });
    var rows = s.transits.map(function (r) {
      var verdict = r.favourable === true ? el("span", { cls: "lp-verdict-good", text: "Supportive" })
        : r.favourable === false ? el("span", { cls: "lp-verdict-bad", text: "Challenging" })
          : el("span", { cls: "lp-muted", text: r.house === 8 ? "Chandrashtama" : "Moon (see note)" });
      return el("tr", null, [el("td", { cls: "lp-graha", text: r.graha + (r.retrograde && r.key !== "rahu" && r.key !== "ketu" ? " (R)" : "") }),
        el("td", { text: r.rashi }), el("td", { text: String(r.house) }), el("td", null, [verdict]), el("td", { cls: "lp-hide-sm", text: r.theme })]);
    });
    out.appendChild(el("div", { cls: "lp-rashi-card" }, [
      el("h3", { text: s.rashi + " (" + s.moon_sign + ") Moon sign, today" }),
      el("p", { cls: "lp-muted", text: "The Moon is in your " + s.moon_house + (s.moon_house === 1 ? "st" : s.moon_house === 2 ? "nd" : s.moon_house === 3 ? "rd" : "th") + " house today: " + s.moon_theme + "." }),
      el("div", { cls: "lp-rashi-sum" }, [
        el("span", { cls: "lp-pill", text: s.score }),
        s.chandrashtama ? el("span", { cls: "lp-pill lp-pill-bad", text: "Chandrashtama: traditionally a day for caution" }) : null,
        s.favourable.length ? el("span", { cls: "lp-pill lp-pill-good", text: "Supportive: " + s.favourable.join(", ") }) : null,
        s.unfavourable.length ? el("span", { cls: "lp-pill lp-pill-bad", text: "Challenging: " + s.unfavourable.join(", ") }) : null]),
      el("div", { cls: "lp-table-wrap" }, [el("table", { cls: "lp-table lp-wrap-cells" }, [
        el("thead", null, [el("tr", null, ["Graha", "Transiting", "House", "Verdict", "Area of life"].map(function (h, i) {
          return el("th", { scope: "col", cls: i === 4 ? "lp-hide-sm" : "", text: h }); }))]),
        el("tbody", null, rows)])]),
      el("p", { style: "margin-top:12px" }, [el("a", { href: "/rashifal/" + RASHI[SIGN_EN.indexOf(s.moon_sign)].toLowerCase() + "-" + s.moon_sign.toLowerCase(),
        text: "Read today's full " + s.rashi + " Rashifal page →" })]),
      el("div", { cls: "lp-upsell" }, [
        el("p", { text: "This reads only your Moon sign. Your full horoscope also weighs your dasha and the yogas in your own chart." }),
        el("a", { cls: "lp-btn lp-btn-gold lp-btn-sm", href: "/login#signup", text: "Get your personal horoscope" })])
    ]));
    $("rashi-method").textContent = rashiData.method;
  }

  (function buildPicker() {
    var picker = $("rashi-picker");
    if (!picker) { return; }
    SIGN_EN.forEach(function (sign, i) {
      var b = el("button", { type: "button", cls: "lp-rashi-btn", "data-sign": sign, "aria-pressed": "false" },
        [el("b", { text: RASHI[i] }), el("small", { text: sign })]);
      b.addEventListener("click", function () { rashiPick = sign; rememberRashi(sign); renderRashi(); });
      picker.appendChild(b);
    });
    rashiPick = storedRashi();
    if (SIGN_EN.indexOf(rashiPick) < 0) { rashiPick = null; }
    getJSON("/api/public/rashifal").then(function (d) {
      rashiData = d;
      if (!rashiPick) { $("rashi-out").appendChild(el("p", { cls: "lp-muted", text: "Choose your Moon sign above." })); }
      renderRashi();
    }).catch(function (e) {
      $("rashi-out").appendChild(el("p", { cls: "lp-muted", text: "Today's Rashifal is unavailable right now. " + e.message }));
    });
  })();

  // ---------------- catalogue and plans ----------------
  function renderCatalog(cat) {
    var grid = $("report-grid");
    clear(grid);
    var order = { free: 0, limited: 1, preview: 2, premium: 3 };
    cat.reports.slice().sort(function (a, b) { return order[a.access] - order[b.access]; }).forEach(function (r) {
      var tag = r.access === "free" ? ["lp-tag-free", "Free"] : r.access === "premium" ? ["lp-tag-premium", "Premium"]
        : r.access === "preview" ? ["lp-tag-limited", "Top " + (r.visible_limit || 3) + " free"] : ["lp-tag-limited", "Free, limited"];
      grid.appendChild(el("article", { cls: "lp-report" + (r.access === "premium" ? " lp-report-premium" : "") }, [
        el("span", { cls: "lp-report-ico", "aria-hidden": "true", text: r.icon }),
        el("span", { cls: "lp-tag " + tag[0], text: tag[1] }),
        el("h3", { text: r.name }),
        el("p", { text: r.description })
      ]));
    });
    var f = cat.free || {};
    if (f.reports) { FREE_REPORTS = f.reports; }
    [["reports", f.reports], ["kundli", f.kundli], ["matchmaking", f.matchmaking], ["details", f.visible_details], ["ai", f.ai_answers]].forEach(function (kv) {
      if (kv[1] === undefined) { return; }
      Array.prototype.forEach.call(document.querySelectorAll('[data-free="' + kv[0] + '"]'), function (n) { n.textContent = String(kv[1]); });
    });
    var month = (cat.plans || []).filter(function (p) { return p.months === 1; })[0];
    if (month) { $("premium-price").textContent = "₹" + month.price_inr.toLocaleString("en-IN"); }
  }
  getJSON("/api/public/catalog").then(renderCatalog).catch(function () {
    var grid = $("report-grid");
    clear(grid);
    grid.appendChild(el("p", { cls: "lp-muted", text: "The report list could not be loaded. Please refresh the page." }));
  });

  // ---------------- free Kundli ----------------
  var form = $("kundli-form");
  function fmtDeg(d) {
    var t = Math.round(d * 3600), deg = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
    return deg + "°" + String(m).padStart(2, "0") + "′" + String(s).padStart(2, "0") + "″";
  }

  function renderKundli(k) {
    var out = $("kundli-out");
    clear(out);
    var bp = k.birth_profile || {}, asc = k.ascendant || {}, planets = k.planets || {};
    var order = ["sun", "moon", "mars", "mercury", "jupiter", "venus", "saturn", "rahu", "ketu"];
    var chartBox = el("div");
    var svgText = k.kundli && k.kundli.north_indian_svg;
    if (svgText) {
      // An <img> renders the server's SVG without running anything inside it.
      chartBox.appendChild(el("img", { cls: "lp-chart-img", alt: "North Indian Kundli: Lagna " + (asc.sign || "") + ", planets in their houses",
        src: "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svgText) }));
    }
    var rows = order.filter(function (key) { return planets[key]; }).map(function (key) {
      var p = planets[key], nak = p.nakshatra || {};
      return el("tr", null, [el("td", { cls: "lp-graha", text: p.name }), el("td", { text: p.sign }),
        el("td", { cls: "lp-deg", text: fmtDeg(p.degree) }), el("td", { text: String(p.house) }),
        el("td", { text: (nak.name || "") + " · " + (nak.pada || "") }),
        el("td", null, [p.retrograde && key !== "rahu" && key !== "ketu" ? el("span", { cls: "lp-retro", text: "R" }) : el("span", { cls: "lp-direct", text: "" })])]);
    });
    var table = el("div", { cls: "lp-table-wrap" }, [el("table", { cls: "lp-table" }, [
      el("thead", null, [el("tr", null, ["Graha", "Rashi", "Degree", "House", "Nakshatra · pada", ""].map(function (h) { return el("th", { scope: "col", text: h }); }))]),
      el("tbody", null, rows)])]);
    var kv = el("dl", { cls: "lp-kv" }, [
      el("dt", { text: "Lagna" }), el("dd", { text: (asc.sign || "") + " " + (asc.degree_in_sign !== undefined ? fmtDeg(asc.degree_in_sign) : "") }),
      el("dt", { text: "Moon" }), el("dd", { text: (k.moon.rashi || "") + " rashi, " + (k.moon.nakshatra || "") + " pada " + (k.moon.pada || "") }),
      el("dt", { text: "Place" }), el("dd", { text: (bp.resolved_place || bp.birth_place_entered || "") + " (" + Number(bp.latitude).toFixed(4) + ", " + Number(bp.longitude).toFixed(4) + ")" }),
      el("dt", { text: "Time zone" }), el("dd", { text: (bp.timezone || "") + ", UTC" + (bp.utc_offset || "") + (bp.utc_offset_name ? " (" + bp.utc_offset_name + ")" : "") }),
      el("dt", { text: "UTC time" }), el("dd", { text: String(bp.utc_datetime || "").replace("T", " ").replace("+00:00", "") }),
      el("dt", { text: "Ayanamsa" }), el("dd", { text: "Lahiri " + fmtDeg(Number(k.ayanamsa)) })
    ]);
    var warnings = (bp.time_warnings || []).map(function (w) { return el("p", { cls: "lp-warn", text: typeof w === "string" ? w : (w.message || "") }); });
    var who = bp.name && bp.name !== "Visitor" ? bp.name + "'s Kundli" : "Your Kundli";
    out.appendChild(el("div", { cls: "lp-result" }, [
      el("h3", { text: who }),
      el("p", { cls: "lp-muted", text: (bp.date_of_birth || "") + " · " + (bp.birth_time_12h || bp.birth_time || "") }),
      el("div", { cls: "lp-result-grid" }, [chartBox, el("div", null, [kv].concat(warnings))]),
      el("div", { style: "margin-top:16px" }, [table]),
      el("div", { cls: "lp-upsell" }, [
        el("p", { text: "Save this chart and read " + FREE_REPORTS + " complete reports free: your dasha timeline, yogas and a written reading built on these exact numbers." }),
        el("a", { cls: "lp-btn lp-btn-gold lp-btn-sm", href: "/login#signup", text: "Create free account" })])
    ]));
    out.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  if (form) {
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var err = $("k-error"), btn = $("k-submit");
      err.hidden = true;
      var date = $("k-date").value, time = $("k-time").value, place = $("k-place").value.trim();
      if (!date || !time || place.length < 2) {
        err.textContent = "Please enter the date, time and place of birth.";
        err.hidden = false;
        return;
      }
      btn.disabled = true;
      btn.textContent = "Calculating…";
      getJSON("/api/public/kundli", {
        method: "POST", headers: { "Content-Type": "application/json", "Accept": "application/json" },
        body: JSON.stringify({ name: $("k-name").value.trim(), date_of_birth: date, birth_time: time, birth_place: place })
      }).then(renderKundli).catch(function (e2) {
        err.textContent = e2.status === 422 ? e2.message + " Try a nearby larger city, with the country." : e2.message;
        err.hidden = false;
      }).then(function () { btn.disabled = false; btn.textContent = "Generate Kundli"; });
    });
  }
})();
