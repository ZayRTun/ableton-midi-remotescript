"""Mixer/Track layer tests for F1HidMain (ticket 24).

Covers the four lane pad columns (row order, colours, bright/dim state),
track control actions and statuses, missing-lane safety, track selection
without window recentering, lane volume faders with the 108/127 ceiling
and value-scaling takeover, lane pan knobs, S1-S4 lane clip stops with
active/pending-stop LED feedback, window navigation (encoder tracks,
BROWSE+encoder scenes, clamped offsets, no auto-follow), Stop All on
the encoder push, reserved BROWSE/SIZE taps, external Live state refresh
on Refresh/tick, error statuses and feedback rendering.
"""

import unittest

from F1HidMain import mixer_layer
from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import (
    ERROR_CODE_ACTION,
    ERROR_CODE_CLIP,
    ERROR_CODE_OTHER,
    HidController,
)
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
from F1HidMain.feedback import LedState
from F1HidMain.layers import ACTION_STOP_ALL_CLIPS, RESERVED
from F1HidMain.palette import (
    MIXER_ACTIVATOR_RGB,
    MIXER_ARM_RGB,
    MIXER_SELECT_RGB,
    MIXER_SOLO_RGB,
    dim_rgb,
)
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import FakeScene, FakeSong, FakeTrack


class FailingTrackFlagBackend(LomLiveBackend):
    def set_track_armed(self, track_index, armed):
        return False


class FailingSelectBackend(LomLiveBackend):
    def select_regular_track(self, track_index):
        return False


class FailingStopTrackBackend(LomLiveBackend):
    def stop_track_clips(self, track_index):
        return False


class FailingVolumeBackend(LomLiveBackend):
    def set_track_volume_normalized(self, track_index, normalized):
        return False


class FailingPanBackend(LomLiveBackend):
    def set_track_pan_normalized(self, track_index, normalized):
        return False


class FailingStopAllBackend(LomLiveBackend):
    def stop_all_clips(self):
        return False


class MixerTestCase(unittest.TestCase):
    def make_song(self, track_count=4, scene_count=4):
        tracks = [
            FakeTrack(
                name="Track %d" % (index + 1),
                clip_slots_count=scene_count,
            )
            for index in range(track_count)
        ]
        scenes = [
            FakeScene(name="Scene %d" % (index + 1))
            for index in range(scene_count)
        ]
        song = FakeSong(tracks=tracks, scenes=scenes)
        if tracks:
            song.select_track(tracks[0])
        return song

    def make_controller(self, song=None, backend=None, clock=None):
        self.song = song if song is not None else self.make_song()
        self.surface = FakeSurfaceOutput()
        self.clock = clock if clock is not None else FakeClock(0.0)
        self.backend = (
            backend if backend is not None else LomLiveBackend(self.song)
        )
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=lambda message: None,
            clock=self.clock,
        )
        # Startup layer is SESSION; latch MIXER through the SHIFT menu.
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=1))
        self.controller.handle(PadRelease(index=1))
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(self.controller.active_layer, "MIXER")
        return self.controller

    def mixer_handler(self):
        return self.controller._handlers["MIXER"]

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def pad_tap(self, index):
        self.controller.handle(PadPress(index=index))
        self.controller.handle(PadRelease(index=index))

    def statuses_after_activation(self):
        baseline = len(self.surface.statuses)
        return self.surface.statuses[baseline:]

    def expire_display_transient(self):
        """Advance past the 2 s transient so latched errors surface."""
        self.clock.now += 3.0
        self.controller.tick()


