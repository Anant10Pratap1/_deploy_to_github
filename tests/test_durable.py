"""
Durable lead storage (durable.py + its use in store.py).

The external store is replaced by a REAL HTTP server running in this process that
speaks the small part of PostgREST (Supabase) that we use: POST with
Prefer: return=representation, GET with order/limit/id=eq filters, PATCH by id,
API-key checking, and switchable failures. So the requests, headers, URLs and
JSON are exercised for real; only Supabase itself is not.

The central property: a booking saved while the app's own database file is
thrown away (a free host restarting) is still there afterwards.
"""
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import config  # noqa: E402
import durable  # noqa: E402
import store  # noqa: E402

KEY = "sb_secret_test_key_value_123456789"
JWT_KEY = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.c2lnbmF0dXJl"


class FakeSupabase:
    """An in-memory PostgREST look-alike on 127.0.0.1."""

    def __init__(self):
        self.tables = {"sd_meeting_bookings": [], "sd_enquiries": [], "sd_feedback": [],
                       "sd_api_keys": [], "sd_usage": []}
        self.next_id = 1
        self.mode = "ok"                    # ok | down (500) | refuse (401) | slow-then-ok
        self.requests = []                  # (method, path, query, headers, body)
        self.failures_left = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, code, payload=None, extra=None):
                raw = json.dumps(payload).encode() if payload is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method):
                url = urllib.parse.urlsplit(self.path)
                query = urllib.parse.parse_qs(url.query)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                outer.requests.append((method, url.path, url.query, dict(self.headers), body))

                if outer.mode == "down" or outer.failures_left > 0:
                    outer.failures_left = max(0, outer.failures_left - 1)
                    return self._reply(500, {"message": "boom"})
                if outer.mode == "refuse" or self.headers.get("apikey") not in (KEY, JWT_KEY):
                    return self._reply(401, {"message": "Invalid API key"})

                m = re.match(r"^/rest/v1/(sd_\w+)$", url.path)
                if not m or m.group(1) not in outer.tables:
                    return self._reply(404, {"message": "relation does not exist"})
                rows = outer.tables[m.group(1)]

                def as_time(text):
                    try:
                        return datetime.fromisoformat(str(text))
                    except ValueError:
                        return None

                def compare(have, op, want):
                    if op in ("eq", "neq"):
                        same = str(have) == want
                        return same if op == "eq" else not same
                    a, b = as_time(have), as_time(want)
                    if a is None or b is None:                       # not timestamps: compare as numbers or text
                        try:
                            a, b = float(have), float(want)
                        except (TypeError, ValueError):
                            a, b = str(have), want
                    return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]

                def matching():
                    found = list(rows)
                    for column, values in query.items():
                        if column in ("select", "order", "limit"):
                            continue
                        for value in values:
                            op, _, want = value.partition(".")
                            found = [r for r in found if r.get(column) is not None and compare(r[column], op, want)]
                    return found

                if method == "POST":
                    row = dict(body)
                    if m.group(1) == "sd_api_keys" and any(r["key_hash"] == row.get("key_hash") for r in rows):
                        return self._reply(409, {"message": "duplicate key value"})
                    row["id"] = outer.next_id
                    outer.next_id += 1
                    rows.append(row)
                    return self._reply(201, [row])

                if method == "GET":
                    found = matching()
                    order = query.get("order", ["id.desc"])[0]
                    if order.startswith("created_at"):
                        found = sorted(found, key=lambda r: (r.get("created_at") or "", r["id"]), reverse=True)
                    else:
                        found = sorted(found, key=lambda r: r["id"], reverse=order.endswith("desc"))
                    limit = int(query.get("limit", ["1000"])[0])
                    extra = {}
                    if "count=exact" in (self.headers.get("Prefer") or ""):
                        extra["Content-Range"] = (f"0-{max(len(found[:limit]) - 1, 0)}/{len(found)}" if found else "*/0")
                    return self._reply(200, found[:limit], extra)

                if method == "PATCH":
                    found = matching()
                    for r in found:
                        r.update(body)
                    return self._reply(200, found)

                return self._reply(405, None)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def do_PATCH(self):
                self._handle("PATCH")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Base(unittest.TestCase):
    key = KEY

    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()

    @classmethod
    def tearDownClass(cls):
        cls.fake.close()

    def setUp(self):
        self.fake.mode = "ok"
        self.fake.failures_left = 0
        for rows in self.fake.tables.values():
            rows.clear()
        self.fake.next_id = 1
        self.fake.requests.clear()
        self._cfg = (config.DURABLE_URL, config.DURABLE_KEY)
        config.DURABLE_URL, config.DURABLE_KEY = self.fake.url, self.key
        self._sleep = durable.time.sleep
        durable.time.sleep = lambda s: None
        durable._last_keepalive = 0.0

    def tearDown(self):
        config.DURABLE_URL, config.DURABLE_KEY = self._cfg
        durable.time.sleep = self._sleep


