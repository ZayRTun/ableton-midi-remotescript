"""Headless controller/router for F1HidMain (ticket 21 foundation).

``HidController`` accepts semantic input events and owns the state that is
layer-independent: the active layer and the SHIFT layer menu, the
transport jobs that every layer shares (SYNC play/stop, QUANT record
quantization, CAPTURE session record, REVERSE undo, TYPE Clip/Device
detail view), the display transient state and the feedback renderer.

Layer handlers (Session, Mixer/Track, Device, Sequencer) arrive with
tickets 22+; until they land every layer-specific control (pads outside
the SHIFT menu, BROWSE, SIZE, S1-S4, encoder, knobs, faders) is reserved:
it does nothing and keeps its normal LED state.
"""

import time

from .backend import RecordQuantization
from .display import DisplayState
from .events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
    Refresh,
)
from .feedback import LedState, PadColour
from .safety import safe_bool, safe_call

# Layers in menu order (top-row pads 0-3, left to right).
LAYERS = ("SESSION", "MIXER", "DEVICE", "SEQUENCER")
LAYER_DISPLAY_NAMES = {
    "SESSION": "Session",
    "MIXER": "Mixer/Track",
    "DEVICE": "Device",
    "SEQUENCER": "Sequencer",
}
LAYER_PAD_COLOURS = {
    "SESSION": PadColour.LAYER_SESSION,
    "MIXER": PadColour.LAYER_MIXER,
    "DEVICE": PadColour.LAYER_DEVICE,
    "SEQUENCER": PadColour.LAYER_SEQUENCER,
}
LAYER_PAD_DIM_COLOURS = {
    "SESSION": PadColour.LAYER_SESSION_DIM,
    "MIXER": PadColour.LAYER_MIXER_DIM,
    "DEVICE": PadColour.LAYER_DEVICE_DIM,
    "SEQUENCER": PadColour.LAYER_SEQUENCER_DIM,
}

# Record-quantization cycle and display codes (V2 convention; codes >= 100
# show the right dot). The full recording session port lands with the
# sequencer tickets.
RECORD_QUANTIZATION_CYCLE = (
    RecordQuantization.OFF,
    RecordQuantization.QUARTER,
    RecordQuantization.EIGHTH,
    RecordQuantization.EIGHTH_TRIPLET,
    RecordQuantization.SIXTEENTH,
    RecordQuantization.SIXTEENTH_TRIPLET,
    RecordQuantization.THIRTY_SECOND,
)
RECORD_QUANTIZATION_DISPLAY_CODES = {
    RecordQuantization.OFF: 0,
    RecordQuantization.QUARTER: 4,
    RecordQuantization.EIGHTH: 8,
    RecordQuantization.EIGHTH_TRIPLET: 108,
    RecordQuantization.SIXTEENTH: 16,
    RecordQuantization.SIXTEENTH_TRIPLET: 116,
    RecordQuantization.THIRTY_SECOND: 32,
}

MISSING_BRIDGE_MESSAGE = (
    "F1HidMain: F1Bridge control surface not found; audition will be silent"
)
TRANSPORT_FAILED_MESSAGE = "F1HidMain: failed to toggle Song transport"
UNDO_FAILED_MESSAGE = "F1HidMain: failed to undo the last action"
RECORD_FAILED_MESSAGE = "F1HidMain: failed to update Live recording state"
QUANTIZATION_FAILED_MESSAGE = (
    "F1HidMain: failed to set record quantization"
)
VIEW_FAILED_MESSAGE = "F1HidMain: failed to toggle Clip/Device detail view"

# Display error codes (latched until the next display action).
ERROR_CODE_BRIDGE = 90
ERROR_CODE_RECORD = 94
ERROR_CODE_ACTION = 95
ERROR_CODE_OTHER = 99