class MixerDeclarationTests(MixerTestCase):
    def test_lane_actions_are_declared_for_s_faders_and_knobs(self):
        declaration = mixer_layer.DECLARATION
        for lane in range(1, 5):
            self.assertEqual(
                declaration.binding("S%d" % lane), "lane.stop.%d" % lane
            )
            self.assertEqual(
                declaration.binding("F%d" % lane), "lane.volume.%d" % lane
            )
            self.assertEqual(
                declaration.binding("K%d" % lane), "lane.pan.%d" % lane
            )

    def test_encoder_is_bound_to_stop_all_and_window_scroll(self):
        declaration = mixer_layer.DECLARATION
        self.assertEqual(
            declaration.binding("ENCODER_PUSH"), ACTION_STOP_ALL_CLIPS
        )
        self.assertNotEqual(declaration.binding("ENCODER_TURN"), RESERVED)

    def test_browse_and_size_taps_stay_reserved(self):
        declaration = mixer_layer.DECLARATION
        self.assertEqual(declaration.binding("BROWSE"), RESERVED)
        self.assertEqual(declaration.binding("SIZE"), RESERVED)
        self.assertEqual(declaration.modifier_buttons, frozenset({"BROWSE"}))

    def test_every_pad_carries_a_unique_track_action(self):
        declaration = mixer_layer.DECLARATION
        actions = [
            declaration.binding("PAD%d" % index) for index in range(16)
        ]
        self.assertEqual(len(set(actions)), 16)
        for action in actions:
            self.assertTrue(action.startswith("mixer.track.tap."))


class MixerPadLayoutTests(MixerTestCase):
    """Row order bottom-to-top: Arm, Solo, Track Activator, Select Track."""

    def test_arm_row_is_bottom_and_shows_red_bright_or_dim(self):
        song = self.make_song()
        song.tracks[1].arm = True
        self.make_controller(song)
        # Bottom row pads 12-15: column 1 is lane 2 (armed, bright red).
        self.assertEqual(self.surface.pad_rgb(13), MIXER_ARM_RGB)
        self.assertEqual(self.surface.pad_rgb(12), dim_rgb(MIXER_ARM_RGB))

    def test_solo_row_is_second_and_shows_blue_bright_or_dim(self):
        song = self.make_song()
        song.tracks[2].solo = True
        self.make_controller(song)
        self.assertEqual(self.surface.pad_rgb(10), MIXER_SOLO_RGB)
        self.assertEqual(self.surface.pad_rgb(8), dim_rgb(MIXER_SOLO_RGB))

    def test_activator_row_is_third_and_shows_amber_active_or_dim(self):
        song = self.make_song()
        song.tracks[3].mute = True
        self.make_controller(song)
        # Row 1 pads 4-7: Track Activator off (lane 4) is dim amber;
        # Track Activator on (lane 1) is bright.
        self.assertEqual(self.surface.pad_rgb(7), dim_rgb(MIXER_ACTIVATOR_RGB))
        self.assertEqual(self.surface.pad_rgb(4), MIXER_ACTIVATOR_RGB)

    def test_select_row_is_top_and_shows_white_selected_or_dim(self):
        song = self.make_song()
        self.make_controller(song)
        # Row 0 pads 0-3: lane 1 is selected (bright white), others dim.
        self.assertEqual(self.surface.pad_rgb(0), MIXER_SELECT_RGB)
        self.assertEqual(self.surface.pad_rgb(1), dim_rgb(MIXER_SELECT_RGB))

    def test_missing_lane_columns_render_off(self):
        song = self.make_song(track_count=1)
        self.make_controller(song)
        for index in range(16):
            if index % 4 == 0:
                continue  # the single existing lane
            self.assertEqual(self.surface.pad_rgb(index), (0, 0, 0))

    def test_empty_song_renders_all_pads_off(self):
        song = FakeSong()
        self.make_controller(song)
        for index in range(16):
            self.assertEqual(self.surface.pad_rgb(index), (0, 0, 0))


