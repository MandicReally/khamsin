import unittest

from simulation import COOLDOWN, PROFILES, WARMUP, OvenSimulation


class StopAndRestartTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.oven = OvenSimulation(clock=lambda: self.now)

    def profile(self, name):
        return next(profile for profile in PROFILES if profile.name == name)

    def stop_warm(self, name):
        self.oven.choose(self.profile(name))
        self.oven.start()
        self.now += WARMUP + 1
        self.oven.stop()
        self.now += 1

    def test_another_profile_can_start_while_the_chamber_is_still_warm(self):
        self.stop_warm("ASA")
        before = self.oven.dashboard()
        self.assertEqual(before.reading.phase, "Cooling")
        self.assertTrue(before.can_start)
        self.oven.choose(self.profile("PPS-CF"))
        self.assertEqual(self.oven.dashboard().reading.temperature, before.reading.temperature)
        self.oven.start()
        after = self.oven.dashboard()
        self.assertEqual((after.profile.name, after.reading.phase), ("PPS-CF", "Heating"))
        self.assertEqual(after.reading.temperature, before.reading.temperature)
        self.assertTrue(after.can_stop)

    def test_a_cooler_profile_cools_to_target_before_holding(self):
        self.stop_warm("PPS-CF")
        self.oven.choose(self.profile("ASA"))
        self.oven.start()
        self.now += 1
        state = self.oven.dashboard()
        self.assertEqual((state.reading.phase, state.reading.target), ("Cooling", 80))
        self.assertFalse(state.can_start)
        self.assertTrue(state.can_stop)
        self.now += WARMUP
        self.assertEqual(self.oven.dashboard().reading.phase, "Holding")

    def test_manual_heat_runs_like_a_profile(self):
        self.oven.heat(110, 30)
        state = self.oven.dashboard()
        self.assertEqual((state.profile.name, state.reading.target), ("Manual heat", 110))
        self.assertIsNone(state.manual)
        self.now += WARMUP
        self.assertEqual(self.oven.dashboard().reading.hold.seconds_left, 1800)

    def test_resume_continues_where_the_run_paused(self):
        self.oven.load_scene("hold")
        left = self.oven.dashboard().reading.hold.seconds_left
        self.oven.load_scene("paused")
        self.now += 100
        state = self.oven.dashboard()
        self.assertEqual((state.reading.phase, state.can_resume, state.can_stop), ("Paused", True, True))
        self.oven.resume()
        self.assertEqual(self.oven.dashboard().reading.hold.seconds_left, left)
        self.oven.load_scene("paused")
        self.oven.stop()
        self.assertFalse(self.oven.dashboard().can_resume)
        self.assertEqual(self.oven.dashboard().reading.phase, "Cooling")

    def test_stopped_run_still_settles_at_ambient(self):
        self.stop_warm("ASA")
        self.now += COOLDOWN
        self.assertEqual(self.oven.dashboard().reading.phase, "Stopped")


if __name__ == "__main__":
    unittest.main()
