"""Controller event-seam tests for Tilt and Strum in Steps mode."""

import random
import unittest

from F1HidMain.backend import STEP_BEATS
from F1HidMain.feedback import PadColour
from F1HidMain.step_editing import ratchet_count_from_notes
from tests.fakes.humanization import NoDrawRng
from tests.test_f1hidmain_humanization_steps import (
    HumanizationStepsTestCase,
    make_melodic_song,
    note,
)


class StepsTiltTests(HumanizationStepsTestCase):
    def test_placed_chord_step_shapes_with_tilt_then_variation(self):
        song, track = make_melodic_song(clip_length=4.0)
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=6,
            strum_ms=0,
            rng=random.Random(2024),
        )
        self.enter_chord_steps()
        self.pad_tap(0)
        notes = sorted(self.clip_notes(track), key=lambda item: item.pitch)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in notes
            ],
            [(60, 0.0, 99), (64, 0.0, 95), (67, 0.0, 102)],
        )

    def test_negative_tilt_emphasizes_true_root_through_inversion(self):
        song, track = make_melodic_song(clip_length=4.0)
        self.make_controller(
            song,
            velocity_variation=0,
            voicing_tilt=-6,
            strum_ms=0,
            rng=NoDrawRng(),
        )
        # Enter Keys Chords, invert, then enter Steps.
        self.press("SHIFT")
        self.pad_press(3)
        self.pad_release(3)
        self.release("SHIFT")
        self.tap("TYPE")
        self.tap("S2")
        self.assertEqual(self.engine.chord_inversion, 1)
        self.tap("BROWSE")
        self.pad_tap(0)
        notes = sorted(self.clip_notes(track), key=lambda item: item.pitch)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6), n.velocity) for n in notes],
            [(64, 0.0, 94), (67, 0.0, 94), (72, 0.0, 100)],
        )

    def test_velocity_preset_applies_tilt_then_variation(self):
        song, track = make_melodic_song(
            clip_length=4.0,
            notes=[note(60, 0.0), note(64, 0.0), note(67, 0.0)],
        )
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=6,
            strum_ms=0,
            rng=random.Random(8),
        )
        self.enter_chord_steps()
        self.pad_press(0)
        self.arm_preset_parameter("S1")
        self.press("S1")
        self.release("S1")
        held = sorted(
            self.steps.held_step_notes, key=lambda item: item.pitch
        )
        self.assertEqual(
            [(n.pitch, n.velocity) for n in held],
            [(60, 25), (64, 27), (67, 33)],
        )
        self.assertEqual(self.controller.display_value, 32)
        self.pad_release(0)
        committed = sorted(
            self.clip_notes(track), key=lambda item: item.pitch
        )
        self.assertEqual(
            [(n.pitch, n.velocity) for n in committed],
            [(60, 25), (64, 27), (67, 33)],
        )

    def test_tilt_zero_leaves_chord_presets_untilted(self):
        song, track = make_melodic_song(clip_length=4.0)
        self.make_controller(
            song,
            velocity_variation=0,
            voicing_tilt=0,
            strum_ms=0,
            rng=NoDrawRng(),
        )
        self.enter_chord_steps()
        self.pad_tap(0)
        self.pad_press(0)
        self.arm_preset_parameter("S1")
        self.press("S1")
        self.release("S1")
        self.assertEqual(
            sorted(n.velocity for n in self.steps.held_step_notes),
            [32, 32, 32],
        )
        self.pad_release(0)

    def test_manual_velocity_edit_on_tilted_chord_is_exact(self):
        song, track = make_melodic_song(clip_length=4.0)
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=6,
            strum_ms=0,
            rng=random.Random(2024),
        )
        self.enter_chord_steps()
        self.pad_tap(0)
        self.pad_press(0)
        self.knob(0, 109)  # absolute K1 position -> exact 109
        self.assertEqual(
            sorted(n.velocity for n in self.steps.held_step_notes),
            [109, 109, 109],
        )
        self.pad_release(0)
        self.assertEqual(
            sorted(n.velocity for n in self.clip_notes(track)),
            [109, 109, 109],
        )


