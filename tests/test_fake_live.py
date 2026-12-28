import sys
import types
import unittest
from unittest import mock

from F1HidMain.backend import (
    ClipKind,
    ClipNote,
    ClipNoteUpdate,
    TrackMode,
)
from tests.fakes.live import (
    FakeChain,
    FakeDevice,
    FakeDeviceParameter,
    FakeDrumPad,
    FakeLomBackend,
    FakeNote,
    FakeSong,
    FakeTrack,
    RecordingQuantization,
    make_drum_rack,
)


class FakeLomBackendTests(unittest.TestCase):
    def test_song_scale_root_and_transport_state(self):
        song = FakeSong(root_note=2, scale_name="Dorian", scale_intervals=[0, 2, 3, 5, 7, 9, 10])

        self.assertEqual(song.root_note, 2)
        self.assertEqual(song.scale_name, "Dorian")
        self.assertEqual(song.scale_intervals, [0, 2, 3, 5, 7, 9, 10])
        self.assertFalse(song.is_playing)
        song.start_playing()
        self.assertTrue(song.is_playing)
        song.stop_playing()
        self.assertFalse(song.is_playing)
        self.assertIsInstance(song.midi_recording_quantization, int)
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        self.assertEqual(song.midi_recording_quantization, RecordingQuantization.QUARTER)

    def test_song_undo_calls_and_undo_step_grouping(self):
        song = FakeSong()
        undone = []
        song.push_undo(lambda: undone.append(True))

        song.begin_undo_step()
        song.undo()
        song.end_undo_step()

        self.assertEqual(song.undo_calls, 1)
        self.assertEqual(undone, [True])
        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)

    def test_selected_track_and_clip_slot(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")], clip_slots_count=2)
        song = FakeSong(tracks=[track])

        song.select_track(track, clip_slot_index=1)

        self.assertIs(song.view.selected_track, track)
        self.assertIs(song.view.highlighted_clip_slot, track.clip_slots[1])
        self.assertFalse(track.arm)
        track.arm = True
        self.assertTrue(track.arm)

    def test_clip_slot_create_clip_and_add_read_remove_notes(self):
        slot = FakeTrack(clip_slots_count=1).clip_slots[0]
        self.assertFalse(slot.has_clip)
        self.assertIsNone(slot.clip)

        slot.create_clip(4.0)
        self.assertTrue(slot.has_clip)
        clip = slot.clip
        self.assertEqual(clip.length, 4.0)

        clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 38, "start_time": 0.5, "duration": 0.25, "velocity": 90},
                ]
            }
        )
        notes = clip.get_notes_extended(from_time=0.0, from_pitch=0, time_span=4.0, pitch_span=128)
        self.assertEqual([(n.pitch, n.start_time, n.duration, n.velocity) for n in notes], [
            (36, 0.0, 0.25, 100),
            (38, 0.5, 0.25, 90),
        ])
        self.assertIsInstance(notes[0], FakeNote)

        clip.apply_note_modifications(
            [FakeNote(pitch=36, start_time=0.0, duration=0.5, velocity=110, id=notes[0].id)]
        )
        updated = clip.get_notes_extended(from_time=0.0, from_pitch=36, time_span=4.0, pitch_span=1)
        self.assertEqual(updated[0].duration, 0.5)
        self.assertEqual(updated[0].velocity, 110)

        clip.remove_notes_extended(from_time=0.0, from_pitch=36, time_span=4.0, pitch_span=1)
        remaining = clip.get_notes_extended(from_time=0.0, from_pitch=0, time_span=4.0, pitch_span=128)
        self.assertEqual([note.pitch for note in remaining], [38])

    def test_drum_rack_pads_filter_empty_pads_and_sort_notes(self):
        device = FakeDevice(
            name="Drum Rack",
            drum_pads=[
                FakeDrumPad.populated(40),
                FakeDrumPad(note=38),
                FakeDrumPad.populated(36),
            ],
        )
        track = FakeTrack(name="Drums", devices=[device])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)

        self.assertEqual(backend.selected_track_mode(), TrackMode.DRUM)
        self.assertEqual(
            [slot.note for slot in backend.drum_pads() if slot.populated],
            [36, 40],
        )

    def test_backend_track_modes_and_root_note(self):
        drum_track = FakeTrack(name="Drums", devices=[make_drum_rack((36,))])
        melodic_track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        audio_track = FakeTrack(name="Audio", has_midi_input=False)
        empty_track = FakeTrack(name="Empty MIDI", devices=[])
        song = FakeSong(tracks=[drum_track, melodic_track, audio_track, empty_track], root_note=5)
        backend = FakeLomBackend(song)

        song.select_track(drum_track)
        self.assertEqual(backend.selected_track_mode(), TrackMode.DRUM)
        song.select_track(melodic_track)
        self.assertEqual(backend.selected_track_mode(), TrackMode.MELODIC)
        self.assertEqual(backend.song_root_note(), 5)
        song.select_track(audio_track)
        self.assertEqual(backend.selected_track_mode(), TrackMode.NONE)
        song.select_track(empty_track)
        self.assertEqual(backend.selected_track_mode(), TrackMode.NONE)

    def test_highlighted_clip_slot_track_overrides_stale_selected_track(self):
        drum_track = FakeTrack(name="Drums", devices=[make_drum_rack((36,))])
        melodic_track = FakeTrack(
            name="Synth", devices=[FakeDevice(name="Drift")], clip_slots_count=1
        )
        song = FakeSong(tracks=[drum_track, melodic_track])
        song.select_track(drum_track)
        slot = melodic_track.clip_slots[0]
        slot.create_clip(4.0)
        song.view.highlighted_clip_slot = slot
        backend = FakeLomBackend(song)

        # Startup/selected-track context uses Live's selected track even if
        # a highlighted slot from another track is still present.
        self.assertIs(song.view.selected_track, drum_track)
        self.assertIs(backend.selected_track(), drum_track)
        self.assertEqual(backend.selected_track_mode(), TrackMode.DRUM)

        # A highlighted clip-slot event switches context to the clip slot's
        # track even when Song.view.selected_track is stale.
        backend.prefer_highlighted_clip_slot()
        self.assertIs(backend.selected_track(), melodic_track)
        self.assertEqual(backend.selected_track_mode(), TrackMode.MELODIC)
        self.assertIs(backend.selected_clip_slot(), slot)

        # An explicit track selection (track header) takes precedence while
        # the old highlighted slot is still on the other track. The resolved
        # clip slot follows the selected track at the same scene index.
        backend.prefer_selected_track()
        self.assertIs(backend.selected_track(), drum_track)
        self.assertEqual(backend.selected_track_mode(), TrackMode.DRUM)
        self.assertIs(backend.selected_clip_slot(), drum_track.clip_slots[0])

    def test_clip_slot_track_resolves_callable_canonical_parent(self):
        track = FakeTrack(
            name="Synth", devices=[FakeDevice(name="Drift")]
        )
        song = FakeSong(tracks=[track])
        song.select_track(track)

        class CallableParentSlot:
            def canonical_parent(self):
                return track

        song.view._highlighted_clip_slot = CallableParentSlot()
        backend = FakeLomBackend(song)
        backend.prefer_highlighted_clip_slot()

        self.assertIs(backend.selected_track(), track)
        self.assertEqual(backend.selected_track_mode(), TrackMode.MELODIC)

    def test_drum_rack_nested_inside_rack_is_detected_as_drum_mode(self):
        inner_rack = make_drum_rack((36, 40))
        outer_rack = FakeDevice(name="808 Boom Kit")
        outer_rack.chains = [FakeChain(devices=[inner_rack])]
        track = FakeTrack(name="Drums", devices=[outer_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)

        self.assertEqual(backend.selected_track_mode(), TrackMode.DRUM)
        self.assertEqual(
            [slot.note for slot in backend.drum_pads() if slot.populated],
            [36, 40],
        )

    def test_non_drum_device_with_raising_has_drum_pads_stays_melodic(self):
        class DriftLikeDevice:
            can_have_drum_pads = False
            name = "Drift"

            @property
            def has_drum_pads(self):
                raise RuntimeError("Only drum racks can have pads!")

            @property
            def chains(self):
                return ()

        track = FakeTrack(name="Drift", devices=[DriftLikeDevice()])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)

        self.assertEqual(backend.selected_track_mode(), TrackMode.MELODIC)

    def test_rack_without_drum_rack_stays_melodic(self):
        inner = FakeDevice(name="Drift")
        outer = FakeDevice(name="Instrument Rack")
        outer.chains = [FakeChain(devices=[inner])]
        track = FakeTrack(name="Synth", devices=[outer])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)

        self.assertEqual(backend.selected_track_mode(), TrackMode.MELODIC)

    def test_make_drum_rack_models_sixteen_visible_pads(self):
        rack = make_drum_rack((36, 40), empty_notes=(38,))

        self.assertEqual(len(rack.drum_pads), 16)
        self.assertEqual([pad.note for pad in rack.drum_pads], list(range(36, 52)))
        self.assertEqual(
            [pad.note for pad in rack.drum_pads if pad.chains],
            [36, 40],
        )

    def test_drum_pads_expose_sixteen_slots_ordered_from_note_36(self):
        rack = make_drum_rack((37, 51), empty_notes=(38,))
        track = FakeTrack(name="Drums", devices=[rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)

        pads = backend.drum_pads()

        self.assertEqual(len(pads), 16)
        self.assertEqual([pad.index for pad in pads], list(range(16)))
        self.assertEqual([pad.note for pad in pads], list(range(36, 52)))
        self.assertEqual([pad.note for pad in pads if pad.populated], [37, 51])

    def test_selected_clip_state_reports_empty_midi_and_audio_slots(self):
        rack = make_drum_rack((36,))
        track = FakeTrack(name="Drums", devices=[rack], clip_slots_count=3)
        song = FakeSong(tracks=[track])
        song.select_track(track, clip_slot_index=0)
        backend = FakeLomBackend(song)

        state = backend.selected_clip_state()
        self.assertEqual(state.kind, ClipKind.EMPTY)
        self.assertFalse(state.has_clip)
        self.assertFalse(state.is_midi)
        self.assertFalse(state.is_audio)
        self.assertEqual(state.notes, ())

        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {"notes": [{"pitch": 36, "start_time": 0.25, "duration": 0.25, "velocity": 100}]}
        )
        state = backend.selected_clip_state()
        self.assertEqual(state.kind, ClipKind.MIDI)
        self.assertTrue(state.has_clip)
        self.assertTrue(state.is_midi)
        self.assertFalse(state.is_audio)
        self.assertEqual(state.length, 4.0)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration, n.velocity) for n in state.notes],
            [(36, 0.25, 0.25, 100)],
        )

        audio_slot = track.clip_slots[1]
        audio_slot.create_clip(4.0)
        audio_slot.clip.is_audio_clip = True
        audio_slot.clip.is_midi_clip = False
        song.select_track(track, clip_slot_index=1)
        state = backend.selected_clip_state()
        self.assertEqual(state.kind, ClipKind.AUDIO)
        self.assertTrue(state.has_clip)
        self.assertFalse(state.is_midi)
        self.assertTrue(state.is_audio)

        song.select_track(track, clip_slot_index=2)
        self.assertEqual(backend.selected_clip_state().kind, ClipKind.EMPTY)

        song.view.highlighted_clip_slot = None
        self.assertEqual(backend.selected_clip_state().kind, ClipKind.NONE)

    def test_selected_clip_state_reads_full_sixty_four_step_span(self):
        track = FakeTrack(name="Drums", devices=[make_drum_rack((36,))])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        slot = track.clip_slots[0]
        slot.create_clip(8.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 38, "start_time": 3.75, "duration": 0.25, "velocity": 100},
                    {"pitch": 40, "start_time": 4.0, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        backend = FakeLomBackend(song)

        state = backend.selected_clip_state()

        self.assertEqual(state.length, 8.0)
        self.assertEqual([n.pitch for n in state.notes], [36, 38, 40])
        self.assertEqual(
            [(n.pitch, n.start_time) for n in backend.read_clip_notes(0.0, 4.0)],
            [(36, 0.0), (38, 3.75)],
        )
        self.assertEqual(
            [(n.pitch, n.start_time) for n in backend.read_clip_notes(0.5, 0.5)],
            [],
        )

    def test_read_clip_notes_spans_full_clip_and_ignores_audio_or_empty_slots(self):
        track = FakeTrack(
            name="Synth",
            devices=[FakeDevice(name="Drift")],
            clip_slots_count=3,
        )
        song = FakeSong(tracks=[track])
        song.select_track(track, clip_slot_index=0)
        slot = track.clip_slots[0]
        slot.create_clip(8.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 64, "start_time": 4.5, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        audio_slot = track.clip_slots[1]
        audio_slot.create_clip(4.0)
        audio_slot.clip.is_audio_clip = True
        audio_slot.clip.is_midi_clip = False
        backend = FakeLomBackend(song)

        self.assertEqual(
            [(n.pitch, n.start_time) for n in backend.read_clip_notes(0.0, 8.0)],
            [(60, 0.0), (64, 4.5)],
        )
        song.select_track(track, clip_slot_index=1)
        self.assertEqual(backend.read_clip_notes(0.0, 8.0), ())
        song.select_track(track, clip_slot_index=2)
        self.assertEqual(backend.read_clip_notes(0.0, 8.0), ())

    def test_read_clip_notes_follows_selected_clip_slot(self):
        track = FakeTrack(
            name="Drums",
            devices=[make_drum_rack((36, 38))],
            clip_slots_count=2,
        )
        first = track.clip_slots[0]
        first.create_clip(4.0)
        first.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}
                ]
            }
        )
        second = track.clip_slots[1]
        second.create_clip(4.0)
        second.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 38, "start_time": 0.25, "duration": 0.25, "velocity": 100}
                ]
            }
        )
        song = FakeSong(tracks=[track])
        song.select_track(track, clip_slot_index=0)
        backend = FakeLomBackend(song)

        self.assertEqual(
            [(n.pitch, n.start_time) for n in backend.read_clip_notes(0.0, 4.0)],
            [(36, 0.0)],
        )
        song.select_track(track, clip_slot_index=1)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in backend.read_clip_notes(0.0, 4.0)],
            [(38, 0.25)],
        )

    def test_create_clip_creates_one_bar_midi_clip_and_fails_safely(self):
        track = FakeTrack(name="Drums", devices=[make_drum_rack((36,))])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)

        self.assertTrue(backend.create_clip(4.0))
        self.assertTrue(track.clip_slots[0].has_clip)
        self.assertEqual(track.clip_slots[0].clip.length, 4.0)
        self.assertIsInstance(track.clip_slots[0].clip, object)

        # An existing clip is left untouched by create_clip.
        slot = track.clip_slots[0]
        slot.clip.add_new_notes(
            {"notes": [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}]}
        )
        self.assertTrue(backend.create_clip(4.0))
        self.assertEqual(len(slot.clip.notes), 1)

        song.view.highlighted_clip_slot = None
        self.assertFalse(backend.create_clip(4.0))

        song.select_track(track)
        slot.delete_clip()

        def boom(length):
            raise RuntimeError("clip creation failed")

        slot.create_clip = boom
        self.assertFalse(backend.create_clip(4.0))
        self.assertFalse(slot.has_clip)

    def test_add_and_remove_clip_notes_match_pitch_and_start_time(self):
        track = FakeTrack(name="Drums", devices=[make_drum_rack((36, 38))])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)
        self.assertTrue(backend.create_clip(4.0))

        self.assertTrue(
            backend.add_clip_notes(
                [ClipNote(pitch=36, start_time=0.5, duration=0.25, velocity=100)]
            )
        )
        clip = track.clip_slots[0].clip
        self.assertEqual(len(clip.notes), 1)
        self.assertEqual(
            (clip.notes[0].pitch, clip.notes[0].start_time, clip.notes[0].duration, clip.notes[0].velocity),
            (36, 0.5, 0.25, 100),
        )

        # Another voice and another step at the same start stay untouched.
        clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 38, "start_time": 0.5, "duration": 0.25, "velocity": 100},
                    {"pitch": 36, "start_time": 0.75, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        self.assertTrue(backend.remove_clip_notes(36, 0.5, 1e-3))
        remaining = [(n.pitch, n.start_time) for n in clip.notes]
        self.assertEqual(remaining, [(38, 0.5), (36, 0.75)])

        # Matching allows a small epsilon around the step start.
        clip.add_new_notes(
            {"notes": [{"pitch": 36, "start_time": 0.7504, "duration": 0.25, "velocity": 100}]}
        )
        self.assertTrue(backend.remove_clip_notes(36, 0.75, 1e-3))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(38, 0.5)],
        )

        song.view.highlighted_clip_slot = None
        self.assertFalse(
            backend.add_clip_notes(
                [ClipNote(pitch=36, start_time=0.0, duration=0.25, velocity=100)]
            )
        )
        self.assertFalse(backend.remove_clip_notes(36, 0.5, 1e-3))

    def test_update_clip_notes_modifies_fields_preserving_note_identity(self):
        track = FakeTrack(name="Drums", devices=[make_drum_rack((36, 38))])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)
        self.assertTrue(backend.create_clip(4.0))
        self.assertTrue(
            backend.add_clip_notes(
                [
                    ClipNote(pitch=36, start_time=0.0, duration=0.25, velocity=100),
                    ClipNote(pitch=38, start_time=0.0, duration=0.25, velocity=100),
                    ClipNote(pitch=36, start_time=0.5, duration=0.25, velocity=100),
                ]
            )
        )
        clip = track.clip_slots[0].clip
        original_ids = sorted(note.id for note in clip.notes)
        state = backend.selected_clip_state()
        target = next(
            note
            for note in state.notes
            if note.pitch == 36 and note.start_time == 0.0
        )
        self.assertIsNotNone(target.note_id)

        self.assertTrue(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=target.note_id,
                        original_pitch=target.pitch,
                        original_start_time=target.start_time,
                        pitch=38,
                        start_time=0.025,
                        duration=0.75,
                        velocity=90,
                    )
                ],
                1e-3,
            )
        )

        updated = next(note for note in clip.notes if note.id == target.note_id)
        self.assertEqual(
            (updated.pitch, updated.start_time, updated.duration, updated.velocity),
            (38, 0.025, 0.75, 90),
        )
        self.assertEqual(sorted(note.id for note in clip.notes), original_ids)
        untouched = [
            (note.pitch, note.start_time, note.duration, note.velocity)
            for note in clip.notes
            if note.id != target.note_id
        ]
        self.assertEqual(
            untouched,
            [(38, 0.0, 0.25, 100), (36, 0.5, 0.25, 100)],
        )

    def test_add_clip_notes_and_read_preserve_probability(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)
        self.assertTrue(backend.create_clip(4.0))
        self.assertTrue(
            backend.add_clip_notes(
                [
                    ClipNote(
                        pitch=60,
                        start_time=0.0,
                        duration=0.25,
                        velocity=100,
                        probability=0.4,
                    )
                ]
            )
        )
        clip = track.clip_slots[0].clip
        self.assertAlmostEqual(clip.notes[0].probability, 0.4)
        notes = backend.selected_clip_state().notes
        self.assertEqual(len(notes), 1)
        self.assertAlmostEqual(notes[0].probability, 0.4)

    def test_update_clip_notes_changes_probability_and_preserves_other_fields(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        clip = slot.clip
        clip.add_new_notes(
            {
                "notes": [
                    {
                        "pitch": 60,
                        "start_time": 0.0,
                        "duration": 0.25,
                        "velocity": 100,
                        "probability": 0.4,
                        "velocity_deviation": 0.2,
                        "release_velocity": 30.0,
                    }
                ]
            }
        )
        backend = FakeLomBackend(song)
        target = backend.selected_clip_state().notes[0]

        # Editing velocity leaves probability and other fields untouched.
        self.assertTrue(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=target.note_id,
                        original_pitch=60,
                        original_start_time=0.0,
                        velocity=80,
                    )
                ],
                1e-3,
            )
        )
        note = clip.notes[0]
        self.assertEqual(note.velocity, 80)
        self.assertAlmostEqual(note.probability, 0.4)
        self.assertAlmostEqual(note.velocity_deviation, 0.2)
        self.assertAlmostEqual(note.release_velocity, 30.0)

        # Editing probability updates only that field's value and keeps identity.
        self.assertTrue(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=target.note_id,
                        original_pitch=60,
                        original_start_time=0.0,
                        probability=0.55,
                    )
                ],
                1e-3,
            )
        )
        note = clip.notes[0]
        self.assertEqual(note.id, target.note_id)
        self.assertEqual(note.velocity, 80)
        self.assertAlmostEqual(note.probability, 0.55)
        self.assertAlmostEqual(note.velocity_deviation, 0.2)
        self.assertAlmostEqual(note.release_velocity, 30.0)

    def test_update_clip_notes_matches_by_pitch_and_start_without_note_id(self):
        track = FakeTrack(name="Drums", devices=[make_drum_rack((36,))])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)
        self.assertTrue(backend.create_clip(4.0))
        self.assertTrue(
            backend.add_clip_notes(
                [
                    ClipNote(pitch=36, start_time=0.0, duration=0.25, velocity=100),
                    ClipNote(pitch=36, start_time=0.5, duration=0.25, velocity=100),
                ]
            )
        )

        self.assertTrue(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=None,
                        original_pitch=36,
                        original_start_time=0.5,
                        velocity=110,
                    )
                ],
                1e-3,
            )
        )

        clip = track.clip_slots[0].clip
        self.assertEqual(
            [(n.start_time, n.velocity) for n in clip.notes],
            [(0.0, 100), (0.5, 110)],
        )

    def test_update_clip_notes_missing_target_or_non_midi_clip_fails(self):
        track = FakeTrack(name="Drums", devices=[make_drum_rack((36,))])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)
        self.assertFalse(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=1,
                        original_pitch=36,
                        original_start_time=0.0,
                        velocity=90,
                    )
                ],
                1e-3,
            )
        )
        self.assertTrue(backend.create_clip(4.0))
        self.assertTrue(
            backend.add_clip_notes(
                [ClipNote(pitch=36, start_time=0.0, duration=0.25, velocity=100)]
            )
        )

        self.assertFalse(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=None,
                        original_pitch=40,
                        original_start_time=0.0,
                        velocity=90,
                    )
                ],
                1e-3,
            )
        )
        self.assertEqual(track.clip_slots[0].clip.notes[0].velocity, 100)

        song.view.highlighted_clip_slot = None
        self.assertFalse(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=None,
                        original_pitch=36,
                        original_start_time=0.0,
                        velocity=90,
                    )
                ],
                1e-3,
            )
        )

    def test_update_clip_notes_falls_back_when_apply_note_modifications_fails(self):
        track = FakeTrack(name="Drums", devices=[make_drum_rack((36,))])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)
        self.assertTrue(backend.create_clip(4.0))
        self.assertTrue(
            backend.add_clip_notes(
                [
                    ClipNote(
                        pitch=36,
                        start_time=0.0,
                        duration=0.25,
                        velocity=100,
                        probability=0.4,
                    )
                ]
            )
        )
        clip = track.clip_slots[0].clip
        target = backend.selected_clip_state().notes[0]

        def fail(notes):
            raise RuntimeError("apply failed")

        clip.apply_note_modifications = fail
        self.assertTrue(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=target.note_id,
                        original_pitch=36,
                        original_start_time=0.0,
                        duration=0.5,
                        velocity=80,
                    )
                ],
                1e-3,
            )
        )
        self.assertEqual(len(clip.notes), 1)
        self.assertEqual(
            (
                clip.notes[0].pitch,
                clip.notes[0].start_time,
                clip.notes[0].duration,
                clip.notes[0].velocity,
            ),
            (36, 0.0, 0.5, 80),
        )
        self.assertAlmostEqual(clip.notes[0].probability, 0.4)

    def test_update_clip_notes_accepts_dict_notes_and_sends_note_id_dicts(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        clip = slot.clip
        applied = []

        def get_notes_extended(
            from_time=0.0, from_pitch=0, time_span=None, pitch_span=128
        ):
            return [
                {
                    "note_id": 7,
                    "pitch": 60,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                    "mute": False,
                    "probability": 1.0,
                    "velocity_deviation": 0.0,
                    "release_velocity": 64.0,
                }
            ]

        def apply_note_modifications(notes):
            applied.extend(notes)

        clip.get_notes_extended = get_notes_extended
        clip.apply_note_modifications = apply_note_modifications
        backend = FakeLomBackend(song)

        self.assertTrue(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=7,
                        original_pitch=60,
                        original_start_time=0.0,
                        velocity=50,
                    )
                ],
                1e-3,
            )
        )

        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]["note_id"], 7)
        self.assertEqual(applied[0]["pitch"], 60)
        self.assertEqual(applied[0]["start_time"], 0.0)
        self.assertEqual(applied[0]["duration"], 0.25)
        self.assertEqual(applied[0]["velocity"], 50)

    def test_backend_exposes_scale_name_intervals_root_and_selected_device(self):
        device = FakeDevice(name="Drift")
        track = FakeTrack(name="Synth", devices=[device])
        track.view.selected_device = device
        song = FakeSong(
            tracks=[track],
            root_note=3,
            scale_name="Minor",
            scale_intervals=[0, 2, 3, 5, 7, 8, 10],
        )
        song.select_track(track)
        backend = FakeLomBackend(song)

        self.assertEqual(backend.song_root_note(), 3)
        self.assertEqual(backend.song_scale_name(), "Minor")
        self.assertEqual(
            backend.song_scale_intervals(), (0, 2, 3, 5, 7, 8, 10)
        )
        self.assertIs(backend.selected_device(), device)

        song.view.selected_track = None
        self.assertIsNone(backend.selected_device())

    def test_backend_set_song_root_note_writes_and_reads_back(self):
        song = FakeSong(root_note=0)
        backend = FakeLomBackend(song)
        calls = []
        song.add_root_note_listener(lambda: calls.append(song.root_note))

        self.assertTrue(backend.set_song_root_note(5))
        self.assertEqual(song.root_note, 5)
        self.assertEqual(calls, [5])

    def test_backend_set_song_root_note_rejects_invalid_values(self):
        song = FakeSong(root_note=3)
        backend = FakeLomBackend(song)
        calls = []
        song.add_root_note_listener(lambda: calls.append(song.root_note))

        for value in (-1, 12, 13, None, True, False, 2.5, "2", object()):
            with self.subTest(value=value):
                self.assertFalse(backend.set_song_root_note(value))
        self.assertEqual(song.root_note, 3)
        self.assertEqual(calls, [])

    def test_backend_set_song_root_note_reports_setter_and_readback_failures(self):
        class FailingRootSong(FakeSong):
            @property
            def root_note(self):
                return self._root_note

            @root_note.setter
            def root_note(self, value):
                raise RuntimeError("root write blocked")

        class IgnoringRootSong(FakeSong):
            @property
            def root_note(self):
                return self._root_note

            @root_note.setter
            def root_note(self, value):
                pass

        failing = FailingRootSong(root_note=4)
        self.assertFalse(FakeLomBackend(failing).set_song_root_note(7))
        self.assertEqual(failing.root_note, 4)

        ignoring = IgnoringRootSong(root_note=4)
        self.assertFalse(FakeLomBackend(ignoring).set_song_root_note(7))
        self.assertEqual(ignoring.root_note, 4)

    def test_song_scale_listeners_fire_when_scale_changes(self):
        song = FakeSong()
        calls = []
        callbacks = {
            "root_note": lambda: calls.append("root_note"),
            "scale_name": lambda: calls.append("scale_name"),
            "scale_intervals": lambda: calls.append("scale_intervals"),
        }
        for name, callback in callbacks.items():
            getattr(song, "add_%s_listener" % name)(callback)

        song.root_note = 5
        song.scale_name = "Dorian"
        song.scale_intervals = [0, 2, 3, 5, 7, 9, 10]
        self.assertEqual(calls, ["root_note", "scale_name", "scale_intervals"])

        for name, callback in callbacks.items():
            getattr(song, "remove_%s_listener" % name)(callback)
        song.root_note = 0
        self.assertEqual(calls, ["root_note", "scale_name", "scale_intervals"])

    def test_device_parameters_are_mutable(self):
        parameter = FakeDeviceParameter(name="Cutoff", value=0.5, min=0.0, max=1.0)
        device = FakeDevice(name="Drift", parameters=[parameter])

        parameter.value = 0.75

        self.assertEqual(device.parameters[0].value, 0.75)
        self.assertEqual(device.parameters[0].display_value, "0.75")


