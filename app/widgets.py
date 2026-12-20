"""Small GTK helpers shared by every screen."""

from concurrent.futures import ThreadPoolExecutor

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from display import DisplayError
from moonraker import REQUEST_ERRORS, Unavailable
from network import NetworkError

HOLD_MILLISECONDS = 1000


def box(*, vertical=False, spacing=0, style=None):
    orientation = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
    widget = Gtk.Box(orientation=orientation, spacing=spacing)
    if style:
        widget.add_css_class(style)
    return widget


def stack(widget, stacked):
    """Lay a row's parts one above the other, or side by side again."""
    widget.set_orientation(Gtk.Orientation.VERTICAL if stacked else Gtk.Orientation.HORIZONTAL)


def children(container):
    child = container.get_first_child()
    while child is not None:
        yield child
        child = child.get_next_sibling()


def label(text="", style=None):
    widget = Gtk.Label(label=text, xalign=0)
    if style:
        widget.add_css_class(style)
    return widget


def wrapped(text="", style=None):
    widget = label(text, style)
    widget.set_wrap(True)
    return widget


def button(text, callback, style=None):
    widget = Gtk.Button(label=text)
    if style:
        widget.add_css_class(style)
    widget.connect("clicked", callback)
    widget.connect("unmap", lambda _: GLib.idle_add(forget_touches, widget))
    return widget


def forget_touches(widget):
    """Let go of a button that was hidden under a finger.

    GTK sends the end of that touch elsewhere. The button would count the next
    touch as a second finger and never respond again.
    """
    if not widget.get_mapped():
        controllers = widget.observe_controllers()
        for index in range(controllers.get_n_items()):
            controllers.get_item(index).reset()
    return GLib.SOURCE_REMOVE


def on_hold(widget, callback):
    """Call back after a second of pressure, even if the finger drifts. Taps still work as usual.

    Gtk.GestureLongPress gives up after a few pixels of movement, which fingers often exceed.
    """
    press = Gtk.GestureClick()
    press.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    timer = None

    def stop(*_):
        nonlocal timer
        if timer:
            GLib.source_remove(timer)
            timer = None

    def finish():
        nonlocal timer
        timer = None
        # A press that GTK cancelled ends without a release.
        if press.is_recognized():
            callback()
        return GLib.SOURCE_REMOVE

    def start(*_):
        nonlocal timer
        stop()
        timer = GLib.timeout_add(HOLD_MILLISECONDS, finish)

    press.connect("pressed", start)
    press.connect("released", stop)
    widget.add_controller(press)


def scroller(child):
    scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
    scroll.set_child(child)
    return scroll


def clear(container):
    while (child := container.get_first_child()) is not None:
        container.remove(child)


def mark_selected(widget, selected):
    if selected:
        widget.add_css_class("selected")
    else:
        widget.remove_css_class("selected")


class Background:
    """Run slow work off the GTK thread, then hand back (result, error) on it."""

    def __init__(self):
        self.worker = ThreadPoolExecutor(max_workers=2, thread_name_prefix="menu")
        self.closed = False

    def run(self, done, work, *arguments):
        future = self.worker.submit(work, *arguments)
        future.add_done_callback(lambda future: GLib.idle_add(self.deliver, done, future))

    def deliver(self, done, future):
        if self.closed or future.cancelled():
            return GLib.SOURCE_REMOVE
        result, problem = None, None
        try:
            result = future.result()
        except (DisplayError, NetworkError, Unavailable) as error:
            problem = error
        except REQUEST_ERRORS:
            problem = Unavailable("Disconnected", "Moonraker did not respond.")
        done(result, problem)
        return GLib.SOURCE_REMOVE

    def close(self):
        self.closed = True
        self.worker.shutdown(wait=False, cancel_futures=True)
