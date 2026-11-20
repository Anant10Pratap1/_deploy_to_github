"""
muhurta.py: sunrise/sunset against published almanac times, and the classical tables
(Rahu Kaal, Yamaganda, Gulika, Choghadiya, Hora) against their standard weekday sequences.
"""
import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import muhurta as M  # noqa: E402

try:
    ZoneInfo("Asia/Kolkata")
    HAVE_TZ = True
except Exception:
    HAVE_TZ = False

DELHI = (28.6139, 77.2090)
LONDON = (51.5074, -0.1278)


def hm(iso):
    return datetime.fromisoformat(iso).strftime("%H:%M")


def minutes_apart(a: datetime, b: str) -> float:
    h, m = map(int, b.split(":"))
    target = a.replace(hour=h, minute=m, second=0)
    return abs((a - target).total_seconds()) / 60


@unittest.skipUnless(HAVE_TZ, "no tz database")
class SunTimes(unittest.TestCase):
    # Published values, read on 20 Nov 2026; we accept 2 minutes.
    #   sunrise-sunset.org/in/new-delhi: 1 Nov 06:32:52 / 17:36:04, 20 Nov 06:47:28 / 17:25:34 IST
    #   astromitra.com/panchang/sunrise-sunset.php?date=2026-06-21: 21 Jun 05:23 / 19:21 (New Delhi)
    CASES = [
        ("New Delhi 1 Nov", DELHI, "Asia/Kolkata", date(2026, 11, 1), "06:33", "17:36"),
        ("New Delhi 20 Nov", DELHI, "Asia/Kolkata", date(2026, 11, 20), "06:47", "17:26"),
        ("New Delhi summer solstice", DELHI, "Asia/Kolkata", date(2026, 6, 21), "05:23", "19:21"),
    ]

    def test_published_sunrise_and_sunset(self):
        for label, (lat, lon), tz, day, rise, sset in self.CASES:
            t = M.sun_times(day, lat, lon)
            r, s = t["sunrise"].astimezone(ZoneInfo(tz)), t["sunset"].astimezone(ZoneInfo(tz))
            self.assertLessEqual(minutes_apart(r, rise), 2, f"{label} sunrise {r:%H:%M} vs {rise}")
            self.assertLessEqual(minutes_apart(s, sset), 2, f"{label} sunset {s:%H:%M} vs {sset}")

    def test_far_east_and_west_dates_are_the_local_date(self):
        for (lat, lon, tz) in ((-36.85, 174.76, "Pacific/Auckland"), (21.31, -157.86, "Pacific/Honolulu")):
            day = date(2026, 11, 20)
            t = M.sun_times(day, lat, lon)
            self.assertEqual(t["sunrise"].astimezone(ZoneInfo(tz)).date(), day)
            self.assertLess(t["sunrise"], t["sunset"])

    def test_polar_night_is_refused(self):
        with self.assertRaises(M.TimingError):
            M.sun_times(date(2026, 12, 21), 78.22, 15.65)        # Svalbard


