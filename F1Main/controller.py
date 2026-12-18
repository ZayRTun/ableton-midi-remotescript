"""Pure-Python F1 Sequencer controller."""

import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import Enum

from .backend import (
    BAR_BEATS,
    STEP_BEATS,
    STEPS_PER_BAR,
    DRUM_PAD_FIRST_NOTE,
    ClipKind,
    ClipNote,
    ClipNoteUpdate,
    DeviceParameter,
    RecordQuantization,
    SelectedClipState,
    TrackMode,
)
from .control_map import BUTTON_NAMES, PAD_COUNT
from .events import (
    ButtonPress,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
    Refresh,
)
from .feedback import LedState, NullSurfaceOutput, PadColour
from .scale import (
    BASE_OCTAVE,
    MAX_CHORD_INVERSION,
    MIDI_MAX_NOTE,
    MIDI_MIN_NOTE,
    resolve_scale,
)
from .step_editing import (
    STEP_PARAMETER_CODES,
    StepParameter,
    clamp_gate_steps,
    clamp_nudge,
    clamp_velocity,
    gate_duration,
    gate_steps_from_duration,
    next_step_parameter,
    nudge_from_start,
    nudge_start_time,
)

PAD_VELOCITY = 100
DRUM_PAD_BASE_NOTE = DRUM_PAD_FIRST_NOTE
CHORD_PAD_COUNT = 7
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
PARAMETER_WRITE_FAILED_MESSAGE = "F1Main: failed to set device parameter"
PARAMETER_BANK_SIZE = 8
KNOB_INDEX_COUNT = 4
CONTROL_COUNT = PARAMETER_BANK_SIZE
PICKUP_CATCH_THRESHOLD_CC = 1.0
MIDI_CC_MAX = 127
DEFAULT_RECORD_QUANTIZATION = RecordQuantization.SIXTEENTH
RECORD_QUANTIZATION_CYCLE = (
    RecordQuantization.OFF,
    RecordQuantization.QUARTER,
    RecordQuantization.EIGHTH,
    RecordQuantization.EIGHTH_TRIPLET,
    RecordQuantization.SIXTEENTH,
    RecordQuantization.SIXTEENTH_TRIPLET,
    RecordQuantization.THIRTY_SECOND,
)
# Display codes flashed on QUANT press; values >= 100 show a dot on the F1.
RECORD_QUANTIZATION_DISPLAY_CODES = {
    RecordQuantization.OFF: 0,
    RecordQuantization.QUARTER: 4,
    RecordQuantization.EIGHTH: 8,
    RecordQuantization.EIGHTH_TRIPLET: 108,
    RecordQuantization.SIXTEENTH: 16,
    RecordQuantization.SIXTEENTH_TRIPLET: 116,
    RecordQuantization.THIRTY_SECOND: 32,
}
RECORD_UNAVAILABLE_MESSAGE = (
    "F1Main: record requires a selected MIDI track clip slot"
)
RECORD_FAILED_MESSAGE = "F1Main: failed to update Live recording state"
TRANSPORT_FAILED_MESSAGE = "F1Main: failed to toggle Song transport"
UNDO_FAILED_MESSAGE = "F1Main: failed to undo the last action"
NO_TRACK_MODE_MESSAGE = (
    "F1Main: selected track has no MIDI instrument (audio or empty track)"
)
NO_DRUM_VOICES_MESSAGE = "F1Main: Drum Rack has no populated pads"
EMPTY_DRUM_PAD_MESSAGE = "F1Main: drum pad is empty"
NO_ACTIVE_SELECTION_MESSAGE = "F1Main: no active selection"
NO_CONTEXT_DEVICE_MESSAGE = "F1Main: no context device parameter available"
NO_BANK_MESSAGE = "F1Main: no device parameter banks available"
TYPE_UNAVAILABLE_MESSAGE = "F1Main: TYPE requires Melodic Select mode"
MODIFIER_UNAVAILABLE_MESSAGE = (
    "F1Main: S1/S2 require Melodic Chords Select mode"
)
RECORD_STEPS_MODE_MESSAGE = "F1Main: record is only available in Select mode"
STEP_PARAMETER_NO_TARGET_MESSAGE = "F1Main: no held step notes to edit"
DISPLAY_TRANSIENT_SECONDS = 0.8


@dataclass(frozen=True)
class ActiveSelection:
    notes: tuple[int, ...]
    pad_index: int
    display_code: int | None


@dataclass(frozen=True)
class HeldStepTarget:
    """Selection notes captured at a held step while it is being edited.

    The target is captured after the step pad press toggles the step. When a
    step was already ON, pressing it toggles it OFF and leaves no notes, so no
    target is captured and parameter turns are a safe no-op. Notes outside the
    held step are never part of the target.
    """

    step_index: int
    notes: tuple[ClipNote, ...]
    root_pitch: int | None


class PadMode(Enum):
    SELECT = "select"
    STEPS = "steps"


class MelodicPickerMode(Enum):
    NOTES = "notes"
    CHORDS = "chords"