class LiveAdapterNoteApiTests(unittest.TestCase):
    def test_add_clip_notes_uses_live_midi_note_specification_objects(self):
        track = FakeTrack(name="Drums", devices=[make_drum_rack((36,))])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)
        self.assertTrue(backend.create_clip(4.0))
        clip = track.clip_slots[0].clip
        calls = []
        clip.add_new_notes = lambda payload: calls.append(payload)

        class ExampleSpecification:
            def __init__(
                self,
                pitch,
                start_time,
                duration,
                velocity,
                mute,
                probability=1.0,
            ):
                self.pitch = pitch
                self.start_time = start_time
                self.duration = duration
                self.velocity = velocity
                self.mute = mute
                self.probability = probability

        fake_live = types.SimpleNamespace(
            Clip=types.SimpleNamespace(
                MidiNoteSpecification=ExampleSpecification
            )
        )
        with mock.patch.dict(sys.modules, {"Live": fake_live}):
            self.assertTrue(
                backend.add_clip_notes(
                    [
                        ClipNote(
                            pitch=36,
                            start_time=0.5,
                            duration=0.25,
                            velocity=100,
                            probability=0.5,
                        )
                    ]
                )
            )

        self.assertEqual(len(calls), 1)
        payload = calls[0]
        self.assertIsInstance(payload, tuple)
        self.assertEqual(len(payload), 1)
        self.assertIsInstance(payload[0], ExampleSpecification)
        self.assertEqual(
            (
                payload[0].pitch,
                payload[0].start_time,
                payload[0].duration,
                payload[0].velocity,
                payload[0].mute,
                payload[0].probability,
            ),
            (36, 0.5, 0.25, 100, False, 0.5),
        )

    def test_update_clip_notes_mutates_note_objects_for_apply_note_modifications(self):
        class ExampleNote:
            def __init__(
                self,
                note_id,
                pitch,
                start_time,
                duration,
                velocity,
                mute=False,
                probability=1.0,
                velocity_deviation=0.0,
                release_velocity=64.0,
            ):
                self.note_id = note_id
                self.pitch = pitch
                self.start_time = start_time
                self.duration = duration
                self.velocity = velocity
                self.mute = mute
                self.probability = probability
                self.velocity_deviation = velocity_deviation
                self.release_velocity = release_velocity

        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        clip = slot.clip
        note = ExampleNote(7, 60, 0.0, 0.25, 100, probability=0.4)
        applied = []
        clip.get_notes_extended = lambda **kwargs: [note]
        clip.apply_note_modifications = lambda notes: applied.extend(notes)
        backend = FakeLomBackend(song)

        self.assertTrue(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=7,
                        original_pitch=60,
                        original_start_time=0.0,
                        pitch=62,
                        start_time=0.125,
                        duration=0.5,
                        velocity=50,
                        probability=0.7,
                    )
                ],
                1e-3,
            )
        )

        self.assertEqual(applied, [note])
        self.assertIs(applied[0], note)
        self.assertEqual(
            (note.pitch, note.start_time, note.duration, note.velocity),
            (62, 0.125, 0.5, 50),
        )
        self.assertAlmostEqual(note.probability, 0.7)


