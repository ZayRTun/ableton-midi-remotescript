"""Armed step parameter definitions and value math for Steps-mode edits.

SIZE cycles these parameters. Melodic modes use Velocity -> Gate/Length ->
Pitch -> Ratchet -> Ratchet Decay -> Nudge; Drum mode skips Pitch. Each held
step is a step event: its notes (one note, a chord, or a drum hit) are edited
together. Each parameter has a default used when a fresh step is placed, and
a display value shown while the held step is edited (Velocity 0-127, Gate
sub-steps 25/50/75 percent of one step then 1-16 steps, Pitch resulting scale
degree 1-N, Ratchet 1-4 repeats, Ratchet Decay 0-99 percent, Nudge 0-99
percent late). Gate display codes below one step are percent-of-step values 25
(1/64 note), 50 (1/32 note), 75 (3/4 of 1/16 note); whole steps show 1-16.
Pitch transposes the step event diatonically from the event's root pitch.
Ratchet repeats every event pitch inside the step and keeps Gate/Nudge
round-trippable; Ratchet Decay ramps hit velocities linearly from base down to
base*(1-decay/100) across the ratchet hits.
"""

from dataclasses import dataclass, replace
from enum import Enum
from typing import Callable

from .backend import STEP_BEATS, ClipNote, TrackMode

VELOCITY_MIN = 0
VELOCITY_MAX = 127
VELOCITY_DEFAULT = 100
GATE_MIN = 1
GATE_MAX = 16
GATE_DEFAULT = 1
GATE_3_4_CODE = 75
GATE_HALF_STEP_CODE = 50
GATE_QUARTER_STEP_CODE = 25
GATE_SUBSTEP_CODES = (
    GATE_3_4_CODE,
    GATE_HALF_STEP_CODE,
    GATE_QUARTER_STEP_CODE,
)
GATE_3_4_DURATION = STEP_BEATS * 0.75
GATE_HALF_STEP_DURATION = STEP_BEATS / 2.0
GATE_QUARTER_STEP_DURATION = STEP_BEATS / 4.0
GATE_VALUE_ORDER = (
    GATE_QUARTER_STEP_CODE,
    GATE_HALF_STEP_CODE,
    GATE_3_4_CODE,
) + tuple(range(GATE_MIN, GATE_MAX + 1))
GATE_SLIDE_VALUE = 127
GATE_SLIDE_STEPS = 1.5
GATE_SLIDE_DURATION = STEP_BEATS * GATE_SLIDE_STEPS
GATE_SLIDE_TOLERANCE = 1e-3
NUDGE_MIN = 0
NUDGE_MAX = 99
NUDGE_DEFAULT = 0
RATCHET_MIN = 1
RATCHET_MAX = 4
RATCHET_DEFAULT = 1
RATCHET_TOLERANCE = 1e-4
RATCHET_DECAY_MIN = 0
RATCHET_DECAY_MAX = 99
RATCHET_DECAY_DEFAULT = 0
RATCHET_DECAY_TOLERANCE = 2
VELOCITY_PRESETS = (32, 64, 96, 127)
GATE_PRESETS = (1, 2, 4, GATE_SLIDE_VALUE)
GATE_PRESETS_WITHOUT_SLIDE = (1, 2, 4, 16)
PITCH_PRESETS_OCTAVES = (-2, -1, 1, 2)
NUDGE_PRESETS = (0, 33, 66, 99)
RATCHET_PRESETS = (1, 2, 3, 4)
RATCHET_DECAY_PRESETS = (0, 33, 66, 99)


class StepParameter(Enum):
    VELOCITY = "velocity"
    GATE = "gate"
    PITCH = "pitch"
    RATCHET = "ratchet"
    RATCHET_DECAY = "ratchet_decay"
    NUDGE = "nudge"


