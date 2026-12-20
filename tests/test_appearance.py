import re
import unittest

from appearance import COLORS, STYLES, stylesheet


class AppearanceTests(unittest.TestCase):
    def test_every_choice_defines_every_color_it_uses(self):
        for style in STYLES:
            for color in COLORS:
                css = stylesheet(style, color)
                used = set(re.findall(r"@(accent\w*)", css))
                self.assertEqual(used, set(re.findall(r"@define-color (\w+) #[0-9a-f]{6};", css)))
                self.assertEqual(css.count("{"), css.count("}"))

    def test_modern_text_is_smaller_but_symbols_are_not(self):
        digital, modern = stylesheet("Digital", "Amber"), stylesheet("Modern", "Amber")
        self.assertIn(".target { font-size: 62px; }", digital)
        self.assertIn(".target { font-size: 35px; }", modern)
        self.assertIn(".signal { font-size: 20px; }", modern)
        self.assertNotIn("VT323\"", modern)


if __name__ == "__main__":
    unittest.main()
