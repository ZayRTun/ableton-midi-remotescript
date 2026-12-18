"""Playback grid calculations for the first-bar 16-step display."""

from .backend import BAR_BEATS, STEP_BEATS, STEPS_PER_BAR
from .safety import finite_float


def step_number_at_position(position) -> int:
    """Map a beat position to a 1-based step 1..16 on the first-bar grid.

    Steps are 1/16 notes over the first 4 beats (bar). Positions wrap modulo
    4 beats so looping or longer clips repeat the 16-step playhead.
    """
    beats = finite_float(position, 0.0)
    wrapped = beats % BAR_BEATS
    index = int(wrapped / STEP_BEATS)
    return max(0, min(STEPS_PER_BAR - 1, index)) + 1
