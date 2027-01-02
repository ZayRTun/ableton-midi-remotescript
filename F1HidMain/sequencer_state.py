"""Shared Sequencer state: clip/scale context, selection, chords, device controls.

This shared model backs the Sequencer layer so the Keys view (Melodic and
Drum) and the Steps view read and mutate the same active selection, scale
catalog, pending working scale, chord formula/inversion and context device
controls. It ports the V2
SequencerController state machine (``F1Main/controller.py``) onto the
F1HidMain backend/context seams without importing Live APIs.

Per-clip root/scale is the source of truth: reading adopts the selected MIDI
clip's root/scale; writes always go through
``backend.set_selected_clip_root_note`` / ``set_selected_clip_scale_name``
(never the global Song root/scale). Empty/non-MIDI slots retain the pending
working scale. Selecting Chromatic when Live rejects the clip scale write
activates an F1-local 12-tone mode tied to the selected clip identity.
"""

from dataclasses import dataclass
from enum import Enum

from .backend import (
    BAR_BEATS,
    DRUM_PAD_FIRST_NOTE,
    MAX_SEQUENCE_STEPS,
    STEP_BEATS,
    STEPS_PER_BAR,
    ClipKind,
    ClipScaleState,
    SelectedClipState,
    TrackMode,
)
from .clip_index import ClipContentIndex
from .device_controls import DeviceControls
from .feedback import PadColour
from .humanization import (
    ChordVoicing,
    HumanizationEngine,
    step_strum_offsets,
)
from .layer_helpers import live_object_identity
from .long_notes import find_chord_event_match
from .safety import finite_float, safe_bool, safe_call
from .scale import (
    BASE_OCTAVE,
    CHROMATIC_SCALE_INTERVALS,
    CHROMATIC_SCALE_NAME,
    MAX_CHORD_INVERSION,
    MIDI_MAX_NOTE,
    MIDI_MIN_NOTE,
    PICKER_NOTE_COUNT,
    ChordFormulaFamily,
    ChordSet,
    ScaleRole,
    build_scale_catalog,
    chord_formulas_for_family,
    chromatic_interval_label,
    resolve_chord_formula_family,
    resolve_scale,
)

PAD_VELOCITY = 100
STEP_AUDITION_DURATION = 0.25
TYPE_HOLD_SECONDS = 0.5
DEFAULT_DRUM_NOTE = DRUM_PAD_FIRST_NOTE
DRUM_PAGE_SIZE = 16
DRUM_OCTAVE_SEMITONES = 12
OVERLAY_ROOT_PAD_COUNT = 12
OVERLAY_CHORD_SET_PAD = 12
OVERLAY_ROOTLESS_PAD = 13
OVERLAY_OCTAVE_SPREAD_PAD = 14
OVERLAY_BLOCKED_BUTTONS = frozenset(
    ("BROWSE", "SIZE", "S1", "S2", "ENCODER_PUSH")
)
ROOT_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
INVERSION_NAMES = ("root position", "first inversion", "second inversion")

MISSING_BRIDGE_MESSAGE = (
    "F1HidMain: F1Bridge control surface not found; audition will be silent"
)
NO_TRACK_MODE_MESSAGE = (
    "F1HidMain: selected track has no MIDI instrument (audio or empty track)"
)
NO_ACTIVE_SELECTION_MESSAGE = "F1HidMain: no active selection"
EMPTY_DRUM_PAD_MESSAGE = "F1HidMain: drum pad is empty"
TYPE_UNAVAILABLE_MESSAGE = "F1HidMain: TYPE requires Melodic Keys mode"
OVERLAY_ACTIVE_MESSAGE = (
    "F1HidMain: Scale/Key overlay is active; tap TYPE to exit"
)
ROOT_WRITE_FAILED_MESSAGE = "F1HidMain: failed to set clip root note"
SCALE_WRITE_FAILED_MESSAGE = "F1HidMain: failed to set clip scale name"
MODIFIER_UNAVAILABLE_MESSAGE = (
    "F1HidMain: S1/S2 require Melodic Chords Keys mode"
)
OCTAVE_UNAVAILABLE_MESSAGE = "F1HidMain: octave requires Melodic Keys mode"
PANIC_MESSAGE = "F1: Panic — released held controls"

STEP_MATCH_TOLERANCE = 1e-3
CLIP_CONTENT_POLL_SECONDS = 1.0
WINDOW_SAVE_THROTTLE_SECONDS = 0.5


class PickerMode(Enum):
    NOTES = "notes"
    CHORDS = "chords"


def _valid_working_root(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if 0 <= value <= 11:
        return value
    return None


def _valid_working_scale_name(value):
    if not isinstance(value, str):
        return None
    name = value.strip()
    return name or None


def _valid_working_intervals(value):
    if not isinstance(value, (list, tuple)) or not value:
        return None
    offsets = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int):
            return None
        if not 0 <= item <= 11:
            return None
        offsets.append(item)
    if 0 not in offsets:
        return None
    if offsets != sorted(set(offsets)):
        return None
    return tuple(offsets)


def _clamped_index_value(value, maximum):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return max(0, min(maximum, value))


