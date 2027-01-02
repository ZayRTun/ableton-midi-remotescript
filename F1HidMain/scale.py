"""Live global scale handling and melodic picker note generation.

Octave numbers follow Ableton Live's display convention where C3 is MIDI note
60. The picker starts its root at octave 3 (root MIDI note 60 + root pitch
class). Octave shifts are clamped to octave numbers 0..8 and, more tightly, so
every generated picker note stays within MIDI 0..127.
"""

from dataclasses import dataclass
from enum import Enum

MAJOR_SCALE_INTERVALS = (0, 2, 4, 5, 7, 9, 11)
CHROMATIC_SCALE_NAME = "Chromatic"
CHROMATIC_SCALE_INTERVALS = tuple(range(12))
CHROMATIC_INTERVAL_LABELS = (
    "root (i)",
    "flat 2nd",
    "2nd",
    "minor 3rd (III)",
    "major 3rd",
    "4th (iv/IV)",
    "tritone",
    "5th (v)",
    "minor 6th (VI)",
    "major 6th",
    "minor 7th (VII)",
    "major 7th",
)
MAX_CHORD_INVERSION = 2
PICKER_NOTE_COUNT = 16
BASE_OCTAVE = 3
MIN_OCTAVE = 0
MAX_OCTAVE = 8
MIDI_MIN_NOTE = 0
MIDI_MAX_NOTE = 127


class ChordFormulaFamily(Enum):
    SCALE_BOUND = "scale_bound"
    CHROMATIC = "chromatic"
    DUB = "dub"


class ChordSet(Enum):
    SCALE = "scale"
    DUB = "dub"


class ScaleRole(Enum):
    ROOT = "root"
    THIRD = "third"
    FIFTH = "fifth"
    SEVENTH = "seventh"


@dataclass(frozen=True)
class ChordFormula:
    """Chord formula offsets above a chord root.

    Scale-bound offsets count scale degrees and ``None`` means the scale's
    degree count N. Chromatic offsets are fixed semitone intervals.
    """

    name: str
    offsets: tuple[int | None, ...]
    semitone_offsets: bool = False
    extended: bool = False
    vibe: str = ""


SCALE_BOUND_CHORD_FORMULAS = (
    ChordFormula("Triad", (0, 2, 4)),
    ChordFormula("Seventh", (0, 2, 4, 6), extended=True),
    ChordFormula("Ninth", (0, 2, 4, 6, 8), extended=True),
    ChordFormula("Sus4", (0, 3, 4)),
    ChordFormula("Fifth", (0, 4)),
    ChordFormula("Third", (0, 2)),
    ChordFormula("1-4-7", (0, 3, 6), extended=True),
    ChordFormula("Octave", (0, None)),
)
CHROMATIC_CHORD_FORMULAS = (
    ChordFormula("Major", (0, 4, 7), semitone_offsets=True),
    ChordFormula("Minor", (0, 3, 7), semitone_offsets=True),
    ChordFormula("Sus4", (0, 5, 7), semitone_offsets=True),
    ChordFormula(
        "Major 7", (0, 4, 7, 11), semitone_offsets=True, extended=True
    ),
    ChordFormula(
        "Minor 7", (0, 3, 7, 10), semitone_offsets=True, extended=True
    ),
    ChordFormula(
        "Dominant 7", (0, 4, 7, 10), semitone_offsets=True, extended=True
    ),
    ChordFormula(
        "Dominant 9", (0, 4, 7, 10, 14), semitone_offsets=True, extended=True
    ),
    ChordFormula(
        "Minor 7b5", (0, 3, 6, 10), semitone_offsets=True, extended=True
    ),
    ChordFormula(
        "Diminished 7", (0, 3, 6, 9), semitone_offsets=True, extended=True
    ),
    ChordFormula("Augmented", (0, 4, 8), semitone_offsets=True),
    ChordFormula("Octave", (0, 12), semitone_offsets=True),
    ChordFormula("Perfect 4", (0, 5), semitone_offsets=True),
    ChordFormula("Perfect 5", (0, 7), semitone_offsets=True),
    ChordFormula(
        "Quartal", (0, 5, 10, 15), semitone_offsets=True, extended=True
    ),
    ChordFormula("Trichord", (0, 5, 11), semitone_offsets=True),
)
DUB_CHORD_FORMULAS = (
    ChordFormula(
        "Minor Triad", (0, 3, 7),
        semitone_offsets=True, vibe="Safe",
    ),
    ChordFormula(
        "Power Chord", (0, 7),
        semitone_offsets=True, vibe="Open",
    ),
    ChordFormula(
        "Sus2", (0, 2, 7),
        semitone_offsets=True, vibe="Floating",
    ),
    ChordFormula(
        "Sus4", (0, 5, 7),
        semitone_offsets=True, vibe="Restless",
    ),
    ChordFormula(
        "Minor 7th", (0, 3, 7, 10),
        semitone_offsets=True, extended=True, vibe="Soulful",
    ),
    ChordFormula(
        "Add9", (0, 2, 3, 7),
        semitone_offsets=True, extended=True, vibe="Friction",
    ),
    ChordFormula(
        "Minor 9th", (0, 3, 7, 10, 14),
        semitone_offsets=True, extended=True, vibe="Cinematic",
    ),
    ChordFormula(
        "Major 7th", (0, 4, 7, 11),
        semitone_offsets=True, extended=True, vibe="Bittersweet",
    ),
    ChordFormula(
        "Quartal", (0, 5, 10),
        semitone_offsets=True, vibe="Cold",
    ),
    ChordFormula(
        "Cluster", (0, 1, 6),
        semitone_offsets=True, vibe="Sculptural",
    ),
    ChordFormula(
        "Diminished", (0, 3, 6),
        semitone_offsets=True, vibe="Tension",
    ),
)


