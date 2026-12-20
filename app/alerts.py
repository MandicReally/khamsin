"""Decide when a run deserves a full-screen notice."""

RUNNING = {"Heating", "Holding", "Running", "Paused"}
ENDED = {"Complete", "Stopped"}
QUIET = {"Idle", *ENDED}  # Nothing is running, so the screen may dim.


class Alerts:
    """Watch live readings. A lost connection never counts as a finished run."""

    def __init__(self):
        self.running = False
        self.waiting_to_cool = False

    def update(self, state, finish_alert, cool_alert):
        """Return a (headline, caption) notice, or None."""
        phase, temperature = state.reading.phase, state.reading.temperature
        if state.stale or temperature is None:
            return None
        # A heater set outside a run can be stopped too, but it never finishes as one.
        if phase in RUNNING or (state.can_stop and phase != "Heater on"):
            self.running = True
            self.waiting_to_cool = False
            return None
        notice = None
        if self.running and phase in ENDED:
            self.running = False
            self.waiting_to_cool = temperature > cool_alert
            if phase == "Complete" and finish_alert:
                name = state.profile.name if state.profile else "Run"
                notice = "DONE", f"{name} finished"
        elif phase == "Fault":
            self.running = self.waiting_to_cool = False
        if self.waiting_to_cool and cool_alert and temperature <= cool_alert:
            self.waiting_to_cool = False
            notice = "COOL", "Chamber cooled"
        return notice
