import tempfile
import unittest
from pathlib import Path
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

    def test_reads_the_screen_size_as_turned(self):
        self.assertEqual(display.parse_size(XRANDR), (800, 480))
        self.assertEqual(display.parse_size(XRANDR.replace("current 800 x 480", "current 480 x 800")), (480, 800))
        with self.assertRaises(display.DisplayError):
            display.parse_size("")

    def test_every_rotation_turns_touch_with_the_picture(self):
        # A touch at the panel's own corners must land on the matching corner of the turned picture.
        corners = {"normal": ((0, 0), (0, 0)), "right": ((0, 0), (0, 1)), "inverted": ((0, 0), (1, 1)),
                   "left": ((0, 0), (1, 0))}
        for rotation, (panel, screen) in corners.items():
            m = [float(value) for value in display.MATRICES[rotation].split()]
            x, y = panel
            self.assertEqual((m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]), screen, rotation)
        self.assertEqual(display.ROTATIONS, ("normal", "right", "inverted", "left"))

    def test_rotates_picture_and_only_the_touchscreen(self):
        display.rotate("inverted")
        self.assertEqual(self.commands, [
            ("xrandr", "--output", "DSI-1", "--rotate", "inverted"),
            ("xinput", "set-prop", "6", display.MATRIX_PROPERTY, "-1", "0", "1", "0", "-1", "1", "0", "0", "1"),
        ])

    def test_failed_touch_change_restores_the_picture(self):
        self.fail_on = "xinput"
        with self.assertRaises(display.DisplayError):
            display.rotate("left")
        self.assertEqual(self.commands[2], ("xrandr", "--output", "DSI-1", "--rotate", "normal"))

    def test_leaves_picture_alone_without_a_touchscreen(self):
        self.xinput = ""
        with self.assertRaises(display.DisplayError):
            display.rotate("right")
        self.assertFalse(self.commands)


class BacklightTests(unittest.TestCase):
    def test_sets_levels_as_percentages(self):
        with tempfile.TemporaryDirectory() as folder:
            panel = Path(folder) / "10-0045"
            panel.mkdir()
            (panel / "max_brightness").write_text("31\n")
            (panel / "brightness").write_text("31\n")
            backlight = display.Backlight(Path(folder))
            self.assertEqual((backlight.problem, backlight.get()), ("", 100))
            backlight.set(50)
            self.assertEqual((panel / "brightness").read_text(), "16")
            backlight.set(0)
            self.assertEqual((panel / "brightness").read_text(), "1")

    def test_reports_a_display_without_a_backlight(self):
        backlight = display.Backlight(Path("missing"))
        self.assertTrue(backlight.problem)
        with self.assertRaises(display.DisplayError):
            backlight.set(50)


if __name__ == "__main__":
    unittest.main()
