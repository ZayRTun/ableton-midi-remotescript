"""JSON persistence for the SHIFT overlay device targets.

The store maps each Live Set to its own device target state: the four
target slots (each with its parameter bank), the shared active target
index and the per-layer device-control memory, all as plain names
(track + device) so a Live restart can re-resolve them against the
rebuilt Song. The Set identity comes from the controller (Set file
path, else Set name, else one shared bucket for unsaved Sets). Version
1 files held one global state; the Set that first loads one inherits
it and the next save rewrites the file per-Set. Loads fall back to
empty state on missing or corrupt files; saves return ``False`` on any
failure instead of raising into the control-surface loop (same policy
as the Settings store, ADR 0002).
"""

from __future__ import absolute_import, print_function, unicode_literals

import json
import os

from .safety import safe_call

TARGETS_FILENAME = "device_targets.json"
DEFAULT_TARGETS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), TARGETS_FILENAME
)

STORE_VERSION = 2
TARGET_COUNT = 4


def default_targets_path():
    """Return the JSON device-target path next to the script package."""
    return DEFAULT_TARGETS_PATH


class DeviceTargetStore:
    """Best-effort JSON file for device target slots and layer memory.

    ``path=None`` uses the default file next to the script; tests pass
    their own path. The controller only persists when a store is handed
    to it (the shell does; direct test construction does not).
    """

    __module__ = __name__

    def __init__(self, path=None):
        self._path = (
            default_targets_path() if path is None else path
        )

    @property
    def path(self):
        return self._path

    def load(self):
        """Return the raw persisted file dict, or None when unreadable."""

        def read_file():
            with open(self._path, encoding="utf-8") as handle:
                return json.load(handle)

        data = safe_call(read_file, default=None)
        return data if isinstance(data, dict) else None

    def load_set(self, set_key):
        """Return one Set's state dict, or None when absent/unreadable.

        Version 1 files held one global state; the Set that first
        loads one inherits it.
        """
        data = self.load()
        if data is None:
            return None
        if data.get("version") == 1:
            return data
        sets = data.get("sets")
        if not isinstance(sets, dict):
            return None
        state = sets.get(set_key)
        return state if isinstance(state, dict) else None

    def save_set(self, set_key, state):
        """Write one Set's state, keeping the other Sets' entries.

        A version 1 file is replaced wholesale by the per-Set envelope;
        its content was already inherited by the loading Set.
        """

        def write_file():
            sets = {}
            data = self.load()
            if isinstance(data, dict) and isinstance(
                data.get("sets"), dict
            ):
                sets = dict(data["sets"])
            sets[set_key] = state
            with open(self._path, "w", encoding="utf-8") as handle:
                json.dump(
                    {"version": STORE_VERSION, "sets": sets},
                    handle,
                    indent=2,
                    sort_keys=True,
                )
                handle.write("\n")
            return True

        return bool(safe_call(write_file, default=False))
