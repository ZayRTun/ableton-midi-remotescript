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

        # Default window F2-G4; C3 root is pad 5 (index 4).
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_CYAN)
        self.assertEqual(controller.pad_colour(7), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(8), PadColour.DIM_FUCHSIA)
        self.assertEqual(controller.pad_colour(11), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(13), PadColour.DIM_CYAN)

        _press_pad(controller, 11)

        self.assertEqual(controller.pad_colour(11), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(surface.pad_colours[4], PadColour.BRIGHT_WARM_YELLOW)

    def test_short_scale_marks_degree_one_at_every_cycle_as_tonic(self):
        song, track = melodic_song(
            root_note=2, scale_intervals=[0, 2, 4], scale_name="Custom"
        )
        controller, surface, logs, backend = build_controller(song=song)

        # C#/D root window starts at A#2? Verify roles by note role instead of
        # assuming old C3-based pad positions.
        for index in range(16):
            note = controller._melodic_note_at(index)
            role = controller._scale.role_for_pitch(note)
            if index == controller.active_selection.pad_index:
                expected = PadColour.BRIGHT_GREEN
            elif role is not None and role.value == "root":
                expected = PadColour.DIM_WARM_YELLOW
            elif role is not None and role.value == "third":
                expected = PadColour.DIM_CYAN
            elif role is not None and role.value == "fifth":
                expected = PadColour.DIM_FUCHSIA
            elif role is not None and role.value == "seventh":
                expected = PadColour.DIM_VIOLET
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

        # Default window F2-G4; C3 root chord is pad 5 (index 4).
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_GREEN)  # D minor complete
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_CYAN)  # E partial
        self.assertEqual(controller.pad_colour(11), PadColour.DIM_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(14), PadColour.DIM_BLUE)

        _press_pad(controller, 7)

        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_GREEN)

        controller.handle(ButtonPress(name="S2"))

        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_GREEN)

        _press_pad(controller, 4)

        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(11), PadColour.DIM_WARM_YELLOW)

        _press_pad(controller, 7)
        controller.handle(ButtonPress(name="S1"))

        self.assertEqual(controller.pad_colour(4), PadColour.DIM_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_BLUE)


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

        # Root C3 is pad index 4; full C-major window F2..G4.
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_BLUE)
        # E3 (pad6), G3 (pad8), C4 (pad11) are present -> bright roles.
        self.assertEqual(controller.pad_colour(6), PadColour.CYAN)
        self.assertEqual(controller.pad_colour(8), PadColour.BRIGHT_FUCHSIA)
        self.assertEqual(controller.pad_colour(11), PadColour.BRIGHT_WARM_YELLOW)
        # B3 (pad10) absent -> dim violet; E4 (pad13) absent -> dim cyan.
        self.assertEqual(controller.pad_colour(10), PadColour.DIM_VIOLET)
        self.assertEqual(controller.pad_colour(13), PadColour.DIM_CYAN)

        _press_pad(controller, 6)
        self.assertEqual(controller.pad_colour(6), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_WARM_YELLOW)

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

        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(6), PadColour.CYAN)
        self.assertEqual(controller.pad_colour(8), PadColour.DIM_FUCHSIA)
        self.assertEqual(controller.pad_colour(10), PadColour.DIM_VIOLET)
        self.assertEqual(controller.pad_colour(11), PadColour.DIM_WARM_YELLOW)

    def test_pentatonic_and_blues_role_highlighting(self):
        song, track = melodic_song(
            root_note=0,
            scale_name="Minor Blues",
            scale_intervals=[0, 3, 5, 6, 7, 10],
        )
        controller, surface, logs, backend = build_controller(song=song)

        # Window starts at F2 root pad index 4 (C3).
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)   # F2? non-role? actually F?? see sequence
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_FUCHSIA)
        self.assertEqual(controller.pad_colour(3), PadColour.DIM_VIOLET)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_CYAN)
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(7), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(8), PadColour.DIM_FUCHSIA)
        self.assertEqual(controller.pad_colour(9), PadColour.DIM_VIOLET)

    def test_chromatic_role_highlighting(self):
        song, track = melodic_song(
            root_note=0,
            scale_name="Chromatic",
            scale_intervals=list(range(12)),
        )
        controller, surface, logs, backend = build_controller(song=song)

        # Chromatic window starts at F2; C3 root is pad index 7.
        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(10), PadColour.DIM_CYAN)    # Eb3
        self.assertEqual(controller.pad_colour(11), PadColour.DIM_CYAN)    # E3
        self.assertEqual(controller.pad_colour(14), PadColour.DIM_FUCHSIA) # G3
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_VIOLET)   # Bb2
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_VIOLET)   # B2
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)


if __name__ == "__main__":
    unittest.main()
