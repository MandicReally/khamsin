"""Status shared by the GTK view, simulator, and Moonraker client."""

from dataclasses import dataclass
from math import ceil


def clock_time(moment, style="12-hour"):
    """Format a local time, independent of the system locale."""
    if style == "24-hour":
        return f"{moment.hour}:{moment.minute:02d}"
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


def in_unit(celsius, unit):
    return celsius if unit == "C" else round(celsius * 9 / 5 + 32)


def degrees(celsius, unit="C"):
    return f"{in_unit(celsius, unit)} °{unit}"


def duration(minutes):
    hours, minutes = divmod(minutes, 60)
    if not hours:
        return f"{minutes}m"
    return f"{hours}h {minutes:02d}m" if minutes else f"{hours}h"


@dataclass(frozen=True)
class Hold:
    target: int
    minutes: int


@dataclass(frozen=True)
class Profile:
    name: str
    kind: str
    holds: tuple[Hold, ...] = ()
    filename: str | None = None


@dataclass(frozen=True)
class ManualLimits:
    min_target: int
    max_target: int
    max_minutes: int


MANUAL_FILE = "oven-manual-heat.gcode"


def manual_profile(target, minutes):
    return Profile("Manual heat", "", (Hold(target, minutes),), MANUAL_FILE)


@dataclass(frozen=True)
class Detail:
    """One line on the oven status page. Temperatures stay in C until they are shown."""

    name: str
    text: str = ""
    temperature: float | None = None


@dataclass(frozen=True)
class Sensor:
    """One temperature Klipper reports, named by its Klipper object, such as "temperature_sensor salt"."""

    key: str
    name: str
    temperature: float | None = None


@dataclass(frozen=True)
class HoldProgress:
    stage: int
    stages: int
    fraction: float
    seconds_left: int

    @classmethod
    def at_elapsed(cls, stage, stages, duration, elapsed):
        elapsed = min(duration, max(0, elapsed))
        return cls(stage, stages, elapsed / duration, ceil(duration - elapsed))


@dataclass(frozen=True)
class Reading:
    phase: str
    temperature: int | None = None
    target: int | None = None
    hold: HoldProgress | None = None


@dataclass(frozen=True)
class Dashboard:
    reading: Reading
    profile: Profile | None = None
    can_start: bool = False
    can_stop: bool = False
    stale: bool = False
    detail: str = ""
    can_resume: bool = False
    fault: str = ""  # The controller's full explanation.
    recovery: str = ""  # "restart" or "clear" when the touchscreen can recover from the fault.
    manual: ManualLimits | None = None  # Set only while manual heat can start.
    sensors: tuple[Sensor, ...] = ()  # Every temperature, the oven heater first.
