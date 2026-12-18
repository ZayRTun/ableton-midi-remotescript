"""Live backend seam and its LOM-backed implementation."""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol, Sequence

DRUM_PAD_FIRST_NOTE = 36
DRUM_PAD_COUNT = 16
STEP_BEATS = 0.25
STEPS_PER_BAR = 16
BAR_BEATS = STEP_BEATS * STEPS_PER_BAR


class TrackMode(Enum):
    NONE = "none"
    DRUM = "drum"
    MELODIC = "melodic"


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


class LiveBackend(Protocol):
    def selected_track(self): ...

    def selected_track_mode(self) -> TrackMode: ...

    def drum_pads(self) -> tuple[DrumPadSlot, ...]: ...

    def drum_pad_device(self, pad_index: int): ...

    def drum_pad_notes(self) -> tuple[int, ...]: ...

    def drum_notes_with_steps(self) -> frozenset[int]: ...

    def clip_pitches(self) -> frozenset[int]: ...

    def selected_device(self): ...

    def device_parameters(self, device) -> tuple[DeviceParameter, ...]: ...

    def set_device_parameter(self, device, index: int, value: float) -> bool: ...

    def song_root_note(self) -> int: ...

    def song_scale_name(self) -> str: ...

    def song_scale_intervals(self) -> tuple[int, ...]: ...

    def selected_clip_state(self) -> SelectedClipState: ...

    def read_clip_notes(
        self, from_time: float, time_span: float
    ) -> tuple[ClipNote, ...]: ...

    def create_clip(self, beats: float) -> bool: ...

    def add_clip_notes(self, notes: Sequence[ClipNote]) -> bool: ...

    def remove_clip_notes(
        self, pitch: int, start_time: float, tolerance: float
    ) -> bool: ...

    def update_clip_notes(
        self, updates: Sequence[ClipNoteUpdate], tolerance: float
    ) -> bool: ...


def _is_drum_rack_device(device) -> bool:
    return bool(
        getattr(device, "can_have_drum_pads", False)
        or getattr(device, "has_drum_pads", False)
    )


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


def _modified_raw_note(raw, update: ClipNoteUpdate) -> dict:
    pitch, start_time, duration, velocity = _note_target_values(raw, update)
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
        "release_velocity": float(_note_attribute(raw, "release_velocity", 64.0)),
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

    def _selected_track(self):
        view = getattr(self._song, "view", None)
        return getattr(view, "selected_track", None) if view is not None else None

    def selected_track(self):
        return self._selected_track()

    def selected_track_mode(self) -> TrackMode:
        track = self._selected_track()
        if track is None or not getattr(track, "has_midi_input", False):
            return TrackMode.NONE
        devices = list(getattr(track, "devices", ()) or ())
        if any(_is_drum_rack_device(device) for device in devices):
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
        for device in devices:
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

    def drum_pad_device(self, pad_index: int):
        """First device in the first chain of the drum pad at ``pad_index``."""
        try:
            pad_index = int(pad_index)
        except (TypeError, ValueError):
            return None
        if not 0 <= pad_index < DRUM_PAD_COUNT:
            return None
        device = self._selected_drum_rack_device()
        if device is None:
            return None
        pad = _drum_pads_by_note(device).get(DRUM_PAD_FIRST_NOTE + pad_index)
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
            parameters.append(
                DeviceParameter(
                    index=index,
                    name=name,
                    min=minimum,
                    max=maximum,
                    value=value,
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
            target = float(value)
        except (TypeError, ValueError):
            return False
        if target != target or target in (float("inf"), float("-inf")):
            return False
        low = min(minimum, maximum)
        high = max(minimum, maximum)
        target = max(low, min(high, target))
        try:
            raw.value = target
        except Exception:
            return False
        return True

    def drum_pad_notes(self) -> tuple[int, ...]:
        return tuple(slot.note for slot in self.drum_pads() if slot.populated)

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
        if getattr(clip, "is_audio_clip", False):
            return SelectedClipState(ClipKind.AUDIO, length=length)
        if _clip_is_midi(clip):
            notes = self.read_clip_notes(0.0, BAR_BEATS)
            return SelectedClipState(ClipKind.MIDI, length=length, notes=notes)
        return SelectedClipState(ClipKind.UNSUPPORTED, length=length)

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

    def add_clip_notes(self, notes: Sequence[ClipNote]) -> bool:
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return False
        add_new_notes = getattr(clip, "add_new_notes", None)
        if add_new_notes is None:
            return False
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
        if not specs:
            return True
        try:
            add_new_notes({"notes": specs})
        except Exception:
            return False
        return True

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
        return self.add_clip_notes(new_notes)

    def clip_pitches(self) -> frozenset[int]:
        clip = self._selected_clip()
        if clip is None or not _clip_is_midi(clip):
            return frozenset()
        length = _clip_length(clip) or BAR_BEATS
        return frozenset(
            note.pitch for note in self.read_clip_notes(0.0, length)
        )

    def drum_notes_with_steps(self) -> frozenset[int]:
        return self.clip_pitches()

    def selected_device(self):
        track = self._selected_track()
        if track is None:
            return None
        view = getattr(track, "view", None)
        if view is None:
            return None
        try:
            return getattr(view, "selected_device", None)
        except Exception:
            return None

    def song_root_note(self) -> int:
        try:
            return int(getattr(self._song, "root_note", 0))
        except (TypeError, ValueError):
            return 0

    def song_scale_name(self) -> str:
        value = getattr(self._song, "scale_name", "")
        return "" if value is None else str(value)

    def song_scale_intervals(self) -> tuple[int, ...]:
        raw = getattr(self._song, "scale_intervals", ())
        if raw is None:
            return ()
        try:
            return tuple(int(value) for value in raw)
        except (TypeError, ValueError):
            return ()
