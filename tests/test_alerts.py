import unittest
from dataclasses import replace

from alerts import Alerts
from oven_state import Dashboard, Profile, Reading


def state(phase, temperature=100, stale=False):
    running = phase in {"Heating", "Holding", "Paused"}
    return Dashboard(Reading(phase, temperature), Profile("ASA", "Drying"), can_stop=running, stale=stale)


class AlertTests(unittest.TestCase):
    def feed(self, *states, finish=True, cool=50):
        alerts = Alerts()
        return [notice[1] if (notice := alerts.update(item, finish, cool)) else None for item in states]

    def test_announces_finish_then_cooldown_once(self):
        self.assertEqual(self.feed(state("Holding"), state("Complete", 90), state("Complete", 51),
                                   state("Complete", 50), state("Complete", 40)),
                         [None, "ASA finished", None, "Chamber cooled", None])

    def test_stopped_run_only_announces_cooldown(self):
        self.assertEqual(self.feed(state("Heating"), state("Stopped", 90), state("Stopped", 49)),
                         [None, None, "Chamber cooled"])

    def test_opening_the_app_after_a_run_says_nothing(self):
        self.assertEqual(self.feed(state("Complete", 90), state("Complete", 40)), [None, None])

    def test_heat_set_outside_a_run_is_not_a_run(self):
        tuning = replace(state("Heater on"), can_stop=True)
        self.assertEqual(self.feed(tuning, state("Complete", 90), state("Complete", 40)), [None] * 3)

    def test_lost_connection_is_not_a_finish(self):
        self.assertEqual(self.feed(state("Holding"), state("Disconnected", 100, True), state("Complete", 90)),
                         [None, None, "ASA finished"])

    def test_faults_and_choices_silence_alerts(self):
        self.assertEqual(self.feed(state("Holding"), state("Fault", 90), state("Complete", 40)), [None] * 3)
        self.assertEqual(self.feed(state("Holding"), state("Complete", 90), state("Complete", 40),
                                   finish=False, cool=0), [None] * 3)


if __name__ == "__main__":
    unittest.main()
