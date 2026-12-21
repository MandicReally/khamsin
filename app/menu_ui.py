"""Menu screens: Wi-Fi, display, oven status, alerts, system, power, and the fault and notice screens."""

import subprocess
from dataclasses import replace
from pathlib import Path
from time import monotonic

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gtk, Pango

import display
import mainsail_theme
import network
import preferences
from appearance import COLORS, STYLES
from manual_entry import PRESETS
from oven_state import degrees
from readout import Headline
from widgets import box, button, children, clear, label, mark_selected, scroller, stack, wrapped

SHORTEST_PASSWORD = 8
LONGEST_PASSWORD = 64
KEYBOARDS = {
    "lower": ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"),
    "upper": ("1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"),
    "symbols": ("1234567890", "!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.?/~`<>"),
}
TILES = (
    ("Wi-Fi", "Join a network", "wifi"),
    ("Display", "Brightness and colors", "display"),
    ("Preferences", "Units, clock and lock", "general"),
    ("Oven status", "Door, fans and sensors", "status"),
    ("Alerts", "Run finished, cooldown", "alerts"),
    ("System", "Restart or shut down", "system"),
)
POWER = {
    "app": ("Restart Khamsin", "The screen goes dark for a moment. A run in progress keeps going."),
    "klipper": ("Restart Klipper", "The oven is offline for a few seconds."),
    "reboot": ("Reboot the Pi", "The oven is offline for about a minute."),
    "shutdown": ("Shut down the Pi", "Cut and restore power to start it again."),
}
# xrandr's rotations, named by how far the picture turns clockwise.
TURNS = {"normal": "0°", "right": "90°", "inverted": "180°", "left": "270°"}
ROTATION_NOTE = "Turns the picture and touch together"
HOT = 50
MAINSAIL_NOTE = "Khamsin's colors and logo in Mainsail. While on, its theme menu has no effect."


def app_version():
    try:
        done = subprocess.run(["git", "describe", "--tags", "--always"], cwd=Path(__file__).parent,
                              capture_output=True, text=True, timeout=5, check=True)
    except (OSError, subprocess.SubprocessError):
        return "Unknown"
    return done.stdout.strip() or "Unknown"


def or_unknown(work, fallback, *errors):
    try:
        return work()
    except errors:
        return fallback


