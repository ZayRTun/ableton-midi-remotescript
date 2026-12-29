"""Long-note pad gesture and dim-pad pick tests for F1HidMain (ticket 30).

Covers inclusive long-note ranges on the current 16-step page, start gate
duration rewrites, range clearing, one-undo-group commits and rollbacks,
discard on context/release changes, breathing continuation inference and
precedence, Drum gesture disablement with K2 Gate retained, and dim-pad
picking for Melodic Notes/Chords and layered Drum steps.
"""

import unittest

from F1HidMain.backend import STEP_BEATS, LomLiveBackend
from F1HidMain.controller import ERROR_CODE_BRIDGE, HidController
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
from F1HidMain.feedback import PadColour
from F1HidMain.long_notes import (
    LongNoteRangeError,
    song_breathing_level,
    cleared_range_notes,
    continuation_source_step,
    drum_pick_candidates,
    event_matches_selection,
    long_note_start_notes,
    validate_long_note_range,
)
from F1HidMain.palette import (
    STEP_CONT_MATCHED_RGBS,
    STEP_CONT_OTHER_RGBS,
    STEP_MATCHED_RGB,
    STEP_OTHER_DIM_BLUE_RGB,
    STEP_OUTSIDE_LOOP_RGB,
)
from F1HidMain.sequencer_state import MISSING_BRIDGE_MESSAGE, PickerMode
from F1HidMain.settings import SettingsStore
from F1HidMain.sequencer_steps import (
    CLIP_CREATE_FAILED_MESSAGE,
    LONG_NOTE_DRUM_DISABLED_MESSAGE,
    LONG_NOTE_END_BEFORE_START_MESSAGE,
    LONG_NOTE_HOLD_MESSAGE,
    LONG_NOTE_OTHER_PAGE_MESSAGE,
    LONG_NOTE_SAME_STEP_MESSAGE,
    STEP_EDIT_FAILED_MESSAGE,
)
from F1HidMain.step_editing import gate_duration
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import (
    FakeDevice,
    FakeDeviceParameter,
    FakeNote,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge


def make_melodic_song(parameters=8, clip_length=None, notes=None):
    params = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(parameters)
    ]
    device = FakeDevice(name="Drift", parameters=params)
    track = FakeTrack(name="Synth", devices=[device], clip_slots_count=1)
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=0,
        scale_name="Major",
        scale_intervals=(0, 2, 4, 5, 7, 9, 11),
        scale_catalog=[
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Minor", [0, 2, 3, 5, 7, 8, 10]),
        ],
    )
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes(
                {"notes": list(notes)}
            )
    return song, track, device, params


def make_drum_song(populated=(36, 38), clip_length=None, notes=None):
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
    return song, track, rack


def note(pitch, start, duration=0.25, velocity=100):
    return {
        "pitch": pitch,
        "start_time": start,
        "duration": duration,
        "velocity": velocity,
    }


def snapshot_notes(clip):
    fields = (
        "pitch",
        "start_time",
        "duration",
        "velocity",
        "mute",
        "probability",
        "velocity_deviation",
        "release_velocity",
        "id",
    )
    return [
        FakeNote(**{name: getattr(item, name) for name in fields})
        for item in clip.notes
    ]


class LongNotesTestCase(unittest.TestCase):
    def make_controller(self, song=None, with_bridge=True, clock=None,
                        backend=None):
        if song is None:
            song = make_melodic_song()[0]
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock()
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        settings = SettingsStore(path=None)
        settings.set("VEL", 0)
        settings.set("TILT", 0)
        settings.set("STRM", 0)
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
            settings=settings,
        )
        self.bridge = None
        if with_bridge:
            self.bridge = FakeNoteBridge()
            self.controller.set_bridge(self.bridge)
        return self.controller

    @property
    def steps(self):
        return self.controller._handlers["SEQUENCER"]._steps

    @property
    def engine(self):
        return self.controller._handlers["SEQUENCER"]._model

    def enter_steps(self, clear=False):
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=3))
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.controller.handle(ButtonPress(name="BROWSE"))
        self.controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(self.controller.active_layer, "SEQUENCER")
        if clear:
            self.surface.statuses.clear()
            self.surface.displays.clear()

    def tap(self, name):
        self.controller.handle(ButtonPress(name=name))
        self.controller.handle(ButtonRelease(name=name))

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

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

    def fader(self, index, cc):
        self.controller.handle(
            FaderValue(index=index, value=int(cc) << 7)
        )

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def add_melodic(self, clip_length=4.0, notes=None):
        song, track, device, params = make_melodic_song(
            clip_length=clip_length, notes=notes
        )
        self.make_controller(song=song)
        self.enter_steps()
        return song, track, device, params

    def add_drums(self, populated=(36, 38), clip_length=4.0, notes=None):
        song, track, rack = make_drum_song(
            populated=populated, clip_length=clip_length, notes=notes
        )
        self.make_controller(song=song)
        self.enter_steps()
        return song, track, rack

    def push_undo_snapshot(self, clip):
        saved = snapshot_notes(clip)

        def restore():
            clip.notes = [
                FakeNote(
                    pitch=item.pitch,
                    start_time=item.start_time,
                    duration=item.duration,
                    velocity=item.velocity,
                    mute=item.mute,
                    probability=item.probability,
                    velocity_deviation=item.velocity_deviation,
                    release_velocity=item.release_velocity,
                    id=item.id,
                )
                for item in saved
            ]

        self.song.push_undo(restore)
        return saved

    def long_note(self, start_pad, end_pad):
        self.pad_press(start_pad)
        self.pad_press(end_pad)
        self.assertEqual(
            self.steps.long_note_range is not None,
            True,
            "gesture should be pending after end pad press",
        )
        self.pad_release(end_pad)
        self.pad_release(start_pad)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


