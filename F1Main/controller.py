"""Pure-Python F1 Sequencer controller."""

import math
import time
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum

from .backend import (
    BAR_BEATS,
    STEP_BEATS,
    STEPS_PER_BAR,
    ClipKind,
    ClipNote,
    ClipNoteUpdate,
    RecordQuantization,
    SelectedClipState,
    TrackMode,
)
from .control_map import BUTTON_NAMES, PAD_COUNT, flip_pad_rows
from .device_controls import (
    NO_BANK_MESSAGE,
    NO_CONTEXT_DEVICE_MESSAGE,
    PARAMETER_WRITE_FAILED_MESSAGE,
    DeviceControls,
)
from .display import DISPLAY_TRANSIENT_SECONDS, DisplayState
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
from .playback import step_number_at_position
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
    MAX_CHORD_INVERSION,
    MIDI_MAX_NOTE,
    MIDI_MIN_NOTE,
    resolve_scale,
)
from .step_editing import (
    STEP_PARAMETER_CODES,
    HeldStepTarget,
    StepParameter,
    edit_held_step,
    next_step_parameter,
)

PAD_VELOCITY = 100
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
TRANSPORT_FAILED_MESSAGE = "F1Main: failed to toggle Song transport"
UNDO_FAILED_MESSAGE = "F1Main: failed to undo the last action"
NO_TRACK_MODE_MESSAGE = (
    "F1Main: selected track has no MIDI instrument (audio or empty track)"
)
NO_DRUM_VOICES_MESSAGE = "F1Main: Drum Rack has no populated pads"
EMPTY_DRUM_PAD_MESSAGE = "F1Main: drum pad is empty"
NO_ACTIVE_SELECTION_MESSAGE = "F1Main: no active selection"
TYPE_UNAVAILABLE_MESSAGE = "F1Main: TYPE requires Melodic Select mode"
MODIFIER_UNAVAILABLE_MESSAGE = (
    "F1Main: S1/S2 require Melodic Chords Select mode"
)
STEP_PARAMETER_NO_TARGET_MESSAGE = "F1Main: no held step notes to edit"


def _clip_kind_status(kind: ClipKind) -> str | None:
    if kind is ClipKind.AUDIO:
        return AUDIO_CLIP_MESSAGE
    if kind is ClipKind.UNSUPPORTED:
        return NON_MIDI_CLIP_MESSAGE
    return None


