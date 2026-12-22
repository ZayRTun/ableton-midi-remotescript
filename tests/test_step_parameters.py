import unittest

from F1Main import control_map
from F1Main.backend import STEP_BEATS, TrackMode
from F1Main.controller import (
    MISSING_BRIDGE_MESSAGE,
    STEP_EDIT_FAILED_MESSAGE,
)
from F1Main.events import ButtonPress, ButtonRelease, EncoderDelta, PadPress, PadRelease, Refresh
from F1Main.feedback import PadColour
from F1Main.step_editing import (
    StepParameter,
    ratchet_count_from_notes,
)
from F1Main.midi_translation import translate_cc
from tests.fakes.live import (
    FakeDevice,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import build_controller, drum_song, melodic_song


def enter_steps(controller):
    controller.handle(ButtonPress(name="BROWSE"))


def press_size(controller, times):
    for _ in range(times):
        controller.handle(ButtonPress(name="SIZE"))


def seed_notes(track, specs):
    slot = track.clip_slots[0]
    if not slot.has_clip:
        slot.create_clip(4.0)
    slot.clip.add_new_notes({"notes": specs})
    return slot.clip


def clip_notes(track):
    slot = track.clip_slots[0]
    if not slot.has_clip:
        return []
    return list(slot.clip.notes)


def notes_at_step(track, step_index):
    start = step_index * STEP_BEATS
    return [
        note
        for note in clip_notes(track)
        if start - 1e-3 <= note.start_time < start + STEP_BEATS - 1e-3
    ]


def live_notes_at_step(controller, track, step_index):
    """Draft notes for the held step, otherwise committed clip notes."""
    start = step_index * STEP_BEATS
    if controller.held_step_index is not None:
        held = [
            note
            for note in controller.held_step_notes
            if start - 1e-3
            <= note.start_time
            < start + STEP_BEATS - 1e-3
        ]
        if held:
            return held
    return notes_at_step(track, step_index)


DRUM_ARMED_PRESSES = {
    "velocity": 0,
    "gate": 1,
    "ratchet": 2,
    "ratchet_decay": 3,
    "nudge": 4,
}
MELODIC_ARMED_PRESSES = {
    "velocity": 4,
    "gate": 5,
    "pitch": 0,
    "ratchet": 1,
    "ratchet_decay": 2,
    "nudge": 3,
}


def setup_mode(mode):
    if mode == "drum":
        song, track = drum_song(populated=(36, 38))
        return song, track, False
    song, track = melodic_song(root_note=0)
    return song, track, mode == "chords"


def prepare_picker(controller, chords):
    if chords:
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))


