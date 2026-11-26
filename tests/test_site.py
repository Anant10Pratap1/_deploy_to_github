"""
Stage 2 / Batch D: the web front end.

Covers the Stage 1 findings that were front-end or site-generation faults:
dead UI calling an endpoint that does not exist (/api/me), a mobile menu that
toggled open and shut in the same click, stale or placeholder canonical URLs,
unreadable validation errors, status messages built from unsanitised text, a
rating widget whose CSS class collided with a decorative one, and a sample page
that read fields the API does not return.

Pure-Python checks read the files that ship; the JavaScript is executed under
Node (skipped if Node is missing). Nothing here needs fastapi or astropy.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)


import pageserve  # noqa: E402

WEB = Path(ROOT) / "web"
NODE = shutil.which("node")
HARNESS = os.path.join(HERE, "js", "harness.js")
DOM_HARNESS = os.path.join(HERE, "js", "dom_harness.js")


def _served_pages():
    """The page names api.py serves, read from its PAGES list (api.py needs fastapi to import)."""
    text = (Path(ROOT) / "api.py").read_text(encoding="utf-8")
    block = re.search(r"^PAGES = \[(.*?)\]", text, re.S | re.M).group(1)
    # "home" is another address for index.html (the site's root shows the login page).
    return [name for name in re.findall(r'"([a-z\-]+)"', block) if name != "home"]


def _js(fn, value):
    p = subprocess.run([NODE, HARNESS], input=json.dumps({"fn": fn, "inputs": [value]}),
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
    return json.loads(p.stdout)[0]


def _dom(scenario):
    p = subprocess.run([NODE, DOM_HARNESS], input=json.dumps({"scenario": scenario}),
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
    return json.loads(p.stdout)


class ServedPages(unittest.TestCase):

    def test_every_served_page_exists(self):
        for name in _served_pages():
            with self.subTest(page=name):
                self.assertTrue((WEB / f"{name}.html").is_file())

    def test_no_dead_endpoint_or_placeholder_in_any_page(self):
        banned = ["/api/me", "showUpsell", "yourdomain", "sanatandrishti.example",
                  "onrender.com", "access token"]
        for name in _served_pages():
            text = (WEB / f"{name}.html").read_text(encoding="utf-8")
            for word in banned:
                with self.subTest(page=name, word=word):
                    self.assertNotIn(word, text)

    def test_canonical_and_og_url_use_the_token(self):
        for name in _served_pages():
            if name in ("admin",):
                continue
            text = (WEB / f"{name}.html").read_text(encoding="utf-8")
            with self.subTest(page=name):
                m = re.search(r'<link rel="canonical" href="([^"]+)"', text)
                self.assertIsNotNone(m)
                self.assertTrue(m.group(1).startswith(pageserve.BASE_TOKEN))
                self.assertIsNotNone(re.search(
                    r'<meta property="og:url" content="' + re.escape(pageserve.BASE_TOKEN), text))

    def test_token_is_never_inside_an_executable_script(self):
        # The CSP allows inline scripts by hash of the file's text; substituting the
        # token inside one would change its hash and the browser would refuse it.
        for name in _served_pages():
            text = (WEB / f"{name}.html").read_text(encoding="utf-8")
            for m in re.finditer(r"<script(?P<attrs>[^>]*)>(?P<body>.*?)</script>", text, re.S):
                if "ld+json" in m.group("attrs"):
                    continue
                with self.subTest(page=name):
                    self.assertNotIn(pageserve.BASE_TOKEN, m.group("body"))

    def test_generated_pages_match_the_generator(self):
        import build_site
        from site_pages import PAGES
        for page in PAGES:
            slug = page["slug"]
            if slug in build_site.HAND_WRITTEN or slug in build_site.RETIRED:
                continue
            with self.subTest(page=slug):
                self.assertEqual(
                    (WEB / f"{slug}.html").read_text(encoding="utf-8"),
                    build_site.render(page),
                    "web/%s.html is stale: run python build_site.py" % slug)

    def test_one_h1_per_served_page(self):
        for name in _served_pages():
            if name == "admin":
                continue
            text = (WEB / f"{name}.html").read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertEqual(len(re.findall(r"<h1\b", text)), 1)

    def test_local_links_point_at_served_pages(self):
        import rashifal
        # Pages served by routes rather than files: the Rashifal index and its 12 pages (public_routes).
        served = set(_served_pages()) | {"", "home", "rashifal"} | {f"rashifal/{s}" for s in rashifal.SLUGS} \
            | {"hi/rashifal"} | {f"hi/rashifal/{s}" for s in rashifal.SLUGS} \
            | {"kundli-milan", "hi/kundli-milan"}
        for name in _served_pages():
            text = (WEB / f"{name}.html").read_text(encoding="utf-8")
            for href in re.findall(r'<a [^>]*href="(/[^"#?]*)', text):
                if href.startswith(("/static/", "/api/", "/v1/", "/docs", "/openapi", "/sitemap", "/robots")):
                    continue
                with self.subTest(page=name, href=href):
                    self.assertIn(href.strip("/").removesuffix(".html"), served)

    def test_report_page_has_no_token_panel_and_has_notes_slot(self):
        text = (WEB / "report.html").read_text(encoding="utf-8")
        self.assertIn('id="report-notes"', text)
        self.assertNotIn("sd_access_token", text)

    def test_sample_page_reads_fields_the_api_returns(self):
        text = (WEB / "sample.html").read_text(encoding="utf-8")
        for good in ("house.sign", "house.occupants", "birth_place_entered"):
            with self.subTest(field=good):
                self.assertIn(good, text)
        for bad in ("house.rashi", "house.grahas", "birth_profile.birth_place :"):
            with self.subTest(field=bad):
                self.assertNotIn(bad, text)


class FeedbackPage(unittest.TestCase):

    def test_rating_widget_does_not_use_the_decorative_stars_class(self):
        css = (WEB / "app.css").read_text(encoding="utf-8")
        # app.css defines .stars as an absolutely-positioned decorative layer
        self.assertRegex(css, r"\.stars\s*\{[^}]*position:\s*absolute")
        text = (WEB / "feedback.html").read_text(encoding="utf-8")
        self.assertNotRegex(text, r'class="stars"')
        self.assertIn('class="rating-stars"', text)
        self.assertEqual(len(re.findall(r'type="radio" name="rating"', text)), 5)

    def test_every_star_input_has_a_label(self):
        text = (WEB / "feedback.html").read_text(encoding="utf-8")
        for i in range(1, 6):
            with self.subTest(star=i):
                self.assertIn(f'id="star{i}"', text)
                self.assertIn(f'for="star{i}"', text)


class BookingPage(unittest.TestCase):
    """The Book a Meeting form: what it sends must be what POST /api/book-meeting accepts,
    and when the server refuses, the customer must be told why."""

    @classmethod
    def setUpClass(cls):
        cls.html = (WEB / "book-meeting.html").read_text(encoding="utf-8")
        api = (Path(ROOT) / "api.py").read_text(encoding="utf-8")
        model = re.search(r"class MeetingBookingRequest\(BaseModel\):(.*?)\n\n\n", api, re.S).group(1)
        cls.fields = {}
        for name, rest in re.findall(r"^    (\w+): ([^\n]+)$", model, re.M):
            limit = re.search(r"max_length=(\d+)", rest)
            cls.fields[name] = int(limit.group(1)) if limit else None

    def test_payload_keys_are_exactly_the_request_model_fields(self):
        payload = re.search(r"var payload = \{(.*?)\};", self.html, re.S).group(1)
        sent = set(re.findall(r"^\s*(\w+):", payload, re.M))
        self.assertEqual(sent, set(self.fields))

    def test_every_text_box_cannot_exceed_what_the_server_accepts(self):
        for name, limit in self.fields.items():
            if limit is None or name in ("email", "businessType", "preferredDateTime"):
                continue
            with self.subTest(field=name):
                tag = re.search(rf'<(?:input|textarea) id="{name}"[^>]*>', self.html)
                self.assertIsNotNone(tag, name)
                self.assertRegex(tag.group(0), rf'maxlength="{limit}"')

    def test_refusals_are_shown_with_the_reason(self):
        self.assertIn("SD.formatDetail", self.html)
        self.assertNotIn("Please check the form fields.", self.html)
        self.assertIn("429", self.html)
        self.assertIn("AbortError", self.html)

    def test_inline_script_is_valid_javascript(self):
        if not NODE:
            self.skipTest("node not installed")
        script = re.findall(r"<script>(.*?)</script>", self.html, re.S)[-1]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "page.js")
            Path(path).write_text(script, encoding="utf-8")
            done = subprocess.run([NODE, "--check", path], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_real_validation_reply_names_the_field(self):
        if not NODE:
            self.skipTest("node not installed")
        reply = [{"type": "string_too_long", "loc": ["body", "requirement"],
                  "msg": "String should have at most 2000 characters"}]
        self.assertEqual(_js("formatDetail", reply), "Requirement: String should have at most 2000 characters")
        reply = [{"type": "value_error", "loc": ["body", "email"], "msg": "value is not a valid email address"}]
        self.assertEqual(_js("formatDetail", reply), "Email: value is not a valid email address")


class PageServing(unittest.TestCase):

    def test_substitution(self):
        out = pageserve.substitute('<a href="__BASE_URL__/faq">x</a>', "https://example.com/")
        self.assertEqual(out, '<a href="https://example.com/faq">x</a>')

    def test_host_header_cannot_inject_markup(self):
        hostile = [
            'http://evil.com"><script>alert(1)</script>',
            "http://a.com/path", "javascript:alert(1)", "//evil.com", "http://",
            "http://exa mple.com", "http://a.com\r\nSet-Cookie: x=1", "ftp://a.com",
            "http://-bad.com", "http://a.com:99999999", "", None,
            "http://user:pw@evil.com", "http://a.com'onmouseover='x",
        ]
        for h in hostile:
            with self.subTest(host=h):
                self.assertEqual(pageserve.safe_base(h), pageserve.DEFAULT_BASE)

    def test_good_origins_pass(self):
        for h, want in [("https://sanatan-drishti.onrender.com/", "https://sanatan-drishti.onrender.com"),
                        ("http://localhost:8000", "http://localhost:8000"),
                        ("https://sanatandrishti.com", "https://sanatandrishti.com"),
                        ("http://127.0.0.1:8000/", "http://127.0.0.1:8000")]:
            with self.subTest(host=h):
                self.assertEqual(pageserve.safe_base(h), want)

    def test_cache_rereads_a_changed_file_and_is_bounded(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.html"
            p.write_text("A __BASE_URL__", encoding="utf-8")
            c = pageserve.PageCache()
            self.assertEqual(c.render(p, "https://a.com"), "A https://a.com")
            self.assertEqual(c.render(p, "https://b.com"), "A https://b.com")
            time.sleep(0.01)
            p.write_text("B __BASE_URL__ longer", encoding="utf-8")
            self.assertEqual(c.render(p, "https://a.com"), "B https://a.com longer")
            for i in range(200):
                c.render(p, f"https://h{i}.example")
            self.assertLessEqual(len(c._items), pageserve.PageCache.MAX_ENTRIES)

    def test_served_index_has_no_token_left_after_substitution(self):
        for name in _served_pages():
            text = (WEB / f"{name}.html").read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertNotIn(pageserve.BASE_TOKEN, pageserve.substitute(text, "https://x.example"))


@unittest.skipUnless(NODE, "node not installed")
class BrowserCode(unittest.TestCase):

    def test_mobile_nav_is_idempotent(self):
        r = _dom("nav_twice")
        self.assertEqual(r["listeners"], 1)
        self.assertTrue(r["open"])
        self.assertEqual(r["expanded"], "true")
        self.assertFalse(r["openAfterSecond"])

    def test_status_messages_are_sanitized(self):
        r = _dom("say_sanitizes")
        self.assertNotIn("onerror", r["html"])
        self.assertNotIn("<img", r["html"])
        self.assertNotIn("<script", r["html"])
        self.assertIn("<strong>ok</strong>", r["html"])
        self.assertIn('class="spinner"', r["html"])
        self.assertEqual(r["className"], "status err")

    def test_birth_date_limits(self):
        r = _dom("date_limits")
        self.assertEqual(r["a"]["min"], "1900-01-01")
        self.assertEqual(r["a"]["max"], r["today"])
        self.assertEqual(r["b"]["min"], "1950-01-01")        # existing limits are kept
        self.assertEqual(r["b"]["max"], "2000-01-01")

    def test_validation_errors_become_sentences(self):
        detail = [{"loc": ["body", "date_of_birth"], "msg": "Field required", "type": "missing"},
                  {"loc": ["body", "birth_place"], "msg": "String should have at least 2 characters"}]
        text = _js("formatDetail", detail)
        self.assertEqual(text, "Date of birth: Field required. "
                               "Place of birth: String should have at least 2 characters")

    def test_other_detail_shapes(self):
        for value, want in [("plain text", "plain text"),
                            ({"message": "Busy"}, "Busy"),
                            ([], "[]"),
                            (["just a string"], "just a string"),
                            ([{"msg": "no loc"}], "no loc"),
                            ([{"loc": ["body", "some_field"]}], "some field: is not valid")]:
            with self.subTest(value=str(value)):
                self.assertEqual(_js("formatDetail", value), want)


class WhatsApp(unittest.TestCase):
    """Click-to-chat on every visitor-facing page (web/whatsapp.js reads the number from /api/site)."""

    def test_every_visitor_page_loads_the_whatsapp_button(self):
        skip = {"admin", "demo", "about"}           # admin panel; demo has its own button; about is a redirect
        for name in _served_pages():
            if name in skip or not (WEB / f"{name}.html").exists():
                continue
            self.assertIn('src="/static/whatsapp.js"', (WEB / f"{name}.html").read_text(encoding="utf-8"), name)
        import rashifal_pages
        self.assertIn("/static/whatsapp.js", rashifal_pages._foot("https://x.test"))

    def test_number_becomes_a_wa_me_link(self):
        import integrations
        self.assertEqual(integrations._digits("+91 7454951900"), "917454951900")
        self.assertEqual(integrations._digits("7454951900"), "917454951900")   # saved without +91
        self.assertEqual(integrations._digits("+44 20 7946 0958"), "442079460958")

    def test_script_puts_nothing_personal_in_the_message(self):
        js = (WEB / "whatsapp.js").read_text(encoding="utf-8")
        for word in ("email", "date_of_birth", "birth_time", "STATE.user"):
            self.assertNotIn(word, js.replace("no email", ""))
        self.assertIn("encodeURIComponent", js)


if __name__ == "__main__":
    unittest.main()
