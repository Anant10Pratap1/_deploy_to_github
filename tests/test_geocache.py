import os, tempfile, unittest, shutil
import helpers
import geocache
from casecount import case, close


class Loc:
    def __init__(self, lat, lon, addr): self.latitude, self.longitude, self.address = lat, lon, addr


class RateLimited(Exception):
    pass
RateLimited.__name__ = "GeocoderRateLimited"


class Geocache(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.environ["SD_GEOCACHE"] = os.path.join(self.d, "g.json")
        geocache._MEM.clear()

    def tearDown(self):
        os.environ.pop("SD_GEOCACHE", None)
        geocache._MEM.clear()
        shutil.rmtree(self.d)

    def test_cache_hit_avoids_network(self):
        calls = []
        def geo(p): calls.append(p); return Loc(28.4, 77.9, "Bulandshahr, UP")
        a = geocache.locate("Bulandshahr, UP", geo, sleep=lambda s: None)
        b = geocache.locate("  bulandshahr   up ", geo, sleep=lambda s: None)
        self.assertEqual(a, b); self.assertEqual(len(calls), 1)

    def test_persists_across_processes(self):
        geocache.locate("Somewhere Town", lambda p: Loc(1.5, 2.5, "S"), sleep=lambda s: None)
        geocache._MEM.clear()
        got = geocache.locate("Somewhere Town", lambda p: self.fail("network used"), sleep=lambda s: None)
        self.assertEqual(got[:2], (1.5, 2.5))

    def test_retries_then_succeeds_with_backoff(self):
        n = {"i": 0}; waits = []
        def geo(p):
            n["i"] += 1
            if n["i"] < 3: raise RateLimited("429 Too Many Requests")
            return Loc(10.0, 20.0, "ok")
        r = geocache.locate("Rare Place", geo, sleep=waits.append)
        self.assertEqual(r[:2], (10.0, 20.0)); self.assertEqual(waits, [1.5, 3.0])

    def test_falls_back_to_gazetteer_when_rate_limited(self):
        def geo(p): raise RateLimited("429")
        r = geocache.locate("Bulandshahr, Uttar Pradesh, India", geo, sleep=lambda s: None)
        self.assertTrue(r[3]); close(self, r[0], 28.407, 0.01)
        r = geocache.locate("Near Lucknow", geo, sleep=lambda s: None)
        self.assertTrue(r[3])

    def test_busy_message_when_unknown_and_rate_limited(self):
        with self.assertRaises(ValueError) as cm:
            geocache.locate("Zzyzx Nowhere", lambda p: (_ for _ in ()).throw(RateLimited("429")), sleep=lambda s: None)
        self.assertIn("busy", str(cm.exception))

    def test_not_found_is_not_retried(self):
        calls = []
        def geo(p): calls.append(1); return None
        with self.assertRaises(ValueError):
            geocache.locate("Qwertyuiop", geo, sleep=lambda s: None)
        self.assertEqual(len(calls), 1)

    def test_non_retryable_errors_propagate(self):
        with self.assertRaises(KeyError):
            geocache.locate("X Y", lambda p: (_ for _ in ()).throw(KeyError("bug")), sleep=lambda s: None)

    def test_blank_place(self):
        with self.assertRaises(ValueError):
            geocache.locate("   ", lambda p: None)

    def test_gazetteer_sane(self):
        for name, (lat, lon) in geocache.GAZETTEER.items():
            case(self, 6.0 < lat < 37.0 and 68.0 < lon < 98.0, name)


if __name__ == "__main__":
    unittest.main()
