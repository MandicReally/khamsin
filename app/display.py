"""Rotate an X11 touchscreen and control its backlight."""

import os
import re
import subprocess
from pathlib import Path

MATRIX_PROPERTY = "Coordinate Transformation Matrix"
# xrandr's names, in clockwise order, with the touch matrix that keeps touches under the finger.
MATRICES = {
    "normal": "1 0 0 0 1 0 0 0 1",
    "right": "0 1 0 -1 0 1 0 0 1",
    "inverted": "-1 0 1 0 -1 1 0 0 1",
    "left": "0 -1 1 1 0 0 0 0 1",
}
ROTATIONS = tuple(MATRICES)
OUTPUT = re.compile(r"^(\S+) connected (?:primary )?\d+x\d+\+\d+\+\d+ (?:(normal|left|inverted|right) )?\(", re.M)
SCREEN = re.compile(r"\bcurrent (\d+) x (\d+)")
DEVICE = re.compile(r"\bid=(\d+)\s+\[(\w+)")


class DisplayError(Exception):
    pass


def parse_output(text):
    """Return the name and rotation of the only active display."""
    found = OUTPUT.findall(text)
    if len(found) != 1:
        raise DisplayError("No display found." if not found else "Rotation supports a single display.")
    name, rotation = found[0]
    return name, rotation or "normal"


def parse_touchscreens(text):
    """Return the ids of touchscreens, leaving out mice, touchpads and X's combined pointer."""
    touchscreens, current = [], None
    for line in text.splitlines():
        device = DEVICE.search(line)
        if device:
            current = device[1] if device[2] != "master" else None
        elif "Touch mode: direct" in line and current and current not in touchscreens:
            touchscreens.append(current)
    return touchscreens


def run(*command):
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=5, check=True)
    except FileNotFoundError as error:
        raise DisplayError(f"This needs the {command[0]} command.") from error
    except (OSError, subprocess.SubprocessError) as error:
        raise DisplayError("The display did not accept the change.") from error
    return done.stdout


def parse_size(text):
    found = SCREEN.search(text)
    if not found:
        raise DisplayError("The screen size is unknown.")
    return int(found[1]), int(found[2])


def rotation():
    return parse_output(run("xrandr"))[1]


def screen_size():
    """Width and height of the screen as it is turned now."""
    return parse_size(run("xrandr"))


def rotate(rotation):
    """Turn the picture and touch together, restoring both if either one fails."""
    output, before = parse_output(run("xrandr"))
    touchscreens = parse_touchscreens(run("xinput", "list", "--long"))
    if not touchscreens:
        raise DisplayError("No touchscreen found, so nothing was rotated.")

    def apply(rotation):
        run("xrandr", "--output", output, "--rotate", rotation)
        for device in touchscreens:
            run("xinput", "set-prop", device, MATRIX_PROPERTY, *MATRICES[rotation].split())

    try:
        apply(rotation)
    except DisplayError:
        if before in MATRICES:
            try:
                apply(before)
            except DisplayError:
                pass
        raise


def keep_awake():
    """Stop X from blanking the screen on its own. Dimming is handled by the app."""
    run("xset", "s", "off", "-dpms")


class Backlight:
    """A Linux backlight, with levels as percentages."""

    def __init__(self, root=Path("/sys/class/backlight")):
        self.folder = None
        self.maximum = 0
        for folder in sorted(root.glob("*")) if root.is_dir() else ():
            try:
                self.maximum = int((folder / "max_brightness").read_text())
            except (OSError, ValueError):
                continue
            if self.maximum > 0:
                self.folder = folder
                break

    @property
    def problem(self):
        if self.folder is None:
            return "This display has no brightness control"
        if not os.access(self.folder / "brightness", os.W_OK):
            return "Run deploy/install-service.sh to allow this"
        return ""

    def get(self):
        if self.folder is None:
            raise DisplayError(self.problem)
        try:
            return round(int((self.folder / "brightness").read_text()) * 100 / self.maximum)
        except (OSError, ValueError) as error:
            raise DisplayError("Brightness is not available.") from error

    def set(self, percent):
        if self.folder is None or self.problem:
            raise DisplayError(self.problem)
        level = max(1, round(self.maximum * percent / 100))
        try:
            (self.folder / "brightness").write_text(str(level))
        except OSError as error:
            raise DisplayError("Brightness could not be changed.") from error
