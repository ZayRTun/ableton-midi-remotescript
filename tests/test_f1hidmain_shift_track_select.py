"""SHIFT-overlay S1-S4 track selection and active-clip focus tests."""

import unittest

from F1HidMain.backend import LomLiveBackend, TrackMode
from F1HidMain.controller import HidController
from F1HidMain.feedback import LedState, PadColour
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    PadPress,
    PadRelease,
)
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeDeviceParameter,
    FakeScene,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)


def make_hid_track(name, devices, clip_slots=3):
    track = FakeTrack(
        name=name, devices=devices, clip_slots_count=clip_slots
    )
    if devices:
        track.view.selected_device = devices[0]
    return track


def add_clip(track, scene_index, name, pitches):
    clip = FakeClip(4.0, name=name)
    clip.add_new_notes(
        {
            "notes": [
                {
                    "pitch": pitch,
                    "start_time": index * 0.25,
                    "duration": 0.25,
                    "velocity": 100,
                }
                for index, pitch in enumerate(pitches)
            ]
        }
    )
    track.clip_slots[scene_index]._clip = clip
    return track.clip_slots[scene_index], clip


def make_song():
    drum_rack = make_drum_rack((36, 38, 40))
    track1 = make_hid_track("Drums", [drum_rack])
    track2 = make_hid_track(
        "Synth",
        [FakeDevice(name="Drift", parameters=[])],
    )
    track3 = make_hid_track(
        "Bass",
        [FakeDevice(name="Bass", parameters=[])],
    )
    scenes = [FakeScene(name="Scene %d" % (index + 1)) for index in range(3)]
    song = FakeSong(tracks=[track1, track2, track3], scenes=scenes)
    song.select_track(track1, 0)
    return song, [track1, track2, track3]


class ShiftTrackSelectTestCase(unittest.TestCase):
    def make_controller(self, song, backend=None):
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.clock = FakeClock()
        self.logs = []
        self.backend = backend if backend is not None else LomLiveBackend(song)
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
        )
        return self.controller

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def select_layer(self, layer_index):
        self.press("SHIFT")
        self.controller.handle(PadPress(index=layer_index))
        self.controller.handle(PadRelease(index=layer_index))
        self.release("SHIFT")

    def enter_steps(self):
        self.select_layer(3)
        self.tap("BROWSE")
        self.assertEqual(self.controller.active_layer, "SEQUENCER")
        self.assertEqual(self.controller._handlers["SEQUENCER"].mode, "STEPS")

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None


class BackendPlayingClipSelectionTests(ShiftTrackSelectTestCase):
    def test_select_track_prefers_playing_midi_clip(self):
        song, tracks = make_song()
        scene0, _clip0 = add_clip(tracks[1], 0, "Stopped", (60,))
        scene2, clip2 = add_clip(tracks[1], 2, "Playing", (64, 67))
        tracks[1].clip_slots[2].fire()
        song.select_track(tracks[0], 1)
        backend = LomLiveBackend(song)

        self.assertTrue(backend.select_regular_track_with_playing_clip(1))
        self.assertIs(song.view.selected_track, tracks[1])
        self.assertIs(song.view.highlighted_clip_slot, scene2)
        self.assertIs(backend.selected_clip_slot(), scene2)
        self.assertIs(backend._selected_clip(), clip2)
        self.assertIsNot(backend.selected_clip_slot(), scene0)

    def test_select_track_falls_back_to_scene_slot_without_playing_clip(self):
        song, tracks = make_song()
        scene1, _clip1 = add_clip(tracks[1], 1, "Scene 2 clip", (60,))
        song.select_track(tracks[0], 1)
        backend = LomLiveBackend(song)

        self.assertTrue(backend.select_regular_track_with_playing_clip(1))
        self.assertIs(song.view.selected_track, tracks[1])
        self.assertIs(song.view.highlighted_clip_slot, scene1)
        self.assertIs(backend.selected_clip_slot(), scene1)

    def test_missing_track_and_name_lookup(self):
        song, tracks = make_song()
        backend = LomLiveBackend(song)
        self.assertFalse(backend.select_regular_track_with_playing_clip(99))
        self.assertEqual(backend.regular_track_name(0), "Drums")
        self.assertIsNone(backend.regular_track_name(99))

    def test_exclusive_arm_disarms_other_tracks(self):
        song, tracks = make_song()
        tracks[0].arm = True
        tracks[2].arm = True
        backend = LomLiveBackend(song)
        self.assertTrue(backend.set_exclusive_track_armed(1))
        self.assertFalse(tracks[0].arm)
        self.assertTrue(tracks[1].arm)
        self.assertFalse(tracks[2].arm)
        self.assertFalse(backend.set_exclusive_track_armed(99))


