"""Session layer Clip Grid tests for F1HidMain (ticket 22 scope).

Covers the 4x4 window display, launch/restart, empty MIDI slot 1-bar
clip creation, exact clip RGB colours with track and dim-white
fallbacks, stopped/playing/queued/recording state feedback with
deterministic beat-synced pulses, missing-cell safety, the native
session highlight hook and refresh/tick updates.
"""

import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import (
    ERROR_CODE_CLIP,
    HidController,
)
from F1HidMain.events import PadPress, PadRelease, Refresh
from F1HidMain.feedback import PadColour
from F1HidMain.palette import (
    DIM_WHITE_RGB,
    LIVE_COLOR_INDEX_RGB,
    dim_rgb,
)
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import FakeClip, FakeScene, FakeSong, FakeTrack

WINDOW_WIDTH = 4
WINDOW_HEIGHT = 4


class FailingLaunchBackend(LomLiveBackend):
    def launch_session_clip(self, track_index, scene_index):
        return False


class FailingCreateBackend(LomLiveBackend):
    def create_session_clip(self, track_index, scene_index, beats=4.0):
        return False


class SessionGridTestCase(unittest.TestCase):
    def make_song(self, track_specs=None, scene_count=4):
        tracks = []
        for name, slots, midi in track_specs or (
            ("Track %d" % (index + 1), 4, True) for index in range(4)
        ):
            track = FakeTrack(
                name=name, has_midi_input=midi, clip_slots_count=slots
            )
            tracks.append(track)
        scenes = [FakeScene(name="Scene %d" % (index + 1))
                  for index in range(scene_count)]
        song = FakeSong(tracks=tracks, scenes=scenes)
        song.select_track(tracks[0])
        return song

    def make_controller(self, song, backend=None, clock=None):
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.highlights = []
        self.clock = clock if clock is not None else FakeClock(0.0)
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=lambda message: None,
            clock=self.clock,
            session_highlight=self.record_highlight,
        )
        return self.controller

    def record_highlight(
        self, track_offset, scene_offset, width, height, include_returns
    ):
        self.highlights.append(
            (track_offset, scene_offset, width, height, include_returns)
        )

    def pad_press(self, index):
        self.controller.handle(PadPress(index=index))
        self.controller.handle(PadRelease(index=index))


class ClipGridWindowTests(SessionGridTestCase):
    def test_empty_slots_are_off(self):
        song = self.make_song()
        controller = self.make_controller(song)
        for index in range(16):
            self.assertEqual(self.surface.pad_colours[index], PadColour.OFF)

    def test_stopped_clip_shows_exact_colour_at_quarter_brightness(self):
        song = self.make_song()
        song.tracks[1].clip_slots[2]._clip = FakeClip(4.0, color=0xFF3636)
        self.make_controller(song)
        # Pad 9 = row 2 (scene 3), column 1 (track 2); stopped clips
        # show the exact colour at about a quarter brightness.
        self.assertEqual(self.surface.pad_rgb(9), dim_rgb((127, 27, 27)))

    def test_playing_clip_shows_full_exact_colour(self):
        song = self.make_song()
        clip = FakeClip(4.0, color=0x00FF00)
        song.tracks[0].clip_slots[0]._clip = clip
        song.tracks[0].clip_slots[0].is_playing = True
        song.tracks[0].playing_slot_index = 0
        self.make_controller(song)
        self.assertEqual(self.surface.pad_rgb(0), (0, 127, 0))

    def test_clip_color_index_resolves_through_live_palette(self):
        song = self.make_song()
        song.tracks[0].clip_slots[0]._clip = FakeClip(4.0, color_index=3)
        self.make_controller(song)
        rgb = LIVE_COLOR_INDEX_RGB[3]
        resolved = (
            ((rgb >> 16) & 0xFF) >> 1,
            ((rgb >> 8) & 0xFF) >> 1,
            (rgb & 0xFF) >> 1,
        )
        # Stopped state dims the exact resolved colour to ~25%.
        self.assertEqual(self.surface.pad_rgb(0), dim_rgb(resolved))

    def test_track_colour_fallback_then_dim_white(self):
        song = self.make_song()
        # No clip colour at all: fall back to the track colour (stopped
        # clips still render it at ~25% brightness).
        song.tracks[0].clip_slots[0]._clip = FakeClip(4.0)
        song.tracks[0].color = 0x804713
        self.make_controller(song)
        self.assertEqual(self.surface.pad_rgb(0), dim_rgb((64, 35, 9)))
        # Neither clip nor track colour: dim white as the clip colour.
        song.tracks[0].color = None
        song.tracks[0].color_index = None
        self.make_controller(song)
        self.assertEqual(
            self.surface.pad_rgb(0), dim_rgb(DIM_WHITE_RGB)
        )

    def test_missing_window_cells_render_off(self):
        song = self.make_song(track_specs=(("Only", 2, True),),
                              scene_count=1)
        self.make_controller(song)
        for index in range(16):
            if index in (0, 4, 8, 12):
                continue  # the single existing lane
            self.assertEqual(self.surface.pad_colours[index], PadColour.OFF)