class StepsStrumTests(HumanizationStepsTestCase):
    def _place_chord_step(self, tempo=120.0, strum_ms=12, tilt=0, vel=0):
        song, track = make_melodic_song(clip_length=4.0)
        song.tempo = tempo
        self.make_controller(
            song,
            velocity_variation=vel,
            voicing_tilt=tilt,
            strum_ms=strum_ms,
            rng=NoDrawRng(),
        )
        self.enter_chord_steps()
        self.pad_tap(0)
        return song, track

    def test_chord_step_strums_low_to_high_at_current_tempo(self):
        _song, track = self._place_chord_step(tempo=120.0, strum_ms=12)
        notes = sorted(self.clip_notes(track), key=lambda item: item.pitch)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in notes],
            [(60, 0.0), (64, 0.024), (67, 0.048)],
        )
        self.assertEqual(self.surface.pad_colours[0], PadColour.STEP_MATCHED)

    def test_strum_placement_durations_fit_step_cell_and_step_two_stays_off(self):
        _song, track = self._place_chord_step(tempo=120.0, strum_ms=12)
        notes = sorted(self.clip_notes(track), key=lambda item: item.pitch)
        self.assertEqual(
            [
                (
                    n.pitch,
                    round(n.start_time, 6),
                    round(n.duration, 6),
                    round(n.start_time + n.duration, 6),
                )
                for n in notes
            ],
            [
                (60, 0.0, 0.25, 0.25),
                (64, 0.024, 0.226, 0.25),
                (67, 0.048, 0.202, 0.25),
            ],
        )
        self.assertEqual(self.surface.pad_colours[0], PadColour.STEP_MATCHED)
        self.assertEqual(self.surface.pad_colours[1], PadColour.OFF)

    def test_gate_one_step_trims_delayed_notes_and_long_gate_continues(self):
        _song, track = self._place_chord_step(tempo=120.0, strum_ms=12)
        self.pad_press(0)
        self.arm_preset_parameter("S2")  # Gate
        self.press("S2")  # Gate 2 steps: intentional continuation
        self.release("S2")
        self.assertEqual(self.controller.display_value, 2)
        self.assertEqual(
            sorted(
                (round(n.duration, 6) for n in self.steps.held_step_notes)
            ),
            [0.5, 0.5, 0.5],
        )
        self.press("S1")  # Gate 1 step: fit all notes to the cell
        self.release("S1")
        self.assertEqual(self.controller.display_value, 1)
        held = sorted(
            self.steps.held_step_notes, key=lambda item: item.pitch
        )
        self.assertEqual(
            [
                round(n.start_time + n.duration, 6)
                for n in held
            ],
            [0.25, 0.25, 0.25],
        )
        self.pad_release(0)
        committed = sorted(
            self.clip_notes(track), key=lambda item: item.pitch
        )
        self.assertEqual(
            [round(n.duration, 6) for n in committed],
            [0.25, 0.226, 0.202],
        )
        self.assertEqual(self.surface.pad_colours[1], PadColour.OFF)

    def test_long_gate_keeps_intentional_continuation_cell(self):
        _song, track = self._place_chord_step(tempo=120.0, strum_ms=12)
        self.pad_press(0)
        self.arm_preset_parameter("S2")  # Gate
        self.press("S2")  # Gate 2 steps
        self.release("S2")
        self.pad_release(0)
        self.assertEqual(
            sorted(round(n.duration, 6) for n in self.clip_notes(track)),
            [0.5, 0.5, 0.5],
        )
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_MATCHED_LOW,
        )

    def test_strum_conversion_uses_placement_tempo(self):
        _song, track = self._place_chord_step(tempo=90.0, strum_ms=12)
        notes = sorted(self.clip_notes(track), key=lambda item: item.pitch)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in notes],
            [(60, 0.0), (64, 0.018), (67, 0.036)],
        )

    def test_strum_spread_is_capped_inside_step_at_fast_tempo(self):
        _song, track = self._place_chord_step(tempo=360.0, strum_ms=25)
        notes = sorted(self.clip_notes(track), key=lambda item: item.pitch)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in notes],
            [(60, 0.0), (64, 0.09375), (67, 0.1875)],
        )
        self.assertLess(notes[-1].start_time, STEP_BEATS - 1e-3)

    def test_zero_strum_writes_exact_step_start(self):
        _song, track = self._place_chord_step(tempo=120.0, strum_ms=0)
        notes = sorted(self.clip_notes(track), key=lambda item: item.pitch)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in notes],
            [(60, 0.0), (64, 0.0), (67, 0.0)],
        )

    def test_strum_and_tilt_and_velocity_compose_at_placement(self):
        song, track = make_melodic_song(clip_length=4.0)
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=6,
            strum_ms=12,
            rng=random.Random(2024),
        )
        self.enter_chord_steps()
        self.pad_tap(0)
        notes = sorted(self.clip_notes(track), key=lambda item: item.pitch)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in notes
            ],
            [(60, 0.0, 99), (64, 0.024, 95), (67, 0.048, 102)],
        )

    def test_nudge_limit_keeps_strummed_chord_inside_step(self):
        _song, track = self._place_chord_step(tempo=120.0, strum_ms=12)
        self.pad_press(0)
        self.arm_preset_parameter("S3")  # Nudge
        self.press("S4")
        self.release("S4")
        # Spread 0.048 leaves max nudge 80% inside the step window.
        self.assertEqual(self.controller.display_value, 80)
        self.assertIn("Nudge 80%", self.last_status())
        starts = sorted(
            round(n.start_time, 6) for n in self.steps.held_step_notes
        )
        self.assertEqual(starts, [0.2, 0.224, 0.248])
        self.assertLess(starts[-1], STEP_BEATS - 1e-3)
        self.pad_release(0)
        committed = sorted(
            round(n.start_time, 6)
            for n in sorted(
                self.clip_notes(track), key=lambda item: item.pitch
            )
        )
        self.assertEqual(committed, [0.2, 0.224, 0.248])

    def test_ratchet_preserves_strum_offsets_and_round_trips(self):
        _song, track = self._place_chord_step(tempo=120.0, strum_ms=12)
        self.pad_press(0)
        self.arm_preset_parameter("S4")  # Ratchet
        self.press("S2")  # 2x
        self.release("S2")
        held = sorted(
            self.steps.held_step_notes,
            key=lambda item: (item.pitch, item.start_time),
        )
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6))
                for n in held
            ],
            [
                (60, 0.0), (60, 0.125),
                (64, 0.024), (64, 0.149),
                (67, 0.048), (67, 0.173),
            ],
        )
        self.assertEqual(ratchet_count_from_notes(held, 0), 2)
        self.pad_release(0)
        committed = sorted(
            self.clip_notes(track),
            key=lambda item: (item.pitch, item.start_time),
        )
        self.assertEqual(ratchet_count_from_notes(committed, 0), 2)
        self.assertEqual(
            [round(n.start_time, 6) for n in committed],
            [0.0, 0.125, 0.024, 0.149, 0.048, 0.173],
        )
        for note in committed:
            self.assertLessEqual(
                note.start_time + note.duration, STEP_BEATS + 1e-6
            )
        self.assertEqual(self.surface.pad_colours[1], PadColour.OFF)

    def test_ratchet_scales_strum_offsets_when_repeats_would_spill(self):
        _song, track = self._place_chord_step(tempo=360.0, strum_ms=25)
        self.pad_press(0)
        self.arm_preset_parameter("S4")  # Ratchet
        self.press("S2")  # 2x
        self.release("S2")
        held = sorted(
            self.steps.held_step_notes,
            key=lambda item: (item.pitch, item.start_time),
        )
        # Raw offsets 0/0.09375/0.1875 are scaled to 0/0.0615/0.123 so
        # the second repeat of the top note stays at 0.248 < 0.25.
        self.assertEqual(
            [round(n.start_time, 6) for n in held],
            [0.0, 0.125, 0.0615, 0.1865, 0.123, 0.248],
        )
        self.assertEqual(ratchet_count_from_notes(held, 0), 2)
        self.pad_release(0)
        for note in self.clip_notes(track):
            self.assertLessEqual(
                note.start_time + note.duration, STEP_BEATS + 1e-6
            )
        self.assertEqual(self.surface.pad_colours[1], PadColour.OFF)

    def test_gate_and_pitch_edits_preserve_strum_offsets(self):
        _song, track = self._place_chord_step(tempo=120.0, strum_ms=12)
        self.pad_press(0)
        self.knob(1, 73)  # absolute K2 position -> Gate 2 steps
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.5
        )
        self.assertEqual(
            [round(n.start_time, 6) for n in sorted(
                self.steps.held_step_notes, key=lambda n: n.pitch
            )],
            [0.0, 0.024, 0.048],
        )
        self.encoder(1)  # Pitch transpose preserves offsets
        self.assertEqual(
            [round(n.start_time, 6) for n in sorted(
                self.steps.held_step_notes, key=lambda n: n.pitch
            )],
            [0.0, 0.024, 0.048],
        )
        self.pad_release(0)

    def test_new_strummed_chord_long_note_preserves_offsets(self):
        song, track = make_melodic_song()
        self.make_controller(
            song,
            velocity_variation=0,
            voicing_tilt=0,
            strum_ms=12,
            rng=NoDrawRng(),
        )
        self.enter_chord_steps()
        self.pad_press(0)
        self.pad_press(1)
        self.pad_release(1)
        self.pad_release(0)
        notes = sorted(self.clip_notes(track), key=lambda item: item.pitch)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), round(n.duration, 6))
                for n in notes
            ],
            [
                (60, 0.0, 0.5),
                (64, 0.024, 0.5),
                (67, 0.048, 0.5),
            ],
        )

    def test_long_note_and_page_copy_preserve_strum_offsets(self):
        _song, track = self._place_chord_step(tempo=120.0, strum_ms=12)
        clip = track.clip_slots[0].clip
        # Long note gesture on the strummed step start (steps 1-2).
        self.pad_press(0)
        self.pad_press(1)
        self.pad_release(1)
        self.pad_release(0)
        notes = sorted(
            self.clip_notes(track), key=lambda item: item.pitch
        )
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), round(n.duration, 6))
                for n in notes
            ],
            [
                (60, 0.0, 0.5),
                (64, 0.024, 0.5),
                (67, 0.048, 0.5),
            ],
        )
        # Extend to 2 pages, copy page 1 to page 2; offsets copy as-is.
        self.press("S1")
        self.encoder(1)
        self.release("S1")
        before_copy = list(clip.notes)
        self.song.push_undo(
            lambda: setattr(clip, "notes", list(before_copy))
        )
        self.press("S1")
        self.tap("ENCODER_PUSH")
        self.release("S1")
        copied = sorted(
            self.clip_notes(track),
            key=lambda item: (item.pitch, item.start_time),
        )
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6))
                for n in copied
            ],
            [
                (60, 0.0), (60, 4.0),
                (64, 0.024), (64, 4.024),
                (67, 0.048), (67, 4.048),
            ],
        )


class DrumStepsHumanizationIsolationTests(HumanizationStepsTestCase):
    def test_drum_step_placement_ignores_tilt_and_strum(self):
        from tests.test_f1hidmain_humanization_steps import make_drum_song

        song, track = make_drum_song(
            populated=(36, 38), clip_length=4.0
        )
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=6,
            strum_ms=12,
            rng=random.Random(2024),
        )
        self.enter_steps()
        self.pad_tap(0)
        notes = self.clip_notes(track)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6), n.velocity) for n in notes],
            [(36, 0.0, 105)],
        )


if __name__ == "__main__":
    unittest.main()
