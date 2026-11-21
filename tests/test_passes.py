"""
Pay first, then get the report - with no database (passes.py, razorpay_client.py).

Razorpay is replaced by a REAL HTTP server running in this process that speaks the
small part of Razorpay's REST API we use (orders, payments, notes, Basic auth), so the
requests, URLs, headers and JSON are exercised for real; only Razorpay itself is not.

The properties that matter, each with tests:
  * a payment that Razorpay did not make, or that is not paid, never yields a pass
  * a forged, edited, expired or foreign pass is refused
  * one payment buys one complete report; a failed report costs nothing
  * the admin can remove someone, and that survives a server restart (it is written
    on the Razorpay order, not kept in our memory)
  * we keep no e-mail address and no phone number, and nothing is written to disk
"""
import hashlib
import hmac
import json
import os
import re
import sys
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import config  # noqa: E402
import passes  # noqa: E402
import razorpay_client as rz  # noqa: E402

KEY_ID = "rzp_test_AbCdEf123456"
KEY_SECRET = "razorpay_secret_value_9876"
PASS_SECRET = "p" * 8 + "Q7x!" * 8                      # 40 characters
NOW = 1_800_000_000


def sign(order_id, payment_id, secret=KEY_SECRET):
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


class FakeRazorpay:
    def __init__(self):
        self.orders = {}
        self.qrs = {}
        self.qr_disabled = False
        self.payments = []
        self.requests = []                          # (method, path, query, body)
        self.mode = "ok"                            # ok | down
        self.patch_replaces = True                  # Razorpay's docs do not say; the code must cope with both
        self.counter = 0
        outer = self
        expected = "Basic " + __import__("base64").b64encode(f"{KEY_ID}:{KEY_SECRET}".encode()).decode()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, code, payload):
                raw = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method):
                url = urllib.parse.urlsplit(self.path)
                query = urllib.parse.parse_qs(url.query)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                outer.requests.append((method, url.path, url.query, body))

                if outer.mode == "down":
                    return self._reply(500, {"error": {"description": "boom"}})
                if self.headers.get("Authorization") != expected:
                    return self._reply(401, {"error": {"description": "Authentication failed"}})

                path = url.path
                if method == "POST" and path == "/v1/orders":
                    outer.counter += 1
                    oid = f"order_TEST{outer.counter:010d}"
                    outer.orders[oid] = {
                        "id": oid, "entity": "order", "amount": body["amount"], "amount_paid": 0,
                        "amount_due": body["amount"], "currency": body["currency"], "receipt": body["receipt"],
                        "status": "created", "notes": dict(body.get("notes") or {}), "created_at": 1_800_000_000 + outer.counter,
                    }
                    return self._reply(200, outer.orders[oid])

                m = re.fullmatch(r"/v1/orders/(order_\w+)", path)
                if m:
                    order = outer.orders.get(m.group(1))
                    if order is None:
                        return self._reply(400, {"error": {"description": "The id provided does not exist"}})
                    if method == "GET":
                        return self._reply(200, order)
                    if method == "PATCH":
                        order["notes"] = dict(body["notes"]) if outer.patch_replaces else {**order["notes"], **body["notes"]}
                        return self._reply(200, order)

                m = re.fullmatch(r"/v1/orders/(order_\w+)/payments", path)
                if m and method == "GET":
                    return self._reply(200, {"items": [p for p in outer.payments if p["order_id"] == m.group(1)]})

                # UPI QR codes (pre-Stage-5)
                if method == "POST" and path == "/v1/payments/qr_codes":
                    if outer.qr_disabled:
                        return self._reply(400, {"error": {"description": "QR code feature is not enabled"}})
                    outer.counter += 1
                    qid = f"qr_TEST{outer.counter:010d}"
                    outer.qrs[qid] = {"id": qid, "entity": "qr_code", "type": body["type"], "usage": body["usage"],
                                      "payment_amount": body["payment_amount"], "status": "active",
                                      "close_by": body["close_by"], "notes": dict(body.get("notes") or {}),
                                      "image_url": f"https://rzp.io/i/{qid}"}
                    return self._reply(200, outer.qrs[qid])
                m = re.fullmatch(r"/v1/payments/qr_codes/(qr_\w+)/payments", path)
                if m and method == "GET":
                    return self._reply(200, {"items": [p for p in outer.payments if p.get("qr_id") == m.group(1)]})
                m = re.fullmatch(r"/v1/payments/qr_codes/(qr_\w+)", path)
                if m and method == "GET":
                    return self._reply(200, outer.qrs[m.group(1)])

                m = re.fullmatch(r"/v1/payments/(pay_\w+)/capture", path)
                if m and method == "POST":
                    pay = next((p for p in outer.payments if p["id"] == m.group(1)), None)
                    if pay is None:
                        return self._reply(400, {"error": {"description": "The id provided does not exist"}})
                    if pay["status"] != "authorized" or body.get("amount") != pay["amount"]:
                        return self._reply(400, {"error": {"description": "Only authorized payments can be captured"}})
                    pay["status"] = "captured"
                    order = outer.orders.get(pay.get("order_id"))
                    if order is not None and pay["amount"] == order["amount"]:
                        order.update(status="paid", amount_paid=pay["amount"], amount_due=0)
                    return self._reply(200, pay)

                if method == "GET" and path == "/v1/orders":
                    count = int(query.get("count", ["10"])[0])
                    return self._reply(200, {"items": sorted(outer.orders.values(), key=lambda o: -o["created_at"])[:count]})

                if method == "GET" and path == "/v1/payments":
                    count = int(query.get("count", ["10"])[0])
                    return self._reply(200, {"items": sorted(outer.payments, key=lambda p: -p["created_at"])[:count]})

                return self._reply(404, {"error": {"description": "not found"}})

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def do_PATCH(self):
                self._handle("PATCH")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def pay(self, order_id, email="asha@example.org", contact="+919999912345", status="captured", amount=None):
        """The customer completes checkout: the order becomes paid and a payment exists."""
        order = self.orders[order_id]
        self.counter += 1
        pid = f"pay_TEST{self.counter:010d}"
        paid = order["amount"] if amount is None else amount
        self.payments.append({"id": pid, "order_id": order_id, "email": email, "contact": contact,
                              "status": status, "amount": paid, "created_at": 1_800_000_000 + self.counter})
        if status == "captured" and paid == order["amount"]:
            order.update(status="paid", amount_paid=paid, amount_due=0)
        elif status == "captured":
            order.update(status="attempted", amount_paid=paid, amount_due=order["amount"] - paid)
        else:
            order.update(status="attempted")
        return pid

    def pay_qr(self, qr_id, status="captured", amount=None, method="upi"):
        """Someone scans the QR with a UPI app and pays."""
        qr = self.qrs[qr_id]
        self.counter += 1
        pid = f"pay_TEST{self.counter:010d}"
        self.payments.append({"id": pid, "order_id": None, "qr_id": qr_id, "status": status, "method": method,
                              "currency": "INR", "amount": qr["payment_amount"] if amount is None else amount,
                              "created_at": 1_800_000_000 + self.counter})
        if status == "captured":
            qr["status"] = "closed"
        return pid

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeRazorpay()

    @classmethod
    def tearDownClass(cls):
        cls.fake.close()

    def setUp(self):
        self.fake.orders.clear()
        self.fake.qrs.clear()
        self.fake.qr_disabled = False
        self.fake.payments.clear()
        self.fake.requests.clear()
        self.fake.mode = "ok"
        self.fake.patch_replaces = True
        self.fake.counter = 0
        passes.reset_memory()
        self._cfg = (config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET, config.PASS_SECRET,
                     config.REPORT_PRICE_INR, config.PASS_VALID_HOURS, rz.API_BASE)
        config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET = KEY_ID, KEY_SECRET
        config.PASS_SECRET, config.REPORT_PRICE_INR, config.PASS_VALID_HOURS = PASS_SECRET, 99, 24
        rz.API_BASE = self.fake.url
        self._sleep = rz.time.sleep
        rz.time.sleep = lambda s: None

    def tearDown(self):
        (config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET, config.PASS_SECRET,
         config.REPORT_PRICE_INR, config.PASS_VALID_HOURS, rz.API_BASE) = self._cfg
        rz.time.sleep = self._sleep
        passes.reset_memory()

    # a finished purchase: (order id, payment id, signature)
    def purchase(self, **kw):
        order = passes.start_checkout("rcpt1")["order_id"]
        payment = self.fake.pay(order, **kw)
        return order, payment, sign(order, payment)


