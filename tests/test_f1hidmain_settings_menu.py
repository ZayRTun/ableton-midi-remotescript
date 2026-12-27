"""Settings Menu event-seam tests for F1HidMain (ticket 36).

Covers hold-BROWSE open in Keys and Steps, quick-tap preservation, the
two-character entry codes and alternating code/value display, encoder push
edit/confirm, value clamping, negative TILT display with a minus sign,
BROWSE-tap exit from browse and edit, persistence through the injected
temporary-file store, save-failure error reporting, and generic entry-list
extension.
"""

import json
import os
import tempfile
import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import (
    ERROR_CODE_OTHER,
    INPUT_STALE_TIMEOUT_SECONDS,
    STALE_INPUT_MESSAGE,
    HidController,
)
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    PadPress,
    PadRelease,
)
from F1HidMain.feedback import PadColour
from F1HidMain.settings import SETTINGS_ENTRIES, SettingEntry, SettingsStore
from F1HidMain.settings_menu import (
    SETTINGS_HOLD_SECONDS,
    SETTINGS_SAVE_FAILED_MESSAGE,
)
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import (
    FakeDevice,
    FakeDeviceParameter,
    FakeSong,
    FakeTrack,
)
from tests.fakes.surface import FakeNoteBridge


def make_song():
    params = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(8)
    ]
    device = FakeDevice(name="Drift", parameters=params)
    track = FakeTrack(
        name="Synth", devices=[device], clip_slots_count=1
    )
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=0,
        scale_name="Major",
        scale_intervals=(0, 2, 4, 5, 7, 9, 11),
        scale_catalog=[
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Minor", [0, 2, 3, 5, 7, 8, 10]),
        ],
    )
    song.select_track(track)
    return song, track, device, params


class SettingsMenuTestCase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.path = os.path.join(self.tempdir.name, "settings.json")

    def make_controller(self, settings=None, clock=None, song=None):
        if song is None:
            song = make_song()[0]
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock()
        if settings is None:
            settings = SettingsStore(path=self.path).load()
        self.settings = settings
        self.controller = HidController(
            backend=LomLiveBackend(song),
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
            settings=settings,
        )
        self.bridge = FakeNoteBridge()
        self.controller.set_bridge(self.bridge)
        return self.controller

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def pad_tap(self, index):
        self.controller.handle(PadPress(index=index))
        self.controller.handle(PadRelease(index=index))

    def encoder(self, delta):
        self.controller.handle(EncoderDelta(delta=delta))

    def tick(self, seconds=0.0):
        if seconds:
            self.clock.advance(seconds)
        self.controller.tick()

    def enter_sequencer(self, clear=False):
        self.press("SHIFT")
        self.controller.handle(PadPress(index=3))
        self.controller.handle(PadRelease(index=3))
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "SEQUENCER")
        if clear:
            self.surface.statuses.clear()
            self.surface.displays.clear()

    def enter_steps(self):
        self.enter_sequencer()
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("S", "t"))

    def hold_browse(self):
        self.press("BROWSE")
        self.clock.advance(SETTINGS_HOLD_SECONDS + 0.01)
        self.controller.tick()
        self.release("BROWSE")

    def open_menu(self):
        self.hold_browse()
        self.assertEqual(self.display_pair(), ("V", "E"))

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def display_tuple(self):
        display = self.surface.last_display()
        return None if display is None else display[:4]

    def display_pair(self):
        display = self.surface.last_display()
        return None if display is None else display[:2]

    def stored_json(self):
        with open(self.path, "r", encoding="utf-8") as handle:
            return json.load(handle)


