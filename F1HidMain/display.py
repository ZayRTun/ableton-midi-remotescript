"""Display glyph masks and transient/idle display state for F1HidMain.

Two 7-segment digits driven by segment bitmasks. The bit order matches the
helper's 81-byte output report layout and is defined here in one place:

    g = 1 << 0
    c = 1 << 1
    b = 1 << 2
    a = 1 << 3
    f = 1 << 4
    e = 1 << 5
    d = 1 << 6

Numeric values 0-99 show zero-padded; 100-127 show 00-27 with the right dot
(V2 convention). Negative values show a minus sign on the left digit and the
magnitude's ones digit on the right; a right dot marks a two-digit magnitude
(so -2 shows ``-2`` and -12 shows ``-2.``) within the signed setting range.
Glyph pairs (``KE``, ``St``, ``VE``, ...) show one glyph per digit.
"""

import time

from .feedback import NullSurfaceOutput
from .safety import finite_float, safe_call

DISPLAY_TRANSIENT_SECONDS = 2.0

# Segment bit order (must match the helper's output report mapping).
SEGMENT_G = 1 << 0
SEGMENT_C = 1 << 1
SEGMENT_B = 1 << 2
SEGMENT_A = 1 << 3
SEGMENT_F = 1 << 4
SEGMENT_E = 1 << 5
SEGMENT_D = 1 << 6

GLYPH_MASKS = {
    "0": SEGMENT_A | SEGMENT_B | SEGMENT_C | SEGMENT_D | SEGMENT_E
    | SEGMENT_F,
    "1": SEGMENT_B | SEGMENT_C,
    "2": SEGMENT_A | SEGMENT_B | SEGMENT_D | SEGMENT_E | SEGMENT_G,
    "3": SEGMENT_A | SEGMENT_B | SEGMENT_C | SEGMENT_D | SEGMENT_G,
    "4": SEGMENT_B | SEGMENT_C | SEGMENT_F | SEGMENT_G,
    "5": SEGMENT_A | SEGMENT_C | SEGMENT_D | SEGMENT_F | SEGMENT_G,
    "6": SEGMENT_A | SEGMENT_C | SEGMENT_D | SEGMENT_E | SEGMENT_F
    | SEGMENT_G,
    "7": SEGMENT_A | SEGMENT_B | SEGMENT_C,
    "8": SEGMENT_A | SEGMENT_B | SEGMENT_C | SEGMENT_D | SEGMENT_E
    | SEGMENT_F | SEGMENT_G,
    "9": SEGMENT_A | SEGMENT_B | SEGMENT_C | SEGMENT_D | SEGMENT_F
    | SEGMENT_G,
    "K": SEGMENT_B | SEGMENT_C | SEGMENT_E | SEGMENT_F | SEGMENT_G,
    "E": SEGMENT_A | SEGMENT_D | SEGMENT_E | SEGMENT_F | SEGMENT_G,
    "S": SEGMENT_A | SEGMENT_C | SEGMENT_D | SEGMENT_F | SEGMENT_G,
    "t": SEGMENT_D | SEGMENT_E | SEGMENT_F | SEGMENT_G,
    "A": SEGMENT_A | SEGMENT_B | SEGMENT_C | SEGMENT_E | SEGMENT_F
    | SEGMENT_G,
    "b": SEGMENT_C | SEGMENT_D | SEGMENT_E | SEGMENT_F | SEGMENT_G,
    "C": SEGMENT_A | SEGMENT_D | SEGMENT_E | SEGMENT_F,
    "d": SEGMENT_B | SEGMENT_C | SEGMENT_D | SEGMENT_E | SEGMENT_G,
    "F": SEGMENT_A | SEGMENT_E | SEGMENT_F | SEGMENT_G,
    "H": SEGMENT_B | SEGMENT_C | SEGMENT_E | SEGMENT_F | SEGMENT_G,
    "L": SEGMENT_D | SEGMENT_E | SEGMENT_F,
    "n": SEGMENT_C | SEGMENT_E | SEGMENT_G,
    "o": SEGMENT_C | SEGMENT_D | SEGMENT_E | SEGMENT_G,
    "P": SEGMENT_A | SEGMENT_B | SEGMENT_E | SEGMENT_F | SEGMENT_G,
    "r": SEGMENT_E | SEGMENT_G,
    "U": SEGMENT_B | SEGMENT_C | SEGMENT_D | SEGMENT_E | SEGMENT_F,
    "V": SEGMENT_C | SEGMENT_D | SEGMENT_E,
    "y": SEGMENT_B | SEGMENT_C | SEGMENT_D | SEGMENT_F | SEGMENT_G,
    "-": SEGMENT_G,
    " ": 0,
}

