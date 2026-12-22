import unittest

from F1Main.backend import TrackMode
from tests.fakes.live import (
    FakeApplicationView,
    FakeClip,
    FakeDevice,
    FakeLomBackend,
    FakeScene,
    FakeSong,
    FakeTrack,
)


def make_song(track_count=8, scene_count=16, return_count=2):
    tracks = [
        FakeTrack(name="Track %d" % (index + 1), clip_slots_count=scene_count)
        for index in range(track_count)
    ]
    returns = [
        FakeTrack(
            name="Return %s" % chr(ord("A") + index),
            has_midi_input=False,
            clip_slots_count=0,
        )
        for index in range(return_count)
    ]
    scenes = [
        FakeScene("Scene %d" % (index + 1))
        for index in range(scene_count)
    ]
    song = FakeSong(tracks=tracks, scenes=scenes, return_tracks=returns)
    song.select_track(tracks[0])
    return song, tracks, returns


class ShiftBackendSessionTests(unittest.TestCase):
    def test_regular_tracks_exclude_returns_and_master(self):
        song, tracks, _returns = make_song()
        backend = FakeLomBackend(song)

        window = backend.session_window_state(0, 0, 4, 4)

        self.assertEqual(window.track_count, 8)
        self.assertEqual(window.scene_count, 16)
        self.assertEqual(
            [track.name for track in window.tracks],
            ["Track 1", "Track 2", "Track 3", "Track 4"],
        )

    def test_window_state_clamps_offsets_and_reports_missing_lanes(self):
        song, tracks, _returns = make_song(track_count=6, scene_count=5)
        backend = FakeLomBackend(song)

        window = backend.session_window_state(99, 99, 4, 4)

        self.assertEqual(window.track_offset, 2)
        self.assertEqual(window.scene_offset, 1)
        self.assertEqual(
            [track.name for track in window.tracks],
            ["Track 3", "Track 4", "Track 5", "Track 6"],
        )
        self.assertEqual(len(window.rows), 4)
        self.assertEqual(window.rows[0][0].scene_index, 1)
        self.assertEqual(window.rows[3][0].scene_index, 4)
        self.assertIsNotNone(window.rows[3][0])

    def test_small_song_clamps_offsets_to_zero_and_missing_lanes(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=3)
        backend = FakeLomBackend(song)

        window = backend.session_window_state(5, 5, 4, 4)

        self.assertEqual(window.track_offset, 0)
        self.assertEqual(window.scene_offset, 0)
        self.assertIsNone(window.tracks[2])
        self.assertIsNone(window.rows[0][2])
        self.assertIsNone(window.rows[3][0])
        self.assertEqual(window.rows[0][0].has_slot, True)

    def test_window_snapshot_captures_clip_color_and_state_flags(self):
        song, tracks, _returns = make_song(track_count=4, scene_count=4)
        clip = FakeClip(4.0, name="Verse", color=0xFF0000, color_index=12)
        slot = tracks[0].clip_slots[1]
        slot._clip = clip
        slot.is_playing = True
        slot.is_recording = True
        slot.is_triggered = True
        slot.will_record_on_start = True
        backend = FakeLomBackend(song)

        window = backend.session_window_state(0, 0, 4, 4)
        state = window.rows[1][0]

        self.assertTrue(state.has_clip)
        self.assertTrue(state.is_midi)
        self.assertEqual(state.clip_name, "Verse")
        self.assertEqual(state.color_rgb, 0xFF0000)
        self.assertEqual(state.color_index, 12)
        self.assertTrue(state.is_playing)
        self.assertTrue(state.is_recording)
        self.assertTrue(state.is_triggered)
        self.assertTrue(state.will_record_on_start)

    def test_window_snapshot_reports_pending_stop_from_fired_slot_index(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=2)
        tracks[0].fired_slot_index = -2
        backend = FakeLomBackend(song)

        window = backend.session_window_state(0, 0, 4, 4)

        self.assertTrue(window.tracks[0].stop_pending)
        self.assertFalse(window.tracks[1].stop_pending)

    def test_audio_clip_is_reported_as_audio_not_midi(self):
        song, tracks, _returns = make_song(track_count=4, scene_count=4)
        tracks[1].clip_slots[0]._clip = FakeClip(
            4.0, name="Loop", is_audio_clip=True, color=0x00FF00
        )
        backend = FakeLomBackend(song)

        state = backend.session_window_state(0, 0, 4, 4).rows[0][1]

        self.assertTrue(state.is_audio)
        self.assertFalse(state.is_midi)
        self.assertEqual(state.clip_name, "Loop")

    def test_launch_session_clip_calls_fire_without_stopping(self):
        song, tracks, _returns = make_song(track_count=4, scene_count=4)
        slot = tracks[0].clip_slots[0]
        slot._clip = FakeClip(4.0, name="Clip")
        backend = FakeLomBackend(song)

        self.assertTrue(backend.launch_session_clip(0, 0))
        self.assertTrue(backend.launch_session_clip(0, 0))
        self.assertEqual(len(slot.fire_calls), 2)
        self.assertEqual(tracks[0].stop_all_calls, 0)

    def test_launch_empty_or_missing_slot_returns_false(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=2)
        backend = FakeLomBackend(song)

        self.assertFalse(backend.launch_session_clip(0, 0))
        self.assertFalse(backend.launch_session_clip(99, 0))
        self.assertFalse(backend.launch_session_clip(0, 99))
        self.assertFalse(backend.launch_session_clip(-1, 0))

    def test_focus_session_clip_highlights_launched_slot(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=3)
        slots = tracks[0].clip_slots
        slots[0]._clip = FakeClip(4.0, name="Stopped")
        slots[1]._clip = FakeClip(4.0, name="Playing")
        song.select_track(tracks[0], 0)
        backend = FakeLomBackend(song)

        self.assertTrue(backend.focus_session_clip(0, 1))
        self.assertIs(song.view.highlighted_clip_slot, slots[1])
        # Already focused is still a successful focus.
        self.assertTrue(backend.focus_session_clip(0, 1))
        self.assertIs(song.view.highlighted_clip_slot, slots[1])

        # Empty/missing slots are safe no-ops.
        self.assertFalse(backend.focus_session_clip(0, 2))
        self.assertFalse(backend.focus_session_clip(99, 1))
        self.assertFalse(backend.focus_session_clip(0, 99))
        self.assertIs(song.view.highlighted_clip_slot, slots[1])

    def test_create_session_clip_creates_one_bar_midi_clip_in_undo_group(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=3)
        slot = tracks[0].clip_slots[1]
        backend = FakeLomBackend(song)

        self.assertTrue(backend.create_session_clip(0, 1))
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertTrue(slot.clip.is_midi_clip)
        self.assertFalse(slot.is_playing)
        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [mutation[0] for mutation in song.undo_groups[0].mutations],
            ["create_clip"],
        )

        # Occupied, missing, and non-MIDI slots do not create clips.
        self.assertFalse(backend.create_session_clip(0, 1))
        self.assertFalse(backend.create_session_clip(0, 99))
        self.assertFalse(backend.create_session_clip(99, 0))
        tracks[1].has_midi_input = False
        self.assertFalse(backend.create_session_clip(1, 0))
        self.assertFalse(tracks[1].clip_slots[0].has_clip)

    def test_launch_scene_fires_scene_across_all_tracks(self):
        song, tracks, _returns = make_song(track_count=6, scene_count=4)
        clips = []
        for index, track in enumerate(tracks):
            clip = FakeClip(4.0, name="Scene 2 Clip %d" % index)
            track.clip_slots[1]._clip = clip
            clips.append(clip)
        backend = FakeLomBackend(song)

        self.assertTrue(backend.launch_scene(1))
        self.assertEqual(len(song.scenes[1].fire_calls), 1)
        for track in tracks:
            self.assertEqual(len(track.clip_slots[1].fire_calls), 1)
            self.assertEqual(len(track.clip_slots[0].fire_calls), 0)
        self.assertTrue(all(slot.is_playing for slot in (t.clip_slots[1] for t in tracks)))
        self.assertEqual(backend.scene_name(1), "Scene 2")

        # An empty scene still calls Live's native scene fire.
        self.assertTrue(backend.launch_scene(3))
        self.assertEqual(len(song.scenes[3].fire_calls), 1)

        self.assertFalse(backend.launch_scene(-1))
        self.assertFalse(backend.launch_scene(99))
        self.assertEqual(backend.scene_name(99), "")

    def test_launch_scene_failure_returns_false(self):
        song, tracks, _returns = make_song(track_count=1, scene_count=1)

        class BrokenScene:
            name = "Broken"

            def fire(self):
                raise RuntimeError("scene fire failed")

        song.scenes = [BrokenScene()]
        backend = FakeLomBackend(song)

        self.assertFalse(backend.launch_scene(0))

    def test_next_empty_clip_slot_scans_forward_and_wraps_once(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=4)
        track = tracks[0]
        track.clip_slots[2]._clip = FakeClip(4.0)
        track.clip_slots[3]._clip = FakeClip(4.0)
        backend = FakeLomBackend(song)

        self.assertEqual(backend.next_empty_clip_slot_index(0, 2), 0)

        track.clip_slots[0]._clip = FakeClip(4.0)
        self.assertEqual(backend.next_empty_clip_slot_index(0, 2), 1)

        track.clip_slots[1]._clip = FakeClip(4.0)
        self.assertIsNone(backend.next_empty_clip_slot_index(0, 2))

        # An empty source does not choose itself when all other slots exist.
        track.clip_slots[2]._clip = None
        self.assertIsNone(backend.next_empty_clip_slot_index(0, 2))
        self.assertIsNone(backend.next_empty_clip_slot_index(99, 0))
        self.assertIsNone(backend.next_empty_clip_slot_index(0, 99))

    def test_duplicate_session_clip_copies_in_one_undo_group(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=4)
        source = tracks[0].clip_slots[0]
        clip = FakeClip(
            4.0,
            name="Source",
            color=0xFF3636,
            color_index=4,
            root_note=2,
            scale_name="Minor",
        )
        clip.add_new_notes(
            {
                "notes": [
                    {
                        "pitch": 62,
                        "start_time": 0.0,
                        "duration": 0.5,
                        "velocity": 110,
                    }
                ]
            }
        )
        clip._loop_end = 8.0
        source._clip = clip
        tracks[0].clip_slots[1]._clip = FakeClip(4.0, name="Occupied")
        backend = FakeLomBackend(song)

        self.assertEqual(backend.next_empty_clip_slot_index(0, 0), 2)
        self.assertTrue(backend.duplicate_session_clip(0, 0, 2))
        target = tracks[0].clip_slots[2]
        self.assertTrue(target.has_clip)
        self.assertIsNot(target.clip, clip)
        self.assertEqual(target.clip.name, "Source")
        self.assertEqual(target.clip.color, 0xFF3636)
        self.assertEqual(target.clip.color_index, 4)
        self.assertEqual(target.clip.root_note, 2)
        self.assertEqual(target.clip.scale_name, "Minor")
        self.assertEqual(target.clip.loop_end, 8.0)
        self.assertEqual(
            [(note.pitch, note.start_time, note.duration, note.velocity)
             for note in target.clip.notes],
            [(62, 0.0, 0.5, 110)],
        )
        self.assertFalse(target.is_playing)
        self.assertTrue(source.has_clip)
        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(
            [mutation[0] for mutation in song.undo_groups[-1].mutations],
            ["duplicate_clip"],
        )

        # Occupied/missing/same targets and recording sources are refused.
        self.assertFalse(backend.duplicate_session_clip(0, 0, 1))
        self.assertFalse(backend.duplicate_session_clip(0, 0, 0))
        self.assertFalse(backend.duplicate_session_clip(0, 0, 99))
        self.assertFalse(backend.duplicate_session_clip(99, 0, 2))
        self.assertFalse(backend.duplicate_session_clip(0, 3, 2))
        source.is_recording = True
        self.assertFalse(backend.duplicate_session_clip(0, 0, 2))
        source.is_recording = False
        source.is_triggered = True
        source.will_record_on_start = True
        self.assertFalse(backend.duplicate_session_clip(0, 0, 2))

        # Undo restores the target slot to empty.
        song.undo()
        self.assertFalse(target.has_clip)

    def test_delete_session_clip_is_undoable_and_stops_playback(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=4)
        slot = tracks[0].clip_slots[0]
        slot._clip = FakeClip(4.0, name="Delete Me")
        slot.fire()
        self.assertTrue(slot.is_playing)
        backend = FakeLomBackend(song)

        self.assertTrue(backend.delete_session_clip(0, 0))
        self.assertFalse(slot.has_clip)
        self.assertFalse(slot.is_playing)
        self.assertFalse(slot.is_triggered)
        self.assertEqual(tracks[0].playing_slot_index, -1)
        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(
            [mutation[0] for mutation in song.undo_groups[-1].mutations],
            ["delete_clip"],
        )

        song.undo()
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.name, "Delete Me")

        # Empty, recording, queued-to-record, and missing slots are refused.
        self.assertFalse(backend.delete_session_clip(0, 1))
        self.assertFalse(backend.delete_session_clip(99, 0))
        self.assertFalse(backend.delete_session_clip(0, 99))
        slot.is_recording = True
        self.assertFalse(backend.delete_session_clip(0, 0))
        slot.is_recording = False
        slot.is_triggered = True
        slot.will_record_on_start = True
        self.assertFalse(backend.delete_session_clip(0, 0))
        self.assertTrue(slot.has_clip)

    def test_stop_track_clips_and_stop_all(self):
        song, tracks, _returns = make_song(track_count=4, scene_count=4)
        for track in tracks[:2]:
            slot = track.clip_slots[0]
            slot._clip = FakeClip(4.0)
            slot.fire()
        backend = FakeLomBackend(song)

        self.assertTrue(backend.stop_track_clips(0))
        self.assertEqual(tracks[0].stop_all_calls, 1)
        self.assertFalse(tracks[0].clip_slots[0].is_playing)
        self.assertTrue(tracks[1].clip_slots[0].is_playing)

        self.assertTrue(backend.stop_all_clips())
        self.assertFalse(tracks[1].clip_slots[0].is_playing)

        self.assertFalse(backend.stop_track_clips(99))

    def test_launch_failure_is_reported_as_false(self):
        song, tracks, _returns = make_song(track_count=1, scene_count=1)
        slot = tracks[0].clip_slots[0]
        slot._clip = FakeClip(4.0)

        class BrokenSlot:
            has_clip = True
            clip = None

            def fire(self):
                raise RuntimeError("fire failed")

        tracks[0].clip_slots = [BrokenSlot()]
        backend = FakeLomBackend(song)
        self.assertFalse(backend.launch_session_clip(0, 0))


