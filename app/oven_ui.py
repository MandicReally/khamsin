#!/usr/bin/env python3
"""Full-screen GTK prototype for an oven touchscreen."""

import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic

from appearance import COLORS, STYLES, stylesheet, use_bundled_fonts

use_bundled_fonts()

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango

import display
import mainsail_theme
import preferences
from alerts import QUIET, Alerts
from manual_entry import PRESETS, ManualEntry
from moonraker import MoonrakerOven, Settings
from menu_ui import MenuPages
from oven_state import clock_time, degrees, duration, in_unit
from readout import BootScreen, HoldBar, SegmentReadout
from segments import bar_weights
from simulation import SCENES, OvenSimulation
from widgets import Background, box, button, label, mark_selected, on_hold, scroller, stack

DIM_PERCENT = 5
LOWEST_BRIGHTNESS = 10  # The slider goes no lower, so anything below this is a dimmed screen.
OFFLINE_PHASES = {"Disconnected", "Access denied"}
BOOT_PHASES = {*QUIET, *OFFLINE_PHASES, "Connecting"}  # Anything else ends the boot screen at once.


def countdown(seconds):
    if seconds >= 3600:
        return duration((seconds + 59) // 60)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes}m {seconds:02d}s" if minutes else f"{seconds}s"


def profile_summary(profile, unit="C"):
    if not profile.holds:
        return profile.kind
    targets = " / ".join(str(in_unit(hold.target, unit)) for hold in profile.holds)
    if len(profile.holds) > 1:
        parts = profile.kind, f"{targets} °{unit}", f"{len(profile.holds)} holds"
    else:
        parts = profile.kind, f"{targets} °{unit}", f"{duration(profile.holds[0].minutes)} hold"
    return " · ".join(part for part in parts if part)


class OvenWindow(MenuPages, Gtk.ApplicationWindow):
    def __init__(self, app, options):
        super().__init__(application=app, title="Filament oven")
        self.app = app
        self.preferences = preferences.load()
        self.cycles = []
        self.background = Background()
        self.alerts = Alerts()
        self.last_touch = self.bright_since = monotonic()
        self.locked = False
        self.dimmed = False
        self.windowed = options.windowed
        self.fitted = None
        self.set_default_size(*options.size)
        size = self.fit_screen() or options.size
        self.live = options.moonraker is not None
        if self.live:
            self.oven = MoonrakerOven(options.moonraker, options.enable_controls)
        else:
            self.oven = OvenSimulation()
            self.oven.load_scene(options.scene or "idle")
        self.layout = None
        self.portrait = None
        self.layout_changes = []
        self.previous_state = None

        self.root = box(vertical=True, style="screen")
        self.overlay = Gtk.Overlay()
        self.overlay.set_child(self.root)
        self.set_child(self.overlay)
        self.boot = None
        if not options.scene:
            self.boot = BootScreen(self.end_boot)
            self.overlay.add_overlay(self.boot)
        self.header = self.make_header()
        self.root.append(self.header)
        self.pages = Gtk.Stack(hhomogeneous=False, vhomogeneous=False, vexpand=True)
        self.pages.add_named(self.make_dashboard(), "dashboard")
        self.pages.add_named(self.make_picker(), "profiles")
        self.pages.add_named(self.make_manual_heat(), "heat")
        self.add_menu_pages()
        self.root.append(self.pages)
        self.set_layout(*size)
        self.theme_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), self.theme_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.apply_preferences()
        self.set_backlight(self.normal_brightness())
        if self.live:
            self.background.run(lambda *_: None, mainsail_theme.MainsailTheme(self.oven.client).update)

        touches = Gtk.GestureClick()
        touches.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        touches.connect("pressed", self.on_touch)
        self.add_controller(touches)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        self.connect("close-request", self.on_close)
        self.set_locked(bool(self.preferences.lock_minutes))
        self.refresh()
        self.refresh_source = GLib.timeout_add(100, self.refresh)
        if options.hide_cursor:
            self.set_cursor_from_name("none")
        if not options.windowed:
            self.fullscreen()

    def fit_screen(self, size=None):
        """Size the window to the screen. Without a window manager, nothing else does it after a rotation."""
        if self.windowed:
            return None
        if size is None:
            try:
                size = display.screen_size()
            except display.DisplayError:
                return None
        # A full-screen window already on screen keeps its old size. Hidden and out of full screen, it takes the new one.
        shown = self.get_visible()
        if shown:
            self.set_visible(False)
            self.unfullscreen()
        self.set_default_size(*size)
        if shown:
            self.set_visible(True)
            self.fullscreen()
        return size

    def follow_screen(self):
        """Fit the window again once GTK sees the screen turn. It hears of a rotation a moment after xrandr makes it."""
        monitors = self.get_display().get_monitors()
        # A window not yet laid out (0 wide) would not take the new size either.
        if self.windowed or not self.get_width() or not monitors.get_n_items():
            return
        area = monitors.get_item(0).get_geometry()
        screen = (area.width, area.height)
        # Once per screen size, so a window that cannot shrink that far is not refitted over and over.
        if screen != (self.get_width(), self.get_height()) and screen != self.fitted:
            self.fitted = screen
            self.fit_screen(screen)

    def when_portrait(self, change):
        """Call change(portrait) now, and again whenever the screen turns between portrait and landscape."""
        self.layout_changes.append(change)
        change(bool(self.portrait))

    def end_boot(self):
        if self.boot:
            self.overlay.remove_overlay(self.boot)
            self.boot = None

    def make_header(self):
        header = box(spacing=12, style="header")
        status = box(spacing=7)
        self.link_dot = label("●", "link-dot")
        self.link = label(style="link")
        status.append(self.link_dot)
        status.append(self.link)
        header.append(status)
        # Readings chosen for the top bar. Empty, it still keeps the clock and menu at the right.
        # On a narrow screen the readings shorten to fit, never the clock.
        self.top_temperatures = label(style="top-temperatures")
        self.top_temperatures.set_hexpand(True)
        self.top_temperatures.set_xalign(0.5)
        self.top_temperatures.set_ellipsize(Pango.EllipsizeMode.END)
        header.append(self.top_temperatures)
        if not self.live:
            header.append(self.make_simulation_menu())
        self.clock = label(style="clock")
        header.append(self.clock)
        self.menu = button("☰", lambda _: self.show_page("menu"), "menu")
        self.menu.set_tooltip_text("Menu")
        header.append(self.menu)
        return header

    def make_simulation_menu(self):
        modes = Gtk.MenuButton(label="Simulation", always_show_arrow=True)
        modes.add_css_class("simulation")
        menu = Gtk.Popover()
        scenarios = Gtk.Grid(column_spacing=6, row_spacing=6, column_homogeneous=True)
        scenarios.add_css_class("scenarios")
        for index, (scene, name) in enumerate(SCENES):
            choice = button(name, lambda _, scene=scene: self.set_scene(scene, menu), "scenario")
            scenarios.attach(choice, index % 2, index // 2, 1, 1)
        self.reconnect = button("Reconnect", lambda _: self.set_scene("reconnect", menu), "scenario")
        scenarios.attach(self.reconnect, 0, (len(SCENES) + 1) // 2, 2, 1)
        menu.set_child(scenarios)
        modes.set_popover(menu)
        modes.set_valign(Gtk.Align.CENTER)
        return modes

    def make_dashboard(self):
        dashboard = box(vertical=True, style="page")
        dashboard.append(self.make_chamber())
        dashboard.append(self.make_job())

        self.pick_row = box(style="actions")
        dashboard.append(self.pick_row)
        actions = box(style="actions")
        self.pick = button("", self.show_profiles, "action")
        self.pick.add_css_class("pick")
        self.pick.set_hexpand(True)
        content = box(spacing=10)
        chosen = box(vertical=True)
        chosen.set_hexpand(True)
        chosen.set_valign(Gtk.Align.CENTER)
        chosen.append(label("Profile", "caption"))
        self.pick_name = label(style="pick-name")
        self.pick_name.set_ellipsize(Pango.EllipsizeMode.END)
        chosen.append(self.pick_name)
        content.append(chosen)
        chevron = label("›", "chevron")
        chevron.set_valign(Gtk.Align.CENTER)
        content.append(chevron)
        self.pick.set_child(content)
        self.start = button("Start", self.start_or_resume, "start")
        self.stop = button("Stop", lambda _: self.run_command(self.oven.stop), "stop")
        self.start.add_css_class("action")
        self.stop.add_css_class("action")
        self.unlock = self.unlock_button()
        actions.append(self.unlock)
        actions.append(self.pick)
        actions.append(self.start)
        actions.append(self.stop)
        dashboard.append(actions)

        def place_pick(portrait):
            target = self.pick_row if portrait else actions
            if self.pick.get_parent() is not target:
                self.pick.get_parent().remove(self.pick)
                if portrait:
                    self.pick_row.append(self.pick)
                else:
                    actions.insert_child_after(self.pick, self.unlock)
            self.pick_row.set_visible(portrait and not self.locked)
            for widget in (self.start, self.stop):
                widget.set_hexpand(portrait)

        self.when_portrait(place_pick)
        return dashboard

    def make_chamber(self):
        self.chamber = box(spacing=12, style="card")
        self.chamber.add_css_class("chamber")
        self.chamber.set_vexpand(True)
        self.readout = SegmentReadout()
        self.chamber.append(self.readout)

        side = box(vertical=True, spacing=4)
        side.set_halign(Gtk.Align.END)
        heading = box(spacing=8)
        heading.set_halign(Gtk.Align.END)
        self.heater_title = self.oven.settings.temperature_label if self.live else "Chamber"
        self.readout_title = label(self.heater_title, "caption")
        self.readout_title.add_css_class("readout-title")
        self.readout_title.set_ellipsize(Pango.EllipsizeMode.END)
        heading.append(self.readout_title)
        self.stale = label("STALE", "stale")
        heading.append(self.stale)
        side.append(heading)
        # The heater's own reading, shown when the big number is another sensor.
        self.heater_reading = label(style="heater-reading")
        self.heater_reading.set_halign(Gtk.Align.END)
        side.append(self.heater_reading)
        spacer = box()
        side.append(spacer)
        content = box(vertical=True)
        content.set_valign(Gtk.Align.CENTER)
        self.target_caption = label("Target", "caption")
        self.target_caption.set_halign(Gtk.Align.END)
        content.append(self.target_caption)
        self.target = label(style="target")
        self.target.set_halign(Gtk.Align.END)
        content.append(self.target)
        self.target_button = button("", self.show_manual_heat, "target-button")
        self.target_button.set_child(content)
        side.append(self.target_button)
        self.chamber.append(side)

        def arrange(portrait):
            stack(self.chamber, portrait)
            stack(side, not portrait)
            side.set_halign(Gtk.Align.FILL if portrait else Gtk.Align.END)
            side.set_valign(Gtk.Align.END if portrait else Gtk.Align.FILL)
            spacer.set_hexpand(portrait)
            spacer.set_vexpand(not portrait)
            for widget in (heading, self.heater_reading):
                widget.set_valign(Gtk.Align.CENTER if portrait else Gtk.Align.FILL)

        self.when_portrait(arrange)
        return self.chamber

    def make_job(self):
        job = box(vertical=True, spacing=6, style="card")
        job.add_css_class("job")
        heading = box(spacing=12)
        names = box(spacing=12)
        names.set_hexpand(True)
        self.recipe = label(style="recipe")
        self.recipe.set_ellipsize(Pango.EllipsizeMode.END)
        self.recipe_summary = label(style="summary")
        self.recipe_summary.set_ellipsize(Pango.EllipsizeMode.END)
        self.recipe_summary.set_hexpand(True)
        self.recipe_summary.set_valign(Gtk.Align.BASELINE)
        self.recipe.set_valign(Gtk.Align.BASELINE)
        names.append(self.recipe)
        names.append(self.recipe_summary)
        heading.append(names)
        self.phase = label(style="phase")
        self.phase.set_valign(Gtk.Align.BASELINE)
        heading.append(self.phase)
        job.append(heading)
        self.when_portrait(lambda portrait: stack(heading, portrait))

        bar = Gtk.Overlay()
        self.bar = HoldBar()
        bar.set_child(self.bar)
        self.bar_text = label(style="bar-text")
        self.bar_text.set_halign(Gtk.Align.CENTER)
        self.bar_text.set_valign(Gtk.Align.CENTER)
        bar.add_overlay(self.bar_text)
        job.append(bar)

        footer = box(spacing=16, style="footer")
        self.remaining = label(style="remaining")
        self.remaining.set_valign(Gtk.Align.BASELINE)
        footer.append(self.remaining)
        self.detail = label(style="detail")
        self.detail.set_hexpand(True)
        self.detail.set_xalign(1)
        self.detail.set_ellipsize(Pango.EllipsizeMode.END)
        self.detail.set_valign(Gtk.Align.BASELINE)
        footer.append(self.detail)
        job.append(footer)
        return job

    def make_picker(self):
        picker = box(vertical=True, style="page")
        picker.append(self.title_row("Choose profile", back="dashboard"))
        panel = box(vertical=True, style="card")
        panel.add_css_class("picker")
        panel.set_vexpand(True)
        choices = box(vertical=True, spacing=8)
        self.choices = []
        self.choice_summaries = []
        for profile in self.oven.profiles:
            row = box(vertical=True, spacing=2)
            name = label(profile.name, "recipe")
            name.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(name)
            summary = label(profile_summary(profile), "summary")
            summary.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(summary)
            self.choice_summaries.append((profile, summary))
            choice = button("", lambda _, profile=profile: self.select_profile(profile), "choice")
            choice.set_child(row)
            choices.append(choice)
            self.choices.append((profile, choice))
        panel.append(scroller(choices))
        picker.append(panel)
        return picker

    def make_manual_heat(self):
        page = box(vertical=True, style="page")
        page.append(self.title_row("Manual heat", back="dashboard"))
        body = box(spacing=10)
        body.set_vexpand(True)
        fields = box(vertical=True, spacing=8)
        fields.set_hexpand(True)
        self.entry = None
        self.entry_fields = {}
        for field, title in (("temperature", "Temperature"), ("hold", "Hold after reaching temperature")):
            content = box(vertical=True)
            content.set_valign(Gtk.Align.CENTER)
            content.append(label(title, "caption"))
            value = label(style="entry-value")
            content.append(value)
            choice = button("", lambda _, field=field: self.edit_entry(lambda: self.entry.select(field)), "entry")
            choice.set_child(content)
            choice.set_vexpand(True)
            fields.append(choice)
            self.entry_fields[field] = choice, value
        presets = box(spacing=8)
        presets.set_homogeneous(True)
        self.presets = []
        for index in range(len(PRESETS)):
            preset = button("", lambda _, index=index: self.use_preset(index), "preset")
            on_hold(preset, lambda index=index: self.save_preset(index))
            presets.append(preset)
            self.presets.append(preset)
        fields.append(presets)
        body.append(fields)

        keypad = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True, row_homogeneous=True)
        keypad.add_css_class("keypad")
        keypad.set_hexpand(True)
        keys = [(digit, digit) for digit in "123456789"] + [("Clear", "clear"), ("0", "0"), ("Delete", "back")]
        for index, (text, key) in enumerate(keys):
            widget = button(text, lambda _, key=key: self.edit_entry(lambda: self.entry.press(key)), "key")
            if not key.isdigit():
                widget.add_css_class("key-word")
            widget.set_vexpand(True)
            keypad.attach(widget, index % 3, index // 3, 1, 1)
        body.append(keypad)
        page.append(body)
        self.when_portrait(lambda portrait: stack(body, portrait))
        self.heat_action = button("", self.start_manual_heat, "start")
        self.heat_action.add_css_class("action")
        page.append(self.heat_action)
        return page

    def show_page(self, name):
        self.pages.set_visible_child_name(name)
        self.header.set_visible(name == "dashboard")
        if name == "dashboard":
            # Redraw at once, so a fault that is still present takes the screen back.
            self.previous_state = None
            self.refresh()

    def later(self, milliseconds, page, work):
        """Run work once after a delay, if the same page is still open."""
        if self.page_timer:
            GLib.source_remove(self.page_timer)

        def fire():
            self.page_timer = 0
            if self.pages.get_visible_child_name() == page:
                work()
            return GLib.SOURCE_REMOVE

        self.page_timer = GLib.timeout_add(milliseconds, fire)

    def apply_preferences(self):
        chosen = self.preferences
        css = stylesheet(chosen.style, chosen.accent_color)
        if hasattr(self.theme_provider, "load_from_string"):
            self.theme_provider.load_from_string(css)
        else:
            self.theme_provider.load_from_data(css, -1)
        for minutes, preset in zip(chosen.hold_presets, self.presets):
            preset.set_label(duration(minutes))
        self.readout.restyle(COLORS[chosen.temperature_color].readout, chosen.readout, chosen.unit,
                             STYLES[chosen.style].font)
        for word in (self.notice_word, self.fault_word):
            word.restyle(STYLES[chosen.style].font)
        self.bar.restyle(COLORS[chosen.accent_color].readout)
        for show in self.cycles:
            show()
        for profile, summary in self.choice_summaries:
            summary.set_label(profile_summary(profile, self.preferences.unit))
        self.previous_state = None

    def set_backlight(self, percent):
        try:
            self.backlight.set(percent)
        except display.DisplayError:
            return False
        return True

    def normal_brightness(self):
        """The chosen brightness. The screen may still be dim if the app stopped while it was dimmed."""
        if self.preferences.brightness is not None:
            return self.preferences.brightness
        try:
            level = self.backlight.get()
        except display.DisplayError:
            return 100
        return level if level >= LOWEST_BRIGHTNESS else 100

    def on_touch(self, gesture, *_):
        """Count touches as activity. One that wakes a dimmed screen or skips the boot screen does nothing else."""
        self.last_touch = monotonic()
        if self.boot:
            self.boot.leave()
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            return
        if self.dimmed:
            self.wake()
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def wake(self):
        """Brighten the screen and start the dimming time again. Only touches delay the lock."""
        self.bright_since = monotonic()
        if self.dimmed:
            self.dimmed = False
            self.set_backlight(self.bright_level)

    def update_dimming(self, state):
        # A notice stays bright until someone taps OK, so it can be seen from a distance.
        resting = (state.reading.phase in QUIET and not state.stale
                   and self.pages.get_visible_child_name() != "notice")
        if not resting:
            self.wake()
            return
        minutes = self.preferences.dim_minutes
        if self.dimmed or not minutes or monotonic() - max(self.last_touch, self.bright_since) < minutes * 60:
            return
        self.bright_level = self.normal_brightness()
        self.dimmed = self.set_backlight(DIM_PERCENT)

    def unlock_button(self):
        unlock = button("Hold to unlock", lambda _: None, "action")
        unlock.set_hexpand(True)
        on_hold(unlock, lambda: self.set_locked(False))
        return unlock

    def update_lock(self):
        minutes = self.preferences.lock_minutes
        if self.locked:
            if not minutes:
                self.set_locked(False)
        elif minutes and monotonic() - self.last_touch >= minutes * 60:
            self.set_locked(True)

    def set_locked(self, locked):
        """While locked, only Stop, OK and the unlock button respond."""
        self.locked = locked
        self.last_touch = monotonic()
        for widget in (self.unlock, self.fault_unlock):
            widget.set_visible(locked)
        for widget in (self.pick, self.start, self.fault_actions):
            widget.set_visible(not locked)
        self.pick_row.set_visible(bool(self.portrait) and not locked)
        self.menu.set_sensitive(not locked)
        self.previous_state = None  # Redraw the rest on the next refresh.
        if locked and self.pages.get_visible_child_name() not in {"dashboard", "fault", "notice"}:
            self.show_page("dashboard")

    def restart_app(self):
        self.app.restart = True
        self.close()

    def show_manual_heat(self, _):
        limits = self.oven.dashboard().manual
        if limits:
            self.entry = ManualEntry(limits, self.preferences.unit)
            self.show_entry()
            self.show_page("heat")

    def edit_entry(self, change):
        change()
        self.show_entry()

    def show_entry(self):
        texts = {"temperature": self.entry.temperature_text(), "hold": self.entry.hold_text()}
        for field, (choice, value) in self.entry_fields.items():
            value.set_label(texts[field])
            mark_selected(choice, self.entry.field == field)
        for minutes, preset in zip(self.preferences.hold_presets, self.presets):
            mark_selected(preset, self.entry.minutes == minutes)
        self.heat_action.set_label(self.entry.action_text())
        self.heat_action.set_sensitive(not self.entry.problem())

    def use_preset(self, index):
        self.edit_entry(lambda: self.entry.preset(self.preferences.hold_presets[index]))

    def save_preset(self, index):
        """Store the hold time on screen in the button being held."""
        if 1 <= self.entry.minutes <= self.entry.limits.max_minutes:
            presets = list(self.preferences.hold_presets)
            presets[index] = self.entry.minutes
            self.set_preference(hold_presets=tuple(presets))
            self.show_entry()

    def start_manual_heat(self, _):
        if not self.entry.problem():
            self.oven.heat(self.entry.target, self.entry.minutes)
            self.show_page("dashboard")
            self.refresh()

    def show_profiles(self, _):
        selected = self.oven.dashboard().profile
        for profile, choice in self.choices:
            mark_selected(choice, profile == selected)
        self.show_page("profiles")

    def select_profile(self, profile):
        self.oven.choose(profile)
        self.show_page("dashboard")
        self.refresh()

    def set_scene(self, scene, menu):
        menu.popdown()
        self.show_page("dashboard")
        if scene == "reconnect":
            self.oven.reconnect()
        else:
            self.oven.load_scene(scene)
        self.refresh()

    def start_or_resume(self, _):
        # Act on what the button said when it was tapped, never on a newer state.
        resume = self.previous_state is not None and self.previous_state.can_resume
        self.run_command(self.oven.resume if resume else self.oven.start)

    def run_command(self, command):
        command()
        self.refresh()

    def on_key(self, _controller, key, _keycode, _state):
        self.last_touch = monotonic()
        if self.dimmed:
            self.wake()
            return True
        if self.boot:
            self.boot.leave()
            return True
        if key != Gdk.KEY_Escape:
            return False
        if self.pages.get_visible_child_name() != "dashboard":
            self.show_page("dashboard")
        elif self.is_fullscreen():
            self.unfullscreen()
        else:
            self.close()
        return True

    def on_close(self, _):
        GLib.source_remove(self.refresh_source)
        if self.page_timer:
            GLib.source_remove(self.page_timer)
        self.wake()
        self.background.close()
        if self.live:
            self.oven.close()
        return False

    def set_layout(self, width, height):
        if width < 610 and height >= 560:
            layout = "portrait"
        elif width < 740 or height < 440:
            layout = "compact"
        elif width >= 1050 and height >= 590:
            layout = "large"
        else:
            layout = "regular"
        if layout == self.layout:
            return
        if self.layout:
            self.root.remove_css_class(self.layout)
        self.layout = layout
        self.root.add_css_class(layout)
        portrait = layout == "portrait"
        if portrait != self.portrait:
            self.portrait = portrait
            for change in self.layout_changes:
                change(portrait)

    def refresh(self):
        self.follow_screen()
        if self.get_width():
            self.set_layout(self.get_width(), self.get_height())
        now = datetime.now()
        clock = clock_time(now, self.preferences.clock)
        if self.clock.get_label() != clock:
            self.clock.set_label(clock)
        state = self.oven.dashboard()
        if state.reading.phase not in BOOT_PHASES or state.can_stop:
            self.end_boot()
        self.update_dimming(state)
        self.update_lock()
        if state == self.previous_state:
            return GLib.SOURCE_CONTINUE
        previous, self.previous_state = self.previous_state, state
        reading, profile = state.reading, state.profile
        phase = reading.phase
        phase_style = {
            "Heating": "hot",
            "Holding": "hot",
            "Paused": "hot",
            "Cooling": "cool",
            "Complete": "cool",
            "Fault": "alarm",
            "Disconnected": "alarm",
            "Access denied": "alarm",
            "Sensor missing": "alarm",
            "Heater on": "hot",
        }.get(phase, "neutral")
        self.phase.set_css_classes(["phase", phase_style])
        self.phase.set_label(phase)
        self.show_link(state)
        self.show_temperatures(state)
        self.stale.set_visible(state.stale)
        target = reading.target
        if target is not None:
            self.target.set_label(degrees(target, self.preferences.unit))
        else:
            # A cleared target is only known while the reading is live.
            known = not state.stale and reading.temperature is not None
            self.target.set_label("Off" if known else "—")
        self.target.set_css_classes(["target"] if target is not None else ["target", "muted"])
        self.recipe.set_label(profile.name if profile else "No profile")
        self.pick_name.set_label(profile.name if profile else "None")
        hold = reading.hold
        if profile and hold and hold.stages > 1:
            summary = f"{profile.kind} · Hold {hold.stage} of {hold.stages}"
        else:
            summary = profile_summary(profile, self.preferences.unit) if profile else ""
        self.recipe_summary.set_label(summary)
        self.show_progress(state, now)

        self.pick.set_sensitive(state.can_start)
        self.start.set_label("Resume" if state.can_resume else "Start")
        self.start.set_sensitive(state.can_start or state.can_resume)
        self.stop.set_sensitive(state.can_stop)
        can_heat = state.manual is not None and not self.locked
        self.target_button.set_sensitive(can_heat)
        self.target_caption.set_label("Target ›" if can_heat else "Target")
        page = self.pages.get_visible_child_name()
        if (page == "profiles" and not state.can_start) or (page == "heat" and not state.manual):
            self.show_page("dashboard")
        if not self.live:
            self.reconnect.set_visible(state.stale)
        self.show_events(state, previous, clock)
        return GLib.SOURCE_CONTINUE

    def show_events(self, state, previous, clock):
        """Let faults, finished runs and cooled chambers take over the screen."""
        notice = self.alerts.update(state, self.preferences.finish_alert, self.preferences.cool_alert)
        page = self.pages.get_visible_child_name()
        if state.reading.phase == "Fault":
            self.show_fault(state, clock)
            # A new fault interrupts any page. After that the menu stays usable.
            new = previous is not None and previous.reading.phase != "Fault"
            if new or page == "dashboard":
                self.pages.set_visible_child_name("fault")
                self.header.set_visible(False)
        elif page == "fault":
            self.show_page("dashboard")
        elif notice:
            self.wake()
            self.show_notice(*notice, clock)
        self.notice_temperature.set_label(degrees(state.reading.temperature, self.preferences.unit)
                                          if state.reading.temperature is not None else "")

    def show_temperatures(self, state):
        """The big number, its name, the heater beside it when they differ, and the top bar."""
        unit = self.preferences.unit
        sensors = {sensor.key: sensor for sensor in state.sensors}
        heater = state.sensors[0].key if state.sensors else None
        main = sensors.get(self.preferences.main_sensor)
        if main is None or main.key == heater or main.temperature is None:
            main = None
        self.readout.update(round(main.temperature) if main else state.reading.temperature, state.stale)
        self.readout_title.set_label(main.name if main else self.heater_title)
        known = main and state.reading.temperature is not None
        self.heater_reading.set_label(
            f"{self.heater_title} {degrees(state.reading.temperature, unit)}" if known else "")
        self.heater_reading.set_visible(bool(known))
        self.oven.hold_sensor = self.preferences.hold_sensor

        # The heater is always in the readout panel, as the big number or beside it, so never up here.
        shown = [sensors[key] for key in self.preferences.top_sensors
                 if key in sensors and key not in {heater, main and main.key}]
        self.top_temperatures.set_label("   ".join(
            f"{sensor.name} {'—' if sensor.temperature is None else degrees(round(sensor.temperature), unit)}"
            for sensor in shown))

    def show_progress(self, state, now):
        reading, profile = state.reading, state.profile
        hold, planned = reading.hold, profile.holds if profile else ()
        remaining, detail, bar_text, muted = "", state.detail, "", False
        if hold:
            weights = bar_weights([step.minutes for step in planned], hold.stages)
            self.bar.update("progress", weights, hold.stage, hold.fraction)
            remaining = f"{countdown(hold.seconds_left)} left"
            if not detail:
                ends = clock_time(now + timedelta(seconds=hold.seconds_left), self.preferences.clock)
                detail = f"{int(hold.fraction * 100)}% · Ends {ends}" if hold.seconds_left else "100%"
        else:
            if reading.phase == "Heating" and reading.target is not None:
                self.bar.update("waiting")
                bar_text = f"Hold timer starts at {degrees(reading.target, self.preferences.unit)}"
            else:
                self.bar.update("empty")
            muted = True
            if state.stale:
                remaining = "—"
            elif planned:
                total = duration(sum(step.minutes for step in planned))
                remaining = f"{total} hold" if len(planned) == 1 else f"{total} of holds"
            if not detail and state.can_start:
                detail = "Ready"
            elif not detail and state.can_resume:
                detail = "Tap Resume to continue"
        self.remaining.set_label(remaining)
        self.remaining.set_css_classes(["remaining", "muted"] if muted else ["remaining"])
        self.remaining.set_visible(bool(remaining))
        self.detail.set_label(detail)
        self.detail.set_visible(bool(detail))
        self.bar_text.set_label(bar_text)
        self.bar_text.set_visible(bool(bar_text))

    def show_link(self, state):
        phase = state.reading.phase
        if state.stale or phase in OFFLINE_PHASES:
            text, style = ("Access denied" if phase == "Access denied" else "Offline"), "alarm"
        elif phase == "Connecting":
            text, style = "Connecting", "hot"
        else:
            text, style = "Connected", "ok"
        if self.live and not self.oven.enable_controls:
            text += " · Read only"
        self.link.set_label(text)
        self.link_dot.set_css_classes(["link-dot", style])


class OvenApp(Gtk.Application):
    def __init__(self, options):
        app_id = "com.mandicreally.Khamsin"
        if options.moonraker is not None:
            app_id += ".Control" if options.enable_controls else ".Monitor"
        super().__init__(application_id=app_id)
        self.restart = False
        self.options = options

    def do_activate(self):
        window = self.get_active_window()
        if window is None:
            self.prepare_display()
            window = OvenWindow(self, self.options)
        window.present()

    @staticmethod
    def prepare_display():
        rotation = preferences.load().rotation
        steps = [display.keep_awake]
        if rotation is not None:
            steps.append(lambda: display.rotate(rotation))
        for step in steps:
            try:
                step()
            except display.DisplayError as error:
                print(f"Display setup: {error}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="Run the filament oven touchscreen.")
    parser.add_argument("--windowed", action="store_true", help="Open a resizable desktop window.")
    parser.add_argument("--size", nargs=2, metavar=("WIDTH", "HEIGHT"), type=int, default=(800, 480),
                        help="Set the initial window size in GTK logical pixels.")
    parser.add_argument("--scene", choices=[scene for scene, _ in SCENES], help="Open a simulator scene.")
    parser.add_argument("--moonraker", type=Path, metavar="CONFIG", help="Read oven state using a Moonraker JSON config.")
    parser.add_argument("--enable-controls", action="store_true", help="Allow Start and Stop in Moonraker mode.")
    parser.add_argument("--hide-cursor", action="store_true", help="Hide the pointer on a touch-only display.")
    options = parser.parse_args()
    if min(options.size) <= 0:
        parser.error("--size requires a positive width and height")
    if options.moonraker and options.scene:
        parser.error("--scene is only available in the simulator")
    if options.enable_controls and not options.moonraker:
        parser.error("--enable-controls requires --moonraker")
    if options.moonraker:
        try:
            options.moonraker = Settings.load(options.moonraker)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    app = OvenApp(options)
    code = app.run([])
    if app.restart:
        os.execv(sys.executable, [sys.executable, *sys.argv])
    return code


if __name__ == "__main__":
    raise SystemExit(main())
