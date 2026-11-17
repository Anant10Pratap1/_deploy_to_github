"""
Stage 3, Loop 6: a payment belongs to an account.

  * passes.py: the paying account is written onto the Razorpay order and signed into the pass
    (the Razorpay API is a local stand-in; see test_passes.FakeRazorpay).
  * payments.py + docs/supabase_stage3_payments.sql: history and plan status per account, on a
    REAL PostgreSQL server (skipped, and reported as skipped, where PostgreSQL is not installed).
  * deps.py / pay_routes.py: the wiring that keeps anonymous visitors out (static checks here;
    the HTTP-level checks need FastAPI and live in test_usage.Routes).
"""
import base64
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import accounts  # noqa: E402
import config  # noqa: E402
import passes  # noqa: E402
import payments  # noqa: E402
import test_accounts as TA  # noqa: E402
import test_passes as TP  # noqa: E402


def _decode(body):
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def _encode(claims):
    return base64.urlsafe_b64encode(json.dumps(claims, separators=(",", ":")).encode()).decode().rstrip("=")


class PassBinding(TP.Base):

    def buy(self, user_id=None):
        order = passes.start_checkout("rcpt-bind", user_id=user_id)["order_id"]
        payment = self.fake.pay(order)
        return order, passes.claim(order, payment, TP.sign(order, payment))

    def test_the_paying_account_is_written_on_the_order(self):
        order = passes.start_checkout("r", user_id=42)["order_id"]
        self.assertEqual(self.fake.orders[order]["notes"]["sd_user"], "42")

    def test_an_order_made_without_an_account_carries_no_owner(self):
        order = passes.start_checkout("r")["order_id"]
        self.assertNotIn("sd_user", self.fake.orders[order]["notes"])

    def test_a_pass_names_the_account_that_paid(self):
        _, token = self.buy(user_id=42)
        self.assertEqual(passes.read_pass(token["pass"])["user"], "42")

    def test_a_pass_for_an_order_without_an_owner_names_nobody(self):
        _, token = self.buy()
        self.assertIsNone(passes.read_pass(token["pass"])["user"])

    def test_the_owner_cannot_be_edited_into_a_pass(self):
        _, token = self.buy(user_id=42)
        prefix, body, mac = token["pass"].split(".")
        claims = _decode(body)
        for forged in ("43", "1", "999999"):
            claims["u"] = forged
            with self.assertRaises(passes.PassInvalid, msg=forged):
                passes.read_pass(f"{prefix}.{_encode(claims)}.{mac}")

    def test_the_owner_cannot_be_stripped_to_make_a_pass_open_to_anyone(self):
        _, token = self.buy(user_id=42)
        prefix, body, mac = token["pass"].split(".")
        claims = _decode(body)
        del claims["u"]
        with self.assertRaises(passes.PassInvalid):
            passes.read_pass(f"{prefix}.{_encode(claims)}.{mac}")

    def test_only_digits_are_accepted_as_an_owner(self):
        for bad in ("abc", "4 2", "-1", "1;drop", "", None, "9" * 30):
            order = passes.start_checkout("r", user_id=bad)["order_id"]
            self.assertNotIn("sd_user", self.fake.orders[order]["notes"], repr(bad))


class Wiring(unittest.TestCase):
    deps = open(os.path.join(ROOT, "deps.py"), encoding="utf-8").read()
    pay = open(os.path.join(ROOT, "pay_routes.py"), encoding="utf-8").read()

    def test_no_report_without_an_account_even_when_sign_in_is_not_set_up(self):
        gate = self.deps[self.deps.index("def _accounts_gate_applies"):][:900]
        self.assertIn("accounts_are_required()", gate)
        self.assertNotIn("accounts_are_configured()", gate.split('"""')[2])   # the code, not the docstring
        self.assertIn("accounts_unavailable", self.deps)
        body = self.deps[self.deps.index("async def enforce_report_access"):]
        body = body[:body.index("# QUOTA")]
        self.assertIn("_accounts_unavailable()", body)

    def test_a_pass_only_works_for_the_account_that_paid(self):
        body = self.deps[self.deps.index("if x_report_pass:"):][:1700]
        self.assertIn("accounts_are_required()", body)
        self.assertIn('owner != member.claims["user_id"]', body)
        self.assertIn("claims = None", body)

    def test_a_payment_is_made_out_to_the_signed_in_account(self):
        self.assertIn("Depends(deps.require_account_to_pay)", self.pay)
        self.assertIn('user_id=(member.claims.get("user_id")', self.pay)

    def test_a_paid_report_is_recorded_against_the_account(self):
        src = open(os.path.join(ROOT, "passes.py"), encoding="utf-8").read()
        self.assertIn("payments.record(owner, order_id", src)
        self.assertIn("payments.mark_used(order_id)", src)

    def test_a_public_deployment_requires_accounts_by_default(self):
        saved = (os.environ.pop("SD_REQUIRE_ACCOUNTS", None), config.ON_RENDER, config.PUBLIC_DEPLOYMENT,
                 config.PUBLIC_BASE_URL)
        try:
            config.ON_RENDER, config.PUBLIC_DEPLOYMENT, config.PUBLIC_BASE_URL = False, False, None
            if not config.accounts_are_configured():
                self.assertFalse(config.accounts_are_required())      # a laptop with nothing set up
            config.ON_RENDER = True
            self.assertTrue(config.accounts_are_required())           # Render: always
            os.environ["SD_REQUIRE_ACCOUNTS"] = "0"
            if not config.accounts_are_configured():
                self.assertFalse(config.accounts_are_required())      # the explicit, temporary switch-off
            os.environ["SD_REQUIRE_ACCOUNTS"] = "1"
            config.ON_RENDER = False
            self.assertTrue(config.accounts_are_required())
        finally:
            old, config.ON_RENDER, config.PUBLIC_DEPLOYMENT, config.PUBLIC_BASE_URL = saved
            os.environ.pop("SD_REQUIRE_ACCOUNTS", None)
            if old is not None:
                os.environ["SD_REQUIRE_ACCOUNTS"] = old


