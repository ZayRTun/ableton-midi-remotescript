import unittest

from F1Main import control_map
from F1Main.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
)
from F1Main.midi_translation import translate_cc


class ControlMapTests(unittest.TestCase):
    def test_control_map_uses_zero_based_channel_12(self):
        self.assertEqual(control_map.MIDI_CHANNEL, 12)

    def test_pad_ccs_are_20_to_35(self):
        self.assertEqual(control_map.PAD_CCS, tuple(range(20, 36)))
        self.assertEqual(control_map.PAD_COUNT, 16)

    def test_knobs_and_faders_ccs(self):
        self.assertEqual(control_map.KNOB_CCS, (2, 3, 4, 5))
        self.assertEqual(control_map.FADER_CCS, (6, 7, 8, 9))

    def test_button_ccs(self):
        self.assertEqual(control_map.SYNC_CC, 12)
        self.assertEqual(control_map.QUANT_CC, 13)
        self.assertEqual(control_map.CAPTURE_CC, 14)
        self.assertEqual(control_map.REVERSE_CC, 15)
        self.assertEqual(control_map.TYPE_CC, 16)
        self.assertEqual(control_map.SIZE_CC, 17)
        self.assertEqual(control_map.BROWSE_CC, 18)
        self.assertEqual(
            (control_map.S1_CC, control_map.S2_CC, control_map.S3_CC, control_map.S4_CC),
            (37, 38, 39, 40),
        )
        self.assertEqual(control_map.ENCODER_PUSH_CC, 41)

    def test_encoder_turn_and_display_ccs_match_page1_setup(self):
        self.assertEqual(control_map.ENCODER_TURN_CC, 42)
        self.assertEqual(control_map.DISPLAY_CC, 43)

    def test_registered_ccs_cover_every_control_once(self):
        expected = set(range(20, 36)) | {2, 3, 4, 5, 6, 7, 8, 9}
        expected |= set(control_map.BUTTON_CCS.values())
        expected |= {control_map.ENCODER_TURN_CC, control_map.DISPLAY_CC}
        self.assertEqual(set(control_map.REGISTERED_CCS), expected)
        self.assertEqual(len(control_map.REGISTERED_CCS), len(expected))


class TranslateCcTests(unittest.TestCase):
    def test_pad_cc_press_and_release_by_index(self):
        self.assertEqual(translate_cc(20, 127), PadPress(index=0))
        self.assertEqual(translate_cc(20, 0), PadRelease(index=0))
        self.assertEqual(translate_cc(35, 1), PadPress(index=15))
        self.assertEqual(translate_cc(35, 0), PadRelease(index=15))

    def test_button_ccs_translate_press_and_release_by_name(self):
        self.assertEqual(translate_cc(18, 127), ButtonPress(name="BROWSE"))
        self.assertEqual(translate_cc(12, 127), ButtonPress(name="SYNC"))
        self.assertEqual(translate_cc(13, 1), ButtonPress(name="QUANT"))
        self.assertEqual(translate_cc(37, 127), ButtonPress(name="S1"))
        self.assertEqual(translate_cc(40, 127), ButtonPress(name="S4"))
        self.assertEqual(translate_cc(41, 127), ButtonPress(name="ENCODER_PUSH"))
        self.assertEqual(translate_cc(16, 127), ButtonPress(name="TYPE"))
        self.assertEqual(translate_cc(18, 0), ButtonRelease(name="BROWSE"))
        self.assertEqual(translate_cc(16, 0), ButtonRelease(name="TYPE"))
        self.assertEqual(translate_cc(41, 0), ButtonRelease(name="ENCODER_PUSH"))

    def test_knob_and_fader_ccs_map_by_index(self):
        self.assertEqual(translate_cc(2, 64), KnobValue(index=0, value=64))
        self.assertEqual(translate_cc(5, 127), KnobValue(index=3, value=127))
        self.assertEqual(translate_cc(6, 0), FaderValue(index=0, value=0))
        self.assertEqual(translate_cc(9, 100), FaderValue(index=3, value=100))

    def test_encoder_turn_cc_translates_relative_deltas(self):
        self.assertEqual(translate_cc(42, 1), EncoderDelta(delta=1))
        self.assertEqual(translate_cc(42, 5), EncoderDelta(delta=5))
        self.assertEqual(translate_cc(42, 127), EncoderDelta(delta=-1))
        self.assertEqual(translate_cc(42, 123), EncoderDelta(delta=-5))
        self.assertIsNone(translate_cc(42, 0))
        self.assertIsNone(translate_cc(42, 64))

    def test_display_and_unknown_ccs_are_not_input_events(self):
        self.assertIsNone(translate_cc(43, 1))
        self.assertIsNone(translate_cc(99, 127))


if __name__ == "__main__":
    unittest.main()
