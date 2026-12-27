"""Encoder-driven Settings Menu state for F1HidMain (ADR 0002).

The menu is generic over the injected
:class:`~F1HidMain.settings.SettingsStore` entry list: encoder turn scrolls
the entries while browsing or changes the pending value while editing,
encoder push enters edit and confirms, and BROWSE tap (handled by the
Sequencer layer) exits from any state, discarding an unconfirmed edit. Push
confirm commits the value to the store and saves it; a failed save is
reported through the controller error path without raising and leaves the
confirmed in-memory value active.

Display policy for the two-digit F1 display: event changes show the entry
code (or live value while editing) as a normal transient; while browsing
idle refresh ticks alternate the two-character code with the formatted
value (two seconds of code transient, then one second value, one second
code, ...).
"""

from __future__ import absolute_import, print_function, unicode_literals

from .safety import finite_float, safe_call

SETTINGS_HOLD_SECONDS = 0.5
SETTINGS_DISPLAY_ALTERNATE_SECONDS = 1.0
SETTINGS_SAVE_FAILED_MESSAGE = "F1HidMain: failed to save settings"


class SettingsMenu:
    """Flat one-level encoder Settings Menu over the settings store."""

    __module__ = __name__

    def __init__(self, context, store):
        self._context = context
        self._store = store
        self._active = False
        self._editing = False
        self._index = 0
        self._pending_value = None
        self._browse_anchor = 0.0

    @property
    def active(self):
        return self._active

    @property
    def editing(self):
        return self._editing

    @property
    def index(self):
        return self._index

    @property
    def entry(self):
        return self._store.entries[self._index]

    @property
    def current_value(self):
        if self._editing and self._pending_value is not None:
            return self._pending_value
        return self._store.value(self.entry.key)

    def open(self):
        """Open at the first entry in browse mode."""
        self._active = True
        self._editing = False
        self._index = 0
        self._pending_value = None
        self._browse_anchor = self._now()
        self._context.display.show(self.entry.code)
        self._show_status()
        self._context.refresh_feedback()

    def close(self):
        """Close the menu, discarding any unconfirmed edit."""
        if not self._active:
            return False
        self._active = False
        self._editing = False
        self._pending_value = None
        return True

    def handle_turn(self, delta):
        """Scroll entries while browsing or change the live value editing."""
        if not self._active:
            return False
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return True
        if delta == 0:
            return True
        entry = self.entry
        if self._editing:
            base = self._pending_value
            if base is None:
                base = self._store.value(entry.key)
            pending = entry.clamp(base + delta * entry.step)
            self._pending_value = pending
            self._context.display.show(entry.display_value(pending))
            self._show_status(value=pending)
        else:
            count = len(self._store.entries)
            self._index = (self._index + delta) % count
            self._browse_anchor = self._now()
            self._context.display.show(self.entry.code)
            self._show_status()
        return True

    def handle_push(self):
        """Enter edit when browsing; confirm and save when editing."""
        if not self._active:
            return False
        entry = self.entry
        if self._editing:
            value = entry.clamp(self.current_value)
            self._store.set(entry.key, value)
            self._editing = False
            self._pending_value = None
            self._browse_anchor = self._now()
            saved = bool(safe_call(self._store.save, default=False))
            if saved:
                self._context.display.show(entry.code)
                self._show_status()
            else:
                self._context.report_error(SETTINGS_SAVE_FAILED_MESSAGE)
            self._context.refresh_feedback()
        else:
            self._editing = True
            self._pending_value = self._store.value(entry.key)
            self._context.display.show(
                entry.display_value(self._pending_value)
            )
            self._show_status()
            self._context.refresh_feedback()
        return True

    def display_idle_value(self):
        """Idle refresh value: live value editing, code/value alternating."""
        if not self._active:
            return None
        entry = self.entry
        if self._editing:
            return entry.display_value(self.current_value)
        elapsed = max(0.0, self._now() - self._browse_anchor)
        phase = int(elapsed / SETTINGS_DISPLAY_ALTERNATE_SECONDS) % 2
        if phase == 0:
            return entry.display_value(
                self._store.value(entry.key)
            )
        return entry.code

    def _show_status(self, value=None):
        entry = self.entry
        if value is None:
            value = self.current_value
        if self._editing:
            message = "F1: Edit %s — %d%s" % (
                entry.key,
                value,
                entry.unit,
            )
        else:
            message = "F1: Settings — %s" % (
                entry.status_text(value),
            )
        self._context.show_info(message)

    def _now(self):
        return finite_float(
            safe_call(self._context.clock, default=0.0), 0.0
        )
