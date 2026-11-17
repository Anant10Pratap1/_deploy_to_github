"""
Stage 2 / Batch E: database durability and operations (store.py).

Real sqlite files in temporary folders; no mocks. Covers the WAL / busy-timeout
settings, the schema version, the index-friendly quota queries (EXPLAIN QUERY
PLAN proves the index is used, and results equal the old LIKE queries), online
backup, the integrity check, and the opt-in pruning guard rails.
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import store  # noqa: E402


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.db = Path(self.dir) / "t.db"
        self._saved = (store._DB_PATH, store._initialised)
        store._DB_PATH = self.db
        store._initialised = False
        store.init()

    def tearDown(self):
        store._DB_PATH, store._initialised = self._saved

    def raw(self):
        return sqlite3.connect(self.db)

    def insert_usage(self, identity, created_at, endpoint="/api/report", ok=1):
        with self.raw() as c:
            c.execute("INSERT INTO usage (identity, endpoint, plan, ok, created_at) VALUES (?,?,?,?,?)",
                      (identity, endpoint, "free", ok, created_at))


class Settings(StoreCase):
    def test_wal_and_schema_version(self):
        r = store.integrity_check()
        self.assertTrue(r["ok"])
        self.assertEqual(r["journal_mode"], "wal")
        self.assertEqual(r["schema_version"], store.SCHEMA_VERSION)

    def test_init_is_idempotent_and_never_lowers_the_version(self):
        with self.raw() as c:
            c.execute("PRAGMA user_version = 99")
        store.init(); store.init()
        self.assertEqual(self.raw().execute("PRAGMA user_version").fetchone()[0], 99)

    def test_busy_timeout_is_set_on_every_connection(self):
        with store._connect() as c:
            self.assertEqual(c.execute("PRAGMA busy_timeout").fetchone()[0], 10000)


class QuotaQueries(StoreCase):
    def test_composite_index_is_used(self):
        with self.raw() as c:
            plan = " ".join(r[3] for r in c.execute(
                "EXPLAIN QUERY PLAN SELECT COUNT(*) FROM usage "
                "WHERE identity = ? AND ok = 1 AND created_at >= ? AND created_at < ?",
                ("ip:1", "2026-11", "2026-11~")))
        self.assertIn("usage_identity_created_idx", plan)
        self.assertNotIn("SCAN usage", plan)

    def test_counts_match_the_old_like_queries(self):
        now = datetime.now(timezone.utc)
        month = now.strftime("%Y-%m")
        day = now.strftime("%Y-%m-%d")
        prev = (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m-%dT10:00:00+00:00")
        rows = [("ip:1", f"{day}T01:00:00+00:00"), ("ip:1", f"{day}T23:59:59+00:00"),
                ("ip:1", f"{month}-01T00:00:00+00:00"), ("ip:1", prev),
                ("ip:2", f"{day}T02:00:00+00:00")]
        for ident, ts in rows:
            self.insert_usage(ident, ts)
        self.insert_usage("ip:1", f"{day}T03:00:00+00:00", ok=0)           # failures never count
        self.insert_usage("ip:1", f"{day}T04:00:00+00:00", endpoint="/chat")
        with self.raw() as c:
            old_month = c.execute("SELECT COUNT(*) FROM usage WHERE identity='ip:1' AND ok=1 AND created_at LIKE ?",
                                  (f"{month}%",)).fetchone()[0]
            old_day = c.execute("SELECT COUNT(*) FROM usage WHERE identity='ip:1' AND ok=1 AND created_at LIKE ?",
                                (f"{day}%",)).fetchone()[0]
        self.assertEqual(store.usage_this_month("ip:1"), old_month)
        self.assertEqual(store.usage_today("ip:1"), old_day)
        self.assertEqual(store.usage_today("ip:1", exclude_chat=True), old_day - 1)
        self.assertEqual(store.chat_usage_today("ip:1"), 1)
        self.assertEqual(store.usage_today("ip:2"), 1)
        self.assertEqual(store.usage_today("ip:nobody"), 0)

    def test_prefix_range_boundaries(self):
        lo, hi = store._prefix_range("2026-11")
        for ts in ("2026-11-01T00:00:00+00:00", "2026-11-30T23:59:59+00:00", "2026-11-15T10:00:00"):
            self.assertTrue(lo <= ts < hi, ts)
        for ts in ("2026-10-31T23:59:59+00:00", "2026-12-01T00:00:00+00:00"):
            self.assertFalse(lo <= ts < hi, ts)


class EndpointDailyCount(StoreCase):
    """store.usage_today_endpoint: the free-horoscope daily cap counts only that endpoint, today, ok rows."""

    def test_counts_only_this_identity_endpoint_and_day_and_successes(self):
        now = datetime.now(timezone.utc)
        today = now.isoformat()
        yesterday = (now - timedelta(days=1)).isoformat()

        self.insert_usage("user:7", today, endpoint="/api/horoscope")
        self.insert_usage("user:7", today, endpoint="/api/horoscope")
        self.insert_usage("user:7", today, endpoint="/api/horoscope", ok=0)     # a failure is not counted
        self.insert_usage("user:7", today, endpoint="/api/report")              # another endpoint
        self.insert_usage("user:7", yesterday, endpoint="/api/horoscope")       # another day
        self.insert_usage("user:8", today, endpoint="/api/horoscope")           # another person

        self.assertEqual(store.usage_today_endpoint("user:7", "/api/horoscope"), 2)
        self.assertEqual(store.usage_today_endpoint("user:7", "/api/report"), 1)
        self.assertEqual(store.usage_today_endpoint("user:9", "/api/horoscope"), 0)


class Backup(StoreCase):
    def test_backup_is_a_complete_consistent_copy(self):
        for i in range(50):
            store.record_usage(f"ip:{i}", "/api/report", "free", True)
        dest = Path(self.dir) / "out" / "copy.db"
        info = store.backup_to(dest)
        self.assertTrue(dest.is_file())
        self.assertGreater(info["bytes"], 0)
        c = sqlite3.connect(dest)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM usage").fetchone()[0], 50)
        self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_backup_never_overwrites_or_targets_the_live_file(self):
        with self.assertRaises(ValueError):
            store.backup_to(self.db)
        existing = Path(self.dir) / "x.db"
        existing.write_bytes(b"keep me")
        with self.assertRaises(FileExistsError):
            store.backup_to(existing)
        self.assertEqual(existing.read_bytes(), b"keep me")


class Pruning(StoreCase):
    def seed(self):
        old = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat(timespec="seconds")
        new = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.insert_usage("ip:1", old); self.insert_usage("ip:1", old); self.insert_usage("ip:1", new)

    def test_dry_run_changes_nothing(self):
        self.seed()
        r = store.prune_usage(365)
        self.assertTrue(r["dry_run"]); self.assertEqual((r["rows"], r["deleted"]), (2, 0))
        self.assertEqual(self.raw().execute("SELECT COUNT(*) FROM usage").fetchone()[0], 3)

    def test_real_prune_removes_only_old_usage_rows(self):
        self.seed()
        store.create_api_key("k", "business", 10)
        r = store.prune_usage(365, dry_run=False)
        self.assertEqual(r["deleted"], 2)
        c = self.raw()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM usage").fetchone()[0], 1)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM api_keys").fetchone()[0], 1)

    def test_cannot_prune_recent_history(self):
        for days in (0, 1, 30, 34, -5):
            with self.assertRaises(ValueError):
                store.prune_usage(days, dry_run=False)


if __name__ == "__main__":
    unittest.main()
