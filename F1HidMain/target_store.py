"""JSON persistence for the SHIFT overlay device targets.

The store saves the four target slots, the shared active target index and
the per-layer device-control memory as plain names (track + device), so a
Live restart can re-resolve them against the rebuilt Song. Loads fall
back to empty state on missing or corrupt files; saves return ``False``
on any failure instead of raising into the control-surface loop (same
policy as the Settings store, ADR 0002).
"""

from __future__ import absolute_import, print_function, unicode_literals

import json
import os

from .safety import safe_call

TARGETS_FILENAME = "device_targets.json"
DEFAULT_TARGETS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), TARGETS_FILENAME
)

STORE_VERSION = 1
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
        """Return the persisted state dict, or None when unreadable."""

        def read_file():
            with open(self._path, encoding="utf-8") as handle:
                return json.load(handle)

        data = safe_call(read_file, default=None)
        if not isinstance(data, dict):
            return None
        if data.get("version") != STORE_VERSION:
            return None
        return data

    def save(self, state):
        """Write ``state`` as JSON; return ``False`` on any failure."""

        def write_file():
            with open(self._path, "w", encoding="utf-8") as handle:
                json.dump(state, handle, indent=2, sort_keys=True)
                handle.write("\n")
            return True

        return bool(safe_call(write_file, default=False))