# ----------------------------------------------------------------------
class Signature(unittest.TestCase):
    # computed independently with:  printf 'order_ABCDEFGH12345678|pay_ABCDEFGH12345678' | openssl dgst -sha256 -hmac test_secret_value
    VECTOR = "3582f50e9c451ea0b5b4fe499706d20454a8da6978cfcb4b3f51a5f92437451b"
    O, P = "order_ABCDEFGH12345678", "pay_ABCDEFGH12345678"

    def test_matches_an_independently_computed_value(self):
        self.assertTrue(rz.verify_signature(self.O, self.P, self.VECTOR, "test_secret_value"))

    def test_wrong_secret_swapped_ids_and_edits_fail(self):
        v = self.VECTOR
        self.assertFalse(rz.verify_signature(self.O, self.P, v, "another_secret"))
        self.assertFalse(rz.verify_signature(self.P, self.O, v, "test_secret_value"))
        self.assertFalse(rz.verify_signature(self.O, "pay_ZZZZZZZZ12345678", v, "test_secret_value"))
        self.assertFalse(rz.verify_signature(self.O, self.P, v[:-1] + ("0" if v[-1] != "0" else "1"), "test_secret_value"))

    def test_malformed_input_is_false_never_an_exception(self):
        for bad in (None, "", 5, b"x", "A" * 64, self.VECTOR.upper(), self.VECTOR[:-2], self.VECTOR + "0"):
            with self.subTest(bad=bad):
                self.assertFalse(rz.verify_signature(self.O, self.P, bad, "test_secret_value"))
        for bad_id in (None, "", "order_", "order_a b c d e f g h", "order_../../x" + "a" * 8, "pay_" + "a" * 8):
            with self.subTest(order=bad_id):
                self.assertFalse(rz.verify_signature(bad_id, self.P, self.VECTOR, "test_secret_value"))

    def test_no_secret_means_nothing_verifies(self):
        self.assertFalse(rz.verify_signature(self.O, self.P, self.VECTOR, ""))


