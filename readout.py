"""Drawn widgets: the seven-segment temperature readout, the hold progress bar and the boot screen."""

from math import pi

import cairo
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

import segments as seg
from oven_state import in_unit
from splash import END, LEAVE, Splash

GLOW_STROKES = ((0.10, 0.08), (0.06, 0.12), (0.03, 0.18))  # (width per digit height, opacity)
BAR_TROUGH = "#1e2328"
BAR_DASH = "#4a535c"
BAR_GAP = 4
BAR_RADIUS = 8
HEADLINES = {"DONE": "#2be05a", "COOL": "#38c6ff", "FAULT": "#ff5548"}  # Match the borders in style.css.
HEADLINE_FILL = 0.85  # Leaves some air around the word.


def outline(cr, points):
    cr.move_to(*points[0])
    for point in points[1:]:
        cr.line_to(*point)
    cr.close_path()


def rounded(cr, x, y, width, height, radius):
    radius = max(0, min(radius, width / 2, height / 2))
    cr.new_sub_path()
    cr.arc(x + width - radius, y + radius, radius, -pi / 2, 0)
    cr.arc(x + width - radius, y + height - radius, radius, 0, pi / 2)
    cr.arc(x + radius, y + height - radius, radius, pi / 2, pi)
    cr.arc(x + radius, y + radius, radius, pi, 3 * pi / 2)
    cr.close_path()


def select_font(cr, font):
    weight = cairo.FONT_WEIGHT_NORMAL if font == "VT323" else cairo.FONT_WEIGHT_BOLD
    cr.select_font_face(font, cairo.FONT_SLANT_NORMAL, weight)


def show_bold(cr, text, font_size, font):
    """VT323 has no bold, so draw it twice, slightly apart, to match the stylesheet."""
    if font != "VT323":
        cr.show_text(text)
        return
    x, y = cr.get_current_point()
    cr.show_text(text)
    cr.move_to(x + max(1, font_size * 0.03), y)
    cr.show_text(text)


class SegmentReadout(Gtk.DrawingArea):
    """Three fixed, right-aligned digit slots with unlit segments drawn as dark ghosts."""

    def __init__(self, theme=seg.AMBER):
        super().__init__(hexpand=True, vexpand=True)
        self.theme = theme
        self.value = None
        self.stale = False
        self.unit = "C"
        self.style = "Segments"
        self.font = "VT323"
        self.set_size_request(240, 90)
        self.set_draw_func(self.draw)

    def update(self, value, stale):
        if (value, stale) != (self.value, self.stale):
            self.value, self.stale = value, stale
            self.queue_draw()

    def restyle(self, theme, style, unit, font):
        self.font = font
        self.theme, self.style, self.unit = theme, style, unit
        self.queue_draw()

    def draw_text(self, cr, width, height, color):
        """Draw the reading in the interface font, right-aligned so the last digit stays put."""
        text = "—" if self.value is None else str(in_unit(self.value, self.unit))
        unit = f"°{self.unit}"
        select_font(cr, self.font)
        cr.set_font_size(100)
        widest, digit = cr.text_extents("000").x_advance, cr.text_extents("0")
        unit_width = cr.text_extents("°C").x_advance * 0.3
        size = min((width - 8) / (widest + 10 + unit_width), (height - 12) / digit.height)
        if size <= 0:
            return
        cr.set_source_rgb(*color)
        cr.set_font_size(100 * size)
        baseline = height / 2 - (digit.y_bearing + digit.height / 2) * size
        cr.move_to(4 + widest * size - cr.text_extents(text).x_advance, baseline)
        show_bold(cr, text, 100 * size, self.font)
        cr.set_font_size(30 * size)
        top = baseline + digit.y_bearing * size
        cr.move_to(4 + (widest + 10) * size, top - cr.text_extents(unit).y_bearing)
        show_bold(cr, unit, 30 * size, self.font)

    def draw(self, _area, cr, width, height):
        lit = seg.hex_rgb(self.theme.stale if self.stale else self.theme.lit)
        if self.style == "Text":
            self.draw_text(cr, width, height, lit)
            return
        unit = f"°{self.unit}"
        select_font(cr, self.font)
        cr.set_font_size(100)
        # The wider unit sets the size, so switching units never resizes the digits.
        unit_per_height = cr.text_extents("°C").x_advance / 100 * seg.UNIT_SIZE
        size = seg.fit_height(width, height, unit_per_height)
        if size < 1:
            return
        top = (height - size) / 2
        lean = seg.SLANT * size
        polygons = seg.segment_polygons(size)
        glow = None if self.stale else seg.hex_rgb(self.theme.glow)
        text = seg.slot_text(None if self.value is None else in_unit(self.value, self.unit))

        def digit_space(slot):
            # Slant the digit so its top leans right and its bottom-left corner stays in the cell.
            x = seg.PAD * size + slot * (seg.WIDTH + seg.GAP) * size
            cr.save()
            cr.transform(cairo.Matrix(1, 0, -seg.SLANT, 1, x + lean, top))

        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_source_rgb(*seg.hex_rgb(self.theme.ghost))
        for slot in range(seg.SLOTS):
            digit_space(slot)
            for points in polygons.values():
                outline(cr, points)
            cr.fill()
            cr.restore()

        for slot, character in enumerate(text):
            shape = [polygons[name] for name in seg.DIGITS.get(character, "")]
            if not shape:
                continue
            digit_space(slot)
            if glow:
                for stroke, opacity in GLOW_STROKES:
                    cr.set_source_rgba(*glow, opacity)
                    cr.set_line_width(stroke * size)
                    for points in shape:
                        outline(cr, points)
                    cr.stroke()
            cr.set_source_rgb(*lit)
            for points in shape:
                outline(cr, points)
            cr.fill()
            cr.restore()

        cr.set_font_size(seg.UNIT_SIZE * size)
        extents = cr.text_extents(unit)
        digits = seg.SLOTS * seg.WIDTH + (seg.SLOTS - 1) * seg.GAP
        cr.move_to((seg.PAD + digits + seg.SLANT + seg.UNIT_SPACE) * size, top - extents.y_bearing)
        cr.set_source_rgb(*lit)
        show_bold(cr, unit, seg.UNIT_SIZE * size, self.font)