class Client(Base):
    def test_round_trip_of_each_table(self):
        b = durable.insert("meeting_bookings", {"name": "A", "email": "a@x.com", "status": "new", "created_at": "2026-11-16T10:00:00"})
        self.assertEqual(b["id"], 1)
        self.assertEqual(b["name"], "A")
        self.assertIsNone(b["company"])
        durable.insert("enquiries", {"name": "E", "email": "e@x.com", "status": "new", "created_at": "2026-11-16T11:00:00"})
        durable.insert("feedback", {"name": "F", "rating": 4, "created_at": "2026-11-16T12:00:00"})
        self.assertEqual([r["name"] for r in durable.select("meeting_bookings")], ["A"])
        self.assertEqual(durable.select("feedback")[0]["rating"], 4)

    def test_newest_first_and_limit(self):
        for i in range(5):
            durable.insert("enquiries", {"name": f"n{i}", "email": "x@y.com", "status": "new", "created_at": f"2026-11-16T10:0{i}:00"})
        names = [r["name"] for r in durable.select("enquiries", 3)]
        self.assertEqual(names, ["n4", "n3", "n2"])

    def test_get_and_set_status(self):
        row = durable.insert("meeting_bookings", {"name": "A", "email": "a@x.com", "status": "new", "created_at": "t"})
        self.assertTrue(durable.set_status("meeting_bookings", row["id"], "scheduled"))
        self.assertEqual(durable.get("meeting_bookings", row["id"])["status"], "scheduled")
        self.assertFalse(durable.set_status("meeting_bookings", 999, "closed"))
        self.assertIsNone(durable.get("meeting_bookings", 999))

    def test_unknown_columns_are_not_sent_and_unknown_tables_refused(self):
        durable.insert("enquiries", {"name": "E", "email": "e@x.com", "status": "new", "created_at": "t", "is_admin": True, "id": 77})
        body = self.fake.requests[-1][4]
        self.assertNotIn("is_admin", body)
        self.assertNotIn("id", body)
        with self.assertRaises(durable.DurableError):
            durable.select("not_a_table")
        with self.assertRaises(durable.DurableError):
            durable.set_status("feedback", 1, "x")             # no status column

    def test_feedback_average(self):
        self.assertIsNone(durable.feedback_average())
        for r in (5, 4, 3):
            durable.insert("feedback", {"name": "F", "rating": r, "created_at": "t"})
        self.assertEqual(durable.feedback_average(), 4.0)

    def test_hostile_text_travels_as_json_not_in_the_url(self):
        evil = "x'; DROP TABLE sd_enquiries; --&select=*&id=eq.1"
        durable.insert("enquiries", {"name": evil, "email": "e@x.com", "status": "new", "created_at": "t"})
        method, path, query, headers, body = self.fake.requests[-1]
        self.assertEqual(path, "/rest/v1/sd_enquiries")
        self.assertEqual(query, "")
        self.assertEqual(body["name"], evil)
        self.assertEqual(durable.select("enquiries")[0]["name"], evil)

    def test_ids_in_urls_are_integers_only(self):
        with self.assertRaises((ValueError, TypeError)):
            durable.get("enquiries", "1;drop")