class AccountPayments(TA.Configured):
    """The database side, on real PostgreSQL."""

    def setUp(self):
        super().setUp()
        self._saved_pay = (config.PASS_VALID_HOURS, config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET,
                           config.PASS_SECRET, config.REPORT_PRICE_INR)
        config.PASS_VALID_HOURS = 24
        config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET = "rzp_test_abc123", "secret_value_123"
        config.PASS_SECRET, config.REPORT_PRICE_INR = "p" * 40, 2

    def tearDown(self):
        (config.PASS_VALID_HOURS, config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET,
         config.PASS_SECRET, config.REPORT_PRICE_INR) = self._saved_pay
        super().tearDown()

    def user(self, address="reader@example.com"):
        return int(self.sign_in(address)["user_id"])

    def test_a_payment_is_recorded_and_shows_in_that_accounts_history(self):
        uid = self.user()
        self.assertEqual(payments.record(uid, "order_A1", "pay_A1", 200), "recorded")
        rows = payments.history(uid)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["order_id"], rows[0]["amount_paise"], rows[0]["mode"]), ("order_A1", 200, "test"))
        self.assertTrue(rows[0]["active"])
        self.assertFalse(rows[0]["report_used"])

    def test_recording_the_same_payment_twice_changes_nothing(self):
        uid = self.user()
        self.assertEqual(payments.record(uid, "order_A1", "pay_A1", 200), "recorded")
        self.assertEqual(payments.record(uid, "order_A1", "pay_A1", 200), "exists")
        self.assertEqual(len(payments.history(uid)), 1)
        self.assertEqual(payments.status(uid)["payments"], 1)

    def test_a_payment_can_only_ever_belong_to_one_account(self):
        a, b = self.user("first@example.com"), self.user("second@example.com")
        payments.record(a, "order_A1", "pay_A1", 200)
        self.assertEqual(payments.record(b, "order_A1", "pay_A1", 200), "owner_mismatch")
        self.assertEqual(payments.history(b), [])
        self.assertEqual(len(payments.history(a)), 1)

    def test_an_account_never_sees_anothers_payments(self):
        a, b = self.user("first@example.com"), self.user("second@example.com")
        payments.record(a, "order_A1", "pay_A1", 200)
        payments.record(b, "order_B1", "pay_B1", 500)
        self.assertEqual([r["order_id"] for r in payments.history(a)], ["order_A1"])
        self.assertEqual([r["order_id"] for r in payments.history(b)], ["order_B1"])
        self.assertEqual(payments.status(b)["total_inr"], 5.0)

    def test_plan_status_follows_the_payment_and_its_report(self):
        uid = self.user()
        self.assertEqual(payments.status(uid), {"premium_active": False, "premium_until": None,
                                                "paid_reports_available": 0, "payments": 0, "total_inr": 0.0})
        payments.record(uid, "order_A1", "pay_A1", 200)
        s = payments.status(uid)
        self.assertTrue(s["premium_active"])
        self.assertEqual(s["paid_reports_available"], 1)
        self.assertTrue(payments.mark_used("order_A1"))
        s = payments.status(uid)
        self.assertTrue(s["premium_active"])                  # the unlock lasts its 24 hours
        self.assertEqual(s["paid_reports_available"], 0)      # but the one paid report is spent
        self.assertTrue(payments.history(uid)[0]["report_used"])

    def test_an_expired_unlock_is_no_longer_active_but_stays_in_the_history(self):
        uid = self.user()
        payments.record(uid, "order_A1", "pay_A1", 200)
        self.pg.sql("update sd_payments set expires_at = now() - interval '1 hour';")
        s = payments.status(uid)
        self.assertEqual((s["premium_active"], s["paid_reports_available"], s["payments"]), (False, 0, 1))
        self.assertFalse(payments.history(uid)[0]["active"])

    def test_the_history_and_status_survive_signing_out_and_in_again(self):
        uid = self.user()
        payments.record(uid, "order_A1", "pay_A1", 200)
        accounts.reset_memory()
        self.assertEqual(self.user(), uid)                    # the same account on a new sign-in
        self.assertEqual(len(payments.history(uid)), 1)
        self.assertTrue(payments.status(uid)["premium_active"])

    def test_the_same_mailbox_spelled_another_way_is_the_same_account_and_history(self):
        first = self.user("Reader+one@example.com")
        payments.record(first, "order_A1", "pay_A1", 200)
        second = self.user("reader@example.com")
        self.assertEqual(first, second)
        self.assertEqual(len(payments.history(second)), 1)

    def test_a_database_that_is_down_never_blocks_a_paid_customer(self):
        uid = self.user()
        self.shim.mode = "down"
        self.assertEqual(payments.record(uid, "order_A1", "pay_A1", 200), "failed")      # logged, not raised
        self.assertFalse(payments.mark_used("order_A1"))
        with self.assertRaises(payments.PaymentsUnavailable):
            payments.history(uid)
        with self.assertRaises(payments.PaymentsUnavailable):
            payments.status(uid)

    def test_without_accounts_nothing_is_recorded(self):
        config.DURABLE_URL = ""
        self.assertEqual(payments.record(1, "order_A1", "pay_A1", 200), "skipped")
        self.assertFalse(payments.mark_used("order_A1"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
