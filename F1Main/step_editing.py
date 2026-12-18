"""Armed step parameter definitions and value math for Steps-mode edits.

SIZE cycles these parameters. Melodic modes use Velocity -> Gate/Length ->
Pitch -> Nudge; Drum mode skips Pitch. Each parameter has a default used when
a fresh step is placed, and a display value shown while the held step is
edited (Velocity 0-127, Gate 1-16 steps, Pitch resulting scale degree 1-N,
Nudge 0-99 percent late). Pitch starts at offset 0 (the selection's own
pitches) and moves in scale degrees.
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
NUDGE_MIN = 0
NUDGE_MAX = 99
NUDGE_DEFAULT = 0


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


def gate_steps_from_duration(duration: float) -> int:
    steps = int(round(float(duration) / STEP_BEATS))
    return clamp_gate_steps(steps)


def gate_duration(steps: int) -> float:
    return clamp_gate_steps(steps) * STEP_BEATS


def clamp_nudge(nudge: int) -> int:
    return max(NUDGE_MIN, min(NUDGE_MAX, int(nudge)))


def nudge_from_start(start_time: float, step_start: float) -> int:
    offset = (float(start_time) - float(step_start)) / STEP_BEATS
    return clamp_nudge(int(round(offset * 100.0)))


def nudge_start_time(step_start: float, nudge: int) -> float:
    return float(step_start) + STEP_BEATS * (clamp_nudge(nudge) / 100.0)


@dataclass(frozen=True)
class HeldStepTarget:
    """Selection notes captured while a step is held for editing.

    ``notes`` are the active selection notes at the held step, and
    ``root_pitch`` tracks the current note/chord root for melodic pitch edits.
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


def edit_held_step(
    parameter: StepParameter, target: HeldStepTarget, delta: int, scale
) -> HeldStepEdit | None:
    """Compute the held-step edit for ``parameter`` by ``delta`` ticks.

    Returns ``None`` when the parameter does not apply (e.g. Pitch without a
    melodic scale/root). The edit is computed only; applying it to the clip is
    the caller's responsibility.
    """
    if parameter is StepParameter.PITCH:
        return _edit_pitch(target, delta, scale)
    spec = NUMERIC_STEP_EDITORS.get(parameter)
    if spec is None:
        return None
    return _edit_numeric(target, delta, spec)
