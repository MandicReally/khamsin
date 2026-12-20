"""Touchscreen choices saved on the device."""

import json
import os
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from appearance import COLORS, STYLES
from manual_entry import PRESETS

CHOICES = {
    "rotation": (None, "normal", "right", "inverted", "left"),
    "dim_minutes": (0, 5, 10, 30),
    "style": tuple(STYLES),
    "temperature_color": tuple(COLORS),
    "accent_color": tuple(COLORS),
    "readout": ("Segments", "Text"),
    "unit": ("C", "F"),
    "clock": ("12-hour", "24-hour"),
    "lock_minutes": (0, 1, 5, 15),
    "finish_alert": (True, False),
    "cool_alert": (0, 40, 50, 60),
    "hold_from_main": (False, True),
}
MOST_TOP_SENSORS = 4


@dataclass(frozen=True)
class Preferences:
    rotation: str | None = None  # An xrandr rotation, or None to leave the display as the system set it.
    brightness: int | None = None  # Percent, or None to leave it alone.
    dim_minutes: int = 10
    style: str = "Digital"
    temperature_color: str = "Amber"
    accent_color: str = "Amber"
    readout: str = "Segments"
    unit: str = "C"
    clock: str = "12-hour"
    lock_minutes: int = 0  # Lock after this long without a touch, or 0 for never.
    hold_presets: tuple[int, ...] = PRESETS  # Minutes.
    finish_alert: bool = True
    cool_alert: int = 0  # Degrees C, or 0 for off.
    main_sensor: str = ""  # Klipper object for the big number, or "" for the oven heater.
    top_sensors: tuple[str, ...] = ()  # Klipper objects shown in the top bar.
    hold_from_main: bool = False  # Start manual heat's hold timer from the big number's sensor.

    @property
    def hold_sensor(self):
        """The sensor chosen to start the hold timer, even while it is missing, or "" for the heater's."""
        return self.main_sensor if self.hold_from_main else ""


def valid(name, value):
    if name == "brightness":
        return value is None or (type(value) is int and 10 <= value <= 100)
    if name == "hold_presets":
        return (type(value) in (list, tuple) and len(value) == len(PRESETS)
                and all(type(minutes) is int and 1 <= minutes < 100 * 60 for minutes in value))
    if name == "main_sensor":
        return sensor_name(value)
    if name == "top_sensors":
        return (type(value) in (list, tuple) and len(value) <= MOST_TOP_SENSORS
                and all(sensor_name(sensor) for sensor in value) and len(set(value)) == len(value))
    return any(value == choice and type(value) is type(choice) for choice in CHOICES[name])


def sensor_name(value):
    return type(value) is str and len(value) <= 100 and '"' not in value


def path():
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "khamsin" / "settings.json"


def load():
    """Read saved choices, falling back to the default for anything missing or invalid."""
    try:
        saved = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Preferences()
    if not isinstance(saved, dict):
        return Preferences()
    names = [field.name for field in fields(Preferences)]
    chosen = {name: saved[name] for name in names if name in saved and valid(name, saved[name])}
    if "rotation" not in saved and type(saved.get("rotate_180")) is bool:
        # Versions before portrait support saved only whether the screen was upside down.
        chosen["rotation"] = "inverted" if saved["rotate_180"] else "normal"
    for name in ("hold_presets", "top_sensors"):
        if name in chosen:
            chosen[name] = tuple(chosen[name])
    return replace(Preferences(), **chosen)


def save(preferences):
    """Replace the file in one step, so a power cut cannot leave half of it."""
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(preferences), indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)
