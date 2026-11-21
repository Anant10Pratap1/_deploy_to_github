/* Sanatan Drishti - Kundli Milan calculator (/kundli-milan, /hi/kundli-milan).
   Posts both births to /api/public/guna-milan and draws the response. Every number shown comes
   from the engine; text is set with textContent only. The page language (html lang) picks the
   labels; values the engine returns in English are shown with their Hindi names on /hi. */
(function () {
  "use strict";

  var HI = document.documentElement.lang === "hi";
  var T = HI ? {
    need: "कृपया दोनों की जन्म तिथि, समय और स्थान भरें।", busy: "गणना हो रही है…", go: "कुंडली मिलाएँ",
    place: " पास का कोई बड़ा शहर, देश के साथ, आज़माएँ।", of: "में से", gunas: "गुण",
    koota: "कूट", boy: "वर", girl: "वधू", points: "अंक", moon: "चंद्र राशि", nak: "नक्षत्र", pada: "पाद",
    lagna: "लग्न", born: "जन्म", tz: "समय क्षेत्र",
    nadiYes: "नाड़ी दोष है", nadiNo: "नाड़ी दोष नहीं", bhakYes: "भकूट दोष है", bhakCancel: "भकूट दोष निरस्त",
    bhakNo: "भकूट दोष नहीं", mangal: "मंगल दोष", mangalNone: "नहीं", fromLagna: "लग्न से भाव", fromMoon: "चंद्र से भाव",
    yes: "हाँ", no: "नहीं", house: "भाव",
    mangalNote: "मंगल दोष सामान्य नियम से (मंगल लग्न या चंद्र से 1, 2, 4, 7, 8 या 12 भाव में); परंपराओं के परिहार लागू नहीं किए गए हैं।",
    save: "मिलान सहेजें: मुफ़्त खाता", reading: "विस्तृत मिलान रिपोर्ट (प्रीमियम)",
    disclaimer: "अष्टकूट (36 गुण) मिलान दोनों कुंडलियों की गणना की गई चंद्र राशि और नक्षत्र पर लागू किया गया है। यह ज्योतिष की कई पारंपरिक मिलान पद्धतियों में से एक है, विचार के लिए; यह चिकित्सा, कानूनी या आर्थिक निर्णय नहीं है, और उस पूरे विश्लेषण का विकल्प नहीं है जिसमें केवल चंद्रमा नहीं, दोनों की पूरी कुंडली देखी जाती है।"
  } : {
    need: "Please enter the date, time and place of birth for both people.", busy: "Calculating…", go: "Match Kundli",
    place: " Try a nearby larger city, with the country.", of: "of", gunas: "gunas",
    koota: "Koota", boy: "Boy", girl: "Girl", points: "Points", moon: "Moon sign", nak: "Nakshatra", pada: "pada",
    lagna: "Lagna", born: "Born", tz: "Time zone",
    nadiYes: "Nadi dosha present", nadiNo: "No Nadi dosha", bhakYes: "Bhakoot dosha present", bhakCancel: "Bhakoot dosha cancelled",
    bhakNo: "No Bhakoot dosha", mangal: "Mangal dosha", mangalNone: "None", fromLagna: "house from Lagna", fromMoon: "house from Moon",
    yes: "yes", no: "no", house: "house",
    mangalNote: "Mangal dosha uses the common rule (Mars in house 1, 2, 4, 7, 8 or 12 from the Lagna or the Moon); traditional cancellations are not applied.",
    save: "Save matches: free account", reading: "Written compatibility reading (Premium)"
  };

  var HI_WORDS = {
    // kootas
    "Varna": "वर्ण", "Vashya": "वश्य", "Tara": "तारा", "Yoni": "योनि", "Graha Maitri": "ग्रह मैत्री",
    "Gana": "गण", "Bhakoot": "भकूट", "Nadi": "नाड़ी",
    // signs
    "Aries": "मेष", "Taurus": "वृषभ", "Gemini": "मिथुन", "Cancer": "कर्क", "Leo": "सिंह", "Virgo": "कन्या",
    "Libra": "तुला", "Scorpio": "वृश्चिक", "Sagittarius": "धनु", "Capricorn": "मकर", "Aquarius": "कुंभ", "Pisces": "मीन",
    // nakshatras
    "Ashwini": "अश्विनी", "Bharani": "भरणी", "Krittika": "कृत्तिका", "Rohini": "रोहिणी", "Mrigashira": "मृगशिरा",
    "Ardra": "आर्द्रा", "Punarvasu": "पुनर्वसु", "Pushya": "पुष्य", "Ashlesha": "आश्लेषा", "Magha": "मघा",
    "Purva Phalguni": "पूर्वा फाल्गुनी", "Uttara Phalguni": "उत्तरा फाल्गुनी", "Hasta": "हस्त", "Chitra": "चित्रा",
    "Swati": "स्वाती", "Vishakha": "विशाखा", "Anuradha": "अनुराधा", "Jyeshtha": "ज्येष्ठा", "Mula": "मूल",
    "Purva Ashadha": "पूर्वाषाढ़ा", "Uttara Ashadha": "उत्तराषाढ़ा", "Shravana": "श्रवण", "Dhanishtha": "धनिष्ठा",
    "Shatabhisha": "शतभिषा", "Purva Bhadrapada": "पूर्वा भाद्रपद", "Uttara Bhadrapada": "उत्तरा भाद्रपद", "Revati": "रेवती",
    // varna, vashya, gana, nadi
    "Brahmin": "ब्राह्मण", "Kshatriya": "क्षत्रिय", "Vaishya": "वैश्य", "Shudra": "शूद्र",
    "Manav": "मानव", "Chatushpad": "चतुष्पद", "Jalchar": "जलचर", "Vanchar": "वनचर", "Keeta": "कीट",
    "Deva": "देव", "Manushya": "मनुष्य", "Rakshasa": "राक्षस", "Aadi": "आदि", "Madhya": "मध्य", "Antya": "अन्त्य",
    // yoni
    "Horse": "अश्व", "Elephant": "गज", "Goat": "मेष (बकरा)", "Serpent": "सर्प", "Dog": "श्वान", "Cat": "मार्जार",
    "Rat": "मूषक", "Cow": "गौ", "Buffalo": "महिष", "Tiger": "व्याघ्र", "Deer": "मृग", "Monkey": "वानर",
    "Mongoose": "नकुल", "Lion": "सिंह",
    // lords
    "Sun": "सूर्य", "Moon": "चंद्र", "Mars": "मंगल", "Mercury": "बुध", "Jupiter": "गुरु", "Venus": "शुक्र", "Saturn": "शनि",
    // verdicts (guna_milan._verdict)
    "Not recommended without a detailed reading": "विस्तृत विचार के बिना अनुशंसित नहीं",
    "Workable, with attention to the flagged kootas": "चिह्नित कूटों पर ध्यान देते हुए स्वीकार्य",
    "Good compatibility": "अच्छा मिलान", "Excellent compatibility": "उत्तम मिलान"
  };
  function w(x) { return HI && HI_WORDS[x] ? HI_WORDS[x] : (x === undefined || x === null ? "–" : String(x)); }
  function num(x) { var n = Number(x); return isFinite(n) ? (n % 1 === 0 ? String(n) : n.toFixed(1)) : "–"; }

  function $(id) { return document.getElementById(id); }
  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "text") { n.textContent = attrs[k]; } else if (k === "cls") { n.className = attrs[k]; } else { n.setAttribute(k, attrs[k]); }
    });
    (kids || []).forEach(function (c) { if (c) { n.appendChild(typeof c === "string" ? document.createTextNode(c) : c); } });
    return n;
  }
  function clear(n) { while (n.firstChild) { n.removeChild(n.firstChild); } }

  function postJSON(url, body) {
    return fetch(url, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "Accept": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (data) {
          if (!r.ok) {
            var d = data && data.detail;
            var msg = typeof d === "string" ? d : Array.isArray(d) && d[0] && d[0].msg ? d[0].msg
              : r.status === 429 ? (HI ? "इस कनेक्शन से बहुत अधिक अनुरोध। कृपया थोड़ी देर बाद फिर कोशिश करें।"
                : "Too many requests from this connection. Please wait a while and try again.")
                : (HI ? "कुछ गड़बड़ हुई। कृपया फिर कोशिश करें।" : "Something went wrong. Please try again.");
            var e = new Error(msg); e.status = r.status; throw e;
          }
          return data;
        });
      });
  }

  function basis(k, side) {
    if (k.name === "Graha Maitri") { return w(side === "b" ? k.groom_lord : k.bride_lord); }
    if (k.name === "Tara" || k.name === "Bhakoot") { return ""; }
    return w(side === "b" ? k.groom : k.bride);
  }

  function personCard(label, p) {
    var b = p.birth || {};
    var md = p.mangal_dosha || {};
    var dosha = md.present_from_lagna || md.present_from_moon;
    return el("div", null, [
      el("h3", { text: label + (p.name ? ": " + p.name : "") }),
      el("p", { text: T.moon + ": " + w(p.moon_sign) + " · " + T.nak + ": " + w(p.nakshatra) + (p.pada ? " (" + T.pada + " " + p.pada + ")" : "") }),
      el("p", { text: T.lagna + ": " + w(p.lagna) }),
      el("p", { text: T.mangal + ": " + (dosha ? T.yes : T.no) + " (" + T.fromLagna + " " + (md.from_lagna || "–") + ", " + T.fromMoon + " " + (md.from_moon || "–") + ")" }),
      el("p", { cls: "lp-fine", text: (b.resolved_place || "") + (b.utc_offset ? " · UTC" + b.utc_offset : "") })
    ]);
  }

  function render(r) {
    var out = $("milan-out");
    clear(out);
    var pct = Math.max(0, Math.min(100, (Number(r.total_points) / Number(r.max_points || 36)) * 100));
    var meter = el("div", { cls: "lp-meter", role: "img", "aria-label": num(r.total_points) + " / " + num(r.max_points) });
    var bar = el("i"); bar.style.width = pct.toFixed(1) + "%"; meter.appendChild(bar);

    var bh = r.kootas.filter(function (k) { return k.name === "Bhakoot"; })[0] || {};
    var pills = el("ul", { cls: "lp-pills" }, [
      el("li", { cls: "lp-pill " + (r.doshas.nadi_dosha ? "lp-pill-bad" : "lp-pill-good"), text: r.doshas.nadi_dosha ? T.nadiYes : T.nadiNo }),
      el("li", { cls: "lp-pill " + (r.doshas.bhakoot_dosha ? "lp-pill-bad" : "lp-pill-good"),
        text: r.doshas.bhakoot_dosha ? T.bhakYes : (bh.dosha && bh.cancelled ? T.bhakCancel : T.bhakNo) })
    ]);

    var rows = r.kootas.map(function (k) {
      var cls = Number(k.points) >= Number(k.max) ? "lp-verdict-good" : Number(k.points) === 0 ? "lp-verdict-bad" : "";
      return el("tr", null, [
        el("td", { cls: "lp-graha", text: w(k.name) }),
        el("td", { text: basis(k, "b") }), el("td", { text: basis(k, "g") }),
        el("td", { cls: "lp-points " + cls, text: num(k.points) + " / " + num(k.max) })
      ]);
    });
    var table = el("div", { cls: "lp-table-wrap" }, [el("table", { cls: "lp-table lp-wrap-cells" }, [
      el("thead", null, [el("tr", null, [el("th", { scope: "col", text: T.koota }), el("th", { scope: "col", text: T.boy }),
        el("th", { scope: "col", text: T.girl }), el("th", { scope: "col", text: T.points })])]),
      el("tbody", null, rows)])]);

    out.appendChild(el("div", { cls: "lp-form" }, [
      el("div", { cls: "lp-milan-score" }, [el("b", { text: num(r.total_points) }), el("span", { text: T.of + " " + num(r.max_points) + " " + T.gunas })]),
      meter,
      el("p", { cls: "lp-milan-verdict", text: w(r.verdict) }),
      pills,
      el("div", { cls: "lp-milan-pair" }, [personCard(T.boy, r.boy), personCard(T.girl, r.girl)]),
      table,
      el("p", { cls: "lp-fine", text: T.mangalNote }),
      el("p", { cls: "lp-fine", text: HI ? T.disclaimer : (r.disclaimer || "") }),
      el("div", { cls: "lp-upsell" }, [
        el("a", { cls: "lp-btn lp-btn-gold lp-btn-sm", href: "/login#signup", text: T.save }),
        el("a", { href: "/pricing", text: T.reading })
      ])
    ]));
    out.hidden = false;
    out.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  var form = $("milan-form");
  if (!form) { return; }
  function person(p) {
    return { name: $(p + "-name").value.trim(), date_of_birth: $(p + "-date").value,
             birth_time: $(p + "-time").value, birth_place: $(p + "-place").value.trim() };
  }
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var err = $("m-error"), btn = $("m-submit");
    err.hidden = true;
    var boy = person("b"), girl = person("g");
    var ok = [boy, girl].every(function (p) { return p.date_of_birth && p.birth_time && p.birth_place.length >= 2; });
    if (!ok) { err.textContent = T.need; err.hidden = false; return; }
    btn.disabled = true; btn.textContent = T.busy;
    postJSON("/api/public/guna-milan", { boy: boy, girl: girl }).then(render).catch(function (e2) {
      err.textContent = e2.status === 422 ? e2.message + T.place : e2.message;
      err.hidden = false;
    }).then(function () { btn.disabled = false; btn.textContent = T.go; });
  });
})();
