"""Display transient/idle state for the F1 7-segment display."""

import time

from .control_map import PAGE_BASIC
from .feedback import NullSurfaceOutput
from .safety import finite_float, safe_call

DISPLAY_TRANSIENT_SECONDS = 2.0


class DisplayState:
    def __init__(self, surface=None, clock=None, page=PAGE_BASIC):
        self._surface = surface if surface is not None else NullSurfaceOutput()
        self._clock = clock if clock is not None else time.monotonic
        self._page = page
        self._display_value = None
        self._transient_display_value = None
        self._transient_expires_at = None
        self._last_transient_value = None
        self._has_shown_value = False
        self._error_code = None
        self._hold = False

    @property
    def value(self):
        return self._display_value

    @property
    def error_code(self):
        return self._error_code

    def show(self, value) -> None:
        self._error_code = None
        self._has_shown_value = True
        self._transient_display_value = value
        self._transient_expires_at = self._now() + DISPLAY_TRANSIENT_SECONDS
        self._last_transient_value = value
        self._display_value = value
        self._surface.show_display(value, page=self._page)

    def set_hold(self, active: bool) -> None:
        active = bool(active)
        if self._hold and not active and self._transient_display_value is not None:
            # Release ends held feedback promptly on the next refresh.
            self._transient_expires_at = self._now()
        self._hold = active

    def set_error(self, code) -> None:
        self._error_code = code
        if self._transient_display_value is None and code is not None:
            if code != self._display_value:
                self._display_value = code
                self._surface.show_display(code, page=self._page)

    def clear_error(self) -> None:
        self._error_code = None

    def force_refresh(self) -> None:
        if self._display_value is not None:
            self._surface.show_display(self._display_value, page=self._page)

    def clear_transient(self) -> None:
        self._transient_display_value = None
        self._transient_expires_at = None
        self._last_transient_value = None

    def refresh(self, transport_step, idle_value=None) -> None:
        self._expire_transient()
        value = self._idle_or_transient_value(transport_step, idle_value)
        if value != self._display_value:
            self._display_value = value
            self._surface.show_display(value, page=self._page)

    def _now(self) -> float:
        return finite_float(safe_call(self._clock, default=0.0), 0.0)

    def _expire_transient(self) -> None:
        if self._transient_display_value is None:
            return
        if self._hold:
            return
        if self._now() >= self._transient_expires_at:
            self._transient_display_value = None
            self._transient_expires_at = None

    def _idle_or_transient_value(self, transport_step, idle_value=None):
        if self._transient_display_value is not None:
            return self._transient_display_value
        if transport_step is not None:
            return transport_step
        if self._error_code is not None:
            return self._error_code
        if self._has_shown_value and idle_value is not None:
            return idle_value
        if self._last_transient_value is not None:
            return self._last_transient_value
        return self._display_value
