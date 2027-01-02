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

import math
import random
import time
from dataclasses import dataclass

from . import device_layer, mixer_layer, sequencer_layer, session_layer
from .blink import BeatBlinkScheduler
from .backend import (
    BAR_BEATS,
    ClipKind,
    SelectedClipState,
    TrackMode,
)
from .device_controls import (
    DeviceControls,
    NO_CONTEXT_DEVICE_MESSAGE,
    PARAMETER_WRITE_FAILED_MESSAGE,
    parameter_bank_status_message,
)
from .device_targets import DeviceTarget, DeviceTargets, TARGET_COUNT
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
from .humanization import HumanizationEngine
from .layer_helpers import live_object_identity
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
    S_BUTTON_CONTROLS,
    LayerContext,
    declarations_from_modules,
    fader_control,
    knob_control,
    layer_problems,
)
from .safety import finite_float, safe_bool, safe_call
from .settings import SettingsStore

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
IDLE_BEAT_TIMEOUT_SECONDS = 5.0
IDLE_BEATS_PER_BAR = 4
IDLE_BEAT_SEEK_THRESHOLD_BEATS = 2.0
TARGET_CLEAR_HOLD_SECONDS = 2.0
NO_DEVICE_TO_LOCK_MESSAGE = "F1HidMain: no device to lock"
NO_BANK_SLOT_MESSAGE = "F1: no parameter bank at this slot"
TARGET_STALE_MESSAGE_TEMPLATE = (
    "F1HidMain: device target %d no longer available"
)
BANK_OVERLAY_SIZE = 8
DEVICE_CONTROL_MODE_LAYERS = frozenset({"SESSION", "MIXER"})


