import unittest

import segments


class SlotTextTests(unittest.TestCase):
    def test_right_aligns_readings_in_fixed_slots(self):
        self.assertEqual(segments.slot_text(75), " 75")
        self.assertEqual(segments.slot_text(134), "134")
        self.assertEqual(segments.slot_text(5), "  5")
        self.assertEqual(segments.slot_text(-5), " -5")

    def test_shows_dashes_without_a_usable_reading(self):
        self.assertEqual(segments.slot_text(None), "---")
        self.assertEqual(segments.slot_text(1000), "---")

    def test_every_slot_character_has_a_segment_pattern(self):
        for value in (None, -9, 0, 75, 134, 216, 288, 999):
            for character in segments.slot_text(value):
                self.assertIn(character, segments.DIGITS)


class GeometryTests(unittest.TestCase):
    def test_segments_stay_inside_the_digit_cell(self):
        height = 168
        for outline in segments.segment_polygons(height).values():
            for x, y in outline:
                self.assertGreaterEqual(x, 0)
                self.assertLessEqual(x, segments.WIDTH * height)
                self.assertGreaterEqual(y, 0)
                self.assertLessEqual(y, height)

    def test_fit_height_respects_both_dimensions(self):
        unit = 0.3
        tall = segments.fit_height(400, 1000, unit)
        self.assertAlmostEqual(segments.readout_width(tall, unit * tall), 400)
        wide = segments.fit_height(2000, 200, unit)
        self.assertAlmostEqual(wide * (1 + 2 * segments.PAD), 200)
        self.assertEqual(segments.fit_height(0, 0, unit), 0)


class BarWeightTests(unittest.TestCase):
    def test_sizes_segments_by_hold_length_when_known(self):
        self.assertEqual(segments.bar_weights((60, 360), 2), (60, 360))

    def test_falls_back_to_equal_segments(self):
        self.assertEqual(segments.bar_weights((), 2), (1, 1))
        self.assertEqual(segments.bar_weights((60,), 2), (1, 1))
        self.assertEqual(segments.bar_weights((), 0), ())


if __name__ == "__main__":
    unittest.main()