class LiveScaleCatalogAdapterTests(unittest.TestCase):
    FALLBACK_NAMES = (
        "Major",
        "Minor",
        "Dorian",
        "Phrygian",
        "Lydian",
        "Mixolydian",
        "Locrian",
        "Harmonic Minor",
        "Melodic Minor",
        "Major Pentatonic",
        "Minor Pentatonic",
        "Minor Blues",
        "Whole Tone",
        "Half-whole Dim.",
        "Whole-half Dim.",
        "Chromatic",
    )

    def test_scale_catalog_normalizes_entries_and_keeps_first_duplicate(self):
        song = FakeSong(
            scale_catalog=[
                ("Major", [0, 2, 4, 5, 7, 9, 11]),
                ("Major", [0, 2, 3]),
                ("Minor", (0, 2, 3, 5, 7, 8, 10)),
                ("", [0, 2]),
                ("BadZero", [2, 4, 5]),
                ("Unsorted", [0, 4, 2]),
                ("DuplicateInterval", [0, 2, 2, 4]),
                ("OutOfRange", [0, 12]),
                ("NonInt", [0, 2.5, 4]),
                ("NotList", None),
                "garbage",
                ("Chromatic", range(12)),
            ]
        )
        backend = FakeLomBackend(song)

        self.assertEqual(
            backend.scale_catalog(),
            (
                ("Major", (0, 2, 4, 5, 7, 9, 11)),
                ("Minor", (0, 2, 3, 5, 7, 8, 10)),
                ("Chromatic", tuple(range(12))),
            ),
        )

    def test_scale_catalog_deduplicates_names_case_insensitively(self):
        song = FakeSong(
            scale_catalog=[
                ("Major", [0, 2, 4, 5, 7, 9, 11]),
                ("major", [0, 2, 3]),
                ("Chromatic", range(12)),
            ]
        )
        backend = FakeLomBackend(song)

        self.assertEqual(
            backend.scale_catalog(),
            (
                ("Major", (0, 2, 4, 5, 7, 9, 11)),
                ("Chromatic", tuple(range(12))),
            ),
        )

    def test_scale_catalog_synthesizes_chromatic_when_missing(self):
        song = FakeSong(
            scale_catalog=[
                ("Major", [0, 2, 4, 5, 7, 9, 11]),
                ("Minor", [0, 2, 3, 5, 7, 8, 10]),
            ]
        )
        backend = FakeLomBackend(song)

        catalog = backend.scale_catalog()

        self.assertEqual(catalog[-1], ("Chromatic", tuple(range(12))))
        self.assertEqual(
            [name for name, _ in catalog], ["Major", "Minor", "Chromatic"]
        )

    def test_scale_catalog_falls_back_when_call_is_missing_or_failing(self):
        class MissingCatalogSong(FakeSong):
            get_all_scales_ordered = None

        class FailingCatalogSong(FakeSong):
            def get_all_scales_ordered(self):
                raise RuntimeError("catalog unavailable")

        for song in (FakeSong(), MissingCatalogSong(), FailingCatalogSong()):
            with self.subTest(song=type(song).__name__):
                catalog = FakeLomBackend(song).scale_catalog()
                self.assertEqual(
                    tuple(name for name, _ in catalog), self.FALLBACK_NAMES
                )
                intervals = dict(catalog)
                self.assertEqual(
                    intervals["Major"], (0, 2, 4, 5, 7, 9, 11)
                )
                self.assertEqual(
                    intervals["Minor"], (0, 2, 3, 5, 7, 8, 10)
                )
                self.assertEqual(
                    intervals["Whole Tone"], (0, 2, 4, 6, 8, 10)
                )
                self.assertEqual(
                    intervals["Half-whole Dim."],
                    (0, 1, 3, 4, 6, 7, 9, 10),
                )
                self.assertEqual(
                    intervals["Whole-half Dim."],
                    (0, 2, 3, 5, 6, 8, 9, 11),
                )
                self.assertEqual(
                    intervals["Chromatic"], tuple(range(12))
                )

    def test_scale_catalog_reads_live_song_class_api_when_song_lacks_method(self):
        class SongWithoutCatalogMethod(FakeSong):
            get_all_scales_ordered = None

        song = SongWithoutCatalogMethod()
        backend = FakeLomBackend(song)
        fake_live = types.SimpleNamespace(
            Song=types.SimpleNamespace(
                get_all_scales_ordered=lambda: [
                    ("Major", [0, 2, 4, 5, 7, 9, 11])
                ]
            )
        )

        with mock.patch.dict(sys.modules, {"Live": fake_live}):
            catalog = backend.scale_catalog()

        self.assertEqual(
            catalog,
            (
                ("Major", (0, 2, 4, 5, 7, 9, 11)),
                ("Chromatic", tuple(range(12))),
            ),
        )

    def test_set_song_scale_name_writes_and_reads_back(self):
        song = FakeSong(scale_name="Major")
        backend = FakeLomBackend(song)
        calls = []
        song.add_scale_name_listener(lambda: calls.append(song.scale_name))

        self.assertTrue(backend.set_song_scale_name("Dorian"))

        self.assertEqual(song.scale_name, "Dorian")
        self.assertEqual(calls, ["Dorian"])

    def test_set_song_scale_name_rejects_invalid_values(self):
        song = FakeSong(scale_name="Major")
        backend = FakeLomBackend(song)
        calls = []
        song.add_scale_name_listener(lambda: calls.append(song.scale_name))

        for value in ("", "   ", None, True, False, 12, object()):
            with self.subTest(value=value):
                self.assertFalse(backend.set_song_scale_name(value))
        self.assertEqual(song.scale_name, "Major")
        self.assertEqual(calls, [])

    def test_set_song_scale_name_reports_setter_and_readback_failures(self):
        class FailingScaleNameSong(FakeSong):
            @property
            def scale_name(self):
                return self._scale_name

            @scale_name.setter
            def scale_name(self, value):
                raise RuntimeError("scale write blocked")

        class IgnoringScaleNameSong(FakeSong):
            @property
            def scale_name(self):
                return self._scale_name

            @scale_name.setter
            def scale_name(self, value):
                pass

        failing = FailingScaleNameSong(scale_name="Major")
        self.assertFalse(FakeLomBackend(failing).set_song_scale_name("Dorian"))
        self.assertEqual(failing.scale_name, "Major")

        ignoring = IgnoringScaleNameSong(scale_name="Major")
        self.assertFalse(FakeLomBackend(ignoring).set_song_scale_name("Dorian"))
        self.assertEqual(ignoring.scale_name, "Major")


if __name__ == "__main__":
    unittest.main()