class TrackControlActionTests(MixerTestCase):
    def test_arm_pad_press_toggles_arm_immediately_on_press(self):
        song = self.make_song()
        self.make_controller(song)
        self.controller.handle(PadPress(index=13))  # bottom row, lane 2
        self.assertTrue(song.tracks[1].arm)
        self.assertIn("F1: Track 2 Arm ON", self.surface.statuses)
        self.assertEqual(self.controller.display_value, 2)
        self.assertEqual(self.surface.pad_rgb(13), MIXER_ARM_RGB)

    def test_arm_press_again_reports_off(self):
        song = self.make_song()
        song.tracks[1].arm = True
        self.make_controller(song)
        self.pad_tap(13)
        self.assertFalse(song.tracks[1].arm)
        self.assertIn("F1: Track 2 Arm OFF", self.surface.statuses)

    def test_solo_pad_press_toggles_solo(self):
        song = self.make_song()
        self.make_controller(song)
        self.pad_tap(9)  # row 2, lane 2
        self.assertTrue(song.tracks[1].solo)
        self.assertIn("F1: Track 2 Solo ON", self.surface.statuses)
        self.assertEqual(self.surface.pad_rgb(9), MIXER_SOLO_RGB)

    def test_track_activator_pad_press_toggles_track_activator(self):
        song = self.make_song()
        self.make_controller(song)
        self.pad_tap(5)  # row 1, lane 2
        self.assertTrue(song.tracks[1].mute)
        self.assertIn("F1: Track 2 Track Activator OFF",
                      self.surface.statuses)
        self.assertEqual(self.surface.pad_rgb(5), dim_rgb(MIXER_ACTIVATOR_RGB))
        self.pad_tap(5)
        self.assertFalse(song.tracks[1].mute)
        self.assertIn("F1: Track 2 Track Activator ON",
                      self.surface.statuses)

    def test_select_pad_selects_track_without_recentering(self):
        song = self.make_song()
        controller = self.make_controller(song)
        self.pad_tap(2)  # top row, lane 3
        self.assertIs(song.view.selected_track, song.tracks[2])
        self.assertIn("F1: Selected track — Track 3", self.surface.statuses)
        self.assertEqual(self.controller.display_value, 3)
        # The selection pad follows, the window does not recenter.
        self.assertEqual(self.surface.pad_rgb(2), MIXER_SELECT_RGB)
        self.assertEqual(self.mixer_handler().track_offset, 0)

    def test_missing_lane_track_control_is_inert_with_status(self):
        song = self.make_song(track_count=1)
        self.make_controller(song)
        self.pad_tap(13)  # lane 2 does not exist
        self.assertIn("F1: no track in this lane", self.surface.statuses)
        self.assertEqual(song.tracks[0].arm, False)

    def test_track_control_failure_reports_error(self):
        song = self.make_song()
        self.make_controller(song, backend=FailingTrackFlagBackend(song))
        self.pad_tap(13)
        self.assertIn(
            "F1HidMain: failed to change track state",
            self.surface.statuses,
        )
        self.expire_display_transient()
        self.assertEqual(self.controller.display_value, ERROR_CODE_OTHER)

    def test_select_failure_reports_error(self):
        song = self.make_song()
        self.make_controller(song, backend=FailingSelectBackend(song))
        self.pad_tap(2)
        self.assertIn(
            "F1HidMain: failed to select track", self.surface.statuses
        )
        self.expire_display_transient()
        self.assertEqual(self.controller.display_value, ERROR_CODE_OTHER)

    def test_track_controls_follow_the_scrolled_window(self):
        song = self.make_song(track_count=6)
        controller = self.make_controller(song)
        controller.handle(EncoderDelta(delta=1))
        self.pad_tap(12)  # bottom row, lane 1 now maps track 2
        self.assertTrue(song.tracks[1].arm)
        self.assertIn("F1: Track 2 Arm ON", self.surface.statuses)


