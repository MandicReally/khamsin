"""Accelerated oven states for the touchscreen prototype."""

from time import monotonic

from oven_state import Dashboard, Detail, Hold, HoldProgress, ManualLimits, Profile, Reading, Sensor, manual_profile

PROFILES = (
    Profile("PPA-CF", "Drying", (Hold(120, 600),)),
    Profile("ASA", "Drying", (Hold(80, 240),)),
    Profile("PPS-CF", "Annealing", (Hold(150, 60), Hold(200, 360))),
)

MANUAL_LIMITS = ManualLimits(30, 230, 24 * 60)

SCENES = (
    ("idle", "Idle"),
    ("heating", "Heating"),
    ("hold", "Drying hold"),
    ("paused", "Door pause"),
    ("anneal", "Annealing hold"),
    ("cooling", "Cooling"),
    ("complete", "Complete"),
    ("fault", "Fault"),
    ("disconnected", "Disconnected"),
)

WARMUP = 8
HOLD = 40
HOLD_END = 1
COOLDOWN = 12
AMBIENT = 23
BOX = 34  # The electronics box runs a little warm.


def sensors(temperature):
    """The oven heater, a probe in the load that trails the air, and the electronics box."""
    probe = None if temperature is None else round(AMBIENT + (temperature - AMBIENT) * 0.9)
    return (Sensor("heater_generic chamber", "Chamber", temperature),
            Sensor("temperature_sensor part_probe", "Part probe", probe),
            Sensor("temperature_sensor electronics_box", "Electronics box", BOX))


class OvenSimulation:
    profiles = PROFILES
    hold_sensor = ""  # Accepted for the touchscreen's sake. The simulation always times from the chamber.

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.profile = PROFILES[0]
        self.started_at = None
        self.stopped_at = None
        self.paused_at = None
        self.initial_temperature = AMBIENT
        self.stop_temperature = AMBIENT
        self.last_reading = None
        self.fault_temperature = None

    def reading(self):
        if self.last_reading is not None:
            return self.last_reading
        if self.fault_temperature is not None:
            return Reading("Fault", self.fault_temperature)
        if self.stopped_at is not None:
            elapsed = self.clock() - self.stopped_at
            if elapsed >= COOLDOWN:
                return Reading("Stopped", AMBIENT)
            return Reading("Cooling", self.cooling_temperature(self.stop_temperature, elapsed))
        if self.started_at is None:
            return Reading("Idle", AMBIENT)
        if self.paused_at is not None:
            return Reading("Paused", self.run_reading(self.paused_at - self.started_at).temperature)
        return self.run_reading(self.clock() - self.started_at)

    def run_reading(self, elapsed):
        previous_target = self.initial_temperature
        for stage, hold in enumerate(self.profile.holds, start=1):
            if elapsed < WARMUP:
                temperature = round(previous_target + (hold.target - previous_target) * elapsed / WARMUP)
                phase = "Cooling" if previous_target > hold.target else "Heating"
                return Reading(phase, temperature, hold.target)
            elapsed -= WARMUP
            if elapsed < HOLD + HOLD_END:
                seconds = hold.minutes * 60
                progress = HoldProgress.at_elapsed(
                    stage, len(self.profile.holds), seconds, elapsed * seconds / HOLD
                )
                return Reading("Holding", hold.target, hold.target, progress)
            elapsed -= HOLD + HOLD_END
            previous_target = hold.target
        if elapsed < COOLDOWN:
            return Reading("Cooling", self.cooling_temperature(previous_target, elapsed))
        return Reading("Complete", AMBIENT)

    def dashboard(self):
        reading = self.reading()
        if self.last_reading is not None:
            return Dashboard(Reading("Disconnected", reading.temperature), self.profile, stale=True,
                             detail="Showing the last chamber reading.", sensors=sensors(reading.temperature))
        detail = {
            "Cooling": "Heater target cleared." if reading.target is None else "Cooling to target.",
            "Fault": "Chamber not heating at expected rate",
        }.get(reading.phase, "")
        can_start = self.can_start(reading)
        fault = "Chamber not heating at expected rate" if reading.phase == "Fault" else ""
        return Dashboard(reading, self.profile, can_start, self.can_stop(reading), detail=detail,
                         can_resume=self.can_resume(), fault=fault, recovery="restart" if fault else "",
                         manual=MANUAL_LIMITS if can_start else None, sensors=sensors(reading.temperature))

    @staticmethod
    def cooling_temperature(temperature, elapsed):
        return round(temperature + (AMBIENT - temperature) * elapsed / COOLDOWN)

    def can_start(self, reading):
        # A stopped run leaves a warm chamber, which must not block the next run.
        stopped = reading.phase == "Cooling" and self.stopped_at is not None
        return self.last_reading is None and (stopped or reading.phase in {"Idle", "Complete", "Stopped"})

    def can_stop(self, reading):
        return (
            self.last_reading is None
            and self.stopped_at is None
            and reading.phase in {"Heating", "Holding", "Cooling", "Paused"}
        )

    def can_resume(self):
        return self.paused_at is not None and self.last_reading is None

    def resume(self):
        if self.can_resume():
            self.started_at += self.clock() - self.paused_at
            self.paused_at = None

    def choose(self, profile):
        reading = self.reading()
        if self.can_start(reading):
            self.profile = profile
            self.started_at = None
            if reading.phase != "Cooling":
                self.stopped_at = None

    def start(self):
        reading = self.reading()
        if self.can_start(reading):
            self.initial_temperature = reading.temperature
            self.started_at = self.clock()
            self.stopped_at = None

    def heat(self, target, minutes):
        if self.can_start(self.reading()):
            self.choose(manual_profile(target, minutes))
            self.start()

    def stop(self):
        reading = self.reading()
        if self.can_stop(reading):
            self.stop_temperature = reading.temperature
            self.stopped_at = self.clock()
            self.started_at = None
            self.paused_at = None

    def recover(self):
        self.load_scene("idle")

    def details(self):
        reading = self.reading()
        return [Detail("Chamber", "Heater on" if reading.target else "Heater off", reading.temperature),
                Detail("Door", "Open" if reading.phase == "Paused" else "Closed"),
                Detail("Convection fan", "On" if reading.target or reading.temperature >= 50 else "Off"),
                Detail("Part probe", "", sensors(reading.temperature)[1].temperature),
                Detail("Electronics box", "Fan off", BOX)]

    def versions(self):
        return [("Klipper", "Simulated"), ("Moonraker", "Simulated")]

    def reconnect(self):
        self.last_reading = None

    def load_scene(self, scene):
        self.last_reading = None
        self.fault_temperature = None
        self.started_at = None
        self.stopped_at = None
        self.paused_at = None
        self.initial_temperature = AMBIENT
        self.profile = PROFILES[2] if scene == "anneal" else PROFILES[0]
        stage_length = WARMUP + HOLD + HOLD_END
        offsets = {
            "heating": WARMUP / 2,
            "hold": WARMUP + HOLD / 5,
            "paused": WARMUP + HOLD / 5,
            "anneal": stage_length + WARMUP + HOLD / 2,
            "cooling": stage_length + COOLDOWN / 3,
            "complete": stage_length + COOLDOWN,
            "disconnected": WARMUP + HOLD / 5,
        }
        if scene in offsets:
            self.started_at = self.clock() - offsets[scene]
        if scene == "paused":
            self.paused_at = self.clock()
        if scene == "fault":
            self.fault_temperature = 108
        if scene == "disconnected":
            self.last_reading = self.reading()
