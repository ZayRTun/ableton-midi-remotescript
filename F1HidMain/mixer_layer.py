"""Mixer/Track layer: SHIFT-menu layer 2.

Pads form four lane columns over the Session window: physical rows
bottom-to-top are Arm (pads 12-15, red), Solo (8-11, blue),
Activator/Mute (4-7, amber) and Select Track (0-3, white), bright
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

from .feedback import LedState, PadColour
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

# The Mixer/Track window is the same 4x4 Session Window viewport of
# regular tracks and scenes (lane columns = window tracks).
WINDOW_WIDTH = 4
WINDOW_HEIGHT = 4
LANE_COUNT = 4
S_BUTTONS = ("S1", "S2", "S3", "S4")
# Buttons that act as Mixer modifiers (encoder scene scroll, reserved
# pad/S combos).
MIXER_MODIFIER_BUTTONS = ("BROWSE",)

MIDI_CC_MAX = 127
VALUE_SCALING_LATCH_TOLERANCE_CC = 1.5
VALUE_SCALING_LATCH_TOLERANCE = (
    VALUE_SCALING_LATCH_TOLERANCE_CC / float(MIDI_CC_MAX)
)
# V2 parity: only track volumes are capped at 108/127; pans, sends and
# device parameters stay uncapped.
TRACK_VOLUME_FADER_MAX_CC = 108
TRACK_VOLUME_FADER_MAX_NORM = (
    TRACK_VOLUME_FADER_MAX_CC / float(MIDI_CC_MAX)
)

NO_LANE_TRACK_MESSAGE = "F1: no track in this lane"
TRACK_CONTROL_FAILED_MESSAGE = "F1HidMain: failed to change track state"
SELECT_TRACK_FAILED_MESSAGE = "F1HidMain: failed to select track"
STOP_TRACK_FAILED_MESSAGE = "F1HidMain: failed to stop track clip"
PAN_WRITE_FAILED_MESSAGE = "F1HidMain: failed to set track pan"
MIXER_WRITE_FAILED_MESSAGE = "F1HidMain: failed to set mixer control"
SESSION_WINDOW_EMPTY_MESSAGE = (
    "F1: Session window — no tracks or scenes"
)


def _value_scaling_norm(parameter_norm, previous_norm, delta):
    """Scaled absolute target (V2 value-scaling takeover math)."""
    if delta > 0:
        remaining = max(1.0 - previous_norm, 1.0 / MIDI_CC_MAX)
        target_norm = parameter_norm + (
            delta * (1.0 - parameter_norm) / remaining
        )
    else:
        remaining = max(previous_norm, 1.0 / MIDI_CC_MAX)
        target_norm = parameter_norm + (
            delta * parameter_norm / remaining
        )
    return max(0.0, min(1.0, target_norm))


def _scaled_absolute_target(
    parameter_norm, previous_cc, cc, engaged, max_norm=1.0
):
    """V2 takeover: seed, converge with scaling, then track 1:1."""
    max_norm = max(0.0, min(1.0, float(max_norm)))
    raw_control_norm = cc / float(MIDI_CC_MAX)
    control_norm = min(raw_control_norm, max_norm)
    if engaged:
        return control_norm, True
    if previous_cc is None:
        if (
            abs(control_norm - parameter_norm)
            <= VALUE_SCALING_LATCH_TOLERANCE
        ):
            return None, True
        return None, False
    previous_norm = max(
        0.0, min(1.0, previous_cc / float(MIDI_CC_MAX))
    )
    delta = raw_control_norm - previous_norm
    if delta == 0:
        return None, False
    target_norm = min(
        max_norm,
        _value_scaling_norm(parameter_norm, previous_norm, delta),
    )
    engaged_now = (
        abs(target_norm - control_norm) <= VALUE_SCALING_LATCH_TOLERANCE
    )
    return target_norm, engaged_now


def _mixer_bindings():
    bindings = {}
    # Pads form four lane columns; physical rows bottom-to-top Arm,
    # Solo, Activator/Mute, Select Track (each pad its own action).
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
    # Session layer (ticket 23) binds on these buttons.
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
        self._fader_positions = [None] * LANE_COUNT
        self._fader_engaged = [False] * LANE_COUNT
        self._knob_positions = [None] * LANE_COUNT
        self._knob_engaged = [False] * LANE_COUNT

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
            self._toggle_activator(track_state, track_name)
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

    def _toggle_activator(self, track_state, track_name):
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
        code = min(
            TRACK_VOLUME_FADER_MAX_CC,
            int(round(target_norm * MIDI_CC_MAX)),
        )
        self._context.display.show(code)
        self._context.show_info(
            "F1: %s Volume — %d" % (self._track_label(track_state), code)
        )

    def _handle_pan_knob(self, index, cc):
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
        self._context.show_info(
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
        self._context.show_info(self._session_window_message())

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
        self._context.show_info(self._session_window_message())

    def _session_window_message(self):
        state = self._window_state
        if (
            state is None
            or state.track_count <= 0
            or state.scene_count <= 0
        ):
            return SESSION_WINDOW_EMPTY_MESSAGE
        track_end = min(state.track_count, self._track_offset + WINDOW_WIDTH)
        scene_end = min(
            state.scene_count, self._scene_offset + WINDOW_HEIGHT
        )
        return (
            "F1: Session window — tracks %d-%d of %d, scenes %d-%d of %d"
            % (
                self._track_offset + 1,
                track_end,
                state.track_count,
                self._scene_offset + 1,
                scene_end,
                state.scene_count,
            )
        )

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
        for lane in range(1, LANE_COUNT + 1):
            track_state = self._track_at(state, lane - 1)
            if track_state is None:
                led = LedState.OFF
            elif track_state.stop_pending:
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

    def _held_modifiers(self):
        held = self._context.held_buttons()
        if not held:
            return []
        return [
            name for name in MIXER_MODIFIER_BUTTONS if name in held
        ]

    def _effective_modifier(self, modifier):
        """Active Mixer modifier across a physically held press.

        A consumed modifier stays functional while physically held (V2
        pressed-button semantics); consumption only suppresses its
        release-time tap. Once released, only a still-held modifier
        applies.
        """
        held = self._held_modifiers()
        if modifier is not None and modifier not in held:
            held = held + [modifier]
        return modifier if modifier is not None else (
            held[0] if held else None
        )

    def _refresh_window(self):
        backend = self._context.backend
        state = None
        if callable(getattr(backend, "session_window_state", None)):
            try:
                state = backend.session_window_state(
                    self._track_offset,
                    self._scene_offset,
                    WINDOW_WIDTH,
                    WINDOW_HEIGHT,
                )
            except Exception:
                state = None
        self._window_state = state
        if state is not None:
            # Offsets clamp when tracks/scenes shrink.
            self._track_offset = state.track_offset
            self._scene_offset = state.scene_offset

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