DIGIT_MASKS = tuple(GLYPH_MASKS[str(digit)] for digit in range(10))


def glyph_mask(glyph):
    """Return the 7-bit segment mask for a single glyph character."""
    return GLYPH_MASKS[glyph]


def number_display(value):
    """Split a numeric display value into digit glyphs and the right dot.

    0-99 show zero-padded without a dot; 100-127 show ``value - 100`` with
    the right dot. The value is masked to 7 bits first.
    """
    value = int(value) & 0x7F
    number, dot = (value, False) if value <= 99 else (value - 100, True)
    return (str(number // 10), str(number % 10), dot)


def signed_display_parts(value):
    """Split a negative int into minus sign, ones digit and tens dot."""
    magnitude = abs(int(value))
    return ("-", str(magnitude % 10), False, magnitude >= 10)


def display_parts(value):
    """Convert a display value into ``(left, right, left_dot, right_dot)``.

    Accepts an int (numeric convention, including signed values with a
    minus sign and right-dot two-digit marker) or a string (last two
    characters, repeated when only one is given).
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value[-2:] if len(value) >= 2 else value * 2
        return (text[0], text[1], False, False)
    if isinstance(value, bool):
        value = int(value)
    number = int(value)
    if number < 0:
        return signed_display_parts(number)
    left, right, dot = number_display(number)
    return (left, right, False, dot)


class DisplayState:
    """Display transient/idle state (2-second transients, latched errors)."""

    def __init__(self, surface=None, clock=None):
        self._surface = surface if surface is not None else NullSurfaceOutput()
        self._clock = clock if clock is not None else time.monotonic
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
        self._emit(value)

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
                self._emit(code)

    def force_refresh(self) -> None:
        if self._display_value is not None:
            self._emit(self._display_value)

    def refresh(
        self,
        transport_step,
        idle_value=None,
        *,
        allow_idle_early: bool = False,
    ) -> None:
        """Refresh to the transient, error, transport step or idle value.

        ``allow_idle_early`` lets a caller (the controller's idle beat)
        display an idle value before any transient has made idle values
        eligible. Once that kind of idle value is selected, normal idle
        values become eligible too so a stop or input restores the layer
        idle instead of leaving the early value stuck. Default callers keep
        the existing transient-then-idle behavior.
        """
        self._expire_transient()
        value = self._idle_or_transient_value(
            transport_step,
            idle_value,
            allow_idle_early=allow_idle_early,
        )
        if value != self._display_value:
            self._display_value = value
            self._emit(value)

    def _emit(self, value) -> None:
        parts = display_parts(value)
        if parts is None:
            return
        left, right, left_dot, right_dot = parts
        self._surface.show_display(
            left, right, left_dot=left_dot, right_dot=right_dot
        )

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

    def _idle_or_transient_value(
        self,
        transport_step,
        idle_value=None,
        *,
        allow_idle_early=False,
    ):
        if self._transient_display_value is not None:
            return self._transient_display_value
        if transport_step is not None:
            return transport_step
        if self._error_code is not None:
            return self._error_code
        if idle_value is not None and (
            self._has_shown_value or allow_idle_early
        ):
            self._has_shown_value = True
            return idle_value
        if self._last_transient_value is not None:
            return self._last_transient_value
        return self._display_value
