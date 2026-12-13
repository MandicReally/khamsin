"""Undo what configure.py and install-updates.sh changed. Run by uninstall.sh."""

import argparse
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from configure import APP, Setup, SetupError, ask, mapping

INCLUDE = re.compile(rb"^\[include khamsin\.cfg\][ \t]*(?:\r?\n|\Z)", re.MULTILINE)
DIRECT_INCLUDE = re.compile(r"^\[include khamsin/", re.MULTILINE)
MACROS = re.compile(r"^[^#\n]*\bOVEN_(?:STATUS|MANUAL_HEAT)\b", re.MULTILINE)
# The section install-updates.sh wrote: its header and the settings up to the next blank line or section.
UPDATES = re.compile(r"\n?^\[update_manager khamsin\][^\n]*\n?(?:^(?!\[)[^\n]*\S[^\n]*\n?)*", re.MULTILINE)


class Removal(Setup):
    def __init__(self, url, data, app=APP, forget=False):
        super().__init__(url, data, app)
        self.data = data
        self.forget = forget

    def run(self):
        printer = self.config / "printer.cfg"
        if not printer.is_file():
            if (self.app / "moonraker.local.json").exists():
                raise SetupError(f"No printer.cfg in {self.config}. Use --data to name Moonraker's data folder.")
            print("Khamsin was never connected to Klipper, so there is nothing to undo.")
            return
        self.check_includes()
        ready = self.check_safe()
        self.remove_include(printer, ready)
        self.remove_files()
        self.remove_updates()

    def others(self):
        """Yield the Klipper files that are not Khamsin's."""
        for path in sorted(self.config.glob("*.cfg")):
            if path.name != "khamsin.cfg" and not path.name.startswith("printer-"):
                yield path.name, path.read_text(encoding="utf-8", errors="replace")

    def check_includes(self):
        names = [name for name, text in self.others() if DIRECT_INCLUDE.search(text)]
        if names:
            raise SetupError(f"{', '.join(names)} includes files from the khamsin folder directly. Remove those lines "
                             "and restart Klipper, then run this again. Nothing was changed.")

    def check_safe(self):
        """Refuse during a run. Return whether Klipper was working before any change."""
        try:
            self.objects = mapping(self.request("/printer/objects/list")).get("objects", [])
            status = self.request("/printer/info")
        except SetupError as error:
            print(error)
            if ask("Could not check the oven. Is it idle, with the heater off? (y/n)", "n").lower() not in {"y", "yes"}:
                raise SetupError("Nothing was changed.") from None
            return False
        self.check_idle()
        return mapping(status).get("state") == "ready"

    def remove_include(self, printer, ready):
        original = printer.read_bytes()
        changed = INCLUDE.sub(b"", original)
        if changed == original:
            print("printer.cfg does not mention Khamsin.")
            return
        backup = printer.with_name(f"printer-before-khamsin-removal-{datetime.now():%Y%m%d-%H%M%S}.cfg")
        shutil.copy2(printer, backup)
        printer.write_bytes(changed)
        print(f"Removed Khamsin from printer.cfg. The original is saved as {backup.name}.")
        if not ready:
            print("Klipper was not running normally, so it was not restarted. Restart it when you are ready.")
        else:
            problem = self.restart()
            if problem:
                printer.write_bytes(original)
                again = self.restart()
                raise SetupError(f"Klipper did not start without Khamsin, so printer.cfg was put back.\n{problem}"
                                 + (f"\nKlipper still reports:\n{again}" if again else ""))
        for name, text in self.others():
            if MACROS.search(text):
                print(f"Note: {name} still uses a Khamsin macro, OVEN_STATUS or OVEN_MANUAL_HEAT.")

    def remove_files(self):
        for path in (self.config / "khamsin", self.gcodes / "oven-manual-heat.gcode"):
            if path.is_symlink() and path.resolve().is_relative_to(self.app.resolve()):
                path.unlink()
        if self.forget:
            (self.config / "khamsin.cfg").unlink(missing_ok=True)

    def remove_updates(self):
        config, services = self.config / "moonraker.conf", self.data / "moonraker.asvc"
        changed = False
        if config.is_file():
            before = config.read_bytes().decode("utf-8")
            after = UPDATES.sub("", before)
            if after != before:
                config.write_bytes(after.encode("utf-8"))
                changed = True
        if services.is_file():
            lines = services.read_text(encoding="utf-8").splitlines()
            if "khamsin" in lines:
                services.write_text("".join(f"{line}\n" for line in lines if line != "khamsin"), encoding="utf-8")
                changed = True
        if changed:
            self.restart_moonraker()
            print("Removed Khamsin from the update list.")

    def restart_moonraker(self):
        subprocess.run(["sudo", "systemctl", "restart", "moonraker"], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path.home() / "printer_data")
    parser.add_argument("--url", default="http://127.0.0.1:7125")
    parser.add_argument("--forget", action="store_true", help="Also delete khamsin.cfg")
    options = parser.parse_args()
    try:
        Removal(options.url, options.data.expanduser(), forget=options.forget).run()
    except (SetupError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"\n{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
