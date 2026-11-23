"""
Pre-Stage-5: passwords, entitlements (free reports, Kundli 5, matchmaking 5, top-3 previews,
premium), subscriptions paid with Razorpay (checkout, UPI QR, webhook), the admin CRM with
B2B API keys, report generation through the real routes, and the front-end contract behind
"SD.formatDetail is not a function".

Everything here runs against REAL PostgreSQL with every SQL file applied in the documented
order (tests/test_accounts.PgServer), a local stand-in for Razorpay's API
(tests/test_passes.FakeRazorpay) and, for the reports, the real chart pipeline on the
offline ephemeris (tests/offline_engine). Tests that need PostgreSQL are skipped (and
reported) where it is not installed; route tests are skipped where FastAPI is not.
"""
import hashlib
import hmac
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import accounts  # noqa: E402
import catalog  # noqa: E402
import config  # noqa: E402
import durable  # noqa: E402
import entitlements  # noqa: E402
import pageserve  # noqa: E402
import passwords  # noqa: E402
import razorpay_client as rz  # noqa: E402
import report_producers as RP  # noqa: E402
import subscriptions  # noqa: E402
import test_accounts as TA  # noqa: E402
import test_passes as TP  # noqa: E402

try:
    import fastapi  # noqa: F401
    HAVE_FASTAPI = True
except Exception:
    HAVE_FASTAPI = False

PASSWORD = "Jyotish-Test-2026"
BIRTH = {"name": "Test Person", "date_of_birth": "15-05-1990", "birth_time": "10:00 AM",
         "birth_place": "Lucknow, India"}
PAIR = {**BIRTH, "partner_name": "Second Person", "partner_date_of_birth": "02-11-1992",
        "partner_birth_time": "6:30 PM", "partner_birth_place": "Delhi, India"}
WEBHOOK_SECRET = "whsec_test_value_123"


# ======================================================================
# Pure parts
# ======================================================================

class Passwords(unittest.TestCase):
    def test_hash_and_verify(self):
        stored = passwords.hash_password(PASSWORD)
        self.assertTrue(stored.startswith("scrypt$"))
        self.assertNotIn(PASSWORD, stored)
        self.assertTrue(passwords.verify_password(PASSWORD, stored))
        self.assertFalse(passwords.verify_password(PASSWORD + "x", stored))
        self.assertFalse(passwords.needs_rehash(stored))

    def test_every_hash_has_its_own_salt(self):
        self.assertNotEqual(passwords.hash_password(PASSWORD), passwords.hash_password(PASSWORD))

    def test_malformed_input_never_raises(self):
        for stored in (None, "", "plain", "scrypt$1$2$3$x$y", "md5$a$b$c$d$e"):
            self.assertFalse(passwords.verify_password(PASSWORD, stored))
        self.assertFalse(passwords.verify_password(None, passwords.hash_password(PASSWORD)))

    def test_rules(self):
        for bad in ("short", "a" * 8, "password123", " leading-space1", "x" * 200):
            with self.assertRaises(passwords.PasswordRejected, msg=bad):
                passwords.check_rules(bad)
        with self.assertRaises(passwords.PasswordRejected):
            passwords.check_rules("ravikumar-2026", "ravikumar@example.test")
        self.assertEqual(passwords.check_rules(PASSWORD), PASSWORD)


class Catalog(unittest.TestCase):
    def test_the_free_reports_and_limits(self):
        free = [r.id for r in catalog.REPORTS if r.access == "free"]
        self.assertEqual(free, ["horoscope", "strength", "daily_details"])
        self.assertEqual(catalog.get("kundli").allowance, 5)
        self.assertEqual(catalog.get("matchmaking").allowance, 5)
        self.assertNotEqual(catalog.get("kundli").counter, catalog.get("matchmaking").counter)
        for kind in ("kundli_charts", "nakshatra", "yoga"):
            self.assertEqual(catalog.get(kind).visible_limit, 3)

    def test_every_report_has_a_producer_or_is_a_preview(self):
        for report in catalog.REPORTS:
            self.assertTrue(report.id in RP.PRODUCERS or report.access == "preview", report.id)

    def test_navigation_has_the_fourteen_sections_and_points_at_real_reports(self):
        labels = [n["label"] for n in catalog.NAVIGATION]
        for wanted in ("Dashboard", "Daily Horoscope", "Strength Analysis", "Compatibility", "Kundli Generation",
                       "Kundli Charts", "Nakshatra Analysis", "Yoga Analysis", "Matchmaking", "All Reports",
                       "My Reports", "Subscription and Payments", "My Profile", "Logout"):
            self.assertIn(wanted, labels)
        for item in catalog.NAVIGATION:
            if item.get("report"):
                self.assertIsNotNone(catalog.get(item["report"]), item)

    def test_filter_details_sends_only_the_visible_ones(self):
        details = [{"title": f"d{i}", "text": f"secret {i}"} for i in range(9)]
        cut = catalog.filter_details(details, False, 3)
        self.assertEqual([d["title"] for d in cut["visible"]], ["d0", "d1", "d2"])
        self.assertEqual(cut["locked_count"], 6)
        self.assertNotIn("secret 5", json.dumps(cut))
        self.assertEqual(catalog.filter_details(details, True, 3)["locked_count"], 0)
        self.assertEqual(catalog.filter_details(details[:2], False, 3)["locked_count"], 0)

    def test_the_price_comes_from_settings_never_the_browser(self):
        plan = catalog.subscription_plan("premium_month")
        self.assertEqual(plan.amount_paise, plan.price_inr * 100)
        self.assertIsNone(catalog.subscription_plan("premium_free_forever"))


class Panchang(unittest.TestCase):
    from datetime import datetime, timezone
    WHEN = datetime(2026, 11, 18, 6, 0, tzinfo=timezone.utc)          # a Wednesday in India

    def test_new_moon_is_amavasya_then_pratipada(self):
        self.assertEqual(RP.panchang_from(100.0, 99.0, self.WHEN)["tithi"], "Amavasya")
        p = RP.panchang_from(100.0, 101.0, self.WHEN)
        self.assertEqual((p["paksha"], p["tithi"], p["tithi_number"]), ("Shukla", "Pratipada", 1))

    def test_full_moon_is_purnima(self):
        p = RP.panchang_from(10.0, 10.0 + 170.0, self.WHEN)
        self.assertEqual((p["tithi"], p["tithi_number"]), ("Purnima", 15))
        self.assertEqual(RP.panchang_from(10.0, 10.0 + 181.0, self.WHEN)["paksha"], "Krishna")

    def test_nitya_yoga_and_karana(self):
        p = RP.panchang_from(0.0, 0.0, self.WHEN)
        self.assertEqual((p["yoga_number"], p["yoga"]), (1, "Vishkambha"))
        self.assertEqual(p["karana"], "Kimstughna")
        self.assertEqual(RP.panchang_from(0.0, 7.0, self.WHEN)["karana"], "Bava")
        self.assertEqual(RP.panchang_from(0.0, 359.0, self.WHEN)["karana"], "Naga")
        self.assertEqual(RP.panchang_from(0.0, 359.9, self.WHEN)["yoga"], "Vaidhriti")
        self.assertEqual(len(RP.NITYA_YOGAS), 27)

    def test_nakshatra_pada_and_weekday(self):
        p = RP.panchang_from(0.0, 0.0, self.WHEN)
        self.assertEqual((p["nakshatra"], p["nakshatra_pada"]), ("Ashwini", 1))
        self.assertEqual(RP.panchang_from(0.0, 359.99, self.WHEN)["nakshatra"], "Revati")
        self.assertTrue(p["vara"].startswith("Budhavara"))


