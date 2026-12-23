import unittest

from F1Main.feedback import PAD_COLOUR_MIDI_VALUES, LedState, PadColour
from F1Main.palette import (
    F1BaseColour,
    IndexedPadColour,
    PadFlashState,
)
from F1Main.midi_output import F1MidiOutput


class MidiOutputTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.statuses = []
        self.output = F1MidiOutput(
            send_midi=lambda message: self.sent.append(tuple(message)),
            show_status=self.statuses.append,
        )

    def test_pad_colour_sends_cc_on_channel_12_with_pad_cc(self):
        self.output.set_pad_colour(0, PadColour.BRIGHT_GREEN)
        self.output.set_pad_colour(15, PadColour.DIM_BLUE)

        self.assertEqual(len(self.sent), 2)
        status, cc, value = self.sent[0]
        self.assertEqual(status, 0xB0 | 12)
        self.assertEqual(cc, 20)
        self.assertGreater(value, 0)
        self.assertLessEqual(value, 127)
        self.assertEqual(self.sent[1][0:2], (0xBC, 35))
        self.assertLessEqual(self.sent[1][2], 127)

    def test_pad_colours_map_to_distinct_off_and_bright_values(self):
        self.output.set_pad_colour(0, PadColour.OFF)
        self.output.set_pad_colour(0, PadColour.DIM_BLUE)
        self.output.set_pad_colour(0, PadColour.BRIGHT_GREEN)

        values = [message[2] for message in self.sent]
        self.assertEqual(values[0], 0)
        self.assertNotEqual(values[1], values[0])
        self.assertNotEqual(values[2], values[1])

    def test_pad_colour_out_of_range_is_ignored(self):
        self.output.set_pad_colour(-1, PadColour.BRIGHT_GREEN)
        self.output.set_pad_colour(16, PadColour.BRIGHT_GREEN)
        self.assertEqual(self.sent, [])

    def test_button_led_sends_cc_on_channel_12_with_button_cc(self):
        self.output.set_button_led("BROWSE", LedState.BRIGHT)
        self.output.set_button_led("BROWSE", LedState.OFF)

        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[0][0:2], (0xBC, 18))
        self.assertGreater(self.sent[0][2], 0)
        self.assertEqual(self.sent[1][0:2], (0xBC, 18))
        self.assertEqual(self.sent[1][2], 0)

    def test_unknown_button_led_is_ignored(self):
        self.output.set_button_led("NOPE", LedState.BRIGHT)
        self.assertEqual(self.sent, [])

    def test_display_sends_cc_43_and_ignores_none(self):
        self.output.show_display(16)
        self.output.show_display(None)
        self.output.show_display(0)

        self.assertEqual(self.sent, [(0xBC, 43, 16), (0xBC, 43, 0)])

    def test_pad_colour_table_maps_every_semantic_state_to_indexed_value(self):
        expected = {
            PadColour.OFF: 0,
            PadColour.DIM_BLUE: 44,
            PadColour.DIM_GREEN: 28,
            PadColour.DIM_BLUE_GREY: 68,
            PadColour.DIM_WARM_YELLOW: 16,
            PadColour.DIM_CYAN: 36,
            PadColour.DIM_FUCHSIA: 64,
            PadColour.DIM_VIOLET: 52,
            PadColour.BRIGHT_GREEN: 30,
            PadColour.BRIGHT_WHITE: 70,
            PadColour.BRIGHT_WARM_YELLOW: 18,
            PadColour.BRIGHT_FUCHSIA: 66,
            PadColour.BRIGHT_VIOLET: 54,
            PadColour.CYAN: 38,
            PadColour.PLAYHEAD: 22,
        }

        self.assertEqual(PAD_COLOUR_MIDI_VALUES, expected)
        self.assertEqual(set(PAD_COLOUR_MIDI_VALUES), set(PadColour))
        values = list(PAD_COLOUR_MIDI_VALUES.values())
        self.assertEqual(len(values), len(set(values)))
        for value in values:
            self.assertGreaterEqual(value, 0)
            self.assertLessEqual(value, 127)

    def test_each_semantic_pad_colour_sends_its_mapped_value(self):
        for colour, value in PAD_COLOUR_MIDI_VALUES.items():
            self.sent.clear()
            self.output.set_pad_colour(0, colour)
            self.assertEqual(self.sent, [(0xBC, 20, value)])

    def test_status_messages_are_forwarded(self):
        self.output.show_status("hello")
        self.assertEqual(self.statuses, ["hello"])

    def test_shift_page_feedback_uses_shift_ccs(self):
        colour = IndexedPadColour(
            F1BaseColour.RED, PadFlashState.BRIGHT
        )
        self.output.set_pad_colour(0, colour, page="shift")
        self.output.set_pad_colour(15, PadColour.OFF, page="shift")
        self.output.set_button_led("BROWSE", LedState.BRIGHT, page="shift")
        self.output.set_button_led("S1", LedState.OFF, page="shift")
        self.output.show_display(42, page="shift")

        self.assertEqual(
            self.sent,
            [
                (0xBC, 52, 6),
                (0xBC, 67, 0),
                (0xBC, 74, 127),
                (0xBC, 75, 0),
                (0xBC, 81, 42),
            ],
        )

    def test_basic_page_feedback_rejects_shift_out_of_range(self):
        self.output.set_pad_colour(16, PadColour.BRIGHT_GREEN, page="basic")
        self.output.set_pad_colour(16, PadColour.BRIGHT_GREEN, page="shift")
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
