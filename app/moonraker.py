"""Read the oven through Moonraker and submit explicit job requests."""

import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from http.client import HTTPException
from pathlib import PurePosixPath
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from oven_state import (MANUAL_FILE, Dashboard, Detail, HoldProgress, ManualLimits, Profile, Reading, Sensor,
                        manual_profile)

POLL_INTERVAL = 1
STALE_AFTER = 3
ACTIVE_JOBS = ("printing", "paused")
IDLE_JOBS = ("standby", "complete", "cancelled")
PHASES = {"heating": "Heating", "holding": "Holding", "cooling": "Cooling"}
STATUS_FIELDS = ["phase", "stage", "stages", "hold_seconds", "hold_started_at"]
MANUAL_OBJECT = "gcode_macro OVEN_MANUAL_HEAT"
MANUAL_FIELDS = ["min_target", "max_target", "max_seconds", "target", "seconds"]
DETAIL_KINDS = ("heater_generic", "gcode_button", "heater_fan", "fan_generic", "temperature_fan",
                "temperature_sensor")
TEMPERATURE_KINDS = ("heater_generic", "temperature_sensor", "temperature_fan", "extruder", "heater_bed")
HEATER_KINDS = ("heater_generic", "extruder", "heater_bed")
LIST_EVERY = 60  # Seconds between checks for sensors added to Klipper.
REQUEST_ERRORS = (OSError, ValueError, HTTPException)


def mapping(value):
    return value if isinstance(value, dict) else {}


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