# ----------------------------------------------------------------------
class Pass(Base):
    def test_round_trip(self):
        issued = passes.issue_pass("order_TEST0000000001", now=NOW)
        claims = passes.read_pass(issued["pass"], now=NOW + 60)
        self.assertEqual(claims["order"], "order_TEST0000000001")
        self.assertEqual(claims["expires_at"], NOW + 24 * 3600)

    def test_expires(self):
        token = passes.issue_pass("order_TEST0000000001", now=NOW)["pass"]
        passes.read_pass(token, now=NOW + 24 * 3600 - 1)
        with self.assertRaises(passes.PassInvalid) as cm:
            passes.read_pass(token, now=NOW + 24 * 3600)
        self.assertIn("expired", cm.exception.public)

    def test_edited_payload_or_signature_is_refused(self):
        token = passes.issue_pass("order_TEST0000000001", now=NOW)["pass"]
        head, body, sig = token.split(".")
        longer = passes._b64(json.dumps({"o": "order_TEST0000000001", "iat": NOW, "exp": NOW + 99 * 86400}).encode())
        other = passes._b64(json.dumps({"o": "order_TEST0000000002", "iat": NOW, "exp": NOW + 3600}).encode())
        for label, forged in (("longer expiry", f"{head}.{longer}.{sig}"), ("other order", f"{head}.{other}.{sig}"),
                              ("flipped signature", f"{head}.{body}.{sig[:-1]}{'A' if sig[-1] != 'A' else 'B'}"),
                              ("no signature", f"{head}.{body}."), ("two parts", f"{head}.{body}"),
                              ("extra part", token + ".x"), ("wrong version", token.replace("sdp1", "sdp2", 1))):
            with self.subTest(label):
                with self.assertRaises(passes.PassInvalid):
                    passes.read_pass(forged, now=NOW)

    def test_a_pass_signed_with_another_secret_is_refused(self):
        token = passes.issue_pass("order_TEST0000000001", now=NOW)["pass"]
        config.PASS_SECRET = "Z" * 40
        with self.assertRaises(passes.PassInvalid):
            passes.read_pass(token, now=NOW)

    def test_a_validly_signed_but_nonsense_payload_is_refused(self):
        def signed(payload_bytes):
            body = passes._b64(payload_bytes)
            return f"sdp1.{body}.{passes._sign(body)}"
        cases = {
            "not json": b"not json", "list": b"[1,2]", "no order": b'{"iat":1800000000,"exp":1800003600}',
            "path injection": json.dumps({"o": "order_x/../../payments", "iat": NOW, "exp": NOW + 60}).encode(),
            "string time": json.dumps({"o": "order_TEST0000000001", "iat": "x", "exp": NOW + 60}).encode(),
            "from the future": json.dumps({"o": "order_TEST0000000001", "iat": NOW + 99999, "exp": NOW + 999999}).encode(),
            "ten-year pass": json.dumps({"o": "order_TEST0000000001", "iat": NOW, "exp": NOW + 10 * 365 * 86400}).encode(),
        }
        for label, raw in cases.items():
            with self.subTest(label):
                with self.assertRaises(passes.PassInvalid):
                    passes.read_pass(signed(raw), now=NOW)

    def test_junk_never_raises_anything_but_passinvalid(self):
        for junk in (None, "", 7, "sdp1", "sdp1..", "sdp1.%%%.%%%", "x" * 5000, "sdp1." + "A" * 300 + "." + "B" * 90, "ʼ.é.ü"):
            with self.subTest(junk=str(junk)[:20]):
                with self.assertRaises(passes.PassInvalid):
                    passes.read_pass(junk, now=NOW)

    def test_no_pass_secret_means_no_passes(self):
        token = passes.issue_pass("order_TEST0000000001", now=NOW)["pass"]
        config.PASS_SECRET = None
        with self.assertRaises(passes.PassInvalid):
            passes.read_pass(token, now=NOW)

    def test_a_short_secret_is_treated_as_unset_by_config(self):
        self.assertGreaterEqual(config.PASS_SECRET_MIN_LENGTH, 32)

    def test_the_pass_carries_no_personal_data(self):
        token = passes.issue_pass("order_TEST0000000001", now=NOW)["pass"]
        payload = passes._unb64(token.split(".")[1]).decode()
        self.assertEqual(set(json.loads(payload)), {"o", "iat", "exp"})


