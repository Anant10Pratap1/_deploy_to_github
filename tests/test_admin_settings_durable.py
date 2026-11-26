"""
Admin settings and integrations survive a restart (docs/supabase_stage6_settings.sql), and two
fixes found by the admin end-to-end test (tests/e2e_admin_client.py):

  * a service integration whose "Auth value prefix" was cleared sent "Bearer <key>" anyway, and
    one saved with the default prefix sent "Bearer<key>" (the panel trims "Bearer " to "Bearer")
  * GET /v1/usage reported the plan's limit ("unlimited") instead of the key's own monthly limit

Runs on a real PostgreSQL with every SQL file applied (same harness as test_accounts.py).
"""

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import config  # noqa: E402
import durable  # noqa: E402
import store  # noqa: E402
import test_accounts as TA  # noqa: E402


class SettingsSurviveARestart(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.pg = TA.pg()
        if not cls.pg.ok:
            raise unittest.SkipTest(cls.pg.reason)
        cls.shim = TA.RpcShim(cls.pg)

    @classmethod
    def tearDownClass(cls):
        cls.shim.stop()

    def setUp(self):
        self.pg.sql("delete from sd_app_settings;")
        self.saved = (config.DURABLE_URL, config.DURABLE_KEY, store._DB_PATH, store._initialised,
                      config.ADMIN_TOKEN)
        config.DURABLE_URL, config.DURABLE_KEY = self.shim.url, TA.SERVICE_KEY
        config.ADMIN_TOKEN = "admin-token-for-settings-tests-0123456789"
        self.shim.mode = "ok"
        self.dir = tempfile.mkdtemp()
        self.restart("one.db")

    def tearDown(self):
        (config.DURABLE_URL, config.DURABLE_KEY, store._DB_PATH, store._initialised,
         config.ADMIN_TOKEN) = self.saved
        self.shim.mode = "ok"

    def restart(self, name):
        """A free host after a restart: the same permanent storage, a brand-new empty file."""
        store._DB_PATH = type(store._DB_PATH)(os.path.join(self.dir, name))
        store._initialised = False
        store._settings_state.update(status="not_configured", problem="", pulled_at=0.0)
        store.init()

    def test_agent_instructions_and_whatsapp_survive(self):
        import integrations
        integrations.set_system_prompt("Custom instructions for Acme.")
        integrations.set_whatsapp("+91 98765 43210", "Hello Acme")
        self.restart("two.db")
        self.assertEqual(integrations.system_prompt(), "Custom instructions for Acme.")
        self.assertEqual(integrations.whatsapp_config()["number"], "+91 98765 43210")
        self.assertEqual(store.settings_storage()["status"], "ok")

    def test_an_integration_and_its_encrypted_secret_survive(self):
        import integrations
        integrations.save("acme-orders", "http_endpoint", "Acme orders",
                          {"tool_name": "acme_lookup", "description": "Orders", "url": "https://acme.example/orders",
                           "api_key": "service-secret-123", "auth_header": "X-Client-Key", "auth_prefix": ""}, True)
        raw = self.pg.sql("select value from sd_app_settings where key = 'integration:acme-orders';")
        self.assertNotIn("service-secret-123", raw)                 # only vault ciphertext leaves the server
        self.restart("two.db")
        found = integrations.resolve("acme-orders")
        self.assertIsNotNone(found)
        self.assertEqual(found.get("api_key"), "service-secret-123")
        self.assertEqual(found.get("auth_header"), "X-Client-Key")

    def test_disable_and_delete_are_permanent_too(self):
        import integrations
        integrations.save("svc", "http_endpoint", "Svc", {"tool_name": "t", "description": "d",
                                                          "url": "https://svc.example"}, True)
        store.set_integration_enabled("svc", False)
        self.restart("two.db")
        self.assertFalse(integrations.resolve("svc").enabled)
        integrations.delete("svc")
        self.restart("three.db")
        self.assertIsNone(integrations.resolve("svc"))

    def test_first_connection_keeps_what_the_local_file_already_had(self):
        config.DURABLE_URL, config.DURABLE_KEY = "", None
        self.restart("local-only.db")
        store.set_setting("whatsapp_number", "+91 90000 00000")
        config.DURABLE_URL, config.DURABLE_KEY = self.shim.url, TA.SERVICE_KEY
        store._initialised = False
        store.init()                                                  # now connected: copied up, not lost
        self.restart("fresh.db")
        self.assertEqual(store.get_setting("whatsapp_number"), "+91 90000 00000")

    def test_storage_down_means_the_save_fails_and_nothing_changes(self):
        store.set_setting("whatsapp_number", "+91 91111 11111")
        self.shim.mode = "down"
        with self.assertRaises(store.DurableUnavailable):
            store.set_setting("whatsapp_number", "+91 92222 22222")
        self.assertEqual(store.get_setting("whatsapp_number"), "+91 91111 11111")
        self.shim.mode = "ok"
        self.restart("two.db")
        self.assertEqual(store.get_setting("whatsapp_number"), "+91 91111 11111")

    def test_missing_table_keeps_working_locally_and_says_so(self):
        saved = durable.rpc

        def missing(function, args):
            raise durable.DurableError(f"{function} failed: HTTP 404")

        durable.rpc = missing
        try:
            store.set_setting("whatsapp_number", "+91 93333 33333")       # no exception: kept locally
            self.assertEqual(store.get_setting("whatsapp_number"), "+91 93333 33333")
            self.assertEqual(store.settings_storage()["status"], "missing_schema")
        finally:
            durable.rpc = saved


class ServiceAuthHeader(unittest.TestCase):
    """What the agent sends to the business's own service."""

    def headers_for(self, values):
        import integrations
        sent = {}

        class Response:
            def raise_for_status(self):
                pass

            def iter_bytes(self):
                yield b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class Client:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def stream(self, method, url, headers=None, **kw):
                sent.update(headers or {})
                return Response()

        fake = type(sys)("httpx")
        fake.Client = Client
        saved_httpx, saved_check = sys.modules.get("httpx"), integrations.netguard.check_url
        sys.modules["httpx"] = fake
        integrations.netguard.check_url = lambda url, **k: url
        try:
            resolved = integrations.Resolved(key="svc", type="http_endpoint", label="Svc",
                                             values=dict({"url": "https://svc.example", "api_key": "abc123"}, **values))
            integrations.call_endpoint(resolved, "q")
        finally:
            integrations.netguard.check_url = saved_check
            if saved_httpx is None:
                sys.modules.pop("httpx", None)
            else:
                sys.modules["httpx"] = saved_httpx
        return sent

    def test_never_set_prefix_defaults_to_bearer(self):
        self.assertEqual(self.headers_for({})["Authorization"], "Bearer abc123")

    def test_prefix_trimmed_by_the_panel_gets_its_space_back(self):
        self.assertEqual(self.headers_for({"auth_prefix": "Bearer"})["Authorization"], "Bearer abc123")

    def test_cleared_prefix_sends_the_bare_key_in_a_custom_header(self):
        sent = self.headers_for({"auth_prefix": "", "auth_header": "X-Client-Key"})
        self.assertEqual(sent["X-Client-Key"], "abc123")

    def test_symbol_prefix_is_left_as_typed(self):
        self.assertEqual(self.headers_for({"auth_prefix": "key="})["Authorization"], "key=abc123")


class UsageReportsTheKeysOwnLimit(unittest.TestCase):

    def test_v1_usage_names_the_admin_set_limit(self):
        text = open(os.path.join(os.path.dirname(HERE), "api.py"), encoding="utf-8").read()
        body = text.split('def v1_usage(', 1)[1].split("\n\n\n", 1)[0]
        self.assertIn("monthly_limit", body)
        self.assertIn("key_limit or principal.plan.reports_per_month", body)


if __name__ == "__main__":
    unittest.main()
