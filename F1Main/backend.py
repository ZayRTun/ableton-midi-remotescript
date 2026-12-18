"""Live backend seam and its LOM-backed implementation."""

from enum import Enum
from typing import Protocol


class TrackMode(Enum):
    NONE = "none"
    DRUM = "drum"
    MELODIC = "melodic"


class LiveBackend(Protocol):
    def selected_track_mode(self) -> TrackMode: ...

    def drum_pad_notes(self) -> tuple[int, ...]: ...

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

    def drum_pad_notes(self) -> tuple[int, ...]:
        device = self._selected_drum_rack_device()
        if device is None:
            return ()
        pads = getattr(device, "drum_pads", None)
        if not pads:
            pads = getattr(device, "visible_drum_pads", ()) or ()
        notes = {
            int(getattr(pad, "note"))
            for pad in pads
            if getattr(pad, "note", None) is not None and _drum_pad_is_populated(pad)
        }
        return tuple(sorted(notes))

    def song_root_note(self) -> int:
        return int(getattr(self._song, "root_note", 0))
