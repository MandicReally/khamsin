"""Geometry and colors for the seven-segment readout and hold bar.

This module has no GTK imports, so it can be tested on any machine.
"""

from dataclasses import dataclass
from math import radians, tan

# Segments a-g, clockwise from the top, with g in the middle.
DIGITS = {
    "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg",
    "5": "acdfg", "6": "acdefg", "7": "abc", "8": "abcdefg", "9": "abcdfg",
    "-": "g", " ": "",
}

SLOTS = 3
SLANT = tan(radians(7))

# Proportions of the digit height.
WIDTH = 0.74
GAP = 0.17
THICK = 0.143
JOINT = 0.018
PAD = 0.06
UNIT_SPACE = 0.06
UNIT_SIZE = 0.33


@dataclass(frozen=True)
class Theme:
    lit: str
    glow: str
    ghost: str
    stale: str
    bar: str


# The PiTFT43 lifts dark tones and shifts amber toward yellow, so this sits darker and more orange.
AMBER = Theme(lit="#ff8a00", glow="#ff6a00", ghost="#15110c", stale="#6b747c", bar="#ff8a00")


def hex_rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[index:index + 2], 16) / 255 for index in (0, 2, 4))


def slot_text(value, count=SLOTS):
    """Right-align a whole-degree reading in fixed slots, or show dashes when there is none."""
    if value is None:
        return "-" * count
    text = str(value)
    return text.rjust(count) if len(text) <= count else "-" * count


def segment_polygons(height):
    """Return each segment's outline for an upright digit with its top-left corner at the origin."""
    width, thick, joint = WIDTH * height, THICK * height, JOINT * height
    half = thick / 2
    left, right = half, width - half
    top, middle, bottom = half, height / 2, height - half

    def across(y, x1, x2):
        return [(x1, y), (x1 + half, y - half), (x2 - half, y - half),
                (x2, y), (x2 - half, y + half), (x1 + half, y + half)]

    def down(x, y1, y2):
        return [(x, y1), (x + half, y1 + half), (x + half, y2 - half),
                (x, y2), (x - half, y2 - half), (x - half, y1 + half)]

    return {
        "a": across(top, left + joint, right - joint),
        "b": down(right, top + joint, middle - joint),
        "c": down(right, middle + joint, bottom - joint),
        "d": across(bottom, left + joint, right - joint),
        "e": down(left, middle + joint, bottom - joint),
        "f": down(left, top + joint, middle - joint),
        "g": across(middle, left + joint, right - joint),
    }


def readout_width(height, unit_width, count=SLOTS):
    """Width of the digits, their slant, the glow margin and the unit label at this digit height."""
    digits = count * WIDTH + (count - 1) * GAP
    return height * (2 * PAD + digits + SLANT + UNIT_SPACE) + unit_width


def fit_height(width, height, unit_width_per_height, count=SLOTS):
    """Largest digit height that fits the area, given the unit label's width per unit of digit height."""
    by_height = height / (1 + 2 * PAD)
    by_width = width / readout_width(1, unit_width_per_height, count)
    return max(0.0, min(by_height, by_width))


def bar_weights(hold_minutes, stages):
    """Size each hold's bar segment by its length when the recipe's holds are known, otherwise equally."""
    if stages < 1:
        return ()
    if len(hold_minutes) == stages and all(minutes > 0 for minutes in hold_minutes):
        return tuple(hold_minutes)
    return (1,) * stages
