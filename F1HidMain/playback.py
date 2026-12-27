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


CLIP_PLAYBACK_RESYNC_BEATS = 0.5


def clip_relative_position(
    position, origin, loop_length, looping
):
    """Return the clip playback position relative to its loop origin.

    Looping clips wrap modulo ``loop_length``; non-looping clips return
    ``None`` when the position lies outside ``0..loop_length``.
    """
    beats = finite_float(position, 0.0) - finite_float(origin, 0.0)
    loop = finite_float(loop_length, 0.0)
    if loop <= 0.0:
        return None
    if looping:
        return beats % loop
    if beats < 0.0 or beats > loop:
        return None
    return beats


def advance_clip_position(
    relative, elapsed_seconds, tempo, loop_length, looping
):
    """Advance a beat position by wall-clock time at the song tempo.

    Returns ``None`` for a non-looping clip once playback passes the end.
    """
    loop = finite_float(loop_length, 0.0)
    if loop <= 0.0:
        return None
    rate = finite_float(tempo, 120.0)
    if rate <= 0.0:
        rate = 120.0
    elapsed = max(0.0, finite_float(elapsed_seconds, 0.0))
    advanced = finite_float(relative, 0.0) + elapsed * rate / 60.0
    if looping:
        return advanced % loop
    if advanced > loop:
        return None
    return advanced


def wrapped_position_difference(
    position, reference, loop_length, looping
):
    """Return the shortest signed beat distance between two positions."""
    diff = finite_float(position, 0.0) - finite_float(reference, 0.0)
    if not looping:
        return diff
    loop = finite_float(loop_length, 0.0)
    if loop <= 0.0:
        return diff
    diff %= loop
    if diff > loop / 2.0:
        diff -= loop
    return diff


class _ClipPlaybackState:
    __slots__ = (
        "key",
        "anchor_time",
        "anchor_relative",
        "last_observed",
        "last_observed_time",
    )

    def __init__(
        self, key, anchor_time, anchor_relative, last_observed,
        last_observed_time,
    ):
        self.key = key
        self.anchor_time = anchor_time
        self.anchor_relative = anchor_relative
        self.last_observed = last_observed
        self.last_observed_time = last_observed_time


class ClipPlaybackTracker:
    """Smooth a clip playback position across stale or stepped updates.

    Live can report ``clip.playing_position`` in coarse steps or leave it
    unchanged for spans of beats. Rescheduling helper pulses from that stale
    value replaces future pulses before they fire, so the timeline advances
    from the monotonic clock between observations. Observations that move
    consistently with elapsed time keep the predicted timeline; a seek or
    replay jumps the anchor to the observation.
    """

    __module__ = __name__

    def __init__(self, resync_beats=CLIP_PLAYBACK_RESYNC_BEATS):
        self._resync_beats = max(0.0, finite_float(resync_beats, 0.5))
        self._state = None

    def reset(self):
        self._state = None

    def advance(
        self, key, observed, now, tempo, loop_length, looping
    ):
        loop = finite_float(loop_length, 0.0)
        if loop <= 0.0:
            self.reset()
            return None
        rate = finite_float(tempo, 120.0)
        if rate <= 0.0:
            rate = 120.0
        current_time = finite_float(now, 0.0)
        observed_relative = clip_relative_position(
            observed, 0.0, loop, looping
        )
        if observed_relative is None:
            self.reset()
            return None
        state = self._state
        if state is None or state.key != key:
            self._state = _ClipPlaybackState(
                key, current_time, observed_relative, observed_relative,
                current_time,
            )
            return observed_relative
        predicted = advance_clip_position(
            state.anchor_relative,
            current_time - state.anchor_time,
            rate,
            loop,
            looping,
        )
        if predicted is None:
            self.reset()
            return None
        movement = wrapped_position_difference(
            observed_relative, state.last_observed, loop, looping
        )
        if abs(movement) > 1e-9:
            elapsed = max(0.0, current_time - state.last_observed_time)
            expected = elapsed * rate / 60.0
            mismatch = movement - expected
            if looping:
                mismatch %= loop
                if mismatch > loop / 2.0:
                    mismatch -= loop
            if abs(mismatch) > self._resync_beats:
                self._state = _ClipPlaybackState(
                    key, current_time, observed_relative,
                    observed_relative, current_time,
                )
                return observed_relative
            state.last_observed = observed_relative
            state.last_observed_time = current_time
        return predicted