# Keep existing parameter-code identities stable (1 Velocity, 2 Gate, 3 Pitch,
# 4 Nudge) and assign code 5 to Ratchet.
STEP_PARAMETER_CODES = {
    StepParameter.VELOCITY: 1,
    StepParameter.GATE: 2,
    StepParameter.PITCH: 3,
    StepParameter.NUDGE: 4,
    StepParameter.RATCHET: 5,
    StepParameter.RATCHET_DECAY: 6,
}
MELODIC_PARAMETER_ORDER = (
    StepParameter.VELOCITY,
    StepParameter.GATE,
    StepParameter.PITCH,
    StepParameter.RATCHET,
    StepParameter.RATCHET_DECAY,
    StepParameter.NUDGE,
)
DRUM_PARAMETER_ORDER = (
    StepParameter.VELOCITY,
    StepParameter.GATE,
    StepParameter.RATCHET,
    StepParameter.RATCHET_DECAY,
    StepParameter.NUDGE,
)


def parameter_order(track_mode: TrackMode) -> tuple[StepParameter, ...]:
    if track_mode is TrackMode.DRUM:
        return DRUM_PARAMETER_ORDER
    return MELODIC_PARAMETER_ORDER


def next_step_parameter(
    current: StepParameter, track_mode: TrackMode
) -> StepParameter:
    order = parameter_order(track_mode)
    try:
        index = order.index(current)
    except ValueError:
        return order[0]
    return order[(index + 1) % len(order)]


def clamp_velocity(value: int) -> int:
    return max(VELOCITY_MIN, min(VELOCITY_MAX, int(value)))


def clamp_gate_steps(steps: int) -> int:
    return max(GATE_MIN, min(GATE_MAX, int(steps)))


def is_gate_slide_value(value) -> bool:
    return value == GATE_SLIDE_VALUE


def is_gate_substep_value(value) -> bool:
    return value in GATE_SUBSTEP_CODES


def gate_display_label(value) -> str | None:
    if value == GATE_SLIDE_VALUE:
        return "Gate Slide"
    if value == GATE_3_4_CODE:
        return "Gate 3/4 step"
    if value == GATE_HALF_STEP_CODE:
        return "Gate 1/32"
    if value == GATE_QUARTER_STEP_CODE:
        return "Gate 1/64"
    return None


def gate_steps_from_duration(duration: float) -> int:
    value = float(duration)
    if abs(value - GATE_SLIDE_DURATION) <= GATE_SLIDE_TOLERANCE:
        return GATE_SLIDE_VALUE
    ratio = value / STEP_BEATS
    if ratio < 0.375:
        return GATE_QUARTER_STEP_CODE
    if ratio < 0.625:
        return GATE_HALF_STEP_CODE
    if ratio < 0.875:
        return GATE_3_4_CODE
    steps = int(round(ratio))
    return clamp_gate_steps(steps)


def gate_duration(steps: int) -> float:
    if is_gate_slide_value(steps):
        return GATE_SLIDE_DURATION
    try:
        value = int(steps)
    except (TypeError, ValueError):
        value = GATE_DEFAULT
    if value == GATE_QUARTER_STEP_CODE:
        return GATE_QUARTER_STEP_DURATION
    if value == GATE_HALF_STEP_CODE:
        return GATE_HALF_STEP_DURATION
    if value == GATE_3_4_CODE:
        return GATE_3_4_DURATION
    return clamp_gate_steps(value) * STEP_BEATS


def next_gate_value(current: int, delta: int, allow_slide: bool = False) -> int:
    values = list(GATE_VALUE_ORDER)
    if allow_slide:
        values.append(GATE_SLIDE_VALUE)
    try:
        current_int = int(current)
    except (TypeError, ValueError):
        current_int = GATE_DEFAULT
    if current_int not in values:
        if current_int == GATE_SLIDE_VALUE and not allow_slide:
            current_int = GATE_MAX
        else:
            current_int = GATE_MIN
    index = values.index(current_int)
    try:
        delta_int = int(delta)
    except (TypeError, ValueError):
        delta_int = 0
    target = max(0, min(len(values) - 1, index + delta_int))
    return values[target]


def clamp_nudge(nudge: int) -> int:
    return max(NUDGE_MIN, min(NUDGE_MAX, int(nudge)))


def clamp_ratchet(value: int) -> int:
    return max(RATCHET_MIN, min(RATCHET_MAX, int(value)))


