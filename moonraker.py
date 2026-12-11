"""Read the oven through Moonraker and submit explicit job requests."""

import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from http.client import HTTPException
from pathlib import PurePosixPath
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from oven_state import Dashboard, HoldProgress, Profile, Reading

POLL_INTERVAL = 1
STALE_AFTER = 3
ACTIVE_JOBS = ("printing", "paused")
IDLE_JOBS = ("standby", "complete", "cancelled")
PHASES = {"heating": "Heating", "holding": "Holding", "cooling": "Cooling"}
STATUS_FIELDS = ["phase", "stage", "stages", "hold_seconds", "hold_started_at"]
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
    def __init__(self, phase, detail):
        super().__init__(detail)
        self.phase = phase


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


class MoonrakerClient:
    def __init__(self, settings):
        self.settings = settings
        self.api_key = os.environ.get("MOONRAKER_API_KEY")
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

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
        objects = {
            "webhooks": ["state"],
            "print_stats": ["state", "filename", "total_duration"],
            self.settings.chamber_object: ["temperature", "target"],
            self.settings.status_object: STATUS_FIELDS,
        }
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
        status = self.read()
        state = mapping(status.get("print_stats")).get("state")
        chamber = mapping(status.get(self.settings.chamber_object))
        target = number(chamber.get("target"))
        if (state not in IDLE_JOBS
                or number(chamber.get("temperature")) is None or (target is not None and target > 0)):
            raise Unavailable("Waiting", "Oven state changed before Start. Check the current status.")
        path = "/printer/print/start?" + urlencode({"filename": filename})
        self.command(path)

    def stop(self):
        self.command("/printer/print/cancel")

    def command(self, path):
        if self.request(path, method="POST", timeout=4) != "ok":
            raise ValueError("Moonraker did not acknowledge the request.")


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
        self.current = Dashboard(Reading("Connecting"), self.selected, detail="Connecting to Moonraker.")

    def close(self):
        self.worker.shutdown(wait=False, cancel_futures=True)

    def disconnected(self, phase, detail):
        temperature = self.current.reading.temperature
        return Dashboard(Reading(phase, temperature), self.current.profile,
                         stale=temperature is not None, detail=detail)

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
                self.current = self.disconnected(error.phase, str(error))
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
        known = self.profiles_by_file.get(filename) if isinstance(filename, str) else None

        phase, detail, progress = "Waiting", "", None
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
                    phase, detail = "Target active", "Clear the heater target in Mainsail."
            elif state == "error":
                phase, detail = "Fault", "Klipper reported a job error. See Mainsail."
            else:
                detail = "Waiting for Klipper job status."

        can_stop = self.enable_controls and active
        if temperature is None:
            # An active job can still be cancelled when the sensor reading is missing.
            return Dashboard(Reading("Sensor missing", self.current.reading.temperature),
                             profile, can_stop=can_stop, stale=self.current.reading.temperature is not None,
                             detail="Check the configured chamber object.")
        can_start = (self.enable_controls and idle and phase != "Target active" and profile is not None)
        return Dashboard(Reading(phase, round(temperature), round(target) if target and target > 0 else None,
                                 progress), profile, can_start, can_stop, detail=detail)

    def choose(self, profile):
        if self.dashboard().can_start and profile in self.profiles:
            self.selected = profile
            self.current = replace(self.current, profile=profile)

    def start(self):
        if self.dashboard().can_start:
            self.send("Start", self.client.start, self.selected.filename)

    def stop(self):
        if self.dashboard().can_stop:
            self.send("Stop", self.client.stop)

    def send(self, name, command, *args):
        self.poll = None  # Discard any snapshot that precedes the command.
        self.current = replace(self.current, can_start=False, can_stop=False)
        self.command_error = ""
        self.pending_command = (name, self.worker.submit(command, *args))
