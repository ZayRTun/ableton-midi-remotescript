"""Live backend seam and its LOM-backed implementation."""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol, Sequence

from .layer_helpers import (
    live_object_identity as _object_identity,
    live_pointer_or_id,
    same_live_object as _same_live_object,
)
from .safety import finite_float
from .scale import normalize_live_scale_catalog

DRUM_PAD_FIRST_NOTE = 36
DRUM_PAD_COUNT = 16
NON_CONTROL_DEVICE_PARAMETER_NAMES = frozenset(
    ("device on", "device active")
)
# Raw parameter names accepted by ``toggle_device_active`` as the on/off
# switch when a device has no settable ``is_active`` flag.
DEVICE_TOGGLE_PARAMETER_NAMES = frozenset(
    ("device on", "device active", "activator")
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

    The nine members mirror Live's ``Song.RecordingQuantization`` enum.
    ``LomLiveBackend`` maps them to the runtime enum member, including Live's
    ``rec_q_*`` names and its ``sixtenth`` spelling.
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

# Candidate names for Live.Song.RecordingQuantization members. Live 12 uses
# rec_q_* names, including the historical ``sixtenth`` spelling. Resolution
# also accepts defensive spellings, normalized names/values, then falls back to
# the documented order above.
LIVE_RECORDING_QUANTIZATION_ALIASES = {
    RecordQuantization.OFF: (
        "rec_q_no_q", "q_no_q", "q_no_quantization",
        "no_quantization", "none", "off",
    ),
    RecordQuantization.QUARTER: (
        "rec_q_quarter", "q_quarter", "quarter", "1/4",
    ),
    RecordQuantization.EIGHTH: (
        "rec_q_eight", "q_eighth", "eighth", "1/8",
    ),
    RecordQuantization.EIGHTH_TRIPLET: (
        "rec_q_eight_triplet", "q_eighth_triplet",
        "eighth_triplet", "1/8t",
    ),
    RecordQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET: (
        "rec_q_eight_eight_triplet", "q_eighth_plus_eighth_triplet",
        "eighth_plus_eighth_triplet", "1/8+1/8t",
    ),
    RecordQuantization.SIXTEENTH: (
        "rec_q_sixtenth", "rec_q_sixteenth",
        "q_sixtenth", "q_sixteenth", "sixteenth", "1/16",
    ),
    RecordQuantization.SIXTEENTH_TRIPLET: (
        "rec_q_sixtenth_triplet", "rec_q_sixteenth_triplet",
        "q_sixteenth_triplet", "sixteenth_triplet", "1/16t",
    ),
    RecordQuantization.SIXTEENTH_PLUS_SIXTEENTH_TRIPLET: (
        "rec_q_sixtenth_sixtenth_triplet",
        "rec_q_sixteenth_sixteenth_triplet",
        "q_sixteenth_plus_sixteenth_triplet",
        "sixteenth_plus_sixteenth_triplet",
        "1/16+1/16t",
    ),
    RecordQuantization.THIRTY_SECOND: (
        "rec_q_thirtysecond", "rec_q_thirty_second",
        "q_thirtysecond", "q_thirty_second", "thirty_second", "1/32",
    ),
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
    probability: float = 1.0
    note_id: int | None = None
    # Live note fields F1 never edits; carried so copies/rollbacks keep them.
    mute: bool = False
    velocity_deviation: float = 0.0
    release_velocity: float = 64.0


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
    probability: float | None = None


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
    start_marker: float = 0.0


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


@dataclass(frozen=True)
class ShiftTrackState:
    """Snapshot of one regular track for the Shift page."""

    track_index: int
    identity: object
    name: str
    arm: bool = False
    solo: bool = False
    mute: bool = False
    active_clip: bool = False
    stop_pending: bool = False
    color_rgb: int | None = None
    color_index: int | None = None
    selected: bool = False
    has_midi_input: bool = False
    clip_slot_count: int = 0


@dataclass(frozen=True)
class ShiftSlotState:
    """Snapshot of one Session clip slot in the Shift page window."""

    track_index: int
    scene_index: int
    track_identity: object = None
    slot_identity: object = None
    has_slot: bool = False
    has_clip: bool = False
    is_midi: bool = False
    is_audio: bool = False
    is_playing: bool = False
    is_recording: bool = False
    is_triggered: bool = False
    will_record_on_start: bool = False
    clip_name: str = ""
    color_rgb: int | None = None
    color_index: int | None = None


@dataclass(frozen=True)
class ShiftWindowState:
    """Session Window snapshot: visible tracks and rows of clip slots."""

    track_offset: int
    scene_offset: int
    width: int
    height: int
    track_count: int
    scene_count: int
    tracks: tuple[ShiftTrackState | None, ...]
    rows: tuple[tuple[ShiftSlotState | None, ...], ...]


class LiveBackend(Protocol):
    def selected_track(self): ...

    def selected_track_mode(self) -> TrackMode: ...

    def drum_pads(self) -> tuple[DrumPadSlot, ...]: ...

    def all_drum_pads(self) -> tuple[DrumPadSlot, ...]: ...

    def drum_pad_device(self, pad_index: int): ...

    def drum_pad_device_for_note(self, note: int): ...

    def selected_device(self): ...

    def track_number(self, track) -> int | None: ...

    def device_target_available(self, track, device) -> bool: ...

    def device_parameters(self, device) -> tuple[DeviceParameter, ...]: ...

    def set_device_parameter(self, device, index: int, value: float) -> bool: ...

    def toggle_device_active(self, device) -> bool | None: ...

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

    def selected_clip_slot_will_record(self) -> bool: ...

    def selected_clip_created_by_session(self) -> bool: ...

    def selected_track_armed(self) -> bool: ...

    def set_selected_track_armed(self, armed: bool) -> bool: ...

    def track_armed(self, track) -> bool: ...

    def set_track_armed_for(self, track, armed: bool) -> bool: ...

    # Shift page session, mixer, view, and device navigation API.
    def session_track_identities(
        self, track_offset: int, width: int
    ) -> tuple: ...

    def session_window_state(
        self, track_offset: int, scene_offset: int, width: int, height: int
    ) -> ShiftWindowState: ...

    def launch_session_clip(self, track_index: int, scene_index: int) -> bool: ...

    def launch_scene(self, scene_index: int) -> bool: ...

    def scene_name(self, scene_index: int) -> str: ...

    def focus_session_clip(self, track_index: int, scene_index: int) -> bool: ...

    def create_session_clip(
        self, track_index: int, scene_index: int, beats: float = BAR_BEATS
    ) -> bool: ...

    def next_empty_clip_slot_index(
        self, track_index: int, scene_index: int
    ) -> int | None: ...

    def duplicate_session_clip(
        self, track_index: int, scene_index: int, target_scene_index: int
    ) -> bool: ...

    def delete_session_clip(self, track_index: int, scene_index: int) -> bool: ...

    def stop_track_clips(self, track_index: int) -> bool: ...

    def stop_all_clips(self) -> bool: ...

    def set_track_armed(self, track_index: int, armed: bool) -> bool: ...

    def set_exclusive_track_armed(self, track_index: int) -> bool: ...

    def set_track_solo(self, track_index: int, solo: bool) -> bool: ...

    def set_track_mute(self, track_index: int, muted: bool) -> bool: ...

    def select_regular_track(self, track_index: int) -> bool: ...

    def select_regular_track_with_playing_clip(
        self, track_index: int
    ) -> bool: ...

    def regular_track_name(self, track_index: int) -> str | None: ...

    def regular_track_by_name(self, name: str):
        """First regular track whose name equals ``name`` (None if absent)."""

    def track_device_by_name(self, track, name: str):
        """First device in the track's device tree with the given name."""

    def track_volume_normalized(self, track_index: int) -> float | None: ...

    def set_track_volume_normalized(
        self, track_index: int, normalized: float
    ) -> bool: ...

    def track_pan_normalized(self, track_index: int) -> float | None: ...

    def set_track_pan_normalized(
        self, track_index: int, normalized: float
    ) -> bool: ...

    def send_count(self) -> int: ...

    def send_slot_names(self) -> tuple[str, ...]: ...

    def track_send_normalized(
        self, track_index: int, send_index: int
    ) -> float | None: ...

    def set_track_send_normalized(
        self, track_index: int, send_index: int, normalized: float
    ) -> bool: ...

    def selected_track_devices(self) -> tuple: ...

    def select_selected_track_device(self, device) -> bool: ...

    def detail_view_state(self) -> str: ...

    def toggle_clip_device_view(self) -> str | None: ...

    def song_session_record(self) -> bool: ...

    def set_song_session_record(self, enabled: bool) -> bool: ...

    def song_recording_quantization(self): ...

    def set_song_recording_quantization(self, quantization) -> bool: ...

    def start_recording_into_selected_slot(
        self, record_length: float = BAR_BEATS
    ) -> bool: ...

    def song_is_playing(self) -> bool: ...

    def song_set_key(self) -> str:
        """Per-Set persistence identity: file path, else Set name."""

    def song_tempo(self) -> float: ...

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
            pass
    # Boost.Python enum classes (Live's runtime LOM enums) expose ``names``
    # and ``values`` dictionaries rather than ``__members__`` or iteration.
    names = getattr(namespace, "names", None)
    if isinstance(names, dict) and names:
        try:
            return tuple(names.values())
        except Exception:
            pass
    values = getattr(namespace, "values", None)
    if isinstance(values, dict) and values:
        try:
            return tuple(values[key] for key in sorted(values))
        except Exception:
            pass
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


def _safe_attribute(source, name, default=None):
    if source is None:
        return default
    try:
        return getattr(source, name, default)
    except Exception:
        return default


def _source_bool(first, second, name) -> bool:
    for source in (first, second):
        if source is None:
            continue
        value = _safe_attribute(source, name, None)
        if value is not None:
            return bool(value)
    return False


def _valid_rgb_color(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (tuple, list)):
        if len(value) != 3:
            return None
        try:
            channels = [int(channel) for channel in value]
        except (TypeError, ValueError):
            return None
        if any(channel < 0 or channel > 255 for channel in channels):
            return None
        return (channels[0] << 16) | (channels[1] << 8) | channels[2]
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number != value or not 0 <= number <= 0xFFFFFF:
        return None
    return number


def _source_color_rgb(source):
    if source is None:
        return None
    raw = _safe_attribute(source, "color", None)
    rgb = _valid_rgb_color(raw)
    if rgb is not None:
        return rgb
    raw = _safe_attribute(source, "color_rgb", None)
    return _valid_rgb_color(raw)


def _source_color_index(source):
    if source is None:
        return None
    raw = _safe_attribute(source, "color_index", None)
    if isinstance(raw, bool):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value != raw or not 0 <= value <= 127:
        return None
    return value


def _normalized_parameter_value(parameter):
    if parameter is None:
        return None
    minimum = finite_float(_safe_attribute(parameter, "min", 0.0), 0.0)
    maximum = finite_float(_safe_attribute(parameter, "max", 1.0), 1.0)
    value = finite_float(_safe_attribute(parameter, "value", minimum), minimum)
    low = min(minimum, maximum)
    high = max(minimum, maximum)
    span = high - low
    if span <= 0.0:
        return 0.0
    return max(0.0, min(1.0, (value - low) / span))


def _write_normalized_parameter(parameter, normalized) -> bool:
    if parameter is None:
        return False
    target_norm = finite_float(normalized, -1.0)
    if target_norm < 0.0:
        return False
    target_norm = max(0.0, min(1.0, target_norm))
    minimum = finite_float(_safe_attribute(parameter, "min", 0.0), 0.0)
    maximum = finite_float(_safe_attribute(parameter, "max", 1.0), 1.0)
    low = min(minimum, maximum)
    high = max(minimum, maximum)
    target = low + target_norm * (high - low)
    try:
        parameter.value = target
    except Exception:
        return False
    return True


def _send_slot_name(index: int) -> str:
    if 0 <= index < 26:
        return "Send %s" % chr(ord("A") + index)
    return "Send %d" % (index + 1)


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


def _iter_track_devices(track):
    """Yield every device on ``track``, including rack and drum-pad chains."""
    if track is None:
        return
    try:
        devices = list(getattr(track, "devices", None) or ())
    except Exception:
        devices = ()
    for device in _iter_device_tree(devices):
        yield device
        try:
            pads = list(getattr(device, "drum_pads", None) or ())
        except Exception:
            pads = ()
        for pad in pads:
            try:
                chains = list(getattr(pad, "chains", None) or ())
            except Exception:
                chains = ()
            for chain in chains:
                try:
                    nested = list(getattr(chain, "devices", None) or ())
                except Exception:
                    nested = ()
                for child in _iter_device_tree(nested):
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


def _note_probability(raw) -> float:
    value = _note_attribute(raw, "probability", 1.0)
    try:
        probability = float(value)
    except (TypeError, ValueError):
        return 1.0
    if probability != probability:
        return 1.0
    return max(0.0, min(1.0, probability))


def _note_preserved_fields(raw):
    mute = bool(_note_attribute(raw, "mute", False))
    deviation = _note_attribute(raw, "velocity_deviation", 0.0)
    try:
        deviation = float(deviation)
    except (TypeError, ValueError):
        deviation = 0.0
    if deviation != deviation:
        deviation = 0.0
    release = _note_attribute(raw, "release_velocity", 64.0)
    try:
        release = float(release)
    except (TypeError, ValueError):
        release = 64.0
    if release != release:
        release = 64.0
    return mute, deviation, release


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
    probability = (
        update.probability
        if update.probability is not None
        else _note_probability(raw)
    )
    return (
        int(pitch),
        float(start_time),
        float(duration),
        int(velocity),
        max(0.0, min(1.0, float(probability))),
    )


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


def _extend_clip_end_marker(clip, max_end: float) -> None:
    current_end = finite_float(getattr(clip, "end_marker", 0.0), 0.0)
    if max_end > current_end + 1e-6:
        try:
            clip.end_marker = float(max_end)
        except Exception:
            pass


def _modified_raw_note(raw, update: ClipNoteUpdate):
    (
        pitch,
        start_time,
        duration,
        velocity,
        probability,
    ) = _note_target_values(raw, update)
    if isinstance(raw, dict):
        modified = dict(raw)
        modified["note_id"] = _note_id(raw)
        modified["pitch"] = pitch
        modified["start_time"] = start_time
        modified["duration"] = duration
        modified["velocity"] = velocity
        modified["probability"] = probability
        return modified
    # Live 12 get_notes_extended returns Live.Clip.MidiNote objects. Modify the
    # detached objects in place and pass them back to apply_note_modifications.
    try:
        raw.pitch = int(pitch)
        raw.start_time = float(start_time)
        raw.duration = float(duration)
        raw.velocity = float(velocity)
        raw.probability = float(probability)
        return raw
    except Exception:
        return {
            "note_id": _note_id(raw),
            "pitch": pitch,
            "start_time": start_time,
            "duration": duration,
            "velocity": velocity,
            "mute": bool(_note_attribute(raw, "mute", False)),
            "probability": probability,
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
        # Identities of clips created by the Session Clip Grid (1-bar
        # explicit creation). Steps pending loop length must never override
        # those clips.
        self._session_created_clips = set()
        # Per-tick memo for expensive, stable Live object resolution. The
        # controller opens this around read-only periodic ticks and closes it
        # in a finally block; event-time lookups stay uncached.
        self._tick_cache = None

    def begin_tick_cache(self) -> None:
        self._tick_cache = {}

    def end_tick_cache(self) -> None:
        self._tick_cache = None

    def _cached_tick_value(self, key, compute):
        cache = self._tick_cache
        if cache is None:
            return compute()
        if key in cache:
            return cache[key]
        value = compute()
        cache[key] = value
        return value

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
                if _same_live_object(candidate_slot, slot):
                    return candidate
        return None

    def _resolve_highlighted_clip_slot(self):
        view = getattr(self._song, "view", None)
        if view is None:
            return None
        try:
            return getattr(view, "highlighted_clip_slot", None)
        except Exception:
            return None

    def _highlighted_clip_slot(self):
        return self._cached_tick_value(
            "highlighted_clip_slot",
            self._resolve_highlighted_clip_slot,
        )

    def _resolve_selected_track(self):
        view = _safe_attribute(self._song, "view", None)
        if view is None:
            return None
        selected = _safe_attribute(view, "selected_track", None)
        if selected is None:
            return None
        if not self._prefer_selected_track:
            slot_track = self._clip_slot_track(self._highlighted_clip_slot())
            if slot_track is not None:
                return slot_track
        return selected

    def _selected_track(self):
        return self._cached_tick_value(
            "selected_track", self._resolve_selected_track
        )

    def selected_track(self):
        return self._selected_track()

    def _resolve_selected_track_mode(self) -> TrackMode:
        track = self._selected_track()
        if track is None or not _safe_attribute(
            track, "has_midi_input", False
        ):
            return TrackMode.NONE
        try:
            devices = list(_safe_attribute(track, "devices", ()) or ())
        except Exception:
            devices = []
        if any(_is_drum_rack_device(device) for device in _iter_device_tree(devices)):
            return TrackMode.DRUM
        if devices:
            return TrackMode.MELODIC
        return TrackMode.NONE

    def selected_track_mode(self) -> TrackMode:
        return self._cached_tick_value(
            "selected_track_mode", self._resolve_selected_track_mode
        )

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

    def toggle_device_active(self, device) -> bool | None:
        """Toggle ``device`` on/off; returns the new on state or ``None``.

        Devices that expose a settable ``is_active`` flag are toggled
        directly (read the flag, write the opposite, verify). Devices
        without one fall back to their Device On / Device Active /
        Activator parameter, which receives the opposite normalized value
        (above half = on). ``None`` means neither path worked.
        """
        if device is None:
            return None
        current = _safe_attribute(device, "is_active", None)
        if isinstance(current, bool):
            target = not current
            try:
                device.is_active = target
            except Exception:
                pass
            else:
                if _safe_attribute(device, "is_active", None) is target:
                    return target
        try:
            raw_parameters = list(getattr(device, "parameters", None) or ())
        except Exception:
            return None
        for index, raw in enumerate(raw_parameters):
            try:
                name = str(getattr(raw, "name", "") or "")
            except Exception:
                continue
            normalized_name = " ".join(name.strip().casefold().split())
            if normalized_name not in DEVICE_TOGGLE_PARAMETER_NAMES:
                continue
            minimum = _float_attribute(raw, "min", 0.0)
            maximum = _float_attribute(raw, "max", 1.0)
            value = _float_attribute(raw, "value", minimum)
            low = min(minimum, maximum)
            high = max(minimum, maximum)
            if high <= low:
                continue
            normalized = max(0.0, min(1.0, (value - low) / (high - low)))
            if normalized > 0.5:
                target, on = low, False
            else:
                target, on = high, True
            if self.set_device_parameter(device, index, target):
                return on
        return None

    def _slot_scene_index(self, slot):
        track = self._clip_slot_track(slot)
        if track is None:
            return None
        try:
            slots = list(getattr(track, "clip_slots", ()) or ())
        except Exception:
            return None
        for index, candidate in enumerate(slots):
            if _same_live_object(candidate, slot):
                return index
        return None

    def _resolve_selected_clip_slot(self):
        view = _safe_attribute(self._song, "view", None)
        if view is None:
            return None
        highlighted = self._highlighted_clip_slot()
        if not self._prefer_selected_track:
            return highlighted
        selected = self._valid_track_candidate(
            _safe_attribute(view, "selected_track", None)
        )
        if selected is None:
            return highlighted
        if highlighted is None:
            return None
        highlighted_track = self._clip_slot_track(highlighted)
        if highlighted_track is None or _same_live_object(
            highlighted_track, selected
        ):
            return highlighted
        try:
            slots = list(getattr(selected, "clip_slots", ()) or ())
        except Exception:
            slots = []
        if not slots:
            return None
        scene_index = self._slot_scene_index(highlighted)
        if scene_index is not None and 0 <= scene_index < len(slots):
            return slots[scene_index]
        playing_index = _safe_attribute(selected, "playing_slot_index", None)
        if not isinstance(playing_index, bool):
            try:
                index = int(playing_index)
            except (TypeError, ValueError):
                index = -1
            if 0 <= index < len(slots):
                return slots[index]
        return slots[0]

    def _selected_clip_slot(self):
        return self._cached_tick_value(
            "selected_clip_slot", self._resolve_selected_clip_slot
        )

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
            mute, velocity_deviation, release_velocity = (
                _note_preserved_fields(raw)
            )
            notes.append(
                ClipNote(
                    pitch=int(pitch),
                    start_time=float(start_time),
                    duration=float(duration),
                    velocity=int(velocity),
                    probability=_note_probability(raw),
                    note_id=_note_id(raw),
                    mute=mute,
                    velocity_deviation=velocity_deviation,
                    release_velocity=release_velocity,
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

    def track_armed(self, track) -> bool:
        return _bool_attribute(track, "arm", False)

    def set_track_armed_for(self, track, armed: bool) -> bool:
        if track is None:
            return False
        value = bool(armed)
        try:
            track.arm = value
        except Exception:
            return False
        return self.track_armed(track) == value

    def selected_track_armed(self) -> bool:
        return self.track_armed(self._selected_track())

    def set_selected_track_armed(self, armed: bool) -> bool:
        return self.set_track_armed_for(self._selected_track(), armed)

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
            try:
                song_module = getattr(Live, "Song", None)
                namespace = getattr(
                    song_module, "RecordingQuantization", None
                )
                if namespace is None:
                    namespace = getattr(
                        Live, "RecordingQuantization", None
                    )
                if namespace is not None:
                    return namespace
            except Exception:
                pass
        try:
            current = getattr(
                self._song, "midi_recording_quantization", None
            )
        except Exception:
            current = None
        if current is not None:
            current_type = type(current)
            if (
                isinstance(current, Enum)
                or getattr(current_type, "__members__", None)
                or getattr(current_type, "names", None)
                or getattr(current_type, "values", None)
            ):
                return current_type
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

    def song_set_key(self) -> str:
        """Per-Set persistence identity: the Set's file path, else its
        name, else "" (unsaved Sets share one bucket)."""
        path = _safe_attribute(self._song, "file_path", "")
        if path:
            return str(path)
        name = _safe_attribute(self._song, "name", "")
        return "" if name is None else str(name)

    def song_is_playing(self) -> bool:
        try:
            return bool(getattr(self._song, "is_playing", False))
        except Exception:
            return False

    def song_tempo(self) -> float:
        try:
            return float(getattr(self._song, "tempo", 120.0))
        except Exception:
            return 120.0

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

    def selected_clip_slot_will_record(self) -> bool:
        """True when the selected slot is queued to start recording."""
        slot = self._selected_clip_slot()
        if slot is None:
            return False
        return self._slot_recording_or_queued(slot)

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
        identity = live_pointer_or_id(clip)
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
        identity = live_pointer_or_id(clip)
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
        start_marker = finite_float(
            getattr(clip, "start_marker", 0.0), 0.0
        )
        if length <= 0.0 and not looping:
            length = max(0.0, end_marker - start_marker)
        if length <= 0.0:
            length = BAR_BEATS
        return ClipLoopState(
            length_beats=length,
            looping=looping,
            loop_start=loop_start,
            loop_end=loop_end,
            end_marker=end_marker,
            start_marker=start_marker,
        )

    def set_selected_clip_loop_length(self, length_beats: float) -> bool:
        if isinstance(length_beats, bool):
            return False
        target = finite_float(length_beats, -1.0)
        if target <= 0.0 or target > MAX_SEQUENCE_BEATS + 1e-6:
            return False
        if self._slot_recording_or_queued(self._selected_clip_slot()):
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
                has_preserved = any(
                    bool(getattr(note, "mute", False))
                    or float(getattr(note, "velocity_deviation", 0.0))
                    != 0.0
                    or float(getattr(note, "release_velocity", 64.0))
                    != 64.0
                    for note in notes
                )
                specification_objects = []
                for note in notes:
                    kwargs = {
                        "pitch": int(note.pitch),
                        "start_time": float(note.start_time),
                        "duration": float(note.duration),
                        "velocity": int(note.velocity),
                        "mute": bool(getattr(note, "mute", False)),
                        "probability": max(
                            0.0, min(1.0, float(note.probability))
                        ),
                    }
                    if has_preserved:
                        try:
                            specification = spec_class(
                                velocity_deviation=float(
                                    getattr(
                                        note, "velocity_deviation", 0.0
                                    )
                                ),
                                release_velocity=float(
                                    getattr(
                                        note, "release_velocity", 64.0
                                    )
                                ),
                                **kwargs
                            )
                        except TypeError:
                            specification_objects = None
                            break
                    else:
                        specification = spec_class(**kwargs)
                    specification_objects.append(specification)
                if specification_objects is not None:
                    add_new_notes(tuple(specification_objects))
                    return True
            except Exception:
                pass
        specs = [
            {
                "pitch": int(note.pitch),
                "start_time": float(note.start_time),
                "duration": float(note.duration),
                "velocity": int(note.velocity),
                "mute": bool(getattr(note, "mute", False)),
                "probability": max(
                    0.0, min(1.0, float(note.probability))
                ),
                "velocity_deviation": float(
                    getattr(note, "velocity_deviation", 0.0)
                ),
                "release_velocity": float(
                    getattr(note, "release_velocity", 64.0)
                ),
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
        max_end = 0.0
        for raw, update in matched:
            _, start_time, duration, _, _ = _note_target_values(raw, update)
            max_end = max(max_end, float(start_time) + float(duration))
        apply = getattr(clip, "apply_note_modifications", None)
        has_ids = all(_note_id(raw) is not None for raw, _ in matched)
        if apply is not None and has_ids:
            try:
                apply(modifications)
                _extend_clip_end_marker(clip, max_end)
                return True
            except Exception:
                pass
        updated = self._fallback_update_notes(clip, matched, tolerance)
        if updated:
            _extend_clip_end_marker(clip, max_end)
        return updated

    def _fallback_update_notes(self, clip, matched, tolerance: float) -> bool:
        old_ids = [_note_id(raw) for raw, _ in matched]
        old_notes = []
        for raw, _ in matched:
            mute, deviation, release = _note_preserved_fields(raw)
            old_notes.append(
                ClipNote(
                    pitch=int(_note_attribute(raw, "pitch", 0)),
                    start_time=float(
                        _note_attribute(raw, "start_time", 0.0)
                    ),
                    duration=float(
                        _note_attribute(raw, "duration", 0.0)
                    ),
                    velocity=int(_note_attribute(raw, "velocity", 100)),
                    probability=_note_probability(raw),
                    mute=mute,
                    velocity_deviation=deviation,
                    release_velocity=release,
                )
            )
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
            (
                pitch,
                start_time,
                duration,
                velocity,
                probability,
            ) = _note_target_values(raw, update)
            mute, deviation, release = _note_preserved_fields(raw)
            new_notes.append(
                ClipNote(
                    pitch=pitch,
                    start_time=start_time,
                    duration=duration,
                    velocity=velocity,
                    probability=probability,
                    mute=mute,
                    velocity_deviation=deviation,
                    release_velocity=release,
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
        view = _safe_attribute(track, "view", None)
        selected = _safe_attribute(view, "selected_device", None)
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

    def track_number(self, track) -> int | None:
        """Return the 1-based regular track position of ``track`` in Live."""
        if track is None:
            return None
        for index, candidate in enumerate(self._regular_tracks()):
            if _same_live_object(candidate, track):
                return index + 1
        return None

    def device_target_available(self, track, device) -> bool:
        """Whether a locked track/device pair still exists on the Song."""
        if track is None or device is None:
            return False
        try:
            tracks = list(getattr(self._song, "tracks", None) or ())
        except Exception:
            return False
        if not any(_same_live_object(candidate, track) for candidate in tracks):
            return False
        if not any(
            _same_live_object(candidate, device)
            for candidate in _iter_track_devices(track)
        ):
            return False
        return _device_has_control_parameters(device)

    # -- Shift page: session window, clips, tracks, mixer, devices, view ---

    def _regular_tracks(self):
        try:
            raw_tracks = _safe_attribute(self._song, "tracks", None)
            if raw_tracks is None:
                raw_tracks = _safe_attribute(
                    self._song, "visible_tracks", ()
                )
            tracks = list(raw_tracks or ())
        except Exception:
            tracks = []
        excluded = []
        try:
            excluded.extend(
                list(_safe_attribute(self._song, "return_tracks", ()) or ())
            )
        except Exception:
            pass
        master = _safe_attribute(self._song, "master_track", None)
        if master is not None:
            excluded.append(master)
        regular = []
        for track in tracks:
            if track is None:
                continue
            if any(_same_live_object(track, item) for item in excluded):
                continue
            regular.append(track)
        return tuple(regular)

    def _scenes(self):
        try:
            return tuple(
                item
                for item in list(
                    _safe_attribute(self._song, "scenes", ()) or ()
                )
                if item is not None
            )
        except Exception:
            return ()

    def _regular_track(self, track_index):
        try:
            index = int(track_index)
        except (TypeError, ValueError):
            return None
        tracks = self._regular_tracks()
        if not 0 <= index < len(tracks):
            return None
        return tracks[index]

    def _clip_slot_for(self, track, scene_index):
        if track is None:
            return None
        try:
            index = int(scene_index)
        except (TypeError, ValueError):
            return None
        if index < 0:
            return None
        try:
            slots = list(getattr(track, "clip_slots", ()) or ())
        except Exception:
            return None
        if not 0 <= index < len(slots):
            return None
        return slots[index]

    def _view_selected_track(self):
        view = _safe_attribute(self._song, "view", None)
        selected = self._valid_track_candidate(
            _safe_attribute(view, "selected_track", None)
        )
        if selected is not None:
            return selected
        return self._selected_track()

    def _track_has_active_clip(self, track):
        if track is None:
            return False
        index_attrs_available = 0
        for name in ("playing_slot_index", "fired_slot_index"):
            raw = _safe_attribute(track, name, None)
            if isinstance(raw, bool):
                continue
            try:
                value = int(raw)
            except (TypeError, ValueError):
                continue
            index_attrs_available += 1
            if name == "playing_slot_index" and value >= 0:
                return True
            if name == "fired_slot_index" and (value >= 0 or value == -2):
                return True
        if index_attrs_available:
            # Live exposes authoritative track-level slot indices. Avoid
            # scanning every scene slot on large sets for inactive tracks.
            return False
        # Defensive fallback for environments without track-level indices.
        try:
            slots = list(getattr(track, "clip_slots", ()) or ())
        except Exception:
            slots = []
        for slot in slots:
            if _source_bool(slot, None, "is_playing"):
                return True
            if _source_bool(slot, None, "is_recording"):
                return True
            if _source_bool(slot, None, "is_triggered"):
                return True
        return False

    @staticmethod
    def _track_stop_pending(track) -> bool:
        if track is None:
            return False
        raw = _safe_attribute(track, "fired_slot_index", None)
        if isinstance(raw, bool):
            return False
        try:
            return int(raw) == -2
        except (TypeError, ValueError):
            return False

    def _shift_track_state(self, track, track_index, selected_track):
        if track is None:
            return None
        name = _safe_attribute(track, "name", "")
        try:
            slots = list(getattr(track, "clip_slots", ()) or ())
        except Exception:
            slots = []
        return ShiftTrackState(
            track_index=int(track_index),
            identity=_object_identity(track),
            name="" if name is None else str(name),
            arm=_bool_attribute(track, "arm", False),
            solo=_bool_attribute(track, "solo", False),
            mute=_bool_attribute(track, "mute", False),
            active_clip=self._track_has_active_clip(track),
            stop_pending=self._track_stop_pending(track),
            color_rgb=_source_color_rgb(track),
            color_index=_source_color_index(track),
            selected=_same_live_object(track, selected_track),
            has_midi_input=_bool_attribute(track, "has_midi_input", False),
            clip_slot_count=len(slots),
        )

    def _shift_slot_state(self, track, track_index, scene_index):
        slot = self._clip_slot_for(track, scene_index)
        if slot is None:
            return None
        has_clip = _bool_attribute(slot, "has_clip", False)
        clip = _safe_attribute(slot, "clip", None) if has_clip else None
        if has_clip and clip is None:
            has_clip = False
        is_playing = _source_bool(slot, clip, "is_playing")
        is_recording = _source_bool(slot, clip, "is_recording")
        is_triggered = _source_bool(slot, clip, "is_triggered")
        will_record = _source_bool(slot, clip, "will_record_on_start")
        playing_index = _safe_attribute(track, "playing_slot_index", None)
        fired_index = _safe_attribute(track, "fired_slot_index", None)
        if not isinstance(playing_index, bool):
            try:
                if int(playing_index) == int(scene_index):
                    is_playing = True
            except (TypeError, ValueError):
                pass
        if not isinstance(fired_index, bool):
            try:
                if int(fired_index) == int(scene_index):
                    is_triggered = True
            except (TypeError, ValueError):
                pass
        clip_name = ""
        is_midi = False
        is_audio = False
        color_rgb = None
        color_index = None
        if has_clip and clip is not None:
            raw_name = _safe_attribute(clip, "name", "")
            clip_name = "" if raw_name is None else str(raw_name)
            is_midi = _clip_is_midi(clip)
            is_audio = _bool_attribute(clip, "is_audio_clip", False)
            if is_audio:
                is_midi = False
            color_rgb = _source_color_rgb(clip)
            color_index = _source_color_index(clip)
        return ShiftSlotState(
            track_index=int(track_index),
            scene_index=int(scene_index),
            track_identity=_object_identity(track),
            slot_identity=_object_identity(slot),
            has_slot=True,
            has_clip=has_clip,
            is_midi=is_midi,
            is_audio=is_audio,
            is_playing=is_playing,
            is_recording=is_recording,
            is_triggered=is_triggered,
            will_record_on_start=will_record,
            clip_name=clip_name,
            color_rgb=color_rgb,
            color_index=color_index,
        )

    def session_track_identities(self, track_offset, width):
        """Cheap window-track identity token for analog control refresh."""
        width = max(1, int(width))
        try:
            track_offset = int(track_offset)
        except (TypeError, ValueError):
            track_offset = 0
        regular = self._regular_tracks()
        identities = []
        for column in range(width):
            index = track_offset + column
            track = regular[index] if 0 <= index < len(regular) else None
            identities.append(
                _object_identity(track) if track is not None else None
            )
        return tuple(identities)

    def session_window_state(
        self, track_offset: int, scene_offset: int, width: int, height: int
    ) -> ShiftWindowState:
        width = max(1, int(width))
        height = max(1, int(height))
        regular = self._regular_tracks()
        scenes = self._scenes()
        track_count = len(regular)
        scene_count = len(scenes)
        try:
            track_offset = int(track_offset)
        except (TypeError, ValueError):
            track_offset = 0
        try:
            scene_offset = int(scene_offset)
        except (TypeError, ValueError):
            scene_offset = 0
        max_track_offset = max(0, track_count - width)
        max_scene_offset = max(0, scene_count - height)
        track_offset = max(0, min(track_offset, max_track_offset))
        scene_offset = max(0, min(scene_offset, max_scene_offset))
        selected_track = self._view_selected_track()
        tracks = []
        visible_tracks = []
        for column in range(width):
            track_index = track_offset + column
            track = regular[track_index] if track_index < track_count else None
            visible_tracks.append(track)
            tracks.append(
                self._shift_track_state(track, track_index, selected_track)
                if track is not None
                else None
            )
        rows = []
        for row in range(height):
            scene_index = scene_offset + row
            row_states = []
            scene_exists = scene_index < scene_count
            for column in range(width):
                track = visible_tracks[column]
                if track is None or not scene_exists:
                    row_states.append(None)
                else:
                    row_states.append(
                        self._shift_slot_state(
                            track, track_offset + column, scene_index
                        )
                    )
            rows.append(tuple(row_states))
        return ShiftWindowState(
            track_offset=track_offset,
            scene_offset=scene_offset,
            width=width,
            height=height,
            track_count=track_count,
            scene_count=scene_count,
            tracks=tuple(tracks),
            rows=tuple(rows),
        )

    def launch_session_clip(self, track_index: int, scene_index: int) -> bool:
        track = self._regular_track(track_index)
        slot = self._clip_slot_for(track, scene_index)
        if slot is None:
            return False
        if not _bool_attribute(slot, "has_clip", False):
            return False
        fire = _safe_attribute(slot, "fire", None)
        if callable(fire):
            try:
                fire()
                return True
            except Exception:
                pass
        clip = _safe_attribute(slot, "clip", None)
        clip_fire = _safe_attribute(clip, "fire", None)
        if callable(clip_fire):
            try:
                clip_fire()
                return True
            except Exception:
                return False
        return False

    def _scene_for(self, scene_index: int):
        try:
            index = int(scene_index)
        except (TypeError, ValueError):
            return None
        if index < 0:
            return None
        scenes = self._scenes()
        if index >= len(scenes):
            return None
        return scenes[index]

    def launch_scene(self, scene_index: int) -> bool:
        scene = self._scene_for(scene_index)
        if scene is None:
            return False
        fire = _safe_attribute(scene, "fire", None)
        if not callable(fire):
            return False
        try:
            fire()
            return True
        except Exception:
            return False

    def scene_name(self, scene_index: int) -> str:
        scene = self._scene_for(scene_index)
        if scene is None:
            return ""
        name = _safe_attribute(scene, "name", "")
        return "" if name is None else str(name)

    def focus_session_clip(self, track_index: int, scene_index: int) -> bool:
        """Highlight an existing session clip slot, e.g. after pad launch."""
        track = self._regular_track(track_index)
        slot = self._clip_slot_for(track, scene_index)
        if slot is None or not _bool_attribute(slot, "has_clip", False):
            return False
        view = _safe_attribute(self._song, "view", None)
        if view is None:
            return False
        try:
            view.highlighted_clip_slot = slot
        except Exception:
            return False
        self.prefer_highlighted_clip_slot()
        return _same_live_object(self._selected_clip_slot(), slot)

    def create_session_clip(
        self, track_index: int, scene_index: int, beats: float = BAR_BEATS
    ) -> bool:
        """Create an empty MIDI clip in an empty session slot (one undo group)."""
        track = self._regular_track(track_index)
        slot = self._clip_slot_for(track, scene_index)
        if slot is None:
            return False
        if not _bool_attribute(track, "has_midi_input", False):
            return False
        if _bool_attribute(slot, "has_clip", False):
            return False
        length = finite_float(beats, BAR_BEATS)
        if length <= 0.0:
            length = BAR_BEATS
        create = _safe_attribute(slot, "create_clip", None)
        if not callable(create):
            return False
        started = self.begin_undo_step()
        created = False
        try:
            create(float(length))
            clip = _safe_attribute(slot, "clip", None)
            created = clip is not None and _clip_is_midi(clip)
            if created:
                identity = _object_identity(clip)
                if identity is not None:
                    self._session_created_clips.add(identity)
        except Exception:
            created = False
        finally:
            if started:
                self.end_undo_step()
        return created

    def selected_clip_created_by_session(self) -> bool:
        """True when the selected MIDI clip was created by the Session grid."""
        clip = self._selected_clip()
        if clip is None:
            return False
        return _object_identity(clip) in self._session_created_clips

    @staticmethod
    def _slot_recording_or_queued(slot) -> bool:
        if slot is None:
            return False
        has_clip = _bool_attribute(slot, "has_clip", False)
        clip = _safe_attribute(slot, "clip", None) if has_clip else None
        if _source_bool(slot, clip, "is_recording"):
            return True
        return _source_bool(slot, clip, "will_record_on_start")

    def next_empty_clip_slot_index(
        self, track_index: int, scene_index: int
    ) -> int | None:
        track = self._regular_track(track_index)
        if track is None:
            return None
        try:
            slots = list(getattr(track, "clip_slots", ()) or ())
        except Exception:
            return None
        if not slots:
            return None
        try:
            source_index = int(scene_index)
        except (TypeError, ValueError):
            return None
        if not 0 <= source_index < len(slots):
            return None
        count = len(slots)
        for offset in range(1, count + 1):
            index = (source_index + offset) % count
            if index == source_index:
                continue
            slot = slots[index]
            if slot is None:
                continue
            if not _bool_attribute(slot, "has_clip", False):
                return index
        return None

    def duplicate_session_clip(
        self, track_index: int, scene_index: int, target_scene_index: int
    ) -> bool:
        track = self._regular_track(track_index)
        source = self._clip_slot_for(track, scene_index)
        target = self._clip_slot_for(track, target_scene_index)
        if source is None or target is None or source is target:
            return False
        if not _bool_attribute(source, "has_clip", False):
            return False
        if _bool_attribute(target, "has_clip", False):
            return False
        if self._slot_recording_or_queued(source):
            return False
        duplicate = _safe_attribute(source, "duplicate_clip_to", None)
        if not callable(duplicate):
            return False
        started = self.begin_undo_step()
        created = False
        try:
            duplicate(target)
            created = _bool_attribute(target, "has_clip", False)
        except Exception:
            created = False
        finally:
            if started:
                self.end_undo_step()
        return created

    def delete_session_clip(self, track_index: int, scene_index: int) -> bool:
        track = self._regular_track(track_index)
        slot = self._clip_slot_for(track, scene_index)
        if slot is None:
            return False
        if not _bool_attribute(slot, "has_clip", False):
            return False
        if self._slot_recording_or_queued(slot):
            return False
        delete = _safe_attribute(slot, "delete_clip", None)
        if not callable(delete):
            return False
        started = self.begin_undo_step()
        deleted = False
        try:
            delete()
            deleted = not _bool_attribute(slot, "has_clip", True)
        except Exception:
            deleted = False
        finally:
            if started:
                self.end_undo_step()
        return deleted

    def stop_track_clips(self, track_index: int) -> bool:
        track = self._regular_track(track_index)
        if track is None:
            return False
        stopper = _safe_attribute(track, "stop_all_clips", None)
        if callable(stopper):
            try:
                stopper()
                return True
            except Exception:
                return False
        slots = _safe_attribute(track, "clip_slots", ()) or ()
        stopped = False
        for slot in slots:
            stop = _safe_attribute(slot, "stop", None)
            if callable(stop):
                try:
                    stop()
                    stopped = True
                except Exception:
                    return False
        return stopped

    def stop_all_clips(self) -> bool:
        stopper = _safe_attribute(self._song, "stop_all_clips", None)
        if not callable(stopper):
            return False
        try:
            stopper()
            return True
        except Exception:
            return False

    def _set_track_flag(self, track_index, attribute, enabled) -> bool:
        track = self._regular_track(track_index)
        if track is None:
            return False
        value = bool(enabled)
        try:
            setattr(track, attribute, value)
        except Exception:
            return False
        return _bool_attribute(track, attribute, value) == value

    def set_track_armed(self, track_index: int, armed: bool) -> bool:
        return self._set_track_flag(track_index, "arm", armed)

    def set_exclusive_track_armed(self, track_index: int) -> bool:
        """Arm only ``track_index``, disarming all other regular tracks."""
        target = self._regular_track(track_index)
        if target is None:
            return False
        if not self.set_track_armed(track_index, True):
            return False
        ok = True
        for index, track in enumerate(self._regular_tracks()):
            if _same_live_object(track, target):
                continue
            if self.track_armed(track):
                if not self.set_track_armed(index, False):
                    ok = False
        return ok

    def set_track_solo(self, track_index: int, solo: bool) -> bool:
        return self._set_track_flag(track_index, "solo", solo)

    def set_track_mute(self, track_index: int, muted: bool) -> bool:
        return self._set_track_flag(track_index, "mute", muted)

    def _playing_midi_clip_slot_for_track(self, track):
        """Return the track's currently playing MIDI clip slot, if any."""
        if track is None:
            return None
        raw_index = _safe_attribute(track, "playing_slot_index", None)
        if not isinstance(raw_index, bool):
            try:
                playing_index = int(raw_index)
            except (TypeError, ValueError):
                playing_index = None
            if playing_index is not None and playing_index >= 0:
                slot = self._clip_slot_for(track, playing_index)
                if slot is not None and _bool_attribute(
                    slot, "has_clip", False
                ):
                    clip = _safe_attribute(slot, "clip", None)
                    if clip is not None and _clip_is_midi(clip):
                        return slot
        # Defensive fallback for environments without playing_slot_index
        # or where the index attribute is stale.
        try:
            slots = list(getattr(track, "clip_slots", ()) or ())
        except Exception:
            return None
        for slot in slots:
            if slot is None:
                continue
            if not _bool_attribute(slot, "has_clip", False):
                continue
            clip = _safe_attribute(slot, "clip", None)
            if clip is None or not _clip_is_midi(clip):
                continue
            if _source_bool(slot, clip, "is_playing"):
                return slot
        return None

    def _select_regular_track(
        self, track_index: int, prefer_playing_clip: bool
    ) -> bool:
        track = self._regular_track(track_index)
        if track is None:
            return False
        view = _safe_attribute(self._song, "view", None)
        if view is None:
            return False
        try:
            view.selected_track = track
        except Exception:
            return False
        self.prefer_selected_track()
        resolved = None
        if prefer_playing_clip:
            resolved = self._playing_midi_clip_slot_for_track(track)
        if resolved is None:
            resolved = self._selected_clip_slot()
        if resolved is not None and not _same_live_object(
            _safe_attribute(view, "highlighted_clip_slot", None), resolved
        ):
            try:
                view.highlighted_clip_slot = resolved
            except Exception:
                pass
        return _same_live_object(
            self._valid_track_candidate(
                _safe_attribute(view, "selected_track", None)
            ),
            track,
        )

    def select_regular_track(self, track_index: int) -> bool:
        return self._select_regular_track(track_index, False)

    def select_regular_track_with_playing_clip(
        self, track_index: int
    ) -> bool:
        """Select a track and focus its playing MIDI clip when one exists."""
        return self._select_regular_track(track_index, True)

    def regular_track_name(self, track_index: int) -> str | None:
        track = self._regular_track(track_index)
        if track is None:
            return None
        name = _safe_attribute(track, "name", "")
        return "" if name is None else str(name)

    def regular_track_by_name(self, name: str):
        """First regular track whose name equals ``name`` (None if absent)."""
        wanted = "" if name is None else str(name)
        for track in self._regular_tracks():
            current = _safe_attribute(track, "name", "")
            if ("" if current is None else str(current)) == wanted:
                return track
        return None

    def track_device_by_name(self, track, name: str):
        """First device in the track's device tree with the given name."""
        if track is None:
            return None
        wanted = "" if name is None else str(name)
        devices = _safe_attribute(track, "devices", None)
        for device in _iter_device_tree(devices or ()):
            current = _safe_attribute(device, "name", "")
            if ("" if current is None else str(current)) == wanted:
                return device
        return None

    def _track_mixer_parameter(self, track_index, name):
        track = self._regular_track(track_index)
        if track is None:
            return None
        mixer = _safe_attribute(track, "mixer_device", None)
        return _safe_attribute(mixer, name, None)

    def track_volume_normalized(self, track_index: int) -> float | None:
        return _normalized_parameter_value(
            self._track_mixer_parameter(track_index, "volume")
        )

    def set_track_volume_normalized(
        self, track_index: int, normalized: float
    ) -> bool:
        return _write_normalized_parameter(
            self._track_mixer_parameter(track_index, "volume"), normalized
        )

    def track_pan_normalized(self, track_index: int) -> float | None:
        return _normalized_parameter_value(
            self._track_mixer_parameter(track_index, "panning")
        )

    def set_track_pan_normalized(
        self, track_index: int, normalized: float
    ) -> bool:
        return _write_normalized_parameter(
            self._track_mixer_parameter(track_index, "panning"), normalized
        )

    def send_count(self) -> int:
        raw_returns = _safe_attribute(self._song, "return_tracks", None)
        if raw_returns is not None:
            try:
                return len(list(raw_returns or ()))
            except Exception:
                return 0
        track = self._regular_track(0)
        mixer = _safe_attribute(track, "mixer_device", None)
        try:
            return len(list(_safe_attribute(mixer, "sends", ()) or ()))
        except Exception:
            return 0

    def send_slot_names(self) -> tuple[str, ...]:
        return tuple(_send_slot_name(index) for index in range(self.send_count()))

    def _track_send_parameter(self, track_index, send_index):
        try:
            send_index = int(send_index)
        except (TypeError, ValueError):
            return None
        if not 0 <= send_index < self.send_count():
            return None
        track = self._regular_track(track_index)
        mixer = _safe_attribute(track, "mixer_device", None)
        try:
            sends = list(_safe_attribute(mixer, "sends", ()) or ())
        except Exception:
            return None
        if not 0 <= send_index < len(sends):
            return None
        return sends[send_index]

    def track_send_normalized(
        self, track_index: int, send_index: int
    ) -> float | None:
        return _normalized_parameter_value(
            self._track_send_parameter(track_index, send_index)
        )

    def set_track_send_normalized(
        self, track_index: int, send_index: int, normalized: float
    ) -> bool:
        return _write_normalized_parameter(
            self._track_send_parameter(track_index, send_index), normalized
        )

    def selected_track_devices(self) -> tuple:
        track = self._selected_track()
        if track is None:
            return ()
        try:
            devices = list(getattr(track, "devices", ()) or ())
        except Exception:
            return ()
        return tuple(
            device
            for device in _iter_device_tree(devices)
            if device is not None
        )

    def select_selected_track_device(self, device) -> bool:
        if device is None:
            return False
        view = _safe_attribute(self._song, "view", None)
        selector = _safe_attribute(view, "select_device", None)
        if callable(selector):
            selected = False
            for args in ((device, False), (device,)):
                try:
                    selector(*args)
                    selected = True
                    break
                except TypeError:
                    continue
                except Exception:
                    return False
            if selected:
                return _same_live_object(self.selected_device(), device)
        track = self._selected_track()
        track_view = _safe_attribute(track, "view", None)
        if track_view is None:
            return False
        try:
            track_view.selected_device = device
        except Exception:
            return False
        return _same_live_object(self.selected_device(), device)

    def _application_view(self):
        try:
            import Live
            application = Live.Application.get_application()
            view = _safe_attribute(application, "view", None)
            if view is not None:
                return view
        except Exception:
            pass
        return _safe_attribute(self._song, "application_view", None)

    def _view_visible(self, view, name) -> bool:
        checker = _safe_attribute(view, "is_view_visible", None)
        if not callable(checker):
            return False
        try:
            return bool(checker(name))
        except Exception:
            return False

    def detail_view_state(self) -> str:
        view = self._application_view()
        if view is None:
            return "hidden"
        if not self._view_visible(view, "Detail"):
            return "hidden"
        if self._view_visible(view, "Detail/Clip"):
            return "clip"
        if self._view_visible(view, "Detail/DeviceChain"):
            return "device"
        return "other"

    def _highlighted_slot_has_clip(self) -> bool:
        slot = self._selected_clip_slot()
        if slot is None:
            return False
        return _bool_attribute(slot, "has_clip", False)

    def toggle_clip_device_view(self) -> str | None:
        view = self._application_view()
        if view is None:
            return None
        show = _safe_attribute(view, "show_view", None)
        if not callable(show):
            return None
        state = self.detail_view_state()
        has_clip = self._highlighted_slot_has_clip()
        try:
            if state == "hidden":
                target = "Detail/Clip" if has_clip else "Detail/DeviceChain"
                show("Detail")
                show(target)
                return "clip" if has_clip else "device"
            if state == "clip":
                show("Detail/DeviceChain")
                return "device"
            if state == "device":
                show("Detail/Clip")
                return "clip"
            target = "Detail/Clip" if has_clip else "Detail/DeviceChain"
            show(target)
            return "clip" if has_clip else "device"
        except Exception:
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