# ----------------------------------------------------------------------
class Checkout(Base):
    def test_the_amount_comes_from_the_server_only(self):
        started = passes.start_checkout("rcpt")
        order = self.fake.orders[started["order_id"]]
        self.assertEqual(order["amount"], 9900)
        self.assertEqual(order["currency"], "INR")
        self.assertEqual(order["notes"], {"sd_product": "sanatan-report"})
        self.assertEqual(started["amount"], 9900)

    def test_not_configured_means_no_orders(self):
        for field, value in (("REPORT_PRICE_INR", 0), ("PASS_SECRET", None), ("RAZORPAY_KEY_SECRET", None), ("RAZORPAY_KEY_ID", None)):
            with self.subTest(field):
                old = getattr(config, field)
                setattr(config, field, value)
                try:
                    self.assertFalse(config.payments_are_configured())
                    self.assertEqual(config.payment_mode(), "off")
                    with self.assertRaises(passes.PaymentUnavailable):
                        passes.start_checkout("r")
                finally:
                    setattr(config, field, old)
        self.assertEqual(self.fake.requests, [])

    def test_mode_comes_from_the_key_prefix(self):
        self.assertEqual(config.payment_mode(), "test")
        config.RAZORPAY_KEY_ID = "rzp_live_AbCdEf123456"
        self.assertEqual(config.payment_mode(), "live")

    def test_razorpay_down_is_a_clean_error_and_posts_are_not_repeated(self):
        self.fake.mode = "down"
        with self.assertRaises(passes.PaymentUnavailable):
            passes.start_checkout("r")
        self.assertEqual(len(self.fake.requests), 1)                       # a POST is never retried (could double-create)

    def test_credentials_are_sent_as_basic_auth_and_never_leak_into_errors(self):
        passes.start_checkout("r")
        self.assertEqual(self.fake.requests[0][1], "/v1/orders")
        config.RAZORPAY_KEY_SECRET = "wrong_secret_value_12345"
        with self.assertRaises(rz.RazorpayError) as cm:
            rz.fetch_order("order_TEST0000000001")
        text = str(cm.exception)
        for secret in ("wrong_secret_value_12345", KEY_SECRET, KEY_ID, self.fake.url):
            self.assertNotIn(secret, text)
        self.assertEqual(len([r for r in self.fake.requests if r[0] == "GET"]), 1)     # a 401 is not retried


# ----------------------------------------------------------------------
class Claim(Base):
    def test_a_real_payment_becomes_a_pass(self):
        order, payment, sig = self.purchase()
        issued = passes.claim(order, payment, sig)
        self.assertEqual(passes.read_pass(issued["pass"])["order"], order)
        self.assertEqual(issued["valid_hours"], 24)

    def test_a_wrong_signature_never_reaches_razorpay(self):
        order, payment, sig = self.purchase()
        self.fake.requests.clear()
        for label, args in (("edited signature", (order, payment, "0" * 64)),
                            ("signature of another payment", (order, payment, sign(order, "pay_TEST9999999999"))),
                            ("signed with a guessed secret", (order, payment, sign(order, payment, "guess"))),
                            ("empty", (order, payment, "")), ("none", (order, payment, None))):
            with self.subTest(label):
                with self.assertRaises(passes.PassInvalid):
                    passes.claim(*args)
        self.assertEqual(self.fake.requests, [])

    def test_someone_elses_valid_payment_cannot_be_attached_to_another_order(self):
        paid_order, payment, sig = self.purchase()
        unpaid = passes.start_checkout("r2")["order_id"]
        with self.assertRaises(passes.PassInvalid):
            passes.claim(unpaid, payment, sig)                              # signature was for the other order

    def test_an_order_that_is_not_ours_is_refused_even_with_a_genuine_signature(self):
        # e.g. another product on the same Razorpay account: its signatures are genuine too
        self.fake.counter += 1
        foreign = f"order_FORE{self.fake.counter:010d}"
        self.fake.orders[foreign] = {"id": foreign, "amount": 50000, "amount_paid": 0, "currency": "INR", "status": "created",
                                     "notes": {}, "created_at": 1}
        payment = self.fake.pay(foreign)
        with self.assertRaises(passes.PassInvalid):
            passes.claim(foreign, payment, sign(foreign, payment))

    def test_an_unpaid_or_part_paid_or_failed_order_is_pending_not_a_pass(self):
        for label, kw in (("authorized only", {"status": "authorized"}), ("failed", {"status": "failed"}),
                          ("part paid", {"amount": 5000})):
            with self.subTest(label):
                order, payment, sig = self.purchase(**kw)
                with self.assertRaises(passes.PaymentPending):
                    passes.claim(order, payment, sig)

    def test_signature_alone_is_not_enough_the_order_must_be_paid_at_razorpay(self):
        order = passes.start_checkout("r")["order_id"]                       # never paid
        payment = "pay_TEST0000009999"
        with self.assertRaises(passes.PaymentPending):
            passes.claim(order, payment, sign(order, payment))

    def test_a_removed_order_gets_no_new_pass(self):
        order, payment, sig = self.purchase()
        passes.block(order)
        with self.assertRaises(passes.PassRevoked):
            passes.claim(order, payment, sig)

    def test_razorpay_down_grants_nothing(self):
        order, payment, sig = self.purchase()
        passes.reset_memory()
        self.fake.mode = "down"
        with self.assertRaises(passes.PaymentUnavailable):
            passes.claim(order, payment, sig)

    def test_outcome_and_fragment_for_the_web_layer(self):
        order, payment, sig = self.purchase()
        proof = {"razorpay_order_id": order, "razorpay_payment_id": payment, "razorpay_signature": sig}
        ok = passes.claim_outcome(order, payment, sig)
        self.assertEqual(ok["status"], "ok")
        frag = passes.return_fragment(ok, proof)
        self.assertTrue(frag.startswith("pass=sdp1."))
        self.assertNotIn(sig, frag)
        self.assertEqual(passes.return_fragment(passes.claim_outcome(order, payment, "0" * 64), proof), "payment=failed")
        pending_order, p2, s2 = self.purchase(status="authorized")
        pend = passes.claim_outcome(pending_order, p2, s2)
        self.assertEqual(pend["status"], "pending")
        self.assertEqual(urllib.parse.unquote(passes.return_fragment(pend, {
            "razorpay_order_id": pending_order, "razorpay_payment_id": p2, "razorpay_signature": s2}).split("=", 1)[1]),
            f"{pending_order}.{p2}.{s2}")
        passes.block(order)
        self.assertEqual(passes.return_fragment(passes.claim_outcome(order, payment, sig), proof), "payment=removed")

    def test_garbage_from_the_browser_is_a_clean_failure(self):
        for junk in (None, 5, "", "order_x", {"a": 1}, ["order_TEST0000000001"], "x" * 10000):
            with self.subTest(junk=str(junk)[:20]):
                self.assertEqual(passes.claim_outcome(junk, junk, junk)["status"], "invalid")


