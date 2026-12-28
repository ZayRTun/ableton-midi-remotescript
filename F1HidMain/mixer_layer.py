"""Mixer/Track layer: SHIFT-menu layer 2.

Pads form four lane columns over the Session window: physical rows
bottom-to-top are Arm (pads 12-15, red), Solo (8-11, blue),
Track Activator (4-7, amber) and Select Track (0-3, white), bright
engaged/selected and dim otherwise. F1-F4 control the lane track
volumes with value-scaling takeover and the V2 108/127 ceiling; K1-K4
control the lane track pans (uncapped, value scaling); S1-S4 stop the
lane clips with active/pending-stop LED feedback (the same
``lane.stop.N`` canonical action IDs as the Session layer). The encoder
turn scrolls the track window, BROWSE+encoder the scene window (offsets
clamp, no auto-follow of Live selection) and the encoder push stops all
clips through the shared controller action.

SYNC, QUANT, CAPTURE, REVERSE and TYPE keep their Session jobs; BROWSE
(its tap is reserved, it stays the scene-scroll modifier) and SIZE taps
do nothing. A consumed BROWSE stays functional for further combos while
physically held (V2 pressed-button semantics); its release tap stays
suppressed. Live external state changes update the pad and S-LED
feedback on Refresh/tick.
"""

from .blink import BeatBlinkScheduler
from .feedback import LedState, PadColour, overlay_owns_pads
from .layer_helpers import (
    MIDI_CC_MAX,
    SESSION_WINDOW_EMPTY_MESSAGE,
    TRACK_VOLUME_FADER_MAX_CC,
    TRACK_VOLUME_FADER_MAX_NORM,
    VALUE_SCALING_LATCH_TOLERANCE,
    VALUE_SCALING_LATCH_TOLERANCE_CC,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
    effective_held_modifier,
    lane_track_identities,
    read_session_window_state,
    scaled_absolute_target as _scaled_absolute_target,
    session_window_message,
    track_volume_display_code,
    value_scaling_norm as _value_scaling_norm,
)
from .layers import (
    ACTION_DETAIL_VIEW_TOGGLE,
    ACTION_LAYER_MENU,
    ACTION_RECORD_QUANTIZATION_CYCLE,
    ACTION_RECORD_TOGGLE,
    ACTION_STOP_ALL_CLIPS,
    ACTION_TRANSPORT_TOGGLE,
    ACTION_UNDO,
    RESERVED,
    LayerDeclaration,
    LayerHandler,
    pad_control,
)
from .palette import (
    MIXER_ACTIVATOR_RGB,
    MIXER_ARM_RGB,
    MIXER_SELECT_RGB,
    MIXER_SOLO_RGB,
    dim_rgb,
)

LANE_COUNT = 4
S_BUTTONS = ("S1", "S2", "S3", "S4")
# Buttons that act as Mixer modifiers (encoder scene scroll, reserved
# pad/S combos).
MIXER_MODIFIER_BUTTONS = ("BROWSE",)

NO_LANE_TRACK_MESSAGE = "F1: no track in this lane"
TRACK_CONTROL_FAILED_MESSAGE = "F1HidMain: failed to change track state"
SELECT_TRACK_FAILED_MESSAGE = "F1HidMain: failed to select track"
STOP_TRACK_FAILED_MESSAGE = "F1HidMain: failed to stop track clip"
PAN_WRITE_FAILED_MESSAGE = "F1HidMain: failed to set track pan"
MIXER_WRITE_FAILED_MESSAGE = "F1HidMain: failed to set mixer control"


