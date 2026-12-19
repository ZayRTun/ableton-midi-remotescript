"""Live global scale handling and melodic picker note generation.

Octave numbers follow Ableton Live's display convention where C3 is MIDI note
60. The picker starts its root at octave 3 (root MIDI note 60 + root pitch
class). Octave shifts are clamped to octave numbers 0..8 and, more tightly, so
every generated picker note stays within MIDI 0..127.
"""

from dataclasses import dataclass

MAJOR_SCALE_INTERVALS = (0, 2, 4, 5, 7, 9, 11)
CHORD_TRIAD_OFFSETS = (0, 2, 4)
CHORD_SEVENTH_OFFSETS = (0, 2, 4, 6)
MAX_CHORD_INVERSION = 2
PICKER_NOTE_COUNT = 16
BASE_OCTAVE = 3
MIN_OCTAVE = 0
MAX_OCTAVE = 8
MIDI_MIN_NOTE = 0
MIDI_MAX_NOTE = 127


def normalize_scale_intervals(raw_intervals) -> tuple[int, ...]:
    """Return sorted semitone offsets, falling back to major when invalid."""
    if raw_intervals is None:
        return MAJOR_SCALE_INTERVALS
    try:
        values = list(raw_intervals)
    except TypeError:
        return MAJOR_SCALE_INTERVALS
    if not values:
        return MAJOR_SCALE_INTERVALS
    offsets = []
    for value in values:
        if isinstance(value, bool):
            return MAJOR_SCALE_INTERVALS
        try:
            offset = int(value)
        except (TypeError, ValueError):
            return MAJOR_SCALE_INTERVALS
        if offset != value or not 0 <= offset <= 11:
            return MAJOR_SCALE_INTERVALS
        offsets.append(offset)
    if 0 not in offsets:
        offsets.append(0)
    return tuple(sorted(set(offsets)))


