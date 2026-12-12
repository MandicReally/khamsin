import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).with_name("deploy")))

import configure
from configure import Setup, SetupError
from moonraker import Settings

HEATER = "heater_generic chamber"
ORIGINAL = b"[printer]\r\nkinematics: none\r\n"


class FakeSetup(Setup):
    """Answers like Moonraker, without a network."""

    def __init__(self, data, app):
        super().__init__("http://127.0.0.1:7125", data, app)
        self.available = ["print_stats", HEATER, "virtual_sdcard", "pause_resume"]
        self.state, self.target, self.problems, self.restarts = "standby", 0, [], 0

    def request(self, path, body=None):
        if path == "/printer/objects/list":
            return {"objects": self.available}
        return {"status": {"print_stats": {"state": self.state}, HEATER: {"target": self.target},
                           "configfile": {"settings": {HEATER: {"max_temp": 250}}}}}

    def restart(self):
        self.restarts += 1
        return self.problems.pop(0) if self.problems else ""


class ConfigureTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data, self.app = root / "printer_data", root / "khamsin"
        for folder in (self.data / "config", self.data / "gcodes", self.app / "klipper"):
            folder.mkdir(parents=True)
        self.printer = self.data / "config" / "printer.cfg"
        self.printer.write_bytes(ORIGINAL)
        self.setup = FakeSetup(self.data, self.app)
        self.linked = []
        self.enterContext(patch("configure.link", lambda source, target: self.linked.append(target.name)))
        self.enterContext(redirect_stdout(io.StringIO()))

    def run_setup(self, *answers):
        with patch("builtins.input", side_effect=answers):
            self.setup.run()

    def backups(self):
        return list(self.printer.parent.glob("printer-before-khamsin-*.cfg"))

    def test_first_install(self):
        self.run_setup("", "")
        settings = Settings.load(self.app / "moonraker.local.json")
        self.assertEqual((settings.chamber_object, settings.profiles), (HEATER, ()))
        self.assertEqual(self.printer.read_bytes(), b"[include khamsin.cfg]\n" + ORIGINAL)
        self.assertEqual(self.backups()[0].read_bytes(), ORIGINAL)
        mine = (self.printer.parent / "khamsin.cfg").read_text()
        self.assertIn("[include khamsin/oven-status.cfg]", mine)
        self.assertIn("variable_max_target: 230", mine)
        self.assertEqual(self.linked, ["khamsin", "oven-manual-heat.gcode"])
        self.assertEqual(self.setup.restarts, 1)

    def test_running_again_keeps_everything(self):
        self.run_setup("", "200")
        before = self.printer.read_bytes()
        self.setup.available.append(configure.MANUAL_OBJECT)
        self.run_setup()
        self.assertEqual(self.printer.read_bytes(), before)
        self.assertEqual((len(self.backups()), self.setup.restarts), (1, 1))

    def test_puts_printer_cfg_back_when_klipper_fails(self):
        self.setup.problems = ["Unknown section"]
        with self.assertRaisesRegex(SetupError, "put back.\\nUnknown section"):
            self.run_setup("", "")
        self.assertEqual(self.printer.read_bytes(), ORIGINAL)
        self.assertEqual(self.setup.restarts, 2)

    def test_refuses_while_running_or_hot(self):
        for state, target in (("printing", 0), ("paused", 0), ("standby", 60)):
            self.setup.state, self.setup.target = state, target
            with self.assertRaises(SetupError):
                self.run_setup()
        self.assertEqual(self.printer.read_bytes(), ORIGINAL)
        self.assertFalse((self.app / "moonraker.local.json").exists())

    def test_declining_or_missing_sections_leaves_klipper_alone(self):
        self.run_setup("n")
        self.setup.available.remove("pause_resume")
        self.run_setup()
        self.assertEqual((self.printer.read_bytes(), self.setup.restarts), (ORIGINAL, 0))

    def test_limit_must_stay_below_shutdown(self):
        answers = iter(["300", "241", "hot", "240"])
        self.assertEqual(configure.choose_limit(250, lambda *_: next(answers)), 240)
        self.assertEqual(configure.choose_limit(120, lambda _, default: default), 110)

    def test_asks_when_there_are_several_heaters(self):
        answers = iter(["", "3", "2"])
        self.assertEqual(configure.choose_heater(["heater_generic a", "heater_generic b", "fan"],
                                                 lambda *_: next(answers)), "heater_generic b")
        with self.assertRaises(SetupError):
            configure.choose_heater(["extruder"])


@unittest.skipIf(os.name == "nt", "Windows needs extra rights to make links")
class LinkTests(unittest.TestCase):
    def test_links_once_and_never_replaces_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "a", Path(folder) / "b"
            source.write_text("new")
            configure.link(source, target)
            configure.link(source, target)
            self.assertEqual(target.read_text(), "new")
            target.unlink()
            target.write_text("mine")
            with self.assertRaises(SetupError):
                configure.link(source, target)
            self.assertEqual(target.read_text(), "mine")


if __name__ == "__main__":
    unittest.main()
