"""Playback grid calculations for 16/32/48/64-step sequences."""

from .backend import BAR_BEATS, STEP_BEATS, STEPS_PER_BAR
from .safety import finite_float


def step_number_at_position(position) -> int:
    """Map a beat position to a 1-based step 1..16 on the first-bar grid.

    Steps are 1/16 notes over the first 4 beats (bar). Positions wrap modulo
    4 beats so looping or longer clips repeat the 16-step playhead.
    """
    return sequence_step_number_at_position(
        position, loop_beats=BAR_BEATS, step_count=STEPS_PER_BAR
    )


def sequence_step_number_at_position(
    position, loop_beats=BAR_BEATS, step_count=STEPS_PER_BAR
) -> int:
    """Map a beat position to a 1-based step within a sequence loop."""
    beats = finite_float(position, 0.0)
    loop = finite_float(loop_beats, BAR_BEATS)
    if loop <= 0.0:
        loop = BAR_BEATS
    try:
        steps = max(1, int(step_count))
    except (TypeError, ValueError):
        steps = STEPS_PER_BAR
    wrapped = beats % loop
    index = int(wrapped / STEP_BEATS)
    return max(0, min(steps - 1, index)) + 1