class SizeParameterCycleTests(unittest.TestCase):
    def test_melodic_notes_size_cycles_with_ratchet_and_decay_codes(self):
        song, track = melodic_song()
        controller, surface, logs, backend = build_controller(song=song)

        codes = []
        for _ in range(6):
            controller.handle(ButtonPress(name="SIZE"))
            codes.append(controller.display_value)

        self.assertEqual(codes, [5, 6, 4, 1, 2, 3])
        self.assertEqual(surface.displays, [5, 6, 4, 1, 2, 3])

    def test_melodic_chords_size_cycles_same_order(self):
        song, track = melodic_song()
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        codes = []
        for _ in range(6):
            controller.handle(ButtonPress(name="SIZE"))
            codes.append(controller.display_value)

        self.assertEqual(codes, [5, 6, 4, 1, 2, 3])

    def test_drum_size_cycles_with_ratchet_and_decay_skipping_pitch(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(song=song)

        codes = []
        for _ in range(5):
            controller.handle(ButtonPress(name="SIZE"))
            codes.append(controller.display_value)

        self.assertEqual(codes, [2, 5, 6, 4, 1])
        self.assertEqual(surface.displays, [2, 5, 6, 4, 1])

    def test_changing_armed_parameter_never_rewrites_existing_steps(self):
        for mode in ("drum", "melodic_notes", "chords"):
            with self.subTest(mode=mode):
                song, track, chords = setup_mode(mode)
                seed_notes(
                    track,
                    [
                        {
                            "pitch": 61,
                            "start_time": 0.25,
                            "duration": 0.5,
                            "velocity": 90,
                        }
                    ],
                )
                controller, surface, logs, backend = build_controller(song=song)
                prepare_picker(controller, chords)
                enter_steps(controller)
                before = [
                    (n.pitch, n.start_time, n.duration, n.velocity)
                    for n in clip_notes(track)
                ]

                press_size(controller, 5)

                after = [
                    (n.pitch, n.start_time, n.duration, n.velocity)
                    for n in clip_notes(track)
                ]
                self.assertEqual(after, before)


class StepEditingDefaultsTests(unittest.TestCase):
    def test_new_step_notes_default_to_velocity_100_gate_1_and_nudge_0(self):
        expected_pitches = {
            "drum": [36],
            "melodic_notes": [60],
            "chords": [60, 64, 67],
        }
        for mode in ("drum", "melodic_notes", "chords"):
            with self.subTest(mode=mode):
                song, track, chords = setup_mode(mode)
                bridge = FakeNoteBridge()
                controller, surface, logs, backend = build_controller(
                    song=song, bridge=bridge
                )
                prepare_picker(controller, chords)
                enter_steps(controller)

                controller.handle(PadPress(index=2))

                notes = live_notes_at_step(controller, track, 2)
                self.assertEqual(
                    [n.pitch for n in notes], expected_pitches[mode]
                )
                for note in notes:
                    self.assertEqual(note.start_time, 0.5)
                    self.assertEqual(note.duration, 0.25)
                    self.assertEqual(note.velocity, 100)

    def test_default_armed_parameter_depends_on_track_mode(self):
        expected = {
            "drum": StepParameter.VELOCITY,
            "melodic_notes": StepParameter.PITCH,
            "chords": StepParameter.PITCH,
        }
        for mode in ("drum", "melodic_notes", "chords"):
            with self.subTest(mode=mode):
                song, track, chords = setup_mode(mode)
                bridge = FakeNoteBridge()
                controller, surface, logs, backend = build_controller(
                    song=song, bridge=bridge
                )
                prepare_picker(controller, chords)
                enter_steps(controller)
                self.assertEqual(controller.armed_step_parameter, expected[mode])

                controller.handle(PadPress(index=1))
                controller.handle(EncoderDelta(delta=1))

                notes = live_notes_at_step(controller, track, 1)
                self.assertTrue(notes)
                if mode == "drum":
                    self.assertTrue(
                        all(note.velocity == 101 for note in notes)
                    )
                    self.assertEqual(controller.display_value, 101)
                else:
                    self.assertEqual(
                        [note.pitch for note in notes],
                        [62, 65, 69] if mode == "chords" else [62],
                    )
                    self.assertEqual(controller.display_value, 2)

    def test_armed_parameter_resets_when_track_type_changes(self):
        drum_track = FakeTrack(
            name="Drums",
            devices=[make_drum_rack((36, 38))],
            clip_slots_count=1,
        )
        melodic_track = FakeTrack(
            name="Synth",
            devices=[FakeDevice(name="Drift")],
            clip_slots_count=1,
        )
        song = FakeSong(tracks=[drum_track, melodic_track], root_note=0)
        song.select_track(drum_track)
        controller, surface, logs, backend = build_controller(song=song)
        self.assertEqual(
            controller.armed_step_parameter, StepParameter.VELOCITY
        )
        press_size(controller, 1)
        self.assertEqual(controller.armed_step_parameter, StepParameter.GATE)

        song.select_track(melodic_track)
        controller.handle(Refresh())
        self.assertEqual(
            controller.armed_step_parameter, StepParameter.PITCH
        )
        press_size(controller, 1)
        self.assertEqual(
            controller.armed_step_parameter, StepParameter.RATCHET
        )

        song.select_track(drum_track)
        controller.handle(Refresh())
        self.assertEqual(
            controller.armed_step_parameter, StepParameter.VELOCITY
        )


class VelocityParameterTests(unittest.TestCase):
    def test_drum_velocity_edits_held_step_and_clamps_0_to_127(self):
        song, track = drum_song()
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))

        self.assertEqual(live_notes_at_step(controller, track, 0)[0].velocity, 101)
        self.assertEqual(controller.display_value, 101)
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)

        controller.handle(EncoderDelta(delta=100))
        self.assertEqual(live_notes_at_step(controller, track, 0)[0].velocity, 127)
        self.assertEqual(controller.display_value, 127)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(live_notes_at_step(controller, track, 0)[0].velocity, 127)
        self.assertEqual(controller.display_value, 127)

        controller.handle(EncoderDelta(delta=-200))
        self.assertEqual(live_notes_at_step(controller, track, 0)[0].velocity, 0)
        self.assertEqual(controller.display_value, 0)

        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(live_notes_at_step(controller, track, 0)[0].velocity, 0)
        self.assertEqual(controller.display_value, 0)
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)

        controller.handle(PadRelease(index=0))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

    def test_melodic_notes_velocity_edits_only_held_step(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.25,
                    "duration": 0.25,
                    "velocity": 80,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["velocity"])

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=-5))

        stepped = live_notes_at_step(controller, track, 0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in stepped], [(60, 95)]
        )
        self.assertEqual(controller.display_value, 95)
        other = live_notes_at_step(controller, track, 1)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in other], [(60, 80)]
        )

    def test_chords_velocity_updates_all_tones_and_leaves_other_steps(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.25,
                    "duration": 0.25,
                    "velocity": 80,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["velocity"])

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=5))

        stepped = live_notes_at_step(controller, track, 0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in stepped],
            [(60, 105), (64, 105), (67, 105)],
        )
        self.assertEqual(controller.display_value, 105)
        other = live_notes_at_step(controller, track, 1)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in other], [(60, 80)]
        )


