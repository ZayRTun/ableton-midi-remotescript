"""Display glyph masks, palette colours and DisplayState tests for F1HidMain.

The 7-segment display is driven by segment bitmasks. The bit order is fixed
by the helper's 81-byte output report layout and defined in one place here:
``g=1<<0, c=1<<1, b=1<<2, a=1<<3, f=1<<4, e=1<<5, d=1<<6``.
"""

import unittest

from F1HidMain.display import (
    DIGIT_MASKS,
    GLYPH_MASKS,
    DisplayState,
    display_parts,
    glyph_mask,
    number_display,
)
from F1HidMain.feedback import LedState, NullSurfaceOutput, PadColour
from F1HidMain.palette import (
    DIM_WHITE_RGB,
    LIVE_COLOR_INDEX_RGB,
    LAYER_RGB,
    RED_RGB,
    clip_pad_rgb,
    dim_rgb,
    rgb_for_live_color,
)


class GlyphMaskTests(unittest.TestCase):
    def test_segment_bit_order(self):
        # g, c, b, a, f, e, d from bit 0 upwards.
        self.assertEqual(glyph_mask("-"), 1 << 0)
        self.assertEqual(glyph_mask("n") & (1 << 0), 1 << 0)  # n has g

    def test_digit_masks_are_independent_literals(self):
        # Expected masks derived from the standard 7-segment layout:
        #  a=8, b=4, c=2, d=64, e=32, f=16, g=1.
        expected = {
            "0": 126,
            "1": 6,
            "2": 109,
            "3": 79,
            "4": 23,
            "5": 91,
            "6": 123,
            "7": 14,
            "8": 127,
            "9": 95,
        }
        for glyph, mask in expected.items():
            self.assertEqual(glyph_mask(glyph), mask, glyph)
        self.assertEqual(DIGIT_MASKS[0], glyph_mask("0"))
        self.assertEqual(DIGIT_MASKS[9], glyph_mask("9"))

    def test_letter_and_punctuation_glyphs(self):
        expected = {
            "K": 23 | (1 << 5),  # 4 with the e segment added
            "E": 121,
            "S": 91,
            "t": 113,
            "A": 63,
            "b": 115,
            "C": 120,
            "d": 103,
            "F": 57,
            "H": 55,
            "L": 112,
            "n": 35,
            "o": 99,
            "P": 61,
            "r": 33,
            "U": 118,
            "V": 98,
            "y": 87,
            "-": 1,
            " ": 0,
        }
        for glyph, mask in expected.items():
            self.assertEqual(glyph_mask(glyph), mask, glyph)
        self.assertEqual(
            set(GLYPH_MASKS) - set("0123456789"), set(expected)
        )

    def test_unknown_glyph_raises(self):
        with self.assertRaises(KeyError):
            glyph_mask("z")


class NumberDisplayTests(unittest.TestCase):
    def test_values_below_100_are_zero_padded_without_dot(self):
        self.assertEqual(number_display(0), ("0", "0", False))
        self.assertEqual(number_display(5), ("0", "5", False))
        self.assertEqual(number_display(27), ("2", "7", False))
        self.assertEqual(number_display(99), ("9", "9", False))

    def test_values_100_to_127_show_value_minus_100_with_right_dot(self):
        self.assertEqual(number_display(100), ("0", "0", True))
        self.assertEqual(number_display(105), ("0", "5", True))
        self.assertEqual(number_display(127), ("2", "7", True))

    def test_value_is_masked_to_7_bits(self):
        # 200 & 0x7F = 72.
        self.assertEqual(number_display(200), ("7", "2", False))


