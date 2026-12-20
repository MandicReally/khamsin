import json
import threading
import time
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from moonraker import MoonrakerOven, Settings, Unavailable
from oven_state import MANUAL_FILE

CHAMBER = "temperature_sensor oven_ui_host"
STATUS = "gcode_macro OVEN_STATUS"
FILENAME = "oven-ui-bench.gcode"
MANUAL = "gcode_macro OVEN_MANUAL_HEAT"
HEATER_OFF = ("script", "SET_HEATER_TEMPERATURE HEATER=chamber TARGET=0")
LIMITS = {"min_target": 30, "max_target": 230, "max_seconds": 86400}


class FakeMoonraker(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/server/info":
            self.reply({"klippy_state": self.server.klipper, "moonraker_version": "v0.9"})
        elif self.path == "/printer/info":
            self.reply({"state_message": self.server.message, "software_version": "v0.13"})
        elif self.path == "/printer/objects/list":
            if self.server.unlisted:
                self.server.unlisted -= 1
                self.send_error(503)
                return
            self.reply({"objects": ["gcode", "toolhead", *self.server.status]})
        else:
            self.send_error(404)

    def do_POST(self):
        if self.headers.get("X-Api-Key") != "testing-key":
            self.send_error(401)
            return
        path = urlsplit(self.path)
        if path.path == "/printer/objects/query":
            if self.server.unavailable or self.server.klipper != "ready":
                self.send_error(503)
                return
            objects = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["objects"]
            self.server.queries.append(objects)
            self.reply({"status": self.server.status})
        elif path.path in ("/machine/reboot", "/machine/shutdown", "/printer/firmware_restart"):
            self.server.commands.append((path.path,))
            self.server.klipper = "ready"
            self.reply("ok")
        elif path.path == "/printer/print/start":
            filename = parse_qs(path.query)["filename"][0]
            self.server.commands.append(("start", filename))
            self.server.active("heating", duration=1, filename=filename)
            self.reply("ok")
        elif path.path == "/printer/print/cancel":
            self.server.commands.append(("stop",))
            if self.server.cancel_fails:
                self.send_error(500)
                return
            # Like Klipper's own CANCEL_PRINT, this leaves the heater alone.
            heater = self.server.status[self.server.heater]
            self.server.idle(state="cancelled")
            self.server.status[self.server.heater] = heater
            self.reply("ok")
        elif path.path == "/printer/print/resume":
            self.server.commands.append(("resume",))
            if self.server.refusal:
                self.reply_error(self.server.refusal)
                return
            self.server.active()
            self.reply("ok")
        elif path.path == "/printer/gcode/script":
            script = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["script"]
            self.server.commands.append(("script", script))
            if self.server.refusal:
                self.reply_error(self.server.refusal)
                return
            if script.startswith("SET_HEATER_TEMPERATURE"):
                self.server.status[self.server.heater]["target"] = 0
                self.reply("ok")
                return
            if "SDCARD_RESET_FILE" in script:
                self.server.idle()
                self.reply("ok")
                return
            self.server.active("heating", duration=1, filename=MANUAL_FILE)
            self.server.status[MANUAL] = {**LIMITS, "target": 110, "seconds": 5400}
            self.reply("ok")
        else:
            self.send_error(404)

    def reply_error(self, message):
        payload = json.dumps({"error": {"code": 400, "message": message}}).encode()
        self.send_response(400)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def reply(self, result):
        payload = json.dumps({"result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


class TestServer(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), FakeMoonraker)
        self.klipper = "ready"
        self.unavailable = False
        self.unlisted = 0  # How many sensor lists to refuse, as Klipper does while it starts.
        self.cancel_fails = False
        self.heater = CHAMBER
        self.refusal = ""
        self.message = ""
        self.commands = []
        self.queries = []
        self.idle()

    def idle(self, state="standby", temperature=23.2):
        self.status = {
            "webhooks": {"state": "ready"},
            self.heater: {"temperature": temperature, "target": 0},
            "print_stats": {"state": state, "filename": "", "total_duration": 0},
        }

    def active(self, phase="holding", duration=17, filename=FILENAME):
        self.status = {
            "webhooks": {"state": "ready"},
            self.heater: {"temperature": 78.6, "target": 80},
            "print_stats": {"state": "printing", "filename": filename, "total_duration": duration},
            STATUS: {"phase": phase, "stage": 2, "stages": 2, "hold_seconds": 30, "hold_started_at": 8},
        }


class MoonrakerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.server = TestServer()
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.enterContext(patch.dict("os.environ", {"MOONRAKER_API_KEY": "testing-key"}))
        self.enterContext(patch("moonraker.POLL_INTERVAL", 0.04))
        file = Path(__file__).resolve().parent.parent / "klipper" / "bench" / "moonraker.example.json"
        config = Settings.load(file)
        self.settings = Settings(f"http://127.0.0.1:{self.server.server_port}",
                                 config.chamber_object, config.status_object, config.profiles)

    def use_heater(self, name):
        self.server.heater = name
        self.server.idle()
        self.settings = replace(self.settings, chamber_object=name)

    def wait_until(self, oven, check):
        deadline = time.monotonic() + 3
        while not check(view := oven.dashboard()):
            self.assertLess(time.monotonic(), deadline, view)
            time.sleep(0.01)
        return view

    def backend(self, controls=False):
        oven = MoonrakerOven(self.settings, controls)
        self.addCleanup(oven.close)
        return oven

    def wait_for(self, oven, phase):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            view = oven.dashboard()
            if view.reading.phase == phase:
                return view
            time.sleep(0.01)
        self.fail(f"Expected {phase}, got {view.reading.phase}: {view.detail}")

    def test_start_and_stop_reconcile_with_controller(self):
        oven = self.backend(controls=True)
        self.assertTrue(self.wait_for(oven, "Idle").can_start)
        self.assertIn("total_duration", self.server.queries[-1]["print_stats"])
        oven.start()
        oven.start()
        running = self.wait_for(oven, "Heating")
        self.assertFalse(running.can_start)
        self.assertTrue(running.can_stop)
        self.assertEqual(running.reading.target, 80)
        self.assertIsNone(running.reading.hold)
        oven.stop()
        oven.stop()
        # The bench setup reads a plain sensor, so there is no heater for Stop to turn off.
        self.wait_for(oven, "Heater on")
        self.assertEqual(self.server.commands, [("start", FILENAME), ("stop",)])

    def test_stop_turns_the_heater_off_after_a_cancel_that_leaves_it_on(self):
        self.use_heater("heater_generic chamber")
        self.server.active()
        oven = self.backend(controls=True)
        self.wait_for(oven, "Holding")
        oven.stop()
        self.assertIsNone(self.wait_for(oven, "Stopped").reading.target)
        self.assertEqual(self.server.commands, [("stop",), HEATER_OFF])

    def test_stop_turns_the_heater_off_when_the_cancel_fails(self):
        self.use_heater("heater_generic chamber")
        self.server.active()
        self.server.cancel_fails = True
        oven = self.backend(controls=True)
        self.wait_for(oven, "Holding")
        oven.stop()
        self.wait_until(oven, lambda view: view.reading.target is None)
        self.assertEqual(self.server.commands, [("stop",), HEATER_OFF])
        self.assertEqual(oven.command_error, "Stop unconfirmed. Check Mainsail.")

    def test_stop_turns_off_a_heater_set_outside_a_run(self):
        self.use_heater("heater_generic chamber")
        self.server.status[self.server.heater]["target"] = 60
        self.assertFalse(self.wait_for(self.backend(), "Heater on").can_stop)
        oven = self.backend(controls=True)
        view = self.wait_for(oven, "Heater on")
        self.assertEqual((view.can_stop, view.can_start), (True, False))
        oven.stop()
        self.wait_until(oven, lambda view: view.reading.target is None and view.can_start)
        self.assertIn(HEATER_OFF, self.server.commands)

    def test_external_job_recovers_after_disconnect_and_new_app(self):
        self.server.active()
        oven = self.backend()
        view = self.wait_for(oven, "Holding")
        self.assertEqual(view.profile.filename, FILENAME)
        self.assertEqual(view.reading.hold.stage, 2)
        self.assertEqual(view.reading.hold.seconds_left, 21)
        self.assertAlmostEqual(view.reading.hold.fraction, 0.3)
        oven.start()
        oven.stop()
        self.assertFalse(self.server.commands)

        self.server.unavailable = True
        stale = self.wait_for(oven, "Disconnected")
        self.assertTrue(stale.stale)
        self.assertEqual(stale.reading.temperature, 79)
        self.assertIsNone(stale.reading.hold)
        self.assertIsNone(stale.reading.target)

        self.server.active(duration=27)
        self.server.unavailable = False
        for client in (oven, self.backend()):
            live = self.wait_for(client, "Holding")
            self.assertFalse(live.stale)
            self.assertEqual(live.reading.hold.seconds_left, 11)

    def test_rechecks_idle_before_sending_start(self):
        oven = self.backend(controls=True)
        self.wait_for(oven, "Idle")
        self.server.active(filename="external.gcode")
        oven.start()
        self.assertEqual(self.wait_for(oven, "Holding").profile.filename, "external.gcode")
        self.assertFalse(self.server.commands)

    def test_blocks_start_when_faulted_missing_sensor_or_target_is_active(self):
        oven = self.backend(controls=True)
        self.wait_for(oven, "Idle")
        self.server.klipper = "shutdown"
        self.assertFalse(self.wait_for(oven, "Fault").can_start)
        self.server.klipper = "ready"
        del self.server.status[CHAMBER]
        missing = self.wait_for(oven, "Sensor missing")
        self.assertFalse(missing.can_start)
        self.assertTrue(missing.stale)
        self.server.status[CHAMBER] = {"temperature": 72, "target": 80}
        self.assertFalse(self.wait_for(oven, "Heater on").can_start)

    def test_manual_heat_starts_and_recovers_its_settings(self):
        self.server.status[MANUAL] = {**LIMITS, "target": 0, "seconds": 0}
        oven = self.backend(controls=True)
        limits = self.wait_for(oven, "Idle").manual
        self.assertEqual((limits.max_target, limits.max_minutes), (230, 1440))
        oven.heat(110, 90)
        running = self.wait_for(oven, "Heating")
        self.assertIsNone(running.manual)
        self.assertEqual(self.server.commands, [("script", "OVEN_MANUAL_HEAT TARGET=110 SECONDS=5400")])
        for client in (oven, self.backend()):
            hold = self.wait_for(client, "Heating").profile.holds[0]
            self.assertEqual((hold.target, hold.minutes), (110, 90))

    def test_reads_every_temperature_with_the_heater_first(self):
        self.server.status["temperature_sensor salt_bath"] = {"temperature": 61.4}
        self.server.status["temperature_fan box"] = {"temperature": None, "speed": 0}
        self.server.status["fan_generic convection"] = {"speed": 1}
        oven = self.backend()
        sensors = self.wait_for(oven, "Idle").sensors
        self.assertEqual([(sensor.key, sensor.name, sensor.temperature) for sensor in sensors], [
            (CHAMBER, "Oven ui host", 23.2), ("temperature_sensor salt_bath", "Salt bath", 61.4),
            ("temperature_fan box", "Box", None)])
        self.assertEqual(self.server.queries[-1]["temperature_sensor salt_bath"], ["temperature"])
        self.assertEqual(self.server.queries[-1][CHAMBER], ["temperature", "target"])

        self.server.unavailable = True
        self.assertEqual(self.wait_for(oven, "Disconnected").sensors, sensors)

    def test_manual_heat_can_time_the_hold_from_another_sensor(self):
        self.server.status[MANUAL] = {**LIMITS, "target": 0, "seconds": 0}
        self.server.status["temperature_sensor salt_bath"] = {"temperature": 22}
        oven = self.backend(controls=True)
        self.wait_for(oven, "Idle")
        oven.hold_sensor = "temperature_sensor missing"
        oven.heat(110, 90)
        deadline = time.monotonic() + 3
        while "Hold sensor missing" not in oven.dashboard().detail and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIn("Hold sensor missing", oven.dashboard().detail)
        self.assertFalse(self.server.commands)
        while not oven.dashboard().manual and time.monotonic() < deadline:
            time.sleep(0.01)
        oven.hold_sensor = "temperature_sensor salt_bath"
        oven.heat(110, 90)
        self.wait_for(oven, "Heating")
        self.assertEqual(self.server.commands, [
            ("script", 'OVEN_MANUAL_HEAT TARGET=110 SECONDS=5400 SENSOR="temperature_sensor salt_bath"')])

    def test_manual_heat_refuses_a_hold_sensor_without_a_reading(self):
        self.server.status[MANUAL] = {**LIMITS, "target": 0, "seconds": 0}
        self.server.status["temperature_sensor salt_bath"] = {"temperature": None}
        oven = self.backend(controls=True)
        self.wait_for(oven, "Idle")
        oven.hold_sensor = "temperature_sensor salt_bath"
        oven.heat(110, 90)
        self.wait_until(oven, lambda view: "Hold sensor missing" in view.detail)
        self.assertFalse(self.server.commands)

    def test_lists_sensors_again_right_after_a_failed_check(self):
        self.server.status["temperature_sensor salt_bath"] = {"temperature": 22}
        self.server.unlisted = 2
        oven = self.backend()
        self.wait_until(oven, lambda view: "temperature_sensor salt_bath" in [item.key for item in view.sensors])

    def test_manual_heat_shows_why_klipper_refused(self):
        self.server.status[MANUAL] = {**LIMITS, "target": 0, "seconds": 0}
        self.server.refusal = ("Error evaluating 'gcode_macro OVEN_MANUAL_HEAT:gcode': "
                               "gcode.CommandError: Close the oven door before heating\n")
        oven = self.backend(controls=True)
        self.wait_for(oven, "Idle")
        oven.heat(110, 90)
        deadline = time.monotonic() + 3
        while oven.dashboard().detail != "Close the oven door before heating":
            self.assertLess(time.monotonic(), deadline, oven.dashboard().detail)
            time.sleep(0.01)

    def test_manual_heat_needs_the_macro_and_controls(self):
        oven = self.backend(controls=True)
        self.assertIsNone(self.wait_for(oven, "Idle").manual)
        oven.heat(110, 90)
        self.server.status[MANUAL] = {**LIMITS, "target": 0, "seconds": 0}
        read_only = self.backend()
        self.assertIsNone(self.wait_for(read_only, "Idle").manual)
        read_only.heat(110, 90)
        self.assertFalse(self.server.commands)

    def pause(self):
        self.server.active()
        self.server.status["print_stats"]["state"] = "paused"
        self.server.status[CHAMBER]["target"] = 0

    def test_resume_is_offered_only_while_paused(self):
        self.pause()
        read_only = self.backend()
        self.assertFalse(self.wait_for(read_only, "Paused").can_resume)
        read_only.resume()
        oven = self.backend(controls=True)
        paused = self.wait_for(oven, "Paused")
        self.assertEqual((paused.can_resume, paused.can_stop, paused.can_start), (True, True, False))
        oven.resume()
        oven.resume()
        self.assertFalse(self.wait_for(oven, "Holding").can_resume)
        self.assertEqual(self.server.commands, [("resume",)])

    def test_resume_rechecks_and_reports_an_open_door(self):
        self.pause()
        self.server.refusal = ("Error evaluating 'gcode_macro SET_HEATER_TEMPERATURE:gcode': "
                               "gcode.CommandError: Close the oven door before heating")
        oven = self.backend(controls=True)
        self.wait_for(oven, "Paused")
        oven.resume()
        deadline = time.monotonic() + 3
        # Resume unlocks again on the next status update, with the reason still showing.
        while not (oven.dashboard().can_resume
                   and oven.dashboard().detail == "Close the oven door before heating"):
            self.assertLess(time.monotonic(), deadline, oven.dashboard().detail)
            time.sleep(0.01)
        self.server.commands.clear()
        self.server.idle(state="cancelled")
        oven.resume()
        self.wait_for(oven, "Stopped")
        self.assertFalse(self.server.commands)

    def test_shutdown_explains_itself_and_can_restart(self):
        self.server.klipper = "shutdown"
        self.server.message = "Heater chamber not heating at expected rate\nSee the config reference."
        self.assertEqual(self.wait_for(self.backend(), "Fault").recovery, "")
        oven = self.backend(controls=True)
        fault = self.wait_for(oven, "Fault")
        self.assertEqual((fault.fault, fault.recovery), (self.server.message, "restart"))
        oven.recover()
        self.assertEqual(self.wait_for(oven, "Idle").fault, "")
        self.assertEqual(self.server.commands, [("/printer/firmware_restart",)])

    def test_job_error_clears_with_the_heater_off(self):
        self.server.idle(state="error")
        self.server.status["print_stats"]["message"] = (
            "Error evaluating 'gcode_macro _X:gcode': gcode.CommandError: The chamber took too long")
        oven = self.backend(controls=True)
        fault = self.wait_for(oven, "Fault")
        self.assertEqual((fault.fault, fault.recovery), ("The chamber took too long", "clear"))
        oven.recover()
        self.wait_for(oven, "Idle")
        self.assertEqual(self.server.commands, [("script", "TURN_OFF_HEATERS\nSDCARD_RESET_FILE")])

    def test_power_is_refused_while_running_heating_or_read_only(self):
        oven = self.backend(controls=True)
        with self.assertRaises(Unavailable):
            self.backend().power("reboot")
        self.server.active()
        with self.assertRaises(Unavailable):
            oven.power("shutdown")
        self.server.idle()
        self.server.status[CHAMBER]["target"] = 50
        with self.assertRaises(Unavailable):
            oven.power("klipper")
        self.assertFalse(self.server.commands)
        self.server.idle()
        oven.power("reboot")
        self.server.klipper = "shutdown"
        oven.power("klipper")
        self.assertEqual(self.server.commands, [("/machine/reboot",), ("/printer/firmware_restart",)])

    def test_status_lines_describe_the_oven(self):
        self.server.status.update({
            "heater_generic chamber": {"temperature": 72.4, "target": 80, "power": 1},
            "gcode_button door": {"state": "RELEASED"},
            "heater_fan convection_fan": {"speed": 1.0},
            "temperature_fan Electronic_Box": {"temperature": 34.2, "speed": 0.0},
            "temperature_sensor broken": {"temperature": None},
        })
        oven = self.backend()
        rows = {detail.name: (detail.text, detail.temperature) for detail in oven.details()}
        self.assertEqual(rows["Chamber"], ("Heater on", 72.4))
        self.assertEqual(rows["Door"], ("Open", None))
        self.assertEqual(rows["Convection fan"], ("On", None))
        self.assertEqual(rows["Electronic Box"], ("Fan off", 34.2))
        self.assertEqual(rows["Broken"], ("No reading", None))
        self.assertEqual(oven.versions(), [("Klipper", "v0.13"), ("Moonraker", "v0.9")])

    def test_missing_hold_status_never_invents_a_timer(self):
        self.server.active(duration=1)
        oven = self.backend(controls=True)
        holding = self.wait_for(oven, "Holding")
        self.assertIsNone(holding.reading.hold)
        self.assertTrue(holding.can_stop)
        self.assertFalse(holding.can_start)


if __name__ == "__main__":
    unittest.main()
