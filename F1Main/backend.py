"""Live backend seam and its LOM-backed implementation."""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

DRUM_PAD_FIRST_NOTE = 36
DRUM_PAD_COUNT = 16


class TrackMode(Enum):
    NONE = "none"
    DRUM = "drum"
    MELODIC = "melodic"


@dataclass(frozen=True)
class DrumPadSlot:
    """One of the 16 visible Drum Rack pads in Live's 4x4 order."""

    index: int
    note: int
    populated: bool


class LiveBackend(Protocol):
    def selected_track_mode(self) -> TrackMode: ...

    def drum_pads(self) -> tuple[DrumPadSlot, ...]: ...

    def drum_pad_notes(self) -> tuple[int, ...]: ...

    def drum_notes_with_steps(self) -> frozenset[int]: ...

    def song_root_note(self) -> int: ...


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


def _note_pitch(note):
    if isinstance(note, dict):
        return note.get("pitch")
    return getattr(note, "pitch", None)


class LomLiveBackend:
    """Reads the subset of the Live Object Model the controller needs."""

    def __init__(self, song):
        self._song = song

    def _selected_track(self):
        view = getattr(self._song, "view", None)
        return getattr(view, "selected_track", None) if view is not None else None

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
        for device in getattr(track, "devices", ()) or ():
            if _is_drum_rack_device(device):
                return device
        return None

    def drum_pads(self) -> tuple[DrumPadSlot, ...]:
        device = self._selected_drum_rack_device()
        if device is None:
            return ()
        pads_by_note = {}
        for attribute in ("drum_pads", "visible_drum_pads"):
            for pad in getattr(device, attribute, None) or ():
                note = getattr(pad, "note", None)
                if note is not None:
                    pads_by_note[int(note)] = pad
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

    def drum_pad_notes(self) -> tuple[int, ...]:
        return tuple(slot.note for slot in self.drum_pads() if slot.populated)

    def _selected_clip(self):
        view = getattr(self._song, "view", None)
        slot = getattr(view, "highlighted_clip_slot", None) if view is not None else None
        if slot is None or not getattr(slot, "has_clip", False):
            return None
        return getattr(slot, "clip", None)

    def drum_notes_with_steps(self) -> frozenset[int]:
        clip = self._selected_clip()
        if clip is None:
            return frozenset()
        get_notes = getattr(clip, "get_notes_extended", None)
        if get_notes is None:
            return frozenset()
        length = float(getattr(clip, "length", 4.0) or 4.0)
        try:
            notes = get_notes(
                from_time=0.0, from_pitch=0, time_span=length, pitch_span=128
            )
        except Exception:
            return frozenset()
        pitches = set()
        for note in notes or ():
            pitch = _note_pitch(note)
            if pitch is not None:
                pitches.add(int(pitch))
        return frozenset(pitches)

    def song_root_note(self) -> int:
        return int(getattr(self._song, "root_note", 0))
