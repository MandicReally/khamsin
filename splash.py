"""The boot animation: blown sand settles into the logo, then fuses into solid shapes.

This module draws on any Cairo context and has no GTK imports, so it can be rendered on any machine.
"""

import random
import re
import xml.etree.ElementTree as ElementTree
from math import atan2, hypot, pi, sin, sqrt
from pathlib import Path

import cairo

from segments import hex_rgb

LOGO = Path(__file__).resolve().parent / "logo" / "khamsin-logo.svg"
BACKGROUND = "#000000"

# Seconds from the first frame.
SETTLED = 1.75  # The last grain lands.
FUSE = 1.55, 2.0  # A sweep from left to right turns dots into solid shapes.
WORD = 1.85, 2.4  # The name sharpens from coarse blocks.
GLITCH = 1.98, 2.22
TAGLINE = 2.4, 2.7
LEAVE = 3.9  # The screen breaks up into blocks and shows what is behind it.
END = 4.3

WORD_BLOCKS = 14, 9, 6, 4, 2  # Block sizes for the name on a 480-pixel-high screen.
TOKENS = re.compile(r"([MLHVCSAZmlhvcsaz])|(-?(?:\d+\.?\d*|\.\d+))")
ARGUMENTS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "A": 7, "Z": 0}


def parse_path(data):
    """Turn SVG path data into ("move" | "line" | "curve" | "arc" | "close", numbers) steps in absolute coordinates."""
    if TOKENS.sub("", data).strip(" ,\n\t"):
        raise ValueError(f"Unsupported path data: {data[:60]}")
    steps = []
    command, numbers = None, []
    x = y = home_x = home_y = 0
    control = None  # The previous curve's second control point, which S mirrors.

    def add(values):
        nonlocal x, y, home_x, home_y, control
        kind = command.upper()
        dx, dy = (x, y) if command.islower() else (0, 0)
        mirrored = (2 * x - control[0], 2 * y - control[1]) if control else (x, y)
        control = None
        if kind == "A":
            steps.append(("arc", (x, y, values[0], bool(values[3]), bool(values[4]), values[5] + dx, values[6] + dy)))
            x, y = values[5] + dx, values[6] + dy
        elif kind == "H":
            x = values[0] + dx
            steps.append(("line", (x, y)))
        elif kind == "V":
            y = values[0] + dy
            steps.append(("line", (x, y)))
        else:
            points = [(px + dx, py + dy) for px, py in zip(values[::2], values[1::2])]
            if kind in "CS":
                if kind == "S":
                    points.insert(0, mirrored)
                control = points[1]
                steps.append(("curve", tuple(number for point in points for number in point)))
            else:
                steps.append(("move" if kind == "M" else "line", points[0]))
            x, y = points[-1]
            if kind == "M":
                home_x, home_y = x, y

    for letter, number in TOKENS.findall(data):
        if letter:
            if numbers:
                break
            command = letter
            if letter in "Zz":
                steps.append(("close", ()))
                x, y, control = home_x, home_y, None
        else:
            numbers.append(float(number))
            if command is None or command in "Zz":
                break
            if len(numbers) == ARGUMENTS[command.upper()]:
                add(numbers)
                numbers = []
                command = {"M": "L", "m": "l"}.get(command, command)  # Extra pairs after a move are lines.
    if numbers:
        raise ValueError(f"Wrong number of values in path data: {data[:60]}")
    return steps


def arc_center(x1, y1, radius, large, sweep, x2, y2):
    """Find the center of a circular SVG arc, and a radius that reaches both ends."""
    half = hypot(x2 - x1, y2 - y1) / 2
    radius = max(radius, half)
    offset = sqrt(radius * radius - half * half) / (2 * half)
    if large == sweep:
        offset = -offset
    return (x1 + x2) / 2 - offset * (y2 - y1), (y1 + y2) / 2 + offset * (x2 - x1), radius


def trace(cr, steps):
    """Add a parsed path to a Cairo context."""
    for kind, values in steps:
        if kind == "move":
            cr.move_to(*values)
        elif kind == "line":
            cr.line_to(*values)
        elif kind == "curve":
            cr.curve_to(*values)
        elif kind == "close":
            cr.close_path()
        else:
            x1, y1, _, _, sweep, x2, y2 = values
            cx, cy, radius = arc_center(*values)
            turn = cr.arc if sweep else cr.arc_negative
            turn(cx, cy, radius, atan2(y1 - cy, x1 - cx), atan2(y2 - cy, x2 - cx))


