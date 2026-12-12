"""Keypad entry for a manual target and hold time."""

from oven_state import duration

PRESETS = (30, 60, 240, 480)


class ManualEntry:
    def __init__(self, limits):
        self.limits = limits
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
        return int(self.temperature or 0)

    @property
    def minutes(self):
        value = int(self.hold or 0)
        return value // 100 * 60 + value % 100

    def temperature_text(self):
        return f"{self.temperature or '—'} °C"

    def hold_text(self):
        value = int(self.hold or 0)
        return f"{value // 100}h {value % 100:02d}m"

    def problem(self):
        if not self.temperature:
            return "Enter a temperature"
        if not self.limits.min_target <= self.target <= self.limits.max_target:
            return f"Enter {self.limits.min_target} to {self.limits.max_target} °C"
        if not 1 <= self.minutes <= self.limits.max_minutes:
            return f"Enter a hold from 1m to {duration(self.limits.max_minutes)}"
        return ""

    def action_text(self):
        return self.problem() or f"Heat to {self.target} °C, hold {duration(self.minutes)}, then turn off"
