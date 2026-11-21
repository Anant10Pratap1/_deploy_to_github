"""
Sanatan Drishti - the public Kundli Milan (Guna Milan) pages: /kundli-milan and /hi/kundli-milan.

The explanation (the eight kootas, score bands, doshas, FAQ) is rendered here on the server so
search engines read it without JavaScript. The calculator itself is web/milan.js, which posts to
/api/public/guna-milan and draws the result; every number it shows comes from that response.
The score bands quoted here are the thresholds in guna_milan._verdict, so the page cannot drift
from the engine.
"""

from __future__ import annotations

from typing import Any, Dict, List

import rashifal_pages as P
from rashifal_pages import e

KOOTAS_EN = [
    ("Varna", 1, "Temperament and spiritual outlook, from the Moon sign's varna."),
    ("Vashya", 2, "Mutual attraction and influence, from the Moon sign's group."),
    ("Tara", 3, "Wellbeing and fortune, counted between the two birth nakshatras."),
    ("Yoni", 4, "Physical and instinctive nature, from the nakshatra's animal."),
    ("Graha Maitri", 5, "Mental compatibility: the friendship of the two Moon-sign lords."),
    ("Gana", 6, "Temperament: Deva, Manushya or Rakshasa, by nakshatra."),
    ("Bhakoot", 7, "Family welfare and prosperity, from the distance between the Moon signs."),
    ("Nadi", 8, "Health and progeny: Aadi, Madhya or Antya nadi, by nakshatra."),
]
KOOTAS_HI = [
    ("वर्ण", 1, "स्वभाव और आध्यात्मिक दृष्टि, चंद्र राशि के वर्ण से।"),
    ("वश्य", 2, "आपसी आकर्षण और प्रभाव, चंद्र राशि के वर्ग से।"),
    ("तारा", 3, "स्वास्थ्य और भाग्य, दोनों जन्म नक्षत्रों के बीच की गिनती से।"),
    ("योनि", 4, "शारीरिक और सहज स्वभाव, नक्षत्र की योनि (पशु) से।"),
    ("ग्रह मैत्री", 5, "मानसिक मेल: दोनों चंद्र राशियों के स्वामियों की मित्रता।"),
    ("गण", 6, "स्वभाव: देव, मनुष्य या राक्षस गण, नक्षत्र से।"),
    ("भकूट", 7, "परिवार का कल्याण और समृद्धि, दोनों चंद्र राशियों की दूरी से।"),
    ("नाड़ी", 8, "स्वास्थ्य और संतान: आदि, मध्य या अन्त्य नाड़ी, नक्षत्र से।"),
]

BANDS_EN = [("Below 18", "Not recommended without a detailed reading"),
            ("18 to 24.5", "Workable, with attention to the flagged kootas"),
            ("25 to 32.5", "Good compatibility"),
            ("33 to 36", "Excellent compatibility")]
BANDS_HI = [("18 से कम", "विस्तृत विचार के बिना अनुशंसित नहीं"),
            ("18 से 24.5", "चिह्नित कूटों पर ध्यान देते हुए स्वीकार्य"),
            ("25 से 32.5", "अच्छा मिलान"),
            ("33 से 36", "उत्तम मिलान")]

FAQ_EN = [
    ("How many gunas are needed for marriage?",
     "Tradition treats 18 of 36 as the minimum. Above 25 is considered good. The score is one input: "
     "Nadi and Bhakoot dosha, Mangal dosha and the two full charts matter as well."),
    ("What is Nadi dosha?",
     "Both people share the same nadi (Aadi, Madhya or Antya), so the Nadi koota scores 0 of 8. "
     "It is the most weighted dosha in Ashtakoot matching."),
    ("What is Bhakoot dosha, and when is it cancelled?",
     "The two Moon signs are 2-12, 5-9 or 6-8 apart. This calculator treats it as cancelled when "
     "both Moon signs share a lord or their lords are mutual friends, and then gives the full 7 points."),
    ("Why does birth time matter if only the Moon is used?",
     "The Moon moves about 13 degrees a day, so it can change nakshatra, or even sign, within hours. "
     "The Mangal dosha check also uses the Lagna, which changes every two hours or so."),
    ("Is my data stored?",
     "No. The calculation runs and the result is shown to you; nothing is saved unless you create an "
     "account and save the match there."),
]
FAQ_HI = [
    ("विवाह के लिए कितने गुण चाहिए?",
     "परंपरा में 36 में से 18 गुण न्यूनतम माने जाते हैं, और 25 से अधिक अच्छे। गुण केवल एक आधार हैं: "
     "नाड़ी और भकूट दोष, मंगल दोष और दोनों की पूरी कुंडली भी देखी जाती है।"),
    ("नाड़ी दोष क्या है?",
     "जब दोनों की नाड़ी (आदि, मध्य या अन्त्य) एक ही हो, तो नाड़ी कूट में 8 में से 0 अंक मिलते हैं। "
     "अष्टकूट मिलान में यह सबसे भारी दोष माना जाता है।"),
    ("भकूट दोष क्या है, और यह कब निरस्त होता है?",
     "जब दोनों चंद्र राशियाँ एक-दूसरे से 2-12, 5-9 या 6-8 पर हों। यह कैलकुलेटर इसे तब निरस्त मानता है "
     "जब दोनों राशियों का स्वामी एक हो या दोनों स्वामी परस्पर मित्र हों, और तब पूरे 7 अंक देता है।"),
    ("जब केवल चंद्रमा देखा जाता है तो जन्म समय क्यों ज़रूरी है?",
     "चंद्रमा एक दिन में लगभग 13 अंश चलता है, इसलिए कुछ घंटों में नक्षत्र या राशि भी बदल सकती है। "
     "मंगल दोष की जाँच लग्न से भी होती है, जो लगभग हर दो घंटे में बदलता है।"),
    ("क्या मेरी जानकारी सहेजी जाती है?",
     "नहीं। गणना होती है और परिणाम आपको दिखाया जाता है; जब तक आप खाता बनाकर मिलान सहेजते नहीं, कुछ भी संग्रहीत नहीं होता।"),
]


