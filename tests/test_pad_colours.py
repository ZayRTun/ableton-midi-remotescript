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
        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(
            controller.pad_colour(14), PadColour.DIM_WARM_YELLOW
        )

        _press_pad(controller, 7)

        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(surface.pad_colours[0], PadColour.BRIGHT_WARM_YELLOW)

    def test_short_scale_marks_degree_one_at_every_cycle_as_tonic(self):
        song, track = melodic_song(
            root_note=2, scale_intervals=[0, 2, 4], scale_name="Custom"
        )
        controller, surface, logs, backend = build_controller(song=song)

        for index in range(16):
            if index == 0:
                expected = PadColour.BRIGHT_GREEN
            elif index % 3 == 0:
                expected = PadColour.DIM_WARM_YELLOW
            elif index % 3 == 2:
                expected = PadColour.DIM_CYAN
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
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_CYAN)
        self.assertEqual(
            controller.pad_colour(7), PadColour.DIM_WARM_YELLOW
        )
        self.assertEqual(
            controller.pad_colour(14), PadColour.DIM_WARM_YELLOW
        )

        _press_pad(controller, 3)

        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)
        self.assertEqual(
            controller.pad_colour(0), PadColour.DIM_WARM_YELLOW
        )
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_CYAN)

        controller.handle(ButtonPress(name="S2"))

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)

        _press_pad(controller, 0)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(
            controller.pad_colour(7), PadColour.DIM_WARM_YELLOW
        )

        _press_pad(controller, 3)
        controller.handle(ButtonPress(name="S1"))

        self.assertEqual(
            controller.pad_colour(0), PadColour.DIM_WARM_YELLOW
        )
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)


class ScaleRolePadColourTests(unittest.TestCase):
    def test_notes_scale_roles_bright_when_present_and_active_wins(self):
        song, track = melodic_song(root_note=0)
        _seed_clip(
            track,
            [
                {"pitch": 64, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 67, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                {"pitch": 72, "start_time": 0.5, "duration": 0.25, "velocity": 100},
            ],
        )
        controller, surface, logs, backend = build_controller(song=song)

        # Active pad stays bright green over its role.
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        # In-scale non-role note.
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        # Third/fifth/root present in clip -> bright role colours.
        self.assertEqual(controller.pad_colour(2), PadColour.CYAN)
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_FUCHSIA)
        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_WARM_YELLOW)
        # Seventh absent in clip -> dim violet; other octave third absent dim cyan.
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_VIOLET)
        self.assertEqual(controller.pad_colour(9), PadColour.DIM_CYAN)

        _press_pad(controller, 2)
        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_WARM_YELLOW)

    def test_chords_scale_roles_bright_when_complete_chord_present(self):
        song, track = melodic_song(root_note=0)
        _seed_clip(
            track,
            [
                # Complete E minor triad = chord-root degree 3 (third role).
                {"pitch": 64, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 67, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 71, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            ],
        )
        controller, surface, logs, backend = build_controller(song=song)
        _tap_type(controller)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(2), PadColour.CYAN)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_FUCHSIA)
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_VIOLET)
        self.assertEqual(controller.pad_colour(7), PadColour.DIM_WARM_YELLOW)

    def test_pentatonic_and_blues_role_highlighting(self):
        song, track = melodic_song(
            root_note=0,
            scale_name="Minor Blues",
            scale_intervals=[0, 3, 5, 6, 7, 10],
        )
        controller, surface, logs, backend = build_controller(song=song)

        # Active pad 0 (root). Offsets repeat every 6 degrees:
        # 0 root,3 third,5 none,6 blue b5 none,7 fifth,10 seventh.
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_CYAN)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(3), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_FUCHSIA)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_VIOLET)

    def test_chromatic_role_highlighting(self):
        song, track = melodic_song(
            root_note=0,
            scale_name="Chromatic",
            scale_intervals=list(range(12)),
        )
        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(3), PadColour.DIM_CYAN)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_CYAN)
        self.assertEqual(controller.pad_colour(7), PadColour.DIM_FUCHSIA)
        self.assertEqual(controller.pad_colour(10), PadColour.DIM_VIOLET)
        self.assertEqual(controller.pad_colour(11), PadColour.DIM_VIOLET)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_BLUE)


if __name__ == "__main__":
    unittest.main()
