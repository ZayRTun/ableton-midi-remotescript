"""Controller event-seam tests for Velocity Variation in Steps mode (38).

Drives HidController with fake Live clips, fake surface and seeded RNG.
Newly placed steps (including chord notes and Drum voice retarget drafts)
take humanized velocities from the HumanizationEngine relative to
PAD_VELOCITY; S1-S4 velocity presets humanize relative to each preset level
and re-apply with fresh draws; manual K1 velocity edits stay exact; and the
step grid, matching, clearing, copy and undo machinery is unchanged.
"""

import random
import unittest

from F1HidMain.backend import STEP_BEATS, ClipNote, LomLiveBackend
from F1HidMain.controller import HidController
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    KnobValue,
    PadPress,
    PadRelease,
)
from F1HidMain.feedback import PadColour
from F1HidMain.settings import SettingsStore
from F1HidMain.sequencer_state import PAD_VELOCITY
from F1HidMain.step_editing import (
    HeldStepTarget,
    StepParameter,
    apply_held_step_preset,
)
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.humanization import NoDrawRng
from tests.fakes.live import (
    FakeDevice,
    FakeDeviceParameter,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)


def make_melodic_song(clip_length=None, notes=None):
    device = FakeDevice(
        name="Drift",
        parameters=[
            FakeDeviceParameter(
                name="P%d" % index, value=0.5, min=0.0, max=1.0
            )
            for index in range(8)
        ],
    )
    track = FakeTrack(
        name="Synth", devices=[device], clip_slots_count=1
    )
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=0,
        scale_name="Major",
        scale_intervals=(0, 2, 4, 5, 7, 9, 11),
    )
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes(
                {"notes": list(notes)}
            )
    return song, track


def make_drum_song(populated=(36, 37, 38), clip_length=None, notes=None):
    rack = make_drum_rack(populated)
    track = FakeTrack(name="Drums", devices=[rack], clip_slots_count=1)
    song = FakeSong(tracks=[track])
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes(
                {"notes": list(notes)}
            )
    return song, track


def note(pitch, start, duration=0.25, velocity=100):
    return {
        "pitch": pitch,
        "start_time": start,
        "duration": duration,
        "velocity": velocity,
    }


class HumanizationStepsTestCase(unittest.TestCase):
    def make_controller(
        self,
        song,
        velocity_variation=8,
        voicing_tilt=0,
        strum_ms=0,
        rng=None,
        backend=None,
    ):
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = FakeClock()
        self.settings = SettingsStore(path=None)
        self.settings.set("VEL", velocity_variation)
        self.settings.set("TILT", voicing_tilt)
        self.settings.set("STRM", strum_ms)
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
            settings=self.settings,
            rng=rng,
        )
        return self.controller

    @property
    def steps(self):
        return self.controller._handlers["SEQUENCER"]._steps

    @property
    def engine(self):
        return self.controller._handlers["SEQUENCER"]._model

    def enter_steps(self):
        self.press("SHIFT")
        self.pad_press(3)
        self.pad_release(3)
        self.release("SHIFT")
        self.tap("BROWSE")
        self.assertEqual(self.controller.active_layer, "SEQUENCER")

    def enter_chord_steps(self):
        self.press("SHIFT")
        self.pad_press(3)
        self.pad_release(3)
        self.release("SHIFT")
        self.tap("TYPE")
        self.tap("BROWSE")
        self.assertEqual(self.controller.active_layer, "SEQUENCER")

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def pad_press(self, hardware_index):
        self.controller.handle(PadPress(index=hardware_index))

    def pad_release(self, hardware_index):
        self.controller.handle(PadRelease(index=hardware_index))

    def pad_tap(self, hardware_index):
        self.pad_press(hardware_index)
        self.pad_release(hardware_index)

    def encoder(self, delta):
        self.controller.handle(EncoderDelta(delta=delta))

    def knob(self, index, cc):
        self.controller.handle(
            KnobValue(index=index, value=int(cc) << 7)
        )

    def arm_preset_parameter(self, s_name):
        self.press("TYPE")
        self.press(s_name)
        self.release(s_name)
        self.release("TYPE")

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def clip_notes(self, track):
        slot = track.clip_slots[0]
        return list(slot.clip.notes) if slot.has_clip else []


