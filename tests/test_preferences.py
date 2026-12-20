import json
import tempfile
import unittest
from unittest.mock import patch

import preferences
from preferences import Preferences


class PreferencesTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", {"XDG_CONFIG_HOME": folder}))

    def write(self, text):
        preferences.path().parent.mkdir(parents=True, exist_ok=True)
        preferences.path().write_text(text, encoding="utf-8")

    def test_round_trip(self):
        self.assertEqual(preferences.load(), Preferences())
        chosen = Preferences(rotation="left", brightness=60, style="Modern", temperature_color="Ice", accent_color="Pink", unit="F", cool_alert=50,
                             clock="24-hour", lock_minutes=5, hold_presets=(15, 90, 600, 1440),
                             main_sensor="temperature_sensor salt", hold_from_main=True,
                             top_sensors=("temperature_sensor box", "temperature_fan pi"))
        preferences.save(chosen)
        self.assertEqual(preferences.load(), chosen)

    def test_hold_sensor_is_the_main_sensor_only_when_chosen(self):
        salt = "temperature_sensor salt"
        self.assertEqual(Preferences(main_sensor=salt).hold_sensor, "")
        self.assertEqual(Preferences(main_sensor=salt, hold_from_main=True).hold_sensor, salt)
        self.assertEqual(Preferences(hold_from_main=True).hold_sensor, "")

    def test_keeps_the_rotation_saved_before_portrait_support(self):
        self.write('{"rotate_180": true}')
        self.assertEqual(preferences.load(), Preferences(rotation="inverted"))
        self.write('{"rotate_180": false}')
        self.assertEqual(preferences.load(), Preferences(rotation="normal"))
        self.write('{"rotate_180": 1}')
        self.assertEqual(preferences.load(), Preferences())
        self.write('{"rotate_180": true, "rotation": "right"}')
        self.assertEqual(preferences.load(), Preferences(rotation="right"))

    def test_ignores_damaged_or_unknown_values(self):
        for text in ("broken", "[]", ""):
            self.write(text)
            self.assertEqual(preferences.load(), Preferences())
        self.write(json.dumps({"accent_color": "Plaid", "brightness": 0, "dim_minutes": True, "unit": "F", "other": 1,
                               "lock_minutes": 2, "rotation": "sideways", "hold_presets": [30, 60, 0, 480], "main_sensor": 5,
                               "top_sensors": ["a", "a"], "hold_from_main": "yes"}))
        self.assertEqual(preferences.load(), Preferences(unit="F"))


if __name__ == "__main__":
    unittest.main()
