"""Connect Khamsin to the local Klipper oven and set up manual heat. Run by install.sh."""

import argparse
import json
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP / "app"))

from moonraker import ACTIVE_JOBS, MANUAL_OBJECT, REQUEST_ERRORS, MoonrakerClient, Settings, mapping

STATUS_OBJECT = "gcode_macro OVEN_STATUS"
HEATERS = ("heater_generic ", "extruder", "heater_bed")
DEFAULT_LIMIT = 230
MARGIN = 10  # Matches variable_margin in oven-manual-heat.cfg.
INCLUDE = "[include khamsin.cfg]"
RESTART_WAIT = 60


class SetupError(Exception):
    pass


def ask(question, default=""):
    try:
        answer = input(f"{question} [{default}]: " if default else f"{question}: ").strip()
    except EOFError:
        raise SetupError("Run this in a terminal, so it can ask questions.") from None
    return answer or default


def agreed(question):
    return ask(f"{question} (y/n)", "y").lower() in {"y", "yes"}


def choose_heater(objects, ask=ask):
    heaters = [name for name in objects if name.startswith("heater_generic ")]
    if not heaters:
        raise SetupError("Klipper has no [heater_generic] heater. Set up the oven heater first.")
    if len(heaters) == 1:
        return heaters[0]
    print("Which heater heats the oven chamber?")
    for index, name in enumerate(heaters, start=1):
        print(f"  {index}. {name.removeprefix('heater_generic ')}")
    while True:
        answer = ask("Number")
        if answer.isdigit() and 1 <= int(answer) <= len(heaters):
            return heaters[int(answer) - 1]


def choose_limit(shutdown, ask=ask):
    """Ask for the highest manual target, which must leave room below Klipper's shutdown temperature."""
    highest = int(shutdown - MARGIN)
    print(f"Klipper shuts down if the chamber passes {shutdown:g} C.")
    while True:
        answer = ask("Highest temperature manual heat may use, in C", str(min(DEFAULT_LIMIT, highest)))
        if answer.isdigit() and 30 < int(answer) <= highest:
            return int(answer)
        print(f"Enter a number from 31 to {highest}.")


def macro_config(heater, limit, include_status):
    includes = ["[include khamsin/oven-status.cfg]"] if include_status else []
    return "\n".join([
        "# Khamsin settings for this oven. Updates never change this file.",
        *includes,
        "[include khamsin/oven-manual-heat.cfg]",
        "",
        "[gcode_macro OVEN_MANUAL_HEAT]",
        f'variable_heater: "{heater.removeprefix("heater_generic ")}"',
        f"variable_max_target: {limit}",
        "",
    ])


def link(source, target):
    if target.is_symlink() and target.resolve() == source.resolve():
        return
    if target.is_symlink() or target.exists():
        raise SetupError(f"{target} already exists. Move it, then run this again.")
    target.symlink_to(source)