def chord_formula_family(scale) -> ChordFormulaFamily:
    if scale is not None and scale.is_chromatic:
        return ChordFormulaFamily.CHROMATIC
    return ChordFormulaFamily.SCALE_BOUND


def resolve_chord_formula_family(
    scale, chord_set: ChordSet = ChordSet.SCALE
) -> ChordFormulaFamily:
    if chord_set is ChordSet.DUB:
        return ChordFormulaFamily.DUB
    return chord_formula_family(scale)


def chord_formulas_for_family(
    family: ChordFormulaFamily,
) -> tuple[ChordFormula, ...]:
    if family is ChordFormulaFamily.CHROMATIC:
        return CHROMATIC_CHORD_FORMULAS
    if family is ChordFormulaFamily.DUB:
        return DUB_CHORD_FORMULAS
    return SCALE_BOUND_CHORD_FORMULAS


def chromatic_interval_label(pitch_offset) -> str:
    try:
        index = int(pitch_offset) % 12
    except (TypeError, ValueError):
        return ""
    return CHROMATIC_INTERVAL_LABELS[index]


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


def scale_note_role(intervals, offset) -> ScaleRole | None:
    """Return the tertian/chord-tone role for a pitch-class offset.

    - Chromatic (12-semitone): root, major/minor third, perfect fifth, and
      minor/major seventh.
    - 7+ note scales: tertian stack on scale degrees 1, 3, 5, 7.
    - 5-6 note scales (pentatonic/blues/whole-tone): chord-tone interval
      lookup; an altered fifth is highlighted only when no perfect fifth is
      present (augmented fifth for major-third scales, diminished fifth for
      minor-third scales).
    """
    try:
        values = tuple(sorted({int(value) % 12 for value in intervals}))
        offset = int(offset) % 12
    except (TypeError, ValueError):
        return None
    if not values:
        return None
    if 0 not in values:
        values = (0,) + values
    if offset not in values:
        return None
    if values == CHROMATIC_SCALE_INTERVALS:
        if offset == 0:
            return ScaleRole.ROOT
        if offset in (3, 4):
            return ScaleRole.THIRD
        if offset == 7:
            return ScaleRole.FIFTH
        if offset in (10, 11):
            return ScaleRole.SEVENTH
        return None
    if len(values) >= 7:
        roles = {0: ScaleRole.ROOT}
        for index, role in (
            (2, ScaleRole.THIRD),
            (4, ScaleRole.FIFTH),
            (6, ScaleRole.SEVENTH),
        ):
            if index < len(values):
                roles[values[index]] = role
        return roles.get(offset)
    roles = {0: ScaleRole.ROOT}
    for value in values:
        if value in (3, 4):
            roles[value] = ScaleRole.THIRD
        if value in (10, 11):
            roles[value] = ScaleRole.SEVENTH
    if 7 in values:
        roles[7] = ScaleRole.FIFTH
    elif 4 in values and 8 in values:
        roles[8] = ScaleRole.FIFTH
    elif 3 in values and 6 in values:
        roles[6] = ScaleRole.FIFTH
    return roles.get(offset)


