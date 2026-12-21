"""Live backend seam and its LOM-backed implementation."""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol, Sequence

from .safety import finite_float
from .scale import normalize_live_scale_catalog

DRUM_PAD_FIRST_NOTE = 36
DRUM_PAD_COUNT = 16
NON_CONTROL_DEVICE_PARAMETER_NAMES = frozenset(
    ("device on", "device active")
)
STEP_BEATS = 0.25
STEPS_PER_BAR = 16
BAR_BEATS = STEP_BEATS * STEPS_PER_BAR
MAX_SEQUENCE_STEPS = 64
MAX_SEQUENCE_BEATS = STEP_BEATS * MAX_SEQUENCE_STEPS


class TrackMode(Enum):
    NONE = "none"
    DRUM = "drum"
    MELODIC = "melodic"


class RecordQuantization(Enum):
    """Neutral identity for Live's ``Song.midi_recording_quantization`` values.

    The nine members mirror the documented values of
    ``Live.Song.RecordingQuantization``. ``LomLiveBackend`` maps them to the
    Live enum at runtime; the exact Live member spellings are pending
    verification in Live 12.1.11.
    """

    OFF = "off"
    QUARTER = "1/4"
    EIGHTH = "1/8"
    EIGHTH_TRIPLET = "1/8T"
    EIGHTH_PLUS_EIGHTH_TRIPLET = "1/8+1/8T"
    SIXTEENTH = "1/16"
    SIXTEENTH_TRIPLET = "1/16T"
    SIXTEENTH_PLUS_SIXTEENTH_TRIPLET = "1/16+1/16T"
    THIRTY_SECOND = "1/32"


# Documented order of Live.Song.RecordingQuantization values, used as the
# defensive fallback when runtime member names do not match.
RECORD_QUANTIZATION_ORDER = (
    RecordQuantization.OFF,
    RecordQuantization.QUARTER,
    RecordQuantization.EIGHTH,
    RecordQuantization.EIGHTH_TRIPLET,
    RecordQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET,
    RecordQuantization.SIXTEENTH,
    RecordQuantization.SIXTEENTH_TRIPLET,
    RecordQuantization.SIXTEENTH_PLUS_SIXTEENTH_TRIPLET,
    RecordQuantization.THIRTY_SECOND,
)

# Compact candidate names for Live.Song.RecordingQuantization members; pending
# verification in Live 12.1.11. Resolution tries aliases/normalized names/values,
# then falls back to the documented order above.
LIVE_RECORDING_QUANTIZATION_ALIASES = {
    RecordQuantization.OFF: ("q_no_quantization", "no_quantization"),
    RecordQuantization.QUARTER: ("q_quarter",),
    RecordQuantization.EIGHTH: ("q_eighth",),
    RecordQuantization.EIGHTH_TRIPLET: ("q_eighth_triplet",),
    RecordQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET: (
        "q_eighth_plus_eighth_triplet",
    ),
    RecordQuantization.SIXTEENTH: ("q_sixteenth",),
    RecordQuantization.SIXTEENTH_TRIPLET: ("q_sixteenth_triplet",),
    RecordQuantization.SIXTEENTH_PLUS_SIXTEENTH_TRIPLET: (
        "q_sixteenth_plus_sixteenth_triplet",
    ),
    RecordQuantization.THIRTY_SECOND: ("q_thirty_second",),
}


class ClipKind(Enum):
    NONE = "none"
    EMPTY = "empty"
    MIDI = "midi"
    AUDIO = "audio"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class ClipNote:
    pitch: int
    start_time: float
    duration: float
    velocity: int = 100
    note_id: int | None = None


@dataclass(frozen=True)
class ClipNoteUpdate:
    """Identify an existing clip note and the fields to rewrite.

    ``note_id`` matches by stable identity when present; otherwise the note is
    matched by ``original_pitch`` and ``original_start_time`` within tolerance.
    Fields left as ``None`` keep their current values.
    """

    note_id: int | None
    original_pitch: int
    original_start_time: float
    pitch: int | None = None
    start_time: float | None = None
    duration: float | None = None
    velocity: int | None = None


@dataclass(frozen=True)
class SelectedClipState:
    kind: ClipKind
    length: float = 0.0
    notes: tuple[ClipNote, ...] = ()
    identity: object = None

    @property
    def has_clip(self) -> bool:
        return self.kind in (ClipKind.MIDI, ClipKind.AUDIO, ClipKind.UNSUPPORTED)

    @property
    def is_midi(self) -> bool:
        return self.kind is ClipKind.MIDI

    @property
    def is_audio(self) -> bool:
        return self.kind is ClipKind.AUDIO


@dataclass(frozen=True)
class ClipScaleState:
    root_note: int | None
    scale_name: str
    intervals: tuple[int, ...] = ()
    identity: object = None


@dataclass(frozen=True)
class ClipLoopState:
    length_beats: float
    looping: bool = True
    loop_start: float = 0.0
    loop_end: float = 0.0
    end_marker: float = 0.0


@dataclass(frozen=True)
class DrumPadSlot:
    """One of the 16 visible Drum Rack pads in Live's 4x4 order."""

    index: int
    note: int
    populated: bool


@dataclass(frozen=True)
class DeviceParameter:
    """Snapshot of one LOM DeviceParameter (values are raw parameter units)."""

    index: int
    name: str
    min: float
    max: float
    value: float
    is_quantized: bool = False
    value_items: tuple[str, ...] = ()