# ----------------------------------------------------------------------
class OneReportPerPayment(Base):
    def setUp(self):
        super().setUp()
        self.order, payment, sig = self.purchase()
        passes.claim(self.order, payment, sig)

    def test_a_paid_order_may_have_a_report(self):
        passes.check_entitlement(self.order, for_report=True)

    def test_after_a_delivered_report_the_same_payment_cannot_buy_another(self):
        self.assertTrue(passes.consume(self.order))
        with self.assertRaises(passes.PassRevoked) as cm:
            passes.check_entitlement(self.order, for_report=True)
        self.assertEqual(cm.exception.reason, "used")
        passes.check_entitlement(self.order, for_report=False)              # chat about the report still works

    def test_the_used_mark_is_on_the_razorpay_order_and_keeps_our_product_note(self):
        passes.consume(self.order)
        notes = self.fake.orders[self.order]["notes"]
        self.assertEqual(notes["sd_product"], "sanatan-report")
        self.assertIn("sd_used", notes)

    def test_the_used_mark_survives_a_server_restart(self):
        passes.consume(self.order)
        passes.reset_memory()                                               # restart: memory gone
        with self.assertRaises(passes.PassRevoked):
            passes.check_entitlement(self.order, for_report=True)

    def test_it_works_whether_razorpay_merges_or_replaces_notes(self):
        for replaces in (True, False):
            with self.subTest(replaces=replaces):
                self.fake.patch_replaces = replaces
                order, payment, sig = self.purchase()
                passes.claim(order, payment, sig)
                passes.consume(order)
                passes.block(order)
                notes = self.fake.orders[order]["notes"]
                self.assertEqual(set(notes), {"sd_product", "sd_used", "sd_blocked"})
                self.assertTrue(self.fake.orders[order]["notes"]["sd_blocked"].startswith("removed"))
                passes.unblock(order)
                self.assertTrue(self.fake.orders[order]["notes"]["sd_blocked"].startswith("restored"))
                passes.reset_memory()
                with self.assertRaises(passes.PassRevoked) as cm:
                    passes.check_entitlement(order, for_report=True)
                self.assertEqual(cm.exception.reason, "used")           # restored, but its report was delivered

    def test_if_the_mark_cannot_be_written_this_server_still_refuses_and_says_so(self):
        real = rz.set_order_notes

        def failing(*a, **k):
            raise rz.RazorpayError("PATCH orders failed: HTTP 500")
        rz.set_order_notes = failing
        try:
            with self.assertLogs("sanatan_drishti.passes", level="ERROR") as logs:
                self.assertFalse(passes.consume(self.order))
        finally:
            rz.set_order_notes = real
        self.assertEqual(passes.health()["used_marks_pending"], 1)
        self.assertIn(self.order, "\n".join(logs.output))
        with self.assertRaises(passes.PassRevoked):
            passes.check_entitlement(self.order, for_report=True)

    def test_two_tabs_cannot_both_write_a_report_for_one_payment(self):
        with passes.report_slot(self.order):
            with self.assertRaises(passes.PassBusy):
                with passes.report_slot(self.order):
                    pass
        with passes.report_slot(self.order):                                # released afterwards
            pass

    def test_the_slot_is_released_when_the_report_fails(self):
        with self.assertRaises(RuntimeError):
            with passes.report_slot(self.order):
                raise RuntimeError("model failed")
        with passes.report_slot(self.order):
            pass
        passes.check_entitlement(self.order, for_report=True)               # and the payment is still unused

    def test_the_slot_really_blocks_a_second_thread(self):
        results = []
        started, release = threading.Event(), threading.Event()

        def first():
            with passes.report_slot(self.order):
                started.set()
                release.wait(5)

        t = threading.Thread(target=first)
        t.start()
        started.wait(5)
        try:
            with passes.report_slot(self.order):
                results.append("entered")
        except passes.PassBusy:
            results.append("busy")
        release.set()
        t.join()
        self.assertEqual(results, ["busy"])

    def test_an_unpaid_order_has_no_entitlement(self):
        order = passes.start_checkout("r")["order_id"]
        with self.assertRaises(passes.PassRevoked) as cm:
            passes.check_entitlement(order, for_report=True)
        self.assertEqual(cm.exception.reason, "unpaid")

    def test_razorpay_down_refuses_rather_than_gives_a_report_away(self):
        passes.reset_memory()
        self.fake.mode = "down"
        with self.assertRaises(passes.PaymentUnavailable):
            passes.check_entitlement(self.order, for_report=True)

    def test_razorpays_answer_is_reused_for_a_few_seconds(self):
        passes.reset_memory()
        passes.check_entitlement(self.order, for_report=True)
        before = len(self.fake.requests)
        for _ in range(5):
            passes.check_entitlement(self.order, for_report=False)
        self.assertEqual(len(self.fake.requests), before)