class SequencerController:
    def __init__(
        self, backend, bridge=None, surface=None, log_message=None, clock=None
    ):
        self._backend = backend
        self._bridge = bridge
        self._surface = surface if surface is not None else NullSurfaceOutput()
        self._log_message = log_message if log_message is not None else (lambda message: None)
        self._clock = clock if clock is not None else time.monotonic
        self._track_mode = TrackMode.NONE
        self._pad_mode = PadMode.SELECT
        self._picker_mode = MelodicPickerMode.NOTES
        self._record_quantization = DEFAULT_RECORD_QUANTIZATION
        self._recording = False
        self._previous_record_quantization = None
        self._record_context_track = None
        self._record_context_slot = None
        self._chord_sevenths = False
        self._chord_inversion = 0
        self._drum_pads = ()
        self._clip_pitches = frozenset()
        self._scale = None
        self._min_octave = 0
        self._max_octave = 0
        self._octave = BASE_OCTAVE
        self._picker_notes = ()
        self._active_selection = None
        self._clip_state = SelectedClipState(ClipKind.NONE)
        self._display_value = None
        self._transient_display_value = None
        self._transient_expires_at = None
        self._last_transient_value = None
        self._transport_step = None
        self._playhead_step = None
        self._status_message = None
        self._pad_colours = [PadColour.OFF] * PAD_COUNT
        self._button_leds = {name: LedState.OFF for name in BUTTON_NAMES}
        self._held_pads = {}
        self._held_step_index = None
        self._held_step_target = None
        self._armed_step_parameter = StepParameter.VELOCITY
        self._context_track = None
        self._refresh_track = None
        self._refresh_slot = None
        self._scale_signature = None
        self._context_device = None
        self._context_parameters = ()
        self._bank_index = 0
        self._control_positions = [None] * CONTROL_COUNT
        self._control_latched = [False] * CONTROL_COUNT
        self._refresh_state()
        if self._bridge is None:
            self._report_missing_bridge(log=True)

    @property
    def track_mode(self) -> TrackMode:
        return self._track_mode

    @property
    def pad_mode(self) -> PadMode:
        return self._pad_mode

    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def record_quantization(self) -> RecordQuantization:
        return self._record_quantization

    @property
    def picker_mode(self) -> MelodicPickerMode:
        return self._picker_mode

    @property
    def active_selection(self):
        return self._active_selection

    @property
    def bridge_available(self) -> bool:
        return self._bridge is not None

    @property
    def display_value(self):
        return self._display_value

    @property
    def status_message(self):
        return self._status_message

    @property
    def held_step_index(self):
        return self._held_step_index

    @property
    def armed_step_parameter(self):
        return self._armed_step_parameter

    @property
    def playhead_step(self):
        """1-based current step while the selected clip plays, else None."""
        return self._playhead_step

    @property
    def bank_number(self) -> int:
        if self._bank_count() <= 0:
            return 0
        return self._bank_index + 1

    @property
    def bank_count(self) -> int:
        return self._bank_count()

    def pad_colour(self, index: int) -> PadColour:
        return self._pad_colours[index]

    def button_led(self, button_name: str) -> LedState:
        return self._button_leds[button_name]

    def set_bridge(self, bridge) -> None:
        self._bridge = bridge
        if bridge is None:
            self._report_missing_bridge(log=True)

    def release_all(self) -> None:
        held = self._held_pads
        self._held_pads = {}
        self._held_step_index = None
        self._held_step_target = None
        if self._bridge is None:
            return
        for notes in held.values():
            for note in notes:
                self._bridge.send_note_off(note, channel=0)

    def handle(self, event) -> None:
        if isinstance(event, PadPress):
            self._on_pad_press(event.index)
        elif isinstance(event, PadRelease):
            self._on_pad_release(event.index)
        elif isinstance(event, ButtonPress):
            self._on_button_press(event.name)
        elif isinstance(event, EncoderDelta):
            self._on_encoder_turn(event.delta)
        elif isinstance(event, KnobValue):
            self._on_knob_value(event.index, event.value)
        elif isinstance(event, FaderValue):
            self._on_fader_value(event.index, event.value)
        elif isinstance(event, Refresh):
            self._refresh_state()

    def tick(self) -> None:
        """Refresh playback feedback and display expiry without resetting selection."""
        if self._safe_track_mode() is not self._track_mode:
            self._refresh_state()
            return
        previous_playhead = self._playhead_step
        self._refresh_playback_state()
        self._refresh_sync_led()
        if self._playhead_step != previous_playhead and self._pad_mode is PadMode.STEPS:
            self._render_pads()
        self._refresh_display()

    def _safe_selected_track(self):
        try:
            return self._backend.selected_track()
        except Exception:
            return None

    def _safe_selected_slot(self):
        try:
            return self._backend.selected_clip_slot()
        except Exception:
            return None

    def _safe_track_mode(self) -> TrackMode:
        try:
            mode = self._backend.selected_track_mode()
        except Exception:
            return self._track_mode
        return mode if isinstance(mode, TrackMode) else self._track_mode

    def _refresh_state(self) -> None:
        current_track = self._safe_selected_track()
        current_slot = self._safe_selected_slot()
        track_changed = current_track != self._refresh_track
        mode_before = self._track_mode
        self._handle_record_context_change()
        self._held_step_index = None
        self._held_step_target = None
        self._track_mode = self._safe_track_mode()
        mode_changed = self._track_mode is not mode_before
        if (
            self._track_mode is TrackMode.DRUM
            and self._armed_step_parameter is StepParameter.PITCH
        ):
            self._armed_step_parameter = StepParameter.VELOCITY
        if self._track_mode is TrackMode.DRUM:
            try:
                self._drum_pads = tuple(self._backend.drum_pads())
            except Exception:
                self._drum_pads = ()
        else:
            self._drum_pads = ()
        scale_changed = False
        if self._track_mode is TrackMode.MELODIC:
            scale_changed = self._refresh_scale(track_changed or mode_changed)
        else:
            self._scale = None
            self._scale_signature = None
            self._min_octave = 0
            self._max_octave = 0
            self._octave = 0
            self._picker_notes = ()
        self._refresh_clip_state()
        if self._recording and (
            self._track_mode is TrackMode.NONE
            or self._clip_state.kind not in (ClipKind.EMPTY, ClipKind.MIDI)
        ):
            self._stop_recording()
        if track_changed or mode_changed or scale_changed:
            self._active_selection = self._default_selection(self._track_mode)
        else:
            self._active_selection = self._preserved_selection()
        if track_changed or mode_changed:
            self._clear_transient_state()
        self._refresh_track = current_track
        self._refresh_slot = current_slot
        self._refresh_context()
        self._refresh_playback_state()
        self._render_pads()
        self._render_button_leds()
        self._refresh_display()
        self._report_refresh_errors()

    def _refresh_scale(self, reset_octave: bool) -> bool:
        try:
            root_note = self._backend.song_root_note()
        except Exception:
            root_note = 0
        try:
            intervals = tuple(self._backend.song_scale_intervals())
        except Exception:
            intervals = ()
        try:
            scale_name = self._backend.song_scale_name()
        except Exception:
            scale_name = ""
        signature = (root_note, scale_name, intervals)
        changed = signature != self._scale_signature or self._scale is None
        self._scale_signature = signature
        self._scale = resolve_scale(root_note, intervals)
        self._min_octave, self._max_octave = self._scale.octave_bounds()
        if reset_octave or changed:
            self._octave = self._clamp_octave(BASE_OCTAVE)
        else:
            self._octave = self._clamp_octave(self._octave)
        self._rebuild_picker_notes()
        return changed or reset_octave

    def _preserved_selection(self):
        current = self._active_selection
        if self._track_mode is TrackMode.NONE:
            return None
        if current is None:
            return self._default_selection(self._track_mode)
        if self._track_mode is TrackMode.DRUM:
            pad = self._drum_pad_at(current.pad_index)
            if pad is not None and pad.populated:
                return self._drum_selection(pad)
            return self._default_selection(self._track_mode)
        if self._track_mode is TrackMode.MELODIC:
            selection = self._selection_at(current.pad_index)
            if selection is not None:
                return selection
            return self._default_selection(self._track_mode)
        return None

    def _clear_transient_state(self) -> None:
        self._transient_display_value = None
        self._transient_expires_at = None
        self._last_transient_value = None

    def _report_refresh_errors(self) -> None:
        if self._track_mode is TrackMode.NONE:
            self._report_status(NO_TRACK_MODE_MESSAGE)
            return
        if self._pad_mode is PadMode.STEPS:
            if self._clip_state.kind is ClipKind.AUDIO:
                self._report_status(AUDIO_CLIP_MESSAGE)
            elif self._clip_state.kind is ClipKind.UNSUPPORTED:
                self._report_status(NON_MIDI_CLIP_MESSAGE)

    def _clamp_octave(self, octave: int) -> int:
        return max(self._min_octave, min(self._max_octave, octave))

    def _rebuild_picker_notes(self) -> None:
        if self._scale is None:
            self._picker_notes = ()
            return
        self._picker_notes = self._scale.picker_notes(self._octave)

    def _refresh_clip_state(self) -> None:
        try:
            state = self._backend.selected_clip_state()
        except Exception:
            state = SelectedClipState(ClipKind.NONE)
        self._clip_state = state
        try:
            pitches = self._backend.clip_pitches()
        except Exception:
            pitches = frozenset()
        self._clip_pitches = frozenset(pitches)

    def _drum_pad_at(self, index: int):
        for pad in self._drum_pads:
            if pad.index == index:
                return pad
        return None

    def _drum_selection(self, pad) -> ActiveSelection:
        return ActiveSelection(
            notes=(pad.note,),
            pad_index=pad.index,
            display_code=pad.index + 1,
        )

    def _melodic_note_at(self, index: int):
        if not 0 <= index < len(self._picker_notes):
            return None
        note = self._picker_notes[index]
        if not MIDI_MIN_NOTE <= note <= MIDI_MAX_NOTE:
            return None
        return note

    def _melodic_selection(self, index: int):
        note = self._melodic_note_at(index)
        if note is None or self._scale is None:
            return None
        return ActiveSelection(
            notes=(note,),
            pad_index=index,
            display_code=self._scale.degree_for_index(index),
        )

    def _chord_pad_count(self) -> int:
        if self._scale is None:
            return 0
        return min(self._scale.degree_count, CHORD_PAD_COUNT)

    def _chord_selection(self, index: int):
        if self._scale is None or not 0 <= index < self._chord_pad_count():
            return None
        return ActiveSelection(
            notes=self._scale.chord_voicing(
                index,
                self._octave,
                sevenths=self._chord_sevenths,
                inversion=self._chord_inversion,
            ),
            pad_index=index,
            display_code=index + 1,
        )

    def _selection_at(self, index: int):
        if self._picker_mode is MelodicPickerMode.CHORDS:
            return self._chord_selection(index)
        return self._melodic_selection(index)

    def _default_selection(self, track_mode: TrackMode):
        if track_mode is TrackMode.DRUM:
            populated = [pad for pad in self._drum_pads if pad.populated]
            if not populated:
                return None
            pad = min(populated, key=lambda item: item.note)
            return self._drum_selection(pad)
        if track_mode is TrackMode.MELODIC:
            return self._selection_at(0)
        return None

    def _pad_colour_for(self, index: int) -> PadColour:
        if self._track_mode is TrackMode.MELODIC:
            if self._picker_mode is MelodicPickerMode.CHORDS:
                return self._chord_pad_colour(index)
            return self._melodic_pad_colour(index)
        selection = self._active_selection
        if selection is None:
            return PadColour.OFF
        if self._track_mode is TrackMode.DRUM:
            pad = self._drum_pad_at(index)
            if pad is None or not pad.populated:
                return PadColour.OFF
            if index == selection.pad_index:
                return PadColour.BRIGHT_GREEN
            if pad.note in self._clip_pitches:
                return PadColour.DIM_GREEN
            return PadColour.DIM_BLUE
        return PadColour.OFF

    def _melodic_pad_colour(self, index: int) -> PadColour:
        note = self._melodic_note_at(index)
        if note is None:
            return PadColour.OFF
        selection = self._active_selection
        if selection is not None and index == selection.pad_index:
            return PadColour.BRIGHT_GREEN
        if note in self._clip_pitches:
            return PadColour.DIM_GREEN
        return PadColour.DIM_BLUE

    def _chord_is_present(self, selection) -> bool:
        for step in range(STEPS_PER_BAR):
            if self._step_is_on(
                self._clip_state.notes, selection, self._step_start(step)
            ):
                return True
        return False

    def _chord_pad_colour(self, index: int) -> PadColour:
        selection = self._chord_selection(index)
        if selection is None:
            return PadColour.OFF
        active = self._active_selection
        if active is not None and index == active.pad_index:
            return PadColour.BRIGHT_GREEN
        if self._chord_is_present(selection):
            return PadColour.DIM_GREEN
        return PadColour.DIM_BLUE

    def _step_start(self, index: int) -> float:
        return index * STEP_BEATS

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

    def _step_has_other_notes(self, notes, selection, index: int) -> bool:
        active_pitches = set(selection.notes)
        step_start = self._step_start(index)
        for note in notes:
            if note.pitch in active_pitches:
                continue
            if self._note_in_step_window(note, step_start):
                return True
        return False

    def _step_pad_colour(self, index: int) -> PadColour:
        # Precedence in Steps mode: held (cyan) > playhead > on (green) >
        # other-notes (dim blue-grey) > off.
        if index == self._held_step_index:
            return PadColour.CYAN
        if self._playhead_step is not None and index == self._playhead_step - 1:
            return PadColour.PLAYHEAD
        selection = self._active_selection
        state = self._clip_state
        if selection is None or state.kind is not ClipKind.MIDI:
            return PadColour.OFF
        step_start = self._step_start(index)
        if self._step_is_on(state.notes, selection, step_start):
            return PadColour.BRIGHT_GREEN
        if self._step_has_other_notes(state.notes, selection, index):
            return PadColour.DIM_BLUE_GREY
        return PadColour.OFF

    def _render_pads(self) -> None:
        for index in range(PAD_COUNT):
            if self._pad_mode is PadMode.STEPS:
                colour = self._step_pad_colour(index)
            else:
                colour = self._pad_colour_for(index)
            self._pad_colours[index] = colour
            self._surface.set_pad_colour(index, colour)

    def _render_button_leds(self) -> None:
        self._button_leds["BROWSE"] = (
            LedState.BRIGHT if self._pad_mode is PadMode.STEPS else LedState.OFF
        )
        self._button_leds["TYPE"] = self._type_led_state()
        self._button_leds["S1"] = (
            LedState.BRIGHT if self._chord_sevenths else LedState.OFF
        )
        self._button_leds["CAPTURE"] = (
            LedState.BRIGHT if self._recording else LedState.OFF
        )
        self._button_leds["SYNC"] = (
            LedState.BRIGHT
            if self._read_backend_flag("song_is_playing")
            else LedState.OFF
        )
        for name in BUTTON_NAMES:
            state = self._button_leds[name]
            self._surface.set_button_led(name, state)

    def _refresh_sync_led(self) -> None:
        playing = self._read_backend_flag("song_is_playing")
        expected = LedState.BRIGHT if playing else LedState.OFF
        if self._button_leds.get("SYNC") == expected:
            return
        self._render_button_leds()

    def refresh_transport_led(self) -> None:
        """Update the SYNC LED immediately for out-of-band transport changes."""
        self._refresh_sync_led()

    def _type_led_state(self) -> LedState:
        if (
            self._track_mode is TrackMode.MELODIC
            and self._picker_mode is MelodicPickerMode.CHORDS
        ):
            return LedState.BRIGHT
        return LedState.OFF

    def _on_pad_press(self, index: int) -> None:
        if not 0 <= index < PAD_COUNT:
            return
        if self._pad_mode is PadMode.STEPS:
            self._held_step_index = index
            self._held_step_target = None
            self._toggle_step(index)
            self._capture_held_step_target(index)
            self._render_pads()
            return
        if index in self._held_pads:
            return
        if self._track_mode is TrackMode.DRUM:
            pad = self._drum_pad_at(index)
            if pad is None or not pad.populated:
                self._report_status(EMPTY_DRUM_PAD_MESSAGE)
                return
            selection = self._drum_selection(pad)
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
        if self._bridge is None:
            self._report_missing_bridge(log=False)
            return
        for note in selection.notes:
            self._bridge.send_note_on(note, velocity=PAD_VELOCITY, channel=0)
        self._held_pads[index] = selection.notes

    def _on_pad_release(self, index: int) -> None:
        if self._pad_mode is PadMode.STEPS and self._held_step_index == index:
            self._held_step_index = None
            self._held_step_target = None
            self._render_pads()
        notes = self._held_pads.pop(index, None)
        if notes is None or self._bridge is None:
            return
        for note in notes:
            self._bridge.send_note_off(note, channel=0)

    def _on_button_press(self, name: str) -> None:
        if name == "BROWSE":
            self._toggle_pad_mode()
        elif name == "CAPTURE":
            self._toggle_recording()
        elif name == "QUANT":
            self._cycle_record_quantization()
        elif name == "TYPE":
            self._toggle_picker_mode()
        elif name == "S3":
            self._change_bank(-1)
        elif name == "S4":
            self._change_bank(1)
        elif name == "S1":
            self._toggle_chord_seventh()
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
        if self._read_backend_flag("song_is_playing"):
            requested = self._call_backend("stop_playing")
        else:
            requested = self._call_backend("start_playing")
        if not requested:
            self._report_status(TRANSPORT_FAILED_MESSAGE)
        self._refresh_playback_state()
        self._refresh_sync_led()
        if self._pad_mode is PadMode.STEPS:
            self._render_pads()
        self._refresh_display()

    def _undo_last_action(self) -> None:
        if not self._call_backend("undo"):
            self._report_status(UNDO_FAILED_MESSAGE)
            return
        self._held_step_index = None
        self._held_step_target = None
        self._refresh_clip_state()
        self._refresh_playback_state()
        self._render_pads()
        self._refresh_display()

    def _call_backend(self, method_name: str) -> bool:
        try:
            result = getattr(self._backend, method_name)()
        except Exception:
            return False
        return result is not False

    def _cycle_armed_step_parameter(self) -> None:
        self._armed_step_parameter = next_step_parameter(
            self._armed_step_parameter, self._track_mode
        )
        self._show_display(
            STEP_PARAMETER_CODES[self._armed_step_parameter]
        )

    def _in_chords_submode(self) -> bool:
        return (
            self._track_mode is TrackMode.MELODIC
            and self._pad_mode is PadMode.SELECT
            and self._picker_mode is MelodicPickerMode.CHORDS
        )

    def _toggle_chord_seventh(self) -> None:
        if not self._in_chords_submode():
            self._report_status(MODIFIER_UNAVAILABLE_MESSAGE)
            return
        self._chord_sevenths = not self._chord_sevenths
        self._refresh_active_chord_voicing()
        self._render_pads()
        self._render_button_leds()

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

    def _refresh_active_chord_voicing(self) -> None:
        current = self._active_selection
        pad_index = current.pad_index if current is not None else 0
        selection = self._chord_selection(pad_index)
        if selection is None:
            selection = self._selection_at(0)
        if selection is not None:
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

    def _toggle_pad_mode(self) -> None:
        self._held_step_index = None
        self._held_step_target = None
        if self._pad_mode is PadMode.SELECT:
            if self._recording:
                self._stop_recording()
            self._pad_mode = PadMode.STEPS
            self._button_leds["BROWSE"] = LedState.BRIGHT
            self._refresh_clip_state()
            if self._clip_state.kind is ClipKind.AUDIO:
                self._report_status(AUDIO_CLIP_MESSAGE)
            elif self._clip_state.kind is ClipKind.UNSUPPORTED:
                self._report_status(NON_MIDI_CLIP_MESSAGE)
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

    def _cycle_record_quantization(self) -> None:
        index = RECORD_QUANTIZATION_CYCLE.index(self._record_quantization)
        self._record_quantization = RECORD_QUANTIZATION_CYCLE[
            (index + 1) % len(RECORD_QUANTIZATION_CYCLE)
        ]
        self._show_display(
            RECORD_QUANTIZATION_DISPLAY_CODES[self._record_quantization]
        )
        if self._recording:
            if not self._write_song_recording_quantization(
                self._record_quantization
            ):
                self._report_status(RECORD_FAILED_MESSAGE)

    def _toggle_recording(self) -> None:
        if self._pad_mode is PadMode.STEPS:
            self._report_status(RECORD_STEPS_MODE_MESSAGE)
            return
        if self._recording:
            self._stop_recording()
        else:
            self._begin_recording()

    def _begin_recording(self) -> None:
        self._refresh_clip_state()
        if self._track_mode is TrackMode.NONE or self._clip_state.kind not in (
            ClipKind.EMPTY,
            ClipKind.MIDI,
        ):
            self._report_status(RECORD_UNAVAILABLE_MESSAGE)
            return
        try:
            track = self._backend.selected_track()
        except Exception:
            track = None
        try:
            slot = self._backend.selected_clip_slot()
        except Exception:
            slot = None
        if track is None or slot is None:
            self._report_status(RECORD_UNAVAILABLE_MESSAGE)
            return
        try:
            previous = self._backend.song_recording_quantization()
        except Exception:
            previous = None
        if previous is None:
            self._report_status(RECORD_FAILED_MESSAGE)
            return
        if not self._set_selected_track_armed():
            self._report_status(RECORD_FAILED_MESSAGE)
            return
        if not self._write_song_recording_quantization(self._record_quantization):
            self._report_status(RECORD_FAILED_MESSAGE)
            return
        if not self._set_session_record(True):
            self._write_song_recording_quantization(previous)
            self._report_status(RECORD_FAILED_MESSAGE)
            return
        if not self._start_slot_recording():
            self._set_session_record(False)
            self._write_song_recording_quantization(previous)
            self._report_status(RECORD_FAILED_MESSAGE)
            return
        self._recording = True
        self._previous_record_quantization = previous
        self._record_context_track = track
        self._record_context_slot = slot
        self._refresh_clip_state()
        self._render_button_leds()
        if self._bridge is None:
            self._report_missing_bridge(log=True)

    def _stop_recording(self) -> None:
        if not self._recording:
            return
        previous = self._previous_record_quantization
        self._recording = False
        self._previous_record_quantization = None
        self._record_context_track = None
        self._record_context_slot = None
        session_ok = self._set_session_record(False)
        quant_ok = self._write_song_recording_quantization(previous)
        if not (session_ok and quant_ok):
            self._report_status(RECORD_FAILED_MESSAGE)
        self._render_button_leds()

    def _handle_record_context_change(self) -> None:
        if not self._recording:
            return
        try:
            track = self._backend.selected_track()
        except Exception:
            track = None
        try:
            slot = self._backend.selected_clip_slot()
        except Exception:
            slot = None
        if (
            track != self._record_context_track
            or slot != self._record_context_slot
        ):
            self._stop_recording()

    def _set_selected_track_armed(self) -> bool:
        try:
            return bool(self._backend.set_selected_track_armed(True))
        except Exception:
            return False

    def _set_session_record(self, enabled: bool) -> bool:
        try:
            return bool(self._backend.set_song_session_record(enabled))
        except Exception:
            return False

    def _write_song_recording_quantization(self, quantization) -> bool:
        if quantization is None:
            return True
        try:
            return bool(
                self._backend.set_song_recording_quantization(quantization)
            )
        except Exception:
            return False

    def _start_slot_recording(self) -> bool:
        try:
            return bool(self._backend.start_recording_into_selected_slot())
        except Exception:
            return False

    @contextmanager
    def _undo_transaction(self):
        started = False
        try:
            result = self._backend.begin_undo_step()
            started = result is not False
        except Exception:
            started = False
        try:
            yield
        finally:
            if started:
                try:
                    self._backend.end_undo_step()
                except Exception:
                    pass

    def _toggle_step(self, index: int) -> None:
        self._refresh_clip_state()
        state = self._clip_state
        if state.kind is ClipKind.AUDIO:
            self._report_status(AUDIO_CLIP_MESSAGE)
            return
        if state.kind is ClipKind.UNSUPPORTED:
            self._report_status(NON_MIDI_CLIP_MESSAGE)
            return
        selection = self._active_selection
        if selection is None or state.kind is ClipKind.NONE:
            self._report_status(NO_TARGET_CLIP_MESSAGE)
            return
        step_start = self._step_start(index)
        edited = False
        toggled_on = False
        with self._undo_transaction():
            if state.kind is ClipKind.EMPTY:
                if not self._create_target_clip():
                    return
                self._refresh_clip_state()
                state = self._clip_state
                if state.kind is not ClipKind.MIDI:
                    self._report_status(CLIP_CREATE_FAILED_MESSAGE)
                    return
            elif state.kind is not ClipKind.MIDI:
                self._report_status(NO_TARGET_CLIP_MESSAGE)
                return
            if self._step_is_on(state.notes, selection, step_start):
                edited = self._remove_step_notes(selection, step_start)
                toggled_on = False
            else:
                edited = self._add_step_notes(selection, step_start)
                toggled_on = True
            self._refresh_clip_state()
        self._render_pads()
        if edited and toggled_on:
            self._audition_selection(selection)

    def _create_target_clip(self) -> bool:
        try:
            created = bool(self._backend.create_clip(BAR_BEATS))
        except Exception:
            created = False
        if not created:
            self._report_status(CLIP_CREATE_FAILED_MESSAGE)
        return created

    def _add_step_notes(self, selection, step_start: float) -> bool:
        existing_pitches = {
            note.pitch
            for note in self._clip_state.notes
            if self._note_in_step_window(note, step_start)
        }
        pitches = [
            pitch for pitch in selection.notes if pitch not in existing_pitches
        ]
        notes = [
            ClipNote(
                pitch=pitch,
                start_time=step_start,
                duration=STEP_BEATS,
                velocity=PAD_VELOCITY,
            )
            for pitch in pitches
        ]
        if not notes:
            return True
        try:
            edited = bool(self._backend.add_clip_notes(notes))
        except Exception:
            edited = False
        if not edited:
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
        return edited

    def _remove_step_notes(self, selection, step_start: float) -> bool:
        matched = self._step_selection_notes(
            self._clip_state.notes, selection, step_start
        )
        edited = True
        for note in matched:
            try:
                removed = bool(
                    self._backend.remove_clip_notes(
                        note.pitch, note.start_time, STEP_MATCH_TOLERANCE
                    )
                )
            except Exception:
                removed = False
            if not removed:
                edited = False
        if not edited:
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
        return edited

    def _audition_selection(self, selection) -> None:
        if self._bridge is None:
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
            if self._held_step_index is not None:
                self._edit_held_step(delta)
                return
            self._cycle_steps_selection(delta)
            return
        if self._track_mode is TrackMode.DRUM:
            self._cycle_drum_pad(delta)
            return
        if self._track_mode is TrackMode.MELODIC:
            self._shift_octave(delta)
            return
        self._report_status(NO_TRACK_MODE_MESSAGE)

    def _capture_held_step_target(self, index: int) -> None:
        self._held_step_target = None
        selection = self._active_selection
        if selection is None:
            return
        if self._clip_state.kind is not ClipKind.MIDI:
            return
        notes = self._step_selection_notes(
            self._clip_state.notes, selection, self._step_start(index)
        )
        if not notes:
            return
        matched_pitches = {note.pitch for note in notes}
        if not set(selection.notes).issubset(matched_pitches):
            return
        self._held_step_target = HeldStepTarget(
            step_index=index,
            notes=notes,
            root_pitch=self._selection_root_pitch(selection),
        )

    def _selection_root_pitch(self, selection) -> int | None:
        if self._track_mode is not TrackMode.MELODIC or self._scale is None:
            return None
        if self._picker_mode is MelodicPickerMode.CHORDS:
            return self._scale.chord_notes(selection.pad_index, self._octave)[0]
        if selection.notes:
            return selection.notes[0]
        return None

    def _edit_held_step(self, delta: int) -> None:
        target = self._held_step_target
        if target is None or target.step_index != self._held_step_index:
            self._report_status(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return
        parameter = self._armed_step_parameter
        if parameter is StepParameter.VELOCITY:
            self._edit_held_step_velocity(target, delta)
        elif parameter is StepParameter.GATE:
            self._edit_held_step_gate(target, delta)
        elif parameter is StepParameter.PITCH:
            self._edit_held_step_pitch(target, delta)
        elif parameter is StepParameter.NUDGE:
            self._edit_held_step_nudge(target, delta)

    def _edit_held_step_velocity(self, target: HeldStepTarget, delta: int) -> None:
        current = target.notes[0].velocity
        value = clamp_velocity(current + delta)
        if value == current:
            self._show_display(value)
            return
        updated_notes = tuple(
            replace(note, velocity=value) for note in target.notes
        )
        if self._apply_held_step_update(target, updated_notes, target.root_pitch):
            self._show_display(value)
        else:
            self._show_display(current)

    def _edit_held_step_gate(self, target: HeldStepTarget, delta: int) -> None:
        current = gate_steps_from_duration(target.notes[0].duration)
        steps = clamp_gate_steps(current + delta)
        if steps == current:
            self._show_display(steps)
            return
        duration = gate_duration(steps)
        updated_notes = tuple(
            replace(note, duration=duration) for note in target.notes
        )
        if self._apply_held_step_update(target, updated_notes, target.root_pitch):
            self._show_display(steps)
        else:
            self._show_display(current)

    def _edit_held_step_nudge(self, target: HeldStepTarget, delta: int) -> None:
        step_start = self._step_start(target.step_index)
        current = nudge_from_start(target.notes[0].start_time, step_start)
        nudge = clamp_nudge(current + delta)
        if nudge == current:
            self._show_display(nudge)
            return
        start_time = nudge_start_time(step_start, nudge)
        updated_notes = tuple(
            replace(note, start_time=start_time) for note in target.notes
        )
        if self._apply_held_step_update(target, updated_notes, target.root_pitch):
            self._show_display(nudge)
        else:
            self._show_display(current)

    def _edit_held_step_pitch(self, target: HeldStepTarget, delta: int) -> None:
        scale = self._scale
        if (
            self._track_mode is not TrackMode.MELODIC
            or scale is None
            or target.root_pitch is None
        ):
            return
        current_root = target.root_pitch
        current_degree = scale.degree_for_pitch(current_root)
        new_root = scale.transpose_pitch(current_root, delta)
        new_pitches = scale.transpose_pitches(
            tuple(note.pitch for note in target.notes), delta
        )
        if new_root is None or new_pitches is None:
            if current_degree is not None:
                self._show_display(current_degree)
            return
        new_degree = scale.degree_for_pitch(new_root)
        updated_notes = tuple(
            replace(note, pitch=new_pitch)
            for note, new_pitch in zip(target.notes, new_pitches)
        )
        if self._apply_held_step_update(target, updated_notes, new_root):
            if new_degree is not None:
                self._show_display(new_degree)
        elif current_degree is not None:
            self._show_display(current_degree)

    def _apply_held_step_update(
        self,
        target: HeldStepTarget,
        updated_notes: tuple[ClipNote, ...],
        root_pitch: int | None,
    ) -> bool:
        updates = [
            ClipNoteUpdate(
                note_id=note.note_id,
                original_pitch=note.pitch,
                original_start_time=note.start_time,
                pitch=new_note.pitch,
                start_time=new_note.start_time,
                duration=new_note.duration,
                velocity=new_note.velocity,
            )
            for note, new_note in zip(target.notes, updated_notes)
        ]
        updated = False
        with self._undo_transaction():
            try:
                updated = bool(
                    self._backend.update_clip_notes(
                        updates, STEP_MATCH_TOLERANCE
                    )
                )
            except Exception:
                updated = False
        if not updated:
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
            return False
        self._held_step_target = HeldStepTarget(
            step_index=target.step_index,
            notes=updated_notes,
            root_pitch=root_pitch,
        )
        self._refresh_clip_state()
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
        if self._picker_mode is MelodicPickerMode.CHORDS:
            count = self._chord_pad_count()
        else:
            count = len(self._picker_notes)
        index = self._cycled_pad_index(count, delta)
        if index is None:
            self._report_status(NO_ACTIVE_SELECTION_MESSAGE)
            return
        selection = self._selection_at(index)
        if selection is None:
            self._report_status(NO_ACTIVE_SELECTION_MESSAGE)
            return
        self._active_selection = selection
        self._render_pads()
        self._show_display(selection.display_code)

    def _cycled_pad_index(self, count: int, delta: int):
        if count <= 0:
            return None
        current = (
            self._active_selection.pad_index
            if self._active_selection is not None
            else None
        )
        if current is not None and 0 <= current < count:
            return (current + delta) % count
        return 0 if delta > 0 else count - 1

    def _shift_octave(self, delta: int) -> None:
        if self._scale is None:
            self._report_status(NO_TRACK_MODE_MESSAGE)
            return
        self._octave = self._clamp_octave(self._octave + delta)
        self._rebuild_picker_notes()
        current = self._active_selection
        pad_index = current.pad_index if current is not None else 0
        selection = self._selection_at(pad_index)
        if selection is not None:
            self._active_selection = selection
        self._render_pads()
        self._show_display(self._octave)

    def _cycle_drum_pad(self, delta: int) -> None:
        populated = [pad for pad in self._drum_pads if pad.populated]
        if not populated:
            self._report_status(NO_DRUM_VOICES_MESSAGE)
            return
        positions = [pad.index for pad in populated]
        current = (
            self._active_selection.pad_index
            if self._active_selection is not None
            else None
        )
        if current in positions:
            position = (positions.index(current) + delta) % len(populated)
        else:
            position = 0 if delta > 0 else -1
        selection = self._drum_selection(populated[position])
        self._active_selection = selection
        self._refresh_context()
        self._render_pads()
        self._show_display(selection.display_code)

    def _bank_count(self) -> int:
        if self._context_device is None:
            return 0
        parameter_count = len(self._context_parameters)
        if parameter_count <= 0:
            return 0
        return (parameter_count + PARAMETER_BANK_SIZE - 1) // PARAMETER_BANK_SIZE

    def _refresh_context(self) -> None:
        try:
            track = self._backend.selected_track()
        except Exception:
            track = None
        if self._track_mode is TrackMode.DRUM:
            pad_index = (
                self._active_selection.pad_index
                if self._active_selection is not None
                else None
            )
            try:
                device = (
                    self._backend.drum_pad_device(pad_index)
                    if pad_index is not None
                    else None
                )
            except Exception:
                device = None
        elif self._track_mode is TrackMode.MELODIC:
            try:
                device = self._backend.selected_device()
            except Exception:
                device = None
        else:
            device = None
        try:
            parameters = (
                tuple(self._backend.device_parameters(device))
                if device is not None
                else ()
            )
        except Exception:
            parameters = ()
        if track != self._context_track or device != self._context_device:
            self._bank_index = 0
            self._reset_pickup()
        self._context_track = track
        self._context_device = device
        self._context_parameters = parameters
        bank_count = self._bank_count()
        if self._bank_index >= bank_count:
            self._bank_index = max(0, bank_count - 1)
            self._reset_pickup()

    def _reset_pickup(self) -> None:
        self._control_latched = [False] * CONTROL_COUNT

    def _change_bank(self, delta: int) -> None:
        self._refresh_context()
        bank_count = self._bank_count()
        if bank_count <= 1:
            self._report_status(NO_BANK_MESSAGE)
            return
        self._bank_index = (self._bank_index + delta) % bank_count
        self._reset_pickup()
        self._show_display(self._bank_index + 1)

    def _on_knob_value(self, index: int, value: int) -> None:
        if not 0 <= index < KNOB_INDEX_COUNT:
            return
        self._on_control_value(index, value)

    def _on_fader_value(self, index: int, value: int) -> None:
        if not 0 <= index < KNOB_INDEX_COUNT:
            return
        self._on_control_value(KNOB_INDEX_COUNT + index, value)

    def _on_control_value(self, control_index: int, raw_value) -> None:
        if not 0 <= control_index < CONTROL_COUNT:
            return
        try:
            cc = int(raw_value)
        except (TypeError, ValueError):
            return
        cc = max(0, min(MIDI_CC_MAX, cc))
        previous_cc = self._control_positions[control_index]
        self._control_positions[control_index] = cc
        self._refresh_context()
        parameter = self._parameter_for_control(control_index)
        if parameter is None:
            self._report_status(NO_CONTEXT_DEVICE_MESSAGE)
            return
        low, high = _parameter_range(parameter)
        if high <= low:
            self._control_latched[control_index] = True
            self._write_parameter(parameter, low)
            return
        if not self._control_latched[control_index]:
            target_cc = _parameter_position_cc(parameter, low, high)
            if not _control_catches(
                previous_cc, cc, target_cc, PICKUP_CATCH_THRESHOLD_CC
            ):
                return
            self._control_latched[control_index] = True
            return
        self._write_parameter(
            parameter, _cc_to_parameter_value(cc, low, high)
        )

    def _parameter_for_control(self, control_index: int):
        if not self._context_parameters:
            return None
        parameter_index = (
            self._bank_index * PARAMETER_BANK_SIZE + control_index
        )
        if not 0 <= parameter_index < len(self._context_parameters):
            return None
        return self._context_parameters[parameter_index]

    def _write_parameter(self, parameter: DeviceParameter, value: float) -> None:
        try:
            written = bool(
                self._backend.set_device_parameter(
                    self._context_device, parameter.index, value
                )
            )
        except Exception:
            written = False
        if not written:
            self._report_status(PARAMETER_WRITE_FAILED_MESSAGE)

    def _refresh_playback_state(self) -> None:
        song_playing = self._read_backend_flag("song_is_playing")
        step = None
        clip_playing = False
        if song_playing:
            if self._read_backend_flag("selected_clip_is_playing"):
                clip_playing = True
                position = self._read_backend_number(
                    "selected_clip_playing_position"
                )
            else:
                position = self._read_backend_number("song_current_time")
            step = _step_number_at_position(position)
        self._transport_step = step
        if (
            clip_playing
            and step is not None
            and self._track_mode is not TrackMode.NONE
            and self._clip_state.kind is ClipKind.MIDI
        ):
            self._playhead_step = step
        else:
            self._playhead_step = None

    def _read_backend_flag(self, method_name: str) -> bool:
        try:
            value = getattr(self._backend, method_name)()
        except Exception:
            return False
        return bool(value)

    def _read_backend_number(self, method_name: str) -> float:
        try:
            value = float(getattr(self._backend, method_name)())
        except Exception:
            return 0.0
        if value != value or value in (float("inf"), float("-inf")):
            return 0.0
        return value

    def _now(self) -> float:
        try:
            return float(self._clock())
        except Exception:
            return 0.0

    def _show_display(self, value) -> None:
        self._transient_display_value = value
        self._transient_expires_at = self._now() + DISPLAY_TRANSIENT_SECONDS
        self._last_transient_value = value
        self._display_value = value
        self._surface.show_display(value)

    def _refresh_display(self) -> None:
        self._expire_transient_display()
        value = self._idle_or_transient_display()
        if value != self._display_value:
            self._display_value = value
            self._surface.show_display(value)

    def _expire_transient_display(self) -> None:
        if self._transient_display_value is None:
            return
        if self._now() >= self._transient_expires_at:
            self._transient_display_value = None
            self._transient_expires_at = None

    def _idle_or_transient_display(self):
        if self._transient_display_value is not None:
            return self._transient_display_value
        if self._transport_step is not None:
            return self._transport_step
        if self._last_transient_value is not None:
            return self._last_transient_value
        return self._display_value

    def _report_missing_bridge(self, log: bool) -> None:
        self._report_status(MISSING_BRIDGE_MESSAGE, log=log)

    def _report_status(self, message: str, log: bool = True) -> None:
        self._status_message = message
        if log:
            self._log_message(message)
        self._surface.show_status(message)


def _step_number_at_position(position) -> int:
    """Map a beat position to a 1-based step 1..16 on the first-bar grid.

    Steps are 1/16 notes over the first 4 beats (bar). Positions wrap modulo
    4 beats so looping or longer clips repeat the 16-step playhead.
    """
    try:
        beats = float(position)
    except (TypeError, ValueError):
        beats = 0.0
    if beats != beats or beats in (float("inf"), float("-inf")):
        beats = 0.0
    wrapped = beats % BAR_BEATS
    index = int(wrapped / STEP_BEATS)
    return max(0, min(STEPS_PER_BAR - 1, index)) + 1


def _parameter_range(parameter: DeviceParameter) -> tuple[float, float]:
    low = min(parameter.min, parameter.max)
    high = max(parameter.min, parameter.max)
    return low, high


def _parameter_position_cc(
    parameter: DeviceParameter, low: float, high: float
) -> float:
    span = high - low
    if span <= 0:
        return 0.0
    normalized = (parameter.value - low) / span
    normalized = max(0.0, min(1.0, normalized))
    return normalized * MIDI_CC_MAX


def _control_catches(
    previous_cc, cc: int, target_cc: float, threshold: float
) -> bool:
    if abs(cc - target_cc) <= threshold:
        return True
    if previous_cc is None or previous_cc == cc:
        return False
    low = min(previous_cc, cc)
    high = max(previous_cc, cc)
    return low <= target_cc <= high


def _cc_to_parameter_value(cc: int, low: float, high: float) -> float:
    return low + (cc / float(MIDI_CC_MAX)) * (high - low)