class ShiftTrackSelectControllerTests(ShiftTrackSelectTestCase):
    def test_shift_s_selects_track_with_playing_clip_and_keeps_steps_mode(self):
        song, tracks = make_song()
        track1_slot, _track1_clip = add_clip(
            tracks[0], 0, "Drum loop", (36, 38, 40)
        )
        _stopped_slot, _stopped_clip = add_clip(
            tracks[1], 0, "Stopped", (60,)
        )
        track2_slot, track2_clip = add_clip(
            tracks[1], 2, "Melodic loop", (64, 67, 71)
        )
        track2_slot.fire()
        self.make_controller(song)
        self.enter_steps()
        self.assertIs(song.view.selected_track, tracks[0])
        self.assertEqual(
            self.controller._handlers["SEQUENCER"]._model.track_mode,
            TrackMode.DRUM,
        )

        self.press("SHIFT")
        self.assertTrue(self.controller.shift_menu_open)
        self.press("S2")
        self.release("S2")
        self.assertEqual(song.view.selected_track, tracks[1])
        self.assertIs(song.view.highlighted_clip_slot, track2_slot)
        self.assertIs(self.backend.selected_clip_slot(), track2_slot)
        self.assertTrue(tracks[1].arm)
        self.assertEqual(self.last_status(), "F1: Selected track — Synth")
        self.assertEqual(self.controller.active_layer, "SEQUENCER")
        # The Sequencer model already reloaded while SHIFT is held.
        model = self.controller._handlers["SEQUENCER"]._model
        self.assertEqual(model.track_mode, TrackMode.MELODIC)
        self.assertEqual(
            [note.pitch for note in model.clip_notes], [64, 67, 71]
        )
        self.assertTrue(self.controller.shift_menu_open)

        self.release("SHIFT")
        self.assertFalse(self.controller.shift_menu_open)
        self.assertEqual(self.controller.active_layer, "SEQUENCER")
        self.assertEqual(
            self.controller._handlers["SEQUENCER"].mode, "STEPS"
        )
        self.assertIs(self.backend.selected_clip_slot(), track2_slot)

    def test_shift_s_reloads_steps_clip_and_does_not_stop_lane_clip(self):
        song, tracks = make_song()
        slot1, _clip1 = add_clip(tracks[0], 0, "Drum loop", (36, 38))
        slot1.fire()
        slot2, _clip2 = add_clip(tracks[2], 1, "Bass loop", (48, 50))
        slot2.fire()
        self.make_controller(song)
        # Session layer S1 normally stops lane 1, but SHIFT+S1 must select
        # the lane track instead.
        self.press("SHIFT")
        self.press("S1")
        self.release("S1")
        self.release("SHIFT")
        self.assertEqual(tracks[0].stop_all_calls, 0)
        self.assertIs(song.view.selected_track, tracks[0])
        self.assertEqual(self.last_status(), "F1: Selected track — Drums")

    def test_shift_s_uses_visible_lane_offset(self):
        song, tracks = make_song()
        for index in range(2):
            extra = FakeTrack(
                name="Extra %d" % (index + 1),
                devices=[FakeDevice(name="Extra", parameters=[])],
                clip_slots_count=3,
            )
            song.tracks.append(extra)
            song._attach_track(extra)
        self.make_controller(song)
        # Scroll the Session window to tracks 2-4, then switch to Steps and
        # use SHIFT+S1: lane 1 now names track 2.
        self.controller.handle(EncoderDelta(delta=1))
        self.assertEqual(
            self.controller._handlers["SESSION"].track_offset, 1
        )
        self.enter_steps()
        self.press("SHIFT")
        self.press("S1")
        self.release("S1")
        self.release("SHIFT")
        self.assertIs(song.view.selected_track, tracks[1])
        self.assertEqual(self.last_status(), "F1: Selected track — Synth")

    def test_shift_overlay_s_leds_follow_only_selected_track(self):
        song, tracks = make_song()
        slot1, _clip1 = add_clip(tracks[0], 0, "Drum loop", (36, 38))
        slot1.fire()
        slot2, _clip2 = add_clip(tracks[1], 0, "Synth loop", (60, 64))
        slot2.fire()
        self.make_controller(song)
        bright = (LedState.BRIGHT, LedState.BRIGHT)
        off = (LedState.OFF, LedState.OFF)
        # Normal Session layer has both active lanes lit.
        self.assertEqual(self.surface.bottom_leds[1], bright)
        self.assertEqual(self.surface.bottom_leds[2], bright)
        self.press("SHIFT")
        self.assertEqual(self.surface.bottom_leds[1], bright)
        for lane in (2, 3, 4):
            self.assertEqual(self.surface.bottom_leds[lane], off)
        self.press("S2")
        self.release("S2")
        self.assertEqual(self.surface.bottom_leds[1], off)
        self.assertEqual(self.surface.bottom_leds[2], bright)
        self.assertEqual(self.surface.bottom_leds[3], off)
        self.release("SHIFT")
        # Leaving SHIFT restores the active layer's normal bottom LEDs.
        self.assertEqual(self.surface.bottom_leds[1], bright)
        self.assertEqual(self.surface.bottom_leds[2], bright)

    def test_shift_s_disarms_previously_armed_tracks(self):
        song, tracks = make_song()
        tracks[0].arm = True
        tracks[2].arm = True
        self.make_controller(song)
        self.press("SHIFT")
        self.press("S2")
        self.release("S2")
        self.assertFalse(tracks[0].arm)
        self.assertTrue(tracks[1].arm)
        self.assertFalse(tracks[2].arm)
        self.release("SHIFT")

    def test_missing_lane_reports_status_without_changing_track(self):
        song, tracks = make_song()
        self.make_controller(song)
        self.press("SHIFT")
        self.press("S4")
        self.release("S4")
        self.assertEqual(self.last_status(), "F1: no track in this lane")
        self.assertIs(song.view.selected_track, tracks[0])
        self.release("SHIFT")

    def test_select_track_failure_reports_error(self):
        class FailingSelector(LomLiveBackend):
            def select_regular_track_with_playing_clip(self, track_index):
                return False

        song, _tracks = make_song()
        self.make_controller(song, backend=FailingSelector(song))
        self.press("SHIFT")
        self.press("S1")
        self.release("S1")
        self.assertEqual(
            self.last_status(), "F1HidMain: failed to select track"
        )
        self.release("SHIFT")

    def test_shift_track_select_arm_failure_reports_error(self):
        class FailingArmBackend(LomLiveBackend):
            def set_track_armed(self, track_index, armed):
                return False

        song, tracks = make_song()
        self.make_controller(song, backend=FailingArmBackend(song))
        self.press("SHIFT")
        self.press("S2")
        self.release("S2")
        self.assertIs(song.view.selected_track, tracks[1])
        self.assertFalse(tracks[1].arm)
        self.assertEqual(
            self.last_status(), "F1HidMain: failed to change track state"
        )
        self.release("SHIFT")