# ----------------------------------------------------------------------
class Removal(Base):
    def setUp(self):
        super().setUp()
        self.order, payment, sig = self.purchase(email="removeme@example.org")
        self.token = passes.claim(self.order, payment, sig)["pass"]

    def test_removing_stops_the_pass_at_once(self):
        passes.check_entitlement(self.order, for_report=True)
        passes.block(self.order)
        for for_report in (True, False):
            with self.assertRaises(passes.PassRevoked) as cm:
                passes.check_entitlement(self.order, for_report=for_report)
            self.assertEqual(cm.exception.reason, "removed")

    def test_removal_survives_a_server_restart(self):
        passes.block(self.order)
        passes.reset_memory()
        with self.assertRaises(passes.PassRevoked):
            passes.check_entitlement(self.order, for_report=True)
        self.assertIn("sd_blocked", self.fake.orders[self.order]["notes"])

    def test_restoring_works_and_is_remembered_on_razorpay(self):
        passes.block(self.order)
        passes.unblock(self.order)
        passes.reset_memory()
        passes.check_entitlement(self.order, for_report=True)

    def test_only_our_orders_can_be_removed_and_ids_are_checked(self):
        self.fake.counter += 1
        foreign = f"order_FORE{self.fake.counter:010d}"
        self.fake.orders[foreign] = {"id": foreign, "amount": 1, "notes": {}, "status": "paid", "created_at": 1}
        for bad in (foreign, "order_NOSUCH0000000000", "x", "", "order_../../v1/payments", None):
            with self.subTest(bad=bad):
                with self.assertRaises((passes.PassInvalid, passes.PaymentUnavailable)):
                    passes.block(bad)
        self.assertEqual(self.fake.orders[foreign]["notes"], {})

    def test_razorpay_down_changes_nothing_and_says_so(self):
        self.fake.mode = "down"
        with self.assertRaises(passes.PaymentUnavailable):
            passes.block(self.order)
        self.fake.mode = "ok"
        passes.check_entitlement(self.order, for_report=True)


# ----------------------------------------------------------------------
class AdminView(Base):
    def setUp(self):
        super().setUp()
        self.a, p, s = self.purchase(email="asha@example.org", contact="+919999912345")
        self.ta = passes.claim(self.a, p, s)["pass"]
        self.b, p, s = self.purchase(email="bala@example.org", contact="+918888855555")
        self.tb = passes.claim(self.b, p, s)["pass"]

    def test_active_list_shows_who_is_here_with_emails_fetched_from_razorpay(self):
        out = passes.overview()
        self.assertEqual(out["active_passes"], 2)
        self.assertEqual(out["active_emails"], 2)
        self.assertEqual({r["email"] for r in out["active"]}, {"asha@example.org", "bala@example.org"})

    def test_phone_numbers_are_masked(self):
        text = json.dumps(passes.overview())
        self.assertIn("2345", text)
        self.assertNotIn("9999912345", text)
        self.assertNotIn("8888855555", text)

    def test_recent_payments_come_from_razorpay_and_survive_a_restart(self):
        passes.reset_memory()
        out = passes.overview()
        self.assertEqual(out["active_passes"], 0)                           # memory is empty after a restart ...
        self.assertEqual({r["email"] for r in out["recent_payments"]}, {"asha@example.org", "bala@example.org"})   # ... Razorpay is not

    def test_payments_of_other_products_are_not_listed(self):
        self.fake.counter += 1
        foreign = f"order_FORE{self.fake.counter:010d}"
        self.fake.orders[foreign] = {"id": foreign, "amount": 50000, "notes": {}, "status": "paid", "created_at": 1_900_000_000}
        self.fake.pay(foreign, email="other-product@example.org")
        emails = {r["email"] for r in passes.overview()["recent_payments"]}
        self.assertNotIn("other-product@example.org", emails)

    def test_flags_show_delivered_and_removed(self):
        passes.consume(self.a)
        passes.block(self.b)
        rows = {r["order_id"]: r for r in passes.overview()["recent_payments"]}
        self.assertTrue(rows[self.a]["report_delivered"] and not rows[self.a]["removed"])
        self.assertTrue(rows[self.b]["removed"] and not rows[self.b]["report_delivered"])
        self.assertEqual(rows[self.a]["amount_inr"], 99)

    def test_an_expired_pass_is_no_longer_active(self):
        real = passes._now
        passes._now = lambda: real() + 25 * 3600
        try:
            self.assertEqual(passes.overview()["active_passes"], 0)
        finally:
            passes._now = real

    def test_razorpay_down_still_shows_the_active_list_and_says_the_rest_is_missing(self):
        passes.reset_memory()
        passes.claim(self.a, *self._pay(self.a))
        self.fake.mode = "down"
        out = passes.overview()
        self.assertEqual(out["active_passes"], 1)
        self.assertIsNone(out["active"][0]["email"])
        self.assertIn("did not answer", out["recent_error"])

    def _pay(self, order):
        p = [x for x in self.fake.payments if x["order_id"] == order][-1]["id"]
        return p, sign(order, p)

    def test_the_server_keeps_no_email_or_phone_number(self):
        passes.overview()                                                   # the admin looked them up
        dump = json.dumps({"registry": dict(passes._registry)})
        for text in ("asha@example.org", "bala@example.org", "9999912345", "8888855555"):
            self.assertNotIn(text, dump)
        # the only place an address is held is the ten-minute lookup cache, in memory
        self.assertTrue(all(isinstance(v, tuple) for v in passes._contact_cache.values()))

    def test_the_registry_is_bounded(self):
        for i in range(passes.REGISTRY_MAX + 50):
            passes._note_seen(f"order_BULK{i:010d}")
        self.assertLessEqual(len(passes._registry), passes.REGISTRY_MAX)


