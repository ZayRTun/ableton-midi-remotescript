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
CLIP_PLAYBACK_PHASE_DEADBAND_SECONDS = 0.02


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
        "anchor_unwrapped",
        "rate",
        "last_observed",
        "last_observed_time",
        "last_advance_time",
        "expected_since_observed",
        "epoch",
    )

    def __init__(
        self, key, anchor_time, anchor_unwrapped, rate, last_observed,
        last_observed_time, epoch,
    ):
        self.key = key
        self.anchor_time = anchor_time
        self.anchor_unwrapped = anchor_unwrapped
        self.rate = rate
        self.last_observed = last_observed
        self.last_observed_time = last_observed_time
        self.last_advance_time = anchor_time
        self.expected_since_observed = 0.0
        self.epoch = epoch


class ClipPlaybackTracker:
    """Smooth a clip playback position across stale or stepped updates.

    Live can report ``clip.playing_position`` in coarse steps or leave it
    unchanged for spans of beats. Scheduling pulses from that stale value
    makes note timing jump, so the timeline advances from the monotonic clock
    between observations. Observations that move consistently with elapsed
    time keep the predicted timeline; a seek, replay, or clip/tempo/loop
    change starts a new epoch and jumps the anchor to the observation.

    ``unwrapped`` is the predicted beat position since the current epoch
    started and keeps increasing across loop wraps, so callers can identify
    each loop occurrence of a note. ``epoch`` changes whenever the timeline
    resets and tells callers to discard previously scheduled events.
    """

    __module__ = __name__

    def __init__(
        self,
        resync_beats=CLIP_PLAYBACK_RESYNC_BEATS,
        phase_deadband_seconds=CLIP_PLAYBACK_PHASE_DEADBAND_SECONDS,
    ):
        self._resync_beats = max(0.0, finite_float(resync_beats, 0.5))
        # Observations wobbling less than this around the prediction are
        # ignored. Flash/playhead timelines keep the tight default because
        # their sources track audio closely; blink-grade timelines over
        # coarse song-time reads pass a wider deadband so observation noise
        # does not churn the schedule.
        self._phase_deadband_seconds = max(
            0.0, finite_float(phase_deadband_seconds, 0.02)
        )
        self._state = None
        self._unwrapped = 0.0
        self._epoch = 0
        self._revision = 0

    @property
    def unwrapped(self):
        return self._unwrapped

    @property
    def epoch(self):
        return self._epoch

    @property
    def revision(self):
        """Monotonic counter for every timeline re-anchor or reset."""
        return self._revision

    def reset(self):
        if self._state is None:
            return
        self._state = None
        self._epoch += 1
        self._revision += 1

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
            self._epoch += 1
            self._revision += 1
            self._unwrapped = observed_relative
            self._state = _ClipPlaybackState(
                key,
                current_time,
                observed_relative,
                rate,
                observed_relative,
                current_time,
                self._epoch,
            )
            return observed_relative
        elapsed_total = max(0.0, current_time - state.anchor_time)
        # Accumulate expected progress between observations using the rate
        # that was active for that interval. A tempo change therefore never
        # retroactively applies the new rate to earlier time.
        advance_elapsed = max(
            0.0, current_time - state.last_advance_time
        )
        state.expected_since_observed += advance_elapsed * state.rate / 60.0
        state.last_advance_time = current_time
        if rate != state.rate:
            # Move the prediction anchor forward at the previous rate before
            # applying the new rate. This keeps the timeline continuous
            # through gradual tempo automation instead of resetting the
            # epoch on every sample.
            state.anchor_unwrapped += elapsed_total * state.rate / 60.0
            state.anchor_time = current_time
            state.rate = rate
            elapsed_total = 0.0
        predicted_unwrapped = (
            state.anchor_unwrapped + elapsed_total * rate / 60.0
        )
        if looping:
            predicted = predicted_unwrapped % loop
        elif predicted_unwrapped > loop:
            self.reset()
            return None
        else:
            predicted = predicted_unwrapped
        self._unwrapped = predicted_unwrapped
        movement = wrapped_position_difference(
            observed_relative, state.last_observed, loop, looping
        )
        if abs(movement) > 1e-9:
            expected = state.expected_since_observed
            mismatch = movement - expected
            if looping:
                mismatch %= loop
                if mismatch > loop / 2.0:
                    mismatch -= loop
            if abs(mismatch) > self._resync_beats:
                self._epoch += 1
                self._revision += 1
                self._unwrapped = observed_relative
                self._state = _ClipPlaybackState(
                    key,
                    current_time,
                    observed_relative,
                    rate,
                    observed_relative,
                    current_time,
                    self._epoch,
                )
                return observed_relative
            # A live observation is the audio engine's phase reference.
            # Correct meaningful phase drift to it without resetting the
            # epoch, but bump the revision so callers can rebase helper
            # pulses whose deadlines were computed from the previous phase.
            correction = wrapped_position_difference(
                observed_relative, predicted, loop, looping
            )
            correction_seconds = abs(correction) * 60.0 / rate
            if correction_seconds > self._phase_deadband_seconds:
                anchor_unwrapped = predicted_unwrapped + correction
                self._unwrapped = anchor_unwrapped
                state.anchor_time = current_time
                state.anchor_unwrapped = anchor_unwrapped
                state.rate = rate
                self._revision += 1
                predicted = (
                    anchor_unwrapped % loop
                    if looping
                    else anchor_unwrapped
                )
            state.last_observed = observed_relative
            state.last_observed_time = current_time
            state.expected_since_observed = 0.0
            return predicted
        return predicted
