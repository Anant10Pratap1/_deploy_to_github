"""
Stage 5 public endpoints: /api/public/sky and /api/public/kundli (no account).

Runs the real pipeline on the offline ephemeris (tests/offline_engine): the positions are
approximate there, so these tests assert agreement between the sky panel and a chart cast for
the same instant and place, the shape, the limits and the caching - never an absolute degree.
"""
import json
import os
import sys
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import offline_engine  # noqa: E402

try:
    import fastapi  # noqa: F401
    HAVE_FASTAPI = True
except Exception:
    HAVE_FASTAPI = False

DELHI = (28.6139, 77.2090)
FORBIDDEN_IN_PUBLIC = ("dasha", "numerology", "yogas", "reading", "deep_analysis", "traditional")


class SkyEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = offline_engine.load()

    def sky(self, when, lat=None, lon=None):
        with offline_engine.active():
            return self.service.compute_sky(when, lat, lon)

    def test_the_sky_agrees_with_a_chart_cast_for_the_same_instant_and_place(self):
        when = datetime(2026, 11, 20, 4, 30, tzinfo=timezone.utc)          # 10:00 IST
        sky = self.sky(when, *DELHI)
        with offline_engine.active():
            chart = self.service.compute_chart("Same Instant", "20-11-2026", "10:00 AM", "Delhi, India")
        self.assertAlmostEqual(sky["ayanamsa"]["degrees"], chart["ayanamsa"], places=5)
        for p in sky["planets"]:
            c = chart["planets"][p["key"]]
            self.assertAlmostEqual(p["sidereal_longitude"], c["sidereal"], places=3, msg=p["key"])
            self.assertEqual(p["sign"], c["sign"], p["key"])
            self.assertEqual(p["nakshatra"], c["nakshatra"]["name"], p["key"])
            self.assertEqual(p["house_from_lagna"], c["house"], p["key"])
        self.assertEqual(sky["lagna"]["sign"], chart["ascendant"]["sign"])
        self.assertAlmostEqual(sky["lagna"]["sidereal_longitude"], chart["ascendant"]["sidereal_longitude"], places=3)

    def test_shape_method_and_instant(self):
        when = datetime(2026, 11, 20, 4, 30, 17, 999, tzinfo=timezone.utc)
        sky = self.sky(when)
        self.assertEqual(sky["computed_at"], "2026-11-20T04:30:17Z")
        self.assertEqual(sky["observer"]["name"], "Ujjain, India")
        self.assertEqual([p["key"] for p in sky["planets"]],
                         ["sun", "moon", "mars", "mercury", "jupiter", "venus", "saturn", "rahu", "ketu"])
        rahu, ketu = sky["planets"][7], sky["planets"][8]
        self.assertAlmostEqual((ketu["sidereal_longitude"] - rahu["sidereal_longitude"]) % 360, 180.0, places=3)
        self.assertTrue(rahu["retrograde"] and ketu["retrograde"])
        self.assertNotIn("Rahu", sky["retrograde_now"])
        for key in ("tithi", "paksha", "nakshatra", "yoga", "karana", "vara"):
            self.assertIn(key, sky["panchang"])
        self.assertEqual(sky["moon"]["nakshatra"], sky["panchang"]["nakshatra"])
        self.assertIn("Lahiri", sky["ayanamsa"]["system"])
        self.assertTrue(23.5 < sky["ayanamsa"]["degrees"] < 24.5)      # Lahiri in 2026 is about 24.2
        for p in sky["planets"]:
            self.assertTrue(0 <= p["degree"] < 30 and 1 <= p["pada"] <= 4 and 1 <= p["house_from_lagna"] <= 12)
        self.assertIn("whole sign", sky["method"]["houses"])

    def test_polar_observers_are_refused(self):
        with self.assertRaises(self.service.ChartError):
            self.sky(datetime(2026, 11, 20, tzinfo=timezone.utc), 70.0, 20.0)

    def test_rashifal_counts_houses_and_uses_the_members_table(self):
        import rashifal
        import horoscope
        fallback = {"sun": {3, 6, 10, 11}, "mars": {3, 6, 10, 11}, "mercury": {2, 4, 6, 8, 10, 11},
                    "jupiter": {2, 5, 7, 9, 11}, "venus": {1, 2, 3, 4, 5, 8, 9, 11, 12},
                    "saturn": {3, 6, 11}, "rahu": {3, 6, 11}, "ketu": {3, 6, 10, 11}}
        self.assertEqual(horoscope.FAVORABLE_HOUSES_FROM_MOON, fallback)    # the copy in rashifal stays in step
        planets = [{"key": k, "name": k.title(), "sign": s, "retrograde": False} for k, s in (
            ("sun", "Scorpio"), ("moon", "Pisces"), ("mars", "Leo"), ("mercury", "Libra"), ("jupiter", "Leo"),
            ("venus", "Libra"), ("saturn", "Pisces"), ("rahu", "Aquarius"), ("ketu", "Leo"))]
        aries = rashifal.for_sign("Aries", planets)
        h = {t["key"]: t for t in aries["transits"]}
        self.assertEqual(h["sun"]["house"], 8)          # Aries -> Scorpio
        self.assertFalse(h["sun"]["favourable"])
        self.assertEqual(h["jupiter"]["house"], 5)
        self.assertTrue(h["jupiter"]["favourable"])
        self.assertEqual(h["moon"]["house"], 12)
        self.assertIsNone(h["moon"]["favourable"])
        leo = rashifal.for_sign("Leo", planets)
        self.assertTrue(leo["chandrashtama"])            # Pisces is the 8th from Leo
        self.assertEqual(aries["rashi"], "Mesha")

    def test_dms(self):
        self.assertEqual(self.service._dms(12.5), "12°30′00″")
        self.assertEqual(self.service._dms(0.0001), "0°00′00″")
        self.assertEqual(self.service._dms(29.99999), "30°00′00″")


