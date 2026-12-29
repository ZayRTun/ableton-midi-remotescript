"""Sequencer Steps view.

The 16 physical pads are the canonical hardware top-left row-major order:
pad 0 is step 1 of the selected page (steps 1-16 on page 1, 17-32 on page 2,
etc.), and feedback renders straight back to the same hardware indices.
Four pages give the 64-step grid. S1-S4 tap selects pages (S2 fires on press,
S1/S3/S4 are modifier-role buttons that fire on release); S1+encoder adjusts
the clip loop length in 16-step pages; S3/S4+encoder jump Drum 16-note pages;
SIZE tap toggles auto-follow and SIZE+pads enters the multi-step batch toggle.

Step pads use draft/commit semantics: a press captures the active selection
(empty step) or the existing event/active drum hit (occupied step) in memory;
release without any control interaction toggles the step (empty adds, occupied
clears), while release after an interaction commits the final draft in one
undo group. Newly placed steps and Drum voice retarget drafts get Velocity
Variation values from the engine and VEL setting relative to the pad base
velocity (100); S1-S4 Velocity presets humanize relative to their preset
level and re-apply with fresh draws. Empty clip creation happens once inside the same undo group.
Knobs K1-K4 set Velocity/Gate/Nudge/Ratchet of the held draft from their
absolute knob position when moved: K1 = velocity 0-127, K2 = gate with the
center detent on 1 step and Slide at the right end, K3 = nudge 0-99, K4 =
ratchet 1-4; manual Velocity edits are exact with no humanization. The
encoder edits Pitch on Melodic
tracks or cycles the active drum voice within its page on Drum tracks, F1-F4
stay live device controls, and S1-S4 apply presets for the armed parameter.
TYPE is the preset-parameter modifier (TYPE+S1 Velocity, S2 Gate, S3 Nudge,
S4 Ratchet); it never opens the Keys overlay and has no Pitch preset.

Page copy extends the clip in whole 16-step pages with tiling, pending-copy
loop reminders and an undo-linked extension state machine. Recording,
quantization and F1Bridge parity share the controller's recording session.

Long-note pad gesture (hold a start step pad and press a later end pad on
the same 16-step page; Melodic Notes/Chords only) and dim-pad picking
(hold a dim occupied step and press encoder push) are also handled here.
The gesture builds an in-memory range draft with no clip writes until every
gesture pad releases; the final release commits clear/update/add in one undo
group. Invalid ranges and Drum tracks are ignored with status and suppress
the release toggle; ``release_holds``/context refresh discard the draft.
Long notes commit only the start event Gate duration (inclusive length) and
clear covered events after it; continuation cells are inferred from clip
note durations and breathe in the start event's content colour. Dim-pad
pick activates an occupied step's notes/voicing without editing the clip
(syncing Keys window/chord formula/inversion for Melodic or cycling other
Drum voices), and keeps the step on release.
"""

import math
from contextlib import contextmanager
from dataclasses import dataclass

from .backend import (
    BAR_BEATS,
    MAX_SEQUENCE_STEPS,
    STEP_BEATS,
    STEPS_PER_BAR,
    ClipKind,
    ClipLoopState,
    ClipNote,
    ClipNoteUpdate,
    TrackMode,
)
from .feedback import LedState, PadColour, overlay_owns_pads
from .layers import LayerHandler
from .long_notes import (
    LongNoteRangeError,
    song_breathing_level,
    cleared_range_notes,
    continuation_source_step,
    drum_pick_candidates,
    event_matches_selection,
    is_dim_occupied_event,
    long_note_start_notes,
    validate_long_note_range,
)
from .page_copy import (
    COPY_EMPTY_SOURCE_MESSAGE,
    COPY_FAILED_MESSAGE,
    COPY_NOTHING_MESSAGE,
    COPY_RECORDING_MESSAGE,
    PAGE_BEATS,
    STEP_PAGE_COUNT,
    STEPS_PER_PAGE,
    build_copied_notes,
    clip_notes_signature,
    clone_notes,
    copy_status_message,
    extension_state_update,
    pages_from_steps,
    partition_notes,
    pending_copy_hint,
)
from .playback import (
    ClipPlaybackTracker,
    sequence_step_number_at_position,
)
from .safety import finite_float, safe_bool, safe_call, safe_float
from .scale import (
    MAX_CHORD_INVERSION,
    chord_formula_family,
    chord_formulas_for_family,
)
from .sequencer_state import (
    EMPTY_DRUM_PAD_MESSAGE,
    NO_ACTIVE_SELECTION_MESSAGE,
    NO_TRACK_MODE_MESSAGE,
    STEP_MATCH_TOLERANCE,
    ActiveSelection,
    PickerMode,
    SequencerEngine,
    live_object_identity,
)
from .step_editing import (
    STEP_PARAMETER_CODES,
    HeldStepTarget,
    StepParameter,
    apply_held_step_preset,
    edit_held_step,
    fit_step_note_duration,
    gate_display_label,
    knob_absolute_value,
    set_held_step_value,
)

STEPS_DISPLAY = "St"
STEPS_S_BUTTONS = ("S1", "S2", "S3", "S4")
# Steps playhead tolerates normal coarse-position jitter but resyncs quickly
# on manual jumps/tests; the monotonic clock fills gaps between observations.
STEP_PLAYHEAD_RESYNC_BEATS = STEP_BEATS / 2.0
# The playhead is rendered as helper pulses (60 Hz clock, immediate edge
# writes) instead of Python base-frame painting, because Live's Python tick
# runs at ~10 Hz and visibly quantized the moving yellow step.
PLAYHEAD_LOOKAHEAD_SECONDS = 0.75
PLAYHEAD_MIN_LOOKAHEAD_SECONDS = 0.25
PLAYHEAD_TEMPO_REBASE_SECONDS = 0.015
PLAYHEAD_MAX_PULSES = 64

AUDIO_CLIP_MESSAGE = (
    "F1HidMain: selected clip is an audio clip; Steps mode edits are disabled"
)
NON_MIDI_CLIP_MESSAGE = (
    "F1HidMain: selected clip is not a MIDI clip; Steps mode edits are disabled"
)
NO_TARGET_CLIP_MESSAGE = (
    "F1HidMain: no editable MIDI clip target in Steps mode"
)
CLIP_CREATE_FAILED_MESSAGE = (
    "F1HidMain: failed to create a clip in the selected clip slot"
)
STEP_EDIT_FAILED_MESSAGE = "F1HidMain: failed to edit the selected clip"
LOOP_WRITE_FAILED_MESSAGE = "F1HidMain: failed to set clip loop length"
STEP_PARAMETER_NO_TARGET_MESSAGE = (
    "F1HidMain: no held step notes to edit"
)
MULTI_STEP_EDIT_MESSAGE = (
    "F1: Multi-step toggle — release step pads before editing"
)
LOOP_RECORDING_MESSAGE = (
    "F1HidMain: cannot change loop length while the selected clip slot "
    "is recording"
)
PENDING_COPY_REMINDER_PREFIX = "F1: Pending page copy — "
LONG_NOTE_DRUM_DISABLED_MESSAGE = (
    "F1: Long notes are disabled on Drum tracks"
)
LONG_NOTE_MELODIC_ONLY_MESSAGE = (
    "F1: Long notes are available on Melodic tracks only"
)
LONG_NOTE_OTHER_PAGE_MESSAGE = (
    "F1: Long-note range must stay on the current 16-step page"
)
LONG_NOTE_SAME_STEP_MESSAGE = (
    "F1: Long-note range needs a later end step"
)
LONG_NOTE_END_BEFORE_START_MESSAGE = (
    "F1: Long-note end must come after the start step"
)
LONG_NOTE_HOLD_MESSAGE = (
    "F1: Long note %d steps — release step pads to commit"
)
LONG_NOTE_RANGE_MESSAGES = {
    LongNoteRangeError.SAME_STEP: LONG_NOTE_SAME_STEP_MESSAGE,
    LongNoteRangeError.END_BEFORE_START: LONG_NOTE_END_BEFORE_START_MESSAGE,
    LongNoteRangeError.OTHER_PAGE: LONG_NOTE_OTHER_PAGE_MESSAGE,
}
STEP_CONT_MATCHED_COLOURS = (
    PadColour.STEP_CONT_MATCHED_LOW,
    PadColour.STEP_CONT_MATCHED_MID,
    PadColour.STEP_CONT_MATCHED_HIGH,
)
STEP_CONT_OTHER_COLOURS = (
    PadColour.STEP_CONT_OTHER_LOW,
    PadColour.STEP_CONT_OTHER_MID,
    PadColour.STEP_CONT_OTHER_HIGH,
)

STEP_PARAMETER_LABELS = {
    StepParameter.VELOCITY: "Velocity",
    StepParameter.GATE: "Gate/Length",
    StepParameter.PITCH: "Pitch",
    StepParameter.RATCHET: "Ratchet",
    StepParameter.NUDGE: "Nudge",
}

# Direct held-step knob mapping K1-K4 = Velocity, Gate, Nudge, Ratchet.
STEP_KNOB_PARAMETERS = (
    StepParameter.VELOCITY,
    StepParameter.GATE,
    StepParameter.NUDGE,
    StepParameter.RATCHET,
)

# TYPE + S preset-parameter assignment (no Pitch target).
PRESET_ASSIGNMENT_BY_BUTTON = {
    "S1": StepParameter.VELOCITY,
    "S2": StepParameter.GATE,
    "S3": StepParameter.NUDGE,
    "S4": StepParameter.RATCHET,
}


def _clip_kind_status(kind):
    if kind is ClipKind.AUDIO:
        return AUDIO_CLIP_MESSAGE
    if kind is ClipKind.UNSUPPORTED:
        return NON_MIDI_CLIP_MESSAGE
    return None


@dataclass
class _HeldStepItem:
    pad_index: int
    original: HeldStepTarget
    draft: HeldStepTarget
    new_event: bool
    was_empty_clip: bool
    clip_key: object
    clear_on_release: bool


@dataclass
class _LongNoteGesture:
    """Long-note range draft built while the gesture pads are held."""

    range: object
    start_is_new: bool
    was_empty_clip: bool
    clip_key: object
    start_target: object
    original_start_notes: tuple
    start_notes: tuple
    notes_to_clear: tuple


