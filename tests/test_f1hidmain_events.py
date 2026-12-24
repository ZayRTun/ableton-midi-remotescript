"""Fixed helper input MIDI encoding and semantic event tests for F1HidMain.

The dumb HID helper sends every physical control on MIDI channel 12
(zero-based) using the fixed CC map in ``F1HidMain.control_map``. These tests
pin the map and the translation into semantic events, including 14-bit
MSB/LSB pairing for knobs and faders.
"""

import unittest

from F1HidMain import control_map
from F1HidMain.control_map import ControlTranslator, translate_cc
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
    Refresh,
)


class FixedInputMapTests(unittest.TestCase):
    def test_channel_and_status(self):
        self.assertEqual(control_map.MIDI_CHANNEL, 12)
        self.assertEqual(control_map.MIDI_CC_STATUS, 0xBC)

    def test_pad_ccs_are_20_to_35_row_major(self):
        self.assertEqual(control_map.PAD_CCS, tuple(range(20, 36)))
        self.assertEqual(control_map.PAD_CC_TO_INDEX[20], 0)
        self.assertEqual(control_map.PAD_CC_TO_INDEX[35], 15)

    def test_button_ccs(self):
        self.assertEqual(
            control_map.BUTTON_CCS,
            {
                "SYNC": 40,
                "QUANT": 41,
                "CAPTURE": 42,
                "REVERSE": 43,
                "TYPE": 44,
                "SIZE": 45,
                "BROWSE": 46,
                "SHIFT": 47,
                "S1": 48,
                "S2": 49,
                "S3": 50,
                "S4": 51,
                "ENCODER_PUSH": 52,
            },
        )

    def test_encoder_and_14bit_pair_ccs(self):
        self.assertEqual(control_map.ENCODER_TURN_CC, 60)
        self.assertEqual(control_map.KNOB_MSB_CCS, (70, 71, 72, 73))
        self.assertEqual(control_map.KNOB_LSB_CCS, (86, 87, 88, 89))
        self.assertEqual(control_map.FADER_MSB_CCS, (74, 75, 76, 77))
        self.assertEqual(control_map.FADER_LSB_CCS, (90, 91, 92, 93))

    def test_registered_ccs_cover_every_input_exactly_once(self):
        ccs = list(control_map.REGISTERED_CCS)
        self.assertEqual(len(ccs), len(set(ccs)))
        expected = (
            list(range(20, 36))
            + list(range(40, 53))
            + [60]
            + list(range(70, 78))
            + list(range(86, 94))
        )
        self.assertEqual(sorted(ccs), expected)


class TranslateSevenBitTests(unittest.TestCase):
    def test_pad_press_and_release(self):
        self.assertEqual(translate_cc(20, 127), PadPress(index=0))
        self.assertEqual(translate_cc(20, 1), PadPress(index=0))
        self.assertEqual(translate_cc(35, 0), PadRelease(index=15))

    def test_shift_is_a_normal_button(self):
        self.assertEqual(translate_cc(47, 127), ButtonPress(name="SHIFT"))
        self.assertEqual(translate_cc(47, 0), ButtonRelease(name="SHIFT"))

    def test_all_named_buttons_translate(self):
        for name, cc in control_map.BUTTON_CCS.items():
            self.assertEqual(
                translate_cc(cc, 127), ButtonPress(name=name)
            )
            self.assertEqual(translate_cc(cc, 0), ButtonRelease(name=name))

    def test_encoder_turn_decodes_relative_deltas(self):
        self.assertEqual(translate_cc(60, 1), EncoderDelta(delta=1))
        self.assertEqual(translate_cc(60, 63), EncoderDelta(delta=63))
        self.assertEqual(translate_cc(60, 65), EncoderDelta(delta=-63))
        self.assertEqual(translate_cc(60, 127), EncoderDelta(delta=-1))
        self.assertIsNone(translate_cc(60, 0))
        self.assertIsNone(translate_cc(60, 64))

    def test_unknown_cc_returns_none(self):
        self.assertIsNone(translate_cc(19, 127))
        self.assertIsNone(translate_cc(53, 127))
        self.assertIsNone(translate_cc(61, 127))
        self.assertIsNone(translate_cc(100, 127))


class TranslateFourteenBitTests(unittest.TestCase):
    def test_knob_pair_combines_to_14_bit_value(self):
        translator = ControlTranslator()
        self.assertIsNone(translator.translate_cc(70, 100))
        self.assertEqual(
            translator.translate_cc(86, 9), KnobValue(index=0, value=12809)
        )

    def test_fader_pair_combines_to_14_bit_value(self):
        translator = ControlTranslator()
        self.assertIsNone(translator.translate_cc(77, 3))
        self.assertEqual(
            translator.translate_cc(93, 5), FaderValue(index=3, value=389)
        )

    def test_repeated_pair_does_not_emit_again(self):
        translator = ControlTranslator()
        translator.translate_cc(70, 50)
        event = translator.translate_cc(86, 7)
        self.assertEqual(event, KnobValue(index=0, value=6407))
        translator.translate_cc(70, 50)
        self.assertIsNone(translator.translate_cc(86, 7))

    def test_msb_only_change_emits_on_next_lsb(self):
        translator = ControlTranslator()
        translator.translate_cc(70, 10)
        translator.translate_cc(86, 20)
        # New MSB arrives first, then the matching LSB.
        self.assertIsNone(translator.translate_cc(70, 11))
        self.assertEqual(
            translator.translate_cc(86, 20), KnobValue(index=0, value=1428)
        )

    def test_each_knob_and_fader_index_pairs_independently(self):
        translator = ControlTranslator()
        for index, (msb, lsb) in enumerate(
            zip(control_map.KNOB_MSB_CCS, control_map.KNOB_LSB_CCS)
        ):
            translator.translate_cc(msb, 127)
            event = translator.translate_cc(lsb, 127)
            self.assertEqual(
                event, KnobValue(index=index, value=16383)
            )
        for index, (msb, lsb) in enumerate(
            zip(control_map.FADER_MSB_CCS, control_map.FADER_LSB_CCS)
        ):
            translator.translate_cc(msb, 0)
            event = translator.translate_cc(lsb, 0)
            self.assertEqual(event, FaderValue(index=index, value=0))

    def test_zero_values_pair_to_zero(self):
        translator = ControlTranslator()
        self.assertIsNone(translator.translate_cc(74, 0))
        self.assertEqual(
            translator.translate_cc(90, 0), FaderValue(index=0, value=0)
        )


class EventContractTests(unittest.TestCase):
    def test_events_carry_no_page_field(self):
        for event in (
            PadPress(index=0),
            PadRelease(index=0),
            ButtonPress(name="SHIFT"),
            ButtonRelease(name="SHIFT"),
            EncoderDelta(delta=1),
            KnobValue(index=0, value=1),
            FaderValue(index=0, value=1),
            Refresh(),
        ):
            self.assertFalse(hasattr(event, "page"))

    def test_events_are_frozen(self):
        event = PadPress(index=3)
        with self.assertRaises(Exception):
            event.index = 4


if __name__ == "__main__":
    unittest.main()