class MenuPages:
    """Screens mixed into OvenWindow, which supplies the oven, background worker and page stack."""

    def add_menu_pages(self):
        self.backlight = display.Backlight()
        self.page_timer = 0
        self.chosen_network = None
        self.password = ""
        self.password_shown = False
        self.pending_power = None
        for name, make in (("menu", self.make_menu), ("wifi", self.make_wifi), ("password", self.make_password),
                           ("display", self.make_display), ("colors", self.make_colors),
                           ("general", self.make_general), ("sensors", self.make_sensors),
                           ("status", self.make_status),
                           ("alerts", self.make_alerts), ("system", self.make_system), ("power", self.make_power),
                           ("confirm", self.make_confirm), ("fault", self.make_fault),
                           ("notice", self.make_notice)):
            self.pages.add_named(make(), name)

    def title_row(self, text, back="menu", action=None):
        heading = box(spacing=14, style="title-row")
        heading.append(button("‹ Back", lambda _: self.show_page(back), "back"))
        title = label(text, "picker-title")
        title.set_hexpand(True)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        heading.append(title)
        if action:
            heading.append(action)
        return heading

    # Menu

    def make_menu(self):
        page = box(vertical=True, style="page")
        page.append(self.title_row("Menu", back="dashboard"))
        grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True, row_homogeneous=True)
        grid.set_vexpand(True)
        openers = {"wifi": self.open_wifi, "display": self.open_display, "status": self.open_status,
                   "system": self.open_system}
        tiles = []
        for title, note, name in TILES:
            content = box(vertical=True, spacing=3)
            content.set_valign(Gtk.Align.CENTER)
            content.append(label(title, "tile-name"))
            text = label(note, "summary")
            text.set_ellipsize(Pango.EllipsizeMode.END)
            content.append(text)
            opener = openers.get(name, lambda name=name: self.show_page(name))
            tile = button("", lambda _, opener=opener: opener(), "tile")
            tile.set_child(content)
            tiles.append(tile)

        def arrange(portrait):
            # One column on a tall screen, so each tile's note has the full width.
            columns = 1 if portrait else 2
            for index, tile in enumerate(tiles):
                if tile.get_parent() is grid:
                    grid.remove(tile)
                grid.attach(tile, index % columns, index // columns, 1, 1)

        self.when_portrait(arrange)
        page.append(grid)
        return page

    # Wi-Fi

    def make_wifi(self):
        page = box(vertical=True, style="page")
        self.rescan = button("Rescan", lambda _: self.scan_wifi(True), "back")
        page.append(self.title_row("Wi-Fi", action=self.rescan))
        self.wifi_note = wrapped(style="note")
        page.append(self.wifi_note)
        self.networks = box(vertical=True, spacing=8)
        page.append(scroller(self.networks))
        return page

    def open_wifi(self):
        self.show_page("wifi")
        self.scan_wifi(False)

    def scan_wifi(self, fresh, message=""):
        self.wifi_busy(message or "Looking for networks…")
        self.background.run(lambda found, problem: self.show_networks(found, problem, message), network.scan, fresh)

    def wifi_busy(self, message):
        self.set_note(self.wifi_note, message)
        self.rescan.set_sensitive(False)
        self.networks.set_sensitive(False)

    def show_networks(self, found, problem, message):
        self.rescan.set_sensitive(True)
        self.networks.set_sensitive(True)
        clear(self.networks)
        for item in found or ():
            row = box(spacing=12)
            name = label(item.ssid, "row-name")
            name.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(name)
            note = label(item.note, "summary")
            if item.active:
                note.add_css_class("ok")
            note.set_ellipsize(Pango.EllipsizeMode.END)
            note.set_hexpand(True)
            row.append(note)
            row.append(label("▂▄▆█"[:item.bars], "signal"))
            choice = button("", lambda _, item=item: self.choose_network(item), "choice")
            choice.set_child(row)
            choice.set_sensitive(item.supported)
            mark_selected(choice, item.active)
            self.networks.append(choice)
        if problem:
            message = str(problem)
        elif not found:
            message = message or "No networks found"
        self.set_note(self.wifi_note, message)

    def choose_network(self, item):
        if item.active:
            return
        if item.security and not item.saved:
            self.ask_password(item)
        else:
            self.join_network(item)

    def join_network(self, item, password=None):
        self.show_page("wifi")
        self.wifi_busy(f"Joining {item.ssid}…")
        self.background.run(lambda _, problem: self.joined(item, problem), network.connect, item, password)

    def joined(self, item, problem):
        if isinstance(problem, network.PasswordNeeded) and item.security:
            self.scan_wifi(False, str(problem))
            if self.pages.get_visible_child_name() == "wifi":
                self.ask_password(item, "Password didn't work")
            return
        self.scan_wifi(False, str(problem) if problem else f"Connected to {item.ssid}")

    def make_password(self):
        page = box(vertical=True, style="page")
        self.join = button("Join", self.submit_password, "start")
        self.join.add_css_class("title-action")
        heading = self.title_row("", back="wifi", action=self.join)
        self.password_title = heading.get_first_child().get_next_sibling()
        page.append(heading)
        row = box(spacing=8)
        self.password_text = label(style="password")
        self.password_text.set_hexpand(True)
        # Keep the newest characters in view when the password is longer than the field.
        self.password_text.set_ellipsize(Pango.EllipsizeMode.START)
        row.append(self.password_text)
        self.reveal = button("Show", self.toggle_password, "back")
        row.append(self.reveal)
        page.append(row)
        self.keyboards = Gtk.Stack(vexpand=True)
        for name, rows in KEYBOARDS.items():
            self.keyboards.add_named(self.make_keyboard(name, rows), name)
        page.append(self.keyboards)
        return page

    def make_keyboard(self, name, rows):
        board = box(vertical=True, spacing=6, style="keyboard")
        board.set_homogeneous(True)

        def key(text, callback, wide=False):
            widget = button(text, callback, "key")
            if len(text) > 1:
                widget.add_css_class("key-word")
            widget.set_hexpand(not wide)
            return widget

        for index, characters in enumerate(rows):
            keys = box(spacing=6)
            middle = box(spacing=6)
            middle.set_homogeneous(True)
            middle.set_hexpand(True)
            for character in characters:
                middle.append(key(character, lambda _, character=character: self.type_password(character)))
            if index == 3 and name != "symbols":
                other = "upper" if name == "lower" else "lower"
                shift = key("Shift", lambda _, other=other: self.keyboards.set_visible_child_name(other), True)
                mark_selected(shift, name == "upper")
                keys.append(shift)
            keys.append(middle)
            if index == 3:
                keys.append(key("Delete", lambda _: self.type_password(None), True))
            board.append(keys)
        bottom = box(spacing=6)
        other, text = ("lower", "ABC") if name == "symbols" else ("symbols", "#+=")
        bottom.append(key(text, lambda _: self.keyboards.set_visible_child_name(other), True))
        space = key("Space", lambda _: self.type_password(" "))
        bottom.append(space)
        for character in "-_.":
            extra = key(character, lambda _, character=character: self.type_password(character), True)
            bottom.append(extra)
        board.append(bottom)
        return board

    def ask_password(self, item, problem=""):
        self.chosen_network = item
        self.password = ""
        self.password_shown = False
        self.password_title.set_label(problem or f"Join {item.ssid}")
        self.keyboards.set_visible_child_name("lower")
        self.show_password()
        self.show_page("password")

    def type_password(self, character):
        if character is None:
            self.password = self.password[:-1]
        elif len(self.password) < LONGEST_PASSWORD:
            self.password += character
        if self.keyboards.get_visible_child_name() == "upper":
            self.keyboards.set_visible_child_name("lower")
        self.show_password()

    def toggle_password(self, _):
        self.password_shown = not self.password_shown
        self.show_password()

    def show_password(self):
        text = self.password if self.password_shown else "•" * (len(self.password) - 1) + self.password[-1:]
        self.password_text.set_label(text or "Password")
        self.password_text.set_css_classes(["password"] if text else ["password", "muted"])
        self.reveal.set_label("Hide" if self.password_shown else "Show")
        self.join.set_sensitive(len(self.password) >= SHORTEST_PASSWORD)

    def submit_password(self, _):
        password, self.password = self.password, ""
        self.show_password()
        self.join_network(self.chosen_network, password)

    # Display

    def setting_row(self, title, note, control, follow=True):
        """A setting's name and note beside its control, or above it on a tall screen.

        Rows that are rebuilt later pass follow=False, and their container rearranges them instead.
        """
        row = box(spacing=16, style="card")
        row.add_css_class("setting-row")
        names = box(vertical=True, spacing=1)
        names.set_hexpand(True)
        names.set_valign(Gtk.Align.CENTER)
        names.append(label(title, "setting"))
        text = wrapped(note, "summary")
        names.append(text)
        row.append(names)
        control.set_valign(Gtk.Align.CENTER)
        control.set_halign(Gtk.Align.START)
        row.append(control)
        if follow:
            self.when_portrait(lambda portrait: stack(row, portrait))
        else:
            stack(row, bool(self.portrait))
        return row, text

    def cycle(self, name, text):
        """A button that steps through the choices for one preference."""
        options = preferences.CHOICES[name]

        def step(_):
            index = options.index(getattr(self.preferences, name))
            value = options[(index + 1) % len(options)]
            self.set_preference(**{name: value})

        widget = button(text(getattr(self.preferences, name)), step, "cycle")
        self.cycles.append(lambda: widget.set_label(text(getattr(self.preferences, name))))
        return widget

    def make_display(self):
        page = box(vertical=True, style="page")
        colors = button("Colors", lambda _: self.show_page("colors"), "back")
        page.append(self.title_row("Display", action=colors))
        rows = box(vertical=True, spacing=8)
        turns = box(spacing=8)
        self.turns = {}
        for rotation, text in TURNS.items():
            turn = button(text, lambda _, rotation=rotation: self.choose_rotation(rotation), "turn")
            turns.append(turn)
            self.turns[rotation] = turn
        row, self.rotation_note = self.setting_row("Rotation", "", turns)
        rows.append(row)

        self.brightness = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 10, 100, 5)
        self.brightness.set_draw_value(False)
        self.brightness.set_size_request(300, 44)
        self.setting_brightness = False
        self.brightness.connect("value-changed", self.on_brightness)
        row, self.brightness_note = self.setting_row("Brightness", "", self.brightness)
        rows.append(row)

        self.dim_choice = self.cycle("dim_minutes", lambda minutes: f"{minutes} min" if minutes else "Never")
        row, _ = self.setting_row("Dim when idle", "Never dims during a run. Touch to wake.", self.dim_choice)
        rows.append(row)

        self.mainsail = Gtk.Switch()
        self.mainsail.connect("notify::active", self.on_mainsail_theme)
        self.setting_mainsail = False
        row, self.mainsail_note = self.setting_row("Mainsail theme", "", self.mainsail)
        rows.append(row)
        page.append(scroller(rows))
        return page

    def make_general(self):
        page = box(vertical=True, style="page")
        page.append(self.title_row("Preferences"))
        rows = box(vertical=True, spacing=8)
        reset = button("Reset", lambda _: self.set_preference(hold_presets=PRESETS), "cycle")
        temperatures = button("Choose ›", lambda _: self.open_sensors(), "cycle")
        self.cycles.append(lambda: reset.set_sensitive(self.preferences.hold_presets != PRESETS))
        for title, note, control in (
                ("Units", "", self.cycle("unit", lambda unit: f"°{unit}")),
                ("Temperatures", "Big number and top bar", temperatures),
                ("Clock", "", self.cycle("clock", str)),
                ("Screen lock", "Locks when idle. Stop always works.",
                 self.cycle("lock_minutes", lambda minutes: f"{minutes} min" if minutes else "Off")),
                ("Hold presets", "On Manual heat, enter a hold time, then press and hold the button to change.",
                 reset)):
            row, text = self.setting_row(title, note, control)
            text.set_visible(bool(note))
            rows.append(row)
        page.append(scroller(rows))
        return page

    # Temperatures

    def make_sensors(self):
        page = box(vertical=True, style="page")
        page.append(self.title_row("Temperatures", back="general"))
        rows = box(vertical=True, spacing=8)
        row, _ = self.setting_row(
            "Hold timer starts from", "Manual heat. The heater always controls from its own sensor.",
            self.cycle("hold_from_main", lambda chosen: "Main" if chosen else "Heater"))
        rows.append(row)
        self.sensors_note = wrapped(style="note")
        rows.append(self.sensors_note)
        self.sensor_rows = box(vertical=True, spacing=8)
        self.sensor_rows.shown_keys = None
        rows.append(self.sensor_rows)
        self.when_portrait(lambda portrait: [stack(row, portrait) for row in children(self.sensor_rows)])
        page.append(scroller(rows))
        self.cycles.append(self.mark_sensors)
        return page

    def open_sensors(self):
        self.show_page("sensors")
        self.show_sensors()

    def show_sensors(self):
        """List Klipper's temperatures, rebuilding the rows only when the sensors change."""
        if self.pages.get_visible_child_name() != "sensors":
            return
        sensors = self.oven.dashboard().sensors
        keys = [sensor.key for sensor in sensors]
        if keys != self.sensor_rows.shown_keys:
            clear(self.sensor_rows)
            self.sensor_rows.shown_keys = keys
            self.sensor_widgets = {}
            for index, sensor in enumerate(sensors):
                controls = box(spacing=8)
                main = button("Main", lambda _, key=sensor.key, index=index: self.choose_main(key, index), "cycle")
                top = button("Top bar", lambda _, key=sensor.key: self.toggle_top(key), "cycle")
                controls.append(main)
                controls.append(top)
                row, note = self.setting_row(sensor.name, "", controls, follow=False)
                row.get_first_child().get_first_child().set_ellipsize(Pango.EllipsizeMode.END)
                self.sensor_rows.append(row)
                self.sensor_widgets[sensor.key] = main, top, note
        for sensor in sensors:
            note = self.sensor_widgets[sensor.key][2]
            reading = "No reading" if sensor.temperature is None else degrees(round(sensor.temperature),
                                                                               self.preferences.unit)
            note.set_label(f"Oven heater · {reading}" if sensor is sensors[0] else reading)
        self.set_note(self.sensors_note, "" if sensors else "Waiting for Klipper to list its sensors")
        self.mark_sensors()
        self.later(2000, "sensors", self.show_sensors)

    def mark_sensors(self):
        widgets = getattr(self, "sensor_widgets", {})
        heater = next(iter(widgets), None)
        main = self.preferences.main_sensor if self.preferences.main_sensor in widgets else heater
        for key, (main_button, top_button, _) in widgets.items():
            mark_selected(main_button, key == main)
            # The heater always shows in the readout panel, so it never needs the top bar.
            up_top = key not in {main, heater}
            mark_selected(top_button, up_top and key in self.preferences.top_sensors)
            top_button.set_sensitive(up_top)

    def choose_main(self, key, index):
        self.set_preference(main_sensor="" if index == 0 else key)

    def toggle_top(self, key):
        chosen = list(self.preferences.top_sensors)
        if key in chosen:
            chosen.remove(key)
        elif len(chosen) < preferences.MOST_TOP_SENSORS:
            chosen.append(key)
        else:
            self.set_note(self.sensors_note, f"The top bar fits {preferences.MOST_TOP_SENSORS} at most")
            return
        self.set_preference(top_sensors=tuple(chosen))

    def swatches(self, title, name):
        """A row of colors to tap, with the chosen one named underneath."""
        choices = box(spacing=8)
        row, note = self.setting_row(title, "", choices)
        buttons = []
        for color in COLORS:
            choice = button("", lambda _, color=color: self.set_preference(**{name: color}), "swatch")
            choice.add_css_class(f"swatch-{color.lower()}")
            choice.set_tooltip_text(color)
            choices.append(choice)
            buttons.append((color, choice))

        def show():
            chosen = getattr(self.preferences, name)
            note.set_label(chosen)
            for color, choice in buttons:
                mark_selected(choice, color == chosen)

        self.cycles.append(show)
        return row

    def make_colors(self):
        page = box(vertical=True, style="page")
        page.append(self.title_row("Colors and style", back="display"))
        rows = box(vertical=True, spacing=8)
        row, _ = self.setting_row("Style", "Lettering on every screen", self.cycle("style", str))
        rows.append(row)
        row, _ = self.setting_row("Temperature digits", "Segments or plain text", self.cycle("readout", str))
        rows.append(row)
        rows.append(self.swatches("Temperature color", "temperature_color"))
        rows.append(self.swatches("Highlight color", "accent_color"))
        page.append(scroller(rows))
        return page

    def check_mainsail_theme(self):
        client = getattr(self.oven, "client", None)
        self.mainsail.set_sensitive(False)
        if client is None:
            self.set_mainsail_theme(False, "Needs Moonraker")
            return
        self.mainsail_note.set_label("Checking Mainsail…")
        self.background.run(self.show_mainsail_theme, mainsail_theme.MainsailTheme(client).state)

    def show_mainsail_theme(self, state, problem):
        if problem:
            self.set_mainsail_theme(False, str(problem))
        elif state == mainsail_theme.OTHER:
            self.set_mainsail_theme(False, "Mainsail already has another custom theme")
        else:
            self.set_mainsail_theme(state == mainsail_theme.ON, MAINSAIL_NOTE, sensitive=True)

    def set_mainsail_theme(self, active, note, sensitive=False):
        self.setting_mainsail = True
        self.mainsail.set_active(active)
        self.setting_mainsail = False
        self.mainsail.set_sensitive(sensitive)
        self.mainsail_note.set_label(note)

    def on_mainsail_theme(self, switch, _):
        if self.setting_mainsail:
            return
        wanted = switch.get_active()
        theme = mainsail_theme.MainsailTheme(self.oven.client)
        switch.set_sensitive(False)
        self.mainsail_note.set_label("Updating Mainsail…")

        def done(edited, problem):
            if problem:
                self.set_mainsail_theme(not wanted, str(problem), sensitive=True)
                return
            note = mainsail_theme.kept_note(edited) or (
                "On. Reload Mainsail to see it." if wanted else "Off. Mainsail's theme menu works again.")
            self.set_mainsail_theme(wanted, note, sensitive=True)

        self.background.run(done, theme.turn_on if wanted else theme.turn_off)

    def open_display(self):
        try:
            self.show_rotation(display.rotation())
            self.rotation_note.set_label(ROTATION_NOTE)
        except display.DisplayError as error:
            self.show_rotation(None)
            self.rotation_note.set_label(str(error))
        problem = self.backlight.problem
        try:
            level = self.backlight.get()
        except display.DisplayError as error:
            level, problem = 100, str(error)
        self.setting_brightness = True
        self.brightness.set_value(level)
        self.setting_brightness = False
        self.brightness.set_sensitive(not problem)
        self.dim_choice.set_sensitive(not problem)
        self.brightness_note.set_label(problem)
        self.brightness_note.set_visible(bool(problem))
        self.check_mainsail_theme()
        self.show_page("display")

    def show_rotation(self, current):
        """Mark the current rotation, or turn the buttons off when it can't be read or changed."""
        for rotation, turn in self.turns.items():
            mark_selected(turn, rotation == current)
            turn.set_sensitive(current is not None)

    def choose_rotation(self, rotation):
        try:
            display.rotate(rotation)
        except display.DisplayError as error:
            self.rotation_note.set_label(str(error))
            return
        # The window refits itself once GTK sees the new screen size, in follow_screen.
        self.show_rotation(rotation)
        saved = self.set_preference(rotation=rotation)
        self.rotation_note.set_label(ROTATION_NOTE if saved else "Rotated, but the choice could not be saved")

    def on_brightness(self, scale):
        if self.setting_brightness:
            return
        level = int(round(scale.get_value() / 5)) * 5
        if level == self.preferences.brightness:
            return
        try:
            self.backlight.set(level)
        except display.DisplayError as error:
            self.brightness_note.set_label(str(error))
            self.brightness_note.set_visible(True)
            return
        self.set_preference(brightness=level)

    def set_preference(self, **changes):
        """Apply and save a choice. Return whether it was saved."""
        if "style" in changes:
            # Start with the digits that suit the style. They can still be changed separately.
            changes.setdefault("readout", STYLES[changes["style"]].readout)
        self.last_touch = monotonic()  # Start the idle timers again.
        self.preferences = replace(self.preferences, **changes)
        self.apply_preferences()
        try:
            preferences.save(self.preferences)
        except OSError:
            return False
        return True

    # Oven status

    def make_rows(self, title, action=None):
        page = box(vertical=True, style="page")
        page.append(self.title_row(title, action=action))
        note = wrapped(style="note")
        page.append(note)
        rows = box(vertical=True, spacing=8)
        page.append(scroller(rows))
        self.when_portrait(lambda portrait: [stack(row, portrait) for row in children(rows)])
        return page, note, rows

    def make_status(self):
        page, self.status_note, self.status_rows = self.make_rows("Oven status")
        return page

    def open_status(self):
        self.set_note(self.status_note, "Reading the oven…")
        self.show_page("status")
        self.poll_status()

    def poll_status(self):
        self.background.run(self.show_status, self.oven.details)

    def show_status(self, details, problem):
        if self.pages.get_visible_child_name() != "status":
            return
        self.set_note(self.status_note, str(problem) if problem else "" if details else "Nothing to show")
        rows = []
        for detail in details or ():
            parts = [detail.text]
            if detail.temperature is not None:
                parts.append(degrees(round(detail.temperature), self.preferences.unit))
            rows.append((detail.name, " · ".join(part for part in parts if part)))
        self.fill_rows(self.status_rows, rows)
        self.later(2000, "status", self.poll_status)

    def fill_rows(self, container, rows):
        """Update rows in place when the names match, so a refresh never resets the scroll position."""
        shown = getattr(container, "shown_rows", [])
        if [name for name, _ in shown] == [name for name, _ in rows]:
            for (_, value), (_, text) in zip(shown, rows):
                value.set_label(text)
            return
        clear(container)
        shown = []
        for name, text in rows:
            row = box(spacing=12, style="card")
            row.add_css_class("setting-row")
            title = label(name, "setting")
            title.set_hexpand(True)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(title)
            value = label(text, "row-value")
            value.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(value)
            stack(row, bool(self.portrait))
            container.append(row)
            shown.append((name, value))
        container.shown_rows = shown

    # Alerts

    def make_alerts(self):
        page = box(vertical=True, style="page")
        page.append(self.title_row("Alerts"))
        rows = box(vertical=True, spacing=8)
        row, _ = self.setting_row("Run finished", "Fills the screen and wakes it",
                                  self.cycle("finish_alert", lambda on: "On" if on else "Off"))
        rows.append(row)
        row, _ = self.setting_row("Chamber cooled", "After a run, when it drops to this",
                                  self.cycle("cool_alert", self.cool_text))
        rows.append(row)
        rows.append(wrapped("Faults always fill the screen. For phone alerts, set up a Moonraker notifier.", "note"))
        page.append(rows)
        return page

    def cool_text(self, celsius):
        return degrees(celsius, self.preferences.unit) if celsius else "Off"

    # System

    def make_system(self):
        page, self.system_note, self.system_rows = self.make_rows("System", button("Power", lambda _: self.open_power(), "back"))
        return page

    def open_system(self):
        self.set_note(self.system_note, "Reading…")
        self.show_page("system")
        self.background.run(self.show_system, self.read_system)

    def read_system(self):
        rows = [("IP address", or_unknown(network.address, "Unknown", network.NetworkError) or "Not connected"),
                ("Khamsin", app_version())]
        return rows + self.oven.versions()

    def show_system(self, rows, problem):
        self.set_note(self.system_note, str(problem) if problem else "Install updates from Mainsail.")
        self.fill_rows(self.system_rows, rows or [])

    # Power

    def make_power(self):
        page = box(vertical=True, style="page")
        page.append(self.title_row("Power", back="system"))
        self.power_note = wrapped(style="note")
        page.append(self.power_note)
        self.power_buttons = {}
        for action, (title, _) in POWER.items():
            choice = button(title, lambda _, action=action: self.confirm_power(action), "wide")
            choice.set_vexpand(True)
            self.power_buttons[action] = choice
            page.append(choice)
        return page

    def open_power(self, message=""):
        allowed = self.live and self.oven.enable_controls
        for action, choice in self.power_buttons.items():
            choice.set_sensitive(allowed or action == "app")
        if not allowed and not message:
            message = "Controls are turned off" if self.live else "Only Khamsin can be restarted in the simulator"
        self.set_note(self.power_note, message)
        self.show_page("power")

    def make_confirm(self):
        page = box(vertical=True, style="page")
        panel = box(vertical=True, spacing=12, style="card")
        panel.set_vexpand(True)
        panel.add_css_class("message")
        self.confirm_title = wrapped(style="message-title")
        self.confirm_text = wrapped(style="message-text")
        panel.append(self.confirm_title)
        panel.append(self.confirm_text)
        page.append(panel)
        actions = box(style="actions")
        actions.set_homogeneous(True)
        actions.append(button("Cancel", lambda _: self.open_power(), "action"))
        self.confirm_go = button("", self.run_power, "start")
        self.confirm_go.add_css_class("action")
        actions.append(self.confirm_go)
        page.append(actions)
        return page

    def confirm_power(self, action):
        self.pending_power = action
        title, text = POWER[action]
        temperature = self.oven.dashboard().reading.temperature
        if action in {"reboot", "shutdown"} and temperature is not None and temperature > HOT:
            text += f" The chamber is still at {degrees(temperature, self.preferences.unit)}, so let it cool first."
        self.confirm_title.set_label(f"{title}?")
        self.confirm_text.set_label(text)
        self.confirm_go.set_label(title)
        self.show_page("confirm")

    def run_power(self, _):
        action, self.pending_power = self.pending_power, None
        if action == "app":
            self.restart_app()
        elif action:
            self.open_power("Working…")
            self.background.run(lambda _, problem: self.open_power(str(problem) if problem else "Requested"),
                                self.oven.power, action)

    # Faults and notices

    def make_fault(self):
        page = box(vertical=True, style="page")
        panel = box(vertical=True, spacing=12, style="card")
        panel.set_vexpand(True)
        panel.add_css_class("message")
        panel.add_css_class("fault")
        top = box(spacing=16)
        self.fault_word = Headline("FAULT")
        self.fault_word.set_size_request(-1, 150)
        top.append(self.fault_word)
        reading = box(vertical=True)
        reading.set_valign(Gtk.Align.CENTER)
        self.fault_temperature = label(style="notice-temperature")
        self.fault_time = label(style="summary")
        for text in (self.fault_temperature, self.fault_time):
            text.set_xalign(1)
            reading.append(text)
        top.append(reading)
        panel.append(top)
        self.fault_title = wrapped(style="fault-reason")
        panel.append(self.fault_title)
        self.fault_text = wrapped(style="message-text")
        panel.append(self.fault_text)
        page.append(scroller(panel))
        actions = box(style="actions")
        actions.set_homogeneous(True)
        actions.append(button("Menu", lambda _: self.show_page("menu"), "action"))
        self.fault_recover = button("", lambda _: self.run_command(self.oven.recover), "start")
        self.fault_recover.add_css_class("action")
        actions.append(self.fault_recover)
        page.append(actions)
        self.fault_actions = actions
        self.fault_unlock = self.unlock_button()
        page.append(self.fault_unlock)
        return page

    def show_fault(self, state, when):
        first, _, rest = state.fault.partition("\n")
        self.fault_title.set_label(first or state.detail or "Klipper reported a fault")
        if state.recovery == "clear" or (state.recovery == "" and not state.stale):
            text = "The run ended with an error. Check that the target reads Off before starting again."
        else:
            text = "Klipper commanded the heater off. Find the cause before restarting."
        rest = " ".join(rest.split())
        self.fault_text.set_label(f"{text}\n\n{rest}" if rest else text)
        temperature = state.reading.temperature
        self.fault_temperature.set_label(degrees(temperature, self.preferences.unit) if temperature is not None else "")
        self.fault_time.set_label(f"at {when}")
        self.fault_recover.set_label("Clear" if state.recovery == "clear" else "Restart Klipper")
        self.fault_recover.set_visible(bool(state.recovery))

    def make_notice(self):
        page = box(vertical=True, style="page")
        self.notice_panel = box(vertical=True, spacing=14, style="notice")
        self.notice_panel.set_vexpand(True)
        self.notice_word = Headline()
        self.notice_word.set_vexpand(True)
        self.notice_panel.append(self.notice_word)
        details = box(spacing=16)
        self.notice_caption = label(style="notice-caption")
        self.notice_caption.set_hexpand(True)
        self.notice_caption.set_ellipsize(Pango.EllipsizeMode.END)
        self.notice_temperature = label(style="notice-temperature")
        details.append(self.notice_caption)
        details.append(self.notice_temperature)
        self.notice_panel.append(details)
        self.when_portrait(lambda portrait: stack(details, portrait))
        page.append(self.notice_panel)
        page.append(button("OK", lambda _: self.show_page("dashboard"), "action"))
        return page

    def show_notice(self, word, caption, when):
        self.notice_panel.set_css_classes(["notice", f"notice-{word.lower()}"])
        self.notice_word.update(word)
        self.notice_caption.set_label(f"{caption} {when}")
        self.show_page("notice")

    @staticmethod
    def set_note(widget, text):
        widget.set_label(text)
        widget.set_visible(bool(text))
