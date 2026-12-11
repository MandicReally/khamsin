#!/usr/bin/env python3
"""Full-screen GTK prototype for an oven touchscreen."""

import argparse
from datetime import datetime, timedelta
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from moonraker import MoonrakerOven, Settings
from oven_state import clock_time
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


def duration(minutes):
    hours, minutes = divmod(minutes, 60)
    if not hours:
        return f"{minutes}m"
    return f"{hours}h {minutes:02d}m" if minutes else f"{hours}h"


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
        return f"{profile.kind} · {targets} °C · {len(profile.holds)} holds"
    return f"{profile.kind} · {targets} °C · {duration(profile.holds[0].minutes)} hold"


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
        self.root.append(self.make_header())
        self.pages = Gtk.Stack(hhomogeneous=False, vhomogeneous=False, vexpand=True)
        self.pages.add_named(self.make_dashboard(), "dashboard")
        self.pages.add_named(self.make_picker(), "profiles")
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
        scenarios.attach(self.reconnect, 0, len(SCENES) // 2, 2, 1)
        menu.set_child(scenarios)
        modes.set_popover(menu)
        modes.set_valign(Gtk.Align.CENTER)
        return modes

    def make_dashboard(self):
        dashboard = box(vertical=True, style="page")
        self.cards = box(style="cards")
        self.cards.set_vexpand(True)
        self.cards.append(self.make_chamber())
        self.cards.append(self.make_cycle())
        dashboard.append(self.cards)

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
        self.start = button("Start", lambda _: self.run_command(self.oven.start), "start")
        self.stop = button("Stop", lambda _: self.run_command(self.oven.stop), "stop")
        self.start.add_css_class("action")
        self.stop.add_css_class("action")
        actions.append(self.pick)
        actions.append(self.start)
        actions.append(self.stop)
        dashboard.append(actions)
        return dashboard

    def make_chamber(self):
        self.chamber = box(vertical=True, style="card")
        self.chamber.add_css_class("chamber")
        # The CSS min-width fits three digits, so the card keeps its width as the reading changes.
        heading = box(spacing=8)
        title = self.oven.settings.temperature_label if self.live else "Chamber temperature"
        caption = label(title, "caption")
        caption.set_ellipsize(Pango.EllipsizeMode.END)
        caption.set_hexpand(True)
        heading.append(caption)
        self.stale = label("STALE", "stale")
        heading.append(self.stale)
        self.chamber.append(heading)

        reading = box(spacing=7)
        reading.set_valign(Gtk.Align.CENTER)
        reading.set_vexpand(True)
        self.temperature = label(style="temperature")
        reading.append(self.temperature)
        unit = label("°C", "unit")
        unit.set_valign(Gtk.Align.START)
        reading.append(unit)
        self.chamber.append(reading)

        row = box(spacing=12, style="target-row")
        target = label("Target", "caption")
        target.set_hexpand(True)
        row.append(target)
        self.target = label(style="target")
        row.append(self.target)
        self.chamber.append(row)
        return self.chamber

    def make_cycle(self):
        self.cycle = box(vertical=True, style="card")
        self.cycle.add_css_class("cycle")
        self.cycle.set_hexpand(True)
        self.cycle.append(label("Cycle phase", "caption"))
        self.phase = label(style="phase")
        self.phase.set_ellipsize(Pango.EllipsizeMode.END)
        self.cycle.append(self.phase)
        profile = box(vertical=True, spacing=3, style="profile")
        self.recipe = label(style="recipe")
        self.recipe.set_ellipsize(Pango.EllipsizeMode.END)
        self.recipe_summary = label(style="summary")
        self.recipe_summary.set_ellipsize(Pango.EllipsizeMode.END)
        profile.append(self.recipe)
        profile.append(self.recipe_summary)
        self.cycle.append(profile)
        spacer = box()
        spacer.set_vexpand(True)
        self.cycle.append(spacer)

        self.detail = label(style="detail")
        self.detail.set_wrap(True)
        self.cycle.append(self.detail)
        self.hold = box(vertical=True, spacing=7, style="hold")
        timing = box(spacing=10)
        self.stage = label(style="caption")
        self.stage.set_hexpand(True)
        self.percent = label(style="caption")
        timing.append(self.stage)
        timing.append(self.percent)
        self.hold.append(timing)
        self.bar = Gtk.ProgressBar()
        self.hold.append(self.bar)
        self.remaining = label(style="remaining")
        self.hold.append(self.remaining)
        self.ends = label(style="summary")
        self.ends.set_ellipsize(Pango.EllipsizeMode.END)
        self.hold.append(self.ends)
        self.cycle.append(self.hold)
        return self.cycle

    def make_picker(self):
        picker = box(vertical=True, style="page")
        panel = box(vertical=True, style="card")
        panel.add_css_class("picker")
        panel.set_vexpand(True)
        panel.append(label("Choose profile", "phase"))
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
        back = button("Back", lambda _: self.pages.set_visible_child_name("dashboard"), "action")
        picker.append(back)
        return picker

    def show_profiles(self, _):
        selected = self.oven.dashboard().profile
        for profile, choice in self.choices:
            if profile == selected:
                choice.add_css_class("selected")
            else:
                choice.remove_css_class("selected")
        self.pages.set_visible_child_name("profiles")

    def select_profile(self, profile):
        self.oven.choose(profile)
        self.pages.set_visible_child_name("dashboard")
        self.refresh()

    def set_scene(self, scene, menu):
        menu.popdown()
        self.pages.set_visible_child_name("dashboard")
        if scene == "reconnect":
            self.oven.reconnect()
        else:
            self.oven.load_scene(scene)
        self.refresh()

    def run_command(self, command):
        command()
        self.refresh()

    def on_key(self, _controller, key, _keycode, _state):
        if key != Gdk.KEY_Escape:
            return False
        if self.pages.get_visible_child_name() == "profiles":
            self.pages.set_visible_child_name("dashboard")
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
        orientation = Gtk.Orientation.VERTICAL if layout == "portrait" else Gtk.Orientation.HORIZONTAL
        self.cards.set_orientation(orientation)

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
        self.temperature.set_label(str(reading.temperature) if reading.temperature is not None else "—")
        self.chamber.set_css_classes(["card", "chamber"] + (["offline"] if state.stale else []))
        self.stale.set_visible(state.stale)
        target = reading.target
        if target is not None:
            self.target.set_label(f"{target} °C")
        else:
            # A cleared target is only known while the reading is live.
            known = not state.stale and reading.temperature is not None
            self.target.set_label("Off" if known else "—")
        self.target.set_css_classes(["target"] if target is not None else ["target", "muted"])
        self.recipe.set_label(profile.name if profile else "—")
        self.pick_name.set_label(profile.name if profile else "None")
        if profile:
            summary = profile_summary(profile) if phase in {"Idle", "Complete", "Stopped"} else profile.kind
            self.recipe_summary.set_label(summary)
        self.recipe_summary.set_visible(profile is not None)

        self.detail.set_label(state.detail)
        self.detail.set_visible(bool(state.detail))
        hold = reading.hold
        self.hold.set_visible(hold is not None)
        if hold:
            self.stage.set_label(f"Hold {hold.stage} of {hold.stages}" if hold.stages > 1 else "Hold progress")
            self.percent.set_label(f"{int(hold.fraction * 100)}%")
            self.bar.set_fraction(hold.fraction)
            self.remaining.set_label(f"{countdown(hold.seconds_left)} left")
            ends = now + timedelta(seconds=hold.seconds_left)
            self.ends.set_label(f"Ends ~{clock_time(ends)}")
            self.ends.set_visible(hold.seconds_left > 0)

        self.pick.set_sensitive(state.can_start)
        self.start.set_sensitive(state.can_start)
        self.stop.set_sensitive(state.can_stop)
        if not state.can_start and self.pages.get_visible_child_name() == "profiles":
            self.pages.set_visible_child_name("dashboard")
        if not self.live:
            self.reconnect.set_visible(state.stale)
        return GLib.SOURCE_CONTINUE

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