class Keys(Base):
    def test_secret_key_goes_in_apikey_only(self):
        durable.select("feedback")
        headers = {k.lower(): v for k, v in self.fake.requests[-1][3].items()}
        self.assertEqual(headers["apikey"], KEY)
        self.assertNotIn("authorization", headers)

    def test_jwt_style_key_is_also_sent_as_bearer(self):
        config.DURABLE_KEY = JWT_KEY
        durable.select("feedback")
        headers = {k.lower(): v for k, v in self.fake.requests[-1][3].items()}
        self.assertEqual(headers["authorization"], "Bearer " + JWT_KEY)

    def test_a_refused_key_raises_without_retrying_and_without_leaking_it(self):
        config.DURABLE_KEY = "wrong-key-value-123456"
        with self.assertRaises(durable.DurableError) as cm:
            durable.select("feedback")
        self.assertEqual(len(self.fake.requests), 1)                 # 401 is not retried
        self.assertNotIn("wrong-key", str(cm.exception))
        self.assertNotIn(self.fake.url, str(cm.exception))

    def test_a_publishable_key_is_named_as_the_cause_without_leaking_it(self):
        # The live failure of 18 Nov 2026: the publishable key was pasted
        # where the secret key belongs, and every signup answered HTTP 401.
        config.DURABLE_KEY = "sb_publishable_" + "Q" * 31
        with self.assertRaises(durable.DurableError) as cm:
            durable.select("feedback")
        self.assertIn("publishable key", str(cm.exception))
        self.assertNotIn("Q" * 8, str(cm.exception))
        with self.assertRaises(durable.DurableError) as cm:
            durable.rpc(sorted(durable.RPC_FUNCTIONS)[0], {})
        self.assertIn("publishable key", str(cm.exception))
        self.assertNotIn("Q" * 8, str(cm.exception))

    def test_a_masked_or_broken_key_is_named_without_leaking_it(self):
        # The second live failure of 18 Nov 2026: "unreachable: ValueError".
        for bad, words in (("sb_secret_AbC12" + "•" * 16, "masking dots"),
                           ("sb_secret_AbC12\nZZZZZZZZ", "line break"),
                           ("sb_secret_AbC12é", "non-ASCII")):
            config.DURABLE_KEY = bad
            self.fake.requests.clear()
            with self.assertRaises(durable.DurableError) as cm:
                durable.select("feedback")
            self.assertIn(words, str(cm.exception))
            self.assertNotIn("AbC12", str(cm.exception))
            with self.assertRaises(durable.DurableError) as cm:
                durable.rpc(sorted(durable.RPC_FUNCTIONS)[0], {})
            self.assertIn(words, str(cm.exception))
        self.assertEqual(durable.key_shape_problem("sb_secret_" + "a" * 31), "")

    def test_a_line_break_pasted_inside_the_key_is_removed_by_config(self):
        import importlib
        saved = os.environ.get("SUPABASE_SERVICE_KEY"), os.environ.get("SUPABASE_URL")
        os.environ["SUPABASE_URL"] = "https://project.supabase.co"
        os.environ["SUPABASE_SERVICE_KEY"] = " sb_secret_AbC12\nZZZZZZZZ_yyyy \r\n"
        try:
            fresh = importlib.reload(config)
            self.assertEqual(fresh.DURABLE_KEY, "sb_secret_AbC12ZZZZZZZZ_yyyy")
            os.environ["SUPABASE_SERVICE_KEY"] = "  \n "
            self.assertIsNone(importlib.reload(config).DURABLE_KEY)
        finally:
            for name, value in zip(("SUPABASE_SERVICE_KEY", "SUPABASE_URL"), saved):
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
            importlib.reload(config)

    def test_key_kind(self):
        import base64 as b64, json as js
        def jwt(role):
            body = b64.urlsafe_b64encode(js.dumps({"role": role}).encode()).decode().rstrip("=")
            return "eyJhbGciOiJIUzI1NiJ9." + body + ".sig"
        self.assertEqual(durable.key_kind("sb_secret_abc"), "secret")
        self.assertEqual(durable.key_kind("sb_publishable_abc"), "publishable")
        self.assertEqual(durable.key_kind(jwt("service_role")), "service_role")
        self.assertEqual(durable.key_kind(jwt("anon")), "anon")
        self.assertEqual(durable.key_kind("eyJ.not-base64!.x"), "unknown")
        self.assertEqual(durable.key_kind(""), "unknown")


