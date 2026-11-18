"""
Stage 2 / Batch A: Content-Security-Policy and security headers.

The pure-Python parts run everywhere. The HTTP-level checks at the bottom
need FastAPI and are skipped where it is not installed (they run in CI and
inside the Docker image).
"""
import os
import re
import sys
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import security_headers as sh  # noqa: E402
from casecount import case  # noqa: E402

WEB = Path(HERE).parent / "web"
PAGES = sorted(WEB.glob("*.html"))


class Hashing(unittest.TestCase):
    def test_known_vector(self):
        # sha256("alert(1)") base64 - independent of our implementation
        import hashlib, base64
        want = "'sha256-" + base64.b64encode(hashlib.sha256(b"alert(1)").digest()).decode() + "'"
        self.assertEqual(sh.script_hash("alert(1)"), want)

    def test_inline_scripts_found_external_and_jsonld_skipped(self):
        html = ('<script src="/static/app.js"></script>'
                '<script type="application/ld+json">{"a":1}</script>'
                '<script>var x = 1;</script>'
                '<script type="module">import "/x.js"</script>'
                '<script>   </script>')
        got = sh.inline_script_hashes(html)
        self.assertEqual(got, [sh.script_hash("var x = 1;"), sh.script_hash('import "/x.js"')])

    def test_hash_depends_on_exact_bytes(self):
        self.assertNotEqual(sh.script_hash("alert(1)"), sh.script_hash("alert(1) "))
        self.assertNotEqual(sh.script_hash("alert(1)"), sh.script_hash("alert(2)"))


class StaticCaching(unittest.TestCase):
    def test_site_scripts_and_styles_are_always_revalidated(self):
        for path in ("/static/app.js", "/static/pay.js", "/static/auth.js", "/static/site.css"):
            h = sh.headers_for("application/javascript", page_csp="x", public=True, path=path)
            self.assertEqual(h.get("Cache-Control"), "no-cache", path)

    def test_other_responses_are_left_alone(self):
        for path in ("/api/chart", "/report", "/", ""):
            h = sh.headers_for("application/json", page_csp="x", public=True, path=path)
            self.assertNotIn("Cache-Control", h, path)


class CspPolicy(unittest.TestCase):
    def setUp(self):
        self.csp = sh.build_csp(sh.collect_hashes(WEB))
        self.d = {p.split()[0]: p.split()[1:] for p in self.csp.split("; ")}

    def test_no_unsafe_inline_or_eval_for_scripts(self):
        self.assertNotIn("'unsafe-inline'", self.d["script-src"])
        self.assertNotIn("'unsafe-eval'", self.d["script-src"])
        self.assertNotIn("*", self.d["script-src"])
        self.assertNotIn("http:", " ".join(self.d["script-src"]))
        self.assertEqual(self.d["script-src-attr"], ["'none'"])

    def test_locked_down_directives(self):
        self.assertEqual(self.d["object-src"], ["'none'"])
        self.assertEqual(self.d["base-uri"], ["'none'"])
        self.assertEqual(self.d["frame-ancestors"], ["'none'"])
        # This site, plus Razorpay's checkout (card, netbanking, UPI ID and UPI QR code).
        self.assertEqual(self.d["connect-src"], ["'self'", "https://api.razorpay.com", "https://lumberjack.razorpay.com"])
        self.assertEqual(self.d["frame-src"], ["https://api.razorpay.com", "https://checkout.razorpay.com"])
        self.assertIn("https://checkout.razorpay.com", self.d["script-src"])
        # Only this site, plus Razorpay's hosted checkout for the "Pay" button.
        self.assertEqual(self.d["form-action"], ["'self'", "https://api.razorpay.com"])
        self.assertEqual(self.d["default-src"], ["'self'"])

    def test_every_shipped_inline_script_is_allowed(self):
        """Positive: the real pages keep working under the policy."""
        allowed = set(self.d["script-src"])
        total = 0
        for page in PAGES:
            for h in sh.inline_script_hashes(page.read_text(encoding="utf-8")):
                total += 1
                case(self, h in allowed, f"{page.name}: {h}")
        self.assertGreater(total, 5, "expected the pages to carry inline scripts")

    def test_injected_script_is_not_allowed(self):
        """Negative: a script an attacker adds hashes to something unlisted."""
        allowed = set(self.d["script-src"])
        for payload in ("alert(document.cookie)", "fetch('//evil.example')",
                        "document.body.innerHTML=''", ""):
            case(self, sh.script_hash(payload) not in allowed, payload)

    def test_pages_have_no_inline_event_handlers(self):
        """script-src-attr 'none' would silently break any onclick=."""
        bad = []
        for page in PAGES:
            text = page.read_text(encoding="utf-8")
            for tag in re.findall(r"<[a-zA-Z][^>]*>", text):
                if re.search(r"\son[a-z]+\s*=", tag, re.I):
                    bad.append((page.name, tag[:80]))
        self.assertEqual(bad, [])

    def test_pages_do_not_load_external_resources(self):
        """connect/img/font are 'self'-only, so an external load would break."""
        bad = []
        for page in PAGES:
            text = page.read_text(encoding="utf-8")
            for tag in re.findall(r"<(?:script|img|iframe|link|source|video|audio)\b[^>]*>", text, re.I):
                if re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", tag, re.I):
                    if "canonical" in tag or "alternate" in tag:
                        continue
                    bad.append((page.name, tag[:100]))
        self.assertEqual(bad, [])

    def test_js_and_html_do_not_use_eval(self):
        for path in list(WEB.glob("*.js")) + PAGES:
            text = path.read_text(encoding="utf-8")
            case(self, not re.search(r"\beval\s*\(|new\s+Function\s*\(", text), path.name)