class LiveBackend(Protocol):
    def selected_track(self): ...

    def selected_track_mode(self) -> TrackMode: ...

    def drum_pads(self) -> tuple[DrumPadSlot, ...]: ...

    def all_drum_pads(self) -> tuple[DrumPadSlot, ...]: ...

    def drum_pad_device(self, pad_index: int): ...

    def drum_pad_device_for_note(self, note: int): ...

    def selected_device(self): ...

    def device_parameters(self, device) -> tuple[DeviceParameter, ...]: ...

    def set_device_parameter(self, device, index: int, value: float) -> bool: ...

    def song_root_note(self) -> int: ...

    def song_scale_name(self) -> str: ...

    def song_scale_intervals(self) -> tuple[int, ...]: ...

    def scale_catalog(self) -> tuple[tuple[str, tuple[int, ...]], ...]: ...

    def set_song_root_note(self, root_note: int) -> bool: ...

    def set_song_scale_name(self, scale_name: str) -> bool: ...

    def selected_clip_scale_state(self) -> ClipScaleState | None: ...

    def set_selected_clip_root_note(self, root_note: int) -> bool: ...

    def set_selected_clip_scale_name(self, scale_name: str) -> bool: ...

    def selected_clip_loop_state(self) -> ClipLoopState | None: ...

    def set_selected_clip_loop_length(self, length_beats: float) -> bool: ...

    def selected_clip_slot(self): ...

    def selected_clip_slot_is_recording(self) -> bool: ...

    def selected_track_armed(self) -> bool: ...

    def set_selected_track_armed(self, armed: bool) -> bool: ...

    def song_session_record(self) -> bool: ...

    def set_song_session_record(self, enabled: bool) -> bool: ...

    def song_recording_quantization(self): ...

    def set_song_recording_quantization(self, quantization) -> bool: ...

    def start_recording_into_selected_slot(
        self, record_length: float = BAR_BEATS
    ) -> bool: ...

    def song_is_playing(self) -> bool: ...

    def song_current_time(self) -> float: ...

    def selected_clip_is_playing(self) -> bool: ...

    def selected_clip_playing_position(self) -> float: ...

    def selected_clip_state(self) -> SelectedClipState: ...

    def read_clip_notes(
        self, from_time: float, time_span: float
    ) -> tuple[ClipNote, ...]: ...

    def create_clip(self, beats: float) -> bool: ...

    def add_clip_notes(self, notes: Sequence[ClipNote]) -> bool: ...

    def remove_clip_notes(
        self, pitch: int, start_time: float, tolerance: float
    ) -> bool: ...

    def remove_clip_notes_by_ids(self, note_ids: Sequence[int]) -> bool: ...

    def update_clip_notes(
        self, updates: Sequence[ClipNoteUpdate], tolerance: float
    ) -> bool: ...

    def start_playing(self) -> bool: ...

    def stop_playing(self) -> bool: ...

    def undo(self) -> bool: ...

    def begin_undo_step(self) -> bool: ...

    def end_undo_step(self) -> bool: ...


def _normalized_quantization_name(value) -> str:
    return "".join(ch for ch in str(value).lower() if ch.isalnum())


def _quantization_keys(quantization) -> frozenset[str]:
    raw = (
        quantization.name,
        quantization.value,
        *LIVE_RECORDING_QUANTIZATION_ALIASES.get(quantization, ()),
    )
    return frozenset(
        key
        for key in (_normalized_quantization_name(item) for item in raw)
        if key
    )


def _member_quantization_keys(member) -> frozenset[str]:
    raw = []
    name = getattr(member, "name", None)
    if name is not None:
        raw.append(name)
    value = getattr(member, "value", None)
    if value is not None:
        raw.append(value)
    if isinstance(member, str):
        raw.append(member)
    return frozenset(
        key
        for key in (_normalized_quantization_name(item) for item in raw)
        if key
    )


def _recording_quantization_members(namespace) -> tuple:
    if namespace is None:
        return ()
    members = getattr(namespace, "__members__", None)
    if members:
        try:
            return tuple(members.values())
        except Exception:
            return ()
    try:
        return tuple(namespace)
    except TypeError:
        return ()


def resolve_recording_quantization_member(quantization, namespace):
    """Resolve a neutral quantization to a ``Live.Song`` enum member."""
    if not isinstance(quantization, RecordQuantization) or namespace is None:
        return None
    try:
        member = getattr(namespace, quantization.name, None)
    except Exception:
        member = None
    if member is not None:
        return member
    wanted = _quantization_keys(quantization)
    members = _recording_quantization_members(namespace)
    for member in members:
        if _member_quantization_keys(member) & wanted:
            return member
    index = RECORD_QUANTIZATION_ORDER.index(quantization)
    if index < len(members):
        return members[index]
    return None


def recording_quantization_from_member(member, namespace=None):
    """Map a Live recording quantization member back to the neutral enum."""
    if member is None:
        return None
    if isinstance(member, RecordQuantization):
        return member
    keys = _member_quantization_keys(member)
    for quantization in RECORD_QUANTIZATION_ORDER:
        if _quantization_keys(quantization) & keys:
            return quantization
    if namespace is not None:
        for quantization in RECORD_QUANTIZATION_ORDER:
            resolved = resolve_recording_quantization_member(
                quantization, namespace
            )
            if resolved is not None and (
                resolved is member or resolved == member
            ):
                return quantization
    if isinstance(member, Enum):
        members = _recording_quantization_members(type(member))
        if len(members) == len(RECORD_QUANTIZATION_ORDER) and member in members:
            return RECORD_QUANTIZATION_ORDER[members.index(member)]
    if isinstance(member, int) and not isinstance(member, bool):
        if 0 <= member < len(RECORD_QUANTIZATION_ORDER):
            return RECORD_QUANTIZATION_ORDER[member]
    return None


def _device_flag(device, name: str) -> bool:
    try:
        return bool(getattr(device, name, False))
    except Exception:
        return False