@dataclass
class LayerDeviceMemory:
    """Per-layer Session/Mixer device-control engagement and target memory."""

    engaged: bool = False
    active_target: int | None = None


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
        settings=None,
        rng=None,
        target_store=None,
        sequencer_store=None,
    ):
        self._backend = backend
        self._surface = surface
        self._log_message = (
            log_message if log_message is not None else (lambda message: None)
        )
        self._clock = clock if clock is not None else time.monotonic
        self._settings = (
            settings if settings is not None else SettingsStore(path=None)
        )
        # None keeps target/sequencer state in-session only (tests,
        # direct construction); the shell passes the JSON stores next to
        # the script so locks and sequencer state survive Live restarts.
        self._target_store = target_store
        self._sequencer_store = sequencer_store
        self._rng = rng if rng is not None else random.Random()
        self._humanization = HumanizationEngine(self._rng)
        self._display = DisplayState(surface, clock=self._clock)
        self._layer = LAYERS[0]
        self._shift_held = False
        self._layer_device_memory = {
            layer: LayerDeviceMemory()
            for layer in DEVICE_CONTROL_MODE_LAYERS
        }
        self._targets = DeviceTargets()
        # Active target for the Device/Sequencer redirection path. Session
        # and Mixer/Track restore their own target memory without erasing
        # it when they have no stored target.
        self._shared_active_target = None
        self._target_press_started = {}
        self._target_press_cleared = set()
        self._bridge = None
        # Input tracking used by the stale-input watchdog.
        self._input_started = False
        self._handling_event = False
        self._in_refresh_state = False
        self._refresh_pending = False
        self._callback_error_times = {}
        self._last_input_at = self._now()
        self._idle_activity_at = self._last_input_at
        self._idle_transport_playing = False
        self._idle_song_position = None
        self._idle_song_position_at = None
        self._idle_beat_shown_value = None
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
        self._device_controls = DeviceControls(backend)
        # Bank changes write the target store through (the bank rides
        # its locked target, ADR 0005).
        self._device_controls._bank_stored = (
            self._persist_device_target_state
        )
        self._context.device_controls = self._device_controls
        self._context.clear_device_target = (
            self._clear_device_target_from_layer
        )
        self._context.show_info = self._show_info
        self._context.show_control_info = self._show_control_info
        self._context.report_error = self._report_status
        self._context.refresh_feedback = self._request_render
        self._context.session_highlight = session_highlight
        self._context.held_buttons = lambda: frozenset(
            self._held_buttons
        )
        self._context.device_control_engaged = (
            lambda: self.device_control_mode
        )
        self._context.bridge = self._available_bridge
        self._context.log_message = self._log_message
        self._context.consume_modifier = self._consume_modifier
        self._context.settings = self._settings
        self._context.humanization = self._humanization
        self._context.sequencer_store = self._sequencer_store
        self._context.sequencer_set_key = self._target_set_key
        # The SHIFT overlay owns the pads while it is open; layer pulse
        # schedulers read this through their context and stay quiesced so
        # event-driven refreshes never queue pulses over the overlay.
        self._context.shift_menu_open = lambda: bool(self._shift_held)
        # Transport heartbeat: the SYNC button LED beats on the song beat
        # grid via helper pulses (dim base, bright 100 ms pulse per beat).
        self._heartbeat = BeatBlinkScheduler(
            self._context, scopes=("buttons",)
        )
        self._handlers = {}
        for module in LAYER_MODULES:
            declaration = module.DECLARATION
            self._handlers[declaration.name] = module.HANDLER_CLASS(
                self._context
            )
        self._validate_layer_tables()
        self._restore_persisted_device_targets()
        self._handlers[self._layer].on_layer_activated()
        # Show the current layer number at load so the display is never
        # blank until playback or the first input; the 2 s transient then
        # settles to the normal layer idle value.
        self._show_layer_number()
        self._render_feedback()

    # -- observable state --------------------------------------------------

    @property
    def active_layer(self):
        return self._layer

    @property
    def shift_menu_open(self):
        return self._shift_held

    @property
    def device_targets(self):
        return self._targets

    @property
    def settings(self):
        """Persisted script settings store (and engine/layer input)."""
        return self._settings

    @property
    def sequencer_store(self):
        """Per-Set sequencer state store, or ``None`` in-session only."""
        return self._sequencer_store

    @property
    def device_control_mode(self):
        return self._layer_device_control_engaged()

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
        now = self._now()
        self._last_input_at = now
        self._idle_activity_at = now
        self._handling_event = True
        try:
            self._handle_input_event(event)
            if self._settle_recording_context():
                self._refresh_after_record_change()
            if (
                self._idle_beat_shown_value is not None
                and self._display.value
                == self._idle_beat_shown_value
            ):
                self._refresh_display()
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
            # Global SHIFT overlay: top row layers, second row device
            # targets, bottom two rows parameter banks 1-8.
            if index < len(LAYERS):
                self._select_layer(LAYERS[index])
            elif index < len(LAYERS) + TARGET_COUNT:
                self._press_target_pad(index - len(LAYERS))
            else:
                self._press_bank_pad(
                    index - len(LAYERS) - TARGET_COUNT
                )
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
            if len(LAYERS) <= index < len(LAYERS) + TARGET_COUNT:
                self._release_target_pad(index - len(LAYERS))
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
            # The layer menu is exclusive: SHIFT plus its pads and the
            # S1-S4 lane track selectors are live while it is open.
            if name in S_BUTTON_CONTROLS:
                self._select_shift_track(S_BUTTON_CONTROLS.index(name))
            return
        declaration = self._active_declaration()
        action = declaration.binding(name)
        handler = self._active_handler()
        layer_owned = action is not RESERVED and action not in SHARED_ACTIONS
        if layer_owned:
            handler.handle_button_press(name, action, self._active_modifier)
        elif action in SHARED_ACTIONS:
            handler.handle_shared_button_press(name)
        if declaration.is_modifier(name):
            if self._active_modifier is None:
                self._active_modifier = name
                self._render_button_leds()
            if name in S_BUTTON_CONTROLS:
                self._render_bottom_leds()
            # A modifier press never fires its tap; the release does.
            return
        if layer_owned and handler.defers_tap_to_release(name):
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
            if name in S_BUTTON_CONTROLS:
                self._render_bottom_leds()
            return
        if layer_owned:
            if handler.defers_tap_to_release(name):
                self._fire_button_action(name, action)
            handler.handle_button_release(name, action)
        if name in S_BUTTON_CONTROLS:
            self._render_bottom_leds()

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
        if self._device_mode_control_active():
            self._handle_device_mode_control(index, value)
            return
        self._dispatch_analog(index, value, knob_control, "handle_knob")

    def _dispatch_fader(self, index, value):
        self._dispatch_analog(index, value, fader_control, "handle_fader")

    def _device_mode_control_active(self):
        if (
            self._shift_held
            or self._active_modifier is not None
            or self._layer not in DEVICE_CONTROL_MODE_LAYERS
            or not self.device_control_mode
        ):
            return False
        declaration = self._active_declaration()
        return not (self._held_buttons & declaration.modifier_buttons)

    def _handle_device_mode_control(self, index, value):
        if not 0 <= index < 4:
            return
        try:
            cc = max(0, min(127, int(value) >> 7))
        except (TypeError, ValueError):
            return
        feedback = self._device_controls.handle_knob(
            TrackMode.NONE,
            None,
            index,
            cc,
            self._report_status,
            selected_device_only=True,
        )
        if feedback is None:
            return
        self._display.show(feedback.display_value)
        self._show_control_info(
            "F1: %s — %s"
            % (feedback.parameter_name, feedback.value_label)
        )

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
        self._idle_activity_at = self._last_input_at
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

    def _discard_held_state_for_overlay(self):
        """SHIFT priority: discard uncommitted drafts/auditions safely."""
        handler = self._active_handler()
        if (
            handler.has_held_state()
            or handler.has_overlay_state()
            or self._held_pads
        ):
            handler.release_holds()
        self._held_pads.clear()
        self._active_modifier = None
        self._consumed_modifiers.clear()
        shift_held = "SHIFT" in self._held_buttons
        self._held_buttons.clear()
        if shift_held:
            self._held_buttons.add("SHIFT")
        self._target_press_started.clear()
        self._target_press_cleared.clear()

    def _invalidate_layer_feedback_caches(self):
        for handler in self._handlers.values():
            callback = getattr(
                handler, "invalidate_feedback_cache", None
            )
            if callable(callback):
                safe_call(callback)
        heartbeat_invalidate = getattr(
            self._heartbeat, "invalidate", None
        )
        if callable(heartbeat_invalidate):
            safe_call(heartbeat_invalidate)

    def _update_heartbeat(self):
        """Beat the SYNC LED on the song beat grid while transport runs."""
        if safe_bool(self._backend.song_is_playing):
            self._heartbeat.update({}, {}, {"sync": 127})
        else:
            self._heartbeat.update({}, {}, {})

    def _clear_flash_pulses(self):
        clearer = getattr(self._surface, "clear_flash_pulses", None)
        if callable(clearer):
            clearer()
        self._invalidate_layer_feedback_caches()

    def _open_layer_menu(self):
        if self._shift_held:
            return
        self._discard_held_state_for_overlay()
        self._clear_flash_pulses()
        self._shift_held = True
        self._display.set_hold(True)
        self._show_layer_number()
        self._show_info(
            "F1: Layer — %s" % LAYER_DISPLAY_NAMES[self._layer]
        )
        self._refresh_overlay_device_context()
        self._render_feedback()
        self._refresh_display()

    def _close_layer_menu(self):
        self._shift_held = False
        self._target_press_started.clear()
        self._target_press_cleared.clear()
        self._display.set_hold(False)
        # Releasing SHIFT returns the pads to the active layer. Reset local
        # feedback caches first so the refresh can requeue helper pulses and
        # repaint every pad after the overlay.
        self._invalidate_layer_feedback_caches()
        self._active_handler().refresh()
        self._render_feedback()

    def _select_layer(self, layer):
        if layer == self._layer:
            self._toggle_current_layer_device_control_mode(layer)
            return
        previous = self._handlers[self._layer]
        # A layer change cancels uncommitted holds and drafts, releases
        # audition notes, clears held state and never writes partial
        # data; the previous layer also drops exclusive Live state such
        # as the native session highlight.
        previous.release_holds()
        previous.on_layer_deactivated()
        self._clear_flash_pulses()
        self._release_bridge_notes()
        self._clear_held_input_state()
        if layer in DEVICE_CONTROL_MODE_LAYERS:
            self._device_controls.clear_positions_and_engagement()
        else:
            self._device_controls.clear_engagement()
        self._target_press_started.clear()
        self._target_press_cleared.clear()
        self._idle_activity_at = self._now()
        self._layer = layer
        self._restore_layer_device_memory()
        handler = self._handlers[layer]
        handler.on_layer_activated()
        self._refresh_overlay_device_context()
        self._show_layer_number()
        self._show_info("F1: Layer — %s" % LAYER_DISPLAY_NAMES[layer])
        self._render_feedback()
        self._refresh_display()

    def _toggle_current_layer_device_control_mode(self, layer):
        memory = self._memory_for_layer(layer)
        message = None
        if memory is not None and memory.engaged:
            memory.engaged = False
            self._device_controls.clear_positions_and_engagement()
            self._reset_active_lane_knob_scaling()
            message = "F1: Track controls — %s" % LAYER_DISPLAY_NAMES[layer]
        elif memory is not None:
            stored = memory.active_target
            if (
                stored is not None
                and self._targets.slot(stored) is not None
            ):
                self._targets.select(stored)
                memory.engaged = True
                self._remember_current_layer_target()
                self._device_controls.clear_positions_and_engagement()
                self._reset_active_lane_knob_scaling()
                self._sync_device_target_override()
                message = (
                    "F1: Device controls — %s" % LAYER_DISPLAY_NAMES[layer]
                )
        self._show_layer_number()
        if message is not None:
            self._show_info(message)
            self._persist_device_target_state()
        self._render_feedback()
        if message is not None:
            self._refresh_display()

    def _reset_active_lane_knob_scaling(self):
        self._active_handler().reset_knob_scaling()

    def _memory_for_layer(self, layer=None):
        layer = self._layer if layer is None else layer
        return self._layer_device_memory.get(layer)

    def _layer_device_control_engaged(self, layer=None):
        memory = self._memory_for_layer(layer)
        return bool(memory is not None and memory.engaged)

    def _remember_current_layer_target(self):
        memory = self._memory_for_layer()
        if memory is not None:
            memory.active_target = self._targets.active_index
        if self._targets.active_index is not None:
            # Layer entries, bank selections and mode toggles must never
            # erase the shared Device/Sequencer lock; only an explicit
            # unselect or a slot clear may.
            self._shared_active_target = self._targets.active_index

    def _forget_target_slot(self, slot):
        for memory in self._layer_device_memory.values():
            if memory.active_target == slot:
                memory.active_target = None
        if self._shared_active_target == slot:
            self._shared_active_target = None

    def _restore_layer_device_memory(self):
        memory = self._memory_for_layer()
        if memory is None:
            stored = self._shared_active_target
            if (
                stored is not None
                and self._targets.slot(stored) is not None
            ):
                self._targets.select(stored)
            else:
                if stored is not None:
                    self._shared_active_target = None
                self._targets.deactivate()
            return
        stored = memory.active_target
        if stored is not None and self._targets.slot(stored) is not None:
            self._targets.select(stored)
            self._shared_active_target = stored
            return
        if stored is not None:
            memory.active_target = None
        self._targets.deactivate()

    def _show_layer_number(self):
        self._display.show(LAYERS.index(self._layer) + 1)

    # -- SHIFT overlay: device targets and parameter banks ----------------

    def _clear_device_target_from_layer(self):
        slot = self._targets.active_index
        if self._targets.clear_active():
            if slot is not None:
                self._forget_target_slot(slot)
            self._sync_device_target_override()

    def _device_target_available(self, target):
        checker = getattr(self._backend, "device_target_available", None)
        if callable(checker):
            return safe_bool(checker, target.track, target.device)
        parameters = safe_call(
            lambda: tuple(self._backend.device_parameters(target.device)),
            default=(),
        )
        return bool(parameters)

    def _restore_persisted_device_targets(self):
        """Re-resolve persisted target slots and layer memory at startup.

        Slots persist by track and device name (live objects cannot
        survive a restart); unresolvable slots drop silently and the
        stale-target cleanup governs the rest of the session.
        """
        if self._target_store is None:
            return
        data = safe_call(
            self._target_store.load_set,
            self._target_set_key(),
            default=None,
        )
        if not isinstance(data, dict):
            return
        slots = data.get("targets")
        if isinstance(slots, list):
            for slot, entry in enumerate(slots[:TARGET_COUNT]):
                if not isinstance(entry, dict):
                    continue
                track = safe_call(
                    self._backend.regular_track_by_name,
                    entry.get("track"),
                    default=None,
                )
                device = safe_call(
                    self._backend.track_device_by_name,
                    track,
                    entry.get("device"),
                    default=None,
                )
                if track is None or device is None:
                    continue
                self._targets.load_slot(
                    slot,
                    DeviceTarget(
                        track=track,
                        device=device,
                        track_name=self._live_name(track, "Track"),
                        device_name=self._live_name(device, "Device"),
                    ),
                )
                safe_call(
                    self._device_controls.seed_bank,
                    track,
                    device,
                    entry.get("bank"),
                )
        layers = data.get("layers")
        if isinstance(layers, dict):
            for layer in DEVICE_CONTROL_MODE_LAYERS:
                entry = layers.get(layer)
                if not isinstance(entry, dict):
                    continue
                memory = self._layer_device_memory.get(layer)
                if memory is None:
                    continue
                memory.engaged = bool(entry.get("engaged", False))
                memory.active_target = self._valid_slot_index(
                    entry.get("active_target")
                )
        self._shared_active_target = self._valid_slot_index(
            data.get("shared_active_target")
        )
        # A stored engagement whose target no longer resolves drops
        # with it (same semantics as an explicit unselect).
        for memory in self._layer_device_memory.values():
            if (
                memory.active_target is not None
                and self._targets.slot(memory.active_target) is None
            ):
                memory.engaged = False
                memory.active_target = None
        if (
            self._shared_active_target is not None
            and self._targets.slot(self._shared_active_target) is None
        ):
            self._shared_active_target = None
        # Apply the starting layer's restored memory and pin the device
        # controls to the restored active target, if any.
        self._restore_layer_device_memory()
        self._sync_device_target_override()

    @staticmethod
    def _valid_slot_index(value):
        try:
            index = int(value)
        except (TypeError, ValueError):
            return None
        if 0 <= index < TARGET_COUNT:
            return index
        return None

    def _target_set_key(self):
        """Per-Set persistence identity (backend Song.file_path/name)."""
        key = safe_call(self._backend.song_set_key, default="")
        return "" if key is None else str(key)

    def _persist_device_target_state(self):
        """Write-through of slots, shared lock and layer memory."""
        if self._target_store is None:
            return
        slots = []
        for target in self._targets.slots:
            if target is None:
                slots.append(None)
            else:
                slots.append(
                    {
                        "track": target.track_name,
                        "device": target.device_name,
                        "bank": safe_call(
                            self._device_controls.remembered_bank_index,
                            target.track,
                            target.device,
                            default=0,
                        ),
                    }
                )
        layers = {}
        for layer, memory in self._layer_device_memory.items():
            layers[layer] = {
                "engaged": bool(memory.engaged),
                "active_target": memory.active_target,
            }
        safe_call(
            self._target_store.save_set,
            self._target_set_key(),
            {
                "targets": slots,
                "shared_active_target": self._shared_active_target,
                "layers": layers,
            },
        )

    def _validate_device_targets(self):
        cleared = []
        for slot, target in enumerate(self._targets.slots):
            if target is None:
                continue
            if not self._device_target_available(target):
                was_active = self._targets.active_index == slot
                self._targets.clear(slot)
                self._forget_target_slot(slot)
                cleared.append((slot, was_active))
        if not cleared:
            return False
        self._sync_device_target_override()
        self._persist_device_target_state()
        for slot, was_active in cleared:
            if was_active:
                self._report_status(
                    TARGET_STALE_MESSAGE_TEMPLATE % (slot + 1)
                )
            else:
                self._show_info(
                    "F1: Device target %d cleared" % (slot + 1)
                )
        return True

    def _sync_device_target_override(self):
        target = self._targets.active_target
        if target is None:
            self._device_controls.clear_target()
        else:
            self._device_controls.set_target(
                target.track, target.device
            )

    def _refresh_overlay_device_context(self):
        self._validate_device_targets()
        self._sync_device_target_override()
        if self._layer == "SEQUENCER":
            handler = self._handlers.get("SEQUENCER")
            model = getattr(handler, "_model", None)
            if model is not None:
                safe_call(model.refresh)
                safe_call(model.refresh_device_context)
                return
        if self._layer == "DEVICE":
            handler = self._handlers.get("DEVICE")
            refresh = getattr(
                handler, "refresh_device_context", None
            )
            if callable(refresh):
                safe_call(refresh)
                return
        self._device_controls.refresh_context(
            TrackMode.NONE, None, selected_device_only=True
        )

    def _shift_track_offset(self):
        handler = self._active_handler()
        offset = getattr(handler, "track_offset", None)
        if isinstance(offset, int) and not isinstance(offset, bool):
            if offset >= 0:
                return offset
        session = self._handlers.get("SESSION")
        offset = getattr(session, "track_offset", None)
        if isinstance(offset, int) and not isinstance(offset, bool):
            if offset >= 0:
                return offset
        return 0

    def _select_shift_track(self, lane_index):
        """Select a track for the current window lane while SHIFT is held.

        The active layer's four-track window maps S1-S4 to lanes 1-4; in
        layers without a window, the Session window offset applies. The
        current Sequencer mode (Keys or Steps) stays unchanged. When the
        chosen track has a playing MIDI clip, that clip slot becomes the
        highlighted/selected clip so Steps and Keys follow it after SHIFT
        is released.
        """
        backend = self._backend
        track_index = self._shift_track_offset() + int(lane_index)
        selector = getattr(
            backend, "select_regular_track_with_playing_clip", None
        )
        if not callable(selector):
            selector = getattr(backend, "select_regular_track", None)
        selected = False
        if callable(selector):
            selected = safe_bool(selector, track_index, default=False)
        if not selected:
            name_getter = getattr(backend, "regular_track_name", None)
            exists = True
            if callable(name_getter):
                exists = (
                    safe_call(name_getter, track_index, default=None)
                    is not None
                )
            if not exists:
                self._show_info(mixer_layer.NO_LANE_TRACK_MESSAGE)
            else:
                self._report_status(
                    mixer_layer.SELECT_TRACK_FAILED_MESSAGE
                )
            return
        exclusive_arm = getattr(
            backend, "set_exclusive_track_armed", None
        )
        if callable(exclusive_arm):
            armed = safe_bool(exclusive_arm, track_index, default=True)
        else:
            armed = safe_bool(
                getattr(backend, "set_track_armed", None),
                track_index,
                True,
                default=True,
            )
        handler = self._active_handler()
        safe_call(handler.refresh)
        self._refresh_overlay_device_context()
        track = safe_call(
            getattr(backend, "selected_track", None), default=None
        )
        track_name = self._live_name(
            track, "Track %d" % (track_index + 1)
        )
        self._display.show(track_index + 1)
        self._show_info("F1: Selected track — %s" % track_name)
        if not armed:
            self._report_status(mixer_layer.TRACK_CONTROL_FAILED_MESSAGE)
        self._render_feedback()
        self._refresh_display()

    def _refresh_device_mode_context(self, force=False):
        self._sync_device_target_override()
        self._device_controls.refresh_context(
            TrackMode.NONE,
            None,
            selected_device_only=True,
            force=force,
        )

    @staticmethod
    def _live_name(item, fallback):
        try:
            name = getattr(item, "name", "")
        except Exception:
            name = ""
        try:
            text = "" if name is None else str(name).strip()
        except Exception:
            text = ""
        return text or fallback

    def _target_label(self, target):
        return "%s / %s" % (
            target.track_name or "Track",
            target.device_name or "Device",
        )

    def _track_number_for(self, track):
        if track is None:
            return None
        getter = getattr(self._backend, "track_number", None)
        if not callable(getter):
            return None
        value = safe_call(getter, track, default=None)
        if value is None:
            return None
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number if 0 <= number <= 127 else None

    def _show_track_number_for(self, track):
        number = self._track_number_for(track)
        if number is None:
            return False
        self._display.show(number)
        return True

    def _enter_device_control_mode_if_needed(self):
        memory = self._memory_for_layer()
        if memory is None:
            self._remember_current_layer_target()
            return
        if not memory.engaged:
            memory.engaged = True
            self._device_controls.clear_positions_and_engagement()
            self._reset_active_lane_knob_scaling()
        self._remember_current_layer_target()
        self._persist_device_target_state()

    def _current_live_context_device(self):
        """Resolve the current layer's Live device, ignoring target locks."""
        if self._layer == "SEQUENCER":
            handler = self._handlers.get("SEQUENCER")
            model = getattr(handler, "_model", None)
            if model is not None:
                safe_call(model.refresh)
                return self._device_controls.resolve_context(
                    getattr(model, "track_mode", TrackMode.NONE),
                    getattr(model, "active_selection", None),
                    selected_device_only=False,
                )
        return self._device_controls.resolve_context(
            TrackMode.NONE, None, selected_device_only=True
        )

    def _press_target_pad(self, slot):
        self._refresh_overlay_device_context()
        target = self._targets.slot(slot)
        if target is not None:
            self._target_press_started[slot] = self._now()
            self._target_press_cleared.discard(slot)
            return
        track, device = self._current_live_context_device()
        parameters = (
            safe_call(
                lambda: tuple(self._backend.device_parameters(device)),
                default=(),
            )
            if device is not None
            else ()
        )
        if track is None or device is None or not parameters:
            self._target_press_cleared.add(slot)
            self._report_status(NO_DEVICE_TO_LOCK_MESSAGE)
            return
        target = DeviceTarget(
            track=track,
            device=device,
            track_name=self._live_name(track, "Track"),
            device_name=self._live_name(device, "Device"),
        )
        self._targets.assign(slot, target)
        self._target_press_cleared.add(slot)
        self._sync_device_target_override()
        self._enter_device_control_mode_if_needed()
        self._persist_device_target_state()
        self._refresh_overlay_device_context()
        if not self._show_track_number_for(target.track):
            self._display.show(slot + 1)
        label = self._target_label(target)
        if self._layer in DEVICE_CONTROL_MODE_LAYERS:
            self._show_info(
                "F1: Device controls — Target %d locked: %s"
                % (slot + 1, label)
            )
        else:
            self._show_info(
                "F1: Device target %d locked — %s"
                % (slot + 1, label)
            )
        self._render_feedback()
        self._refresh_display()

    def _release_target_pad(self, slot):
        started = self._target_press_started.pop(slot, None)
        if slot in self._target_press_cleared:
            self._target_press_cleared.discard(slot)
            return
        if (
            started is not None
            and self._now() - started >= TARGET_CLEAR_HOLD_SECONDS
        ):
            self._clear_target_slot(slot)
            return
        self._select_target_slot(slot)

    def _tick_shift_overlay(self):
        changed = self._validate_device_targets()
        now = self._now()
        for slot, started in list(self._target_press_started.items()):
            if slot in self._target_press_cleared:
                continue
            if now - started >= TARGET_CLEAR_HOLD_SECONDS:
                self._target_press_cleared.add(slot)
                self._clear_target_slot(slot)
                changed = True
        if changed:
            self._refresh_overlay_device_context()
            self._render_feedback()
            self._refresh_display()

    def _select_target_slot(self, slot):
        self._refresh_overlay_device_context()
        target = self._targets.slot(slot)
        if target is None:
            self._show_info("F1: no device target at this slot")
            return
        if self._targets.active_index == slot:
            # Short press on the active target toggles it off while
            # keeping the slot stored. In Session/Mixer it also drops
            # device-control mode so the knobs return to the layer's
            # lane controls; elsewhere control returns to the current
            # device.
            self._targets.deactivate()
            self._shared_active_target = None
            self._remember_current_layer_target()
            memory = self._memory_for_layer()
            if memory is not None:
                memory.engaged = False
                self._device_controls.clear_positions_and_engagement()
                self._reset_active_lane_knob_scaling()
            self._sync_device_target_override()
            self._refresh_overlay_device_context()
            if memory is not None:
                self._show_info(
                    "F1: Device target %d unselected — track controls"
                    % (slot + 1)
                )
            else:
                if not self._show_track_number_for(
                    self._device_controls.context_track
                ):
                    self._show_layer_number()
                self._show_info(
                    "F1: Device target %d unselected — current device"
                    % (slot + 1)
                )
            self._persist_device_target_state()
            self._render_feedback()
            self._refresh_display()
            return
        if not self._targets.select(slot):
            return
        self._remember_current_layer_target()
        self._sync_device_target_override()
        self._refresh_overlay_device_context()
        target = self._targets.slot(slot)
        if target is None:
            return
        self._enter_device_control_mode_if_needed()
        self._persist_device_target_state()
        if not self._show_track_number_for(target.track):
            self._display.show(slot + 1)
        label = self._target_label(target)
        if self._layer in DEVICE_CONTROL_MODE_LAYERS:
            self._show_info(
                "F1: Device controls — Target %d: %s"
                % (slot + 1, label)
            )
        else:
            self._show_info(
                "F1: Device target %d — %s" % (slot + 1, label)
            )
        self._render_feedback()
        self._refresh_display()

    def _clear_target_slot(self, slot):
        target = self._targets.slot(slot)
        if target is None:
            return
        self._targets.clear(slot)
        self._forget_target_slot(slot)
        self._sync_device_target_override()
        self._persist_device_target_state()
        self._refresh_overlay_device_context()
        active = self._targets.active_target
        display_track = (
            active.track if active is not None
            else self._device_controls.context_track
        )
        if not self._show_track_number_for(display_track):
            self._show_layer_number()
        self._show_info("F1: Device target %d cleared" % (slot + 1))
        self._render_feedback()
        self._refresh_display()

    def _press_bank_pad(self, bank_index):
        self._refresh_overlay_device_context()
        if self._device_controls.bank_count <= 0:
            self._report_status(NO_CONTEXT_DEVICE_MESSAGE)
            return
        if bank_index >= min(
            BANK_OVERLAY_SIZE, self._device_controls.bank_count
        ):
            self._show_info(NO_BANK_SLOT_MESSAGE)
            return
        bank = self._device_controls.select_bank(
            TrackMode.NONE,
            None,
            bank_index,
            self._report_status,
            selected_device_only=True,
        )
        if bank is None:
            return
        self._enter_device_control_mode_if_needed()
        self._display.show(bank.number)
        message = parameter_bank_status_message(bank)
        if self._layer in DEVICE_CONTROL_MODE_LAYERS:
            message = "F1: Device controls — " + message[len("F1: "):]
        self._show_info(message)
        self._render_feedback()
        self._refresh_display()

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
            # Global SHIFT overlay: layer row, device-target row, bank rows.
            for index, layer in enumerate(LAYERS):
                # Bright white marks the engaged current layer; dim
                # white marks other engaged layers so the current layer
                # stays identifiable when several are engaged.
                if (
                    self._layer_device_control_engaged(layer)
                    and layer == self._layer
                ):
                    colour = PadColour.WHITE
                elif self._layer_device_control_engaged(layer):
                    colour = PadColour.DIM_WHITE
                elif layer == self._layer:
                    colour = LAYER_PAD_COLOURS[layer]
                else:
                    colour = LAYER_PAD_DIM_COLOURS[layer]
                self._surface.set_pad_colour(index, colour)
            target_base = len(LAYERS)
            for slot in range(TARGET_COUNT):
                target = self._targets.slot(slot)
                if target is None:
                    colour = PadColour.OFF
                elif self._targets.active_index == slot:
                    colour = PadColour.WHITE
                else:
                    colour = PadColour.DEVICE_SLOT_DIM
                self._surface.set_pad_colour(target_base + slot, colour)
            bank_base = target_base + TARGET_COUNT
            bank_count = min(
                BANK_OVERLAY_SIZE, self._device_controls.bank_count
            )
            active_bank = self._device_controls.bank_number - 1
            for slot in range(BANK_OVERLAY_SIZE):
                if slot >= bank_count:
                    colour = PadColour.OFF
                elif slot == active_bank:
                    colour = PadColour.WHITE
                else:
                    colour = PadColour.DEVICE_BANK_DIM
                self._surface.set_pad_colour(bank_base + slot, colour)
            return
        self._active_handler().render_pads(self._surface)

    def _render_button_leds(self):
        if self._shift_held:
            self._surface.set_button_led("SHIFT", LedState.BRIGHT)
        else:
            self._surface.set_button_led("SHIFT", LedState.OFF)
        if safe_bool(self._backend.song_is_playing):
            # While the heartbeat pulses own the beat, the SYNC base LED
            # stays dim; the helper fires a bright pulse per beat.
            if self._heartbeat.pulses_active:
                self._surface.set_button_led("SYNC", LedState.DIM)
            else:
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
        if (
            self._active_modifier is not None
            and self._active_modifier not in S_BUTTON_CONTROLS
        ):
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
        if self._shift_held:
            self._render_shift_track_leds()
            return
        self._active_handler().render_bottom_leds(self._surface)

    def _render_shift_track_leds(self):
        """Show only the selected lane's S button LED during SHIFT overlay."""
        lane_count = 4
        offset = self._shift_track_offset()
        identities = ()
        getter = getattr(self._backend, "session_track_identities", None)
        if callable(getter):
            raw = safe_call(getter, offset, lane_count, default=None)
            if isinstance(raw, tuple):
                identities = raw
        selected = safe_call(
            getattr(self._backend, "selected_track", None), default=None
        )
        selected_identity = live_object_identity(selected)
        for lane in range(lane_count):
            lane_identity = (
                identities[lane] if lane < len(identities) else None
            )
            if (
                lane_identity is not None
                and selected_identity is not None
                and lane_identity == selected_identity
            ):
                state = LedState.BRIGHT
            else:
                state = LedState.OFF
            self._surface.set_bottom_leds(lane + 1, state, state)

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

    def _update_idle_tracking(self):
        """Track quiet time, transport edges and seeks for the beat idle."""
        now = self._now()
        playing = safe_bool(self._backend.song_is_playing)
        if not playing:
            self._idle_transport_playing = False
            self._idle_song_position = None
            self._idle_song_position_at = None
            return
        position = finite_float(
            safe_call(self._backend.song_current_time, default=0.0),
            0.0,
        )
        if not self._idle_transport_playing:
            self._idle_transport_playing = True
            self._idle_activity_at = now
        elif self._idle_song_position is not None:
            elapsed = max(0.0, now - self._idle_song_position_at)
            tempo = finite_float(
                safe_call(self._backend.song_tempo, default=120.0),
                120.0,
            )
            if tempo <= 0.0:
                tempo = 120.0
            expected = elapsed * tempo / 60.0
            delta = position - self._idle_song_position
            if (
                abs(delta) >= IDLE_BEAT_SEEK_THRESHOLD_BEATS
                and abs(delta - expected)
                >= IDLE_BEAT_SEEK_THRESHOLD_BEATS
            ):
                self._idle_activity_at = now
        self._idle_song_position = position
        self._idle_song_position_at = now
        if self._has_pressed_input_state():
            self._idle_activity_at = now

    def _idle_beat_display_value(self):
        """Single-digit song beat 1-4 while the transport runs and quiet."""
        if not self._idle_transport_playing:
            return None
        if self._has_pressed_input_state():
            return None
        if (
            self._now() - self._idle_activity_at
            < IDLE_BEAT_TIMEOUT_SECONDS
        ):
            return None
        position = self._idle_song_position or 0.0
        beat = (
            int(math.floor(max(0.0, position))) % IDLE_BEATS_PER_BAR + 1
        )
        return " %d" % beat

    def _refresh_display(self):
        handler = self._active_handler()
        hold = self._shift_held or bool(
            safe_call(handler.display_hold, default=False)
        )
        self._display.set_hold(hold)
        self._update_idle_tracking()
        beat = None if hold else self._idle_beat_display_value()
        idle = beat
        if idle is None:
            if self.device_control_mode:
                idle = self._device_controls.bank_number or None
            else:
                idle = safe_call(handler.display_idle_value, default=None)
        self._display.refresh(
            None, idle, allow_idle_early=beat is not None
        )
        self._idle_beat_shown_value = (
            beat
            if beat is not None and self._display.value == beat
            else None
        )

    def resend_all_feedback(self):
        """Repaint pads, LEDs and the display (after a helper restart)."""
        # A restarted helper has an empty pulse queue and base frame; drop
        # local schedule/render caches so refresh repaints and requeues.
        self._clear_flash_pulses()
        self._active_handler().refresh()
        if self._shift_held:
            self._refresh_overlay_device_context()
        self._render_feedback()
        self._refresh_display()
        self._display.force_refresh()
        self._surface.resend()

    def release_all(self):
        """Drop held state and clear output (disconnect cleanup)."""
        self._active_handler().on_layer_deactivated()
        self._shift_held = False
        for memory in self._layer_device_memory.values():
            memory.engaged = False
        self._target_press_started.clear()
        self._target_press_cleared.clear()
        self._display.set_hold(False)
        self._release_held_inputs()
        clear = getattr(self._surface, "clear", None)
        if callable(clear):
            safe_call(clear)
        self._invalidate_layer_feedback_caches()

    # -- periodic tick ---------------------------------------------------------

    def _begin_backend_tick_cache(self):
        callback = getattr(self._backend, "begin_tick_cache", None)
        if callable(callback):
            safe_call(callback)

    def _end_backend_tick_cache(self):
        callback = getattr(self._backend, "end_tick_cache", None)
        if callable(callback):
            safe_call(callback)

    def tick(self):
        """Refresh LEDs from the backend and expire display transients."""
        try:
            self._begin_backend_tick_cache()
            try:
                self._tick_state()
            finally:
                self._end_backend_tick_cache()
        except Exception as error:
            self._log_event_error("tick", error)

    def tick_keys_notes(self):
        """Fast Keys-view clip onset/flash update (called ~60 Hz)."""
        try:
            if self._shift_held or self._layer != "SEQUENCER":
                return
            self._begin_backend_tick_cache()
            try:
                handler = self._handlers.get("SEQUENCER")
                ticker = getattr(handler, "tick_note_activity", None)
                if callable(ticker) and ticker():
                    self._render_pads()
            finally:
                self._end_backend_tick_cache()
        except Exception as error:
            self._log_event_error("keys_notes", error)

    def _tick_state(self):
        self._check_input_watchdog()
        if self._shift_held:
            self._tick_shift_overlay()
            self._render_button_leds()
            self._refresh_display()
            return
        self._update_heartbeat()
        if self._settle_recording_context():
            self._active_handler().refresh()
            self._render_feedback()
        self._render_button_leds()
        # The SHIFT overlay is exclusive: layer ticks must not repaint their
        # pads over it while SHIFT is held.
        self._active_handler().tick()
        if self.device_control_mode:
            self._validate_device_targets()
            self._refresh_device_mode_context(force=False)
        self._refresh_display()

    # -- status reporting --------------------------------------------------------

    def _show_info(self, message):
        self._surface.show_status(message)

    def _show_control_info(self, message):
        shower = getattr(self._surface, "show_control_status", None)
        if callable(shower):
            try:
                shower(message)
                return
            except Exception:
                pass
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