class Setup:
    def __init__(self, url, data, app=APP):
        self.client = MoonrakerClient(Settings(url.rstrip("/"), "", STATUS_OBJECT, ()))
        self.url = url.rstrip("/")
        self.config = data / "config"
        self.gcodes = data / "gcodes"
        self.app = app

    def request(self, path, body=None):
        try:
            return self.client.request(path, body, timeout=10)
        except HTTPError as error:
            if error.code in {401, 403}:
                raise SetupError("Moonraker refused access. Set MOONRAKER_API_KEY, then run this again.") from None
            raise SetupError(f"Moonraker could not answer {path}. Check that Klipper is running without errors.") from None
        except REQUEST_ERRORS:
            raise SetupError(f"No answer from Moonraker at {self.url}.") from None

    def query(self, objects):
        return mapping(mapping(self.request("/printer/objects/query", {"objects": objects})).get("status"))

    def run(self):
        if not (self.config / "printer.cfg").is_file():
            raise SetupError(f"No printer.cfg in {self.config}. Use --data to name Moonraker's data folder.")
        self.objects = mapping(self.request("/printer/objects/list")).get("objects", [])
        self.check_idle()
        heater = self.connect()
        self.set_up_manual_heat(heater)

    def check_idle(self):
        names = ["print_stats", *(name for name in self.objects if name.startswith(HEATERS))]
        status = self.query({name: None for name in names})
        if mapping(status.get("print_stats")).get("state") in ACTIVE_JOBS:
            raise SetupError("A job is running. Wait for it to finish, then run this again.")
        if any(mapping(status.get(name)).get("target") for name in names):
            raise SetupError("A heater is on. Turn it off, then run this again.")

    def connect(self):
        target = self.app / "moonraker.local.json"
        if target.exists():
            chosen = Settings.load(target).chamber_object
            print(f"Keeping your settings in {target.name} ({chosen}).")
            return chosen
        heater = choose_heater(self.objects)
        settings = {"url": self.url, "chamber_object": heater, "temperature_label": "Chamber",
                    "status_object": STATUS_OBJECT, "profiles": []}
        target.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        print(f"Found the oven heater: {heater.removeprefix('heater_generic ')}")
        return heater

    def set_up_manual_heat(self, heater):
        if MANUAL_OBJECT in self.objects:
            print("Manual heat is already set up.")
            return
        if not heater.startswith("heater_generic "):
            print("Skipped manual heat, because this setup reads a sensor and not a heater.")
            return
        missing = [name for name in ("virtual_sdcard", "pause_resume") if name not in self.objects]
        if missing:
            print("Skipped manual heat. Add " + " and ".join(f"[{name}]" for name in missing)
                  + " to printer.cfg, then run this again.")
            return
        print("\nManual heat lets you enter a temperature and time on the touchscreen.")
        print("It needs one line in printer.cfg and a Klipper restart. A backup is made first.")
        if not agreed("Set up manual heat?"):
            return
        mine = self.config / "khamsin.cfg"
        if mine.exists():
            print("Keeping your limits in khamsin.cfg.")
        else:
            settings = mapping(mapping(self.query({"configfile": ["settings"]}).get("configfile")).get("settings"))
            shutdown = mapping(settings.get(heater.lower())).get("max_temp")
            if not isinstance(shutdown, (int, float)):
                raise SetupError(f"Klipper did not report max_temp for {heater}.")
            limit = choose_limit(shutdown)
            mine.write_text(macro_config(heater, limit, STATUS_OBJECT not in self.objects), encoding="utf-8")
        link(self.app / "klipper", self.config / "khamsin")
        link(self.app / "klipper" / "oven-manual-heat.gcode", self.gcodes / "oven-manual-heat.gcode")
        self.include()

    def include(self):
        """Add one line to printer.cfg, and put the original back if Klipper cannot start with it."""
        printer = self.config / "printer.cfg"
        original = printer.read_bytes()
        if re.search(rb"^\[include khamsin\.cfg\]", original, re.MULTILINE):
            backup = None
        else:
            backup = printer.with_name(f"printer-before-khamsin-{datetime.now():%Y%m%d-%H%M%S}.cfg")
            shutil.copy2(printer, backup)
            printer.write_bytes(INCLUDE.encode() + b"\n" + original)
            print(f"Added {INCLUDE} to printer.cfg. The original is saved as {backup.name}.")
        self.check_idle()
        problem = self.restart()
        if not problem:
            print("Klipper restarted. Manual heat is ready.")
            return
        if backup is None:
            raise SetupError(f"Klipper did not start:\n{problem}")
        printer.write_bytes(original)
        again = self.restart()
        raise SetupError(f"Klipper did not start with manual heat, so printer.cfg was put back.\n{problem}"
                         + (f"\nKlipper still reports:\n{again}" if again else ""))

    def restart(self):
        """Restart Klipper. Return its error message, or an empty string once it is ready."""
        print("Restarting Klipper...")
        self.request("/printer/restart", {})
        deadline = time.monotonic() + RESTART_WAIT
        while time.monotonic() < deadline:
            time.sleep(3)
            try:
                info = mapping(self.client.request("/printer/info"))
            except REQUEST_ERRORS:
                continue
            if info.get("state") == "ready":
                return ""
            if info.get("state") in {"error", "shutdown"}:
                return str(info.get("state_message", "")).strip() or "Klipper reported an error."
        return f"Klipper was not ready after {RESTART_WAIT} seconds."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path.home() / "printer_data")
    parser.add_argument("--url", default="http://127.0.0.1:7125")
    options = parser.parse_args()
    try:
        Setup(options.url, options.data.expanduser()).run()
    except (SetupError, OSError, ValueError) as error:
        print(f"\n{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