def _is_drum_rack_device(device) -> bool:
    if device is None:
        return False
    if _device_flag(device, "can_have_drum_pads"):
        return True
    return _device_flag(device, "has_drum_pads")


def _iter_device_tree(devices, _seen=None, _depth=0):
    """Yield devices and any devices nested inside their rack chains.

    Drum Rack presets can live inside an Instrument Rack chain, so mode and
    pad detection must inspect nested devices rather than only the selected
    track's top-level device list.
    """
    if _depth > 16:
        return
    if _seen is None:
        _seen = set()
    for device in devices or ():
        identity = id(device)
        if identity in _seen:
            continue
        _seen.add(identity)
        yield device
        try:
            chains = list(getattr(device, "chains", None) or ())
        except Exception:
            chains = ()
        for chain in chains:
            try:
                nested = list(getattr(chain, "devices", None) or ())
            except Exception:
                nested = ()
            for child in _iter_device_tree(nested, _seen, _depth + 1):
                yield child


def _drum_pad_is_populated(pad) -> bool:
    chains = getattr(pad, "chains", None)
    if chains is None:
        return True
    return len(chains) > 0


def _note_attribute(note, name, default=None):
    if isinstance(note, dict):
        value = note.get(name)
        if value is None and name == "note_id":
            value = note.get("id")
        return default if value is None else value
    value = getattr(note, name, None)
    if value is None and name == "note_id":
        value = getattr(note, "id", None)
    return default if value is None else value


def _note_id(note):
    value = _note_attribute(note, "note_id")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _note_target_values(raw, update: ClipNoteUpdate):
    pitch = (
        update.pitch
        if update.pitch is not None
        else _note_attribute(raw, "pitch", 0)
    )
    start_time = (
        update.start_time
        if update.start_time is not None
        else _note_attribute(raw, "start_time", 0.0)
    )
    duration = (
        update.duration
        if update.duration is not None
        else _note_attribute(raw, "duration", 0.0)
    )
    velocity = (
        update.velocity
        if update.velocity is not None
        else _note_attribute(raw, "velocity", 100)
    )
    return int(pitch), float(start_time), float(duration), int(velocity)


def _match_raw_note(
    raw_notes, update: ClipNoteUpdate, tolerance: float, consumed
):
    if update.note_id is not None:
        for index, raw in enumerate(raw_notes):
            if index in consumed:
                continue
            if _note_id(raw) == update.note_id:
                return index
    for index, raw in enumerate(raw_notes):
        if index in consumed:
            continue
        pitch = _note_attribute(raw, "pitch")
        start_time = _note_attribute(raw, "start_time")
        if pitch is None or start_time is None:
            continue
        if (
            int(pitch) == int(update.original_pitch)
            and abs(float(start_time) - float(update.original_start_time))
            <= tolerance + 1e-9
        ):
            return index
    return None


def _modified_raw_note(raw, update: ClipNoteUpdate):
    pitch, start_time, duration, velocity = _note_target_values(raw, update)
    if isinstance(raw, dict):
        modified = dict(raw)
        modified["note_id"] = _note_id(raw)
        modified["pitch"] = pitch
        modified["start_time"] = start_time
        modified["duration"] = duration
        modified["velocity"] = velocity
        return modified
    # Live 12 get_notes_extended returns Live.Clip.MidiNote objects. Modify the
    # detached objects in place and pass them back to apply_note_modifications.
    try:
        raw.pitch = int(pitch)
        raw.start_time = float(start_time)
        raw.duration = float(duration)
        raw.velocity = float(velocity)
        return raw
    except Exception:
        return {
            "note_id": _note_id(raw),
            "pitch": pitch,
            "start_time": start_time,
            "duration": duration,
            "velocity": velocity,
            "mute": bool(_note_attribute(raw, "mute", False)),
            "probability": float(_note_attribute(raw, "probability", 1.0)),
            "velocity_deviation": float(
                _note_attribute(raw, "velocity_deviation", 0.0)
            ),
            "release_velocity": float(
                _note_attribute(raw, "release_velocity", 64.0)
            ),
        }