class GateParameterTests(unittest.TestCase):
    def test_gate_edits_duration_in_steps_across_modes_and_leaves_other_steps(self):
        other_pitches = {
            "drum": 38,
            "melodic_notes": 61,
            "chords": 61,
        }
        for mode in ("drum", "melodic_notes", "chords"):
            with self.subTest(mode=mode):
                song, track, chords = setup_mode(mode)
                seed_notes(
                    track,
                    [
                        {
                            "pitch": other_pitches[mode],
                            "start_time": 0.0,
                            "duration": 0.5,
                            "velocity": 90,
                        }
                    ],
                )
                bridge = FakeNoteBridge()
                controller, surface, logs, backend = build_controller(
                    song=song, bridge=bridge
                )
                prepare_picker(controller, chords)
                enter_steps(controller)
                press_size(
                    controller, MELODIC_ARMED_PRESSES["gate"]
                    if mode != "drum"
                    else DRUM_ARMED_PRESSES["gate"]
                )
                self.assertEqual(controller.display_value, 2)

                controller.handle(PadPress(index=2))
                controller.handle(EncoderDelta(delta=3))

                stepped = live_notes_at_step(controller, track, 2)
                self.assertTrue(stepped)
                self.assertTrue(
                    all(note.duration == 1.0 for note in stepped)
                )
                self.assertEqual(controller.display_value, 4)
                self.assertEqual(surface.displays[-1], 4)
                other = live_notes_at_step(controller, track, 0)
                self.assertEqual(
                    [
                        (n.pitch, n.start_time, n.duration, n.velocity)
                        for n in other
                    ],
                    [(other_pitches[mode], 0.0, 0.5, 90)],
                )

    def test_gate_clamps_to_1_64_and_16_steps(self):
        song, track = drum_song()
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, 1)  # Gate
        self.assertEqual(controller.display_value, 2)

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=20))

        self.assertEqual(live_notes_at_step(controller, track, 0)[0].duration, 4.0)
        self.assertEqual(controller.display_value, 16)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(live_notes_at_step(controller, track, 0)[0].duration, 4.0)
        self.assertEqual(controller.display_value, 16)

        controller.handle(EncoderDelta(delta=-30))
        self.assertEqual(live_notes_at_step(controller, track, 0)[0].duration, 0.0625)
        self.assertEqual(controller.display_value, 25)

        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(live_notes_at_step(controller, track, 0)[0].duration, 0.0625)
        self.assertEqual(controller.display_value, 25)
        self.assertEqual(surface.displays, [2, 16, 16, 25, 25])

    def test_gate_encoder_reaches_75_50_and_25_percent_substeps(self):
        for mode in ("drum", "melodic_notes", "chords"):
            with self.subTest(mode=mode):
                song, track, chords = setup_mode(mode)
                bridge = FakeNoteBridge()
                controller, surface, logs, backend = build_controller(
                    song=song, bridge=bridge
                )
                prepare_picker(controller, chords)
                enter_steps(controller)
                press_size(
                    controller,
                    DRUM_ARMED_PRESSES["gate"]
                    if mode == "drum"
                    else MELODIC_ARMED_PRESSES["gate"],
                )
                self.assertEqual(controller.display_value, 2)

                controller.handle(PadPress(index=2))
                controller.handle(EncoderDelta(delta=-1))
                step_notes = live_notes_at_step(controller, track, 2)
                self.assertTrue(step_notes)
                self.assertTrue(
                    all(note.duration == 0.1875 for note in step_notes)
                )
                self.assertEqual(controller.display_value, 75)
                self.assertIn("Gate 3/4 step", surface.status_messages[-1])
                self.assertIn("Step 3", surface.status_messages[-1])

                controller.handle(EncoderDelta(delta=-1))
                self.assertTrue(
                    all(
                        note.duration == 0.125
                        for note in live_notes_at_step(controller, track, 2)
                    )
                )
                self.assertEqual(controller.display_value, 50)
                self.assertIn("Gate 1/32", surface.status_messages[-1])

                controller.handle(EncoderDelta(delta=-1))
                self.assertTrue(
                    all(
                        note.duration == 0.0625
                        for note in live_notes_at_step(controller, track, 2)
                    )
                )
                self.assertEqual(controller.display_value, 25)
                self.assertIn("Gate 1/64", surface.status_messages[-1])

                controller.handle(EncoderDelta(delta=-1))
                self.assertEqual(controller.display_value, 25)
                self.assertTrue(
                    all(
                        note.duration == 0.0625
                        for note in live_notes_at_step(controller, track, 2)
                    )
                )

                controller.handle(EncoderDelta(delta=1))
                self.assertEqual(controller.display_value, 50)
                controller.handle(EncoderDelta(delta=1))
                self.assertEqual(controller.display_value, 75)
                self.assertEqual(live_notes_at_step(controller, track, 2)[0].duration, 0.1875)
                controller.handle(EncoderDelta(delta=1))
                self.assertEqual(controller.display_value, 1)
                self.assertTrue(
                    all(
                        note.duration == 0.25
                        for note in live_notes_at_step(controller, track, 2)
                    )
                )

    def test_existing_substep_durations_map_back_to_gate_codes(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.0,
                    "duration": 0.125,
                    "velocity": 100,
                },
                {
                    "pitch": 60,
                    "start_time": 0.25,
                    "duration": 0.0625,
                    "velocity": 100,
                },
                {
                    "pitch": 60,
                    "start_time": 0.5,
                    "duration": 0.1875,
                    "velocity": 100,
                },
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["gate"])

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(live_notes_at_step(controller, track, 0)[0].duration, 0.1875)
        self.assertEqual(controller.display_value, 75)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(live_notes_at_step(controller, track, 0)[0].duration, 0.25)
        self.assertEqual(controller.display_value, 1)
        controller.handle(PadRelease(index=0))

        controller.handle(PadPress(index=1))
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(live_notes_at_step(controller, track, 1)[0].duration, 0.0625)
        self.assertEqual(controller.display_value, 25)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(live_notes_at_step(controller, track, 1)[0].duration, 0.125)
        self.assertEqual(controller.display_value, 50)
        controller.handle(PadRelease(index=1))

        controller.handle(PadPress(index=2))
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(live_notes_at_step(controller, track, 2)[0].duration, 0.125)
        self.assertEqual(controller.display_value, 50)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(live_notes_at_step(controller, track, 2)[0].duration, 0.1875)
        self.assertEqual(controller.display_value, 75)
        controller.handle(PadRelease(index=2))

