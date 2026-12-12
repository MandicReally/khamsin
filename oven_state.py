"""Status shared by the GTK view, simulator, and Moonraker client."""

from dataclasses import dataclass
from math import ceil


def clock_time(moment):
    """Format a local time as 12-hour clock text, independent of the system locale."""
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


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
    manual: ManualLimits | None = None  # Set only while manual heat can start.
