import unittest

import cairo

import splash


def render(animation, time):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, animation.width, animation.height)
    animation.draw(cairo.Context(surface), time)
    surface.flush()
    return bytes(surface.get_data())


class PathTests(unittest.TestCase):
    def test_reads_relative_and_absolute_commands(self):
        square = [("move", (1, 2)), ("line", (4, 2)), ("line", (4, 5)), ("close", ())]
        self.assertEqual(splash.parse_path("M1 2h3v3Z"), square)
        self.assertEqual(splash.parse_path("M1 2H4V5Z"), square)

    def test_smooth_curves_mirror_the_previous_control_point(self):
        steps = splash.parse_path("M0 0C0 1 2 1 2 0S4 -1 4 0")
        self.assertEqual(steps[-1], ("curve", (2, -1, 4, -1, 4, 0)))

    def test_refuses_path_data_it_cannot_draw(self):
        for data in ("M0 0Q1 1 2 2", "M0 0L5", "5 5"):
            with self.assertRaises(ValueError):
                splash.parse_path(data)

    def test_arc_center_is_the_radius_away_from_both_ends(self):
        self.assertEqual(splash.arc_center(0, 1, 1, False, True, 1, 0)[2], 1)
        x, y, _ = splash.arc_center(0, -1, 1, False, True, 1, 0)
        self.assertAlmostEqual(x, 0)
        self.assertAlmostEqual(y, 0)


class SplashTests(unittest.TestCase):
    def test_every_part_of_the_logo_is_found(self):
        for shapes in splash.Logo().parts.values():
            self.assertTrue(shapes)

    def test_every_grain_lands_before_it_is_fused(self):
        animation = splash.Splash(800, 480)
        for grains in animation.grains.values():
            for _, _, starts, flight, *_ in grains:
                self.assertGreaterEqual(starts, 0)
                self.assertLessEqual(starts + flight, splash.SETTLED + 1e-9)

    def test_holds_a_still_logo_then_clears_the_screen(self):
        for size in ((800, 480), (640, 360), (480, 800), (1280, 720)):
            animation = splash.Splash(*size)
            still = render(animation, splash.TAGLINE[1])
            self.assertEqual(still, render(animation, splash.LEAVE))
            self.assertTrue(any(still[0::4]) and any(still[1::4]))
            self.assertFalse(any(render(animation, splash.END)))


if __name__ == "__main__":
    unittest.main()