def _faq_ld(faq) -> Dict[str, Any]:
    return {"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q,
                            "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}


def _person(prefix: str, legend: str, t: Dict[str, str]) -> str:
    return f"""
        <fieldset class="lp-fieldset">
          <legend>{e(legend)}</legend>
          <div class="lp-field"><label for="{prefix}-name">{e(t['name'])} <span class="lp-muted">{e(t['optional'])}</span></label>
            <input id="{prefix}-name" type="text" autocomplete="off" maxlength="120"></div>
          <div class="lp-field-row">
            <div class="lp-field"><label for="{prefix}-date">{e(t['date'])}</label>
              <input id="{prefix}-date" type="date" required min="1800-01-01" max="2100-12-31"></div>
            <div class="lp-field"><label for="{prefix}-time">{e(t['time'])}</label>
              <input id="{prefix}-time" type="time" required></div>
          </div>
          <div class="lp-field"><label for="{prefix}-place">{e(t['place'])}</label>
            <input id="{prefix}-place" type="text" required minlength="2" maxlength="200" placeholder="{e(t['place_hint'])}" autocomplete="off"></div>
        </fieldset>"""


def _body(lang: str) -> str:
    hi = lang == "hi"
    t = ({"name": "नाम", "optional": "(वैकल्पिक)", "date": "जन्म तिथि", "time": "जन्म समय",
          "place": "जन्म स्थान", "place_hint": "शहर, देश"} if hi else
         {"name": "Name", "optional": "(optional)", "date": "Date of birth", "time": "Time of birth",
          "place": "Place of birth", "place_hint": "City, country"})
    kootas, bands, faq = (KOOTAS_HI, BANDS_HI, FAQ_HI) if hi else (KOOTAS_EN, BANDS_EN, FAQ_EN)
    koota_rows = "".join(f"<tr><td class=\"lp-graha\">{e(n)}</td><td>{m}</td><td>{e(d)}</td></tr>" for n, m, d in kootas)
    band_rows = "".join(f"<tr><td>{e(r)}</td><td>{e(v)}</td></tr>" for r, v in bands)
    faq_html = "".join(f"<details class=\"lp-faq-item\"><summary>{e(q)}</summary><p>{e(a)}</p></details>" for q, a in faq)
    s = (lambda en, hin: hin if hi else en)
    other = ('<a href="/kundli-milan" hreflang="en" lang="en">Read in English</a>' if hi else
             '<a href="/hi/kundli-milan" hreflang="hi" lang="hi">हिंदी में</a>')
    return f"""
<section class="lp-section lp-kundli" style="padding-top:36px"{' lang="hi"' if hi else ''}>
  <div class="lp-wrap">
    <p class="lp-eyebrow lp-eyebrow-dark">{s("Free, no account needed", "मुफ़्त, बिना खाते के")} &middot; {other}</p>
    <h1>{s("Kundli Milan: free 36-guna matching", "कुंडली मिलान: मुफ़्त 36 गुण मिलान")}</h1>
    <p class="lp-sub">{s("Enter both birth details. Both charts are calculated (sidereal, Lahiri ayanamsa) and the classical Ashtakoot score is worked out from the two Moons, with every koota, Nadi and Bhakoot dosha, and a Mangal dosha check for each person.",
                         "दोनों का जन्म विवरण भरें। दोनों कुंडलियों की गणना (निरयण, लाहिड़ी अयनांश) होती है और दोनों चंद्रमाओं से शास्त्रीय अष्टकूट अंक निकाले जाते हैं: हर कूट, नाड़ी और भकूट दोष, और दोनों के लिए मंगल दोष की जाँच।")}</p>
    <div class="lp-milan-grid">
      <form id="milan-form" class="lp-form" novalidate>
        <div class="lp-milan-people">{_person("b", s("Boy", "वर (लड़का)"), t)}{_person("g", s("Girl", "वधू (लड़की)"), t)}
        </div>
        <p class="lp-form-error" id="m-error" role="alert" hidden></p>
        <button type="submit" class="lp-btn lp-btn-gold" id="m-submit">{s("Match Kundli", "कुंडली मिलाएँ")}</button>
        <p class="lp-fine">{s("Nothing is stored. Create a free account to save matches.", "कुछ भी सहेजा नहीं जाता। मिलान सहेजने के लिए मुफ़्त खाता बनाएँ।")}</p>
      </form>
      <div class="lp-milan-out" id="milan-out" aria-live="polite" hidden></div>
    </div>
  </div>
</section>
<div class="lp-wrap lp-narrow"{' lang="hi"' if hi else ''}>
  <section class="lp-section" style="padding-top:8px" aria-labelledby="kootas-h">
    <h2 id="kootas-h">{s("The eight kootas (Ashtakoot)", "आठ कूट (अष्टकूट)")}</h2>
    <p>{s("Ashtakoot matching compares eight aspects of the two Moon signs and birth nakshatras. Each koota carries a fixed number of points; together they make 36.",
          "अष्टकूट मिलान दोनों चंद्र राशियों और जन्म नक्षत्रों के आठ पहलुओं की तुलना करता है। हर कूट के निश्चित अंक हैं; कुल मिलाकर 36 गुण।")}</p>
    <div class="lp-table-wrap"><table class="lp-table lp-wrap-cells">
      <thead><tr><th scope="col">{s("Koota", "कूट")}</th><th scope="col">{s("Points", "अंक")}</th><th scope="col">{s("What it compares", "किसका मिलान")}</th></tr></thead>
      <tbody>{koota_rows}<tr><td class="lp-graha">{s("Total", "कुल")}</td><td>36</td><td></td></tr></tbody>
    </table></div>
  </section>
  <section class="lp-section" style="padding-top:8px" aria-labelledby="bands-h">
    <h2 id="bands-h">{s("Reading the score", "अंकों का अर्थ")}</h2>
    <div class="lp-table-wrap"><table class="lp-table lp-wrap-cells">
      <thead><tr><th scope="col">{s("Gunas", "गुण")}</th><th scope="col">{s("Traditional verdict", "पारंपरिक निष्कर्ष")}</th></tr></thead>
      <tbody>{band_rows}</tbody>
    </table></div>
    <p class="lp-fine">{s("A score is not a verdict on two people. Matching is one traditional method; a practitioner also reads both full charts.",
                          "अंक दो लोगों पर अंतिम निर्णय नहीं हैं। मिलान एक पारंपरिक पद्धति है; ज्योतिषी दोनों की पूरी कुंडली भी देखते हैं।")}</p>
  </section>
  <section class="lp-section" style="padding-top:8px" aria-labelledby="faq-h">
    <h2 id="faq-h">{s("Questions", "प्रश्न")}</h2>
    <div class="lp-faq">{faq_html}</div>
  </section>
  <div class="lp-upsell">
    <p>{s("Want it in words? The Premium compatibility reading explains each koota for your two charts.",
          "विस्तार से पढ़ना चाहते हैं? प्रीमियम मिलान रिपोर्ट आपकी दोनों कुंडलियों के लिए हर कूट को समझाती है।")}</p>
    <a class="lp-btn lp-btn-gold lp-btn-sm" href="/login#signup">{s("Create a free account", "मुफ़्त खाता बनाएँ")}</a>
  </div>
</div>
<script src="/static/milan.js"></script>
"""


def page(lang: str, base: str) -> str:
    hi = lang == "hi"
    en_url, hi_url = f"{base}/kundli-milan", f"{base}/hi/kundli-milan"
    url = hi_url if hi else en_url
    if hi:
        title = "कुंडली मिलान: मुफ़्त 36 गुण मिलान, नाड़ी और मंगल दोष | सनातन दृष्टि"
        description = ("मुफ़्त कुंडली मिलान: वर और वधू का जन्म विवरण भरें और अष्टकूट के 36 गुण, हर कूट के अंक, "
                       "नाड़ी दोष, भकूट दोष और मंगल दोष देखें। निरयण (लाहिड़ी) गणना, बिना खाते के।")
    else:
        title = "Kundli Milan: Free 36 Guna Matching with Nadi and Mangal Dosha | Sanatan Drishti"
        description = ("Free Kundli matching by name and birth details: the 36-point Ashtakoot Guna Milan "
                       "with every koota, Nadi and Bhakoot dosha, and a Mangal dosha check, calculated "
                       "with Lahiri ayanamsa. No account needed.")
    ld: List[Dict[str, Any]] = [
        {"@context": "https://schema.org", "@type": "WebApplication", "name": title.split(" | ")[0],
         "url": url, "applicationCategory": "LifestyleApplication", "operatingSystem": "Any",
         "inLanguage": "hi-IN" if hi else "en-IN",
         "offers": {"@type": "Offer", "price": "0", "priceCurrency": "INR"}},
        _faq_ld(FAQ_HI if hi else FAQ_EN),
    ]
    alts = {"en-IN": en_url, "hi-IN": hi_url, "x-default": en_url}
    head = P._head(title, description, url, ld, lang, alts)
    if hi:
        return P._head_hi_nav(head) + _body("hi") + P._foot_hi(base)
    return head + _body("en") + P._foot(base)