def clamp_ratchet_decay(value: int) -> int:
    return max(RATCHET_DECAY_MIN, min(RATCHET_DECAY_MAX, int(value)))


def ratchet_hit_velocity(
    base_velocity: int, decay: int, index: int, count: int
) -> int:
    base = clamp_velocity(base_velocity)
    try:
        count = int(count)
        index = int(index)
    except (TypeError, ValueError):
        return base
    if count <= 1 or index <= 0 or decay <= 0:
        return base
    index = min(index, count - 1)
    fraction = 1.0 - (clamp_ratchet_decay(decay) / 100.0) * (
        index / float(count - 1)
    )
    value = int(round(base * fraction))
    if base > 0:
        value = max(1, value)
    return clamp_velocity(value)


def ratchet_count_from_notes(notes, step_index: int) -> int:
    """Infer F1-style ratchet count from repeated notes inside one step.

    Returns 1 unless every pitch in the step repeats the same number (2..4)
    at evenly spaced ratchet starts inside the step. Ambiguous/manual notes
    therefore read as Ratchet 1.
    """
    notes = tuple(notes)
    if len(notes) <= 1:
        return 1
    groups = {}
    for note in notes:
        groups.setdefault(int(note.pitch), []).append(note)
    counts = {len(group) for group in groups.values()}
    if len(counts) != 1:
        return 1
    count = next(iter(counts))
    if not RATCHET_MIN < count <= RATCHET_MAX:
        return 1
    interval = STEP_BEATS / count
    step_start = int(step_index) * STEP_BEATS
    first_starts = [
        min(float(note.start_time) for note in group)
        for group in groups.values()
    ]
    first_start = first_starts[0]
    if any(
        abs(start - first_start) > RATCHET_TOLERANCE
        for start in first_starts
    ):
        return 1
    offset = first_start - step_start
    if offset < -RATCHET_TOLERANCE or offset >= interval + RATCHET_TOLERANCE:
        return 1
    for group in groups.values():
        ordered = sorted(group, key=lambda note: float(note.start_time))
        if ordered[-1].start_time >= step_start + STEP_BEATS - RATCHET_TOLERANCE:
            return 1
        for index, note in enumerate(ordered):
            expected = first_start + index * interval
            if abs(float(note.start_time) - expected) > RATCHET_TOLERANCE:
                return 1
    return count


def nudge_from_start(start_time: float, step_start: float) -> int:
    offset = (float(start_time) - float(step_start)) / STEP_BEATS
    return clamp_nudge(int(round(offset * 100.0)))


def nudge_start_time(step_start: float, nudge: int) -> float:
    return float(step_start) + STEP_BEATS * (clamp_nudge(nudge) / 100.0)


@dataclass(frozen=True)
class HeldStepTarget:
    """Step-event notes captured while a step is held for editing.

    ``notes`` are all notes in the held step cell, and ``root_pitch`` tracks
    the event's note/chord root for melodic pitch edits.
    """

    step_index: int
    notes: tuple[ClipNote, ...]
    root_pitch: int | None


@dataclass(frozen=True)
class HeldStepEdit:
    notes: tuple[ClipNote, ...]
    root_pitch: int | None
    value: int | None
    previous_value: int | None
    changed: bool


def _edit_pitch(target: HeldStepTarget, delta: int, scale) -> HeldStepEdit | None:
    if scale is None or target.root_pitch is None:
        return None
    current_root = target.root_pitch
    current_degree = scale.degree_for_pitch(current_root)
    source_pitches = (current_root,) + tuple(note.pitch for note in target.notes)
    moved = scale.transpose_pitches(source_pitches, delta)
    if moved is None:
        return HeldStepEdit(
            notes=target.notes,
            root_pitch=target.root_pitch,
            value=current_degree,
            previous_value=current_degree,
            changed=False,
        )
    new_root = moved[0]
    new_pitches = moved[1:]
    notes = tuple(
        replace(note, pitch=new_pitch)
        for note, new_pitch in zip(target.notes, new_pitches)
    )
    new_degree = scale.degree_for_pitch(new_root)
    changed = new_pitches != tuple(note.pitch for note in target.notes)
    return HeldStepEdit(
        notes=notes,
        root_pitch=new_root,
        value=new_degree,
        previous_value=current_degree,
        changed=changed,
    )