class Logo:
    """The logo's shapes, grouped by the ids in the SVG file."""

    def __init__(self, path=LOGO):
        root = ElementTree.parse(path).getroot()
        self.x, self.y, self.width, self.height = map(float, root.get("viewBox").split())
        self.parts = {"mark": [], "wordmark": [], "tagline": []}
        self.collect(root, None, None)

    def collect(self, element, part, fill):
        fill = element.get("fill", fill)
        if element.get("id") in self.parts:
            part = element.get("id")
        if element.tag.endswith("}path") and part:
            rule = cairo.FILL_RULE_EVEN_ODD if element.get("fill-rule") == "evenodd" else cairo.FILL_RULE_WINDING
            self.parts[part].append((hex_rgb(fill), rule, parse_path(element.get("d"))))
        for child in element:
            self.collect(child, part, fill)

    def draw(self, cr, part, alpha=1):
        for color, rule, steps in self.parts[part]:
            cr.new_path()
            trace(cr, steps)
            cr.set_fill_rule(rule)
            cr.set_source_rgba(*color, alpha)
            cr.fill()
        cr.set_fill_rule(cairo.FILL_RULE_WINDING)


def progress(time, span):
    start, end = span
    return min(1.0, max(0.0, (time - start) / (end - start)))


class Splash:
    """The animation laid out for one screen size. Draw it at any time from 0 to END."""

    def __init__(self, width, height, logo=None):
        self.width, self.height = width, height
        self.logo = logo or Logo()
        self.scale = min(width * 0.9 / self.logo.width, height * 0.86 / self.logo.height)
        self.left = (width - self.logo.width * self.scale) / 2
        self.top = (height - self.logo.height * self.scale) / 2
        self.unit = self.scale / 0.547  # 1 on an 800 x 480 screen.
        self.cell = max(2, round(4 * self.unit))
        self.random = random.Random(5)
        self.grains = self.make_grains()
        self.gusts = [self.make_gust() for _ in range(170)]
        self.blocks = [self.pixelated_word(max(2, round(size * self.unit))) for size in WORD_BLOCKS]
        self.leaving = self.make_leaving()

    def place(self, cr):
        """Draw in the logo's own coordinates."""
        cr.translate(self.left, self.top)
        cr.scale(self.scale, self.scale)
        cr.translate(-self.logo.x, -self.logo.y)

    def sample(self, part, size):
        """Render one part of the logo with one pixel per block."""
        columns, rows = -(-self.width // size), -(-self.height // size)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, columns, rows)
        cr = cairo.Context(surface)
        cr.scale(1 / size, 1 / size)
        self.place(cr)
        self.logo.draw(cr, part)
        surface.flush()
        return surface

    def make_grains(self):
        """One grain for each cell the mark covers, with its flight path and landing time."""
        surface = self.sample("mark", self.cell)
        columns, rows, stride = surface.get_width(), surface.get_height(), surface.get_stride()
        pixels = memoryview(surface.get_data()).cast("I")
        covered = []
        for row in range(rows):
            for column in range(columns):
                pixel = pixels[row * stride // 4 + column]
                alpha = pixel >> 24
                if alpha > 110:
                    color = tuple(min(255, (pixel >> shift & 255) * 255 // alpha) / 255 for shift in (16, 8, 0))
                    covered.append((column * self.cell, row * self.cell, color))
        colors = [color for color, _, _ in self.logo.parts["mark"]]
        first = min(x for x, _, _ in covered)
        span = max(x for x, _, _ in covered) - first
        groups = {}
        for x, y, color in covered:
            # Blended edges take the nearest logo color, so each color can be filled in one go.
            color = min(colors, key=lambda choice: sum((a - b) ** 2 for a, b in zip(choice, color)))
            flight = self.random.uniform(0.55, 0.85)
            lands = flight + (SETTLED - 0.85) * (0.72 * (x - first) / span + 0.28 * self.random.random())
            groups.setdefault(color, []).append((
                x, y, lands - flight, flight,
                x + self.random.uniform(0.05, 0.6) * self.width,  # Starts past the left edge.
                self.random.gauss(0, 0.16) * self.height,
                self.random.uniform(0, 2 * pi), self.random.uniform(6, 26) * self.unit))
        return groups

    def make_gust(self):
        """Loose sand that blows past and never settles."""
        depth = self.random.random()
        return (self.random.uniform(-0.25, 1.35), self.random.random() * self.height,
                self.random.uniform(0.7, 1.4) * self.width, depth, self.random.uniform(0, 2 * pi))

    def pixelated_word(self, size):
        return size, self.sample("wordmark", size)

    def make_leaving(self):
        size = max(8, round(20 * self.unit))
        columns, rows = -(-self.width // size), -(-self.height // size)
        return size, [(column * size, row * size, 0.6 * column / columns + 0.4 * self.random.random())
                      for row in range(rows) for column in range(columns)]

    def draw(self, cr, time):
        cr.set_source_rgb(*hex_rgb(BACKGROUND))
        cr.paint()
        self.draw_gusts(cr, time)
        glitch = GLITCH[0] <= time < GLITCH[1]
        if glitch:
            self.draw_glitched(cr, time)
        else:
            self.draw_logo(cr, time)
        tagline = progress(time, TAGLINE)
        if tagline:
            cr.save()
            self.place(cr)
            self.logo.draw(cr, "tagline", tagline * 0.85)
            cr.restore()
        if time > LEAVE:
            self.draw_leaving(cr, progress(time, (LEAVE, END)))

    def draw_logo(self, cr, time):
        fused = progress(time, FUSE)
        edge = self.left + self.logo.width * self.scale * fused
        if fused < 1:
            cr.save()
            if fused:
                cr.rectangle(edge, 0, self.width, self.height)
                cr.clip()
            self.draw_grains(cr, time)
            cr.restore()
        if fused:
            cr.save()
            if fused < 1:
                cr.rectangle(0, 0, edge, self.height)
                cr.clip()
            self.place(cr)
            self.logo.draw(cr, "mark")
            cr.restore()
        self.draw_word(cr, time)

    def draw_grains(self, cr, time):
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        size = self.cell - 1
        stretch = 9 * self.unit
        for color, grains in self.grains.items():
            cr.set_source_rgb(*color)
            for x, y, starts, flight, distance, rise, phase, sway in grains:
                part = (time - starts) / flight
                if part >= 1:
                    cr.rectangle(x, y, size, size)
                elif part > 0:
                    left = (1 - part) ** 3
                    x -= distance * left
                    if x > -20:
                        y += rise * left + sway * left * sin(phase + part * 8)
                        cr.rectangle(x, y, size + stretch * (1 - part) ** 2, size)
            cr.fill()
        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)

    def draw_gusts(self, cr, time):
        strength = 1 - progress(time, (1.2, 2.3))
        if not strength:
            return
        strength = min(strength, time / 0.2)
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        for start, y, speed, depth, phase in self.gusts:
            x = (start - 0.9) * self.width + speed * time
            if 0 <= x < self.width:
                size = (1 + 2 * depth) * self.unit
                cr.set_source_rgba(1, 0.47 + 0.2 * depth, 0, strength * (0.2 + 0.45 * depth))
                cr.rectangle(x, y + 10 * self.unit * sin(phase + time * 3), size * 4, max(1, size))
                cr.fill()
        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)

    def draw_word(self, cr, time):
        sharp = progress(time, WORD)
        if not sharp:
            return
        cr.save()
        if sharp < 1:
            size, surface = self.blocks[int(sharp * len(self.blocks))]
            cr.scale(size, size)
            cr.set_source_surface(surface)
            cr.get_source().set_filter(cairo.FILTER_NEAREST)
            cr.paint()
        else:
            self.place(cr)
            self.logo.draw(cr, "wordmark")
        cr.restore()

    def draw_glitched(self, cr, time):
        """Shift a few horizontal slices sideways, changing every few hundredths of a second."""
        noise = random.Random(int(time / 0.05))
        cuts = sorted({0, self.height, *(noise.randrange(0, self.height, self.cell * 2) for _ in range(9))})
        for top, bottom in zip(cuts, cuts[1:]):
            shift = noise.choice((0, 0, 0, -1, 1)) * noise.randint(1, 5) * self.cell
            cr.save()
            cr.rectangle(0, top, self.width, bottom - top)
            cr.clip()
            cr.translate(shift, 0)
            self.draw_logo(cr, time)
            cr.restore()

    def draw_leaving(self, cr, gone):
        size, blocks = self.leaving
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        for x, y, when in blocks:
            if when <= gone:
                cr.rectangle(x, y, size, size)
        cr.fill()
        cr.restore()
