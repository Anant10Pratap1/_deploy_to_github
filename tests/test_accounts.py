"""
Accounts: sign in with an e-mail code (accounts.py, mailer.py, durable.rpc,
docs/supabase_stage3.sql, auth_routes.py).

How this is tested - and what is NOT covered:

  * The database functions in docs/supabase_stage3.sql run on a REAL PostgreSQL
    server started for the test (when PostgreSQL is installed; otherwise those
    tests are skipped and reported as skipped). A small HTTP server in this file
    stands in for Supabase's PostgREST: it turns POST /rest/v1/rpc/<function>
    into a call of that function on the real database. So the SQL logic - the
    atomic attempt counting, the cool-down, the one-account-per-identity rule,
    sessions - is the real thing, reached over real HTTP from the real
    accounts.py / durable.py code.
  * The mail provider is an in-process HTTP server that records what would have
    been sent (the real mailer.py talks to it).
  * Not covered: Supabase's own PostgREST and its role/RLS setup, and Resend
    itself. Those are only checked on the live system.
  * The web routes (auth_routes.py) need FastAPI; without it those tests are
    skipped here and say so.
"""
import glob
import json
import os
import re
import urllib.parse
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import accounts  # noqa: E402
import config  # noqa: E402
import durable  # noqa: E402
import mailer  # noqa: E402

SERVICE_KEY = "sb_secret_accounts_test_key_123456789"
RESEND_KEY = "re_test_accounts_key_abcdefghijklmnop"
SESSION_SECRET = "s" * 12 + "-test-session-secret-" + "x" * 12
SQL_FILE = os.path.join(ROOT, "docs", "supabase_stage3.sql")
USAGE_SQL_FILE = os.path.join(ROOT, "docs", "supabase_stage3_usage.sql")
PAYMENTS_SQL_FILE = os.path.join(ROOT, "docs", "supabase_stage3_payments.sql")
SETUP_SQL_FILE = os.path.join(ROOT, "docs", "supabase_setup.sql")
STAGE4_SQL_FILE = os.path.join(ROOT, "docs", "supabase_stage4_access.sql")
STAGE5_ADMIN_SQL_FILE = os.path.join(ROOT, "docs", "supabase_stage5_admin.sql")
STAGE6_SETTINGS_SQL_FILE = os.path.join(ROOT, "docs", "supabase_stage6_settings.sql")
# The order the README gives for a new Supabase project.
ALL_SQL_FILES = (SETUP_SQL_FILE, SQL_FILE, USAGE_SQL_FILE, PAYMENTS_SQL_FILE, STAGE4_SQL_FILE, STAGE5_ADMIN_SQL_FILE,
                 STAGE6_SETTINGS_SQL_FILE)


# ======================================================================
# A throw-away PostgreSQL server
# ======================================================================

def _pg_binaries():
    initdb = shutil.which("initdb")
    if initdb:
        return os.path.dirname(initdb)
    found = sorted(glob.glob("/usr/lib/postgresql/*/bin/initdb"))
    return os.path.dirname(found[-1]) if found else None


class PgServer:
    """Starts a private PostgreSQL on a unix socket; stops it at exit."""

    def __init__(self):
        self.ok = False
        self.reason = ""
        self.bin = _pg_binaries()
        self.psql = shutil.which("psql")

        if not (self.bin and self.psql):
            self.reason = "PostgreSQL is not installed here"
            return

        self.root = tempfile.mkdtemp(prefix="sdpg")
        os.chmod(self.root, 0o755)
        self.run_as = []

        if os.geteuid() == 0:
            try:
                import pwd
                pg = pwd.getpwnam("postgres")
            except KeyError:
                self.reason = "running as root and there is no 'postgres' user"
                return
            os.chown(self.root, pg.pw_uid, pg.pw_gid)
            self.run_as = ["runuser", "-u", "postgres", "--"]

        self.port = 55000 + (os.getpid() % 4000)
        data = os.path.join(self.root, "data")

        try:
            subprocess.run(self.run_as + [os.path.join(self.bin, "initdb"), "-D", data, "-A", "trust",
                                          "-U", "postgres"], check=True, capture_output=True, timeout=120)
            subprocess.run(self.run_as + [os.path.join(self.bin, "pg_ctl"), "-D", data, "-w", "-l",
                                          os.path.join(self.root, "log"), "-o",
                                          f"-p {self.port} -k {self.root} -c listen_addresses=''", "start"],
                           check=True, capture_output=True, timeout=120)
            for path in ALL_SQL_FILES:
                with open(path, encoding="utf-8") as handle:
                    self.sql(handle.read())
        except Exception as error:                    # pragma: no cover
            self.reason = f"could not start PostgreSQL: {type(error).__name__}"
            return

        self.ok = True

    def sql(self, statement):
        done = subprocess.run(
            [self.psql, "-h", self.root, "-p", str(self.port), "-U", "postgres", "-d", "postgres",
             "-At", "-v", "ON_ERROR_STOP=1", "-q"],
            input=statement, capture_output=True, text=True, timeout=60,
        )
        if done.returncode != 0:
            raise RuntimeError(done.stderr.strip()[:300])
        return done.stdout.strip()

    def stop(self):
        if self.ok:
            subprocess.run(self.run_as + [os.path.join(self.bin, "pg_ctl"), "-D",
                                          os.path.join(self.root, "data"), "-m", "immediate", "stop"],
                           capture_output=True, timeout=60)
        if getattr(self, "root", None):
            shutil.rmtree(self.root, ignore_errors=True)


_PG = None


def pg():
    global _PG
    if _PG is None:
        _PG = PgServer()
        import atexit
        atexit.register(_PG.stop)
    return _PG


# ======================================================================
# Stand-ins for Supabase (RPC only) and Resend
# ======================================================================

_ARG = re.compile(r"^p_[a-z0-9_]+$")
_FUNCTION = re.compile(r"^sd_[a-z0-9_]+$")


def _literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(int(value)) if isinstance(value, int) else repr(value)
    if value is None:
        return "null"
    if isinstance(value, (dict, list)):
        return "'" + json.dumps(value).replace("'", "''") + "'::jsonb"
    return "'" + str(value).replace("'", "''") + "'"


_TABLE = re.compile(r"^/rest/v1/(sd_[a-z0-9_]+)(?:\?(.*))?$")
_COLUMN = re.compile(r"^[a-z_]+$")


