"""Generic settings entries and JSON persistence tests for F1HidMain.

Covers the v1 entry data (VEL, STRM, TILT codes/ranges/defaults/steps),
defaults on missing or corrupt files, temporary-file JSON round-trips,
in-memory default behavior, and failed-save reporting without raising.
"""

import json
import os
import tempfile
import unittest

from F1HidMain import settings as settings_module
from F1HidMain.settings import (
    DEFAULT_SETTINGS_PATH,
    SETTINGS_ENTRIES,
    SETTINGS_FILENAME,
    STRUM_KEY,
    TILT_KEY,
    VELOCITY_KEY,
    SettingEntry,
    SettingsStore,
    default_settings_path,
)


class SettingsEntryTests(unittest.TestCase):
    def test_v1_entries_declare_codes_ranges_defaults_and_steps(self):
        self.assertEqual(
            tuple(entry.key for entry in SETTINGS_ENTRIES),
            (VELOCITY_KEY, STRUM_KEY, TILT_KEY),
        )
        by_key = {entry.key: entry for entry in SETTINGS_ENTRIES}

        vel = by_key[VELOCITY_KEY]
        self.assertEqual(vel.code, "VE")
        self.assertEqual((vel.minimum, vel.maximum), (0, 15))
        self.assertEqual(vel.default, 8)
        self.assertEqual(vel.step, 1)

        strum = by_key[STRUM_KEY]
        self.assertEqual(strum.code, "Sr")
        self.assertEqual((strum.minimum, strum.maximum), (0, 25))
        self.assertEqual(strum.default, 12)
        self.assertEqual(strum.step, 1)

        tilt = by_key[TILT_KEY]
        self.assertEqual(tilt.code, "tL")
        self.assertEqual((tilt.minimum, tilt.maximum), (-12, 12))
        self.assertEqual(tilt.default, 6)
        self.assertEqual(tilt.step, 1)

    def test_entry_clamps_and_keeps_display_values(self):
        by_key = {entry.key: entry for entry in SETTINGS_ENTRIES}
        self.assertEqual(by_key[VELOCITY_KEY].clamp(-3), 0)
        self.assertEqual(by_key[VELOCITY_KEY].clamp(99), 15)
        self.assertEqual(by_key[TILT_KEY].clamp(-99), -12)
        self.assertEqual(by_key[TILT_KEY].clamp(99), 12)
        self.assertEqual(by_key[VELOCITY_KEY].display_value(8), 8)
        self.assertEqual(by_key[TILT_KEY].display_value(-6), -6)

    def test_custom_entry_is_data_not_a_new_mechanism(self):
        custom = SettingEntry(
            "CUST", "CU", minimum=0, maximum=5, default=2, step=1
        )
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "settings.json")
            store = SettingsStore(
                path=path, entries=SETTINGS_ENTRIES + (custom,)
            )
            store.load()
            self.assertEqual(store.value("CUST"), 2)
            store.set("CUST", 9)
            self.assertEqual(store.value("CUST"), 5)
            self.assertTrue(store.save())

            reloaded = SettingsStore(
                path=path, entries=SETTINGS_ENTRIES + (custom,)
            ).load()
            self.assertEqual(reloaded.value("CUST"), 5)
            self.assertEqual(reloaded.value("VEL"), 8)


class SettingsStoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.path = os.path.join(self.tempdir.name, "settings.json")

    def test_default_path_is_next_to_settings_module(self):
        self.assertEqual(
            default_settings_path(), DEFAULT_SETTINGS_PATH
        )
        self.assertEqual(
            os.path.dirname(DEFAULT_SETTINGS_PATH),
            os.path.dirname(os.path.abspath(settings_module.__file__)),
        )
        self.assertEqual(
            os.path.basename(DEFAULT_SETTINGS_PATH), SETTINGS_FILENAME
        )

    def test_missing_file_loads_v1_defaults(self):
        store = SettingsStore(path=self.path).load()
        self.assertEqual(
            store.values(), {"VEL": 8, "STRM": 12, "TILT": 6}
        )
        self.assertEqual(store.velocity_variation, 8)
        self.assertEqual(store.strum_ms, 12)
        self.assertEqual(store.voicing_tilt, 6)
        self.assertFalse(os.path.exists(self.path))

    def test_save_and_load_round_trip_against_temporary_file(self):
        store = SettingsStore(path=self.path).load()
        self.assertEqual(store.set("VEL", 15), True)
        self.assertEqual(store.set("STRM", 0), True)
        self.assertEqual(store.set("TILT", -6), True)
        self.assertEqual(store.set("TILT", -6), False)
        self.assertTrue(store.save())
        self.assertTrue(os.path.exists(self.path))
        with open(self.path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(
            payload, {"VEL": 15, "STRM": 0, "TILT": -6}
        )

        reloaded = SettingsStore(path=self.path).load()
        self.assertEqual(
            reloaded.values(), {"VEL": 15, "STRM": 0, "TILT": -6}
        )
        self.assertEqual(reloaded.velocity_variation, 15)
        self.assertEqual(reloaded.strum_ms, 0)
        self.assertEqual(reloaded.voicing_tilt, -6)

    def test_set_clamps_to_entry_range(self):
        store = SettingsStore(path=self.path)
        self.assertEqual(store.set("VEL", 99), True)
        self.assertEqual(store.value("VEL"), 15)
        store.set("STRM", -5)
        self.assertEqual(store.value("STRM"), 0)
        store.set("TILT", -99)
        self.assertEqual(store.value("TILT"), -12)
        store.set("TILT", 99)
        self.assertEqual(store.value("TILT"), 12)

    def test_corrupt_json_loads_defaults_without_raising(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not valid json")
        store = SettingsStore(path=self.path).load()
        self.assertEqual(
            store.values(), {"VEL": 8, "STRM": 12, "TILT": 6}
        )

    def test_non_dict_and_bad_entries_fall_back_or_clamp(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump([1, 2, 3], handle)
        store = SettingsStore(path=self.path).load()
        self.assertEqual(
            store.values(), {"VEL": 8, "STRM": 12, "TILT": 6}
        )

        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"VEL": "bad", "STRM": 999, "TILT": -999}, handle)
        store = SettingsStore(path=self.path).load()
        self.assertEqual(store.value("VEL"), 8)
        self.assertEqual(store.value("STRM"), 25)
        self.assertEqual(store.value("TILT"), -12)

        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"STRM": 0}, handle)
        store = SettingsStore(path=self.path).load()
        self.assertEqual(
            store.values(), {"VEL": 8, "STRM": 0, "TILT": 6}
        )

    def test_memory_only_store_never_touches_disk(self):
        store = SettingsStore(path=None)
        store.load()
        self.assertEqual(
            store.values(), {"VEL": 8, "STRM": 12, "TILT": 6}
        )
        store.set("VEL", 3)
        self.assertTrue(store.save())
        self.assertEqual(store.values()["VEL"], 3)

    def test_failed_save_returns_false_without_raising(self):
        bad_path = os.path.join(self.tempdir.name, "missing", "settings.json")
        store = SettingsStore(path=bad_path)
        store.set("VEL", 4)
        self.assertFalse(store.save())
        self.assertFalse(os.path.exists(bad_path))


if __name__ == "__main__":
    unittest.main()