def _valid_midi_pitch_value(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if 0 <= value <= 127:
        return value
    return None


def _valid_picker_mode_value(value):
    if not isinstance(value, str):
        return None
    try:
        return PickerMode(value)
    except ValueError:
        return None


def _valid_chord_set_value(value):
    if not isinstance(value, str):
        return None
    try:
        return ChordSet(value)
    except ValueError:
        return None


@dataclass(frozen=True)
class ActiveSelection:
    notes: tuple
    pad_index: int
    display_code: object = None
    drum_note: object = None
    root_pitch: object = None


def _scale_role_colour(role, present):
    colours = {
        ScaleRole.ROOT: (PadColour.KEY_ROOT_DIM, PadColour.KEY_ROOT),
        ScaleRole.THIRD: (PadColour.KEY_THIRD_DIM, PadColour.KEY_THIRD),
        ScaleRole.FIFTH: (PadColour.KEY_FIFTH_DIM, PadColour.KEY_FIFTH),
        ScaleRole.SEVENTH: (
            PadColour.KEY_SEVENTH_DIM,
            PadColour.KEY_SEVENTH,
        ),
    }.get(role)
    if colours is None:
        return None
    return colours[1] if present else colours[0]


def _chromatic_chord_role_colour(offset, present):
    colours = {
        0: (PadColour.KEY_ROOT_DIM, PadColour.KEY_ROOT),
        3: (PadColour.KEY_THIRD_DIM, PadColour.KEY_THIRD),
        4: (PadColour.KEY_THIRD_DIM, PadColour.KEY_THIRD),
        5: (PadColour.KEY_FOURTH_DIM, PadColour.KEY_FOURTH),
        7: (PadColour.KEY_FIFTH_DIM, PadColour.KEY_FIFTH),
        8: (PadColour.KEY_SIXTH_DIM, PadColour.KEY_SIXTH),
        9: (PadColour.KEY_SIXTH_DIM, PadColour.KEY_SIXTH),
        10: (PadColour.KEY_SEVENTH_DIM, PadColour.KEY_SEVENTH),
        11: (PadColour.KEY_SEVENTH_DIM, PadColour.KEY_SEVENTH),
    }.get(offset)
    if colours is None:
        return None
    return colours[1] if present else colours[0]


def _formula_label(formula):
    if formula is None:
        return "?"
    if formula.vibe:
        return "%s (%s)" % (formula.name, formula.vibe)
    return formula.name


class SequencerEngine:
    """Shared Sequencer context, scale/selection/chord state and device controls."""

    __module__ = __name__

    def __init__(self, context):
        self._context = context
        self._backend = context.backend
        self._device_controls = (
            getattr(context, "device_controls", None)
            or DeviceControls(context.backend)
        )
        humanization = getattr(context, "humanization", None)
        if humanization is None:
            humanization = HumanizationEngine()
            context.humanization = humanization
        self._humanization = humanization
        self._track_mode = TrackMode.NONE
        self._picker_mode = PickerMode.NOTES
        self._chord_set = ChordSet.SCALE
        self._previous_scale = None
        self._auto_disabled_dub_in_refresh = False
        self._chord_formula_indices = {
            ChordFormulaFamily.SCALE_BOUND: 0,
            ChordFormulaFamily.CHROMATIC: 0,
            ChordFormulaFamily.DUB: 0,
        }
        self._rootless = False
        self._octave_spread = False
        self._chord_inversion = 0
        self._clip_state = SelectedClipState(ClipKind.NONE)
        self._clip_notes_full = ()
        self._clip_pitches = frozenset()
        self._clip_revision = 0
        self._clip_index = ClipContentIndex(
            (), tolerance=STEP_MATCH_TOLERANCE
        )
        self._chord_presence_cache = {}
        self._last_content_poll_at = None
        self._sequence_steps = STEPS_PER_BAR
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
        self._melodic_window_start = 0
        self._melodic_min_degree = 0
        self._melodic_max_degree = 0
        self._drum_window_start = DEFAULT_DRUM_NOTE
        self._drum_pad_by_note = {}
        self._drum_page_display_override = None
        self._active_selection = None
        self._refresh_track = None
        self._refresh_slot = None
        self._refresh_track_identity = None
        self._refresh_slot_identity = None
        self._refresh_clip_kind = None
        self._scale_signature = None
        self._observed_scale_state = None
        self._sequencer_store = getattr(
            context, "sequencer_store", None
        )
        self._state_restored = False
        self._pending_window_root_pitch = None
        self._window_dirty = False
        self._last_window_save_at = None
        self._scale_refreshed = False

    # -- observable state --------------------------------------------------

    @property
    def track_mode(self):
        return self._track_mode

    @property
    def picker_mode(self):
        return self._picker_mode

    @property
    def active_selection(self):
        return self._active_selection

    @property
    def scale(self):
        return self._scale

    @property
    def scale_name(self):
        return self._scale_name

    @property
    def scale_root_note(self):
        return None if self._scale is None else self._scale.root_note

    @property
    def working_scale_name(self):
        return self._working_scale_name

    @property
    def working_root(self):
        return self._working_root

    @property
    def working_intervals(self):
        return self._working_intervals

    @property
    def scale_intervals(self):
        return None if self._scale is None else self._scale.intervals

    @property
    def scale_catalog(self):
        return self._scale_catalog

    @property
    def chord_inversion(self):
        return self._chord_inversion

    @property
    def chord_set(self):
        return self._chord_set

    @property
    def previous_scale(self):
        return self._previous_scale

    @property
    def dub_auto_disabled_in_refresh(self):
        return self._auto_disabled_dub_in_refresh

    @property
    def rootless(self):
        return self._rootless

    @property
    def octave_spread(self):
        return self._octave_spread

    @property
    def melodic_window_start(self):
        return self._melodic_window_start

    @property
    def drum_window_start(self):
        return self._drum_window_start

    @property
    def drum_page_display_override(self):
        return self._drum_page_display_override

    @property
    def clip_kind(self):
        return self._clip_state.kind

    @property
    def clip_identity(self):
        return self._clip_state.identity

    @property
    def clip_notes(self):
        return self._clip_notes_full

    @property
    def clip_pitches(self):
        return self._clip_pitches

    @property
    def clip_revision(self):
        """Increments whenever clip note content or sequence length changes."""
        return self._clip_revision

    @property
    def clip_index(self):
        return self._clip_index

    @property
    def sequence_steps(self):
        return self._sequence_steps

    @property
    def device_controls(self):
        return self._device_controls

    # -- per-Set persistence -----------------------------------------------

    def _sequencer_set_key(self):
        callback = getattr(self._context, "sequencer_set_key", None)
        if not callable(callback):
            return ""
        key = safe_call(callback, default="")
        return "" if key is None else str(key)

    def _now_seconds(self):
        clock = getattr(self._context, "clock", None)
        value = safe_call(clock, default=0.0) if callable(clock) else 0.0
        return finite_float(value, 0.0)

    def persisted_state_payload(self):
        return {
            "working_root": int(self._working_root) % 12,
            "working_scale_name": self._working_scale_name,
            "working_intervals": [
                int(value) for value in self._working_intervals
            ],
            "picker_mode": self._picker_mode.value,
            "chord_set": self._chord_set.value,
            "chord_formula_indices": {
                ChordFormulaFamily.SCALE_BOUND.value: int(
                    self._chord_formula_indices[
                        ChordFormulaFamily.SCALE_BOUND
                    ]
                ),
                ChordFormulaFamily.CHROMATIC.value: int(
                    self._chord_formula_indices[
                        ChordFormulaFamily.CHROMATIC
                    ]
                ),
                ChordFormulaFamily.DUB.value: int(
                    self._chord_formula_indices[
                        ChordFormulaFamily.DUB
                    ]
                ),
            },
            "chord_inversion": int(self._chord_inversion),
            "rootless": bool(self._rootless),
            "octave_spread": bool(self._octave_spread),
            "window_root_pitch": self.melodic_note_at(0),
        }

    def persist_state_now(self):
        store = self._sequencer_store
        if store is None:
            return False
        self.ensure_working_initialized()
        saved = bool(
            safe_call(
                store.save_set,
                self._sequencer_set_key(),
                self.persisted_state_payload(),
                default=False,
            )
        )
        if saved:
            self._window_dirty = False
        return saved

    def _mark_window_dirty(self):
        if self._sequencer_store is None:
            return
        self._window_dirty = True

    def _flush_window_save(self):
        if not self._window_dirty or self._sequencer_store is None:
            return False
        now = self._now_seconds()
        last = self._last_window_save_at
        if (
            last is not None
            and now - last < WINDOW_SAVE_THROTTLE_SECONDS
        ):
            return False
        self._last_window_save_at = now
        return self.persist_state_now()

    def flush_pending_state(self):
        """Persist a pending throttled window save immediately."""
        if not self._window_dirty or self._sequencer_store is None:
            return False
        return self.persist_state_now()

    def tick(self):
        """Flush a throttled melodic window save for the active Set."""
        return self._flush_window_save()

    def _restore_persisted_state(self):
        store = self._sequencer_store
        if store is None:
            return
        data = safe_call(
            store.load_set, self._sequencer_set_key(), default=None
        )
        if not isinstance(data, dict):
            return
        root = _valid_working_root(data.get("working_root"))
        name = _valid_working_scale_name(
            data.get("working_scale_name")
        )
        intervals = _valid_working_intervals(
            data.get("working_intervals")
        )
        if root is not None or name is not None or intervals is not None:
            (
                song_root,
                song_name,
                song_intervals,
            ) = self._observed_song_scale()
            if root is None:
                root = song_root
            if name is None:
                name = song_name
            if intervals is None:
                intervals = tuple(song_intervals)
            self._working_root = root
            self._working_scale_name = name
            self._working_intervals = intervals
            self._working_initialized = True
        picker = _valid_picker_mode_value(data.get("picker_mode"))
        if picker is not None:
            self._picker_mode = picker
        chord_set = _valid_chord_set_value(data.get("chord_set"))
        if chord_set is not None:
            self._chord_set = chord_set
        inversion = _clamped_index_value(
            data.get("chord_inversion"), MAX_CHORD_INVERSION
        )
        if inversion is not None:
            self._chord_inversion = inversion
        raw_indices = data.get("chord_formula_indices")
        if isinstance(raw_indices, dict):
            for family in (
                ChordFormulaFamily.SCALE_BOUND,
                ChordFormulaFamily.CHROMATIC,
                ChordFormulaFamily.DUB,
            ):
                maximum = (
                    len(chord_formulas_for_family(family)) - 1
                )
                clamped = _clamped_index_value(
                    raw_indices.get(family.value), maximum
                )
                if clamped is not None:
                    self._chord_formula_indices[family] = clamped
        rootless = data.get("rootless")
        if isinstance(rootless, bool):
            self._rootless = rootless
        spread = data.get("octave_spread")
        if isinstance(spread, bool):
            self._octave_spread = spread
        pitch = _valid_midi_pitch_value(
            data.get("window_root_pitch")
        )
        if pitch is not None:
            self._pending_window_root_pitch = pitch

    def _apply_restored_window_pitch(self):
        pitch = self._pending_window_root_pitch
        if pitch is None:
            return False
        if (
            self._track_mode is not TrackMode.MELODIC
            or self._scale is None
        ):
            return False
        self._pending_window_root_pitch = None
        position = self._scale.degree_position_for_pitch(pitch)
        if position is None:
            return False
        self._melodic_window_start = self._clamp_melodic_window(
            position
        )
        return True

    # -- refresh / polling -------------------------------------------------

    def poll_external_change(self):
        backend = self._backend
        mode = safe_call(
            backend.selected_track_mode, default=self._track_mode
        )
        if isinstance(mode, TrackMode) and mode is not self._track_mode:
            return True
        track = safe_call(backend.selected_track, default=None)
        if live_object_identity(track) != self._refresh_track_identity:
            return True
        slot = safe_call(backend.selected_clip_slot, default=None)
        if live_object_identity(slot) != self._refresh_slot_identity:
            return True
        if (
            self._track_mode is TrackMode.MELODIC
            and self._scale_signature is not None
            and self._observed_scale_token() != self._observed_scale_state
        ):
            return True
        return self._poll_clip_content_change()

    def _poll_clip_content_change(self):
        """Detect external clip-note edits on a bounded 1 s cadence.

        Reading clip notes is heavier than identity/scale checks, so it runs
        at most once per ``CLIP_CONTENT_POLL_SECONDS`` instead of on every
        feedback tick. Our own clip mutations call ``reload_clip_state`` and
        update the cached state immediately.
        """
        clock = getattr(self._context, "clock", None)
        now = finite_float(
            safe_call(clock, default=0.0) if callable(clock) else 0.0,
            0.0,
        )
        last = self._last_content_poll_at
        if last is not None and 0.0 <= now - last < CLIP_CONTENT_POLL_SECONDS:
            return False
        self._last_content_poll_at = now
        state = safe_call(
            self._backend.selected_clip_state, default=None
        )
        if not isinstance(state, SelectedClipState):
            return False
        if state.kind is not self._clip_state.kind:
            return True
        if state.kind is not ClipKind.MIDI:
            return False
        if state.identity != self._clip_state.identity:
            return True
        notes = tuple(state.notes or ())
        return notes != self._clip_notes_full

    def refresh(self):
        self._auto_disabled_dub_in_refresh = False
        if not self._state_restored:
            self._state_restored = True
            self._restore_persisted_state()
        backend = self._backend
        current_track = safe_call(backend.selected_track, default=None)
        current_slot = safe_call(backend.selected_clip_slot, default=None)
        track_identity = live_object_identity(current_track)
        slot_identity = live_object_identity(current_slot)
        track_changed = track_identity != self._refresh_track_identity
        slot_changed = slot_identity != self._refresh_slot_identity
        selection_changed = track_changed or slot_changed
        previous_clip_kind = self._refresh_clip_kind
        mode_before = self._track_mode
        mode = safe_call(
            backend.selected_track_mode, default=TrackMode.NONE
        )
        if not isinstance(mode, TrackMode):
            mode = TrackMode.NONE
        self._track_mode = mode
        mode_changed = mode is not mode_before
        self._refresh_clip_state()
        self._refresh_drum_pads()
        scale_changed = False
        if self._track_mode is TrackMode.MELODIC:
            scale_changed = self._refresh_scale(
                track_changed or mode_changed,
                previous_clip_kind,
                selection_changed,
            )
            self._scale_refreshed = True
        else:
            self._clear_scale_state()
        restored_window = self._apply_restored_window_pitch()
        reset_selection = (
            track_changed
            or mode_changed
            or scale_changed
            or restored_window
        )
        if reset_selection:
            if self._track_mode is TrackMode.DRUM:
                self._drum_window_start = DEFAULT_DRUM_NOTE
            elif self._track_mode is TrackMode.MELODIC:
                if not restored_window:
                    self._melodic_window_start = (
                        self._clamp_melodic_window(
                            self._base_melodic_degree()
                        )
                    )
            else:
                self._melodic_window_start = 0
            self._active_selection = self._default_selection(
                self._track_mode
            )
        else:
            self._active_selection = self._preserved_selection()
        if track_changed or mode_changed:
            self._drum_page_display_override = None
        self._refresh_context()
        self._refresh_clip_kind = self._clip_state.kind
        self._refresh_track = current_track
        self._refresh_slot = current_slot
        self._refresh_track_identity = track_identity
        self._refresh_slot_identity = slot_identity
        if (
            selection_changed
            and self._track_mode is TrackMode.MELODIC
            and self._scale is not None
            and not self._auto_disabled_dub_in_refresh
        ):
            source = (
                "Clip"
                if self._clip_state.kind is ClipKind.MIDI
                else "Pending"
            )
            self._context.show_info(
                "F1: %s scale — %s" % (source, self.scale_summary())
            )
        if self._auto_disabled_dub_in_refresh:
            self.persist_state_now()

    def reload_clip_state(self):
        """Re-read the selected clip's kind and notes without full refresh."""
        self._refresh_clip_state()
        return self._clip_state

    def apply_working_scale_to_clip(self):
        """Write the pending working root/scale onto the selected new clip."""
        self._apply_working_scale_to_selected_clip()

    def follow_pitched_selection(self, new_root_pitch):
        """Scroll the Melodic window to a pitched selection root (V2)."""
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
        elif degree_index > window + PICKER_NOTE_COUNT - 1:
            window = degree_index - (PICKER_NOTE_COUNT - 1)
        window = self._clamp_melodic_window(window)
        local_index = degree_index - window
        if not 0 <= local_index < PICKER_NOTE_COUNT:
            window = self._clamp_melodic_window(degree_index)
            local_index = degree_index - window
            if not 0 <= local_index < PICKER_NOTE_COUNT:
                return
        old_window = self._melodic_window_start
        self._melodic_window_start = window
        selection = self.selection_at(local_index)
        if selection is None:
            self._melodic_window_start = old_window
            return
        self._active_selection = selection
        if self._melodic_window_start != old_window:
            self._mark_window_dirty()
        self._refresh_context()

    def _clear_scale_state(self):
        self._scale = None
        self._scale_name = ""
        self._scale_catalog = None
        self._observed_scale_state = None
        self._scale_signature = None
        self._melodic_window_start = 0
        self._melodic_min_degree = 0
        self._melodic_max_degree = 0

    def _refresh_clip_state(self):
        state = safe_call(
            self._backend.selected_clip_state,
            default=SelectedClipState(ClipKind.NONE),
        )
        if not isinstance(state, SelectedClipState):
            state = SelectedClipState(ClipKind.NONE)
        self._clip_state = state
        if state.kind is ClipKind.MIDI:
            new_notes = tuple(state.notes or ())
        else:
            new_notes = ()
        if new_notes == self._clip_notes_full:
            notes = self._clip_notes_full
        else:
            notes = new_notes
        new_steps = self._read_sequence_steps(state)
        notes_changed = notes != self._clip_notes_full
        steps_changed = new_steps != self._sequence_steps
        self._clip_notes_full = notes
        self._clip_pitches = frozenset(
            note.pitch for note in self._clip_notes_full
        )
        self._sequence_steps = new_steps
        if (
            notes_changed
            or steps_changed
            or self._clip_index is None
        ):
            self._clip_revision += 1
            if notes_changed or self._clip_index is None:
                self._clip_index = ClipContentIndex(
                    self._clip_notes_full,
                    tolerance=STEP_MATCH_TOLERANCE,
                )
            self._chord_presence_cache.clear()

    def _read_sequence_steps(self, state):
        if state.kind is not ClipKind.MIDI:
            return STEPS_PER_BAR
        loop_state = safe_call(
            self._backend.selected_clip_loop_state, default=None
        )
        length = None
        if loop_state is not None:
            length = safe_call(
                lambda: getattr(loop_state, "length_beats", None),
                default=None,
            )
        if length is None:
            length = BAR_BEATS
        value = finite_float(length, BAR_BEATS)
        if value <= 0.0:
            value = BAR_BEATS
        steps = int(round(value / STEP_BEATS))
        return max(1, min(MAX_SEQUENCE_STEPS, steps))

    # -- drum window / selection -------------------------------------------

    def _refresh_drum_pads(self):
        if self._track_mode is not TrackMode.DRUM:
            self._drum_pad_by_note = {}
            return
        pads = safe_call(
            lambda: tuple(self._backend.all_drum_pads() or ()),
            default=(),
        )
        by_note = {}
        for pad in pads or ():
            note = getattr(pad, "note", None)
            if note is None:
                continue
            try:
                by_note[int(note)] = pad
            except (TypeError, ValueError):
                continue
        self._drum_pad_by_note = by_note

    def drum_pad_for_note(self, note):
        try:
            return self._drum_pad_by_note.get(int(note))
        except (TypeError, ValueError):
            return None

    def drum_note_populated(self, note):
        pad = self.drum_pad_for_note(note)
        return bool(pad is not None and getattr(pad, "populated", False))

    def drum_note_for_pad(self, index):
        return (int(self._drum_window_start) + int(index)) % 128

    def drum_selection_for_pad_index(self, index):
        local_index = max(0, min(DRUM_PAGE_SIZE - 1, int(index)))
        note = self.drum_note_for_pad(local_index)
        populated = self.drum_note_populated(note)
        return ActiveSelection(
            notes=(note,) if populated else (),
            pad_index=local_index,
            display_code=local_index + 1,
            drum_note=note,
        )

    def clear_drum_page_display_override(self):
        self._drum_page_display_override = None

    def cycle_drum_selection(self, delta):
        if self._track_mode is not TrackMode.DRUM:
            self._context.report_error(NO_TRACK_MODE_MESSAGE)
            return None
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return None
        if delta == 0:
            return self._active_selection
        selection = self._active_selection
        if (
            selection is not None
            and 0 <= int(selection.pad_index) < DRUM_PAGE_SIZE
        ):
            local_index = (
                int(selection.pad_index) + delta
            ) % DRUM_PAGE_SIZE
        else:
            local_index = delta % DRUM_PAGE_SIZE
        next_selection = self.drum_selection_for_pad_index(local_index)
        self._active_selection = next_selection
        self._drum_page_display_override = None
        self._refresh_context()
        self._context.display.show(next_selection.display_code)
        return next_selection

    def jump_drum_page(self, delta):
        if self._track_mode is not TrackMode.DRUM:
            self._context.report_error(NO_TRACK_MODE_MESSAGE)
            return None
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return None
        if delta == 0:
            return self._active_selection
        selection = self._active_selection
        local_index = (
            int(selection.pad_index)
            if selection is not None
            and 0 <= int(selection.pad_index) < DRUM_PAGE_SIZE
            else 0
        )
        new_start = (
            int(self._drum_window_start) + delta * DRUM_PAGE_SIZE
        ) % 128
        self._drum_window_start = new_start
        next_selection = self.drum_selection_for_pad_index(local_index)
        self._active_selection = next_selection
        self._drum_page_display_override = new_start
        self._refresh_context()
        self._context.display.show(new_start)
        return next_selection

    def jump_drum_octave(self, direction):
        if self._track_mode is not TrackMode.DRUM:
            self._context.report_error(OCTAVE_UNAVAILABLE_MESSAGE)
            return None
        try:
            direction = int(direction)
        except (TypeError, ValueError):
            return None
        if direction == 0:
            return self._active_selection
        selection = self._active_selection
        local_index = (
            int(selection.pad_index)
            if selection is not None
            and 0 <= int(selection.pad_index) < DRUM_PAGE_SIZE
            else 0
        )
        offset = (
            DRUM_OCTAVE_SEMITONES
            if direction > 0
            else -DRUM_OCTAVE_SEMITONES
        )
        new_start = (int(self._drum_window_start) + offset) % 128
        self._drum_window_start = new_start
        next_selection = self.drum_selection_for_pad_index(local_index)
        self._active_selection = next_selection
        self._drum_page_display_override = new_start
        self._refresh_context()
        self._context.display.show(new_start)
        self._context.show_info(
            "F1: Octave %s — %s"
            % (
                "up" if direction > 0 else "down",
                self.selection_label(next_selection),
            )
        )
        return next_selection

    def cycle_selection(self, delta):
        if self._track_mode is TrackMode.DRUM:
            return self.cycle_drum_selection(delta)
        if self._track_mode is TrackMode.MELODIC:
            return self.cycle_melodic_selection(delta)
        self._context.report_error(NO_TRACK_MODE_MESSAGE)
        return None

    # -- scale catalog / pending working scale -----------------------------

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
            lambda: tuple(self._backend.song_scale_intervals()),
            default=(),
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

    def ensure_working_initialized(self):
        if not self._working_initialized:
            self._seed_working_scale()

    def set_pending_root(self, root):
        self.ensure_working_initialized()
        try:
            self._working_root = int(root) % 12
        except (TypeError, ValueError):
            return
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
        if not self._scale_refreshed:
            return False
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
                self._context.report_error(ROOT_WRITE_FAILED_MESSAGE)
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
            self._context.show_info(
                "F1: New clip uses local Chromatic — root %s" % root_name
            )
            return
        root_ok = safe_bool(
            self._backend.set_selected_clip_root_note, self._working_root
        )
        if not root_ok:
            self._context.report_error(ROOT_WRITE_FAILED_MESSAGE)
            return
        scale_ok = safe_bool(
            self._backend.set_selected_clip_scale_name,
            self._working_scale_name,
        )
        if not scale_ok:
            self._context.report_error(SCALE_WRITE_FAILED_MESSAGE)
            return
        self._local_chromatic = False
        self._local_baseline = None
        self._local_clip_identity = None
        self._context.show_info(
            "F1: New clip inherited %s %s"
            % (root_name, self._working_scale_name)
        )

    def _refresh_scale(
        self,
        reset_window,
        previous_clip_kind=None,
        selection_changed=False,
    ):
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
                        if self._working_initialized:
                            self._apply_working_scale_to_selected_clip()
                            refreshed = self._observed_clip_scale_state()
                            if refreshed is not None:
                                raw_root, raw_name, raw_intervals = (
                                    self._clip_scale_values(refreshed)
                                )
                                raw_baseline = (raw_name, raw_intervals)
                                clip_identity = refreshed.identity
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
                self._working_root = root_note
                self._working_scale_name = CHROMATIC_SCALE_NAME
                self._working_intervals = CHROMATIC_SCALE_INTERVALS
                effective_root = root_note
                effective_name = CHROMATIC_SCALE_NAME
                effective_intervals = CHROMATIC_SCALE_INTERVALS
                if self._local_baseline is None:
                    self._local_baseline = (raw_name, raw_intervals)
                if self._local_clip_identity is None:
                    self._local_clip_identity = clip_identity
            else:
                root_note = (
                    self._working_root if raw_root is None else raw_root
                )
                scale_name = raw_name or self._working_scale_name
                intervals = raw_intervals or self._working_intervals
                self._working_root = root_note
                self._working_scale_name = scale_name
                self._working_intervals = intervals
                effective_root = root_note
                effective_name = scale_name
                effective_intervals = intervals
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
        signature = (effective_root, effective_name, effective_intervals)
        changed = signature != self._scale_signature or self._scale is None
        self._scale_signature = signature
        self._observed_scale_state = self._observed_scale_token()
        self._scale = resolve_scale(effective_root, effective_intervals)
        self._melodic_min_degree, self._melodic_max_degree = (
            self._scale.degree_bounds()
        )
        if (
            self._chord_set is ChordSet.DUB
            and self._scale is not None
            and not self._scale.is_chromatic
        ):
            self._chord_set = ChordSet.SCALE
            self._previous_scale = None
            self._auto_disabled_dub_in_refresh = True
            self._context.show_info(
                "F1: Dub chord set off — %s" % self.scale_summary()
            )
        return changed or reset_window

    def active_bank_index(self):
        catalog = self._scale_catalog
        if catalog is None:
            return None
        return catalog.active_bank_index(self._scale_name)

    def current_scale_code(self):
        catalog = self._scale_catalog
        if catalog is None:
            return None
        return catalog.global_index(self._scale_name)

    def current_root_pitch_class(self):
        if self._scale is not None:
            return self._scale.root_note
        return self._working_root % 12

    def scale_summary(self):
        if self._scale is None:
            return "no scale"
        root_name = ROOT_NAMES[self._scale.root_note % 12]
        code = self.current_scale_code()
        scale_code = str(code) if code is not None else "?"
        return "%s %s (scale %s, root %d)" % (
            root_name,
            self._scale_name,
            scale_code,
            self._scale.root_note + 1,
        )

    def note_name(self, note):
        note = int(note)
        return "%s%d" % (ROOT_NAMES[note % 12], note // 12 - 2)

    def selection_label(self, selection):
        if self._track_mode is TrackMode.DRUM:
            note = (
                selection.drum_note
                if selection.drum_note is not None
                else self.drum_note_for_pad(selection.pad_index)
            )
            return "Drum %s" % self.note_name(int(note))
        if self._track_mode is TrackMode.MELODIC:
            if (
                self._picker_mode is PickerMode.CHORDS
                and self._scale is not None
            ):
                degree = self._melodic_window_start + selection.pad_index
                root_pitch = self._scale.degree_midi(degree)
            else:
                root_pitch = selection.notes[0] if selection.notes else None
            root_label = (
                self.note_name(root_pitch)
                if root_pitch is not None
                else "?"
            )
            if self._picker_mode is PickerMode.CHORDS:
                return "Chord %s (degree %s)" % (
                    root_label,
                    selection.display_code,
                )
            return "Note %s (degree %s)" % (
                root_label,
                selection.display_code,
            )
        return "selection"

    def _dub_chord_status_applies(self):
        return (
            self._track_mode is TrackMode.MELODIC
            and self._picker_mode is PickerMode.CHORDS
            and self._chord_set is ChordSet.DUB
            and self._scale is not None
            and self._scale.is_chromatic
        )

    def melodic_selection_status(self, selection):
        if self._dub_chord_status_applies():
            degree = self._melodic_window_start + selection.pad_index
            root_pitch = self._scale.degree_midi(degree)
            offset = (root_pitch - self._scale.root_note) % 12
            return "F1: Chord %s — %s — %s — %s" % (
                self.note_name(root_pitch),
                chromatic_interval_label(offset),
                _formula_label(self.current_chord_formula()),
                self.scale_summary(),
            )
        return "F1: %s — %s" % (
            self.selection_label(selection),
            self.scale_summary(),
        )

    def _select_chromatic_scale(self):
        """Switch the active scale to Chromatic; return (source, local_mode)."""
        has_clip = self._clip_state.kind is ClipKind.MIDI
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
                self._backend.set_selected_clip_scale_name,
                CHROMATIC_SCALE_NAME,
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
                self._context.log_message(
                    "F1HidMain: Chromatic scale active locally; "
                    "Live clip scale unchanged"
                )
        else:
            self.ensure_working_initialized()
            self._local_chromatic = True
            self._local_baseline = None
            self._local_clip_identity = None
            source = "local"
            local_mode = True
            self._context.log_message(
                "F1HidMain: Chromatic scale active locally; "
                "Live clip scale unchanged"
            )
        self._working_scale_name = CHROMATIC_SCALE_NAME
        self._working_intervals = CHROMATIC_SCALE_INTERVALS
        return source, local_mode

    def _select_non_chromatic_scale(self, name, intervals):
        """Write a named scale to the clip or pending state."""
        has_clip = self._clip_state.kind is ClipKind.MIDI
        if has_clip:
            if not safe_bool(
                self._backend.set_selected_clip_scale_name, name
            ):
                return None
            source = "clip"
        else:
            self.ensure_working_initialized()
            source = "pending clip"
        self._local_chromatic = False
        self._local_baseline = None
        self._local_clip_identity = None
        self._working_scale_name = name
        self._working_intervals = tuple(intervals)
        return source

    def select_scale(self, scale):
        """Apply a catalog scale from the Scale/Key overlay."""
        active_key = self._scale_name.strip().casefold()
        if active_key and active_key == scale.name.casefold():
            code = self.current_scale_code()
            if code is not None:
                self._context.display.show(code)
            self._context.show_info(
                "F1: Scale %s (%s) already active"
                % (scale.name, code if code is not None else "?")
            )
            return False
        is_chromatic = (
            scale.name.casefold() == CHROMATIC_SCALE_NAME.casefold()
        )
        if is_chromatic:
            has_clip = self._clip_state.kind is ClipKind.MIDI
            source, local_mode = self._select_chromatic_scale()
            self.refresh()
            code = self.current_scale_code()
            if code is not None:
                self._context.display.show(code)
            if not self._auto_disabled_dub_in_refresh:
                if local_mode and has_clip:
                    self._context.show_info(
                        "F1: Chromatic (%s) local mode — clip scale unchanged"
                        % (code if code is not None else "?")
                    )
                else:
                    self._context.show_info(
                        "F1: Scale Chromatic (%s) — %s"
                        % (
                            code if code is not None else "?",
                            "local mode" if local_mode else source,
                        )
                    )
            if not self._auto_disabled_dub_in_refresh:
                self.persist_state_now()
            return True
        source = self._select_non_chromatic_scale(
            scale.name, scale.intervals
        )
        if source is None:
            self._context.report_error(SCALE_WRITE_FAILED_MESSAGE)
            return False
        self.refresh()
        code = self.current_scale_code()
        if code is not None:
            self._context.display.show(code)
        if not self._auto_disabled_dub_in_refresh:
            self._context.show_info(
                "F1: Scale %s (%s) — %s"
                % (scale.name, code if code is not None else "?", source)
            )
            self.persist_state_now()
        return True

    # -- melodic window / selection ----------------------------------------

    def _base_melodic_degree(self):
        if self._scale is None:
            return 0
        return (BASE_OCTAVE + 2) * self._scale.degree_count

    def _clamp_melodic_window(self, start):
        if self._scale is None:
            return 0
        lowest = self._melodic_min_degree
        highest = max(lowest, self._melodic_max_degree)
        return max(lowest, min(highest, int(start)))

    def melodic_note_at(self, index):
        if self._scale is None or not 0 <= index < PICKER_NOTE_COUNT:
            return None
        degree = self._melodic_window_start + index
        note = self._scale.degree_midi(degree)
        if not MIDI_MIN_NOTE <= note <= MIDI_MAX_NOTE:
            return None
        return note

    def melodic_selection(self, index):
        if self._scale is None or not 0 <= index < PICKER_NOTE_COUNT:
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

    def chord_voicing_at_degree(self, degree):
        if self._scale is None:
            return None
        formula = self.current_chord_formula()
        if formula is None:
            return None
        return self._scale.chord_voicing_with_formula(
            degree,
            formula,
            self._chord_inversion,
            rootless=self._rootless,
            spread=self._octave_spread,
        )

    def chord_selection(self, index):
        if self._scale is None or not 0 <= index < PICKER_NOTE_COUNT:
            return None
        degree = self._melodic_window_start + index
        notes = self.chord_voicing_at_degree(degree)
        if notes is None:
            return None
        return ActiveSelection(
            notes=notes,
            pad_index=index,
            display_code=self._scale.degree_number(degree),
            root_pitch=self._scale.degree_midi(degree),
        )

    def selection_at(self, index):
        if self._track_mode is TrackMode.DRUM:
            return self.drum_selection_for_pad_index(index)
        if self._picker_mode is PickerMode.CHORDS:
            return self.chord_selection(index)
        return self.melodic_selection(index)

    def _melodic_degree_valid(self, degree):
        if self._scale is None:
            return False
        if self._picker_mode is PickerMode.CHORDS:
            return self.chord_voicing_at_degree(degree) is not None
        note = self._scale.degree_midi(degree)
        return MIDI_MIN_NOTE <= note <= MIDI_MAX_NOTE

    def _default_selection(self, track_mode):
        if track_mode is TrackMode.DRUM:
            return self.drum_selection_for_pad_index(0)
        if track_mode is TrackMode.MELODIC:
            return self._selection_at(0)
        return None

    def _preserved_selection(self):
        current = self._active_selection
        if self._track_mode is TrackMode.NONE:
            return None
        if current is None:
            return self._default_selection(self._track_mode)
        if self._track_mode is TrackMode.DRUM:
            if 0 <= current.pad_index < DRUM_PAGE_SIZE:
                return self.drum_selection_for_pad_index(
                    current.pad_index
                )
            return self._default_selection(self._track_mode)
        if self._track_mode is TrackMode.MELODIC:
            if 0 <= current.pad_index < PICKER_NOTE_COUNT:
                selection = self._selection_at(current.pad_index)
                if selection is not None:
                    return selection
            return self._default_selection(self._track_mode)
        return None

    def _selection_at(self, index):
        return self.selection_at(index)

    def set_selection(self, selection):
        previous = self._active_selection
        self._active_selection = selection
        self._refresh_context()
        return previous

    def select_event_pitches(self, pitches):
        """Make a step event's exact pitches the active selection.

        Melodic dim-pad pick seam: syncs the Keys window to the event's
        root degree and, when the voicing matches a chord formula /
        inversion in the active family, syncs the chord formula index and
        inversion so new steps reuse the same voicing.
        """
        if self._track_mode is not TrackMode.MELODIC or self._scale is None:
            return None
        target = tuple(sorted({int(pitch) for pitch in pitches or ()}))
        if not target:
            return None
        scale = self._scale
        picker_chords = self._picker_mode is PickerMode.CHORDS
        family = self.chord_formula_family()
        match = None
        if len(target) >= 2:
            match = find_chord_event_match(
                scale,
                target,
                preferred_formula_index=(
                    self.current_chord_formula_index()
                    if picker_chords
                    else None
                ),
                preferred_inversion=(
                    self._chord_inversion if picker_chords else None
                ),
                family=family,
            )
        if match is not None:
            self._chord_formula_indices[family] = match.formula_index
            self._chord_inversion = match.inversion
            self._rootless = bool(match.rootless)
            self._octave_spread = bool(match.spread)
            root_degree = match.degree
        else:
            root_degree = scale.degree_position_for_pitch(target[0])
        old_window = self._melodic_window_start
        display_code = None
        if root_degree is not None:
            degree = max(
                self._melodic_min_degree,
                min(self._melodic_max_degree, int(root_degree)),
            )
            window = self._melodic_window_start
            if degree < window:
                window = degree
            elif degree > window + PICKER_NOTE_COUNT - 1:
                window = degree - (PICKER_NOTE_COUNT - 1)
            window = self._clamp_melodic_window(window)
            local_index = degree - window
            if not 0 <= local_index < PICKER_NOTE_COUNT:
                window = self._clamp_melodic_window(degree)
                local_index = degree - window
                if not 0 <= local_index < PICKER_NOTE_COUNT:
                    local_index = max(0, min(PICKER_NOTE_COUNT - 1, local_index))
                    window = self._melodic_window_start
            self._melodic_window_start = window
            display_code = scale.degree_number(degree)
        else:
            current = self._active_selection
            local_index = (
                max(0, min(PICKER_NOTE_COUNT - 1, int(current.pad_index)))
                if current is not None
                else 0
            )
        selection = ActiveSelection(
            notes=target,
            pad_index=local_index,
            display_code=display_code,
            root_pitch=(
                scale.degree_midi(root_degree)
                if root_degree is not None
                else None
            ),
        )
        self._active_selection = selection
        if self._melodic_window_start != old_window:
            self._mark_window_dirty()
        self._refresh_context()
        if match is not None:
            self.persist_state_now()
        return selection

    def select_drum_note(self, note):
        """Activate a Drum voice present at a picked step."""
        if self._track_mode is not TrackMode.DRUM:
            return None
        try:
            note = int(note) % 128
        except (TypeError, ValueError):
            return None
        start = int(self._drum_window_start)
        local_index = (note - start) % 128
        if local_index >= DRUM_PAGE_SIZE:
            self._drum_window_start = note
            local_index = 0
        selection = ActiveSelection(
            notes=(note,),
            pad_index=local_index,
            display_code=local_index + 1,
            drum_note=note,
        )
        self._active_selection = selection
        self._refresh_context()
        return selection

    def cycle_melodic_selection(self, delta):
        if self._scale is None:
            self._context.report_error(NO_TRACK_MODE_MESSAGE)
            return None
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return None
        if delta == 0:
            return self._active_selection
        current_pad = (
            self._active_selection.pad_index
            if self._active_selection is not None
            else 0
        )
        current_pad = max(0, min(PICKER_NOTE_COUNT - 1, current_pad))
        degree = self._melodic_window_start + current_pad
        if not self._melodic_degree_valid(degree):
            if degree < self._melodic_min_degree:
                degree = self._melodic_min_degree
            elif degree > self._melodic_max_degree:
                degree = self._melodic_max_degree
        direction = 1 if delta > 0 else -1
        for _ in range(abs(delta)):
            candidate = degree + direction
            if candidate < self._melodic_min_degree:
                break
            if candidate > self._melodic_max_degree:
                break
            if not self._melodic_degree_valid(candidate):
                break
            degree = candidate
        old_window = self._melodic_window_start
        window = old_window
        if degree < window:
            window = degree
        elif degree > window + PICKER_NOTE_COUNT - 1:
            window = degree - (PICKER_NOTE_COUNT - 1)
        self._melodic_window_start = self._clamp_melodic_window(window)
        local_index = max(
            0,
            min(
                PICKER_NOTE_COUNT - 1,
                degree - self._melodic_window_start,
            ),
        )
        selection = self._selection_at(local_index)
        if selection is None:
            self._context.report_error(NO_ACTIVE_SELECTION_MESSAGE)
            return None
        self._active_selection = selection
        if self._melodic_window_start != old_window:
            self._mark_window_dirty()
        self._refresh_context()
        if selection.display_code is not None:
            self._context.display.show(selection.display_code)
        self._context.show_info(
            "F1: %s — %s"
            % (self.selection_label(selection), self.scale_summary())
        )
        return selection

    def select_octave(self, direction):
        if self._track_mode is TrackMode.DRUM:
            return self.jump_drum_octave(direction)
        if self._track_mode is not TrackMode.MELODIC:
            self._context.report_error(OCTAVE_UNAVAILABLE_MESSAGE)
            return None
        if self._scale is None:
            self._context.report_error(NO_TRACK_MODE_MESSAGE)
            return None
        before = self._active_selection
        local_index = (
            int(before.pad_index)
            if before is not None
            and 0 <= int(before.pad_index) < PICKER_NOTE_COUNT
            else 0
        )
        count = max(1, int(self._scale.degree_count))
        old_start = self._melodic_window_start
        target_start = self._clamp_melodic_window(
            old_start + (1 if direction > 0 else -1) * count
        )
        if target_start == old_start:
            self._context.show_info(
                "F1: Octave limit — %s" % self.scale_summary()
            )
            return None
        self._melodic_window_start = target_start
        after = self._selection_at(local_index)
        if after is None:
            candidates = sorted(
                range(PICKER_NOTE_COUNT),
                key=lambda index: abs(index - local_index),
            )
            for candidate in candidates:
                after = self._selection_at(candidate)
                if after is not None:
                    break
        if after is None:
            self._melodic_window_start = old_start
            self._context.show_info(
                "F1: Octave limit — %s" % self.scale_summary()
            )
            return None
        self._active_selection = after
        self._refresh_context()
        if after.display_code is not None:
            self._context.display.show(after.display_code)
        self._context.show_info(
            "F1: Octave %s — %s"
            % (
                "down" if direction < 0 else "up",
                self.selection_label(after),
            )
        )
        self.persist_state_now()
        return after

    # -- chord formulas / picker -------------------------------------------

    def _in_chords_submode(self):
        return (
            self._track_mode is TrackMode.MELODIC
            and self._picker_mode is PickerMode.CHORDS
        )

    def chord_formula_family(self):
        return resolve_chord_formula_family(
            self._scale, self._chord_set
        )

    def _refresh_chord_voicing_for_toggle(self):
        if self._in_chords_submode() and self._scale is not None:
            self._refresh_active_chord_voicing()

    def _restore_previous_scale(self):
        previous = self._previous_scale
        self._previous_scale = None
        if (
            previous is None
            or self._scale is None
            or not self._scale.is_chromatic
        ):
            return None
        name, intervals = previous
        source = self._select_non_chromatic_scale(name, intervals)
        if source is None:
            self._context.report_error(SCALE_WRITE_FAILED_MESSAGE)
            return False
        self.refresh()
        return True

    def toggle_chord_set(self):
        restored = None
        if self._chord_set is ChordSet.DUB:
            self._chord_set = ChordSet.SCALE
            restored = self._restore_previous_scale()
        else:
            if self._scale is not None and not self._scale.is_chromatic:
                self._previous_scale = (
                    self._scale_name,
                    tuple(self._scale.intervals),
                )
                self._select_chromatic_scale()
                self.refresh()
            else:
                self._previous_scale = None
            self._chord_set = ChordSet.DUB
        self._refresh_chord_voicing_for_toggle()
        if self._active_selection is not None:
            self._refresh_context()
        if restored is not False:
            self._context.show_info(
                "F1: Dub chord set %s — %s"
                % (
                    "on" if self._chord_set is ChordSet.DUB else "off",
                    self.scale_summary(),
                )
            )
        self.persist_state_now()
        return self._chord_set

    def toggle_rootless(self):
        self._rootless = not self._rootless
        self._refresh_chord_voicing_for_toggle()
        if self._active_selection is not None:
            self._refresh_context()
        self._context.show_info(
            "F1: Rootless %s — %s"
            % (
                "on" if self._rootless else "off",
                self.scale_summary(),
            )
        )
        self.persist_state_now()
        return self._rootless

    def toggle_octave_spread(self):
        self._octave_spread = not self._octave_spread
        self._refresh_chord_voicing_for_toggle()
        if self._active_selection is not None:
            self._refresh_context()
        self._context.show_info(
            "F1: Octave Spread %s — %s"
            % (
                "on" if self._octave_spread else "off",
                self.scale_summary(),
            )
        )
        self.persist_state_now()
        return self._octave_spread

    def current_chord_formula(self):
        family = self.chord_formula_family()
        formulas = chord_formulas_for_family(family)
        return formulas[
            self._chord_formula_indices[family] % len(formulas)
        ]

    def current_chord_formula_index(self):
        family = self.chord_formula_family()
        return self._chord_formula_indices[family]

    def cycle_chord_formula(self):
        if not self._in_chords_submode():
            self._context.report_error(MODIFIER_UNAVAILABLE_MESSAGE)
            return None
        family = self.chord_formula_family()
        formulas = chord_formulas_for_family(family)
        index = (
            self._chord_formula_indices[family] + 1
        ) % len(formulas)
        self._chord_formula_indices[family] = index
        self._refresh_active_chord_voicing()
        if self._active_selection is not None:
            self._refresh_context()
        self._context.display.show(index + 1)
        formula = formulas[index]
        self._context.show_info(
            "F1: Chord formula %d %s — %s"
            % (index + 1, _formula_label(formula), self.scale_summary())
        )
        self.persist_state_now()
        return formula

    def cycle_chord_inversion(self):
        if not self._in_chords_submode():
            self._context.report_error(MODIFIER_UNAVAILABLE_MESSAGE)
            return None
        self._chord_inversion = (
            self._chord_inversion + 1
        ) % (MAX_CHORD_INVERSION + 1)
        self._refresh_active_chord_voicing()
        if self._active_selection is not None:
            self._refresh_context()
        self._context.display.show(self._chord_inversion)
        self._context.show_info(
            "F1: Chord inversion %d (%s)"
            % (
                self._chord_inversion,
                INVERSION_NAMES[self._chord_inversion],
            )
        )
        self.persist_state_now()
        return self._chord_inversion

    def _refresh_active_chord_voicing(self):
        current = self._active_selection
        pad_index = current.pad_index if current is not None else 0
        if not 0 <= pad_index < PICKER_NOTE_COUNT:
            pad_index = 0
        selection = self.chord_selection(pad_index)
        if selection is None:
            selection = self.chord_selection(0)
        self._active_selection = selection

    def toggle_picker_mode(self):
        if self._track_mode is not TrackMode.MELODIC:
            self._context.report_error(TYPE_UNAVAILABLE_MESSAGE)
            return self._picker_mode
        if self._picker_mode is PickerMode.NOTES:
            self._picker_mode = PickerMode.CHORDS
        else:
            self._picker_mode = PickerMode.NOTES
        self._refresh_clip_state()
        self._active_selection = self._default_selection(self._track_mode)
        self._refresh_context()
        picker = (
            "Chords"
            if self._picker_mode is PickerMode.CHORDS
            else "Notes"
        )
        self._context.show_info(
            "F1: %s picker — %s" % (picker, self.scale_summary())
        )
        self.persist_state_now()
        return self._picker_mode

    # -- pad colours -------------------------------------------------------

    def _chord_is_present(self, selection):
        pitches = frozenset(
            int(pitch) for pitch in (selection.notes or ())
        )
        if not pitches:
            return False
        cached = self._chord_presence_cache.get(pitches)
        if cached is not None:
            return cached
        result = self._clip_index.chord_present(
            pitches, max(1, self._sequence_steps)
        )
        self._chord_presence_cache[pitches] = result
        return result

    def _step_selection_notes(self, notes, selection, step_start):
        pitches = set(selection.notes)
        if not pitches:
            return ()
        matched = [
            note
            for note in notes
            if note.pitch in pitches
            and step_start - STEP_MATCH_TOLERANCE <= note.start_time
            < step_start + STEP_BEATS - STEP_MATCH_TOLERANCE
        ]
        matched.sort(key=lambda note: (note.pitch, note.start_time))
        return tuple(matched)

    def _step_is_on(self, notes, selection, step_start):
        pitches = set(selection.notes)
        if not pitches:
            return False
        matched = {
            note.pitch
            for note in self._step_selection_notes(
                notes, selection, step_start
            )
        }
        return pitches.issubset(matched)

    def melodic_pad_colour(self, index):
        note = self.melodic_note_at(index)
        if note is None:
            return PadColour.OFF
        active = self._active_selection
        if active is not None and index == active.pad_index:
            return PadColour.WHITE
        present = note in self._clip_pitches
        role = (
            self._scale.role_for_pitch(note)
            if self._scale is not None
            else None
        )
        role_colour = _scale_role_colour(role, present)
        if role_colour is not None:
            return role_colour
        return PadColour.KEY_DIM_BLUE

    def chord_pad_colour(self, index):
        selection = self.chord_selection(index)
        if selection is None:
            return PadColour.OFF
        active = self._active_selection
        if active is not None and index == active.pad_index:
            return PadColour.WHITE
        present = self._chord_is_present(selection)
        role_colour = None
        if self._scale is not None and self._scale.is_chromatic:
            degree = self._melodic_window_start + index
            root_pitch = self._scale.degree_midi(degree)
            offset = (root_pitch - self._scale.root_note) % 12
            role_colour = _chromatic_chord_role_colour(offset, present)
        elif self._scale is not None:
            degree = self._melodic_window_start + index
            root_pitch = self._scale.degree_midi(degree)
            role = self._scale.role_for_pitch(root_pitch)
            role_colour = _scale_role_colour(role, present)
        if role_colour is not None:
            return role_colour
        return PadColour.KEY_DIM_BLUE

    def overlay_pad_colour(self, index, active_root):
        if index < 0 or index >= 16:
            return PadColour.OFF
        if index < OVERLAY_ROOT_PAD_COUNT:
            if index == active_root:
                return PadColour.KEY_ROOT
            return PadColour.KEY_DIM_BLUE
        if index == OVERLAY_CHORD_SET_PAD:
            return (
                PadColour.KEY_ROOT
                if self._chord_set is ChordSet.DUB
                else PadColour.KEY_DIM_BLUE
            )
        if index == OVERLAY_ROOTLESS_PAD:
            return (
                PadColour.KEY_ROOT
                if self._rootless
                else PadColour.KEY_DIM_BLUE
            )
        if index == OVERLAY_OCTAVE_SPREAD_PAD:
            return (
                PadColour.KEY_ROOT
                if self._octave_spread
                else PadColour.KEY_DIM_BLUE
            )
        return PadColour.OFF

    def drum_pad_colour(self, index):
        if not 0 <= index < DRUM_PAGE_SIZE:
            return PadColour.OFF
        note = self.drum_note_for_pad(index)
        if not self.drum_note_populated(note):
            return PadColour.OFF
        active = self._active_selection
        if active is not None and active.drum_note == note:
            return PadColour.WHITE
        if note in self._clip_pitches:
            return PadColour.DRUM_DIM_GREEN
        return PadColour.KEY_DIM_BLUE

    def pad_colour(self, local_index):
        if self._track_mode is TrackMode.DRUM:
            return self.drum_pad_colour(local_index)
        if self._track_mode is not TrackMode.MELODIC:
            return PadColour.OFF
        if self._picker_mode is PickerMode.CHORDS:
            return self.chord_pad_colour(local_index)
        return self.melodic_pad_colour(local_index)

    # -- bridge audition helpers -------------------------------------------

    def bridge(self):
        return safe_call(self._context.bridge, default=None)

    def bridge_available(self):
        bridge = self.bridge()
        if bridge is None:
            return False
        available = getattr(bridge, "is_available", True)
        if callable(available):
            available = safe_call(available, default=True)
        return bool(available)

    def _velocity_settings(self):
        """Return the ``(velocity_variation, voicing_tilt)`` settings pair."""
        settings = getattr(self._context, "settings", None)
        if settings is None:
            return 0, 0
        return settings.velocity_variation, settings.voicing_tilt

    def current_tempo(self):
        """Return the current song tempo in BPM (safe fallback 120)."""
        tempo = safe_call(
            getattr(self._context.backend, "song_tempo", None),
            default=120.0,
        )
        tempo = finite_float(tempo, 120.0)
        return tempo if tempo > 0.0 else 120.0

    def humanized_velocity(self, base_velocity=PAD_VELOCITY):
        """Apply the current VEL setting to one note's base velocity."""
        velocity_variation, _voicing_tilt = self._velocity_settings()
        return self._humanization.final_velocity(
            base_velocity, velocity_variation
        )

    def step_voicing_velocities(
        self, notes, base_velocities, root_pitch=None
    ):
        """Shape chord bases with Tilt, then apply Velocity Variation."""
        pitches = tuple(int(note) for note in notes or ())
        bases = tuple(base_velocities or ())
        if not pitches or len(bases) != len(pitches):
            return bases
        velocity_variation, setting_tilt = self._velocity_settings()
        voicing_tilt = setting_tilt if root_pitch is not None else 0
        chord = ChordVoicing(pitches, bases, root_pitch)
        return self._humanization.final_chord_velocities(
            chord, velocity_variation, voicing_tilt
        )

    def step_note_start_times(self, notes, step_start):
        """Return per-note step start times, including baked Strum offsets."""
        pitches = tuple(int(note) for note in notes or ())
        base_start = float(step_start)
        if len(pitches) <= 1:
            return tuple(base_start for _ in pitches)
        if self._track_mode is not TrackMode.MELODIC:
            return tuple(base_start for _ in pitches)
        settings = getattr(self._context, "settings", None)
        if settings is None:
            return tuple(base_start for _ in pitches)
        try:
            strum_ms = max(0, int(settings.strum_ms))
        except (AttributeError, TypeError, ValueError):
            strum_ms = 0
        if strum_ms <= 0:
            return tuple(base_start for _ in pitches)
        offsets = step_strum_offsets(
            pitches, strum_ms, self.current_tempo(), STEP_BEATS
        )
        return tuple(base_start + offset for offset in offsets)

    def selection_velocities(
        self, selection, base_velocity=PAD_VELOCITY, root_pitch=None
    ):
        """Return final velocities for a selection's notes, tilt then VEL.

        Selections carrying a true root pitch (the Chords layer) get Voicing
        Tilt shaping before Velocity Variation; single-note and other
        selections skip tilt (the engine also skips single notes/unisons).
        """
        if selection is None:
            return ()
        notes = tuple(selection.notes or ())
        if not notes:
            return ()
        if root_pitch is None:
            root_pitch = getattr(selection, "root_pitch", None)
        return self.step_voicing_velocities(
            notes, (base_velocity,) * len(notes), root_pitch
        )

    def send_note_on(
        self, note, base_velocity=PAD_VELOCITY, final_velocity=None
    ):
        bridge = self.bridge()
        if bridge is None:
            return False
        sender = getattr(bridge, "send_note_on", None)
        if not callable(sender):
            return False
        velocity = (
            self.humanized_velocity(base_velocity)
            if final_velocity is None
            else final_velocity
        )
        try:
            sender(note, velocity=velocity, channel=0)
            return True
        except TypeError:
            try:
                sender(note, channel=0)
                return True
            except Exception:
                return False
        except Exception:
            return False

    def send_note_off(self, note):
        bridge = self.bridge()
        if bridge is None:
            return False
        sender = getattr(bridge, "send_note_off", None)
        if not callable(sender):
            return False
        try:
            sender(note, channel=0)
            return True
        except Exception:
            return False

    def audition_selection(self, selection):
        if selection is None:
            self._context.report_error(NO_ACTIVE_SELECTION_MESSAGE)
            return False
        if not selection.notes:
            if self._track_mode is TrackMode.DRUM:
                self._context.report_error(EMPTY_DRUM_PAD_MESSAGE)
            else:
                self._context.report_error(NO_ACTIVE_SELECTION_MESSAGE)
            return False
        if not self.bridge_available():
            self._context.report_error(MISSING_BRIDGE_MESSAGE)
            return False
        bridge = self.bridge()
        sender = getattr(bridge, "send_note", None)
        if not callable(sender):
            self._context.report_error(MISSING_BRIDGE_MESSAGE)
            return False
        velocities = self.selection_velocities(selection)
        for note, velocity in zip(selection.notes, velocities):
            try:
                sender(
                    note,
                    velocity=velocity,
                    channel=0,
                    duration=STEP_AUDITION_DURATION,
                )
            except Exception:
                self._context.report_error(MISSING_BRIDGE_MESSAGE)
                return False
        return True

    # -- device controls ---------------------------------------------------

    def _refresh_context(self):
        self._device_controls.refresh_context(
            self._track_mode, self._active_selection
        )

    def refresh_device_context(self):
        self._refresh_context()

    def handle_knob(self, index, value):
        cc = _control_cc(value)
        if cc is None:
            return None
        feedback = self._device_controls.handle_knob(
            self._track_mode,
            self._active_selection,
            index,
            cc,
            self._context.report_error,
        )
        self._show_control_feedback(feedback)
        return feedback

    def handle_fader(self, index, value):
        cc = _control_cc(value)
        if cc is None:
            return None
        feedback = self._device_controls.handle_fader(
            self._track_mode,
            self._active_selection,
            index,
            cc,
            self._context.report_error,
        )
        self._show_control_feedback(feedback)
        return feedback

    def _show_control_feedback(self, feedback):
        if feedback is None:
            return
        self._context.display.show(feedback.display_value)
        self._context.show_control_info(
            "F1: %s — %s" % (feedback.parameter_name, feedback.value_label)
        )


def _control_cc(value):
    """Convert a 14-bit knob/fader value to the 0-127 CC scale."""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return max(0, min(127, value >> 7))
