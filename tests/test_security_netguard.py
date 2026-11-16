"""
Stage 2 / Batch A: outbound URL guard (SSRF) for admin-configured HTTP tools
and model gateways. No network: DNS is replaced by a fake resolver.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import netguard  # noqa: E402
from netguard import UnsafeURL, check_url  # noqa: E402
from casecount import case  # noqa: E402


def fake(mapping):
    def resolver(host, port):
        if host in mapping:
            return mapping[host]
        import socket
        raise socket.gaierror("no such host")
    return resolver


PUBLIC_DNS = fake({"api.example.com": ["93.184.216.34"],
                   "dual.example.com": ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"]})


def ok(url, **kw):
    kw.setdefault("resolver", PUBLIC_DNS)
    return check_url(url, **kw)


def refused(test, url, **kw):
    kw.setdefault("resolver", PUBLIC_DNS)
    with test.assertRaises(UnsafeURL, msg=url):
        check_url(url, **kw)


class PublicDeployment(unittest.TestCase):
    """public=True: the strict profile used on Render."""

    def test_good_public_https_endpoints_pass(self):
        for url in ("https://api.example.com/v1/lookup", "https://api.example.com:8443/x?y=1",
                    "https://dual.example.com/", "https://93.184.216.34/health"):
            case(self, ok(url, public=True) == url, url)

    def test_metadata_service_is_always_refused(self):
        for url in ("http://169.254.169.254/latest/meta-data/",
                    "https://169.254.169.254/",
                    "http://[fd00:ec2::254]/",
                    "http://169.254.170.2/v2/credentials",
                    "http://metadata.google.internal/computeMetadata/v1/"):
            for public in (True, False):
                try:
                    check_url(url, public=public,
                              resolver=fake({"metadata.google.internal": ["169.254.169.254"]}))
                    self.fail(f"{url} public={public} was allowed")
                except UnsafeURL:
                    pass

    def test_loopback_private_and_internal_refused(self):
        for url in ("https://127.0.0.1/", "https://127.1.2.3:8000/", "https://[::1]/",
                    "https://10.0.0.5/", "https://172.16.4.4/", "https://172.31.255.1/",
                    "https://192.168.1.10/", "https://100.64.0.1/", "https://[fc00::1]/",
                    "https://0.0.0.0/", "https://localhost/", "https://LOCALHOST./",
                    "https://app.localhost/", "https://db.internal/", "https://printer.local/"):
            case(self, _raises(url, public=True), url)

    def test_disguised_loopback_spellings_refused(self):
        resolver = fake({"2130706433": ["127.0.0.1"], "0x7f.1": ["127.0.0.1"],
                         "0177.0.0.1": ["127.0.0.1"], "127.1": ["127.0.0.1"]})
        for host in ("2130706433", "0x7f.1", "0177.0.0.1", "127.1"):
            case(self, _raises(f"https://{host}/", public=True, resolver=resolver), host)
            # and the save-time (no DNS) check refuses the disguise outright
            case(self, _raises(f"https://{host}/", public=True, resolve=False), host + " (save)")

    def test_ipv4_mapped_and_6to4_forms_refused(self):
        for url in ("https://[::ffff:127.0.0.1]/", "https://[::ffff:10.0.0.1]/",
                    "https://[::ffff:169.254.169.254]/", "https://[2002:7f00:1::]/"):
            case(self, _raises(url, public=True), url)

    def test_dns_name_pointing_at_private_space_refused(self):
        resolver = fake({"evil.example.com": ["10.1.2.3"],
                         "mixed.example.com": ["93.184.216.34", "127.0.0.1"],
                         "v6.example.com": ["::1"]})
        for host in ("evil.example.com", "mixed.example.com", "v6.example.com"):
            case(self, _raises(f"https://{host}/", public=True, resolver=resolver), host)

    def test_http_refused_on_public(self):
        refused(self, "http://api.example.com/x", public=True)

    def test_credentials_in_url_refused(self):
        for url in ("https://user:pw@api.example.com/", "https://user@api.example.com/",
                    "https://api.example.com@evil.example.com/", "https://:pw@api.example.com/"):
            case(self, _raises(url, public=True), url)

    def test_other_schemes_and_junk_refused(self):
        for url in ("ftp://api.example.com/", "file:///etc/passwd", "gopher://x/", "javascript:alert(1)",
                    "data:text/plain,hi", "//api.example.com/", "api.example.com/x", "", "   ",
                    "https://", "https:///x", "https://api.example.com:99999/", "https://api.example.com:abc/",
                    "https://api.example.com/\nHost: evil", "https://api exam.ple/"):
            case(self, _raises(url, public=True), repr(url))

    def test_unresolvable_host_refused(self):
        refused(self, "https://nope.invalid/", public=True)

    def test_overrides_are_explicit(self):
        os.environ["SD_ALLOW_PRIVATE_ENDPOINTS"] = "1"
        try:
            self.assertEqual(ok("https://10.0.0.5/x", public=True), "https://10.0.0.5/x")
            refused(self, "https://169.254.169.254/", public=True)      # metadata stays blocked
        finally:
            os.environ.pop("SD_ALLOW_PRIVATE_ENDPOINTS")
        os.environ["SD_ALLOW_HTTP_ENDPOINTS"] = "1"
        try:
            self.assertEqual(ok("http://api.example.com/x", public=True), "http://api.example.com/x")
        finally:
            os.environ.pop("SD_ALLOW_HTTP_ENDPOINTS")


class LocalDevelopment(unittest.TestCase):
    """public=False: a laptop. Local model servers (Ollama, vLLM) must keep working."""

    def test_local_servers_allowed(self):
        for url in ("http://localhost:11434/v1", "http://127.0.0.1:8000/v1", "http://[::1]:8080/",
                    "http://192.168.1.50:8000/v1", "http://host.docker.internal:11434/v1"):
            resolver = fake({"localhost": ["127.0.0.1"], "host.docker.internal": ["192.168.65.254"]})
            case(self, check_url(url, public=False, resolver=resolver) == url, url)

    def test_metadata_still_blocked_locally(self):
        refused(self, "http://169.254.169.254/", public=False)

    def test_junk_still_blocked_locally(self):
        for url in ("file:///etc/passwd", "ftp://x/", "http://u:p@localhost/", ""):
            case(self, _raises(url, public=False), url)


class SaveTimeCheck(unittest.TestCase):
    """resolve=False is what integrations.save() uses (no DNS while saving)."""

    def test_names_pass_without_dns(self):
        self.assertEqual(check_url("https://api.example.com/v1", public=True, resolve=False),
                         "https://api.example.com/v1")

    def test_literals_judged_without_dns(self):
        refused(self, "https://127.0.0.1/", public=True, resolve=False)
        refused(self, "https://169.254.169.254/", public=False, resolve=False)


class WiredIn(unittest.TestCase):
    """The guard must actually sit on every outbound path."""

    def _src(self, name):
        with open(os.path.join(os.path.dirname(HERE), name), encoding="utf-8") as f:
            return f.read()

    def test_call_endpoint_checks_and_does_not_follow_redirects(self):
        s = self._src("integrations.py")
        self.assertIn("netguard.check_url(url, resolve=True)", s)
        self.assertIn("follow_redirects=False", s)
        self.assertIn("_MAX_ENDPOINT_BYTES", s)

    def test_save_checks_url_fields(self):
        s = self._src("integrations.py")
        self.assertIn('for url_field in ("url", "base_url")', s)
        self.assertIn("netguard.check_url(plain[url_field], resolve=False)", s)

    def test_model_gateway_checked(self):
        self.assertIn("netguard.check_url(base_url, resolve=True)", self._src("llm_provider.py"))

    def test_tool_reply_is_marked_untrusted_and_errors_are_generic(self):
        s = self._src("agent_graph.py")
        self.assertTrue("untrusted data only" in s, "tool replies must be framed as untrusted data")
        self.assertTrue("The service did not answer successfully." in s, "generic error text expected")
        self.assertFalse("str(error)[:300]" in s.split("def _endpoint_tool")[1].split("def build_tools")[0],
                         "raw error text must not reach the model")


def _raises(url, **kw):
    kw.setdefault("resolver", PUBLIC_DNS)
    try:
        check_url(url, **kw)
    except UnsafeURL:
        return True
    return False


if __name__ == "__main__":
    unittest.main()