class DeferredHeldEditTests(unittest.TestCase):
    def _setup_repeated_notes(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": start,
                    "duration": 0.25,
                    "velocity": 100,
                }
                for start in (0.0, 0.25, 0.5, 0.75)
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["gate"])
        return song, track, controller, surface, logs, backend

    def test_deferred_gate_sweep_does_not_mutate_clip_until_release(self):
        song, track, controller, surface, logs, backend = (
            self._setup_repeated_notes()
        )
        calls = []
        original_update = backend.update_clip_notes

        def spy(updates, tolerance):
            calls.append(list(updates))
            return original_update(updates, tolerance)

        backend.update_clip_notes = spy
        before = [
            (n.pitch, round(n.start_time, 6), round(n.duration, 6))
            for n in clip_notes(track)
        ]
        controller.handle(PadPress(index=1))  # step 2 at 0.25

        # Turn from 1 step through 2..16 and then Slide 127.
        expected_displays = list(range(2, 17)) + [127]
        for expected in expected_displays:
            controller.handle(EncoderDelta(delta=1))
            self.assertEqual(controller.display_value, expected)
            self.assertEqual(calls, [])
            self.assertEqual(
                [
                    (n.pitch, round(n.start_time, 6), round(n.duration, 6))
                    for n in clip_notes(track)
                ],
                before,
            )

        controller.handle(PadRelease(index=1))
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0]), 1)
        updated = {
            (n.pitch, round(n.start_time, 6)): round(n.duration, 6)
            for n in clip_notes(track)
        }
        self.assertEqual(updated[(60, 0.25)], 0.375)
        self.assertEqual(updated[(60, 0.0)], 0.25)
        self.assertEqual(updated[(60, 0.5)], 0.25)
        self.assertEqual(updated[(60, 0.75)], 0.25)
        self.assertEqual(controller.display_value, 127)
        self.assertIn("Gate Slide", surface.status_messages[-1])

    def test_deferred_gate_sweep_and_release_commit_is_one_undo_group(self):
        song, track, controller, surface, logs, backend = (
            self._setup_repeated_notes()
        )
        before = list(clip_notes(track))
        song.clear_undo_log()
        controller.handle(PadPress(index=1))
        for _ in range(2):
            controller.handle(EncoderDelta(delta=1))
        controller.handle(PadRelease(index=1))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["update_notes"],
        )
        self.assertEqual(
            notes_at_step(track, 1)[0].duration, 0.75
        )
        song.push_undo(
            lambda: setattr(
                track.clip_slots[0].clip, "notes", list(before)
            )
        )
        controller.handle(ButtonPress(name="REVERSE"))
        controller.handle(ButtonRelease(name="REVERSE"))
        self.assertEqual(
            [n.duration for n in clip_notes(track)], [0.25] * 4
        )

    def test_deferred_empty_step_creation_waits_until_release(self):
        song, track = drum_song()
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        slot = track.clip_slots[0]
        controller.handle(PadPress(index=0))
        self.assertFalse(slot.has_clip)
        self.assertEqual(
            [(n.pitch, n.duration, n.velocity) for n in controller.held_step_notes],
            [(36, 0.25, 100)],
        )
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(
            [(n.pitch, n.velocity) for n in controller.held_step_notes],
            [(36, 101)],
        )
        self.assertFalse(slot.has_clip)
        controller.handle(PadRelease(index=0))
        self.assertTrue(slot.has_clip)
        self.assertEqual(
            [(n.pitch, n.duration, n.velocity) for n in slot.clip.notes],
            [(36, 0.25, 101)],
        )

    def test_deferred_release_update_failure_keeps_original_notes(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["velocity"])
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.held_step_notes[0].velocity, 101)
        self.assertEqual(clip_notes(track)[0].velocity, 100)

        def fail(updates, tolerance):
            raise RuntimeError("update failed")

        backend.update_clip_notes = fail
        controller.handle(PadRelease(index=0))
        self.assertEqual(clip_notes(track)[0].velocity, 100)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, logs)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)


class PitchParameterTests(unittest.TestCase):
    def test_melodic_notes_pitch_transposes_by_scale_degrees_and_displays_result(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.25,
                    "duration": 0.25,
                    "velocity": 70,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["pitch"])

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(
            [n.pitch for n in live_notes_at_step(controller, track, 0)], [62]
        )
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(
            [n.pitch for n in live_notes_at_step(controller, track, 0)], [64]
        )
        self.assertEqual(controller.display_value, 3)

        controller.handle(EncoderDelta(delta=-2))
        self.assertEqual(
            [n.pitch for n in live_notes_at_step(controller, track, 0)], [60]
        )
        self.assertEqual(controller.display_value, 1)

        controller.handle(EncoderDelta(delta=3))
        self.assertEqual(
            [n.pitch for n in live_notes_at_step(controller, track, 0)], [65]
        )
        self.assertEqual(controller.display_value, 4)
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)

        other = live_notes_at_step(controller, track, 1)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration, n.velocity) for n in other],
            [(60, 0.25, 0.25, 70)],
        )

    def test_melodic_notes_pitch_follows_minor_and_pentatonic_degrees(self):
        cases = [
            (
                "c_minor",
                [0, 2, 3, 5, 7, 8, 10],
                [(2, 63, 3), (1, 65, 4)],
            ),
            (
                "c_pentatonic",
                [0, 2, 4, 7, 9],
                [(4, 69, 5), (1, 72, 1)],
            ),
        ]
        for name, intervals, steps in cases:
            with self.subTest(scale=name):
                song, track = melodic_song(root_note=0, scale_intervals=intervals)
                bridge = FakeNoteBridge()
                controller, surface, logs, backend = build_controller(
                    song=song, bridge=bridge
                )
                enter_steps(controller)
                press_size(controller, MELODIC_ARMED_PRESSES["pitch"])
                controller.handle(PadPress(index=0))

                for delta, expected_pitch, expected_degree in steps:
                    controller.handle(EncoderDelta(delta=delta))
                    self.assertEqual(
                        [n.pitch for n in live_notes_at_step(controller, track, 0)],
                        [expected_pitch],
                    )
                    self.assertEqual(controller.display_value, expected_degree)
                    self.assertIn(
                        (expected_pitch - 0) % 12, intervals
                    )

    def test_chords_pitch_transposes_diatonically_in_scale_across_scales(self):
        cases = [
            ("c_major", 0, [0, 2, 4, 5, 7, 9, 11], (60, 64, 67), (62, 65, 69)),
            ("d_major", 2, [0, 2, 4, 5, 7, 9, 11], (62, 66, 69), (64, 67, 71)),
            ("c_minor", 0, [0, 2, 3, 5, 7, 8, 10], (60, 63, 67), (62, 65, 68)),
            ("c_pentatonic", 0, [0, 2, 4, 7, 9], (60, 64, 69), (62, 67, 72)),
        ]
        for name, root_note, intervals, initial, expected in cases:
            with self.subTest(scale=name):
                song, track = melodic_song(
                    root_note=root_note, scale_intervals=intervals
                )
                seed_notes(
                    track,
                    [
                        {
                            "pitch": 61,
                            "start_time": 0.25,
                            "duration": 0.25,
                            "velocity": 60,
                        }
                    ],
                )
                bridge = FakeNoteBridge()
                controller, surface, logs, backend = build_controller(
                    song=song, bridge=bridge
                )
                controller.handle(ButtonPress(name="TYPE"))
                controller.handle(ButtonRelease(name="TYPE"))
                self.assertEqual(
                    controller.active_selection.notes, initial
                )
                enter_steps(controller)
                press_size(controller, MELODIC_ARMED_PRESSES["pitch"])
                controller.handle(PadPress(index=0))
                controller.handle(EncoderDelta(delta=1))

                stepped = live_notes_at_step(controller, track, 0)
                pitches = tuple(n.pitch for n in stepped)
                self.assertEqual(pitches, expected)
                self.assertEqual(list(pitches), sorted(set(pitches)))
                for pitch in pitches:
                    self.assertIn((pitch - root_note) % 12, intervals)
                self.assertEqual(controller.display_value, 2)
                self.assertEqual(controller.pad_colour(0), PadColour.CYAN)
                other = live_notes_at_step(controller, track, 1)
                self.assertEqual(
                    [(n.pitch, n.velocity) for n in other], [(61, 60)]
                )

    def test_chord_with_seventh_and_inversion_transposes_ascending_distinct(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonPress(name="S2"))
        self.assertEqual(controller.active_selection.notes, (64, 67, 71, 72))
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["pitch"])
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))

        pitches = tuple(n.pitch for n in live_notes_at_step(controller, track, 0))
        self.assertEqual(pitches, (65, 69, 72, 74))
        self.assertEqual(list(pitches), sorted(set(pitches)))
        self.assertEqual(controller.display_value, 2)

    def test_pitch_transposition_clamps_at_high_midi_boundary_staying_in_scale(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        # Scroll the active selection to the highest C-major note <= 127 (127, degree 5).
        controller.handle(EncoderDelta(delta=200))
        self.assertEqual(controller.active_selection.notes, (127,))
        self.assertEqual(controller.display_value, 5)

        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["pitch"])
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=4))

        self.assertEqual([n.pitch for n in live_notes_at_step(controller, track, 0)], [127])
        self.assertEqual(controller.display_value, 5)
        self.assertEqual((127 - 0) % 12, 7)

        controller.handle(EncoderDelta(delta=3))
        self.assertEqual([n.pitch for n in live_notes_at_step(controller, track, 0)], [127])
        self.assertEqual(controller.display_value, 5)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual([n.pitch for n in live_notes_at_step(controller, track, 0)], [127])
        self.assertEqual(controller.display_value, 5)
    def test_pitch_transposition_clamps_at_low_midi_boundary_staying_in_scale(self):
        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(song=song)
        # Scroll the active selection to the lowest C-major note >= 0 (0, degree 1).
        controller.handle(EncoderDelta(delta=-200))
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.active_selection.notes, (0,))

        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["pitch"])
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=-14))

        self.assertEqual([n.pitch for n in live_notes_at_step(controller, track, 0)], [0])
        self.assertEqual(controller.display_value, 1)

        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual([n.pitch for n in live_notes_at_step(controller, track, 0)], [0])
        self.assertEqual(controller.display_value, 1)