def _mixer_bindings():
    bindings = {}
    # Pads form four lane columns; physical rows bottom-to-top Arm,
    # Solo, Track Activator, Select Track (each pad its own action).
    for index in range(WINDOW_WIDTH * WINDOW_HEIGHT):
        bindings[pad_control(index)] = "mixer.track.tap.%d" % index
    bindings["SYNC"] = ACTION_TRANSPORT_TOGGLE
    bindings["QUANT"] = ACTION_RECORD_QUANTIZATION_CYCLE
    bindings["CAPTURE"] = ACTION_RECORD_TOGGLE
    bindings["REVERSE"] = ACTION_UNDO
    bindings["TYPE"] = ACTION_DETAIL_VIEW_TOGGLE
    bindings["ENCODER_PUSH"] = ACTION_STOP_ALL_CLIPS
    bindings["SHIFT"] = ACTION_LAYER_MENU
    # S1-S4 stop lane clips under the same canonical action IDs the
    # Session layer binds on these buttons.
    for lane in range(1, LANE_COUNT + 1):
        bindings["S%d" % lane] = "lane.stop.%d" % lane
    # Encoder turn scrolls the track window, BROWSE+encoder the scene
    # window (the Session window navigation action).
    bindings["ENCODER_TURN"] = "session.window.scroll"
    # Faders control lane volumes (108/127 ceiling, value scaling).
    for lane in range(1, LANE_COUNT + 1):
        bindings["F%d" % lane] = "lane.volume.%d" % lane
    # Knobs control lane pans (uncapped, value scaling).
    for lane in range(1, LANE_COUNT + 1):
        bindings["K%d" % lane] = "lane.pan.%d" % lane
    # Reserved taps: BROWSE stays the BROWSE+encoder scene modifier with
    # a no-op release tap; SIZE has no Mixer/Track job.
    bindings["BROWSE"] = RESERVED
    bindings["SIZE"] = RESERVED
    return bindings


DECLARATION = LayerDeclaration(
    name="MIXER",
    bindings=_mixer_bindings(),
    modifier_buttons=MIXER_MODIFIER_BUTTONS,
)


