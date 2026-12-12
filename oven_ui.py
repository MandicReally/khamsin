#!/usr/bin/env python3
"""Full-screen GTK prototype for an oven touchscreen."""

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango

import display
from manual_entry import PRESETS, ManualEntry
from moonraker import MoonrakerOven, Settings
from oven_state import clock_time, duration
from readout import HoldBar, SegmentReadout
from segments import bar_weights
from simulation import SCENES, OvenSimulation

OFFLINE_PHASES = {"Disconnected", "Access denied"}


def box(*, vertical=False, spacing=0, style=None):
    orientation = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
    widget = Gtk.Box(orientation=orientation, spacing=spacing)
    if style:
        widget.add_css_class(style)
    return widget


def label(text="", style=None):
    widget = Gtk.Label(label=text, xalign=0)
    if style:
        widget.add_css_class(style)
    return widget


def button(text, callback, style=None):
    widget = Gtk.Button(label=text)
    if style:
        widget.add_css_class(style)
    widget.connect("clicked", callback)
    return widget


def countdown(seconds):
    if seconds >= 3600:
        return duration((seconds + 59) // 60)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes}m {seconds:02d}s" if minutes else f"{seconds}s"


def profile_summary(profile):
    if not profile.holds:
        return profile.kind
    targets = " / ".join(str(hold.target) for hold in profile.holds)
    if len(profile.holds) > 1:
        parts = profile.kind, f"{targets} °C", f"{len(profile.holds)} holds"
    else:
        parts = profile.kind, f"{targets} °C", f"{duration(profile.holds[0].minutes)} hold"
    return " · ".join(part for part in parts if part)


class OvenWindow(Gtk.ApplicationWindow):
    def __init__(self, app, options):
        super().__init__(application=app, title="Filament oven")
        self.set_default_size(*options.size)
        self.live = options.moonraker is not None
        if self.live:
            self.oven = MoonrakerOven(options.moonraker, options.enable_controls)
        else:
            self.oven = OvenSimulation()
            self.oven.load_scene(options.scene or "idle")
        self.layout = None
        self.previous_state = None

        self.root = box(vertical=True, style="screen")
        self.set_child(self.root)
        self.header = self.make_header()
        self.root.append(self.header)
        self.pages = Gtk.Stack(hhomogeneous=False, vhomogeneous=False, vexpand=True)
        self.pages.add_named(self.make_dashboard(), "dashboard")
        self.pages.add_named(self.make_picker(), "profiles")
        self.pages.add_named(self.make_manual_heat(), "heat")
        self.pages.add_named(self.make_settings(), "settings")
        self.root.append(self.pages)
        self.set_layout(*options.size)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        self.connect("close-request", self.on_close)
        self.refresh()
        self.refresh_source = GLib.timeout_add(100, self.refresh)
        if options.hide_cursor:
            self.set_cursor_from_name("none")
        if not options.windowed:
            self.fullscreen()

    def make_header(self):
        header = box(spacing=12, style="header")
        status = box(spacing=7)
        status.set_hexpand(True)
        self.link_dot = label("●", "link-dot")
        self.link = label(style="link")
        status.append(self.link_dot)
        status.append(self.link)
        header.append(status)
        if not self.live:
            header.append(self.make_simulation_menu())
        self.clock = label(style="clock")
        header.append(self.clock)
        menu = button("☰", self.show_settings, "menu")
        menu.set_tooltip_text("Settings")
        header.append(menu)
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
        actions.append(self.pick)
        actions.append(self.start)
        actions.append(self.stop)
        dashboard.append(actions)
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
        title = self.oven.settings.temperature_label if self.live else "Chamber"
        heading.append(label(title, "caption"))
        self.stale = label("STALE", "stale")
        heading.append(self.stale)
        side.append(heading)
        spacer = box()
        spacer.set_vexpand(True)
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
        return self.chamber

    def make_job(self):
        job = box(vertical=True, spacing=9, style="card")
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
        panel = box(vertical=True, style="card")
        panel.add_css_class("picker")
        panel.set_vexpand(True)
        panel.append(label("Choose profile", "picker-title"))
        choices = box(vertical=True, spacing=8)
        self.choices = []
        for profile in self.oven.profiles:
            row = box(vertical=True, spacing=2)
            name = label(profile.name, "recipe")
            name.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(name)
            row.append(label(profile_summary(profile), "summary"))
            choice = button("", lambda _, profile=profile: self.select_profile(profile), "choice")
            choice.set_child(row)
            choices.append(choice)
            self.choices.append((profile, choice))
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroll.set_child(choices)
        panel.append(scroll)
        picker.append(panel)
        back = button("Back", lambda _: self.show_page("dashboard"), "action")
        picker.append(back)
        return picker

    def make_title(self, text):
        heading = box(spacing=14, style="title-row")
        heading.append(button("‹ Back", lambda _: self.show_page("dashboard"), "back"))
        heading.append(label(text, "picker-title"))
        return heading

    def make_manual_heat(self):
        page = box(vertical=True, style="page")
        page.append(self.make_title("Manual heat"))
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
        for minutes in PRESETS:
            preset = button(duration(minutes),
                            lambda _, minutes=minutes: self.edit_entry(lambda: self.entry.preset(minutes)), "preset")
            presets.append(preset)
            self.presets.append((minutes, preset))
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
        self.heat_action = button("", self.start_manual_heat, "start")
        self.heat_action.add_css_class("action")
        page.append(self.heat_action)
        return page

    def make_settings(self):
        page = box(vertical=True, style="page")
        page.append(self.make_title("Settings"))
        row = box(spacing=16, style="card")
        names = box(vertical=True, spacing=2)
        names.set_hexpand(True)
        names.append(label("Rotate 180°", "setting"))
        self.rotation_note = label(style="summary")
        names.append(self.rotation_note)
        row.append(names)
        self.rotation = Gtk.Switch()
        self.rotation.set_valign(Gtk.Align.CENTER)
        self.rotation.connect("notify::active", self.on_rotate)
        self.setting_rotation = False
        row.append(self.rotation)
        page.append(row)
        return page

    def show_page(self, name):
        self.pages.set_visible_child_name(name)
        self.header.set_visible(name in {"dashboard", "profiles"})

    def show_manual_heat(self, _):
        limits = self.oven.dashboard().manual
        if limits:
            self.entry = ManualEntry(limits)
            self.show_entry()
            self.show_page("heat")

    def edit_entry(self, change):
        change()
        self.show_entry()

    def show_entry(self):
        texts = {"temperature": self.entry.temperature_text(), "hold": self.entry.hold_text()}
        for field, (choice, value) in self.entry_fields.items():
            value.set_label(texts[field])
            self.mark_selected(choice, self.entry.field == field)
        for minutes, preset in self.presets:
            self.mark_selected(preset, self.entry.minutes == minutes)
        self.heat_action.set_label(self.entry.action_text())
        self.heat_action.set_sensitive(not self.entry.problem())

    def start_manual_heat(self, _):
        if not self.entry.problem():
            self.oven.heat(self.entry.target, self.entry.minutes)
            self.show_page("dashboard")
            self.refresh()

    def show_settings(self, _):
        try:
            self.set_rotation(display.is_rotated())
            self.rotation.set_sensitive(True)
            self.rotation_note.set_label("Turns the picture and touch together")
        except display.DisplayError as error:
            self.rotation.set_sensitive(False)
            self.rotation_note.set_label(str(error))
        self.show_page("settings")

    def set_rotation(self, active):
        self.setting_rotation = True
        self.rotation.set_active(active)
        self.setting_rotation = False

    def on_rotate(self, switch, _):
        if self.setting_rotation:
            return
        wanted = switch.get_active()
        try:
            display.rotate(wanted)
        except display.DisplayError as error:
            self.set_rotation(not wanted)
            self.rotation_note.set_label(str(error))
            return
        try:
            display.save_rotation(wanted)
            self.rotation_note.set_label("Turns the picture and touch together")
        except OSError:
            self.rotation_note.set_label("Rotated, but the choice could not be saved")

    @staticmethod
    def mark_selected(widget, selected):
        if selected:
            widget.add_css_class("selected")
        else:
            widget.remove_css_class("selected")

    def show_profiles(self, _):
        selected = self.oven.dashboard().profile
        for profile, choice in self.choices:
            self.mark_selected(choice, profile == selected)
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

    def refresh(self):
        if self.get_width():
            self.set_layout(self.get_width(), self.get_height())
        now = datetime.now()
        clock = clock_time(now)
        if self.clock.get_label() != clock:
            self.clock.set_label(clock)
        state = self.oven.dashboard()
        if state == self.previous_state:
            return GLib.SOURCE_CONTINUE
        self.previous_state = state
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
            "Target active": "alarm",
        }.get(phase, "neutral")
        self.phase.set_css_classes(["phase", phase_style])
        self.phase.set_label(phase)
        self.show_link(state)
        self.readout.update(reading.temperature, state.stale)
        self.stale.set_visible(state.stale)
        target = reading.target
        if target is not None:
            self.target.set_label(f"{target} °C")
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
            summary = profile_summary(profile) if profile else ""
        self.recipe_summary.set_label(summary)
        self.show_progress(state, now)

        self.pick.set_sensitive(state.can_start)
        self.start.set_label("Resume" if state.can_resume else "Start")
        self.start.set_sensitive(state.can_start or state.can_resume)
        self.stop.set_sensitive(state.can_stop)
        self.target_button.set_sensitive(state.manual is not None)
        self.target_caption.set_label("Target ›" if state.manual else "Target")
        page = self.pages.get_visible_child_name()
        if (page == "profiles" and not state.can_start) or (page == "heat" and not state.manual):
            self.show_page("dashboard")
        if not self.live:
            self.reconnect.set_visible(state.stale)
        return GLib.SOURCE_CONTINUE

    def show_progress(self, state, now):
        reading, profile = state.reading, state.profile
        hold, planned = reading.hold, profile.holds if profile else ()
        remaining, detail, bar_text, muted = "", state.detail, "", False
        if hold:
            weights = bar_weights([step.minutes for step in planned], hold.stages)
            self.bar.update("progress", weights, hold.stage, hold.fraction)
            remaining = f"{countdown(hold.seconds_left)} left"
            if not detail:
                ends = clock_time(now + timedelta(seconds=hold.seconds_left))
                detail = f"{int(hold.fraction * 100)}% · Ends ~{ends}" if hold.seconds_left else "100%"
        else:
            if reading.phase == "Heating" and reading.target is not None:
                self.bar.update("waiting")
                bar_text = f"Hold timer starts at {reading.target} °C"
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
        app_id = "com.mandicreally.FilamentOven"
        if options.moonraker is not None:
            app_id += ".Control" if options.enable_controls else ".Monitor"
        super().__init__(application_id=app_id)
        self.options = options

    def do_activate(self):
        window = self.get_active_window()
        if window is None:
            provider = Gtk.CssProvider()
            provider.load_from_path(str(Path(__file__).with_name("style.css")))
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
            rotation = display.load_rotation()
            if rotation is not None:
                try:
                    display.rotate(rotation)
                except display.DisplayError as error:
                    print(f"Display rotation was not applied: {error}", file=sys.stderr)
            window = OvenWindow(self, self.options)
        window.present()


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
    return OvenApp(options).run([])


if __name__ == "__main__":
    raise SystemExit(main())
