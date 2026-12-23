"""Pure-Python F1 Sequencer controller."""

import math
import time
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum

from .backend import (
    BAR_BEATS,
    MAX_SEQUENCE_BEATS,
    MAX_SEQUENCE_STEPS,
    STEP_BEATS,
    STEPS_PER_BAR,
    ClipKind,
    ClipLoopState,
    ClipNote,
    ClipNoteUpdate,
    ClipScaleState,
    RecordQuantization,
    SelectedClipState,
    TrackMode,
)
from .control_map import (
    BUTTON_NAMES,
    PAD_COUNT,
    PAGE_BASIC,
    PAGE_SHIFT,
    flip_pad_rows,
)
from .device_controls import (
    NO_CONTEXT_DEVICE_MESSAGE,
    PARAMETER_WRITE_FAILED_MESSAGE,
    DeviceControls,
    parameter_bank_status_message,
)
from .display import DISPLAY_TRANSIENT_SECONDS, DisplayState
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
from .feedback import LedState, NullSurfaceOutput, PadColour
from .playback import (
    sequence_step_number_at_position,
    step_number_at_position,
)
from .recording import (
    DEFAULT_RECORD_QUANTIZATION,
    RECORD_FAILED_MESSAGE,
    RECORD_QUANTIZATION_CYCLE,
    RECORD_QUANTIZATION_DISPLAY_CODES,
    RECORD_STEPS_MODE_MESSAGE,
    RECORD_UNAVAILABLE_MESSAGE,
    RecordingSession,
)
from .safety import safe_bool, safe_call, safe_float
from .scale import (
    BASE_OCTAVE,
    CHROMATIC_SCALE_INTERVALS,
    CHROMATIC_SCALE_NAME,
    MAX_CHORD_INVERSION,
    MIDI_MAX_NOTE,
    MIDI_MIN_NOTE,
    ChordFormulaFamily,
    ScaleRole,
    build_scale_catalog,
    chord_formula_family,
    chord_formulas_for_family,
    resolve_scale,
)
from .shift_page import ShiftPage
from .step_editing import (
    GATE_SLIDE_VALUE,
    STEP_PARAMETER_CODES,
    HeldStepTarget,
    StepParameter,
    apply_held_step_preset,
    edit_held_step,
    gate_display_label,
    next_step_parameter,
)

PAD_VELOCITY = 100
DEFAULT_DRUM_NOTE = 36  # C1 (Ableton C3 = 60 convention)
DEFAULT_MELODIC_LOWER_SEMITONES = 7  # start at/below a fifth below octave-3 root
STEP_MATCH_TOLERANCE = 1e-3
STEP_AUDITION_DURATION = 0.25
MISSING_BRIDGE_MESSAGE = (
    "F1Main: F1Bridge control surface not found; pad audition will be silent"
)
AUDIO_CLIP_MESSAGE = (
    "F1Main: selected clip is an audio clip; Steps mode edits are disabled"
)
NON_MIDI_CLIP_MESSAGE = (
    "F1Main: selected clip is not a MIDI clip; Steps mode edits are disabled"
)
NO_TARGET_CLIP_MESSAGE = "F1Main: no editable MIDI clip target in Steps mode"
CLIP_CREATE_FAILED_MESSAGE = (
    "F1Main: failed to create a clip in the selected clip slot"
)
STEP_EDIT_FAILED_MESSAGE = "F1Main: failed to edit the selected clip"
TRANSPORT_FAILED_MESSAGE = "F1Main: failed to toggle Song transport"
UNDO_FAILED_MESSAGE = "F1Main: failed to undo the last action"
NO_TRACK_MODE_MESSAGE = (
    "F1Main: selected track has no MIDI instrument (audio or empty track)"
)
EMPTY_DRUM_PAD_MESSAGE = "F1Main: drum pad is empty"
NO_ACTIVE_SELECTION_MESSAGE = "F1Main: no active selection"
TYPE_UNAVAILABLE_MESSAGE = "F1Main: TYPE requires Melodic Select mode"
OVERLAY_ACTIVE_MESSAGE = (
    "F1Main: Scale/Key overlay is active; tap TYPE to exit"
)
ROOT_WRITE_FAILED_MESSAGE = "F1Main: failed to set clip root note"
SCALE_WRITE_FAILED_MESSAGE = "F1Main: failed to set clip scale name"
TYPE_HOLD_SECONDS = 0.5
OVERLAY_ROOT_PAD_COUNT = 12
OVERLAY_BLOCKED_BUTTONS = frozenset(
    ("BROWSE", "SIZE", "S1", "S2", "ENCODER_PUSH")
)
MODIFIER_UNAVAILABLE_MESSAGE = (
    "F1Main: S1/S2 require Melodic Chords Select mode"
)
STEP_PARAMETER_NO_TARGET_MESSAGE = "F1Main: no held step notes to edit"
MULTI_STEP_EDIT_MESSAGE = (
    "F1: Multi-step toggle — release step pads before editing"
)
STALE_INPUT_MESSAGE = "F1Main: released stale input state"
PANIC_MESSAGE = "F1: Panic — released held controls"
INPUT_STALE_TIMEOUT_SECONDS = 8.0

# Display error/health codes reserved for F1Main status errors.
ERROR_CODE_BRIDGE = 90
ERROR_CODE_PARAMETER = 91
ERROR_CODE_NO_TARGET = 92
ERROR_CODE_CLIP_EDIT = 93
ERROR_CODE_RECORD = 94
ERROR_CODE_ACTION = 95
ERROR_CODE_STALE_INPUT = 96
ERROR_CODE_OTHER = 99
OCTAVE_UNAVAILABLE_MESSAGE = "F1Main: octave requires Melodic Select mode"
LOOP_WRITE_FAILED_MESSAGE = "F1Main: failed to set clip loop length"
COPY_NOTHING_MESSAGE = "F1: Nothing to copy — no extended pages"
COPY_EMPTY_SOURCE_MESSAGE = (
    "F1: Nothing to copy — source pages are empty"
)
COPY_FAILED_MESSAGE = "F1Main: failed to copy step pages"
COPY_RECORDING_MESSAGE = (
    "F1Main: cannot copy pages while the selected clip slot is recording"
)
ROOT_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
INVERSION_NAMES = ("root position", "first inversion", "second inversion")
STEPS_PER_PAGE = 16
STEP_PAGE_COUNT = 4
PAGE_BEATS = STEPS_PER_PAGE * STEP_BEATS
STEPS_S_BUTTONS = ("S1", "S2", "S3", "S4")
STEP_PARAMETER_LABELS = {
    StepParameter.VELOCITY: "Velocity",
    StepParameter.GATE: "Gate/Length",
    StepParameter.PITCH: "Pitch",
    StepParameter.RATCHET: "Ratchet",
    StepParameter.NUDGE: "Nudge",
}


_SCALE_ROLE_COLOURS = {
    ScaleRole.ROOT: (PadColour.DIM_WARM_YELLOW, PadColour.BRIGHT_WARM_YELLOW),
    ScaleRole.THIRD: (PadColour.DIM_CYAN, PadColour.CYAN),
    ScaleRole.FIFTH: (PadColour.DIM_FUCHSIA, PadColour.BRIGHT_FUCHSIA),
    ScaleRole.SEVENTH: (PadColour.DIM_VIOLET, PadColour.BRIGHT_VIOLET),
}


def _scale_role_colour(role, present: bool):
    colours = _SCALE_ROLE_COLOURS.get(role)
    if colours is None:
        return None
    return colours[1] if present else colours[0]


def _default_step_parameter_for_mode(track_mode: TrackMode) -> StepParameter:
    if track_mode is TrackMode.MELODIC:
        return StepParameter.PITCH
    return StepParameter.VELOCITY


def _live_object_identity(obj):
    if obj is None:
        return None
    ptr = getattr(obj, "_live_ptr", None)
    if ptr is not None:
        try:
            return ("ptr", int(ptr))
        except (TypeError, ValueError):
            pass
    return ("obj", id(obj))


def _clip_kind_status(kind: ClipKind) -> str | None:
    if kind is ClipKind.AUDIO:
        return AUDIO_CLIP_MESSAGE
    if kind is ClipKind.UNSUPPORTED:
        return NON_MIDI_CLIP_MESSAGE
    return None


@dataclass
class _HeldStepBatchItem:
    pad_index: int
    original: HeldStepTarget
    draft: HeldStepTarget
    new_event: bool
    was_empty_clip: bool
    clip_key: object
    clear_on_release: bool


@dataclass(frozen=True)
class ActiveSelection:
    notes: tuple[int, ...]
    pad_index: int
    display_code: int | None
    drum_note: int | None = None


class PadMode(Enum):
    SELECT = "select"
    STEPS = "steps"


class MelodicPickerMode(Enum):
    NOTES = "notes"
    CHORDS = "chords"


class OverlayMode(Enum):
    NONE = "none"
    SCALE_KEY = "scale_key"