class NudgeParameterTests(unittest.TestCase):
    def test_nudge_offsets_start_across_modes_and_step_remains_on_after_release(self):
        other_pitches = {
            "drum": 38,
            "melodic_notes": 61,
            "chords": 61,
        }
        for mode in ("drum", "melodic_notes", "chords"):
            with self.subTest(mode=mode):
                song, track, chords = setup_mode(mode)
                seed_notes(
                    track,
                    [
                        {
                            "pitch": other_pitches[mode],
                            "start_time": 0.0,
                            "duration": 0.25,
                            "velocity": 80,
                        }
                    ],
                )
                bridge = FakeNoteBridge()
                controller, surface, logs, backend = build_controller(
                    song=song, bridge=bridge
                )
                prepare_picker(controller, chords)
                enter_steps(controller)
                press_size(
                    controller,
                    MELODIC_ARMED_PRESSES["nudge"]
                    if mode != "drum"
                    else DRUM_ARMED_PRESSES["nudge"],
                )
                self.assertEqual(controller.display_value, 4)

                controller.handle(PadPress(index=2))
                self.assertTrue(
                    all(note.start_time == 0.5 for note in live_notes_at_step(controller, track, 2))
                )
                controller.handle(EncoderDelta(delta=10))

                stepped = live_notes_at_step(controller, track, 2)
                self.assertTrue(stepped)
                for note in stepped:
                    self.assertAlmostEqual(note.start_time, 0.525)
                self.assertEqual(controller.display_value, 10)
                self.assertEqual(controller.pad_colour(2), PadColour.CYAN)

                controller.handle(PadRelease(index=2))
                self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)

                controller.handle(PadPress(index=2))
                controller.handle(PadRelease(index=2))
                self.assertEqual(
                    [(n.pitch, n.start_time) for n in clip_notes(track)],
                    [(other_pitches[mode], 0.0)],
                )

    def test_nudge_clamps_0_to_99_and_leaves_other_step_unchanged(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 55,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["nudge"])
        self.assertEqual(controller.display_value, 4)

        controller.handle(PadPress(index=1))
        controller.handle(EncoderDelta(delta=150))
        self.assertEqual(controller.display_value, 99)
        self.assertAlmostEqual(live_notes_at_step(controller, track, 1)[0].start_time, 0.4975)
        self.assertEqual(
            [(n.pitch, n.start_time, n.velocity) for n in live_notes_at_step(controller, track, 0)],
            [(60, 0.0, 55)],
        )

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.display_value, 99)
        self.assertAlmostEqual(live_notes_at_step(controller, track, 1)[0].start_time, 0.4975)

        controller.handle(EncoderDelta(delta=-200))
        self.assertEqual(controller.display_value, 0)
        self.assertEqual(live_notes_at_step(controller, track, 1)[0].start_time, 0.25)

        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.display_value, 0)
        self.assertEqual(live_notes_at_step(controller, track, 1)[0].start_time, 0.25)
        self.assertEqual(surface.displays, [5, 6, 4, 99, 99, 0, 0])
        self.assertEqual(
            [(n.pitch, n.start_time, n.velocity) for n in live_notes_at_step(controller, track, 0)],
            [(60, 0.0, 55)],
        )