class LongNoteHelperTests(unittest.TestCase):
    def test_range_validation_inclusive_lengths_and_rejections(self):
        for length in range(2, 17):
            with self.subTest(length=length):
                result, error = validate_long_note_range(0, length - 1)
                self.assertIsNone(error)
                self.assertEqual(result.start_index, 0)
                self.assertEqual(result.end_index, length - 1)
                self.assertEqual(result.length_steps, length)
        # Page boundaries: 16 steps per page.
        result, error = validate_long_note_range(16, 31)
        self.assertIsNone(error)
        self.assertEqual(result.length_steps, 16)

        result, error = validate_long_note_range(4, 4)
        self.assertIsNone(result)
        self.assertIs(error, LongNoteRangeError.SAME_STEP)

        result, error = validate_long_note_range(5, 2)
        self.assertIsNone(result)
        self.assertIs(error, LongNoteRangeError.END_BEFORE_START)

        result, error = validate_long_note_range(10, 20)
        self.assertIsNone(result)
        self.assertIs(error, LongNoteRangeError.OTHER_PAGE)

    def test_cleared_range_start_notes_and_continuation_inference(self):
        long_range, _ = validate_long_note_range(2, 4)
        notes = []
        for cell in range(0, 7):
            notes.append(FakeNote(cell, cell * STEP_BEATS, STEP_BEATS))
        cleared = cleared_range_notes(notes, long_range)
        self.assertEqual(
            [int(item.start_time / STEP_BEATS) for item in cleared],
            [3, 4],
        )
        start_notes = long_note_start_notes(
            (FakeNote(60, 2 * STEP_BEATS, STEP_BEATS),),
            long_range.length_steps,
        )
        self.assertAlmostEqual(start_notes[0].duration, gate_duration(3))
        self.assertEqual(start_notes[0].pitch, 60)

        # A 3-step note at cell 0 covers cells 1-2 but not cell 3.
        span = (FakeNote(60, 0.0, gate_duration(3)),)
        self.assertIsNone(continuation_source_step(span, 0))
        self.assertEqual(continuation_source_step(span, 1), 0)
        self.assertEqual(continuation_source_step(span, 2), 0)
        self.assertIsNone(continuation_source_step(span, 3))

    def test_breathing_level_and_dim_pick_predicates(self):
        self.assertEqual(
            [
                song_breathing_level(value)
                for value in (0.0, 1.0, 2.0, 3.0, 4.0)
            ],
            [0, 1, 2, 1, 0],
        )
        event = (FakeNote(37, 0.0, 0.25), FakeNote(38, 0.0, 0.25))
        self.assertTrue(event_matches_selection(event, (37,)))
        self.assertFalse(event_matches_selection(event, (36,)))
        # Starting at the active voice when present, otherwise the lowest;
        # all voices present at the step are in the cycle.
        self.assertEqual(drum_pick_candidates(event, (36,)), (37, 38))
        self.assertEqual(drum_pick_candidates(event, (37,)), (37, 38))
        self.assertEqual(drum_pick_candidates(event, (38,)), (38, 37))


# ---------------------------------------------------------------------------
# Long-note gesture
# ---------------------------------------------------------------------------