@dataclass(frozen=True)
class Scale:
    root_note: int  # pitch class 0..11
    intervals: tuple[int, ...]

    @property
    def degree_count(self) -> int:
        return len(self.intervals)

    @property
    def is_chromatic(self) -> bool:
        return self.intervals == CHROMATIC_SCALE_INTERVALS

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

    def role_for_pitch(self, pitch: int) -> ScaleRole | None:
        try:
            offset = (int(pitch) - self.root_note) % 12
        except (TypeError, ValueError):
            return None
        return scale_note_role(self.intervals, offset)

    def degree_position_for_pitch(self, pitch: int) -> int | None:
        """Return the absolute scale-degree index of ``pitch``, or None."""
        return self._absolute_degree_position(pitch)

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

    def _resolve_formula_offsets(
        self, formula: ChordFormula
    ) -> tuple[int, ...]:
        if formula.semitone_offsets:
            return tuple(int(offset) for offset in formula.offsets)
        return tuple(
            self.degree_count if offset is None else int(offset)
            for offset in formula.offsets
        )

    def formula_chord_notes(
        self, degree_index: int, formula: ChordFormula
    ) -> tuple[int, ...] | None:
        """Root-position chord notes for a formula rooted at a degree."""
        degree = int(degree_index)
        offsets = self._resolve_formula_offsets(formula)
        if formula.semitone_offsets:
            root = self._degree_to_midi(degree)
            notes = tuple(root + offset for offset in offsets)
        else:
            notes = tuple(
                self._degree_to_midi(degree + offset)
                for offset in offsets
            )
        if any(
            note < MIDI_MIN_NOTE or note > MIDI_MAX_NOTE for note in notes
        ):
            return None
        return notes

    def chord_voicing_with_formula(
        self,
        degree_index: int,
        formula: ChordFormula,
        inversion: int = 0,
        rootless: bool = False,
        spread: bool = False,
    ) -> tuple[int, ...] | None:
        notes = self.formula_chord_notes(degree_index, formula)
        if notes is None:
            return None
        root = notes[0]
        if rootless:
            notes = notes[1:]
            if not notes:
                return None
        if spread:
            notes = self._apply_octave_spread(notes, root)
        return self._apply_inversion(notes, inversion)

    def _apply_octave_spread(
        self, notes: tuple[int, ...], root: int
    ) -> tuple[int, ...]:
        if not notes:
            return notes
        target_index = None
        for index, note in enumerate(notes):
            if note - root in (3, 4):
                target_index = index
                break
        if target_index is None:
            for index, note in enumerate(notes):
                if note > root:
                    target_index = index
                    break
        if target_index is None:
            return notes
        target = notes[target_index]
        occupied = {
            note
            for index, note in enumerate(notes)
            if index != target_index
        }
        candidate = target + 12
        while candidate <= MIDI_MAX_NOTE and candidate in occupied:
            candidate += 12
        if candidate > MIDI_MAX_NOTE:
            return notes
        result = list(notes)
        result[target_index] = candidate
        result.sort()
        return tuple(result)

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


SCALE_BANK_COUNT = 3
MAIN_BANK = 0
PENTATONIC_BANK = 1
OTHER_BANK = 2
MAIN_SCALE_NAMES = (
    "Major",
    "Minor",
    "Dorian",
    "Phrygian",
    "Lydian",
    "Mixolydian",
    "Locrian",
    "Harmonic Minor",
    "Melodic Minor",
)
PENTATONIC_SCALE_NAMES = (
    "Major Pentatonic",
    "Minor Pentatonic",
    "Minor Blues",
    "Whole Tone",
    "Half-whole Dim.",
    "Whole-half Dim.",
    "Chromatic",
)


