"""Drawn widgets: the seven-segment temperature readout and the hold progress bar."""

from math import pi

import cairo
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

import segments as seg

UNIT = "°C"
UNIT_FONT = "DejaVu Sans"
GLOW_STROKES = ((0.10, 0.08), (0.06, 0.12), (0.03, 0.18))  # (width per digit height, opacity)
BAR_TROUGH = "#1e2328"
BAR_DASH = "#4a535c"
BAR_GAP = 4
BAR_RADIUS = 8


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


class SegmentReadout(Gtk.DrawingArea):
    """Three fixed, right-aligned digit slots with unlit segments drawn as dark ghosts."""

    def __init__(self, theme=seg.AMBER):
        super().__init__(hexpand=True, vexpand=True)
        self.theme = theme
        self.value = None
        self.stale = False
        self.set_size_request(240, 90)
        self.set_draw_func(self.draw)

    def update(self, value, stale):
        if (value, stale) != (self.value, self.stale):
            self.value, self.stale = value, stale
            self.queue_draw()

    def draw(self, _area, cr, width, height):
        cr.select_font_face(UNIT_FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(100)
        unit_per_height = cr.text_extents(UNIT).x_advance / 100 * seg.UNIT_SIZE
        size = seg.fit_height(width, height, unit_per_height)
        if size < 1:
            return
        top = (height - size) / 2
        lean = seg.SLANT * size
        polygons = seg.segment_polygons(size)
        lit = seg.hex_rgb(self.theme.stale if self.stale else self.theme.lit)
        glow = None if self.stale else seg.hex_rgb(self.theme.glow)
        text = seg.slot_text(self.value)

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
        extents = cr.text_extents(UNIT)
        digits = seg.SLOTS * seg.WIDTH + (seg.SLOTS - 1) * seg.GAP
        cr.move_to((seg.PAD + digits + seg.SLANT + seg.UNIT_SPACE) * size, top - extents.y_bearing)
        cr.set_source_rgb(*lit)
        cr.show_text(UNIT)


class HoldBar(Gtk.DrawingArea):
    """Full-width hold bar: one segment per hold, a dashed slot while warming up, or an empty trough."""

    def __init__(self, theme=seg.AMBER):
        super().__init__(hexpand=True)
        self.theme = theme
        self.state = ("empty",)
        self.set_size_request(-1, 26)
        self.set_draw_func(self.draw)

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