class StepsPlacementVelocityVariationTests(HumanizationStepsTestCase):
    def test_placed_steps_use_humanized_velocity_with_fixed_seed(self):
        song, track = make_melodic_song(clip_length=4.0)
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_steps()

        self.pad_tap(0)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in self.clip_notes(track)
            ],
            [(60, 0.0, STEP_BEATS, 105)],
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )

        # A second placement draws the next independent offset (base 100).
        self.pad_tap(1)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in self.clip_notes(track)
            ],
            [(60, 0.0, 105), (60, STEP_BEATS, 101)],
        )

    def test_placed_chord_step_varies_each_note_independently(self):
        song, track = make_melodic_song(clip_length=4.0)
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_chord_steps()

        self.pad_tap(0)
        notes = sorted(
            self.clip_notes(track), key=lambda item: item.pitch
        )
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6), n.velocity) for n in notes],
            [(60, 0.0, 105), (64, 0.0, 101), (67, 0.0, 102)],
        )

    def test_drum_voice_retarget_new_draft_uses_humanized_velocity(self):
        song, track = make_drum_song(
            populated=(36, 37, 38),
            clip_length=4.0,
            notes=[note(36, 0.0, velocity=100)],
        )
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_steps()
        self.assertEqual(self.engine.active_selection.drum_note, 36)

        self.pad_press(0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in self.steps.held_step_notes],
            [(36, 100)],
        )
        self.encoder(2)  # cycle 36 -> 38, creating a new Drum draft note
        self.assertEqual(
            self.engine.active_selection.drum_note, 38
        )
        self.assertEqual(
            [(n.pitch, n.velocity) for n in self.steps.held_step_notes],
            [(38, 105)],
        )
        self.pad_release(0)
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in self.clip_notes(track)
            ),
            [(36, 0.0, 100), (38, 0.0, 105)],
        )

    def test_zero_velocity_variation_writes_exact_default_without_draws(self):
        song, track = make_melodic_song(clip_length=4.0)
        rng = NoDrawRng()
        self.make_controller(song, velocity_variation=0, rng=rng)
        self.enter_steps()

        self.pad_press(0)
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes],
            [PAD_VELOCITY],
        )
        self.pad_release(0)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in self.clip_notes(track)
            ],
            [(60, 0.0, 100)],
        )

        # Velocity presets also stay exact with VEL off and draw nothing.
        self.pad_press(0)
        self.press("S1")
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [32]
        )
        self.release("S1")
        self.pad_release(0)
        self.assertEqual(
            [n.velocity for n in self.clip_notes(track)], [32]
        )
        self.assertEqual(rng.calls, 0)
class StepsPresetVelocityVariationTests(HumanizationStepsTestCase):
    def test_s_velocity_presets_humanize_relative_to_preset_level(self):
        song, track = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0, velocity=100)]
        )
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(8)
        )
        self.enter_steps()
        self.pad_press(0)
        for name, nominal, humanized in (
            ("S1", 32, 31),
            ("S2", 64, 66),
            ("S3", 96, 99),
            ("S4", 127, 126),
        ):
            self.press(name)
            self.assertEqual(
                [n.velocity for n in self.steps.held_step_notes],
                [humanized],
            )
            self.assertEqual(
                [n.velocity for n in self.clip_notes(track)], [100]
            )
            self.assertEqual(self.controller.display_value, nominal)
            self.assertIn("Velocity %d" % nominal, self.last_status())
            self.release(name)
        self.pad_release(0)
        self.assertEqual(
            [n.velocity for n in self.clip_notes(track)], [126]
        )

    def test_reapplying_same_preset_draws_fresh_values_and_commits(self):
        # The step already sits at the nominal S1 level (32); the first
        # humanized re-apply must still change and commit the notes.
        song, track = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0, velocity=32)]
        )
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(8)
        )
        self.enter_steps()

        self.pad_press(0)
        self.press("S1")
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [31]
        )
        self.assertEqual(self.controller.display_value, 32)
        self.assertIn("Velocity 32", self.last_status())
        self.release("S1")
        self.assertEqual([n.velocity for n in self.clip_notes(track)], [32])

        # Re-applying the same S-preset draws the next fresh random value.
        self.press("S1")
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [34]
        )
        self.assertEqual(self.controller.display_value, 32)
        self.assertIn("Velocity 32", self.last_status())
        self.release("S1")
        self.pad_release(0)
        self.assertEqual([n.velocity for n in self.clip_notes(track)], [34])

        # Re-applying after the commit also draws a fresh value.
        self.pad_press(0)
        self.press("S1")
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [33]
        )
        self.release("S1")
        self.pad_release(0)
        self.assertEqual([n.velocity for n in self.clip_notes(track)], [33])

    def test_gate_preset_reapply_does_not_canonicalize_matching_gate(self):
        # Duration 0.24 maps to Gate 1 (clamped tolerance) but is not the
        # canonical 0.25 step duration; re-applying the Gate 1 preset must
        # report no change and leave the clip note untouched.
        song, track = make_melodic_song(
            clip_length=4.0,
            notes=[note(60, 0.0, duration=0.24, velocity=100)],
        )
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(8)
        )
        self.enter_steps()
        self.arm_preset_parameter("S2")

        self.pad_press(0)
        self.press("S1")
        self.assertEqual(self.controller.display_value, 1)
        self.assertIn("Gate 1 step", self.last_status())
        self.release("S1")
        self.pad_release(0)

        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration)
                for n in self.clip_notes(track)
            ],
            [(60, 0.0, 0.24)],
        )

    def test_velocity_preset_on_ratcheted_step_humanizes_each_ramp_hit(self):
        song, track = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0, velocity=100)]
        )
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_steps()
        self.pad_press(0)

        self.arm_preset_parameter("S4")
        self.press("S4")
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes],
            [100, 83, 67, 50],
        )
        self.release("S4")

        self.arm_preset_parameter("S1")
        self.press("S3")
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes],
            [101, 81, 65, 49],
        )
        self.assertEqual(self.controller.display_value, 96)
        self.assertIn("Velocity 96", self.last_status())
        self.release("S3")
        self.pad_release(0)

        self.assertEqual(
            [
                (round(n.start_time, 4), n.velocity)
                for n in sorted(
                    self.clip_notes(track), key=lambda item: item.start_time
                )
            ],
            [
                (0.0, 101),
                (0.0625, 81),
                (0.125, 65),
                (0.1875, 49),
            ],
        )
