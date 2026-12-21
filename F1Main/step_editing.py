"""Armed step parameter definitions and value math for Steps-mode edits.

SIZE cycles these parameters. Melodic modes use Velocity -> Gate/Length ->
Pitch -> Nudge; Drum mode skips Pitch. Each held step is a step event: its
notes (one note, a chord, or a drum hit) are edited together. Each parameter
has a default used when a fresh step is placed, and a display value shown
while the held step is edited (Velocity 0-127, Gate sub-steps 25/50/75
percent of one step then 1-16 steps, Pitch resulting scale degree 1-N, Nudge
0-99 percent late). Gate display codes below one step are percent-of-step
values 25 (1/64 note), 50 (1/32 note), 75 (3/4 of 1/16 note); whole steps
show 1-16. Pitch transposes the step event diatonically from the event's
root pitch.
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
GATE_OVERLAP_TOLERANCE = 1e-6
NUDGE_MIN = 0
NUDGE_MAX = 99
NUDGE_DEFAULT = 0
VELOCITY_PRESETS = (32, 64, 96, 127)
GATE_PRESETS = (1, 2, 4, GATE_SLIDE_VALUE)
GATE_PRESETS_WITHOUT_SLIDE = (1, 2, 4, 16)
PITCH_PRESETS_OCTAVES = (-2, -1, 1, 2)
NUDGE_PRESETS = (0, 33, 66, 99)


class StepParameter(Enum):
    VELOCITY = "velocity"
    GATE = "gate"
    PITCH = "pitch"
    NUDGE = "nudge"


STEP_PARAMETER_CODES = {
    StepParameter.VELOCITY: 1,
    StepParameter.GATE: 2,
    StepParameter.PITCH: 3,
    StepParameter.NUDGE: 4,
}
MELODIC_PARAMETER_ORDER = (
    StepParameter.VELOCITY,
    StepParameter.GATE,
    StepParameter.PITCH,
    StepParameter.NUDGE,
)
DRUM_PARAMETER_ORDER = (
    StepParameter.VELOCITY,
    StepParameter.GATE,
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


def allowed_gate_values(
    max_duration: float | None = None,
    allow_slide: bool = False,
):
    """Return allowed gate codes in ascending duration order.

    ``max_duration`` prevents extending a note into the start of a later
    same-pitch note (Live removes overlapping same-pitch notes).
    """
    if max_duration is None:
        values = list(GATE_VALUE_ORDER)
        if allow_slide:
            values.append(GATE_SLIDE_VALUE)
        return tuple(values)
    limit = float(max_duration) + GATE_OVERLAP_TOLERANCE
    values = [
        value
        for value in GATE_VALUE_ORDER
        if gate_duration(value) <= limit
    ]
    if allow_slide and GATE_SLIDE_DURATION <= limit:
        values.append(GATE_SLIDE_VALUE)
    return tuple(values)


def next_gate_value(
    current: int,
    delta: int,
    allow_slide: bool = False,
    max_duration: float | None = None,
) -> int:
    values = list(allowed_gate_values(max_duration, allow_slide))
    try:
        current_int = int(current)
    except (TypeError, ValueError):
        current_int = GATE_DEFAULT
    if not values:
        return current_int
    if current_int not in values:
        allowed_normal = [
            value for value in values if value != GATE_SLIDE_VALUE
        ]
        max_allowed = allowed_normal[-1] if allowed_normal else values[-1]
        current_duration = gate_duration(current_int)
        if current_duration > gate_duration(max_allowed):
            return max_allowed
        lower = [
            value
            for value in values
            if gate_duration(value) <= current_duration
            + GATE_OVERLAP_TOLERANCE
        ]
        current_int = lower[-1] if lower else values[0]
    index = values.index(current_int)
    try:
        delta_int = int(delta)
    except (TypeError, ValueError):
        delta_int = 0
    target = max(0, min(len(values) - 1, index + delta_int))
    return values[target]


def clamp_nudge(nudge: int) -> int:
    return max(NUDGE_MIN, min(NUDGE_MAX, int(nudge)))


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
    return tuple(replace(note, velocity=value) for note in target.notes)


def _read_gate(target: HeldStepTarget) -> int:
    return gate_steps_from_duration(target.notes[0].duration)


def _write_gate(target: HeldStepTarget, steps: int) -> tuple[ClipNote, ...]:
    duration = gate_duration(steps)
    return tuple(replace(note, duration=duration) for note in target.notes)


def _read_nudge(target: HeldStepTarget) -> int:
    step_start = target.step_index * STEP_BEATS
    return nudge_from_start(target.notes[0].start_time, step_start)


def _write_nudge(target: HeldStepTarget, nudge: int) -> tuple[ClipNote, ...]:
    step_start = target.step_index * STEP_BEATS
    start_time = nudge_start_time(step_start, nudge)
    return tuple(replace(note, start_time=start_time) for note in target.notes)


@dataclass(frozen=True)
class _NumericEditSpec:
    """Read current value, clamp shifted value, and write it onto notes."""

    read: Callable[[HeldStepTarget], int]
    clamp: Callable[[int], int]
    write: Callable[[HeldStepTarget, int], tuple[ClipNote, ...]]


NUMERIC_STEP_EDITORS = {
    StepParameter.VELOCITY: _NumericEditSpec(
        _read_velocity, clamp_velocity, _write_velocity
    ),
    StepParameter.GATE: _NumericEditSpec(
        _read_gate, clamp_gate_steps, _write_gate
    ),
    StepParameter.NUDGE: _NumericEditSpec(
        _read_nudge, clamp_nudge, _write_nudge
    ),
}


def _edit_numeric(
    target: HeldStepTarget, delta: int, spec: _NumericEditSpec
) -> HeldStepEdit:
    current = spec.read(target)
    value = spec.clamp(current + delta)
    notes = spec.write(target, value)
    return HeldStepEdit(
        notes=notes,
        root_pitch=target.root_pitch,
        value=value,
        previous_value=current,
        changed=value != current,
    )


def _edit_gate(
    target: HeldStepTarget,
    delta: int,
    allow_slide: bool = False,
    max_duration: float | None = None,
) -> HeldStepEdit:
    current = _read_gate(target)
    value = next_gate_value(
        current,
        delta,
        allow_slide=allow_slide,
        max_duration=max_duration,
    )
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
    max_gate_duration: float | None = None,
) -> HeldStepEdit | None:
    """Apply the S1-S4 preset for an armed held-step parameter.

    Velocity, Gate and Nudge use absolute preset values. Pitch applies a
    relative octave move (-2, -1, +1, +2 octaves in scale degrees) from the
    target's current root pitch. ``max_gate_duration`` caps Gate values at the
    next later same-pitch note start so Live does not delete overlapping
    notes.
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
            StepParameter.NUDGE: NUDGE_PRESETS,
        }.get(parameter)
    if presets is None:
        return None
    previous = spec.read(target)
    raw_value = presets[index]
    if parameter is StepParameter.GATE:
        if is_gate_slide_value(raw_value):
            if (
                max_gate_duration is not None
                and GATE_SLIDE_DURATION
                > float(max_gate_duration) + GATE_OVERLAP_TOLERANCE
            ):
                return HeldStepEdit(
                    notes=target.notes,
                    root_pitch=target.root_pitch,
                    value=previous,
                    previous_value=previous,
                    changed=False,
                )
            value = GATE_SLIDE_VALUE
        elif max_gate_duration is not None:
            allowed = allowed_gate_values(
                max_gate_duration, allow_slide=False
            )
            if not allowed:
                return HeldStepEdit(
                    notes=target.notes,
                    root_pitch=target.root_pitch,
                    value=previous,
                    previous_value=previous,
                    changed=False,
                )
            wanted = gate_duration(clamp_gate_steps(raw_value))
            candidates = [
                candidate
                for candidate in allowed
                if gate_duration(candidate)
                <= wanted + GATE_OVERLAP_TOLERANCE
            ]
            value = candidates[-1] if candidates else allowed[0]
        else:
            value = spec.clamp(raw_value)
    else:
        value = spec.clamp(raw_value)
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
    max_gate_duration: float | None = None,
) -> HeldStepEdit | None:
    """Compute the held-step edit for ``parameter`` by ``delta`` ticks.

    Returns ``None`` when the parameter does not apply (e.g. Pitch without a
    melodic scale/root). The edit is computed only; applying it to the clip is
    the caller's responsibility.
    """
    if parameter is StepParameter.PITCH:
        return _edit_pitch(target, delta, scale)
    if parameter is StepParameter.GATE:
        return _edit_gate(
            target,
            delta,
            allow_slide=allow_slide,
            max_duration=max_gate_duration,
        )
    spec = NUMERIC_STEP_EDITORS.get(parameter)
    if spec is None:
        return None
    return _edit_numeric(target, delta, spec)
