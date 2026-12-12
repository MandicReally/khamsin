"""Keypad entry for a manual target and hold time."""

from math import ceil, floor

from oven_state import degrees, duration

PRESETS = (30, 60, 240, 480)


class ManualEntry:
    def __init__(self, limits, unit="C"):
        self.limits = limits
        self.unit = unit
        low, high = limits.min_target, limits.max_target
        self.low = low if unit == "C" else ceil(low * 9 / 5 + 32)
        self.high = high if unit == "C" else floor(high * 9 / 5 + 32)
        self.temperature = ""
        self.hold = "30"
        self.field = "temperature"
        self.fresh = True

    def select(self, field):
        self.field = field
        self.fresh = True

    def press(self, key):
        """Type one key. The first digit after selecting a field replaces its value."""
        digits = getattr(self, self.field)
        if key == "clear":
            digits = ""
        elif key == "back":
            digits = digits[:-1]
        else:
            digits = key if self.fresh else digits + key
            digits = digits.lstrip("0")
            if len(digits) > (3 if self.field == "temperature" else 4):
                return
        self.fresh = False
        setattr(self, self.field, digits)

    def preset(self, minutes):
        self.hold = f"{minutes // 60}{minutes % 60:02d}".lstrip("0")
        self.select("hold")

    @property
    def target(self):
        """The target in whole degrees C, which is what the controller uses."""
        typed = int(self.temperature or 0)
        return typed if self.unit == "C" else round((typed - 32) * 5 / 9)

    @property
    def minutes(self):
        value = int(self.hold or 0)
        return value // 100 * 60 + value % 100

    def temperature_text(self):
        return f"{self.temperature or '—'} °{self.unit}"

    def hold_text(self):
        value = int(self.hold or 0)
        return f"{value // 100}h {value % 100:02d}m"

    def problem(self):
        if not self.temperature:
            return "Enter a temperature"
        if not self.low <= int(self.temperature) <= self.high:
            return f"Enter {self.low} to {self.high} °{self.unit}"
        if not 1 <= self.minutes <= self.limits.max_minutes:
            return f"Enter a hold from 1m to {duration(self.limits.max_minutes)}"
        return ""

    def action_text(self):
        return self.problem() or f"Heat to {degrees(self.target, self.unit)}, hold {duration(self.minutes)}, then turn off"