class StepsManualVelocityEditTests(HumanizationStepsTestCase):
    def test_k1_manual_edit_after_humanized_placement_is_exact(self):
        song, track = make_melodic_song(clip_length=4.0)
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_steps()

        self.pad_press(0)
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [105]
        )
        self.knob(0, 64)  # seed physical position, no jump
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [105]
        )
        self.knob(0, 74)  # +10 CC -> exact dialed 115
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [115]
        )
        self.pad_release(0)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in self.clip_notes(track)
            ],
            [(60, 0.0, 115)],
        )
        # Manual edit/commit drew nothing: next placement uses the next draw.
        self.pad_tap(1)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in self.clip_notes(track)
            ],
            [(60, 0.0, 115), (60, STEP_BEATS, 101)],
        )

    def test_k1_manual_edit_on_existing_humanized_step_is_exact(self):
        song, track = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0, velocity=105)]
        )
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_steps()

        self.pad_press(0)
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [105]
        )
        self.knob(0, 64)  # seed physical position
        self.knob(0, 44)  # -20 CC -> exact dialed 85
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [85]
        )
        self.pad_release(0)
        self.assertEqual([n.velocity for n in self.clip_notes(track)], [85])
        # Editing drew nothing: a new placement gets the first seeded draw.
        self.pad_tap(1)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in sorted(
                    self.clip_notes(track), key=lambda item: item.start_time
                )
            ],
            [(60, 0.0, 85), (60, STEP_BEATS, 105)],
        )

    def test_unrelated_step_edit_keeps_baked_velocity_without_reroll(self):
        song, track = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0, velocity=90)]
        )
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_steps()

        self.pad_press(0)
        self.knob(1, 100)  # seed Gate position
        self.knob(1, 101)  # Gate +1 -> 2 steps
        self.assertEqual(
            [(n.velocity, n.duration) for n in self.steps.held_step_notes],
            [(90, 0.5)],
        )
        self.pad_release(0)
        self.assertEqual(
            [(n.velocity, n.duration) for n in self.clip_notes(track)],
            [(90, 0.5)],
        )
        # Validation: new placement consumes the first seeded draw (105).
        self.pad_tap(1)
        self.assertEqual(
            [
                (n.velocity, round(n.start_time, 6))
                for n in sorted(
                    self.clip_notes(track), key=lambda item: item.start_time
                )
            ],
            [(90, 0.0), (105, STEP_BEATS)],
        )

    def test_k1_manual_edit_on_ratcheted_step_keeps_deterministic_ramp(self):
        song, track = make_melodic_song(
            clip_length=4.0,
            notes=[note(60, 0.0, velocity=96)],
        )
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_steps()
        self.pad_press(0)
        self.arm_preset_parameter("S4")
        self.press("S4")  # Ratchet 4x: 4 hits with descending ramp
        self.release("S4")
        self.assertEqual(len(self.steps.held_step_notes), 4)

        self.knob(0, 64)  # seed K1 physical position
        self.knob(0, 74)  # +10 CC -> exact dialed base 106
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes],
            [106, 88, 71, 53],
        )
        self.pad_release(0)
        self.assertEqual(
            [
                (round(n.start_time, 4), n.velocity)
                for n in sorted(
                    self.clip_notes(track), key=lambda item: item.start_time
                )
            ],
            [
                (0.0, 106),
                (0.0625, 88),
                (0.125, 71),
                (0.1875, 53),
            ],
        )
        # Manual ratchet edit drew nothing: next placement gets draw 1.
        self.pad_tap(1)
        placed = sorted(
            self.clip_notes(track),
            key=lambda item: item.start_time,
        )
        self.assertEqual(
            (
                placed[-1].pitch,
                round(placed[-1].start_time, 4),
                placed[-1].velocity,
            ),
            (60, STEP_BEATS, 105),
        )