class HidController:
    """Routes semantic events to layer-independent jobs and feedback."""

    def __init__(self, backend, surface, log_message=None, clock=None):
        self._backend = backend
        self._surface = surface
        self._log_message = (
            log_message if log_message is not None else (lambda message: None)
        )
        self._clock = clock if clock is not None else time.monotonic
        self._display = DisplayState(surface, clock=self._clock)
        self._layer = LAYERS[0]
        self._shift_held = False
        self._bridge = None
        self._input_started = False
        self._handling_event = False
        self._refresh_pending = False
        self._render_feedback()

    # -- observable state --------------------------------------------------

    @property
    def active_layer(self):
        return self._layer

    @property
    def shift_menu_open(self):
        return self._shift_held

    @property
    def display_value(self):
        return self._display.value

    @property
    def bridge_available(self):
        bridge = self._bridge
        if bridge is None:
            return False
        available = getattr(bridge, "is_available", True)
        if callable(available):
            available = safe_call(available, default=True)
        return bool(available)

    def set_bridge(self, bridge):
        """Install the F1Bridge control surface used for audition notes."""
        self._bridge = bridge

    # -- event entry point --------------------------------------------------

    def handle(self, event):
        if isinstance(event, Refresh):
            if self._handling_event:
                self._refresh_pending = True
                return
            self._refresh_state()
            return
        self._input_started = True
        self._handling_event = True
        try:
            self._handle_input_event(event)
        finally:
            self._handling_event = False
            if self._refresh_pending:
                self._refresh_pending = False
                self._refresh_state()

    def _handle_input_event(self, event):
        if isinstance(event, PadPress):
            self._dispatch_pad_press(event.index)
        elif isinstance(event, PadRelease):
            self._dispatch_pad_release(event.index)
        elif isinstance(event, ButtonPress):
            self._dispatch_button_press(event.name)
        elif isinstance(event, ButtonRelease):
            self._dispatch_button_release(event.name)
        elif isinstance(event, EncoderDelta):
            pass  # reserved until layer handlers land (tickets 22+)
        elif isinstance(event, KnobValue):
            pass  # reserved until layer handlers land (tickets 22+)
        elif isinstance(event, FaderValue):
            pass  # reserved until layer handlers land (tickets 22+)

    # -- SHIFT layer menu ----------------------------------------------------

    def _dispatch_pad_press(self, index):
        if self._shift_held and 0 <= index < len(LAYERS):
            self._select_layer(LAYERS[index])
            return
        # Pads outside the menu are owned by layer handlers (tickets 22+).

    def _dispatch_pad_release(self, index):
        # Draft/commit pad semantics arrive with the layer handlers.
        return

    def _dispatch_button_press(self, name):
        if name == "SHIFT":
            self._open_layer_menu()
        elif name == "SYNC":
            self._toggle_transport()
        elif name == "QUANT":
            self._cycle_record_quantization()
        elif name == "CAPTURE":
            self._toggle_session_record()
        elif name == "REVERSE":
            self._undo_last_action()
        elif name == "TYPE":
            self._toggle_detail_view()
        # BROWSE, SIZE, S1-S4 and ENCODER_PUSH are reserved until the
        # layer handlers land (tickets 22+).

    def _dispatch_button_release(self, name):
        if name == "SHIFT":
            self._close_layer_menu()
        # Buttons without a modifier role fire on press; nothing to do.

    def _open_layer_menu(self):
        self._shift_held = True
        self._display.set_hold(True)
        self._show_layer_number()
        self._show_info(
            "F1: Layer — %s" % LAYER_DISPLAY_NAMES[self._layer]
        )
        self._render_feedback()

    def _close_layer_menu(self):
        self._shift_held = False
        self._display.set_hold(False)
        self._render_feedback()

    def _select_layer(self, layer):
        if layer == self._layer:
            self._show_layer_number()
            self._render_feedback()
            return
        # A layer change cancels uncommitted holds and drafts; audition
        # note release joins with the layer handlers (tickets 22+).
        self._layer = layer
        self._show_layer_number()
        self._show_info("F1: Layer — %s" % LAYER_DISPLAY_NAMES[layer])
        self._render_feedback()

    def _show_layer_number(self):
        self._display.show(LAYERS.index(self._layer) + 1)

    # -- layer-independent button jobs ---------------------------------------

    def _toggle_transport(self):
        if safe_bool(self._backend.song_is_playing):
            requested = safe_bool(self._backend.stop_playing)
        else:
            requested = safe_bool(self._backend.start_playing)
        if not requested:
            self._report_status(TRANSPORT_FAILED_MESSAGE)
        self.refresh_transport_led()
        self._refresh_display()

    def _cycle_record_quantization(self):
        current = safe_call(
            self._backend.song_recording_quantization,
            default=RECORD_QUANTIZATION_CYCLE[0],
        )
        if current not in RECORD_QUANTIZATION_CYCLE:
            current = RECORD_QUANTIZATION_CYCLE[0]
        index = RECORD_QUANTIZATION_CYCLE.index(current)
        quantization = RECORD_QUANTIZATION_CYCLE[
            (index + 1) % len(RECORD_QUANTIZATION_CYCLE)
        ]
        if not safe_bool(
            self._backend.set_song_recording_quantization, quantization
        ):
            self._report_status(QUANTIZATION_FAILED_MESSAGE)
            return
        self._display.show(RECORD_QUANTIZATION_DISPLAY_CODES[quantization])
        self._show_info(
            "F1: Record quantization — %s" % quantization.value
        )

    def _toggle_session_record(self):
        enabled = not safe_bool(self._backend.song_session_record)
        if not safe_bool(self._backend.set_song_session_record, enabled):
            self._report_status(RECORD_FAILED_MESSAGE)
            return
        self._render_button_leds()
        self._show_info(
            "F1: Record %s" % ("on" if enabled else "off")
        )

    def _undo_last_action(self):
        if not safe_bool(self._backend.undo):
            self._report_status(UNDO_FAILED_MESSAGE)
            return
        self._show_info("F1: Undo")

    def _toggle_detail_view(self):
        state = safe_call(self._backend.toggle_clip_device_view, default=None)
        if state is None:
            self._report_status(VIEW_FAILED_MESSAGE)
            return
        self._render_button_leds()
        if state == "clip":
            self._show_info("F1: Detail view — Clip View")
        elif state == "device":
            self._show_info("F1: Detail view — Device View")

    # -- feedback rendering ---------------------------------------------------

    def refresh_transport_led(self):
        self._render_button_leds()

    def _render_feedback(self):
        self._render_pads()
        self._render_button_leds()

    def _render_pads(self):
        if self._shift_held:
            for index, layer in enumerate(LAYERS):
                if layer == self._layer:
                    self._surface.set_pad_colour(
                        index, LAYER_PAD_COLOURS[layer]
                    )
                else:
                    self._surface.set_pad_colour(
                        index, LAYER_PAD_DIM_COLOURS[layer]
                    )
            for index in range(len(LAYERS), 16):
                self._surface.set_pad_colour(index, PadColour.OFF)
            return
        # Layer content rendering arrives with the layer handlers
        # (tickets 22+); pads are off until then.
        for index in range(16):
            self._surface.set_pad_colour(index, PadColour.OFF)

    def _render_button_leds(self):
        if self._shift_held:
            self._surface.set_button_led("SHIFT", LedState.BRIGHT)
        else:
            self._surface.set_button_led("SHIFT", LedState.OFF)
        if safe_bool(self._backend.song_is_playing):
            self._surface.set_button_led("SYNC", LedState.BRIGHT)
        else:
            self._surface.set_button_led("SYNC", LedState.OFF)
        if safe_bool(self._backend.song_session_record):
            self._surface.set_button_led("CAPTURE", LedState.BRIGHT)
        else:
            self._surface.set_button_led("CAPTURE", LedState.OFF)
        self._render_type_led()
        for name in ("QUANT", "REVERSE", "BROWSE", "SIZE", "S1", "S2",
                     "S3", "S4", "ENCODER_PUSH"):
            self._surface.set_button_led(name, LedState.OFF)

    def _render_type_led(self):
        state = safe_call(self._backend.detail_view_state, default="hidden")
        if state == "device":
            led = LedState.BRIGHT
        elif state == "clip":
            led = LedState.DIM
        else:
            led = LedState.OFF
        self._surface.set_button_led("TYPE", led)

    def _refresh_state(self):
        self._render_feedback()
        self._refresh_display()

    def _refresh_display(self):
        # Layer-specific idle values arrive with the layer handlers.
        self._display.refresh(None, None)

    def resend_all_feedback(self):
        """Repaint pads, LEDs and the display (after a helper restart)."""
        self._render_feedback()
        self._display.force_refresh()
        self._surface.resend()

    def release_all(self):
        """Drop held state (disconnect cleanup)."""
        self._shift_held = False
        self._display.set_hold(False)
        self._render_feedback()

    # -- periodic tick ---------------------------------------------------------

    def tick(self):
        """Refresh LEDs from the backend and expire display transients."""
        self._render_button_leds()
        self._refresh_display()

    # -- status reporting --------------------------------------------------------

    def _show_info(self, message):
        self._surface.show_status(message)

    def _error_display_code_for(self, message):
        if not isinstance(message, str) or not message.startswith(
            "F1HidMain:"
        ):
            return None
        if message == MISSING_BRIDGE_MESSAGE:
            return ERROR_CODE_BRIDGE
        if message == RECORD_FAILED_MESSAGE:
            return ERROR_CODE_RECORD
        if message in (TRANSPORT_FAILED_MESSAGE, UNDO_FAILED_MESSAGE,
                       QUANTIZATION_FAILED_MESSAGE, VIEW_FAILED_MESSAGE):
            return ERROR_CODE_ACTION
        if "failed" in message.casefold():
            return ERROR_CODE_OTHER
        return None

    def _report_status(self, message):
        self._log_message(message)
        self._surface.show_status(message)
        code = self._error_display_code_for(message)
        if code is not None and self._input_started:
            self._display.set_error(code)