class StepEditingSafetyTests(unittest.TestCase):
    def test_existing_on_step_edit_restores_notes_with_edited_parameter(self):
        mode_pitches = {
            "drum": (36,),
            "melodic_notes": (60,),
            "chords": (60, 64, 67),
        }
        parameters = (
            ("velocity", 0, -5, "velocity", 95, 95),
            ("gate", 1, 1, "duration", 0.5, 2),
            ("pitch", 2, 1, "pitch", None, 2),
            ("nudge", 3, 10, "start_time", 0.025, 10),
        )
        for mode, pitches in mode_pitches.items():
            armed_counts = (
                DRUM_ARMED_PRESSES if mode == "drum" else MELODIC_ARMED_PRESSES
            )
            for parameter, presses, delta, field, expected, display in parameters:
                if parameter == "pitch" and mode == "drum":
                    continue
                with self.subTest(mode=mode, parameter=parameter):
                    song, track, chords = setup_mode(mode)
                    seed_notes(
                        track,
                        [
                            {
                                "pitch": pitch,
                                "start_time": 0.0,
                                "duration": 0.25,
                                "velocity": 100,
                            }
                            for pitch in pitches
                        ],
                    )
                    bridge = FakeNoteBridge()
                    controller, surface, logs, backend = build_controller(
                        song=song, bridge=bridge
                    )
                    prepare_picker(controller, chords)
                    enter_steps(controller)
                    press_size(controller, armed_counts[parameter])

                    # Pressing the ON step keeps its notes while held.
                    controller.handle(PadPress(index=0))
                    self.assertEqual(
                        sorted(note.pitch for note in clip_notes(track)),
                        sorted(pitches),
                    )
                    self.assertEqual(controller.pad_colour(0), PadColour.CYAN)
                    bridge.events.clear()

                    controller.handle(EncoderDelta(delta=delta))

                    updated = live_notes_at_step(controller, track, 0)
                    if parameter == "pitch":
                        expected_pitches = (
                            (62,) if mode == "melodic_notes" else (62, 65, 69)
                        )
                        self.assertEqual(
                            tuple(note.pitch for note in updated),
                            expected_pitches,
                        )
                        self.assertEqual(controller.display_value, display)
                    else:
                        self.assertEqual(
                            sorted(note.pitch for note in updated), list(pitches)
                        )
                        for note in updated:
                            self.assertEqual(getattr(note, field), expected)
                        self.assertEqual(controller.display_value, display)
                    self.assertEqual(bridge.events, [])
                    self.assertEqual(controller.held_step_index, 0)
                    self.assertEqual(controller.pad_colour(0), PadColour.CYAN)

                    controller.handle(PadRelease(index=0))
                    self.assertIsNone(controller.held_step_index)
                    self.assertEqual(
                        controller.pad_colour(0), PadColour.BRIGHT_GREEN
                    )
                    self.assertEqual(
                        len(clip_notes(track)), len(pitches)
                    )

    def test_existing_on_step_press_without_encoder_stays_off_after_release(self):
        song, track = drum_song(populated=(36,))
        seed_notes(
            track,
            [
                {
                    "pitch": 36,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                }
            ],
        )
        controller, surface, logs, backend = build_controller(song=song)
        enter_steps(controller)
        display_before = controller.display_value

        controller.handle(PadPress(index=0))
        self.assertEqual(len(clip_notes(track)), 1)
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)
        controller.handle(PadRelease(index=0))

        self.assertEqual(clip_notes(track), [])
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)
        self.assertEqual(controller.display_value, display_before)
        self.assertIn("cleared", surface.status_messages[-1])

    def test_missing_step_target_is_safe_no_op_for_every_parameter_and_mode(self):
        cases = [
            ("drum", drum_song, False, (0, 1, 2)),
            ("melodic_notes", lambda: melodic_song(root_note=0), False, (0, 1, 2, 3)),
            ("chords", lambda: melodic_song(root_note=0), True, (0, 1, 2, 3)),
        ]
        for mode, builder, chords, press_counts in cases:
            for presses in press_counts:
                with self.subTest(mode=mode, size_presses=presses):
                    song, track = builder()
                    slot = track.clip_slots[0]
                    slot.create_clip(4.0)
                    slot.clip.is_audio_clip = True
                    slot.clip.is_midi_clip = False
                    controller, surface, logs, backend = build_controller(
                        song=song
                    )
                    prepare_picker(controller, chords)
                    enter_steps(controller)
                    press_size(controller, presses)
                    display_before = controller.display_value

                    controller.handle(PadPress(index=0))
                    controller.handle(EncoderDelta(delta=3))

                    self.assertEqual(clip_notes(track), [])
                    self.assertEqual(controller.display_value, display_before)
                    self.assertEqual(controller.held_step_index, 0)
                    self.assertEqual(controller.pad_colour(0), PadColour.CYAN)

                    controller.handle(PadRelease(index=0))
                    self.assertIsNone(controller.held_step_index)

    def test_held_step_editing_with_missing_bridge_still_edits_clip_and_displays(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=None
        )
        enter_steps(controller)

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=5))

        self.assertEqual(live_notes_at_step(controller, track, 0)[0].velocity, 105)
        self.assertEqual(controller.display_value, 105)
        self.assertIn(MISSING_BRIDGE_MESSAGE, logs)
        self.assertIn(MISSING_BRIDGE_MESSAGE, surface.status_messages)

    def test_size_button_cc_translates_to_size_button_press(self):
        self.assertEqual(
            translate_cc(control_map.SIZE_CC, 127), ButtonPress(name="SIZE")
        )

    def test_held_step_update_failure_logs_and_keeps_notes(self):
        song, track = drum_song()
        seed_notes(
            track,
            [
                {
                    "pitch": 36,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(
            [n.velocity for n in controller.held_step_notes], [101]
        )

        def fail(updates, tolerance):
            raise RuntimeError("update failed")

        backend.update_clip_notes = fail
        controller.handle(PadRelease(index=0))

        self.assertEqual(
            [n.velocity for n in notes_at_step(track, 0)], [100]
        )
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, logs)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)


class RatchetParameterTests(unittest.TestCase):
    def test_ratchet_encoder_expands_chord_on_release_in_one_undo_group(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 90,
                },
                {
                    "pitch": 64,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 80,
                },
                {
                    "pitch": 67,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 70,
                },
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["ratchet"])
        song.clear_undo_log()

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(surface.status_messages[-1], "F1: Ratchet 2x")
        held = list(controller.held_step_notes)
        self.assertEqual(len(held), 6)
        for pitch, velocity in ((60, 90), (64, 80), (67, 70)):
            hits = sorted(
                (note for note in held if note.pitch == pitch),
                key=lambda note: note.start_time,
            )
            self.assertEqual(
                [round(note.start_time, 6) for note in hits],
                [0.0, 0.125],
            )
            self.assertTrue(all(note.duration == 0.125 for note in hits))
            self.assertTrue(all(note.velocity == velocity for note in hits))
        # Live clip is untouched until release.
        self.assertEqual(len(notes_at_step(track, 0)), 3)

        controller.handle(PadRelease(index=0))
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["remove_notes", "add_notes"],
        )
        committed = notes_at_step(track, 0)
        self.assertEqual(len(committed), 6)
        self.assertEqual(
            sorted((note.pitch, round(note.start_time, 6)) for note in committed),
            [(60, 0.0), (60, 0.125), (64, 0.0), (64, 0.125), (67, 0.0), (67, 0.125)],
        )

    def test_ratchet_presets_and_off_status(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["ratchet"])

        controller.handle(PadPress(index=0))
        for button, expected in (("S2", 2), ("S3", 3), ("S4", 4)):
            controller.handle(ButtonPress(name=button))
            controller.handle(ButtonRelease(name=button))
            self.assertEqual(controller.display_value, expected)
            self.assertEqual(
                surface.status_messages[-1], "F1: Ratchet %dx" % expected
            )
            self.assertEqual(
                len(controller.held_step_notes), expected
            )
        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonRelease(name="S1"))
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(surface.status_messages[-1], "F1: Ratchet off")
        self.assertEqual(len(controller.held_step_notes), 1)
        controller.handle(PadRelease(index=0))
        self.assertEqual(len(notes_at_step(track, 0)), 1)

    def test_ratchet_gate_and_nudge_round_trip_inside_step(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.025,
                    "duration": 0.125,
                    "velocity": 100,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["ratchet"])
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        held = list(controller.held_step_notes)
        self.assertEqual(
            [round(note.start_time, 6) for note in held],
            [0.0125, 0.1375],
        )
        self.assertTrue(all(note.duration == 0.0625 for note in held))
        controller.handle(PadRelease(index=0))

        # Gate readback multiplies back by ratchet count (50% remains 50%).
        while controller.armed_step_parameter is not StepParameter.GATE:
            controller.handle(ButtonPress(name="SIZE"))
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.display_value, 75)
        controller.handle(PadRelease(index=0))
        held = notes_at_step(track, 0)
        self.assertEqual(len(held), 2)
        self.assertTrue(all(abs(note.duration - 0.09375) < 1e-9 for note in held))

        # Nudge readback remains 10% of the first ratchet slot.
        while controller.armed_step_parameter is not StepParameter.NUDGE:
            controller.handle(ButtonPress(name="SIZE"))
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.display_value, 11)
        controller.handle(PadRelease(index=0))

    def test_ratchet_drum_repeats_only_active_hit(self):
        song, track = drum_song(populated=(36, 38))
        seed_notes(
            track,
            [
                {
                    "pitch": 36,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                },
                {
                    "pitch": 38,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 90,
                },
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, DRUM_ARMED_PRESSES["ratchet"])
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(
            sorted(note.pitch for note in controller.held_step_notes),
            [36, 36],
        )
        controller.handle(PadRelease(index=0))
        committed = notes_at_step(track, 0)
        self.assertEqual(
            sorted(n.pitch for n in committed), [36, 36, 38]
        )
        other = next(n for n in committed if n.pitch == 38)
        self.assertEqual(other.start_time, 0.0)
        self.assertEqual(other.velocity, 90)

    def test_ratchet_commit_failure_keeps_original_notes(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["ratchet"])
        original_add = backend.add_clip_notes

        def fail_draft(notes):
            notes = list(notes)
            if len(notes) == 2:
                return False
            return original_add(notes)

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        backend.add_clip_notes = fail_draft
        controller.handle(PadRelease(index=0))
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)
        committed = notes_at_step(track, 0)
        self.assertEqual(len(committed), 1)
        self.assertEqual(committed[0].pitch, 60)
        self.assertEqual(committed[0].start_time, 0.0)

    def test_ratchet_count_heuristic_rejects_ambiguous_manual_notes(self):
        from F1Main.backend import ClipNote

        def note(pitch, start):
            return ClipNote(pitch=pitch, start_time=start, duration=0.125)

        self.assertEqual(
            ratchet_count_from_notes([note(60, 0.0), note(60, 0.125)], 0),
            2,
        )
        self.assertEqual(
            ratchet_count_from_notes(
                [
                    note(60, 0.0),
                    note(60, 0.125),
                    note(64, 0.0),
                    note(64, 0.125),
                ],
                0,
            ),
            2,
        )
        # Uneven spacing or mismatched per-pitch counts read as Ratchet 1.
        self.assertEqual(
            ratchet_count_from_notes([note(60, 0.0), note(60, 0.1)], 0),
            1,
        )
        self.assertEqual(
            ratchet_count_from_notes(
                [note(60, 0.0), note(60, 0.125), note(64, 0.0)], 0
            ),
            1,
        )
        self.assertEqual(
            ratchet_count_from_notes(
                [note(60, index * 0.05) for index in range(5)], 0
            ),
            1,
        )