class MixerVolumeTests(MixerTestCase):
    def test_far_fader_move_does_not_jump_volume(self):
        song = self.make_song()
        self.make_controller(song)
        self.controller.handle(FaderValue(index=0, value=16383))
        self.assertAlmostEqual(song.tracks[0].mixer_device.volume.value, 0.75)

    def test_fader_scales_to_the_108_ceiling(self):
        song = self.make_song()
        self.make_controller(song)
        # Seed the physical position near the parameter (engages), then
        # drive to the top: the written volume caps at 108/127.
        self.controller.handle(FaderValue(index=0, value=9600))
        self.controller.handle(FaderValue(index=0, value=16383))
        self.assertAlmostEqual(
            song.tracks[0].mixer_device.volume.value,
            mixer_layer.TRACK_VOLUME_FADER_MAX_CC / 127.0,
            places=6,
        )
        self.assertEqual(self.controller.display_value, 108)
        self.assertIn("F1: Track 1 Volume — 108", self.surface.statuses)

    def test_fader_scaling_converges_without_jump(self):
        song = self.make_song()
        self.make_controller(song)
        self.controller.handle(FaderValue(index=0, value=9600))
        self.controller.handle(FaderValue(index=0, value=8192))
        # Scaled movement writes a proportionate value between the
        # current 0.75 and the rail, not the raw 0.5 position.
        written = song.tracks[0].mixer_device.volume.value
        self.assertLess(written, 0.75)
        self.assertGreater(written, 0.4)
        code = min(
            mixer_layer.TRACK_VOLUME_FADER_MAX_CC,
            int(round(written * 127)),
        )
        self.assertIn(
            "F1: Track 1 Volume — %d" % code, self.surface.statuses
        )

    def test_volume_write_failure_reports_error(self):
        song = self.make_song()
        self.make_controller(song, backend=FailingVolumeBackend(song))
        self.controller.handle(FaderValue(index=0, value=9600))
        self.controller.handle(FaderValue(index=0, value=16383))
        self.assertIn(
            "F1HidMain: failed to set mixer control", self.surface.statuses
        )
        self.expire_display_transient()
        self.assertEqual(self.controller.display_value, ERROR_CODE_OTHER)

    def test_missing_lane_fader_is_inert(self):
        song = self.make_song(track_count=0)
        self.make_controller(song)
        self.controller.handle(FaderValue(index=0, value=16383))
        self.assertEqual(self.statuses_after_activation(), [])

    def test_faders_follow_lanes(self):
        song = self.make_song()
        self.make_controller(song)
        for lane in (1, 2, 3):
            self.controller.handle(FaderValue(index=lane, value=9600))
        self.controller.handle(FaderValue(index=2, value=16383))
        self.assertAlmostEqual(
            song.tracks[2].mixer_device.volume.value,
            mixer_layer.TRACK_VOLUME_FADER_MAX_CC / 127.0,
            places=6,
        )
        # Untouched lanes keep their default volume.
        self.assertAlmostEqual(song.tracks[1].mixer_device.volume.value, 0.75)


class MixerPanTests(MixerTestCase):
    def test_far_knob_move_does_not_jump_pan(self):
        song = self.make_song()
        self.make_controller(song)
        self.controller.handle(KnobValue(index=0, value=16383))
        self.assertAlmostEqual(song.tracks[0].mixer_device.panning.value, 0.0)

    def test_knob_sets_pan_uncapped(self):
        song = self.make_song()
        self.make_controller(song)
        # Pan starts centered (normalized 0.5): seed at the middle then
        # turn to the top rail.
        self.controller.handle(KnobValue(index=0, value=8192))
        self.controller.handle(KnobValue(index=0, value=16383))
        self.assertAlmostEqual(song.tracks[0].mixer_device.panning.value, 1.0)
        self.assertEqual(self.controller.display_value, 127)
        self.assertIn("F1: Track 1 Pan — 127", self.surface.statuses)

    def test_knob_pan_displays_scaled_code(self):
        song = self.make_song()
        self.make_controller(song)
        self.controller.handle(KnobValue(index=0, value=8192))
        self.controller.handle(KnobValue(index=0, value=12288))  # cc 96
        written = song.tracks[0].mixer_device.panning.value
        self.assertAlmostEqual(written, -1.0 + 2.0 * (96 / 127.0), places=6)
        self.assertIn("F1: Track 1 Pan — 96", self.surface.statuses)
        self.assertEqual(self.controller.display_value, 96)

    def test_pan_write_failure_reports_error(self):
        song = self.make_song()
        self.make_controller(song, backend=FailingPanBackend(song))
        self.controller.handle(KnobValue(index=0, value=8192))
        self.controller.handle(KnobValue(index=0, value=16383))
        self.assertIn(
            "F1HidMain: failed to set track pan", self.surface.statuses
        )
        self.expire_display_transient()
        self.assertEqual(self.controller.display_value, ERROR_CODE_OTHER)

    def test_knobs_follow_lanes(self):
        song = self.make_song()
        self.make_controller(song)
        self.controller.handle(KnobValue(index=3, value=8192))
        self.controller.handle(KnobValue(index=3, value=16383))
        self.assertAlmostEqual(song.tracks[3].mixer_device.panning.value, 1.0)
        self.assertAlmostEqual(song.tracks[0].mixer_device.panning.value, 0.0)