class StepsSubMode(LayerHandler):
    """Steps grid, loop/page navigation, drafts, parameters and feedback."""

    __module__ = __name__

    def __init__(self, context, engine=None):
        super(StepsSubMode, self).__init__(context)
        self._model = (
            engine if engine is not None else SequencerEngine(context)
        )
        # Page / loop / auto-follow / playhead state (in-memory session only).
        self._step_page = 0
        self._auto_follow = False
        self._auto_follow_playing_page = None
        self._playhead_step = None
        self._playhead_tracker = ClipPlaybackTracker(
            resync_beats=STEP_PLAYHEAD_RESYNC_BEATS
        )
        self._playhead_timeline = None
        self._playhead_pulse_key = None
        self._playhead_scheduled = {}
        self._playhead_horizon_beats = None
        self._playhead_pending = ()
        self._playhead_tempo = None
        self._rendered_pad_colours = [None] * 16
        self._render_breath_level = None
        self._sequence_steps = STEPS_PER_BAR
        self._working_loop_steps = STEPS_PER_BAR
        self._working_loop_initialized = False
        self._observed_loop_state = None
        self._suppress_pending_loop_inheritance = False
        # Pending page-copy state (in-memory only, keyed by clip identity).
        self._known_clip_pages = {}
        self._pending_copy_baselines = {}
        self._last_copy_undo = None
        self._refresh_track_identity = None
        self._refresh_slot_identity = None
        self._refresh_clip_kind = None
        self._observed_record_state = False
        # Held-step draft state.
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
        self._held_step_start_global = None
        self._held_step_release_suppressed = False
        self._long_note_gesture = None
        self._dim_pick_voices = ()
        self._dim_pick_index = -1
        self._dim_pick_pad_index = None
        self._last_breath_level = None
        # Armed S preset parameter (persists in memory; default Velocity).
        self._armed_step_parameter = StepParameter.VELOCITY
        # Release-action suppression for S/SIZE modifier gestures.
        self._suppressed_actions = set()

    # -- observable state --------------------------------------------------

    @property
    def model(self):
        return self._model

    @property
    def step_page(self):
        return self._step_page + 1

    @property
    def sequence_steps(self):
        return self._sequence_steps

    @property
    def working_loop_steps(self):
        return self._working_loop_steps

    @property
    def auto_follow(self):
        return self._auto_follow

    @property
    def playhead_step(self):
        return self._playhead_step

    @property
    def held_step_index(self):
        return self._held_step_index

    @property
    def held_step_indices(self):
        return frozenset(self._held_step_indices)

    @property
    def batch_active(self):
        return bool(self._held_step_batch_mode)

    @property
    def armed_step_parameter(self):
        return self._armed_step_parameter

    @property
    def held_step_notes(self):
        target = self._held_step_target
        return () if target is None else tuple(target.notes)

    @property
    def long_note_range(self):
        """Pending long-note range while the gesture pads are held."""
        gesture = self._long_note_gesture
        return None if gesture is None else gesture.range

    @property
    def pending_loop_beats(self):
        """Loop length (beats) new clips inherit (used by CAPTURE recording)."""
        return self._working_loop_steps * STEP_BEATS

    def pending_copy_hint(self):
        """Copy reminder for the selected clip, or ``None`` when none."""
        return self._pending_copy_hint()

    # -- lifecycle ---------------------------------------------------------

    def refresh(self):
        """Reload context and clip state; discard any uncommitted draft."""
        self._reset_held_step_state()
        previous_clip_kind = self._refresh_clip_kind
        backend = self._context.backend
        current_track = safe_call(backend.selected_track, default=None)
        current_slot = safe_call(backend.selected_clip_slot, default=None)
        track_identity = live_object_identity(current_track)
        slot_identity = live_object_identity(current_slot)
        track_changed = track_identity != self._refresh_track_identity
        slot_changed = slot_identity != self._refresh_slot_identity
        selection_changed = track_changed or slot_changed
        self._model.refresh()
        if track_changed or slot_changed:
            self._model.clear_drum_page_display_override()
            self._suppressed_actions.clear()
        self._refresh_loop_state(previous_clip_kind, selection_changed)
        self._refresh_clip_kind = self._model.clip_kind
        self._refresh_track_identity = track_identity
        self._refresh_slot_identity = slot_identity
        self._refresh_playback_state()
        self._observed_record_state = self._record_state_active()
        if selection_changed:
            hint = self._pending_copy_hint()
            if hint is not None:
                self._context.show_info(
                    PENDING_COPY_REMINDER_PREFIX + hint
                )

    def tick(self):
        if self._model.poll_external_change():
            self.refresh()
            self._context.refresh_feedback()
            return
        loop_state = None
        if self._model.track_mode is not TrackMode.NONE:
            loop_state = self._observed_clip_loop_state()
            if self._loop_token_for(loop_state) != self._observed_loop_state:
                self.refresh()
                self._context.refresh_feedback()
                return
        previous_head = self._playhead_step
        previous_page = self._step_page
        record_state = self._record_state_active()
        record_changed = record_state != self._observed_record_state
        if record_changed:
            self._observed_record_state = record_state
        self._refresh_playback_state(loop_state)
        breathing_changed = self._tick_breathing()
        if (
            self._playhead_step != previous_head
            or self._step_page != previous_page
            or record_changed
            or breathing_changed
        ):
            self._context.refresh_feedback()

    def _invalidate_render_cache(self):
        """Repaint every pad on the next render (base frame was overwritten)."""
        self._rendered_pad_colours = [None] * 16

    def invalidate_feedback_cache(self):
        """Controller cleared helper pulses or reset the surface."""
        self._invalidate_render_cache()
        self._forget_playhead_pulses()

    def clear_playhead_pulses(self):
        """Clear helper playhead pulses (leaving Steps view or opening menus)."""
        self._clear_playhead_pulses()

    def release_holds(self):
        self._reset_held_step_state()
        self._suppressed_actions.clear()
        self._model.clear_drum_page_display_override()
        self._invalidate_render_cache()

    def has_held_state(self):
        return bool(
            self._held_step_index is not None
            or self._held_step_indices
            or self._held_step_batch_mode
            or self._long_note_gesture is not None
            or self._dim_pick_voices
            or self._dim_pick_pad_index is not None
        )

    def on_layer_deactivated(self):
        self.release_holds()

    def _reset_held_step_state(self):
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
        self._held_step_start_global = None
        self._held_step_release_suppressed = False
        self._long_note_gesture = None
        self._dim_pick_voices = ()
        self._dim_pick_index = -1
        self._dim_pick_pad_index = None

    def _held_buttons(self):
        getter = getattr(self._context, "held_buttons", None)
        if not callable(getter):
            return frozenset()
        try:
            return frozenset(getter() or ())
        except Exception:
            return frozenset()

    def _consume_modifier(self, name):
        consumer = getattr(self._context, "consume_modifier", None)
        if callable(consumer):
            try:
                consumer(name)
            except Exception:
                pass

    def display_hold(self):
        if self._held_step_indices:
            return True
        held = self._held_buttons()
        return bool(
            held.intersection(("S1", "S2", "S3", "S4", "TYPE", "SIZE", "CAPTURE"))
        )

    def display_idle_value(self):
        if self._model.track_mode is TrackMode.DRUM:
            override = self._model.drum_page_display_override
            if override is not None:
                return override
        return self._step_page + 1

    def button_led_state(self, name):
        if name == "TYPE":
            return (
                LedState.BRIGHT
                if "TYPE" in self._held_buttons()
                else LedState.OFF
            )
        if name == "SIZE":
            return (
                LedState.BRIGHT
                if "SIZE" in self._held_buttons()
                else LedState.OFF
            )
        return None

    def _settle_display(self):
        self._context.display.set_hold(self.display_hold())
        self._context.display.refresh(
            None, self.display_idle_value()
        )

    # -- loop state / pending loop inheritance -----------------------------

    def _steps_from_beats(self, beats):
        value = finite_float(beats, BAR_BEATS)
        if value <= 0.0:
            value = BAR_BEATS
        steps = int(round(value / STEP_BEATS))
        return max(1, min(MAX_SEQUENCE_STEPS, steps))

    def _observed_clip_loop_state(self):
        state = safe_call(
            self._context.backend.selected_clip_loop_state, default=None
        )
        return state if isinstance(state, ClipLoopState) else None

    def _loop_token_for(self, clip_loop):
        if clip_loop is not None:
            return (
                "clip",
                round(float(clip_loop.length_beats), 4),
                bool(clip_loop.looping),
                round(float(clip_loop.loop_start), 4),
                round(float(clip_loop.loop_end), 4),
            )
        return ("pending", int(self._working_loop_steps))

    def _observed_loop_token(self):
        return self._loop_token_for(self._observed_clip_loop_state())

    def _should_inherit_working_loop(
        self, clip_loop, previous_clip_kind, selection_changed
    ):
        if self._record_state_active():
            return False
        if not self._working_loop_initialized:
            return False
        if self._model.clip_kind is not ClipKind.MIDI:
            return False
        if self._model.clip_notes:
            return False
        creator = getattr(
            self._context.backend,
            "selected_clip_created_by_session",
            None,
        )
        if callable(creator) and safe_bool(creator):
            return False
        current_steps = self._steps_from_beats(clip_loop.length_beats)
        if not selection_changed:
            return previous_clip_kind is not ClipKind.MIDI
        return current_steps == STEPS_PER_BAR

    def _apply_working_loop_length_to_selected_clip(self):
        if self._record_state_active():
            self._context.report_error(LOOP_RECORDING_MESSAGE)
            return False
        if not self._working_loop_initialized:
            self._working_loop_steps = STEPS_PER_BAR
            self._working_loop_initialized = True
        target = self._working_loop_steps * STEP_BEATS
        if safe_bool(
            self._context.backend.set_selected_clip_loop_length, target
        ):
            self._model.reload_clip_state()
            return True
        self._context.report_error(LOOP_WRITE_FAILED_MESSAGE)
        return False

    def _refresh_loop_state(
        self, previous_clip_kind=None, selection_changed=False
    ):
        suppress = self._suppress_pending_loop_inheritance
        self._suppress_pending_loop_inheritance = False
        clip_loop = self._observed_clip_loop_state()
        if (
            self._model.clip_kind is ClipKind.MIDI
            and clip_loop is not None
        ):
            current_steps = self._steps_from_beats(clip_loop.length_beats)
            if not self._working_loop_initialized:
                self._working_loop_steps = current_steps
                self._working_loop_initialized = True
            if (
                not suppress
                and self._should_inherit_working_loop(
                    clip_loop, previous_clip_kind, selection_changed
                )
            ):
                self._apply_working_loop_length_to_selected_clip()
                updated = self._observed_clip_loop_state()
                if updated is not None:
                    current_steps = self._steps_from_beats(
                        updated.length_beats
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

    # -- pending page copy state -------------------------------------------

    def _pages_from_steps(self, steps):
        return pages_from_steps(steps)

    def _sync_copy_extension_state(self):
        if self._model.clip_kind is not ClipKind.MIDI:
            return
        key = self._clip_copy_key()
        if key is None:
            return
        pages = self._pages_from_steps(self._sequence_steps)
        extension_state_update(
            self._known_clip_pages,
            self._pending_copy_baselines,
            key,
            pages,
        )

    def _pending_copy_hint(self):
        if self._model.clip_kind is not ClipKind.MIDI:
            return None
        key = self._clip_copy_key()
        if key is None:
            return None
        baseline = self._pending_copy_baselines.get(key)
        current_pages = self._pages_from_steps(self._sequence_steps)
        return pending_copy_hint(baseline, current_pages)

    # -- undo integration ---------------------------------------------------

    def before_undo(self):
        """Validate and claim copy-undo metadata before Live undoes."""
        copy_undo = self._last_copy_undo
        self._last_copy_undo = None
        if copy_undo is None or len(copy_undo) != 4:
            return None
        self._model.reload_clip_state()
        key, _baseline, _pages, signature = copy_undo
        if self._clip_copy_key() != key:
            return None
        if (
            clip_notes_signature(self._model.clip_notes)
            != signature
        ):
            return None
        return copy_undo

    def after_undo(self, token, succeeded):
        """Restore pending copy state or refresh after the undo call."""
        if not succeeded:
            if token is not None:
                self._last_copy_undo = token
            return
        if token is not None:
            key, baseline = token[0], token[1]
            if key is not None:
                self._pending_copy_baselines[key] = baseline
        self._reset_held_step_state()
        self._after_clip_mutation()
        self._refresh_playback_state()
        self._context.refresh_feedback()

    # -- playback / auto-follow --------------------------------------------

    def _refresh_playback_state(self, loop_state=None):
        backend = self._context.backend
        song_playing = safe_bool(
            getattr(backend, "song_is_playing", lambda: False)
        )
        step = None
        clip_playing = False
        self._playhead_timeline = None
        if song_playing:
            if safe_bool(
                getattr(backend, "selected_clip_is_playing", lambda: False)
            ):
                clip_playing = True
                position = safe_float(
                    getattr(
                        backend,
                        "selected_clip_playing_position",
                        lambda: 0.0,
                    )
                )
                if loop_state is None:
                    loop_state = self._observed_clip_loop_state()
                origin = 0.0
                looping = True
                loop_length = None
                if loop_state is not None:
                    looping = bool(getattr(loop_state, "looping", True))
                    if looping:
                        origin = max(
                            0.0, float(loop_state.loop_start)
                        )
                        loop_length = max(
                            0.0, float(loop_state.length_beats)
                        )
                    else:
                        origin = max(
                            0.0,
                            float(
                                getattr(
                                    loop_state, "start_marker", 0.0
                                )
                            ),
                        )
                        loop_length = max(
                            0.0,
                            float(
                                getattr(
                                    loop_state, "end_marker", 0.0
                                )
                            )
                            - origin,
                        )
                sequence_beats = max(
                    STEP_BEATS, self._sequence_steps * STEP_BEATS
                )
                if loop_length is None or loop_length <= 0.0:
                    loop_length = sequence_beats
                tempo = safe_call(
                    getattr(backend, "song_tempo", None),
                    default=120.0,
                )
                tempo = finite_float(tempo, 120.0)
                if tempo <= 0.0:
                    tempo = 120.0
                relative_observed = position - origin
                key = (
                    self._model.clip_identity,
                    bool(looping),
                    round(loop_length, 6),
                    round(origin, 6),
                    round(sequence_beats, 6),
                )
                # The Steps grid wraps by its own sequence length exactly as
                # sequence_step_number_at_position did, so use that length as
                # the tracker loop even for non-looping clips.
                relative = self._playhead_tracker.advance(
                    key,
                    relative_observed,
                    self._now(),
                    tempo,
                    sequence_beats,
                    True,
                )
                if relative is not None:
                    step = sequence_step_number_at_position(
                        relative,
                        loop_beats=sequence_beats,
                        step_count=max(1, self._sequence_steps),
                    )
                    if (
                        self._model.track_mode is not TrackMode.NONE
                        and self._model.clip_kind is ClipKind.MIDI
                    ):
                        self._playhead_timeline = (
                            sequence_beats,
                            tempo,
                        )
            else:
                self._playhead_tracker.reset()
        else:
            self._playhead_tracker.reset()
        self._playhead_step = None
        if (
            clip_playing
            and step is not None
            and self._model.track_mode is not TrackMode.NONE
            and self._model.clip_kind is ClipKind.MIDI
        ):
            self._playhead_step = step
            play_page = max(
                0,
                min(
                    STEP_PAGE_COUNT - 1,
                    (step - 1) // STEPS_PER_PAGE,
                ),
            )
            if self._auto_follow and not self._held_step_indices:
                if play_page != self._auto_follow_playing_page:
                    self._step_page = play_page
                self._auto_follow_playing_page = play_page
            else:
                self._auto_follow_playing_page = None
        else:
            if clip_playing and (
                self._model.track_mode is TrackMode.NONE
                or self._model.clip_kind is not ClipKind.MIDI
            ):
                self._playhead_tracker.reset()
            self._auto_follow_playing_page = None
        self._update_playhead_pulses()

    # -- playhead pulse scheduling -----------------------------------------

    def _visible_playhead_step_pads(self):
        page_start = self._step_page * STEPS_PER_PAGE
        pads = []
        for local in range(STEPS_PER_PAGE):
            global_index = page_start + local
            if 0 <= global_index < self._sequence_steps:
                pads.append((global_index, local))
        return pads

    def _playhead_pulse_schedule_key(self, sequence_beats, step_pads):
        tracker = self._playhead_tracker
        return (
            self._model.clip_identity,
            round(sequence_beats, 6),
            tracker.epoch,
            tracker.revision,
            self._step_page,
            self._model.clip_revision,
            tuple(global_index for global_index, _pad in step_pads),
        )

    def _playhead_pulse_events(
        self, sequence_beats, tempo, step_pads
    ):
        unwrapped = self._playhead_tracker.unwrapped
        seconds_per_beat = 60.0 / tempo
        lookahead_beats = (
            PLAYHEAD_LOOKAHEAD_SECONDS / seconds_per_beat
        )
        low = unwrapped
        high = unwrapped + lookahead_beats
        duration_ms = max(
            1,
            min(
                2000,
                int(
                    round(
                        STEP_BEATS
                        * seconds_per_beat
                        * 1000.0
                    )
                ),
            ),
        )
        red, green, blue = PadColour.STEP_PLAYHEAD.rgb
        epoch = self._playhead_tracker.epoch
        events = []
        for global_index, pad in step_pads:
            boundary = global_index * STEP_BEATS
            k_min = int(
                math.ceil((low - boundary) / sequence_beats)
            )
            k_max = int(
                math.floor((high - boundary) / sequence_beats)
            )
            for loop_index in range(k_min, k_max + 1):
                occurrence = boundary + loop_index * sequence_beats
                if occurrence < low - 1e-9:
                    continue
                if occurrence > high + 1e-9:
                    continue
                delay_beats = max(0.0, occurrence - unwrapped)
                delay_ms = int(
                    round(
                        delay_beats * seconds_per_beat * 1000.0
                    )
                )
                event_id = (epoch, global_index, loop_index)
                pulse = (
                    pad,
                    delay_ms,
                    duration_ms,
                    red,
                    green,
                    blue,
                )
                events.append((event_id, pulse, occurrence))
        events.sort(key=lambda item: (item[2], item[1][0], item[0]))
        return events

    def _forget_playhead_pulses(self):
        self._playhead_pulse_key = None
        self._playhead_scheduled.clear()
        self._playhead_horizon_beats = None
        self._playhead_pending = ()
        self._playhead_tempo = None

    def _clear_playhead_pulses(self, force=False):
        had_schedule = bool(
            self._playhead_pulse_key is not None
            or self._playhead_pending
        )
        if not had_schedule and not force:
            return
        surface = getattr(self._context, "surface", None)
        clearer = getattr(surface, "clear_flash_pulses", None)
        if callable(clearer):
            # Scoped clear: only this scheduler's pad pulses, so other
            # schedulers sharing the queue keep theirs.
            clearer(("pads",))
        self._forget_playhead_pulses()

    def _queued_playhead_drift_seconds(self, tempo, unwrapped):
        scheduled_tempo = self._playhead_tempo
        if scheduled_tempo is None or scheduled_tempo <= 0.0:
            return 0.0
        highest = unwrapped
        for occurrence in self._playhead_scheduled.values():
            if occurrence > highest:
                highest = occurrence
        for _event_id, _pulse, occurrence in self._playhead_pending:
            if occurrence > highest:
                highest = occurrence
        remaining_beats = max(0.0, highest - unwrapped)
        old_seconds_per_beat = 60.0 / scheduled_tempo
        new_seconds_per_beat = 60.0 / tempo
        return remaining_beats * abs(
            new_seconds_per_beat - old_seconds_per_beat
        )

    def _drain_playhead_pending(self, surface, unwrapped, tempo):
        pending = self._playhead_pending
        if not pending:
            return
        appender = getattr(surface, "append_flash_pulses", None)
        if not callable(appender):
            self._playhead_pending = ()
            return
        seconds_per_beat = 60.0 / tempo
        batch = pending[:PLAYHEAD_MAX_PULSES]
        remainder = pending[PLAYHEAD_MAX_PULSES:]
        timed = []
        for event_id, pulse, occurrence in batch:
            pad, _old_delay, duration_ms, red, green, blue = pulse
            delay_ms = int(
                round(
                    max(0.0, occurrence - unwrapped)
                    * seconds_per_beat
                    * 1000.0
                )
            )
            timed.append((
                event_id,
                (pad, delay_ms, duration_ms, red, green, blue),
                occurrence,
            ))
        sent = appender([pulse for _id, pulse, _occ in timed])
        if not sent:
            return
        for event_id, _pulse, occurrence in timed:
            self._playhead_scheduled[event_id] = occurrence
        self._playhead_pending = tuple(remainder)

    def _update_playhead_pulses(self):
        surface = getattr(self._context, "surface", None)
        if surface is None:
            return
        if overlay_owns_pads(self._context):
            # The SHIFT overlay owns the pads while it is open (opening it
            # cleared all pulses). Event-driven refreshes during the
            # overlay - SHIFT+S track selection reloads the model and
            # would otherwise re-queue the playhead for the newly
            # selected playing clip - must stay quiesced; releasing SHIFT
            # requeues through the invalidation hooks.
            self._clear_playhead_pulses()
            return
        timeline = self._playhead_timeline
        if timeline is None:
            self._clear_playhead_pulses()
            return
        sequence_beats, tempo = timeline
        tracker = self._playhead_tracker
        unwrapped = tracker.unwrapped
        step_pads = self._visible_playhead_step_pads()
        key = self._playhead_pulse_schedule_key(
            sequence_beats, step_pads
        )
        if key != self._playhead_pulse_key:
            self._clear_playhead_pulses(force=True)
            self._playhead_pulse_key = key
        else:
            prune_before = unwrapped - sequence_beats * 2.0
            self._playhead_scheduled = {
                event_id: occurrence
                for event_id, occurrence
                in self._playhead_scheduled.items()
                if occurrence >= prune_before
            }
            if (
                self._queued_playhead_drift_seconds(tempo, unwrapped)
                > PLAYHEAD_TEMPO_REBASE_SECONDS
            ):
                self._clear_playhead_pulses(force=True)
                self._playhead_pulse_key = key
        if self._playhead_pending:
            self._drain_playhead_pending(surface, unwrapped, tempo)
            if self._playhead_pending:
                return
        horizon = self._playhead_horizon_beats
        remaining_seconds = 0.0
        if horizon is not None:
            remaining_seconds = (
                horizon - unwrapped
            ) * (60.0 / tempo)
        if (
            self._playhead_pulse_key is not None
            and horizon is not None
            and remaining_seconds >= PLAYHEAD_MIN_LOOKAHEAD_SECONDS
        ):
            return
        events = self._playhead_pulse_events(
            sequence_beats, tempo, step_pads
        )
        seconds_per_beat = 60.0 / tempo
        self._playhead_horizon_beats = (
            unwrapped
            + PLAYHEAD_LOOKAHEAD_SECONDS / seconds_per_beat
        )
        self._playhead_tempo = tempo
        scheduled = self._playhead_scheduled
        new_events = [
            (event_id, pulse, occurrence)
            for event_id, pulse, occurrence in events
            if event_id not in scheduled
        ]
        if not new_events:
            return
        send_events = new_events[:PLAYHEAD_MAX_PULSES]
        self._playhead_pending = tuple(
            new_events[PLAYHEAD_MAX_PULSES:]
        )
        appender = getattr(surface, "append_flash_pulses", None)
        if callable(appender):
            sent = appender(
                [pulse for _event_id, pulse, _occ in send_events]
            )
            if sent:
                for event_id, _pulse, occurrence in send_events:
                    scheduled[event_id] = occurrence
            else:
                self._playhead_pending = tuple(new_events)

    # -- pad input ---------------------------------------------------------

    def handle_pad_press(self, index, modifier):
        if not 0 <= index < 16:
            return False
        self._model.clear_drum_page_display_override()
        if modifier in ("TYPE", "S1", "S3", "S4"):
            return False
        held_buttons = self._held_buttons()
        batch_modifier = modifier == "SIZE" or "SIZE" in held_buttons
        if not batch_modifier and held_buttons.intersection(
            ("TYPE", "S1", "S3", "S4")
        ):
            return False
        if self._long_note_gesture is not None:
            return True
        if index in self._held_step_indices:
            if (
                not batch_modifier
                and not self._held_step_batch_mode
                and self._held_step_index == index
                and len(self._held_step_indices) == 1
                and not self._held_step_interacted
            ):
                self._reject_long_note(LONG_NOTE_SAME_STEP_MESSAGE)
            return True
        if batch_modifier:
            if self._held_step_batch_mode:
                item = self._make_step_hold_item(index)
                if item is None:
                    return True
                self._held_step_batch.append(item)
                self._held_step_indices.add(index)
                self._context.refresh_feedback()
                return True
            if self._held_step_indices:
                if self._held_step_interacted:
                    return True
                first_item = self._current_batch_item_from_primary()
                if first_item is None:
                    return True
                second_item = self._make_step_hold_item(index)
                if second_item is None:
                    return True
                self._held_step_batch_mode = True
                self._held_step_batch = [first_item, second_item]
                self._held_step_indices.add(index)
                self._context.refresh_feedback()
                return True
            # First pad with SIZE held: hold it as a single step until a
            # second pad while SIZE stays down turns it into a batch.
        elif self._held_step_indices:
            if (
                not self._held_step_interacted
                and self._held_step_index is not None
                and len(self._held_step_indices) == 1
            ):
                self._attempt_long_note(index)
            # Otherwise a second pad without SIZE held is ignored until
            # release (single-step edit safety).
            return True
        self._reset_held_step_state()
        self._held_step_start_global = self._global_step_index(index)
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
        self._context.refresh_feedback()
        return True

    def handle_pad_release(self, index):
        if index not in self._held_step_indices:
            return
        self._held_step_indices.discard(index)
        if self._long_note_gesture is not None:
            if self._held_step_indices:
                self._context.refresh_feedback()
                return
            gesture = self._long_note_gesture
            self._reset_held_step_state()
            self._commit_long_note(gesture)
            self._context.refresh_feedback()
            self._settle_display()
            return
        if self._held_step_batch_mode:
            if not self._held_step_indices:
                items = list(self._held_step_batch)
                self._reset_held_step_state()
                self._commit_step_batch(items)
                self._context.refresh_feedback()
                self._settle_display()
            else:
                self._held_step_index = next(
                    iter(self._held_step_indices), None
                )
                self._context.refresh_feedback()
            return
        if self._held_step_index == index:
            if self._held_step_release_suppressed:
                self._reset_held_step_state()
                self._context.refresh_feedback()
                self._settle_display()
                return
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
            self._context.refresh_feedback()
            self._settle_display()

    # -- long-note pad gesture ---------------------------------------------

    def _reject_long_note(self, message):
        self._held_step_release_suppressed = True
        self._context.show_info(message)

    def _attempt_long_note(self, end_pad_index):
        track_mode = self._model.track_mode
        if track_mode is TrackMode.DRUM:
            self._reject_long_note(LONG_NOTE_DRUM_DISABLED_MESSAGE)
            return
        if track_mode is not TrackMode.MELODIC:
            self._reject_long_note(LONG_NOTE_MELODIC_ONLY_MESSAGE)
            return
        start_global = self._held_step_start_global
        if start_global is None:
            start_global = self._global_step_index(self._held_step_index)
        end_global = self._global_step_index(end_pad_index)
        long_range, error = validate_long_note_range(
            start_global, end_global, STEPS_PER_PAGE
        )
        if long_range is None:
            self._reject_long_note(LONG_NOTE_RANGE_MESSAGES[error])
            return
        target = self._held_step_target
        if target is None:
            self._reject_long_note(NO_TARGET_CLIP_MESSAGE)
            return
        state = self._model.reload_clip_state()
        was_empty_clip = self._held_step_was_empty_clip
        start_is_new = self._held_step_new_event
        clip_key = self._held_step_clip_key
        if was_empty_clip:
            if state.kind is not ClipKind.EMPTY:
                self._reject_long_note(STEP_EDIT_FAILED_MESSAGE)
                return
        else:
            if (
                state.kind is not ClipKind.MIDI
                or self._clip_copy_key() != clip_key
            ):
                self._reject_long_note(STEP_EDIT_FAILED_MESSAGE)
                return
            if start_is_new:
                if self._step_event_notes(
                    self._model.clip_notes, long_range.start_index
                ):
                    self._reject_long_note(STEP_EDIT_FAILED_MESSAGE)
                    return
            elif not self._held_target_is_current(target):
                self._reject_long_note(STEP_EDIT_FAILED_MESSAGE)
                return
        notes_to_clear = cleared_range_notes(
            self._model.clip_notes, long_range, STEP_MATCH_TOLERANCE
        )
        original_start_notes = tuple(target.notes)
        start_notes = long_note_start_notes(
            original_start_notes, long_range.length_steps
        )
        if not start_notes:
            self._reject_long_note(NO_TARGET_CLIP_MESSAGE)
            return
        self._long_note_gesture = _LongNoteGesture(
            range=long_range,
            start_is_new=bool(start_is_new),
            was_empty_clip=bool(was_empty_clip),
            clip_key=clip_key,
            start_target=target,
            original_start_notes=original_start_notes,
            start_notes=start_notes,
            notes_to_clear=notes_to_clear,
        )
        self._held_step_indices.add(end_pad_index)
        self._held_step_clear_on_release = False
        self._context.display.show(long_range.length_steps)
        self._context.show_info(
            LONG_NOTE_HOLD_MESSAGE % long_range.length_steps
        )
        self._context.refresh_feedback()

    def _long_note_target_valid(self, gesture):
        if gesture.was_empty_clip:
            return self._model.clip_kind is ClipKind.EMPTY
        if self._model.clip_kind is not ClipKind.MIDI:
            return False
        if self._clip_copy_key() != gesture.clip_key:
            return False
        if gesture.start_is_new:
            if self._step_event_notes(
                self._model.clip_notes, gesture.range.start_index
            ):
                return False
        else:
            if gesture.start_target is None or not self._held_target_is_current(
                gesture.start_target
            ):
                return False
        if gesture.notes_to_clear:
            target = HeldStepTarget(
                step_index=gesture.range.start_index,
                notes=tuple(gesture.notes_to_clear),
                root_pitch=None,
            )
            if not self._held_target_is_current(target):
                return False
        return True

    def _update_long_note_start(
        self, gesture, notes, report_failure=True
    ):
        updates = [
            ClipNoteUpdate(
                note_id=old.note_id,
                original_pitch=old.pitch,
                original_start_time=old.start_time,
                pitch=new.pitch,
                start_time=new.start_time,
                duration=new.duration,
                velocity=new.velocity,
                probability=new.probability,
            )
            for old, new in zip(gesture.original_start_notes, notes)
        ]
        if not updates:
            return True
        updated = safe_bool(
            self._context.backend.update_clip_notes,
            updates,
            STEP_MATCH_TOLERANCE,
        )
        if not updated and report_failure:
            self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
        return updated

    def _add_long_note_start(self, gesture):
        added = safe_bool(
            self._context.backend.add_clip_notes, gesture.start_notes
        )
        if not added:
            self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
        return added

    def _remove_long_note_covered_notes(self, gesture):
        self._model.reload_clip_state()
        covered = cleared_range_notes(
            self._model.clip_notes, gesture.range, STEP_MATCH_TOLERANCE
        )
        if not covered:
            return True
        removed = self._remove_notes_batch(covered)
        if not removed:
            self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
        return removed

    def _restore_long_note_covered_notes(self, gesture):
        notes = tuple(gesture.notes_to_clear)
        if not notes:
            return True
        return safe_bool(self._context.backend.add_clip_notes, notes)

    def _commit_long_note(self, gesture):
        self._model.reload_clip_state()
        if not self._long_note_target_valid(gesture):
            self._after_clip_mutation()
            self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
            return False
        if not gesture.start_notes:
            return True
        failed = False
        with self._undo_transaction():
            if gesture.was_empty_clip:
                if not self._create_target_clip():
                    failed = True
                else:
                    self._model.reload_clip_state()
                    if self._model.clip_kind is not ClipKind.MIDI:
                        self._context.report_error(
                            CLIP_CREATE_FAILED_MESSAGE
                        )
                        failed = True
            if not failed:
                if gesture.start_is_new:
                    if not self._remove_long_note_covered_notes(gesture):
                        failed = True
                    elif not self._add_long_note_start(gesture):
                        self._restore_long_note_covered_notes(gesture)
                        failed = True
                else:
                    if not self._update_long_note_start(
                        gesture, gesture.start_notes
                    ):
                        failed = True
                    elif not self._remove_long_note_covered_notes(gesture):
                        self._update_long_note_start(
                            gesture,
                            gesture.original_start_notes,
                            report_failure=False,
                        )
                        failed = True
        if failed:
            self._after_clip_mutation()
            return False
        self._after_clip_mutation()
        suffix = self._step_inactive_suffix(gesture.range.start_index)
        self._context.show_info(
            "F1: Long note steps %d-%d — REVERSE to restore%s"
            % (
                gesture.range.start_index + 1,
                gesture.range.end_index + 1,
                suffix,
            )
        )
        return True

    # -- button input ------------------------------------------------------

    def _suppress_action(self, name):
        self._suppressed_actions.add(name)

    def handle_shared_button_press(self, name):
        self._model.clear_drum_page_display_override()
        if (
            self._held_step_index is not None
            and not self._held_step_batch_mode
        ):
            self._held_step_interacted = True

    def handle_button_press(self, name, action, modifier):
        self._model.clear_drum_page_display_override()
        if name == "TYPE":
            if (
                self._held_step_index is not None
                and not self._held_step_batch_mode
            ):
                self._held_step_interacted = True
            self._context.refresh_feedback()
            return True
        if name == "SIZE":
            if self._held_step_batch_mode:
                self._context.show_info(MULTI_STEP_EDIT_MESSAGE)
                self._consume_modifier("SIZE")
                return True
            if self._held_step_index is not None:
                self._held_step_interacted = True
                self._consume_modifier("SIZE")
                return True
            return True
        if name in STEPS_S_BUTTONS:
            if self._held_step_batch_mode:
                self._context.show_info(MULTI_STEP_EDIT_MESSAGE)
                self._suppress_action(name)
                return True
            held_buttons = self._held_buttons()
            type_active = modifier == "TYPE" or "TYPE" in held_buttons
            if type_active:
                parameter = PRESET_ASSIGNMENT_BY_BUTTON[name]
                self._armed_step_parameter = parameter
                if (
                    self._held_step_index is not None
                    and not self._held_step_batch_mode
                ):
                    self._held_step_interacted = True
                self._suppress_action(name)
                self._consume_modifier("TYPE")
                self._context.display.show(
                    STEP_PARAMETER_CODES[parameter]
                )
                self._context.show_info(
                    "F1: Preset parameter — %s"
                    % STEP_PARAMETER_LABELS[parameter]
                )
                self._context.refresh_feedback()
                return True
            if self._held_step_index is not None:
                self._held_step_interacted = True
                self._apply_steps_s_preset(name)
                self._suppress_action(name)
                self._context.refresh_feedback()
                return True
            self._context.refresh_feedback()
            return True
        if name == "BROWSE":
            return True
        if name == "ENCODER_PUSH":
            return True
        return False

    def handle_button_action(self, action, name, modifier):
        if name == "TYPE":
            return True
        if name == "SIZE":
            if modifier is not None or self._held_step_indices:
                return True
            self._toggle_auto_follow()
            return True
        if name in STEPS_S_BUTTONS:
            if name in self._suppressed_actions:
                self._suppressed_actions.discard(name)
                return True
            if (
                self._held_step_batch_mode
                or self._held_step_index is not None
                or "TYPE" in self._held_buttons()
                or modifier is not None
            ):
                return True
            self._jump_step_page(STEPS_S_BUTTONS.index(name))
            return True
        if name == "ENCODER_PUSH":
            return self._handle_encoder_push(modifier)
        return False

    def handle_button_release(self, name, action):
        if name in self._suppressed_actions:
            self._suppressed_actions.discard(name)
        if name in STEPS_S_BUTTONS or name in ("TYPE", "SIZE"):
            self._context.refresh_feedback()
            self._settle_display()

    def _toggle_auto_follow(self):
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
        self._refresh_playback_state()
        self._context.refresh_feedback()
        self._context.display.show(self._step_page + 1)
        self._context.show_info(
            "F1: Auto-follow %s" % ("ON" if self._auto_follow else "OFF")
        )

    def _jump_step_page(self, page):
        self._model.clear_drum_page_display_override()
        page = max(0, min(STEP_PAGE_COUNT - 1, int(page)))
        auto_follow_was_on = self._auto_follow
        if self._auto_follow:
            self._auto_follow = False
            self._auto_follow_playing_page = None
        self._step_page = page
        # Re-schedule playhead pulses for the newly visible page pads.
        self._refresh_playback_state()
        self._context.refresh_feedback()
        self._context.display.show(page + 1)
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
        self._context.show_info(message)

    def _apply_steps_s_preset(self, name):
        try:
            slot = STEPS_S_BUTTONS.index(name)
        except ValueError:
            return
        parameter = self._armed_step_parameter
        target = self._held_step_target
        if target is None:
            self._context.report_error(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return
        global_index = target.step_index
        edit = apply_held_step_preset(
            parameter,
            target,
            slot,
            self._model.scale,
            allow_slide=self._allow_gate_slide(),
            humanize_velocities=self._humanize_step_velocities,
        )
        if edit is None:
            self._context.report_error(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return
        if edit.changed:
            self._apply_held_step_update(
                target, edit.notes, edit.root_pitch
            )
        if edit.value is not None:
            self._context.display.show(edit.value)
        self._show_step_preset_info(parameter, edit, global_index)

    def _handle_encoder_push(self, modifier):
        if self._held_step_batch_mode:
            self._context.show_info(MULTI_STEP_EDIT_MESSAGE)
            return True
        if self._long_note_gesture is not None:
            self._context.show_info(
                LONG_NOTE_HOLD_MESSAGE
                % self._long_note_gesture.range.length_steps
            )
            return True
        if self._held_step_index is not None:
            return self._handle_held_step_encoder_push()
        if "S1" in self._held_buttons():
            if self._s1_copy_gesture_active():
                return self._copy_extended_pages()
            # S1 is held with another button: not the copy chord, and the
            # encoder push must not fall through to auditions.
            return True
        selection = self._model.active_selection
        if selection is None:
            self._context.report_error(NO_ACTIVE_SELECTION_MESSAGE)
            return True
        self._model.audition_selection(selection)
        return True

    def _handle_held_step_encoder_push(self):
        global_index = self._global_step_index(self._held_step_index)
        if self._dim_pick_can_cycle():
            return self._advance_dim_pad_pick(global_index)
        if self._dim_pad_pick_eligible(global_index):
            return self._begin_dim_pad_pick(global_index)
        return self._audition_held_draft()

    def _audition_held_draft(self):
        target = self._held_step_target
        if target is None:
            self._context.report_error(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return True
        self._held_step_interacted = True
        pitches = tuple(sorted({int(note.pitch) for note in target.notes}))
        if not pitches:
            self._context.report_error(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return True
        self._model.audition_selection(
            ActiveSelection(
                notes=pitches,
                pad_index=0,
                root_pitch=target.root_pitch,
            )
        )
        return True

    def _raw_event_notes(self, global_index):
        return self._step_event_notes(
            self._model.clip_notes, global_index
        )

    def _dim_pad_pick_eligible(self, global_index):
        if self._held_step_interacted:
            return False
        if self._model.clip_kind is not ClipKind.MIDI:
            return False
        event_notes = self._raw_event_notes(global_index)
        selection = self._model.active_selection
        selected = () if selection is None else selection.notes
        if self._model.track_mode is TrackMode.DRUM:
            # Drum voice pick works on any unedited occupied step, including a
            # lit/matched step, and cycles starting from the active voice.
            return bool(drum_pick_candidates(event_notes, selected))
        if not is_dim_occupied_event(event_notes, selected):
            return False
        return self._model.track_mode is TrackMode.MELODIC

    def _dim_pick_can_cycle(self):
        return (
            bool(self._dim_pick_voices)
            and self._dim_pick_pad_index == self._held_step_index
            and not self._held_step_interacted
        )

    def _begin_dim_pad_pick(self, global_index):
        event_notes = self._raw_event_notes(global_index)
        if not event_notes:
            return self._audition_held_draft()
        if self._model.track_mode is TrackMode.DRUM:
            selection = self._model.active_selection
            selected = () if selection is None else selection.notes
            candidates = drum_pick_candidates(event_notes, selected)
            if not candidates:
                return self._audition_held_draft()
            self._dim_pick_voices = candidates
            self._dim_pick_pad_index = self._held_step_index
            return self._apply_drum_dim_pick(global_index, 0, event_notes)
        pitches = tuple(
            sorted({int(note.pitch) for note in event_notes})
        )
        selection = self._model.select_event_pitches(pitches)
        if selection is None:
            self._context.report_error(NO_ACTIVE_SELECTION_MESSAGE)
            return True
        self._held_step_clear_on_release = False
        self._announce_dim_pick(selection)
        self._model.audition_selection(selection)
        return True

    def _advance_dim_pad_pick(self, global_index):
        event_notes = self._raw_event_notes(global_index)
        if not event_notes or not self._dim_pick_voices:
            return self._audition_held_draft()
        next_index = (self._dim_pick_index + 1) % len(
            self._dim_pick_voices
        )
        return self._apply_drum_dim_pick(
            global_index, next_index, event_notes
        )

    def _apply_drum_dim_pick(self, global_index, index, event_notes):
        if not self._dim_pick_voices:
            return True
        note = self._dim_pick_voices[index]
        selection = self._model.select_drum_note(note)
        if selection is None:
            return True
        voice_notes = tuple(
            item
            for item in event_notes
            if int(item.pitch) == int(note)
        )
        if voice_notes:
            target = HeldStepTarget(
                step_index=global_index,
                notes=voice_notes,
                root_pitch=None,
            )
            self._held_step_original_target = target
            self._held_step_target = target
            self._held_step_new_event = False
            self._held_step_was_empty_clip = False
            self._held_step_clip_key = self._clip_copy_key()
            self._held_step_clear_on_release = False
        self._dim_pick_index = index
        self._announce_dim_pick(selection)
        # Audition only the chosen voice, not the whole layered stack.
        self._model.audition_selection(selection)
        return True

    def _announce_dim_pick(self, selection):
        self._context.show_info(
            "F1: Picked %s" % self._model.selection_label(selection)
        )

    def _s1_copy_gesture_active(self):
        held = self._held_buttons()
        if "S1" not in held:
            return False
        if held - {"ENCODER_PUSH"} != {"S1"}:
            return False
        return (
            self._held_step_index is None
            and not self._held_step_indices
        )

    def _copy_extended_pages(self):
        """Copy the extended source pages into the target pages."""
        self.refresh()
        self._suppress_action("S1")
        if self._model.track_mode is TrackMode.NONE:
            self._context.report_error(NO_TRACK_MODE_MESSAGE)
            return True
        kind = self._model.clip_kind
        message = _clip_kind_status(kind)
        if message is not None:
            self._context.report_error(message)
            return True
        if kind is not ClipKind.MIDI:
            self._context.report_error(NO_TARGET_CLIP_MESSAGE)
            return True
        if self._record_state_active():
            self._context.report_error(COPY_RECORDING_MESSAGE)
            return True
        key = self._clip_copy_key()
        baseline = (
            self._pending_copy_baselines.get(key)
            if key is not None
            else None
        )
        current_pages = self._pages_from_steps(self._sequence_steps)
        if baseline is None or current_pages <= baseline:
            self._context.show_info(COPY_NOTHING_MESSAGE)
            return True
        source_notes, target_notes = partition_notes(
            self._model.clip_notes,
            baseline,
            current_pages,
            STEP_MATCH_TOLERANCE,
        )
        if not any(source_notes):
            self._context.show_info(COPY_EMPTY_SOURCE_MESSAGE)
            return True
        copied_notes = build_copied_notes(
            source_notes, baseline, current_pages
        )
        restore_notes = clone_notes(target_notes)
        self._last_copy_undo = None
        cleared = False
        added = False
        with self._undo_transaction():
            cleared = self._remove_notes_batch(target_notes)
            if cleared:
                added = safe_bool(
                    self._context.backend.add_clip_notes, copied_notes
                )
                if not added and restore_notes:
                    safe_bool(
                        self._context.backend.add_clip_notes,
                        restore_notes,
                    )
        self._after_clip_mutation()
        self._context.refresh_feedback()
        if not cleared or not added:
            self._context.report_error(COPY_FAILED_MESSAGE)
            return True
        if key is not None:
            self._pending_copy_baselines.pop(key, None)
            self._known_clip_pages[key] = current_pages
        self._last_copy_undo = (
            key,
            baseline,
            current_pages,
            clip_notes_signature(self._model.clip_notes),
        )
        self._context.show_info(
            copy_status_message(baseline, current_pages)
        )
        return True

    # -- encoder input -----------------------------------------------------

    def _modifier_active(self, name, modifier):
        if modifier == name:
            return True
        return name in self._held_buttons()

    def handle_encoder(self, delta, modifier):
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return True
        if delta == 0:
            return True
        self._model.clear_drum_page_display_override()
        if self._held_step_batch_mode:
            self._context.show_info(MULTI_STEP_EDIT_MESSAGE)
            return True
        if self._long_note_gesture is not None:
            self._context.show_info(
                LONG_NOTE_HOLD_MESSAGE
                % self._long_note_gesture.range.length_steps
            )
            return True
        if self._held_step_index is not None:
            self._held_step_interacted = True
            if self._model.track_mode is TrackMode.DRUM:
                selection = self._model.cycle_drum_selection(delta)
                if selection is not None:
                    self._retarget_held_drum_voice(selection)
                    self._context.refresh_feedback()
                return True
            self._edit_held_step_parameter(StepParameter.PITCH, delta)
            return True
        if self._modifier_active("S1", modifier):
            self._suppress_action("S1")
            self._adjust_loop_length(delta)
            return True
        if self._model.track_mode is TrackMode.DRUM and (
            self._modifier_active("S3", modifier)
            or self._modifier_active("S4", modifier)
        ):
            for name in ("S3", "S4"):
                if self._modifier_active(name, modifier):
                    self._suppress_action(name)
            selection = self._model.jump_drum_page(delta)
            if selection is not None:
                self._context.refresh_feedback()
            return True
        if modifier is not None:
            return True
        selection = self._model.cycle_selection(delta)
        if selection is not None:
            self._context.refresh_feedback()
        return True

    def _adjust_loop_length(self, delta):
        delta = int(delta)
        if delta == 0:
            return
        if self._record_state_active():
            self._context.report_error(LOOP_RECORDING_MESSAGE)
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
            self._context.display.show(new_steps)
            self._context.show_info(
                "F1: Loop length %d steps (%d bar%s)"
                % (new_steps, new_pages, "" if new_pages == 1 else "s")
            )
            return
        has_clip = self._model.clip_kind is ClipKind.MIDI
        if has_clip and not safe_bool(
            self._context.backend.set_selected_clip_loop_length,
            new_steps * STEP_BEATS,
        ):
            self._context.report_error(LOOP_WRITE_FAILED_MESSAGE)
            return
        self._working_loop_steps = new_steps
        self._working_loop_initialized = True
        self._sequence_steps = new_steps
        self._last_copy_undo = None
        if has_clip:
            self._model.reload_clip_state()
            self._observed_loop_state = self._observed_loop_token()
            self._refresh_clip_kind = self._model.clip_kind
        else:
            self._observed_loop_state = self._observed_loop_token()
        self._sync_copy_extension_state()
        self._refresh_playback_state()
        self._context.refresh_feedback()
        self._context.display.show(new_steps)
        message = "F1: Loop length %d steps (%d bar%s) — %s" % (
            new_steps,
            new_pages,
            "" if new_pages == 1 else "s",
            "clip" if has_clip else "pending clip",
        )
        hint = self._pending_copy_hint()
        if hint is not None:
            message += " — " + hint
        self._context.show_info(message)

    # -- knob / fader input ------------------------------------------------

    def handle_knob(self, index, value, modifier):
        if not 0 <= index < 4:
            return False
        try:
            raw = int(value)
        except (TypeError, ValueError):
            return False
        if self._held_step_batch_mode:
            self._context.show_info(MULTI_STEP_EDIT_MESSAGE)
            return True
        if self._long_note_gesture is not None:
            self._context.show_info(
                LONG_NOTE_HOLD_MESSAGE
                % self._long_note_gesture.range.length_steps
            )
            return True
        if self._held_step_index is not None:
            self._held_step_interacted = True
            if modifier is not None:
                return False
            parameter = STEP_KNOB_PARAMETERS[index]
            value = knob_absolute_value(
                parameter, raw, allow_slide=self._allow_gate_slide()
            )
            if value is None:
                return True
            self._set_held_step_parameter(parameter, value)
            return True
        if modifier is not None:
            return False
        self._model.handle_knob(index, raw)
        return True

    def handle_fader(self, index, value, modifier):
        if not 0 <= index < 4:
            return False
        try:
            raw = int(value)
        except (TypeError, ValueError):
            return False
        if self._held_step_batch_mode:
            self._context.show_info(MULTI_STEP_EDIT_MESSAGE)
            return True
        if self._long_note_gesture is not None:
            self._context.show_info(
                LONG_NOTE_HOLD_MESSAGE
                % self._long_note_gesture.range.length_steps
            )
            return True
        if self._held_step_index is not None:
            self._held_step_interacted = True
        if modifier is not None:
            return False
        self._model.handle_fader(index, raw)
        return True

    def _edit_held_step_parameter(self, parameter, delta):
        target = self._held_step_target
        if target is None:
            self._context.report_error(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return
        edit = edit_held_step(
            parameter,
            target,
            delta,
            self._model.scale,
            allow_slide=self._allow_gate_slide(),
        )
        self._apply_held_step_edit(parameter, target, edit)

    def _set_held_step_parameter(self, parameter, value):
        target = self._held_step_target
        if target is None:
            self._context.report_error(STEP_PARAMETER_NO_TARGET_MESSAGE)
            return
        edit = set_held_step_value(
            parameter,
            target,
            value,
            allow_slide=self._allow_gate_slide(),
        )
        self._apply_held_step_edit(parameter, target, edit)

    def _apply_held_step_edit(self, parameter, target, edit):
        if edit is None:
            if parameter is StepParameter.PITCH:
                self._context.show_info(
                    "F1: Step %d pitch unavailable outside scale"
                    % (target.step_index + 1)
                )
            return
        if not edit.changed:
            if edit.value is not None:
                self._context.display.show(edit.value)
                self._show_step_preset_info(
                    parameter, edit, target.step_index
                )
            elif parameter is StepParameter.PITCH:
                self._context.show_info(
                    "F1: Step %d pitch unavailable outside scale"
                    % (target.step_index + 1)
                )
            return
        self._apply_held_step_update(target, edit.notes, edit.root_pitch)
        if edit.value is not None:
            self._context.display.show(edit.value)
            self._show_step_preset_info(
                parameter, edit, target.step_index
            )

    def _humanize_step_velocities(
        self, notes, base_velocities, root_pitch
    ):
        return self._model.step_voicing_velocities(
            [note.pitch for note in notes],
            base_velocities,
            root_pitch,
        )

    def _apply_held_step_update(
        self, target, updated_notes, root_pitch
    ):
        self._held_step_target = HeldStepTarget(
            step_index=target.step_index,
            notes=tuple(updated_notes),
            root_pitch=root_pitch,
        )
        return True

    def _allow_gate_slide(self):
        return (
            self._model.track_mode is TrackMode.MELODIC
            and self._model.picker_mode is PickerMode.NOTES
        )

    # -- status / display messages -----------------------------------------

    def _step_inactive_suffix(self, global_index):
        return (
            " (inactive)"
            if global_index >= self._sequence_steps
            else ""
        )

    def _show_gate_slide_info(self, parameter, value, global_index):
        if parameter is not StepParameter.GATE:
            return
        label = gate_display_label(value)
        if label is None:
            return
        self._context.show_info(
            "F1: Step %d%s %s"
            % (
                global_index + 1,
                self._step_inactive_suffix(global_index),
                label,
            )
        )

    def _step_new_parameter_status(self, parameter, value):
        if parameter is StepParameter.RATCHET:
            count = int(value)
            if count <= 1:
                return "F1: Ratchet off"
            return "F1: Ratchet %dx" % count
        return None

    def _show_step_new_parameter_info(
        self, parameter, value, global_index
    ):
        message = self._step_new_parameter_status(parameter, value)
        if message is None:
            return False
        self._context.show_info(
            message + self._step_inactive_suffix(global_index)
        )
        return True

    def _show_step_preset_info(self, parameter, edit, global_index):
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
        self._context.show_info(
            "F1: Step %d%s %s"
            % (
                global_index + 1,
                self._step_inactive_suffix(global_index),
                label,
            )
        )

    # -- held-step draft capture / commit ----------------------------------

    def _global_step_index(self, pad_index):
        return self._step_page * STEPS_PER_PAGE + int(pad_index)

    def _step_start(self, global_index):
        return int(global_index) * STEP_BEATS

    def _note_in_step_window(self, note, step_start):
        return (
            step_start - STEP_MATCH_TOLERANCE
            <= note.start_time
            < step_start + STEP_BEATS - STEP_MATCH_TOLERANCE
        )

    def _step_event_notes(self, notes, global_index):
        if notes is self._model.clip_notes:
            return self._model.clip_index.notes_at(global_index)
        step_start = self._step_start(global_index)
        matched = [
            note
            for note in notes
            if self._note_in_step_window(note, step_start)
        ]
        matched.sort(key=lambda note: (note.pitch, note.start_time))
        return tuple(matched)

    def _continuation_source(self, notes, global_index):
        if notes is self._model.clip_notes:
            return self._model.clip_index.continuation_source(
                global_index
            )
        return continuation_source_step(notes, global_index)

    def _step_selection_notes(self, notes, selection, step_start):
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

    def _clip_copy_key(self):
        identity = self._model.clip_identity
        if identity is not None:
            return ("clip", identity)
        slot = safe_call(
            self._context.backend.selected_clip_slot, default=None
        )
        slot_identity = live_object_identity(slot)
        if slot_identity is not None:
            return ("slot", slot_identity)
        return None

    def _make_step_hold_item(self, pad_index):
        state = self._model.reload_clip_state()
        message = _clip_kind_status(state.kind)
        if message is not None:
            self._context.report_error(message)
            return None
        target = self._held_target_for_step(pad_index)
        if target is not None:
            return _HeldStepItem(
                pad_index=pad_index,
                original=target,
                draft=target,
                new_event=False,
                was_empty_clip=False,
                clip_key=self._clip_copy_key(),
                clear_on_release=True,
            )
        selection = self._model.active_selection
        if state.kind not in (ClipKind.EMPTY, ClipKind.MIDI):
            self._context.report_error(NO_TARGET_CLIP_MESSAGE)
            return None
        if selection is None or not selection.notes:
            if (
                self._model.track_mode is TrackMode.DRUM
                and selection is not None
            ):
                self._context.report_error(EMPTY_DRUM_PAD_MESSAGE)
            else:
                self._context.report_error(NO_TARGET_CLIP_MESSAGE)
            return None
        global_index = self._global_step_index(pad_index)
        step_start = self._step_start(global_index)
        pitches = tuple(int(pitch) for pitch in selection.notes)
        root_pitch = self._selection_root_pitch(selection)
        if (
            len(pitches) > 1
            and self._model.track_mode is TrackMode.MELODIC
        ):
            selection_root = getattr(selection, "root_pitch", None)
            if selection_root is not None:
                root_pitch = selection_root
            else:
                matched_root = self._chord_root_for_event(set(pitches))
                if matched_root is not None:
                    root_pitch = matched_root
        starts = self._model.step_note_start_times(pitches, step_start)
        velocities = self._model.selection_velocities(
            selection, root_pitch=root_pitch
        )
        draft_notes = tuple(
            ClipNote(
                pitch=pitch,
                start_time=start,
                duration=fit_step_note_duration(
                    start, STEP_BEATS, step_start
                ),
                velocity=velocity,
            )
            for pitch, start, velocity in zip(
                pitches, starts, velocities
            )
        )
        draft = HeldStepTarget(
            step_index=global_index,
            notes=draft_notes,
            root_pitch=root_pitch,
        )
        return _HeldStepItem(
            pad_index=pad_index,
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
        return _HeldStepItem(
            pad_index=self._held_step_index,
            original=self._held_step_original_target,
            draft=self._held_step_target,
            new_event=self._held_step_new_event,
            was_empty_clip=self._held_step_was_empty_clip,
            clip_key=self._held_step_clip_key,
            clear_on_release=self._held_step_clear_on_release,
        )

    def _held_target_at_global_index(self, global_index):
        if self._model.clip_kind is not ClipKind.MIDI:
            return None
        notes = self._step_event_notes(
            self._model.clip_notes, global_index
        )
        if self._model.track_mode is TrackMode.DRUM:
            selection = self._model.active_selection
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

    def _held_target_for_step(self, pad_index):
        return self._held_target_at_global_index(
            self._global_step_index(pad_index)
        )

    def _retarget_held_drum_voice(self, selection):
        """Point the held Drum step draft at the encoder-selected voice."""
        if self._held_step_index is None or selection is None:
            return
        if not selection.notes:
            return
        global_index = self._global_step_index(self._held_step_index)
        state = self._model.reload_clip_state()
        target = self._held_target_at_global_index(global_index)
        if target is not None:
            self._held_step_original_target = target
            self._held_step_target = target
            self._held_step_new_event = False
            self._held_step_clip_key = self._clip_copy_key()
            self._held_step_clear_on_release = True
            return
        step_start = self._step_start(global_index)
        pitches = tuple(int(pitch) for pitch in selection.notes)
        starts = self._model.step_note_start_times(pitches, step_start)
        velocities = self._model.selection_velocities(selection)
        draft_notes = tuple(
            ClipNote(
                pitch=pitch,
                start_time=start,
                duration=fit_step_note_duration(
                    start, STEP_BEATS, step_start
                ),
                velocity=velocity,
            )
            for pitch, start, velocity in zip(
                pitches, starts, velocities
            )
        )
        draft = HeldStepTarget(
            step_index=global_index,
            notes=draft_notes,
            root_pitch=None,
        )
        self._held_step_original_target = draft
        self._held_step_target = draft
        self._held_step_new_event = True
        self._held_step_clip_key = (
            self._clip_copy_key()
            if state.kind is ClipKind.MIDI
            else None
        )
        self._held_step_clear_on_release = False

    def _after_clip_mutation(self):
        self._model.reload_clip_state()
        self._refresh_clip_kind = self._model.clip_kind
        self._sync_copy_extension_state()

    @contextmanager
    def _undo_transaction(self):
        started = safe_bool(self._context.backend.begin_undo_step)
        try:
            yield
        finally:
            if started:
                safe_call(self._context.backend.end_undo_step)

    def _create_target_clip(self):
        if self._working_loop_initialized:
            clip_beats = max(
                BAR_BEATS, self._working_loop_steps * STEP_BEATS
            )
        else:
            clip_beats = BAR_BEATS
        created = safe_bool(self._context.backend.create_clip, clip_beats)
        if not created:
            self._context.report_error(CLIP_CREATE_FAILED_MESSAGE)
            return False
        self._model.apply_working_scale_to_clip()
        self._model.reload_clip_state()
        return True

    def _remove_notes_batch(self, notes):
        notes = tuple(notes)
        if not notes:
            return True
        note_ids = [note.note_id for note in notes]
        if all(note_id is not None for note_id in note_ids):
            return safe_bool(
                self._context.backend.remove_clip_notes_by_ids, note_ids
            )
        removed = []
        for note in notes:
            ok = safe_bool(
                self._context.backend.remove_clip_notes,
                note.pitch,
                note.start_time,
                STEP_MATCH_TOLERANCE,
            )
            if not ok:
                if removed:
                    safe_bool(
                        self._context.backend.add_clip_notes, removed
                    )
                return False
            removed.append(note)
        return True

    def _remove_step_event(self, step_notes):
        edited = True
        for note in step_notes:
            removed = safe_bool(
                self._context.backend.remove_clip_notes,
                note.pitch,
                note.start_time,
                STEP_MATCH_TOLERANCE,
            )
            if not removed:
                edited = False
        if not edited:
            self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
        return edited

    def _clear_step_target(self, target):
        self._model.reload_clip_state()
        notes = tuple(target.notes)
        if not notes:
            return True
        live_ids = {
            note.note_id
            for note in self._model.clip_notes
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
                    self._context.backend.remove_clip_notes_by_ids,
                    ids_to_remove,
                )
        else:
            with self._undo_transaction():
                cleared = self._remove_step_event(notes)
        self._after_clip_mutation()
        if cleared:
            self._last_copy_undo = None
            self._context.show_info(
                "F1: Step %d%s cleared — REVERSE to restore"
                % (
                    target.step_index + 1,
                    self._step_inactive_suffix(target.step_index),
                )
            )
            return True
        self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
        return False

    def _commit_new_held_step(
        self, original, draft, clip_key, was_empty_clip
    ):
        self._model.reload_clip_state()
        if was_empty_clip:
            if self._model.clip_kind is not ClipKind.EMPTY:
                self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
                return False
        else:
            if (
                self._model.clip_kind is not ClipKind.MIDI
                or self._clip_copy_key() != clip_key
            ):
                self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
                return False
            if (
                self._held_target_at_global_index(draft.step_index)
                is not None
            ):
                self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
                return False
        notes = tuple(draft.notes)
        if not notes:
            return True
        added = False
        with self._undo_transaction():
            if was_empty_clip:
                if not self._create_target_clip():
                    return False
                self._model.reload_clip_state()
                if self._model.clip_kind is not ClipKind.MIDI:
                    self._context.report_error(
                        CLIP_CREATE_FAILED_MESSAGE
                    )
                    return False
            added = safe_bool(
                self._context.backend.add_clip_notes, notes
            )
            if not added:
                self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
        if not added:
            self._after_clip_mutation()
            return False
        self._last_copy_undo = None
        self._after_clip_mutation()
        if original is not None:
            self._maybe_follow_pitch_change(
                original.notes, draft.notes, draft.root_pitch
            )
        self._context.show_info(
            "F1: Step %d%s added — REVERSE to restore"
            % (
                draft.step_index + 1,
                self._step_inactive_suffix(draft.step_index),
            )
        )
        return True

    def _held_target_is_current(self, target):
        live_by_id = {
            note.note_id: note
            for note in self._model.clip_notes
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
                    for live in self._model.clip_notes
                    if live.pitch == note.pitch
                    and abs(live.start_time - note.start_time)
                    <= STEP_MATCH_TOLERANCE
                ]
                if not matching:
                    return False
        return True

    def _commit_held_step_update(self, original, draft, clip_key):
        self._model.reload_clip_state()
        if (
            self._model.clip_kind is not ClipKind.MIDI
            or self._clip_copy_key() != clip_key
            or not self._held_target_is_current(original)
        ):
            self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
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
                    self._context.backend.update_clip_notes,
                    updates,
                    STEP_MATCH_TOLERANCE,
                )
        else:
            with self._undo_transaction():
                removed = self._remove_notes_batch(original.notes)
                added = False
                if removed:
                    added = safe_bool(
                        self._context.backend.add_clip_notes, draft.notes
                    )
                    if not added and original.notes:
                        safe_bool(
                            self._context.backend.add_clip_notes,
                            original.notes,
                        )
                updated = removed and added
        if not updated:
            self._after_clip_mutation()
            self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
            return False
        self._last_copy_undo = None
        self._after_clip_mutation()
        self._maybe_follow_pitch_change(
            original.notes, draft.notes, draft.root_pitch
        )
        return True

    def _commit_step_batch(self, items):
        items = list(items)
        if len(items) < 2:
            return False
        self._model.reload_clip_state()
        state = self._model
        new_items = [item for item in items if item.new_event]
        clear_items = [item for item in items if not item.new_event]
        if new_items:
            empty_items = [
                item for item in new_items if item.was_empty_clip
            ]
            existing_items = [
                item for item in new_items if not item.was_empty_clip
            ]
            if empty_items and state.clip_kind is not ClipKind.EMPTY:
                self._after_clip_mutation()
                self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
                return False
            if existing_items:
                current_key = self._clip_copy_key()
                if state.clip_kind is not ClipKind.MIDI or any(
                    item.clip_key != current_key
                    for item in existing_items
                ):
                    self._after_clip_mutation()
                    self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
                    return False
        if clear_items and state.clip_kind is not ClipKind.MIDI:
            self._after_clip_mutation()
            self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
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
            if new_items and state.clip_kind is ClipKind.EMPTY:
                if not self._create_target_clip():
                    self._after_clip_mutation()
                    return False
                self._model.reload_clip_state()
            if clear_notes:
                cleared = self._remove_notes_batch(clear_notes)
                if not cleared:
                    self._after_clip_mutation()
                    self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
                    return False
            else:
                cleared = True
            if add_notes:
                added = safe_bool(
                    self._context.backend.add_clip_notes, tuple(add_notes)
                )
                if not added:
                    if clear_notes:
                        safe_bool(
                            self._context.backend.add_clip_notes,
                            tuple(clear_notes),
                        )
                    self._after_clip_mutation()
                    self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
                    return False
            else:
                added = True
        if not cleared or not added:
            self._after_clip_mutation()
            self._context.report_error(STEP_EDIT_FAILED_MESSAGE)
            return False
        self._last_copy_undo = None
        self._after_clip_mutation()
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
        self._context.show_info(
            "F1: Steps %s %s — REVERSE to restore" % (steps, verb)
        )
        return True

    # -- pitch helpers / follow --------------------------------------------

    def _step_event_root_pitch(self, event_notes):
        if (
            not event_notes
            or self._model.track_mode is not TrackMode.MELODIC
            or self._model.scale is None
        ):
            return None
        pitches = {note.pitch for note in event_notes}
        active = self._model.active_selection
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

    def _chord_root_for_event(self, pitches):
        scale = self._model.scale
        if scale is None:
            return None
        target = tuple(sorted(pitches))
        family = chord_formula_family(scale)
        formulas = chord_formulas_for_family(family)
        inversions = list(range(MAX_CHORD_INVERSION + 1))
        formula_order = list(formulas)
        inversion_order = inversions
        if self._model.picker_mode is PickerMode.CHORDS:
            current_formula = self._model.current_chord_formula()
            formula_order = [current_formula] + [
                formula
                for formula in formulas
                if formula is not current_formula
            ]
            current_inversion = self._model.chord_inversion
            inversion_order = [current_inversion] + [
                inversion
                for inversion in inversions
                if inversion != current_inversion
            ]
        positions = [
            scale.degree_position_for_pitch(pitch) for pitch in pitches
        ]
        if any(position is None for position in positions):
            return None
        degree_count = max(1, int(scale.degree_count))
        min_degree, max_degree = scale.degree_bounds()
        low = max(
            min_degree,
            min(positions) - degree_count - 2,
        )
        high = min(max_degree, max(positions) + 2)
        if low > high:
            return None
        for formula in formula_order:
            for inversion in inversion_order:
                for degree in range(low, high + 1):
                    voicing = scale.chord_voicing_with_formula(
                        degree, formula, inversion
                    )
                    if (
                        voicing is not None
                        and tuple(sorted(voicing)) == target
                    ):
                        return scale.degree_midi(degree)
        return None

    def _selection_root_pitch(self, selection):
        if (
            self._model.track_mode is not TrackMode.MELODIC
            or self._model.scale is None
        ):
            return None
        if self._model.picker_mode is PickerMode.CHORDS:
            degree = (
                self._model.melodic_window_start + selection.pad_index
            )
            return self._model.scale.degree_midi(degree)
        if selection.notes:
            return selection.notes[0]
        return None

    @staticmethod
    def _note_pitches(notes):
        return tuple(sorted({int(note.pitch) for note in notes}))

    def _maybe_follow_pitch_change(
        self, old_notes, new_notes, root_pitch
    ):
        if (
            self._model.track_mode is not TrackMode.MELODIC
            or self._model.scale is None
        ):
            return
        if self._note_pitches(old_notes) == self._note_pitches(new_notes):
            return
        if root_pitch is None and new_notes:
            root_pitch = min(note.pitch for note in new_notes)
        if root_pitch is None:
            return
        self._model.follow_pitched_selection(root_pitch)

    # -- pad feedback ------------------------------------------------------

    def _record_state_active(self):
        backend = self._context.backend
        recorder = getattr(
            backend, "selected_clip_slot_is_recording", None
        )
        if callable(recorder) and safe_bool(recorder):
            return True
        will_record = getattr(
            backend, "selected_clip_slot_will_record", None
        )
        if callable(will_record) and safe_bool(will_record):
            return True
        return False

    def _now(self):
        return finite_float(
            safe_call(self._context.clock, default=0.0), 0.0
        )

    def _current_breathing_level(self):
        """Breathing level for the current render.

        While the selected clip plays the cycle is bar-locked to the clip's
        beat grid (one swell per bar, following tempo). When nothing is
        sounding the level holds at its lowest value: the continuation
        cells stay visible but static instead of animating a silent clip.
        """
        if self._playhead_timeline is not None:
            return song_breathing_level(
                self._playhead_tracker.unwrapped
            )
        return 0

    def _tick_breathing(self):
        level = self._current_breathing_level()
        changed = level != self._last_breath_level
        self._last_breath_level = level
        return changed and self._page_has_breathing_continuation()

    def _page_has_breathing_continuation(self):
        if self._model.clip_kind is not ClipKind.MIDI:
            return False
        if self._record_state_active():
            return False
        notes = self._model.clip_notes
        for pad_index in range(STEPS_PER_PAGE):
            if pad_index in self._held_step_indices:
                continue
            global_index = self._global_step_index(pad_index)
            if global_index >= self._sequence_steps:
                continue
            if self._step_event_notes(notes, global_index):
                continue
            if self._continuation_source(notes, global_index) is not None:
                return True
        return False

    def _selection_matches_event(self, event_notes):
        selection = self._model.active_selection
        selected = () if selection is None else selection.notes
        return event_matches_selection(event_notes, selected)

    def _breathing_colour(self, matched):
        level = self._render_breath_level
        if level is None:
            level = self._current_breathing_level()
        colours = (
            STEP_CONT_MATCHED_COLOURS
            if matched
            else STEP_CONT_OTHER_COLOURS
        )
        return colours[max(0, min(len(colours) - 1, level))]

    def _step_pad_colour(self, pad_index, recording=None):
        global_index = self._global_step_index(pad_index)
        # Base-frame priority: held white -> recording red ->
        # outside-loop/occupied content colours -> off. The running
        # playhead is not painted here: it is delivered as helper pulses
        # (yellow overlay for exactly one step) so its timing follows the
        # helper's 60 Hz clock instead of the ~10 Hz Python paint loop.
        # The pulse overlays recording red exactly like the old paint
        # precedence (playhead over red), and the helper's white guard
        # keeps a held pad white while its playhead pulse is active.
        if pad_index in self._held_step_indices:
            return PadColour.WHITE
        inactive = global_index >= self._sequence_steps
        if recording is None:
            recording = self._record_state_active()
        if recording:
            return PadColour.STEP_RECORD
        return self._step_content_colour(
            pad_index, global_index, inactive
        )

    def _step_content_colour(self, pad_index, global_index, inactive):
        if self._model.clip_kind is not ClipKind.MIDI:
            return PadColour.OFF
        notes = self._model.clip_notes
        event_notes = self._step_event_notes(notes, global_index)
        if event_notes:
            if inactive:
                return PadColour.STEP_OUTSIDE_LOOP
            if self._selection_matches_event(event_notes):
                return PadColour.STEP_MATCHED
            return PadColour.STEP_OTHER
        source_step = self._continuation_source(notes, global_index)
        if source_step is None:
            return PadColour.OFF
        if inactive:
            return PadColour.STEP_OUTSIDE_LOOP
        source_notes = self._step_event_notes(notes, source_step)
        return self._breathing_colour(
            self._selection_matches_event(source_notes)
        )

    def render_pads(self, surface):
        # Cache computed pad colours so unchanged pads do not re-send frame
        # commands; controller/lifecycle invalidation clears this cache
        # whenever another view or the helper surface overwrote the pads.
        self._render_breath_level = self._current_breathing_level()
        recording = self._record_state_active()
        try:
            for pad_index in range(16):
                colour = self._step_pad_colour(
                    pad_index, recording=recording
                )
                if self._rendered_pad_colours[pad_index] == colour:
                    continue
                self._rendered_pad_colours[pad_index] = colour
                surface.set_pad_colour(pad_index, colour)
        finally:
            self._render_breath_level = None

    def render_bottom_leds(self, surface):
        held = self._held_buttons()
        if "TYPE" in held:
            for index, name in enumerate(STEPS_S_BUTTONS):
                state = (
                    LedState.BRIGHT
                    if PRESET_ASSIGNMENT_BY_BUTTON[name]
                    is self._armed_step_parameter
                    else LedState.DIM
                )
                surface.set_bottom_leds(index + 1, state, state)
            return
        playing_page = None
        if self._playhead_step is not None:
            playing_page = min(
                STEP_PAGE_COUNT - 1,
                (self._playhead_step - 1) // STEPS_PER_PAGE,
            )
        for page, name in enumerate(STEPS_S_BUTTONS):
            state = (
                LedState.BRIGHT
                if name in held or page == playing_page
                else LedState.OFF
            )
            surface.set_bottom_leds(page + 1, state, state)