class RatchetDecayParameterTests(unittest.TestCase):
    def _ratcheted_song(self, velocities=(100, 100, 100, 100)):
        song, track = melodic_song(root_note=0)
        starts = (0.0, 0.0625, 0.125, 0.1875)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": start,
                    "duration": 0.0625,
                    "velocity": velocity,
                }
                for start, velocity in zip(starts, velocities)
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        return song, track, controller, surface, logs, backend

    def test_ratchet_decay_encoder_ramps_velocities_on_release(self):
        song, track, controller, surface, logs, backend = (
            self._ratcheted_song()
        )
        press_size(controller, MELODIC_ARMED_PRESSES["ratchet_decay"])

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=50))
        self.assertEqual(controller.display_value, 50)
        self.assertEqual(
            surface.status_messages[-1], "F1: Ratchet decay 50%"
        )
        self.assertEqual(
            [note.velocity for note in controller.held_step_notes],
            [100, 83, 67, 50],
        )
        # Live notes remain untouched until release.
        self.assertEqual(
            [note.velocity for note in notes_at_step(track, 0)],
            [100, 100, 100, 100],
        )
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            [note.velocity for note in notes_at_step(track, 0)],
            [100, 83, 67, 50],
        )

    def test_ratchet_decay_presets_and_off_status(self):
        song, track, controller, surface, logs, backend = (
            self._ratcheted_song()
        )
        press_size(controller, MELODIC_ARMED_PRESSES["ratchet_decay"])
        controller.handle(PadPress(index=0))
        for button, expected, velocities in (
            ("S2", 33, [100, 89, 78, 67]),
            ("S3", 66, [100, 78, 56, 34]),
            ("S4", 99, [100, 67, 34, 1]),
            ("S1", 0, [100, 100, 100, 100]),
        ):
            controller.handle(ButtonPress(name=button))
            controller.handle(ButtonRelease(name=button))
            self.assertEqual(controller.display_value, expected)
            if expected == 0:
                self.assertEqual(
                    surface.status_messages[-1], "F1: Ratchet decay off"
                )
            else:
                self.assertEqual(
                    surface.status_messages[-1],
                    "F1: Ratchet decay %d%%" % expected,
                )
            self.assertEqual(
                [note.velocity for note in controller.held_step_notes],
                velocities,
            )
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            [note.velocity for note in notes_at_step(track, 0)],
            [100, 100, 100, 100],
        )

    def test_ratchet_decay_readback_velocity_edit_and_count_change(self):
        song, track, controller, surface, logs, backend = (
            self._ratcheted_song(velocities=(100, 83, 67, 50))
        )
        press_size(controller, MELODIC_ARMED_PRESSES["ratchet_decay"])
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.display_value, 51)
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            [note.velocity for note in notes_at_step(track, 0)],
            [100, 83, 66, 49],
        )

        # Velocity sets the first-hit base while preserving decay shape.
        while controller.armed_step_parameter is not StepParameter.VELOCITY:
            controller.handle(ButtonPress(name="SIZE"))
        controller.handle(PadPress(index=0))
        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonRelease(name="S1"))
        self.assertEqual(controller.display_value, 32)
        self.assertEqual(
            [note.velocity for note in controller.held_step_notes],
            [32, 27, 21, 16],
        )
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            [note.velocity for note in notes_at_step(track, 0)],
            [32, 27, 21, 16],
        )

        # Changing ratchet count preserves the current decay (51) across the
        # new number of hits.
        while controller.armed_step_parameter is not StepParameter.RATCHET:
            controller.handle(ButtonPress(name="SIZE"))
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=-2))
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(
            [note.velocity for note in controller.held_step_notes],
            [32, 16],
        )
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            [note.velocity for note in notes_at_step(track, 0)],
            [32, 16],
        )

    def test_ratchet_decay_clamps_zero_for_single_hit(self):
        song, track = melodic_song(root_note=0)
        seed_notes(
            track,
            [
                {
                    "pitch": 60,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                }
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, MELODIC_ARMED_PRESSES["ratchet_decay"])
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=50))
        self.assertEqual(controller.display_value, 0)
        self.assertEqual(
            surface.status_messages[-1], "F1: Ratchet decay off"
        )
        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.display_value, 0)
        controller.handle(PadRelease(index=0))
        self.assertEqual(notes_at_step(track, 0)[0].velocity, 100)

    def test_ratchet_decay_drum_only_changes_active_hit(self):
        song, track = drum_song(populated=(36, 38))
        seed_notes(
            track,
            [
                {
                    "pitch": 36,
                    "start_time": 0.0,
                    "duration": 0.125,
                    "velocity": 100,
                },
                {
                    "pitch": 36,
                    "start_time": 0.125,
                    "duration": 0.125,
                    "velocity": 100,
                },
                {
                    "pitch": 38,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 90,
                },
            ],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        enter_steps(controller)
        press_size(controller, DRUM_ARMED_PRESSES["ratchet_decay"])
        controller.handle(PadPress(index=0))
        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(
            [note.velocity for note in controller.held_step_notes],
            [100, 1],
        )
        controller.handle(PadRelease(index=0))
        committed = sorted(notes_at_step(track, 0), key=lambda n: (n.pitch, n.start_time))
        self.assertEqual(
            [(n.pitch, n.start_time, n.velocity) for n in committed],
            [(36, 0.0, 100), (36, 0.125, 1), (38, 0.0, 90)],
        )


if __name__ == "__main__":
    unittest.main()
