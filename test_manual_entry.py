import unittest

from manual_entry import ManualEntry
from oven_state import ManualLimits


class ManualEntryTests(unittest.TestCase):
    def setUp(self):
        self.entry = ManualEntry(ManualLimits(30, 230, 1440))

    def type(self, keys):
        for key in keys:
            self.entry.press(key)

    def test_temperature_must_be_entered_and_in_range(self):
        self.assertEqual(self.entry.problem(), "Enter a temperature")
        for digits, valid in (("29", False), ("30", True), ("230", True), ("231", False)):
            self.entry.select("temperature")
            self.type(digits)
            self.assertEqual(not self.entry.problem(), valid, digits)

    def test_first_digit_replaces_and_extra_digits_are_ignored(self):
        self.type("1105")
        self.assertEqual(self.entry.target, 110)
        self.entry.select("temperature")
        self.type("8")
        self.assertEqual(self.entry.target, 8)

    def test_hold_accepts_presets_and_typed_times(self):
        self.type("110")
        for minutes in (30, 60, 240, 480):
            self.entry.preset(minutes)
            self.assertEqual(self.entry.minutes, minutes)
        for digits, minutes, text in (("230", 150, "2h 30m"), ("5", 5, "0h 05m"), ("90", 90, "0h 90m")):
            self.entry.select("hold")
            self.type(digits)
            self.assertEqual((self.entry.minutes, self.entry.hold_text()), (minutes, text))
        self.assertEqual(self.entry.action_text(), "Heat to 110 °C, hold 1h 30m, then turn off")

    def test_fahrenheit_is_converted_for_the_controller(self):
        self.entry = ManualEntry(ManualLimits(30, 230, 1440), "F")
        for digits, problem in (("85", "Enter 86 to 446 °F"), ("447", "Enter 86 to 446 °F"), ("446", "")):
            self.entry.select("temperature")
            self.type(digits)
            self.assertEqual(self.entry.problem(), problem)
        self.assertEqual(self.entry.target, 230)
        self.entry.select("temperature")
        self.type("231")
        self.assertEqual(self.entry.target, 111)
        self.assertIn("Heat to 232 °F", self.entry.action_text())

    def test_hold_is_required_and_limited(self):
        self.type("110")
        self.entry.select("hold")
        self.entry.press("clear")
        self.assertIn("Enter a hold", self.entry.problem())
        self.type("2401")
        self.assertIn("Enter a hold", self.entry.problem())
        self.entry.press("back")
        self.assertEqual(self.entry.minutes, 160)


if __name__ == "__main__":
    unittest.main()
