"""Headless controller/router for F1HidMain.

``HidController`` accepts semantic input events and owns everything that
is layer-independent: the active layer (startup ``SESSION``) and the
SHIFT layer menu, the shared transport/record/undo/detail-view jobs that
every layer reuses (SYNC, QUANT, CAPTURE, REVERSE, TYPE), the single
active modifier with its bright LED and the tap/hold policy, held-control
cleanup on layer changes, the display transient/idle state, and the
feedback renderer (pads, button LEDs, bottom LED halves, display).

Layer-specific controls are delegated to the layer handlers declared in
``session_layer``, ``mixer_layer``, ``device_layer`` and
``sequencer_layer``; their tables mark controls that intentionally have no
action in a layer as ``RESERVED`` (no action, normal LED state).

Input policy (architecture contract): non-pad buttons with a modifier
role fire their tap action on release unless the modifier was consumed;
buttons without a modifier role fire on press; pads react immediately on
press. Only one modifier is active at a time.
"""

import time

from . import device_layer, mixer_layer, sequencer_layer, session_layer
from .backend import (
    BAR_BEATS,
    ClipKind,
    SelectedClipState,
    TrackMode,
)
from .device_controls import PARAMETER_WRITE_FAILED_MESSAGE
from .recording import (
    DEFAULT_RECORD_QUANTIZATION,
    RECORD_FAILED_MESSAGE,
    RECORD_QUANTIZATION_CYCLE,
    RECORD_QUANTIZATION_DISPLAY_CODES,
    RECORD_STEPS_MODE_MESSAGE,
    RECORD_UNAVAILABLE_MESSAGE,
    RecordingSession,
)
from .sequencer_state import (
    MISSING_BRIDGE_MESSAGE,
    PANIC_MESSAGE,
    ROOT_WRITE_FAILED_MESSAGE,
    SCALE_WRITE_FAILED_MESSAGE,
)
from .sequencer_steps import (
    COPY_FAILED_MESSAGE,
    COPY_RECORDING_MESSAGE,
    LOOP_RECORDING_MESSAGE,
    LOOP_WRITE_FAILED_MESSAGE,
)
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
from .layers import (
    ACTION_DETAIL_VIEW_TOGGLE,
    ACTION_RECORD_QUANTIZATION_CYCLE,
    ACTION_RECORD_TOGGLE,
    ACTION_STOP_ALL_CLIPS,
    ACTION_TRANSPORT_TOGGLE,
    ACTION_UNDO,
    BUTTON_CONTROLS,
    LAYERS,
    RESERVED,
    SHARED_ACTIONS,
    LayerContext,
    declarations_from_modules,
    fader_control,
    knob_control,
    layer_problems,
)
from .safety import safe_bool, safe_call

LAYER_MODULES = (session_layer, mixer_layer, device_layer, sequencer_layer)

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

TRANSPORT_FAILED_MESSAGE = "F1HidMain: failed to toggle Song transport"
UNDO_FAILED_MESSAGE = "F1HidMain: failed to undo the last action"
QUANTIZATION_FAILED_MESSAGE = RECORD_FAILED_MESSAGE
VIEW_FAILED_MESSAGE = "F1HidMain: failed to toggle Clip/Device detail view"
STOP_ALL_CLIPS_FAILED_MESSAGE = "F1HidMain: failed to stop all clips"
STALE_INPUT_MESSAGE = "F1HidMain: released stale input state"
INPUT_STALE_TIMEOUT_SECONDS = 8.0

# Display error codes (latched until the next display action).
ERROR_CODE_BRIDGE = 90
ERROR_CODE_PARAMETER = 91
ERROR_CODE_CLIP = 93
ERROR_CODE_RECORD = 94
ERROR_CODE_ACTION = 95
ERROR_CODE_STALE_INPUT = 96
ERROR_CODE_OTHER = 99