class ClipGridActionTests(SessionGridTestCase):
    def test_pad_tap_launches_clip_and_focuses_slot(self):
        song = self.make_song()
        song.tracks[0].clip_slots[0]._clip = FakeClip(
            4.0, name="Verse", color=0xFF3636
        )
        self.make_controller(song)
        self.pad_press(0)
        slot = song.tracks[0].clip_slots[0]
        self.assertEqual(len(slot.fire_calls), 1)
        self.assertIs(song.view.highlighted_clip_slot, slot)
        self.assertIn(
            "F1: Launched Track 1 / Scene 1 — Verse",
            self.surface.statuses,
        )
        self.assertEqual(self.controller.display_value, 1)

    def test_active_clip_relaunches_with_relaunched_status(self):
        song = self.make_song()
        song.tracks[0].clip_slots[0]._clip = FakeClip(4.0, name="Loop")
        song.tracks[0].clip_slots[0].is_playing = True
        song.tracks[0].playing_slot_index = 0
        self.make_controller(song)
        self.pad_press(0)
        self.assertEqual(len(song.tracks[0].clip_slots[0].fire_calls), 1)
        self.assertIn(
            "F1: Relaunched Track 1 / Scene 1 — Loop",
            self.surface.statuses,
        )

    def test_pad_row_maps_to_scenes_and_column_to_tracks(self):
        song = self.make_song()
        song.tracks[2].clip_slots[3]._clip = FakeClip(4.0, name="X")
        self.make_controller(song)
        self.pad_press(3 * 4 + 2)  # row 3 (scene 4), column 2 (track 3)
        self.assertEqual(len(song.tracks[2].clip_slots[3].fire_calls), 1)

    def test_empty_midi_slot_creates_one_bar_clip(self):
        song = self.make_song()
        song.tracks[0].arm = True
        song.tracks[2].arm = True
        self.make_controller(song)
        self.pad_press(5)  # row 1 (scene 2), column 1 (track 2)
        slot = song.tracks[1].clip_slots[1]
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertIs(song.view.highlighted_clip_slot, slot)
        self.assertFalse(song.tracks[0].arm)
        self.assertTrue(song.tracks[1].arm)
        self.assertFalse(song.tracks[2].arm)
        self.assertIn(
            "F1: Created 1-bar clip — Track 2 / Scene 2",
            self.surface.statuses,
        )
        # The new clip renders as a stopped clip in its (fallback)
        # colour at the stopped ~25% brightness.
        self.assertEqual(
            self.surface.pad_rgb(5), dim_rgb(DIM_WHITE_RGB)
        )

    def test_empty_clip_create_arm_failure_reports_error(self):
        class FailingArmBackend(LomLiveBackend):
            def set_track_armed(self, track_index, armed):
                return False

        song = self.make_song()
        self.make_controller(song, backend=FailingArmBackend(song))
        self.pad_press(5)
        slot = song.tracks[1].clip_slots[1]
        self.assertTrue(slot.has_clip)
        self.assertFalse(song.tracks[1].arm)
        self.assertIn(
            "F1HidMain: failed to change track state",
            self.surface.statuses,
        )

    def test_create_failure_on_non_midi_track_latches_error_code(self):
        song = self.make_song(
            track_specs=(("Audio", 4, False),), scene_count=4
        )
        self.make_controller(song)
        self.clock.advance(2.1)
        self.controller.tick()
        self.pad_press(0)
        self.assertIn(
            "F1HidMain: failed to create a clip in the selected clip slot",
            self.surface.statuses,
        )
        self.assertEqual(self.controller.display_value, ERROR_CODE_CLIP)

    def test_create_failure_reports_error(self):
        song = self.make_song()
        self.make_controller(song, backend=FailingCreateBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        self.pad_press(0)
        self.assertEqual(self.controller.display_value, ERROR_CODE_CLIP)

    def test_launch_failure_latches_error_code(self):
        song = self.make_song()
        song.tracks[0].clip_slots[0]._clip = FakeClip(4.0)
        self.make_controller(song, backend=FailingLaunchBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        self.pad_press(0)
        self.assertIn(
            "F1HidMain: failed to launch clip", self.surface.statuses
        )
        self.assertEqual(self.controller.display_value, ERROR_CODE_CLIP)

    def test_missing_cell_tap_is_safe(self):
        song = self.make_song(track_specs=(("Only", 1, True),),
                              scene_count=1)
        self.make_controller(song)
        self.pad_press(4)  # no scene at row 1
        self.assertIn(
            "F1: no clip slot at this position", self.surface.statuses
        )
        self.assertEqual(self.controller.active_layer, "SESSION")

    def test_refresh_event_updates_grid_from_live(self):
        song = self.make_song()
        self.make_controller(song)
        self.assertEqual(self.surface.pad_colours[9], PadColour.OFF)
        song.tracks[1].clip_slots[2]._clip = FakeClip(4.0, color=0x0000FF)
        song.tracks[1].clip_slots[2].is_playing = True
        song.tracks[1].playing_slot_index = 2
        self.controller.handle(Refresh())
        self.assertEqual(self.surface.pad_rgb(2 * 4 + 1), (0, 0, 127))


class ClipStatePulseTests(SessionGridTestCase):
    def make_recording_slot(self):
        song = self.make_song()
        slot = song.tracks[0].clip_slots[0]
        slot._clip = FakeClip(4.0, color=0x00FF00)
        slot.is_recording = True
        return song, slot

    def test_recording_clip_pulses_red_beat_synced(self):
        song, slot = self.make_recording_slot()
        song.is_playing = True
        song.current_song_time = 0.0
        self.make_controller(song)
        # While the transport runs the helper red pulses own the blink:
        # the base pad is off and beat-aligned pulses are queued (half a
        # beat bright at 120 BPM, 250 ms).
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 0))
        red_pulses = [
            pulse
            for pulse in self.surface.flash_pulses
            if pulse[0] == 0 and tuple(pulse[3:6]) == (127, 0, 0)
        ]
        self.assertTrue(red_pulses)
        self.assertEqual(red_pulses[0][1], 0)
        self.assertEqual(red_pulses[0][2], 250)
        song.current_song_time = 0.75  # second half of the beat
        self.controller.tick()
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 0))
        self.assertTrue(
            any(
                pulse[0] == 0 and tuple(pulse[3:6]) == (127, 0, 0)
                for pulse in self.surface.flash_pulses
            )
        )

    def test_triggered_recording_clip_pulses_red(self):
        song = self.make_song()
        slot = song.tracks[0].clip_slots[0]
        slot._clip = FakeClip(4.0, color=0x00FF00)
        slot.is_triggered = True
        slot.will_record_on_start = True
        song.is_playing = True
        song.current_song_time = 0.25
        self.make_controller(song)
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 0))
        self.assertTrue(
            any(
                pulse[0] == 0 and tuple(pulse[3:6]) == (127, 0, 0)
                for pulse in self.surface.flash_pulses
            )
        )

    def test_queued_clip_pulses_in_own_colour(self):
        song = self.make_song()
        slot = song.tracks[0].clip_slots[0]
        slot._clip = FakeClip(4.0, color=0x0000FF)
        slot.is_triggered = True
        song.is_playing = True
        song.current_song_time = 0.25
        self.make_controller(song)
        # Queued clip pulses in its own colour; base frame stays off.
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 0))
        pulses = [
            pulse
            for pulse in self.surface.flash_pulses
            if pulse[0] == 0 and tuple(pulse[3:6]) == (0, 0, 127)
        ]
        self.assertTrue(pulses)
        # Beat 1 boundary is 0.75 beats away = 375 ms at 120 BPM.
        self.assertTrue(
            any(pulse[1] == 375 for pulse in pulses)
        )
        song.current_song_time = 0.6
        self.controller.tick()
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 0))
        self.assertTrue(
            any(
                pulse[0] == 0 and tuple(pulse[3:6]) == (0, 0, 127)
                for pulse in self.surface.flash_pulses
            )
        )

    def test_shift_round_trip_requeues_blink_pulses(self):
        from F1HidMain.events import ButtonPress, ButtonRelease

        song, slot = self.make_recording_slot()
        song.is_playing = True
        song.current_song_time = 0.25
        self.make_controller(song)
        self.controller.tick()
        self.assertTrue(
            any(
                pulse[0] == 0 and tuple(pulse[3:6]) == (127, 0, 0)
                for pulse in self.surface.flash_pulses
            )
        )
        # The SHIFT overlay clears helper pulses; closing it requeues.
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.assertEqual(self.surface.flash_pulses, [])
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.controller.tick()
        self.assertTrue(
            any(
                pulse[0] == 0 and tuple(pulse[3:6]) == (127, 0, 0)
                for pulse in self.surface.flash_pulses
            )
        )

    def test_shift_s_press_does_not_queue_blink_pulses(self):
        from F1HidMain.events import ButtonPress, ButtonRelease

        song, slot = self.make_recording_slot()
        song.is_playing = True
        song.current_song_time = 0.25
        self.make_controller(song)
        self.controller.tick()
        self.assertTrue(
            any(
                pulse[0] == 0 and tuple(pulse[3:6]) == (127, 0, 0)
                for pulse in self.surface.flash_pulses
            )
        )
        # SHIFT+S track selection refreshes the active Session handler;
        # the blink scheduler must stay quiesced while the overlay owns
        # the pads (it would otherwise re-queue blinks over the overlay).
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.assertEqual(self.surface.flash_pulses, [])
        self.controller.handle(ButtonPress(name="S1"))
        self.controller.handle(ButtonRelease(name="S1"))
        self.assertEqual(self.surface.flash_pulses, [])
        self.controller.tick()
        self.assertEqual(self.surface.flash_pulses, [])
        # Releasing SHIFT requeues the blink for the still-recording slot.
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.controller.tick()
        self.assertTrue(
            any(
                pulse[0] == 0 and tuple(pulse[3:6]) == (127, 0, 0)
                for pulse in self.surface.flash_pulses
            )
        )

    def test_stopped_transport_uses_quarter_second_fallback(self):
        song, slot = self.make_recording_slot()
        clock = FakeClock(0.0)
        self.make_controller(song, clock=clock)
        self.assertEqual(self.surface.pad_rgb(0), (127, 0, 0))
        clock.now = 0.25
        self.controller.tick()
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 0))
        clock.now = 0.5
        self.controller.tick()
        self.assertEqual(self.surface.pad_rgb(0), (127, 0, 0))

    def test_static_states_stay_static_between_ticks(self):
        song = self.make_song()
        song.tracks[0].clip_slots[0]._clip = FakeClip(4.0, color=0x00FF00)
        song.tracks[0].clip_slots[0].is_playing = True
        song.tracks[0].playing_slot_index = 0
        self.make_controller(song)
        before = self.surface.pad_rgb(0)
        self.controller.tick()
        self.controller.tick()
        self.assertEqual(self.surface.pad_rgb(0), before)