class Producers(unittest.TestCase):
    """Every report type built from the real chart pipeline (offline ephemeris)."""

    @classmethod
    def setUpClass(cls):
        import offline_engine
        cls.OE = offline_engine
        cls.service = offline_engine.load()

    def run_report(self, rid, inputs=BIRTH):
        with self.OE.active():
            return RP.PRODUCERS[rid](dict(inputs))

    def test_every_calculated_report_is_valid(self):
        for rid in ("strength", "daily_details", "kundli", "dasha", "career", "marriage", "numerology",
                    "remedies"):
            result = self.run_report(rid)
            self.assertEqual(RP.validate(rid, result), [], rid)
            self.assertEqual(result["title"], catalog.get(rid).name if rid != "kundli" else "Kundli")
        for rid in ("matchmaking", "compatibility"):
            self.assertEqual(RP.validate(rid, self.run_report(rid, PAIR)), [], rid)

    def test_the_kundli_has_both_diagrams_and_every_planet(self):
        result = self.run_report("kundli")
        kinds = [b["type"] for b in result["blocks"]]
        self.assertEqual(kinds.count("svg"), 2)
        planets = next(b for b in result["blocks"] if b.get("heading") == "Planets")
        self.assertEqual(len(planets["rows"]), 9)

    def test_previews_send_three_details_to_a_free_account(self):
        with self.OE.active():
            chart = self.service.compute_chart(**{"name": BIRTH["name"], "date_of_birth": BIRTH["date_of_birth"],
                                                 "birth_time": BIRTH["birth_time"], "birth_place": BIRTH["birth_place"]})
        for kind in ("kundli_charts", "nakshatra"):
            free = RP.preview(kind, chart, premium=False)
            full = RP.preview(kind, chart, premium=True)
            items = free["blocks"][0]["items"]
            self.assertEqual(len(items), 3, kind)
            self.assertGreater(free["locked_count"], 0)
            self.assertEqual(len(full["blocks"][0]["items"]), full["total"])
            hidden = full["blocks"][0]["items"][3]["title"]
            self.assertNotIn(hidden, json.dumps(free), kind)         # not in the response at all
        self.assertEqual([i["title"][:2] for i in RP.preview("kundli_charts", chart, False)["blocks"][0]["items"]],
                         ["D1", "D9", "D1"])

    def test_missing_input_is_refused_before_any_work(self):
        with self.assertRaises(RP.InputInvalid):
            RP.birth_from({"name": "x"})
        with self.assertRaises(RP.InputInvalid):
            RP.birth_from(BIRTH, "partner_")

    def test_validation_catches_empty_and_incomplete_results(self):
        self.assertIn("no_content", RP.validate("strength", {"title": "x", "blocks": []}))
        self.assertTrue(RP.validate("strength", {"title": "x", "blocks": [{"type": "kv", "rows": []}]}))
        self.assertIn("no_model_reading", RP.validate("horoscope", {"title": "x", "blocks": [
            {"type": "markdown", "markdown": "x" * 100}]}))
        bad = RP.validate("full_reading", {"title": "x", "model": "m", "reading_complete": False,
                                           "missing_sections": ["Career"],
                                           "blocks": [{"type": "markdown", "markdown": "y" * 100}]})
        self.assertIn("reading_incomplete:Career", bad)