class LaneStopTests(MixerTestCase):
    def test_s_press_stops_lane_clips(self):
        song = self.make_song()
        self.make_controller(song)
        song.tracks[0].playing_slot_index = 0
        song.tracks[0].clip_slots[0].is_playing = True
        self.press("S1")
        self.assertEqual(song.tracks[0].stop_all_calls, 1)
        self.assertIn("F1: Stopped clips — Track 1", self.surface.statuses)

    def test_s_press_with_no_active_clip_is_safe(self):
        song = self.make_song()
        self.make_controller(song)
        self.press("S2")
        self.assertEqual(song.tracks[1].stop_all_calls, 0)
        self.assertIn("F1: Track 2 — no clip playing", self.surface.statuses)

    def test_s_press_on_missing_lane_is_safe(self):
        song = self.make_song(track_count=0)
        self.make_controller(song)
        self.press("S3")
        self.assertIn("F1: no track in this lane", self.surface.statuses)

    def test_lane_stop_failure_reports_error(self):
        song = self.make_song()
        song.tracks[0].playing_slot_index = 0
        self.make_controller(song, backend=FailingStopTrackBackend(song))
        self.press("S1")
        self.assertIn(
            "F1HidMain: failed to stop track clip", self.surface.statuses
        )
        self.expire_display_transient()
        self.assertEqual(self.controller.display_value, ERROR_CODE_CLIP)

    def test_s_led_bright_while_lane_clip_is_active(self):
        song = self.make_song()
        self.make_controller(song)
        song.tracks[1].playing_slot_index = 0
        self.controller.handle(Refresh())
        self.assertEqual(
            self.surface.bottom_leds[2], (LedState.BRIGHT, LedState.BRIGHT)
        )
        self.assertEqual(
            self.surface.bottom_leds[1], (LedState.OFF, LedState.OFF)
        )

    def test_s_led_blinks_while_stop_is_pending(self):
        song = self.make_song()
        song.tracks[0].fired_slot_index = -2
        song.is_playing = True
        song.current_song_time = 0.0
        self.make_controller(song)
        # Helper LED pulses own the beat blink while transport runs.
        self.assertEqual(
            self.surface.bottom_leds[1], (LedState.OFF, LedState.OFF)
        )
        self.assertTrue(
            any(
                pulse[0] == 1 and pulse[3] == 127
                for pulse in self.surface.led_pulses
            )
        )
        song.current_song_time = 0.75
        self.controller.tick()
        self.assertEqual(
            self.surface.bottom_leds[1], (LedState.OFF, LedState.OFF)
        )
        self.assertTrue(
            any(
                pulse[0] == 1 and pulse[3] == 127
                for pulse in self.surface.led_pulses
            )
        )

    def test_s_led_blink_uses_clock_fallback_when_stopped(self):
        clock = FakeClock(0.0)
        song = self.make_song()
        song.tracks[0].fired_slot_index = -2
        self.make_controller(song, clock=clock)
        self.assertEqual(
            self.surface.bottom_leds[1], (LedState.BRIGHT, LedState.BRIGHT)
        )
        clock.now = 0.25
        self.controller.tick()
        self.assertEqual(
            self.surface.bottom_leds[1], (LedState.OFF, LedState.OFF)
        )


