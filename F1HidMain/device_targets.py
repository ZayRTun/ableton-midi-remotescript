"""In-memory device target slots for the global SHIFT overlay.

The overlay exposes up to four locked devices (track + device) in its second
pad row. Slots can be assigned, selected, cleared, and queried without any
Live dependency; the controller validates them against the backend.
"""

from dataclasses import dataclass

TARGET_COUNT = 4


@dataclass(frozen=True)
class DeviceTarget:
    """A locked track/device pair with display names captured at lock time."""

    track: object
    device: object
    track_name: str = ""
    device_name: str = ""


class DeviceTargets:
    """Four ordered device-target slots and the active slot index."""

    def __init__(self):
        self._slots = [None] * TARGET_COUNT
        self._active_index = None

    @property
    def slots(self) -> tuple:
        return tuple(self._slots)

    @property
    def active_index(self):
        return self._active_index

    @property
    def active_target(self):
        if self._active_index is None:
            return None
        return self._slots[self._active_index]

    def slot(self, index):
        index = self._valid_index(index)
        if index is None:
            return None
        return self._slots[index]

    def assign(self, index, target) -> bool:
        index = self._valid_index(index)
        if index is None or target is None:
            return False
        self._slots[index] = target
        self._active_index = index
        return True

    def load_slot(self, index, target) -> bool:
        """Fill a slot from persisted state without touching the active
        target selection."""
        index = self._valid_index(index)
        if index is None or target is None:
            return False
        self._slots[index] = target
        return True

    def select(self, index) -> bool:
        index = self._valid_index(index)
        if index is None or self._slots[index] is None:
            return False
        self._active_index = index
        return True

    def clear(self, index) -> bool:
        index = self._valid_index(index)
        if index is None or self._slots[index] is None:
            return False
        self._slots[index] = None
        if self._active_index == index:
            self._active_index = None
        return True

    def deactivate(self) -> bool:
        """Clear the active target selection without removing its slot."""
        if self._active_index is None:
            return False
        self._active_index = None
        return True

    def clear_active(self) -> bool:
        if self._active_index is None:
            return False
        return self.clear(self._active_index)

    @staticmethod
    def _valid_index(index):
        try:
            index = int(index)
        except (TypeError, ValueError):
            return None
        if 0 <= index < TARGET_COUNT:
            return index
        return None