@dataclass(frozen=True)
class ScaleDefinition:
    name: str
    intervals: tuple[int, ...]


FALLBACK_SCALE_DEFINITIONS = (
    ScaleDefinition("Major", MAJOR_SCALE_INTERVALS),
    ScaleDefinition("Minor", (0, 2, 3, 5, 7, 8, 10)),
    ScaleDefinition("Dorian", (0, 2, 3, 5, 7, 9, 10)),
    ScaleDefinition("Phrygian", (0, 1, 3, 5, 7, 8, 10)),
    ScaleDefinition("Lydian", (0, 2, 4, 6, 7, 9, 11)),
    ScaleDefinition("Mixolydian", (0, 2, 4, 5, 7, 9, 10)),
    ScaleDefinition("Locrian", (0, 1, 3, 5, 6, 8, 10)),
    ScaleDefinition("Harmonic Minor", (0, 2, 3, 5, 7, 8, 11)),
    ScaleDefinition("Melodic Minor", (0, 2, 3, 5, 7, 9, 11)),
    ScaleDefinition("Major Pentatonic", (0, 2, 4, 7, 9)),
    ScaleDefinition("Minor Pentatonic", (0, 3, 5, 7, 10)),
    ScaleDefinition("Minor Blues", (0, 3, 5, 6, 7, 10)),
    ScaleDefinition("Whole Tone", (0, 2, 4, 6, 8, 10)),
    ScaleDefinition(
        "Half-whole Dim.", (0, 1, 3, 4, 6, 7, 9, 10)
    ),
    ScaleDefinition(
        "Whole-half Dim.", (0, 2, 3, 5, 6, 8, 9, 11)
    ),
    ScaleDefinition(CHROMATIC_SCALE_NAME, CHROMATIC_SCALE_INTERVALS),
)


def _catalog_name(raw_name):
    if not isinstance(raw_name, str):
        return None
    name = raw_name.strip()
    return name or None


def _catalog_intervals(raw_intervals):
    if raw_intervals is None or isinstance(raw_intervals, (str, bytes)):
        return None
    try:
        values = list(raw_intervals)
    except Exception:
        return None
    if not values:
        return None
    offsets = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        if not 0 <= value <= 11:
            return None
        offsets.append(value)
    if 0 not in offsets:
        return None
    if offsets != sorted(set(offsets)):
        return None
    return tuple(offsets)


def _catalog_entry(raw):
    if isinstance(raw, ScaleDefinition):
        name = _catalog_name(raw.name)
        intervals = _catalog_intervals(raw.intervals)
    else:
        if isinstance(raw, (str, bytes)):
            return None
        if isinstance(raw, dict):
            name = raw.get("name")
            intervals = raw.get("intervals")
            if intervals is None:
                intervals = raw.get("scale_intervals")
        elif isinstance(raw, (tuple, list)):
            if len(raw) < 2:
                return None
            name, intervals = raw[0], raw[1]
        else:
            name = getattr(raw, "name", None)
            intervals = getattr(raw, "intervals", None)
            if intervals is None:
                intervals = getattr(raw, "scale_intervals", None)
        name = _catalog_name(name)
        intervals = _catalog_intervals(intervals)
    if name is None or intervals is None:
        return None
    return ScaleDefinition(name=name, intervals=intervals)


def normalize_scale_catalog(raw_entries):
    if raw_entries is None or isinstance(raw_entries, (str, bytes)):
        return ()
    result = []
    seen = set()
    try:
        for raw in raw_entries:
            entry = _catalog_entry(raw)
            if entry is None:
                continue
            key = entry.name.casefold()
            if key in seen:
                continue
            seen.add(key)
            result.append(entry)
    except Exception:
        return tuple(result)
    return tuple(result)


def ensure_chromatic_scale(entries):
    entries = tuple(entries)
    for entry in entries:
        if (
            entry.name.casefold() == CHROMATIC_SCALE_NAME.casefold()
            and entry.intervals == CHROMATIC_SCALE_INTERVALS
        ):
            return entries
    remaining = tuple(
        entry
        for entry in entries
        if entry.name.casefold() != CHROMATIC_SCALE_NAME.casefold()
    )
    return remaining + (
        ScaleDefinition(CHROMATIC_SCALE_NAME, CHROMATIC_SCALE_INTERVALS),
    )