class _Server(ThreadingHTTPServer):
    request_queue_size = 128         # the default (5) refuses bursts of parallel connections
    daemon_threads = True


class RpcShim:
    """POST /rest/v1/rpc/<function> {args} -> the real database function."""

    def __init__(self, server):
        self.pg = server
        self.mode = "ok"                 # ok | down | refuse
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, code, payload=None):
                raw = json.dumps(payload).encode() if payload is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            # A small PostgREST stand-in for the plain table calls durable.py makes
            # (insert, select with eq/gt/lt filters, order, limit, count, patch).
            def _where(self, pairs):
                clauses = []
                for key, value in pairs:
                    if key in ("select", "order", "limit"):
                        continue
                    if not _COLUMN.match(key):
                        raise ValueError(key)
                    op, _, raw = value.partition(".")
                    sql_op = {"eq": "=", "neq": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[op]
                    clauses.append(f"{key}::text {sql_op} {_literal(raw)}" if op in ("eq", "neq")
                                   else f"{key} {sql_op} {_literal(raw)}")
                return (" where " + " and ".join(clauses)) if clauses else ""

            def _table(self, method, table, body=b""):
                name = table.group(1)
                pairs = urllib.parse.parse_qsl(table.group(2) or "")
                try:
                    if method == "POST":
                        row = json.loads(body.decode() or "{}")
                        cols = [c for c in row if _COLUMN.match(c)]
                        sql = (f"insert into {name} ({', '.join(cols)}) values "
                               f"({', '.join(_literal(row[c]) for c in cols)}) returning row_to_json({name}.*)::text;")
                        out = outer.pg.sql(sql)
                        return self._reply(201, [json.loads(out)])
                    where = self._where(pairs)
                    if method == "PATCH":
                        row = json.loads(body.decode() or "{}")
                        sets = ", ".join(f"{c} = {_literal(v)}" for c, v in row.items() if _COLUMN.match(c))
                        out = outer.pg.sql(f"with u as (update {name} set {sets}{where} returning *) "
                                           f"select coalesce(json_agg(row_to_json(u)), '[]')::text from u;")
                        return self._reply(200, json.loads(out))
                    params = dict(pairs)
                    order = params.get("order", "id.desc").split(",")[0]
                    column, _, direction = order.partition(".")
                    limit = int(params.get("limit", "100"))
                    total = outer.pg.sql(f"select count(*) from {name}{where};")
                    out = outer.pg.sql(f"select coalesce(json_agg(row_to_json(t)), '[]')::text from "
                                       f"(select * from {name}{where} order by {column} "
                                       f"{'asc' if direction == 'asc' else 'desc'} limit {limit}) t;")
                except (RuntimeError, ValueError, KeyError) as error:
                    return self._reply(400, {"message": str(error)[:200]})
                raw = json.dumps(json.loads(out)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Range", f"0-0/{total}")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _gate(self):
                if outer.mode == "down":
                    self._reply(500, {"message": "down"})
                    return False
                if outer.mode == "refuse" or self.headers.get("apikey") != SERVICE_KEY:
                    self._reply(401, {"message": "bad key"})
                    return False
                return True

            def do_GET(self):
                table = _TABLE.match(self.path)
                if not table or not self._gate():
                    return None if not table else None
                return self._table("GET", table)

            def do_PATCH(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b"{}"
                table = _TABLE.match(self.path)
                if not table or not self._gate():
                    return None
                return self._table("PATCH", table, body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b"{}"
                outer.requests.append((self.path, self.headers.get("apikey"), body.decode()))

                if outer.mode == "down":
                    return self._reply(500, {"message": "down"})
                if outer.mode == "refuse" or self.headers.get("apikey") != SERVICE_KEY:
                    return self._reply(401, {"message": "bad key"})

                table = _TABLE.match(self.path)
                if table and not self.path.startswith("/rest/v1/rpc/"):
                    return self._table("POST", table, body)

                match = re.match(r"^/rest/v1/rpc/(sd_[a-z0-9_]+)$", self.path)
                if not match or not _FUNCTION.match(match.group(1)):
                    return self._reply(404, {"message": "no such function"})

                args = json.loads(body.decode() or "{}")
                if not all(_ARG.match(k) for k in args):
                    return self._reply(400, {"message": "bad argument"})

                call = ", ".join(f"{k} => {_literal(v)}" for k, v in args.items())
                try:
                    out = outer.pg.sql(f"select {match.group(1)}({call})::text;")
                except RuntimeError as error:
                    return self._reply(400, {"message": str(error)})

                self._reply(200, json.loads(out) if out else None)

        self.http = _Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def stop(self):
        self.http.shutdown()
        self.http.server_close()


class FakeResend:
    def __init__(self):
        self.messages = []
        self.mode = "ok"                 # ok | down | refuse
        self.headers = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode() or "{}")
                outer.headers.append(dict(self.headers))

                if outer.mode == "down":
                    code, payload = 500, {"message": "down"}
                elif outer.mode == "refuse":
                    code, payload = 403, {"message": "domain is not verified"}
                else:
                    outer.messages.append(body)
                    code, payload = 200, {"id": "msg_1"}

                raw = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.http = _Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/emails"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def last_code(self, address):
        for message in reversed(self.messages):
            if address in message.get("to", []):
                found = re.search(r"code is (\d{6})", message["text"])
                return found.group(1) if found else None
        return None

    def count_to(self, address):
        return sum(1 for m in self.messages if address in m.get("to", []))

    def stop(self):
        self.http.shutdown()
        self.http.server_close()


# ======================================================================
# Shared set-up
# ======================================================================

class Configured(unittest.TestCase):
    """Points config / durable / mailer at the stand-ins. Needs the real database."""

    needs_database = True

    @classmethod
    def setUpClass(cls):
        if cls.needs_database:
            server = pg()
            if not server.ok:
                raise unittest.SkipTest(server.reason or "no PostgreSQL")
            cls.pg = server
            cls.shim = RpcShim(server)
        cls.resend = FakeResend()

    @classmethod
    def tearDownClass(cls):
        if cls.needs_database:
            cls.shim.stop()
        cls.resend.stop()

    def setUp(self):
        self._saved = (
            config.DURABLE_URL, config.DURABLE_KEY, config.RESEND_API_KEY, config.MAIL_FROM,
            config.SESSION_SECRET, config.OTP_RESEND_SECONDS, config.OTP_MAX_PER_HOUR,
            config.OTP_MAX_ATTEMPTS, config.OTP_TTL_SECONDS, config.BLOCKED_EMAIL_DOMAINS,
            mailer.RESEND_URL,
        )
        config.DURABLE_URL = self.shim.url if self.needs_database else "http://127.0.0.1:9"
        config.DURABLE_KEY = SERVICE_KEY
        config.RESEND_API_KEY = RESEND_KEY
        config.MAIL_FROM = "Sanatan Drishti <login@example.test>"
        config.SESSION_SECRET = SESSION_SECRET
        config.OTP_RESEND_SECONDS = 0
        config.OTP_MAX_PER_HOUR = 20
        config.OTP_MAX_ATTEMPTS = 5
        config.OTP_TTL_SECONDS = 600
        config.BLOCKED_EMAIL_DOMAINS = frozenset()
        mailer.RESEND_URL = self.resend.url
        self.resend.messages.clear()
        self.resend.headers.clear()
        self.resend.mode = "ok"
        accounts.reset_memory()

        if self.needs_database:
            self.shim.mode = "ok"
            self.shim.requests.clear()
            self.pg.sql("truncate sd_payments, sd_report_ledger, sd_sessions, sd_otp_challenges, sd_identities, "
                        "sd_users, sd_login_failures, sd_webhook_events, sd_crm_notes, sd_b2b_billing, "
                        "sd_b2b_clients, sd_enquiries, sd_meeting_bookings, sd_api_keys, sd_usage "
                        "restart identity cascade;")

    def tearDown(self):
        (config.DURABLE_URL, config.DURABLE_KEY, config.RESEND_API_KEY, config.MAIL_FROM,
         config.SESSION_SECRET, config.OTP_RESEND_SECONDS, config.OTP_MAX_PER_HOUR,
         config.OTP_MAX_ATTEMPTS, config.OTP_TTL_SECONDS, config.BLOCKED_EMAIL_DOMAINS,
         mailer.RESEND_URL) = self._saved

    # helpers
    def sign_in(self, address="reader@example.com"):
        accounts.request_login_code(address)
        code = self.resend.last_code(address.strip().lower())
        self.assertIsNotNone(code, "no code was e-mailed")
        return accounts.verify_login_code(address, code)

    def wrong_code(self, real):
        return "000000" if real != "000000" else "111111"


# ======================================================================
# Pure functions (no database)
# ======================================================================

class Addresses(unittest.TestCase):

    def test_ordinary_address(self):
        self.assertEqual(accounts.canonical_email("  Reader@Example.COM "), "reader@example.com")

    def test_plus_tag_is_ignored_everywhere(self):
        self.assertEqual(accounts.canonical_email("reader+offers@example.com"), "reader@example.com")
        self.assertEqual(accounts.canonical_email("reader+a+b@example.com"), "reader@example.com")

    def test_gmail_dots_and_googlemail(self):
        for typed in ("r.e.a.d.e.r@gmail.com", "reader+x@gmail.com", "READER@googlemail.com",
                      "r.eader+1@GoogleMail.com"):
            self.assertEqual(accounts.canonical_email(typed), "reader@gmail.com", typed)

    def test_dots_matter_elsewhere(self):
        self.assertEqual(accounts.canonical_email("r.eader@example.com"), "r.eader@example.com")

    def test_rejects_what_is_not_an_address(self):
        bad = ["", " ", "plain", "a@b", "a@b.c", "@example.com", "a@@example.com",
               "a b@example.com", "a@exa mple.com", "a..b@example.com", "a@example..com",
               "a@-example.com", "a@example-.com", ".a@example.com", "a.@example.com",
               "a@example.com\nBcc: x@y.com", "a@example.com\r\nBcc: x@y.com", "<a@example.com>",
               "a@example.com,b@example.com", "a" * 65 + "@example.com",
               "a@" + "b" * 250 + ".com", "+tag@example.com", None, 5, ["a@example.com"], b"a@example.com"]
        for value in bad:
            self.assertIsNone(accounts.canonical_email(value), repr(value))

    def test_surrounding_whitespace_is_trimmed_never_kept(self):
        # A pasted address often has a trailing newline. It is trimmed, so no
        # control character can ever reach the mail provider.
        self.assertEqual(accounts.canonical_email("a@example.com\r\n"), "a@example.com")
        self.assertEqual(accounts.delivery_address("a@example.com\r\n"), "a@example.com")
        self.assertEqual(accounts.delivery_address("\ta@example.com "), "a@example.com")

    def test_delivery_address_is_what_was_typed(self):
        self.assertEqual(accounts.delivery_address(" Read.Er+x@Gmail.com "), "read.er+x@gmail.com")
        self.assertIsNone(accounts.delivery_address("nonsense"))

    def test_blocked_domains(self):
        saved = config.BLOCKED_EMAIL_DOMAINS
        config.BLOCKED_EMAIL_DOMAINS = frozenset({"mailinator.com"})
        try:
            self.assertTrue(accounts.domain_blocked("a@mailinator.com"))
            self.assertFalse(accounts.domain_blocked("a@example.com"))
        finally:
            config.BLOCKED_EMAIL_DOMAINS = saved


class Hashing(unittest.TestCase):
    def setUp(self):
        self.saved = config.SESSION_SECRET
        config.SESSION_SECRET = SESSION_SECRET

    def tearDown(self):
        config.SESSION_SECRET = self.saved

    def test_a_code_hash_is_bound_to_the_identity(self):
        a = accounts.code_hash("email", "a@example.com", "123456")
        b = accounts.code_hash("email", "b@example.com", "123456")
        self.assertNotEqual(a, b)
        self.assertEqual(len(a), 64)
        self.assertNotIn("123456", a)

    def test_hashes_depend_on_the_secret(self):
        before = accounts.token_hash("sdt_" + "a" * 43)
        config.SESSION_SECRET = "z" * 40
        self.assertNotEqual(before, accounts.token_hash("sdt_" + "a" * 43))

    def test_codes_and_tokens(self):
        codes = {accounts.new_code() for _ in range(300)}
        self.assertTrue(all(accounts.CODE_FORMAT.match(c) for c in codes))
        self.assertGreater(len(codes), 250)           # not a constant
        tokens = {accounts.new_token() for _ in range(300)}
        self.assertEqual(len(tokens), 300)
        self.assertTrue(all(accounts.SESSION_TOKEN.match(t) for t in tokens))

    def test_code_hash_never_contains_the_code_or_identity(self):
        h = accounts.code_hash("email", "someone@example.com", "654321")
        self.assertNotIn("654321", h)
        self.assertNotIn("someone", h)


class Settings(unittest.TestCase):
    def test_needs_all_four(self):
        saved = (config.DURABLE_URL, config.DURABLE_KEY, config.RESEND_API_KEY, config.MAIL_FROM,
                 config.SESSION_SECRET)
        try:
            config.DURABLE_URL, config.DURABLE_KEY = "https://x.supabase.co", "k" * 30
            config.RESEND_API_KEY, config.MAIL_FROM = "re_" + "a" * 20, "A <a@example.test>"
            config.SESSION_SECRET = "q" * 40
            self.assertTrue(config.accounts_are_configured())
            for name, empty in (("DURABLE_URL", ""), ("DURABLE_KEY", None), ("RESEND_API_KEY", None),
                                ("MAIL_FROM", ""), ("SESSION_SECRET", None)):
                old = getattr(config, name)
                setattr(config, name, empty)
                self.assertFalse(config.accounts_are_configured(), name)
                setattr(config, name, old)
        finally:
            (config.DURABLE_URL, config.DURABLE_KEY, config.RESEND_API_KEY, config.MAIL_FROM,
             config.SESSION_SECRET) = saved

    def test_a_short_session_secret_is_ignored(self):
        import importlib
        saved = os.environ.get("SD_SESSION_SECRET")
        try:
            os.environ["SD_SESSION_SECRET"] = "too-short"
            importlib.reload(config)
            self.assertIsNone(config.SESSION_SECRET)
            os.environ["SD_SESSION_SECRET"] = "r" * 40
            importlib.reload(config)
            self.assertEqual(config.SESSION_SECRET, "r" * 40)
        finally:
            if saved is None:
                os.environ.pop("SD_SESSION_SECRET", None)
            else:
                os.environ["SD_SESSION_SECRET"] = saved
            importlib.reload(config)

    def test_out_of_range_numbers_fall_back(self):
        import importlib
        saved = {k: os.environ.get(k) for k in ("SD_OTP_MAX_ATTEMPTS", "SD_OTP_TTL_SECONDS")}
        try:
            os.environ["SD_OTP_MAX_ATTEMPTS"] = "9999"
            os.environ["SD_OTP_TTL_SECONDS"] = "abc"
            importlib.reload(config)
            self.assertEqual(config.OTP_MAX_ATTEMPTS, 5)
            self.assertEqual(config.OTP_TTL_SECONDS, 600)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            importlib.reload(config)

    def test_a_mail_sender_with_a_newline_is_refused(self):
        import importlib
        saved = os.environ.get("SD_MAIL_FROM")
        try:
            os.environ["SD_MAIL_FROM"] = "A <a@example.test>\nBcc: x@y.z"
            importlib.reload(config)
            self.assertEqual(config.MAIL_FROM, "")
        finally:
            if saved is None:
                os.environ.pop("SD_MAIL_FROM", None)
            else:
                os.environ["SD_MAIL_FROM"] = saved
            importlib.reload(config)


class Rpc(unittest.TestCase):
    def test_only_named_functions_can_be_called(self):
        saved = (config.DURABLE_URL, config.DURABLE_KEY)
        config.DURABLE_URL, config.DURABLE_KEY = "http://127.0.0.1:9", SERVICE_KEY
        try:
            for name in ("drop_everything", "sd_otp_issue; drop table x", "../x", "", "SD_OTP_ISSUE"):
                with self.assertRaises(durable.DurableError) as caught:
                    durable.rpc(name, {})
                self.assertIn("unknown function", str(caught.exception))
        finally:
            config.DURABLE_URL, config.DURABLE_KEY = saved

    def test_an_unreachable_store_raises_without_the_key(self):
        saved = (config.DURABLE_URL, config.DURABLE_KEY)
        config.DURABLE_URL, config.DURABLE_KEY = "http://127.0.0.1:9", SERVICE_KEY
        try:
            with self.assertRaises(durable.DurableError) as caught:
                durable.rpc("sd_session_get", {"p_token_hash": "x"})
            self.assertNotIn(SERVICE_KEY, str(caught.exception))
        finally:
            config.DURABLE_URL, config.DURABLE_KEY = saved


class Mailer(Configured):
    needs_database = False

    def test_sends_the_code_with_the_key_in_the_header_only(self):
        mailer.send_login_code("reader@example.com", "123456", 10)
        self.assertEqual(len(self.resend.messages), 1)
        message = self.resend.messages[0]
        self.assertEqual(message["to"], ["reader@example.com"])
        self.assertEqual(message["from"], config.MAIL_FROM)
        self.assertIn("123456", message["text"])
        self.assertIn("123456", message["html"])
        self.assertNotIn(RESEND_KEY, json.dumps(message))
        headers = {k.lower(): v for k, v in self.resend.headers[0].items()}
        self.assertEqual(headers["authorization"], "Bearer " + RESEND_KEY)

    def test_a_refusal_raises_without_key_or_address(self):
        self.resend.mode = "refuse"
        with self.assertRaises(mailer.MailError) as caught:
            mailer.send_login_code("reader@example.com", "123456", 10)
        text = str(caught.exception)
        self.assertNotIn(RESEND_KEY, text)
        self.assertNotIn("reader", text)
        self.assertNotIn("123456", text)

    def test_a_provider_outage_is_not_retried(self):
        self.resend.mode = "down"
        with self.assertRaises(mailer.MailError):
            mailer.send_login_code("reader@example.com", "123456", 10)
        self.assertEqual(len(self.resend.headers), 1)     # one attempt: no duplicate mail

    def test_not_configured(self):
        config.RESEND_API_KEY = None
        with self.assertRaises(mailer.MailError):
            mailer.send_login_code("reader@example.com", "123456", 10)

    def test_masking(self):
        self.assertEqual(mailer.masked("reader@example.com"), "r***@example.com")
        self.assertEqual(mailer.masked(""), "***")

    def test_no_code_or_full_address_in_the_log(self):
        with self.assertLogs("sanatan_drishti.mailer", level="INFO") as captured:
            mailer.send_login_code("reader@example.com", "123456", 10)
        text = "\n".join(captured.output)
        self.assertNotIn("123456", text)
        self.assertNotIn("reader@example.com", text)


# ======================================================================
# The sign-in journey on the real database
# ======================================================================

class SignIn(Configured):

    def test_register_with_email_then_signed_in(self):
        result = self.sign_in("reader@example.com")
        self.assertTrue(result["is_new"])
        self.assertTrue(accounts.SESSION_TOKEN.match(result["token"]))
        user = accounts.user_for_token(result["token"])
        self.assertEqual(user["email"], "reader@example.com")
        self.assertEqual(user["user_id"], result["user_id"])

    def test_returning_user_gets_the_same_account(self):
        first = self.sign_in("reader@example.com")
        second = self.sign_in("reader@example.com")
        self.assertTrue(first["is_new"])
        self.assertFalse(second["is_new"])
        self.assertEqual(first["user_id"], second["user_id"])
        self.assertNotEqual(first["token"], second["token"])
        self.assertEqual(self.pg.sql("select count(*) from sd_users;"), "1")

    def test_one_mailbox_is_one_account_however_it_is_typed(self):
        ids = set()
        for typed in ("reader@gmail.com", "Reader@Gmail.com", "r.e.a.d.e.r@gmail.com",
                      "reader+free2@gmail.com", "reader@googlemail.com"):
            ids.add(self.sign_in(typed)["user_id"])
        self.assertEqual(len(ids), 1)
        self.assertEqual(self.pg.sql("select count(*) from sd_users;"), "1")
        self.assertEqual(self.pg.sql("select count(*) from sd_identities;"), "1")
        self.assertEqual(self.pg.sql("select value from sd_identities;"), "reader@gmail.com")

    def test_the_code_goes_to_the_address_typed(self):
        accounts.request_login_code("R.Eader+x@Gmail.com")
        self.assertEqual(self.resend.count_to("r.eader+x@gmail.com"), 1)

    def test_different_addresses_are_different_accounts(self):
        self.assertNotEqual(self.sign_in("a@example.com")["user_id"],
                            self.sign_in("b@example.com")["user_id"])

    def test_a_wrong_code_is_rejected(self):
        accounts.request_login_code("reader@example.com")
        real = self.resend.last_code("reader@example.com")
        with self.assertRaises(accounts.AuthRejected) as caught:
            accounts.verify_login_code("reader@example.com", self.wrong_code(real))
        self.assertEqual(caught.exception.reason, "bad")
        self.assertEqual(self.pg.sql("select count(*) from sd_users;"), "0")
        self.assertEqual(self.pg.sql("select count(*) from sd_sessions;"), "0")

    def test_a_code_for_another_address_does_not_work(self):
        accounts.request_login_code("a@example.com")
        accounts.request_login_code("b@example.com")
        code_a = self.resend.last_code("a@example.com")
        with self.assertRaises(accounts.AuthRejected):
            accounts.verify_login_code("b@example.com", code_a if code_a != self.resend.last_code("b@example.com")
                                       else self.wrong_code(code_a))

    def test_a_code_works_once(self):
        accounts.request_login_code("reader@example.com")
        code = self.resend.last_code("reader@example.com")
        accounts.verify_login_code("reader@example.com", code)
        with self.assertRaises(accounts.AuthRejected) as caught:
            accounts.verify_login_code("reader@example.com", code)
        self.assertEqual(caught.exception.reason, "none")

    def test_an_expired_code_is_rejected(self):
        accounts.request_login_code("reader@example.com")
        code = self.resend.last_code("reader@example.com")
        self.pg.sql("update sd_otp_challenges set expires_at = now() - interval '1 second';")
        with self.assertRaises(accounts.AuthRejected) as caught:
            accounts.verify_login_code("reader@example.com", code)
        self.assertEqual(caught.exception.reason, "expired")
        self.assertEqual(self.pg.sql("select count(*) from sd_users;"), "0")

    def test_five_wrong_guesses_lock_the_code_even_for_the_right_one(self):
        accounts.request_login_code("reader@example.com")
        code = self.resend.last_code("reader@example.com")
        wrong = self.wrong_code(code)
        reasons = []
        for _ in range(5):
            with self.assertRaises(accounts.AuthRejected) as caught:
                accounts.verify_login_code("reader@example.com", wrong)
            reasons.append(caught.exception.reason)
        self.assertEqual(reasons, ["bad", "bad", "bad", "bad", "locked"])
        with self.assertRaises(accounts.AuthRejected):
            accounts.verify_login_code("reader@example.com", code)       # too late
        self.assertEqual(self.pg.sql("select count(*) from sd_sessions;"), "0")
        # A fresh code works.
        accounts.request_login_code("reader@example.com")
        accounts.verify_login_code("reader@example.com", self.resend.last_code("reader@example.com"))

    def test_a_malformed_code_costs_no_attempt(self):
        accounts.request_login_code("reader@example.com")
        for junk in ("", "12345", "1234567", "abcdef", "12 456", "١٢٣٤٥٦", None, 123456, "123456\n7"):
            with self.assertRaises(accounts.AuthInvalid):
                accounts.verify_login_code("reader@example.com", junk)
        self.assertEqual(self.pg.sql("select attempts from sd_otp_challenges;"), "0")

    def test_an_invalid_address_is_refused_before_anything_is_stored(self):
        with self.assertRaises(accounts.AuthInvalid):
            accounts.request_login_code("not an address")
        self.assertEqual(self.shim.requests, [])
        self.assertEqual(self.resend.messages, [])

    def test_a_new_code_cancels_the_old_one(self):
        accounts.request_login_code("reader@example.com")
        first = self.resend.last_code("reader@example.com")
        accounts.request_login_code("reader@example.com")
        second = self.resend.last_code("reader@example.com")
        if first != second:                              # (one in a million they match)
            with self.assertRaises(accounts.AuthRejected):
                accounts.verify_login_code("reader@example.com", first)
            # the failed guess spent an attempt on the NEW code, which still works
            accounts.verify_login_code("reader@example.com", second)

    def test_resend_cooldown_sends_nothing_and_looks_the_same(self):
        config.OTP_RESEND_SECONDS = 60
        self.assertIsNone(accounts.request_login_code("reader@example.com"))
        self.assertIsNone(accounts.request_login_code("reader@example.com"))
        self.assertEqual(self.resend.count_to("reader@example.com"), 1)

    def test_hourly_limit(self):
        config.OTP_MAX_PER_HOUR = 3
        for _ in range(6):
            accounts.request_login_code("reader@example.com")
        self.assertEqual(self.resend.count_to("reader@example.com"), 3)
        self.assertEqual(self.pg.sql("select count(*) from sd_otp_challenges;"), "3")

    def test_limits_are_per_address(self):
        config.OTP_MAX_PER_HOUR = 2
        for _ in range(4):
            accounts.request_login_code("a@example.com")
        accounts.request_login_code("b@example.com")
        self.assertEqual(self.resend.count_to("a@example.com"), 2)
        self.assertEqual(self.resend.count_to("b@example.com"), 1)

    def test_known_and_unknown_addresses_are_treated_alike(self):
        self.sign_in("known@example.com")
        self.resend.messages.clear()
        a = accounts.request_login_code("known@example.com")
        b = accounts.request_login_code("unknown@example.com")
        self.assertEqual((a, b), (None, None))
        self.assertEqual(self.resend.count_to("known@example.com"), 1)
        self.assertEqual(self.resend.count_to("unknown@example.com"), 1)

    def test_blocked_domain_gets_the_same_answer_and_no_mail(self):
        config.BLOCKED_EMAIL_DOMAINS = frozenset({"throwaway.test"})
        self.assertIsNone(accounts.request_login_code("x@throwaway.test"))
        self.assertEqual(self.resend.messages, [])
        self.assertEqual(self.pg.sql("select count(*) from sd_otp_challenges;"), "0")

    def test_a_mail_failure_is_reported_and_does_not_burn_an_allowance(self):
        config.OTP_MAX_PER_HOUR = 1
        config.OTP_RESEND_SECONDS = 60
        self.resend.mode = "refuse"
        with self.assertRaises(accounts.AuthUnavailable):
            accounts.request_login_code("reader@example.com")
        self.assertEqual(self.pg.sql("select count(*) from sd_otp_challenges;"), "0")
        self.resend.mode = "ok"
        accounts.request_login_code("reader@example.com")           # allowed: nothing was used up
        self.assertEqual(self.resend.count_to("reader@example.com"), 1)

    def test_the_store_being_down_fails_closed(self):
        result = self.sign_in("reader@example.com")
        accounts.reset_memory()
        self.shim.mode = "down"
        with self.assertRaises(accounts.AuthUnavailable):
            accounts.request_login_code("other@example.com")
        with self.assertRaises(accounts.AuthUnavailable):
            accounts.verify_login_code("other@example.com", "123456")
        self.assertIsNone(accounts.user_for_token(result["token"]))   # unknown = not signed in
        self.assertEqual(self.resend.count_to("other@example.com"), 0)

    def test_a_refused_service_key_is_a_clear_failure(self):
        self.shim.mode = "refuse"
        with self.assertRaises(accounts.AuthUnavailable):
            accounts.request_login_code("reader@example.com")


class Storage(Configured):
    """What is, and is not, kept in the database."""

    def test_codes_and_tokens_are_stored_only_as_hashes(self):
        accounts.request_login_code("reader@example.com")
        code = self.resend.last_code("reader@example.com")
        result = accounts.verify_login_code("reader@example.com", code)

        stored = self.pg.sql("select code_hash from sd_otp_challenges;")
        self.assertNotEqual(stored, code)
        self.assertEqual(len(stored), 64)
        self.assertNotIn(code, stored)

        session = self.pg.sql("select token_hash from sd_sessions;")
        self.assertNotEqual(session, result["token"])
        self.assertNotIn(result["token"], session)
        self.assertEqual(len(session), 64)

    def test_the_plain_code_and_token_never_reach_the_database_server(self):
        accounts.request_login_code("reader@example.com")
        code = self.resend.last_code("reader@example.com")
        result = accounts.verify_login_code("reader@example.com", code)
        accounts.user_for_token(result["token"])
        accounts.end_session(result["token"])
        everything = "\n".join(body for _, _, body in self.shim.requests)
        self.assertNotIn(f'"{code}"', everything)
        self.assertNotIn(result["token"], everything)
        self.assertNotIn(SESSION_SECRET, everything)
        self.assertNotIn(RESEND_KEY, everything)

    def test_the_service_key_is_sent_with_every_call(self):
        self.sign_in("reader@example.com")
        self.assertTrue(self.shim.requests)
        self.assertTrue(all(key == SERVICE_KEY for _, key, _ in self.shim.requests))

    def test_the_tables_are_closed_to_the_public_key(self):
        rows = self.pg.sql("select relname from pg_class where relname like 'sd_%' "
                           "and relkind = 'r' and not relrowsecurity order by 1;")
        self.assertEqual(rows, "", "row level security is off for: " + rows)

    def test_one_identity_cannot_belong_to_two_accounts(self):
        self.sign_in("reader@example.com")
        with self.assertRaises(RuntimeError):
            self.pg.sql("insert into sd_users default values; "
                        "insert into sd_identities (user_id, kind, value) "
                        "values ((select max(id) from sd_users), 'email', 'reader@example.com');")
        self.assertEqual(self.pg.sql("select count(*) from sd_identities;"), "1")

    def test_the_log_has_no_code_token_or_full_address(self):
        with self.assertLogs("sanatan_drishti", level="DEBUG") as captured:
            accounts.request_login_code("reader@example.com")
            code = self.resend.last_code("reader@example.com")
            result = accounts.verify_login_code("reader@example.com", code)
            accounts.user_for_token(result["token"])
        text = "\n".join(captured.output)
        self.assertNotIn(code, text)
        self.assertNotIn(result["token"], text)
        self.assertNotIn("reader@example.com", text)

    def test_cleanup_removes_only_old_codes_and_dead_sessions(self):
        result = self.sign_in("reader@example.com")
        self.pg.sql("insert into sd_otp_challenges (kind, identity, code_hash, expires_at, created_at) "
                    "values ('email','old@example.com','h', now(), now() - interval '2 days');")
        self.pg.sql("insert into sd_sessions (token_hash, user_id, expires_at) "
                    "values ('dead', 1, now() - interval '8 days');")
        accounts.cleanup()
        self.assertEqual(self.pg.sql("select count(*) from sd_otp_challenges where identity='old@example.com';"), "0")
        self.assertEqual(self.pg.sql("select count(*) from sd_sessions where token_hash='dead';"), "0")
        self.assertEqual(self.pg.sql("select count(*) from sd_users;"), "1")           # accounts stay
        self.assertEqual(self.pg.sql("select count(*) from sd_identities;"), "1")
        self.assertIsNotNone(accounts.user_for_token(result["token"]))                # live session stays


class Sessions(Configured):

    def test_logout_ends_the_session(self):
        result = self.sign_in("reader@example.com")
        self.assertIsNotNone(accounts.user_for_token(result["token"]))
        accounts.end_session(result["token"])
        self.assertIsNone(accounts.user_for_token(result["token"]))
        accounts.reset_memory()                                      # and not only in memory
        self.assertIsNone(accounts.user_for_token(result["token"]))

    def test_logout_ends_only_that_session(self):
        a = self.sign_in("reader@example.com")
        b = self.sign_in("reader@example.com")
        accounts.end_session(a["token"])
        self.assertIsNone(accounts.user_for_token(a["token"]))
        self.assertIsNotNone(accounts.user_for_token(b["token"]))

    def test_an_expired_session_is_not_signed_in(self):
        result = self.sign_in("reader@example.com")
        self.pg.sql("update sd_sessions set expires_at = now() - interval '1 second';")
        accounts.reset_memory()
        self.assertIsNone(accounts.user_for_token(result["token"]))

    def test_session_length_follows_the_setting(self):
        self.sign_in("reader@example.com")
        days = self.pg.sql("select round(extract(epoch from (expires_at - created_at)) / 86400) from sd_sessions;")
        self.assertEqual(days, str(config.SESSION_DAYS))

    def test_junk_tokens_are_never_signed_in(self):
        self.sign_in("reader@example.com")
        calls = len(self.shim.requests)
        for junk in (None, "", "x", "sdt_", "sdt_" + "a" * 42, "sdt_" + "a" * 44, "abc" * 20,
                     "sdt_" + "!" * 43, 5, ["sdt_" + "a" * 43], "sdt_" + "a" * 43 + "\n"):
            self.assertIsNone(accounts.user_for_token(junk), repr(junk))
        # shapes that are not tokens never even reach the database
        self.assertEqual(len(self.shim.requests) - calls, 1)          # only the well-formed, unknown one

    def test_an_unknown_token_is_not_signed_in(self):
        self.assertIsNone(accounts.user_for_token("sdt_" + "a" * 43))

    def test_a_session_works_only_with_this_secret(self):
        result = self.sign_in("reader@example.com")
        accounts.reset_memory()
        config.SESSION_SECRET = "different-" + "k" * 40                # as if the secret were rotated
        self.assertIsNone(accounts.user_for_token(result["token"]))

    def test_a_suspended_account_is_signed_out_and_cannot_sign_in(self):
        result = self.sign_in("reader@example.com")
        self.pg.sql("update sd_users set status = 'suspended';")
        accounts.reset_memory()
        self.assertIsNone(accounts.user_for_token(result["token"]))
        accounts.request_login_code("reader@example.com")
        with self.assertRaises(accounts.AuthRejected) as caught:
            accounts.verify_login_code("reader@example.com", self.resend.last_code("reader@example.com"))
        self.assertEqual(caught.exception.reason, "suspended")
        self.pg.sql("update sd_users set status = 'active';")
        accounts.reset_memory()
        self.sign_in("reader@example.com")                             # reinstated

    def test_revoke_everywhere(self):
        a = self.sign_in("reader@example.com")
        b = self.sign_in("reader@example.com")
        other = self.sign_in("other@example.com")
        accounts.end_all_sessions(a["user_id"])
        self.assertIsNone(accounts.user_for_token(a["token"]))
        self.assertIsNone(accounts.user_for_token(b["token"]))
        self.assertIsNotNone(accounts.user_for_token(other["token"]))

    def test_the_cache_is_short_lived_but_does_not_outlive_logout(self):
        result = self.sign_in("reader@example.com")
        accounts.user_for_token(result["token"])
        before = len(self.shim.requests)
        accounts.user_for_token(result["token"])
        self.assertEqual(len(self.shim.requests), before)             # served from memory
        accounts.end_session(result["token"])
        self.assertIsNone(accounts.user_for_token(result["token"]))   # not from a stale cache


class Concurrency(Configured):
    """The limits hold when many requests arrive at the same moment."""

    def test_parallel_wrong_guesses_cannot_exceed_the_attempt_limit(self):
        accounts.request_login_code("reader@example.com")
        wrong = self.wrong_code(self.resend.last_code("reader@example.com"))
        outcomes = []
        lock = threading.Lock()

        def guess():
            try:
                accounts.verify_login_code("reader@example.com", wrong)
            except accounts.AuthRejected as rejected:
                with lock:
                    outcomes.append(rejected.reason)

        threads = [threading.Thread(target=guess) for _ in range(20)]
        [t.start() for t in threads]
        [t.join() for t in threads]

        self.assertEqual(len(outcomes), 20)
        attempts = int(self.pg.sql("select max(attempts) from sd_otp_challenges;"))
        self.assertLessEqual(attempts, config.OTP_MAX_ATTEMPTS)
        self.assertEqual(outcomes.count("bad"), config.OTP_MAX_ATTEMPTS - 1)
        self.assertEqual(outcomes.count("locked") + outcomes.count("none") + outcomes.count("bad"), 20)

    def test_parallel_use_of_the_right_code_opens_exactly_one_session(self):
        accounts.request_login_code("reader@example.com")
        code = self.resend.last_code("reader@example.com")
        wins, losses = [], []
        lock = threading.Lock()

        def attempt():
            try:
                result = accounts.verify_login_code("reader@example.com", code)
                with lock:
                    wins.append(result)
            except accounts.AuthRejected as rejected:
                with lock:
                    losses.append(rejected.reason)

        threads = [threading.Thread(target=attempt) for _ in range(12)]
        [t.start() for t in threads]
        [t.join() for t in threads]

        self.assertEqual(len(wins), 1)
        self.assertEqual(len(losses), 11)
        self.assertEqual(self.pg.sql("select count(*) from sd_sessions;"), "1")
        self.assertEqual(self.pg.sql("select count(*) from sd_users;"), "1")

    def test_parallel_first_sign_ins_of_one_address_make_one_account(self):
        results = []
        lock = threading.Lock()

        def go():
            try:
                accounts.request_login_code("racer@example.com")
            except accounts.AuthUnavailable:
                pass

        threads = [threading.Thread(target=go) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]

        # Eight codes were issued, each cancelling the one before; e-mails can arrive
        # in any order, so find the live code by its hash instead of by position.
        live = self.pg.sql("select code_hash from sd_otp_challenges where not consumed;")
        codes = [re.search(r"code is (\d{6})", m["text"]).group(1) for m in self.resend.messages]
        winner = [c for c in codes if accounts.code_hash("email", "racer@example.com", c) == live]
        self.assertEqual(len(winner), 1)
        accounts.verify_login_code("racer@example.com", winner[0])
        self.assertEqual(self.pg.sql("select count(*) from sd_users;"), "1")
        self.assertEqual(self.pg.sql("select count(*) from sd_identities;"), "1")

    def test_parallel_requests_respect_the_hourly_limit(self):
        config.OTP_MAX_PER_HOUR = 3
        threads = [threading.Thread(target=lambda: accounts.request_login_code("reader@example.com"))
                   for _ in range(15)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(self.pg.sql("select count(*) from sd_otp_challenges;"), "3")
        self.assertEqual(self.resend.count_to("reader@example.com"), 3)


# ======================================================================
# The web routes (need FastAPI)
# ======================================================================

try:
    import fastapi  # noqa: F401
    from fastapi.testclient import TestClient
    HAVE_FASTAPI = True
except Exception:  # pragma: no cover
    HAVE_FASTAPI = False


@unittest.skipUnless(HAVE_FASTAPI, "fastapi not installed here (these run where FastAPI is installed)")
class Routes(Configured):
    """The whole path through the real web app. Written without FastAPI available in
    the environment it was developed in: the first real run is where it is installed."""

    def setUp(self):
        super().setUp()
        os.environ.pop("RENDER", None)
        os.environ.pop("PUBLIC_DEPLOYMENT", None)
        import offline_engine
        offline_engine.load()          # astro_service importable without astropy
        import api
        self.client = TestClient(api.app)
        self.json = {"Content-Type": "application/json"}

    def request_code(self, address="reader@example.com", **kw):
        return self.client.post("/api/auth/request", json={"email": address}, **kw)

    def test_config(self):
        reply = self.client.get("/api/auth/config").json()
        self.assertTrue(reply["enabled"])
        self.assertEqual(reply["methods"], ["email"])

    def test_the_full_journey(self):
        self.assertEqual(self.client.get("/api/auth/me").json(), {"authenticated": False, "user": None})
        self.assertEqual(self.request_code().status_code, 202)
        code = self.resend.last_code("reader@example.com")
        reply = self.client.post("/api/auth/verify", json={"email": "reader@example.com", "code": code})
        self.assertEqual(reply.status_code, 200)
        self.assertTrue(reply.json()["is_new"])
        me = self.client.get("/api/auth/me").json()
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["user"]["email"], "reader@example.com")
        self.assertEqual(self.client.post("/api/auth/logout", json={}).status_code, 200)
        self.assertFalse(self.client.get("/api/auth/me").json()["authenticated"])

    def test_the_cookie_cannot_be_read_by_script(self):
        self.request_code()
        code = self.resend.last_code("reader@example.com")
        reply = self.client.post("/api/auth/verify", json={"email": "reader@example.com", "code": code})
        cookie = reply.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)
        self.assertIn("path=/", cookie)
        self.assertNotIn("sdt_", reply.text)             # the token is not in the body

    def test_same_answer_for_known_and_unknown_addresses(self):
        self.sign_in("known@example.com")
        a = self.request_code("known@example.com")
        b = self.request_code("unknown@example.com")
        self.assertEqual((a.status_code, a.json()), (b.status_code, b.json()))

    def test_a_wrong_code_gets_one_wording(self):
        self.request_code()
        reply = self.client.post("/api/auth/verify", json={"email": "reader@example.com", "code": "000000"})
        other = self.client.post("/api/auth/verify", json={"email": "nobody@example.com", "code": "000000"})
        self.assertEqual(reply.status_code, 400)
        self.assertEqual(reply.json(), other.json())

    def test_bad_input(self):
        self.assertEqual(self.request_code("nonsense").status_code, 400)
        self.assertEqual(self.client.post("/api/auth/verify",
                                          json={"email": "reader@example.com", "code": "12"}).status_code, 400)
        self.assertEqual(self.client.post("/api/auth/request", json={"email": "a" * 300}).status_code, 422)

    def test_cross_site_and_non_json_posts_are_refused(self):
        evil = self.request_code(headers={"Origin": "https://evil.example"})
        self.assertEqual(evil.status_code, 403)
        form = self.client.post("/api/auth/request", data="email=reader@example.com",
                                headers={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(form.status_code, 415)
        text = self.client.post("/api/auth/request", content='{"email":"reader@example.com"}',
                                headers={"Content-Type": "text/plain"})
        self.assertEqual(text.status_code, 415)
        self.assertEqual(self.resend.messages, [])

    def test_logout_refuses_a_cross_site_request(self):
        self.assertEqual(self.client.post("/api/auth/logout", json={},
                                          headers={"Origin": "https://evil.example"}).status_code, 403)

    def test_responses_are_not_cached(self):
        self.assertEqual(self.client.get("/api/auth/me").headers["cache-control"], "no-store")
        self.assertEqual(self.request_code().headers["cache-control"], "no-store")

    def test_off_means_off(self):
        config.SESSION_SECRET = None
        self.assertFalse(self.client.get("/api/auth/config").json()["enabled"])
        self.assertEqual(self.request_code().status_code, 503)
        self.assertEqual(self.client.get("/api/auth/me").json()["authenticated"], False)

    def test_a_down_store_is_a_503_with_retry_after(self):
        self.shim.mode = "down"
        reply = self.request_code()
        self.assertEqual(reply.status_code, 503)
        self.assertIn("Retry-After", reply.headers)
        self.assertNotIn(SERVICE_KEY, reply.text)

    def test_request_is_rate_limited_per_connection(self):
        import deps
        saved = deps._is_local_dev_request
        deps._is_local_dev_request = lambda request: False
        try:
            codes = [self.request_code("x%d@example.com" % i).status_code for i in range(8)]
        finally:
            deps._is_local_dev_request = saved
        self.assertIn(429, codes)

    def test_health_shows_whether_sign_in_is_on_and_nothing_secret(self):
        import offline_engine
        offline_engine.load()          # astro_service importable without astropy
        import api
        text = json.dumps(api.accounts.status())
        self.assertIn('"configured": true', text)
        self.assertNotIn(RESEND_KEY, text)


if __name__ == "__main__":
    unittest.main()