class LongNoteGestureTests(LongNotesTestCase):
    def test_inclusive_ranges_all_lengths_set_matching_gate_duration(self):
        for length in range(2, 17):
            with self.subTest(length=length):
                song, track, _device, _params = make_melodic_song()
                self.make_controller(song=song)
                self.enter_steps()
                slot = track.clip_slots[0]
                self.pad_press(0)
                self.pad_press(length - 1)
                self.pad_release(length - 1)
                self.pad_release(0)
                self.assertTrue(slot.has_clip)
                self.assertEqual(
                    [
                        (n.pitch, n.start_time, n.duration)
                        for n in slot.clip.notes
                    ],
                    [(60, 0.0, length * STEP_BEATS)],
                )
                # Last covered cell is a continuation, next cell is off.
                self.assertEqual(
                    self.surface.pad_colours[length - 1],
                    PadColour.STEP_CONT_MATCHED_LOW,
                )
                if length < 16:
                    self.assertEqual(
                        self.surface.pad_colours[length], PadColour.OFF
                    )

    def test_inclusive_range_offset_on_page(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[
                note(60, 0.5),
                note(64, 0.75),
                note(67, 1.0),
                note(71, 1.25),
            ],
        )
        clip = track.clip_slots[0].clip
        self.pad_press(2)
        self.pad_press(5)
        self.pad_release(5)
        self.pad_release(2)
        # Steps 3-6 inclusive: start 0.5 duration 4 steps (1.0 beat).
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(60, 0.5, 1.0)],
        )

    def test_empty_start_creates_active_selection_occupied_keeps_pitches(self):
        # Empty start on an existing clip creates the active selection and
        # clears events in the covered range.
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[note(64, 0.25), note(67, 0.5)],
        )
        clip = track.clip_slots[0].clip
        self.long_note(0, 3)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(60, 0.0, 1.0)],
        )

        # Occupied start keeps all pitches and note fields; only duration
        # changes on every note of the start event.
        extra = {
            "pitch": 60,
            "start_time": 0.0,
            "duration": 0.25,
            "velocity": 77,
            "probability": 0.5,
            "velocity_deviation": 5.0,
            "release_velocity": 99.0,
        }
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[
                extra,
                note(64, 0.0, velocity=88),
                note(67, 0.5),
            ],
        )
        clip = track.clip_slots[0].clip
        original = snapshot_notes(clip)
        self.long_note(0, 3)
        self.assertEqual(
            sorted((n.pitch, n.start_time) for n in clip.notes),
            [(60, 0.0), (64, 0.0)],
        )
        by_pitch = {n.pitch: n for n in clip.notes}
        self.assertAlmostEqual(by_pitch[60].duration, 1.0)
        self.assertAlmostEqual(by_pitch[64].duration, 1.0)
        self.assertEqual(by_pitch[60].velocity, 77)
        self.assertEqual(by_pitch[64].velocity, 88)
        self.assertEqual(by_pitch[60].probability, 0.5)
        self.assertEqual(by_pitch[60].velocity_deviation, 5.0)
        self.assertEqual(by_pitch[60].release_velocity, 99.0)
        original_ids = {n.pitch: n.id for n in original if n.start_time == 0}
        self.assertEqual(
            {n.pitch: n.id for n in clip.notes}, original_ids
        )

    def test_long_note_clears_all_events_in_range_and_keeps_outside(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[
                note(60, 0.0),
                note(64, 0.0),
                note(62, 0.25),
                note(65, 0.25),
                note(69, 0.5),
                note(67, 0.5),
                note(72, 0.75),
                note(71, 1.0),
            ],
        )
        clip = track.clip_slots[0].clip
        self.long_note(0, 2)
        self.assertEqual(
            sorted((n.pitch, n.start_time, n.duration) for n in clip.notes),
            [
                (60, 0.0, 0.75),
                (64, 0.0, 0.75),
                (71, 1.0, 0.25),
                (72, 0.75, 0.25),
            ],
        )

    def test_commit_is_one_undo_group_on_final_gesture_release(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=None
        )
        slot = track.clip_slots[0]
        song.clear_undo_log()

        # Pressing start + end builds a draft only: no clip/undo writes.
        self.pad_press(0)
        self.pad_press(3)
        self.assertFalse(slot.has_clip)
        self.assertEqual(song.undo_groups, [])
        self.assertEqual(self.steps.long_note_range.length_steps, 4)
        self.assertEqual(
            self.last_status(),
            LONG_NOTE_HOLD_MESSAGE % 4,
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[3], PadColour.WHITE
        )

        # Releasing one gesture pad keeps waiting; releasing both commits
        # once inside one undo group.
        self.pad_release(3)
        self.assertFalse(slot.has_clip)
        self.assertEqual(song.undo_groups, [])
        self.assertEqual(self.steps.long_note_range.length_steps, 4)
        self.pad_release(0)
        self.assertTrue(slot.has_clip)
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["create_clip", "add_notes"],
        )
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in slot.clip.notes],
            [(60, 0.0, 1.0)],
        )
        self.assertEqual(
            self.last_status(),
            "F1: Long note steps 1-4 — REVERSE to restore",
        )

    def test_release_start_then_end_still_commits_once(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        song.clear_undo_log()
        self.pad_press(0)
        self.pad_press(2)
        self.pad_release(0)
        self.assertEqual(len(clip.notes), 1)
        self.assertEqual(clip.notes[0].duration, 0.25)
        self.pad_release(2)
        self.assertEqual(clip.notes[0].duration, 0.75)
        self.assertEqual(len(song.undo_groups), 1)

    def test_occupied_update_extends_end_marker_and_empty_clip_creates_once(self):
        # Occupied start extending past the clip end marker.
        song, track, device, params = make_melodic_song()
        track.clip_slots[0].create_clip(2.0)
        clip = track.clip_slots[0].clip
        clip.add_new_notes({"notes": [note(60, 0.0)]})
        self.make_controller(song=song)
        self.enter_steps()
        self.assertEqual(clip.end_marker, 2.0)
        self.pad_press(0)
        self.pad_press(15)
        self.pad_release(15)
        self.pad_release(0)
        self.assertEqual(clip.end_marker, 4.0)
        self.assertAlmostEqual(clip.notes[0].duration, 4.0)

        # Empty slot: clip created once inside the same undo group.
        song, track, _device, _params = self.add_melodic(
            clip_length=None
        )
        slot = track.clip_slots[0]
        song.clear_undo_log()
        self.pad_press(8)
        self.pad_press(11)
        self.pad_release(8)
        self.pad_release(11)
        self.assertTrue(slot.has_clip)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in slot.clip.notes],
            [(60, 2.0, 1.0)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["create_clip", "add_notes"],
        )

    def test_undo_restores_entire_range(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[
                note(60, 0.0, velocity=91),
                note(64, 0.25, velocity=82),
                note(67, 0.5, velocity=73),
            ],
        )
        clip = track.clip_slots[0].clip
        before = snapshot_notes(clip)
        self.push_undo_snapshot(clip)
        self.long_note(0, 2)
        self.assertEqual(len(clip.notes), 1)
        self.assertAlmostEqual(clip.notes[0].duration, 0.75)
        self.assertEqual(len(song.undo_groups), 1)
        self.tap("REVERSE")
        self.assertEqual(
            sorted(
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in clip.notes
            ),
            sorted(
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in before
            ),
        )
        # Feedback refreshes after undo: continuation is replaced by the
        # restored occupied steps.
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.STEP_OTHER
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.STEP_OTHER
        )

    def test_discards_on_release_holds_and_context_change(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        song.clear_undo_log()

        self.pad_press(0)
        self.pad_press(2)
        self.assertIsNotNone(self.steps.long_note_range)
        self.steps.release_holds()
        self.assertIsNone(self.steps.long_note_range)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(60, 0.0, 0.25)],
        )
        self.pad_release(2)
        self.pad_release(0)
        self.assertEqual(song.undo_groups, [])

        other = FakeTrack(
            name="Other", devices=[FakeDevice("Drift")], clip_slots_count=1
        )
        song.tracks.append(other)
        self.pad_press(0)
        self.pad_press(2)
        song.select_track(other)
        self.controller.handle(Refresh())
        self.assertIsNone(self.steps.long_note_range)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(60, 0.0, 0.25)],
        )
        self.assertEqual(song.undo_groups, [])

    def test_invalid_ranges_are_ignored_with_status_and_no_write(self):
        # End before start.
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        song.clear_undo_log()
        self.pad_press(4)
        self.pad_press(2)
        self.assertEqual(
            self.last_status(), LONG_NOTE_END_BEFORE_START_MESSAGE
        )
        self.pad_release(2)
        self.pad_release(4)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes], [(60, 0.0)]
        )
        self.assertEqual(song.undo_groups, [])

        # Start == end (duplicate press on the held start pad).
        song, track, _device, _params = self.add_melodic(clip_length=4.0)
        clip = track.clip_slots[0].clip
        song.clear_undo_log()
        self.pad_press(2)
        self.pad_press(2)
        self.assertEqual(self.last_status(), LONG_NOTE_SAME_STEP_MESSAGE)
        self.pad_release(2)
        self.assertEqual(clip.notes, [])
        self.assertEqual(song.undo_groups, [])

        # Other page (page changes while start pad remains held).
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        song.clear_undo_log()
        self.pad_press(2)
        self.steps._jump_step_page(1)
        self.pad_press(0)
        self.assertEqual(self.last_status(), LONG_NOTE_OTHER_PAGE_MESSAGE)
        self.pad_release(0)
        self.pad_release(2)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes], [(60, 0.0)]
        )
        self.assertEqual(song.undo_groups, [])

    def test_drum_gesture_disabled_and_gate_k2_still_editable(self):
        song, track, _rack = self.add_drums(
            populated=(36, 38),
            clip_length=4.0,
            notes=[note(36, 0.0)],
        )
        clip = track.clip_slots[0].clip
        song.clear_undo_log()
        self.pad_press(0)
        self.pad_press(2)
        self.assertEqual(
            self.last_status(), LONG_NOTE_DRUM_DISABLED_MESSAGE
        )
        self.pad_release(2)
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(36, 0.0, 0.25)],
        )
        self.assertEqual(song.undo_groups, [])

        # Gate remains editable on K2 for gate-sensitive drum pads.
        self.pad_press(0)
        self.knob(1, 73)  # absolute K2 position -> Gate 2 steps
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.5
        )
        self.pad_release(0)
        self.assertEqual(clip.notes[0].duration, 0.5)

    def test_failure_rolls_back_and_reports_error(self):
        # Start-event update failure keeps the whole clip intact.
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[note(60, 0.0), note(64, 0.25)],
        )
        clip = track.clip_slots[0].clip
        original = snapshot_notes(clip)

        def fail_update(updates, tolerance):
            raise RuntimeError("update failed")

        self.backend.update_clip_notes = fail_update
        self.long_note(0, 2)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, self.surface.statuses)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(60, 0.0, 0.25), (64, 0.25, 0.25)],
        )

        # Clearing the covered range fails after the start update: the
        # start duration is rolled back and original notes stay intact.
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[note(60, 0.0), note(64, 0.25)],
        )
        clip = track.clip_slots[0].clip

        def fail_remove(note_ids):
            raise RuntimeError("remove failed")

        clip.remove_notes_by_id = fail_remove
        self.long_note(0, 2)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, self.surface.statuses)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(60, 0.0, 0.25), (64, 0.25, 0.25)],
        )

        # Adding a new start event fails after covered notes were cleared:
        # the cleared notes are restored.
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[note(64, 0.25), note(67, 0.5)],
        )
        clip = track.clip_slots[0].clip
        original_add = self.backend.add_clip_notes

        def fail_start_add(notes):
            notes = list(notes)
            if any(abs(float(item.start_time)) < 1e-6 for item in notes):
                return False
            return original_add(notes)

        self.backend.add_clip_notes = fail_start_add
        self.long_note(0, 2)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, self.surface.statuses)
        self.assertEqual(
            sorted((n.pitch, n.start_time, n.duration) for n in clip.notes),
            [(64, 0.25, 0.25), (67, 0.5, 0.25)],
        )

        # Clip creation failure on an empty slot reports a clip failure.
        class FailCreate(LomLiveBackend):
            def create_clip(self, beats):
                return False

        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song, backend=FailCreate(song))
        self.enter_steps()
        self.pad_press(0)
        self.pad_press(2)
        self.pad_release(2)
        self.pad_release(0)
        self.assertIn(CLIP_CREATE_FAILED_MESSAGE, self.surface.statuses)
        self.assertFalse(track.clip_slots[0].has_clip)

    def test_outside_loop_long_note_is_stored_and_grey_static(self):
        song, track, _device, _params = self.add_melodic(clip_length=4.0)
        clip = track.clip_slots[0].clip
        self.tap("S2")
        self.long_note(0, 3)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(60, 4.0, 1.0)],
        )
        self.assertEqual(clip.end_marker, 5.0)
        self.assertIn("(inactive)", self.last_status())
        for pad_index in range(4):
            self.assertEqual(
                self.surface.pad_colours[pad_index],
                PadColour.STEP_OUTSIDE_LOOP,
            )
        self.assertEqual(
            PadColour.STEP_OUTSIDE_LOOP.rgb, STEP_OUTSIDE_LOOP_RGB
        )
        self.clock.advance(1.0)
        self.controller.tick()
        for pad_index in range(4):
            self.assertEqual(
                self.surface.pad_colours[pad_index],
                PadColour.STEP_OUTSIDE_LOOP,
            )