class HeaderSelection(unittest.TestCase):
    csp = sh.build_csp(["'sha256-x'"])

    def test_html_gets_page_csp(self):
        h = sh.headers_for("text/html; charset=utf-8", page_csp=self.csp, public=False)
        self.assertEqual(h["Content-Security-Policy"], self.csp)

    def test_json_gets_deny_all_csp(self):
        for ctype in ("application/json", "text/plain", "", "image/png"):
            h = sh.headers_for(ctype, page_csp=self.csp, public=False)
            case(self, h["Content-Security-Policy"] == sh.API_CSP, ctype)

    def test_always_present(self):
        h = sh.headers_for("application/json", page_csp=self.csp, public=False)
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertEqual(h["X-Frame-Options"], "DENY")
        self.assertIn("Referrer-Policy", h)
        self.assertIn("Permissions-Policy", h)

    def test_hsts_only_when_public(self):
        self.assertNotIn("Strict-Transport-Security",
                         sh.headers_for("text/html", page_csp=self.csp, public=False))
        self.assertIn("max-age=",
                      sh.headers_for("text/html", page_csp=self.csp, public=True)["Strict-Transport-Security"])


class WiringInApi(unittest.TestCase):
    """Static check of api.py (FastAPI is not importable in every sandbox)."""

    src = (Path(HERE).parent / "api.py").read_text(encoding="utf-8")

    def test_api_module_is_valid_python(self):
        compile(self.src, "api.py", "exec")

    def test_middleware_and_docs_gate_present(self):
        self.assertIn("import security_headers", self.src)
        self.assertIn('@app.middleware("http")', self.src)
        self.assertIn("security_headers.headers_for(", self.src)
        self.assertIn('docs_url="/docs" if _DOCS_ON else None', self.src)
        self.assertIn('openapi_url="/openapi.json" if _DOCS_ON else None', self.src)
        self.assertIn("SD_ENABLE_DOCS", self.src)


try:
    import fastapi  # noqa: F401
    from fastapi.testclient import TestClient
    HAVE_FASTAPI = True
except Exception:  # pragma: no cover
    HAVE_FASTAPI = False


@unittest.skipUnless(HAVE_FASTAPI, "fastapi not installed (HTTP-level check runs in CI/Docker)")
class HttpLevel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.pop("RENDER", None)
        os.environ.pop("PUBLIC_DEPLOYMENT", None)
        import offline_engine
        offline_engine.load()          # astro_service importable without astropy
        import api
        cls.client = TestClient(api.app)

    def test_headers_on_page_and_api(self):
        page = self.client.get("/")
        self.assertIn("script-src", page.headers["content-security-policy"])
        self.assertEqual(page.headers["x-content-type-options"], "nosniff")
        api_resp = self.client.get("/api/health")
        self.assertIn("default-src 'none'", api_resp.headers["content-security-policy"])

    def test_no_unsafe_inline_script_on_pages(self):
        csp = self.client.get("/").headers["content-security-policy"]
        script = [d for d in csp.split("; ") if d.startswith("script-src ")][0]
        self.assertNotIn("unsafe-inline", script)


if __name__ == "__main__":
    unittest.main()