def _clip_length(clip) -> float:
    try:
        return float(getattr(clip, "length", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _clip_is_midi(clip) -> bool:
    is_midi = getattr(clip, "is_midi_clip", None)
    if is_midi is not None:
        return bool(is_midi)
    if getattr(clip, "is_audio_clip", False):
        return False
    return hasattr(clip, "add_new_notes") or hasattr(clip, "get_notes_extended")


def _float_attribute(source, name, default):
    try:
        return float(getattr(source, name, default))
    except Exception:
        return float(default)


def _bool_attribute(source, name, default=False):
    try:
        return bool(getattr(source, name, default))
    except Exception:
        return bool(default)


def _parameter_value_items(raw) -> tuple[str, ...]:
    try:
        items = getattr(raw, "value_items", None) or ()
    except Exception:
        return ()
    if isinstance(items, (str, bytes)):
        return ()
    try:
        return tuple(str(item) for item in items)
    except Exception:
        return ()


def _device_has_control_parameters(device) -> bool:
    if device is None:
        return False
    try:
        raw_parameters = list(getattr(device, "parameters", None) or ())
    except Exception:
        return False
    for raw in raw_parameters:
        try:
            name = str(getattr(raw, "name", "") or "")
        except Exception:
            name = ""
        normalized_name = " ".join(name.strip().casefold().split())
        if normalized_name not in NON_CONTROL_DEVICE_PARAMETER_NAMES:
            return True
    return False


def _drum_pads_by_note(device) -> dict:
    pads_by_note = {}
    for attribute in ("drum_pads", "visible_drum_pads"):
        try:
            pads = getattr(device, attribute, None) or ()
        except Exception:
            pads = ()
        try:
            iterator = list(pads)
        except Exception:
            continue
        for pad in iterator:
            try:
                note = getattr(pad, "note", None)
                if note is not None:
                    pads_by_note[int(note)] = pad
            except Exception:
                continue
    return pads_by_note


class LomLiveBackend:
    """Reads the subset of the Live Object Model the controller needs."""

    def __init__(self, song):
        self._song = song
        # Start from Live's selected track. A highlighted-slot event can
        # switch context to the slot's track when Live leaves selected_track
        # stale (for example after creating a clip on another track).
        self._prefer_selected_track = True

    def prefer_selected_track(self) -> None:
        """Use Song.view.selected_track after an explicit track selection.

        Live can keep a highlighted clip slot from the previously focused
        track, so selecting a track header must temporarily take precedence
        over the highlighted slot.
        """
        self._prefer_selected_track = True

    def prefer_highlighted_clip_slot(self) -> None:
        """Use the highlighted clip slot's track after slot/clip selection.

        Creating a clip by double-clicking a slot on another track can leave
        Song.view.selected_track on the old track. The highlighted slot is
        then the authoritative clip context.
        """
        self._prefer_selected_track = False

    @staticmethod
    def _valid_track_candidate(track):
        if track is None:
            return None
        if callable(track):
            try:
                track = track()
            except Exception:
                return None
        if track is None:
            return None
        try:
            if hasattr(track, "has_midi_input"):
                return track
            if hasattr(track, "devices") or hasattr(track, "clip_slots"):
                return track
        except Exception:
            return None
        return None

    def _clip_slot_track(self, slot):
        if slot is None:
            return None
        try:
            track = self._valid_track_candidate(
                getattr(slot, "canonical_parent", None)
            )
        except Exception:
            track = None
        if track is not None:
            return track
        try:
            track = self._valid_track_candidate(getattr(slot, "track", None))
        except Exception:
            track = None
        if track is not None:
            return track
        slot_ptr = getattr(slot, "_live_ptr", None)
        try:
            tracks = getattr(self._song, "tracks", None) or ()
        except Exception:
            return None
        for candidate in tracks:
            try:
                slots = getattr(candidate, "clip_slots", None) or ()
            except Exception:
                continue
            for candidate_slot in slots:
                if candidate_slot is slot:
                    return candidate
                if slot_ptr is not None:
                    try:
                        if getattr(candidate_slot, "_live_ptr", None) == slot_ptr:
                            return candidate
                    except Exception:
                        pass
        return None

    def _highlighted_clip_slot(self):
        view = getattr(self._song, "view", None)
        if view is None:
            return None
        try:
            return getattr(view, "highlighted_clip_slot", None)
        except Exception:
            return None

    def _selected_track(self):
        view = getattr(self._song, "view", None)
        if view is None:
            return None
        try:
            selected = getattr(view, "selected_track", None)
        except Exception:
            selected = None
        if selected is None:
            return None
        if not self._prefer_selected_track:
            slot_track = self._clip_slot_track(self._highlighted_clip_slot())
            if slot_track is not None:
                return slot_track
        return selected

    def selected_track(self):
        return self._selected_track()

    def selected_track_mode(self) -> TrackMode:
        track = self._selected_track()
        if track is None or not getattr(track, "has_midi_input", False):
            return TrackMode.NONE
        devices = list(getattr(track, "devices", ()) or ())
        if any(_is_drum_rack_device(device) for device in _iter_device_tree(devices)):
            return TrackMode.DRUM
        if devices:
            return TrackMode.MELODIC
        return TrackMode.NONE

    def _selected_drum_rack_device(self):
        track = self._selected_track()
        if track is None:
            return None
        try:
            devices = getattr(track, "devices", ()) or ()
        except Exception:
            return None
        for device in _iter_device_tree(devices):
            if _is_drum_rack_device(device):
                return device
        return None

    def drum_pads(self) -> tuple[DrumPadSlot, ...]:
        device = self._selected_drum_rack_device()
        if device is None:
            return ()
        pads_by_note = _drum_pads_by_note(device)
        slots = []
        for index in range(DRUM_PAD_COUNT):
            note = DRUM_PAD_FIRST_NOTE + index
            pad = pads_by_note.get(note)
            slots.append(
                DrumPadSlot(
                    index=index,
                    note=note,
                    populated=pad is not None and _drum_pad_is_populated(pad),
                )
            )
        return tuple(slots)

    def all_drum_pads(self) -> tuple[DrumPadSlot, ...]:
        device = self._selected_drum_rack_device()
        if device is None:
            return ()
        pads_by_note = _drum_pads_by_note(device)
        return tuple(
            DrumPadSlot(
                index=note,
                note=note,
                populated=(
                    pads_by_note.get(note) is not None
                    and _drum_pad_is_populated(pads_by_note[note])
                ),
            )
            for note in range(128)
        )

    def drum_pad_device(self, pad_index: int):
        """First device in the first chain of the drum pad at ``pad_index``."""
        try:
            pad_index = int(pad_index)
        except (TypeError, ValueError):
            return None
        if not 0 <= pad_index < DRUM_PAD_COUNT:
            return None
        return self.drum_pad_device_for_note(DRUM_PAD_FIRST_NOTE + pad_index)

    def drum_pad_device_for_note(self, note: int):
        """First device in the first chain of the drum pad at MIDI ``note``."""
        try:
            note = int(note)
        except (TypeError, ValueError):
            return None
        if not 0 <= note <= 127:
            return None
        device = self._selected_drum_rack_device()
        if device is None:
            return None
        pad = _drum_pads_by_note(device).get(note)
        if pad is None:
            return None
        try:
            chains = getattr(pad, "chains", None) or ()
            chain = chains[0]
            devices = getattr(chain, "devices", None) or ()
            return devices[0]
        except Exception:
            return None

    def device_parameters(self, device) -> tuple[DeviceParameter, ...]:
        if device is None:
            return ()
        try:
            raw_parameters = list(getattr(device, "parameters", None) or ())
        except Exception:
            return ()
        parameters = []
        for index, raw in enumerate(raw_parameters):
            minimum = _float_attribute(raw, "min", 0.0)
            maximum = _float_attribute(raw, "max", 1.0)
            value = _float_attribute(raw, "value", minimum)
            try:
                name = str(getattr(raw, "name", "") or "")
            except Exception:
                name = ""
            normalized_name = " ".join(name.strip().casefold().split())
            if normalized_name in NON_CONTROL_DEVICE_PARAMETER_NAMES:
                continue
            parameters.append(
                DeviceParameter(
                    index=index,
                    name=name,
                    min=minimum,
                    max=maximum,
                    value=value,
                    is_quantized=_bool_attribute(
                        raw, "is_quantized", False
                    ),
                    value_items=_parameter_value_items(raw),
                )
            )
        return tuple(parameters)

    def set_device_parameter(self, device, index: int, value: float) -> bool:
        if device is None:
            return False
        try:
            index = int(index)
        except (TypeError, ValueError):
            return False
        if index < 0:
            return False
        try:
            raw_parameters = list(getattr(device, "parameters", None) or ())
        except Exception:
            return False
        if index >= len(raw_parameters):
            return False
        raw = raw_parameters[index]
        try:
            minimum = float(getattr(raw, "min", 0.0))
            maximum = float(getattr(raw, "max", 1.0))
        except (TypeError, ValueError):
            return False
        target = finite_float(value, None)
        if target is None:
            return False
        low = min(minimum, maximum)
        high = max(minimum, maximum)
        target = max(low, min(high, target))
        try:
            raw.value = target
        except Exception:
            return False
        return True

    def _selected_clip_slot(self):
        view = getattr(self._song, "view", None)
        return getattr(view, "highlighted_clip_slot", None) if view is not None else None

    def _selected_clip(self):
        slot = self._selected_clip_slot()
        if slot is None or not getattr(slot, "has_clip", False):
            return None
        return getattr(slot, "clip", None)

    def _read_raw_notes_from_clip(
        self, clip, from_time: float, time_span: float
    ):
        get_notes = getattr(clip, "get_notes_extended", None)
        if get_notes is None:
            return None
        try:
            raw_notes = get_notes(
                from_time=float(from_time),
                from_pitch=0,
                time_span=float(time_span),
                pitch_span=128,
            )
        except Exception:
            try:
                raw_notes = get_notes(
                    float(from_time), 0, float(time_span), 128
                )
            except Exception:
                return None
        try:
            return list(raw_notes or ())
        except Exception:
            return None

    def _read_notes_from_clip(self, clip, from_time: float, time_span: float):
        raw_notes = self._read_raw_notes_from_clip(clip, from_time, time_span)
        if raw_notes is None:
            return None
        notes = []
        for raw in raw_notes:
            pitch = _note_attribute(raw, "pitch")
            start_time = _note_attribute(raw, "start_time")
            if pitch is None or start_time is None:
                continue
            duration = _note_attribute(raw, "duration", 0.0)
            velocity = _note_attribute(raw, "velocity", 100)
            notes.append(
                ClipNote(
                    pitch=int(pitch),
                    start_time=float(start_time),
                    duration=float(duration),
                    velocity=int(velocity),
                    note_id=_note_id(raw),
                )
            )
        return tuple(notes)

    def read_clip_notes(
        self, from_time: float, time_span: float
    ) -> tuple[ClipNote, ...]:
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return ()
        notes = self._read_notes_from_clip(clip, from_time, time_span)
        return notes if notes is not None else ()

    def selected_clip_slot(self):
        return self._selected_clip_slot()

    def selected_track_armed(self) -> bool:
        track = self._selected_track()
        if track is None:
            return False
        try:
            return bool(getattr(track, "arm", False))
        except Exception:
            return False

    def set_selected_track_armed(self, armed: bool) -> bool:
        track = self._selected_track()
        if track is None:
            return False
        try:
            track.arm = bool(armed)
        except Exception:
            return False
        return True

    def song_session_record(self) -> bool:
        try:
            return bool(getattr(self._song, "session_record", False))
        except Exception:
            return False

    def set_song_session_record(self, enabled: bool) -> bool:
        try:
            self._song.session_record = bool(enabled)
        except Exception:
            return False
        return True

    def _recording_quantization_namespace(self):
        try:
            import Live
        except Exception:
            Live = None
        if Live is not None:
            song_module = getattr(Live, "Song", None)
            namespace = getattr(song_module, "RecordingQuantization", None)
            if namespace is None:
                namespace = getattr(Live, "RecordingQuantization", None)
            if namespace is not None:
                return namespace
        current = getattr(self._song, "midi_recording_quantization", None)
        if isinstance(current, Enum):
            return type(current)
        return None

    def song_recording_quantization(self):
        try:
            raw = getattr(self._song, "midi_recording_quantization", None)
        except Exception:
            return None
        return recording_quantization_from_member(
            raw, self._recording_quantization_namespace()
        )

    def set_song_recording_quantization(self, quantization) -> bool:
        if not isinstance(quantization, RecordQuantization):
            try:
                quantization = RecordQuantization(quantization)
            except Exception:
                return False
        namespace = self._recording_quantization_namespace()
        member = resolve_recording_quantization_member(quantization, namespace)
        if member is None:
            return False
        try:
            self._song.midi_recording_quantization = member
        except Exception:
            return False
        return True

    def start_recording_into_selected_slot(
        self, record_length: float = BAR_BEATS
    ) -> bool:
        """Start session recording into the highlighted clip slot.

        Empty slot: ``slot.fire(record_length=...)`` asks Live to create and
        record a clip of the requested length (default one bar) with the
        track armed and Song.session_record enabled. Existing MIDI clip:
        ``slot.fire()`` with session_record enabled records new notes into
        the playing clip (overdub). Falls back to ``slot.fire()`` if the
        keyword is unsupported; verify in Live 12.4.
        """
        length = finite_float(record_length, BAR_BEATS)
        if length <= 0.0:
            length = BAR_BEATS
        slot = self._selected_clip_slot()
        if slot is None:
            return False
        if getattr(slot, "has_clip", False):
            clip = getattr(slot, "clip", None)
            if clip is not None and not _clip_is_midi(clip):
                return False
            try:
                slot.fire()
            except Exception:
                return False
            return True
        try:
            slot.fire(record_length=length)
        except TypeError:
            try:
                slot.fire()
            except Exception:
                return False
        except Exception:
            return False
        return True

    def song_is_playing(self) -> bool:
        try:
            return bool(getattr(self._song, "is_playing", False))
        except Exception:
            return False

    def start_playing(self) -> bool:
        try:
            self._song.start_playing()
        except Exception:
            return False
        return True

    def stop_playing(self) -> bool:
        try:
            self._song.stop_playing()
        except Exception:
            return False
        return True

    def undo(self) -> bool:
        try:
            self._song.undo()
        except Exception:
            return False
        return True

    def begin_undo_step(self) -> bool:
        try:
            self._song.begin_undo_step()
        except Exception:
            return False
        return True

    def end_undo_step(self) -> bool:
        try:
            self._song.end_undo_step()
        except Exception:
            return False
        return True

    def song_current_time(self) -> float:
        try:
            raw = getattr(self._song, "current_song_time", 0.0)
        except Exception:
            raw = 0.0
        return finite_float(raw, 0.0)

    def selected_clip_is_playing(self) -> bool:
        slot = self._selected_clip_slot()
        if slot is None or not getattr(slot, "has_clip", False):
            return False
        clip = getattr(slot, "clip", None)
        for source in (slot, clip):
            if source is None:
                continue
            try:
                value = getattr(source, "is_playing", None)
            except Exception:
                value = None
            if value is not None:
                return bool(value)
        return self.song_is_playing()

    def selected_clip_playing_position(self) -> float:
        slot = self._selected_clip_slot()
        clip = None
        if slot is not None and getattr(slot, "has_clip", False):
            clip = getattr(slot, "clip", None)
        if clip is not None:
            try:
                raw = getattr(clip, "playing_position", None)
            except Exception:
                raw = None
            if raw is not None:
                position = finite_float(raw, -1.0)
                if position >= 0.0:
                    return position
        return self.song_current_time()

    def selected_clip_slot_is_recording(self) -> bool:
        slot = self._selected_clip_slot()
        if slot is None:
            return False
        try:
            return bool(getattr(slot, "is_recording", False))
        except Exception:
            return False

    def selected_clip_state(self) -> SelectedClipState:
        slot = self._selected_clip_slot()
        if slot is None:
            return SelectedClipState(ClipKind.NONE)
        if not getattr(slot, "has_clip", False):
            return SelectedClipState(ClipKind.EMPTY)
        clip = getattr(slot, "clip", None)
        if clip is None:
            return SelectedClipState(ClipKind.NONE)
        length = _clip_length(clip)
        identity = getattr(clip, "_live_ptr", None)
        if identity is None:
            identity = id(clip)
        if getattr(clip, "is_audio_clip", False):
            return SelectedClipState(
                ClipKind.AUDIO, length=length, identity=identity
            )
        if _clip_is_midi(clip):
            notes = self.read_clip_notes(0.0, MAX_SEQUENCE_BEATS)
            return SelectedClipState(
                ClipKind.MIDI,
                length=length,
                notes=notes,
                identity=identity,
            )
        return SelectedClipState(
            ClipKind.UNSUPPORTED, length=length, identity=identity
        )

    def selected_clip_scale_state(self):
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return None
        try:
            raw_root = getattr(clip, "root_note", None)
        except Exception:
            raw_root = None
        root_note = None
        if not isinstance(raw_root, bool):
            try:
                candidate = int(raw_root)
            except (TypeError, ValueError):
                candidate = None
            if candidate is not None and 0 <= candidate <= 11:
                root_note = candidate
        try:
            raw_name = getattr(clip, "scale_name", "")
        except Exception:
            raw_name = ""
        scale_name = "" if raw_name is None else str(raw_name)
        intervals = []
        try:
            raw_intervals = getattr(clip, "scale_intervals", ())
        except Exception:
            raw_intervals = ()
        if raw_intervals is not None and not isinstance(
            raw_intervals, (str, bytes)
        ):
            try:
                for value in raw_intervals:
                    if isinstance(value, bool):
                        raise ValueError
                    offset = int(value)
                    if offset != value or not 0 <= offset <= 11:
                        raise ValueError
                    intervals.append(offset)
            except (TypeError, ValueError):
                intervals = []
        intervals = tuple(sorted(set(intervals)))
        if not intervals and scale_name:
            for name, entry_intervals in self.scale_catalog():
                if name.casefold() == scale_name.strip().casefold():
                    intervals = tuple(entry_intervals)
                    break
        identity = getattr(clip, "_live_ptr", None)
        if identity is None:
            identity = id(clip)
        return ClipScaleState(
            root_note=root_note,
            scale_name=scale_name,
            intervals=intervals,
            identity=identity,
        )

    def set_selected_clip_root_note(self, root_note: int) -> bool:
        if isinstance(root_note, bool):
            return False
        try:
            value = int(root_note)
        except (TypeError, ValueError):
            return False
        if value != root_note or not 0 <= value <= 11:
            return False
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return False
        try:
            clip.root_note = value
        except Exception:
            return False
        state = self.selected_clip_scale_state()
        return state is not None and state.root_note == value

    def set_selected_clip_scale_name(self, scale_name: str) -> bool:
        if not isinstance(scale_name, str) or not scale_name.strip():
            return False
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return False
        try:
            clip.scale_name = scale_name
        except Exception:
            return False
        state = self.selected_clip_scale_state()
        return state is not None and state.scale_name == scale_name

    def selected_clip_loop_state(self):
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return None
        loop_start = finite_float(
            getattr(clip, "loop_start", 0.0), 0.0
        )
        loop_end = finite_float(getattr(clip, "loop_end", 0.0), 0.0)
        end_marker = finite_float(
            getattr(clip, "end_marker", 0.0), 0.0
        )
        try:
            looping = bool(getattr(clip, "looping", True))
        except Exception:
            looping = True
        length = finite_float(getattr(clip, "length", 0.0), 0.0)
        if length <= 0.0 and looping:
            length = max(0.0, loop_end - loop_start)
        if length <= 0.0 and not looping:
            start_marker = finite_float(
                getattr(clip, "start_marker", 0.0), 0.0
            )
            length = max(0.0, end_marker - start_marker)
        if length <= 0.0:
            length = BAR_BEATS
        return ClipLoopState(
            length_beats=length,
            looping=looping,
            loop_start=loop_start,
            loop_end=loop_end,
            end_marker=end_marker,
        )

    def set_selected_clip_loop_length(self, length_beats: float) -> bool:
        if isinstance(length_beats, bool):
            return False
        target = finite_float(length_beats, -1.0)
        if target <= 0.0 or target > MAX_SEQUENCE_BEATS + 1e-6:
            return False
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return False
        try:
            if not bool(getattr(clip, "looping", True)):
                clip.looping = True
        except Exception:
            return False
        current_end = finite_float(
            getattr(clip, "end_marker", 0.0), 0.0
        )
        if target > current_end + 1e-6:
            try:
                clip.end_marker = target
            except Exception:
                pass
        try:
            clip.loop_start = 0.0
        except Exception:
            pass
        try:
            clip.loop_end = target
        except Exception:
            try:
                clip.end_marker = target
                clip.loop_end = target
            except Exception:
                return False
        state = self.selected_clip_loop_state()
        if state is None:
            return False
        return abs(state.length_beats - target) <= 1e-3

    def create_clip(self, beats: float) -> bool:
        slot = self._selected_clip_slot()
        if slot is None:
            return False
        try:
            if not getattr(slot, "has_clip", False):
                slot.create_clip(float(beats))
            clip = getattr(slot, "clip", None)
        except Exception:
            return False
        if clip is None:
            return False
        return _clip_is_midi(clip)

    def _midi_note_specification_class(self):
        try:
            import Live
        except Exception:
            return None
        clip_module = getattr(Live, "Clip", None)
        spec_class = getattr(clip_module, "MidiNoteSpecification", None)
        return spec_class if callable(spec_class) else None

    def add_clip_notes(self, notes: Sequence[ClipNote]) -> bool:
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return False
        add_new_notes = getattr(clip, "add_new_notes", None)
        if add_new_notes is None:
            return False
        notes = list(notes)
        if not notes:
            return True
        max_end = max(
            float(note.start_time) + float(note.duration) for note in notes
        )
        current_end = finite_float(
            getattr(clip, "end_marker", 0.0), 0.0
        )
        if max_end > current_end + 1e-6:
            try:
                clip.end_marker = max_end
            except Exception:
                pass
        spec_class = self._midi_note_specification_class()
        if spec_class is not None:
            try:
                specification_objects = tuple(
                    spec_class(
                        pitch=int(note.pitch),
                        start_time=float(note.start_time),
                        duration=float(note.duration),
                        velocity=int(note.velocity),
                        mute=False,
                    )
                    for note in notes
                )
                add_new_notes(specification_objects)
                return True
            except Exception:
                pass
        specs = [
            {
                "pitch": int(note.pitch),
                "start_time": float(note.start_time),
                "duration": float(note.duration),
                "velocity": int(note.velocity),
                "mute": False,
                "probability": 1.0,
                "velocity_deviation": 0.0,
                "release_velocity": 64.0,
            }
            for note in notes
        ]
        for payload in (tuple(specs), {"notes": specs}):
            try:
                add_new_notes(payload)
                return True
            except Exception:
                continue
        return False

    def remove_clip_notes(
        self, pitch: int, start_time: float, tolerance: float
    ) -> bool:
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return False
        target = float(start_time)
        tolerance = max(float(tolerance), 0.0)
        lo = max(0.0, target - tolerance)
        hi = target + tolerance
        span = max(hi - lo, 0.0) + 1e-9
        notes = self._read_notes_from_clip(clip, lo, span)
        if notes is None:
            return False
        matching = [
            note
            for note in notes
            if note.pitch == int(pitch)
            and abs(note.start_time - target) <= tolerance + 1e-9
        ]
        if not matching:
            return True
        note_ids = [note.note_id for note in matching if note.note_id is not None]
        remove_by_id = getattr(clip, "remove_notes_by_id", None)
        try:
            if remove_by_id is not None and len(note_ids) == len(matching):
                remove_by_id(note_ids)
                return True
            remove_extended = getattr(clip, "remove_notes_extended", None)
            if remove_extended is not None:
                remove_extended(
                    from_time=lo,
                    from_pitch=int(pitch),
                    time_span=span,
                    pitch_span=1,
                )
                return True
        except Exception:
            return False
        return False

    def remove_clip_notes_by_ids(self, note_ids: Sequence[int]) -> bool:
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return False
        ids = []
        for note_id in note_ids or ():
            try:
                ids.append(int(note_id))
            except (TypeError, ValueError):
                return False
        if not ids:
            return True
        remove_by_id = getattr(clip, "remove_notes_by_id", None)
        if remove_by_id is None:
            return False
        try:
            remove_by_id(ids)
            return True
        except Exception:
            return False

    def update_clip_notes(
        self, updates: Sequence[ClipNoteUpdate], tolerance: float
    ) -> bool:
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return False
        updates = list(updates)
        if not updates:
            return True
        tolerance = max(float(tolerance), 0.0)
        earliest = min(update.original_start_time for update in updates)
        latest = max(update.original_start_time for update in updates)
        lo = max(0.0, earliest - tolerance)
        span = max(latest + tolerance - lo, 0.0) + 1e-9
        raw_notes = self._read_raw_notes_from_clip(clip, lo, span)
        if raw_notes is None:
            return False
        matched = []
        consumed = set()
        for update in updates:
            index = _match_raw_note(raw_notes, update, tolerance, consumed)
            if index is None:
                return False
            consumed.add(index)
            matched.append((raw_notes[index], update))
        modifications = [
            _modified_raw_note(raw, update) for raw, update in matched
        ]
        apply = getattr(clip, "apply_note_modifications", None)
        has_ids = all(_note_id(raw) is not None for raw, _ in matched)
        if apply is not None and has_ids:
            try:
                apply(modifications)
                return True
            except Exception:
                pass
        return self._fallback_update_notes(clip, matched, tolerance)

    def _fallback_update_notes(self, clip, matched, tolerance: float) -> bool:
        old_ids = [_note_id(raw) for raw, _ in matched]
        old_notes = [
            ClipNote(
                pitch=int(_note_attribute(raw, "pitch", 0)),
                start_time=float(_note_attribute(raw, "start_time", 0.0)),
                duration=float(_note_attribute(raw, "duration", 0.0)),
                velocity=int(_note_attribute(raw, "velocity", 100)),
            )
            for raw, _ in matched
        ]
        remove_by_id = getattr(clip, "remove_notes_by_id", None)
        try:
            if remove_by_id is not None and all(
                note_id is not None for note_id in old_ids
            ):
                remove_by_id(old_ids)
            else:
                for raw, _ in matched:
                    pitch = _note_attribute(raw, "pitch")
                    start = _note_attribute(raw, "start_time")
                    if pitch is None or start is None:
                        return False
                    if not self.remove_clip_notes(
                        int(pitch), float(start), tolerance
                    ):
                        return False
        except Exception:
            return False
        new_notes = []
        for raw, update in matched:
            pitch, start_time, duration, velocity = _note_target_values(
                raw, update
            )
            new_notes.append(
                ClipNote(
                    pitch=pitch,
                    start_time=start_time,
                    duration=duration,
                    velocity=velocity,
                )
            )
        if self.add_clip_notes(new_notes):
            return True
        if old_notes:
            self.add_clip_notes(old_notes)
        return False

    def selected_device(self):
        track = self._selected_track()
        if track is None:
            return None
        view = getattr(track, "view", None)
        selected = None
        if view is not None:
            try:
                selected = getattr(view, "selected_device", None)
            except Exception:
                selected = None
        if selected is not None:
            return selected
        try:
            devices = list(getattr(track, "devices", None) or ())
        except Exception:
            return None
        for device in _iter_device_tree(devices):
            if _device_has_control_parameters(device):
                return device
        return None

    def song_root_note(self) -> int:
        try:
            return int(getattr(self._song, "root_note", 0))
        except Exception:
            return 0

    def set_song_root_note(self, root_note: int) -> bool:
        if isinstance(root_note, bool):
            return False
        try:
            value = int(root_note)
        except (TypeError, ValueError):
            return False
        if value != root_note or not 0 <= value <= 11:
            return False
        try:
            self._song.root_note = value
        except Exception:
            return False
        return self.song_root_note() == value

    def song_scale_name(self) -> str:
        try:
            value = getattr(self._song, "scale_name", "")
        except Exception:
            return ""
        return "" if value is None else str(value)

    def song_scale_intervals(self) -> tuple[int, ...]:
        try:
            raw = getattr(self._song, "scale_intervals", ())
        except Exception:
            return ()
        if raw is None:
            return ()
        try:
            return tuple(int(value) for value in raw)
        except (TypeError, ValueError):
            return ()

    def _raw_scale_catalog(self):
        getter = getattr(self._song, "get_all_scales_ordered", None)
        if callable(getter):
            try:
                result = getter()
            except Exception:
                result = None
            if result is not None:
                return result
        try:
            import Live
        except Exception:
            Live = None
        if Live is not None:
            song_module = getattr(Live, "Song", None)
            getter = getattr(song_module, "get_all_scales_ordered", None)
            if callable(getter):
                for args in ((self._song,), ()):
                    try:
                        result = getter(*args)
                    except Exception:
                        continue
                    if result is not None:
                        return result
        return None

    def scale_catalog(self) -> tuple[tuple[str, tuple[int, ...]], ...]:
        entries = normalize_live_scale_catalog(self._raw_scale_catalog())
        return tuple((entry.name, entry.intervals) for entry in entries)

    def set_song_scale_name(self, scale_name: str) -> bool:
        if not isinstance(scale_name, str):
            return False
        value = scale_name
        if not value.strip():
            return False
        try:
            self._song.scale_name = value
        except Exception:
            return False
        return self.song_scale_name() == value