# ---------------------------------------------------------------------------
# Continuation feedback
# ---------------------------------------------------------------------------


class LongNoteContinuationTests(LongNotesTestCase):
    def _make_long(self, start_pitch):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(start_pitch, 0.0)]
        )
        self.long_note(0, 3)
        self.assertEqual(
            self.surface.pad_colours[0],
            PadColour.STEP_MATCHED
            if start_pitch == 60
            else PadColour.STEP_OTHER,
        )
        return track.clip_slots[0].clip

    def test_matched_start_continuation_breathes_one_cycle_per_bar(self):
        self.assertEqual(STEP_CONT_MATCHED_RGBS, ((0, 25, 0), (0, 44, 0), (0, 64, 0)))
        self.assertEqual(STEP_MATCHED_RGB, (0, 127, 0))
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.long_note(0, 3)
        clip = track.clip_slots[0].clip
        song.tempo = 120.0
        song.is_playing = True
        track.clip_slots[0].is_playing = True
        clip.playing_position = 0.0
        self.controller.tick()
        expected = (
            (0.0, PadColour.STEP_CONT_MATCHED_LOW),
            (1.0, PadColour.STEP_CONT_MATCHED_MID),
            (2.0, PadColour.STEP_CONT_MATCHED_HIGH),
            (3.0, PadColour.STEP_CONT_MATCHED_MID),
            (4.0, PadColour.STEP_CONT_MATCHED_LOW),
        )
        for position, colour in expected:
            with self.subTest(position=position):
                clip.playing_position = position
                self.clock.advance(position and 0.5 or 0.0)
                self.controller.tick()
                for pad_index in (1, 2, 3):
                    self.assertEqual(
                        self.surface.pad_colours[pad_index], colour
                    )
                # Start cell stays its normal static matched colour.
                self.assertEqual(
                    self.surface.pad_colours[0], PadColour.STEP_MATCHED
                )
        # Transport stopped: the breathing holds static at the lowest
        # level instead of animating a silent clip.
        song.stop_playing()
        track.clip_slots[0].is_playing = False
        self.controller.tick()
        for pad_index in (1, 2, 3):
            self.assertEqual(
                self.surface.pad_colours[pad_index],
                PadColour.STEP_CONT_MATCHED_LOW,
            )
        self.clock.advance(1.5)
        self.controller.tick()
        for pad_index in (1, 2, 3):
            self.assertEqual(
                self.surface.pad_colours[pad_index],
                PadColour.STEP_CONT_MATCHED_LOW,
            )

    def test_other_start_continuation_breathes_in_dim_blue(self):
        self.assertEqual(
            STEP_CONT_OTHER_RGBS, ((0, 0, 10), (0, 0, 17), (0, 0, 24))
        )
        self.assertEqual(STEP_OTHER_DIM_BLUE_RGB, (0, 0, 48))
        # Transport stopped: the continuation stays visible but static at
        # the lowest dim-blue level; the clock never moves it.
        self._make_long(64)
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_OTHER_LOW,
        )
        self.clock.advance(0.5)
        self.controller.tick()
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_OTHER_LOW,
        )
        self.clock.advance(0.5)
        self.controller.tick()
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_OTHER_LOW,
        )

    def test_static_states_stay_static_on_tick(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[note(60, 0.0), note(64, 0.25)],
        )
        self.controller.tick()
        calls_before = len(self.surface.pad_calls)
        colours_before = dict(self.surface.pad_colours)
        self.clock.advance(1.5)
        self.controller.tick()
        # No playhead, page, record or continuation change: no repaint.
        self.assertEqual(len(self.surface.pad_calls), calls_before)
        self.assertEqual(self.surface.pad_colours, colours_before)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.STEP_OTHER
        )

    def test_playhead_white_and_record_override_continuation(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.long_note(0, 3)
        # Slow tempo keeps the predicted playhead on step 2 while the clock
        # advances half a second for the breathing continuation levels.
        song.tempo = 20.0
        # Playhead on continuation cell 2 (step index 1): the yellow
        # playhead pulse targets pad 1 while the base frame keeps the
        # breathing continuation colour underneath it.
        song.is_playing = True
        track.clip_slots[0].is_playing = True
        clip.playing_position = 0.25
        self.controller.tick()
        self.assertTrue(
            any(
                pulse[0] == 1
                for pulse in self.surface.flash_pulses
                if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
            )
        )
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_MATCHED_LOW,
        )
        self.assertEqual(
            self.surface.pad_colours[2],
            PadColour.STEP_CONT_MATCHED_LOW,
        )
        # Musical breathing: the cycle is bar-locked to the clip's beat
        # grid, so half a second at 20 BPM (1/6 beat) keeps the level LOW
        # instead of advancing the old wall-clock cycle.
        self.clock.advance(0.5)
        self.controller.tick()
        self.assertTrue(
            any(
                pulse[0] == 1
                for pulse in self.surface.flash_pulses
                if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
            )
        )
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_MATCHED_LOW,
        )
        self.assertEqual(
            self.surface.pad_colours[2],
            PadColour.STEP_CONT_MATCHED_LOW,
        )

        # Held white overrides a continuation cell and discarding the hold
        # leaves the committed clip untouched.
        self.pad_press(2)
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.WHITE
        )
        self.controller.release_all()
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(60, 0.0, 1.0)],
        )
        self.assertEqual(
            self.surface.pad_colours[2],
            PadColour.STEP_CONT_MATCHED_LOW,
        )

        # Recording red overrides continuation everywhere and stays static.
        song.is_playing = False
        track.clip_slots[0].is_playing = False
        track.clip_slots[0].is_recording = True
        self.controller.tick()
        for pad_index in range(16):
            self.assertEqual(
                self.surface.pad_colours[pad_index], PadColour.STEP_RECORD
            )
        self.clock.advance(0.5)
        self.controller.tick()
        for pad_index in range(16):
            self.assertEqual(
                self.surface.pad_colours[pad_index], PadColour.STEP_RECORD
            )
        # Clearing record returns the continuation at its static lowest
        # level (nothing is sounding).
        track.clip_slots[0].is_recording = False
        self.controller.tick()
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_MATCHED_LOW,
        )


