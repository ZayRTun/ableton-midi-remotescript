"""Live shell tests for F1HidMain: registration, HID transport and the
end-to-end input -> semantic event -> feedback path."""

import unittest

from F1HidMain import control_map
from F1HidMain.helper_client import F1HidSurface
from tests.fakes.framework import (
    FakeCInstance,
    install_fake_framework,
    reset_fake_framework,
)
from tests.fakes.f1hid import FakeHidHelper
from tests.fakes.live import (
    FakeClip,
    FakeScene,
    FakeSong,
    FakeTrack,
)

install_fake_framework()


class FakeSpawnedHelper(FakeHidHelper):
    def __init__(self, helper_path, *args, **kwargs):
        super().__init__(helper_path, *args, **kwargs)
        FakeSpawnedHelper.instances.append(self)


def find_control(surface, cc):
    for control in surface.controls:
        if control.message_identifier() == cc:
            return control
    raise AssertionError("No registered control for CC %d" % cc)


class F1HidMainShellTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        import F1Bridge
        import F1HidMain
        from F1Bridge import bridge as bridge_module
        from F1HidMain import main as main_module

        self.bridge_module = bridge_module
        self.main_module = main_module
        self._original_bridge_helper = bridge_module.HelperMidiOutput
        self._original_hid_helper = main_module.F1HidHelper
        bridge_module.HelperMidiOutput = None
        FakeSpawnedHelper.instances = []
        main_module.F1HidHelper = FakeSpawnedHelper
        self.addCleanup(
            setattr,
            bridge_module,
            "HelperMidiOutput",
            self._original_bridge_helper,
        )
        self.addCleanup(
            setattr,
            main_module,
            "F1HidHelper",
            self._original_hid_helper,
        )

        self.create_main = F1HidMain.create_instance
        self.create_bridge = F1Bridge.create_instance
        self.song = FakeSong()
        self.c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)

    def test_create_instance_returns_control_surface(self):
        main = self.create_main(self.c_instance)
        self.assertIsNotNone(main)
        self.assertIsNotNone(main.controls)
        main.disconnect()

    def test_registers_every_input_cc_on_channel_12(self):
        main = self.create_main(self.c_instance)
        identifiers = [
            control.message_identifier() for control in main.controls
        ]
        channels = [control.message_channel() for control in main.controls]
        self.assertEqual(set(identifiers), set(control_map.REGISTERED_CCS))
        self.assertEqual(
            len(identifiers), len(control_map.REGISTERED_CCS)
        )
        self.assertEqual(set(channels), {12})
        main.disconnect()

    def test_starts_helper_and_logs_hid_transport(self):
        main = self.create_main(self.c_instance)
        self.assertIsInstance(main._output, F1HidSurface)
        self.assertEqual(len(FakeSpawnedHelper.instances), 1)
        helper = FakeSpawnedHelper.instances[0]
        self.assertEqual(helper.starts, 1)
        self.assertIn(
            "F1HidMain: transport=hid destination='IAC Driver Bus 1'",
            self.c_instance.logs,
        )
        main.disconnect()
        self.assertEqual(helper.closed, 1)

    def test_sync_press_is_end_to_end_input_event_feedback(self):
        main = self.create_main(self.c_instance)
        helper = FakeSpawnedHelper.instances[0]
        helper.lines.clear()
        self.assertFalse(self.song.is_playing)

        sync = find_control(main, control_map.SYNC_CC)
        sync.receive_value(127)
        self.assertTrue(self.song.is_playing)
        self.assertIn("btn sync 127", helper.lines)

        sync.receive_value(0)
        sync.receive_value(127)
        self.assertFalse(self.song.is_playing)
        self.assertIn("btn sync 0", helper.lines)
        main.disconnect()

    def test_shift_menu_is_end_to_end_through_pad_feedback(self):
        main = self.create_main(self.c_instance)
        helper = FakeSpawnedHelper.instances[0]
        helper.lines.clear()

        shift = find_control(main, control_map.SHIFT_CC)
        shift.receive_value(127)
        self.assertTrue(
            any(line.startswith("pad 0 ") for line in helper.lines)
        )
        self.assertIn("btn shift 127", helper.lines)
        self.assertTrue(
            any(line.startswith("disp ") for line in helper.lines)
        )

        # Press pad 2 (DEVICE) while SHIFT is held, then release SHIFT.
        pad = find_control(main, control_map.PAD_CCS[2])
        pad.receive_value(127)
        pad.receive_value(0)
        shift.receive_value(0)
        self.assertEqual(main._controller.active_layer, "DEVICE")
        main.disconnect()

    def test_14bit_and_encoder_inputs_are_translated_safely(self):
        main = self.create_main(self.c_instance)
        helper = FakeSpawnedHelper.instances[0]
        helper.lines.clear()

        knob_msb = find_control(main, control_map.KNOB_MSB_CCS[0])
        knob_lsb = find_control(main, control_map.KNOB_LSB_CCS[0])
        encoder = find_control(main, control_map.ENCODER_TURN_CC)
        knob_msb.receive_value(100)
        knob_lsb.receive_value(9)
        encoder.receive_value(5)
        encoder.receive_value(0)
        # Ticket 23: knob/encoder events reach the Session layer handler
        # and are safe on an empty song (informational statuses, no
        # callback failures, no error codes).
        self.assertIn("F1: no sends available", self.c_instance.messages)
        self.assertIn(
            "F1: Session window — no tracks or scenes",
            self.c_instance.messages,
        )
        self.assertFalse(
            any("callback failed" in line for line in self.c_instance.logs)
        )
        main.disconnect()

    def test_helper_start_failure_keeps_script_loaded_with_safe_surface(self):
        class FlakyHelper(FakeSpawnedHelper):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.fail_start = True

            def start(self):
                if self.fail_start:
                    self.starts += 1
                    return False
                return super().start()

        self.main_module.F1HidHelper = FlakyHelper
        main = self.create_main(self.c_instance)
        self.assertIsInstance(main._output, F1HidSurface)
        self.assertTrue(
            any(
                "HID helper unavailable" in message
                for message in self.c_instance.logs
            )
        )
        # A poll attempt is rate limited, then succeeds and resends.
        helper = FlakyHelper.instances[-1]
        helper.fail_start = False
        main._output._restart_interval = 0.0
        main._poll_playback()
        self.assertEqual(helper.starts, 2)
        self.assertTrue(
            any(line.startswith("pad ") for line in helper.lines)
        )
        self.assertTrue(
            any(line.startswith("btn ") for line in helper.lines)
        )
        main.disconnect()

    def test_dead_helper_is_restarted_by_poll_with_full_resend(self):
        main = self.create_main(self.c_instance)
        helper = FakeSpawnedHelper.instances[0]
        helper.lines.clear()
        helper.running = False
        # Trigger the down state, then restart via poll.
        main._output._restart_interval = 0.0
        from F1HidMain.feedback import LedState

        main._output.set_button_led("SYNC", LedState.BRIGHT)
        self.assertEqual(helper.lines, [])
        main._poll_playback()
        self.assertEqual(helper.starts, 2)
        self.assertTrue(
            any(line.startswith("btn sync") for line in helper.lines)
        )
        self.assertIn("resend", helper.lines)
        main.disconnect()

    def test_control_callback_exception_is_logged_and_does_not_escape(self):
        main = self.create_main(self.c_instance)

        def fail_handle(event):
            raise RuntimeError("controller boom")

        original = main._controller.handle
        main._controller.handle = fail_handle
        try:
            sync = find_control(main, control_map.SYNC_CC)
            sync.receive_value(127)  # must not raise into Live
        finally:
            main._controller.handle = original
        self.assertTrue(
            any(
                "F1HidMain: control callback failed" in line
                for line in self.c_instance.logs
            )
        )
        # Recovery: normal input handling still works after the failure.
        sync.receive_value(0)
        sync.receive_value(127)
        self.assertTrue(self.song.is_playing)
        main.disconnect()

    def test_poll_callback_exception_is_logged_and_does_not_escape(self):
        main = self.create_main(self.c_instance)

        def fail_tick():
            raise RuntimeError("poll boom")

        original = main._controller.tick
        main._controller.tick = fail_tick
        try:
            main._poll_playback()  # must not raise
        finally:
            main._controller.tick = original
        self.assertTrue(
            any(
                "F1HidMain: poll callback failed" in line
                for line in self.c_instance.logs
            )
        )
        main.disconnect()

    def test_transport_listener_refreshes_sync_led(self):
        main = self.create_main(self.c_instance)
        helper = FakeSpawnedHelper.instances[0]
        helper.lines.clear()
        self.song.is_playing = True  # fires the is_playing listener
        self.assertIn("btn sync 127", helper.lines)
        main.disconnect()

    def test_bridge_discovery_attaches_f1bridge(self):
        bridge = self.create_bridge(self.bridge_c_instance)
        main = self.create_main(self.c_instance)
        self.assertTrue(main._controller.bridge_available)
        self.assertIs(main._controller._bridge, bridge)
        main.disconnect()
        bridge.disconnect()

    def test_disconnect_releases_controller_and_closes_helper(self):
        main = self.create_main(self.c_instance)
        helper = FakeSpawnedHelper.instances[0]
        main.disconnect()
        self.assertEqual(helper.closed, 1)
        self.assertIn("quit", helper.lines)
        self.assertFalse(main._controller.shift_menu_open)
        self.assertIsNotNone(main._controller)  # controller stays queryable

    def _make_session_song(self):
        tracks = [
            FakeTrack(name="Track %d" % (index + 1), clip_slots_count=4)
            for index in range(2)
        ]
        tracks[0].clip_slots[0]._clip = FakeClip(
            4.0, name="Verse", color=0xFF3636
        )
        song = FakeSong(
            tracks=tracks,
            scenes=[FakeScene(name="Scene %d" % (index + 1))
                    for index in range(4)],
        )
        song.select_track(tracks[0])
        return song

    def test_session_layer_sets_native_session_highlight(self):
        song = self._make_session_song()
        c_instance = FakeCInstance(song)
        main = self.create_main(c_instance)
        self.assertEqual(c_instance.session_highlights, [(0, 0, 4, 4, False)])
        main.disconnect()
        self.assertEqual(
            c_instance.session_highlights[-1], (-1, -1, -1, -1, False)
        )

    def test_session_pad_launches_clip_end_to_end(self):
        song = self._make_session_song()
        c_instance = FakeCInstance(song)
        main = self.create_main(c_instance)
        slot = song.tracks[0].clip_slots[0]
        pad = find_control(main, control_map.PAD_CCS[0])
        pad.receive_value(127)
        pad.receive_value(0)
        self.assertEqual(len(slot.fire_calls), 1)
        self.assertIs(song.view.highlighted_clip_slot, slot)
        self.assertIn(
            "F1: Launched Track 1 / Scene 1 — Verse", c_instance.messages
        )


if __name__ == "__main__":
    unittest.main()
