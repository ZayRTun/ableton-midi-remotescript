"""Generic Settings Menu entries and JSON persistence for F1HidMain.

Settings Menu entries are data: each :class:`SettingEntry` declares its
storage key, two-character display code, inclusive range, neutral/default
value, step and value formatter. The menu, encoder gestures and JSON store
are generic over the entry list, so a future setting is a new entry rather
than a new mechanism.

Display convention (two 7-segment digits): browsing alternates the entry's
two-character code with its formatted value on idle refresh ticks; editing
shows the live value. Non-negative values use the normal zero-padded number
display; negative values show a minus sign on the left digit and the
magnitude's ones digit on the right. Within the TILT range -12..+12,
-1..-9 show as ``-1``..``-9`` and -10..-12 show as ``-0.``..``-2.`` (right
dot marks the two-digit magnitude, keeping -2 and -12 distinct).
"""

from __future__ import absolute_import, print_function, unicode_literals

import json
import os
from dataclasses import dataclass

from .safety import safe_call

SETTINGS_FILENAME = "settings.json"
DEFAULT_SETTINGS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), SETTINGS_FILENAME
)

VELOCITY_KEY = "VEL"
STRUM_KEY = "STRM"
TILT_KEY = "TILT"


def default_settings_path():
    """Return the JSON settings path next to the script package."""
    return DEFAULT_SETTINGS_PATH


def _signed_display(value):
    """Formatter for signed values; display.py renders the minus sign."""
    return int(value)


@dataclass(frozen=True)
class SettingEntry:
    """Declarative data for one Settings Menu entry."""

    key: str
    code: str
    minimum: int
    maximum: int
    default: int
    step: int = 1
    formatter: object = None
    unit: str = ""

    def __post_init__(self):
        if not isinstance(self.code, str) or len(self.code) != 2:
            raise ValueError(
                "setting %r code must be two characters" % (self.key,)
            )
        if self.minimum > self.maximum:
            raise ValueError(
                "setting %r minimum exceeds maximum" % (self.key,)
            )
        if not self.minimum <= self.default <= self.maximum:
            raise ValueError(
                "setting %r default outside range" % (self.key,)
            )
        if self.step <= 0:
            raise ValueError("setting %r step must be positive" % (self.key,))

    def clamp(self, value):
        """Return ``value`` clamped to the entry range, or default if bad."""
        if isinstance(value, bool):
            return self.default
        try:
            number = int(value)
        except (TypeError, ValueError):
            return self.default
        if number < self.minimum:
            return self.minimum
        if number > self.maximum:
            return self.maximum
        return number

    def display_value(self, value):
        """Return the display-ready value (int; signed ints show a minus)."""
        number = self.clamp(value)
        if self.formatter is not None:
            return self.formatter(number)
        return number

    def status_text(self, value):
        """Human-readable ``KEY value unit`` status fragment."""
        return "%s %d%s" % (self.key, self.clamp(value), self.unit)


SETTINGS_ENTRIES = (
    SettingEntry(
        VELOCITY_KEY, "VE", minimum=0, maximum=15, default=8, unit="%"
    ),
    SettingEntry(
        STRUM_KEY, "Sr", minimum=0, maximum=25, default=12, unit=" ms"
    ),
    SettingEntry(
        TILT_KEY,
        "tL",
        minimum=-12,
        maximum=12,
        default=6,
        formatter=_signed_display,
    ),
)


class SettingsStore:
    """In-memory settings values with optional JSON file persistence.

    ``path=None`` creates a memory-only store (used by direct controller
    construction in tests); the shell passes the default path next to the
    script and calls :meth:`load` at startup. Loads fall back to defaults on
    missing/corrupt files; saves return ``False`` on any failure instead of
    raising into the control-surface loop.
    """

    __module__ = __name__

    def __init__(self, path=DEFAULT_SETTINGS_PATH, entries=SETTINGS_ENTRIES):
        self._path = path
        self._entries = tuple(entries)
        self._by_key = {}
        for entry in self._entries:
            if entry.key in self._by_key:
                raise ValueError("duplicate setting %r" % (entry.key,))
            self._by_key[entry.key] = entry
        self._values = self._default_values()

    @property
    def path(self):
        return self._path

    @property
    def entries(self):
        return self._entries

    def _default_values(self):
        return {
            entry.key: entry.default for entry in self._entries
        }

    def entry(self, key):
        return self._by_key[key]

    def value(self, key):
        return self._values[self._by_key[key].key]

    def values(self):
        return dict(self._values)

    def set(self, key, value):
        """Clamp and store one setting; return whether the value changed."""
        entry = self._by_key[key]
        normalized = entry.clamp(value)
        changed = normalized != self._values[entry.key]
        self._values[entry.key] = normalized
        return changed

    @property
    def velocity_variation(self):
        return self.value(VELOCITY_KEY)

    @property
    def strum_ms(self):
        return self.value(STRUM_KEY)

    @property
    def voicing_tilt(self):
        return self.value(TILT_KEY)

    def load(self):
        """Load values from the JSON path; missing/corrupt data falls back."""
        self._values = self._default_values()
        if self._path is None:
            return self

        def read_file():
            with open(self._path, "r", encoding="utf-8") as handle:
                return json.load(handle)

        data = safe_call(read_file, default=None)
        if isinstance(data, dict):
            for entry in self._entries:
                if entry.key in data:
                    self._values[entry.key] = entry.clamp(data[entry.key])
        return self

    def save(self):
        """Write all values as JSON; return ``False`` on any failure."""
        if self._path is None:
            return True
        payload = dict(self._values)

        def write_file():
            with open(self._path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.write("\n")
            return True

        return bool(safe_call(write_file, default=False))