class StepsGridInvariantWithVariationTests(HumanizationStepsTestCase):
    def test_placement_matching_clear_undo_copy_and_grid_unchanged(self):
        song, track = make_melodic_song(clip_length=4.0)
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_steps()
        clip = track.clip_slots[0].clip

        self.pad_tap(0)
        self.pad_tap(1)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.duration, n.velocity)
                for n in sorted(
                    self.clip_notes(track), key=lambda item: item.start_time
                )
            ],
            [
                (60, 0.0, STEP_BEATS, 105),
                (60, STEP_BEATS, STEP_BEATS, 101),
            ],
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.STEP_MATCHED
        )

        # Step matching still finds the varied-velocity step.
        self.pad_press(0)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in self.steps.held_step_notes
            ],
            [(60, 0.0, 105)],
        )
        # Releasing without interaction clears; REVERSE restores exact notes.
        before_clear = list(self.clip_notes(track))
        song.push_undo(
            lambda: setattr(clip, "notes", list(before_clear))
        )
        self.pad_release(0)
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in self.clip_notes(track)
            ],
            [(60, STEP_BEATS, 101)],
        )
        self.assertEqual(
            self.last_status(),
            "F1: Step 1 cleared — REVERSE to restore",
        )
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[-1].mutations],
            ["remove_notes"],
        )
        self.tap("REVERSE")
        self.assertEqual(self.last_status(), "F1: Undo")
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in sorted(
                    self.clip_notes(track), key=lambda item: item.start_time
                )
            ],
            [(60, 0.0, 105), (60, STEP_BEATS, 101)],
        )

        # Extend to page 2 and copy P1 into P2: baked velocities are copied
        # as-is and no new random values are drawn.
        self.press("S1")
        self.encoder(1)
        self.release("S1")
        self.assertEqual(self.steps.sequence_steps, 32)
        before_copy = list(self.clip_notes(track))
        song.push_undo(
            lambda: setattr(clip, "notes", list(before_copy))
        )
        self.press("S1")
        self.tap("ENCODER_PUSH")
        self.release("S1")
        self.assertEqual(self.last_status(), "F1: Copied P1 into P2")
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in sorted(
                    self.clip_notes(track), key=lambda item: item.start_time
                )
            ],
            [
                (60, 0.0, 105),
                (60, 0.25, 101),
                (60, 4.0, 105),
                (60, 4.25, 101),
            ],
        )
        self.tap("REVERSE")
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6), n.velocity)
                for n in sorted(
                    self.clip_notes(track), key=lambda item: item.start_time
                )
            ],
            [(60, 0.0, 105), (60, 0.25, 101)],
        )
        self.pad_tap(2)
        placed = sorted(
            self.clip_notes(track),
            key=lambda item: (item.start_time, item.pitch),
        )
        self.assertEqual(
            (
                placed[2].pitch,
                round(placed[2].start_time, 6),
                placed[2].velocity,
            ),
            (60, 0.5, 102),
        )


class StepPresetChangeDetectionTests(unittest.TestCase):
    def test_gate_preset_with_matching_value_reports_unchanged(self):
        notes = (
            ClipNote(
                pitch=60, start_time=0.0, duration=0.24, velocity=100
            ),
        )
        target = HeldStepTarget(step_index=0, notes=notes, root_pitch=60)
        edit = apply_held_step_preset(
            StepParameter.GATE, target, 0, None
        )
        self.assertEqual((edit.value, edit.previous_value), (1, 1))
        self.assertFalse(edit.changed)

    def test_nudge_preset_with_matching_value_reports_unchanged(self):
        notes = (
            ClipNote(
                pitch=60, start_time=0.0004, duration=0.25, velocity=100
            ),
        )
        target = HeldStepTarget(step_index=0, notes=notes, root_pitch=60)
        edit = apply_held_step_preset(
            StepParameter.NUDGE, target, 0, None
        )
        self.assertEqual((edit.value, edit.previous_value), (0, 0))
        self.assertFalse(edit.changed)

    def test_velocity_preset_without_humanizer_uses_value_change_detection(self):
        notes = (
            ClipNote(
                pitch=60, start_time=0.0, duration=0.25, velocity=32
            ),
        )
        target = HeldStepTarget(step_index=0, notes=notes, root_pitch=60)
        edit = apply_held_step_preset(
            StepParameter.VELOCITY, target, 0, None
        )
        self.assertEqual((edit.value, edit.previous_value), (32, 32))
        self.assertFalse(edit.changed)


if __name__ == "__main__":
    unittest.main()