if __name__ == "__main__":
    unittest.main()


class ShiftOverlayPulseQuiescenceTests(ShiftTrackSelectTestCase):
    """SHIFT-overlay S-button presses must not queue layer pad pulses.

    Selecting a track while the overlay is open reloads the layer model
    through handler.refresh(); without a quiesce gate that re-queued the
    Steps playhead / Keys clip flashes for the newly selected playing
    clip, and the pulses ran over the overlay pads for their ~0.75 s
    lookahead before draining.
    """

    def _pad_pulses(self, colour):
        return [
            pulse
            for pulse in self.surface.flash_pulses
            if tuple(pulse[3:6]) == colour.rgb
        ]

    def _make_playing_song(self):
        song, tracks = make_song()
        slot1, clip1 = add_clip(
            tracks[0], 0, "Drum loop", (36, 38, 40)
        )
        slot2, _clip2 = add_clip(
            tracks[1], 2, "Melodic loop", (64, 67)
        )
        slot1.fire()
        slot2.fire()
        song.tempo = 120.0
        song.is_playing = True
        return song, tracks, slot1, clip1

    def test_shift_s_press_does_not_queue_steps_playhead_pulses(self):
        song, _tracks, slot1, _clip1 = self._make_playing_song()
        self.make_controller(song)
        self.enter_steps()
        self.controller.tick()
        # Sanity: the playhead pulses are queued while the clip plays.
        self.assertTrue(
            self._pad_pulses(PadColour.STEP_PLAYHEAD)
        )

        self.press("SHIFT")
        # Opening the overlay clears all pulses.
        self.assertFalse(
            self._pad_pulses(PadColour.STEP_PLAYHEAD)
        )
        self.press("S2")
        self.release("S2")
        # Regression: S-button track selection reloaded the model and
        # re-queued the playhead for the newly selected playing clip.
        self.assertFalse(
            self._pad_pulses(PadColour.STEP_PLAYHEAD)
        )
        # Overlay ticks must not refill it either.
        self.controller.tick()
        self.assertFalse(
            self._pad_pulses(PadColour.STEP_PLAYHEAD)
        )
        # Releasing SHIFT requeues the playhead for the new track.
        self.release("SHIFT")
        self.controller.tick()
        self.assertTrue(
            self._pad_pulses(PadColour.STEP_PLAYHEAD)
        )

    def test_shift_s_press_does_not_queue_keys_clip_flash_pulses(self):
        song, _tracks, slot1, _clip1 = self._make_playing_song()
        self.make_controller(song)
        self.select_layer(3)  # Sequencer layer, Keys mode
        self.controller.tick()
        # Sanity: the clip's note flashes are queued while it plays.
        self.assertTrue(
            self._pad_pulses(PadColour.CLIP_NOTE_FLASH)
        )

        self.press("SHIFT")
        self.assertFalse(
            self._pad_pulses(PadColour.CLIP_NOTE_FLASH)
        )
        self.press("S2")
        self.release("S2")
        # Regression: S-button track selection reloaded the model and
        # re-queued the clip flashes for the newly selected playing clip.
        self.assertFalse(
            self._pad_pulses(PadColour.CLIP_NOTE_FLASH)
        )
        self.controller.tick()
        self.assertFalse(
            self._pad_pulses(PadColour.CLIP_NOTE_FLASH)
        )
        self.release("SHIFT")
        self.controller.tick()
        self.assertTrue(
            self._pad_pulses(PadColour.CLIP_NOTE_FLASH)
        )