class Headline(Gtk.DrawingArea):
    """One large word that reads from across the room."""

    def __init__(self, text="DONE"):
        super().__init__(hexpand=True)
        self.text = text
        self.font = "VT323"
        self.set_draw_func(self.draw)

    def update(self, text):
        self.text = text
        self.queue_draw()

    def restyle(self, font):
        self.font = font
        self.queue_draw()

    def draw(self, _area, cr, width, height):
        select_font(cr, self.font)
        cr.set_font_size(100)
        ink = cr.text_extents(self.text)
        if not ink.width or not ink.height:
            return
        # The 3 is for show_bold.
        size = min(width / (ink.width + 3), height / ink.height) * HEADLINE_FILL
        cr.set_source_rgb(*seg.hex_rgb(HEADLINES[self.text]))
        cr.set_font_size(100 * size)
        cr.move_to((width - (ink.width + 3) * size) / 2 - ink.x_bearing * size,
                   (height - ink.height * size) / 2 - ink.y_bearing * size)
        show_bold(cr, self.text, 100 * size, self.font)


class HoldBar(Gtk.DrawingArea):
    """Full-width hold bar: one segment per hold, a dashed slot while warming up, or an empty trough."""

    def __init__(self, theme=seg.AMBER):
        super().__init__(hexpand=True)
        self.theme = theme
        self.state = ("empty",)
        self.set_size_request(-1, 26)
        self.set_draw_func(self.draw)

    def restyle(self, theme):
        self.theme = theme
        self.queue_draw()

    def update(self, mode, weights=(), stage=0, fraction=0.0):
        state = (mode, tuple(weights), stage, round(fraction, 4))
        if state != self.state:
            self.state = state
            self.queue_draw()

    def draw(self, _area, cr, width, height):
        mode, *rest = self.state
        if mode == "waiting":
            cr.set_source_rgb(*seg.hex_rgb(BAR_DASH))
            cr.set_line_width(2)
            cr.set_dash([7, 5])
            rounded(cr, 1, 1, width - 2, height - 2, BAR_RADIUS)
            cr.stroke()
            return
        if mode != "progress":
            cr.set_source_rgb(*seg.hex_rgb(BAR_TROUGH))
            rounded(cr, 0, 0, width, height, BAR_RADIUS)
            cr.fill()
            return

        weights, stage, fraction = rest
        fill = seg.hex_rgb(self.theme.bar)
        space = width - BAR_GAP * (len(weights) - 1)
        x = 0
        for index, weight in enumerate(weights, start=1):
            span = space * weight / sum(weights)
            cr.set_source_rgb(*seg.hex_rgb(BAR_TROUGH))
            rounded(cr, x, 0, span, height, BAR_RADIUS)
            cr.fill()
            done = 1.0 if index < stage else fraction if index == stage else 0.0
            if done > 0:
                # Finished holds stay filled but dimmed, so the current hold stands out.
                cr.set_source_rgba(*fill, 0.45 if index < stage else 1.0)
                rounded(cr, x, 0, span * done, height, BAR_RADIUS)
                cr.fill()
            x += span + BAR_GAP


class BootScreen(Gtk.DrawingArea):
    """Play the boot animation once over the dashboard, then call finished."""

    LONGEST_STEP = 0.05  # A slow first frame delays the animation instead of skipping part of it.

    def __init__(self, finished):
        super().__init__(hexpand=True, vexpand=True)
        self.finished = finished
        self.splash = None
        self.time = 0
        self.last_frame = None
        self.set_draw_func(self.draw)
        self.add_tick_callback(self.advance)

    def leave(self):
        """Skip to the exit."""
        self.time = max(self.time, LEAVE)

    def advance(self, _widget, clock):
        now = clock.get_frame_time() / 1_000_000
        if self.last_frame is not None:
            self.time += min(now - self.last_frame, self.LONGEST_STEP)
        self.last_frame = now
        if self.time >= END:
            GLib.idle_add(self.finished)  # Not from here: this removes the widget GTK is updating.
            return GLib.SOURCE_REMOVE
        self.queue_draw()
        return GLib.SOURCE_CONTINUE

    def draw(self, _widget, cr, width, height):
        # Built here rather than at startup, so a problem with the logo can never stop the oven's controls from opening.
        if self.splash is None or (self.splash.width, self.splash.height) != (width, height):
            self.splash = Splash(width, height)
        self.splash.draw(cr, self.time)
