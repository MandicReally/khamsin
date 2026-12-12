import tempfile
import unittest
from unittest.mock import patch

import display

XRANDR = """Screen 0: minimum 320 x 200, current 800 x 480, maximum 7680 x 7680
HDMI-1 disconnected (normal left inverted right x axis y axis)
DSI-1 connected primary 800x480+0+0 {}(normal left inverted right x axis y axis) 95mm x 54mm
   800x480       60.03*+
"""
XINPUT = """⎡ Virtual core pointer                    \tid=2\t[master pointer  (3)]
\tReporting 2 classes:
\t\tTouch mode: direct
⎜   ↳ 10-0038 generic ft5x06 (79)             \tid=6\t[slave  pointer  (2)]
\t\tTouch mode: direct
\t\tMax number of touches: 5
⎜   ↳ USB Mouse                               \tid=7\t[slave  pointer  (2)]
⎜   ↳ Laptop Touchpad                         \tid=8\t[slave  pointer  (2)]
\t\tTouch mode: dependent
"""


class DisplayTests(unittest.TestCase):
    def setUp(self):
        self.commands = []
        self.fail_on = None
        self.xinput = XINPUT
        self.enterContext(patch("display.run", self.run_command))

    def run_command(self, *command):
        if command == ("xrandr",):
            return XRANDR.format("")
        if command == ("xinput", "list", "--long"):
            return self.xinput
        self.commands.append(command)
        if self.fail_on and command[0] == self.fail_on and len(self.commands) <= 2:
            raise display.DisplayError("failed")
        return ""

    def test_reads_rotation(self):
        self.assertEqual(display.parse_output(XRANDR.format("")), ("DSI-1", "normal"))
        self.assertEqual(display.parse_output(XRANDR.format("inverted ")), ("DSI-1", "inverted"))
        with self.assertRaises(display.DisplayError):
            display.parse_output("")

    def test_rotates_picture_and_only_the_touchscreen(self):
        display.rotate(True)
        self.assertEqual(self.commands, [
            ("xrandr", "--output", "DSI-1", "--rotate", "inverted"),
            ("xinput", "set-prop", "6", display.MATRIX_PROPERTY, "-1", "0", "1", "0", "-1", "1", "0", "0", "1"),
        ])

    def test_failed_touch_change_restores_the_picture(self):
        self.fail_on = "xinput"
        with self.assertRaises(display.DisplayError):
            display.rotate(True)
        self.assertEqual(self.commands[2], ("xrandr", "--output", "DSI-1", "--rotate", "normal"))

    def test_leaves_picture_alone_without_a_touchscreen(self):
        self.xinput = ""
        with self.assertRaises(display.DisplayError):
            display.rotate(True)
        self.assertFalse(self.commands)

    def test_remembers_choice(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"XDG_CONFIG_HOME": folder}):
            self.assertIsNone(display.load_rotation())
            display.save_rotation(True)
            self.assertIs(display.load_rotation(), True)
            display.settings_path().write_text("broken", encoding="utf-8")
            self.assertIsNone(display.load_rotation())


if __name__ == "__main__":
    unittest.main()