class Failures(Base):
    def test_one_server_error_is_retried_once(self):
        self.fake.failures_left = 1
        durable.insert("enquiries", {"name": "E", "email": "e@x.com", "status": "new", "created_at": "t"})
        self.assertEqual(len(self.fake.requests), 2)

    def test_persistent_server_error_raises(self):
        self.fake.mode = "down"
        with self.assertRaises(durable.DurableError):
            durable.select("feedback")
        self.assertEqual(len(self.fake.requests), 2)

    def test_unreachable_host_raises_a_clean_error(self):
        config.DURABLE_URL = "http://127.0.0.1:9"                     # nothing listens there
        with self.assertRaises(durable.DurableError) as cm:
            durable.select("feedback")
        self.assertNotIn("127.0.0.1", str(cm.exception))

    def test_not_configured_raises_and_reports_false(self):
        config.DURABLE_URL, config.DURABLE_KEY = "", None
        self.fake.requests.clear()          # setUp ran with the store on (it loads admin settings)
        self.assertFalse(durable.configured())
        with self.assertRaises(durable.DurableError):
            durable.select("feedback")
        self.assertEqual(durable.probe(), {"configured": False, "reachable": False})

    def test_probe_reports_missing_tables_without_secrets(self):
        out = durable.probe()
        self.assertEqual(out, {"configured": True, "reachable": True})
        self.fake.tables.pop("sd_feedback")
        out = durable.probe()
        self.assertTrue(out["configured"] and not out["reachable"])
        self.assertNotIn(KEY, json.dumps(out))
        self.assertNotIn(self.fake.url, json.dumps(out))


