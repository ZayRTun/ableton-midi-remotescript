"""JSON persistence for per-Live-Set sequencer state.

The store maps each Live Set to its own sequencer state: working root and
scale, picker layer, active chord set, per-family chord formula indices,
inversion, Rootless/Octave Spread toggles and melodic window position.
The Set identity comes from the controller (same ``song_set_key()`` as
``device_targets.json``: Set file path, else Set name, else one shared
bucket for unsaved Sets). Files use the versioned
``{"version": 1, "sets": {...}}`` envelope. Loads start clean on missing,
corrupt or unknown-version data; saves preserve other Sets and return
``False`` on any failure instead of raising into the control-surface loop
(same policy as the Settings store, ADR 0002).
"""

from __future__ import absolute_import, print_function, unicode_literals

import json
import os

from .safety import safe_call

SEQUENCER_STATE_FILENAME = "sequencer_state.json"
DEFAULT_SEQUENCER_STATE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), SEQUENCER_STATE_FILENAME
)

STORE_VERSION = 1


def default_sequencer_state_path():
    """Return the JSON sequencer-state path next to the script package."""
    return DEFAULT_SEQUENCER_STATE_PATH


class SequencerStateStore:
    """Best-effort JSON file for per-Set sequencer state.

    ``path=None`` uses the default file next to the script; tests pass
    their own path. The controller only persists when a store is handed to
    it (the shell does; direct test construction does not).
    """

    __module__ = __name__

    def __init__(self, path=None):
        self._path = (
            default_sequencer_state_path() if path is None else path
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
        """Return one Set's state dict, or None when absent/unreadable."""
        data = self.load()
        if data is None:
            return None
        if data.get("version") != STORE_VERSION:
            return None
        sets = data.get("sets")
        if not isinstance(sets, dict):
            return None
        state = sets.get(set_key)
        return state if isinstance(state, dict) else None

    def save_set(self, set_key, state):
        """Write one Set's state, keeping other Sets' entries."""

        def write_file():
            sets = {}
            data = self.load()
            if (
                isinstance(data, dict)
                and data.get("version") == STORE_VERSION
                and isinstance(data.get("sets"), dict)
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
