"""
Stage 2 / Batch A security tests: visitor identity, local-dev bypass,
placeholder credentials. Each fix has positive AND negative cases.

Run with:  python tests/run_all_tests.py
"""
import importlib
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import helpers  # noqa: F401  (sets sys.path like the other tests)

import clientip
import config
from casecount import case


class FakeHeaders(dict):
    """Case-insensitive .get like Starlette's Headers."""
    def get(self, key, default=None):
        for k, v in self.items():
            if k.lower() == key.lower():
                return v
        return default


def req(host="10.0.0.5", **headers):
    h = FakeHeaders({k.replace("_", "-"): v for k, v in headers.items()})
    return SimpleNamespace(client=SimpleNamespace(host=host), headers=h)


class ClientIp(unittest.TestCase):
    def test_no_proxy_uses_socket_peer(self):
        r = req("203.0.113.9", x_forwarded_for="1.2.3.4")
        self.assertEqual(clientip.client_ip(r, hops=0), "203.0.113.9")

    def test_one_hop_reads_rightmost_entry(self):
        r = req("10.0.0.5", x_forwarded_for="198.51.100.7")
        self.assertEqual(clientip.client_ip(r, hops=1), "198.51.100.7")

    def test_forged_left_entries_are_ignored(self):
        # attacker prepends; our proxy appended the real address on the right
        r = req("10.0.0.5", x_forwarded_for="9.9.9.9, 1.1.1.1, 198.51.100.7")
        self.assertEqual(clientip.client_ip(r, hops=1), "198.51.100.7")

    def test_fresh_forgery_each_request_does_not_change_identity(self):
        real = "198.51.100.7"
        ids = {
            clientip.client_id(
                req("10.0.0.5", x_forwarded_for=f"{i}.{i}.{i}.{i}, {real}"),
                hops=1)
            for i in range(1, 200)
        }
        self.assertEqual(ids, {f"anon:{real}"})

    def test_two_hops(self):
        r = req("10.0.0.5", x_forwarded_for="forged, 198.51.100.7, 172.16.0.1")
        self.assertEqual(clientip.client_ip(r, hops=2), "198.51.100.7")

    def test_short_header_falls_back_to_peer(self):
        r = req("10.0.0.5", x_forwarded_for="198.51.100.7")
        self.assertEqual(clientip.client_ip(r, hops=2), "10.0.0.5")

    def test_missing_header_falls_back_to_peer(self):
        self.assertEqual(clientip.client_ip(req("10.0.0.5"), hops=1), "10.0.0.5")

    def test_garbage_entry_falls_back_to_peer(self):
        for bad in ("not-an-ip", "999.1.1.1", "'; DROP TABLE usage;--", "<script>"):
            r = req("10.0.0.5", x_forwarded_for=bad)
            case(self, clientip.client_ip(r, hops=1) == "10.0.0.5", bad)

    def test_ipv6_is_normalised(self):
        r = req("10.0.0.5", x_forwarded_for="2001:0db8:0000:0000:0000:0000:0000:0001")
        self.assertEqual(clientip.client_ip(r, hops=1), "2001:db8::1")

    def test_header_name_case_insensitive(self):
        r = SimpleNamespace(client=SimpleNamespace(host="10.0.0.5"),
                            headers=FakeHeaders({"X-FORWARDED-FOR": "198.51.100.7"}))
        self.assertEqual(clientip.client_ip(r, hops=1), "198.51.100.7")

    def test_no_client_object(self):
        r = SimpleNamespace(client=None, headers=FakeHeaders())
        self.assertEqual(clientip.client_ip(r, hops=0), "unknown")


class LocalDevBypass(unittest.TestCase):
    """C1: 'X-Forwarded-For: 127.0.0.1' must never grant the unmetered plan."""

    def test_genuine_local_browser_still_gets_dev_plan(self):
        self.assertTrue(clientip.is_local_dev_request(req("127.0.0.1"), public=False))
        self.assertTrue(clientip.is_local_dev_request(req("::1"), public=False))

    def test_public_deployment_never_local(self):
        self.assertFalse(clientip.is_local_dev_request(req("127.0.0.1"), public=True))

    def test_any_forwarding_header_disables_it(self):
        for header in clientip.FORWARDING_HEADERS:
            r = req("127.0.0.1", **{header.replace("-", "_"): "127.0.0.1"})
            case(self, not clientip.is_local_dev_request(r, public=False), header)

    def test_forged_loopback_via_xff_on_unset_config(self):
        # the exact Stage 1 attack: fresh Render deploy, header forged
        r = req("10.0.0.5", x_forwarded_for="127.0.0.1")
        self.assertFalse(clientip.is_local_dev_request(r, public=False))

    def test_non_local_peer_is_not_local(self):
        for host in ("10.0.0.5", "172.17.0.1", "203.0.113.9", "unknown"):
            case(self, not clientip.is_local_dev_request(req(host), public=False), host)


