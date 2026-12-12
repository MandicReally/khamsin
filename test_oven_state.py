import unittest
from datetime import datetime

from oven_state import clock_time


class ClockTimeTests(unittest.TestCase):
    def test_formats_twelve_hour_time(self):
        self.assertEqual(clock_time(datetime(2026, 12, 10, 0, 5)), "12:05 AM")
        self.assertEqual(clock_time(datetime(2026, 12, 10, 9, 30)), "9:30 AM")
        self.assertEqual(clock_time(datetime(2026, 12, 10, 12, 0)), "12:00 PM")
        self.assertEqual(clock_time(datetime(2026, 12, 10, 22, 14)), "10:14 PM")

    def test_formats_twenty_four_hour_time(self):
        self.assertEqual(clock_time(datetime(2026, 12, 10, 0, 5), "24-hour"), "0:05")
        self.assertEqual(clock_time(datetime(2026, 12, 10, 22, 14), "24-hour"), "22:14")


if __name__ == "__main__":
    unittest.main()