class WithStore(Base):
    """store.py with the external store on, and with it off."""

    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        self._saved = (store._DB_PATH, store._initialised)
        self.use_local_db("one.db")

    def tearDown(self):
        store._DB_PATH, store._initialised = self._saved
        super().tearDown()

    def use_local_db(self, name):
        """Point the app at a brand-new database file: what a restarted free host looks like."""
        store._DB_PATH = type(store._DB_PATH)(os.path.join(self.dir, name))
        store._initialised = False
        store.init()

    def book(self, name="Asha", email="asha@example.org"):
        return store.create_meeting_booking(
            name=name, company="Co", email=email, phone="+91 99999 99999", website="https://co.example",
            business_type="Other", requirement="API", preferred_datetime="2026-11-20T10:30",
            message="hi", created_at=datetime(2026, 11, 16, 10, 0, tzinfo=timezone.utc),
        )

    def test_a_booking_survives_the_local_database_being_wiped(self):
        saved = self.book()
        self.assertEqual(saved["name"], "Asha")
        self.use_local_db("two.db")                                  # the restart
        rows = store.list_meeting_bookings()
        self.assertEqual([r["name"] for r in rows], ["Asha"])
        self.assertEqual(rows[0]["phone"], "+91 99999 99999")
        self.assertEqual(rows[0]["status"], "new")

    def test_status_change_survives_too(self):
        saved = self.book()
        self.assertTrue(store.update_meeting_booking_status(saved["id"], "contacted"))
        self.use_local_db("two.db")
        self.assertEqual(store.list_meeting_bookings()[0]["status"], "contacted")
        self.assertFalse(store.update_meeting_booking_status(424242, "closed"))

    def test_enquiries_and_feedback_survive(self):
        store.create_enquiry("E", "e@example.org", "Co", "demo", "msg", datetime(2026, 11, 16, tzinfo=timezone.utc))
        store.create_feedback("F", "f@example.org", None, "good", 5, datetime(2026, 11, 16, tzinfo=timezone.utc), phone=None)
        self.use_local_db("two.db")
        self.assertEqual(store.list_enquiries()[0]["name"], "E")
        self.assertEqual(store.list_feedback()[0]["rating"], 5)
        self.assertEqual(store.feedback_average_rating(), 5.0)

    def test_result_has_the_same_shape_as_the_local_one(self):
        remote = self.book()
        config.DURABLE_URL, config.DURABLE_KEY = "", None
        self.fake.requests.clear()          # setUp ran with the store on (it loads admin settings)
        local = self.book()
        self.assertEqual(set(remote), set(local))

    def test_when_the_store_is_down_the_visitor_still_gets_a_saved_booking(self):
        self.fake.mode = "down"
        saved = self.book("Offline Olga")
        self.assertEqual(saved["name"], "Offline Olga")
        listed = store.list_meeting_bookings()                       # falls back to the local file
        self.assertEqual([r["name"] for r in listed], ["Offline Olga"])

    def test_the_failure_is_logged_loudly_without_secrets(self):
        self.fake.mode = "down"
        with self.assertLogs("sanatan_drishti.store", level="ERROR") as logs:
            self.book()
        text = "\n".join(logs.output)
        self.assertIn("NOT safe across a restart", text)
        self.assertNotIn(KEY, text)
        self.assertNotIn(self.fake.url, text)

    def test_not_configured_means_exactly_the_old_behaviour(self):
        config.DURABLE_URL, config.DURABLE_KEY = "", None
        self.fake.requests.clear()          # setUp ran with the store on (it loads admin settings)
        self.book("Local Lena")
        self.assertEqual(self.fake.requests, [])
        self.assertEqual([r["name"] for r in store.list_meeting_bookings()], ["Local Lena"])
        self.use_local_db("two.db")
        self.assertEqual(store.list_meeting_bookings(), [])           # wiped, as on a free host


