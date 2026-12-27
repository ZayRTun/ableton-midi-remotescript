"""Pure humanization engine for F1HidMain.

Velocity Variation applies a symmetric discrete triangular random offset
around a note's base velocity, scaled relative to that base (VEL percent,
with a minimum range of +/-1) and clamped to the MIDI velocity bounds 1-127.
With VEL at 0 velocity variation is off: base velocities are returned
unchanged and the random generator is not drawn from. Voicing Tilt and
Strum are independent stages and still apply according to their settings.

Voicing Tilt deterministically shapes a chord's base velocities before
Velocity Variation draws its per-note offsets. Positive tilt keeps the
highest note's base velocity and lowers every other note by the tilt amount
(clamped at 1); negative tilt keeps the notes carrying the true root pitch
(matched by pitch class so inversions and octave-doubled roots are
emphasized together) and lowers the rest. Single-note selections and unisons
(all notes the same pitch) skip tilt, tilt 0 disables shaping, and tilt never
raises a note above its base velocity.

The engine takes settings values and note data plus an injected random
generator: it has no Live, bridge or surface access and never uses a global
random generator. Strum scheduling is likewise pure: given notes and the
STRM millisecond setting it returns the low-to-high note order and per-note
delays in seconds (note i delayed by i * strum_ms).
"""

import random

MIN_VELOCITY = 1
MAX_VELOCITY = 127
MIN_OFFSET_MAGNITUDE = 1
STEP_STRUM_MAX_SPREAD_FRACTION = 0.75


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


def _finite_float(value, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or abs(number) == float("inf"):
        return default
    return number


def step_strum_offsets(notes, strum_ms, tempo, step_beats):
    """Return low-to-high onset offsets in beats for one chord step.

    The lowest pitch stays on the step start; higher pitches receive their
    pitch-rank delay converted from milliseconds at the supplied tempo. The
    whole spread is scaled down when needed so the last note remains well
    inside the step window (75% of ``step_beats`` maximum).
    """
    pitches = tuple(int(note) for note in notes or ())
    zeros = (0.0,) * len(pitches)
    if len(pitches) <= 1:
        return zeros
    strum = _finite_float(strum_ms, 0.0)
    if strum <= 0.0:
        return zeros
    rate = _finite_float(tempo, 120.0)
    if rate <= 0.0:
        rate = 120.0
    step = _finite_float(step_beats, 0.0)
    if step <= 0.0:
        return zeros
    unique = sorted(set(pitches))
    if len(unique) <= 1:
        return zeros
    rank = {pitch: index for index, pitch in enumerate(unique)}
    seconds_per_beat = 60.0 / rate
    raw = tuple(
        rank[pitch] * (strum / 1000.0) / seconds_per_beat
        for pitch in pitches
    )
    max_offset = max(raw)
    max_spread = step * STEP_STRUM_MAX_SPREAD_FRACTION
    if max_offset > max_spread and max_offset > 0.0:
        scale = max_spread / max_offset
        return tuple(offset * scale for offset in raw)
    return raw


class ChordVoicing:
    """Chord note pitches paired with base velocities and an optional root.

    ``notes`` and ``base_velocities`` correspond positionally; ``root_pitch``
    is the chord's true root pitch for negative Voicing Tilt (None for
    selections without one).
    """

    __slots__ = ("notes", "base_velocities", "root_pitch")
    __module__ = __name__

    def __init__(self, notes, base_velocities, root_pitch=None):
        self.notes = tuple(int(note) for note in notes)
        self.base_velocities = tuple(base_velocities)
        self.root_pitch = root_pitch

    def tilted_base_velocities(self, voicing_tilt):
        """Return deterministic Voicing Tilt-shaped base velocities.

        Positive ``voicing_tilt`` keeps the highest note position(s) at base
        and lowers every other note by the tilt amount, clamped at 1.
        Negative tilt keeps notes whose pitch class matches ``root_pitch`` at
        base and lowers the rest by the magnitude; because matching is by
        pitch class, an inversion that raises the root still matches and
        octave-doubled roots are kept together. Single-note selections and
        unisons (all notes the same pitch) skip tilt, tilt 0 disables
        shaping, negative tilt without a root pitch skips shaping, and no
        note is ever raised above its base velocity.
        """
        note_values = self.notes
        bases = self.base_velocities
        tilt = int(voicing_tilt)
        magnitude = abs(tilt)
        if (
            magnitude == 0
            or len(note_values) <= 1
            or len(set(note_values)) <= 1
            or len(bases) != len(note_values)
        ):
            return bases

        def lowered(base):
            return min(base, max(MIN_VELOCITY, base - magnitude))

        if tilt > 0:
            top = max(note_values)
            return tuple(
                base if note == top else lowered(base)
                for note, base in zip(note_values, bases)
            )
        if self.root_pitch is None:
            return bases
        root_class = int(self.root_pitch) % 12
        return tuple(
            base if note % 12 == root_class else lowered(base)
            for note, base in zip(note_values, bases)
        )


def tilt_base_velocities(
    notes, base_velocities, voicing_tilt, root_pitch=None
):
    """Return deterministic Voicing Tilt-shaped base velocities for a chord.

    Convenience wrapper over :meth:`ChordVoicing.tilted_base_velocities`.
    """
    return ChordVoicing(
        notes, base_velocities, root_pitch
    ).tilted_base_velocities(voicing_tilt)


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
        first = int(self._rng.randint(0, limit))
        second = int(self._rng.randint(0, limit))
        return first - second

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

    def final_chord_velocities(
        self, chord, velocity_variation, voicing_tilt
    ):
        """Tilt-shape a chord voicing, then apply Velocity Variation."""
        shaped_bases = chord.tilted_base_velocities(voicing_tilt)
        return self.final_velocities(shaped_bases, velocity_variation)
