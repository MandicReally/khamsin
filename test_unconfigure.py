import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).with_name("deploy")))

from configure import SetupError
from unconfigure import UPDATES, Removal

ORIGINAL = b"[printer]\r\nkinematics: none\r\n"
INSTALLED = b"[include khamsin.cfg]\n" + ORIGINAL
SECTION = ("\n[update_manager khamsin]\ntype: git_repo\nchannel: stable\npath: /home/pi/khamsin\n"
           "system_dependencies: deploy/system-dependencies.json\nmanaged_services: khamsin\n")


class FakeRemoval(Removal):
    """Answers like Moonraker, without a network."""

    def __init__(self, data, app, forget=False):
        super().__init__("http://127.0.0.1:7125", data, app, forget)
        self.offline, self.klipper = False, "ready"
        self.state, self.problems, self.restarts, self.moonraker_restarts = "standby", [], 0, 0

    def request(self, path, body=None):
        if self.offline:
            raise SetupError("No answer")
        if path == "/printer/objects/list":
            return {"objects": ["print_stats"]}
        if path == "/printer/info":
            return {"state": self.klipper}
        return {"status": {"print_stats": {"state": self.state}}}

    def restart(self):
        self.restarts += 1
        return self.problems.pop(0) if self.problems else ""

    def restart_moonraker(self):
        self.moonraker_restarts += 1


class RemovalTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data, self.app = root / "printer_data", root / "khamsin"
        for folder in (self.data / "config", self.data / "gcodes", self.app / "klipper"):
            folder.mkdir(parents=True)
        self.config = self.data / "config"
        self.printer, self.mine = self.config / "printer.cfg", self.config / "khamsin.cfg"
        self.printer.write_bytes(INSTALLED)
        self.mine.write_text("limits")
        self.removal = FakeRemoval(self.data, self.app)
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def test_puts_the_configuration_back(self):
        (self.config / "moonraker.conf").write_bytes(b"[server]\nport: 7125\n" + SECTION.encode())
        (self.data / "moonraker.asvc").write_text("klipper\nkhamsin\nsonar\n")
        self.removal.run()
        self.assertEqual(self.printer.read_bytes(), ORIGINAL)
        self.assertEqual(next(self.config.glob("printer-before-*.cfg")).read_bytes(), INSTALLED)
        self.assertEqual((self.config / "moonraker.conf").read_bytes(), b"[server]\nport: 7125\n")
        self.assertEqual((self.data / "moonraker.asvc").read_text(), "klipper\nsonar\n")
        self.assertEqual((self.removal.restarts, self.removal.moonraker_restarts), (1, 1))
        self.assertTrue(self.mine.exists())

    def test_running_again_changes_nothing(self):
        self.removal.run()
        self.removal.run()
        self.assertEqual((self.removal.restarts, self.removal.moonraker_restarts), (1, 0))

    def test_forget_deletes_the_limits(self):
        self.removal.forget = True
        self.removal.run()
        self.assertFalse(self.mine.exists())

    def test_puts_printer_cfg_back_when_klipper_fails(self):
        self.removal.problems = ["Unknown section"]
        self.removal.forget = True
        with self.assertRaisesRegex(SetupError, "put back.\nUnknown section"):
            self.removal.run()
        self.assertEqual(self.printer.read_bytes(), INSTALLED)
        self.assertTrue(self.mine.exists())

    def test_refuses_during_a_run(self):
        for state in ("printing", "paused"):
            self.removal.state = state
            with self.assertRaises(SetupError):
                self.removal.run()
        self.assertEqual(self.printer.read_bytes(), INSTALLED)

    def test_asks_when_the_oven_cannot_be_checked(self):
        self.removal.offline = True
        with patch("builtins.input", return_value=""), self.assertRaises(SetupError):
            self.removal.run()
        self.assertEqual(self.printer.read_bytes(), INSTALLED)
        with patch("builtins.input", return_value="y"):
            self.removal.run()
        self.assertEqual((self.printer.read_bytes(), self.removal.restarts), (ORIGINAL, 0))

    def test_a_klipper_error_from_before_does_not_block_removal(self):
        self.removal.klipper = "error"
        self.removal.run()
        self.assertEqual((self.printer.read_bytes(), self.removal.restarts), (ORIGINAL, 0))

    def test_refuses_while_another_file_needs_the_folder(self):
        (self.config / "macros.cfg").write_text("[include khamsin/oven-status.cfg]\n")
        with self.assertRaisesRegex(SetupError, "macros.cfg"):
            self.removal.run()
        self.assertEqual(self.printer.read_bytes(), INSTALLED)

    def test_names_files_that_still_use_the_macros(self):
        (self.config / "macros.cfg").write_text("# OVEN_STATUS\n")
        (self.config / "dry.cfg").write_text("gcode:\n    OVEN_STATUS PHASE=heating\n")
        self.removal.run()
        self.assertIn("dry.cfg still uses", self.output.getvalue())
        self.assertNotIn("macros.cfg still uses", self.output.getvalue())

    def test_a_missing_folder_only_stops_a_connected_install(self):
        self.printer.unlink()
        self.removal.run()
        (self.app / "moonraker.local.json").write_text("{}")
        with self.assertRaisesRegex(SetupError, "--data"):
            self.removal.run()

    def test_only_its_own_update_section_is_removed(self):
        before, after = "[update_manager mainsail]\ntype: web\n", "\n# My note\n[update_manager sonar]\ntype: git_repo\n"
        self.assertEqual(UPDATES.sub("", before + SECTION + after), before + after)
        self.assertEqual(UPDATES.sub("", before + after), before + after)

    @unittest.skipIf(os.name == "nt", "Windows needs extra rights to make links")
    def test_removes_its_links_and_nobody_elses(self):
        (self.config / "khamsin").symlink_to(self.app / "klipper")
        other = self.data / "gcodes" / "oven-manual-heat.gcode"
        other.write_text("mine")
        self.removal.run()
        self.assertFalse((self.config / "khamsin").is_symlink())
        self.assertTrue((self.app / "klipper").is_dir())
        self.assertEqual(other.read_text(), "mine")


if __name__ == "__main__":
    unittest.main()
