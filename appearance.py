"""Color themes for the readout and the controls around it."""

import os
from dataclasses import dataclass
from pathlib import Path

from segments import AMBER, Theme

FONT = "VT323"


def use_bundled_fonts():
    """Let this app see the fonts folder without installing it. Call this before loading GTK."""
    if os.name == "posix":
        os.environ.setdefault("FONTCONFIG_FILE", str(Path(__file__).resolve().parent / "fonts" / "fonts.conf"))


@dataclass(frozen=True)
class Appearance:
    readout: Theme
    accent: str
    hover: str
    pressed: str
    ink: str  # Text on an accent-colored button.
    tint: str  # Background of a selected control.

    def css(self):
        colors = {"accent": self.accent, "accent_hover": self.hover, "accent_pressed": self.pressed,
                  "accent_ink": self.ink, "accent_tint": self.tint}
        lines = [f"@define-color {name} {value};" for name, value in colors.items()]
        return "\n".join(lines) + f'\n.screen {{ font-family: "{FONT}", "DejaVu Sans", sans-serif; }}\n'


def readout(lit, glow, ghost):
    return Theme(lit=lit, glow=glow, ghost=ghost, stale=AMBER.stale, bar=lit)


THEMES = {
    "Amber": Appearance(AMBER, "#ff9414", "#ffa83d", "#d97700", "#231806", "#2b1900"),
    "Green": Appearance(readout("#2bff5a", "#00e03c", "#0a150c"),
                        "#2be05a", "#57ee7d", "#1fb046", "#04200c", "#07260f"),
    "Ice": Appearance(readout("#38c6ff", "#0aa5ff", "#0a1318"),
                      "#38bdf8", "#6bd0ff", "#1592cc", "#04202e", "#062434"),
    "White": Appearance(readout("#f4f7fa", "#b9c8d6", "#131517"),
                        "#e6ebf0", "#ffffff", "#b4bcc4", "#14181c", "#242a31"),
}
