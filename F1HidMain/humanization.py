"""Pure humanization engine for F1HidMain.

Velocity Variation applies a symmetric discrete triangular random offset
around a note's base velocity, scaled relative to that base (VEL percent,
with a minimum range of +/-1) and clamped to the MIDI velocity bounds 1-127.
With VEL at 0 the base velocity is returned unchanged and the random
generator is not drawn from, preserving the fixed-velocity behavior.

The engine takes settings values and note data plus an injected random
generator: it has no Live, bridge or surface access and never uses a global
random generator. Strum scheduling is likewise pure: given notes and the
STRM millisecond setting it returns the low-to-high note order and per-note
delays in seconds (note i delayed by i * strum_ms). Voicing Tilt builds on
the same pure seam in a later ticket.
"""

import random

MIN_VELOCITY = 1
MAX_VELOCITY = 127
MIN_OFFSET_MAGNITUDE = 1


def clamp_velocity(velocity):
    """Clamp ``velocity`` to the MIDI velocity range 1-127."""
    return max(MIN_VELOCITY, min(MAX_VELOCITY, int(velocity)))


def strum_delays_seconds(note_count, strum_ms):
    """Return per-note strum delays in seconds, low-to-high.

    The first note (index 0) has zero delay so it sounds immediately; note
    ``i`` is delayed by ``i * strum_ms`` milliseconds. A non-positive STRM
    value yields zero delays; the caller bypasses scheduling entirely at
    STRM 0.
    """
    count = max(0, int(note_count))
    milliseconds = max(0.0, float(strum_ms))
    return tuple(
        index * milliseconds / 1000.0 for index in range(count)
    )


def strum_schedule(notes, strum_ms):
    """Return ``((note, delay_seconds), ...)`` sorted low-to-high."""
    ordered = sorted(int(note) for note in notes)
    delays = strum_delays_seconds(len(ordered), strum_ms)
    return tuple(zip(ordered, delays))


def max_velocity_offset(base_velocity, velocity_variation):
    """Return the largest absolute offset for ``base_velocity`` at VEL%.

    The range is ``velocity_variation`` percent of the base velocity, rounded
    to the nearest whole velocity, with a floor of +/-1 whenever VEL is above
    zero so low bases still vary. VEL 0 disables variation entirely.
    """
    variation = max(0, int(velocity_variation))
    if variation == 0:
        return 0
    scaled = int(round(int(base_velocity) * variation / 100.0))
    return max(MIN_OFFSET_MAGNITUDE, scaled)


class HumanizationEngine:
    """Pure Velocity Variation calculations over an injected RNG."""

    __module__ = __name__

    def __init__(self, rng=None):
        self._rng = rng if rng is not None else random.Random()

    def velocity_offset(self, base_velocity, velocity_variation):
        """Draw one symmetric discrete triangular offset centered on zero."""
        limit = max_velocity_offset(base_velocity, velocity_variation)
        if limit <= 0:
            return 0
        low = int(self._rng.randint(0, limit))
        high = int(self._rng.randint(0, limit))
        return low - high

    def final_velocity(self, base_velocity, velocity_variation):
        """Return the final velocity for one note."""
        if max(0, int(velocity_variation)) == 0:
            return base_velocity
        base = clamp_velocity(base_velocity)
        offset = self.velocity_offset(base, velocity_variation)
        return clamp_velocity(base + offset)

    def final_velocities(self, base_velocities, velocity_variation):
        """Return final velocities for each note, drawing independently."""
        if max(0, int(velocity_variation)) == 0:
            return tuple(base_velocities)
        return tuple(
            self.final_velocity(base, velocity_variation)
            for base in base_velocities
        )
