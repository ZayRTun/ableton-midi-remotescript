"""Shift page: session window, track controls, device layer, and mixer layer."""

from enum import Enum
import time

from .backend import ShiftWindowState, TrackMode
from .control_map import BUTTON_NAMES, SHIFT_PAD_COUNT
from .device_controls import (
    MIDI_CC_MAX,
    VALUE_SCALING_LATCH_TOLERANCE,
    _value_scaling_norm,
    parameter_bank_status_message,
)
from .events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
)
from .feedback import LedState, PadColour
from .palette import (
    ACTIVATOR_OFF,
    ACTIVATOR_ON,
    ARM_OFF,
    ARM_ON,
    F1BaseColour,
    IndexedPadColour,
    PadFlashState,
    SELECT_OFF,
    SELECT_ON,
    SOLO_OFF,
    SOLO_ON,
    clip_base_colour,
)
from .safety import safe_bool, safe_call, safe_float

WINDOW_WIDTH = 4
WINDOW_HEIGHT = 4
SHIFT_BLINK_HALF_PERIOD = 0.25
TRACK_VOLUME_FADER_MAX_CC = 108
TRACK_VOLUME_FADER_MAX_NORM = TRACK_VOLUME_FADER_MAX_CC / float(MIDI_CC_MAX)
S_BUTTONS = ("S1", "S2", "S3", "S4")
SHIFT_BUTTON_NAMES = tuple(BUTTON_NAMES)

CLIP_LAUNCH_FAILED_MESSAGE = "F1Main: failed to launch clip"
CLIP_CREATE_FAILED_MESSAGE = "F1Main: failed to create a clip in the selected clip slot"
SCENE_LAUNCH_FAILED_MESSAGE = "F1Main: failed to launch scene"
DUPLICATE_CLIP_FAILED_MESSAGE = "F1Main: failed to duplicate clip"
DELETE_CLIP_FAILED_MESSAGE = "F1Main: failed to delete clip"
NO_SCENE_MESSAGE = "F1: no scene at this position"
EMPTY_CLIP_SLOT_MESSAGE = "F1: clip slot is empty"
NO_EMPTY_CLIP_SLOT_MESSAGE = "F1: no empty clip slot on this track"
CLIP_RECORDING_MESSAGE = "F1: cannot change a recording clip"
MULTIPLE_CLIP_MODIFIERS_MESSAGE = "F1: use one Clip Grid modifier at a time"
CLIP_ACTIONS_LAYER_MESSAGE = "F1: Clip actions require Clip Grid"
STOP_TRACK_FAILED_MESSAGE = "F1Main: failed to stop track clip"
STOP_ALL_FAILED_MESSAGE = "F1Main: failed to stop all clips"
TRACK_CONTROL_FAILED_MESSAGE = "F1Main: failed to change track state"
SELECT_TRACK_FAILED_MESSAGE = "F1Main: failed to select track"
PAN_WRITE_FAILED_MESSAGE = "F1Main: failed to set track pan"
MIXER_WRITE_FAILED_MESSAGE = "F1Main: failed to set mixer control"
DEVICE_SELECT_FAILED_MESSAGE = "F1Main: failed to select device"
CLIP_DEVICE_VIEW_FAILED_MESSAGE = "F1Main: failed to toggle Clip/Device view"
NO_CLIP_SLOT_MESSAGE = "F1: no clip slot at this position"
NO_LANE_TRACK_MESSAGE = "F1: no track in this lane"
NO_CLIP_PLAYING_MESSAGE = "F1: no clip playing on this lane"
NO_TRACK_DEVICES_MESSAGE = "F1: selected track has no devices"
NO_SENDS_MESSAGE = "F1: no sends available"
BANK_LAYER_MESSAGE = "F1: Parameter bank requires Device Controls layer"
DETAIL_VIEW_CLIP_MESSAGE = "F1: Detail view — Clip View"
DETAIL_VIEW_DEVICE_MESSAGE = "F1: Detail view — Device View"


class ShiftPadLayer(Enum):
    CLIP_GRID = "clip_grid"
    TRACK_CONTROLS = "track_controls"


class ShiftControlLayer(Enum):
    DEVICE = "device"
    MIXER = "mixer"


def _device_identity(device):
    if device is None:
        return None
    ptr = getattr(device, "_live_ptr", None)
    if ptr is not None:
        try:
            return ("ptr", int(ptr))
        except (TypeError, ValueError):
            pass
    return ("obj", id(device))