class MixerNavigationTests(MixerTestCase):
    def test_encoder_turn_scrolls_tracks_and_reports_window(self):
        song = self.make_song(track_count=6)
        controller = self.make_controller(song)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.mixer_handler().track_offset, 1)
        self.assertEqual(self.controller.display_value, 2)
        self.assertIn(
            "F1: Session window — tracks 2-5 of 6, scenes 1-4 of 4",
            self.surface.statuses,
        )
        # Lane columns now show tracks 2-5: lane 1 arm pad maps track 2.
        self.assertEqual(self.surface.pad_rgb(12), dim_rgb(MIXER_ARM_RGB))
        song.tracks[1].arm = True
        controller.handle(Refresh())
        self.assertEqual(self.surface.pad_rgb(12), MIXER_ARM_RGB)

    def test_track_offset_clamps_at_both_ends(self):
        song = self.make_song(track_count=6)
        controller = self.make_controller(song)
        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=100))
        self.assertEqual(self.mixer_handler().track_offset, 2)
        self.assertIn(
            "F1: Session window — tracks 3-6 of 6, scenes 1-4 of 4",
            self.surface.statuses,
        )
        controller.handle(EncoderDelta(delta=-100))
        controller.handle(EncoderDelta(delta=-100))
        controller.handle(EncoderDelta(delta=-100))
        self.assertEqual(self.mixer_handler().track_offset, 0)
        self.assertIn(
            "F1: Session window — tracks 1-4 of 6, scenes 1-4 of 4",
            self.surface.statuses,
        )

    def test_browse_plus_encoder_scrolls_scenes(self):
        song = self.make_song(track_count=4, scene_count=6)
        controller = self.make_controller(song)
        self.press("BROWSE")
        controller.handle(EncoderDelta(delta=1))
        self.release("BROWSE")
        self.assertEqual(self.mixer_handler().scene_offset, 1)
        self.assertEqual(self.controller.display_value, 2)
        self.assertIn(
            "F1: Session window — tracks 1-4 of 4, scenes 2-5 of 6",
            self.surface.statuses,
        )

    def test_browse_plus_encoder_scrolls_multiple_steps_while_held(self):
        song = self.make_song(track_count=4, scene_count=8)
        controller = self.make_controller(song)
        self.press("BROWSE")
        for expected in range(1, 5):
            controller.handle(EncoderDelta(delta=1))
            self.assertEqual(self.mixer_handler().scene_offset, expected)
        self.assertEqual(self.mixer_handler().track_offset, 0)
        statuses_before_release = list(self.surface.statuses)
        self.release("BROWSE")
        # The consumed BROWSE never fires a stray reserved tap on release.
        self.assertEqual(self.surface.statuses, statuses_before_release)
        self.assertEqual(controller.active_layer, "MIXER")
        self.assertIsNone(controller.active_modifier)
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.assertEqual(controller.held_buttons, frozenset())

    def test_encoder_scrolls_tracks_again_after_browse_release(self):
        song = self.make_song(track_count=6, scene_count=6)
        controller = self.make_controller(song)
        self.press("BROWSE")
        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=1))
        self.release("BROWSE")
        self.assertEqual(self.mixer_handler().scene_offset, 2)
        self.assertEqual(self.mixer_handler().track_offset, 0)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.mixer_handler().scene_offset, 2)
        self.assertEqual(self.mixer_handler().track_offset, 1)

    def test_scene_offset_clamps(self):
        song = self.make_song(track_count=4, scene_count=5)
        controller = self.make_controller(song)
        self.press("BROWSE")
        controller.handle(EncoderDelta(delta=100))
        self.release("BROWSE")
        self.assertEqual(self.mixer_handler().scene_offset, 1)
        self.assertIn("F1: Session window — tracks 1-4 of 4, scenes 2-5 of 5",
                      self.surface.statuses)

    def test_window_does_not_follow_live_selection(self):
        song = self.make_song(track_count=6)
        controller = self.make_controller(song)
        song.select_track(song.tracks[5])
        controller.handle(Refresh())
        self.assertEqual(self.mixer_handler().track_offset, 0)

    def test_encoder_push_stops_all_clips(self):
        song = self.make_song()
        song.tracks[0].playing_slot_index = 0
        song.tracks[0].clip_slots[0].is_playing = True
        self.make_controller(song)
        self.press("ENCODER_PUSH")
        self.assertEqual(song.tracks[0].stop_all_calls, 1)
        self.assertIn("F1: Stopped all clips", self.surface.statuses)

    def test_stop_all_failure_reports_error(self):
        song = self.make_song()
        self.make_controller(song, backend=FailingStopAllBackend(song))
        self.press("ENCODER_PUSH")
        self.assertIn(
            "F1HidMain: failed to stop all clips", self.surface.statuses
        )
        self.expire_display_transient()
        self.assertEqual(self.controller.display_value, ERROR_CODE_ACTION)