@unittest.skipUnless(HAVE_FASTAPI, "fastapi not installed (route tests run where it is)")
class PublicRoutes(unittest.TestCase):
    def setUp(self):
        offline_engine.load()
        import api
        import deps
        import public_routes
        from fastapi.testclient import TestClient
        self.deps, self.pr = deps, public_routes
        self._local = deps._is_local_dev_request
        deps._is_local_dev_request = lambda request: False
        deps._WINDOWS = deps.ratelimit.SlidingWindow()
        public_routes._sky_cache.clear()
        self.client = TestClient(api.app, base_url="https://testserver")
        self.active = offline_engine.active()
        self.active.__enter__()

    def tearDown(self):
        self.active.__exit__(None, None, None)
        self.deps._is_local_dev_request = self._local

    def test_sky_is_public_cached_and_limited(self):
        first = self.client.get("/api/public/sky")
        self.assertEqual(first.status_code, 200, first.text)
        body = first.json()
        self.assertEqual(len(body["planets"]), 9)
        self.assertEqual(body["cache_seconds"], 60)
        again = self.client.get("/api/public/sky").json()
        self.assertEqual(again["computed_at"], body["computed_at"])             # served from the cache
        self.assertNotIn("set-cookie", first.headers)
        codes = [self.client.get("/api/public/sky").status_code for _ in range(70)]
        self.assertIn(429, codes)

    def test_sky_custom_observer_is_rounded_and_validated(self):
        a = self.client.get("/api/public/sky", params={"lat": 28.61391, "lon": 77.20901}).json()
        b = self.client.get("/api/public/sky", params={"lat": 28.6142, "lon": 77.2094}).json()
        self.assertEqual(a["computed_at"], b["computed_at"])
        self.assertEqual(a["observer"]["latitude"], 28.61)
        self.assertEqual(self.client.get("/api/public/sky", params={"lat": 80, "lon": 10}).status_code, 422)
        self.assertEqual(self.client.get("/api/public/sky", params={"lat": 20}).status_code, 422)

    def test_public_kundli_is_calculation_only_and_limited(self):
        birth = {"name": "Visitor", "date_of_birth": "15-05-1990", "birth_time": "10:00 AM",
                 "birth_place": "Lucknow, India"}
        reply = self.client.post("/api/public/kundli", json=birth)
        self.assertEqual(reply.status_code, 200, reply.text)
        body = reply.json()
        for key in ("ascendant", "planets", "houses", "birth_profile", "ayanamsa", "moon"):
            self.assertIn(key, body)
        for key in FORBIDDEN_IN_PUBLIC:
            self.assertNotIn(key, body)
        self.assertEqual(body["access"]["kind"], "public")
        self.assertEqual(body["moon"]["rashi"], body["planets"]["moon"]["sign"])
        bad = self.client.post("/api/public/kundli", json=dict(birth, birth_place="Atlantis"))
        self.assertEqual(bad.status_code, 422)
        codes = [self.client.post("/api/public/kundli", json=birth).status_code for _ in range(12)]
        self.assertIn(429, codes)

    def test_no_model_and_no_database_are_touched(self):
        import durable
        import llm_provider
        calls = []
        saved_rpc, saved_call = durable.rpc, getattr(llm_provider, "generate", None)
        durable.rpc = lambda *a, **k: calls.append("db")
        if saved_call:
            llm_provider.generate = lambda *a, **k: calls.append("llm")
        try:
            self.client.get("/api/public/sky")
            self.client.post("/api/public/kundli", json={"date_of_birth": "15-05-1990", "birth_time": "10:00",
                                                         "birth_place": "Delhi, India"})
        finally:
            durable.rpc = saved_rpc
            if saved_call:
                llm_provider.generate = saved_call
        self.assertEqual(calls, [])

    def test_todays_timings_default_place(self):
        reply = self.client.get("/api/public/panchang")
        self.assertEqual(reply.status_code, 200, reply.text)
        p = reply.json()
        for key in ("sunrise", "sunset", "rahu_kaal", "yamaganda", "gulika_kaal", "abhijit_muhurta",
                    "brahma_muhurta", "choghadiya", "hora", "good_windows", "now", "vara", "method"):
            self.assertIn(key, p)
        self.assertEqual(p["observer"]["name"], "Ujjain, India")
        self.assertEqual(p["time_zone"], "Asia/Kolkata")
        self.assertTrue(p["sunrise"].endswith("+05:30"))
        self.assertEqual(len(p["choghadiya"]["day"]), 8)
        self.assertEqual(len(p["hora"]), 24)
        self.assertIn("rahu_kaal_now", p["now"])
        # The Vedic day: the request instant lies between that day's sunrise and the next sunrise.
        from datetime import datetime as dt
        now = dt.fromisoformat(p["computed_at"].replace("Z", "+00:00"))
        self.assertTrue(dt.fromisoformat(p["sunrise"]) <= now < dt.fromisoformat(p["next_sunrise"]))

    def test_todays_timings_custom_place_and_validation(self):
        saved = self.pr._time_zone_for
        self.pr._time_zone_for = lambda lat, lon: "Europe/London"
        try:
            p = self.client.get("/api/public/panchang", params={"lat": 51.507, "lon": -0.128}).json()
        finally:
            self.pr._time_zone_for = saved
        self.assertEqual(p["time_zone"], "Europe/London")
        self.assertEqual(p["observer"]["latitude"], 51.51)
        self.assertEqual(self.client.get("/api/public/panchang", params={"lat": 70, "lon": 10}).status_code, 422)
        self.assertEqual(self.client.get("/api/public/panchang", params={"lon": 10}).status_code, 422)

    def test_rashifal_for_all_twelve_signs(self):
        reply = self.client.get("/api/public/rashifal")
        self.assertEqual(reply.status_code, 200, reply.text)
        r = reply.json()
        self.assertEqual(len(r["signs"]), 12)
        sky = self.client.get("/api/public/sky").json()
        self.assertEqual(r["computed_at"], sky["computed_at"])           # same calculation, from the cache
        moon_sign = next(p["sign"] for p in sky["planets"] if p["key"] == "moon")
        own = next(s for s in r["signs"] if s["moon_sign"] == moon_sign)
        self.assertEqual(own["moon_house"], 1)                            # Moon over its own sign = 1st
        for s in r["signs"]:
            self.assertEqual(len(s["transits"]), 9)
            self.assertEqual(s["chandrashtama"], s["moon_house"] == 8)
            houses = {t["key"]: t["house"] for t in s["transits"]}
            self.assertEqual((houses["ketu"] - houses["rahu"]) % 12, 6)    # nodes are 7 houses apart

    def test_rashifal_pages_are_server_rendered_for_search_engines(self):
        import re as _re
        import rashifal
        self.pr._page_cache.clear()
        index = self.client.get("/rashifal")
        self.assertEqual(index.status_code, 200)
        self.assertIn("text/html", index.headers["content-type"])
        self.assertIn("max-age=600", index.headers["cache-control"])
        for slug in rashifal.SLUGS:
            self.assertIn(f'href="/rashifal/{slug}"', index.text)
        page = self.client.get("/rashifal/simha-leo")
        self.assertEqual(page.status_code, 200)
        t = page.text
        # The content is in the HTML itself (not built by JavaScript): title, h1, the table, the notes.
        self.assertRegex(t, r"<title>Simha \(Leo\) Rashifal Today, \d{1,2} \w+ 20\d\d")
        self.assertIn("सिंह राशिफल", t)
        self.assertIn('<link rel="canonical" href="https://testserver/rashifal/simha-leo">', t)
        self.assertRegex(t, r'<meta name="description" content="Simha \(Leo\) daily rashifal for')
        self.assertEqual(len(_re.findall(r"<tr><td class=\"lp-graha\">", t)), 9)
        self.assertIn("Graha by graha", t)
        self.assertIn("Today's Panchang", t)
        self.assertIn("Rahu Kaal", t)
        ld = _re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, _re.S)
        self.assertEqual(len(ld), 2)
        article = json.loads(ld[0])
        self.assertEqual(article["@type"], "Article")
        self.assertTrue(article["dateModified"].endswith("Z"))
        self.assertEqual(len(_re.findall(r'class="lp-rashi-btn" href="/rashifal/', t)), 11)   # the other signs
        self.assertRegex(t, r'/static/landing\.css\?v=[0-9a-f]{10}')                          # fingerprinted
        # The page agrees with the API for the same sky.
        r = self.client.get("/api/public/rashifal").json()
        leo = next(s for s in r["signs"] if s["moon_sign"] == "Leo")
        self.assertIn(leo["score"].capitalize(), t)
        self.assertEqual("Chandrashtama today" in t, leo["chandrashtama"])

    def test_rashifal_page_addresses(self):
        r = self.client.get("/rashifal/aries", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (301, "/rashifal/mesha-aries"))
        r = self.client.get("/rashifal/Meena", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (301, "/rashifal/meena-pisces"))
        self.assertEqual(self.client.get("/rashifal/atlantis").status_code, 404)
        self.assertEqual(self.client.get("/rashifal/%3Cscript%3E").status_code, 404)
        sitemap = self.client.get("/sitemap.xml").text
        self.assertIn("/rashifal</loc>", sitemap)
        self.assertEqual(sitemap.count("/rashifal/") - sitemap.count("/hi/rashifal/"), 12)
        self.assertEqual(sitemap.count("/hi/rashifal/"), 12)
        self.assertIn("/hi/rashifal</loc>", sitemap)
        self.assertIn("<changefreq>daily</changefreq>", sitemap)

    def test_hindi_rashifal_pages(self):
        import re as _re
        import rashifal
        self.pr._page_cache.clear()
        index = self.client.get("/hi/rashifal")
        self.assertEqual(index.status_code, 200)
        ti = index.text
        self.assertIn('<html lang="hi">', ti)
        self.assertRegex(ti, r"<title>आज का राशिफल, \d{1,2} [^\x00-\x7f]+ 20\d\d")
        for slug in rashifal.SLUGS:
            self.assertIn(f'href="/hi/rashifal/{slug}"', ti)
        self.assertIn('hreflang="en-IN" href="https://testserver/rashifal"', ti)
        page = self.client.get("/hi/rashifal/simha-leo")
        self.assertEqual(page.status_code, 200)
        t = page.text
        self.assertIn('<html lang="hi">', t)
        self.assertRegex(t, r"<title>सिंह राशिफल आज, \d{1,2} ")
        self.assertIn('<link rel="canonical" href="https://testserver/hi/rashifal/simha-leo">', t)
        self.assertIn('<meta property="og:locale" content="hi_IN">', t)
        # hreflang pairs point both ways
        self.assertIn('hreflang="en-IN" href="https://testserver/rashifal/simha-leo"', t)
        self.assertIn('hreflang="hi-IN" href="https://testserver/hi/rashifal/simha-leo"', t)
        en = self.client.get("/rashifal/simha-leo").text
        self.assertIn('hreflang="hi-IN" href="https://testserver/hi/rashifal/simha-leo"', en)
        self.assertIn('href="/hi/rashifal/simha-leo"', en)
        # Hindi content, same nine grahas, Hindi menu and footer
        self.assertEqual(len(_re.findall(r'<tr><td class="lp-graha">', t)), 9)
        for word in ("ग्रहवार विवरण", "आज का पंचांग", "राहु काल", "मुफ़्त कुंडली", "मीन राशिफल"):
            self.assertIn(word, t)
        self.assertNotIn("Sky now", t)
        self.assertEqual(len(_re.findall(r'class="lp-rashi-btn" href="/hi/rashifal/', t)), 11)
        ld = json.loads(_re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, _re.S)[0])
        self.assertEqual(ld["inLanguage"], "hi-IN")
        # The Hindi verdicts follow the same calculation as the API.
        leo = next(s for s in self.client.get("/api/public/rashifal").json()["signs"] if s["moon_sign"] == "Leo")
        self.assertEqual("आज चंद्राष्टम है" in t, leo["chandrashtama"])
        # addresses
        r = self.client.get("/hi/rashifal/leo", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (301, "/hi/rashifal/simha-leo"))
        r = self.client.get("/hi/rashifal/%E0%A4%AE%E0%A5%87%E0%A4%B7", follow_redirects=False)   # मेष
        self.assertEqual((r.status_code, r.headers["location"]), (301, "/hi/rashifal/mesha-aries"))
        self.assertEqual(self.client.get("/hi/rashifal/atlantis").status_code, 404)

    MATCH = {"boy": {"name": "Ram", "date_of_birth": "1990-05-15", "birth_time": "10:00", "birth_place": "Delhi, India"},
             "girl": {"name": "Sita", "date_of_birth": "1992-08-20", "birth_time": "06:30", "birth_place": "Lucknow, India"}}

    def test_public_guna_milan_matches_the_engine(self):
        import astro_service
        import guna_milan
        reply = self.client.post("/api/public/guna-milan", json=self.MATCH)
        self.assertEqual(reply.status_code, 200, reply.text)
        r = reply.json()
        self.assertEqual([k["name"] for k in r["kootas"]],
                         ["Varna", "Vashya", "Tara", "Yoni", "Graha Maitri", "Gana", "Bhakoot", "Nadi"])
        self.assertEqual(sum(k["max"] for k in r["kootas"]), 36)
        self.assertEqual(r["total_points"], round(sum(k["points"] for k in r["kootas"]), 1))
        # Same answer as the engine called directly with the same births.
        b, g = self.MATCH["boy"], self.MATCH["girl"]
        direct = guna_milan.compute_guna_milan(
            astro_service.compute_chart("Ram", b["date_of_birth"], b["birth_time"], b["birth_place"]),
            astro_service.compute_chart("Sita", g["date_of_birth"], g["birth_time"], g["birth_place"]))
        self.assertEqual(r["total_points"], direct["total_points"])
        self.assertEqual(r["verdict"], direct["verdict"])
        self.assertEqual(r["boy"]["moon_sign"], direct["groom"]["moon_sign"])
        self.assertEqual(r["girl"]["nakshatra"], direct["bride"]["moon_nakshatra"])
        for who in ("boy", "girl"):
            md = r[who]["mangal_dosha"]
            self.assertEqual(md["present_from_lagna"], md["from_lagna"] in (1, 2, 4, 7, 8, 12))
            self.assertIn("resolved_place", r[who]["birth"])
            for key in FORBIDDEN_IN_PUBLIC:
                self.assertNotIn(key, r[who])
        self.assertEqual(r["access"]["kind"], "public")

    def test_public_guna_milan_errors_and_limits(self):
        bad = dict(self.MATCH, girl=dict(self.MATCH["girl"], birth_place="Atlantis"))
        reply = self.client.post("/api/public/guna-milan", json=bad)
        self.assertEqual(reply.status_code, 422)
        self.assertIn("girl", reply.json()["detail"])
        self.assertEqual(self.client.post("/api/public/guna-milan", json={"boy": self.MATCH["boy"]}).status_code, 422)
        codes = [self.client.post("/api/public/guna-milan", json=self.MATCH).status_code for _ in range(12)]
        self.assertIn(429, codes)

    def test_guna_milan_touches_no_model_and_no_database(self):
        import durable
        import llm_provider
        calls = []
        saved_rpc, saved_call = durable.rpc, getattr(llm_provider, "generate", None)
        durable.rpc = lambda *a, **k: calls.append("db")
        if saved_call:
            llm_provider.generate = lambda *a, **k: calls.append("llm")
        try:
            self.assertEqual(self.client.post("/api/public/guna-milan", json=self.MATCH).status_code, 200)
        finally:
            durable.rpc = saved_rpc
            if saved_call:
                llm_provider.generate = saved_call
        self.assertEqual(calls, [])

    def test_kundli_milan_pages(self):
        import re as _re
        self.pr._page_cache.clear()
        en = self.client.get("/kundli-milan")
        hi = self.client.get("/hi/kundli-milan")
        self.assertEqual((en.status_code, hi.status_code), (200, 200))
        self.assertIn("max-age=600", en.headers["cache-control"])
        self.assertIn("<title>Kundli Milan: Free 36 Guna Matching", en.text)
        self.assertIn('<html lang="hi">', hi.text)
        self.assertIn("<title>कुंडली मिलान", hi.text)
        for t in (en.text, hi.text):
            self.assertIn('hreflang="en-IN" href="https://testserver/kundli-milan"', t)
            self.assertIn('hreflang="hi-IN" href="https://testserver/hi/kundli-milan"', t)
            self.assertIn('id="milan-form"', t)
            self.assertRegex(t, r'/static/milan\.js\?v=[0-9a-f]{10}')
            self.assertEqual(len(_re.findall(r'<input id="[bg]-(?:name|date|time|place)"', t)), 8)
            ld = [json.loads(x) for x in _re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, _re.S)]
            self.assertEqual([x["@type"] for x in ld], ["WebApplication", "FAQPage"])
            self.assertEqual(len(ld[1]["mainEntity"]), 5)
        self.assertIn('<link rel="canonical" href="https://testserver/hi/kundli-milan">', hi.text)
        self.assertIn("नाड़ी", hi.text)
        self.assertNotIn("Sky now", hi.text)
        # The score bands on the page are the engine's own thresholds.
        import guna_milan
        for points, band in ((17.5, "Not recommended"), (18, "Workable"), (24.5, "Workable"),
                             (25, "Good"), (32.5, "Good"), (33, "Excellent")):
            self.assertTrue(guna_milan._verdict(points).startswith(band), points)
        for label in ("Below 18", "18 to 24.5", "25 to 32.5", "33 to 36"):
            self.assertIn(label, en.text)
        sitemap = self.client.get("/sitemap.xml").text
        self.assertIn("/kundli-milan</loc>", sitemap)
        self.assertIn("/hi/kundli-milan</loc>", sitemap)
        self.assertIn('href="/kundli-milan"', self.client.get("/").text)

    def test_the_landing_page_shows_the_ai_astrologer(self):
        page = self.client.get("/").text
        self.assertIn('id="astrologer"', page)
        self.assertIn('class="lp-nav-ai" href="/app#astrologer"', page)
        self.assertIn('href="#astrologer"', page)                      # the hero button
        self.assertIn('data-free="ai"', page)
        self.assertEqual(self.client.get("/api/public/catalog").json()["free"]["ai_answers"], 10)
        self.pr._page_cache.clear()
        for path in ("/rashifal", "/hi/rashifal", "/kundli-milan", "/hi/kundli-milan"):
            self.assertIn('href="/app#astrologer"', self.client.get(path).text, path)

    def test_the_landing_page_is_long_form(self):
        page = self.client.get("/").text
        for marker in ('class="lp-quick-grid"', 'id="astrologer"', 'id="dasha"', 'id="sky"', 'id="panchang"', 'id="rashifal"',
                       'id="kundli"', 'id="matching"', 'id="features"', 'id="reports"', 'id="numerology"', 'id="plans"',
                       'aria-labelledby="faq-h"', 'aria-labelledby="why-h"', "Discover the wisdom written in your cosmic blueprint"):
            self.assertIn(marker, page)
        self.assertEqual(page.count("In development"), 3)              # the modules not built yet say so

    def test_health_keeps_the_sky_warm(self):
        import time as _time
        self.pr._sky_cache.clear()
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        for _ in range(50):                                     # the warm-up runs in a thread
            if (None, None) in self.pr._sky_cache:
                break
            _time.sleep(0.1)
        self.assertIn((None, None), self.pr._sky_cache)
        self.assertFalse(self.pr.warm_sky())                    # fresh: nothing to do
        first = self.client.get("/api/public/sky").json()
        self.assertEqual(first["computed_at"], self.pr._sky_cache[(None, None)][1]["computed_at"])


if __name__ == "__main__":
    unittest.main()