class ShiftBackendTrackTests(unittest.TestCase):
    def test_track_active_clip_uses_indices_without_scanning_every_slot(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=4)
        track = tracks[0]
        track.playing_slot_index = -1
        track.fired_slot_index = -1

        class NoScanTrack:
            playing_slot_index = -1
            fired_slot_index = -1

            @property
            def clip_slots(self):
                raise AssertionError("should not scan clip slots")

        backend = FakeLomBackend(song)
        self.assertFalse(backend._track_has_active_clip(NoScanTrack()))
        NoScanTrack.playing_slot_index = 2
        self.assertTrue(backend._track_has_active_clip(NoScanTrack()))
        NoScanTrack.playing_slot_index = -1
        NoScanTrack.fired_slot_index = -2
        self.assertTrue(backend._track_has_active_clip(NoScanTrack()))

    def test_track_flags_and_select_track(self):
        song, tracks, _returns = make_song(track_count=4, scene_count=2)
        backend = FakeLomBackend(song)

        self.assertTrue(backend.set_track_armed(1, True))
        self.assertTrue(backend.set_track_solo(1, True))
        self.assertTrue(backend.set_track_mute(1, True))
        self.assertTrue(tracks[1].arm)
        self.assertTrue(tracks[1].solo)
        self.assertTrue(tracks[1].mute)

        self.assertTrue(backend.select_regular_track(2))
        self.assertIs(song.view.selected_track, tracks[2])
        self.assertFalse(backend.select_regular_track(99))

    def test_failed_track_write_returns_false(self):
        song, tracks, _returns = make_song(track_count=1, scene_count=1)

        class BrokenTrack(FakeTrack):
            def __init__(self):
                self.name = "Broken"
                self.has_midi_input = True
                self.has_audio_input = False
                self.devices = []
                self.clip_slots = []
                self.solo = False
                self.mute = False
                self.view = None

            @property
            def arm(self):
                return False

            @arm.setter
            def arm(self, value):
                raise RuntimeError("frozen")

        song.tracks.append(BrokenTrack())
        backend = FakeLomBackend(song)

        self.assertFalse(backend.set_track_armed(1, True))
        self.assertFalse(backend.set_track_armed(99, True))

    def test_send_slot_names_follow_return_tracks(self):
        song, tracks, _returns = make_song(return_count=2)
        backend = FakeLomBackend(song)
        self.assertEqual(backend.send_count(), 2)
        self.assertEqual(backend.send_slot_names(), ("Send A", "Send B"))

        song2, _tracks2, _returns2 = make_song(return_count=0)
        backend2 = FakeLomBackend(song2)
        self.assertEqual(backend2.send_count(), 0)
        self.assertEqual(backend2.send_slot_names(), ())

        song3, _tracks3, _returns3 = make_song(return_count=3)
        backend3 = FakeLomBackend(song3)
        self.assertEqual(backend3.send_slot_names(), ("Send A", "Send B", "Send C"))

    def test_track_mixer_normalized_read_write(self):
        song, tracks, _returns = make_song(track_count=4, scene_count=2)
        backend = FakeLomBackend(song)
        mixer = tracks[0].mixer_device

        self.assertAlmostEqual(backend.track_volume_normalized(0), 0.75)
        self.assertTrue(backend.set_track_volume_normalized(0, 0.25))
        self.assertAlmostEqual(mixer.volume.value, 0.25)
        self.assertAlmostEqual(backend.track_pan_normalized(0), 0.5)
        self.assertTrue(backend.set_track_pan_normalized(0, 1.0))
        self.assertAlmostEqual(mixer.panning.value, 1.0)
        self.assertAlmostEqual(backend.track_send_normalized(0, 0), 0.0)
        self.assertTrue(backend.set_track_send_normalized(0, 0, 0.5))
        self.assertAlmostEqual(mixer.sends[0].value, 0.5)

        self.assertIsNone(backend.track_volume_normalized(99))
        self.assertIsNone(backend.track_send_normalized(0, 9))
        self.assertFalse(backend.set_track_pan_normalized(99, 0.5))

    def test_mixer_write_failure_returns_false(self):
        song, tracks, _returns = make_song(track_count=1, scene_count=1)

        class FrozenParameter:
            min = 0.0
            max = 1.0
            value = 0.5

            def __setattr__(self, key, value):
                raise RuntimeError("frozen")

        class FrozenMixer:
            volume = FrozenParameter()
            panning = FrozenParameter()
            sends = []

        tracks[0].mixer_device = FrozenMixer()
        backend = FakeLomBackend(song)
        self.assertFalse(backend.set_track_volume_normalized(0, 0.5))
        self.assertFalse(backend.set_track_pan_normalized(0, 0.5))

    def test_selected_track_devices_walks_rack_chain(self):
        song, tracks, _returns = make_song(track_count=1, scene_count=1)
        inner = FakeDevice(name="Drift")
        rack = FakeDevice(name="Analog Rack")
        rack.chains = [type("Chain", (), {"devices": [inner]})()]
        effect = FakeDevice(name="EQ")
        tracks[0].devices = [rack, effect]
        backend = FakeLomBackend(song)

        devices = backend.selected_track_devices()

        self.assertEqual([device.name for device in devices], ["Analog Rack", "Drift", "EQ"])
        self.assertTrue(backend.select_selected_track_device(inner))
        self.assertIs(tracks[0].view.selected_device, inner)
        self.assertFalse(backend.select_selected_track_device(None))

    def test_select_device_failure_returns_false(self):
        song, tracks, _returns = make_song(track_count=1, scene_count=1)

        class RejectingTrackView:
            def __init__(self):
                self._selected = None

            @property
            def selected_device(self):
                return self._selected

            @selected_device.setter
            def selected_device(self, value):
                raise RuntimeError("cannot select")

        class NoSelectView:
            selected_track = tracks[0]

            def select_device(self, device, force=False):
                raise RuntimeError("cannot select")

        tracks[0].view = RejectingTrackView()
        song.view = NoSelectView()
        backend = FakeLomBackend(song)
        self.assertFalse(backend.select_selected_track_device(FakeDevice(name="D")))
        self.assertFalse(backend.select_selected_track_device(None))


