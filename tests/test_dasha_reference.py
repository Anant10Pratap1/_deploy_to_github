"""
Vimshottari dasha against independent reference calculations.

The reference below is written from the definition, not from the engine:
  * the Moon's sidereal longitude fixes the nakshatra (27 of 13 deg 20 min);
  * nakshatra k is ruled by ORDER[k % 9] (Ketu, Venus, Sun, Moon, Mars, Rahu, Jupiter, Saturn, Mercury);
  * the birth balance is that lord's years x the part of the nakshatra still to run;
  * then the lords follow in order with their full years (120 in all), 1 year = 365.2425 days,
    counted on the true birth instant (UTC).

It is checked against both engines (astro.calculate_dasha, the chart's "dasha"; jyotish.dasha,
three levels), including births whose dasha boundaries cross a daylight-saving or wartime
offset change - the case that was up to an hour off before 22 Nov 2026.
"""

import os
import random
import sys
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import offline_engine  # noqa: E402

ORDER = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"]
YEARS = {"Ketu": 7, "Venus": 20, "Sun": 6, "Moon": 10, "Mars": 7, "Rahu": 18, "Jupiter": 16, "Saturn": 19,
         "Mercury": 17}
SPAN = 360.0 / 27.0
YEAR = 365.2425


def reference(moon: float, birth_utc: datetime):
    """[(lord, start_utc)] for the nine Mahadashas from birth, and the balance in years."""
    k = int((moon % 360.0) // SPAN)
    lord = ORDER[k % 9]
    elapsed = ((moon % 360.0) - k * SPAN) / SPAN
    balance = YEARS[lord] * (1.0 - elapsed)
    out = [(lord, birth_utc)]
    t = birth_utc + timedelta(days=balance * YEAR)
    i = ORDER.index(lord)
    for j in range(1, 9):
        name = ORDER[(i + j) % 9]
        out.append((name, t))
        t += timedelta(days=YEARS[name] * YEAR)
    return out, balance


class Definition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        offline_engine.load()                    # astro.py needs the ephemeris stand-in to import

    def test_the_cycle_is_120_years_in_the_standard_order(self):
        from jyotish.core import DASHA_SEQUENCE, DASHA_YEARS
        import astro
        self.assertEqual(list(DASHA_SEQUENCE), ORDER)
        self.assertEqual(dict(DASHA_YEARS), YEARS)
        self.assertEqual(list(astro.DASHA_SEQUENCE), ORDER)
        self.assertEqual(dict(astro.DASHA_YEARS), YEARS)
        self.assertEqual(sum(YEARS.values()), 120)

    def test_worked_examples(self):
        from jyotish import dasha as D
        cases = [(0.0, "Ketu", 7.0),                    # start of Ashwini: the whole Ketu period
                 (SPAN / 2, "Ketu", 3.5),               # middle of Ashwini
                 (SPAN, "Venus", 20.0),                 # start of Bharani
                 (SPAN * 2 - 1e-6, "Venus", 0.0),       # last moment of Bharani (1e-6 deg: under 10 ms of Moon motion)
                 (SPAN * 9, "Ketu", 7.0),               # Magha: Ketu again (nakshatra 10)
                 (SPAN * 26 + SPAN * 0.25, "Mercury", 12.75),   # a quarter into Revati
                 (359.999999, "Mercury", 0.0)]
        for moon, lord, balance in cases:
            mb = D.moon_balance(moon)
            self.assertEqual(mb["lord"], lord, moon)
            self.assertAlmostEqual(mb["balance_years"], balance, places=4, msg=moon)

    def test_sub_periods_fill_their_parent_exactly(self):
        from jyotish import dasha as D
        tl = D.timeline(datetime(1990, 5, 15, 4, 30, tzinfo=timezone.utc), 269.574732, depth=3)
        for maha in tl[:9]:
            kids = maha["children"]
            self.assertEqual([k["lord"] for k in kids][0], maha["lord"])          # starts with its own lord
            self.assertEqual(kids[0]["start"], maha["start"])
            self.assertLess(abs((kids[-1]["end"] - maha["end"]).total_seconds()), 1)
            for antar in kids:
                grand = antar["children"]
                self.assertLess(abs((grand[-1]["end"] - antar["end"]).total_seconds()), 1)
                self.assertAlmostEqual(sum(g["days"] for g in grand), antar["days"], places=6)


class AgainstTheEngines(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        offline_engine.load()

    def check(self, date, time, place):
        import astro_service as A
        from jyotish import dasha as D
        with offline_engine.active():
            c = A.compute_chart("Ref", date, time, place)
        bp = c["birth_profile"]
        moon = c["planets"]["moon"]["sidereal"]
        utc = datetime.fromisoformat(bp["utc_datetime"])
        ref, balance = reference(moon, utc)
        # the chart's own dasha (astro.calculate_dasha)
        seq = c["dasha"]["sequence"]
        self.assertEqual([p["lord"] for p in seq], [r[0] for r in ref])
        self.assertAlmostEqual(c["dasha"]["remaining_years"], balance, places=4)
        for p, (lord, start) in list(zip(seq, ref))[1:]:
            got = datetime.fromisoformat(str(p["start"]))
            self.assertLess(abs((got - start).total_seconds()), 60, (date, place, lord, got, start))
            self.assertEqual(got.utcoffset(), got.astimezone(ZoneInfo(bp["timezone"])).utcoffset(),
                             "shown in the birth time zone")
        # the three-level engine
        birth = datetime.fromisoformat(bp["local_datetime"]).astimezone(ZoneInfo(bp["timezone"]))
        tl = D.timeline(birth, moon, depth=1)
        for node, (lord, start) in list(zip(tl, ref))[1:]:
            self.assertEqual(node["lord"], lord)
            self.assertLess(abs((node["start"] - start).total_seconds()), 1)

    def test_india(self):
        self.check("15-05-1990", "10:00 AM", "Delhi, India")
        self.check("29-02-2000", "11:59 PM", "Mumbai, India")

    def test_india_wartime_clock(self):
        # 1942-45 India kept +06:30; later boundaries fall back in +05:30.
        self.check("10-03-1943", "06:15 AM", "Chennai, India")

    def test_daylight_saving_regression(self):
        # Born in British summer time; later boundaries fall in winter (and 1968-71 year-round BST).
        # Before the fix these were exactly one hour off.
        self.check("20-06-1938", "08:00 AM", "London, UK")
        self.check("02-11-1968", "11:00 PM", "London, UK")
        self.check("15-07-1985", "02:30 PM", "London, UK")

    def test_random_births(self):
        rnd = random.Random(2026)
        for _ in range(60):
            y, m, d = rnd.randint(1925, 2025), rnd.randint(1, 12), rnd.randint(1, 28)
            self.check(f"{d:02d}-{m:02d}-{y}", f"{rnd.randint(0, 23):02d}:{rnd.randint(0, 59):02d}",
                       rnd.choice(["Delhi, India", "London, UK", "Chennai, India", "Mumbai, India"]))


class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        offline_engine.load()

    def test_the_dasha_report_shows_all_three_levels_and_marks_now(self):
        import report_producers as RP
        with offline_engine.active():
            r = RP.dasha({"name": "T", "date_of_birth": "15-05-1990", "birth_time": "10:00 AM",
                          "birth_place": "Delhi, India"})
        self.assertEqual(RP.validate("dasha", r), [])
        heads = [b["heading"] for b in r["blocks"]]
        self.assertIn("Mahadasha periods", heads)
        self.assertTrue(any(h.startswith("Antardashas of") for h in heads), heads)
        self.assertTrue(any(h.startswith("Pratyantardashas of") for h in heads), heads)
        tables = [b for b in r["blocks"] if b["type"] == "table"]
        for t in tables:
            self.assertEqual(sum(1 for row in t["rows"] if row[-1] == "◆ now"), 1, t["heading"])
        maha = tables[0]["rows"]
        self.assertEqual(len(maha), 9)
        self.assertEqual(maha[0][2], "15 May 1990")                     # the first period starts at birth
        self.assertEqual(len(r["running"]), 3)

    def test_bad_birth_details_get_a_clear_message(self):
        import report_producers as RP
        with offline_engine.active():
            for inputs, words in (({"date_of_birth": "32-01-1990"}, "does not exist"),
                                  ({"date_of_birth": "15-08-2099"}, "future"),
                                  ({"birth_time": ""}, "birth time"),
                                  ({"birth_place": "Atlantis"}, "Atlantis")):
                b = {"name": "T", "date_of_birth": "15-05-1990", "birth_time": "10:00", "birth_place": "Delhi, India"}
                b.update(inputs)
                with self.assertRaises(RP.InputInvalid) as caught:
                    RP.dasha(b)
                self.assertIn(words, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