def normalize_live_scale_catalog(raw_entries):
    entries = normalize_scale_catalog(raw_entries)
    if not entries:
        return FALLBACK_SCALE_DEFINITIONS
    return ensure_chromatic_scale(entries)


@dataclass(frozen=True)
class ScaleCatalog:
    banks: tuple[tuple[ScaleDefinition, ...], ...]

    def _positions(self):
        global_index = 0
        for bank_index, bank in enumerate(self.banks):
            for position, entry in enumerate(bank):
                global_index += 1
                yield global_index, bank_index, position, entry

    def find(self, name):
        if not isinstance(name, str):
            return None
        key = name.strip().casefold()
        if not key:
            return None
        for global_index, bank_index, position, entry in self._positions():
            if entry.name.casefold() == key:
                return (entry, global_index, bank_index, position)
        return None

    def global_index(self, name):
        match = self.find(name)
        return None if match is None else match[1]

    def bank_index_for(self, name):
        match = self.find(name)
        return None if match is None else match[2]

    def bank_entries(self, bank_index):
        if bank_index is None:
            return ()
        try:
            index = int(bank_index)
        except (TypeError, ValueError):
            return ()
        if not 0 <= index < len(self.banks):
            return ()
        return self.banks[index]

    def first_in_bank(self, bank_index):
        entries = self.bank_entries(bank_index)
        return entries[0] if entries else None

    def first_nonempty_bank(self):
        for index, bank in enumerate(self.banks):
            if bank:
                return index
        return None

    def unknown_bank_index(self):
        if self.bank_entries(OTHER_BANK):
            return OTHER_BANK
        return self.first_nonempty_bank()

    def active_bank_index(self, name):
        bank_index = self.bank_index_for(name)
        if bank_index is None:
            return self.unknown_bank_index()
        return bank_index

    def next_scale(self, bank_index, current_name, delta):
        entries = self.bank_entries(bank_index)
        if not entries:
            return None
        delta = int(delta)
        if delta == 0:
            return None
        match = self.find(current_name)
        if match is not None and match[2] == int(bank_index):
            current_position = match[3]
        else:
            current_position = -1 if delta > 0 else 0
        target_position = (current_position + delta) % len(entries)
        return entries[target_position]

    def next_nonempty_bank(self, bank_index, delta):
        count = len(self.banks)
        if count == 0:
            return None
        if bank_index is None:
            return self.first_nonempty_bank()
        try:
            current = int(bank_index) % count
        except (TypeError, ValueError):
            return self.first_nonempty_bank()
        direction = 1 if delta > 0 else -1
        candidate = current
        for _ in range(count):
            candidate = (candidate + direction) % count
            if self.banks[candidate]:
                return candidate
        return None


def _organize_scale_banks(entries):
    remaining = list(entries)

    def take(names):
        bank = []
        for name in names:
            key = name.casefold()
            for index, entry in enumerate(remaining):
                if entry.name.casefold() == key:
                    bank.append(remaining.pop(index))
                    break
        return bank

    main = take(MAIN_SCALE_NAMES)
    pentatonic = take(PENTATONIC_SCALE_NAMES)
    other = sorted(
        remaining, key=lambda entry: (entry.name.casefold(), entry.name)
    )
    return main, pentatonic, other


def build_scale_catalog(
    raw_entries, active_name=None, active_intervals=None
):
    entries = normalize_scale_catalog(raw_entries)
    if not entries:
        entries = FALLBACK_SCALE_DEFINITIONS
    entries = ensure_chromatic_scale(entries)
    main, pentatonic, other = _organize_scale_banks(entries)
    active = _catalog_entry((active_name, active_intervals))
    if active is not None:
        key = active.name.casefold()
        if not any(entry.name.casefold() == key for entry in entries):
            other = sorted(
                other + [active],
                key=lambda entry: (entry.name.casefold(), entry.name),
            )
    return ScaleCatalog(
        banks=(tuple(main), tuple(pentatonic), tuple(other))
    )