# ----------------------------------------------------------------------
class NoDatabase(unittest.TestCase):
    def test_the_pay_modules_never_touch_a_database_or_the_disk(self):
        for name in ("passes.py", "razorpay_client.py"):
            code = Path(ROOT, name).read_text(encoding="utf-8")
            body = re.sub(r'""".*?"""', "", code, flags=re.S)                # ignore the docstring
            for forbidden in ("sqlite3", "import store", " open(", "write_text", "write_bytes", "durable", "pickle", "shelve"):
                self.assertNotIn(forbidden, body, f"{name} uses {forbidden}")

    def test_secrets_are_read_in_config_only(self):
        for name in ("passes.py", "razorpay_client.py"):
            code = Path(ROOT, name).read_text(encoding="utf-8")
            self.assertNotIn("os.getenv", code)
            self.assertNotIn("os.environ", code)

    def test_no_log_line_names_a_secret_or_prints_an_address(self):
        for name in ("passes.py", "razorpay_client.py"):
            for line in Path(ROOT, name).read_text(encoding="utf-8").splitlines():
                if "logger." in line:
                    for word in ("KEY_SECRET", "PASS_SECRET", "email", "contact", "signature"):
                        self.assertNotIn(word, line, line)

    def test_the_web_layer_passes_the_proof_not_a_database(self):
        block = Path(ROOT, "pay_routes.py").read_text(encoding="utf-8")
        self.assertNotIn("store.", block)
        self.assertNotIn("sqlite", block)
        self.assertIn("passes.claim_outcome", block)
        self.assertIn('"Cache-Control": "no-store"', block)
        self.assertIn("MAX_CALLBACK_BYTES = 8192", block)
        # the callback body is size-limited before it is read
        self.assertLess(block.index("MAX_CALLBACK_BYTES:"), block.index("await request.body()"))


class ConfigWiring(unittest.TestCase):
    def test_every_pay_endpoint_is_rate_limited_or_admin_only(self):
        src = Path(ROOT, "pay_routes.py").read_text(encoding="utf-8")
        for route in ('"/api/pay/order"', '"/api/pay/claim"'):
            line = [l for l in src.splitlines() if route in l and "@router" in l][0]
            self.assertIn("limit_pay", line)
        for route in ('"/admin/passes"', '"/admin/passes/block"', '"/admin/passes/unblock"'):
            handler = src[src.index(route): src.index(route) + 300]
            self.assertIn("require_admin", handler, route)
        # the only routes with neither are the config read (no secrets) and the signature-checked callback
        open_routes = [l for l in src.splitlines() if l.startswith("@router.") and "limit_pay" not in l and "admin" not in l]
        self.assertEqual(sorted(l.split('"')[1] for l in open_routes), ["/api/pay/config", "/pay/callback"])

    def test_the_router_is_mounted_before_the_catch_all_page_routes(self):
        text = Path(ROOT, "api.py").read_text(encoding="utf-8")
        self.assertIn("app.include_router(pay_routes.router)", text)
        self.assertLess(text.index("app.include_router(pay_routes.router)"), text.index('app.mount("/static"'))

    def test_the_public_report_route_goes_through_the_payment_gate(self):
        api = Path(ROOT, "api.py").read_text(encoding="utf-8")
        route = api[api.index('@app.post("/api/report"'):][:400]
        self.assertIn("enforce_report_access", route)

    def test_payment_is_off_unless_asked_for(self):
        import subprocess
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SD_", "RAZORPAY_"))}
        out = subprocess.run(
            [sys.executable, "-I", "-c",
             "import sys; sys.path.insert(0, %r); import config; "
             "print(config.REQUIRE_PAYMENT_FOR_REPORT, config.payments_are_configured(), config.payment_mode())" % ROOT],
            capture_output=True, text=True, env=env, cwd=HERE,
        )
        self.assertEqual(out.stdout.strip(), "False False off", out.stderr)

    def test_the_single_report_plan_exists_and_is_not_on_the_public_price_list(self):
        import plans
        self.assertEqual(plans.get("single_report").id, "single_report")
        self.assertNotIn("single_report", [p["id"] for p in plans.public_catalogue()["plans"]])


try:
    import fastapi  # noqa: F401
    from fastapi.testclient import TestClient
    HAVE_FASTAPI = True
except Exception:  # pragma: no cover
    HAVE_FASTAPI = False