class SequencerController:
    def __init__(
        self,
        backend,
        bridge=None,
        surface=None,
        log_message=None,
        clock=None,
        session_highlight=None,
    ):
        self._backend = backend
        self._bridge = bridge
        self._surface = surface if surface is not None else NullSurfaceOutput()
        self._log_message = log_message if log_message is not None else (lambda message: None)
        clock = clock if clock is not None else time.monotonic
        self._clock = clock
        self._active_page = PAGE_BASIC
        self._display = DisplayState(self._surface, clock)
        self._shift_display = DisplayState(
            self._surface, clock, page=PAGE_SHIFT
        )
        self._recording_session = RecordingSession(
            backend, log_message=self._log_message
        )
        self._device_controls = DeviceControls(backend)
        self._track_mode = TrackMode.NONE
        self._pad_mode = PadMode.SELECT
        self._picker_mode = MelodicPickerMode.NOTES
        self._overlay_mode = OverlayMode.NONE
        self._type_pressed_at = None
        self._type_hold_triggered = False
        self._chord_formula_indices = {
            ChordFormulaFamily.SCALE_BOUND: 0,
            ChordFormulaFamily.CHROMATIC: 0,
        }
        self._chord_inversion = 0
        self._drum_pad_by_note = {}
        self._drum_window_start = DEFAULT_DRUM_NOTE
        self._clip_notes_full = ()
        self._clip_pitches = frozenset()
        self._scale = None
        self._scale_name = ""
        self._scale_catalog = None
        self._working_root = 0
        self._working_scale_name = ""
        self._working_intervals = ()
        self._working_initialized = False
        self._local_chromatic = False
        self._local_baseline = None
        self._local_clip_identity = None
        self._overlay_bank_index = None
        self._melodic_window_start = 0
        self._melodic_min_degree = 0
        self._melodic_max_degree = 0
        self._active_selection = None
        self._clip_state = SelectedClipState(ClipKind.NONE)
        self._transport_step = None
        self._playhead_step = None
        self._sequence_steps = STEPS_PER_BAR
        self._working_loop_steps = STEPS_PER_BAR
        self._working_loop_initialized = False
        self._step_page = 0
        self._auto_follow = False
        self._auto_follow_playing_page = None
        self._s_pressed = set()
        self._s_suppressed = set()
        self._drum_page_modifiers_pressed = set()
        self._drum_page_modifiers_used = set()
        self._drum_page_display_override = None
        self._s_chord_consumed = False
        self._observed_loop_state = None
        self._status_message = None
        self._pad_colours = [PadColour.OFF] * PAD_COUNT
        self._button_leds = {name: LedState.OFF for name in BUTTON_NAMES}
        self._held_pads = {}
        self._held_step_index = None
        self._held_step_target = None
        self._held_step_original_target = None
        self._held_step_new_event = False
        self._held_step_was_empty_clip = False
        self._held_step_clip_key = None
        self._held_step_clear_on_release = False
        self._held_step_interacted = False
        self._held_step_indices = set()
        self._held_step_batch = []
        self._held_step_batch_mode = False
        self._capture_pressed = False
        self._capture_bank_used = False
        self._armed_step_parameter = StepParameter.VELOCITY
        self._refresh_track = None
        self._refresh_slot = None
        self._refresh_track_identity = None
        self._refresh_slot_identity = None
        self._refresh_clip_kind = None
        self._scale_signature = None
        self._observed_scale_state = None
        self._known_clip_pages = {}
        self._pending_copy_baselines = {}
        self._last_copy_undo = None
        self._info_message = None
        self._suppress_pending_loop_inheritance = False
        self._last_input_time = self._now()
        self._handling_event = False
        self._in_refresh_state = False
        self._refresh_pending = False
        self._input_started = False
        self._shift_page = ShiftPage(
            backend=self._backend,
            device_controls=self._device_controls,
            surface=self._surface,
            display=self._shift_display,
            show_info=self._show_info,
            report_status=self._report_status,
            toggle_transport=self._toggle_transport,
            cycle_quantization=self._cycle_record_quantization,
            toggle_recording=self._toggle_shift_recording,
            on_track_context_changed=self._on_shift_track_context_changed,
            create_session_clip=self._on_shift_create_session_clip,
            panic=self.panic_release_inputs,
            session_highlight=session_highlight,
            clock=self._clock,
        )
        self._refresh_state()
        # The template starts on the page carrying the Shift CC map (Session
        # controls). Render the session window/highlight proactively so it is
        # visible on project load before any control event arrives.
        self._shift_page.activate()
        if self._bridge is None:
            self._report_missing_bridge(log=True)

    @property
    def track_mode(self) -> TrackMode:
        return self._track_mode

    @property
    def pad_mode(self) -> PadMode:
        return self._pad_mode

    @property
    def active_page(self) -> str:
        return self._active_page

    @property
    def shift_page(self):
        return self._shift_page

    @property
    def shift_pad_layer(self):
        return self._shift_page.pad_layer

    @property
    def shift_control_layer(self):
        return self._shift_page.control_layer

    @property
    def shift_track_offset(self) -> int:
        return self._shift_page.track_offset

    @property
    def shift_scene_offset(self) -> int:
        return self._shift_page.scene_offset

    @property
    def shift_display_value(self):
        return self._shift_page.display_value

    def shift_pad_colour(self, index: int):
        return self._shift_page.pad_colour(index)

    def shift_button_led(self, name: str):
        return self._shift_page.button_led(name)

    @property
    def recording(self) -> bool:
        return self._recording_session.recording

    @property
    def record_quantization(self) -> RecordQuantization:
        return self._recording_session.quantization

    @property
    def picker_mode(self) -> MelodicPickerMode:
        return self._picker_mode

    @property
    def overlay_mode(self) -> OverlayMode:
        return self._overlay_mode

    @property
    def _overlay_active(self) -> bool:
        return self._overlay_mode is OverlayMode.SCALE_KEY

    @property
    def active_selection(self):
        return self._active_selection

    @property
    def scale_name(self) -> str:
        return self._scale_name

    @property
    def scale_root_note(self):
        return None if self._scale is None else self._scale.root_note

    @property
    def working_scale_name(self) -> str:
        return self._working_scale_name

    @property
    def scale_intervals(self):
        return None if self._scale is None else self._scale.intervals

    @property
    def sequence_steps(self) -> int:
        return self._sequence_steps

    @property
    def sequence_beats(self) -> float:
        return self._sequence_steps * STEP_BEATS

    @property
    def step_page(self) -> int:
        return self._step_page + 1

    @property
    def auto_follow(self) -> bool:
        return self._auto_follow

    @property
    def clip_kind(self) -> ClipKind:
        return self._clip_state.kind

    @property
    def bridge_available(self) -> bool:
        bridge = self._bridge
        if bridge is None:
            return False
        available = getattr(bridge, "is_available", True)
        if callable(available):
            available = safe_call(available, default=True)
        return bool(available)

    @property
    def display_value(self):
        return self._display.value

    @property
    def status_message(self):
        return self._status_message

    @property
    def info_message(self):
        return self._info_message

    @property
    def held_step_index(self):
        return self._held_step_index

    @property
    def armed_step_parameter(self):
        return self._armed_step_parameter

    @property
    def held_step_notes(self):
        """Current in-memory draft notes while a step pad is held."""
        target = self._held_step_target
        return () if target is None else tuple(target.notes)

    @property
    def playhead_step(self):
        """1-based current step while the selected clip plays, else None."""
        return self._playhead_step

    def pad_colour(self, index: int) -> PadColour:
        if self._pad_mode is PadMode.STEPS:
            index = flip_pad_rows(index)
        return self._pad_colours[index]

    def button_led(self, button_name: str) -> LedState:
        return self._button_leds[button_name]

    def set_bridge(self, bridge) -> None:
        self._bridge = bridge
        if bridge is None:
            self._report_missing_bridge(log=True)

    def _has_pressed_input_state(self) -> bool:
        return bool(
            self._held_pads
            or self._held_step_index is not None
            or self._capture_pressed
            or self._type_pressed_at is not None
            or self._s_pressed
            or self._drum_page_modifiers_pressed
            or self._shift_page.has_pressed_controls
        )

    def _release_held_inputs(
        self, message: str | None = None, render: bool = True
    ) -> None:
        held = self._held_pads
        self._held_pads = {}
        self._reset_held_step_state()
        self._s_pressed.clear()
        self._s_suppressed.clear()
        self._drum_page_modifiers_pressed.clear()
        self._drum_page_modifiers_used.clear()
        self._drum_page_display_override = None
        self._s_chord_consumed = False
        self._capture_pressed = False
        self._capture_bank_used = False
        self._type_pressed_at = None
        self._type_hold_triggered = False
        if getattr(self, "_shift_page", None) is not None:
            self._shift_page.clear_pressed_state()
        if self.bridge_available:
            for notes in held.values():
                for note in notes:
                    self._bridge.send_note_off(note, channel=0)
            release_all_notes = getattr(
                self._bridge, "release_all_notes", None
            )
            if callable(release_all_notes):
                safe_call(release_all_notes)
        self._last_input_time = self._now()
        if render and self._active_page == PAGE_BASIC:
            self._render_pads()
            self._render_button_leds()
            self._refresh_display()
        if message is not None:
            self._report_status(message)

    def release_all(self) -> None:
        self._release_held_inputs(render=False)
        if getattr(self, "_shift_page", None) is not None:
            self._shift_page.release_all()

    def panic_release_inputs(self) -> None:
        """Release all held inputs/notes immediately (live-show panic)."""
        self._release_held_inputs(PANIC_MESSAGE)

    def _check_input_watchdog(self) -> None:
        if not self._has_pressed_input_state():
            return
        if self._now() - self._last_input_time < INPUT_STALE_TIMEOUT_SECONDS:
            return
        self._release_held_inputs(STALE_INPUT_MESSAGE)

    def _process_pending_refresh(self) -> None:
        if self._handling_event or self._in_refresh_state:
            return
        while self._refresh_pending:
            self._refresh_pending = False
            self._refresh_state()

    def handle(self, event) -> None:
        if isinstance(event, Refresh):
            if self._handling_event or self._in_refresh_state:
                self._refresh_pending = True
                return
            self._refresh_state()
            return
        self._last_input_time = self._now()
        self._input_started = True
        self._handling_event = True
        try:
            self._handle_input_event(event)
        finally:
            self._handling_event = False
            self._process_pending_refresh()

    def _handle_input_event(self, event) -> None:
        page = getattr(event, "page", PAGE_BASIC)
        if page == PAGE_SHIFT:
            self._activate_page(PAGE_SHIFT)
            self._shift_page.handle(event)
            return
        preview_showing = (
            self._active_page == PAGE_BASIC and self._shift_page.active
        )
        if preview_showing:
            # First explicit Basic-page event while the startup Shift preview
            # is still showing: stop Shift feedback rendering and refresh
            # Basic. Keep Live's session highlight visible (a physical page
            # switch sends no MIDI event, so hiding it here would leave it
            # missing until the next session-page action).
            self._shift_page.deactivate()
            self._force_render_basic_feedback()
        self._activate_page(PAGE_BASIC)
        if isinstance(event, PadPress):
            self._dispatch_pad_press(event.index)
        elif isinstance(event, PadRelease):
            self._dispatch_pad_release(event.index)
        elif isinstance(event, ButtonPress):
            self._dispatch_button_press(event.name)
        elif isinstance(event, ButtonRelease):
            self._dispatch_button_release(event.name)
        elif isinstance(event, EncoderDelta):
            self._dispatch_encoder_turn(event.delta)
        elif isinstance(event, KnobValue):
            self._on_knob_value(event.index, event.value)
        elif isinstance(event, FaderValue):
            self._on_fader_value(event.index, event.value)

    def _activate_page(self, page: str) -> None:
        if page == self._active_page:
            return
        if page == PAGE_SHIFT:
            self._active_page = PAGE_SHIFT
            self._refresh_state()
            self._shift_page.activate()
            return
        self._shift_page.deactivate()
        self._active_page = PAGE_BASIC
        self._force_render_basic_feedback()

    def _force_render_basic_feedback(self) -> None:
        self._render_pads(force=True)
        self._render_button_leds()
        self._display.force_refresh()

    def _on_shift_track_context_changed(self) -> None:
        self._refresh_state()
        if self._active_page == PAGE_SHIFT:
            # Keep the hidden Basic step/select page LEDs pre-rendered after
            # session-side context changes (track select, clip launch target).
            # Basic CCs are disjoint from the shift map, so the visible
            # session page is unaffected; switching pages then shows the
            # already-updated grid without needing an extra control event.
            self._render_pads(force=True, include_hidden_page=True)
            self._render_button_leds(include_hidden_page=True)

    def _on_shift_create_session_clip(
        self, track_index: int, scene_index: int
    ) -> bool:
        """Create an empty 1-bar session clip and make it the target.

        The explicit 1-bar creation must not inherit the previously selected
        clip's working loop length during the context refresh.
        """
        self._suppress_pending_loop_inheritance = True
        try:
            created = safe_bool(
                self._backend.create_session_clip,
                track_index,
                scene_index,
            )
            if not created:
                return False
            focused = safe_bool(
                self._backend.focus_session_clip,
                track_index,
                scene_index,
            )
            if focused:
                self._refresh_state()
                if self._active_page == PAGE_SHIFT:
                    self._render_pads(
                        force=True, include_hidden_page=True
                    )
                    self._render_button_leds(include_hidden_page=True)
            return True
        finally:
            self._suppress_pending_loop_inheritance = False

    def _toggle_shift_recording(self) -> None:
        if self._recording_session.recording:
            self._stop_recording()
        else:
            self._begin_recording()

    def tick(self) -> None:
        """Refresh playback feedback and display expiry without resetting selection."""
        self._check_input_watchdog()
        self._sync_display_hold()
        self._update_type_hold()
        observed_mode = safe_call(self._backend.selected_track_mode)
        if (
            isinstance(observed_mode, TrackMode)
            and observed_mode is not self._track_mode
        ):
            self._refresh_state()
            return
        if (
            self._track_mode is TrackMode.MELODIC
            and self._scale_signature is not None
            and self._observed_scale_token() != self._observed_scale_state
        ):
            self._refresh_state()
            return
        if (
            self._track_mode is not TrackMode.NONE
            and self._observed_loop_token() != self._observed_loop_state
        ):
            self._refresh_state()
            return
        previous_playhead = self._playhead_step
        previous_page = self._step_page
        self._refresh_playback_state()
        if self._active_page == PAGE_BASIC:
            self._refresh_sync_led()
            page_changed = self._step_page != previous_page
            if self._pad_mode is PadMode.STEPS and (
                self._playhead_step != previous_playhead or page_changed
            ):
                self._render_pads()
                self._render_button_leds()
            self._refresh_display()
            if self._shift_page.active:
                self._shift_page.tick()
            else:
                self._shift_page.tick_hidden()
        else:
            if self._pad_mode is PadMode.STEPS and (
                self._playhead_step != previous_playhead
                or self._step_page != previous_page
            ):
                # Session page is active, but the physical step page may be
                # the one the user is viewing (physical page switches send no
                # MIDI, so active_page has not switched yet). Keep the hidden
                # Basic step grid/playhead pre-rendered on disjoint Basic CCs.
                self._render_pads(include_hidden_page=True)
                self._render_button_leds(include_hidden_page=True)
            self._shift_page.tick()

    def _current_track_mode(self) -> TrackMode:
        mode = safe_call(self._backend.selected_track_mode)
        return mode if isinstance(mode, TrackMode) else self._track_mode

    def _refresh_state(self) -> None:
        if self._in_refresh_state:
            self._refresh_pending = True
            return
        self._in_refresh_state = True
        try:
            self._refresh_state_body()
        finally:
            self._in_refresh_state = False
            if not self._handling_event:
                self._process_pending_refresh()

    def _refresh_state_body(self) -> None:
        current_track = safe_call(self._backend.selected_track)
        current_slot = safe_call(self._backend.selected_clip_slot)
        current_track_identity = _live_object_identity(current_track)
        current_slot_identity = _live_object_identity(current_slot)
        track_changed = (
            current_track_identity != self._refresh_track_identity
        )
        slot_changed = current_slot_identity != self._refresh_slot_identity
        selection_changed = track_changed or slot_changed
        previous_clip_kind = self._refresh_clip_kind
        mode_before = self._track_mode
        self._handle_record_context_change()
        self._reset_held_step_state()
        self._track_mode = self._current_track_mode()
        mode_changed = self._track_mode is not mode_before
        if (
            self._overlay_active
            and self._track_mode is not TrackMode.MELODIC
        ):
            self._overlay_mode = OverlayMode.NONE
        if mode_changed:
            self._armed_step_parameter = _default_step_parameter_for_mode(
                self._track_mode
            )
        if self._track_mode is TrackMode.DRUM:
            pads = safe_call(
                lambda: tuple(self._backend.all_drum_pads()), default=()
            )
            self._drum_pad_by_note = {pad.note: pad for pad in pads}
        else:
            self._drum_pad_by_note = {}
        self._refresh_clip_state()
        scale_changed = False
        if self._track_mode is TrackMode.MELODIC:
            scale_changed = self._refresh_scale(
                track_changed or mode_changed,
                previous_clip_kind,
                selection_changed,
            )
        else:
            self._scale = None
            self._scale_name = ""
            self._scale_catalog = None
            self._observed_scale_state = None
            self._overlay_bank_index = None
            self._scale_signature = None
            self._melodic_window_start = 0
            self._melodic_min_degree = 0
            self._melodic_max_degree = 0
        self._refresh_loop_state(previous_clip_kind, selection_changed)
        if track_changed or mode_changed or slot_changed:
            self._s_pressed.clear()
            self._s_suppressed.clear()
            self._drum_page_modifiers_pressed.clear()
            self._drum_page_modifiers_used.clear()
            self._s_chord_consumed = False
        if self._recording_session.recording and (
            self._track_mode is TrackMode.NONE
            or self._clip_state.kind not in (ClipKind.EMPTY, ClipKind.MIDI)
        ):
            self._stop_recording()
        reset_selection = track_changed or mode_changed or scale_changed
        if reset_selection:
            if self._track_mode is TrackMode.DRUM:
                self._drum_window_start = DEFAULT_DRUM_NOTE
            elif self._track_mode is TrackMode.MELODIC:
                self._melodic_window_start = (
                    self._default_melodic_window_start()
                )
            self._active_selection = self._default_selection(self._track_mode)
        else:
            self._active_selection = self._preserved_selection()
        if track_changed or mode_changed:
            self._clear_transient_state()
        self._refresh_clip_kind = self._clip_state.kind
        self._refresh_track = current_track
        self._refresh_slot = current_slot
        self._refresh_track_identity = current_track_identity
        self._refresh_slot_identity = current_slot_identity
        self._refresh_context()
        self._refresh_playback_state()
        if self._active_page == PAGE_BASIC:
            self._render_pads()
            self._render_button_leds()
            self._refresh_display()
            if self._shift_page.active:
                self._shift_page.refresh()
            else:
                self._shift_page.refresh_session_highlight()
        else:
            self._shift_page.refresh()
        self._report_refresh_errors()
        if self._active_page == PAGE_BASIC:
            if (
                selection_changed
                and self._refresh_track is not None
                and self._track_mode is TrackMode.MELODIC
                and self._scale is not None
                and not self._overlay_active
                and self._track_mode is not TrackMode.NONE
                and not (
                    self._pad_mode is PadMode.STEPS
                    and _clip_kind_status(self._clip_state.kind) is not None
                )
            ):
                source = (
                    "Clip"
                    if self._clip_state.kind is ClipKind.MIDI
                    else "Pending"
                )
                self._show_info(
                    "F1: %s scale — %s" % (source, self._scale_summary())
                )
            if selection_changed and self._pad_mode is PadMode.STEPS:
                hint = self._pending_copy_hint()
                if hint is not None:
                    self._show_info(
                        "F1: Pending page copy — %s" % hint
                    )

    def _observed_song_scale(self):
        root_raw = safe_call(self._backend.song_root_note, default=0)
        try:
            root_note = int(root_raw) % 12
        except (TypeError, ValueError):
            root_note = 0
        name_raw = safe_call(self._backend.song_scale_name, default="")
        scale_name = ""
        if isinstance(name_raw, str):
            scale_name = name_raw.strip()
        if not scale_name:
            scale_name = "Major"
        intervals_raw = safe_call(
            lambda: tuple(self._backend.song_scale_intervals()), default=()
        )
        try:
            intervals = tuple(int(value) for value in intervals_raw)
        except (TypeError, ValueError):
            intervals = ()
        return (root_note, scale_name, intervals)

    def _seed_working_scale(self):
        root_note, scale_name, intervals = self._observed_song_scale()
        self._working_root = root_note
        self._working_scale_name = scale_name
        self._working_intervals = intervals
        self._working_initialized = True

    def _observed_clip_scale_state(self):
        state = safe_call(
            self._backend.selected_clip_scale_state, default=None
        )
        return state if isinstance(state, ClipScaleState) else None

    def _clip_scale_values(self, state):
        root_raw = state.root_note
        root_note = None
        if (
            not isinstance(root_raw, bool)
            and isinstance(root_raw, int)
            and 0 <= root_raw <= 11
        ):
            root_note = root_raw
        name_raw = state.scale_name
        scale_name = name_raw.strip() if isinstance(name_raw, str) else ""
        try:
            intervals = tuple(int(value) for value in state.intervals)
        except (TypeError, ValueError):
            intervals = ()
        return (root_note, scale_name, intervals)

    def _observed_scale_token(self):
        if self._track_mode is not TrackMode.MELODIC:
            return None
        clip_state = self._observed_clip_scale_state()
        if clip_state is not None:
            return (
                "clip",
                clip_state.identity,
                self._clip_scale_values(clip_state),
                self._local_chromatic,
                self._local_baseline,
            )
        return (
            "pending",
            self._working_root,
            self._working_scale_name,
            self._working_intervals,
            self._local_chromatic,
        )

    def _should_inherit_working_scale(
        self,
        raw_root,
        raw_name,
        raw_intervals,
        previous_clip_kind,
        selection_changed,
    ):
        if not self._working_initialized:
            return False
        if self._clip_state.kind is not ClipKind.MIDI:
            return False
        if self._clip_notes_full or self._clip_state.notes:
            return False
        if raw_root is None:
            return False
        if not selection_changed:
            return previous_clip_kind is not ClipKind.MIDI
        song_root, song_name, song_intervals = self._observed_song_scale()
        if raw_root != song_root:
            return False
        if raw_name.casefold() != song_name.casefold():
            return False
        return tuple(raw_intervals) == tuple(song_intervals)

    def _apply_working_scale_to_selected_clip(self):
        if not self._suppress_pending_loop_inheritance:
            self._apply_working_loop_length_to_selected_clip()
        if not self._working_initialized:
            return
        root_name = ROOT_NAMES[self._working_root % 12]
        if (
            self._working_scale_name.casefold()
            == CHROMATIC_SCALE_NAME.casefold()
            or self._local_chromatic
        ):
            self._local_chromatic = True
            if not safe_bool(
                self._backend.set_selected_clip_root_note,
                self._working_root,
            ):
                self._report_status(ROOT_WRITE_FAILED_MESSAGE)
                return
            clip_scale = self._observed_clip_scale_state()
            if clip_scale is not None:
                _, raw_name, raw_intervals = self._clip_scale_values(
                    clip_scale
                )
                self._local_baseline = (raw_name, raw_intervals)
                self._local_clip_identity = clip_scale.identity
            else:
                self._local_baseline = None
                self._local_clip_identity = None
            self._show_info(
                "F1: New clip uses local Chromatic — root %s" % root_name
            )
            return
        root_ok = safe_bool(
            self._backend.set_selected_clip_root_note, self._working_root
        )
        if not root_ok:
            self._report_status(ROOT_WRITE_FAILED_MESSAGE)
            return
        scale_ok = safe_bool(
            self._backend.set_selected_clip_scale_name,
            self._working_scale_name,
        )
        if not scale_ok:
            self._report_status(SCALE_WRITE_FAILED_MESSAGE)
            return
        self._local_chromatic = False
        self._local_baseline = None
        self._show_info(
            "F1: New clip inherited %s %s"
            % (root_name, self._working_scale_name)
        )

    def _refresh_scale(
        self,
        reset_window: bool,
        previous_clip_kind=None,
        selection_changed=False,
    ) -> bool:
        clip_state = self._observed_clip_scale_state()
        has_clip_scale = (
            self._clip_state.kind is ClipKind.MIDI and clip_state is not None
        )
        if has_clip_scale:
            raw_root, raw_name, raw_intervals = self._clip_scale_values(
                clip_state
            )
            raw_baseline = (raw_name, raw_intervals)
            clip_identity = clip_state.identity
            if self._local_chromatic:
                if self._local_baseline is None:
                    if self._clip_notes_full or self._clip_state.notes:
                        self._local_chromatic = False
                        self._local_clip_identity = None
                    else:
                        self._local_baseline = raw_baseline
                        self._local_clip_identity = clip_identity
                elif (
                    (
                        clip_identity is not None
                        and self._local_clip_identity is not None
                        and clip_identity != self._local_clip_identity
                    )
                    or raw_name.casefold()
                    != self._local_baseline[0].casefold()
                ):
                    self._local_chromatic = False
                    self._local_baseline = None
                    self._local_clip_identity = None
            if (
                not self._local_chromatic
                and self._should_inherit_working_scale(
                    raw_root,
                    raw_name,
                    raw_intervals,
                    previous_clip_kind,
                    selection_changed,
                )
            ):
                self._apply_working_scale_to_selected_clip()
                clip_state = self._observed_clip_scale_state()
                if clip_state is not None:
                    raw_root, raw_name, raw_intervals = (
                        self._clip_scale_values(clip_state)
                    )
            if not self._working_initialized:
                self._seed_working_scale()
            if self._local_chromatic:
                root_note = (
                    raw_root if raw_root is not None else self._working_root
                )
                effective_root = root_note
                effective_name = CHROMATIC_SCALE_NAME
                effective_intervals = CHROMATIC_SCALE_INTERVALS
                if self._local_baseline is None:
                    self._local_baseline = (raw_name, raw_intervals)
                if self._local_clip_identity is None:
                    self._local_clip_identity = clip_identity
                self._working_root = root_note
                self._working_scale_name = effective_name
                self._working_intervals = effective_intervals
            else:
                if raw_root is None:
                    root_note = self._working_root
                else:
                    root_note = raw_root
                if raw_name:
                    scale_name = raw_name
                else:
                    scale_name = self._working_scale_name
                intervals = raw_intervals or self._working_intervals
                effective_root = root_note
                effective_name = scale_name
                effective_intervals = intervals
                self._working_root = root_note
                self._working_scale_name = scale_name
                self._working_intervals = intervals
            self._working_initialized = True
        else:
            if self._local_chromatic and self._local_baseline is not None:
                self._local_baseline = None
                self._local_clip_identity = None
                if (
                    self._working_scale_name.casefold()
                    != CHROMATIC_SCALE_NAME.casefold()
                ):
                    self._local_chromatic = False
            if not self._working_initialized:
                self._seed_working_scale()
            if (
                self._local_chromatic
                or self._working_scale_name.casefold()
                == CHROMATIC_SCALE_NAME.casefold()
            ):
                self._local_chromatic = True
                self._local_baseline = None
                self._local_clip_identity = None
                effective_root = self._working_root
                effective_name = CHROMATIC_SCALE_NAME
                effective_intervals = CHROMATIC_SCALE_INTERVALS
                self._working_scale_name = CHROMATIC_SCALE_NAME
                self._working_intervals = CHROMATIC_SCALE_INTERVALS
            else:
                effective_root = self._working_root
                effective_name = self._working_scale_name
                effective_intervals = self._working_intervals
                self._working_intervals = effective_intervals
        raw_catalog = safe_call(
            lambda: tuple(self._backend.scale_catalog() or ()), default=()
        )
        if not isinstance(raw_catalog, tuple):
            raw_catalog = ()
        self._scale_catalog = build_scale_catalog(
            raw_catalog,
            active_name=effective_name,
            active_intervals=effective_intervals,
        )
        self._scale_name = effective_name
        if self._overlay_active:
            self._sync_overlay_bank()
        signature = (effective_root, effective_name, effective_intervals)
        changed = signature != self._scale_signature or self._scale is None
        self._scale_signature = signature
        self._observed_scale_state = self._observed_scale_token()
        self._scale = resolve_scale(effective_root, effective_intervals)
        self._melodic_min_degree, self._melodic_max_degree = (
            self._scale.degree_bounds()
        )
        return changed or reset_window

    def _steps_from_beats(self, beats) -> int:
        try:
            value = float(beats)
        except (TypeError, ValueError):
            value = BAR_BEATS
        if not math.isfinite(value) or value <= 0.0:
            value = BAR_BEATS
        steps = int(round(value / STEP_BEATS))
        return max(1, min(MAX_SEQUENCE_STEPS, steps))

    def _observed_clip_loop_state(self):
        state = safe_call(
            self._backend.selected_clip_loop_state, default=None
        )
        return state if isinstance(state, ClipLoopState) else None

    def _observed_loop_token(self):
        clip_loop = self._observed_clip_loop_state()
        if clip_loop is not None:
            return (
                "clip",
                round(float(clip_loop.length_beats), 4),
                bool(clip_loop.looping),
                round(float(clip_loop.loop_start), 4),
                round(float(clip_loop.loop_end), 4),
            )
        return ("pending", int(self._working_loop_steps))

    def _should_inherit_working_loop(
        self, clip_loop, previous_clip_kind, selection_changed
    ):
        if not self._working_loop_initialized:
            return False
        if self._clip_state.kind is not ClipKind.MIDI:
            return False
        if self._clip_notes_full or self._clip_state.notes:
            return False
        current_steps = self._steps_from_beats(clip_loop.length_beats)
        if not selection_changed:
            return previous_clip_kind is not ClipKind.MIDI
        return current_steps == STEPS_PER_BAR

    def _apply_working_loop_length_to_selected_clip(self) -> bool:
        if not self._working_loop_initialized:
            self._working_loop_steps = STEPS_PER_BAR
            self._working_loop_initialized = True
        target = self._working_loop_steps * STEP_BEATS
        if safe_bool(self._backend.set_selected_clip_loop_length, target):
            return True
        self._report_status(LOOP_WRITE_FAILED_MESSAGE)
        return False

    def _refresh_loop_state(
        self, previous_clip_kind=None, selection_changed=False
    ) -> None:
        suppress_inherit = self._suppress_pending_loop_inheritance
        self._suppress_pending_loop_inheritance = False
        clip_loop = self._observed_clip_loop_state()
        if self._clip_state.kind is ClipKind.MIDI and clip_loop is not None:
            current_steps = self._steps_from_beats(clip_loop.length_beats)
            if not self._working_loop_initialized:
                self._working_loop_steps = current_steps
                self._working_loop_initialized = True
            if (
                not suppress_inherit
                and self._should_inherit_working_loop(
                    clip_loop, previous_clip_kind, selection_changed
                )
            ):
                self._apply_working_loop_length_to_selected_clip()
                updated_loop = self._observed_clip_loop_state()
                if updated_loop is not None:
                    current_steps = self._steps_from_beats(
                        updated_loop.length_beats
                    )
            self._working_loop_steps = current_steps
            self._working_loop_initialized = True
            self._sequence_steps = current_steps
        else:
            if not self._working_loop_initialized:
                self._working_loop_steps = STEPS_PER_BAR
                self._working_loop_initialized = True
            self._sequence_steps = self._working_loop_steps
        self._sequence_steps = max(
            1, min(MAX_SEQUENCE_STEPS, int(self._sequence_steps))
        )
        self._observed_loop_state = self._observed_loop_token()
        self._sync_copy_extension_state()

    def _pages_from_steps(self, steps) -> int:
        try:
            value = int(round(float(steps) / STEPS_PER_PAGE))
        except (TypeError, ValueError):
            value = 1
        return max(1, min(STEP_PAGE_COUNT, value))

    def _clip_copy_key(self):
        identity = getattr(self._clip_state, "identity", None)
        if identity is not None:
            return ("clip", identity)
        slot = safe_call(self._backend.selected_clip_slot, default=None)
        slot_identity = _live_object_identity(slot)
        if slot_identity is not None:
            return ("slot", slot_identity)
        return None

    def _sync_copy_extension_state(self) -> None:
        if self._clip_state.kind is not ClipKind.MIDI:
            return
        key = self._clip_copy_key()
        if key is None:
            return
        pages = self._pages_from_steps(self._sequence_steps)
        previous = self._known_clip_pages.get(key)
        if previous is None:
            self._known_clip_pages[key] = pages
            return
        if pages > previous:
            if key not in self._pending_copy_baselines:
                self._pending_copy_baselines[key] = previous
        elif pages < previous:
            baseline = self._pending_copy_baselines.get(key)
            if baseline is not None and pages <= baseline:
                self._pending_copy_baselines.pop(key, None)
        self._known_clip_pages[key] = pages

    @staticmethod
    def _clip_notes_signature(notes):
        return tuple(
            sorted(
                (
                    int(note.pitch),
                    round(float(note.start_time), 6),
                    round(float(note.duration), 6),
                    int(note.velocity),
                    round(float(note.probability), 6),
                )
                for note in notes
            )
        )

    def _pending_copy_hint(self) -> str | None:
        if self._clip_state.kind is not ClipKind.MIDI:
            return None
        key = self._clip_copy_key()
        if key is None:
            return None
        baseline = self._pending_copy_baselines.get(key)
        current_pages = self._pages_from_steps(self._sequence_steps)
        if baseline is None or current_pages <= baseline:
            return None
        source_label = "P1" if baseline == 1 else "P1-P%d" % baseline
        target_label = ", ".join(
            "P%d" % (page + 1)
            for page in range(baseline, current_pages)
        )
        return "S1 + Encoder Push copies %s into %s" % (
            source_label,
            target_label,
        )

    def _page_index_for_note(self, note):
        try:
            start = float(note.start_time)
        except (TypeError, ValueError):
            return None
        return int(math.floor((start + STEP_MATCH_TOLERANCE) / PAGE_BEATS))

    def _remove_notes_batch(self, notes) -> bool:
        notes = tuple(notes)
        if not notes:
            return True
        note_ids = [note.note_id for note in notes]
        if all(note_id is not None for note_id in note_ids):
            return safe_bool(self._backend.remove_clip_notes_by_ids, note_ids)
        removed = []
        for note in notes:
            ok = safe_bool(
                self._backend.remove_clip_notes,
                note.pitch,
                note.start_time,
                STEP_MATCH_TOLERANCE,
            )
            if not ok:
                if removed:
                    safe_bool(self._backend.add_clip_notes, removed)
                return False
            removed.append(note)
        return True

    def _copy_extended_pages(self) -> None:
        self._refresh_state()
        if self._track_mode is TrackMode.NONE:
            self._report_status(NO_TRACK_MODE_MESSAGE)
            return
        message = _clip_kind_status(self._clip_state.kind)
        if message is not None:
            self._report_status(message)
            return
        if self._clip_state.kind is not ClipKind.MIDI:
            self._report_status(NO_TARGET_CLIP_MESSAGE)
            return
        if safe_bool(self._backend.selected_clip_slot_is_recording):
            self._report_status(COPY_RECORDING_MESSAGE)
            return
        key = self._clip_copy_key()
        baseline = (
            self._pending_copy_baselines.get(key)
            if key is not None
            else None
        )
        current_pages = self._pages_from_steps(self._sequence_steps)
        if baseline is None or current_pages <= baseline:
            self._show_info(COPY_NOTHING_MESSAGE)
            return
        source_notes = [[] for _ in range(baseline)]
        target_notes = []
        for note in self._clip_state.notes:
            page = self._page_index_for_note(note)
            if page is None:
                continue
            if 0 <= page < baseline:
                source_notes[page].append(note)
            elif baseline <= page < current_pages:
                target_notes.append(note)
        if not any(source_notes):
            self._show_info(COPY_EMPTY_SOURCE_MESSAGE)
            return
        copied_notes = []
        for target_page in range(baseline, current_pages):
            source_page = target_page % baseline
            offset = (target_page - source_page) * PAGE_BEATS
            for note in source_notes[source_page]:
                copied_notes.append(
                    ClipNote(
                        pitch=int(note.pitch),
                        start_time=float(note.start_time) + offset,
                        duration=float(note.duration),
                        velocity=int(note.velocity),
                        probability=float(note.probability),
                    )
                )
        restore_notes = tuple(
            ClipNote(
                pitch=int(note.pitch),
                start_time=float(note.start_time),
                duration=float(note.duration),
                velocity=int(note.velocity),
                probability=float(note.probability),
            )
            for note in target_notes
        )
        self._last_copy_undo = None
        cleared = False
        added = False
        with self._undo_transaction():
            cleared = self._remove_notes_batch(target_notes)
            if cleared:
                added = safe_bool(self._backend.add_clip_notes, copied_notes)
                if not added and restore_notes:
                    safe_bool(self._backend.add_clip_notes, restore_notes)
        self._refresh_clip_state()
        if not cleared or not added:
            self._report_status(COPY_FAILED_MESSAGE)
            return
        if key is not None:
            self._pending_copy_baselines.pop(key, None)
            self._known_clip_pages[key] = current_pages
        self._last_copy_undo = (
            key,
            baseline,
            current_pages,
            self._clip_notes_signature(self._clip_state.notes),
        )
        self._render_pads()
        source_label = "P1" if baseline == 1 else "P1-P%d" % baseline
        target_label = ", ".join(
            "P%d" % (page + 1)
            for page in range(baseline, current_pages)
        )
        self._show_info(
            "F1: Copied %s into %s" % (source_label, target_label)
        )

    def _preserved_selection(self):
        current = self._active_selection
        if self._track_mode is TrackMode.NONE:
            return None
        if current is None:
            return self._default_selection(self._track_mode)
        if self._track_mode is TrackMode.DRUM:
            if 0 <= current.pad_index < PAD_COUNT:
                return self._drum_selection_for_pad_index(
                    current.pad_index
                )
            return self._default_selection(self._track_mode)
        if self._track_mode is TrackMode.MELODIC:
            if 0 <= current.pad_index < PAD_COUNT:
                selection = self._selection_at(current.pad_index)
                if selection is not None:
                    return selection
            return self._default_selection(self._track_mode)
        return None

    def _clear_transient_state(self) -> None:
        self._display.clear_transient()
        self._drum_page_display_override = None

    def _report_refresh_errors(self) -> None:
        if self._active_page != PAGE_BASIC:
            return
        if self._track_mode is TrackMode.NONE:
            self._report_status(NO_TRACK_MODE_MESSAGE)
            return
        if self._pad_mode is PadMode.STEPS:
            message = _clip_kind_status(self._clip_state.kind)
            if message is not None:
                self._report_status(message)

    def _base_melodic_degree(self) -> int:
        if self._scale is None:
            return 0
        return (BASE_OCTAVE + 2) * self._scale.degree_count

    def _default_melodic_window_start(self) -> int:
        if self._scale is None:
            return 0
        base_degree = self._base_melodic_degree()
        root_midi = self._scale.degree_midi(base_degree)
        target_midi = root_midi - DEFAULT_MELODIC_LOWER_SEMITONES
        count = max(1, int(self._scale.degree_count))
        start_degree = base_degree
        for degree in range(base_degree - count, base_degree + 1):
            if self._scale.degree_midi(degree) >= target_midi:
                start_degree = degree
                break
        return self._clamp_melodic_window(start_degree)

    def _clamp_melodic_window(self, start: int) -> int:
        if self._scale is None:
            return 0
        lowest = self._melodic_min_degree
        highest = max(lowest, self._melodic_max_degree)
        return max(lowest, min(highest, int(start)))

    def _refresh_clip_state(self) -> None:
        state = safe_call(
            self._backend.selected_clip_state,
            default=SelectedClipState(ClipKind.NONE),
        )
        if not isinstance(state, SelectedClipState):
            state = SelectedClipState(ClipKind.NONE)
        self._clip_state = state
        self._clip_notes_full = self._read_full_clip_notes(state)
        self._clip_pitches = frozenset(
            note.pitch for note in self._clip_notes_full
        )

    def _read_full_clip_notes(self, state) -> tuple[ClipNote, ...]:
        if state.kind is not ClipKind.MIDI:
            return ()
        notes = safe_call(
            lambda: tuple(
                self._backend.read_clip_notes(0.0, MAX_SEQUENCE_BEATS)
            ),
            default=(),
        )
        return notes or ()

    def _drum_pad_for_note(self, note: int):
        return self._drum_pad_by_note.get(int(note))

    def _drum_note_for_pad(self, index: int) -> int:
        return (int(self._drum_window_start) + int(index)) % 128

    def _drum_selection_for_pad_index(
        self, index: int
    ) -> ActiveSelection:
        local_index = max(0, min(PAD_COUNT - 1, int(index)))
        note = self._drum_note_for_pad(local_index)
        pad = self._drum_pad_for_note(note)
        populated = pad is not None and pad.populated
        return ActiveSelection(
            notes=(note,) if populated else (),
            pad_index=local_index,
            display_code=local_index + 1,
            drum_note=note,
        )

    def _melodic_note_at(self, index: int):
        if self._scale is None or not 0 <= index < PAD_COUNT:
            return None
        degree = self._melodic_window_start + index
        note = self._scale.degree_midi(degree)
        if not MIDI_MIN_NOTE <= note <= MIDI_MAX_NOTE:
            return None
        return note

    def _melodic_selection(self, index: int):
        if self._scale is None or not 0 <= index < PAD_COUNT:
            return None
        degree = self._melodic_window_start + index
        note = self._scale.degree_midi(degree)
        if not MIDI_MIN_NOTE <= note <= MIDI_MAX_NOTE:
            return None
        return ActiveSelection(
            notes=(note,),
            pad_index=index,
            display_code=self._scale.degree_number(degree),
        )

    def _chord_selection(self, index: int):
        if self._scale is None or not 0 <= index < PAD_COUNT:
            return None
        degree = self._melodic_window_start + index
        notes = self._chord_voicing_at_degree(degree)
        if notes is None:
            return None
        return ActiveSelection(
            notes=notes,
            pad_index=index,
            display_code=self._scale.degree_number(degree),
        )

    def _chord_voicing_at_degree(self, degree: int):
        if self._scale is None:
            return None
        formula = self._current_chord_formula()
        return self._scale.chord_voicing_with_formula(
            degree, formula, self._chord_inversion
        )

    def _selection_at(self, index: int):
        if self._picker_mode is MelodicPickerMode.CHORDS:
            return self._chord_selection(index)
        return self._melodic_selection(index)

    def _melodic_degree_valid(self, degree: int) -> bool:
        if self._scale is None:
            return False
        if self._picker_mode is MelodicPickerMode.CHORDS:
            return self._chord_voicing_at_degree(degree) is not None
        note = self._scale.degree_midi(degree)
        return MIDI_MIN_NOTE <= note <= MIDI_MAX_NOTE

    def _default_selection(self, track_mode: TrackMode):
        if track_mode is TrackMode.DRUM:
            return self._drum_selection_for_pad_index(0)
        if track_mode is TrackMode.MELODIC:
            root_degree = self._base_melodic_degree()
            local_index = root_degree - self._melodic_window_start
            if 0 <= local_index < PAD_COUNT:
                selection = self._selection_at(local_index)
                if selection is not None:
                    return selection
            return self._selection_at(0)
        return None

    def _pad_colour_for(self, index: int) -> PadColour:
        if self._overlay_active:
            return self._overlay_pad_colour(index)
        if self._track_mode is TrackMode.MELODIC:
            if self._picker_mode is MelodicPickerMode.CHORDS:
                return self._chord_pad_colour(index)
            return self._melodic_pad_colour(index)
        selection = self._active_selection
        if selection is None:
            return PadColour.OFF
        if self._track_mode is TrackMode.DRUM:
            note = self._drum_note_for_pad(index)
            pad = self._drum_pad_for_note(note)
            if pad is None or not pad.populated:
                return PadColour.OFF
            if selection.drum_note == note:
                return PadColour.BRIGHT_GREEN
            if note in self._clip_pitches:
                return PadColour.DIM_GREEN
            return PadColour.DIM_BLUE
        return PadColour.OFF

    def _overlay_pad_colour(self, index: int) -> PadColour:
        if not 0 <= index < OVERLAY_ROOT_PAD_COUNT:
            return PadColour.OFF
        if index == self._current_root_pitch_class():
            return PadColour.BRIGHT_WARM_YELLOW
        return PadColour.DIM_BLUE

    def _scale_summary(self) -> str:
        if self._scale is None:
            return "no scale"
        root_name = ROOT_NAMES[self._scale.root_note % 12]
        code = self._current_scale_code()
        scale_code = str(code) if code is not None else "?"
        return "%s %s (scale %s, root %d)" % (
            root_name,
            self._scale_name,
            scale_code,
            self._scale.root_note + 1,
        )

    def _note_name(self, note: int) -> str:
        note = int(note)
        return "%s%d" % (
            ROOT_NAMES[note % 12],
            note // 12 - 2,
        )

    def _selection_label(self, selection) -> str:
        if self._track_mode is TrackMode.DRUM:
            note = (
                selection.drum_note
                if selection.drum_note is not None
                else self._drum_note_for_pad(selection.pad_index)
            )
            return "Drum %s" % self._note_name(note)
        if self._track_mode is TrackMode.MELODIC:
            if (
                self._picker_mode is MelodicPickerMode.CHORDS
                and self._scale is not None
            ):
                degree = self._melodic_window_start + selection.pad_index
                root_pitch = self._scale.degree_midi(degree)
            else:
                root_pitch = selection.notes[0] if selection.notes else None
            root_label = (
                self._note_name(root_pitch)
                if root_pitch is not None
                else "?"
            )
            if self._picker_mode is MelodicPickerMode.CHORDS:
                return "Chord %s (degree %s)" % (
                    root_label,
                    selection.display_code,
                )
            return "Note %s (degree %s)" % (
                root_label,
                selection.display_code,
            )
        return "selection"

    def _current_root_pitch_class(self) -> int:
        if self._scale is not None:
            return self._scale.root_note
        return self._working_root % 12

    def _melodic_pad_colour(self, index: int) -> PadColour:
        note = self._melodic_note_at(index)
        if note is None:
            return PadColour.OFF
        selection = self._active_selection
        if selection is not None and index == selection.pad_index:
            return PadColour.BRIGHT_GREEN
        present = note in self._clip_pitches
        role = (
            self._scale.role_for_pitch(note)
            if self._scale is not None
            else None
        )
        role_colour = _scale_role_colour(role, present)
        if role_colour is not None:
            return role_colour
        if present:
            return PadColour.DIM_GREEN
        return PadColour.DIM_BLUE

    def _chord_is_present(self, selection) -> bool:
        notes = self._clip_notes_full
        if not notes:
            return False
        step_count = max(1, self._sequence_steps)
        for step in range(step_count):
            if self._step_is_on(notes, selection, self._step_start(step)):
                return True
        return False

    def _chord_pad_colour(self, index: int) -> PadColour:
        selection = self._chord_selection(index)
        if selection is None:
            return PadColour.OFF
        active = self._active_selection
        if active is not None and index == active.pad_index:
            return PadColour.BRIGHT_GREEN
        present = self._chord_is_present(selection)
        role = None
        if self._scale is not None:
            degree = self._melodic_window_start + index
            root_pitch = self._scale.degree_midi(degree)
            role = self._scale.role_for_pitch(root_pitch)
        role_colour = _scale_role_colour(role, present)
        if role_colour is not None:
            return role_colour
        if present:
            return PadColour.DIM_GREEN
        return PadColour.DIM_BLUE

    def _step_start(self, index: int) -> float:
        return index * STEP_BEATS

    def _global_step_index(self, index: int) -> int:
        return self._step_page * STEPS_PER_PAGE + index

    def _note_in_step_window(self, note, step_start: float) -> bool:
        return (
            step_start - STEP_MATCH_TOLERANCE
            <= note.start_time
            < step_start + STEP_BEATS - STEP_MATCH_TOLERANCE
        )

    def _step_selection_notes(self, notes, selection, step_start: float):
        pitches = set(selection.notes)
        if not pitches:
            return ()
        matched = [
            note
            for note in notes
            if note.pitch in pitches
            and self._note_in_step_window(note, step_start)
        ]
        matched.sort(key=lambda note: (note.pitch, note.start_time))
        return tuple(matched)

    def _step_is_on(self, notes, selection, step_start: float) -> bool:
        pitches = set(selection.notes)
        if not pitches:
            return False
        matched = {
            note.pitch
            for note in self._step_selection_notes(notes, selection, step_start)
        }
        return pitches.issubset(matched)

    def _step_event_notes(self, notes, global_index: int):
        step_start = self._step_start(global_index)
        matched = [
            note
            for note in notes
            if self._note_in_step_window(note, step_start)
        ]
        matched.sort(key=lambda note: (note.pitch, note.start_time))
        return tuple(matched)

    def _step_has_notes(self, notes, global_index: int) -> bool:
        return bool(self._step_event_notes(notes, global_index))

    def _step_pad_colour(self, index: int) -> PadColour:
        # Steps precedence: held cyan > playhead > occupied step matching the
        # active selection bright green > other occupied step dim green > off.
        # Steps outside the loop length remain editable but show stored notes
        # dim blue-grey (no active bright green, no playhead).
        if index in self._held_step_indices:
            return PadColour.CYAN
        global_index = self._global_step_index(index)
        inactive = global_index >= self._sequence_steps
        if (
            not inactive
            and self._playhead_step is not None
            and global_index == self._playhead_step - 1
        ):
            return PadColour.PLAYHEAD
        state = self._clip_state
        if state.kind is not ClipKind.MIDI:
            return PadColour.OFF
        event_notes = self._step_event_notes(state.notes, global_index)
        if not event_notes:
            return PadColour.OFF
        if inactive:
            return PadColour.DIM_BLUE_GREY
        selection = self._active_selection
        if (
            selection is not None
            and bool(selection.notes)
            and set(selection.notes).issubset(
                {note.pitch for note in event_notes}
            )
        ):
            return PadColour.BRIGHT_GREEN
        return PadColour.DIM_GREEN

    def _render_pads(
        self, force: bool = False, include_hidden_page: bool = False
    ) -> None:
        if not include_hidden_page and self._active_page != PAGE_BASIC:
            return
        for logical_index in range(PAD_COUNT):
            if self._pad_mode is PadMode.STEPS:
                colour = self._step_pad_colour(logical_index)
                physical_index = flip_pad_rows(logical_index)
            else:
                colour = self._pad_colour_for(logical_index)
                physical_index = logical_index
            if not force and self._pad_colours[physical_index] == colour:
                continue
            self._pad_colours[physical_index] = colour
            self._surface.set_pad_colour(physical_index, colour)

    def _render_button_leds(self, include_hidden_page: bool = False) -> None:
        if not include_hidden_page and self._active_page != PAGE_BASIC:
            return
        self._button_leds["BROWSE"] = (
            LedState.BRIGHT if self._pad_mode is PadMode.STEPS else LedState.OFF
        )
        self._button_leds["TYPE"] = self._type_led_state()
        if self._pad_mode is PadMode.STEPS:
            playing_page = None
            if self._playhead_step is not None:
                playing_page = min(
                    STEP_PAGE_COUNT - 1,
                    (self._playhead_step - 1) // STEPS_PER_PAGE,
                )
            for page, name in enumerate(STEPS_S_BUTTONS):
                # S LEDs show the page the playhead is running on, plus
                # temporary bright feedback while a button is held. The
                # selected page is shown on the display and pad grid.
                self._button_leds[name] = (
                    LedState.BRIGHT
                    if name in self._s_pressed or page == playing_page
                    else LedState.OFF
                )
        else:
            self._button_leds["S1"] = self._s1_led_state()
            self._button_leds["S2"] = LedState.OFF
            self._button_leds["S3"] = LedState.OFF
            self._button_leds["S4"] = LedState.OFF
        self._button_leds["CAPTURE"] = (
            LedState.BRIGHT
            if self._recording_session.recording
            else LedState.OFF
        )
        self._button_leds["SYNC"] = (
            LedState.BRIGHT
            if safe_bool(self._backend.song_is_playing)
            else LedState.OFF
        )
        for name in BUTTON_NAMES:
            state = self._button_leds[name]
            self._surface.set_button_led(name, state)

    def _refresh_sync_led(self) -> None:
        if self._active_page != PAGE_BASIC:
            return
        playing = safe_bool(self._backend.song_is_playing)
        expected = LedState.BRIGHT if playing else LedState.OFF
        if self._button_leds.get("SYNC") == expected:
            return
        self._render_button_leds()

    def refresh_transport_led(self) -> None:
        """Update the SYNC LED immediately for out-of-band transport changes."""
        if self._active_page == PAGE_SHIFT:
            self._shift_page.tick()
            return
        self._refresh_sync_led()

    def _type_led_state(self) -> LedState:
        if self._overlay_active:
            return LedState.DIM
        if (
            self._track_mode is TrackMode.MELODIC
            and self._picker_mode is MelodicPickerMode.CHORDS
        ):
            return LedState.BRIGHT
        return LedState.OFF

    def _s1_led_state(self) -> LedState:
        if self._scale is None:
            return LedState.OFF
        return (
            LedState.BRIGHT
            if self._current_chord_formula().extended
            else LedState.OFF
        )

    def _dispatch_pad_press(self, index: int) -> None:
        self._drum_page_display_override = None
        if self._overlay_active:
            self._on_overlay_pad_press(index)
            return
        self._on_pad_press(index)

    def _dispatch_pad_release(self, index: int) -> None:
        if self._overlay_active:
            return
        self._on_pad_release(index)

    def _dispatch_button_press(self, name: str) -> None:
        if name == "ENCODER_PUSH" and self._type_pressed_at is not None:
            # TYPE + ENCODER_PUSH is a live-show panic gesture: release all
            # held inputs/notes and suppress the TYPE tap/hold action.
            self.panic_release_inputs()
            return
        if (
            self._pad_mode is PadMode.STEPS
            and not self._overlay_active
            and name == "ENCODER_PUSH"
            and "S1" in self._s_pressed
            and self._held_step_index is None
        ):
            if self._s_pressed == {"S1"} and not self._s_chord_consumed:
                self._s_suppressed.add("S1")
                self._copy_extended_pages()
            return
        if (
            self._pad_mode is PadMode.STEPS
            and not self._overlay_active
            and name in STEPS_S_BUTTONS
        ):
            self._on_steps_s_press(name)
            return
        if name == "TYPE":
            self._on_type_press()
            return
        if self._overlay_active:
            self._on_overlay_button_press(name)
            return
        if (
            self._pad_mode is PadMode.SELECT
            and self._track_mode is TrackMode.DRUM
            and name in ("S3", "S4")
        ):
            self._drum_page_modifiers_pressed.add(name)
            self._drum_page_modifiers_used.discard(name)
            return
        self._on_button_press(name)

    def _dispatch_button_release(self, name: str) -> None:
        if name == "CAPTURE":
            self._on_capture_release()
            return
        if name == "TYPE":
            self._on_type_release()
            return
        if (
            self._pad_mode is PadMode.SELECT
            and not self._overlay_active
            and self._track_mode is TrackMode.DRUM
            and name in ("S3", "S4")
        ):
            was_pressed = name in self._drum_page_modifiers_pressed
            used = name in self._drum_page_modifiers_used
            self._drum_page_modifiers_pressed.discard(name)
            self._drum_page_modifiers_used.discard(name)
            if was_pressed and not used:
                self._on_select_octave(-1 if name == "S3" else 1)
            return
        if (
            self._pad_mode is PadMode.STEPS
            and not self._overlay_active
            and name in STEPS_S_BUTTONS
        ):
            self._on_steps_s_release(name)

    def _dispatch_encoder_turn(self, delta: int) -> None:
        if self._capture_pressed:
            if delta:
                self._capture_bank_used = True
                self._navigate_device_bank(delta)
            return
        if self._overlay_active:
            self._on_overlay_encoder_turn(delta)
            return
        if (
            self._pad_mode is PadMode.STEPS
            and "S1" in self._s_pressed
            and self._held_step_index is None
        ):
            self._s_suppressed.add("S1")
            self._adjust_loop_length(delta)
            return
        if (
            self._pad_mode is PadMode.STEPS
            and self._track_mode is TrackMode.DRUM
            and self._held_step_index is None
            and any(
                name in self._s_pressed for name in ("S3", "S4")
            )
        ):
            for name in ("S3", "S4"):
                if name in self._s_pressed:
                    self._s_suppressed.add(name)
            if delta:
                self._jump_drum_page(int(delta))
            return
        if (
            self._pad_mode is PadMode.SELECT
            and self._track_mode is TrackMode.DRUM
            and self._drum_page_modifiers_pressed
        ):
            self._drum_page_modifiers_used.update(
                self._drum_page_modifiers_pressed
            )
            if delta:
                self._jump_drum_page(int(delta))
            return
        self._on_encoder_turn(delta)

    def _in_melodic_select(self) -> bool:
        return (
            self._track_mode is TrackMode.MELODIC
            and self._pad_mode is PadMode.SELECT
        )

    def _allow_gate_slide(self) -> bool:
        return (
            self._track_mode is TrackMode.MELODIC
            and self._pad_mode is PadMode.STEPS
            and self._picker_mode is MelodicPickerMode.NOTES
        )

    def _now(self) -> float:
        return safe_float(self._clock, default=0.0)

    def _on_type_press(self) -> None:
        if self._type_pressed_at is not None:
            return
        if self._overlay_active or self._in_melodic_select():
            self._type_pressed_at = self._now()
            self._type_hold_triggered = False
            return
        self._report_status(TYPE_UNAVAILABLE_MESSAGE)

    def _on_type_release(self) -> None:
        if self._type_pressed_at is None:
            return
        self._update_type_hold()
        was_pressed = self._type_pressed_at is not None
        hold_triggered = self._type_hold_triggered
        self._type_pressed_at = None
        self._type_hold_triggered = False
        if not was_pressed or hold_triggered:
            return
        if self._overlay_active:
            self._exit_overlay()
        elif self._in_melodic_select():
            self._toggle_picker_mode()
        else:
            self._report_status(TYPE_UNAVAILABLE_MESSAGE)

    def _update_type_hold(self) -> None:
        if self._type_pressed_at is None or self._type_hold_triggered:
            return
        if self._now() < self._type_pressed_at + TYPE_HOLD_SECONDS:
            return
        self._type_hold_triggered = True
        if self._overlay_active:
            return
        if self._in_melodic_select():
            self._enter_overlay()
        else:
            self._report_status(TYPE_UNAVAILABLE_MESSAGE)

    def _enter_overlay(self) -> None:
        if self._overlay_active or not self._in_melodic_select():
            return
        self._release_held_inputs()
        self._overlay_mode = OverlayMode.SCALE_KEY
        self._sync_overlay_bank()
        self._render_pads()
        self._render_button_leds()
        code = self._current_scale_code()
        if code is not None:
            self._show_display(code)
        self._show_info(
            "F1: Scale/Key overlay — %s (tap TYPE to exit)"
            % self._scale_summary()
        )

    def _exit_overlay(self) -> None:
        if not self._overlay_active:
            return
        self._overlay_mode = OverlayMode.NONE
        self._render_pads()
        self._render_button_leds()
        picker = (
            "Chords"
            if self._picker_mode is MelodicPickerMode.CHORDS
            else "Notes"
        )
        self._show_info(
            "F1: %s picker — %s" % (picker, self._scale_summary())
        )

    def _on_overlay_pad_press(self, index: int) -> None:
        if not 0 <= index < OVERLAY_ROOT_PAD_COUNT:
            return
        root_name = ROOT_NAMES[index % 12]
        if index == self._current_root_pitch_class():
            self._show_display(index + 1)
            self._show_info("F1: Root %s (%d) already active" % (root_name, index + 1))
            return
        if self._clip_state.kind is ClipKind.MIDI:
            if not safe_bool(
                self._backend.set_selected_clip_root_note, index
            ):
                self._report_status(ROOT_WRITE_FAILED_MESSAGE)
                return
            source = "clip"
        else:
            if not self._working_initialized:
                self._seed_working_scale()
            self._working_root = index
            source = "pending clip"
        self._refresh_state()
        self._show_display(index + 1)
        self._show_info(
            "F1: Root %s (%d) — %s" % (root_name, index + 1, source)
        )

    def _sync_overlay_bank(self) -> None:
        catalog = self._scale_catalog
        if catalog is None:
            self._overlay_bank_index = None
            return
        self._overlay_bank_index = catalog.active_bank_index(
            self._scale_name
        )

    def _current_scale_code(self) -> int | None:
        catalog = self._scale_catalog
        if catalog is None:
            return None
        return catalog.global_index(self._scale_name)

    def _on_overlay_encoder_turn(self, delta: int) -> None:
        if delta == 0:
            return
        catalog = self._scale_catalog
        if catalog is None:
            return
        bank_index = self._overlay_bank_index
        if bank_index is None:
            self._sync_overlay_bank()
            bank_index = self._overlay_bank_index
        target = catalog.next_scale(bank_index, self._scale_name, delta)
        if target is None:
            return
        self._select_overlay_scale(target)

    def _switch_overlay_bank(self, delta: int) -> None:
        catalog = self._scale_catalog
        if catalog is None:
            return
        current = self._overlay_bank_index
        if current is None:
            current = catalog.active_bank_index(self._scale_name)
        target_bank = catalog.next_nonempty_bank(current, delta)
        if target_bank is None:
            return
        first = catalog.first_in_bank(target_bank)
        if first is None:
            return
        self._select_overlay_scale(first)

    def _select_overlay_scale(self, scale) -> None:
        active_key = self._scale_name.strip().casefold()
        if active_key and active_key == scale.name.casefold():
            code = self._current_scale_code()
            if code is not None:
                self._show_display(code)
            self._show_info(
                "F1: Scale %s (%s) already active"
                % (scale.name, code if code is not None else "?")
            )
            return
        is_chromatic = (
            scale.name.casefold() == CHROMATIC_SCALE_NAME.casefold()
        )
        has_clip = self._clip_state.kind is ClipKind.MIDI
        if is_chromatic:
            local_mode = False
            if has_clip:
                clip_scale = self._observed_clip_scale_state()
                raw_baseline = ("", ())
                if clip_scale is not None:
                    _, raw_name, raw_intervals = self._clip_scale_values(
                        clip_scale
                    )
                    raw_baseline = (raw_name, raw_intervals)
                if safe_bool(
                    self._backend.set_selected_clip_scale_name, scale.name
                ):
                    self._local_chromatic = False
                    self._local_baseline = None
                    self._local_clip_identity = None
                    source = "clip"
                else:
                    self._local_chromatic = True
                    post_scale = self._observed_clip_scale_state()
                    if post_scale is not None:
                        _, post_name, post_intervals = (
                            self._clip_scale_values(post_scale)
                        )
                        raw_baseline = (post_name, post_intervals)
                        clip_identity = post_scale.identity
                    else:
                        clip_identity = None
                    self._local_baseline = raw_baseline
                    self._local_clip_identity = clip_identity
                    source = "local"
                    local_mode = True
                    self._log_message(
                        "F1Main: Chromatic scale active locally; "
                        "Live clip scale unchanged"
                    )
            else:
                if not self._working_initialized:
                    self._seed_working_scale()
                self._local_chromatic = True
                self._local_baseline = None
                self._local_clip_identity = None
                source = "local"
                local_mode = True
                self._log_message(
                    "F1Main: Chromatic scale active locally; "
                    "Live clip scale unchanged"
                )
            self._working_scale_name = CHROMATIC_SCALE_NAME
            self._working_intervals = CHROMATIC_SCALE_INTERVALS
            self._refresh_state()
            code = self._current_scale_code()
            if code is not None:
                self._show_display(code)
            if local_mode and has_clip:
                self._show_info(
                    "F1: Chromatic (%s) local mode — clip scale unchanged"
                    % (code if code is not None else "?")
                )
            else:
                self._show_info(
                    "F1: Scale Chromatic (%s) — %s"
                    % (
                        code if code is not None else "?",
                        "local mode" if local_mode else source,
                    )
                )
            return
        if has_clip:
            if not safe_bool(
                self._backend.set_selected_clip_scale_name, scale.name
            ):
                self._report_status(SCALE_WRITE_FAILED_MESSAGE)
                return
            source = "clip"
        else:
            if not self._working_initialized:
                self._seed_working_scale()
            source = "pending clip"
        self._local_chromatic = False
        self._local_baseline = None
        self._local_clip_identity = None
        self._working_scale_name = scale.name
        self._working_intervals = tuple(scale.intervals)
        self._refresh_state()
        code = self._current_scale_code()
        if code is not None:
            self._show_display(code)
        self._show_info(
            "F1: Scale %s (%s) — %s"
            % (scale.name, code if code is not None else "?", source)
        )

    def _on_overlay_button_press(self, name: str) -> None:
        if name == "S3":
            self._switch_overlay_bank(-1)
            return
        if name == "S4":
            self._switch_overlay_bank(1)
            return
        if name in OVERLAY_BLOCKED_BUTTONS:
            self._report_status(OVERLAY_ACTIVE_MESSAGE)
            return
        self._on_button_press(name)

    def _reset_held_step_state(self) -> None:
        self._held_step_index = None
        self._held_step_target = None
        self._held_step_original_target = None
        self._held_step_new_event = False
        self._held_step_was_empty_clip = False
        self._held_step_clip_key = None
        self._held_step_clear_on_release = False
        self._held_step_interacted = False
        self._held_step_indices.clear()
        self._held_step_batch = []
        self._held_step_batch_mode = False

    def _step_batch_active(self) -> bool:
        return bool(self._held_step_batch_mode)

    def _on_pad_press(self, index: int) -> None:
        if not 0 <= index < PAD_COUNT:
            return
        if self._pad_mode is PadMode.STEPS:
            if index in self._held_step_indices:
                return
            if self._held_step_indices:
                if self._step_batch_active():
                    if any(
                        item.pad_index == index
                        for item in self._held_step_batch
                    ):
                        return
                    item = self._make_step_hold_item(index)
                    if item is not None:
                        self._held_step_batch.append(item)
                        self._held_step_indices.add(index)
                        self._render_pads()
                    return
                if self._held_step_interacted:
                    return
                first_item = self._current_batch_item_from_primary()
                if first_item is None:
                    return
                second_item = self._make_step_hold_item(index)
                if second_item is None:
                    return
                self._held_step_batch_mode = True
                self._held_step_batch = [first_item, second_item]
                self._held_step_indices.add(index)
                self._render_pads()
                return
            self._reset_held_step_state()
            self._held_step_indices.add(index)
            self._held_step_index = index
            item = self._make_step_hold_item(index)
            if item is not None:
                self._held_step_batch = [item]
                self._held_step_original_target = item.original
                self._held_step_target = item.draft
                self._held_step_new_event = item.new_event
                self._held_step_was_empty_clip = item.was_empty_clip
                self._held_step_clip_key = item.clip_key
                self._held_step_clear_on_release = item.clear_on_release
            self._render_pads()
            return
        if index in self._held_pads:
            return
        if self._track_mode is TrackMode.DRUM:
            note = self._drum_note_for_pad(index)
            pad = self._drum_pad_for_note(note)
            if pad is None or not pad.populated:
                self._report_status(EMPTY_DRUM_PAD_MESSAGE)
                return
            selection = self._drum_selection_for_pad_index(index)
            self._active_selection = selection
            self._refresh_context()
            self._render_pads()
        elif self._track_mode is TrackMode.MELODIC:
            selection = self._selection_at(index)
            if selection is None:
                self._report_status(NO_ACTIVE_SELECTION_MESSAGE)
                return
            self._active_selection = selection
            self._render_pads()
        else:
            self._report_status(NO_TRACK_MODE_MESSAGE)
            selection = self._active_selection
            if selection is None:
                return
        self._show_display(selection.display_code)
        if self._track_mode is not TrackMode.NONE:
            self._show_info(
                "F1: %s — %s"
                % (self._selection_label(selection), self._scale_summary())
            )
        if not self.bridge_available:
            self._report_missing_bridge(log=False)
            return
        for note in selection.notes:
            self._bridge.send_note_on(note, velocity=PAD_VELOCITY, channel=0)
        self._held_pads[index] = selection.notes

    def _on_pad_release(self, index: int) -> None:
        if self._pad_mode is PadMode.STEPS and index in self._held_step_indices:
            self._held_step_indices.discard(index)
            if self._step_batch_active():
                if not self._held_step_indices:
                    items = list(self._held_step_batch)
                    self._reset_held_step_state()
                    self._commit_step_batch(items)
                    self._render_pads()
                else:
                    self._held_step_index = next(
                        iter(self._held_step_indices), None
                    )
                    self._render_pads()
                notes = self._held_pads.pop(index, None)
                if notes is None or not self.bridge_available:
                    return
                for note in notes:
                    self._bridge.send_note_off(note, channel=0)
                return
            if self._held_step_index == index:
                draft = self._held_step_target
                original = self._held_step_original_target
                new_event = self._held_step_new_event
                was_empty_clip = self._held_step_was_empty_clip
                clip_key = self._held_step_clip_key
                clear_on_release = (
                    self._held_step_clear_on_release
                    and not self._held_step_interacted
                )
                interacted = self._held_step_interacted
                self._reset_held_step_state()
                if new_event and draft is not None:
                    self._commit_new_held_step(
                        original, draft, clip_key, was_empty_clip
                    )
                elif clear_on_release and original is not None:
                    self._clear_step_target(original)
                elif (
                    interacted
                    and original is not None
                    and draft is not None
                    and draft.notes != original.notes
                ):
                    self._commit_held_step_update(original, draft, clip_key)
                self._render_pads()
        notes = self._held_pads.pop(index, None)
        if notes is None or not self.bridge_available:
            return
        for note in notes:
            self._bridge.send_note_off(note, channel=0)

    def _on_select_octave(self, direction: int) -> None:
        if (
            self._track_mode is TrackMode.DRUM
            and self._pad_mode is PadMode.SELECT
        ):
            self._jump_drum_octave(1 if direction > 0 else -1)
            return
        if self._track_mode is not TrackMode.MELODIC:
            self._report_status(OCTAVE_UNAVAILABLE_MESSAGE)
            return
        if self._scale is None:
            self._report_status(NO_TRACK_MODE_MESSAGE)
            return
        before = self._active_selection
        local_index = (
            int(before.pad_index)
            if before is not None
            and 0 <= int(before.pad_index) < PAD_COUNT
            else 0
        )
        count = max(1, int(self._scale.degree_count))
        old_start = self._melodic_window_start
        target_start = self._clamp_melodic_window(
            old_start + (1 if direction > 0 else -1) * count
        )
        if target_start == old_start:
            self._show_info(
                "F1: Octave limit — %s" % self._scale_summary()
            )
            return
        self._melodic_window_start = target_start
        after = self._selection_at(local_index)
        if after is None:
            candidates = sorted(
                range(PAD_COUNT),
                key=lambda index: abs(index - local_index),
            )
            for candidate in candidates:
                after = self._selection_at(candidate)
                if after is not None:
                    break
        if after is None:
            self._melodic_window_start = old_start
            self._show_info(
                "F1: Octave limit — %s" % self._scale_summary()
            )
            return
        self._active_selection = after
        self._render_pads()
        self._show_display(after.display_code)
        self._show_info(
            "F1: Octave %s — %s"
            % (
                "down" if direction < 0 else "up",
                self._selection_label(after),
            )
        )

    def _on_steps_s_press(self, name: str) -> None:
        if name not in STEPS_S_BUTTONS:
            return
        if self._s_chord_consumed:
            self._s_pressed.add(name)
            self._s_suppressed.add(name)
            self._render_button_leds()
            return
        if name in self._s_pressed:
            return
        self._s_pressed.add(name)
        if self._step_batch_active():
            self._s_suppressed.add(name)
            self._render_button_leds()
            self._show_info(MULTI_STEP_EDIT_MESSAGE)
            return
        if self._held_step_index is not None:
            self._s_suppressed.add(name)
            self._apply_steps_s_preset(name)
            self._render_button_leds()
            return
        if len(self._s_pressed) > 1:
            self._s_suppressed.update(self._s_pressed)
        if len(self._s_pressed) >= len(STEPS_S_BUTTONS):
            self._s_chord_consumed = True
            self._s_suppressed.update(STEPS_S_BUTTONS)
            self._auto_follow = not self._auto_follow
            if self._auto_follow and self._playhead_step is not None:
                playing_page = max(
                    0,
                    min(
                        STEP_PAGE_COUNT - 1,
                        (self._playhead_step - 1) // STEPS_PER_PAGE,
                    ),
                )
                self._step_page = playing_page
                self._auto_follow_playing_page = playing_page
            else:
                self._auto_follow_playing_page = None
            self._render_pads()
            self._render_button_leds()
            self._show_info(
                "F1: Auto-follow %s"
                % ("ON" if self._auto_follow else "OFF")
            )
            return
        self._render_button_leds()

    def _on_steps_s_release(self, name: str) -> None:
        if name not in self._s_pressed:
            return
        was_alone = len(self._s_pressed) == 1
        suppressed = (
            name in self._s_suppressed
            or self._s_chord_consumed
            or self._held_step_index is not None
        )
        self._s_pressed.discard(name)
        self._s_suppressed.discard(name)
        if not self._s_pressed:
            self._s_chord_consumed = False
            self._s_suppressed.clear()
        if suppressed or not was_alone:
            self._render_button_leds()
            return
        self._jump_step_page(STEPS_S_BUTTONS.index(name))

    def _jump_step_page(self, page: int) -> None:
        self._drum_page_display_override = None
        page = max(0, min(STEP_PAGE_COUNT - 1, int(page)))
        auto_follow_was_on = self._auto_follow
        if self._auto_follow:
            self._auto_follow = False
            self._auto_follow_playing_page = None
        self._step_page = page
        self._render_pads()
        self._render_button_leds()
        self._show_display(page + 1)
        start = page * STEPS_PER_PAGE + 1
        end = start + STEPS_PER_PAGE - 1
        message = "F1: Page %d/%d — steps %d-%d" % (
            page + 1,
            STEP_PAGE_COUNT,
            start,
            end,
        )
        if page * STEPS_PER_PAGE >= self._sequence_steps:
            message += " (inactive; loop %d)" % self._sequence_steps
        if auto_follow_was_on:
            message += " — auto-follow OFF"
        self._show_info(message)

    def _adjust_loop_length(self, delta: int) -> None:
        delta = int(delta)
        if delta == 0:
            return
        pages = max(
            1,
            min(
                STEP_PAGE_COUNT,
                int(round(float(self._sequence_steps) / STEPS_PER_PAGE)),
            ),
        )
        new_pages = max(1, min(STEP_PAGE_COUNT, pages + delta))
        new_steps = new_pages * STEPS_PER_PAGE
        if new_pages == pages:
            self._show_display(new_steps)
            self._show_info(
                "F1: Loop length %d steps (%d bar%s)"
                % (new_steps, new_pages, "" if new_pages == 1 else "s")
            )
            return
        has_clip = self._clip_state.kind is ClipKind.MIDI
        if has_clip and not safe_bool(
            self._backend.set_selected_clip_loop_length,
            new_steps * STEP_BEATS,
        ):
            self._report_status(LOOP_WRITE_FAILED_MESSAGE)
            return
        self._working_loop_steps = new_steps
        self._working_loop_initialized = True
        self._sequence_steps = new_steps
        self._last_copy_undo = None
        if has_clip:
            self._refresh_state()
        else:
            self._observed_loop_state = self._observed_loop_token()
            self._refresh_playback_state()
            self._render_pads()
            self._render_button_leds()
        self._show_display(new_steps)
        message = "F1: Loop length %d steps (%d bar%s) — %s" % (
            new_steps,
            new_pages,
            "" if new_pages == 1 else "s",
            "clip" if has_clip else "pending clip",
        )
        hint = self._pending_copy_hint()
        if hint is not None:
            message += " — " + hint
        self._show_info(message)

    def _show_gate_slide_info(
        self, parameter, value, global_index: int
    ) -> None:
        if parameter is not StepParameter.GATE:
            return
        label = gate_display_label(value)
        if label is None:
            return
        suffix = (
            " (inactive)"
            if global_index >= self._sequence_steps
            else ""
        )
        self._show_info(
            "F1: Step %d%s %s"
            % (global_index + 1, suffix, label)
        )

    def _step_new_parameter_status(self, parameter, value) -> str | None:
        if parameter is StepParameter.RATCHET:
            if int(value) <= 1:
                return "F1: Ratchet off"
            return "F1: Ratchet %dx" % int(value)
        return None

    def _show_step_new_parameter_info(
        self, parameter, value, global_index: int
    ) -> bool:
        message = self._step_new_parameter_status(parameter, value)
        if message is None:
            return False
        suffix = (
            " (inactive)"
            if global_index >= self._sequence_steps
            else ""
        )
        self._show_info(message + suffix)
        return True

    def _show_step_preset_info(self, parameter, edit, global_index: int) -> None:
        value = edit.value if edit.value is not None else "?"
        if self._show_step_new_parameter_info(
            parameter, value, global_index
        ):
            return
        if parameter is StepParameter.VELOCITY:
            label = "Velocity %s" % value
        elif parameter is StepParameter.GATE:
            label = gate_display_label(value)
            if label is None:
                label = "Gate %s steps" % value
        elif parameter is StepParameter.PITCH:
            label = "Pitch degree %s" % value
        elif parameter is StepParameter.NUDGE:
            label = "Nudge %s%%" % value
        else:
            label = "Step parameter %s" % value
        suffix = (
            " (inactive)"
            if global_index >= self._sequence_steps
            else ""
        )
        self._show_info(
            "F1: Step %d%s %s"
            % (global_index + 1, suffix, label)
        )

    def _apply_steps_s_preset(self, name: str) -> None:
        if self._step_batch_active():
            self._show_info(MULTI_STEP_EDIT_MESSAGE)
            return
        if self._held_step_index is None:
            return
        self._held_step_interacted = True
        try:
            slot = STEPS_S_BUTTONS.index(name)
        except ValueError:
            return
        parameter = self._armed_step_parameter
        target = self._held_step_target
        if target is None:
            self._report_status(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return
        global_index = target.step_index
        edit = apply_held_step_preset(
            parameter,
            target,
            slot,
            self._scale,
            allow_slide=self._allow_gate_slide(),
        )
        if edit is None:
            self._report_status(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return
        if edit.changed:
            if not self._apply_held_step_update(
                target, edit.notes, edit.root_pitch
            ):
                return
        if edit.value is not None:
            self._show_display(edit.value)
        self._show_step_preset_info(parameter, edit, global_index)

    def _on_button_press(self, name: str) -> None:
        self._drum_page_display_override = None
        if self._step_batch_active() and name == "SIZE":
            self._show_info(MULTI_STEP_EDIT_MESSAGE)
            return
        if self._held_step_index is not None:
            self._held_step_interacted = True
        if name == "BROWSE":
            self._toggle_pad_mode()
        elif name == "CAPTURE":
            self._capture_pressed = True
            self._capture_bank_used = False
        elif name == "QUANT":
            self._cycle_record_quantization()
        elif name == "S3":
            self._on_select_octave(-1)
        elif name == "S4":
            self._on_select_octave(1)
        elif name == "S1":
            self._cycle_chord_formula()
        elif name == "S2":
            self._cycle_chord_inversion()
        elif name == "SIZE":
            self._cycle_armed_step_parameter()
        elif name == "SYNC":
            self._toggle_transport()
        elif name == "REVERSE":
            self._undo_last_action()
        elif name == "ENCODER_PUSH":
            selection = self._active_selection
            if selection is None:
                self._report_status(NO_ACTIVE_SELECTION_MESSAGE)
                return
            self._audition_selection(selection)

    def _toggle_transport(self) -> None:
        if safe_bool(self._backend.song_is_playing):
            requested = safe_bool(self._backend.stop_playing)
        else:
            requested = safe_bool(self._backend.start_playing)
        if not requested:
            self._report_status(TRANSPORT_FAILED_MESSAGE)
        self._refresh_playback_state()
        self._refresh_sync_led()
        if self._pad_mode is PadMode.STEPS:
            self._render_pads()
        self._refresh_display()

    def _undo_last_action(self) -> None:
        copy_undo = self._last_copy_undo
        self._last_copy_undo = None
        if copy_undo is not None and len(copy_undo) == 4:
            self._refresh_clip_state()
            key, _baseline, _pages, signature = copy_undo
            if (
                self._clip_copy_key() == key
                and self._clip_notes_signature(self._clip_state.notes)
                != signature
            ):
                copy_undo = None
        if not safe_bool(self._backend.undo):
            self._last_copy_undo = copy_undo
            self._report_status(UNDO_FAILED_MESSAGE)
            return
        if copy_undo is not None:
            key, baseline = copy_undo[0], copy_undo[1]
            if key is not None:
                self._pending_copy_baselines[key] = baseline
        self._reset_held_step_state()
        self._refresh_clip_state()
        self._refresh_playback_state()
        self._render_pads()
        self._refresh_display()

    def _cycle_armed_step_parameter(self) -> None:
        self._armed_step_parameter = next_step_parameter(
            self._armed_step_parameter, self._track_mode
        )
        self._show_display(
            STEP_PARAMETER_CODES[self._armed_step_parameter]
        )
        self._show_info(
            "F1: SIZE parameter — %s"
            % STEP_PARAMETER_LABELS.get(
                self._armed_step_parameter, "Step parameter"
            )
        )

    def _in_chords_submode(self) -> bool:
        return (
            self._track_mode is TrackMode.MELODIC
            and self._pad_mode is PadMode.SELECT
            and self._picker_mode is MelodicPickerMode.CHORDS
        )

    def _chord_formula_family(self) -> ChordFormulaFamily:
        return chord_formula_family(self._scale)

    def _current_chord_formula(self):
        family = self._chord_formula_family()
        formulas = chord_formulas_for_family(family)
        return formulas[self._chord_formula_indices[family] % len(formulas)]

    def _cycle_chord_formula(self) -> None:
        if not self._in_chords_submode():
            self._report_status(MODIFIER_UNAVAILABLE_MESSAGE)
            return
        family = self._chord_formula_family()
        formulas = chord_formulas_for_family(family)
        index = (self._chord_formula_indices[family] + 1) % len(formulas)
        self._chord_formula_indices[family] = index
        self._refresh_active_chord_voicing()
        self._render_pads()
        self._render_button_leds()
        self._show_display(index + 1)
        self._show_info(
            "F1: Chord formula %d %s — %s"
            % (index + 1, formulas[index].name, self._scale_summary())
        )

    def _cycle_chord_inversion(self) -> None:
        if not self._in_chords_submode():
            self._report_status(MODIFIER_UNAVAILABLE_MESSAGE)
            return
        self._chord_inversion = (self._chord_inversion + 1) % (
            MAX_CHORD_INVERSION + 1
        )
        self._refresh_active_chord_voicing()
        self._render_pads()
        self._show_display(self._chord_inversion)
        self._show_info(
            "F1: Chord inversion %d (%s)"
            % (
                self._chord_inversion,
                INVERSION_NAMES[self._chord_inversion],
            )
        )

    def _refresh_active_chord_voicing(self) -> None:
        current = self._active_selection
        pad_index = current.pad_index if current is not None else 0
        if not 0 <= pad_index < PAD_COUNT:
            pad_index = 0
        selection = self._chord_selection(pad_index)
        if selection is None:
            selection = self._chord_selection(0)
        self._active_selection = selection

    def _toggle_picker_mode(self) -> None:
        if (
            self._track_mode is not TrackMode.MELODIC
            or self._pad_mode is not PadMode.SELECT
        ):
            self._report_status(TYPE_UNAVAILABLE_MESSAGE)
            return
        if self._picker_mode is MelodicPickerMode.NOTES:
            self._picker_mode = MelodicPickerMode.CHORDS
        else:
            self._picker_mode = MelodicPickerMode.NOTES
        self._refresh_clip_state()
        self._active_selection = self._default_selection(self._track_mode)
        self._refresh_context()
        self._render_pads()
        self._render_button_leds()
        picker = (
            "Chords"
            if self._picker_mode is MelodicPickerMode.CHORDS
            else "Notes"
        )
        self._show_info(
            "F1: %s picker — %s" % (picker, self._scale_summary())
        )

    def _toggle_pad_mode(self) -> None:
        self._reset_held_step_state()
        self._s_pressed.clear()
        self._s_suppressed.clear()
        self._drum_page_modifiers_pressed.clear()
        self._drum_page_modifiers_used.clear()
        self._drum_page_display_override = None
        self._s_chord_consumed = False
        self._auto_follow_playing_page = None
        if self._pad_mode is PadMode.SELECT:
            if self._recording_session.recording:
                self._stop_recording()
            self._pad_mode = PadMode.STEPS
            self._button_leds["BROWSE"] = LedState.BRIGHT
            self._refresh_clip_state()
            message = _clip_kind_status(self._clip_state.kind)
            if message is not None:
                self._report_status(message)
            elif self._track_mode is TrackMode.NONE:
                self._report_status(NO_TRACK_MODE_MESSAGE)
        else:
            self._pad_mode = PadMode.SELECT
            self._button_leds["BROWSE"] = LedState.OFF
            self._refresh_clip_state()
        self._refresh_playback_state()
        self._render_pads()
        self._render_button_leds()
        self._refresh_display()
        if self._pad_mode is PadMode.STEPS:
            if (
                self._track_mode is not TrackMode.NONE
                and _clip_kind_status(self._clip_state.kind) is None
            ):
                self._show_info("F1: Steps mode — %s" % self._scale_summary())
        else:
            self._show_info("F1: Select mode — %s" % self._scale_summary())

    def _cycle_record_quantization(self) -> None:
        self._recording_session.cycle_quantization(
            self._show_display, self._report_status
        )

    def _toggle_recording(self) -> None:
        if self._pad_mode is PadMode.STEPS:
            self._report_status(RECORD_STEPS_MODE_MESSAGE)
            return
        if self._recording_session.recording:
            self._stop_recording()
        else:
            self._begin_recording()

    def _begin_recording(self) -> None:
        self._last_copy_undo = None
        self._refresh_clip_state()
        was_empty = self._clip_state.kind is ClipKind.EMPTY
        record_length = self._working_loop_steps * STEP_BEATS
        if not self._recording_session.begin(
            self._track_mode,
            self._clip_state,
            self._report_status,
            record_length=record_length,
        ):
            return
        self._refresh_clip_state()
        if was_empty and self._clip_state.kind is ClipKind.MIDI:
            self._apply_working_scale_to_selected_clip()
        self._render_button_leds()
        if not self.bridge_available:
            self._report_missing_bridge(log=True)

    def _stop_recording(self) -> None:
        if self._recording_session.stop(self._report_status):
            self._render_button_leds()

    def _handle_record_context_change(self) -> None:
        if self._recording_session.handle_context_change(
            self._report_status
        ):
            self._render_button_leds()

    @contextmanager
    def _undo_transaction(self):
        started = safe_bool(self._backend.begin_undo_step)
        try:
            yield
        finally:
            if started:
                safe_call(self._backend.end_undo_step)

    def _make_step_hold_item(self, index: int):
        self._refresh_clip_state()
        state = self._clip_state
        message = _clip_kind_status(state.kind)
        if message is not None:
            self._report_status(message)
            return None
        target = self._held_target_for_step(index)
        if target is not None:
            return _HeldStepBatchItem(
                pad_index=index,
                original=target,
                draft=target,
                new_event=False,
                was_empty_clip=False,
                clip_key=self._clip_copy_key(),
                clear_on_release=True,
            )
        selection = self._active_selection
        if (
            selection is None
            or not selection.notes
            or state.kind is ClipKind.NONE
        ):
            self._report_status(NO_TARGET_CLIP_MESSAGE)
            return None
        if state.kind not in (ClipKind.EMPTY, ClipKind.MIDI):
            self._report_status(NO_TARGET_CLIP_MESSAGE)
            return None
        global_index = self._global_step_index(index)
        step_start = self._step_start(global_index)
        draft_notes = tuple(
            ClipNote(
                pitch=int(pitch),
                start_time=step_start,
                duration=STEP_BEATS,
                velocity=PAD_VELOCITY,
            )
            for pitch in selection.notes
        )
        draft = HeldStepTarget(
            step_index=global_index,
            notes=draft_notes,
            root_pitch=self._selection_root_pitch(selection),
        )
        return _HeldStepBatchItem(
            pad_index=index,
            original=draft,
            draft=draft,
            new_event=True,
            was_empty_clip=state.kind is ClipKind.EMPTY,
            clip_key=(
                self._clip_copy_key()
                if state.kind is ClipKind.MIDI
                else None
            ),
            clear_on_release=False,
        )

    def _current_batch_item_from_primary(self):
        if (
            self._held_step_original_target is None
            or self._held_step_target is None
        ):
            return None
        return _HeldStepBatchItem(
            pad_index=self._held_step_index,
            original=self._held_step_original_target,
            draft=self._held_step_target,
            new_event=self._held_step_new_event,
            was_empty_clip=self._held_step_was_empty_clip,
            clip_key=self._held_step_clip_key,
            clear_on_release=self._held_step_clear_on_release,
        )

    def _start_step_hold(self, index: int) -> None:
        item = self._make_step_hold_item(index)
        if item is None:
            return
        self._held_step_original_target = item.original
        self._held_step_target = item.draft
        self._held_step_new_event = item.new_event
        self._held_step_was_empty_clip = item.was_empty_clip
        self._held_step_clip_key = item.clip_key
        self._held_step_clear_on_release = item.clear_on_release

    def _commit_step_batch(self, items) -> bool:
        items = list(items)
        if len(items) < 2:
            return False
        self._refresh_clip_state()
        state = self._clip_state
        new_items = [item for item in items if item.new_event]
        clear_items = [item for item in items if not item.new_event]
        if new_items:
            empty_items = [item for item in new_items if item.was_empty_clip]
            existing_items = [item for item in new_items if not item.was_empty_clip]
            if empty_items and state.kind is not ClipKind.EMPTY:
                self._report_status(STEP_EDIT_FAILED_MESSAGE)
                return False
            if existing_items:
                current_key = self._clip_copy_key()
                if state.kind is not ClipKind.MIDI or any(
                    item.clip_key != current_key for item in existing_items
                ):
                    self._report_status(STEP_EDIT_FAILED_MESSAGE)
                    return False
        if clear_items and state.kind is not ClipKind.MIDI:
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
            return False
        add_notes = []
        for item in new_items:
            add_notes.extend(item.draft.notes)
        clear_notes = []
        for item in clear_items:
            clear_notes.extend(item.original.notes)
        added = False
        cleared = False
        with self._undo_transaction():
            if new_items and state.kind is ClipKind.EMPTY:
                if not self._create_target_clip():
                    return False
                self._refresh_clip_state()
            if clear_notes:
                cleared = self._remove_notes_batch(clear_notes)
                if not cleared:
                    self._report_status(STEP_EDIT_FAILED_MESSAGE)
                    return False
            else:
                cleared = True
            if add_notes:
                added = safe_bool(
                    self._backend.add_clip_notes, tuple(add_notes)
                )
                if not added:
                    if clear_notes:
                        safe_bool(
                            self._backend.add_clip_notes, tuple(clear_notes)
                        )
                    self._report_status(STEP_EDIT_FAILED_MESSAGE)
                    return False
            else:
                added = True
        if not cleared or not added:
            self._refresh_clip_state()
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
            return False
        self._last_copy_undo = None
        self._refresh_clip_state()
        self._render_pads()
        steps = ", ".join(
            str(item.original.step_index + 1)
            for item in sorted(
                items, key=lambda item: item.original.step_index
            )
        )
        if new_items and not clear_items:
            verb = "added"
        elif clear_items and not new_items:
            verb = "cleared"
        else:
            verb = "toggled"
        self._show_info(
            "F1: Steps %s %s — REVERSE to restore" % (steps, verb)
        )
        return True

    def _create_target_clip(self) -> bool:
        if self._working_loop_initialized:
            clip_beats = max(
                BAR_BEATS, self._working_loop_steps * STEP_BEATS
            )
        else:
            clip_beats = BAR_BEATS
        created = safe_bool(self._backend.create_clip, clip_beats)
        if not created:
            self._report_status(CLIP_CREATE_FAILED_MESSAGE)
            return False
        self._apply_working_scale_to_selected_clip()
        return True

    def _remove_step_event(self, step_notes) -> bool:
        edited = True
        for note in step_notes:
            removed = safe_bool(
                self._backend.remove_clip_notes,
                note.pitch,
                note.start_time,
                STEP_MATCH_TOLERANCE,
            )
            if not removed:
                edited = False
        if not edited:
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
        return edited

    def _clear_step_target(self, target) -> bool:
        self._refresh_clip_state()
        notes = tuple(target.notes)
        if not notes:
            return True
        live_ids = {
            note.note_id
            for note in self._clip_state.notes
            if note.note_id is not None
        }
        note_ids = [note.note_id for note in notes]
        if all(note_id is not None for note_id in note_ids):
            ids_to_remove = [
                note_id for note_id in note_ids if note_id in live_ids
            ]
            if not ids_to_remove:
                return True
            with self._undo_transaction():
                cleared = safe_bool(
                    self._backend.remove_clip_notes_by_ids, ids_to_remove
                )
        else:
            with self._undo_transaction():
                cleared = self._remove_step_event(notes)
        self._refresh_clip_state()
        if cleared:
            self._last_copy_undo = None
            suffix = (
                " (inactive)"
                if target.step_index >= self._sequence_steps
                else ""
            )
            self._show_info(
                "F1: Step %d%s cleared — REVERSE to restore"
                % (target.step_index + 1, suffix)
            )
            return True
        self._report_status(STEP_EDIT_FAILED_MESSAGE)
        return False

    def _audition_selection(self, selection) -> None:
        if not selection.notes:
            if self._track_mode is TrackMode.DRUM:
                self._report_status(EMPTY_DRUM_PAD_MESSAGE)
            return
        if not self.bridge_available:
            self._report_missing_bridge(log=False)
            return
        for note in selection.notes:
            self._bridge.send_note(
                note,
                velocity=PAD_VELOCITY,
                channel=0,
                duration=STEP_AUDITION_DURATION,
            )

    def _on_encoder_turn(self, delta: int) -> None:
        if delta == 0:
            return
        if self._pad_mode is PadMode.STEPS:
            if self._step_batch_active():
                self._show_info(MULTI_STEP_EDIT_MESSAGE)
                return
            if self._held_step_index is not None:
                self._edit_held_step(delta)
                return
            self._cycle_steps_selection(delta)
            return
        if self._track_mode is TrackMode.DRUM:
            self._cycle_drum_pad(delta)
            return
        if self._track_mode is TrackMode.MELODIC:
            self._cycle_melodic_selection(delta)
            return
        self._report_status(NO_TRACK_MODE_MESSAGE)

    def _held_target_at_global_index(
        self, global_index: int
    ) -> HeldStepTarget | None:
        if self._clip_state.kind is not ClipKind.MIDI:
            return None
        notes = self._step_event_notes(self._clip_state.notes, global_index)
        if self._track_mode is TrackMode.DRUM:
            selection = self._active_selection
            if selection is None or not selection.notes:
                return None
            pitches = set(selection.notes)
            notes = tuple(note for note in notes if note.pitch in pitches)
        if not notes:
            return None
        return HeldStepTarget(
            step_index=global_index,
            notes=notes,
            root_pitch=self._step_event_root_pitch(notes),
        )

    def _held_target_for_step(self, index: int) -> HeldStepTarget | None:
        return self._held_target_at_global_index(
            self._global_step_index(index)
        )

    def _step_event_root_pitch(self, event_notes) -> int | None:
        if (
            not event_notes
            or self._track_mode is not TrackMode.MELODIC
            or self._scale is None
        ):
            return None
        pitches = {note.pitch for note in event_notes}
        active = self._active_selection
        if active is not None and active.notes:
            active_pitches = set(active.notes)
            if active_pitches == pitches:
                root = self._selection_root_pitch(active)
                if root is not None:
                    return root
        if len(pitches) == 1:
            return next(iter(pitches))
        root = self._chord_root_for_event(pitches)
        if root is not None:
            return root
        return min(pitches)

    def _chord_root_for_event(self, pitches) -> int | None:
        if self._scale is None:
            return None
        target = tuple(sorted(pitches))
        family = self._chord_formula_family()
        formulas = chord_formulas_for_family(family)
        inversions = list(range(MAX_CHORD_INVERSION + 1))
        formula_order = list(formulas)
        inversion_order = inversions
        if self._picker_mode is MelodicPickerMode.CHORDS:
            current_formula = self._current_chord_formula()
            formula_order = [current_formula] + [
                formula
                for formula in formulas
                if formula is not current_formula
            ]
            inversion_order = [self._chord_inversion] + [
                inversion
                for inversion in inversions
                if inversion != self._chord_inversion
            ]
        positions = [
            self._scale.degree_position_for_pitch(pitch) for pitch in pitches
        ]
        if any(position is None for position in positions):
            return None
        degree_count = max(1, int(self._scale.degree_count))
        low = max(
            self._melodic_min_degree,
            min(positions) - degree_count - 2,
        )
        high = min(
            self._melodic_max_degree,
            max(positions) + 2,
        )
        if low > high:
            return None
        for formula in formula_order:
            for inversion in inversion_order:
                for degree in range(low, high + 1):
                    voicing = self._scale.chord_voicing_with_formula(
                        degree, formula, inversion
                    )
                    if (
                        voicing is not None
                        and tuple(sorted(voicing)) == target
                    ):
                        return self._scale.degree_midi(degree)
        return None

    def _selection_root_pitch(self, selection) -> int | None:
        if self._track_mode is not TrackMode.MELODIC or self._scale is None:
            return None
        if self._picker_mode is MelodicPickerMode.CHORDS:
            degree = self._melodic_window_start + selection.pad_index
            return self._scale.degree_midi(degree)
        if selection.notes:
            return selection.notes[0]
        return None

    def _follow_pitched_selection(self, new_root_pitch: int) -> None:
        if self._scale is None or self._track_mode is not TrackMode.MELODIC:
            return
        degree_index = self._scale.degree_position_for_pitch(new_root_pitch)
        if degree_index is None:
            return
        degree_index = max(
            self._melodic_min_degree,
            min(self._melodic_max_degree, int(degree_index)),
        )
        window = self._melodic_window_start
        if degree_index < window:
            window = degree_index
        elif degree_index > window + PAD_COUNT - 1:
            window = degree_index - (PAD_COUNT - 1)
        window = self._clamp_melodic_window(window)
        local_index = degree_index - window
        if not 0 <= local_index < PAD_COUNT:
            window = self._clamp_melodic_window(degree_index)
            local_index = degree_index - window
            if not 0 <= local_index < PAD_COUNT:
                return
        old_window = self._melodic_window_start
        self._melodic_window_start = window
        selection = self._selection_at(local_index)
        if selection is None:
            self._melodic_window_start = old_window
            return
        self._active_selection = selection
        self._refresh_context()

    @staticmethod
    def _note_pitches(notes) -> tuple:
        return tuple(sorted({int(note.pitch) for note in notes}))

    def _maybe_follow_pitch_change(
        self, old_notes, new_notes, root_pitch: int | None
    ) -> None:
        if self._track_mode is not TrackMode.MELODIC or self._scale is None:
            return
        if self._note_pitches(old_notes) == self._note_pitches(new_notes):
            return
        if root_pitch is None and new_notes:
            root_pitch = min(note.pitch for note in new_notes)
        if root_pitch is None:
            return
        self._follow_pitched_selection(root_pitch)

    def _edit_held_step(self, delta: int) -> None:
        self._held_step_interacted = True
        target = self._held_step_target
        if target is None:
            self._report_status(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return
        parameter = self._armed_step_parameter
        edit = edit_held_step(
            parameter,
            target,
            delta,
            self._scale,
            allow_slide=self._allow_gate_slide(),
        )
        if edit is None:
            if parameter is StepParameter.PITCH:
                self._show_info(
                    "F1: Step %d pitch unavailable outside scale"
                    % (target.step_index + 1)
                )
            return
        if not edit.changed:
            if edit.value is not None:
                self._show_display(edit.value)
                self._show_gate_slide_info(
                    parameter, edit.value, target.step_index
                )
                self._show_step_new_parameter_info(
                    parameter, edit.value, target.step_index
                )
            elif parameter is StepParameter.PITCH:
                self._show_info(
                    "F1: Step %d pitch unavailable outside scale"
                    % (target.step_index + 1)
                )
            return
        if self._apply_held_step_update(target, edit.notes, edit.root_pitch):
            if edit.value is not None:
                self._show_display(edit.value)
                self._show_gate_slide_info(
                    parameter, edit.value, target.step_index
                )
                self._show_step_new_parameter_info(
                    parameter, edit.value, target.step_index
                )
        elif edit.previous_value is not None:
            self._show_display(edit.previous_value)

    def _held_target_is_current(self, target: HeldStepTarget) -> bool:
        live_by_id = {
            note.note_id: note
            for note in self._clip_state.notes
            if note.note_id is not None
        }
        for note in target.notes:
            if note.note_id is not None:
                live = live_by_id.get(note.note_id)
                if (
                    live is None
                    or live.pitch != note.pitch
                    or abs(live.start_time - note.start_time)
                    > STEP_MATCH_TOLERANCE
                    or abs(live.duration - note.duration) > 1e-6
                    or live.velocity != note.velocity
                    or abs(live.probability - note.probability) > 1e-6
                ):
                    return False
            else:
                matching = [
                    live
                    for live in self._clip_state.notes
                    if live.pitch == note.pitch
                    and abs(live.start_time - note.start_time)
                    <= STEP_MATCH_TOLERANCE
                ]
                if not matching:
                    return False
        return True

    def _apply_held_step_update(
        self,
        target: HeldStepTarget,
        updated_notes: tuple[ClipNote, ...],
        root_pitch: int | None,
    ) -> bool:
        """Update the held-step draft in memory; commit on pad release."""
        self._held_step_target = HeldStepTarget(
            step_index=target.step_index,
            notes=tuple(updated_notes),
            root_pitch=root_pitch,
        )
        self._render_pads()
        return True

    def _commit_held_step_update(
        self,
        original: HeldStepTarget,
        draft: HeldStepTarget,
        clip_key,
    ) -> bool:
        self._refresh_clip_state()
        if (
            self._clip_state.kind is not ClipKind.MIDI
            or self._clip_copy_key() != clip_key
            or not self._held_target_is_current(original)
        ):
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
            return False
        updated = False
        if len(original.notes) == len(draft.notes):
            updates = [
                ClipNoteUpdate(
                    note_id=note.note_id,
                    original_pitch=note.pitch,
                    original_start_time=note.start_time,
                    pitch=new_note.pitch,
                    start_time=new_note.start_time,
                    duration=new_note.duration,
                    velocity=new_note.velocity,
                    probability=new_note.probability,
                )
                for note, new_note in zip(original.notes, draft.notes)
            ]
            with self._undo_transaction():
                updated = safe_bool(
                    self._backend.update_clip_notes,
                    updates,
                    STEP_MATCH_TOLERANCE,
                )
        else:
            with self._undo_transaction():
                removed = self._remove_notes_batch(original.notes)
                added = False
                if removed:
                    added = safe_bool(
                        self._backend.add_clip_notes, draft.notes
                    )
                    if not added and original.notes:
                        safe_bool(
                            self._backend.add_clip_notes, original.notes
                        )
                updated = removed and added
        if not updated:
            self._refresh_clip_state()
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
            return False
        self._last_copy_undo = None
        self._refresh_clip_state()
        self._maybe_follow_pitch_change(
            original.notes, draft.notes, draft.root_pitch
        )
        self._render_pads()
        return True

    def _commit_new_held_step(
        self,
        original: HeldStepTarget | None,
        draft: HeldStepTarget,
        clip_key,
        was_empty_clip: bool,
    ) -> bool:
        self._refresh_clip_state()
        if was_empty_clip:
            if self._clip_state.kind is not ClipKind.EMPTY:
                self._report_status(STEP_EDIT_FAILED_MESSAGE)
                return False
        else:
            if (
                self._clip_state.kind is not ClipKind.MIDI
                or self._clip_copy_key() != clip_key
            ):
                self._report_status(STEP_EDIT_FAILED_MESSAGE)
                return False
            if self._held_target_at_global_index(draft.step_index) is not None:
                self._report_status(STEP_EDIT_FAILED_MESSAGE)
                return False
        notes = tuple(draft.notes)
        if not notes:
            return True
        added = False
        with self._undo_transaction():
            if was_empty_clip:
                if not self._create_target_clip():
                    return False
                self._refresh_clip_state()
                if self._clip_state.kind is not ClipKind.MIDI:
                    self._report_status(CLIP_CREATE_FAILED_MESSAGE)
                    return False
            added = safe_bool(self._backend.add_clip_notes, notes)
            if not added:
                self._report_status(STEP_EDIT_FAILED_MESSAGE)
        if not added:
            self._refresh_clip_state()
            return False
        self._last_copy_undo = None
        self._refresh_clip_state()
        if original is not None:
            self._maybe_follow_pitch_change(
                original.notes, draft.notes, draft.root_pitch
            )
        self._render_pads()
        return True

    def _cycle_steps_selection(self, delta: int) -> None:
        if self._track_mode is TrackMode.DRUM:
            self._cycle_drum_pad(delta)
            return
        if self._track_mode is TrackMode.MELODIC:
            self._cycle_melodic_selection(delta)
            return
        self._report_status(NO_TRACK_MODE_MESSAGE)

    def _cycle_melodic_selection(self, delta: int) -> None:
        if self._scale is None:
            self._report_status(NO_TRACK_MODE_MESSAGE)
            return
        delta = int(delta)
        if delta == 0:
            return
        current_pad = (
            self._active_selection.pad_index
            if self._active_selection is not None
            else 0
        )
        current_pad = max(0, min(PAD_COUNT - 1, current_pad))
        degree = self._melodic_window_start + current_pad
        if not self._melodic_degree_valid(degree):
            # Walk inward to a valid degree if the current one is out of range.
            if degree < self._melodic_min_degree:
                degree = self._melodic_min_degree
            elif degree > self._melodic_max_degree:
                degree = self._melodic_max_degree
        direction = 1 if delta > 0 else -1
        moved = 0
        for _ in range(abs(delta)):
            candidate = degree + direction
            if candidate < self._melodic_min_degree:
                break
            if candidate > self._melodic_max_degree:
                break
            if not self._melodic_degree_valid(candidate):
                break
            degree = candidate
            moved += 1
        window = self._melodic_window_start
        if degree < window:
            window = degree
        elif degree > window + PAD_COUNT - 1:
            window = degree - (PAD_COUNT - 1)
        self._melodic_window_start = self._clamp_melodic_window(window)
        local_index = max(
            0, min(PAD_COUNT - 1, degree - self._melodic_window_start)
        )
        selection = self._selection_at(local_index)
        if selection is None:
            self._report_status(NO_ACTIVE_SELECTION_MESSAGE)
            return
        self._active_selection = selection
        self._render_pads()
        self._show_display(selection.display_code)

    def _cycle_drum_pad(self, delta: int) -> None:
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return
        if delta == 0:
            return
        selection = self._active_selection
        if (
            selection is not None
            and 0 <= int(selection.pad_index) < PAD_COUNT
        ):
            local_index = (
                int(selection.pad_index) + delta
            ) % PAD_COUNT
        else:
            local_index = delta % PAD_COUNT
        next_selection = self._drum_selection_for_pad_index(local_index)
        self._active_selection = next_selection
        self._drum_page_display_override = None
        self._refresh_context()
        self._render_pads()
        self._show_display(next_selection.display_code)

    def _jump_drum_page(self, delta: int) -> None:
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return
        if delta == 0:
            return
        selection = self._active_selection
        local_index = (
            int(selection.pad_index)
            if selection is not None
            and 0 <= int(selection.pad_index) < PAD_COUNT
            else 0
        )
        new_start = (
            int(self._drum_window_start) + delta * PAD_COUNT
        ) % 128
        self._drum_window_start = new_start
        next_selection = self._drum_selection_for_pad_index(local_index)
        self._active_selection = next_selection
        self._drum_page_display_override = new_start
        self._refresh_context()
        self._render_pads()
        self._show_display(new_start)

    def _jump_drum_octave(self, direction: int) -> None:
        if direction == 0:
            return
        selection = self._active_selection
        local_index = (
            int(selection.pad_index)
            if selection is not None
            and 0 <= int(selection.pad_index) < PAD_COUNT
            else 0
        )
        new_start = (
            int(self._drum_window_start)
            + (12 if direction > 0 else -12)
        ) % 128
        self._drum_window_start = new_start
        next_selection = self._drum_selection_for_pad_index(local_index)
        self._active_selection = next_selection
        self._drum_page_display_override = new_start
        self._refresh_context()
        self._render_pads()
        self._show_display(new_start)
        self._show_info(
            "F1: Octave %s — %s"
            % (
                "up" if direction > 0 else "down",
                self._selection_label(next_selection),
            )
        )

    def _refresh_context(self) -> None:
        self._device_controls.refresh_context(
            self._track_mode, self._active_selection
        )

    def _on_knob_value(self, index: int, value: int) -> None:
        feedback = self._device_controls.handle_knob(
            self._track_mode,
            self._active_selection,
            index,
            value,
            self._report_status,
        )
        self._show_control_feedback(feedback)

    def _on_fader_value(self, index: int, value: int) -> None:
        feedback = self._device_controls.handle_fader(
            self._track_mode,
            self._active_selection,
            index,
            value,
            self._report_status,
        )
        self._show_control_feedback(feedback)

    def _show_control_feedback(self, feedback) -> None:
        if feedback is None:
            return
        self._show_display(feedback.display_value)
        self._show_info(
            "F1: %s — %s"
            % (feedback.parameter_name, feedback.value_label)
        )

    def _on_capture_release(self) -> None:
        pressed = self._capture_pressed
        bank_used = self._capture_bank_used
        self._capture_pressed = False
        self._capture_bank_used = False
        if pressed and not bank_used:
            self._toggle_recording()

    def _navigate_device_bank(self, delta: int) -> None:
        bank = self._device_controls.navigate_bank(
            self._track_mode,
            self._active_selection,
            delta,
            self._report_status,
        )
        if bank is None:
            return
        self._show_display(bank.number)
        self._show_info(parameter_bank_status_message(bank))

    def _refresh_playback_state(self) -> None:
        song_playing = safe_bool(self._backend.song_is_playing)
        step = None
        clip_playing = False
        if song_playing:
            if safe_bool(self._backend.selected_clip_is_playing):
                clip_playing = True
                position = safe_float(
                    self._backend.selected_clip_playing_position
                )
                loop_state = self._observed_clip_loop_state()
                if loop_state is not None:
                    if loop_state.looping:
                        origin = max(0.0, float(loop_state.loop_start))
                    else:
                        origin = max(
                            0.0, float(getattr(loop_state, "start_marker", 0.0))
                        )
                    position = position - origin
            else:
                position = safe_float(self._backend.song_current_time)
            step = sequence_step_number_at_position(
                position,
                loop_beats=max(STEP_BEATS, self._sequence_steps * STEP_BEATS),
                step_count=max(1, self._sequence_steps),
            )
        self._transport_step = step
        if (
            clip_playing
            and step is not None
            and self._track_mode is not TrackMode.NONE
            and self._clip_state.kind is ClipKind.MIDI
        ):
            self._playhead_step = step
            play_page = max(
                0,
                min(
                    STEP_PAGE_COUNT - 1,
                    (step - 1) // STEPS_PER_PAGE,
                ),
            )
            if (
                self._auto_follow
                and self._pad_mode is PadMode.STEPS
                and self._held_step_index is None
            ):
                # Follow only when the playhead enters a new page. A manual
                # page tap overrides the view until the next page boundary.
                # Holding a step locks the page so the draft's global step
                # index and visible pad stay stable until release.
                if play_page != self._auto_follow_playing_page:
                    self._step_page = play_page
                self._auto_follow_playing_page = play_page
            else:
                self._auto_follow_playing_page = None
        else:
            self._playhead_step = None
            self._auto_follow_playing_page = None

    def _show_display(self, value) -> None:
        if self._active_page == PAGE_SHIFT:
            self._shift_display.show(value)
            return
        self._display.show(value)

    def _basic_display_hold(self) -> bool:
        return bool(
            self._held_pads
            or self._held_step_index is not None
            or self._capture_pressed
            or self._type_pressed_at is not None
            or self._s_pressed
            or self._drum_page_modifiers_pressed
        )

    def _sync_display_hold(self) -> None:
        self._display.set_hold(self._basic_display_hold())
        self._shift_display.set_hold(
            self._shift_page.has_pressed_controls
        )

    def _display_idle_value(self):
        if self._overlay_active:
            return self._current_root_pitch_class() + 1
        if (
            self._track_mode is TrackMode.DRUM
            and self._drum_page_display_override is not None
        ):
            return self._drum_page_display_override
        if self._pad_mode is PadMode.STEPS:
            return self._step_page + 1
        selection = self._active_selection
        if selection is not None and selection.display_code is not None:
            return selection.display_code
        return None

    def _refresh_display(self) -> None:
        if self._active_page != PAGE_BASIC:
            return
        # Playback steps are shown on the pads; the 7-segment display only
        # shows transient values and context after they expire.
        self._sync_display_hold()
        self._display.refresh(None, self._display_idle_value())

    def _report_missing_bridge(self, log: bool) -> None:
        self._report_status(MISSING_BRIDGE_MESSAGE, log=log)

    def _show_info(self, message: str) -> None:
        self._info_message = message
        self._surface.show_status(message)

    def _error_display_code_for(self, message: str):
        if not isinstance(message, str) or not message.startswith("F1Main:"):
            return None
        if message == MISSING_BRIDGE_MESSAGE:
            return ERROR_CODE_BRIDGE
        if message in (PANIC_MESSAGE, STALE_INPUT_MESSAGE):
            return ERROR_CODE_STALE_INPUT
        if message in (
            PARAMETER_WRITE_FAILED_MESSAGE,
            ROOT_WRITE_FAILED_MESSAGE,
            SCALE_WRITE_FAILED_MESSAGE,
            LOOP_WRITE_FAILED_MESSAGE,
        ):
            return ERROR_CODE_PARAMETER
        if message in (
            CLIP_CREATE_FAILED_MESSAGE,
            STEP_EDIT_FAILED_MESSAGE,
            COPY_FAILED_MESSAGE,
            COPY_RECORDING_MESSAGE,
        ):
            return ERROR_CODE_CLIP_EDIT
        if message == RECORD_FAILED_MESSAGE:
            return ERROR_CODE_RECORD
        if message in (
            TRANSPORT_FAILED_MESSAGE,
            UNDO_FAILED_MESSAGE,
        ):
            return ERROR_CODE_ACTION
        if "failed" in message.casefold():
            return ERROR_CODE_OTHER
        return None

    def _report_status(self, message: str, log: bool = True) -> None:
        self._status_message = message
        if log:
            self._log_message(message)
        self._surface.show_status(message)
        code = self._error_display_code_for(message)
        if code is not None and self._input_started:
            display = (
                self._shift_display
                if self._active_page == PAGE_SHIFT
                else self._display
            )
            display.set_error(code)
