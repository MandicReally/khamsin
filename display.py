"""Rotate an X11 touchscreen and remember the choice."""

import json
import os
import re
import subprocess
from pathlib import Path

MATRIX_PROPERTY = "Coordinate Transformation Matrix"
MATRICES = {
    "normal": "1 0 0 0 1 0 0 0 1",
    "inverted": "-1 0 1 0 -1 1 0 0 1",
}
OUTPUT = re.compile(r"^(\S+) connected (?:primary )?\d+x\d+\+\d+\+\d+ (?:(normal|left|inverted|right) )?\(", re.M)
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
        raise DisplayError(f"Install {command[0]} to rotate the display.") from error
    except (OSError, subprocess.SubprocessError) as error:
        raise DisplayError("The display did not accept the change.") from error
    return done.stdout


def is_rotated():
    return parse_output(run("xrandr"))[1] == "inverted"


def rotate(inverted):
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
        apply("inverted" if inverted else "normal")
    except DisplayError:
        if before in MATRICES:
            try:
                apply(before)
            except DisplayError:
                pass
        raise


def settings_path():
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "filament-oven-ui" / "settings.json"


def load_rotation():
    """Return the saved choice, or None when nothing was saved."""
    try:
        saved = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = saved.get("rotate_180") if isinstance(saved, dict) else None
    return value if isinstance(value, bool) else None


def save_rotation(inverted):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"rotate_180": inverted}) + "\n", encoding="utf-8")
