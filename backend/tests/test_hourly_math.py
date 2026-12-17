"""Pure timing and capacity checks, independent of database drivers."""
import unittest
from datetime import date, time, timezone
from backend.rental_time import billing_duration, window, peak_reserved


class HourlyMathTests(unittest.TestCase):
    day = date(2027, 1, 1)

    def test_three_hours(self):
        self.assertEqual(billing_duration("HOUR", self.day, self.day, time(9), time(12)), 3)

    def test_round_up(self):
        self.assertEqual(billing_duration("HOUR", self.day, self.day, time(9), time(10, 15)), 2)

    def test_daily_inclusive(self):
        self.assertEqual(billing_duration("DAY", self.day, date(2027, 1, 3)), 3)

    def test_cross_midnight(self):
        self.assertEqual(billing_duration("HOUR", self.day, date(2027, 1, 2), time(23), time(2)), 3)

    def test_invalid_windows(self):
        for unit, start, end in [
            ("HOUR", None, None), ("HOUR", time(9), None),
            ("HOUR", time(12), time(9)), ("HOUR", time(9), time(9)),
            ("DAY", time(9), time(10)), ("HOUR", time(9, tzinfo=timezone.utc), time(10))
        ]:
            with self.subTest(unit=unit, start=start, end=end), self.assertRaises(ValueError):
                billing_duration(unit, self.day, self.day, start, end)

    def test_adjacent_and_overlapping(self):
        day = self.day
        requested = window(day, day, time(12), time(14))
        before = (*window(day, day, time(9), time(12)), 1)
        overlap = (*window(day, day, time(13), time(15)), 1)
        self.assertEqual(peak_reserved(requested, [before]), 0)
        self.assertEqual(peak_reserved(requested, [before, overlap]), 1)

    def test_peak_and_daily_reservations(self):
        day = self.day
        requested = window(day, day)
        a = (*window(day, day, time(9), time(12)), 2)
        b = (*window(day, day, time(12), time(15)), 3)
        daily = (*window(day, day), 1)
        self.assertEqual(peak_reserved(requested, [a, b, daily]), 4)


if __name__ == "__main__":
    unittest.main()
