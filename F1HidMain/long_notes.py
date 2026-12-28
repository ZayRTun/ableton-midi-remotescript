"""Pure long-note, continuation and dim-pad pick helpers.

All functions here are side-effect free: range validation, note collection
and duration rewriting for the long-note pad gesture, continuation-cell
inference and breathing phase for pad feedback, chord-voicing matching for
dim-pad picks and dim-pad target/voice selection predicates.
"""

import math
from dataclasses import dataclass, replace
from enum import Enum

from .backend import STEP_BEATS
from .scale import (
    MAX_CHORD_INVERSION,
    chord_formula_family,
    chord_formulas_for_family,
)
from .step_editing import gate_duration

STEP_PAGE_STEPS = 16
DEFAULT_STEP_TOLERANCE = 1e-3
LONG_NOTE_BREATH_PERIOD_SECONDS = 2.0
LONG_NOTE_BREATH_LEVEL_COUNT = 3
# Musical breathing: one full breathe cycle per bar of the playing clip,
# locked to the clip's beat grid (LOW on the downbeat, HIGH mid-bar).
LONG_NOTE_BREATH_CYCLE_BEATS = 4.0


class LongNoteRangeError(Enum):
    """Why a start/end long-note range was rejected."""

    SAME_STEP = "same_step"
    END_BEFORE_START = "end_before_start"
    OTHER_PAGE = "other_page"


@dataclass(frozen=True)
class LongNoteRange:
    """Validated inclusive long-note range on one 16-step page."""

    start_index: int
    end_index: int
    length_steps: int


def validate_long_note_range(
    start_index, end_index, steps_per_page=STEP_PAGE_STEPS
):
    """Return ``(LongNoteRange, None)`` or ``(None, LongNoteRangeError)``."""
    start = int(start_index)
    end = int(end_index)
    if start // steps_per_page != end // steps_per_page:
        return None, LongNoteRangeError.OTHER_PAGE
    if end == start:
        return None, LongNoteRangeError.SAME_STEP
    if end < start:
        return None, LongNoteRangeError.END_BEFORE_START
    return (
        LongNoteRange(
            start_index=start,
            end_index=end,
            length_steps=end - start + 1,
        ),
        None,
    )


def note_step_index(start_time, tolerance=DEFAULT_STEP_TOLERANCE):
    """Step cell containing a note start (same window as Steps editing)."""
    value = float(start_time)
    return int(math.floor((value + float(tolerance)) / STEP_BEATS))


def cleared_range_notes(notes, long_range, tolerance=DEFAULT_STEP_TOLERANCE):
    """Notes whose starts fall in the covered cells after the start cell."""
    covered = []
    for note in notes or ():
        cell = note_step_index(note.start_time, tolerance)
        if long_range.start_index < cell <= long_range.end_index:
            covered.append(note)
    return tuple(covered)


def long_note_start_notes(notes, length_steps):
    """Apply the inclusive whole-step Gate duration to every start note."""
    duration = gate_duration(int(length_steps))
    return tuple(replace(note, duration=duration) for note in notes or ())


def continuation_source_step(
    notes, cell_index, tolerance=DEFAULT_STEP_TOLERANCE
):
    """Start step index of a note spanning into ``cell_index``, else None.

    A cell is a continuation when a note that started in an earlier cell
    still sounds past the cell start (half-open note end at exact cell
    boundaries does not continue). When several notes cover the cell, the
    nearest preceding start wins so its start-event colour is used.
    """
    cell = int(cell_index)
    cell_start = cell * STEP_BEATS
    source = None
    for note in notes or ():
        start_time = float(note.start_time)
        duration = float(note.duration)
        if duration <= 0.0:
            continue
        start_cell = note_step_index(start_time, tolerance)
        if start_cell < 0 or start_cell >= cell:
            continue
        if start_time + duration - cell_start > tolerance:
            if source is None or start_cell > source:
                source = start_cell
    return source


def _triangle_level(phase, levels):
    """Map a 0..1 cycle phase to a triangular level index."""
    level_count = max(1, int(levels))
    if level_count == 1:
        return 0
    phase = float(phase)
    if not math.isfinite(phase):
        phase = 0.0
    triangle = 1.0 - abs(2.0 * phase - 1.0)
    index = int(round(triangle * (level_count - 1)))
    return max(0, min(level_count - 1, index))


def breathing_level(
    now,
    period=LONG_NOTE_BREATH_PERIOD_SECONDS,
    levels=LONG_NOTE_BREATH_LEVEL_COUNT,
):
    """Deterministic triangular breathing phase index ``0..levels-1``.

    Free-running on the wall clock; used as the fallback when the transport
    is stopped. While the selected clip plays, prefer
    :func:`song_breathing_level`, which locks the cycle to the bar grid.
    """
    try:
        value = float(now)
    except (TypeError, ValueError):
        value = 0.0
    if not math.isfinite(value):
        value = 0.0
    try:
        cycle = float(period)
    except (TypeError, ValueError):
        cycle = LONG_NOTE_BREATH_PERIOD_SECONDS
    if not math.isfinite(cycle) or cycle <= 0.0:
        cycle = LONG_NOTE_BREATH_PERIOD_SECONDS
    phase = (value % cycle) / cycle
    return _triangle_level(phase, levels)


