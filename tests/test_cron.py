import unittest
from datetime import datetime

from herdr_extender import cron


class CronTest(unittest.TestCase):
    def following(self, expression, *when):
        return cron.parse(expression).next_after(datetime(*when))

    def test_daily(self):
        self.assertEqual(self.following("30 20 * * *", 2026, 12, 26, 20, 30), datetime(2026, 12, 27, 20, 30))
        self.assertEqual(self.following("30 20 * * *", 2026, 12, 26, 20, 29, 59), datetime(2026, 12, 26, 20, 30))

    def test_year_end_and_leap_day(self):
        self.assertEqual(self.following("0 0 1 1 *", 2026, 12, 26), datetime(2027, 1, 1))
        self.assertEqual(self.following("0 0 29 2 *", 2026, 12, 26), datetime(2028, 2, 29))

    def test_sunday_is_zero_and_seven(self):
        sunday = datetime(2026, 12, 27, 9)
        self.assertTrue(cron.parse("0 9 * * 0").matches(sunday))
        self.assertTrue(cron.parse("0 9 * * 7").matches(sunday))
        self.assertTrue(cron.parse("0 9 * * 5-7").matches(sunday))

    def test_day_or_weekday_when_both_are_given(self):
        schedule = cron.parse("0 9 1 * 1")
        self.assertTrue(schedule.matches(datetime(2026, 12, 1, 9)))   # the 1st, a Tuesday
        self.assertTrue(schedule.matches(datetime(2026, 12, 28, 9)))  # a Monday
        self.assertFalse(schedule.matches(datetime(2026, 12, 29, 9)))

    def test_steps_lists_ranges(self):
        schedule = cron.parse("*/20 8-10,22 * * *")
        self.assertEqual(sorted(schedule.minutes), [0, 20, 40])
        self.assertEqual(sorted(schedule.hours), [8, 9, 10, 22])

    def test_names(self):
        self.assertEqual(cron.parse("0 9 * JAN,jul Mon-FRI"), cron.parse("0 9 * 1,7 1-5"))

    def test_impossible_date_never_comes(self):
        self.assertIsNone(self.following("0 0 31 2 *", 2026, 12, 26))

    def test_rejects(self):
        for bad in ("", "* * * *", "60 * * * *", "0 24 * * *", "a * * * *", "*/0 * * * *", "5-1 * * * *", "0 9 * * 8", "@daily"):
            with self.subTest(bad), self.assertRaises(ValueError):
                cron.parse(bad)

    def test_describe(self):
        self.assertEqual(cron.describe("15 * * * *"), {"kind": "hourly", "hour": None, "minute": 15, "day": None})
        self.assertEqual(cron.describe("30 20 * * *"), {"kind": "daily", "hour": 20, "minute": 30, "day": None})
        self.assertEqual(cron.describe("0 9 * * 1-5")["kind"], "weekdays")
        self.assertEqual(cron.describe("0 9 * * 7"), {"kind": "weekly", "hour": 9, "minute": 0, "day": 0})
        for custom in ("*/5 * * * *", "0 9 1 * *", "0 9,18 * * *", "0 9 * * 1,3"):
            self.assertEqual(cron.describe(custom)["kind"], "custom")