# ---------------------------------------------------------------------------
# Dim-pad pick
# ---------------------------------------------------------------------------


class DimPadPickTests(LongNotesTestCase):
    def test_melodic_dim_pick_auditions_activates_and_turns_bright(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(64, 0.0)]
        )
        clip = track.clip_slots[0].clip
        before = [(n.pitch, n.start_time, n.duration, n.id) for n in clip.notes]
        song.clear_undo_log()
        self.bridge.events.clear()
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_OTHER
        )

        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [64],
        )
        self.assertEqual(self.engine.active_selection.notes, (64,))
        self.assertIn("Picked", self.last_status())
        # No writes while held or on release.
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration, n.id) for n in clip.notes],
            before,
        )
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration, n.id) for n in clip.notes],
            before,
        )
        self.assertEqual(song.undo_groups, [])
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )

    def test_notes_mode_single_pick_syncs_keys_window(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(96, 0.0)]
        )
        self.assertEqual(self.engine.melodic_window_start, 35)
        self.bridge.events.clear()
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        selection = self.engine.active_selection
        self.assertEqual(selection.notes, (96,))
        self.assertEqual(
            self.engine.melodic_window_start + selection.pad_index, 56
        )
        self.assertEqual(
            self.engine.scale.degree_midi(56), 96
        )
        self.assertEqual(selection.display_code, 1)
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [96],
        )
        self.pad_release(0)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )

    def test_chord_pick_syncs_formula_and_inversion(self):
        # Formula sync: D seventh (62, 65, 69, 72) is a Fourth-degree
        # extended chord in the scale-bound family.
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[note(62, 0.0), note(65, 0.0), note(69, 0.0), note(72, 0.0)],
        )
        self.tap("BROWSE")
        self.tap("TYPE")
        self.assertEqual(self.engine.picker_mode, PickerMode.CHORDS)
        self.tap("BROWSE")
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (62, 65, 69, 72))
        self.assertEqual(self.engine.current_chord_formula().name, "Seventh")
        self.assertEqual(self.engine.current_chord_formula_index(), 1)
        self.assertEqual(self.engine.chord_inversion, 0)
        self.assertEqual(
            self.engine.melodic_window_start
            + self.engine.active_selection.pad_index,
            self.engine.scale.degree_position_for_pitch(62),
        )
        self.pad_release(0)
        # New steps reuse the picked voicing.
        self.pad_tap(4)
        self.assertEqual(
            sorted(
                (n.pitch, n.start_time)
                for n in track.clip_slots[0].clip.notes
            ),
            [(62, 0.0), (62, 1.0), (65, 0.0), (65, 1.0),
             (69, 0.0), (69, 1.0), (72, 0.0), (72, 1.0)],
        )

        # Inversion sync: C triad first inversion (64, 67, 72).
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0,
            notes=[note(64, 0.0), note(67, 0.0), note(72, 0.0)],
        )
        self.tap("BROWSE")
        self.tap("TYPE")
        self.tap("BROWSE")
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (64, 67, 72))
        self.assertEqual(self.engine.current_chord_formula().name, "Triad")
        self.assertEqual(self.engine.current_chord_formula_index(), 0)
        self.assertEqual(self.engine.chord_inversion, 1)
        self.pad_release(0)
        self.pad_tap(4)
        self.assertEqual(
            sorted(
                (n.pitch, n.start_time)
                for n in track.clip_slots[0].clip.notes
            ),
            [(64, 0.0), (64, 1.0), (67, 0.0), (67, 1.0),
             (72, 0.0), (72, 1.0)],
        )

    def test_drum_dim_pick_selects_first_other_voice_and_cycles(self):
        song, track, _rack = self.add_drums(
            populated=(36, 37, 38),
            clip_length=4.0,
            notes=[note(37, 0.0), note(38, 0.0), note(38, 0.25)],
        )
        clip = track.clip_slots[0].clip
        before = [(n.pitch, n.start_time, n.duration, n.id) for n in clip.notes]
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_OTHER
        )
        self.bridge.events.clear()
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (37,))
        self.assertEqual(self.engine.active_selection.drum_note, 37)
        self.assertIn("Picked Drum", self.last_status())
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [37],
        )
        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (38,))
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [38],
        )
        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (37,))
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [37],
        )
        # Clip is unchanged at every push and on release.
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration, n.id) for n in clip.notes],
            before,
        )
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration, n.id) for n in clip.notes],
            before,
        )
        self.assertEqual(song.undo_groups, [])
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )

    def test_drum_voice_pick_cycles_from_active_on_lit_step(self):
        song, track, _rack = self.add_drums(
            populated=(36, 38, 42),
            clip_length=4.0,
            notes=[
                note(36, 0.0),
                note(38, 0.0),
                note(42, 0.0),
            ],
        )
        clip = track.clip_slots[0].clip
        before = [(n.pitch, n.start_time, n.duration, n.id) for n in clip.notes]
        self.engine.select_drum_note(38)
        self.controller.handle(Refresh())
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        self.bridge.events.clear()
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (38,))
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [38],
        )
        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (42,))
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [42],
        )
        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (36,))
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [36],
        )
        self.pad_release(0)
        self.assertEqual(self.engine.active_selection.notes, (36,))
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration, n.id) for n in clip.notes],
            before,
        )
        self.assertEqual(song.undo_groups, [])
        # The last picked voice is now the active selection for new steps.
        self.pad_tap(1)
        self.assertEqual(
            sorted((n.pitch, n.start_time) for n in clip.notes),
            [(36, 0.0), (36, 0.25), (38, 0.0), (42, 0.0)],
        )

    def test_drum_dim_pick_safe_single_and_zero_voice_steps(self):
        # One other voice: repeated pushes stay on it and release is safe.
        song, track, _rack = self.add_drums(
            populated=(36, 37),
            clip_length=4.0,
            notes=[note(37, 0.0)],
        )
        clip = track.clip_slots[0].clip
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (37,))
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes], [(37, 0.0)]
        )
        # Zero voices (empty step): regular draft audition-add behavior.
        self.bridge.events.clear()
        self.pad_press(1)
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [37],
        )
        self.pad_release(1)
        self.assertEqual(
            sorted((n.pitch, n.start_time) for n in clip.notes),
            [(37, 0.0), (37, 0.25)],
        )

    def test_missing_bridge_dim_pick_reports_code_90_and_selects(self):
        song, track, _device, _params = make_melodic_song(
            clip_length=4.0, notes=[note(64, 0.0)]
        )
        self.make_controller(song=song, with_bridge=False)
        self.enter_steps()
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        self.assertEqual(self.engine.active_selection.notes, (64,))
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in track.clip_slots[0].clip.notes],
            [(64, 0.0)],
        )
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_BRIDGE)
        # Next display action clears the latched error code.
        self.tap("S2")
        self.assertEqual(self.controller.display_value, 2)

    def test_bright_empty_and_edited_steps_keep_draft_audition_behavior(self):
        # Bright occupied step: draft-audition keeps the step on release.
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.bridge.events.clear()
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [60],
        )
        self.assertNotIn("Picked", self.last_status())
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            [(60, 0.0, 0.25)],
        )
        self.assertEqual(self.engine.active_selection.notes, (60,))

        # Empty step: draft-audition then release adds the active selection.
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]
        self.bridge.events.clear()
        self.pad_press(2)
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [60],
        )
        self.assertNotIn("Picked", self.last_status())
        self.pad_release(2)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(60, 0.5)],
        )

        # Already-edited held step: encoder push auditions the draft and
        # release commits the edited note.
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.pad_press(0)
        self.encoder(1)
        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [62],
        )
        self.assertNotIn("Picked", self.last_status())
        self.pad_release(0)
        self.assertEqual([n.pitch for n in clip.notes], [62])

    def test_dim_pick_then_pitch_edit_follows_selection_and_undo(self):
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(64, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (64,))
        self.encoder(1)
        self.assertEqual(
            [n.pitch for n in self.steps.held_step_notes], [65]
        )
        self.assertEqual([n.pitch for n in clip.notes], [64])
        self.push_undo_snapshot(clip)
        self.pad_release(0)
        self.assertEqual([n.pitch for n in clip.notes], [65])
        self.assertEqual(self.engine.active_selection.notes, (65,))
        self.assertEqual(
            self.engine.melodic_window_start
            + self.engine.active_selection.pad_index,
            self.engine.scale.degree_position_for_pitch(65),
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        # The next empty step naturally reuses the edited pitch.
        self.pad_tap(4)
        self.assertEqual(
            sorted((n.pitch, n.start_time) for n in clip.notes),
            [(65, 0.0), (65, 1.0)],
        )
        self.tap("REVERSE")
        self.assertEqual([n.pitch for n in clip.notes], [64])
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_OTHER
        )

    def test_ticket29_behaviors_remain_intact_with_long_note_changes(self):
        # Single edited step ignores a second pad press (existing safety).
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.pad_press(0)
        self.knob(0, 104)  # absolute K1 position -> velocity 104
        self.pad_press(2)
        self.assertIsNone(self.steps.long_note_range)
        self.pad_release(2)
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(60, 104)]
        )

        # SIZE batch toggle still works and is one undo group.
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]
        self.press("SIZE")
        self.pad_press(0)
        self.pad_press(2)
        self.pad_release(0)
        self.pad_release(2)
        self.release("SIZE")
        self.assertTrue(slot.has_clip)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(60, 0.0), (60, 0.5)],
        )
        self.assertEqual(len(song.undo_groups), 1)

        # TYPE+S preset arming and presets still work on a held step.
        song, track, _device, _params = self.add_melodic(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.press("TYPE")
        self.press("S2")
        self.release("S2")
        self.release("TYPE")
        self.pad_press(0)
        self.press("S1")
        self.release("S1")
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.25
        )
        self.assertEqual(self.controller.display_value, 1)
        self.pad_release(0)


if __name__ == "__main__":
    unittest.main()