class MixerLayerHandler(LayerHandler):
    """Drives the four lane track-control columns and lane mixing."""

    __module__ = __name__

    def __init__(self, context):
        super(MixerLayerHandler, self).__init__(context)
        self._track_offset = 0
        self._scene_offset = 0
        self._window_state = None
        self._lane_identities = None
        self._fader_positions = [None] * LANE_COUNT
        self._fader_engaged = [False] * LANE_COUNT
        self._knob_positions = [None] * LANE_COUNT
        self._knob_engaged = [False] * LANE_COUNT
        # Pending-stop S LED blinks ride the helper pulse pipeline.
        self._blink = BeatBlinkScheduler(context)

    # -- window offsets -----------------------------------------------------

    @property
    def track_offset(self):
        return self._track_offset

    @property
    def scene_offset(self):
        return self._scene_offset

    # -- lifecycle ---------------------------------------------------------

    def on_layer_activated(self):
        self.refresh()

    def refresh(self):
        """Reload the window snapshot and repaint pad/S-LED feedback."""
        self._refresh_window()
        self._update_blink_pulses()
        surface = self._context.surface
        self.render_pads(surface)
        self.render_bottom_leds(surface)

    def tick(self):
        # External track state and pending-stop blink pulses change with
        # the beat, so re-render from a fresh snapshot on every tick.
        self.refresh()

    def release_holds(self):
        # A layer change drops the value-scaling positions so re-entry
        # never jumps a lane volume or pan.
        self._reset_mixer_scaling(faders=True, knobs=True)

    def reset_knob_scaling(self):
        self._reset_mixer_scaling(faders=False, knobs=True)

    def invalidate_feedback_cache(self):
        """Controller cleared helper pulses or reset the surface."""
        self._blink.invalidate()

    def button_led_state(self, name):
        if name == "BROWSE" and self._context.device_control_engaged():
            return LedState.BRIGHT
        return None

    def _update_blink_pulses(self):
        if overlay_owns_pads(self._context):
            # The SHIFT overlay owns the pads/LEDs while it is open;
            # event-driven refreshes must not queue blinks over it.
            self._blink.clear()
            return
        state = self._window_state
        led_targets = {}
        for lane in range(LANE_COUNT):
            track_state = self._track_at(state, lane)
            if track_state is not None and track_state.stop_pending:
                led_targets[lane + 1] = 127
        self._blink.update({}, led_targets)

    # -- input -------------------------------------------------------------

    def handle_pad_press(self, index, modifier):
        if self._effective_modifier(modifier) is not None:
            # No modifier+pad gestures exist in this layer; the
            # combination is reserved and consumes the modifier.
            return False
        self._press_track_control_pad(index)
        return True

    def handle_button_action(self, action, name, modifier):
        if action.startswith("lane.stop."):
            if self._effective_modifier(modifier) is not None:
                # BROWSE+S is not a defined gesture; it stays inert.
                return False
            self._stop_lane_clip(S_BUTTONS.index(name))
            return True
        return False

    def handle_encoder(self, delta, modifier):
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return False
        if delta == 0:
            return True
        if self._effective_modifier(modifier) == "BROWSE":
            self._move_scene(delta)
        else:
            self._move_track(delta)
        return True

    def handle_fader(self, index, value, modifier):
        if not 0 <= index < LANE_COUNT:
            return
        effective = self._effective_modifier(modifier)
        if effective is not None:
            self._context.show_info(
                "F1: %s + F%d has no action" % (effective, index + 1)
            )
            return
        try:
            cc = max(0, min(MIDI_CC_MAX, int(value) >> 7))
        except (TypeError, ValueError):
            return
        self._handle_volume_fader(index, cc)

    def handle_knob(self, index, value, modifier):
        if not 0 <= index < LANE_COUNT:
            return
        try:
            cc = max(0, min(MIDI_CC_MAX, int(value) >> 7))
        except (TypeError, ValueError):
            return
        self._handle_pan_knob(index, cc)

    # -- track control pads --------------------------------------------------

    def _press_track_control_pad(self, index):
        self._refresh_window()
        row, column = divmod(index, WINDOW_WIDTH)
        track_state = self._track_at(self._window_state, column)
        if track_state is None:
            self._context.show_info(NO_LANE_TRACK_MESSAGE)
            return
        track_name = self._track_label(track_state)
        if row == 0:
            self._select_track(track_state, track_name)
        elif row == 1:
            self._toggle_track_activator(track_state, track_name)
        elif row == 2:
            self._toggle_solo(track_state, track_name)
        else:
            self._toggle_arm(track_state, track_name)

    def _select_track(self, track_state, track_name):
        backend = self._context.backend
        selected = self._safe_bool(
            backend.select_regular_track, track_state.track_index
        )
        if not selected:
            self._context.report_error(SELECT_TRACK_FAILED_MESSAGE)
            return
        # Selection updates the Live selected track (and through the
        # backend preference the selected-device context) without
        # recentering the window.
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(track_state.track_index + 1)
        self._context.show_info(
            "F1: Selected track — %s" % track_name
        )

    def _toggle_track_activator(self, track_state, track_name):
        backend = self._context.backend
        target_active = bool(track_state.mute)
        changed = self._safe_bool(
            backend.set_track_mute, track_state.track_index,
            not target_active,
        )
        if not changed:
            self._context.report_error(TRACK_CONTROL_FAILED_MESSAGE)
            return
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(track_state.track_index + 1)
        self._context.show_info(
            "F1: %s Track Activator %s"
            % (track_name, "ON" if target_active else "OFF")
        )

    def _toggle_solo(self, track_state, track_name):
        backend = self._context.backend
        target = not track_state.solo
        changed = self._safe_bool(
            backend.set_track_solo, track_state.track_index, target
        )
        if not changed:
            self._context.report_error(TRACK_CONTROL_FAILED_MESSAGE)
            return
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(track_state.track_index + 1)
        self._context.show_info(
            "F1: %s Solo %s" % (track_name, "ON" if target else "OFF")
        )

    def _toggle_arm(self, track_state, track_name):
        backend = self._context.backend
        target = not track_state.arm
        changed = self._safe_bool(
            backend.set_track_armed, track_state.track_index, target
        )
        if not changed:
            self._context.report_error(TRACK_CONTROL_FAILED_MESSAGE)
            return
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(track_state.track_index + 1)
        self._context.show_info(
            "F1: %s Arm %s" % (track_name, "ON" if target else "OFF")
        )

    # -- lane mixing ----------------------------------------------------------

    def _handle_volume_fader(self, index, cc):
        self._refresh_window_if_tracks_changed()
        track_state = self._lane_track_state(index)
        if track_state is None:
            return
        track_index = track_state.track_index
        current = self._safe_call(
            self._context.backend.track_volume_normalized, track_index
        )
        if current is None:
            return
        current = max(0.0, min(1.0, float(current)))
        previous_cc = self._fader_positions[index]
        self._fader_positions[index] = cc
        target_norm, engaged_now = _scaled_absolute_target(
            current,
            previous_cc,
            cc,
            self._fader_engaged[index],
            max_norm=TRACK_VOLUME_FADER_MAX_NORM,
        )
        if engaged_now:
            self._fader_engaged[index] = True
        if target_norm is None:
            return
        written = self._safe_bool(
            self._context.backend.set_track_volume_normalized,
            track_index,
            target_norm,
        )
        if not written:
            self._context.report_error(MIXER_WRITE_FAILED_MESSAGE)
            return
        code = track_volume_display_code(target_norm)
        self._context.display.show(code)
        self._context.show_control_info(
            "F1: %s Volume — %d" % (self._track_label(track_state), code)
        )

    def _handle_pan_knob(self, index, cc):
        self._refresh_window_if_tracks_changed()
        track_state = self._lane_track_state(index)
        if track_state is None:
            return
        track_index = track_state.track_index
        current = self._safe_call(
            self._context.backend.track_pan_normalized, track_index
        )
        if current is None:
            return
        current = max(0.0, min(1.0, float(current)))
        previous_cc = self._knob_positions[index]
        self._knob_positions[index] = cc
        target_norm, engaged_now = _scaled_absolute_target(
            current,
            previous_cc,
            cc,
            self._knob_engaged[index],
        )
        if engaged_now:
            self._knob_engaged[index] = True
        if target_norm is None:
            return
        written = self._safe_bool(
            self._context.backend.set_track_pan_normalized,
            track_index,
            target_norm,
        )
        if not written:
            self._context.report_error(PAN_WRITE_FAILED_MESSAGE)
            return
        code = max(0, min(MIDI_CC_MAX, int(round(target_norm * MIDI_CC_MAX))))
        self._context.display.show(code)
        self._context.show_control_info(
            "F1: %s Pan — %d" % (self._track_label(track_state), code)
        )

    # -- lane clip stops --------------------------------------------------------

    def _stop_lane_clip(self, lane):
        self._refresh_window()
        track_state = self._lane_track_state(lane)
        if track_state is None:
            self._context.show_info(NO_LANE_TRACK_MESSAGE)
            return
        if not track_state.active_clip:
            self._context.show_info(
                "F1: %s — no clip playing" % self._track_label(track_state)
            )
            return
        stopped = self._safe_bool(
            self._context.backend.stop_track_clips,
            track_state.track_index,
        )
        if not stopped:
            self._context.report_error(STOP_TRACK_FAILED_MESSAGE)
            return
        self.refresh()
        self._context.refresh_feedback()
        self._context.show_info(
            "F1: Stopped clips — %s" % self._track_label(track_state)
        )

    # -- window navigation --------------------------------------------------------

    def _move_track(self, delta):
        self._refresh_window()
        state = self._window_state
        if state is None:
            return
        direction = 1 if delta > 0 else -1
        max_offset = max(0, state.track_count - WINDOW_WIDTH)
        self._track_offset = max(
            0, min(max_offset, self._track_offset + direction)
        )
        self._refresh_window()
        self._reset_mixer_scaling(faders=True, knobs=True)
        self._context.refresh_feedback()
        if state.track_count > 0:
            self._context.display.show(self._track_offset + 1)
        self._context.show_info(session_window_message(self._window_state))

    def _move_scene(self, delta):
        self._refresh_window()
        state = self._window_state
        if state is None:
            return
        direction = 1 if delta > 0 else -1
        max_offset = max(0, state.scene_count - WINDOW_HEIGHT)
        self._scene_offset = max(
            0, min(max_offset, self._scene_offset + direction)
        )
        self._refresh_window()
        self._context.refresh_feedback()
        if self._window_state is not None and (
            self._window_state.scene_count > 0
        ):
            self._context.display.show(self._scene_offset + 1)
        self._context.show_info(session_window_message(self._window_state))

    # -- feedback ------------------------------------------------------------

    def render_pads(self, surface):
        state = self._window_state
        for index in range(WINDOW_WIDTH * WINDOW_HEIGHT):
            row, column = divmod(index, WINDOW_WIDTH)
            surface.set_pad_colour(
                index, self._track_control_pad_colour(row, column, state)
            )

    def _track_control_pad_colour(self, row, column, state):
        track_state = self._track_at(state, column)
        if track_state is None:
            return PadColour.OFF
        if row == 0:
            base = MIXER_SELECT_RGB
            engaged = track_state.selected
        elif row == 1:
            base = MIXER_ACTIVATOR_RGB
            engaged = not track_state.mute
        elif row == 2:
            base = MIXER_SOLO_RGB
            engaged = track_state.solo
        else:
            base = MIXER_ARM_RGB
            engaged = track_state.arm
        return tuple(base) if engaged else dim_rgb(base)

    def render_bottom_leds(self, surface):
        state = self._window_state
        blink_on = self._context.blink_on()
        pulses_active = self._blink.pulses_active
        for lane in range(1, LANE_COUNT + 1):
            track_state = self._track_at(state, lane - 1)
            if track_state is None:
                led = LedState.OFF
            elif track_state.stop_pending:
                # While the transport runs, helper LED pulses own the
                # beat-synced blink and the base frame stays off; the
                # Python blink remains the stopped-transport fallback.
                if pulses_active:
                    led = LedState.OFF
                else:
                    led = LedState.BRIGHT if blink_on else LedState.OFF
            elif track_state.active_clip:
                led = LedState.BRIGHT
            else:
                led = LedState.OFF
            surface.set_bottom_leds(lane, led, led)

    def display_idle_value(self):
        # No Mixer idle display is specified; the display falls back to
        # the last transient value.
        return None

    # -- helpers ---------------------------------------------------------------

    def _effective_modifier(self, modifier):
        """Active Mixer modifier across a physically held press."""
        return effective_held_modifier(
            self._context.held_buttons(),
            modifier,
            MIXER_MODIFIER_BUTTONS,
        )

    def _refresh_window(self):
        state = read_session_window_state(
            self._context.backend,
            self._track_offset,
            self._scene_offset,
        )
        self._window_state = state
        if state is not None:
            # Offsets clamp when tracks/scenes shrink. A lane change
            # (window moved or the lane tracks changed) re-engages value
            # scaling on the next fader/knob movement.
            track_offset_changed = state.track_offset != self._track_offset
            self._track_offset = state.track_offset
            self._scene_offset = state.scene_offset
            identities = lane_track_identities(state)
            if track_offset_changed or identities != self._lane_identities:
                self._lane_identities = identities
                self._reset_mixer_scaling(faders=True, knobs=True)

    def _refresh_window_if_tracks_changed(self):
        backend = self._context.backend
        getter = getattr(backend, "session_track_identities", None)
        if callable(getter) and self._window_state is not None:
            try:
                identities = getter(self._track_offset, WINDOW_WIDTH)
            except Exception:
                identities = None
            if identities == self._lane_identities:
                return
        self._refresh_window()

    def _lane_track_state(self, lane):
        return self._track_at(self._window_state, lane)

    @staticmethod
    def _track_at(state, column):
        if state is None or column >= len(state.tracks):
            return None
        return state.tracks[column]

    @staticmethod
    def _track_label(track_state):
        if track_state.name:
            return track_state.name
        return "Track %d" % (track_state.track_index + 1)

    def _reset_mixer_scaling(self, faders=True, knobs=True):
        if faders:
            self._fader_positions = [None] * LANE_COUNT
            self._fader_engaged = [False] * LANE_COUNT
        if knobs:
            self._knob_positions = [None] * LANE_COUNT
            self._knob_engaged = [False] * LANE_COUNT

    @staticmethod
    def _safe_bool(callable_, *args):
        try:
            result = callable_(*args)
        except Exception:
            return False
        return bool(result)

    @staticmethod
    def _safe_call(callable_, *args):
        try:
            return callable_(*args)
        except Exception:
            return None


HANDLER_CLASS = MixerLayerHandler