class DisplayPartsTests(unittest.TestCase):
    def test_int_value_uses_number_convention(self):
        self.assertEqual(display_parts(16), ("1", "6", False, False))
        self.assertEqual(display_parts(108), ("0", "8", False, True))

    def test_two_character_string_uses_glyph_pair(self):
        self.assertEqual(display_parts("KE"), ("K", "E", False, False))
        self.assertEqual(display_parts("St"), ("S", "t", False, False))

    def test_longer_string_uses_last_two_characters(self):
        self.assertEqual(display_parts("F1: KE"), ("K", "E", False, False))

    def test_single_character_repeats_on_both_digits(self):
        self.assertEqual(display_parts("-"), ("-", "-", False, False))

    def test_negative_values_show_minus_sign_and_ones_digit(self):
        self.assertEqual(display_parts(-1), ("-", "1", False, False))
        self.assertEqual(display_parts(-6), ("-", "6", False, False))
        self.assertEqual(display_parts(-9), ("-", "9", False, False))

    def test_two_digit_negative_magnitudes_mark_the_tens_with_right_dot(self):
        # -10..-12 cannot fit "-10".."-12" in two digits; the right dot
        # marks the two-digit magnitude so -2 and -12 stay distinct.
        self.assertEqual(display_parts(-10), ("-", "0", False, True))
        self.assertEqual(display_parts(-11), ("-", "1", False, True))
        self.assertEqual(display_parts(-12), ("-", "2", False, True))
        self.assertEqual(display_parts(-2), ("-", "2", False, False))


class FakeSurface:
    def __init__(self):
        self.shown = []

    def show_display(self, left, right, left_dot=False, right_dot=False,
                     brightness=127):
        self.shown.append((left, right, left_dot, right_dot))

    def show_status(self, message):
        pass


class DisplayStateTests(unittest.TestCase):
    def _state(self, clock):
        surface = FakeSurface()
        return DisplayState(surface, clock=clock), surface

    def test_show_emits_value_and_2_second_transient(self):
        clock = [0.0]
        state, surface = self._state(lambda: clock[0])
        state.show(16)
        self.assertEqual(surface.shown, [("1", "6", False, False)])
        state.refresh(None, idle_value=3)
        self.assertEqual(len(surface.shown), 1)  # still transient
        clock[0] = 2.5
        state.refresh(None, idle_value=3)
        self.assertEqual(surface.shown[-1], ("0", "3", False, False))

    def test_glyph_pair_transient(self):
        clock = [0.0]
        state, surface = self._state(lambda: clock[0])
        state.show("KE")
        self.assertEqual(surface.shown, [("K", "E", False, False)])

    def test_error_code_latches_and_clears_on_next_display_action(self):
        clock = [0.0]
        state, surface = self._state(lambda: clock[0])
        state.set_error(90)
        self.assertEqual(surface.shown, [("9", "0", False, False)])
        clock[0] = 5.0
        state.show(4)
        self.assertEqual(surface.shown[-1], ("0", "4", False, False))
        self.assertIsNone(state.error_code)

    def test_hold_keeps_transient_beyond_expiry(self):
        clock = [0.0]
        state, surface = self._state(lambda: clock[0])
        state.show(7)
        state.set_hold(True)
        clock[0] = 10.0
        state.refresh(None, idle_value=2)
        self.assertEqual(surface.shown[-1], ("0", "7", False, False))
        state.set_hold(False)
        state.refresh(None, idle_value=2)
        self.assertEqual(surface.shown[-1], ("0", "2", False, False))

    def test_force_refresh_re_emits_current_value(self):
        clock = [0.0]
        state, surface = self._state(lambda: clock[0])
        state.show(12)
        surface.shown.clear()
        state.force_refresh()
        self.assertEqual(surface.shown, [("1", "2", False, False)])


class PaletteTests(unittest.TestCase):
    def test_layer_colours_are_distinct_and_7_bit(self):
        self.assertEqual(
            sorted(LAYER_RGB), ["DEVICE", "MIXER", "SEQUENCER", "SESSION"]
        )
        seen = set()
        for rgb in LAYER_RGB.values():
            for channel in rgb:
                self.assertGreaterEqual(channel, 0)
                self.assertLessEqual(channel, 127)
            seen.add(rgb)
        self.assertEqual(len(seen), 4)

    def test_dim_scales_channels_down(self):
        dim = dim_rgb((100, 60, 20))
        self.assertEqual(dim, (25, 15, 5))