class FrontEndContract(unittest.TestCase):
    """The root cause behind "SD.formatDetail is not a function": a page calling a helper that its
    (cached, older) app.js did not have. Every helper a page calls must be defined in app.js, and
    every page must name its scripts by content fingerprint so no cache can pair a new page with an
    old script."""

    WEB = os.path.join(ROOT, "web")

    def test_every_sd_helper_a_page_calls_is_defined_in_app_js(self):
        with open(os.path.join(self.WEB, "app.js"), encoding="utf-8") as handle:
            defined = set(re.findall(r"SD\.(\w+)\s*=\s*", handle.read()))
        self.assertIn("formatDetail", defined)
        for name in os.listdir(self.WEB):
            if not name.endswith((".html", ".js")):
                continue
            with open(os.path.join(self.WEB, name), encoding="utf-8") as handle:
                used = set(re.findall(r"\bSD\.(\w+)\s*\(", handle.read()))
            self.assertEqual(used - defined, set(), name)

    def test_the_demo_error_path_survives_an_outdated_app_js(self):
        with open(os.path.join(self.WEB, "demo.html"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('typeof SD.formatDetail === "function"', text)
        self.assertNotIn("new Error(SD.formatDetail(", text)

    def test_pages_name_scripts_by_fingerprint(self):
        import tempfile
        import shutil
        from pathlib import Path
        folder = Path(tempfile.mkdtemp())
        try:
            (folder / "app.js").write_text("var a = 1;", encoding="utf-8")
            (folder / "page.html").write_text('<script src="/static/app.js"></script>', encoding="utf-8")
            cache = pageserve.PageCache()
            first = cache.render(folder / "page.html", "https://example.test")
            self.assertRegex(first, r'/static/app\.js\?v=[0-9a-f]{10}"')
            (folder / "app.js").write_text("var a = 2; // a new release", encoding="utf-8")
            second = cache.render(folder / "page.html", "https://example.test")
            self.assertNotEqual(first, second)                       # a new address for new content
        finally:
            shutil.rmtree(folder, ignore_errors=True)


# ======================================================================
# Database
# ======================================================================

class Db(TA.Configured, TP.Base):
    """Real PostgreSQL + the Razorpay stand-in."""

    @classmethod
    def setUpClass(cls):
        TA.Configured.setUpClass.__func__(cls)
        TP.Base.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        TP.Base.tearDownClass.__func__(cls)
        TA.Configured.tearDownClass.__func__(cls)

    def setUp(self):
        TA.Configured.setUp(self)
        TP.Base.setUp(self)
        self._pre = (config.EMAIL_VERIFICATION, config.SIGNUPS_PER_NETWORK_DAY, config.LOGIN_MAX_FAILURES,
                     config.RAZORPAY_WEBHOOK_SECRET)
        config.EMAIL_VERIFICATION = "off"
        config.SIGNUPS_PER_NETWORK_DAY = 50
        config.LOGIN_MAX_FAILURES = 4
        config.RAZORPAY_WEBHOOK_SECRET = WEBHOOK_SECRET

    def tearDown(self):
        (config.EMAIL_VERIFICATION, config.SIGNUPS_PER_NETWORK_DAY, config.LOGIN_MAX_FAILURES,
         config.RAZORPAY_WEBHOOK_SECRET) = self._pre
        TP.Base.tearDown(self)
        TA.Configured.tearDown(self)

    def account(self, address="member@example.test"):
        result = accounts.signup_with_password(address, PASSWORD, "203.0.113.5")
        user = accounts.user_for_token(result["token"])
        return user

    def state(self, user):
        accounts.reset_memory()
        return entitlements.load_state(user)

    def gen(self, user, rid, idem=None, producer=None):
        import secrets
        return entitlements.run(rid, self.state(user), idem or secrets.token_hex(8), "label", dict(BIRTH),
                                producer or fake(), check)


class PasswordAccounts(Db):
    def test_sign_up_then_sign_in(self):
        result = accounts.signup_with_password("Member@Example.test", PASSWORD, "203.0.113.5")
        self.assertTrue(result["verified"])                      # verification is off in this deployment
        self.assertEqual(accounts.user_for_token(result["token"])["email"], "member@example.test")
        again = accounts.login_with_password("member@example.test", PASSWORD)
        self.assertEqual(again["user_id"], result["user_id"])

    def test_the_password_is_never_stored(self):
        accounts.signup_with_password("member@example.test", PASSWORD, "")
        dump = self.pg.sql("select password_hash from sd_credentials;")
        self.assertNotIn(PASSWORD, dump)
        self.assertTrue(dump.startswith("scrypt$"))

    def test_one_mailbox_is_one_account(self):
        accounts.signup_with_password("member@example.test", PASSWORD, "")
        with self.assertRaises(accounts.AuthExists):
            accounts.signup_with_password("Member+other@example.test", PASSWORD, "")

    def test_a_wrong_password_and_an_unknown_address_look_the_same(self):
        accounts.signup_with_password("member@example.test", PASSWORD, "")
        for address in ("member@example.test", "nobody@example.test"):
            with self.assertRaises(accounts.AuthRejected) as caught:
                accounts.login_with_password(address, "wrong-password-1")
            self.assertEqual(caught.exception.reason, "bad")

    def test_too_many_wrong_passwords_lock_the_address(self):
        accounts.signup_with_password("member@example.test", PASSWORD, "")
        for _ in range(config.LOGIN_MAX_FAILURES - 1):
            with self.assertRaises(accounts.AuthRejected):
                accounts.login_with_password("member@example.test", "wrong-password-1")
        with self.assertRaises(accounts.AuthRejected) as caught:
            accounts.login_with_password("member@example.test", "wrong-password-1")
        self.assertEqual(caught.exception.reason, "locked")
        with self.assertRaises(accounts.AuthRejected) as caught:
            accounts.login_with_password("member@example.test", PASSWORD)      # even the right one, for now
        self.assertEqual(caught.exception.reason, "locked")

    def test_one_network_cannot_create_accounts_in_a_loop(self):
        config.SIGNUPS_PER_NETWORK_DAY = 2
        accounts.signup_with_password("a1@example.test", PASSWORD, "198.51.100.1")
        accounts.signup_with_password("a2@example.test", PASSWORD, "198.51.100.1")
        with self.assertRaises(accounts.AuthRejected):
            accounts.signup_with_password("a3@example.test", PASSWORD, "198.51.100.1")
        accounts.signup_with_password("a3@example.test", PASSWORD, "198.51.100.2")

    def test_change_password_signs_other_sessions_out(self):
        first = accounts.signup_with_password("member@example.test", PASSWORD, "")
        second = accounts.login_with_password("member@example.test", PASSWORD)
        user = accounts.user_for_token(first["token"])
        accounts.change_password(user, first["token"], PASSWORD, "New-Secret-Words-9")
        accounts.reset_memory()
        self.assertIsNotNone(accounts.user_for_token(first["token"]))
        self.assertIsNone(accounts.user_for_token(second["token"]))
        accounts.login_with_password("member@example.test", "New-Secret-Words-9")

    def test_verification_and_reset_by_e_mail_code(self):
        config.EMAIL_VERIFICATION = "required"
        result = accounts.signup_with_password("member@example.test", PASSWORD, "")
        self.assertFalse(result["verified"])
        self.assertTrue(result["code_sent"])
        user = accounts.user_for_token(result["token"])
        self.assertFalse(self.state(user).verified)
        accounts.confirm_email(user, self.resend.last_code("member@example.test"))
        self.assertTrue(self.state(user).verified)

        accounts.request_password_reset("member@example.test")
        code = self.resend.last_code("member@example.test")
        reset = accounts.reset_password("member@example.test", code, "Fresh-Password-77")
        accounts.reset_memory()
        self.assertIsNone(accounts.user_for_token(result["token"]))     # the old session is gone
        self.assertIsNotNone(accounts.user_for_token(reset["token"]))
        accounts.login_with_password("member@example.test", "Fresh-Password-77")

    def test_without_a_mail_provider_reset_says_so(self):
        config.RESEND_API_KEY = None
        with self.assertRaises(accounts.AuthUnavailable):
            accounts.request_password_reset("member@example.test")


def fake(result_title="ok", fail=None):
    """A producer that returns a small valid result (or raises / returns an invalid one)."""
    def produce(inputs):
        if fail == "raise":
            raise RuntimeError("model fell over")
        if fail == "invalid":
            return {"title": result_title, "blocks": []}
        return {"title": result_title, "blocks": [{"type": "kv", "rows": [["a", "b"]]}]}
    return produce


def check(result):
    return RP.validate("strength", result)


class Entitlements(Db):
    def test_five_free_reports_per_account_then_no_more(self):
        # 20 Nov 2026: complete free reports per account, not per day; 21 Nov 2026: five of them.
        self.assertEqual((catalog.FREE_REPORT_ALLOWANCE, catalog.FREE_REPORT_PERIOD), (5, "life"))
        user = self.account()
        for rid in ("horoscope", "strength", "daily_details", "horoscope", "strength"):
            self.gen(user, rid)
            left = entitlements.summary(self.state(user))["free_reports"]["remaining"]
        self.assertEqual(left, 0)
        with self.assertRaises(entitlements.AccessDenied) as caught:
            self.gen(user, "daily_details")
        self.assertEqual(caught.exception.reason, "limit_reached")
        self.assertEqual(caught.exception.public, "You have exhausted your five free report trials. "
                                                  "Upgrade your plan to continue generating reports.")
        # Stored as lifetime spends, so a new day (or signing out and in) does not renew them.
        self.assertEqual(self.pg.sql("select distinct period from sd_feature_ledger "
                                     "where counter = 'free_report';"), "life")
        summ = entitlements.summary(self.state(user))["free_reports"]
        self.assertEqual((summ["used"], summ["limit"], summ["remaining"], summ["period"]), (5, 5, 0, "account"))
        # The calculation-backed previews and the separate Kundli counter are untouched.
        self.gen(user, "kundli")
        self.assertTrue(entitlements.decide(catalog.get("nakshatra"), self.state(user))["allowed"])

    def test_a_failed_report_does_not_use_a_free_report(self):
        user = self.account()
        with self.assertRaises(RuntimeError):
            self.gen(user, "strength", producer=fake(fail="raise"))
        with self.assertRaises(entitlements.GenerationFailed):
            self.gen(user, "strength", producer=fake(fail="invalid"))
        self.assertEqual(entitlements.summary(self.state(user))["free_reports"]["remaining"], 5)

    def test_a_daily_allowance_can_be_switched_back_by_setting(self):
        import importlib
        os.environ["SD_FREE_REPORT_PERIOD"] = "day"
        try:
            fresh = importlib.reload(catalog)
            self.assertEqual(fresh.FREE_REPORT_PERIOD, "day")
            self.assertEqual(fresh.get("horoscope").period, "day")
        finally:
            del os.environ["SD_FREE_REPORT_PERIOD"]
            importlib.reload(catalog)

    def test_five_kundli_then_the_sixth_is_refused_with_the_agreed_message(self):
        user = self.account()
        for _ in range(5):
            self.gen(user, "kundli")
        with self.assertRaises(entitlements.AccessDenied) as caught:
            self.gen(user, "kundli")
        self.assertEqual(caught.exception.public,
                         "Your free Kundli generation limit is over. Upgrade your plan to continue.")
        self.assertEqual(entitlements.summary(self.state(user))["kundli"]["used"], 5)

    def test_kundli_and_matchmaking_counters_are_independent(self):
        user = self.account()
        for _ in range(5):
            self.gen(user, "kundli")
        for _ in range(5):
            self.gen(user, "matchmaking")
        with self.assertRaises(entitlements.AccessDenied):
            self.gen(user, "matchmaking")
        s = entitlements.summary(self.state(user))
        self.assertEqual((s["kundli"]["used"], s["matchmaking"]["used"], s["free_reports"]["used"]), (5, 5, 0))

    def test_a_failed_or_invalid_generation_spends_nothing(self):
        user = self.account()
        with self.assertRaises(RuntimeError):
            self.gen(user, "kundli", producer=fake(fail="raise"))
        with self.assertRaises(entitlements.GenerationFailed):
            self.gen(user, "kundli", producer=fake(fail="invalid"))
        self.assertEqual(entitlements.summary(self.state(user))["kundli"]["used"], 0)
        self.assertEqual(self.pg.sql("select count(*) from sd_feature_ledger where state = 'refunded';"), "2")

    def test_model_tokens_are_recorded_for_the_admin_but_not_shown_to_the_customer(self):
        user = self.account()

        def written(_inputs):
            r = fake("Written")(_inputs)
            r.update(model="gemini-3.6-flash", usage={"input_tokens": 6000, "output_tokens": 4000, "total_tokens": 10000})
            return r

        out = self.gen(user, "strength", producer=written)
        self.assertNotIn("usage", out["result"])                                # the customer's copy
        row = entitlements.stored_report(self.state(user), out["ref"])
        self.assertNotIn("usage", row["result"])
        biz = durable.rpc("sd_admin_business", {"p_days": 30})
        self.assertEqual((biz["model"]["calls"], biz["model"]["input_tokens"], biz["model"]["output_tokens"]),
                         (1, 6000, 4000))
        self.assertEqual(biz["model"]["by_model"][0]["model"], "gemini-3.6-flash")
        self.assertEqual(biz["reports"]["by_type"][0], {"report_type": "strength", "generated": 1, "failed": 0})

    def test_a_failed_generation_shows_in_the_admin_failures(self):
        user = self.account()
        with self.assertRaises(entitlements.GenerationFailed):
            self.gen(user, "strength", producer=lambda _i: {"title": "x", "blocks": []})
        fails = durable.rpc("sd_admin_failures", {"p_limit": 10})
        self.assertEqual(len(fails), 1)
        self.assertEqual(fails[0]["report_type"], "strength")
        self.assertNotIn("input", fails[0])                                     # no birth details in the list

    def test_the_same_retry_key_never_spends_twice(self):
        user = self.account()
        self.gen(user, "kundli", idem="retry-key-0001")
        with self.assertRaises(entitlements.AccessDenied) as caught:
            self.gen(user, "kundli", idem="retry-key-0001")
        self.assertEqual(caught.exception.reason, "duplicate")
        self.assertEqual(entitlements.summary(self.state(user))["kundli"]["used"], 1)

    def test_premium_reports_need_a_subscription(self):
        user = self.account()
        with self.assertRaises(entitlements.AccessDenied) as caught:
            self.gen(user, "dasha")
        self.assertEqual(caught.exception.reason, "premium_required")
        decision = entitlements.decide(catalog.get("dasha"), self.state(user))
        self.assertEqual((decision["allowed"], decision["blur"]), (False, True))

    def test_accounts_do_not_share_counters(self):
        a, b = self.account("one@example.test"), self.account("two@example.test")
        for _ in range(5):
            self.gen(a, "kundli")
        self.gen(b, "kundli")
        self.assertEqual(entitlements.summary(self.state(b))["kundli"]["used"], 1)

    def test_counters_survive_signing_out_and_a_restart(self):
        user = self.account()
        for _ in range(3):
            self.gen(user, "kundli")
        accounts.reset_memory()                                  # a new process: nothing in memory
        again = accounts.login_with_password("member@example.test", PASSWORD)
        user2 = accounts.user_for_token(again["token"])
        self.assertEqual(entitlements.summary(self.state(user2))["kundli"]["used"], 3)

    def test_reports_are_saved_and_reopened_by_their_owner_only(self):
        a, b = self.account("one@example.test"), self.account("two@example.test")
        out = self.gen(a, "strength", producer=fake("Saved title"))
        row = entitlements.stored_report(self.state(a), out["ref"])
        self.assertEqual(row["result"]["title"], "Saved title")
        self.assertIsNone(entitlements.stored_report(self.state(b), out["ref"]))
        self.assertEqual([h["ref"] for h in entitlements.history(self.state(a))], [out["ref"]])

    def test_a_subscriber_gets_premium_and_unlimited_kundli(self):
        user = self.account()
        self.subscribe(user)
        st = self.state(user)
        self.assertTrue(st.premium)
        for _ in range(7):
            self.gen(user, "kundli")
        self.gen(user, "dasha")
        preview = entitlements.decide(catalog.get("nakshatra"), self.state(user))
        self.assertEqual((preview["allowed"], preview["blur"]), (True, False))

    def subscribe(self, user):
        order = subscriptions.create_order(int(user["user_id"]), "premium_month")["order_id"]
        payment = self.fake.pay(order)
        return subscriptions.verify_checkout(int(user["user_id"]), order, payment, TP.sign(order, payment))


def webhook_body(event, order_id=None, payment_id="pay_TEST0000000099", qr_id=None):
    payload = {"payment": {"entity": {"id": payment_id, "order_id": order_id, "status": "captured"}}}
    if qr_id:
        payload["qr_code"] = {"entity": {"id": qr_id}}
    return json.dumps({"event": event, "payload": payload}).encode()


def webhook_sign(raw, secret=WEBHOOK_SECRET):
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


class Payments(Db):
    def order(self, user):
        return subscriptions.create_order(int(user["user_id"]), "premium_month")

    def test_the_order_is_created_with_the_servers_price_and_recorded(self):
        user = self.account()
        out = self.order(user)
        plan = catalog.subscription_plan("premium_month")
        self.assertEqual(out["amount"], plan.amount_paise)
        self.assertEqual(self.fake.orders[out["order_id"]]["amount"], plan.amount_paise)
        self.assertEqual(self.fake.orders[out["order_id"]]["notes"]["sd_user"], str(user["user_id"]))
        self.assertEqual(subscriptions.history(int(user["user_id"]))[0]["status"], "created")
        with self.assertRaises(subscriptions.PaymentRefused):
            subscriptions.create_order(int(user["user_id"]), "premium_free_forever")

    def test_a_verified_captured_payment_activates_the_subscription(self):
        user = self.account()
        order = self.order(user)["order_id"]
        payment = self.fake.pay(order)
        out = subscriptions.verify_checkout(int(user["user_id"]), order, payment, TP.sign(order, payment))
        self.assertEqual(out["status"], "paid")
        self.assertTrue(subscriptions.subscription_status(int(user["user_id"]))["active"])
        self.assertTrue(self.state(user).premium)

    def test_an_invalid_signature_activates_nothing(self):
        user = self.account()
        order = self.order(user)["order_id"]
        payment = self.fake.pay(order)
        with self.assertRaises(subscriptions.PaymentRefused) as caught:
            subscriptions.verify_checkout(int(user["user_id"]), order, payment, "0" * 64)
        self.assertEqual(caught.exception.reason, "bad_signature")
        self.assertFalse(subscriptions.subscription_status(int(user["user_id"]))["active"])

    def test_a_valid_signature_alone_is_not_enough(self):
        user = self.account()
        order = self.order(user)["order_id"]
        self.fake.counter += 1
        invented = "pay_TESTINVENTED01"
        out = subscriptions.verify_checkout(int(user["user_id"]), order, invented, TP.sign(order, invented))
        self.assertEqual(out["status"], "created")                 # Razorpay knows of no captured payment
        self.assertFalse(subscriptions.subscription_status(int(user["user_id"]))["active"])

    def test_a_wrong_amount_activates_nothing(self):
        user = self.account()
        order = self.order(user)["order_id"]
        payment = self.fake.pay(order, amount=100)
        out = subscriptions.verify_checkout(int(user["user_id"]), order, payment, TP.sign(order, payment))
        self.assertNotEqual(out["status"], "paid")
        self.assertFalse(subscriptions.subscription_status(int(user["user_id"]))["active"])

    def test_a_failed_payment_is_recorded_and_unlocks_nothing(self):
        user = self.account()
        order = self.order(user)["order_id"]
        self.fake.pay(order, status="failed")
        out = subscriptions.status(int(user["user_id"]), order)
        self.assertEqual(out["status"], "failed")
        self.assertFalse(subscriptions.subscription_status(int(user["user_id"]))["active"])
        self.assertEqual(subscriptions.history(int(user["user_id"]))[0]["status"], "failed")

    def test_pending_and_cancelled_stay_pending(self):
        user = self.account()
        order = self.order(user)["order_id"]
        self.assertEqual(subscriptions.status(int(user["user_id"]), order)["status"], "created")

    def test_an_attempt_in_progress_is_pending_and_unlocks_nothing(self):
        user = self.account()
        order = self.order(user)["order_id"]
        self.fake.pay(order, status="created")                  # UPI request sent, not yet approved
        self.assertEqual(subscriptions.status(int(user["user_id"]), order)["status"], "pending")
        self.assertFalse(subscriptions.subscription_status(int(user["user_id"]))["active"])

    def test_an_authorized_payment_is_captured_then_activates_once(self):
        user = self.account()
        order = self.order(user)["order_id"]
        payment = self.fake.pay(order, status="authorized")    # manual-capture account
        out = subscriptions.verify_checkout(int(user["user_id"]), order, payment, TP.sign(order, payment))
        self.assertEqual(out["status"], "paid")
        captures = [r for r in self.fake.requests if r[0] == "POST" and r[1].endswith("/capture")]
        self.assertEqual(len(captures), 1)
        self.assertEqual(captures[0][3], {"amount": catalog.subscription_plan("premium_month").amount_paise,
                                          "currency": "INR"})
        subscriptions.status(int(user["user_id"]), order)      # a refresh: no second capture, no second plan
        self.assertEqual(len([r for r in self.fake.requests if r[1].endswith("/capture")]), 1)
        self.assertEqual(self.pg.sql("select count(*) from sd_subscriptions;"), "1")

    def test_an_authorized_payment_of_the_wrong_amount_is_not_captured(self):
        user = self.account()
        order = self.order(user)["order_id"]
        self.fake.pay(order, status="authorized", amount=100)
        self.assertNotEqual(subscriptions.status(int(user["user_id"]), order)["status"], "paid")
        self.assertFalse([r for r in self.fake.requests if r[1].endswith("/capture")])
        self.assertFalse(subscriptions.subscription_status(int(user["user_id"]))["active"])

    def test_a_retry_after_a_failure_on_the_same_order_activates(self):
        # Razorpay's window lets the customer try again on the same order after a failure
        # (failure@razorpay, then success@razorpay).
        user = self.account()
        order = self.order(user)["order_id"]
        self.fake.pay(order, status="failed")
        self.assertEqual(subscriptions.status(int(user["user_id"]), order)["status"], "failed")
        payment = self.fake.pay(order)
        out = subscriptions.verify_checkout(int(user["user_id"]), order, payment, TP.sign(order, payment))
        self.assertEqual(out["status"], "paid")
        self.assertEqual(self.pg.sql("select count(*) from sd_subscriptions;"), "1")

    def test_a_new_order_after_a_failure_makes_one_subscription(self):
        user = self.account()
        first = self.order(user)["order_id"]
        self.fake.pay(first, status="failed")
        subscriptions.status(int(user["user_id"]), first)
        second = self.order(user)["order_id"]
        payment = self.fake.pay(second)
        subscriptions.verify_checkout(int(user["user_id"]), second, payment, TP.sign(second, payment))
        subscriptions.status(int(user["user_id"]), first)       # the old failed order stays failed
        self.assertEqual(self.pg.sql("select count(*) from sd_subscriptions;"), "1")
        statuses = sorted(h["status"] for h in subscriptions.history(int(user["user_id"])))
        self.assertEqual(statuses, ["failed", "paid"])

    def test_a_repeated_callback_or_refresh_activates_once(self):
        user = self.account()
        order = self.order(user)["order_id"]
        payment = self.fake.pay(order)
        for _ in range(3):
            subscriptions.verify_checkout(int(user["user_id"]), order, payment, TP.sign(order, payment))
            subscriptions.status(int(user["user_id"]), order)
        self.assertEqual(self.pg.sql("select count(*) from sd_subscriptions;"), "1")
        self.assertEqual(self.pg.sql("select count(*) from sd_payments;"), "1")

    def test_someone_elses_order_is_not_found(self):
        a, b = self.account("one@example.test"), self.account("two@example.test")
        order = self.order(a)["order_id"]
        with self.assertRaises(subscriptions.PaymentRefused) as caught:
            subscriptions.status(int(b["user_id"]), order)
        self.assertEqual(caught.exception.status, 404)

    def test_the_webhook_activates_and_a_duplicate_changes_nothing(self):
        user = self.account()
        order = self.order(user)["order_id"]
        payment = self.fake.pay(order)
        raw = webhook_body("payment.captured", order, payment)
        first = subscriptions.handle_webhook(raw, webhook_sign(raw), "evt_one")
        second = subscriptions.handle_webhook(raw, webhook_sign(raw), "evt_one")
        self.assertEqual((first["status"], first["duplicate"]), ("paid", False))
        self.assertEqual((second["status"], second["duplicate"]), ("paid", True))
        self.assertEqual(self.pg.sql("select count(*) from sd_subscriptions;"), "1")

    def test_a_webhook_with_a_bad_signature_is_refused(self):
        raw = webhook_body("payment.captured", "order_TEST0000000001")
        for signature in ("0" * 64, webhook_sign(raw, "another_secret"), "nonsense"):
            with self.assertRaises(subscriptions.PaymentRefused) as caught:
                subscriptions.handle_webhook(raw, signature, "evt")
            self.assertEqual(caught.exception.status, 400)
        tampered = raw.replace(b"captured", b"failed")
        with self.assertRaises(subscriptions.PaymentRefused):
            subscriptions.handle_webhook(tampered, webhook_sign(raw), "evt")

    def test_a_webhook_for_an_unknown_order_is_ignored(self):
        raw = webhook_body("payment.captured", "order_UNKNOWN000001")
        self.assertEqual(subscriptions.handle_webhook(raw, webhook_sign(raw), "evt")["ignored"], "unknown_order")

    def test_the_webhook_never_trusts_the_payload_alone(self):
        user = self.account()
        order = self.order(user)["order_id"]
        raw = webhook_body("payment.captured", order)          # says captured; Razorpay has no payment
        out = subscriptions.handle_webhook(raw, webhook_sign(raw), "evt")
        self.assertEqual(out["status"], "created")
        self.assertFalse(subscriptions.subscription_status(int(user["user_id"]))["active"])

    def test_upi_qr_payment_end_to_end(self):
        user = self.account()
        qr = subscriptions.create_qr(int(user["user_id"]), "premium_month")
        self.assertTrue(qr["qr_id"].startswith("qr_"))
        self.assertTrue(qr["image_url"].startswith("https://"))
        self.assertEqual(self.fake.qrs[qr["qr_id"]]["payment_amount"], catalog.subscription_plan("premium_month").amount_paise)
        self.assertEqual(subscriptions.status(int(user["user_id"]), qr["qr_id"])["status"], "created")
        self.fake.pay_qr(qr["qr_id"])
        self.assertEqual(subscriptions.status(int(user["user_id"]), qr["qr_id"])["status"], "paid")
        self.assertTrue(subscriptions.subscription_status(int(user["user_id"]))["active"])

    def test_upi_qr_via_webhook(self):
        user = self.account()
        qr = subscriptions.create_qr(int(user["user_id"]), "premium_month")
        payment = self.fake.pay_qr(qr["qr_id"])
        raw = webhook_body("qr_code.credited", None, payment, qr_id=qr["qr_id"])
        self.assertEqual(subscriptions.handle_webhook(raw, webhook_sign(raw), "evt_qr")["status"], "paid")

    def test_qr_not_enabled_on_the_account_says_so(self):
        self.fake.qr_disabled = True
        user = self.account()
        with self.assertRaises(subscriptions.PaymentRefused) as caught:
            subscriptions.create_qr(int(user["user_id"]), "premium_month")
        self.assertEqual(caught.exception.reason, "qr_unavailable")

    def pay(self, user):
        order = self.order(user)["order_id"]
        payment = self.fake.pay(order)
        return subscriptions.verify_checkout(int(user["user_id"]), order, payment, TP.sign(order, payment))

    def test_a_renewal_starts_when_the_current_period_ends(self):
        user = self.account()
        for _ in range(2):
            self.pay(user)
        # Two calendar months end to end (not 2 x 30 days), computed in UTC.
        self.assertEqual(self.pg.sql(
            "select (max(ends_at) = (min(starts_at) at time zone 'UTC' + interval '2 months') at time zone 'UTC') "
            "from sd_subscriptions;"), "t")

    def test_one_month_is_a_calendar_month_in_utc(self):
        user = self.account()
        self.pay(user)
        self.assertEqual(self.pg.sql(
            "select (ends_at = (starts_at at time zone 'UTC' + interval '1 month') at time zone 'UTC') "
            "from sd_subscriptions;"), "t")

    def test_a_month_starting_on_the_31st_ends_on_the_last_day_of_the_next_month(self):
        user = self.account()
        self.pay(user)
        # Controlled clock: pretend the current period ends on 31 Jan 2099, 10:00 UTC.
        self.pg.sql("update sd_subscriptions set starts_at = '2099-01-01 10:00+00', ends_at = '2099-01-31 10:00+00';")
        self.pay(user)                                            # renewal starts when that one ends
        self.assertEqual(self.pg.sql(
            "select to_char(max(ends_at) at time zone 'UTC', 'YYYY-MM-DD HH24:MI') from sd_subscriptions;"),
            "2099-02-28 10:00")

    def test_expiry_relocks_premium_keeps_free_and_keeps_history(self):
        user = self.account()
        self.pay(user)
        free_before = entitlements.decide(catalog.get("horoscope"), self.state(user))["allowed"]
        # Controlled clock: the period ended one second ago.
        self.pg.sql("update sd_subscriptions set starts_at = now() - interval '1 month', "
                    "ends_at = now() - interval '1 second';")
        accounts.reset_memory()
        st = self.state(user)
        self.assertFalse(subscriptions.subscription_status(int(user["user_id"]))["active"])
        self.assertFalse(st.premium)
        locked = entitlements.decide(catalog.get("dasha"), st)
        self.assertEqual((locked["allowed"], locked["blur"]), (False, True))
        with self.assertRaises(entitlements.AccessDenied) as caught:
            self.gen(user, "dasha")
        self.assertEqual(caught.exception.reason, "premium_required")
        self.assertEqual(entitlements.decide(catalog.get("horoscope"), st)["allowed"], free_before)
        self.assertTrue(free_before)
        self.assertEqual(self.pg.sql("select count(*) from sd_payments;"), "1")       # history kept
        self.assertEqual(subscriptions.history(int(user["user_id"]))[0]["status"], "paid")

    def test_a_renewal_after_expiry_restores_premium_from_now(self):
        user = self.account()
        self.pay(user)
        self.pg.sql("update sd_subscriptions set starts_at = now() - interval '2 months', "
                    "ends_at = now() - interval '1 month';")
        accounts.reset_memory()
        self.assertFalse(self.state(user).premium)
        self.pay(user)
        accounts.reset_memory()
        self.assertTrue(self.state(user).premium)
        self.assertEqual(self.pg.sql(
            "select (max(starts_at) > now() - interval '1 minute') from sd_subscriptions;"), "t")

    def test_an_older_server_passing_days_still_activates(self):
        # During a deploy the previous server version may still call with p_days.
        user = self.account()
        order = self.order(user)["order_id"]
        out = durable.rpc("sd_subscription_activate", {
            "p_order_id": order, "p_payment_id": "pay_OLDSERVER0001",
            "p_amount_paise": catalog.subscription_plan("premium_month").amount_paise,
            "p_days": 30, "p_method": "upi"})
        self.assertEqual(out["status"], "activated")
        self.assertEqual(self.pg.sql(
            "select round(extract(epoch from (ends_at - starts_at)) / 86400) from sd_subscriptions;"), "30")



class AIAstrologer(Db):
    """Ten free AI Astrologer answers per account, a separate counter from the reports."""

    def ask(self, user, answer=None, **kw):
        import astrologer
        return astrologer.ask(self.state(user), "When is a good time for a career change?", [], "en",
                              answer=answer or (lambda *a: {"text": "Saturn is transiting your tenth house.",
                                                            "model": "test-model",
                                                            "usage": {"input_tokens": 900, "output_tokens": 120}}),
                              **kw)

    def test_ten_free_answers_then_the_eleventh_needs_a_plan(self):
        import astrologer
        self.assertEqual(astrologer.FREE_AI_RESPONSES, 10)
        user = self.account()
        for n in range(1, 11):
            out = self.ask(user)
            self.assertEqual(out["allowance"]["remaining"], 10 - n)
        with self.assertRaises(entitlements.AccessDenied) as caught:
            self.ask(user)
        self.assertEqual(caught.exception.reason, "limit_reached")
        self.assertEqual(caught.exception.public, "You have used all 10 free AI Astrologer responses. "
                                                  "Upgrade your plan to continue your conversation.")
        # Persistent: a fresh read of the account (a new sign-in) still sees ten used.
        accounts.reset_memory()
        self.assertEqual(entitlements.summary(self.state(user))["ai_chat"],
                         {"premium": False, "used": 10, "limit": 10, "remaining": 0, "period": "life"})

    def test_a_failed_or_empty_answer_uses_no_credit(self):
        import astrologer
        user = self.account()

        def boom(*a):
            raise TimeoutError("model timed out")
        with self.assertRaises(astrologer.AnswerFailed) as caught:
            self.ask(user, answer=boom)
        self.assertIn("Nothing was used", caught.exception.public)
        with self.assertRaises(astrologer.AnswerFailed):
            self.ask(user, answer=lambda *a: {"text": "   "})
        self.assertEqual(entitlements.summary(self.state(user))["ai_chat"]["used"], 0)
        self.assertEqual(self.pg.sql("select count(*) from sd_feature_ledger where counter = 'ai_chat' "
                                     "and state = 'refunded';"), "2")

    def test_parallel_requests_cannot_pass_the_limit(self):
        import threading
        import time as _t
        user = self.account()
        for _ in range(8):
            self.ask(user)                                    # two left
        results = []

        def slow(*a):
            _t.sleep(0.3)
            return {"text": "An answer."}

        def one():
            try:
                self.ask(user, answer=slow)
                results.append("ok")
            except entitlements.AccessDenied as denied:
                results.append(denied.reason)
        threads = [threading.Thread(target=one) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count("ok"), 2, results)
        self.assertEqual(results.count("limit_reached"), 4, results)
        self.assertEqual(self.pg.sql("select count(*) from sd_feature_ledger where counter = 'ai_chat' "
                                     "and state = 'consumed';"), "10")

    def test_ai_credits_and_report_credits_are_separate(self):
        user = self.account()
        for _ in range(3):
            self.ask(user)
        self.gen(user, "strength")
        s = entitlements.summary(self.state(user))
        self.assertEqual((s["ai_chat"]["used"], s["free_reports"]["used"]), (3, 1))
        # AI answers are not listed as reports.
        self.assertEqual([r["report_type"] for r in entitlements.history(self.state(user))], ["strength"])

    def test_nothing_the_member_writes_is_stored(self):
        user = self.account()
        self.ask(user)
        row = self.pg.sql("select input::text || '|' || result::text || '|' || (summary->>'model') "
                          "|| '|' || (summary->>'input_tokens') from sd_feature_ledger where counter = 'ai_chat';")
        self.assertEqual(row, "{}|{}|test-model|900")
        self.assertNotIn("career", self.pg.sql("select coalesce(string_agg(input::text || result::text || "
                                               "coalesce(label, ''), ''), '') from sd_feature_ledger;"))

    def test_premium_uses_its_own_daily_allowance(self):
        import astrologer
        user = self.account()
        for _ in range(10):
            self.ask(user)
        order = subscriptions.create_order(int(user["user_id"]), "premium_month")["order_id"]
        payment = self.fake.pay(order)
        subscriptions.verify_checkout(int(user["user_id"]), order, payment, TP.sign(order, payment))
        out = self.ask(user)                                  # the free ten are used; Premium carries on
        self.assertEqual(out["allowance"],
                         {"premium": True, "used": 1, "limit": astrologer.PREMIUM_AI_PER_DAY,
                          "remaining": astrologer.PREMIUM_AI_PER_DAY - 1, "period": "day"})

    def test_an_unverified_account_is_asked_to_confirm_first(self):
        user = self.account()
        state = self.state(user)
        state.verified = False
        import astrologer
        with self.assertRaises(entitlements.AccessDenied) as caught:
            astrologer.ask(state, "hello", [], "en", answer=lambda *a: {"text": "x"})
        self.assertEqual(caught.exception.reason, "email_unverified")

class Crm(Db):
    def lead(self, name="Client Contact", company="Astro Portal Pvt Ltd"):
        self.pg.sql("insert into sd_enquiries (name, email, company, request_type, message, status, created_at) "
                    f"values ('{name}', 'contact@example.test', '{company}', 'api', 'We want the API', 'new', "
                    "'2026-11-18T10:00:00');")
        return int(self.pg.sql("select max(id) from sd_enquiries;"))

    def test_lead_pipeline_notes_follow_ups_and_conversion(self):
        lead = self.lead()
        rows = durable.rpc("sd_crm_leads", {"p_status": None, "p_limit": 100})
        self.assertEqual(rows[0]["lead_status"], "new")
        durable.rpc("sd_crm_set_status", {"p_kind": "enquiry", "p_id": lead, "p_status": "contacted",
                                          "p_follow_up_at": "2026-11-25T10:00:00+05:30"})
        durable.rpc("sd_crm_add_note", {"p_kind": "enquiry", "p_id": lead, "p_note_kind": "follow_up",
                                        "p_body": "Send the pricing sheet", "p_due_at": "2026-11-25T10:00:00+05:30"})
        rows = durable.rpc("sd_crm_leads", {"p_status": "contacted", "p_limit": 100})
        self.assertEqual((rows[0]["lead_status"], rows[0]["open_follow_ups"]), ("contacted", 1))
        self.assertEqual(durable.rpc("sd_crm_set_status", {"p_kind": "enquiry", "p_id": lead, "p_status": "wrong",
                                                           "p_follow_up_at": None})["status"], "bad_status")
        converted = durable.rpc("sd_crm_convert", {"p_kind": "enquiry", "p_id": lead, "p_client_id": None})
        client = durable.rpc("sd_b2b_client_get", {"p_id": converted["client_id"]})["client"]
        self.assertEqual(client["business_name"], "Astro Portal Pvt Ltd")
        self.assertEqual(durable.rpc("sd_crm_leads", {"p_status": "converted", "p_limit": 10})[0]["client_id"],
                         converted["client_id"])


@unittest.skipUnless(HAVE_FASTAPI, "FastAPI is not installed here")
class Routes(Db):
    """The real app through its HTTP routes: sign-up, reports, payments, webhook, admin CRM, API keys."""

    def setUp(self):
        super().setUp()
        import offline_engine
        self.OE = offline_engine
        offline_engine.load()
        import api
        import deps
        from fastapi.testclient import TestClient
        self.api, self.deps = api, deps
        self._local = deps._is_local_dev_request
        deps._is_local_dev_request = lambda request: False          # a real visitor, not localhost
        deps._WINDOWS = deps.ratelimit.SlidingWindow()
        self._admin = config.ADMIN_TOKEN
        config.ADMIN_TOKEN = "admin-token-for-tests-0123456789"
        self.client = TestClient(api.app, base_url="https://testserver")
        self.active = offline_engine.active()
        self.active.__enter__()

    def tearDown(self):
        self.active.__exit__(None, None, None)
        self.deps._is_local_dev_request = self._local
        config.ADMIN_TOKEN = self._admin
        super().tearDown()

    def signup(self, address="member@example.test"):
        reply = self.client.post("/api/auth/signup", json={"email": address, "password": PASSWORD})
        self.assertEqual(reply.status_code, 201, reply.text)
        return reply

    def generate(self, rid, inputs=BIRTH, **extra):
        return self.client.post("/api/reports/generate", json={"report_id": rid, "input": inputs, **extra})

    def admin(self):
        return {"X-Admin-Token": config.ADMIN_TOKEN}

    def test_anonymous_visitors_get_nothing(self):
        reply = self.generate("strength")
        self.assertEqual((reply.status_code, reply.headers["x-sd-reason"]), (401, "login_required"))
        self.assertFalse(self.client.get("/api/app/state").json()["authenticated"])

    def test_sign_up_sign_out_sign_in(self):
        self.signup()
        self.assertTrue(self.client.get("/api/app/state").json()["authenticated"])
        self.client.post("/api/auth/logout", json={})
        self.assertFalse(self.client.get("/api/app/state").json()["authenticated"])
        bad = self.client.post("/api/auth/login", json={"email": "member@example.test", "password": "nope-nope-1"})
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post("/api/auth/login", json={"email": "member@example.test", "password": PASSWORD})
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(self.client.get("/api/app/state").json()["authenticated"])

    def test_a_cross_site_or_form_post_is_refused(self):
        self.assertEqual(self.client.post("/api/auth/signup", data="email=x", headers={
            "Content-Type": "application/x-www-form-urlencoded"}).status_code, 415)
        self.signup()
        evil = self.client.post("/api/reports/generate", json={"report_id": "strength", "input": BIRTH},
                                headers={"Origin": "https://evil.example"})
        self.assertEqual(evil.status_code, 403)

    def test_ai_astrologer_route_counts_and_refuses_the_eleventh(self):
        import astrologer
        saved = astrologer._agent_answer
        astrologer._agent_answer = lambda message, history, language, birth, mode="quick": {
            "text": "Jupiter favours study this year." + (" [birth]" if birth else ""), "model": "m", "usage": {}}
        try:
            self.assertEqual(self.client.post("/api/astrologer/ask", json={"message": "hi"}).status_code, 401)
            self.signup()
            self.assertEqual(self.client.get("/api/astrologer/allowance").json()["allowance"]["remaining"], 10)
            kundli = self.generate("kundli").json()
            first = self.client.post("/api/astrologer/ask", json={"message": "My career?", "kundli_ref": kundli["ref"],
                                                                 "history": [{"role": "assistant", "content": "Namaste"}]})
            self.assertEqual(first.status_code, 200, first.text)
            self.assertTrue(first.json()["reply"].endswith("[birth]"))            # the saved Kundli was used
            self.assertEqual(first.json()["allowance"]["remaining"], 9)
            for _ in range(9):
                self.client.post("/api/astrologer/ask", json={"message": "More?"})
            eleventh = self.client.post("/api/astrologer/ask", json={"message": "And now?"})
            self.assertEqual((eleventh.status_code, eleventh.headers["x-sd-reason"]), (402, "limit_reached"))
            self.assertEqual(eleventh.json()["allowance"]["remaining"], 0)
            self.assertIn("all 10 free AI Astrologer responses", eleventh.json()["detail"])
            # Signing out and in does not reset it.
            self.client.post("/api/auth/logout", json={})
            self.client.post("/api/auth/login", json={"email": "member@example.test", "password": PASSWORD})
            self.assertEqual(self.client.get("/api/app/state").json()["summary"]["ai_chat"]["remaining"], 0)
            # The reports' own free allowance is untouched by the AI answers.
            self.assertEqual(self.client.get("/api/app/state").json()["summary"]["free_reports"]["used"], 0)
            self.assertEqual(self.client.post("/api/astrologer/ask", json={"message": "x", "language": "zz"}).status_code, 422)
        finally:
            astrologer._agent_answer = saved

    def test_ai_astrologer_failure_returns_503_and_spends_nothing(self):
        import astrologer
        saved = astrologer._agent_answer

        def busy(*a):
            raise RuntimeError("provider down")
        astrologer._agent_answer = busy
        try:
            self.signup()
            reply = self.client.post("/api/astrologer/ask", json={"message": "hello"})
            self.assertEqual(reply.status_code, 503)
            self.assertIn("Nothing was used", reply.json()["detail"])
            self.assertEqual(self.client.get("/api/astrologer/allowance").json()["allowance"]["used"], 0)
        finally:
            astrologer._agent_answer = saved

    def test_a_receipt_only_for_your_own_paid_order(self):
        self.signup()
        order = self.client.post("/api/payments/create-order", json={"plan_id": "premium_month"}).json()["order_id"]
        self.assertEqual(self.client.get(f"/api/payments/receipt/{order}").status_code, 404)        # not paid yet
        payment = self.fake.pay(order)
        ok = self.client.post("/api/payments/verify", json={"razorpay_order_id": order, "razorpay_payment_id": payment,
                                                            "razorpay_signature": TP.sign(order, payment)})
        self.assertEqual(ok.json()["status"], "paid", ok.text)
        r = self.client.get(f"/api/payments/receipt/{order}").json()
        plan = catalog.subscription_plan("premium_month")
        self.assertEqual((r["receipt_number"], r["payment_id"], r["amount_inr"], r["kind"]),
                         (order, payment, float(plan.price_inr), "Payment receipt"))
        self.assertTrue(r["ends_at"])
        self.client.post("/api/auth/logout", json={})
        self.signup("someone.else@example.test")
        self.assertEqual(self.client.get(f"/api/payments/receipt/{order}").status_code, 404)    # not theirs

    def test_every_navigation_item_has_a_page(self):
        pages = {"dashboard", "report", "astrologer", "all_reports", "my_reports", "subscription", "profile", "logout",
                 "astronomy", "timings", "dev"}
        state = self.client.get("/api/app/state").json()
        for item in state["navigation"]:
            self.assertIn(item["page"], pages, item)
            if item["page"] == "report":
                self.assertIsNotNone(catalog.get(item["report"]), item)
            if item["page"] == "dev":
                self.assertTrue(state["dev_pages"][item["id"]]["plan"], item)
        self.assertEqual(len({i["id"] for i in state["navigation"]}), len(state["navigation"]))

    def test_free_report_generates_is_saved_and_reopens(self):
        self.signup()
        reply = self.generate("strength")
        self.assertEqual(reply.status_code, 200, reply.text)
        body = reply.json()
        self.assertEqual(body["result"]["title"], "Strength Analysis")
        self.assertEqual(body["summary"]["free_reports"]["used"], 1)
        again = self.client.get(f"/api/reports/{body['ref']}").json()
        self.assertEqual(again["result"], body["result"])
        history = self.client.get("/api/reports/history").json()["reports"]
        self.assertEqual(history[0]["ref"], body["ref"])

    def test_a_premium_report_is_refused_and_no_content_is_sent(self):
        self.signup()
        reply = self.generate("dasha")
        self.assertEqual((reply.status_code, reply.headers["x-sd-reason"]), (402, "premium_required"))
        self.assertNotIn("result", reply.json())
        cards = {r["id"]: r["access_now"] for r in self.client.get("/api/app/state").json()["reports"]}
        self.assertTrue(cards["dasha"]["blur"])
        self.assertFalse(cards["strength"]["blur"])

    def test_kundli_five_times_then_the_upgrade_message(self):
        self.signup()
        for _ in range(5):
            self.assertEqual(self.generate("kundli").status_code, 200)
        sixth = self.generate("kundli")
        self.assertEqual(sixth.status_code, 402)
        self.assertEqual(sixth.json()["detail"],
                         "Your free Kundli generation limit is over. Upgrade your plan to continue.")

    def test_previews_are_cut_on_the_server_until_premium(self):
        self.signup()
        kundli = self.generate("kundli").json()
        free = self.generate("nakshatra", {}, kundli_ref=kundli["ref"]).json()["result"]
        self.assertEqual(len(free["blocks"][0]["items"]), 3)
        self.assertGreater(free["locked_count"], 0)
        no_ref = self.generate("yoga", {})
        self.assertEqual(no_ref.json().get("detail"), "Generate your Kundli first, then open this section for it.")

        # pay through the real routes: create the order, "pay" at Razorpay, verify
        order = self.client.post("/api/payments/create-order", json={"plan_id": "premium_month"}).json()
        payment = self.fake.pay(order["order_id"])
        verified = self.client.post("/api/payments/verify", json={
            "razorpay_order_id": order["order_id"], "razorpay_payment_id": payment,
            "razorpay_signature": TP.sign(order["order_id"], payment)}).json()
        self.assertEqual(verified["status"], "paid")
        self.assertTrue(self.client.get("/api/subscription/status").json()["active"])

        full = self.generate("nakshatra", {}, kundli_ref=kundli["ref"]).json()["result"]
        self.assertEqual(full["locked_count"], 0)
        self.assertEqual(len(full["blocks"][0]["items"]), full["total"])
        self.assertEqual(self.generate("dasha").status_code, 200)
        self.assertEqual(self.client.get("/api/payments/history").json()["payments"][0]["status"], "paid")

    def test_webhook_route_reads_the_raw_body(self):
        self.signup()
        order = self.client.post("/api/payments/create-order", json={"plan_id": "premium_month"}).json()
        payment = self.fake.pay(order["order_id"])
        raw = webhook_body("order.paid", order["order_id"], payment)
        bad = self.client.post("/api/payments/webhook", content=raw,
                               headers={"Content-Type": "application/json", "X-Razorpay-Signature": "0" * 64})
        self.assertEqual(bad.status_code, 400)
        missing = self.client.post("/api/payments/webhook", content=raw, headers={"Content-Type": "application/json"})
        self.assertEqual(missing.status_code, 400)
        good = self.client.post("/api/payments/webhook", content=raw, headers={
            "Content-Type": "application/json", "X-Razorpay-Signature": webhook_sign(raw),
            "X-Razorpay-Event-Id": "evt_route"})
        self.assertEqual((good.status_code, good.json()["status"]), (200, "paid"))

    def test_admin_accounts_suspension_and_business_view(self):
        for path in ("/admin/crm/users", "/admin/crm/business", "/admin/crm/failures"):
            self.assertEqual(self.client.get(path).status_code, 401, path)       # admin token required
        self.signup()
        self.assertEqual(self.generate("strength").status_code, 200)
        users = self.client.get("/admin/crm/users", headers=self.admin()).json()["users"]
        self.assertEqual(len(users), 1)
        user = users[0]
        self.assertEqual((user["email"], user["status"], user["reports"]), ("member@example.test", "active", 1))
        self.assertEqual(len(self.client.get("/admin/crm/users?q=member@", headers=self.admin()).json()["users"]), 1)
        self.assertEqual(self.client.get("/admin/crm/users?q=nobody", headers=self.admin()).json()["users"], [])
        biz = self.client.get("/admin/crm/business?days=30", headers=self.admin()).json()
        self.assertEqual((biz["accounts"]["total"], biz["accounts"]["new"], biz["reports"]["generated"]), (1, 1, 1))
        self.assertIn("estimated_cost_usd", biz["model"])
        # Suspend: the open session stops working at once, and signing in again is refused.
        self.assertTrue(self.client.get("/api/app/state").json()["authenticated"])
        done = self.client.post(f"/admin/crm/users/{user['id']}/status", json={"status": "suspended"}, headers=self.admin())
        self.assertEqual(done.status_code, 200, done.text)
        self.assertFalse(self.client.get("/api/app/state").json()["authenticated"])   # signed out at once
        self.assertEqual(self.generate("horoscope").status_code, 401)
        again = self.client.post("/api/auth/login", json={"email": "member@example.test", "password": PASSWORD})
        self.assertNotEqual(again.status_code, 200)
        self.assertEqual(self.client.get("/admin/crm/business", headers=self.admin()).json()["accounts"]["suspended"], 1)
        # Reactivate: signing in works again; reports are kept.
        self.client.post(f"/admin/crm/users/{user['id']}/status", json={"status": "active"}, headers=self.admin())
        back = self.client.post("/api/auth/login", json={"email": "member@example.test", "password": PASSWORD})
        self.assertEqual(back.status_code, 200, back.text)
        self.assertEqual(self.client.get("/admin/crm/users", headers=self.admin()).json()["users"][0]["reports"], 1)
        self.assertEqual(self.client.post("/admin/crm/users/99999/status", json={"status": "suspended"},
                                          headers=self.admin()).status_code, 404)
        self.assertEqual(self.client.post(f"/admin/crm/users/{user['id']}/status", json={"status": "deleted"},
                                          headers=self.admin()).status_code, 422)

    def test_admin_crm_and_b2b_api_keys(self):
        self.assertEqual(self.client.get("/admin/crm/leads").status_code, 401)
        enquiry = self.client.post("/api/enquiry", json={"name": "Client Contact", "email": "contact@example.com",
                                                         "company": "Astro Portal", "requestType": "api",
                                                         "message": "We would like API access for our app."})
        self.assertIn(enquiry.status_code, (200, 201), enquiry.text)
        leads = self.client.get("/admin/crm/leads?q=astro", headers=self.admin()).json()["leads"]
        self.assertEqual(len(leads), 1)
        lead = leads[0]
        self.assertEqual(self.client.post(f"/admin/crm/leads/enquiry/{lead['id']}/status",
                                          json={"status": "interested"}, headers=self.admin()).status_code, 200)
        self.client.post(f"/admin/crm/leads/enquiry/{lead['id']}/notes",
                         json={"kind": "follow_up", "body": "Call on Monday"}, headers=self.admin())
        client_id = self.client.post(f"/admin/crm/leads/enquiry/{lead['id']}/convert", json={},
                                     headers=self.admin()).json()["client_id"]
        issued = self.client.post(f"/admin/crm/clients/{client_id}/keys", json={"rate_per_minute": 3},
                                  headers=self.admin()).json()
        key = issued["api_key"]
        self.assertTrue(key.startswith("sd_"))
        detail = self.client.get(f"/admin/crm/clients/{client_id}", headers=self.admin()).json()
        self.assertNotIn(key, json.dumps(detail))                     # never shown again
        self.assertEqual(len(detail["keys"]), 1)

        usage = lambda k: self.client.get("/v1/usage", headers={"X-API-Key": k})   # noqa: E731
        self.assertEqual(usage(key).status_code, 200)
        codes = [usage(key).status_code for _ in range(4)]
        self.assertIn(429, codes)                                     # 3 a minute for this client

        rotated = self.client.post(f"/admin/crm/clients/{client_id}/keys/{issued['id']}/rotate",
                                   headers=self.admin()).json()
        self.deps._WINDOWS = self.deps.ratelimit.SlidingWindow()
        import store
        store._drop_key_caches()
        self.assertEqual(usage(key).status_code, 401)                 # the old key no longer works
        self.assertEqual(usage(rotated["api_key"]).status_code, 200)
        self.client.post(f"/admin/crm/clients/{client_id}/keys/{rotated['id']}/revoke", headers=self.admin())
        store._drop_key_caches()
        self.assertEqual(usage(rotated["api_key"]).status_code, 401)

        overview = self.client.get("/admin/crm/overview", headers=self.admin()).json()
        self.assertEqual(overview["b2b_clients"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class SqlBundle(unittest.TestCase):
    """docs/supabase_all.sql (what the README says to paste) is exactly the five files in order."""

    def test_the_bundle_matches_its_parts(self):
        with open(os.path.join(ROOT, "docs", "supabase_all.sql"), encoding="utf-8") as handle:
            bundle = handle.read()
        position = 0
        for path in TA.ALL_SQL_FILES:
            with open(path, encoding="utf-8") as handle:
                part = handle.read()
            found = bundle.find(part, position)
            self.assertGreaterEqual(found, 0, os.path.basename(path))
            position = found + len(part)
