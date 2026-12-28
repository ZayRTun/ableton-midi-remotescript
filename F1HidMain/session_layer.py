"""Session layer: SHIFT-menu layer 1, the 4x4 Session Clip Grid.

The layer owns the clip grid window display (exact Live clip colours with
track and dim-white fallbacks), plain pad taps (launch/restart under Live
launch quantization, 1-bar clip creation in empty MIDI slots), clip state
feedback, the shared transport/record/undo/detail-view jobs, stop-all-clips
on the encoder push and the native Live session highlight hook.

Mixer controls: fader lane volumes with the V2 108/127 ceiling and
value-scaling takeover, knob lane sends for the active send slot with SIZE
slot cycling, S1-S4 lane clip stops with active/pending LED feedback, encoder
track/scene window navigation, BROWSE+pad scene launch, CAPTURE+pad
duplicate and REVERSE+pad delete with recording/queued guards and
consumed-modifier suppression.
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
    fader_control,
    knob_control,
    pad_control,
)
from .palette import CLIP_STOPPED_BRIGHTNESS, clip_pad_rgb, dim_rgb
from .safety import safe_bool, safe_call

# Buttons that act as Clip Grid modifiers (pad and encoder combos).
CLIP_MODIFIER_BUTTONS = ("BROWSE", "CAPTURE", "REVERSE")

# Canonical action IDs for the Session controls. ``lane.stop.1``..
# ``lane.stop.4`` are shared with the Mixer/Track layer (the same actions
# are bound to the same S buttons).
ACTION_SEND_SLOT_CYCLE = "session.send_slot.cycle"
# Same canonical window-navigation action the Mixer/Track layer binds to
# ENCODER_TURN: encoder turn scrolls the Session window.
ACTION_WINDOW_SCROLL = "session.window.scroll"
LANE_STOP_ACTIONS = (
    "lane.stop.1",
    "lane.stop.2",
    "lane.stop.3",
    "lane.stop.4",
)

NO_CLIP_SLOT_MESSAGE = "F1: no clip slot at this position"
CLIP_CREATE_FAILED_MESSAGE = (
    "F1HidMain: failed to create a clip in the selected clip slot"
)
CLIP_LAUNCH_FAILED_MESSAGE = "F1HidMain: failed to launch clip"
CLIP_FOCUS_FAILED_MESSAGE = "F1HidMain: failed to focus selected clip slot"
SCENE_LAUNCH_FAILED_MESSAGE = "F1HidMain: failed to launch scene"
DUPLICATE_CLIP_FAILED_MESSAGE = "F1HidMain: failed to duplicate clip"
DELETE_CLIP_FAILED_MESSAGE = "F1HidMain: failed to delete clip"
NO_SCENE_MESSAGE = "F1: no scene at this position"
EMPTY_CLIP_SLOT_MESSAGE = "F1: clip slot is empty"
NO_EMPTY_CLIP_SLOT_MESSAGE = "F1: no empty clip slot on this track"
CLIP_RECORDING_MESSAGE = "F1: cannot change a recording clip"
MULTIPLE_CLIP_MODIFIERS_MESSAGE = "F1: use one Clip Grid modifier at a time"
NO_LANE_TRACK_MESSAGE = "F1: no track in this lane"
NO_SENDS_MESSAGE = "F1: no sends available"
MIXER_WRITE_FAILED_MESSAGE = "F1HidMain: failed to set mixer control"
STOP_TRACK_FAILED_MESSAGE = "F1HidMain: failed to stop track clip"
TRACK_CONTROL_FAILED_MESSAGE = "F1HidMain: failed to change track state"


def _slot_recording_blocked(slot):
    """A recording or queued-to-record slot refuses edit actions."""
    return bool(
        slot is not None
        and (slot.is_recording or slot.will_record_on_start)
    )


def _session_bindings():
    bindings = {}
    # Pads are the clip grid (pad 0 top-left = top scene / left lane,
    # row-major); each pad carries its own canonical action ID so the
    # same-action-same-button rule stays checkable.
    for index in range(WINDOW_WIDTH * WINDOW_HEIGHT):
        bindings[pad_control(index)] = "session.clip.tap.%d" % index
    bindings["SYNC"] = ACTION_TRANSPORT_TOGGLE
    bindings["QUANT"] = ACTION_RECORD_QUANTIZATION_CYCLE
    bindings["CAPTURE"] = ACTION_RECORD_TOGGLE
    bindings["REVERSE"] = ACTION_UNDO
    bindings["TYPE"] = ACTION_DETAIL_VIEW_TOGGLE
    bindings["ENCODER_PUSH"] = ACTION_STOP_ALL_CLIPS
    bindings["SHIFT"] = ACTION_LAYER_MENU
    # Session transport and mixer controls.
    bindings["SIZE"] = ACTION_SEND_SLOT_CYCLE
    # BROWSE tap stays reserved; BROWSE is the scene-launch/scene-scroll
    # modifier for pads and the encoder.
    bindings["BROWSE"] = RESERVED
    for lane, button in enumerate(("S1", "S2", "S3", "S4")):
        bindings[button] = LANE_STOP_ACTIONS[lane]
    bindings["ENCODER_TURN"] = ACTION_WINDOW_SCROLL
    for index in range(WINDOW_WIDTH):
        bindings[knob_control(index)] = "session.send.level.%d" % (
            index + 1
        )
    for index in range(WINDOW_WIDTH):
        bindings[fader_control(index)] = "session.volume.fader.%d" % (
            index + 1
        )
    return bindings


DECLARATION = LayerDeclaration(
    name="SESSION",
    bindings=_session_bindings(),
    # BROWSE/CAPTURE/REVERSE act as pad modifiers (scene launch,
    # duplicate, delete) and BROWSE as the encoder scene-scroll
    # modifier; their taps fire on release unless consumed.
    modifier_buttons=CLIP_MODIFIER_BUTTONS,
)


class SessionLayerHandler(LayerHandler):
    """Renders and drives the 4x4 Session Clip Grid window."""

    __module__ = __name__

    def __init__(self, context):
        super(SessionLayerHandler, self).__init__(context)
        self._track_offset = 0
        self._scene_offset = 0
        self._window_state = None
        self._session_highlight_visible = False
        self._session_highlight_key = None
        # Mixer takeover state (V2 ShiftPage): last physical CC per lane
        # control and whether value scaling has engaged.
        self._send_index = 0
        self._lane_identities = None
        self._fader_positions = [None] * WINDOW_WIDTH
        self._fader_engaged = [False] * WINDOW_WIDTH
        self._knob_positions = [None] * WINDOW_WIDTH
        self._knob_engaged = [False] * WINDOW_WIDTH
        # Beat-synced queued/recording pad and pending-stop S LED blinks
        # ride the helper pulse pipeline (60 Hz) instead of the ~10 Hz
        # Python paint loop.
        self._blink = BeatBlinkScheduler(context)

    # -- window offsets ------------------------------------------------------

    @property
    def track_offset(self):
        return self._track_offset

    @property
    def scene_offset(self):
        return self._scene_offset

    @property
    def send_index(self):
        """Active send slot index (0-based) for the K1-K4 knobs."""
        return self._send_index

    # -- lifecycle ---------------------------------------------------------

    def on_layer_activated(self):
        self.refresh()

    def on_layer_deactivated(self):
        self._hide_session_highlight()

    def refresh(self):
        """Reload the window snapshot and sync the session highlight."""
        self._refresh_window()
        self._update_session_highlight()
        self._update_blink_pulses()

    def tick(self):
        # Clip-state pulses and pending-stop blinks animate with the
        # beat, so the grid and the S button LEDs re-render from a
        # fresh snapshot on every poll tick.
        self._refresh_window()
        self._update_blink_pulses()
        self.render_pads(self._context.surface)
        self.render_bottom_leds(self._context.surface)

    def release_holds(self):
        # A layer change drops the value-scaling positions so re-entry
        # never jumps a lane send or volume.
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

    # -- input -------------------------------------------------------------

    def handle_pad_press(self, index, modifier):
        effective, multiple = self._clip_modifier_state(modifier)
        if multiple:
            # Multiple Clip Grid modifiers: safe no-op, all release
            # taps suppressed by the controller's consumption.
            self._context.show_info(MULTIPLE_CLIP_MODIFIERS_MESSAGE)
            return True
        if effective is not None:
            # A held modifier stays functional for further combos while
            # physically held (V2 pressed-button semantics); consumption
            # only suppresses its release-time tap.
            if effective == "BROWSE":
                self._launch_scene_for_pad(index)
            elif effective == "CAPTURE":
                self._duplicate_clip_for_pad(index)
            elif effective == "REVERSE":
                self._delete_clip_for_pad(index)
            else:
                self._show_modifier_noop(effective, "pad")
            return True
        self._press_clip_pad(index)
        return True

    def handle_button_action(self, action, name, modifier):
        effective, multiple = self._clip_modifier_state(modifier)
        if multiple:
            self._context.show_info(MULTIPLE_CLIP_MODIFIERS_MESSAGE)
            return True
        if effective is not None:
            # Modifier + S/SIZE combos have no action in Session.
            self._show_modifier_noop(effective, name)
            return True
        if action == ACTION_SEND_SLOT_CYCLE:
            self._cycle_send_slot(1)
            return True
        if action in LANE_STOP_ACTIONS:
            self._stop_lane_clip(LANE_STOP_ACTIONS.index(action))
            return True
        return False

    def handle_encoder(self, delta, modifier):
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return False
        if delta == 0:
            return False
        effective, _multiple = self._clip_modifier_state(modifier)
        if effective == "BROWSE":
            self._move_scene(delta)
            return True
        if effective is not None:
            self._show_modifier_noop(effective, "the encoder")
            return True
        self._move_track(delta)
        return True

    def handle_knob(self, index, value, modifier):
        if not 0 <= index < WINDOW_WIDTH:
            return False
        effective, multiple = self._clip_modifier_state(modifier)
        if effective is not None:
            if (
                effective == "BROWSE"
                and not multiple
                and self._context.device_control_engaged()
            ):
                self._handle_send_knob(index, self._cc_from_14bit(value))
                return True
            self._show_modifier_noop(effective, "K%d" % (index + 1))
            return True
        self._handle_send_knob(index, self._cc_from_14bit(value))
        return True

    def handle_fader(self, index, value, modifier):
        if not 0 <= index < WINDOW_WIDTH:
            return False
        effective, _multiple = self._clip_modifier_state(modifier)
        if effective is not None:
            self._show_modifier_noop(effective, "F%d" % (index + 1))
            return True
        self._handle_volume_fader(index, self._cc_from_14bit(value))
        return True

    # -- clip grid ---------------------------------------------------------

    def _press_clip_pad(self, index):
        self._refresh_window()
        row, column = divmod(index, WINDOW_WIDTH)
        state = self._window_state
        slot = self._slot_at(state, row, column)
        track_state = self._track_at(state, column)
        if slot is None or track_state is None:
            self._context.show_info(NO_CLIP_SLOT_MESSAGE)
            return
        track_name = track_state.name or "Track %d" % (
            slot.track_index + 1
        )
        if not slot.has_clip:
            self._create_clip_at(slot, track_name)
            return
        self._launch_clip_at(slot, track_name)

    def _create_clip_at(self, slot, track_name):
        backend = self._context.backend
        created = safe_bool(
            backend.create_session_clip, slot.track_index, slot.scene_index
        )
        if not created:
            self._context.report_error(CLIP_CREATE_FAILED_MESSAGE)
            return
        exclusive_arm = getattr(
            backend, "set_exclusive_track_armed", None
        )
        if callable(exclusive_arm):
            armed = safe_bool(
                exclusive_arm, slot.track_index, default=True
            )
        else:
            armed = safe_bool(
                getattr(backend, "set_track_armed", None),
                slot.track_index,
                True,
                default=True,
            )
        if not self._focus_target(slot.track_index, slot.scene_index):
            return
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(slot.track_index + 1)
        self._context.show_info(
            "F1: Created 1-bar clip — %s / Scene %d"
            % (track_name, slot.scene_index + 1)
        )
        if not armed:
            self._context.report_error(TRACK_CONTROL_FAILED_MESSAGE)

    def _launch_clip_at(self, slot, track_name):
        backend = self._context.backend
        was_active = bool(
            slot.is_playing or slot.is_triggered or slot.is_recording
        )
        launched = safe_bool(
            backend.launch_session_clip, slot.track_index, slot.scene_index
        )
        if not launched:
            self._context.report_error(CLIP_LAUNCH_FAILED_MESSAGE)
            return
        if not self._focus_target(slot.track_index, slot.scene_index):
            return
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(slot.track_index + 1)
        clip_label = slot.clip_name or "Clip"
        verb = "Relaunched" if was_active else "Launched"
        self._context.show_info(
            "F1: %s %s / Scene %d — %s"
            % (verb, track_name, slot.scene_index + 1, clip_label)
        )

    # -- clip grid modifier actions ----------------------------------------

    def _launch_scene_for_pad(self, index):
        row, _column = divmod(index, WINDOW_WIDTH)
        self._refresh_window()
        state = self._window_state
        scene_index = self._scene_offset + row
        if (
            state is None
            or state.scene_count <= 0
            or not 0 <= scene_index < state.scene_count
        ):
            self._context.show_info(NO_SCENE_MESSAGE)
            return
        backend = self._context.backend
        if not safe_bool(backend.launch_scene, scene_index):
            self._context.report_error(SCENE_LAUNCH_FAILED_MESSAGE)
            return
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(scene_index + 1)
        raw_name = safe_call(backend.scene_name, scene_index, default="")
        scene_name = "" if raw_name is None else str(raw_name)
        message = "F1: Launched scene %d" % (scene_index + 1)
        if scene_name:
            message += " — %s" % scene_name
        self._context.show_info(message)

    def _duplicate_clip_for_pad(self, index):
        row, column = divmod(index, WINDOW_WIDTH)
        self._refresh_window()
        state = self._window_state
        slot = self._slot_at(state, row, column)
        track_state = self._track_at(state, column)
        if slot is None or track_state is None:
            self._context.show_info(NO_CLIP_SLOT_MESSAGE)
            return
        if not slot.has_clip:
            self._context.show_info(EMPTY_CLIP_SLOT_MESSAGE)
            return
        if _slot_recording_blocked(slot):
            self._context.show_info(CLIP_RECORDING_MESSAGE)
            return
        backend = self._context.backend
        source_track_index = slot.track_index
        source_scene_index = slot.scene_index
        raw_target = safe_call(
            backend.next_empty_clip_slot_index,
            source_track_index,
            source_scene_index,
            default=None,
        )
        try:
            target_scene = (
                int(raw_target) if raw_target is not None else None
            )
        except (TypeError, ValueError):
            target_scene = None
        if target_scene is None:
            self._context.show_info(NO_EMPTY_CLIP_SLOT_MESSAGE)
            return
        duplicated = safe_bool(
            backend.duplicate_session_clip,
            source_track_index,
            source_scene_index,
            target_scene,
        )
        if not duplicated:
            self._context.report_error(DUPLICATE_CLIP_FAILED_MESSAGE)
            return
        if not self._focus_target(source_track_index, target_scene):
            return
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(target_scene + 1)
        track_name = track_state.name or "Track %d" % (
            source_track_index + 1
        )
        clip_label = slot.clip_name or "Clip"
        self._context.show_info(
            "F1: Duplicated clip — %s / Scene %d → Scene %d — %s"
            % (
                track_name,
                source_scene_index + 1,
                target_scene + 1,
                clip_label,
            )
        )

    def _delete_clip_for_pad(self, index):
        row, column = divmod(index, WINDOW_WIDTH)
        self._refresh_window()
        state = self._window_state
        slot = self._slot_at(state, row, column)
        track_state = self._track_at(state, column)
        if slot is None or track_state is None:
            self._context.show_info(NO_CLIP_SLOT_MESSAGE)
            return
        if not slot.has_clip:
            self._context.show_info(EMPTY_CLIP_SLOT_MESSAGE)
            return
        if _slot_recording_blocked(slot):
            self._context.show_info(CLIP_RECORDING_MESSAGE)
            return
        backend = self._context.backend
        track_index = slot.track_index
        scene_index = slot.scene_index
        deleted = safe_bool(
            backend.delete_session_clip, track_index, scene_index
        )
        if not deleted:
            self._context.report_error(DELETE_CLIP_FAILED_MESSAGE)
            return
        self.refresh()
        self._context.refresh_feedback()
        track_name = track_state.name or "Track %d" % (track_index + 1)
        clip_label = slot.clip_name or "Clip"
        self._context.show_info(
            "F1: Deleted clip — %s / Scene %d — %s"
            % (track_name, scene_index + 1, clip_label)
        )

    def _focus_target(self, track_index, scene_index):
        backend = self._context.backend
        if not safe_bool(
            backend.focus_session_clip, track_index, scene_index
        ):
            self._context.report_error(CLIP_FOCUS_FAILED_MESSAGE)
            return False
        return True

    # -- lane clip stops -----------------------------------------------------

    def _stop_lane_clip(self, lane):
        self._refresh_window()
        state = self._window_state
        track_state = self._track_at(state, lane)
        if track_state is None:
            self._context.show_info(NO_LANE_TRACK_MESSAGE)
            return
        name = track_state.name or "Track %d" % (
            track_state.track_index + 1
        )
        if not track_state.active_clip:
            self._context.show_info("F1: %s — no clip playing" % name)
            return
        if not safe_bool(
            self._context.backend.stop_track_clips, track_state.track_index
        ):
            self._context.report_error(STOP_TRACK_FAILED_MESSAGE)
            return
        self.refresh()
        self._context.refresh_feedback()
        self._context.show_info("F1: Stopped clips — %s" % name)

    # -- window navigation ----------------------------------------------------

    def _move_track(self, delta):
        self._refresh_window()
        state = self._window_state
        if state is None:
            self._context.show_info(SESSION_WINDOW_EMPTY_MESSAGE)
            return
        direction = 1 if delta > 0 else -1
        max_offset = max(0, state.track_count - WINDOW_WIDTH)
        self._track_offset = max(
            0, min(max_offset, self._track_offset + direction)
        )
        self._refresh_window()
        self._reset_mixer_scaling(faders=True, knobs=True)
        self._update_session_highlight()
        self._context.refresh_feedback()
        if state.track_count > 0:
            self._context.display.show(self._track_offset + 1)
        self._context.show_info(session_window_message(self._window_state))

    def _move_scene(self, delta):
        self._refresh_window()
        state = self._window_state
        if state is None:
            self._context.show_info(SESSION_WINDOW_EMPTY_MESSAGE)
            return
        direction = 1 if delta > 0 else -1
        max_offset = max(0, state.scene_count - WINDOW_HEIGHT)
        self._scene_offset = max(
            0, min(max_offset, self._scene_offset + direction)
        )
        self._refresh_window()
        self._update_session_highlight()
        self._context.refresh_feedback()
        if (
            self._window_state is not None
            and self._window_state.scene_count > 0
        ):
            self._context.display.show(self._scene_offset + 1)
        self._context.show_info(session_window_message(self._window_state))

    # -- mixer: volumes and sends --------------------------------------------

    def _handle_volume_fader(self, index, cc):
        self._refresh_window_if_tracks_changed()
        track_state = self._lane_track_state(index)
        if track_state is None:
            return
        backend = self._context.backend
        track_index = track_state.track_index
        current = safe_call(
            backend.track_volume_normalized, track_index, default=None
        )
        if current is None:
            return
        current = max(0.0, min(1.0, float(current)))
        try:
            cc = max(0, min(MIDI_CC_MAX, int(cc)))
        except (TypeError, ValueError):
            return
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
        if not safe_bool(
            backend.set_track_volume_normalized, track_index, target_norm
        ):
            self._context.report_error(MIXER_WRITE_FAILED_MESSAGE)
            return
        code = track_volume_display_code(target_norm)
        self._context.display.show(code)
        self._context.show_control_info(
            "F1: %s Volume — %d"
            % (self._track_label(track_state, track_index), code)
        )

    def _handle_send_knob(self, index, cc):
        self._refresh_window_if_tracks_changed()
        if self._send_count() <= 0:
            self._context.show_info(NO_SENDS_MESSAGE)
            return
        self._ensure_send_index()
        track_state = self._lane_track_state(index)
        if track_state is None:
            return
        backend = self._context.backend
        track_index = track_state.track_index
        send_index = self._send_index
        current = safe_call(
            backend.track_send_normalized,
            track_index,
            send_index,
            default=None,
        )
        if current is None:
            return
        current = max(0.0, min(1.0, float(current)))
        try:
            cc = max(0, min(MIDI_CC_MAX, int(cc)))
        except (TypeError, ValueError):
            return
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
        if not safe_bool(
            backend.set_track_send_normalized,
            track_index,
            send_index,
            target_norm,
        ):
            self._context.report_error(MIXER_WRITE_FAILED_MESSAGE)
            return
        names = self._send_names()
        send_name = (
            names[send_index] if send_index < len(names) else "Send"
        )
        # Sends are uncapped: the full 0-127 range is writable.
        code = int(round(target_norm * MIDI_CC_MAX))
        self._context.display.show(code)
        self._context.show_control_info(
            "F1: %s %s — %d"
            % (self._track_label(track_state, track_index), send_name, code)
        )

    def _cycle_send_slot(self, delta):
        count = self._send_count()
        if count <= 0:
            self._context.show_info(NO_SENDS_MESSAGE)
            return
        self._ensure_send_index()
        direction = 1 if delta > 0 else -1
        new_index = (self._send_index + direction) % count
        if new_index != self._send_index:
            self._send_index = new_index
            self._reset_mixer_scaling(faders=False, knobs=True)
        names = self._send_names()
        name = (
            names[self._send_index]
            if self._send_index < len(names)
            else "Send"
        )
        self._context.display.show(self._send_index + 1)
        self._context.show_info(
            "F1: Send slot %d/%d — %s"
            % (self._send_index + 1, count, name)
        )

    # -- mixer helpers --------------------------------------------------------

    def _reset_mixer_scaling(self, faders=True, knobs=True):
        if faders:
            self._fader_positions = [None] * WINDOW_WIDTH
            self._fader_engaged = [False] * WINDOW_WIDTH
        if knobs:
            self._knob_positions = [None] * WINDOW_WIDTH
            self._knob_engaged = [False] * WINDOW_WIDTH

    def _send_count(self):
        count = safe_call(self._context.backend.send_count, default=0)
        try:
            return max(0, int(count))
        except (TypeError, ValueError):
            return 0

    def _send_names(self):
        raw = safe_call(
            self._context.backend.send_slot_names, default=()
        )
        try:
            names = tuple(str(name) for name in raw)
        except TypeError:
            names = ()
        if len(names) >= self._send_count():
            return names
        return tuple(
            ("Send %s" % chr(ord("A") + index))
            if 0 <= index < 26
            else ("Send %d" % (index + 1))
            for index in range(self._send_count())
        )

    def _ensure_send_index(self):
        count = self._send_count()
        if count <= 0:
            if self._send_index != 0:
                self._reset_mixer_scaling(faders=False, knobs=True)
            self._send_index = 0
            return
        clamped = max(0, min(int(self._send_index), count - 1))
        if clamped != self._send_index:
            self._send_index = clamped
            self._reset_mixer_scaling(faders=False, knobs=True)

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
        state = self._window_state
        if state is None or lane >= len(state.tracks):
            return None
        return state.tracks[lane]

    @staticmethod
    def _track_label(track_state, track_index):
        if track_state is not None and track_state.name:
            return track_state.name
        return "Track %d" % (track_index + 1)

    def _held_clip_modifiers(self):
        held = self._context.held_buttons()
        if not held:
            return []
        return [
            name for name in CLIP_MODIFIER_BUTTONS if name in held
        ]

    def _clip_modifier_state(self, modifier):
        """Combo dispatch state: ``(effective_modifier, multiple_held)``.

        A consumed modifier stays functional while physically held (V2
        pressed-button semantics); consumption only suppresses its
        release-time tap. With more than one clip modifier held every
        combo is a safe no-op.
        """
        held = self._held_clip_modifiers()
        if modifier is not None and modifier not in held:
            held = held + [modifier]
        multiple = len(held) > 1
        effective = modifier if modifier is not None else (
            held[0] if held else None
        )
        return effective, multiple

    def _show_modifier_noop(self, modifier, control_label):
        self._context.show_info(
            "F1: %s + %s has no action" % (modifier, control_label)
        )

    @staticmethod
    def _cc_from_14bit(value):
        """7-bit CC for a 14-bit knob/fader value (contract: value >> 7)."""
        try:
            value = int(value)
        except (TypeError, ValueError):
            return 0
        return max(0, min(MIDI_CC_MAX, value >> 7))

    # -- feedback ----------------------------------------------------------

    def _blink_targets(self):
        """Pads/LEDs that blink this snapshot: queued clips, recording
        slots, and lanes with a pending stop."""
        state = self._window_state
        pad_targets = {}
        led_targets = {}
        if state is None:
            return pad_targets, led_targets
        for index in range(WINDOW_WIDTH * WINDOW_HEIGHT):
            row, column = divmod(index, WINDOW_WIDTH)
            slot = self._slot_at(state, row, column)
            if slot is None or not slot.has_slot or not slot.has_clip:
                continue
            if slot.is_recording or (
                slot.is_triggered and slot.will_record_on_start
            ):
                pad_targets[index] = PadColour.RED
            elif slot.is_triggered:
                track_state = self._track_at(state, column)
                pad_targets[index] = clip_pad_rgb(
                    slot.color_index,
                    slot.color_rgb,
                    (
                        track_state.color_index
                        if track_state is not None
                        else None
                    ),
                    (
                        track_state.color_rgb
                        if track_state is not None
                        else None
                    ),
                )
        for lane in range(WINDOW_WIDTH):
            track_state = self._track_at(state, lane)
            if track_state is not None and track_state.stop_pending:
                led_targets[lane + 1] = 127
        return pad_targets, led_targets

    def _update_blink_pulses(self):
        if overlay_owns_pads(self._context):
            # The SHIFT overlay owns the pads/LEDs while it is open;
            # event-driven refreshes must not queue blinks over it.
            self._blink.clear()
            return
        pad_targets, led_targets = self._blink_targets()
        self._blink.update(pad_targets, led_targets)

    def render_pads(self, surface):
        state = self._window_state
        blink_on = self._context.blink_on()
        for index in range(WINDOW_WIDTH * WINDOW_HEIGHT):
            surface.set_pad_colour(
                index, self._clip_pad_colour(index, state, blink_on)
            )

    def render_bottom_leds(self, surface):
        state = self._window_state
        pulses_active = self._blink.pulses_active
        for lane in range(WINDOW_WIDTH):
            track_state = self._track_at(state, lane)
            if track_state is None:
                led = LedState.OFF
            elif track_state.stop_pending:
                # Pending stop: beat-synced blink bright <-> off. While
                # the transport runs the helper pulses own the blink and
                # the base frame stays off; the Python blink remains as
                # the stopped-transport fallback.
                if pulses_active:
                    led = LedState.OFF
                else:
                    led = (
                        LedState.BRIGHT
                        if self._context.blink_on()
                        else LedState.OFF
                    )
            elif track_state.active_clip:
                led = LedState.BRIGHT
            else:
                led = LedState.OFF
            surface.set_bottom_leds(lane + 1, led, led)

    def _clip_pad_colour(self, index, state, blink_on=None):
        row, column = divmod(index, WINDOW_WIDTH)
        if state is None:
            return PadColour.OFF
        slot = self._slot_at(state, row, column)
        if slot is None or not slot.has_slot or not slot.has_clip:
            return PadColour.OFF
        if blink_on is None:
            blink_on = self._context.blink_on()
        if slot.is_recording or (
            slot.is_triggered and slot.will_record_on_start
        ):
            if self._blink.pulses_active:
                # Helper red pulses own the blink while transport runs.
                return PadColour.OFF
            return PadColour.RED if blink_on else PadColour.OFF
        track_state = self._track_at(state, column)
        base = clip_pad_rgb(
            slot.color_index,
            slot.color_rgb,
            track_state.color_index if track_state is not None else None,
            track_state.color_rgb if track_state is not None else None,
        )
        if slot.is_triggered:
            # Queued clip: beat-synced brightness pulse in its colour.
            if self._blink.pulses_active:
                return PadColour.OFF
            return tuple(base) if blink_on else PadColour.OFF
        if slot.is_playing:
            return tuple(base)
        return dim_rgb(base, CLIP_STOPPED_BRIGHTNESS)

    def display_idle_value(self):
        # Story 105: the Session idle display shows the active send
        # slot (1-based); with no sends there is no idle value.
        if self._send_count() > 0:
            self._ensure_send_index()
            return self._send_index + 1
        return None

    # -- session highlight ---------------------------------------------------

    def _update_session_highlight(self, force=False):
        state = self._window_state
        if (
            state is None
            or state.track_count <= 0
            or state.scene_count <= 0
        ):
            self._hide_session_highlight()
            return
        key = (
            state.track_offset,
            state.scene_offset,
            WINDOW_WIDTH,
            WINDOW_HEIGHT,
            False,
        )
        if (
            not force
            and self._session_highlight_visible
            and key == self._session_highlight_key
        ):
            return
        callback = self._context.session_highlight
        if not callable(callback):
            return
        self._session_highlight_key = key
        self._session_highlight_visible = True
        callback(
            state.track_offset,
            state.scene_offset,
            WINDOW_WIDTH,
            WINDOW_HEIGHT,
            False,
        )

    def _hide_session_highlight(self):
        if not self._session_highlight_visible:
            return
        self._session_highlight_visible = False
        self._session_highlight_key = None
        callback = self._context.session_highlight
        if callable(callback):
            callback(-1, -1, -1, -1, False)

    # -- helpers -------------------------------------------------------------

    def _refresh_window(self):
        state = read_session_window_state(
            self._context.backend,
            self._track_offset,
            self._scene_offset,
        )
        self._window_state = state
        if state is not None:
            track_offset_changed = state.track_offset != self._track_offset
            self._track_offset = state.track_offset
            self._scene_offset = state.scene_offset
            # A lane change (window moved or the lane tracks changed)
            # re-engages value scaling on the next fader/knob movement.
            identities = lane_track_identities(state)
            if track_offset_changed or identities != self._lane_identities:
                self._lane_identities = identities
                self._reset_mixer_scaling(faders=True, knobs=True)
        self._ensure_send_index()

    @staticmethod
    def _slot_at(state, row, column):
        if state is None or row >= len(state.rows):
            return None
        slots = state.rows[row]
        if column >= len(slots):
            return None
        return slots[column]

    @staticmethod
    def _track_at(state, column):
        if state is None or column >= len(state.tracks):
            return None
        return state.tracks[column]


HANDLER_CLASS = SessionLayerHandler