def _read_velocity(target: HeldStepTarget) -> int:
    return target.notes[0].velocity


def _write_velocity(
    target: HeldStepTarget, value: int
) -> tuple[ClipNote, ...]:
    notes = tuple(target.notes)
    count = ratchet_count_from_notes(notes, target.step_index)
    value = clamp_velocity(value)
    if count <= 1:
        return tuple(replace(note, velocity=value) for note in notes)
    decay = _read_ratchet_decay(target)
    groups = {}
    for note in notes:
        groups.setdefault(int(note.pitch), []).append(note)
    updated = []
    for pitch in sorted(groups):
        ordered = sorted(
            groups[pitch], key=lambda note: float(note.start_time)
        )
        for index, note in enumerate(ordered):
            updated.append(
                replace(
                    note,
                    velocity=ratchet_hit_velocity(
                        value, decay, index, count
                    ),
                )
            )
    updated.sort(key=lambda note: (note.pitch, note.start_time))
    return tuple(updated)


def _read_ratchet(target: HeldStepTarget) -> int:
    return ratchet_count_from_notes(target.notes, target.step_index)


def _base_notes_by_pitch(notes) -> tuple[ClipNote, ...]:
    groups = {}
    for note in notes:
        groups.setdefault(int(note.pitch), []).append(note)
    bases = []
    for pitch in sorted(groups):
        ordered = sorted(
            groups[pitch], key=lambda note: float(note.start_time)
        )
        bases.append(ordered[0])
    return tuple(bases)


def _write_ratchet(
    target: HeldStepTarget, new_count: int
) -> tuple[ClipNote, ...]:
    new_count = clamp_ratchet(new_count)
    notes = tuple(target.notes)
    old_count = ratchet_count_from_notes(notes, target.step_index)
    if new_count == old_count:
        return notes
    if not notes:
        return ()
    step_start = target.step_index * STEP_BEATS
    old_interval = STEP_BEATS / old_count
    old_first = min(float(note.start_time) for note in notes)
    nudge = clamp_nudge(
        int(round(((old_first - step_start) / old_interval) * 100.0))
    )
    base_gate = _read_gate(target)
    decay = _read_ratchet_decay(target)
    new_interval = STEP_BEATS / new_count
    first_start = step_start + new_interval * (nudge / 100.0)
    duration = gate_duration(base_gate)
    if new_count > 1:
        duration = min(duration / new_count, new_interval)
    bases = _base_notes_by_pitch(notes)
    repeated = []
    for base in bases:
        for index in range(new_count):
            repeated.append(
                replace(
                    base,
                    start_time=first_start + index * new_interval,
                    duration=duration,
                    velocity=ratchet_hit_velocity(
                        base.velocity, decay, index, new_count
                    ),
                )
            )
    repeated.sort(key=lambda note: (note.pitch, note.start_time))
    return tuple(repeated)


def _read_ratchet_decay(target: HeldStepTarget) -> int:
    notes = tuple(target.notes)
    count = ratchet_count_from_notes(notes, target.step_index)
    if count <= 1:
        return RATCHET_DECAY_DEFAULT
    groups = {}
    for note in notes:
        groups.setdefault(int(note.pitch), []).append(note)
    decays = []
    for group in groups.values():
        ordered = sorted(group, key=lambda note: float(note.start_time))
        if len(ordered) != count:
            return RATCHET_DECAY_DEFAULT
        first_velocity = int(ordered[0].velocity)
        if first_velocity <= 0:
            return RATCHET_DECAY_DEFAULT
        previous = first_velocity
        for note in ordered:
            velocity = int(note.velocity)
            if velocity > previous:
                return RATCHET_DECAY_DEFAULT
            previous = velocity
        decay = int(
            round((1.0 - (int(ordered[-1].velocity) / float(first_velocity))) * 100.0)
        )
        decay = clamp_ratchet_decay(decay)
        for index, note in enumerate(ordered):
            expected = ratchet_hit_velocity(
                first_velocity, decay, index, count
            )
            if abs(int(note.velocity) - expected) > RATCHET_DECAY_TOLERANCE:
                return RATCHET_DECAY_DEFAULT
        decays.append(decay)
    if not decays or max(decays) - min(decays) > RATCHET_DECAY_TOLERANCE:
        return RATCHET_DECAY_DEFAULT
    return clamp_ratchet_decay(round(sum(decays) / len(decays)))