@dataclass(frozen=True)
class Settings:
    url: str
    chamber_object: str
    status_object: str
    profiles: tuple[Profile, ...]
    temperature_label: str = "Chamber temperature"

    @classmethod
    def load(cls, path):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Expected a Moonraker settings object.")
        url = data.get("url", "http://127.0.0.1:7125")
        if not isinstance(url, str):
            raise ValueError("Moonraker URL must be a string.")
        parsed = urlsplit(url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
                or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            raise ValueError("Use a Moonraker base URL such as http://127.0.0.1:7125.")
        chamber = data.get("chamber_object")
        if not isinstance(chamber, str) or not chamber.strip():
            raise ValueError("Set chamber_object to the exact name from /printer/objects/list.")
        temperature_label = data.get("temperature_label", "Chamber temperature")
        if not isinstance(temperature_label, str) or not temperature_label.strip():
            raise ValueError("temperature_label must be a nonempty string.")
        status = data.get("status_object", "gcode_macro OVEN_STATUS")
        if not isinstance(status, str) or not status.startswith("gcode_macro ") or not status[12:].strip():
            raise ValueError("status_object must name a Klipper gcode_macro.")
        entries = data.get("profiles", [])
        if not isinstance(entries, list):
            raise ValueError("profiles must be a list.")
        profiles = []
        seen = set()
        for row in entries:
            entry = mapping(row)
            name, filename = entry.get("name"), entry.get("filename")
            kind = entry.get("kind", "G-code recipe")
            if not all(isinstance(value, str) and value.strip() for value in (name, filename, kind)):
                raise ValueError("Each profile needs a name and a filename.")
            file_path = PurePosixPath(filename)
            if (file_path.is_absolute() or ".." in file_path.parts or "\\" in filename
                    or file_path.suffix.lower() != ".gcode"):
                raise ValueError("Profile filenames must be relative paths under Moonraker's G-code folder.")
            filename = file_path.as_posix()
            if filename in seen:
                raise ValueError(f"Duplicate Moonraker profile filename {filename!r}.")
            profiles.append(Profile(name.strip(), kind.strip(), filename=filename))
            seen.add(filename)
        return cls(url.rstrip("/"), chamber.strip(), status.strip(), tuple(profiles), temperature_label.strip())


class Unavailable(Exception):
    def __init__(self, phase, detail, fault=""):
        super().__init__(detail)
        self.phase = phase
        self.fault = fault


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


class MoonrakerClient:
    def __init__(self, settings):
        self.settings = settings
        self.api_key = os.environ.get("MOONRAKER_API_KEY")
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.sensor_names = ()
        self.listed_at = 0

    def request(self, path, body=None, *, method=None, timeout=2):
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body).encode("utf-8")
        request = Request(self.settings.url + path, data=payload, headers=headers, method=method)
        with self.opener.open(request, timeout=timeout) as response:
            document = mapping(json.load(response))
        if "result" not in document:
            raise ValueError("Missing Moonraker result.")
        return document["result"]

    def read(self):
        try:
            return self.read_status()
        except Unavailable as error:
            if error.phase == "Fault":
                error.fault = self.fault_message()
            raise

    def fault_message(self):
        try:
            message = mapping(self.request("/printer/info")).get("state_message")
        except REQUEST_ERRORS:
            return ""
        return message.strip() if isinstance(message, str) else ""

    def list_sensors(self):
        """Learn which temperatures Klipper has. A failed check keeps the last list.

        Klipper has none to list while it starts, so an empty list is checked again on the next poll.
        """
        now = monotonic()
        if self.sensor_names and now - self.listed_at < LIST_EVERY:
            return
        self.listed_at = now
        try:
            names = mapping(self.request("/printer/objects/list")).get("objects")
        except REQUEST_ERRORS:
            return
        if isinstance(names, list):
            self.sensor_names = tuple(name for name in names if isinstance(name, str) and is_temperature(name))

    def read_status(self):
        self.list_sensors()
        objects = {
            "webhooks": ["state"],
            "print_stats": ["state", "filename", "total_duration", "message"],
            self.settings.chamber_object: ["temperature", "target"],
            self.settings.status_object: STATUS_FIELDS,
            MANUAL_OBJECT: MANUAL_FIELDS,
        }
        for name in self.sensor_names:
            objects.setdefault(name, ["temperature"])
        try:
            result = self.request("/printer/objects/query", {"objects": objects})
        except HTTPError as error:
            if error.code in {401, 403}:
                raise Unavailable("Access denied", "Check Moonraker authentication.") from error
            info = mapping(self.request("/server/info"))
            check_klipper_state(info.get("klippy_state"))
            raise
        status = mapping(mapping(result).get("status"))
        check_klipper_state(mapping(status.get("webhooks")).get("state"))
        return status

    def start(self, filename):
        self.check_idle()
        self.command("/printer/print/start?" + urlencode({"filename": filename}))

    def heat(self, target, minutes, sensor=""):
        """Start manual heat. With a sensor, the hold timer waits for that sensor instead of the heater's."""
        status = self.check_idle()
        script = f"OVEN_MANUAL_HEAT TARGET={int(target)} SECONDS={int(minutes) * 60}"
        if sensor and sensor != self.settings.chamber_object:
            if '"' in sensor or number(mapping(status.get(sensor)).get("temperature")) is None:
                raise Unavailable("Waiting", "Hold sensor missing. Check Preferences.")
            script += f' SENSOR="{sensor}"'
        self.command("/printer/gcode/script", {"script": script})

    def resume(self):
        status = self.read()
        if mapping(status.get("print_stats")).get("state") != "paused":
            raise Unavailable("Waiting", "The run is no longer paused.")
        self.command("/printer/print/resume")

    def check_idle(self):
        status = self.read()
        state = mapping(status.get("print_stats")).get("state")
        chamber = mapping(status.get(self.settings.chamber_object))
        target = number(chamber.get("target"))
        if (state not in IDLE_JOBS
                or number(chamber.get("temperature")) is None or (target is not None and target > 0)):
            raise Unavailable("Waiting", "Oven state changed before Start. Check the current status.")
        return status

    def stop(self):
        """End any run and turn the oven heater off, even if the run could not be cancelled."""
        try:
            self.command("/printer/print/cancel")
        finally:
            # Klipper's own CANCEL_PRINT leaves heaters on. TURN_OFF_HEATERS would also clear any
            # other heater that the oven's cancel macro had just set, such as one that runs a fan.
            words = self.settings.chamber_object.split()
            if words[0] in HEATER_KINDS:
                self.command("/printer/gcode/script",
                             {"script": f"SET_HEATER_TEMPERATURE HEATER={words[-1]} TARGET=0"})

    def recover(self, how):
        if how == "restart":
            self.command("/printer/firmware_restart")
            return
        status = self.read()
        if mapping(status.get("print_stats")).get("state") != "error":
            raise Unavailable("Waiting", "The fault has already cleared.")
        # Clearing the error must never leave a heater on.
        self.command("/printer/gcode/script", {"script": "TURN_OFF_HEATERS\nSDCARD_RESET_FILE"})

    def power(self, action):
        """Reboot or shut down the host, or restart Klipper, unless the oven is running or heating."""
        paths = {"reboot": "/machine/reboot", "shutdown": "/machine/shutdown",
                 "klipper": "/printer/firmware_restart"}
        try:
            status = self.read()
        except Unavailable as error:
            # A controller that has faulted holds its heater off, so it may be restarted.
            if error.phase != "Fault":
                raise
        else:
            chamber = mapping(status.get(self.settings.chamber_object))
            target = number(chamber.get("target"))
            if mapping(status.get("print_stats")).get("state") in ACTIVE_JOBS or (target or 0) > 0:
                raise Unavailable("Busy", "Stop the run first.")
        self.command(paths[action])

    def details(self):
        names = mapping(self.request("/printer/objects/list")).get("objects")
        names = [name for name in names if isinstance(name, str)] if isinstance(names, list) else []
        wanted = [name for kind in DETAIL_KINDS for name in names if name.split(" ")[0] == kind]
        if not wanted:
            return []
        result = self.request("/printer/objects/query", {"objects": dict.fromkeys(wanted)})
        status = mapping(mapping(result).get("status"))
        return [describe(name, mapping(status.get(name))) for name in wanted]

    def versions(self):
        info = mapping(self.request("/printer/info"))
        server = mapping(self.request("/server/info"))
        rows = [("Klipper", info.get("software_version")), ("Moonraker", server.get("moonraker_version"))]
        return [(name, value if isinstance(value, str) and value else "Unknown") for name, value in rows]

    def command(self, path, body=None):
        try:
            result = self.request(path, body, method="POST", timeout=4)
        except HTTPError as error:
            reason = refusal(error) if error.code == 400 else ""
            if reason:
                raise Unavailable("Refused", reason) from error
            raise
        if result != "ok":
            raise ValueError("Moonraker did not acknowledge the request.")


