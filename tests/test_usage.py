"""
Stage 3, Loop 4: the free report allowance (usage.py, docs/supabase_stage3_usage.sql).

  * The counter runs on a REAL PostgreSQL (the same throw-away server and RPC stand-in
    as tests/test_accounts.py), so the locks, the unique keys and the refund rules are
    the ones that will run on Supabase, not a Python imitation of them.
  * The guest preview is generated through report_service with scripted models (no
    network): what the model is asked for, and what the response carries, is checked.
  * The route layer (api.py, deps.py) needs FastAPI, which cannot be installed in the
    build sandbox, so its tests are in class Routes and are SKIPPED here and reported as
    skipped; they run wherever FastAPI is installed.
"""
import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import accounts  # noqa: E402
import config  # noqa: E402
import plans  # noqa: E402
import usage  # noqa: E402
import test_accounts as TA  # noqa: E402
import test_llm_reports as TL  # noqa: E402

LANG = "en"


def fresh_key():
    return usage.clean_idempotency_key(None)


class Ledger(TA.Configured):
    """Everything about taking, keeping and giving back places, on the real database."""

    def setUp(self):
        super().setUp()
        self._usage_saved = (config.FREE_REPORTS_PER_USER, config.GUEST_REPORTS,
                             config.GUEST_IP_DAILY_LIMIT, config.USAGE_HOLD_SECONDS)
        config.FREE_REPORTS_PER_USER = 4
        config.GUEST_REPORTS = 1
        config.GUEST_IP_DAILY_LIMIT = 5
        config.USAGE_HOLD_SECONDS = 900

    def tearDown(self):
        (config.FREE_REPORTS_PER_USER, config.GUEST_REPORTS,
         config.GUEST_IP_DAILY_LIMIT, config.USAGE_HOLD_SECONDS) = self._usage_saved
        super().tearDown()

    # helpers ------------------------------------------------------------
    def user(self, address="reader@example.com"):
        return int(self.sign_in(address)["user_id"])

    def take(self, user_id, key=None, ip="203.0.113.7"):
        return usage.reserve_for_user(user_id, key or fresh_key(), ip, language=LANG, label="Asha")

    def use_one(self, user_id, ip="203.0.113.7"):
        ticket = self.take(user_id, ip=ip)
        usage.commit(ticket, "delivered", 14, "m1")
        return ticket

    def guest(self, token=None, key=None, ip="198.51.100.9"):
        return usage.reserve_for_guest(token or usage.new_guest_token(), key or fresh_key(), ip,
                                       language=LANG, label="Guest")

    # four free reports --------------------------------------------------
    def test_four_reports_are_allowed_and_the_fifth_is_refused(self):
        uid = self.user()
        for n in range(1, 5):
            ticket = self.take(uid)
            self.assertEqual((ticket.used, ticket.limit), (n, 4))
            usage.commit(ticket, "delivered", 14, "m1")

        with self.assertRaises(usage.UsageExhausted) as caught:
            self.take(uid)

        self.assertEqual((caught.exception.scope, caught.exception.used, caught.exception.limit),
                         ("user", 4, 4))
        self.assertEqual(usage.summary(uid), {"used": 4, "limit": 4, "remaining": 0})

    def test_the_allowance_is_the_configured_number(self):
        config.FREE_REPORTS_PER_USER = 2
        uid = self.user()
        self.use_one(uid)
        self.use_one(uid)
        with self.assertRaises(usage.UsageExhausted):
            self.take(uid)

    def test_a_limit_of_zero_refuses_without_touching_the_store(self):
        config.FREE_REPORTS_PER_USER = 0
        uid = self.user()
        self.shim.requests.clear()
        with self.assertRaises(usage.UsageExhausted):
            self.take(uid)
        self.assertEqual(self.shim.requests, [])

    def test_the_counter_lives_in_the_database_not_the_browser(self):
        uid = self.user()
        self.use_one(uid)
        self.use_one(uid)

        # A new sign-in (another device, cookies cleared, logged out and in): same account, same counter.
        accounts.reset_memory()
        again = self.sign_in("reader@example.com")
        self.assertEqual(int(again["user_id"]), uid)
        self.assertEqual(usage.summary(uid)["used"], 2)

        # And a fresh in-memory state (a server restart) changes nothing either.
        accounts.reset_memory()
        self.assertEqual(usage.summary(uid)["remaining"], 2)

    def test_one_mailbox_is_one_allowance_however_it_is_spelled(self):
        first = self.user("john.smith@gmail.com")
        second = self.user("JohnSmith+astro@googlemail.com")
        self.assertEqual(first, second)
        for _ in range(4):
            self.use_one(first)
        with self.assertRaises(usage.UsageExhausted):
            self.take(second)

    def test_two_accounts_do_not_share_places(self):
        a, b = self.user("a@example.com"), self.user("b@example.com")
        for _ in range(4):
            self.use_one(a)
        self.assertEqual(usage.summary(b)["used"], 0)
        self.take(b)

    # giving places back ---------------------------------------------------
    def test_a_refunded_place_is_free_again(self):
        uid = self.user()
        for _ in range(3):
            self.use_one(uid)
        ticket = self.take(uid)
        self.assertEqual(usage.summary(uid)["used"], 4)             # reserved counts while it is being written
        usage.refund(ticket, "failed")
        self.assertEqual(usage.summary(uid), {"used": 3, "limit": 4, "remaining": 1})
        self.use_one(uid)

    def test_a_reserved_place_counts_so_parallel_reports_cannot_overdraw(self):
        uid = self.user()
        for _ in range(4):
            self.take(uid)                                          # four being written, none finished
        with self.assertRaises(usage.UsageExhausted):
            self.take(uid)

    def test_a_delivered_report_cannot_be_refunded_afterwards(self):
        uid = self.user()
        ticket = self.take(uid)
        usage.commit(ticket, "delivered", 14, "m1")
        usage.refund(ticket, "failed")                              # a late or repeated refund
        self.assertEqual(usage.summary(uid)["used"], 1)

    def test_committing_twice_counts_once(self):
        uid = self.user()
        ticket = self.take(uid)
        usage.commit(ticket, "delivered", 14, "m1")
        usage.commit(ticket, "delivered", 14, "m1")
        self.assertEqual(usage.summary(uid)["used"], 1)

    def test_a_reservation_nobody_finished_stops_counting(self):
        uid = self.user()
        self.take(uid)
        self.assertEqual(usage.summary(uid)["used"], 1)
        self.pg.sql("update sd_report_ledger set reserved_at = now() - interval '2 hours';")
        self.assertEqual(usage.summary(uid)["used"], 0)             # a crash never costs a report
        for _ in range(4):
            self.use_one(uid)

    def test_cleanup_removes_only_long_dead_reservations(self):
        uid = self.user()
        self.use_one(uid)
        self.take(uid)
        self.pg.sql("update sd_report_ledger set reserved_at = now() - interval '3 days' where state = 'reserved';")
        usage.cleanup()
        self.assertEqual(self.pg.sql("select state || ':' || coalesce(outcome, '') from sd_report_ledger order by id;"),
                         "consumed:delivered\nrefunded:abandoned")
        self.assertEqual(usage.summary(uid)["used"], 1)

    # retries ----------------------------------------------------------------
    def test_a_retry_of_a_finished_request_does_not_take_a_second_place(self):
        uid = self.user()
        key = fresh_key()
        usage.commit(self.take(uid, key), "delivered", 14, "m1")

        with self.assertRaises(usage.UsageDuplicate) as caught:
            self.take(uid, key)

        self.assertEqual(caught.exception.state, "consumed")
        self.assertEqual(usage.summary(uid)["used"], 1)

    def test_a_retry_while_the_report_is_still_being_written_is_told_so(self):
        uid = self.user()
        key = fresh_key()
        self.take(uid, key)
        with self.assertRaises(usage.UsageDuplicate) as caught:
            self.take(uid, key)
        self.assertEqual(caught.exception.state, "reserved")
        self.assertEqual(usage.summary(uid)["used"], 1)

    def test_a_retry_after_a_refund_may_try_again_on_the_same_key(self):
        uid = self.user()
        key = fresh_key()
        usage.refund(self.take(uid, key), "failed")
        ticket = self.take(uid, key)
        usage.commit(ticket, "delivered", 14, "m1")
        self.assertEqual(usage.summary(uid)["used"], 1)
        self.assertEqual(self.pg.sql("select count(*) from sd_report_ledger;"), "1")     # one row, reused

    def test_the_same_key_for_two_accounts_is_not_a_clash(self):
        a, b = self.user("a@example.com"), self.user("b@example.com")
        key = fresh_key()
        self.take(a, key)
        self.take(b, key)

    def test_a_missing_or_malformed_retry_key_gets_a_fresh_one(self):
        for raw in (None, "", "short", "x" * 65, "has space in it", "semi;colon;key", 12345, ["a"]):
            key = usage.clean_idempotency_key(raw)
            self.assertTrue(key.startswith("auto_"), raw)
            self.assertTrue(usage.IDEMPOTENCY_KEY.match(key))
        self.assertEqual(usage.clean_idempotency_key("abcDEF12-_xyz"), "abcDEF12-_xyz")
        self.assertNotEqual(usage.clean_idempotency_key(None), usage.clean_idempotency_key(None))

    # concurrency ----------------------------------------------------------------
    def _parallel(self, count, work):
        results, errors = [], []
        gate = threading.Barrier(count)

        def runner(index):
            gate.wait()
            try:
                results.append(work(index))
            except Exception as error:                           # noqa: BLE001 - classified below
                errors.append(error)

        threads = [threading.Thread(target=runner, args=(i,)) for i in range(count)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        return results, errors

    def test_twelve_parallel_requests_get_exactly_four_places(self):
        uid = self.user()
        results, errors = self._parallel(12, lambda i: self.take(uid))

        self.assertEqual(len(results), 4)
        self.assertEqual(len(errors), 8)
        self.assertTrue(all(isinstance(e, usage.UsageExhausted) for e in errors), errors)
        self.assertEqual(usage.summary(uid)["used"], 4)
        self.assertEqual(self.pg.sql("select count(*) from sd_report_ledger;"), "4")

    def test_parallel_retries_of_one_request_take_one_place(self):
        uid = self.user()
        key = fresh_key()
        results, errors = self._parallel(10, lambda i: self.take(uid, key))

        self.assertEqual(len(results), 1)
        self.assertEqual(len(errors), 9)
        self.assertTrue(all(isinstance(e, usage.UsageDuplicate) for e in errors), errors)
        self.assertEqual(usage.summary(uid)["used"], 1)

    def test_parallel_guest_requests_get_one_preview(self):
        token = usage.new_guest_token()
        results, errors = self._parallel(10, lambda i: self.guest(token))

        self.assertEqual(len(results), 1)
        self.assertTrue(all(isinstance(e, usage.UsageExhausted) and e.scope == "guest" for e in errors), errors)

    def test_parallel_guests_on_one_network_stop_at_the_network_limit(self):
        config.GUEST_IP_DAILY_LIMIT = 3
        results, errors = self._parallel(9, lambda i: self.guest(ip="198.51.100.77"))

        self.assertEqual(len(results), 3)
        self.assertTrue(all(isinstance(e, usage.UsageExhausted) and e.scope == "guest_network" for e in errors),
                        errors)

    # guests ------------------------------------------------------------------
    def test_a_guest_gets_one_preview_then_is_told_to_sign_up(self):
        token = usage.new_guest_token()
        usage.commit(self.guest(token), "delivered", 3, "m1")

        with self.assertRaises(usage.UsageExhausted) as caught:
            self.guest(token)

        self.assertEqual(caught.exception.scope, "guest")

    def test_a_guest_preview_that_failed_is_given_back(self):
        token = usage.new_guest_token()
        usage.refund(self.guest(token), "failed")
        usage.commit(self.guest(token), "delivered", 3, "m1")

    def test_other_guests_are_unaffected(self):
        usage.commit(self.guest(), "delivered", 3, "m1")
        self.guest()

    def test_the_network_backstop_stops_cookie_clearing_at_the_limit(self):
        config.GUEST_IP_DAILY_LIMIT = 3
        for _ in range(3):
            usage.commit(self.guest(ip="198.51.100.5"), "delivered", 3, "m1")      # a new cookie each time

        with self.assertRaises(usage.UsageExhausted) as caught:
            self.guest(ip="198.51.100.5")

        self.assertEqual(caught.exception.scope, "guest_network")
        self.guest(ip="198.51.100.6")                                              # another network is its own count

    def test_the_network_backstop_can_be_switched_off(self):
        config.GUEST_IP_DAILY_LIMIT = 0
        for _ in range(8):
            usage.commit(self.guest(ip="198.51.100.5"), "delivered", 3, "m1")

    def test_the_network_count_ignores_given_back_and_old_previews(self):
        config.GUEST_IP_DAILY_LIMIT = 2
        usage.refund(self.guest(ip="198.51.100.5"), "failed")
        old = self.guest(ip="198.51.100.5")
        usage.commit(old, "delivered", 3, "m1")
        self.pg.sql("update sd_report_ledger set reserved_at = now() - interval '2 days' where state = 'consumed';")
        usage.commit(self.guest(ip="198.51.100.5"), "delivered", 3, "m1")
        self.guest(ip="198.51.100.5")                                              # 1 recent preview, limit 2

    def test_guests_off_means_no_preview_at_all(self):
        config.GUEST_REPORTS = 0
        self.shim.requests.clear()
        with self.assertRaises(usage.UsageExhausted):
            self.guest()
        self.assertEqual(self.shim.requests, [])

    def test_the_guest_cookie_is_never_stored_only_a_keyed_hash(self):
        token = usage.new_guest_token()
        self.guest(token)
        stored = self.pg.sql("select owner_id from sd_report_ledger;")
        self.assertNotIn(token, stored)
        self.assertRegex(stored, r"^[0-9a-f]{64}$")
        self.assertEqual(stored, usage.guest_owner_id(token))

        # Without the server's secret the hash cannot be recomputed.
        saved = config.SESSION_SECRET
        config.SESSION_SECRET = "another-secret-" + "z" * 24
        try:
            self.assertNotEqual(usage.guest_owner_id(token), stored)
        finally:
            config.SESSION_SECRET = saved

    def test_the_network_address_is_stored_only_as_a_hash(self):
        self.guest(ip="198.51.100.123")
        self.assertNotIn("198.51.100.123", self.pg.sql("select coalesce(string_agg(ip_hash, ','), '') from sd_report_ledger;"))
        self.assertEqual(self.pg.sql("select ip_hash from sd_report_ledger;"), accounts.ip_hash("198.51.100.123"))
        self.assertRegex(accounts.ip_hash("198.51.100.123"), r"^[0-9a-f]{32}$")

    def test_guest_token_format(self):
        token = usage.new_guest_token()
        self.assertRegex(token, usage.GUEST_TOKEN.pattern)
        self.assertNotEqual(token, usage.new_guest_token())
        for bad in ("", "sdg_short", "x" * 47, "sdg_" + "!" * 43, "sdt_" + "a" * 43):
            self.assertIsNone(usage.GUEST_TOKEN.match(bad), bad)

    # history ------------------------------------------------------------------
    def test_history_lists_only_the_owners_reports_newest_first(self):
        a, b = self.user("a@example.com"), self.user("b@example.com")
        usage.commit(usage.reserve_for_user(a, fresh_key(), "", label="First"), "delivered", 14, "m1")
        usage.refund(usage.reserve_for_user(a, fresh_key(), "", label="Broken"), "failed")
        usage.commit(usage.reserve_for_user(a, fresh_key(), "", label="Second"), "delivered", 14, "m1")
        usage.commit(usage.reserve_for_user(b, fresh_key(), "", label="Someone else"), "delivered", 14, "m1")
        usage.reserve_for_user(a, fresh_key(), "", label="Still writing")

        mine = usage.history(a)
        self.assertEqual([row["label"] for row in mine], ["Second", "Broken", "First"])
        self.assertEqual([row["state"] for row in mine], ["consumed", "refunded", "consumed"])
        self.assertEqual([row["label"] for row in usage.history(b)], ["Someone else"])

        for row in mine:
            self.assertNotIn("owner_id", row)
            self.assertNotIn("ip_hash", row)
            self.assertNotIn("idem_key", row)

    def test_history_is_empty_for_a_new_account_and_never_includes_guests(self):
        uid = self.user()
        self.assertEqual(usage.history(uid), [])
        usage.commit(self.guest(), "delivered", 3, "m1")
        self.assertEqual(usage.history(uid), [])

    def test_history_respects_its_limit(self):
        config.FREE_REPORTS_PER_USER = 50
        uid = self.user()
        for _ in range(7):
            self.use_one(uid)
        self.assertEqual(len(usage.history(uid, 5)), 5)

    def test_the_label_is_shortened_and_cleaned(self):
        self.assertEqual(usage.clean_label("  Asha\x00\nSharma\t "), "Asha  Sharma")
        self.assertEqual(len(usage.clean_label("n" * 500)), 60)
        self.assertEqual(usage.clean_label(None), "")
        self.assertEqual(usage.clean_label({"a": 1}), "")

    # when the store is unreachable -------------------------------------------------
    def test_taking_a_place_fails_closed_when_the_store_is_down(self):
        uid = self.user()
        self.shim.mode = "down"
        with self.assertRaises(usage.UsageUnavailable):
            self.take(uid)
        with self.assertRaises(usage.UsageUnavailable):
            self.guest()
        self.shim.mode = "ok"
        self.assertEqual(self.pg.sql("select count(*) from sd_report_ledger;"), "0")     # nothing was reserved

    def test_a_refund_never_raises_even_when_the_store_is_down(self):
        uid = self.user()
        ticket = self.take(uid)
        self.shim.mode = "down"
        usage.refund(ticket, "failed")                     # must not raise
        self.shim.mode = "ok"
        usage.refund(ticket, "failed")                     # and it can still be given back later
        self.assertEqual(usage.summary(uid)["used"], 0)

    def test_a_commit_that_cannot_be_recorded_raises_so_the_caller_can_log_it(self):
        uid = self.user()
        ticket = self.take(uid)
        self.shim.mode = "down"
        with self.assertRaises(usage.UsageUnavailable):
            usage.commit(ticket, "delivered", 14, "m1")

    def test_summary_and_history_report_an_unreachable_store(self):
        uid = self.user()
        self.shim.mode = "down"
        with self.assertRaises(usage.UsageUnavailable):
            usage.summary(uid)
        with self.assertRaises(usage.UsageUnavailable):
            usage.history(uid)

    def test_a_user_who_does_not_exist_cannot_take_a_place(self):
        with self.assertRaises(usage.UsageUnavailable):
            self.take(999999)                              # the foreign key refuses it

    # run_guarded: the orchestration used by the report endpoint --------------------------
    def _complete(self):
        return {"reading_complete": True, "sections": ["a"] * 14, "model": "m1", "report_markdown": "x"}

    def test_run_guarded_keeps_the_place_for_a_complete_reading(self):
        uid = self.user()
        ticket = self.take(uid)
        result, kept = usage.run_guarded(ticket, self._complete)
        self.assertTrue(kept)
        self.assertEqual(result["model"], "m1")
        self.assertEqual(usage.summary(uid)["used"], 1)
        self.assertEqual(usage.history(uid)[0]["sections"], 14)

    def test_run_guarded_gives_the_place_back_for_a_chart_without_a_reading(self):
        uid = self.user()
        ticket = self.take(uid)
        _, kept = usage.run_guarded(ticket, lambda: {"reading_unavailable": True, "reading_complete": True})
        self.assertFalse(kept)
        self.assertEqual(usage.summary(uid)["used"], 0)
        self.assertEqual(usage.history(uid)[0]["outcome"], "chart_only")

    def test_run_guarded_gives_the_place_back_for_a_partial_reading(self):
        uid = self.user()
        ticket = self.take(uid)
        _, kept = usage.run_guarded(ticket, lambda: {"reading_complete": False, "missing_sections": ["Wealth"]})
        self.assertFalse(kept)
        self.assertEqual(usage.summary(uid)["used"], 0)
        self.assertEqual(usage.history(uid)[0]["outcome"], "partial")

    def test_run_guarded_gives_the_place_back_when_generation_raises(self):
        uid = self.user()
        ticket = self.take(uid)

        class Busy(Exception):
            pass

        def boom():
            raise Busy()

        with self.assertRaises(Busy):
            usage.run_guarded(ticket, boom)

        self.assertEqual(usage.summary(uid)["used"], 0)
        self.assertEqual(usage.history(uid)[0]["outcome"], "failed")

    def test_run_guarded_does_not_lose_a_delivered_report_when_recording_fails_once(self):
        uid = self.user()
        ticket = self.take(uid)
        real = usage.commit
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise usage.UsageUnavailable("store")
            return real(*args, **kwargs)

        usage.commit = flaky
        try:
            result, kept = usage.run_guarded(ticket, self._complete)
        finally:
            usage.commit = real

        self.assertTrue(kept)
        self.assertEqual(calls["n"], 2)
        self.assertEqual(usage.summary(uid)["used"], 1)

    def test_run_guarded_still_returns_the_report_when_recording_fails_twice(self):
        uid = self.user()
        ticket = self.take(uid)
        real = usage.commit

        def dead(*args, **kwargs):
            raise usage.UsageUnavailable("store")

        usage.commit = dead
        try:
            result, kept = usage.run_guarded(ticket, self._complete)
        finally:
            usage.commit = real

        self.assertTrue(kept)
        self.assertEqual(result["model"], "m1")           # the customer keeps the report

    def test_access_summary_for_a_member_and_for_a_guest(self):
        uid = self.user()
        ticket = self.take(uid)                            # the first of four
        member = usage.access_summary(False, ticket, True, plans.ALL_SECTIONS, plans.GUEST.sections)
        self.assertEqual((member["kind"], member["used"], member["limit"], member["remaining"]),
                         ("member", 1, 4, 3))
        self.assertEqual(member["locked_sections"], [])
        self.assertFalse(member["signup_required"])

        given_back = usage.access_summary(False, ticket, False, plans.ALL_SECTIONS, plans.GUEST.sections)
        self.assertEqual((given_back["used"], given_back["remaining"]), (0, 4))

        guest_ticket = self.guest()
        guest = usage.access_summary(True, guest_ticket, True, plans.ALL_SECTIONS, plans.GUEST.sections)
        self.assertEqual((guest["kind"], guest["used"], guest["remaining"]), ("guest", 1, 0))
        self.assertTrue(guest["signup_required"])
        self.assertEqual(guest["locked_sections"], plans.ALL_SECTIONS[3:])
        self.assertNotIn("Personality", guest["locked_sections"])

    # the database's own guarantees -----------------------------------------------
    def test_the_ledger_table_is_closed_to_the_public_api(self):
        self.assertEqual(self.pg.sql("select relrowsecurity from pg_class where relname = 'sd_report_ledger';"), "t")
        self.assertEqual(self.pg.sql("select count(*) from pg_policies where tablename = 'sd_report_ledger';"), "0")

    def test_the_database_refuses_a_state_it_does_not_know(self):
        uid = self.user()
        self.take(uid)
        with self.assertRaises(RuntimeError):
            self.pg.sql("update sd_report_ledger set state = 'free';")

    def test_the_sql_file_can_be_run_again_without_losing_anything(self):
        uid = self.user()
        self.use_one(uid)
        with open(TA.USAGE_SQL_FILE, encoding="utf-8") as handle:
            self.pg.sql(handle.read())
        self.assertEqual(usage.summary(uid)["used"], 1)


# ======================================================================
# The guest preview as the report writer produces it
# ======================================================================

class GuestPreview(TL.ReportHarness):
    """generate_report with the guest plan, on scripted models: what is asked, what comes back."""

    def setUp(self):
        super().setUp()
        self.registered = []
        self.facts_asked = []

        rs = TL.RS                                        # report_service, imported with its heavy parts stubbed
        self.rs = rs

        real_facts = rs.deep.facts_block

        def spy_facts(chart, include_timing=True):
            self.facts_asked.append(include_timing)
            return real_facts(chart, include_timing=include_timing)

        self._patched.append((rs.deep, "facts_block", rs.deep.facts_block))
        rs.deep.facts_block = spy_facts

        from rag import chart_index
        self._patched.append((chart_index, "register", chart_index.register))
        chart_index.register = lambda *a, **k: self.registered.append(a)

    def chart_with_everything(self):
        chart = TL.fake_chart()
        chart.update({
            "meta": {"x": 1}, "ayanamsa": {"name": "Lahiri"}, "ascendant": {"sign": "Aries"},
            "planets": [{"name": "Sun"}], "houses": [{"n": 1}], "kundli": {"north": "svg"},
            "dasha": {"timeline": ["secret-dasha"]}, "yogas": ["secret-yoga"],
            "technical": {"x": "secret-technical"}, "numerology": {"n": 1},
        })
        return chart

    def run_plan(self, plan):
        self.script = {"m1": [TL.writes()]}
        self._patched.append((self.rs.astro_service, "compute_chart", self.rs.astro_service.compute_chart))
        self.rs.astro_service.compute_chart = lambda *a, **k: self.chart_with_everything()
        return self.run_report(plan=plan)

    def test_only_the_three_free_sections_are_ever_requested_from_the_model(self):
        result = self.run_plan(plans.GUEST.id)
        asked = [t for m in self.seen for _, t in TL.asked_sections(m)]

        self.assertEqual(sorted(asked), sorted(plans.FREE_SECTIONS))
        self.assertEqual(result["sections"], plans.FREE_SECTIONS)
        self.assertTrue(result["reading_complete"])

        for locked in plans.ALL_SECTIONS[3:]:
            self.assertNotIn(f". {locked}\n", result["report_markdown"])    # no written section for it

    def test_the_rule_based_deep_analysis_never_reaches_the_model_or_the_response(self):
        result = self.run_plan(plans.GUEST.id)
        prompt = "\n".join(m[1].content for m in self.seen)

        self.assertNotIn("RULE-BASED DEEP ANALYSIS", prompt)
        self.assertNotIn("DEEP", prompt)
        self.assertEqual(self.facts_asked, [])
        self.assertNotIn("TECHNICAL", result["report_markdown"])
        self.assertIn("KUNDLI", result["report_markdown"])                  # the kundli is part of the preview

    def test_the_guest_chart_carries_only_the_allow_listed_keys(self):
        chart = self.run_plan(plans.GUEST.id)["chart"]

        self.assertEqual(set(chart), {"chart_id", "meta", "birth_profile", "ayanamsa", "ascendant",
                                      "planets", "houses", "kundli"})
        flat = repr(chart)
        for secret in ("secret-dasha", "secret-yoga", "secret-technical", "deep"):
            self.assertNotIn(secret, flat)

    def test_a_key_added_to_the_chart_later_stays_out_of_a_guest_response(self):
        original = self.chart_with_everything

        def with_new_key():
            chart = original()
            chart["brand_new_premium_feature"] = "paid"
            return chart

        self.chart_with_everything = with_new_key
        self.assertNotIn("brand_new_premium_feature", self.run_plan(plans.GUEST.id)["chart"])

    def test_a_guest_report_is_not_indexed_for_the_chat_agent(self):
        self.run_plan(plans.GUEST.id)
        self.assertEqual(self.registered, [])

    def test_the_guest_notice_points_to_sign_up_not_to_a_paid_plan(self):
        markdown = self.run_plan(plans.GUEST.id)["report_markdown"]

        self.assertIn("/login", markdown)
        self.assertIn("three free readings", markdown)
        self.assertNotIn("/pricing.html", markdown)
        self.assertNotIn("/month", markdown)
        self.assertNotIn("nothing about it is a preview", markdown)

    def test_a_free_member_gets_only_the_three_free_sections_and_nothing_locked_is_sent(self):
        result = self.run_plan(plans.MEMBER.id)
        asked = [t for m in self.seen for _, t in TL.asked_sections(m)]

        self.assertEqual(sorted(asked), sorted(plans.FREE_SECTIONS))
        self.assertEqual(result["sections"], plans.FREE_SECTIONS)
        self.assertEqual(set(result["chart"]), {"chart_id", "meta", "birth_profile", "ayanamsa",
                                                "ascendant", "planets", "houses", "kundli"})
        flat = repr(result["chart"]) + result["report_markdown"]
        for secret in ("secret-dasha", "secret-yoga", "secret-technical"):
            self.assertNotIn(secret, flat)

        prompt = "\n".join(m[1].content for m in self.seen)
        self.assertNotIn("DEEP", prompt)
        self.assertEqual(self.registered, [])                  # not indexed for the chat agent

        for locked in plans.ALL_SECTIONS[3:]:
            self.assertNotIn(f". {locked}\n", result["report_markdown"])

    def test_the_free_member_notice_points_to_the_paid_unlock_not_to_sign_up(self):
        markdown = self.run_plan(plans.MEMBER.id)["report_markdown"]

        self.assertIn("#unlock", markdown)
        self.assertIn("UPI ID", markdown)
        self.assertIn("QR", markdown)
        self.assertNotIn("/login", markdown)
        self.assertNotIn("/month", markdown)
        for locked in plans.ALL_SECTIONS[3:]:                  # named, so the page can show them locked
            self.assertIn(f"- {locked}", markdown)

    def test_a_paid_pass_still_gets_every_section_and_the_whole_chart(self):
        result = self.run_plan("single_report")
        asked = [t for m in self.seen for _, t in TL.asked_sections(m)]

        self.assertEqual(sorted(asked), sorted(plans.ALL_SECTIONS))
        self.assertEqual(result["sections"], plans.ALL_SECTIONS)
        self.assertIn("deep", result["chart"])
        self.assertIn("secret-dasha", repr(result["chart"]))
        self.assertIn("DEEP", "\n".join(m[1].content for m in self.seen))
        self.assertNotIn("#unlock", result["report_markdown"])

    def test_the_plans_are_what_the_endpoint_relies_on(self):
        self.assertEqual(plans.get("guest_preview").sections, plans.FREE_SECTIONS)
        self.assertFalse(plans.GUEST.deep_analysis)
        self.assertFalse(plans.GUEST.technical_chart)
        self.assertFalse(plans.MEMBER.deep_analysis)
        self.assertFalse(plans.MEMBER.technical_chart)
        self.assertEqual(plans.MEMBER.sections, plans.FREE_SECTIONS)
        self.assertEqual(plans.FREE_HOROSCOPE_PERIODS, ("daily", "monthly"))
        self.assertTrue(plans.get("single_report").deep_analysis)
        self.assertEqual(plans.get("single_report").sections, plans.ALL_SECTIONS)
        for key in ("deep", "dasha", "yogas", "technical", "numerology", "timing"):
            self.assertNotIn(key, plans.GUEST_CHART_KEYS)


# ======================================================================
# Settings
# ======================================================================

class UsageSettings(unittest.TestCase):
    def test_the_defaults_are_three_one_five_and_fifteen_minutes(self):
        env = {k: os.environ.pop(k) for k in ("SD_FREE_REPORTS", "SD_GUEST_REPORTS", "SD_GUEST_IP_DAILY",
                                              "SD_USAGE_HOLD_SECONDS", "SD_MEMBER_HOROSCOPES_PER_DAY")
               if k in os.environ}
        try:
            import importlib
            importlib.reload(config)
            self.assertEqual((config.FREE_REPORTS_PER_USER, config.GUEST_REPORTS,
                              config.GUEST_IP_DAILY_LIMIT, config.USAGE_HOLD_SECONDS), (3, 1, 5, 900))
            self.assertEqual(config.MEMBER_HOROSCOPES_PER_DAY, 10)
        finally:
            os.environ.update(env)
            import importlib
            importlib.reload(config)

    def test_values_outside_the_allowed_range_fall_back_to_the_default(self):
        import importlib
        names = {"SD_FREE_REPORTS": "9999", "SD_GUEST_REPORTS": "-3", "SD_GUEST_IP_DAILY": "abc",
                 "SD_USAGE_HOLD_SECONDS": "5"}
        saved = {k: os.environ.get(k) for k in names}
        os.environ.update(names)
        try:
            importlib.reload(config)
            self.assertEqual((config.FREE_REPORTS_PER_USER, config.GUEST_REPORTS,
                              config.GUEST_IP_DAILY_LIMIT, config.USAGE_HOLD_SECONDS), (3, 1, 5, 900))
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            importlib.reload(config)


# ======================================================================
# Who may use what: static checks of the wiring (these run without FastAPI)
# ======================================================================

class GatingWiring(unittest.TestCase):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    api = open(os.path.join(root, "api.py"), encoding="utf-8").read()
    deps = open(os.path.join(root, "deps.py"), encoding="utf-8").read()

    def route(self, decl):
        start = self.api.index(decl)
        return self.api[start:start + 700]

    def test_every_free_and_paid_feature_has_its_gate(self):
        self.assertIn("enforce_account_access", self.route('@app.post("/api/chart"'))
        self.assertIn("enforce_premium_access", self.route('@app.post("/api/guna-milan"'))
        self.assertIn("enforce_horoscope_access", self.route('@app.post("/api/horoscope"'))
        self.assertIn("require_free_horoscope_period", self.route('@app.post("/api/horoscope"'))
        self.assertIn("enforce_chat_access", self.route('@app.post("/chat"'))

    def test_an_anonymous_report_request_is_refused_not_given_a_guest_preview(self):
        body = self.deps[self.deps.index("async def enforce_report_access"):]
        body = body[:body.index("# QUOTA")]
        self.assertIn("raise _login_required()", body)
        self.assertNotIn("plans.GUEST.id", body)
        self.assertNotIn('kind="guest"', body)

    def test_the_gate_is_off_only_where_accounts_are_not_required_or_for_a_key_or_local_development(self):
        gate = self.deps[self.deps.index("def _accounts_gate_applies"):]
        gate = gate[:gate.index("def _accounts_unavailable")]
        for needle in ("accounts_are_required()", 'principal.kind == "anonymous"', 'startswith("local-dev:")'):
            self.assertIn(needle, gate)

    def test_the_two_reasons_are_the_ones_the_pages_listen_for(self):
        self.assertIn('"X-SD-Reason": "login_required"', self.deps)
        self.assertIn('"X-SD-Reason": "premium_required"', self.deps)
        self.assertIn("HTTP_401_UNAUTHORIZED", self.deps[self.deps.index("def _login_required"):][:300])
        self.assertIn("HTTP_402_PAYMENT_REQUIRED", self.deps[self.deps.index("def _premium_required"):][:300])

    def test_a_free_chart_is_cut_to_the_allow_list_and_names_what_is_locked(self):
        body = self.route('@app.post("/api/chart"')
        self.assertIn("plans.GUEST_CHART_KEYS", self.api[self.api.index('@app.post("/api/chart"'):][:1400])
        self.assertIn("locked_features", self.api[self.api.index('@app.post("/api/chart"'):][:1400])
        self.assertTrue(body)

    def test_the_free_horoscope_periods_and_daily_cap_are_enforced_in_deps(self):
        self.assertIn("plans.FREE_HOROSCOPE_PERIODS", self.deps)
        self.assertIn("MEMBER_HOROSCOPES_PER_DAY", self.deps)
        self.assertIn("usage_today_endpoint", self.deps)

    pay = open(os.path.join(root, "pay_routes.py"), encoding="utf-8").read()

    def test_starting_a_payment_needs_a_verified_account_when_accounts_are_on(self):
        decl = self.pay[self.pay.index('@router.post("/api/pay/order"'):][:260]
        self.assertIn("require_account_to_pay", decl)
        body = self.deps[self.deps.index("async def require_account_to_pay"):][:900]
        self.assertIn("accounts_are_required()", body)
        self.assertIn("_login_required()", body)

    def test_payment_is_not_asked_before_sign_in_when_accounts_are_on(self):
        cfg = self.pay[self.pay.index("def pay_config"):][:900]
        self.assertIn("not config.accounts_are_required()", cfg)
        self.assertIn('"accounts": config.accounts_are_required()', cfg)


# ======================================================================
# The route layer (needs FastAPI)
# ======================================================================

try:
    import fastapi  # noqa: F401
    HAVE_FASTAPI = True
except ImportError:
    HAVE_FASTAPI = False


@unittest.skipUnless(HAVE_FASTAPI, "FastAPI is not installed here; these run where it is")
class Routes(TA.Configured):
    """POST /api/report as a member and as a guest, through the real app and database."""

    def setUp(self):
        super().setUp()
        import importlib
        from fastapi.testclient import TestClient
        import offline_engine
        offline_engine.load()          # astro_service importable where astropy is not installed
        import api
        self.api = api
        self.client = TestClient(api.app, base_url="https://testserver")
        self._saved_usage = (config.FREE_REPORTS_PER_USER, config.GUEST_REPORTS, config.GUEST_IP_DAILY_LIMIT)
        config.FREE_REPORTS_PER_USER, config.GUEST_REPORTS, config.GUEST_IP_DAILY_LIMIT = 4, 1, 50
        self._real_run = api._run_report
        self.calls = []

        def fake_run(details, principal, endpoint):
            self.calls.append(principal.plan_id)
            sections = principal.plan.sections
            return {"report_markdown": "# r", "chart": {"chart_id": "c"}, "plan": principal.plan_id,
                    "sections": list(sections), "model": "m1", "language": "en",
                    "reading_complete": True, "missing_sections": [], "usage": None}

        api._run_report = fake_run
        # The test client's address is "testclient" on this machine, which the app treats as the
        # developer's own browser (no gates). These tests are about real visitors.
        import deps
        self._local = deps._is_local_dev_request
        deps._is_local_dev_request = lambda request: False

    def tearDown(self):
        import deps
        deps._is_local_dev_request = self._local
        self.api._run_report = self._real_run
        config.FREE_REPORTS_PER_USER, config.GUEST_REPORTS, config.GUEST_IP_DAILY_LIMIT = self._saved_usage
        super().tearDown()

    body = {"name": "Asha", "date_of_birth": "14-03-1995", "birth_time": "3:10 PM",
            "birth_place": "Delhi", "language": "en"}

    def signed_in(self, address="reader@example.com"):
        result = self.sign_in(address)
        self.client.cookies.set("sd_session", result["token"])
        return result

    def post(self, key=None):
        headers = {"Idempotency-Key": key} if key else {}
        return self.client.post("/api/report", json=self.body, headers=headers)

    def test_a_member_gets_three_free_readings_of_three_sections_and_then_a_402(self):
        self.signed_in()
        config.FREE_REPORTS_PER_USER = 3
        for n in range(1, 4):
            reply = self.post(f"member-report-{n:02d}")
            self.assertEqual(reply.status_code, 200, reply.text)
            data = reply.json()
            self.assertEqual(data["access"]["used"], n)
            self.assertEqual(data["sections"], plans.FREE_SECTIONS)
            self.assertEqual(data["access"]["locked_sections"], plans.ALL_SECTIONS[3:])
            self.assertTrue(data["access"]["unlock_required"])
            self.assertFalse(data["access"]["signup_required"])

        reply = self.post("member-report-04")
        self.assertEqual(reply.status_code, 402)
        self.assertEqual(reply.headers["x-sd-reason"], "free_reports_used")

    def test_a_visitor_without_an_account_is_asked_to_sign_in_and_gets_no_reading(self):
        reply = self.post("guest-report-01")
        self.assertEqual(reply.status_code, 401)
        self.assertEqual(reply.headers["x-sd-reason"], "login_required")
        self.assertEqual(self.calls, [])                        # the model was never called
        self.assertNotIn("set-cookie", reply.headers)           # and no guest cookie is handed out

    # Kundli, horoscopes, compatibility, chat ------------------------------
    chart_body = {"name": "Asha", "date_of_birth": "14-03-1995", "birth_time": "3:10 PM", "birth_place": "Delhi"}

    def fake_chart(self):
        full = {"chart_id": "c1", "meta": {}, "birth_profile": {}, "ayanamsa": 1, "ascendant": {},
                "planets": {}, "houses": [], "kundli": {}, "dasha": {"x": "secret-dasha"},
                "yogas": ["secret-yoga"], "numerology": {"n": 1}, "deep": {"x": 1}}
        import astro_service
        self._astro_real = astro_service.compute_chart
        astro_service.compute_chart = lambda *a, **k: dict(full)
        self.addCleanup(setattr, astro_service, "compute_chart", self._astro_real)

    def test_the_kundli_needs_an_account_and_a_member_gets_only_the_free_part(self):
        self.fake_chart()
        reply = self.client.post("/api/chart", json=self.chart_body)
        self.assertEqual((reply.status_code, reply.headers["x-sd-reason"]), (401, "login_required"))

        self.signed_in()
        data = self.client.post("/api/chart", json=self.chart_body).json()
        self.assertIn("kundli", data)
        for secret in ("dasha", "yogas", "numerology", "deep"):
            self.assertNotIn(secret, data)
        self.assertEqual(data["access"]["kind"], "member")
        self.assertIn("dasha", data["access"]["locked_features"])

    def test_compatibility_and_chat_are_paid_features(self):
        pair = {"groom": self.chart_body, "bride": self.chart_body}
        chat = {"message": "hello", "history": [], "language": "en"}

        for url, body in (("/api/guna-milan", pair), ("/chat", chat)):
            anonymous = self.client.post(url, json=body)
            self.assertEqual((anonymous.status_code, anonymous.headers["x-sd-reason"]), (401, "login_required"), url)

        self.signed_in()
        for url, body in (("/api/guna-milan", pair), ("/chat", chat)):
            member = self.client.post(url, json=body)
            self.assertEqual((member.status_code, member.headers["x-sd-reason"]), (402, "premium_required"), url)

    def test_the_yearly_horoscope_is_paid_but_daily_and_monthly_are_free(self):
        self.signed_in()
        seen = []
        self._real_horoscope = self.api._run_horoscope
        self.api._run_horoscope = lambda request, principal, endpoint: (
            seen.append(request.period) or {"horoscope_markdown": "# h", "chart": {}, "horoscope": {},
                                            "period": request.period, "model": "m1"})
        self.addCleanup(setattr, self.api, "_run_horoscope", self._real_horoscope)

        for period in ("daily", "monthly"):
            self.assertEqual(self.client.post("/api/horoscope", json={**self.chart_body, "period": period}).status_code,
                             200, period)

        yearly = self.client.post("/api/horoscope", json={**self.chart_body, "period": "yearly"})
        self.assertEqual((yearly.status_code, yearly.headers["x-sd-reason"]), (402, "premium_required"))
        self.assertEqual(seen, ["daily", "monthly"])

    def test_a_horoscope_needs_an_account_when_accounts_are_on(self):
        reply = self.client.post("/api/horoscope", json={**self.chart_body, "period": "daily"})
        self.assertEqual((reply.status_code, reply.headers["x-sd-reason"]), (401, "login_required"))

    def test_the_same_retry_key_never_takes_a_second_place(self):
        self.signed_in()
        self.assertEqual(self.post("same-request-key").status_code, 200)
        again = self.post("same-request-key")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(self.client.get("/api/account/usage").json()["used"], 1)

    def test_a_failed_report_costs_nothing(self):
        self.signed_in()
        self.api._run_report = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("model fell over"))
        with self.assertRaises(RuntimeError):
            self.post("will-fail-0001")
        self.assertEqual(self.client.get("/api/account/usage").json()["used"], 0)

    def test_the_account_usage_endpoint_needs_a_session_and_shows_only_its_own_rows(self):
        self.assertEqual(self.client.get("/api/account/usage").status_code, 401)
        self.signed_in("a@example.com")
        self.post("a-report-0001")
        self.client.cookies.clear()
        self.signed_in("b@example.com")
        data = self.client.get("/api/account/usage").json()
        self.assertEqual((data["used"], data["reports"]), (0, []))

    def test_when_accounts_are_off_the_old_behaviour_is_unchanged(self):
        config.DURABLE_URL = ""
        self.assertFalse(config.accounts_are_configured())
        reply = self.post("legacy-request-1")
        self.assertIsNone((reply.json() if reply.status_code == 200 else {}).get("access"))

    def test_payment_cannot_be_started_without_signing_in_and_the_page_is_told_accounts_are_on(self):
        reply = self.client.post("/api/pay/order", json={})
        self.assertEqual((reply.status_code, reply.headers["x-sd-reason"]), (401, "login_required"))

        info = self.client.get("/api/pay/config").json()
        self.assertTrue(info["accounts"])
        self.assertFalse(info["required"])      # the free allowance comes first


if __name__ == "__main__":
    unittest.main(verbosity=2)