class PlaceholderCredentials(unittest.TestCase):
    def test_template_values_are_placeholders(self):
        for v in ("change-me-to-something-long-and-random", "your-google-ai-studio-key",
                  "paste-your-google-ai-studio-key-here", "https://yourdomain.com",
                  "<generate one>", "sk-...", "", "   ", None, "admin", "password",
                  "changeme", "CHANGE_ME_PLEASE", "xxxxxxxxxxxxxxxxxxxxxxxx",
                  "example-token-abcdefghijklmnop"):
            case(self, config.is_placeholder(v), repr(v))

    def test_real_looking_tokens_are_not_placeholders(self):
        import secrets
        for _ in range(500):
            tok = secrets.token_urlsafe(30)
            case(self, not config.is_placeholder(tok), "random token flagged")
        self.assertFalse(config.is_placeholder("Zk3pQ9vL2mXc8RtYb1WnHf7JdAe5"))

    def _reload(self, **env):
        keys = ("ADMIN_TOKEN", "PUBLIC_BASE_URL", "PUBLIC_DEPLOYMENT", "RENDER",
                "RENDER_EXTERNAL_URL", "GEMINI_API_KEY", "GOOGLE_API_KEY",
                "SD_TRUSTED_PROXY_HOPS")
        saved = {k: os.environ.get(k) for k in keys}
        try:
            for k in keys:
                os.environ.pop(k, None)
            os.environ.update(env)
            # load_dotenv must not repopulate from a stray .env
            import dotenv
            orig = dotenv.load_dotenv
            dotenv.load_dotenv = lambda *a, **k: False
            try:
                return importlib.reload(config)
            finally:
                dotenv.load_dotenv = orig
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def tearDown(self):
        importlib.reload(config)

    def test_placeholder_admin_token_keeps_panel_closed_everywhere(self):
        c = self._reload(ADMIN_TOKEN="change-me-to-something-long-and-random")
        self.assertTrue(c.admin_token_is_weak())          # 38 chars, still refused
        c = self._reload(ADMIN_TOKEN="change-me-to-something-long-and-random",
                         PUBLIC_DEPLOYMENT="true")
        self.assertTrue(c.admin_token_is_weak())

    def test_strong_token_is_accepted(self):
        c = self._reload(ADMIN_TOKEN="Zk3pQ9vL2mXc8RtYb1WnHf7JdAe5Ug6s", PUBLIC_DEPLOYMENT="true")
        self.assertFalse(c.admin_token_is_weak())

    def test_short_token_refused_when_public_only(self):
        c = self._reload(ADMIN_TOKEN="Zk3pQ9vL2mXc8R")
        self.assertFalse(c.admin_token_is_weak())          # laptop: allowed
        c = self._reload(ADMIN_TOKEN="Zk3pQ9vL2mXc8R", PUBLIC_DEPLOYMENT="true")
        self.assertTrue(c.admin_token_is_weak())

    def test_placeholder_gemini_key_is_not_configured(self):
        c = self._reload(GEMINI_API_KEY="your-google-ai-studio-key")
        self.assertFalse(c.gemini_is_configured())
        c = self._reload(GEMINI_API_KEY="AIzaSyD-realLookingKey0123456789abcdefghij")
        self.assertTrue(c.gemini_is_configured())

    def test_placeholder_public_url_means_not_public(self):
        c = self._reload(PUBLIC_BASE_URL="https://yourdomain.com")
        self.assertFalse(c.is_public_deployment())
        self.assertEqual(c.TRUSTED_PROXY_HOPS, 0)

    def test_render_is_public_without_any_other_variable(self):
        """C1 enabler: a fresh Render deploy has RENDER=true and nothing else."""
        c = self._reload(RENDER="true")
        self.assertTrue(c.is_public_deployment())
        self.assertEqual(c.TRUSTED_PROXY_HOPS, 1)
        # and its own URL becomes the base URL
        c = self._reload(RENDER="true", RENDER_EXTERNAL_URL="https://x.onrender.com")
        self.assertEqual(c.PUBLIC_BASE_URL, "https://x.onrender.com")

    def test_explicit_hops_override_and_bounds(self):
        self.assertEqual(self._reload(SD_TRUSTED_PROXY_HOPS="2").TRUSTED_PROXY_HOPS, 2)
        self.assertEqual(self._reload(SD_TRUSTED_PROXY_HOPS="99").TRUSTED_PROXY_HOPS, 5)
        self.assertEqual(self._reload(SD_TRUSTED_PROXY_HOPS="-3").TRUSTED_PROXY_HOPS, 0)
        self.assertEqual(self._reload(SD_TRUSTED_PROXY_HOPS="abc").TRUSTED_PROXY_HOPS, 0)


if __name__ == "__main__":
    unittest.main()