class KeysAndUsage(WithStore):
    """Business API keys and what they have used: kept in the external store, so a
    key handed to a customer still works after the app's own file is thrown away."""

    def setUp(self):
        super().setUp()
        store._drop_key_caches()

    def tearDown(self):
        store._drop_key_caches()
        super().tearDown()

    def test_a_key_survives_the_local_database_being_wiped(self):
        made = store.create_api_key("Acme Ltd", "business", 500)
        self.use_local_db("two.db")                                  # the restart
        store._drop_key_caches()                                     # and a cold cache
        found = store.lookup_api_key(made["api_key"])
        self.assertIsNotNone(found)
        self.assertEqual(found["label"], "Acme Ltd")
        self.assertEqual(found["monthly_limit"], 500)
        self.assertEqual([k["label"] for k in store.list_api_keys()], ["Acme Ltd"])

    def test_only_the_hash_is_stored_never_the_key(self):
        made = store.create_api_key("Acme Ltd")
        stored = json.dumps(self.fake.tables["sd_api_keys"])
        self.assertNotIn(made["api_key"], stored)
        self.assertIn(store.hash_key(made["api_key"]), stored)
        listed = json.dumps(store.list_api_keys())
        self.assertNotIn("key_hash", listed)
        self.assertNotIn(made["api_key"], listed)

    def test_wrong_and_empty_keys_are_not_found(self):
        store.create_api_key("Acme Ltd")
        self.assertIsNone(store.lookup_api_key("sd_live_not-a-real-key"))
        self.assertIsNone(store.lookup_api_key(""))

    def test_a_revoked_key_stops_working_and_the_revocation_survives(self):
        made = store.create_api_key("Acme Ltd")
        self.assertIsNotNone(store.lookup_api_key(made["api_key"]))
        self.assertTrue(store.revoke_api_key(made["id"]))
        self.assertIsNone(store.lookup_api_key(made["api_key"]))     # at once, not after the cache expires
        self.assertFalse(store.revoke_api_key(made["id"]))           # already revoked
        self.use_local_db("two.db")
        store._drop_key_caches()
        self.assertIsNone(store.lookup_api_key(made["api_key"]))
        self.assertEqual(store.list_api_keys()[0]["active"], 0)

    def test_a_new_key_is_usable_at_once_even_after_a_miss_was_cached(self):
        self.assertIsNone(store.lookup_api_key("sd_live_future-key"))
        made = store.create_api_key("Acme Ltd")
        self.assertIsNotNone(store.lookup_api_key(made["api_key"]))

    def test_lookups_are_cached_for_a_few_seconds(self):
        made = store.create_api_key("Acme Ltd")
        store.lookup_api_key(made["api_key"])
        before = len(self.fake.requests)
        for _ in range(5):
            self.assertIsNotNone(store.lookup_api_key(made["api_key"]))
        self.assertEqual(len(self.fake.requests), before)

    def test_last_used_is_stamped_but_not_on_every_request(self):
        made = store.create_api_key("Acme Ltd")
        store.lookup_api_key(made["api_key"])
        self.assertIsNotNone(self.fake.tables["sd_api_keys"][0]["last_used_at"])
        patches = [r for r in self.fake.requests if r[0] == "PATCH"]
        store._drop_key_caches()
        store.lookup_api_key(made["api_key"])                        # fresh stamp: no second PATCH
        self.assertEqual([r for r in self.fake.requests if r[0] == "PATCH"], patches)

    def test_when_the_store_is_down_a_known_key_keeps_working_for_a_while(self):
        made = store.create_api_key("Acme Ltd")
        store.lookup_api_key(made["api_key"])
        self.fake.mode = "down"
        digest = store.hash_key(made["api_key"])
        fetched, row = store._key_cache[digest]
        store._key_cache[digest] = (fetched - 60, row)               # past "fresh", inside "stale"
        with self.assertLogs("sanatan_drishti.store", level="ERROR"):
            found = store.lookup_api_key(made["api_key"])
        self.assertEqual(found["label"], "Acme Ltd")

    def test_when_the_store_is_down_an_unknown_key_is_refused_not_guessed(self):
        self.fake.mode = "down"
        with self.assertLogs("sanatan_drishti.store", level="ERROR"):
            with self.assertRaises(store.DurableUnavailable):
                store.lookup_api_key("sd_live_never-seen")

    def test_a_stale_answer_is_not_used_forever(self):
        made = store.create_api_key("Acme Ltd")
        store.lookup_api_key(made["api_key"])
        self.fake.mode = "down"
        digest = store.hash_key(made["api_key"])
        fetched, row = store._key_cache[digest]
        store._key_cache[digest] = (fetched - 3600, row)
        with self.assertLogs("sanatan_drishti.store", level="ERROR"):
            with self.assertRaises(store.DurableUnavailable):
                store.lookup_api_key(made["api_key"])

    def test_creating_or_revoking_while_the_store_is_down_fails_loudly_and_creates_nothing_local(self):
        self.fake.mode = "down"
        with self.assertLogs("sanatan_drishti.store", level="ERROR"):
            with self.assertRaises(store.DurableUnavailable):
                store.create_api_key("Acme Ltd")
            with self.assertRaises(store.DurableUnavailable):
                store.revoke_api_key(1)
        config.DURABLE_URL, config.DURABLE_KEY = "", None
        self.fake.requests.clear()          # setUp ran with the store on (it loads admin settings)
        self.assertEqual(store.list_api_keys(), [])                  # no silent local copy that would vanish

    def test_the_key_list_is_cached_and_cleared_by_changes(self):
        first = store.create_api_key("One")
        self.assertEqual(len(store.list_api_keys()), 1)
        before = len(self.fake.requests)
        store.list_api_keys()
        self.assertEqual(len(self.fake.requests), before)
        store.create_api_key("Two")
        self.assertEqual({k["label"] for k in store.list_api_keys()}, {"One", "Two"})
        store.revoke_api_key(first["id"])
        self.assertEqual(sorted(k["active"] for k in store.list_api_keys()), [0, 1])

    def test_the_key_list_survives_a_short_outage_but_a_cold_start_refuses(self):
        store.create_api_key("One")
        store.list_api_keys()
        self.fake.mode = "down"
        store._keys_cache = (store._keys_cache[0] - 60, store._keys_cache[1])
        with self.assertLogs("sanatan_drishti.store", level="ERROR"):
            self.assertEqual(len(store.list_api_keys()), 1)
        store._drop_key_caches()
        with self.assertRaises(store.DurableUnavailable):
            store.list_api_keys()

    def test_not_configured_keeps_the_old_local_behaviour(self):
        config.DURABLE_URL, config.DURABLE_KEY = "", None
        self.fake.requests.clear()          # setUp ran with the store on (it loads admin settings)
        made = store.create_api_key("Local Co")
        self.assertEqual(self.fake.requests, [])
        self.assertEqual(store.lookup_api_key(made["api_key"])["label"], "Local Co")
        self.assertTrue(store.revoke_api_key(made["id"]))
        self.use_local_db("two.db")
        self.assertEqual(store.list_api_keys(), [])                  # wiped, as on a free host

    # ---- usage -------------------------------------------------------------

    def use(self, key_id, endpoint="/report", ok=True, identity=None):
        store.record_usage(identity or f"key:{key_id}", endpoint, "business", ok, key_id=key_id,
                           model="m", input_tokens=10, output_tokens=20)

    def test_key_usage_counts_survive_the_local_database_being_wiped(self):
        for _ in range(3):
            self.use(7)
        self.use(7, ok=False)
        self.use(7, endpoint="/chat")
        self.use(8)
        self.use_local_db("two.db")
        self.assertEqual(store.usage_this_month("key:7"), 4)                       # 3 reports + 1 chat, failure not counted
        self.assertEqual(store.usage_this_month("key:7", exclude_chat=True), 3)
        self.assertEqual(store.usage_today("key:7"), 4)
        self.assertEqual(store.usage_today("key:7", exclude_chat=True), 3)
        self.assertEqual(store.chat_usage_today("key:7"), 1)
        self.assertEqual(store.usage_this_month("key:8"), 1)
        self.assertEqual(store.usage_this_month("key:9"), 0)

    def test_old_usage_is_not_counted_in_this_month(self):
        self.use(7)
        self.fake.tables["sd_usage"][0]["created_at"] = "2020-01-05T10:00:00+00:00"
        self.assertEqual(store.usage_this_month("key:7"), 0)
        self.assertEqual(store.usage_today("key:7"), 0)

    def test_anonymous_visitor_usage_stays_local(self):
        store.record_usage("ip:1.2.3.4", "/report", "free", True)
        self.assertEqual(self.fake.tables["sd_usage"], [])
        self.assertEqual(store.usage_this_month("ip:1.2.3.4"), 1)
        self.assertEqual([r for r in self.fake.requests if "sd_usage" in r[1]], [])

    def test_usage_rows_carry_tokens_and_trim_long_text(self):
        store.record_usage("key:7", "/report", "business", False, key_id=7, error="x" * 900, model="m" * 300,
                           input_tokens=5, output_tokens=-1)
        row = self.fake.tables["sd_usage"][0]
        self.assertEqual((len(row["error"]), len(row["model"])), (500, 120))
        self.assertEqual((row["input_tokens"], row["output_tokens"], row["ok"]), (5, None, 0))

    def test_when_the_store_is_down_usage_is_recorded_locally_and_counted_with_the_remote_rows(self):
        self.use(7)                                                  # remote
        self.fake.mode = "down"
        with self.assertLogs("sanatan_drishti.store", level="ERROR"):
            self.use(7)                                              # falls back to the local file
        self.fake.mode = "ok"
        self.assertEqual(store.usage_this_month("key:7"), 2)         # local + remote

    def test_a_count_failure_never_locks_a_customer_out(self):
        self.use(7)
        self.fake.mode = "down"
        with self.assertLogs("sanatan_drishti.store", level="ERROR"):
            self.assertEqual(store.usage_this_month("key:7"), 0)     # local part only; no exception

    def test_dashboard_summary_includes_key_usage_and_keys(self):
        made = store.create_api_key("Acme Ltd")
        self.use(made["id"])
        self.use(made["id"], ok=False)
        out = store.summary()
        self.assertEqual(out["active_api_keys"], 1)
        self.assertEqual((out["total_calls"], out["successful"], out["failed"]), (2, 1, 1))
        self.assertEqual((out["today"], out["this_month"]), (2, 2))
        self.assertEqual(out["business_key_storage"], "permanent storage")
        self.fake.mode = "down"
        with self.assertLogs("sanatan_drishti.store", level="ERROR"):
            out = store.summary()
        self.assertIn("not answering", out["business_key_storage"])
        config.DURABLE_URL, config.DURABLE_KEY = "", None
        self.fake.requests.clear()          # setUp ran with the store on (it loads admin settings)
        self.assertEqual(store.summary()["business_key_storage"], "local file")

    def test_month_bounds_handle_december_and_leap_days(self):
        self.assertEqual(store._period_bounds("2026-12")[1][:10], "2027-01-01")
        self.assertEqual(store._period_bounds("2028-02-29")[1][:10], "2028-03-01")