class ShiftBackendViewTests(unittest.TestCase):
    def test_view_toggle_follows_highlighted_clip_and_led_states(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=2)
        view = song.application_view
        backend = FakeLomBackend(song)

        self.assertEqual(backend.detail_view_state(), "hidden")
        tracks[0].clip_slots[0]._clip = FakeClip(4.0)
        # Hidden detail with a highlighted slot holding a clip -> Clip View.
        self.assertEqual(backend.toggle_clip_device_view(), "clip")
        self.assertEqual(backend.detail_view_state(), "clip")
        self.assertEqual(backend.toggle_clip_device_view(), "device")
        self.assertEqual(backend.detail_view_state(), "device")
        self.assertEqual(backend.toggle_clip_device_view(), "clip")

    def test_hidden_view_without_clip_opens_device_view(self):
        song, tracks, _returns = make_song(track_count=2, scene_count=2)
        song.view.highlighted_clip_slot = tracks[0].clip_slots[1]
        backend = FakeLomBackend(song)

        self.assertEqual(backend.toggle_clip_device_view(), "device")
        self.assertIn("Detail", song.application_view.visible_views)
        self.assertIn("Detail/DeviceChain", song.application_view.visible_views)

    def test_view_toggle_failure_returns_none(self):
        song, _tracks, _returns = make_song(track_count=1, scene_count=1)

        class BrokenView:
            def is_view_visible(self, name):
                raise RuntimeError("gone")

        song.application_view = BrokenView()
        backend = FakeLomBackend(song)
        self.assertEqual(backend.detail_view_state(), "hidden")
        # detail_view_state maps failures to hidden; show_view missing -> None
        self.assertIsNone(backend.toggle_clip_device_view())


if __name__ == "__main__":
    unittest.main()