class MixerReservedControlsTests(MixerTestCase):
    def test_browse_tap_is_reserved(self):
        song = self.make_song()
        self.make_controller(song)
        statuses = self.statuses_after_activation()
        self.tap("BROWSE")
        self.assertEqual(self.statuses_after_activation(), [])
        self.assertTrue(self.surface.is_off("BROWSE"))

    def test_size_tap_is_reserved(self):
        song = self.make_song()
        self.make_controller(song)
        self.tap("SIZE")
        self.assertEqual(self.statuses_after_activation(), [])
        self.assertTrue(self.surface.is_off("SIZE"))

    def test_browse_plus_pad_is_inert_and_consumes_the_modifier(self):
        song = self.make_song()
        controller = self.make_controller(song)
        self.press("BROWSE")
        self.pad_tap(13)
        self.release("BROWSE")
        self.assertFalse(song.tracks[1].arm)
        self.assertEqual(self.statuses_after_activation(), [])
        self.assertIsNone(controller.active_modifier)

    def test_browse_plus_pad_stays_inert_while_held(self):
        song = self.make_song()
        controller = self.make_controller(song)
        self.press("BROWSE")
        self.pad_tap(13)
        self.pad_tap(13)
        self.release("BROWSE")
        self.assertFalse(song.tracks[1].arm)
        self.assertEqual(self.statuses_after_activation(), [])
        self.assertIsNone(controller.active_modifier)

    def test_browse_plus_s_button_is_inert(self):
        song = self.make_song()
        controller = self.make_controller(song)
        song.tracks[0].playing_slot_index = 0
        self.press("BROWSE")
        self.press("S1")
        self.release("BROWSE")
        self.assertEqual(song.tracks[0].stop_all_calls, 0)
        self.assertIsNone(controller.active_modifier)

    def test_browse_plus_s_button_stays_inert_while_held(self):
        song = self.make_song()
        controller = self.make_controller(song)
        song.tracks[0].playing_slot_index = 0
        self.press("BROWSE")
        self.press("S1")
        self.release("S1")
        self.press("S1")
        self.release("S1")
        self.release("BROWSE")
        self.assertEqual(song.tracks[0].stop_all_calls, 0)
        self.assertIsNone(controller.active_modifier)


class MixerSharedJobsTests(MixerTestCase):
    def test_sync_toggles_transport(self):
        song = self.make_song()
        self.make_controller(song)
        self.press("SYNC")
        self.assertTrue(song.is_playing)
        self.assertTrue(self.surface.is_bright("SYNC"))

    def test_type_toggles_detail_view(self):
        song = self.make_song()
        self.make_controller(song)
        self.tap("TYPE")
        self.assertIn(
            self.surface.statuses[-1],
            ("F1: Detail view — Clip View", "F1: Detail view — Device View"),
        )

    def test_reverse_undoes(self):
        song = self.make_song()
        self.make_controller(song)
        self.tap("REVERSE")
        self.assertEqual(song.undo_calls, 1)
        self.assertIn("F1: Undo", self.surface.statuses)


class MixerExternalStateTests(MixerTestCase):
    def test_refresh_updates_pads_from_live_track_state(self):
        song = self.make_song()
        self.make_controller(song)
        song.tracks[1].arm = True
        song.tracks[1].solo = True
        song.tracks[2].mute = True
        song.select_track(song.tracks[3])
        self.controller.handle(Refresh())
        self.assertEqual(self.surface.pad_rgb(13), MIXER_ARM_RGB)
        self.assertEqual(self.surface.pad_rgb(9), MIXER_SOLO_RGB)
        self.assertEqual(
            self.surface.pad_rgb(6), dim_rgb(MIXER_ACTIVATOR_RGB)
        )
        self.assertEqual(self.surface.pad_rgb(3), MIXER_SELECT_RGB)

    def test_tick_updates_pads_from_live_track_state(self):
        song = self.make_song()
        self.make_controller(song)
        song.tracks[0].arm = True
        self.controller.tick()
        self.assertEqual(self.surface.pad_rgb(12), MIXER_ARM_RGB)

    def test_static_states_stay_static_between_ticks(self):
        song = self.make_song()
        self.make_controller(song)
        song.tracks[1].solo = True
        self.controller.handle(Refresh())
        before = self.surface.pad_rgb(9)
        self.controller.tick()
        self.controller.tick()
        self.assertEqual(self.surface.pad_rgb(9), before)