def is_temperature(name):
    return name.split(" ")[0] in TEMPERATURE_KINDS or name.startswith("extruder")


def title_of(name):
    """A readable name for a Klipper object: "temperature_sensor salt_bath" becomes "Salt bath"."""
    kind, _, title = name.partition(" ")
    title = (title or kind).replace("_", " ").strip()
    return title[:1].upper() + title[1:]


def read_sensors(status, heater, names):
    """The heater first, then every other temperature in Klipper's order."""
    ordered = [heater, *(name for name in names if name != heater)]
    return tuple(Sensor(name, title_of(name), number(mapping(status.get(name)).get("temperature")))
                 for name in ordered)


def describe(name, status):
    """Turn one Klipper object into a line for the oven status page."""
    kind = name.partition(" ")[0]
    title = title_of(name)
    if kind == "gcode_button":
        words = {"PRESSED": "Closed", "RELEASED": "Open"} if title.lower() == "door" else {
            "PRESSED": "Pressed", "RELEASED": "Released"}
        return Detail(title, words.get(status.get("state"), "Unknown"))
    speed = number(status.get("speed"))
    running = "Unknown" if speed is None else "Off" if speed == 0 else "On" if speed == 1 else f"{speed:.0%}"
    if kind in {"heater_fan", "fan_generic"}:
        return Detail(title, running)
    temperature = number(status.get("temperature"))
    if temperature is None:
        return Detail(title, "No reading")
    text = ""
    if kind == "temperature_fan":
        text = f"Fan {running.lower()}"
    elif kind == "heater_generic":
        text = "Heater on" if (number(status.get("target")) or 0) > 0 else "Heater off"
    return Detail(title, text, temperature)


def refusal(error):
    """Return Klipper's own words for a refused command, without the macro name around them."""
    try:
        message = mapping(mapping(json.load(error)).get("error")).get("message")
    except (OSError, ValueError):
        return ""
    return plain(message) if isinstance(message, str) else ""


def plain(message):
    return re.sub(r"^Error evaluating '[^']*': (?:[\w.]+: )?", "", message.strip()).strip()