@dataclass(frozen=True)
class ActiveSelection:
    notes: tuple[int, ...]
    pad_index: int
    display_code: int | None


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
        clock = clock if clock is not None else time.monotonic
        self._display = DisplayState(self._surface, clock)
        self._recording_session = RecordingSession(backend)
        self._device_controls = DeviceControls(backend)
        self._track_mode = TrackMode.NONE
        self._pad_mode = PadMode.SELECT
        self._picker_mode = MelodicPickerMode.NOTES
        self._chord_sevenths = False
        self._chord_inversion = 0
        self._drum_pads = ()
        self._clip_notes_full = ()
        self._clip_pitches = frozenset()
        self._scale = None
        self._min_octave = 0
        self._max_octave = 0
        self._octave = BASE_OCTAVE
        self._picker_notes = ()
        self._active_selection = None
        self._clip_state = SelectedClipState(ClipKind.NONE)
        self._transport_step = None
        self._playhead_step = None
        self._status_message = None
        self._pad_colours = [PadColour.OFF] * PAD_COUNT
        self._button_leds = {name: LedState.OFF for name in BUTTON_NAMES}
        self._held_pads = {}
        self._held_step_index = None
        self._held_step_target = None
        self._removed_step_target = None
        self._armed_step_parameter = StepParameter.VELOCITY
        self._refresh_track = None
        self._refresh_slot = None
        self._scale_signature = None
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
        return self._recording_session.recording

    @property
    def record_quantization(self) -> RecordQuantization:
        return self._recording_session.quantization

    @property
    def picker_mode(self) -> MelodicPickerMode:
        return self._picker_mode

    @property
    def active_selection(self):
        return self._active_selection

    @property
    def clip_kind(self) -> ClipKind:
        return self._clip_state.kind

    @property
    def bridge_available(self) -> bool:
        return self._bridge is not None

    @property
    def display_value(self):
        return self._display.value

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
        return self._device_controls.bank_number

    @property
    def bank_count(self) -> int:
        return self._device_controls.bank_count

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

    def release_all(self) -> None:
        held = self._held_pads
        self._held_pads = {}
        self._held_step_index = None
        self._held_step_target = None
        self._removed_step_target = None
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
        observed_mode = safe_call(self._backend.selected_track_mode)
        if (
            isinstance(observed_mode, TrackMode)
            and observed_mode is not self._track_mode
        ):
            self._refresh_state()
            return
        previous_playhead = self._playhead_step
        self._refresh_playback_state()
        self._refresh_sync_led()
        if self._playhead_step != previous_playhead and self._pad_mode is PadMode.STEPS:
            self._render_pads()
        self._refresh_display()

    def _current_track_mode(self) -> TrackMode:
        mode = safe_call(self._backend.selected_track_mode)
        return mode if isinstance(mode, TrackMode) else self._track_mode

    def _refresh_state(self) -> None:
        current_track = safe_call(self._backend.selected_track)
        current_slot = safe_call(self._backend.selected_clip_slot)
        track_changed = current_track != self._refresh_track
        mode_before = self._track_mode
        self._handle_record_context_change()
        self._held_step_index = None
        self._held_step_target = None
        self._removed_step_target = None
        self._track_mode = self._current_track_mode()
        mode_changed = self._track_mode is not mode_before
        if (
            self._track_mode is TrackMode.DRUM
            and self._armed_step_parameter is StepParameter.PITCH
        ):
            self._armed_step_parameter = StepParameter.VELOCITY
        if self._track_mode is TrackMode.DRUM:
            self._drum_pads = safe_call(
                lambda: tuple(self._backend.drum_pads()), default=()
            )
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
        if self._recording_session.recording and (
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
        root_note = safe_call(self._backend.song_root_note, default=0)
        intervals = safe_call(
            lambda: tuple(self._backend.song_scale_intervals()), default=()
        )
        scale_name = safe_call(self._backend.song_scale_name, default="")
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
            if pad is not None:
                return self._drum_selection(pad)
            return self._default_selection(self._track_mode)
        if self._track_mode is TrackMode.MELODIC:
            selection = self._selection_at(current.pad_index)
            if selection is not None:
                return selection
            return self._default_selection(self._track_mode)
        return None

    def _clear_transient_state(self) -> None:
        self._display.clear_transient()

    def _report_refresh_errors(self) -> None:
        if self._track_mode is TrackMode.NONE:
            self._report_status(NO_TRACK_MODE_MESSAGE)
            return
        if self._pad_mode is PadMode.STEPS:
            message = _clip_kind_status(self._clip_state.kind)
            if message is not None:
                self._report_status(message)

    def _clamp_octave(self, octave: int) -> int:
        return max(self._min_octave, min(self._max_octave, octave))

    def _rebuild_picker_notes(self) -> None:
        if self._scale is None:
            self._picker_notes = ()
            return
        self._picker_notes = self._scale.picker_notes(self._octave)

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
        span = state.length if state.length > 0 else BAR_BEATS
        notes = safe_call(
            lambda: tuple(self._backend.read_clip_notes(0.0, span)),
            default=(),
        )
        return notes or ()

    def _drum_pad_at(self, index: int):
        for pad in self._drum_pads:
            if pad.index == index:
                return pad
        return None

    def _drum_selection(self, pad) -> ActiveSelection:
        notes = (pad.note,) if pad.populated else ()
        return ActiveSelection(
            notes=notes,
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
        notes = self._clip_notes_full
        if not notes:
            return False
        span = self._clip_state.length if self._clip_state.length > 0 else BAR_BEATS
        step_count = max(STEPS_PER_BAR, int(math.ceil(span / STEP_BEATS)))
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

    def _step_has_notes(self, notes, index: int) -> bool:
        step_start = self._step_start(index)
        return any(
            self._note_in_step_window(note, step_start) for note in notes
        )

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
        if self._step_has_notes(state.notes, index):
            return PadColour.DIM_BLUE_GREY
        return PadColour.OFF

    def _render_pads(self) -> None:
        for logical_index in range(PAD_COUNT):
            if self._pad_mode is PadMode.STEPS:
                colour = self._step_pad_colour(logical_index)
                physical_index = flip_pad_rows(logical_index)
            else:
                colour = self._pad_colour_for(logical_index)
                physical_index = logical_index
            if self._pad_colours[physical_index] == colour:
                continue
            self._pad_colours[physical_index] = colour
            self._surface.set_pad_colour(physical_index, colour)

    def _render_button_leds(self) -> None:
        self._button_leds["BROWSE"] = (
            LedState.BRIGHT if self._pad_mode is PadMode.STEPS else LedState.OFF
        )
        self._button_leds["TYPE"] = self._type_led_state()
        self._button_leds["S1"] = (
            LedState.BRIGHT if self._chord_sevenths else LedState.OFF
        )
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
        playing = safe_bool(self._backend.song_is_playing)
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
            self._removed_step_target = None
            toggled_on = self._toggle_step(index)
            if toggled_on:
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
            self._removed_step_target = None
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
        if not safe_bool(self._backend.undo):
            self._report_status(UNDO_FAILED_MESSAGE)
            return
        self._held_step_index = None
        self._held_step_target = None
        self._removed_step_target = None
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
        self._removed_step_target = None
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
        self._refresh_clip_state()
        if not self._recording_session.begin(
            self._track_mode, self._clip_state, self._report_status
        ):
            return
        self._refresh_clip_state()
        self._render_button_leds()
        if self._bridge is None:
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

    def _toggle_step(self, index: int) -> bool:
        self._refresh_clip_state()
        state = self._clip_state
        message = _clip_kind_status(state.kind)
        if message is not None:
            self._report_status(message)
            return False
        selection = self._active_selection
        if (
            selection is None
            or not selection.notes
            or state.kind is ClipKind.NONE
        ):
            self._report_status(NO_TARGET_CLIP_MESSAGE)
            return False
        step_start = self._step_start(index)
        edited = False
        toggled_on = False
        with self._undo_transaction():
            if state.kind is ClipKind.EMPTY:
                if not self._create_target_clip():
                    return False
                self._refresh_clip_state()
                state = self._clip_state
                if state.kind is not ClipKind.MIDI:
                    self._report_status(CLIP_CREATE_FAILED_MESSAGE)
                    return False
            elif state.kind is not ClipKind.MIDI:
                self._report_status(NO_TARGET_CLIP_MESSAGE)
                return False
            if self._step_is_on(state.notes, selection, step_start):
                self._removed_step_target = self._held_target_for_step(index)
                edited = self._remove_step_notes(selection, step_start)
                toggled_on = False
            else:
                edited = self._add_step_notes(selection, step_start)
                toggled_on = True
            self._refresh_clip_state()
        self._render_pads()
        return toggled_on

    def _create_target_clip(self) -> bool:
        created = safe_bool(self._backend.create_clip, BAR_BEATS)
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
        edited = safe_bool(self._backend.add_clip_notes, notes)
        if not edited:
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
        return edited

    def _remove_step_notes(self, selection, step_start: float) -> bool:
        matched = self._step_selection_notes(
            self._clip_state.notes, selection, step_start
        )
        edited = True
        for note in matched:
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

    def _audition_selection(self, selection) -> None:
        if not selection.notes:
            return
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
        self._held_step_target = self._held_target_for_step(index)

    def _held_target_for_step(self, index: int) -> HeldStepTarget | None:
        selection = self._active_selection
        if selection is None or not selection.notes:
            return None
        if self._clip_state.kind is not ClipKind.MIDI:
            return None
        notes = self._step_selection_notes(
            self._clip_state.notes, selection, self._step_start(index)
        )
        if not notes:
            return None
        matched_pitches = {note.pitch for note in notes}
        if not set(selection.notes).issubset(matched_pitches):
            return None
        return HeldStepTarget(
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
            removed = self._removed_step_target
            if removed is None or removed.step_index != self._held_step_index:
                self._report_status(STEP_PARAMETER_NO_TARGET_MESSAGE)
                return
            self._restore_removed_step_edit(removed, delta)
            return
        parameter = self._armed_step_parameter
        edit = edit_held_step(parameter, target, delta, self._scale)
        if edit is None:
            return
        if not edit.changed:
            if edit.value is not None:
                self._show_display(edit.value)
            return
        if self._apply_held_step_update(target, edit.notes, edit.root_pitch):
            if edit.value is not None:
                self._show_display(edit.value)
        elif edit.previous_value is not None:
            self._show_display(edit.previous_value)

    def _restore_removed_step_edit(self, target: HeldStepTarget, delta: int) -> None:
        parameter = self._armed_step_parameter
        edit = edit_held_step(parameter, target, delta, self._scale)
        if edit is None:
            return
        restored_notes = tuple(
            ClipNote(
                pitch=note.pitch,
                start_time=note.start_time,
                duration=note.duration,
                velocity=note.velocity,
            )
            for note in edit.notes
        )
        restored = False
        with self._undo_transaction():
            restored = safe_bool(self._backend.add_clip_notes, restored_notes)
        if not restored:
            self._report_status(STEP_EDIT_FAILED_MESSAGE)
            if edit.previous_value is not None:
                self._show_display(edit.previous_value)
            return
        self._removed_step_target = None
        self._held_step_target = HeldStepTarget(
            step_index=target.step_index,
            notes=restored_notes,
            root_pitch=edit.root_pitch,
        )
        self._refresh_clip_state()
        self._render_pads()
        if edit.value is not None:
            self._show_display(edit.value)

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
            updated = safe_bool(
                self._backend.update_clip_notes,
                updates,
                STEP_MATCH_TOLERANCE,
            )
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
        if not self._drum_pads:
            self._report_status(NO_DRUM_VOICES_MESSAGE)
            return
        current = (
            self._active_selection.pad_index
            if self._active_selection is not None
            else None
        )
        if current is not None and 0 <= current < PAD_COUNT:
            index = (current + delta) % PAD_COUNT
        else:
            index = 0 if delta > 0 else PAD_COUNT - 1
        pad = self._drum_pad_at(index)
        if pad is None:
            selection = ActiveSelection(
                notes=(), pad_index=index, display_code=index + 1
            )
        else:
            selection = self._drum_selection(pad)
        self._active_selection = selection
        self._refresh_context()
        self._render_pads()
        self._show_display(selection.display_code)

    def _refresh_context(self) -> None:
        self._device_controls.refresh_context(
            self._track_mode, self._active_selection
        )

    def _change_bank(self, delta: int) -> None:
        self._device_controls.change_bank(
            delta,
            self._track_mode,
            self._active_selection,
            self._show_display,
            self._report_status,
        )

    def _on_knob_value(self, index: int, value: int) -> None:
        self._device_controls.handle_knob(
            self._track_mode,
            self._active_selection,
            index,
            value,
            self._report_status,
        )

    def _on_fader_value(self, index: int, value: int) -> None:
        self._device_controls.handle_fader(
            self._track_mode,
            self._active_selection,
            index,
            value,
            self._report_status,
        )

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
            else:
                position = safe_float(self._backend.song_current_time)
            step = step_number_at_position(position)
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

    def _show_display(self, value) -> None:
        self._display.show(value)

    def _refresh_display(self) -> None:
        # Playback steps are shown on the pads; the 7-segment display only
        # shows transient values, so do not feed the transport step to it.
        self._display.refresh(None)

    def _report_missing_bridge(self, log: bool) -> None:
        self._report_status(MISSING_BRIDGE_MESSAGE, log=log)

    def _report_status(self, message: str, log: bool = True) -> None:
        self._status_message = message
        if log:
            self._log_message(message)
        self._surface.show_status(message)