@unittest.skipUnless(HAVE_TZ, "no tz database")
class Tables(unittest.TestCase):
    def week(self):
        # 2026-11-16 is a Monday; return the 7 days Mon..Sun
        return [M.day_timings(date(2026, 11, 16) + timedelta(days=i), *DELHI, "Asia/Kolkata") for i in range(7)]

    def test_weekday_is_the_weekday_of_sunrise(self):
        names = [d["vara"] for d in self.week()]
        self.assertEqual(names, ["Somavara", "Mangalavara", "Budhavara", "Guruvara", "Shukravara", "Shanivara", "Ravivara"])

    def test_rahu_yamaganda_gulika_are_the_classical_eighths(self):
        # With a 12-hour day starting 06:00 these are the familiar printed times.
        expected_rahu = ["07:30", "15:00", "12:00", "13:30", "10:30", "09:00", "16:30"]
        expected_yama = ["10:30", "09:00", "07:30", "06:00", "15:00", "13:30", "12:00"]
        expected_guli = ["13:30", "12:00", "10:30", "09:00", "07:30", "06:00", "15:00"]
        for wd in range(7):
            for table, exp in ((M.RAHU_KAAL_PART, expected_rahu), (M.YAMAGANDA_PART, expected_yama),
                               (M.GULIKA_PART, expected_guli)):
                start_min = 6 * 60 + (table[wd] - 1) * 90
                self.assertEqual(f"{start_min // 60:02d}:{start_min % 60:02d}", exp[wd], (wd, table))
        for d in self.week():
            rise, sset = datetime.fromisoformat(d["sunrise"]), datetime.fromisoformat(d["sunset"])
            eighth = (sset - rise) / 8
            for key, table in (("rahu_kaal", M.RAHU_KAAL_PART), ("yamaganda", M.YAMAGANDA_PART),
                               ("gulika_kaal", M.GULIKA_PART)):
                wd = M.WEEKDAYS.index(d["vara"])
                start = datetime.fromisoformat(d[key]["start"])
                self.assertLess(abs((start - (rise + eighth * (table[wd] - 1))).total_seconds()), 61)

    def test_choghadiya_standard_sequences(self):
        week = self.week()
        sunday, monday = week[6], week[0]
        self.assertEqual([c["name"] for c in sunday["choghadiya"]["day"]],
                         ["Udveg", "Chal", "Labh", "Amrit", "Kaal", "Shubh", "Rog", "Udveg"])
        self.assertEqual([c["name"] for c in monday["choghadiya"]["day"]],
                         ["Amrit", "Kaal", "Shubh", "Rog", "Udveg", "Chal", "Labh", "Amrit"])
        self.assertEqual([c["name"] for c in sunday["choghadiya"]["night"]],
                         ["Shubh", "Amrit", "Chal", "Rog", "Kaal", "Labh", "Udveg", "Shubh"])
        self.assertEqual([c["name"] for c in monday["choghadiya"]["night"]],
                         ["Chal", "Rog", "Kaal", "Labh", "Udveg", "Shubh", "Amrit", "Chal"])
        for d in week:   # the first day choghadiya belongs to the weekday lord
            lord = {"Sun": "Udveg", "Moon": "Amrit", "Mars": "Rog", "Mercury": "Labh", "Jupiter": "Shubh",
                    "Venus": "Chal", "Saturn": "Kaal"}[d["vara_lord"]]
            self.assertEqual(d["choghadiya"]["day"][0]["name"], lord)

    def test_horas(self):
        for d in self.week():
            h = d["hora"]
            self.assertEqual(len(h), 24)
            self.assertEqual(h[0]["lord"], d["vara_lord"])
            self.assertEqual(h[0]["start"], d["sunrise"])
            self.assertEqual(h[12]["start"], d["sunset"])
            self.assertEqual(h[-1]["end"], d["next_sunrise"])
        # The 25th hora (next sunrise) belongs to the next weekday's lord: the classical check.
        week = self.week()
        for today, tomorrow in zip(week, week[1:]):
            idx = (M.CHALDEAN.index(today["hora"][0]["lord"]) + 24) % 7
            self.assertEqual(M.CHALDEAN[idx], tomorrow["vara_lord"])

    def test_abhijit_brahma_and_windows(self):
        d = M.day_timings(date(2026, 11, 20), *DELHI, "Asia/Kolkata")
        rise, sset = datetime.fromisoformat(d["sunrise"]), datetime.fromisoformat(d["sunset"])
        mid = rise + (sset - rise) / 2
        a = d["abhijit_muhurta"]
        self.assertTrue(datetime.fromisoformat(a["start"]) < mid < datetime.fromisoformat(a["end"]))
        b_end = datetime.fromisoformat(d["brahma_muhurta"]["end"])
        nxt = datetime.fromisoformat(d["next_sunrise"])
        self.assertTrue(timedelta(minutes=40) < nxt - b_end < timedelta(minutes=60))   # tonight's, before the next sunrise
        self.assertGreater(b_end, datetime.fromisoformat(d["sunset"]))
        wed = M.day_timings(date(2026, 11, 18), *DELHI, "Asia/Kolkata")
        self.assertIn("Wednesday", wed["abhijit_muhurta"]["note"])
        wins = M.good_windows(d)
        self.assertTrue(wins)
        rk = (datetime.fromisoformat(d["rahu_kaal"]["start"]), datetime.fromisoformat(d["rahu_kaal"]["end"]))
        for w in wins:
            s, e = datetime.fromisoformat(w["start"]), datetime.fromisoformat(w["end"])
            self.assertTrue(e <= rk[0] or s >= rk[1], w)                 # never inside Rahu Kaal
            self.assertGreaterEqual((e - s).total_seconds(), 15 * 60)

    def test_current_period(self):
        d = M.day_timings(date(2026, 11, 20), *DELHI, "Asia/Kolkata",
                          now=datetime(2026, 11, 20, 11, 0, tzinfo=ZoneInfo("Asia/Kolkata")))
        self.assertIsNotNone(d["now"]["choghadiya"])
        self.assertIsNotNone(d["now"]["hora"])
        self.assertTrue(d["now"]["rahu_kaal_now"])                     # Friday: 4th eighth, ~10:50-12:10


if __name__ == "__main__":
    unittest.main()