class ClipPaletteTests(unittest.TestCase):
    """Ticket-22 clip colour resolution: exact RGB, fallbacks, 7-bit."""

    def test_live_color_index_table_covers_live_palette(self):
        self.assertEqual(len(LIVE_COLOR_INDEX_RGB), 70)

    def test_rgb_for_live_color_prefers_explicit_rgb(self):
        self.assertEqual(
            rgb_for_live_color(color_index=0, rgb=0x102030), 0x102030
        )

    def test_rgb_for_live_color_resolves_index(self):
        self.assertEqual(
            rgb_for_live_color(color_index=2, rgb=None),
            LIVE_COLOR_INDEX_RGB[2],
        )

    def test_rgb_for_live_color_rejects_garbage(self):
        self.assertIsNone(rgb_for_live_color(color_index=None, rgb=None))
        self.assertIsNone(rgb_for_live_color(color_index=999, rgb=0))
        self.assertIsNone(rgb_for_live_color(color_index=True, rgb=None))

    def test_clip_pad_rgb_is_exact_7bit(self):
        # 8-bit channels halve into the 7-bit pad space.
        self.assertEqual(
            clip_pad_rgb(None, 0xFF3636, None, None), (127, 27, 27)
        )

    def test_clip_pad_rgb_falls_back_to_track_colour(self):
        self.assertEqual(
            clip_pad_rgb(None, None, None, 0x00FF00), (0, 127, 0)
        )

    def test_clip_pad_rgb_falls_back_to_dim_white(self):
        self.assertEqual(
            clip_pad_rgb(None, None, None, None), DIM_WHITE_RGB
        )

    def test_red_is_full_brightness_7bit(self):
        self.assertEqual(RED_RGB, (127, 0, 0))
        self.assertEqual(PadColour.RED.rgb, RED_RGB)


class PadColourTests(unittest.TestCase):
    def test_every_colour_has_7_bit_rgb(self):
        for colour in PadColour:
            r, g, b = colour.rgb
            self.assertGreaterEqual(r, 0)
            self.assertLessEqual(r, 127)
            self.assertGreaterEqual(g, 0)
            self.assertLessEqual(g, 127)
            self.assertGreaterEqual(b, 0)
            self.assertLessEqual(b, 127)

    def test_layer_colours_match_palette(self):
        self.assertEqual(
            PadColour.LAYER_SESSION.rgb, LAYER_RGB["SESSION"]
        )
        self.assertEqual(PadColour.LAYER_MIXER.rgb, LAYER_RGB["MIXER"])
        self.assertEqual(PadColour.LAYER_DEVICE.rgb, LAYER_RGB["DEVICE"])
        self.assertEqual(
            PadColour.LAYER_SEQUENCER.rgb, LAYER_RGB["SEQUENCER"]
        )

    def test_layer_dim_colours_are_dimmer_than_bright(self):
        for bright, dim in (
            (PadColour.LAYER_SESSION, PadColour.LAYER_SESSION_DIM),
            (PadColour.LAYER_MIXER, PadColour.LAYER_MIXER_DIM),
            (PadColour.LAYER_DEVICE, PadColour.LAYER_DEVICE_DIM),
            (PadColour.LAYER_SEQUENCER, PadColour.LAYER_SEQUENCER_DIM),
        ):
            self.assertGreater(sum(bright.rgb), sum(dim.rgb))

    def test_off_is_black(self):
        self.assertEqual(PadColour.OFF.rgb, (0, 0, 0))


class LedStateTests(unittest.TestCase):
    def test_null_surface_output_accepts_all_protocol_calls(self):
        surface = NullSurfaceOutput()
        surface.set_pad_colour(0, PadColour.OFF)
        surface.set_button_led("SYNC", LedState.BRIGHT)
        surface.set_bottom_leds(1, LedState.DIM, LedState.OFF)
        surface.show_display("K", "E")
        surface.show_status("F1: hello")
        surface.clear()
        surface.resend()
        self.assertFalse(surface.ping())


if __name__ == "__main__":
    unittest.main()