class MixerExternalLaneScalingTests(MixerTestCase):
    def test_external_track_reorder_resets_fader_scaling_on_touch(self):
        song = self.make_song()
        controller = self.make_controller(song)
        old_lane = song.tracks[0].mixer_device
        old_lane.volume.value = 0.75
        controller.handle(FaderValue(index=0, value=9600))
        controller.handle(FaderValue(index=0, value=16383))
        self.assertAlmostEqual(
            old_lane.volume.value,
            mixer_layer.TRACK_VOLUME_FADER_MAX_CC / 127.0,
            places=6,
        )
        # Reorder tracks externally so lane 1 is now a track with a
        # different volume; touching the fader must seed, not jump it.
        song.tracks[0], song.tracks[1] = song.tracks[1], song.tracks[0]
        new_lane = song.tracks[0].mixer_device
        new_lane.volume.value = 0.25
        controller.handle(FaderValue(index=0, value=16383))
        self.assertAlmostEqual(new_lane.volume.value, 0.25)

    def test_external_track_replacement_resets_knob_scaling_on_touch(self):
        song = self.make_song()
        controller = self.make_controller(song)
        old_lane = song.tracks[0].mixer_device
        old_lane.panning.value = 0.0
        controller.handle(KnobValue(index=0, value=8192))
        controller.handle(KnobValue(index=0, value=16383))
        self.assertAlmostEqual(old_lane.panning.value, 1.0)
        # Replace the lane track externally; the new track's pan starts
        # at the bottom rail and must not jump on the next knob touch.
        replacement = FakeTrack(name="Replacement", clip_slots_count=4)
        replacement.mixer_device.panning.value = -1.0
        song.tracks[0] = replacement
        controller.handle(KnobValue(index=0, value=16383))
        self.assertAlmostEqual(replacement.mixer_device.panning.value, -1.0)

    def test_external_track_shrink_clamp_resets_scaling_after_refresh(self):
        song = self.make_song(track_count=6)
        controller = self.make_controller(song)
        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.mixer_handler().track_offset, 2)
        lane = song.tracks[2].mixer_device
        lane.volume.value = 0.75
        controller.handle(FaderValue(index=0, value=9600))
        controller.handle(FaderValue(index=0, value=16383))
        self.assertAlmostEqual(
            lane.volume.value,
            mixer_layer.TRACK_VOLUME_FADER_MAX_CC / 127.0,
            places=6,
        )
        # Shrinking the external track list clamps the window offset back
        # to lane 1 (track 1); the next fader touch must reseed.
        song.tracks = song.tracks[:2]
        controller.handle(Refresh())
        self.assertEqual(self.mixer_handler().track_offset, 0)
        first_lane = song.tracks[0].mixer_device
        first_lane.volume.value = 0.75
        controller.handle(FaderValue(index=0, value=16383))
        self.assertAlmostEqual(first_lane.volume.value, 0.75)

    def test_external_scene_offset_change_keeps_lane_scaling(self):
        song = self.make_song(track_count=4, scene_count=6)
        controller = self.make_controller(song)
        mixer = song.tracks[0].mixer_device
        mixer.volume.value = 0.75
        controller.handle(FaderValue(index=0, value=9600))
        controller.handle(FaderValue(index=0, value=16383))
        self.assertAlmostEqual(
            mixer.volume.value,
            mixer_layer.TRACK_VOLUME_FADER_MAX_CC / 127.0,
            places=6,
        )
        self.press("BROWSE")
        controller.handle(EncoderDelta(delta=1))
        self.release("BROWSE")
        self.assertEqual(self.mixer_handler().scene_offset, 1)
        # The lane track did not change, so value scaling stays engaged:
        # moving the fader down follows the new physical position.
        controller.handle(FaderValue(index=0, value=8192))
        self.assertAlmostEqual(mixer.volume.value, 64 / 127.0, places=6)


class MixerLayerChangeTests(MixerTestCase):
    def test_layer_change_resets_value_scaling(self):
        song = self.make_song()
        controller = self.make_controller(song)
        self.controller.handle(FaderValue(index=0, value=9600))
        self.controller.handle(KnobValue(index=0, value=8192))
        # Switch away and back: the scaling state resets so values never
        # jump on re-entry.
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        controller.handle(ButtonRelease(name="SHIFT"))
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=1))
        controller.handle(PadRelease(index=1))
        controller.handle(ButtonRelease(name="SHIFT"))
        self.controller.handle(FaderValue(index=0, value=16383))
        self.assertAlmostEqual(song.tracks[0].mixer_device.volume.value, 0.75)

    def test_display_idle_value_is_none(self):
        song = self.make_song()
        controller = self.make_controller(song)
        self.assertIsNone(self.mixer_handler().display_idle_value())
        self.assertEqual(controller.active_layer, "MIXER")


if __name__ == "__main__":
    unittest.main()