def _max_ratchet_decay_for_target(target: HeldStepTarget) -> int:
    count = ratchet_count_from_notes(target.notes, target.step_index)
    return RATCHET_DECAY_MAX if count > 1 else RATCHET_DECAY_DEFAULT


def _write_ratchet_decay(
    target: HeldStepTarget, decay: int
) -> tuple[ClipNote, ...]:
    notes = tuple(target.notes)
    count = ratchet_count_from_notes(notes, target.step_index)
    if count <= 1:
        return notes
    decay = clamp_ratchet_decay(decay)
    groups = {}
    for note in notes:
        groups.setdefault(int(note.pitch), []).append(note)
    updated = []
    for pitch in sorted(groups):
        ordered = sorted(
            groups[pitch], key=lambda note: float(note.start_time)
        )
        base_velocity = int(ordered[0].velocity)
        for index, note in enumerate(ordered):
            updated.append(
                replace(
                    note,
                    velocity=ratchet_hit_velocity(
                        base_velocity, decay, index, count
                    ),
                )
            )
    updated.sort(key=lambda note: (note.pitch, note.start_time))
    return tuple(updated)


def _read_gate(target: HeldStepTarget) -> int:
    count = ratchet_count_from_notes(target.notes, target.step_index)
    duration = float(target.notes[0].duration) * count
    return gate_steps_from_duration(duration)


def _write_gate(target: HeldStepTarget, steps: int) -> tuple[ClipNote, ...]:
    count = ratchet_count_from_notes(target.notes, target.step_index)
    duration = gate_duration(steps)
    if count > 1:
        interval = STEP_BEATS / count
        duration = min(duration / count, interval)
    return tuple(replace(note, duration=duration) for note in target.notes)


def _read_nudge(target: HeldStepTarget) -> int:
    step_start = target.step_index * STEP_BEATS
    count = ratchet_count_from_notes(target.notes, target.step_index)
    interval = STEP_BEATS / count
    first_start = min(float(note.start_time) for note in target.notes)
    return clamp_nudge(
        int(round(((first_start - step_start) / interval) * 100.0))
    )


def _write_nudge(target: HeldStepTarget, nudge: int) -> tuple[ClipNote, ...]:
    step_start = target.step_index * STEP_BEATS
    count = ratchet_count_from_notes(target.notes, target.step_index)
    interval = STEP_BEATS / count
    first_start = min(float(note.start_time) for note in target.notes)
    new_first = step_start + interval * (clamp_nudge(nudge) / 100.0)
    delta = new_first - first_start
    return tuple(
        replace(note, start_time=float(note.start_time) + delta)
        for note in target.notes
    )


@dataclass(frozen=True)
class _NumericEditSpec:
    """Read current value, clamp shifted value, and write it onto notes."""

    read: Callable[[HeldStepTarget], int]
    clamp: Callable[[int], int]
    write: Callable[[HeldStepTarget, int], tuple[ClipNote, ...]]
    delta_scale: int = 1
    max_for_target: Callable[[HeldStepTarget], int] | None = None


NUMERIC_STEP_EDITORS = {
    StepParameter.VELOCITY: _NumericEditSpec(
        _read_velocity, clamp_velocity, _write_velocity
    ),
    StepParameter.GATE: _NumericEditSpec(
        _read_gate, clamp_gate_steps, _write_gate
    ),
    StepParameter.RATCHET: _NumericEditSpec(
        _read_ratchet, clamp_ratchet, _write_ratchet
    ),
    StepParameter.RATCHET_DECAY: _NumericEditSpec(
        _read_ratchet_decay,
        clamp_ratchet_decay,
        _write_ratchet_decay,
        max_for_target=_max_ratchet_decay_for_target,
    ),
    StepParameter.NUDGE: _NumericEditSpec(
        _read_nudge, clamp_nudge, _write_nudge
    ),
}