class UnavailableHandler(unittest.TestCase):
    """FastAPI is not installed in every environment, so this checks the wiring in the
    source; the HTTP behaviour itself is exercised where FastAPI is present."""

    def test_the_app_turns_it_into_a_503_with_retry_after_and_no_internals(self):
        source = Path(ROOT, "api.py").read_text(encoding="utf-8")
        start = source.index("@app.exception_handler(store.DurableUnavailable)")
        end = source.index("@app.exception_handler(Exception)")
        block = source[start:end]
        self.assertIn("HTTP_503_SERVICE_UNAVAILABLE", block)
        self.assertIn('"Retry-After"', block)
        self.assertNotIn("str(error)", block)                    # the cause (and anything in it) is not echoed


class Keepalive(Base):
    def test_touches_the_store_at_most_once_in_the_interval(self):
        self.assertTrue(durable.keepalive())
        self.assertFalse(durable.keepalive())
        self.assertFalse(durable.keepalive())
        for _ in range(100):
            if self.fake.requests:
                break
            threading.Event().wait(0.02)
        self.assertEqual(len(self.fake.requests), 1)

    def test_does_nothing_when_not_configured(self):
        config.DURABLE_URL, config.DURABLE_KEY = "", None
        self.fake.requests.clear()          # setUp ran with the store on (it loads admin settings)
        self.assertFalse(durable.keepalive())


class Config(unittest.TestCase):
    def test_source_never_logs_or_returns_the_key(self):
        text = Path(ROOT, "durable.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"os\.getenv|os\.environ", text)), 0)       # config.py is the only reader
        for line in text.splitlines():
            if "logger." in line or line.strip().startswith("raise"):
                self.assertNotIn("DURABLE_KEY", line)

    def test_a_placeholder_key_counts_as_unset(self):
        self.assertTrue(config.is_placeholder("your-supabase-service-key"))

    def test_setup_sql_creates_exactly_the_tables_and_columns_the_client_uses(self):
        sql = Path(ROOT, "docs", "supabase_setup.sql").read_text(encoding="utf-8")
        for table, columns in durable.COLUMNS.items():
            block = re.search(rf"create table if not exists sd_{table} \((.*?)\n\);", sql, re.S | re.I)
            self.assertIsNotNone(block, table)
            for column in ["id"] + columns:
                self.assertRegex(block.group(1), re.compile(rf"^\s+{column}\s", re.M), f"{table}.{column}")
            self.assertRegex(sql, rf"alter table sd_{table}\s+enable row level security")


if __name__ == "__main__":
    unittest.main()
