"""Interface styles, color choices, and the stylesheet built from them."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from segments import AMBER, Theme

def use_bundled_fonts():
    """Let this app see the fonts folder without installing it. Call this before loading GTK."""
    if os.name == "posix":
        os.environ.setdefault("FONTCONFIG_FILE", str(Path(__file__).resolve().parent / "fonts" / "fonts.conf"))


@dataclass(frozen=True)
class Style:
    font: str
    scale: float  # Text size compared with style.css, which is written for VT323.
    readout: str  # The temperature style that goes with it.
    css: str


STYLES = {
    # VT323 has one weight, so a shadow draws every letter twice, one pixel apart.
    "Digital": Style("VT323", 1, "Segments", ".screen label { text-shadow: 1px 0 currentColor; }"),
    "Modern": Style("DejaVu Sans", 0.57, "Text", """.screen label { font-weight: 700; }
.screen .summary, .screen .note, .screen .row-value, .screen .message-text { font-weight: 400; }"""),
}
SMALLEST_SCALED = 26  # Smaller sizes in style.css are for symbols, which use the same font in every style.


@dataclass(frozen=True)
class Color:
    readout: Theme
    accent: str
    hover: str
    pressed: str
    ink: str  # Text on an accent-colored button.
    tint: str  # Background of a selected control.


def readout(lit, glow, ghost):
    return Theme(lit=lit, glow=glow, ghost=ghost, stale=AMBER.stale, bar=lit)


# No red: it is kept for Stop and faults.
COLORS = {
    "Amber": Color(AMBER, "#ff9414", "#ffa83d", "#d97700", "#231806", "#2b1900"),
    "Green": Color(readout("#2bff5a", "#00e03c", "#0a150c"),
                   "#2be05a", "#57ee7d", "#1fb046", "#04200c", "#07260f"),
    "Ice": Color(readout("#38c6ff", "#0aa5ff", "#0a1318"),
                 "#38bdf8", "#6bd0ff", "#1592cc", "#04202e", "#062434"),
    "Violet": Color(readout("#a78bff", "#7a4dff", "#100d18"),
                    "#a78bfa", "#c0abff", "#7c5fe0", "#150a33", "#1d1436"),
    "Pink": Color(readout("#ff4fa8", "#ff1f8f", "#180c12"),
                  "#ff5fae", "#ff8cc5", "#d13a86", "#2b0518", "#320c20"),
    "White": Color(readout("#f4f7fa", "#b9c8d6", "#131517"),
                   "#e6ebf0", "#ffffff", "#b4bcc4", "#14181c", "#242a31"),
}


def stylesheet(style_name, accent_name):
    """Return style.css with the chosen font, text size and accent color."""
    style, color = STYLES[style_name], COLORS[accent_name]

    def resize(match):
        size = int(match[1])
        return f"font-size: {round(size * style.scale) if size >= SMALLEST_SCALED else size}px"

    sheet = Path(__file__).with_name("style.css").read_text(encoding="utf-8")
    named = {"accent": color.accent, "accent_hover": color.hover, "accent_pressed": color.pressed,
             "accent_ink": color.ink, "accent_tint": color.tint}
    return "\n".join([
        *(f"@define-color {name} {value};" for name, value in named.items()),
        f'.screen {{ font-family: "{style.font}", "DejaVu Sans", sans-serif; }}',
        style.css,
        re.sub(r"font-size: (\d+)px", resize, sheet),
        # Last, so a touched swatch keeps its color.
        *(f".screen button.swatch-{name.lower()} {{ background: {choice.accent}; }}"
          for name, choice in COLORS.items()),
    ])