class BrowseHoldTests(SettingsMenuTestCase):
    def test_hold_browse_in_keys_opens_menu_and_keeps_mode(self):
        self.make_controller()
        self.enter_sequencer()
        self.assertEqual(self.display_pair(), ("K", "E"))

        self.press("BROWSE")
        self.tick(0.4)
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.tick(0.11)
        self.assertEqual(self.display_pair(), ("V", "E"))
        self.assertIn("Settings", self.last_status())
        self.release("BROWSE")

        # Releasing the hold leaves the menu open; a fresh BROWSE tap exits
        # back to Keys rather than toggling to Steps.
        self.assertEqual(self.display_pair(), ("V", "E"))
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertEqual(self.last_status(), "F1: Keys view")

    def test_hold_browse_in_steps_opens_menu(self):
        self.make_controller()
        self.enter_steps()
        self.open_menu()
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("S", "t"))

    def test_hold_detected_on_release_when_no_tick_ran(self):
        self.make_controller()
        self.enter_sequencer()
        self.press("BROWSE")
        self.clock.advance(SETTINGS_HOLD_SECONDS + 0.05)
        self.release("BROWSE")
        self.assertEqual(self.display_pair(), ("V", "E"))
        self.assertIn("Settings", self.last_status())
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("K", "E"))

    def test_quick_browse_tap_still_toggles_keys_and_steps(self):
        self.make_controller()
        self.enter_sequencer()
        self.press("BROWSE")
        self.tick(0.2)
        self.release("BROWSE")
        self.assertEqual(self.display_pair(), ("S", "t"))
        self.assertNotIn("Settings", self.last_status())

        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertIn("Keys view", self.last_status())

    def test_pads_are_ignored_while_menu_is_open(self):
        self.make_controller()
        self.enter_sequencer()
        self.open_menu()
        self.bridge.events.clear()
        self.pad_tap(12)
        self.assertEqual(self.bridge.events, [])
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.OFF
        )

    def test_menu_stays_open_past_stale_input_watchdog(self):
        self.make_controller()
        self.enter_sequencer()
        self.open_menu()

        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 1.0)
        self.controller.tick()

        self.assertNotIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertNotIn(STALE_INPUT_MESSAGE, self.logs)
        self.assertIsNone(self.controller._display.error_code)
        # The menu is still open: BROWSE tap exits to Keys instead of
        # toggling to Steps.
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertEqual(self.last_status(), "F1: Keys view")

    def test_browse_press_during_shift_overlay_does_not_toggle_on_late_release(self):
        self.make_controller()
        self.enter_sequencer()

        self.press("SHIFT")
        self.press("BROWSE")
        self.release("SHIFT")
        self.release("BROWSE")

        self.assertNotEqual(self.display_pair(), ("S", "t"))
        self.assertNotIn("F1: Steps view", self.surface.statuses)
        # Still in Keys mode: a fresh BROWSE tap toggles to Steps.
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("S", "t"))

    def test_shift_overlay_closes_menu(self):
        self.make_controller()
        self.enter_sequencer()
        self.open_menu()

        self.press("SHIFT")
        self.release("SHIFT")
        # The menu was closed by SHIFT; BROWSE now toggles Keys -> Steps
        # rather than closing a still-open menu.
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("S", "t"))
        self.assertEqual(self.last_status(), "F1: Steps view")


class MenuNavigationDisplayTests(SettingsMenuTestCase):
    def test_encoder_scrolls_three_two_character_codes_with_wrap(self):
        self.make_controller()
        self.enter_sequencer()
        self.open_menu()
        self.assertEqual(self.display_pair(), ("V", "E"))

        self.encoder(1)
        self.assertEqual(self.display_pair(), ("S", "r"))
        self.assertIn("STRM", self.last_status())
        self.encoder(1)
        self.assertEqual(self.display_pair(), ("t", "L"))
        self.assertIn("TILT", self.last_status())
        self.encoder(1)
        self.assertEqual(self.display_pair(), ("V", "E"))
        self.encoder(-1)
        self.assertEqual(self.display_pair(), ("t", "L"))
        self.encoder(-1)
        self.assertEqual(self.display_pair(), ("S", "r"))

    def test_idle_display_alternates_code_and_value_on_refresh_ticks(self):
        self.make_controller()
        self.enter_sequencer()
        self.open_menu()
        # Menu opened at t=0.51; the code transient lasts two seconds.
        self.assertEqual(self.display_pair(), ("V", "E"))
        self.tick(1.9)
        self.assertEqual(self.display_pair(), ("V", "E"))
        self.tick(0.2)
        self.assertEqual(self.display_pair(), ("0", "8"))
        self.tick(1.0)
        self.assertEqual(self.display_pair(), ("V", "E"))
        self.tick(1.0)
        self.assertEqual(self.display_pair(), ("0", "8"))

    def test_scroll_resets_the_code_transient_for_new_entry(self):
        self.make_controller()
        self.enter_sequencer()
        self.open_menu()
        self.encoder(1)
        self.assertEqual(self.display_pair(), ("S", "r"))
        self.tick(1.9)
        self.assertEqual(self.display_pair(), ("S", "r"))
        self.tick(0.2)
        self.assertEqual(self.display_pair(), ("1", "2"))


