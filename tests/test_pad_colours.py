import unittest

from F1Main.events import ButtonPress, ButtonRelease, PadPress, PadRelease
from F1Main.feedback import PadColour
from tests.fixtures import build_controller, melodic_song


def _tap_type(controller):
    controller.handle(ButtonPress(name="TYPE"))
    controller.handle(ButtonRelease(name="TYPE"))


def _press_pad(controller, index):
    controller.handle(PadPress(index=index))
    controller.handle(PadRelease(index=index))


def _seed_clip(track, notes):
    slot = track.clip_slots[0]
    slot.create_clip(4.0)
    slot.clip.add_new_notes({"notes": list(notes)})


class MelodicNotePadColourTests(unittest.TestCase):
    def test_notes_pads_use_tonic_warm_yellow_and_role_precedence(self):
        song, track = melodic_song(root_note=0)
        _seed_clip(
            track,
            [
                {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 72, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                {"pitch": 65, "start_time": 0.5, "duration": 0.25, "velocity": 100},
            ],
        )
        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(3), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(7), PadColour.DIM_WARM_YELLOW)
        self.assertEqual(
            controller.pad_colour(14), PadColour.BRIGHT_WARM_YELLOW
        )

        _press_pad(controller, 7)

        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_WARM_YELLOW)
        self.assertEqual(surface.pad_colours[0], PadColour.DIM_WARM_YELLOW)

    def test_short_scale_marks_degree_one_at_every_cycle_as_tonic(self):
        song, track = melodic_song(
            root_note=2, scale_intervals=[0, 2, 4], scale_name="Custom"
        )
        controller, surface, logs, backend = build_controller(song=song)

        for index in range(16):
            if index == 0:
                expected = PadColour.BRIGHT_GREEN
            elif index % 3 == 0:
                expected = PadColour.BRIGHT_WARM_YELLOW
            else:
                expected = PadColour.DIM_BLUE
            self.assertEqual(controller.pad_colour(index), expected)


class MelodicChordPadColourTests(unittest.TestCase):
    def test_chord_pads_use_tonic_root_roles_and_current_voicing_presence(self):
        song, track = melodic_song(root_note=0)
        _seed_clip(
            track,
            [
                {"pitch": 64, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 67, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 72, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 62, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                {"pitch": 65, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                {"pitch": 69, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                {"pitch": 64, "start_time": 0.5, "duration": 0.25, "velocity": 100},
                {"pitch": 67, "start_time": 0.5, "duration": 0.25, "velocity": 100},
            ],
        )
        controller, surface, logs, backend = build_controller(song=song)
        _tap_type(controller)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_BLUE)
        self.assertEqual(
            controller.pad_colour(7), PadColour.BRIGHT_WARM_YELLOW
        )
        self.assertEqual(
            controller.pad_colour(14), PadColour.BRIGHT_WARM_YELLOW
        )

        _press_pad(controller, 3)

        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)
        self.assertEqual(
            controller.pad_colour(0), PadColour.BRIGHT_WARM_YELLOW
        )
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)

        controller.handle(ButtonPress(name="S2"))

        self.assertEqual(controller.pad_colour(0), PadColour.DIM_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)

        _press_pad(controller, 0)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(
            controller.pad_colour(7), PadColour.BRIGHT_WARM_YELLOW
        )

        _press_pad(controller, 3)
        controller.handle(ButtonPress(name="S1"))

        self.assertEqual(
            controller.pad_colour(0), PadColour.BRIGHT_WARM_YELLOW
        )
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)


if __name__ == "__main__":
    unittest.main()
