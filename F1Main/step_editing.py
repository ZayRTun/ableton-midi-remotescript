"""Armed step parameter definitions and value math for Steps-mode edits.

SIZE cycles these parameters. Melodic modes use Velocity -> Gate/Length ->
Pitch -> Nudge; Drum mode skips Pitch. Each parameter has a default used when
a fresh step is placed, and a display value shown while the held step is
edited (Velocity 0-127, Gate 1-16 steps, Pitch resulting scale degree 1-N,
Nudge 0-99 percent late). Pitch starts at offset 0 (the selection's own
pitches) and moves in scale degrees.
"""

from enum import Enum

from .backend import STEP_BEATS, TrackMode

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