class SessionHighlightTests(SessionGridTestCase):
    def test_activation_sets_native_highlight(self):
        song = self.make_song()
        self.make_controller(song)
        self.assertEqual(self.highlights, [(0, 0, 4, 4, False)])

    def test_refresh_does_not_repeat_the_same_highlight(self):
        song = self.make_song()
        self.make_controller(song)
        self.controller.handle(Refresh())
        self.assertEqual(self.highlights, [(0, 0, 4, 4, False)])

    def test_layer_switch_hides_highlight_and_return_restores_it(self):
        song = self.make_song()
        self.make_controller(song)
        from F1HidMain.events import ButtonPress, ButtonRelease

        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=2))  # DEVICE
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(self.highlights[-1], (-1, -1, -1, -1, False))
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=0))  # back to SESSION
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(self.highlights[-1], (0, 0, 4, 4, False))

    def test_empty_song_does_not_call_highlight(self):
        song = FakeSong()
        self.make_controller(song)
        self.assertEqual(self.highlights, [])

    def test_release_all_hides_highlight(self):
        song = self.make_song()
        self.make_controller(song)
        self.controller.release_all()
        self.assertEqual(self.highlights[-1], (-1, -1, -1, -1, False))


class SessionWindowOffsetTests(SessionGridTestCase):
    def test_window_offsets_start_at_zero_and_clamp_through_backend(self):
        song = self.make_song(track_specs=(("A", 2, True),), scene_count=6)
        controller = self.make_controller(song)
        handler = controller._handlers["SESSION"]
        self.assertEqual(handler.track_offset, 0)
        self.assertEqual(handler.scene_offset, 0)
        # Offsets clamp to the backend window bounds when the song is
        # smaller than the viewport (navigation lands with ticket 23).
        song.tracks = song.tracks[:1]
        song.scenes = song.scenes[:2]
        controller.handle(Refresh())
        self.assertEqual(handler.scene_offset, 0)


if __name__ == "__main__":
    unittest.main()