class MenuEditTests(SettingsMenuTestCase):
    def test_push_enters_edit_turn_clamps_and_push_confirms_saves(self):
        self.make_controller()
        self.enter_sequencer()
        self.open_menu()

        self.tap("ENCODER_PUSH")
        self.assertEqual(self.display_pair(), ("0", "8"))
        self.assertEqual(self.last_status(), "F1: Edit VEL — 8%")
        self.encoder(1)
        self.assertEqual(self.display_pair(), ("0", "9"))
        self.assertEqual(self.last_status(), "F1: Edit VEL — 9%")
        self.encoder(-20)
        self.assertEqual(self.display_pair(), ("0", "0"))
        self.encoder(100)
        self.assertEqual(self.display_pair(), ("1", "5"))

        self.tap("ENCODER_PUSH")
        self.assertEqual(self.display_pair(), ("V", "E"))
        self.assertEqual(self.last_status(), "F1: Settings — VEL 15%")
        self.assertEqual(self.settings.value("VEL"), 15)
        self.assertEqual(self.settings.velocity_variation, 15)
        self.assertTrue(os.path.exists(self.path))
        self.assertEqual(
            self.stored_json(), {"VEL": 15, "STRM": 12, "TILT": 6}
        )

    def test_tilt_negative_values_show_minus_and_clamp_at_range(self):
        self.make_controller()
        self.enter_sequencer()
        self.open_menu()
        self.encoder(2)
        self.assertEqual(self.display_pair(), ("t", "L"))
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.display_pair(), ("0", "6"))

        self.encoder(-12)
        self.assertEqual(self.display_pair(), ("-", "6"))
        self.assertEqual(self.last_status(), "F1: Edit TILT — -6")
        self.encoder(3)
        self.assertEqual(self.display_pair(), ("-", "3"))
        self.encoder(-7)
        self.assertEqual(
            self.display_tuple(), ("-", "0", False, True)
        )
        self.encoder(-1)
        self.assertEqual(
            self.display_tuple(), ("-", "1", False, True)
        )
        self.encoder(-1)
        self.assertEqual(
            self.display_tuple(), ("-", "2", False, True)
        )
        self.encoder(-10)
        self.assertEqual(
            self.display_tuple(), ("-", "2", False, True)
        )

        self.tap("ENCODER_PUSH")
        self.assertEqual(self.display_pair(), ("t", "L"))
        self.assertEqual(self.settings.voicing_tilt, -12)
        self.assertEqual(self.stored_json()["TILT"], -12)

        # Positive range also clamps and returns to the signed two-digit form.
        self.tap("ENCODER_PUSH")
        self.encoder(100)
        self.assertEqual(self.display_pair(), ("1", "2"))
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.settings.voicing_tilt, 12)
        self.assertEqual(self.stored_json()["TILT"], 12)

    def test_browse_tap_exits_menu_from_edit_and_discards_pending_value(self):
        self.make_controller()
        self.enter_sequencer()
        self.open_menu()
        self.tap("ENCODER_PUSH")
        self.encoder(2)
        self.assertEqual(self.display_pair(), ("1", "0"))

        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertEqual(self.last_status(), "F1: Keys view")
        self.assertEqual(self.settings.value("VEL"), 8)
        self.assertFalse(os.path.exists(self.path))

    def test_browse_tap_exits_steps_menu_from_edit(self):
        self.make_controller()
        self.enter_steps()
        self.open_menu()
        self.tap("ENCODER_PUSH")
        self.encoder(1)
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("S", "t"))
        self.assertEqual(self.last_status(), "F1: Steps view")
        self.assertEqual(self.settings.value("VEL"), 8)


class SettingsPersistenceAndErrorTests(SettingsMenuTestCase):
    def test_loaded_settings_are_exposed_and_used_by_menu(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"VEL": 3, "STRM": 0, "TILT": -6}, handle)
        store = SettingsStore(path=self.path).load()
        self.make_controller(settings=store)
        self.enter_sequencer()

        self.assertIs(self.controller.settings, store)
        self.assertEqual(self.controller.settings.velocity_variation, 3)
        self.assertEqual(self.controller.settings.strum_ms, 0)
        self.assertEqual(self.controller.settings.voicing_tilt, -6)

        self.open_menu()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.tap("BROWSE")
        # Exit happened during edit; reopen and confirm without change.
        self.open_menu()
        self.encoder(2)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.display_pair(), ("-", "6"))

    def test_confirm_save_failure_reports_error_without_raising(self):
        bad_path = os.path.join(
            self.tempdir.name, "missing-dir", "settings.json"
        )
        store = SettingsStore(path=bad_path)
        self.make_controller(settings=store)
        self.enter_sequencer()
        self.open_menu()
        self.tap("ENCODER_PUSH")
        self.encoder(1)
        self.tap("ENCODER_PUSH")

        self.assertEqual(self.last_status(), SETTINGS_SAVE_FAILED_MESSAGE)
        self.assertIn(SETTINGS_SAVE_FAILED_MESSAGE, self.logs)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_OTHER
        )
        # In-memory value is committed even when disk persistence fails.
        self.assertEqual(self.settings.value("VEL"), 9)
        self.tick(2.1)
        self.assertEqual(self.display_pair(), ("9", "9"))
        # Controller remains responsive after the failed save.
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("K", "E"))

    def test_generic_entry_list_extension_works_in_the_menu(self):
        custom = SettingEntry(
            "CUST", "CU", minimum=0, maximum=5, default=2, step=1
        )
        store = SettingsStore(
            path=self.path, entries=SETTINGS_ENTRIES + (custom,)
        ).load()
        self.make_controller(settings=store)
        self.enter_sequencer()
        self.open_menu()

        self.encoder(1)
        self.encoder(1)
        self.encoder(1)
        self.assertEqual(self.display_pair(), ("C", "U"))
        self.assertEqual(self.last_status(), "F1: Settings — CUST 2")
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.encoder(2)
        self.assertEqual(self.display_pair(), ("0", "4"))
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.display_pair(), ("C", "U"))
        self.assertEqual(store.value("CUST"), 4)
        self.assertEqual(self.stored_json()["CUST"], 4)


if __name__ == "__main__":
    unittest.main()