def check_klipper_state(state):
    if state == "ready":
        return
    if state in ("shutdown", "error"):
        raise Unavailable("Fault", "Klipper reported a fault. See Mainsail.")
    raise Unavailable("Waiting", "Waiting for Klipper to become ready.")


def hold_progress(job, status):
    elapsed = number(job.get("total_duration"))
    start = number(status.get("hold_started_at"))
    duration = number(status.get("hold_seconds"))
    stage, stages = status.get("stage"), status.get("stages")
    if (elapsed is None or start is None or start < 0 or elapsed < start
            or duration is None or duration <= 0
            or type(stage) is not int or type(stages) is not int or not 1 <= stage <= stages):
        return None
    return HoldProgress.at_elapsed(stage, stages, duration, elapsed - start)


def manual_limits(status):
    low, high, seconds = (number(status.get(name)) for name in ("min_target", "max_target", "max_seconds"))
    if None in (low, high, seconds) or not 0 < low <= high or seconds < 60:
        return None
    return ManualLimits(math.ceil(low), math.floor(high), int(seconds // 60))


def running_manual_profile(status):
    target, seconds = number(status.get("target")), number(status.get("seconds"))
    if not target or not seconds or target < 0 or seconds < 60:
        return None
    return manual_profile(round(target), round(seconds / 60))


class MoonrakerOven:
    """Run network calls off the GTK thread and reconcile with controller status."""

    def __init__(self, settings, enable_controls=False):
        self.settings = settings
        self.client = MoonrakerClient(settings)
        self.enable_controls = enable_controls
        self.profiles = settings.profiles
        self.selected = next(iter(self.profiles), None)
        self.profiles_by_file = {profile.filename: profile for profile in self.profiles}
        self.worker = ThreadPoolExecutor(max_workers=2, thread_name_prefix="moonraker")
        self.poll = self.pending_command = None
        self.polled_at = 0
        self.next_poll = 0
        self.command_error = ""
        self.hold_sensor = ""  # Set by the touchscreen: the sensor whose reading starts the hold timer.
        self.current = Dashboard(Reading("Connecting"), self.selected, detail="Connecting to Moonraker.")

    def close(self):
        self.worker.shutdown(wait=False, cancel_futures=True)

    def disconnected(self, phase, detail, fault=""):
        temperature = self.current.reading.temperature
        recovery = "restart" if phase == "Fault" and self.enable_controls else ""
        # Keep the last readings, marked stale, so the big number stays on the sensor it was showing.
        return Dashboard(Reading(phase, temperature), self.current.profile,
                         stale=temperature is not None, detail=detail, fault=fault, recovery=recovery,
                         sensors=self.current.sensors)

    def fresh_state(self, now):
        if self.polled_at and now - self.polled_at >= STALE_AFTER:
            if self.current.can_stop or (self.current.reading.temperature is not None and not self.current.stale):
                return self.disconnected("Disconnected", "Moonraker status unavailable.")
        return self.current

    def dashboard(self):
        if self.pending_command:
            name, future = self.pending_command
            if not future.done():
                return replace(self.fresh_state(monotonic()), detail=f"{name} requested…")
            self.pending_command = None
            self.next_poll = 0
            try:
                future.result()
            except Unavailable as error:
                self.command_error = str(error)
            except REQUEST_ERRORS:
                self.command_error = f"{name} unconfirmed. Check Mainsail."

        if self.poll and self.poll.done():
            future, self.poll = self.poll, None
            try:
                self.current = self.interpret(future.result())
                self.polled_at = monotonic()
            except Unavailable as error:
                self.current = self.disconnected(error.phase, str(error), error.fault)
            except REQUEST_ERRORS:
                self.current = self.disconnected("Disconnected", "Moonraker status unavailable.")

        now = monotonic()
        if self.poll is None and now >= self.next_poll:
            self.poll = self.worker.submit(self.client.read)
            self.next_poll = now + POLL_INTERVAL
        state = self.fresh_state(now)
        if self.command_error and not state.detail:
            return replace(state, detail=self.command_error)
        return state

    def interpret(self, status):
        chamber = mapping(status.get(self.settings.chamber_object))
        temperature = number(chamber.get("temperature"))
        target = number(chamber.get("target"))
        job = mapping(status.get("print_stats"))
        state = job.get("state")
        filename = job.get("filename")
        control = mapping(status.get(self.settings.status_object))
        active = state in ACTIVE_JOBS
        idle = state in IDLE_JOBS
        manual = mapping(status.get(MANUAL_OBJECT))
        known = self.profiles_by_file.get(filename) if isinstance(filename, str) else None
        if active and filename == MANUAL_FILE:
            known = running_manual_profile(manual) or known

        phase, detail, progress = "Waiting", "", None
        fault = recovery = ""
        if active:
            if known is not None:
                self.selected = known
            profile = known
            if profile is None and isinstance(filename, str) and filename:
                profile = Profile(filename, "G-code job", filename=filename)
            controller_phase = control.get("phase")
            phase = PHASES.get(controller_phase, "Running") if isinstance(controller_phase, str) else "Running"
            if state == "paused":
                phase = "Paused"
            elif phase == "Holding":
                progress = hold_progress(job, control)
                if progress is None:
                    detail = "Hold timing unavailable."
        else:
            profile = self.selected
            if idle:
                phase = {"standby": "Idle", "complete": "Complete", "cancelled": "Stopped"}[state]
                if target is not None and target > 0:
                    # Set from Mainsail or a macro, such as PID tuning. Normal, but it blocks Start.
                    phase = "Heater on"
                    detail = ("Set outside Khamsin. Tap Stop to turn it off." if self.enable_controls
                              else "Set outside Khamsin")
            elif state == "error":
                phase, detail = "Fault", "Klipper reported a job error. See Mainsail."
                message = job.get("message")
                fault = plain(message) if isinstance(message, str) else ""
                recovery = "clear" if self.enable_controls else ""
            else:
                detail = "Waiting for Klipper job status."

        can_stop = self.enable_controls and (active or phase == "Heater on")
        can_resume = self.enable_controls and state == "paused"
        if temperature is None:
            # Stop still works when the sensor reading is missing.
            return Dashboard(Reading("Sensor missing", self.current.reading.temperature),
                             profile, can_stop=can_stop, fault=fault, recovery=recovery,
                             stale=self.current.reading.temperature is not None,
                             detail="Check the configured chamber object.")
        ready = self.enable_controls and idle and phase != "Heater on"
        can_start = ready and profile is not None
        return Dashboard(Reading(phase, round(temperature), round(target) if target and target > 0 else None,
                                 progress), profile, can_start, can_stop, detail=detail,
                         can_resume=can_resume, fault=fault, recovery=recovery,
                         manual=manual_limits(manual) if ready else None,
                         sensors=read_sensors(status, self.settings.chamber_object, self.client.sensor_names))

    def choose(self, profile):
        if self.dashboard().can_start and profile in self.profiles:
            self.selected = profile
            self.current = replace(self.current, profile=profile)

    def start(self):
        if not self.dashboard().can_start:
            return
        if self.selected.filename == MANUAL_FILE and self.selected.holds:
            hold = self.selected.holds[0]
            self.send("Start", self.client.heat, hold.target, hold.minutes, self.hold_sensor)
        else:
            self.send("Start", self.client.start, self.selected.filename)

    def heat(self, target, minutes):
        if self.dashboard().manual:
            self.selected = manual_profile(target, minutes)
            self.current = replace(self.current, profile=self.selected)
            self.send("Start", self.client.heat, target, minutes, self.hold_sensor)

    def recover(self):
        how = self.dashboard().recovery
        if how:
            self.send("Restart" if how == "restart" else "Clear", self.client.recover, how)

    def details(self):
        return self.client.details()

    def versions(self):
        return self.client.versions()

    def power(self, action):
        if not self.enable_controls:
            raise Unavailable("Read only", "Controls are turned off.")
        self.client.power(action)

    def resume(self):
        if self.dashboard().can_resume:
            self.send("Resume", self.client.resume)

    def stop(self):
        if self.dashboard().can_stop:
            self.send("Stop", self.client.stop)

    def send(self, name, command, *args):
        self.poll = None  # Discard any snapshot that precedes the command.
        self.current = replace(self.current, can_start=False, can_stop=False, can_resume=False, manual=None)
        self.command_error = ""
        self.pending_command = (name, self.worker.submit(command, *args))