def _clamp_spec_value(
    spec: _NumericEditSpec, target: HeldStepTarget, value: int
) -> int:
    clamped = spec.clamp(value)
    if spec.max_for_target is not None:
        clamped = min(clamped, spec.max_for_target(target))
    return clamped


def _edit_numeric(
    target: HeldStepTarget, delta: int, spec: _NumericEditSpec
) -> HeldStepEdit:
    current = spec.read(target)
    value = _clamp_spec_value(
        spec, target, current + int(delta) * spec.delta_scale
    )
    notes = spec.write(target, value)
    return HeldStepEdit(
        notes=notes,
        root_pitch=target.root_pitch,
        value=value,
        previous_value=current,
        changed=value != current,
    )


def _edit_gate(
    target: HeldStepTarget, delta: int, allow_slide: bool = False
) -> HeldStepEdit:
    current = _read_gate(target)
    value = next_gate_value(current, delta, allow_slide=allow_slide)
    notes = _write_gate(target, value)
    return HeldStepEdit(
        notes=notes,
        root_pitch=target.root_pitch,
        value=value,
        previous_value=current,
        changed=notes != target.notes,
    )


def apply_held_step_preset(
    parameter: StepParameter,
    target: HeldStepTarget,
    slot: int,
    scale,
    allow_slide: bool = False,
) -> HeldStepEdit | None:
    """Apply the S1-S4 preset for an armed held-step parameter.

    Velocity, Gate and Nudge use absolute preset values. Pitch applies a
    relative octave move (-2, -1, +1, +2 octaves in scale degrees) from the
    target's current root pitch.
    """
    try:
        index = int(slot)
    except (TypeError, ValueError):
        return None
    if not 0 <= index < 4:
        return None
    if parameter is StepParameter.PITCH:
        if scale is None or target.root_pitch is None:
            return None
        octave = int(getattr(scale, "degree_count", 0))
        if octave <= 0:
            return None
        return _edit_pitch(
            target, PITCH_PRESETS_OCTAVES[index] * octave, scale
        )
    spec = NUMERIC_STEP_EDITORS.get(parameter)
    if spec is None:
        return None
    if parameter is StepParameter.GATE:
        presets = (
            GATE_PRESETS if allow_slide else GATE_PRESETS_WITHOUT_SLIDE
        )
    else:
        presets = {
            StepParameter.VELOCITY: VELOCITY_PRESETS,
            StepParameter.RATCHET: RATCHET_PRESETS,
            StepParameter.RATCHET_DECAY: RATCHET_DECAY_PRESETS,
            StepParameter.NUDGE: NUDGE_PRESETS,
        }.get(parameter)
    if presets is None:
        return None
    previous = spec.read(target)
    raw_value = presets[index]
    if parameter is StepParameter.GATE and is_gate_slide_value(raw_value):
        value = GATE_SLIDE_VALUE
    else:
        value = _clamp_spec_value(spec, target, raw_value)
    notes = spec.write(target, value)
    return HeldStepEdit(
        notes=notes,
        root_pitch=target.root_pitch,
        value=value,
        previous_value=previous,
        changed=value != previous,
    )


def edit_held_step(
    parameter: StepParameter,
    target: HeldStepTarget,
    delta: int,
    scale,
    allow_slide: bool = False,
) -> HeldStepEdit | None:
    """Compute the held-step edit for ``parameter`` by ``delta`` ticks.

    Returns ``None`` when the parameter does not apply (e.g. Pitch without a
    melodic scale/root). The edit is computed only; applying it to the clip is
    the caller's responsibility.
    """
    if parameter is StepParameter.PITCH:
        return _edit_pitch(target, delta, scale)
    if parameter is StepParameter.GATE:
        return _edit_gate(target, delta, allow_slide=allow_slide)
    spec = NUMERIC_STEP_EDITORS.get(parameter)
    if spec is None:
        return None
    return _edit_numeric(target, delta, spec)
