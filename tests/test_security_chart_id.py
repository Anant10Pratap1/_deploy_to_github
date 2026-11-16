"""
Stage 2 / Batch A: chart_id is an unguessable per-report capability.

Stage 1 finding: chart_id was sha256(name|dob|time|place)[:16], so anyone who
knew (or guessed) a person's birth details could compute it and read that
person's stored report through /chat or alter their feedback.
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import helpers  # noqa: E402
from casecount import case  # noqa: E402
from fixtures_engine import FIXTURES  # noqa: E402


class ChartIdCapability(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("SD_CHART_CACHE")
        os.environ["SD_CHART_CACHE"] = "0"          # memory only: no files written
        from rag import chart_index as C
        C._MEM.clear(); C._IDX.clear()

    def tearDown(self):
        if self._old is None:
            os.environ.pop("SD_CHART_CACHE", None)
        else:
            os.environ["SD_CHART_CACHE"] = self._old

    def _generate(self, name="Anant"):
        import deep
        eng = helpers.engine_shaped(FIXTURES[-1], name)
        self.assertIsNotNone(deep.attach(eng, now=datetime(2026, 10, 20)))
        return eng

    def test_id_is_not_derivable_from_birth_details(self):
        from rag import chart_index as C
        eng = self._generate()
        derived = C.chart_id_for("anant", "28-11-1995", "15:10", "bulandshahr")
        self.assertNotEqual(eng["chart_id"], derived)
        self.assertIsNone(C.get(derived), "the derivable id must open nothing")
        self.assertEqual(C.grounding_block(derived, "when will I get a job"), "")

    def test_each_generation_gets_a_fresh_id(self):
        ids = {self._generate()["chart_id"] for _ in range(25)}
        self.assertEqual(len(ids), 25)

    def test_ids_look_random(self):
        from rag import chart_index as C
        ids = [C.new_chart_id() for _ in range(2000)]
        self.assertEqual(len(set(ids)), 2000)
        for i in ids:
            case(self, len(i) == 16 and all(c in "0123456789abcdef" for c in i), i)
        # every hex digit appears in every position band; not a counter or a hash prefix of constant input
        self.assertGreater(len({i[0] for i in ids}), 12)
        self.assertGreater(len({i[-1] for i in ids}), 12)

    def test_person_key_is_kept_server_side_and_stable(self):
        from rag import chart_index as C
        a, b = self._generate(), self._generate()
        self.assertNotEqual(a["chart_id"], b["chart_id"])
        pk_a = C.get(a["chart_id"])["meta"]["person_key"]
        pk_b = C.get(b["chart_id"])["meta"]["person_key"]
        self.assertEqual(pk_a, pk_b, "same person -> same key, for feedback de-duplication")
        for forbidden in (pk_a,):
            self.assertNotIn(forbidden, str(a.get("deep")), "person key must not reach the client payload")
            self.assertNotEqual(forbidden, a["chart_id"])

    def test_malformed_ids_open_nothing(self):
        from rag import chart_index as C
        self._generate()
        for bad in ("", None, "0" * 16, "f" * 16, "../../etc/passwd", "a" * 15, "a" * 17,
                    "A" * 16, "g" * 16, "a1" * 8 + "\n", "%2e%2e%2f" * 2):
            case(self, C.get(bad) is None, repr(bad))

    def test_feedback_dedupe_uses_person_key_not_capability(self):
        """Regenerating a report must not make one person count as two charts."""
        from jyotish import learning
        from rag import chart_index as C
        old_dir = os.environ.get("SD_ML_DIR")
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["SD_ML_DIR"] = tmp
            try:
                a, b = self._generate(), self._generate()
                for eng in (a, b):
                    entry = C.get(eng["chart_id"])
                    key = entry["meta"]["person_key"] or eng["chart_id"]
                    learning.add_label(entry["meta"]["chart"], {"leadership": 0.7},
                                       source="user_feedback", chart_id=key)
                labels = [r for r in learning.load_labels()
                          if r.get("source") == "user_feedback"]
                self.assertEqual(len(labels), 1)
            finally:
                if old_dir is None:
                    os.environ.pop("SD_ML_DIR", None)
                else:
                    os.environ["SD_ML_DIR"] = old_dir


if __name__ == "__main__":
    unittest.main()
