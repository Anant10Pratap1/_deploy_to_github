"""
The business API as a customer sees it (Stage 7): POST /v1/astrology/report, the error envelope,
request IDs, rate-limit headers, credits, usage tracking, the business OpenAPI document.

Real: the FastAPI app, API-key authentication, quotas, usage metering (SQLite), the astrology
engine (offline ephemeris stand-in for the planets). MOCKED: the language model
(llm_provider.invoke_active returns a fixed, valid 14-section reading) - this file never calls
Gemini. The real model is exercised by the portal against the live site (docs/B2B_TEST_REPORT.md).
"""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import offline_engine  # noqa: E402

offline_engine.load()

import config  # noqa: E402
import store  # noqa: E402
import test_llm_hardening as H  # noqa: E402

CUSTOMER = {"name": "Test Customer", "date_of_birth": "1995-05-15", "time_of_birth": "10:30",
            "place_of_birth": "Delhi, India", "gender": "male"}


class B2BApi(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.saved = (config.DURABLE_URL, config.DURABLE_KEY, store._DB_PATH, store._initialised,
                     config.ADMIN_TOKEN, config.API_KEY_RATE_PER_MINUTE)
        config.DURABLE_URL, config.DURABLE_KEY = "", None
        config.ADMIN_TOKEN = "admin-token-for-b2b-tests-0123456789abcdef"
        store._DB_PATH = type(store._DB_PATH)(os.path.join(tempfile.mkdtemp(), "b2b.db"))
        store._initialised = False
        store.init()
        import llm_provider
        cls.llm = llm_provider
        cls.saved_llm = (llm_provider.is_configured, llm_provider.invoke_active)
        cls.calls = []

        def model(messages, **kw):                                   # MOCK - not Gemini
            cls.calls.append(kw)
            return H.Reply(H.reading()), "mock-model"

        llm_provider.is_configured = lambda *a, **k: True
        llm_provider.invoke_active = model
        import deps
        cls.deps = deps
        cls.saved_local = deps._is_local_dev_request
        deps._is_local_dev_request = lambda request: False
        from fastapi.testclient import TestClient
        import api
        cls.api = api
        cls.client = TestClient(api.app)
        cls.engine = offline_engine.active()
        cls.engine.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.engine.__exit__(None, None, None)
        (config.DURABLE_URL, config.DURABLE_KEY, store._DB_PATH, store._initialised,
         config.ADMIN_TOKEN, config.API_KEY_RATE_PER_MINUTE) = cls.saved
        cls.llm.is_configured, cls.llm.invoke_active = cls.saved_llm
        cls.deps._is_local_dev_request = cls.saved_local

    def key(self, limit=0, label="Acme"):
        return store.create_api_key(label, "business", limit)

    def report(self, key, customer=None, language="English", **headers):
        h = {"X-API-Key": key} if key else {}
        h.update(headers)
        return self.client.post("/v1/astrology/report", headers=h,
                                json={"customer": customer or CUSTOMER, "language": language})

    # ---- success ----
    def test_a_report_comes_back_in_the_envelope_with_usage(self):
        made = self.key(limit=10)
        r = self.report(made["api_key"], dict(CUSTOMER, name="Envelope One"))
        self.assertEqual(r.status_code, 200, r.text[:300])
        body = r.json()
        self.assertTrue(body["success"])
        self.assertEqual(body["request_id"], r.headers["x-request-id"])
        self.assertGreater(len(body["data"]["report"]), 500)
        self.assertTrue(body["data"]["reading_complete"])
        self.assertIn("planets", body["data"]["chart"])
        self.assertEqual(body["data"]["customer"], {"name": "Envelope One", "gender": "male"})
        self.assertEqual(body["usage"], {"calls_this_month": 1, "monthly_limit": 10,
                                         "remaining_this_month": 9, "credits_consumed": 1})
        self.assertEqual(r.headers["x-ratelimit-limit"], str(config.API_KEY_RATE_PER_MINUTE))

    def test_hindi_by_name_or_code(self):
        made = self.key()
        for lang in ("Hindi", "hi"):
            r = self.report(made["api_key"], dict(CUSTOMER, name="Hindi " + lang), language=lang)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["data"]["language"], "hi")

    def test_the_same_request_again_is_served_from_cache_and_costs_nothing(self):
        made = self.key()
        first = self.report(made["api_key"], dict(CUSTOMER, name="Cached Customer"))
        again = self.report(made["api_key"], dict(CUSTOMER, name="Cached Customer"))
        self.assertEqual(first.json()["usage"]["credits_consumed"], 1)
        self.assertEqual(again.json()["usage"]["credits_consumed"], 0)
        self.assertEqual(again.json()["usage"]["calls_this_month"], 1)

    def test_caller_request_id_is_echoed(self):
        made = self.key()
        r = self.client.get("/v1/usage", headers={"X-API-Key": made["api_key"], "X-Request-ID": "acme-order-12345"})
        self.assertEqual(r.headers["x-request-id"], "acme-order-12345")
        r = self.client.get("/v1/usage", headers={"X-API-Key": made["api_key"], "X-Request-ID": "<script>"})
        self.assertNotEqual(r.headers["x-request-id"], "<script>")              # not reflected as given

    # ---- authentication ----
    def test_missing_invalid_and_revoked_keys(self):
        r = self.report(None)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (401, "unauthorized"))
        r = self.report("sd_live_not-a-real-key")
        self.assertEqual((r.status_code, r.json()["error"]["message"]), (401, "Invalid or revoked API key."))
        made = self.key()
        store.revoke_api_key(made["id"])
        store._drop_key_caches()
        self.assertEqual(self.report(made["api_key"]).status_code, 401)

    def test_bearer_header_works_too(self):
        made = self.key()
        r = self.client.get("/v1/usage", headers={"Authorization": "Bearer " + made["api_key"]})
        self.assertEqual(r.status_code, 200)

    # ---- bad input ----
    def test_missing_fields_are_named(self):
        made = self.key()
        r = self.client.post("/v1/astrology/report", headers={"X-API-Key": made["api_key"]},
                             json={"customer": {"name": "X"}, "language": "English"})
        self.assertEqual(r.status_code, 422)
        fields = {d["field"] for d in r.json()["error"]["details"]}
        self.assertTrue({"customer.date_of_birth", "customer.time_of_birth", "customer.place_of_birth"} <= fields)

    def test_impossible_date_unknown_place_bad_gender_and_language(self):
        made = self.key()
        r = self.report(made["api_key"], dict(CUSTOMER, date_of_birth="1995-02-31"))
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "invalid_request"))
        self.assertIn("date", r.json()["error"]["message"].lower())
        r = self.report(made["api_key"], dict(CUSTOMER, place_of_birth="Nowhere Zzqx"))
        self.assertEqual(r.status_code, 422)
        r = self.report(made["api_key"], dict(CUSTOMER, gender="robot"))
        self.assertEqual(r.status_code, 422)
        r = self.report(made["api_key"], language="Klingon")
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "unsupported_language"))

    def test_failed_calls_are_tracked_but_not_charged(self):
        made = self.key(limit=3)
        self.report(made["api_key"], dict(CUSTOMER, date_of_birth="1995-02-31"))
        summary = store.key_month_summary(f"key:{made['id']}")
        self.assertEqual(summary, {"ok": 0, "failed": 1})
        self.assertEqual(store.usage_this_month(f"key:{made['id']}"), 0)

    def test_unknown_v1_endpoint_is_an_enveloped_404(self):
        r = self.client.get("/v1/nothing-here")
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (404, "not_found"))
        self.assertTrue(r.json()["request_id"])
        self.assertEqual(self.client.get("/no-such-page-xyz").status_code, 404)    # website 404 unchanged

    # ---- limits ----
    def test_monthly_limit_is_enforced(self):
        made = self.key(limit=2)
        for n in range(2):
            self.assertEqual(self.report(made["api_key"], dict(CUSTOMER, name=f"Limit {n}")).status_code, 200)
        r = self.report(made["api_key"], dict(CUSTOMER, name="Limit 3"))
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (429, "monthly_limit_reached"))

    def test_per_minute_rate_limit_with_headers(self):
        config.API_KEY_RATE_PER_MINUTE = 3
        try:
            made = self.key()
            codes = [self.client.get("/v1/usage", headers={"X-API-Key": made["api_key"]}) for _ in range(4)]
            self.assertEqual([c.status_code for c in codes], [200, 200, 200, 429])
            self.assertEqual(codes[0].headers["x-ratelimit-remaining"], "2")
            self.assertIn("retry-after", codes[3].headers)
            r = self.report(made["api_key"])
            self.assertEqual(r.json()["error"]["code"], "rate_limited")
        finally:
            config.API_KEY_RATE_PER_MINUTE = self.saved[5]

    # ---- cross-origin + docs ----
    def test_browser_on_another_site_can_read_the_request_id(self):
        made = self.key()
        r = self.client.get("/v1/usage", headers={"X-API-Key": made["api_key"], "Origin": "https://shop.example"})
        exposed = r.headers.get("access-control-expose-headers", "").lower()
        self.assertIn("x-request-id", exposed)
        self.assertIn("x-ratelimit-remaining", exposed)

    def test_business_openapi_lists_only_business_routes(self):
        doc = self.client.get("/v1/openapi.json").json()
        paths = set(doc["paths"])
        self.assertIn("/v1/astrology/report", paths)
        self.assertTrue(all(p.startswith("/v1/") or p == "/api/health" for p in paths), paths)
        self.assertNotIn("Admin", str(doc["components"]["schemas"].keys()))
        self.assertEqual(doc["components"]["securitySchemes"]["ApiKey"]["name"], "X-API-Key")
        self.assertEqual(self.client.get("/developers").status_code, 200)

    def test_no_model_key_ever_appears_in_a_response(self):
        config.GEMINI_API_KEY, saved = "AIza-test-secret-value-never-shown", config.GEMINI_API_KEY
        try:
            made = self.key()
            r = self.report(made["api_key"], dict(CUSTOMER, name="Secret Check"))
            self.assertNotIn("AIza-test-secret-value-never-shown", r.text)
        finally:
            config.GEMINI_API_KEY = saved

    def test_admin_key_list_shows_this_months_ok_and_failed(self):
        made = self.key(label="Counted Co")
        self.report(made["api_key"], dict(CUSTOMER, name="Counted"))
        self.report(made["api_key"], dict(CUSTOMER, date_of_birth="1995-02-31"))
        keys = self.client.get("/admin/keys", headers={"X-Admin-Token": config.ADMIN_TOKEN}).json()["keys"]
        row = next(k for k in keys if k["id"] == made["id"])
        self.assertEqual((row["calls_this_month"], row["failed_this_month"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
