"""
Stage 5 public endpoints: /api/public/sky and /api/public/kundli (no account).

Runs the real pipeline on the offline ephemeris (tests/offline_engine): the positions are
approximate there, so these tests assert agreement between the sky panel and a chart cast for
the same instant and place, the shape, the limits and the caching - never an absolute degree.
"""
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