@dataclass(frozen=True)
class Scale:
    root_note: int  # pitch class 0..11
    intervals: tuple[int, ...]

    @property
    def degree_count(self) -> int:
        return len(self.intervals)

    def _degree_to_midi(self, absolute_degree: int) -> int:
        length = len(self.intervals)
        return (
            self.root_note
            + 12 * (absolute_degree // length)
            + self.intervals[absolute_degree % length]
        )

    def _absolute_degree_position(self, pitch: int) -> int | None:
        pitch = int(pitch)
        offset = (pitch - self.root_note) % 12
        try:
            degree_index = self.intervals.index(offset)
        except ValueError:
            return None
        length = len(self.intervals)
        octave_index = (pitch - self.root_note - offset) // 12
        return octave_index * length + degree_index

    def picker_notes(
        self, octave: int, count: int = PICKER_NOTE_COUNT
    ) -> tuple[int, ...]:
        length = len(self.intervals)
        base_degree = (octave + 2) * length
        return tuple(
            self._degree_to_midi(base_degree + index)
            for index in range(count)
        )

    def degree_for_index(self, index: int) -> int:
        return index % len(self.intervals) + 1

    def degree_for_pitch(self, pitch: int) -> int | None:
        """Return the 1-based scale degree of ``pitch``, or None if not in scale."""
        offset = (int(pitch) - self.root_note) % 12
        try:
            return self.intervals.index(offset) + 1
        except ValueError:
            return None

    def transpose_pitches(
        self, pitches, delta: int
    ) -> tuple[int, ...] | None:
        """Transpose all pitches by scale degrees, clamped to MIDI 0..127.

        Boundary clamp: instead of rejecting an out-of-range move, movement
        stops at the furthest common degree shift that keeps every pitch
        inside MIDI 0..127. Every result stays in scale; because the degree
        mapping is strictly increasing, distinct pitches remain distinct and
        a chord keeps its intervals/order. Returns ``None`` when any source
        pitch is not in the scale.
        """
        source = [int(pitch) for pitch in pitches]
        if not source:
            return ()
        positions = [self._absolute_degree_position(pitch) for pitch in source]
        if any(position is None for position in positions):
            return None
        delta = int(delta)
        direction = 1 if delta >= 0 else -1
        applied = 0
        while applied != delta:
            candidate = applied + direction
            if all(
                MIDI_MIN_NOTE
                <= self._degree_to_midi(position + candidate)
                <= MIDI_MAX_NOTE
                for position in positions
            ):
                applied = candidate
            else:
                break
        return tuple(
            self._degree_to_midi(position + applied)
            for position in positions
        )

    def transpose_pitch(self, pitch: int, delta: int) -> int | None:
        """Move one scale pitch by ``delta`` degrees, clamped to MIDI 0..127."""
        moved = self.transpose_pitches((pitch,), delta)
        return None if moved is None else moved[0]

    def chord_notes(
        self, degree_index: int, octave: int, degree_offsets=CHORD_TRIAD_OFFSETS
    ) -> tuple[int, ...]:
        """Return chord notes for a 0-based scale degree across octaves.

        ``degree_offsets`` count scale degrees above the chord root (0, 2, 4
        for a diatonic triad) and wrap modulo the scale length. Absolute
        degree k maps to base + 12 * (k // N) + intervals[k % N], which is
        strictly increasing in k, so wrapped chords never repeat a pitch.
        """
        base_degree = (octave + 2) * len(self.intervals)
        start = degree_index % len(self.intervals)
        return tuple(
            self._degree_to_midi(base_degree + start + offset)
            for offset in degree_offsets
        )

    def degree_midi(self, absolute_degree: int) -> int:
        return self._degree_to_midi(int(absolute_degree))

    def degree_number(self, absolute_degree: int) -> int:
        return int(absolute_degree) % len(self.intervals) + 1

    def degree_bounds(self) -> tuple[int, int]:
        """Lowest and highest absolute scale-degree index in MIDI 0..127."""
        positions = []
        for pitch in range(MIDI_MIN_NOTE, MIDI_MAX_NOTE + 1):
            position = self._absolute_degree_position(pitch)
            if position is not None:
                positions.append(position)
        if not positions:
            return (0, 0)
        return (min(positions), max(positions))

    def chord_voicing_at_degree(
        self,
        absolute_degree: int,
        sevenths: bool = False,
        inversion: int = 0,
    ) -> tuple[int, ...] | None:
        """Diatonic chord rooted at an absolute scale-degree index.

        Returns ``None`` when any chord tone would fall outside MIDI 0..127.
        """
        offsets = CHORD_SEVENTH_OFFSETS if sevenths else CHORD_TRIAD_OFFSETS
        notes = tuple(
            self._degree_to_midi(int(absolute_degree) + offset)
            for offset in offsets
        )
        if any(note < MIDI_MIN_NOTE or note > MIDI_MAX_NOTE for note in notes):
            return None
        return self._apply_inversion(notes, inversion)

    def _apply_inversion(
        self, notes: tuple[int, ...], inversion: int
    ) -> tuple[int, ...]:
        inversion = max(0, min(MAX_CHORD_INVERSION, int(inversion)))
        if inversion == 0:
            return notes
        raised = list(notes[:inversion])
        result = list(notes[inversion:])
        occupied = set(result)
        for tone in raised:
            candidate = tone + 12
            while candidate in occupied:
                candidate += 12
            if candidate > MIDI_MAX_NOTE:
                return notes
            occupied.add(candidate)
            result.append(candidate)
        result.sort()
        return tuple(result)

    def chord_voicing(
        self,
        degree_index: int,
        octave: int,
        sevenths: bool = False,
        inversion: int = 0,
    ) -> tuple[int, ...]:
        """Return the chord voicing for a degree with 7th and inversion applied.

        Inversions raise the lowest tone(s) by an octave and re-sort ascending.
        If a raised tone collides with another chord tone (possible on short
        scales), it is raised further octaves until unique. If any tone would
        exceed MIDI 127, the chord falls back to its root-position voicing at
        the selected octave, so every voicing stays ascending, duplicate-free
        and within MIDI 0..127.
        """
        offsets = CHORD_SEVENTH_OFFSETS if sevenths else CHORD_TRIAD_OFFSETS
        notes = self.chord_notes(degree_index, octave, offsets)
        return self._apply_inversion(notes, inversion)

    def octave_bounds(self) -> tuple[int, int]:
        base_root = _root_midi_at_octave(self.root_note, BASE_OCTAVE)
        highest_offset = max(
            note - base_root for note in self.picker_notes(BASE_OCTAVE)
        )
        max_octave = (
            BASE_OCTAVE + (MIDI_MAX_NOTE - base_root - highest_offset) // 12
        )
        return MIN_OCTAVE, min(MAX_OCTAVE, max_octave)


def _root_midi_at_octave(root_note: int, octave: int) -> int:
    return 60 + root_note + (octave - BASE_OCTAVE) * 12


def resolve_scale(raw_root_note, raw_intervals) -> Scale:
    try:
        root_note = int(raw_root_note) % 12
    except (TypeError, ValueError):
        root_note = 0
    candidates = (
        normalize_scale_intervals(raw_intervals),
        MAJOR_SCALE_INTERVALS,
    )
    for intervals in candidates:
        scale = Scale(root_note=root_note, intervals=intervals)
        min_octave, max_octave = scale.octave_bounds()
        if min_octave <= max_octave:
            return scale
    return Scale(root_note=root_note, intervals=MAJOR_SCALE_INTERVALS)
