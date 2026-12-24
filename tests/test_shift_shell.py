import unittest

from F1Main import control_map
from F1Main.shift_page import ShiftControlLayer, ShiftPadLayer
from tests.fakes.framework import (
    FakeCInstance,
    disable_f1bridge_coremidi,
    disable_f1hid_helper,
    install_fake_framework,
    reset_fake_framework,
)
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeDeviceParameter,
    FakeSong,
    FakeTrack,
)

install_fake_framework()


def find_control(surface, cc):
    for control in surface.controls:
        if control.message_identifier() == cc:
            return control
    raise AssertionError("No registered control for CC %d" % cc)


class F1MainShiftShellTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        import F1Bridge
        import F1Main
        from F1Bridge import bridge as bridge_module

        self.bridge_module = bridge_module
        self._original_coremidi = bridge_module.HelperMidiOutput
        bridge_module.HelperMidiOutput = None
        disable_f1hid_helper(self)
        self.addCleanup(
            setattr,
            bridge_module,
            "HelperMidiOutput",
            self._original_coremidi,
        )
        self.create_main = F1Main.create_instance
        self.create_bridge = F1Bridge.create_instance

        tracks = [
            FakeTrack(
                name="Track %d" % (index + 1),
                devices=[
                    FakeDevice(
                        name="Device %d" % (index + 1),
                        parameters=[
                            FakeDeviceParameter("Param 1", 0.5),
                            FakeDeviceParameter("Param 2", 0.5),
                        ],
                    )
                ],
                clip_slots_count=16,
            )
            for index in range(8)
        ]
        returns = [
            FakeTrack(
                name="Return A",
                has_midi_input=False,
                clip_slots_count=0,
            ),
            FakeTrack(
                name="Return B",
                has_midi_input=False,
                clip_slots_count=0,
            ),
        ]
        self.track1 = tracks[0]
        self.slot = self.track1.clip_slots[0]
        self.slot._clip = FakeClip(
            4.0, name="Verse", color=0xFF3636
        )
        self.song = FakeSong(
            tracks=tracks,
            scenes=[object() for _ in range(16)],
            return_tracks=returns,
        )
        self.song.select_track(self.track1)
        self.main_c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)

    def _create_with_bridge(self):
        bridge = self.create_bridge(self.bridge_c_instance)
        main = self.create_main(self.main_c_instance)
        return main, bridge

    def test_registers_basic_and_shift_controls_on_channel_12(self):
        main, _bridge = self._create_with_bridge()
        identifiers = [control.message_identifier() for control in main.controls]
        channels = {control.message_channel() for control in main.controls}
        self.assertEqual(set(identifiers), set(control_map.REGISTERED_CCS))
        self.assertEqual(len(identifiers), 76)
        self.assertEqual(channels, {12})
        self.assertIn("F1Main loaded controls=76", self.main_c_instance.logs)

    def test_shift_pad_press_launches_clip_and_uses_shift_feedback_ccs(self):
        main, _bridge = self._create_with_bridge()
        self.main_c_instance.sent_midi.clear()

        pad = find_control(main, control_map.SHIFT_PAD_CCS[0])
        pad.receive_value(127)
        pad.receive_value(0)

        self.assertEqual(len(self.slot.fire_calls), 1)
        self.assertEqual(main._controller.active_page, "shift")
        self.assertEqual(
            self.main_c_instance.session_highlights[-1],
            (0, 0, 4, 4, False),
        )
        sent = self.main_c_instance.sent_midi
        self.assertIn((0xBC, 81, 1), sent)  # shift display
        self.assertTrue(any(message[1] == 52 for message in sent))
        self.assertFalse(any(message[1] == 43 for message in sent))

    def test_shift_clip_launch_retargets_basic_context_through_shell(self):
        self.track1.clip_slots[1]._clip = FakeClip(
            4.0, name="Chorus", color=0x00E676
        )
        self.song.select_track(self.track1, 0)
        main, _bridge = self._create_with_bridge()
        self.main_c_instance.sent_midi.clear()

        pad = find_control(main, control_map.SHIFT_PAD_CCS[4])
        pad.receive_value(127)
        pad.receive_value(0)

        self.assertIs(
            self.song.view.highlighted_clip_slot,
            self.track1.clip_slots[1],
        )
        self.assertEqual(main._controller.clip_kind.name, "MIDI")
        self.assertEqual(main._controller.active_page, "shift")
        sent = self.main_c_instance.sent_midi
        self.assertFalse(
            any(message[1] == control_map.DISPLAY_CC for message in sent)
        )
        # Hidden Basic step-page pads/buttons are pre-rendered after the
        # launch target change, on disjoint Basic CCs.
        self.assertTrue(
            any(message[1] in control_map.PAD_CCS for message in sent)
        )
        self.assertTrue(
            any(message[1] in control_map.BUTTON_CCS.values() for message in sent)
        )

    def test_basic_event_returns_from_shift_and_keeps_session_highlight(self):
        main, _bridge = self._create_with_bridge()
        shift_pad = find_control(main, control_map.SHIFT_PAD_CCS[0])
        shift_pad.receive_value(127)
        shift_pad.receive_value(0)
        self.main_c_instance.sent_midi.clear()

        basic_pad = find_control(main, control_map.PAD_CCS[0])
        basic_pad.receive_value(127)
        basic_pad.receive_value(0)

        self.assertEqual(main._controller.active_page, "basic")
        self.assertEqual(
            self.main_c_instance.session_highlights[-1],
            (0, 0, 4, 4, False),
        )
        self.assertNotIn(
            (-1, -1, -1, -1, False),
            self.main_c_instance.session_highlights,
        )
        self.assertTrue(
            any(message[1] == control_map.PAD_CCS[0] for message in self.main_c_instance.sent_midi)
        )

    def test_shift_encoder_navigation_and_layer_button_through_shell(self):
        main, _bridge = self._create_with_bridge()
        # Activate without triggering an action
        find_control(main, control_map.SHIFT_SIZE_CC).receive_value(0)

        encoder = find_control(main, control_map.SHIFT_ENCODER_TURN_CC)
        encoder.receive_value(1)
        self.assertEqual(main._controller.shift_track_offset, 1)
        encoder.receive_value(127)
        self.assertEqual(main._controller.shift_track_offset, 0)

        browse = find_control(main, control_map.SHIFT_BROWSE_CC)
        browse.receive_value(127)
        browse.receive_value(0)
        self.assertEqual(
            main._controller.shift_pad_layer, ShiftPadLayer.TRACK_CONTROLS
        )
        self.assertEqual(
            main._controller.shift_control_layer, ShiftControlLayer.DEVICE
        )

    def test_shift_quant_display_uses_cc81_not_basic_display(self):
        main, _bridge = self._create_with_bridge()
        # Activate Shift page with a no-op release event.
        find_control(main, control_map.SHIFT_ENCODER_PUSH_CC).receive_value(0)
        self.main_c_instance.sent_midi.clear()

        quant = find_control(main, control_map.SHIFT_QUANT_CC)
        quant.receive_value(127)
        quant.receive_value(0)

        sent = self.main_c_instance.sent_midi
        self.assertIn((0xBC, 81, 116), sent)
        self.assertFalse(any(message[1] == 43 for message in sent))

    def test_shift_pad_is_not_row_flipped_when_basic_is_in_steps_mode(self):
        main, _bridge = self._create_with_bridge()
        basic_browse = find_control(main, control_map.BROWSE_CC)
        basic_browse.receive_value(127)
        basic_browse.receive_value(0)
        self.assertEqual(main._controller.pad_mode.name, "STEPS")

        shift_pad = find_control(main, control_map.SHIFT_PAD_CCS[0])
        shift_pad.receive_value(127)
        shift_pad.receive_value(0)

        self.assertEqual(len(self.slot.fire_calls), 1)

    def test_shift_fader_reaches_mixer_volume_with_value_scaling(self):
        main, _bridge = self._create_with_bridge()
        find_control(main, control_map.SHIFT_ENCODER_PUSH_CC).receive_value(0)
        fader = find_control(main, control_map.SHIFT_FADER_CCS[0])
        fader.receive_value(60)  # seed
        fader.receive_value(80)
        expected = self.song.tracks[0].mixer_device.volume.value
        self.assertNotAlmostEqual(expected, 0.75)
        self.assertIn((0xBC, 81, round(expected * 127)), self.main_c_instance.sent_midi)

    def test_reloaded_bridge_is_rediscovered_after_disconnect(self):
        main, bridge1 = self._create_with_bridge()
        self.assertIs(main._controller._bridge, bridge1)
        bridge1.disconnect()
        self.assertFalse(main._controller.bridge_available)

        bridge2 = self.create_bridge(self.bridge_c_instance)
        main._ensure_bridge()

        self.assertIs(main._controller._bridge, bridge2)
        self.assertTrue(main._controller.bridge_available)

    def test_disconnect_hides_shift_session_highlight(self):
        main, _bridge = self._create_with_bridge()
        find_control(main, control_map.SHIFT_ENCODER_PUSH_CC).receive_value(0)
        self.assertEqual(
            self.main_c_instance.session_highlights[-1],
            (0, 0, 4, 4, False),
        )
        main.disconnect()
        self.assertEqual(
            self.main_c_instance.session_highlights[-1],
            (-1, -1, -1, -1, False),
        )


if __name__ == "__main__":
    unittest.main()