def song_breathing_level(
    beats,
    cycle_beats=LONG_NOTE_BREATH_CYCLE_BEATS,
    levels=LONG_NOTE_BREATH_LEVEL_COUNT,
):
    """Bar-locked triangular breathing level from a beat position.

    One full breathe cycle per bar: LOW on the downbeat, HIGH at the
    middle of the bar, LOW again at the next downbeat. ``beats`` is the
    continuous clip-relative beat position (a playback tracker's unwrapped
    value), so the cycle follows tempo automatically.
    """
    try:
        value = float(beats)
    except (TypeError, ValueError):
        value = 0.0
    if not math.isfinite(value):
        value = 0.0
    try:
        cycle = float(cycle_beats)
    except (TypeError, ValueError):
        cycle = LONG_NOTE_BREATH_CYCLE_BEATS
    if not math.isfinite(cycle) or cycle <= 0.0:
        cycle = LONG_NOTE_BREATH_CYCLE_BEATS
    phase = (value % cycle) / cycle
    return _triangle_level(phase, levels)


def event_matches_selection(event_notes, selection_notes):
    """True when the active selection pitches are all in the event."""
    selected = {int(pitch) for pitch in (selection_notes or ())}
    if not selected:
        return False
    pitches = {int(note.pitch) for note in (event_notes or ())}
    return selected.issubset(pitches)


def is_dim_occupied_event(event_notes, selection_notes):
    """Occupied event that does not match the active selection."""
    return bool(event_notes) and not event_matches_selection(
        event_notes, selection_notes
    )


def drum_pick_candidates(event_notes, active_notes=()):
    """Drum voices at a step in pick-cycle order.

    The cycle starts at the currently active voice when that voice is present
    at the step, then continues in ascending MIDI pitch order with wrap-around.
    When the active voice is absent, the cycle starts at the lowest pitch.
    All voices present at the step are included so a lit matched step can
    cycle away from its current active voice too.
    """
    pitches = sorted({int(note.pitch) for note in (event_notes or ())})
    if not pitches:
        return ()
    start = 0
    for pitch in active_notes or ():
        pitch = int(pitch)
        if pitch in pitches:
            start = pitches.index(pitch)
            break
    return tuple(pitches[start:] + pitches[:start])


@dataclass(frozen=True)
class ChordEventMatch:
    """Recognized chord voicing for a melodic step event."""

    formula_index: int
    formula: object
    inversion: int
    degree: int
    pitches: tuple


def find_chord_event_match(
    scale,
    pitches,
    preferred_formula_index=None,
    preferred_inversion=None,
):
    """Search the scale's chord formulas/inversions for an exact voicing."""
    if scale is None:
        return None
    target = tuple(sorted({int(pitch) for pitch in (pitches or ())}))
    if len(target) < 2:
        return None
    positions = [scale.degree_position_for_pitch(pitch) for pitch in target]
    if any(position is None for position in positions):
        return None
    formulas = chord_formulas_for_family(chord_formula_family(scale))
    if not formulas:
        return None
    formula_indices = list(range(len(formulas)))
    if preferred_formula_index is not None:
        try:
            preferred = int(preferred_formula_index)
        except (TypeError, ValueError):
            preferred = None
        if preferred is not None and 0 <= preferred < len(formulas):
            formula_indices = [preferred] + [
                index for index in formula_indices if index != preferred
            ]
    inversions = list(range(MAX_CHORD_INVERSION + 1))
    if preferred_inversion is not None:
        try:
            preferred_inv = int(preferred_inversion)
        except (TypeError, ValueError):
            preferred_inv = None
        if preferred_inv in inversions:
            inversions = [preferred_inv] + [
                value for value in inversions if value != preferred_inv
            ]
    degree_count = max(1, int(scale.degree_count))
    min_degree, max_degree = scale.degree_bounds()
    low = max(min_degree, min(positions) - degree_count - 2)
    high = min(max_degree, max(positions) + 2)
    if low > high:
        return None
    for formula_index in formula_indices:
        formula = formulas[formula_index]
        for inversion in inversions:
            for degree in range(low, high + 1):
                voicing = scale.chord_voicing_with_formula(
                    degree, formula, inversion
                )
                if (
                    voicing is not None
                    and tuple(sorted(voicing)) == target
                ):
                    return ChordEventMatch(
                        formula_index=formula_index,
                        formula=formula,
                        inversion=inversion,
                        degree=degree,
                        pitches=target,
                    )
    return None