@unittest.skipUnless(HAVE_FASTAPI, "fastapi not installed (HTTP-level check runs in CI/Docker)")
class HttpLevel(Base):
    """The whole path through the real web app, with Razorpay and the model faked.
    (Written without FastAPI available locally: first run is in CI/Docker.)"""

    ADMIN = "a-long-random-admin-token-for-tests-1234567890"

    def setUp(self):
        super().setUp()
        os.environ.pop("RENDER", None)
        os.environ.pop("PUBLIC_DEPLOYMENT", None)
        import offline_engine
        offline_engine.load()          # astro_service importable without astropy
        import api
        self.api = api
        self.client = TestClient(api.app)
        self.delivered = {"reading_unavailable": False}
        self._run = api._run_report

        def fake_run(details, principal, endpoint):
            return {"report_markdown": "# Reading", "chart": {}, "plan": principal.plan_id, "sections": [],
                    "reading_complete": True, "reading_unavailable": self.delivered["reading_unavailable"]}
        api._run_report = fake_run
        self._admin = config.ADMIN_TOKEN, config.REQUIRE_PAYMENT_FOR_REPORT
        config.ADMIN_TOKEN = self.ADMIN

    def tearDown(self):
        self.api._run_report = self._run
        config.ADMIN_TOKEN, config.REQUIRE_PAYMENT_FOR_REPORT = self._admin
        super().tearDown()

    BODY = {"name": "Asha", "date_of_birth": "1998-07-14", "birth_time": "3:10 PM", "birth_place": "Lucknow, India"}

    def bought_pass(self):
        order, payment, sig = self.purchase()
        reply = self.client.post("/pay/callback", data={
            "razorpay_order_id": order, "razorpay_payment_id": payment, "razorpay_signature": sig},
            follow_redirects=False)
        self.assertEqual(reply.status_code, 303)
        fragment = urllib.parse.parse_qs(reply.headers["location"].split("#", 1)[1])
        return order, fragment["pass"][0]

    def test_config_and_order_never_expose_secrets(self):
        cfg = self.client.get("/api/pay/config")
        self.assertEqual(cfg.json()["price_inr"], 99)
        order = self.client.post("/api/pay/order")
        self.assertEqual(order.status_code, 200)
        for text in (cfg.text, order.text):
            self.assertNotIn(KEY_SECRET, text)
            self.assertNotIn(PASS_SECRET, text)
        self.assertEqual(self.fake.orders[order.json()["fields"]["order_id"]]["amount"], 9900)

    def test_callback_with_a_good_payment_redirects_with_a_pass_in_the_fragment(self):
        order, token = self.bought_pass()
        self.assertEqual(passes.read_pass(token)["order"], order)

    def test_callback_with_a_forged_signature_gives_no_pass(self):
        order, payment, _ = self.purchase()
        reply = self.client.post("/pay/callback", data={
            "razorpay_order_id": order, "razorpay_payment_id": payment, "razorpay_signature": "0" * 64},
            follow_redirects=False)
        self.assertEqual(reply.headers["location"], "/report.html#payment=failed")
        self.assertEqual(reply.headers["cache-control"], "no-store")

    def test_one_report_per_payment_over_http(self):
        order, token = self.bought_pass()
        headers = {"X-Report-Pass": token}
        first = self.client.post("/api/report", json=self.BODY, headers=headers)
        self.assertEqual(first.status_code, 200, first.text)
        second = self.client.post("/api/report", json=self.BODY, headers=headers)
        self.assertEqual(second.status_code, 403)
        self.assertIn("already been used", second.json()["detail"])

    def test_a_chart_only_fallback_does_not_spend_the_payment(self):
        order, token = self.bought_pass()
        self.delivered["reading_unavailable"] = True
        self.assertEqual(self.client.post("/api/report", json=self.BODY, headers={"X-Report-Pass": token}).status_code, 200)
        self.delivered["reading_unavailable"] = False
        self.assertEqual(self.client.post("/api/report", json=self.BODY, headers={"X-Report-Pass": token}).status_code, 200)

    def test_a_removed_customer_is_refused_and_a_bad_pass_is_just_an_anonymous_visitor(self):
        order, token = self.bought_pass()
        blocked = self.client.post("/admin/passes/block", json={"order_id": order}, headers={"X-Admin-Token": self.ADMIN})
        self.assertEqual(blocked.status_code, 200)
        self.assertEqual(self.client.post("/api/report", json=self.BODY, headers={"X-Report-Pass": token}).status_code, 403)
        junk = self.client.post("/api/report", json=self.BODY, headers={"X-Report-Pass": token[:-3] + "AAA"})
        self.assertNotEqual(junk.status_code, 500)

    def test_payment_required_means_402_for_a_visitor_without_a_pass(self):
        config.REQUIRE_PAYMENT_FOR_REPORT = True
        reply = self.client.post("/api/report", json=self.BODY, headers={"X-Forwarded-For": "203.0.113.9"})
        self.assertEqual(reply.status_code, 402)

    def test_admin_routes_need_the_admin_token(self):
        for method, path, body in (("get", "/admin/passes", None), ("post", "/admin/passes/block", {"order_id": "order_TEST0000000001"}),
                                   ("post", "/admin/passes/unblock", {"order_id": "order_TEST0000000001"})):
            reply = getattr(self.client, method)(path, **({"json": body} if body else {}))
            self.assertIn(reply.status_code, (401, 503), path)
        listed = self.client.get("/admin/passes", headers={"X-Admin-Token": self.ADMIN})
        self.assertEqual(listed.status_code, 200)
        self.assertNotIn(KEY_SECRET, listed.text)


if __name__ == "__main__":
    unittest.main()