class ShiftPage:
    def __init__(
        self,
        backend,
        device_controls,
        surface,
        display,
        show_info,
        report_status,
        toggle_transport=None,
        cycle_quantization=None,
        toggle_recording=None,
        on_track_context_changed=None,
        create_session_clip=None,
        panic=None,
        session_highlight=None,
        clock=None,
    ):
        self._backend = backend
        self._clock = clock if callable(clock) else time.monotonic
        self._device_controls = device_controls
        self._surface = surface
        self._display = display
        self._show_info = show_info
        self._report_status = report_status
        self._toggle_transport_callback = toggle_transport
        self._cycle_quantization_callback = cycle_quantization
        self._toggle_recording_callback = toggle_recording
        self._on_track_context_changed = on_track_context_changed
        self._create_session_clip_callback = create_session_clip
        self._panic_callback = panic
        self._session_highlight_callback = session_highlight

        self._pad_layer = ShiftPadLayer.CLIP_GRID
        self._control_layer = ShiftControlLayer.MIXER
        self._track_offset = 0
        self._scene_offset = 0
        self._window_state = None
        self._active = False
        self._started = False
        self._session_highlight_visible = False
        self._session_highlight_key = None

        self._pressed_buttons = set()
        self._browse_used = False
        self._capture_used = False
        self._reverse_used = False
        self._size_used = False
        self._type_press_consumed = False
        self._s_encoder_used = set()

        self._pad_colours = [None] * SHIFT_PAD_COUNT
        self._button_leds = {name: None for name in SHIFT_BUTTON_NAMES}

        self._send_index = 0
        self._lane_identities = None
        self._fader_positions = [None] * WINDOW_WIDTH
        self._fader_engaged = [False] * WINDOW_WIDTH
        self._knob_positions = [None] * WINDOW_WIDTH
        self._knob_engaged = [False] * WINDOW_WIDTH

        self._refresh_snapshot()

    # -- Read-only state -------------------------------------------------
    @property
    def pad_layer(self):
        return self._pad_layer

    @property
    def control_layer(self):
        return self._control_layer

    @property
    def track_offset(self) -> int:
        return self._track_offset

    @property
    def scene_offset(self) -> int:
        return self._scene_offset

    @property
    def active(self) -> bool:
        return self._active

    @property
    def display_value(self):
        return self._display.value

    @property
    def send_index(self) -> int:
        return self._send_index

    @property
    def window_state(self):
        return self._window_state

    @property
    def has_pressed_controls(self) -> bool:
        return bool(self._pressed_buttons or self._s_encoder_used)

    def clear_pressed_state(self) -> None:
        self._clear_pressed_state()

    def pad_colour(self, index: int):
        if not 0 <= index < SHIFT_PAD_COUNT:
            return PadColour.OFF
        return self._pad_colour_for(index)

    def button_led(self, name: str) -> LedState:
        return self._button_led_for(name)

    # -- Lifecycle and refresh ------------------------------------------
    def activate(self) -> None:
        self._active = True
        self._started = True
        self._refresh_snapshot()
        self._ensure_send_index()
        self._update_session_highlight(force=True)
        self._render_feedback(force=True)
        self._display.force_refresh()

    def force_refresh_feedback(self) -> None:
        """Repaint this page's pads, buttons, and display without changing state."""
        if not self._started:
            return
        self._render_feedback(force=True)
        self._display.force_refresh()

    def deactivate(self) -> None:
        """Stop Shift feedback while keeping Live's session box visible.

        The physical page switch sends no MIDI event, so hiding the native
        4x4 session highlight on the first Basic-page event made it appear
        lost until the next session-page control action. Keep the highlight
        visible across page switches; disconnect/release_all hides it.
        """
        self._active = False
        self._clear_pressed_state()

    def release_all(self) -> None:
        self.deactivate()
        self._hide_session_highlight()

    def refresh_session_highlight(self) -> None:
        """Update the native session box while Shift feedback is suspended."""
        if not self._started:
            return
        self._refresh_snapshot()
        self._ensure_send_index()
        self._update_session_highlight()

    def _display_idle_value(self):
        if self._control_layer is ShiftControlLayer.DEVICE:
            bank = getattr(self._device_controls, "bank_number", 0)
            try:
                bank = int(bank)
            except (TypeError, ValueError):
                bank = 0
            return bank if bank > 0 else None
        if self._send_count() > 0:
            self._ensure_send_index()
            return self._send_index + 1
        return None

    def refresh(self, render: bool = True) -> None:
        self._refresh_snapshot()
        self._ensure_send_index()
        if self._active:
            self._update_session_highlight()
            if render:
                self._render_feedback()
                self._display.refresh(None, self._display_idle_value())

    def tick(self) -> None:
        if not self._active:
            return
        self._refresh_snapshot()
        self._ensure_send_index()
        self._update_session_highlight()
        self._render_feedback()
        self._display.refresh(None, self._display_idle_value())

    def tick_hidden(self) -> None:
        """Pre-render session-page feedback while the step page is active.

        The physical SHIFT page switch sends no MIDI, so the hidden session
        page must already show current clip/track state when the user looks
        at it. Feedback CCs are disjoint from Basic page CCs.
        """
        if not self._started or self._active:
            return
        self._refresh_snapshot()
        self._ensure_send_index()
        self._update_session_highlight()
        self._render_feedback()
        self._display.refresh(None, self._display_idle_value())

    def handle(self, event) -> None:
        if isinstance(event, PadPress):
            self._handle_pad_press(event.index)
        elif isinstance(event, PadRelease):
            pass
        elif isinstance(event, ButtonPress):
            self._handle_button_press(event.name)
        elif isinstance(event, ButtonRelease):
            self._handle_button_release(event.name)
        elif isinstance(event, EncoderDelta):
            self._handle_encoder_turn(event.delta)
        elif isinstance(event, KnobValue):
            self._handle_knob(event.index, event.value)
        elif isinstance(event, FaderValue):
            self._handle_fader(event.index, event.value)

    # -- Snapshot and session highlight ---------------------------------
    def _empty_window_state(self) -> ShiftWindowState:
        return ShiftWindowState(
            track_offset=self._track_offset,
            scene_offset=self._scene_offset,
            width=WINDOW_WIDTH,
            height=WINDOW_HEIGHT,
            track_count=0,
            scene_count=0,
            tracks=(None,) * WINDOW_WIDTH,
            rows=tuple(
                (None,) * WINDOW_WIDTH for _ in range(WINDOW_HEIGHT)
            ),
        )

    def _refresh_snapshot(self) -> None:
        state = safe_call(
            lambda: self._backend.session_window_state(
                self._track_offset,
                self._scene_offset,
                WINDOW_WIDTH,
                WINDOW_HEIGHT,
            ),
            default=None,
        )
        if not isinstance(state, ShiftWindowState):
            state = self._empty_window_state()
        old_track_offset = self._track_offset
        old_scene_offset = self._scene_offset
        self._track_offset = int(state.track_offset)
        self._scene_offset = int(state.scene_offset)
        self._window_state = state
        self._sync_mixer_context(
            old_track_offset != self._track_offset
        )
        if self._active and (
            old_track_offset != self._track_offset
            or old_scene_offset != self._scene_offset
        ):
            self._update_session_highlight()

    def _sync_mixer_context(self, track_offset_changed: bool = False) -> None:
        state = self._window_state
        identities = tuple(
            getattr(track, "identity", None)
            if track is not None
            else None
            for track in (state.tracks if state is not None else ())
        )
        if track_offset_changed or identities != self._lane_identities:
            self._lane_identities = identities
            self._reset_mixer_scaling(faders=True, knobs=True)
        self._ensure_send_index()

    def _ensure_send_index(self) -> None:
        count = safe_call(self._backend.send_count, default=0)
        try:
            count = int(count)
        except (TypeError, ValueError):
            count = 0
        if count <= 0:
            if self._send_index != 0:
                self._reset_mixer_scaling(faders=False, knobs=True)
            self._send_index = 0
            return
        clamped = max(0, min(int(self._send_index), count - 1))
        if clamped != self._send_index:
            self._send_index = clamped
            self._reset_mixer_scaling(faders=False, knobs=True)

    def _update_session_highlight(self, force: bool = False) -> None:
        state = self._window_state
        if (
            state is None
            or state.track_count <= 0
            or state.scene_count <= 0
        ):
            self._hide_session_highlight()
            return
        key = (
            self._track_offset,
            self._scene_offset,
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
        self._session_highlight_key = key
        self._session_highlight_visible = True
        callback = self._session_highlight_callback
        if callable(callback):
            safe_call(
                callback,
                self._track_offset,
                self._scene_offset,
                WINDOW_WIDTH,
                WINDOW_HEIGHT,
                False,
            )

    def _hide_session_highlight(self) -> None:
        if not self._session_highlight_visible:
            return
        self._session_highlight_visible = False
        self._session_highlight_key = None
        callback = self._session_highlight_callback
        if callable(callback):
            safe_call(callback, -1, -1, -1, -1, False)

    # -- Pads -----------------------------------------------------------
    def _handle_pad_press(self, index: int) -> None:
        if not 0 <= index < SHIFT_PAD_COUNT:
            return
        modifiers = [
            name
            for name in ("BROWSE", "CAPTURE", "REVERSE")
            if name in self._pressed_buttons
        ]
        if modifiers:
            for name in modifiers:
                self._mark_clip_modifier_used(name)
            if len(modifiers) > 1:
                self._show_info(MULTIPLE_CLIP_MODIFIERS_MESSAGE)
                return
            if self._pad_layer is not ShiftPadLayer.CLIP_GRID:
                self._show_info(CLIP_ACTIONS_LAYER_MESSAGE)
                return
            self._refresh_snapshot()
            modifier = modifiers[0]
            if modifier == "BROWSE":
                self._launch_scene_for_pad(index)
            elif modifier == "CAPTURE":
                self._duplicate_clip_for_pad(index)
            else:
                self._delete_clip_for_pad(index)
            return
        if self._pad_layer is ShiftPadLayer.CLIP_GRID:
            self._press_clip_pad(index)
        else:
            self._press_track_control_pad(index)

    def _mark_clip_modifier_used(self, name: str) -> None:
        if name == "BROWSE":
            self._browse_used = True
        elif name == "CAPTURE":
            self._capture_used = True
        elif name == "REVERSE":
            self._reverse_used = True

    def _pad_slot_context(self, index: int):
        row, column = divmod(index, WINDOW_WIDTH)
        state = self._window_state
        slot = None
        track_state = None
        if state is not None:
            if row < len(state.rows) and column < len(state.rows[row]):
                slot = state.rows[row][column]
            if column < len(state.tracks):
                track_state = state.tracks[column]
        return row, column, slot, track_state, state

    def _launch_scene_for_pad(self, index: int) -> None:
        row, _column, _slot, _track_state, state = self._pad_slot_context(
            index
        )
        scene_index = self._scene_offset + row
        if (
            state is None
            or state.scene_count <= 0
            or scene_index < 0
            or scene_index >= state.scene_count
        ):
            self._show_info(NO_SCENE_MESSAGE)
            return
        launched = safe_bool(self._backend.launch_scene, scene_index)
        if not launched:
            self._report_status(SCENE_LAUNCH_FAILED_MESSAGE)
            return
        self.refresh()
        self._display.show(scene_index + 1)
        raw_name = safe_call(
            lambda: self._backend.scene_name(scene_index), default=""
        )
        scene_name = "" if raw_name is None else str(raw_name)
        message = "F1: Launched scene %d" % (scene_index + 1)
        if scene_name:
            message += " — %s" % scene_name
        self._show_info(message)

    @staticmethod
    def _slot_recording_blocked(slot) -> bool:
        return bool(
            slot is not None
            and (slot.is_recording or slot.will_record_on_start)
        )

    def _duplicate_clip_for_pad(self, index: int) -> None:
        _row, _column, slot, track_state, _state = self._pad_slot_context(
            index
        )
        if slot is None or track_state is None:
            self._show_info(NO_CLIP_SLOT_MESSAGE)
            return
        if not slot.has_clip:
            self._show_info(EMPTY_CLIP_SLOT_MESSAGE)
            return
        if self._slot_recording_blocked(slot):
            self._show_info(CLIP_RECORDING_MESSAGE)
            return
        source_track_index = slot.track_index
        source_scene_index = slot.scene_index
        raw_target = safe_call(
            self._backend.next_empty_clip_slot_index,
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
            self._show_info(NO_EMPTY_CLIP_SLOT_MESSAGE)
            return
        duplicated = safe_bool(
            self._backend.duplicate_session_clip,
            source_track_index,
            source_scene_index,
            target_scene,
        )
        if not duplicated:
            self._report_status(DUPLICATE_CLIP_FAILED_MESSAGE)
            return
        focused = safe_bool(
            self._backend.focus_session_clip,
            source_track_index,
            target_scene,
        )
        if focused and callable(self._on_track_context_changed):
            safe_call(self._on_track_context_changed)
        self.refresh()
        self._display.show(target_scene + 1)
        track_name = track_state.name or "Track %d" % (
            source_track_index + 1
        )
        clip_label = slot.clip_name or "Clip"
        self._show_info(
            "F1: Duplicated clip — %s / Scene %d → Scene %d — %s"
            % (
                track_name,
                source_scene_index + 1,
                target_scene + 1,
                clip_label,
            )
        )

    def _delete_clip_for_pad(self, index: int) -> None:
        _row, _column, slot, track_state, _state = self._pad_slot_context(
            index
        )
        if slot is None or track_state is None:
            self._show_info(NO_CLIP_SLOT_MESSAGE)
            return
        if not slot.has_clip:
            self._show_info(EMPTY_CLIP_SLOT_MESSAGE)
            return
        if self._slot_recording_blocked(slot):
            self._show_info(CLIP_RECORDING_MESSAGE)
            return
        track_index = slot.track_index
        scene_index = slot.scene_index
        deleted = safe_bool(
            self._backend.delete_session_clip, track_index, scene_index
        )
        if not deleted:
            self._report_status(DELETE_CLIP_FAILED_MESSAGE)
            return
        if callable(self._on_track_context_changed):
            safe_call(self._on_track_context_changed)
        self.refresh()
        track_name = track_state.name or "Track %d" % (track_index + 1)
        clip_label = slot.clip_name or "Clip"
        self._show_info(
            "F1: Deleted clip — %s / Scene %d — %s"
            % (track_name, scene_index + 1, clip_label)
        )

    def _press_clip_pad(self, index: int) -> None:
        row, column = divmod(index, WINDOW_WIDTH)
        state = self._window_state
        slot = None
        track_state = None
        if state is not None:
            if row < len(state.rows) and column < len(state.rows[row]):
                slot = state.rows[row][column]
            if column < len(state.tracks):
                track_state = state.tracks[column]
        if slot is None or track_state is None:
            self._show_info(NO_CLIP_SLOT_MESSAGE)
            return
        track_name = track_state.name or "Track %d" % (slot.track_index + 1)
        if not slot.has_clip:
            creator = self._create_session_clip_callback
            if callable(creator):
                created = safe_bool(
                    creator, slot.track_index, slot.scene_index
                )
            else:
                created = safe_bool(
                    self._backend.create_session_clip,
                    slot.track_index,
                    slot.scene_index,
                )
                if created:
                    focused = safe_bool(
                        self._backend.focus_session_clip,
                        slot.track_index,
                        slot.scene_index,
                    )
                    if focused and callable(self._on_track_context_changed):
                        safe_call(self._on_track_context_changed)
            if not created:
                self._report_status(CLIP_CREATE_FAILED_MESSAGE)
                return
            self.refresh()
            self._display.show(slot.track_index + 1)
            self._show_info(
                "F1: Created 1-bar clip — %s / Scene %d"
                % (track_name, slot.scene_index + 1)
            )
            return
        clip_label = slot.clip_name or "Clip"
        was_active = bool(
            slot.is_playing or slot.is_triggered or slot.is_recording
        )
        launched = safe_bool(
            self._backend.launch_session_clip,
            slot.track_index,
            slot.scene_index,
        )
        if not launched:
            self._report_status(CLIP_LAUNCH_FAILED_MESSAGE)
            return
        focused = safe_bool(
            self._backend.focus_session_clip,
            slot.track_index,
            slot.scene_index,
        )
        if focused and callable(self._on_track_context_changed):
            safe_call(self._on_track_context_changed)
        self.refresh()
        self._display.show(slot.track_index + 1)
        verb = "Relaunched" if was_active else "Launched"
        self._show_info(
            "F1: %s %s / Scene %d — %s"
            % (verb, track_name, slot.scene_index + 1, clip_label)
        )

    def _press_track_control_pad(self, index: int) -> None:
        row, column = divmod(index, WINDOW_WIDTH)
        state = self._window_state
        track_state = None
        if state is not None and column < len(state.tracks):
            track_state = state.tracks[column]
        if track_state is None:
            self._show_info(NO_LANE_TRACK_MESSAGE)
            return
        track_name = track_state.name or "Track %d" % (
            track_state.track_index + 1
        )
        if row == 0:
            selected = safe_bool(
                self._backend.select_regular_track,
                track_state.track_index,
            )
            if not selected:
                self._report_status(SELECT_TRACK_FAILED_MESSAGE)
                return
            self._refresh_snapshot()
            if callable(self._on_track_context_changed):
                safe_call(self._on_track_context_changed)
            self.refresh()
            self._render_feedback()
            self._display.show(track_state.track_index + 1)
            self._show_info("F1: Selected track — %s" % track_name)
            return
        if row == 1:
            target_active = bool(track_state.mute)
            changed = safe_bool(
                self._backend.set_track_mute,
                track_state.track_index,
                not target_active,
            )
            if not changed:
                self._report_status(TRACK_CONTROL_FAILED_MESSAGE)
                return
            self.refresh()
            self._display.show(track_state.track_index + 1)
            self._show_info(
                "F1: %s Track Activator %s"
                % (track_name, "ON" if target_active else "OFF")
            )
            return
        if row == 2:
            target = not track_state.solo
            changed = safe_bool(
                self._backend.set_track_solo,
                track_state.track_index,
                target,
            )
            if not changed:
                self._report_status(TRACK_CONTROL_FAILED_MESSAGE)
                return
            self.refresh()
            self._display.show(track_state.track_index + 1)
            self._show_info(
                "F1: %s Solo %s" % (track_name, "ON" if target else "OFF")
            )
            return
        if row == 3:
            target = not track_state.arm
            changed = safe_bool(
                self._backend.set_track_armed,
                track_state.track_index,
                target,
            )
            if not changed:
                self._report_status(TRACK_CONTROL_FAILED_MESSAGE)
                return
            self.refresh()
            self._display.show(track_state.track_index + 1)
            self._show_info(
                "F1: %s Arm %s" % (track_name, "ON" if target else "OFF")
            )

    def _blink_on(self) -> bool:
        # When the transport is running, sync blink phase to the song's beat
        # position (Song.current_song_time is in beats): bright on the first
        # half of each beat, off on the second half. With transport stopped,
        # fall back to a free-running 0.25 s half-period clock.
        if safe_bool(self._backend.song_is_playing):
            beats = safe_float(self._backend.song_current_time, default=0.0)
            return (beats % 1.0) < 0.5
        now = safe_float(self._clock, default=0.0)
        half = SHIFT_BLINK_HALF_PERIOD
        return int(now / half) % 2 == 0

    def _blink_pad_colour(self, base: F1BaseColour):
        if self._blink_on():
            return IndexedPadColour(base, PadFlashState.BRIGHT)
        return PadColour.OFF

    def _pad_colour_for(self, index: int):
        if self._pad_layer is ShiftPadLayer.CLIP_GRID:
            return self._clip_pad_colour(index)
        return self._track_control_pad_colour(index)

    def _clip_pad_colour(self, index: int):
        row, column = divmod(index, WINDOW_WIDTH)
        state = self._window_state
        if state is None or row >= len(state.rows):
            return PadColour.OFF
        if column >= len(state.rows[row]):
            return PadColour.OFF
        slot = state.rows[row][column]
        if slot is None or not slot.has_slot or not slot.has_clip:
            return PadColour.OFF
        track_state = (
            state.tracks[column] if column < len(state.tracks) else None
        )
        base = clip_base_colour(
            slot.color_index,
            slot.color_rgb,
            track_state.color_index if track_state is not None else None,
            track_state.color_rgb if track_state is not None else None,
        )
        if slot.is_recording:
            return self._blink_pad_colour(F1BaseColour.RED)
        if slot.is_triggered:
            if slot.will_record_on_start:
                return self._blink_pad_colour(F1BaseColour.RED)
            return self._blink_pad_colour(base)
        if slot.is_playing:
            return IndexedPadColour(base, PadFlashState.BRIGHT)
        return IndexedPadColour(base, PadFlashState.DIM)

    def _track_control_pad_colour(self, index: int):
        row, column = divmod(index, WINDOW_WIDTH)
        state = self._window_state
        if state is None or column >= len(state.tracks):
            return PadColour.OFF
        track_state = state.tracks[column]
        if track_state is None:
            return PadColour.OFF
        if row == 0:
            return SELECT_ON if track_state.selected else SELECT_OFF
        if row == 1:
            return ACTIVATOR_ON if not track_state.mute else ACTIVATOR_OFF
        if row == 2:
            return SOLO_ON if track_state.solo else SOLO_OFF
        return ARM_ON if track_state.arm else ARM_OFF

    # -- Buttons and LEDs ----------------------------------------------
    def _handle_button_press(self, name: str) -> None:
        if name not in SHIFT_BUTTON_NAMES:
            return
        if name in self._pressed_buttons:
            if name == "TYPE":
                # A previous TYPE release was missed. Recover immediately so
                # the next press still toggles instead of staying stuck.
                self._type_press_consumed = True
                self._toggle_control_layer()
            return
        if name == "ENCODER_PUSH" and "TYPE" in self._pressed_buttons:
            # TYPE + ENCODER_PUSH panic gesture on the session page.
            self._pressed_buttons.add(name)
            self._clear_pressed_state()
            callback = self._panic_callback
            if callable(callback):
                safe_call(callback)
            return
        self._pressed_buttons.add(name)
        if name == "BROWSE":
            self._browse_used = False
        elif name == "CAPTURE":
            self._capture_used = False
        elif name == "REVERSE":
            self._reverse_used = False
        elif name == "SIZE":
            self._size_used = False
        elif name in S_BUTTONS:
            self._s_encoder_used.discard(name)
        if name == "SYNC":
            self._toggle_transport()
        elif name == "QUANT":
            self._cycle_quantization()
        elif name == "ENCODER_PUSH":
            self._stop_all_clips()
        elif name == "SIZE":
            self._render_feedback()

    def _handle_button_release(self, name: str) -> None:
        if name not in self._pressed_buttons:
            return
        self._pressed_buttons.discard(name)
        if name == "BROWSE":
            used = self._browse_used
            self._browse_used = False
            if not used:
                self._toggle_paired_mode()
        elif name == "CAPTURE":
            used = self._capture_used
            self._capture_used = False
            if not used:
                self._toggle_recording()
        elif name == "TYPE":
            if self._type_press_consumed:
                self._type_press_consumed = False
            else:
                self._toggle_control_layer()
        elif name == "REVERSE":
            used = self._reverse_used
            self._reverse_used = False
            if not used:
                self._toggle_clip_device_view()
        elif name == "SIZE":
            used = self._size_used
            self._size_used = False
            if not used:
                if self._control_layer is ShiftControlLayer.DEVICE:
                    self._show_size_context()
                else:
                    self._cycle_send_slot(1)
            self._render_feedback()
        elif name in S_BUTTONS:
            used = name in self._s_encoder_used
            self._s_encoder_used.discard(name)
            if not used:
                self._stop_lane_clip(S_BUTTONS.index(name))

    def _toggle_transport(self) -> None:
        callback = self._toggle_transport_callback
        if callable(callback):
            safe_call(callback)
            self._render_feedback()
            return
        if safe_bool(self._backend.song_is_playing):
            safe_bool(self._backend.stop_playing)
        else:
            safe_bool(self._backend.start_playing)
        self._render_feedback()

    def _cycle_quantization(self) -> None:
        callback = self._cycle_quantization_callback
        if callable(callback):
            safe_call(callback)

    def _toggle_recording(self) -> None:
        callback = self._toggle_recording_callback
        if callable(callback):
            safe_call(callback)
        self.refresh()

    def _toggle_clip_device_view(self) -> None:
        state = safe_call(self._backend.toggle_clip_device_view, default=None)
        if state is None:
            self._report_status(CLIP_DEVICE_VIEW_FAILED_MESSAGE)
            return
        self._render_feedback()
        if state == "clip":
            self._show_info(DETAIL_VIEW_CLIP_MESSAGE)
        elif state == "device":
            self._show_info(DETAIL_VIEW_DEVICE_MESSAGE)

    def _stop_all_clips(self) -> None:
        stopped = safe_bool(self._backend.stop_all_clips)
        if not stopped:
            self._report_status(STOP_ALL_FAILED_MESSAGE)
            return
        self.refresh()
        self._show_info("F1: Stopped all clips")

    def _toggle_paired_mode(self) -> None:
        if self._pad_layer is ShiftPadLayer.CLIP_GRID:
            self._pad_layer = ShiftPadLayer.TRACK_CONTROLS
            self._control_layer = ShiftControlLayer.DEVICE
            message = (
                "F1: Track/Device mode — Track Controls + Device Controls"
            )
        else:
            self._pad_layer = ShiftPadLayer.CLIP_GRID
            self._control_layer = ShiftControlLayer.MIXER
            message = "F1: Session mode — Clip Grid + Mixer"
        self._on_control_layer_changed()
        self._render_feedback()
        self._show_info(message)

    def _toggle_control_layer(self) -> None:
        if self._control_layer is ShiftControlLayer.DEVICE:
            self._control_layer = ShiftControlLayer.MIXER
            message = "F1: Mixer layer — faders volume, knobs sends"
        else:
            self._control_layer = ShiftControlLayer.DEVICE
            message = "F1: Device Controls layer"
        self._on_control_layer_changed()
        self._render_feedback()
        self._show_info(message)

    def _on_control_layer_changed(self) -> None:
        self._reset_mixer_scaling(faders=True, knobs=True)
        reset = getattr(self._device_controls, "reset_value_scaling", None)
        if callable(reset):
            safe_call(reset)

    def _show_size_context(self) -> None:
        if self._control_layer is not ShiftControlLayer.DEVICE:
            return
        devices = self._selected_track_devices()
        if not devices:
            self._show_info(NO_TRACK_DEVICES_MESSAGE)
            return
        index = self._selected_device_index(devices)
        device = devices[index]
        name = self._device_name(device)
        bank = safe_call(
            self._device_controls.current_bank,
            TrackMode.NONE,
            None,
            True,
            default=None,
        )
        self._display.show(index + 1)
        message = "F1: Device %d/%d — %s" % (
            index + 1,
            len(devices),
            name,
        )
        if bank is not None:
            message += " — bank %d/%d %s" % (
                bank.number,
                bank.count,
                bank.name,
            )
        else:
            message += " — no parameters"
        self._show_info(message)

    def _button_led_for(self, name: str) -> LedState:
        if name == "SYNC":
            return (
                LedState.BRIGHT
                if safe_bool(self._backend.song_is_playing)
                else LedState.OFF
            )
        if name == "CAPTURE":
            return (
                LedState.BRIGHT
                if safe_bool(self._backend.song_session_record)
                else LedState.OFF
            )
        if name == "BROWSE":
            return (
                LedState.BRIGHT
                if self._pad_layer is ShiftPadLayer.TRACK_CONTROLS
                else LedState.DIM
            )
        if name == "TYPE":
            # F1 button LEDs in MIDI mode are binary (off/on); DIM is not
            # distinguishable from BRIGHT, so use OFF for Mixer.
            return (
                LedState.BRIGHT
                if self._control_layer is ShiftControlLayer.DEVICE
                else LedState.OFF
            )
        if name == "SIZE":
            return (
                LedState.BRIGHT
                if "SIZE" in self._pressed_buttons
                else LedState.OFF
            )
        if name == "REVERSE":
            state = safe_call(
                self._backend.detail_view_state, default="hidden"
            )
            if state == "clip":
                return LedState.DIM
            if state == "device":
                return LedState.BRIGHT
            return LedState.OFF
        if name in S_BUTTONS:
            lane = S_BUTTONS.index(name)
            state = self._window_state
            if state is None or lane >= len(state.tracks):
                return LedState.OFF
            track_state = state.tracks[lane]
            if track_state is None:
                return LedState.OFF
            if track_state.stop_pending:
                return LedState.BRIGHT if self._blink_on() else LedState.OFF
            if not track_state.active_clip:
                return LedState.OFF
            return LedState.BRIGHT
        return LedState.OFF

    def _render_feedback(self, force: bool = False) -> None:
        for index in range(SHIFT_PAD_COUNT):
            colour = self._pad_colour_for(index)
            if not force and self._pad_colours[index] == colour:
                continue
            self._pad_colours[index] = colour
            self._surface.set_pad_colour(index, colour, page="shift")
        for name in SHIFT_BUTTON_NAMES:
            state = self._button_led_for(name)
            if not force and self._button_leds.get(name) == state:
                continue
            self._button_leds[name] = state
            self._surface.set_button_led(name, state, page="shift")

    # -- Encoder gestures ----------------------------------------------
    def _handle_encoder_turn(self, delta: int) -> None:
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return
        if delta == 0:
            return
        held_s = [name for name in S_BUTTONS if name in self._pressed_buttons]
        if held_s:
            for name in held_s:
                self._s_encoder_used.add(name)
            self._adjust_lane_pan(S_BUTTONS.index(held_s[0]), delta)
            return
        if "BROWSE" in self._pressed_buttons:
            self._browse_used = True
            self._move_scene(delta)
            return
        if "CAPTURE" in self._pressed_buttons:
            self._capture_used = True
            if self._control_layer is ShiftControlLayer.DEVICE:
                self._navigate_parameter_bank(delta)
            else:
                self._show_info(BANK_LAYER_MESSAGE)
            return
        if "SIZE" in self._pressed_buttons:
            self._size_used = True
            if self._control_layer is ShiftControlLayer.DEVICE:
                self._navigate_device(delta)
            # In Mixer layer SIZE+encoder is a no-op; SIZE tap cycles sends.
            return
        self._move_track(delta)

    def _direction(self, delta: int) -> int:
        return 1 if delta > 0 else -1

    def _move_track(self, delta: int) -> None:
        self._refresh_snapshot()
        direction = self._direction(delta)
        state = self._window_state
        max_offset = max(0, state.track_count - WINDOW_WIDTH)
        target = max(
            0, min(max_offset, self._track_offset + direction)
        )
        changed = target != self._track_offset
        self._track_offset = target
        self._refresh_snapshot()
        self._reset_mixer_scaling(faders=True, knobs=True)
        self._update_session_highlight()
        self._render_feedback()
        if state.track_count > 0:
            self._display.show(self._track_offset + 1)
        self._show_info(self._session_window_message())
        return changed

    def _move_scene(self, delta: int) -> None:
        self._refresh_snapshot()
        direction = self._direction(delta)
        state = self._window_state
        max_offset = max(0, state.scene_count - WINDOW_HEIGHT)
        target = max(
            0, min(max_offset, self._scene_offset + direction)
        )
        self._scene_offset = target
        self._refresh_snapshot()
        self._update_session_highlight()
        self._render_feedback()
        if self._window_state is not None and self._window_state.scene_count > 0:
            self._display.show(self._scene_offset + 1)
        self._show_info(self._session_window_message())

    def _session_window_message(self) -> str:
        state = self._window_state
        if (
            state is None
            or state.track_count <= 0
            or state.scene_count <= 0
        ):
            return "F1: Session window — no tracks or scenes"
        track_end = min(
            state.track_count, self._track_offset + WINDOW_WIDTH
        )
        scene_end = min(
            state.scene_count, self._scene_offset + WINDOW_HEIGHT
        )
        return "F1: Session window — tracks %d-%d of %d, scenes %d-%d of %d" % (
            self._track_offset + 1,
            track_end,
            state.track_count,
            self._scene_offset + 1,
            scene_end,
            state.scene_count,
        )

    def _stop_lane_clip(self, lane: int) -> None:
        self._refresh_snapshot()
        state = self._window_state
        if state is None or lane >= len(state.tracks):
            self._show_info(NO_LANE_TRACK_MESSAGE)
            return
        track_state = state.tracks[lane]
        if track_state is None:
            self._show_info(NO_LANE_TRACK_MESSAGE)
            return
        name = track_state.name or "Track %d" % (track_state.track_index + 1)
        if not track_state.active_clip:
            self._show_info("F1: %s — no clip playing" % name)
            return
        stopped = safe_bool(
            self._backend.stop_track_clips, track_state.track_index
        )
        if not stopped:
            self._report_status(STOP_TRACK_FAILED_MESSAGE)
            return
        self.refresh()
        self._show_info("F1: Stopped clips — %s" % name)

    # -- Device layer and bank selection -------------------------------
    def _selected_track_devices(self):
        raw = safe_call(
            lambda: tuple(self._backend.selected_track_devices()),
            default=(),
        )
        try:
            devices = tuple(device for device in raw if device is not None)
        except TypeError:
            devices = ()
        return devices

    @staticmethod
    def _device_name(device) -> str:
        name = safe_call(
            lambda: getattr(device, "name", ""), default=""
        )
        name = "" if name is None else str(name).strip()
        return name or "Device"

    def _selected_device_index(self, devices) -> int:
        selected = safe_call(self._backend.selected_device, default=None)
        target_identity = _device_identity(selected)
        for index, device in enumerate(devices):
            if _device_identity(device) == target_identity:
                return index
        return 0

    def _navigate_device(self, delta: int) -> None:
        devices = self._selected_track_devices()
        if not devices:
            self._show_info(NO_TRACK_DEVICES_MESSAGE)
            return
        index = self._selected_device_index(devices)
        new_index = (index + self._direction(delta)) % len(devices)
        device = devices[new_index]
        selected = safe_bool(
            self._backend.select_selected_track_device, device
        )
        if not selected:
            self._report_status(DEVICE_SELECT_FAILED_MESSAGE)
            return
        self._device_controls.refresh_context(
            TrackMode.NONE, None, selected_device_only=True
        )
        self._display.show(new_index + 1)
        self._show_info(
            "F1: Device %d/%d — %s"
            % (new_index + 1, len(devices), self._device_name(device))
        )
        self._render_feedback()

    def _navigate_parameter_bank(self, delta: int) -> None:
        bank = self._device_controls.navigate_bank(
            TrackMode.NONE,
            None,
            delta,
            self._report_status,
            selected_device_only=True,
        )
        if bank is None:
            return
        self._display.show(bank.number)
        self._show_info(parameter_bank_status_message(bank))

    # -- Mixer layer ----------------------------------------------------
    def _reset_mixer_scaling(self, faders=True, knobs=True) -> None:
        if faders:
            self._fader_positions = [None] * WINDOW_WIDTH
            self._fader_engaged = [False] * WINDOW_WIDTH
        if knobs:
            self._knob_positions = [None] * WINDOW_WIDTH
            self._knob_engaged = [False] * WINDOW_WIDTH

    def _send_count(self) -> int:
        count = safe_call(self._backend.send_count, default=0)
        try:
            return max(0, int(count))
        except (TypeError, ValueError):
            return 0

    def _send_names(self):
        raw = safe_call(self._backend.send_slot_names, default=())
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

    def _cycle_send_slot(self, delta: int) -> None:
        count = self._send_count()
        if count <= 0:
            self._show_info(NO_SENDS_MESSAGE)
            return
        self._ensure_send_index()
        new_index = (self._send_index + self._direction(delta)) % count
        if new_index != self._send_index:
            self._send_index = new_index
            self._reset_mixer_scaling(faders=False, knobs=True)
        names = self._send_names()
        name = names[self._send_index] if self._send_index < len(names) else "Send"
        self._display.show(self._send_index + 1)
        self._show_info(
            "F1: Send slot %d/%d — %s"
            % (self._send_index + 1, count, name)
        )

    def _lane_track_state(self, lane: int):
        state = self._window_state
        if state is None or lane >= len(state.tracks):
            return None
        return state.tracks[lane]

    def _track_label(self, track_state, track_index: int) -> str:
        if track_state is not None and track_state.name:
            return track_state.name
        return "Track %d" % (track_index + 1)

    def _adjust_lane_pan(self, lane: int, delta: int) -> None:
        track_state = self._lane_track_state(lane)
        if track_state is None:
            self._show_info(NO_LANE_TRACK_MESSAGE)
            return
        track_index = track_state.track_index
        current = safe_call(
            self._backend.track_pan_normalized, track_index, default=None
        )
        if current is None:
            self._show_info(NO_LANE_TRACK_MESSAGE)
            return
        current = max(0.0, min(1.0, float(current)))
        target = max(0.0, min(1.0, current + delta / float(MIDI_CC_MAX)))
        written = safe_bool(
            self._backend.set_track_pan_normalized, track_index, target
        )
        if not written:
            self._report_status(PAN_WRITE_FAILED_MESSAGE)
            return
        code = int(round(target * MIDI_CC_MAX))
        self._display.show(code)
        self._show_info(
            "F1: %s Pan — %d"
            % (self._track_label(track_state, track_index), code)
        )

    def _handle_knob(self, index: int, raw_value: int) -> None:
        if not 0 <= index < WINDOW_WIDTH:
            return
        if self._control_layer is ShiftControlLayer.DEVICE:
            feedback = self._device_controls.handle_knob(
                TrackMode.NONE,
                None,
                index,
                raw_value,
                self._report_status,
                selected_device_only=True,
            )
            self._show_device_feedback(feedback)
            return
        self._handle_send_knob(index, raw_value)

    def _handle_fader(self, index: int, raw_value: int) -> None:
        if not 0 <= index < WINDOW_WIDTH:
            return
        if self._control_layer is ShiftControlLayer.DEVICE:
            feedback = self._device_controls.handle_fader(
                TrackMode.NONE,
                None,
                index,
                raw_value,
                self._report_status,
                selected_device_only=True,
            )
            self._show_device_feedback(feedback)
            return
        self._handle_volume_fader(index, raw_value)

    def _show_device_feedback(self, feedback) -> None:
        if feedback is None:
            return
        self._display.show(feedback.display_value)
        self._show_info(
            "F1: %s — %s"
            % (feedback.parameter_name, feedback.value_label)
        )

    @staticmethod
    def _scaled_absolute_target(
        parameter_norm, previous_cc, cc, engaged, max_norm=1.0
    ) -> tuple[float | None, bool]:
        max_norm = max(0.0, min(1.0, float(max_norm)))
        raw_control_norm = cc / float(MIDI_CC_MAX)
        control_norm = min(raw_control_norm, max_norm)
        if engaged:
            return control_norm, True
        if previous_cc is None:
            if abs(control_norm - parameter_norm) <= VALUE_SCALING_LATCH_TOLERANCE:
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
            _value_scaling_norm(
                parameter_norm, previous_norm, delta
            ),
        )
        engaged_now = (
            abs(target_norm - control_norm) <= VALUE_SCALING_LATCH_TOLERANCE
        )
        return target_norm, engaged_now

    def _handle_volume_fader(self, index: int, raw_value: int) -> None:
        try:
            cc = max(0, min(MIDI_CC_MAX, int(raw_value)))
        except (TypeError, ValueError):
            return
        track_state = self._lane_track_state(index)
        if track_state is None:
            return
        track_index = track_state.track_index
        current = safe_call(
            self._backend.track_volume_normalized, track_index, default=None
        )
        if current is None:
            return
        current = max(0.0, min(1.0, float(current)))
        previous_cc = self._fader_positions[index]
        self._fader_positions[index] = cc
        target_norm, engaged_now = self._scaled_absolute_target(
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
        written = safe_bool(
            self._backend.set_track_volume_normalized,
            track_index,
            target_norm,
        )
        if not written:
            self._report_status(MIXER_WRITE_FAILED_MESSAGE)
            return
        code = min(
            TRACK_VOLUME_FADER_MAX_CC,
            int(round(target_norm * MIDI_CC_MAX)),
        )
        self._display.show(code)
        self._show_info(
            "F1: %s Volume — %d"
            % (self._track_label(track_state, track_index), code)
        )

    def _handle_send_knob(self, index: int, raw_value: int) -> None:
        try:
            cc = max(0, min(MIDI_CC_MAX, int(raw_value)))
        except (TypeError, ValueError):
            return
        if self._send_count() <= 0:
            self._show_info(NO_SENDS_MESSAGE)
            return
        self._ensure_send_index()
        track_state = self._lane_track_state(index)
        if track_state is None:
            return
        track_index = track_state.track_index
        send_index = self._send_index
        current = safe_call(
            self._backend.track_send_normalized,
            track_index,
            send_index,
            default=None,
        )
        if current is None:
            return
        current = max(0.0, min(1.0, float(current)))
        previous_cc = self._knob_positions[index]
        self._knob_positions[index] = cc
        target_norm, engaged_now = self._scaled_absolute_target(
            current,
            previous_cc,
            cc,
            self._knob_engaged[index],
        )
        if engaged_now:
            self._knob_engaged[index] = True
        if target_norm is None:
            return
        written = safe_bool(
            self._backend.set_track_send_normalized,
            track_index,
            send_index,
            target_norm,
        )
        if not written:
            self._report_status(MIXER_WRITE_FAILED_MESSAGE)
            return
        names = self._send_names()
        send_name = (
            names[send_index] if send_index < len(names) else "Send"
        )
        code = int(round(target_norm * MIDI_CC_MAX))
        self._display.show(code)
        self._show_info(
            "F1: %s %s — %d"
            % (
                self._track_label(track_state, track_index),
                send_name,
                code,
            )
        )

    def _clear_pressed_state(self) -> None:
        self._pressed_buttons.clear()
        self._browse_used = False
        self._capture_used = False
        self._reverse_used = False
        self._size_used = False
        self._type_press_consumed = False
        self._s_encoder_used.clear()