class HidController:
    """Routes semantic events to layers, shared jobs and feedback."""

    def __init__(
        self,
        backend,
        surface,
        log_message=None,
        clock=None,
        session_highlight=None,
    ):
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
        # Input tracking used by the stale-input watchdog.
        self._input_started = False
        self._handling_event = False
        self._in_refresh_state = False
        self._refresh_pending = False
        self._callback_error_times = {}
        self._last_input_at = self._now()
        self._held_buttons = set()
        self._held_pads = set()
        # Single active modifier with bright LED; consumed modifiers had
        # their gesture and must not fire their release-time tap.
        self._active_modifier = None
        self._consumed_modifiers = set()
        self._recording_session = RecordingSession(
            backend, log_message=self._log_message
        )
        self._declarations = {
            declaration.name: declaration
            for declaration in declarations_from_modules(LAYER_MODULES)
        }
        self._context = LayerContext(
            backend, surface, self._display, self._clock
        )
        self._context.show_info = self._show_info
        self._context.report_error = self._report_status
        self._context.refresh_feedback = self._request_render
        self._context.session_highlight = session_highlight
        self._context.held_buttons = lambda: frozenset(
            self._held_buttons
        )
        self._context.bridge = self._available_bridge
        self._context.log_message = self._log_message
        self._context.consume_modifier = self._consume_modifier
        self._handlers = {}
        for module in LAYER_MODULES:
            declaration = module.DECLARATION
            self._handlers[declaration.name] = module.HANDLER_CLASS(
                self._context
            )
        self._validate_layer_tables()
        self._handlers[self._layer].on_layer_activated()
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
    def active_modifier(self):
        """The single active modifier button name, or ``None``."""
        return self._active_modifier

    @property
    def held_buttons(self):
        """Currently pressed button names (input tracking seam)."""
        return frozenset(self._held_buttons)

    @property
    def held_pads(self):
        """Currently pressed pad indices (input tracking seam)."""
        return frozenset(self._held_pads)

    @property
    def last_input_at(self):
        """Monotonic timestamp of the last input event (watchdog seam)."""
        return self._last_input_at

    @property
    def recording(self):
        return self._recording_session.recording

    @property
    def record_quantization(self):
        return self._recording_session.quantization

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

    def report_missing_bridge(self):
        """Report the missing F1Bridge status (startup parity)."""
        self._report_status(MISSING_BRIDGE_MESSAGE)

    def _available_bridge(self):
        return self._bridge if self.bridge_available else None

    # -- event entry point --------------------------------------------------

    def _log_event_error(self, source, error):
        now = time.monotonic()
        last = self._callback_error_times.get(source)
        if last is not None and now - last < 2.0:
            return
        self._callback_error_times[source] = now
        self._log_message(
            "F1HidMain: %s callback failed: %r" % (source, error)
        )

    def handle(self, event):
        try:
            self._handle_event(event)
        except Exception as error:
            self._log_event_error(
                "refresh" if isinstance(event, Refresh) else "event", error
            )

    def _handle_event(self, event):
        if isinstance(event, Refresh):
            if self._handling_event or self._in_refresh_state:
                self._refresh_pending = True
                return
            self._refresh_state()
            return
        self._input_started = True
        self._last_input_at = self._now()
        self._handling_event = True
        try:
            self._handle_input_event(event)
            if self._settle_recording_context():
                self._refresh_after_record_change()
        finally:
            self._handling_event = False
            self._process_pending_refresh()

    def _process_pending_refresh(self):
        if self._handling_event or self._in_refresh_state:
            return
        while self._refresh_pending:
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
            self._dispatch_encoder(event.delta)
        elif isinstance(event, KnobValue):
            self._dispatch_knob(event.index, event.value)
        elif isinstance(event, FaderValue):
            self._dispatch_fader(event.index, event.value)

    # -- pads ----------------------------------------------------------------

    def _dispatch_pad_press(self, index):
        if not 0 <= index < 16:
            return
        self._held_pads.add(index)
        if self._shift_held:
            # Layer menu: top-row pads latch a layer, the rest is inert.
            if index < len(LAYERS):
                self._select_layer(LAYERS[index])
            return
        modifier = self._active_modifier
        handler = self._active_handler()
        handler.handle_pad_press(index, modifier)
        if modifier is not None:
            # Any control event while a modifier is held uses it up, so
            # the modifier's own release never fires a stray tap.
            self._consume_modifier(modifier)

    def _dispatch_pad_release(self, index):
        self._held_pads.discard(index)
        if self._shift_held:
            return
        self._active_handler().handle_pad_release(index)

    # -- buttons ---------------------------------------------------------------

    def _dispatch_button_press(self, name):
        if name not in BUTTON_CONTROLS:
            return
        self._held_buttons.add(name)
        if name == "ENCODER_PUSH" and "TYPE" in self._held_buttons:
            # TYPE + ENCODER_PUSH is the live-show panic gesture: it takes
            # precedence over every layer/mode action and releases all
            # held inputs/notes.
            self.panic_release_inputs()
            return
        if name == "SHIFT":
            self._open_layer_menu()
            return
        if self._shift_held:
            # The layer menu is exclusive: only SHIFT and the layer pads
            # are live while it is open.
            return
        declaration = self._active_declaration()
        action = declaration.binding(name)
        if action is not RESERVED and action not in SHARED_ACTIONS:
            handler = self._active_handler()
            handler.handle_button_press(name, action, self._active_modifier)
        elif action in SHARED_ACTIONS:
            self._active_handler().handle_shared_button_press(name)
        if declaration.is_modifier(name):
            if self._active_modifier is None:
                self._active_modifier = name
                self._render_button_leds()
            # A modifier press never fires its tap; the release does.
            return
        self._fire_button_action(name, action)

    def _dispatch_button_release(self, name):
        self._held_buttons.discard(name)
        if name == "SHIFT":
            if self._shift_held:
                self._close_layer_menu()
            return
        if self._shift_held:
            return
        declaration = self._active_declaration()
        action = declaration.binding(name)
        layer_owned = action is not RESERVED and action not in SHARED_ACTIONS
        handler = self._active_handler()
        if name in self._consumed_modifiers:
            self._consumed_modifiers.discard(name)
            if self._active_modifier == name:
                self._active_modifier = None
                self._render_button_leds()
            if layer_owned:
                handler.handle_button_release(name, action)
            self._render_feedback()
            return
        if name == self._active_modifier:
            # Modifier-role tap fires on release unless it was consumed.
            self._active_modifier = None
            self._render_button_leds()
            self._fire_button_action(name, action)
            if layer_owned:
                handler.handle_button_release(name, action)
            return
        if layer_owned:
            handler.handle_button_release(name, action)

    def _fire_button_action(self, name, action):
        """Run a button's tap action at the policy-correct moment."""
        declaration = self._active_declaration()
        if action is RESERVED:
            # Reserved controls do nothing and keep their LED state.
            if self._active_modifier is not None:
                self._consume_modifier(self._active_modifier)
            return
        if action in SHARED_ACTIONS:
            # Shared jobs are layer-independent and ignore modifiers.
            self._run_shared_action(action)
            return
        handler = self._active_handler()
        handled = handler.handle_button_action(
            action, name, self._active_modifier
        )
        if self._active_modifier is not None:
            self._consume_modifier(self._active_modifier)

    def _run_shared_action(self, action):
        if action == ACTION_TRANSPORT_TOGGLE:
            self._toggle_transport()
        elif action == ACTION_RECORD_QUANTIZATION_CYCLE:
            self._cycle_record_quantization()
        elif action == ACTION_RECORD_TOGGLE:
            self._toggle_session_record()
        elif action == ACTION_UNDO:
            self._undo_last_action()
        elif action == ACTION_DETAIL_VIEW_TOGGLE:
            self._toggle_detail_view()
        elif action == ACTION_STOP_ALL_CLIPS:
            self._stop_all_clips()

    def _stop_all_clips(self):
        if not safe_bool(self._backend.stop_all_clips):
            self._report_status(STOP_ALL_CLIPS_FAILED_MESSAGE)
            return
        self._active_handler().refresh()
        self._render_feedback()
        self._show_info("F1: Stopped all clips")

    # -- analog controls ---------------------------------------------------------

    def _dispatch_encoder(self, delta):
        if self._shift_held:
            return
        declaration = self._active_declaration()
        if (
            declaration.binding("ENCODER_TURN") is RESERVED
            and self._active_modifier is None
        ):
            return
        modifier = self._active_modifier
        self._active_handler().handle_encoder(delta, modifier)
        if modifier is not None:
            self._consume_modifier(modifier)

    def _dispatch_knob(self, index, value):
        self._dispatch_analog(index, value, knob_control, "handle_knob")

    def _dispatch_fader(self, index, value):
        self._dispatch_analog(index, value, fader_control, "handle_fader")

    def _dispatch_analog(self, index, value, control_for, handler_method):
        if not 0 <= index < 4:
            return
        if self._shift_held:
            return
        control = control_for(index)
        declaration = self._active_declaration()
        if (
            declaration.binding(control) is RESERVED
            and self._active_modifier is None
        ):
            return
        modifier = self._active_modifier
        getattr(self._active_handler(), handler_method)(
            index, value, modifier
        )
        if modifier is not None:
            self._consume_modifier(modifier)

    # -- modifiers -----------------------------------------------------------

    def _consume_modifier(self, name):
        """Mark ``name`` used: its release must not fire the tap action."""
        self._consumed_modifiers.add(name)
        if self._active_modifier == name:
            self._active_modifier = None
            self._render_button_leds()

    def _has_pressed_input_state(self):
        if (
            self._held_pads
            or self._held_buttons
            or self._active_modifier is not None
            or self._shift_held
            or self._consumed_modifiers
        ):
            return True
        for handler in self._handlers.values():
            getter = getattr(handler, "has_held_state", None)
            if not callable(getter):
                continue
            if safe_bool(getter):
                return True
        return False

    def _release_bridge_notes(self):
        bridge = self._available_bridge()
        if bridge is None:
            return
        release_all = getattr(bridge, "release_all_notes", None)
        if callable(release_all):
            safe_call(release_all)

    def _clear_held_input_state(self):
        self._held_buttons.clear()
        self._held_pads.clear()
        self._active_modifier = None
        self._consumed_modifiers.clear()

    def _release_held_inputs(self, message=None, render=True):
        """Drop all held state without writing partial data."""
        self._active_handler().release_holds()
        self._release_bridge_notes()
        self._clear_held_input_state()
        self._last_input_at = self._now()
        if render:
            self._render_feedback()
            self._refresh_display()
        if message is not None:
            self._report_status(message)

    def panic_release_inputs(self):
        """Release all held inputs/notes immediately (live-show panic)."""
        self._shift_held = False
        self._display.set_hold(False)
        self._release_held_inputs(PANIC_MESSAGE)

    def _check_input_watchdog(self):
        if not self._has_pressed_input_state():
            return
        if self._last_input_at is None:
            return
        if self._now() - self._last_input_at < INPUT_STALE_TIMEOUT_SECONDS:
            return
        self._shift_held = False
        self._display.set_hold(False)
        self._release_held_inputs(STALE_INPUT_MESSAGE)

    # -- SHIFT layer menu ----------------------------------------------------

    def _open_layer_menu(self):
        if self._shift_held:
            return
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
        # Releasing SHIFT returns the pads to the active layer.
        self._active_handler().refresh()
        self._render_feedback()

    def _select_layer(self, layer):
        if layer == self._layer:
            self._show_layer_number()
            self._render_feedback()
            return
        previous = self._handlers[self._layer]
        # A layer change cancels uncommitted holds and drafts, releases
        # audition notes, clears held state and never writes partial
        # data; the previous layer also drops exclusive Live state such
        # as the native session highlight.
        previous.release_holds()
        previous.on_layer_deactivated()
        self._release_bridge_notes()
        self._clear_held_input_state()
        self._layer = layer
        handler = self._handlers[layer]
        handler.on_layer_activated()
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
        failed = []

        def report_status(message):
            failed.append(message)
            self._report_status(message)

        self._recording_session.cycle_quantization(
            self._display.show, report_status
        )
        if failed:
            return
        self._show_info(
            "F1: Record quantization — %s"
            % self._recording_session.quantization.value
        )

    def _recording_blocked_by_layer(self):
        handler = self._active_handler()
        allowed = safe_call(
            getattr(handler, "recording_available", None), default=True
        )
        return not bool(allowed)

    def _toggle_session_record(self):
        if self._recording_blocked_by_layer():
            self._report_status(RECORD_STEPS_MODE_MESSAGE)
            return
        if self._recording_session.recording:
            if self._stop_recording():
                self._refresh_after_record_change()
            return
        self._begin_recording()

    def _begin_recording(self):
        backend = self._backend
        clip_state = safe_call(backend.selected_clip_state, default=None)
        if not isinstance(clip_state, SelectedClipState):
            clip_state = SelectedClipState(ClipKind.NONE)
        was_empty = clip_state.kind is ClipKind.EMPTY
        track_mode = safe_call(backend.selected_track_mode, default=None)
        if not isinstance(track_mode, TrackMode):
            track_mode = TrackMode.NONE
        sequencer = self._handlers.get("SEQUENCER")
        record_length = safe_call(
            getattr(sequencer, "pending_record_length", None), default=None
        )
        if record_length is None:
            record_length = BAR_BEATS
        if not self._recording_session.begin(
            track_mode,
            clip_state,
            self._report_status,
            record_length=record_length,
        ):
            return
        if was_empty:
            new_state = safe_call(
                backend.selected_clip_state, default=None
            )
            if (
                isinstance(new_state, SelectedClipState)
                and new_state.kind is ClipKind.MIDI
            ):
                sequencer = self._handlers.get("SEQUENCER")
                apply_scale = getattr(
                    sequencer, "apply_pending_scale_to_selected_clip", None
                )
                if callable(apply_scale):
                    safe_call(apply_scale)
        self._refresh_after_record_change()
        if not self.bridge_available:
            self._report_status(MISSING_BRIDGE_MESSAGE)

    def _stop_recording(self):
        if not self._recording_session.stop(self._report_status):
            return False
        self._render_button_leds()
        return True

    def _refresh_after_record_change(self):
        self._active_handler().refresh()
        self._render_feedback()

    def _handle_record_context_change(self):
        if self._recording_session.handle_context_change(
            self._report_status
        ):
            self._render_button_leds()
            return True
        return False

    def _recording_context_invalid(self):
        track_mode = safe_call(
            self._backend.selected_track_mode, default=None
        )
        if not isinstance(track_mode, TrackMode):
            track_mode = TrackMode.NONE
        clip_state = safe_call(
            self._backend.selected_clip_state, default=None
        )
        if not isinstance(clip_state, SelectedClipState):
            clip_state = SelectedClipState(ClipKind.NONE)
        return (
            track_mode is TrackMode.NONE
            or clip_state.kind not in (ClipKind.EMPTY, ClipKind.MIDI)
        )

    def _settle_recording_context(self):
        changed = self._handle_record_context_change()
        if not self._recording_session.recording:
            return changed
        if (
            self._recording_blocked_by_layer()
            or self._recording_context_invalid()
        ):
            if self._stop_recording():
                changed = True
        return changed

    def _undo_last_action(self):
        handler = self._active_handler()
        token = safe_call(handler.before_undo, default=None)
        if not safe_bool(self._backend.undo):
            safe_call(handler.after_undo, token, False)
            self._report_status(UNDO_FAILED_MESSAGE)
            return
        safe_call(handler.after_undo, token, True)
        self._active_handler().refresh()
        self._render_feedback()
        self._refresh_display()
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

    def _active_handler(self):
        return self._handlers[self._layer]

    def _active_declaration(self):
        return self._declarations[self._layer]

    def _request_render(self):
        """Layer-requested incremental feedback repaint."""
        self._render_feedback()

    def _render_feedback(self):
        self._render_pads()
        self._render_button_leds()
        self._render_bottom_leds()

    def _render_pads(self):
        if self._shift_held:
            # Layer menu: active layer pad bright, other layer pads dim,
            # remaining pads off.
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
        self._active_handler().render_pads(self._surface)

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
        handler = self._active_handler()
        type_override = safe_call(
            handler.button_led_state, "TYPE", default=None
        )
        if type_override is None:
            self._render_type_led()
        else:
            self._surface.set_button_led("TYPE", type_override)
        for name in ("QUANT", "REVERSE", "BROWSE", "SIZE"):
            override = safe_call(handler.button_led_state, name, default=None)
            self._surface.set_button_led(
                name, override if override is not None else LedState.OFF
            )
        # The S button LEDs are the bottom LED halves owned by the active
        # layer; ENCODER_PUSH has no hardware LED.
        if self._active_modifier is not None:
            self._surface.set_button_led(
                self._active_modifier, LedState.BRIGHT
            )

    def _render_type_led(self):
        state = safe_call(self._backend.detail_view_state, default="hidden")
        if state == "device":
            led = LedState.BRIGHT
        elif state == "clip":
            led = LedState.DIM
        else:
            led = LedState.OFF
        self._surface.set_button_led("TYPE", led)

    def _render_bottom_leds(self):
        self._active_handler().render_bottom_leds(self._surface)

    def _refresh_state(self):
        if self._in_refresh_state:
            self._refresh_pending = True
            return
        self._in_refresh_state = True
        try:
            self._settle_recording_context()
            self._active_handler().refresh()
            self._render_feedback()
            self._refresh_display()
        finally:
            self._in_refresh_state = False
            if not self._handling_event:
                self._process_pending_refresh()

    def _refresh_display(self):
        handler = self._active_handler()
        hold = self._shift_held or bool(
            safe_call(handler.display_hold, default=False)
        )
        self._display.set_hold(hold)
        self._display.refresh(
            None, handler.display_idle_value()
        )

    def resend_all_feedback(self):
        """Repaint pads, LEDs and the display (after a helper restart)."""
        self._active_handler().refresh()
        self._render_feedback()
        self._refresh_display()
        self._display.force_refresh()
        self._surface.resend()

    def release_all(self):
        """Drop held state and clear output (disconnect cleanup)."""
        self._active_handler().on_layer_deactivated()
        self._shift_held = False
        self._display.set_hold(False)
        self._release_held_inputs()
        clear = getattr(self._surface, "clear", None)
        if callable(clear):
            safe_call(clear)

    # -- periodic tick ---------------------------------------------------------

    def tick(self):
        """Refresh LEDs from the backend and expire display transients."""
        try:
            self._tick_state()
        except Exception as error:
            self._log_event_error("tick", error)

    def _tick_state(self):
        self._check_input_watchdog()
        if self._settle_recording_context():
            self._active_handler().refresh()
            self._render_feedback()
        self._render_button_leds()
        if not self._shift_held:
            # The SHIFT layer menu is exclusive: layer ticks must not
            # repaint their pads over the menu while SHIFT is held.
            self._active_handler().tick()
        self._refresh_display()

    # -- status reporting --------------------------------------------------------

    def _show_info(self, message):
        self._surface.show_status(message)

    def _error_display_code_for(self, message):
        if isinstance(message, str) and message == PANIC_MESSAGE:
            return ERROR_CODE_STALE_INPUT
        if not isinstance(message, str) or not message.startswith(
            "F1HidMain:"
        ):
            return None
        if message == MISSING_BRIDGE_MESSAGE:
            return ERROR_CODE_BRIDGE
        if message == STALE_INPUT_MESSAGE:
            return ERROR_CODE_STALE_INPUT
        if message in (
            COPY_FAILED_MESSAGE,
            COPY_RECORDING_MESSAGE,
            LOOP_RECORDING_MESSAGE,
        ):
            return ERROR_CODE_CLIP
        if message in (
            PARAMETER_WRITE_FAILED_MESSAGE,
            ROOT_WRITE_FAILED_MESSAGE,
            SCALE_WRITE_FAILED_MESSAGE,
            LOOP_WRITE_FAILED_MESSAGE,
        ):
            return ERROR_CODE_PARAMETER
        if message == RECORD_FAILED_MESSAGE:
            return ERROR_CODE_RECORD
        if message in (TRANSPORT_FAILED_MESSAGE, UNDO_FAILED_MESSAGE,
                       QUANTIZATION_FAILED_MESSAGE, VIEW_FAILED_MESSAGE,
                       STOP_ALL_CLIPS_FAILED_MESSAGE):
            return ERROR_CODE_ACTION
        if "clip" in message.casefold() and "failed" in message.casefold():
            return ERROR_CODE_CLIP
        if "failed" in message.casefold():
            return ERROR_CODE_OTHER
        return None

    def _report_status(self, message):
        self._log_message(message)
        self._surface.show_status(message)
        code = self._error_display_code_for(message)
        if code is not None and self._input_started:
            self._display.set_error(code)

    def _validate_layer_tables(self):
        problems = layer_problems(
            declarations_from_modules(LAYER_MODULES)
        )
        if problems:
            self._log_message(
                "F1HidMain: layer table problems: %s" % "; ".join(problems)
            )

    def _now(self):
        try:
            return float(self._clock())
        except (TypeError, ValueError):
            return 0.0
