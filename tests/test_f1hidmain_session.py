"""Session layer mixer controls and clip actions for F1HidMain.

Ticket 23 scope: fader lane volumes with the V2 108/127 ceiling and
value-scaling takeover, knob lane sends with SIZE send-slot cycling,
S1-S4 lane clip stops with active/pending-stop LED feedback, encoder
track/scene window navigation, BROWSE+pad scene launch, CAPTURE+pad
duplicate and REVERSE+pad delete with recording/queued guards, and the
consumed-modifier suppression and safe no-op semantics.
"""

import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import (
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
from F1HidMain.session_layer import (
    TRACK_VOLUME_FADER_MAX_CC,
    TRACK_VOLUME_FADER_MAX_NORM,
)
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import FakeClip, FakeScene, FakeSong, FakeTrack

WINDOW_WIDTH = 4
WINDOW_HEIGHT = 4


def value_scaling_step(parameter_norm, previous_cc, cc):
    """Independent V2 takeover worked example (test_shift_page.py)."""
    previous = previous_cc / 127.0
    control = cc / 127.0
    delta = control - previous
    if delta > 0:
        remaining = max(1.0 - previous, 1.0 / 127.0)
        target = parameter_norm + delta * (1.0 - parameter_norm) / remaining
    else:
        remaining = max(previous, 1.0 / 127.0)
        target = parameter_norm + delta * parameter_norm / remaining
    return max(0.0, min(1.0, target))


def cc_event(event_type, index, cc):
    """Semantic analog event for a 7-bit CC value (14-bit encoding)."""
    return event_type(index=index, value=cc << 7)


class SessionMixerTestCase(unittest.TestCase):
    def make_song(
        self,
        track_count=4,
        scene_count=4,
        send_count=2,
        track_names=None,
    ):
        tracks = []
        for index in range(track_count):
            name = (
                track_names[index]
                if track_names is not None and index < len(track_names)
                else "Track %d" % (index + 1)
            )
            tracks.append(
                FakeTrack(name=name, clip_slots_count=max(1, scene_count))
            )
        scenes = [
            FakeScene(name="Scene %d" % (index + 1))
            for index in range(scene_count)
        ]
        returns = [
            FakeTrack(name="Return %d" % (index + 1), clip_slots_count=0)
            for index in range(send_count)
        ]
        song = FakeSong(tracks=tracks, scenes=scenes, return_tracks=returns)
        if tracks:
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

    def handler(self):
        return self.controller._handlers["SESSION"]

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def fader(self, index, cc):
        self.controller.handle(cc_event(FaderValue, index, cc))

    def knob(self, index, cc):
        self.controller.handle(cc_event(KnobValue, index, cc))

    def pad(self, index):
        self.controller.handle(PadPress(index=index))
        self.controller.handle(PadRelease(index=index))

    def error_statuses(self):
        return [
            message
            for message in self.surface.statuses
            if message.startswith("F1HidMain:")
        ]


class FaderVolumeTests(SessionMixerTestCase):
    def test_fader_value_scaling_and_feedback(self):
        song = self.make_song()
        self.make_controller(song)
        mixer = song.tracks[0].mixer_device
        mixer.volume.value = 0.75

        self.fader(0, 60)  # first CC seeds the physical position
        self.assertAlmostEqual(mixer.volume.value, 0.75)
        self.fader(0, 80)
        expected = value_scaling_step(0.75, 60, 80)
        self.assertAlmostEqual(mixer.volume.value, expected)
        self.assertEqual(self.controller.display_value, round(expected * 127))
        self.assertEqual(
            self.surface.statuses[-1],
            "F1: Track 1 Volume — %d" % round(expected * 127),
        )

    def test_volume_fader_caps_at_108(self):
        song = self.make_song()
        self.make_controller(song)
        mixer = song.tracks[0].mixer_device
        mixer.volume.value = 0.5

        self.fader(0, 64)
        self.fader(0, 127)
        self.assertAlmostEqual(mixer.volume.value, TRACK_VOLUME_FADER_MAX_NORM)
        self.assertEqual(self.controller.display_value, 108)
        self.assertEqual(
            self.surface.statuses[-1], "F1: Track 1 Volume — 108"
        )

        # 108..127 all map to the ceiling, and the fader responds
        # normally below the cap once engaged.
        self.fader(0, 120)
        self.assertAlmostEqual(mixer.volume.value, TRACK_VOLUME_FADER_MAX_NORM)
        self.fader(0, 100)
        self.assertAlmostEqual(mixer.volume.value, 100 / 127.0)
        self.assertEqual(self.controller.display_value, 100)
        self.fader(0, 127)
        self.assertAlmostEqual(mixer.volume.value, TRACK_VOLUME_FADER_MAX_NORM)
        self.assertEqual(self.controller.display_value, 108)

    def test_faders_control_lane_tracks(self):
        song = self.make_song()
        self.make_controller(song)
        for lane in range(4):
            mixer = song.tracks[lane].mixer_device
            mixer.volume.value = 0.5
            self.fader(lane, 64)
            self.fader(lane, 127)
            self.assertAlmostEqual(
                mixer.volume.value, TRACK_VOLUME_FADER_MAX_NORM
            )
        self.assertEqual(
            self.surface.statuses[-1],
            "F1: Track 4 Volume — %d" % TRACK_VOLUME_FADER_MAX_CC,
        )

    def test_fader_write_failure_reports_error(self):
        class FailingMixerBackend(LomLiveBackend):
            def set_track_volume_normalized(self, track_index, normalized):
                return False

        song = self.make_song()
        self.make_controller(song, backend=FailingMixerBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        song.tracks[0].mixer_device.volume.value = 0.5
        self.fader(0, 64)
        self.fader(0, 80)
        self.assertIn(
            "F1HidMain: failed to set mixer control", self.surface.statuses
        )
        self.assertEqual(self.controller.display_value, ERROR_CODE_OTHER)

    def test_missing_lane_fader_is_silent_and_safe(self):
        song = self.make_song(track_count=1)
        self.make_controller(song)
        self.fader(3, 100)
        self.assertEqual(self.error_statuses(), [])
        self.assertAlmostEqual(song.tracks[0].mixer_device.volume.value, 0.75)

    def test_fader_scaling_reseeds_after_window_change(self):
        song = self.make_song(track_count=6)
        self.make_controller(song)
        mixer = song.tracks[0].mixer_device
        mixer.volume.value = 0.75
        # Engage the fader on lane 1 (track 1).
        self.fader(0, 64)
        self.fader(0, 127)
        self.assertAlmostEqual(mixer.volume.value, TRACK_VOLUME_FADER_MAX_NORM)
        # Scroll the window one track right; the takeover resets and the
        # next fader CC seeds without jumping the new lane's volume.
        self.controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.handler().track_offset, 1)
        next_mixer = song.tracks[1].mixer_device
        self.assertAlmostEqual(next_mixer.volume.value, 0.75)
        self.fader(0, 100)
        self.assertAlmostEqual(next_mixer.volume.value, 0.75)


class SendKnobTests(SessionMixerTestCase):
    def test_knob_controls_active_send_slot(self):
        song = self.make_song(send_count=2)
        self.make_controller(song)
        send = song.tracks[0].mixer_device.sends[0]
        send.value = 0.0
        self.assertEqual(self.handler().send_index, 0)

        self.knob(0, 64)  # seed
        self.assertAlmostEqual(send.value, 0.0)
        self.knob(0, 127)
        self.assertGreater(send.value, 0.0)
        self.assertEqual(
            self.surface.statuses[-1].split(" — ")[0],
            "F1: Track 1 Send A",
        )

    def test_send_knobs_are_not_capped_at_108(self):
        song = self.make_song(send_count=2)
        self.make_controller(song)
        send = song.tracks[0].mixer_device.sends[0]
        send.value = 0.0
        self.knob(0, 64)
        self.knob(0, 127)
        self.assertAlmostEqual(send.value, 1.0)
        self.assertEqual(self.controller.display_value, 127)

    def test_size_tap_cycles_send_slots_with_wrap(self):
        song = self.make_song(send_count=3)
        self.make_controller(song)
        self.assertEqual(self.handler().send_index, 0)

        self.tap("SIZE")
        self.assertEqual(self.handler().send_index, 1)
        self.assertEqual(self.controller.display_value, 2)
        self.assertEqual(
            self.surface.statuses[-1], "F1: Send slot 2/3 — Send B"
        )
        self.tap("SIZE")
        self.assertEqual(self.handler().send_index, 2)
        self.tap("SIZE")
        self.assertEqual(self.handler().send_index, 0)  # wraps forward
        self.assertEqual(self.controller.display_value, 1)
        self.assertEqual(
            self.surface.statuses[-1], "F1: Send slot 1/3 — Send A"
        )

    def test_no_sends_is_safe_on_size_and_knobs(self):
        song = self.make_song(send_count=0)
        self.make_controller(song)
        self.tap("SIZE")
        self.assertIn("F1: no sends available", self.surface.statuses)
        self.knob(0, 64)
        self.assertIn("F1: no sends available", self.surface.statuses)
        self.assertEqual(self.error_statuses(), [])

    def test_send_slot_change_reengages_value_scaling(self):
        song = self.make_song(send_count=2)
        self.make_controller(song)
        send_a = song.tracks[0].mixer_device.sends[0]
        send_b = song.tracks[0].mixer_device.sends[1]
        send_a.value = 1.0
        send_b.value = 0.0

        self.knob(0, 127)
        self.assertAlmostEqual(send_a.value, 1.0)
        self.knob(0, 0)
        self.assertAlmostEqual(send_a.value, 0.0)

        self.tap("SIZE")
        self.assertEqual(self.handler().send_index, 1)
        # First CC after the slot change seeds without jumping Send B.
        self.knob(0, 127)
        self.assertAlmostEqual(send_b.value, 0.0)

    def test_knob_write_failure_reports_error(self):
        class FailingSendBackend(LomLiveBackend):
            def set_track_send_normalized(
                self, track_index, send_index, normalized
            ):
                return False

        song = self.make_song(send_count=2)
        self.make_controller(song, backend=FailingSendBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        self.knob(0, 64)
        self.knob(0, 80)
        self.assertIn(
            "F1HidMain: failed to set mixer control", self.surface.statuses
        )
        self.assertEqual(self.controller.display_value, ERROR_CODE_OTHER)

    def test_idle_display_shows_active_send_slot(self):
        song = self.make_song(send_count=2)
        self.make_controller(song)
        self.tap("SIZE")
        self.assertEqual(self.controller.display_value, 2)
        # A different transient (fader feedback) then expires back to the
        # Session idle value: the active send slot.
        song.tracks[0].mixer_device.volume.value = 0.75
        self.fader(0, 60)
        self.fader(0, 80)
        self.assertNotEqual(self.controller.display_value, 2)
        self.clock.now += 2.5
        self.controller.tick()
        self.assertEqual(self.controller.display_value, 2)

    def test_knobs_control_lane_tracks(self):
        song = self.make_song(send_count=2)
        self.make_controller(song)
        for lane in range(4):
            send = song.tracks[lane].mixer_device.sends[0]
            send.value = 0.0
            self.knob(lane, 64)
            self.knob(lane, 127)
            self.assertAlmostEqual(send.value, 1.0)
        self.assertEqual(
            self.surface.statuses[-1], "F1: Track 4 Send A — 127"
        )


class LaneStopTests(SessionMixerTestCase):
    def make_playing_song(self):
        song = self.make_song()
        slot = song.tracks[0].clip_slots[0]
        slot._clip = FakeClip(4.0, name="Loop")
        slot.fire()
        return song, slot

    def test_s_button_stops_lane_clip(self):
        song, slot = self.make_playing_song()
        self.make_controller(song)
        self.press("S1")
        self.assertEqual(song.tracks[0].stop_all_calls, 1)
        self.assertFalse(slot.is_playing)
        self.assertIn("F1: Stopped clips — Track 1", self.surface.statuses)

    def test_s_button_no_active_clip_is_safe(self):
        song = self.make_song()
        self.make_controller(song)
        self.press("S1")
        self.assertIn(
            "F1: Track 1 — no clip playing", self.surface.statuses
        )
        self.assertEqual(self.error_statuses(), [])

    def test_s_button_missing_lane_is_safe(self):
        song = self.make_song(track_count=1)
        self.make_controller(song)
        self.press("S3")
        self.assertIn("F1: no track in this lane", self.surface.statuses)
        self.assertEqual(self.error_statuses(), [])

    def test_s_button_failure_reports_error(self):
        class FailingStopBackend(LomLiveBackend):
            def stop_track_clips(self, track_index):
                return False

        song, _slot = self.make_playing_song()
        self.make_controller(song, backend=FailingStopBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        self.press("S1")
        self.assertIn(
            "F1HidMain: failed to stop track clip", self.surface.statuses
        )
        self.assertEqual(self.controller.display_value, ERROR_CODE_CLIP)

    def test_s_led_bright_for_active_clip_off_otherwise(self):
        song, _slot = self.make_playing_song()
        self.make_controller(song)
        self.controller.tick()
        self.assertEqual(
            self.surface.bottom_leds[1], (LedState.BRIGHT, LedState.BRIGHT)
        )
        self.assertEqual(
            self.surface.bottom_leds[2], (LedState.OFF, LedState.OFF)
        )

    def test_s_led_blinks_while_stop_pending(self):
        song = self.make_song()
        slot = song.tracks[1].clip_slots[0]
        slot._clip = FakeClip(4.0)
        song.tracks[1].playing_slot_index = 0
        song.tracks[1].fired_slot_index = -2  # pending stop
        song.is_playing = True
        song.current_song_time = 0.25
        self.make_controller(song)
        self.controller.tick()
        # While the transport runs, helper LED pulses own the beat blink:
        # the base LED is off and beat-aligned bright pulses are queued.
        self.assertEqual(
            self.surface.bottom_leds[2], (LedState.OFF, LedState.OFF)
        )
        self.assertTrue(
            any(
                pulse[0] == 2 and pulse[3] == 127
                for pulse in self.surface.led_pulses
            )
        )
        song.current_song_time = 0.75  # second half of the beat
        self.controller.tick()
        self.assertEqual(
            self.surface.bottom_leds[2], (LedState.OFF, LedState.OFF)
        )
        self.assertTrue(
            any(
                pulse[0] == 2 and pulse[3] == 127
                for pulse in self.surface.led_pulses
            )
        )

    def test_s_led_blink_uses_fallback_clock_when_stopped(self):
        song = self.make_song()
        song.tracks[2].fired_slot_index = -2
        clock = FakeClock(0.0)
        self.make_controller(song, clock=clock)
        self.controller.tick()
        self.assertEqual(
            self.surface.bottom_leds[3], (LedState.BRIGHT, LedState.BRIGHT)
        )
        clock.now = 0.25
        self.controller.tick()
        self.assertEqual(
            self.surface.bottom_leds[3], (LedState.OFF, LedState.OFF)
        )

    def test_stop_all_clips_on_encoder_push(self):
        song, slot = self.make_playing_song()
        self.make_controller(song)
        self.press("ENCODER_PUSH")
        self.assertFalse(slot.is_playing)
        self.assertIn("F1: Stopped all clips", self.surface.statuses)


class EncoderNavigationTests(SessionMixerTestCase):
    def test_encoder_scrolls_tracks_one_step(self):
        song = self.make_song(track_count=6)
        self.make_controller(song)
        self.controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.handler().track_offset, 1)
        self.assertEqual(self.controller.display_value, 2)
        self.assertEqual(
            self.surface.statuses[-1],
            "F1: Session window — tracks 2-5 of 6, scenes 1-4 of 4",
        )
        self.assertEqual(self.highlights[-1], (1, 0, 4, 4, False))

    def test_encoder_track_scroll_clamps_without_wrap(self):
        song = self.make_song(track_count=6)
        self.make_controller(song)
        for _ in range(10):
            self.controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.handler().track_offset, 2)  # 6 - 4 max
        self.controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(self.handler().track_offset, 1)
        for _ in range(5):
            self.controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(self.handler().track_offset, 0)
        self.controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(self.handler().track_offset, 0)

    def test_browse_encoder_scrolls_scenes(self):
        song = self.make_song(track_count=4, scene_count=6)
        self.make_controller(song)
        self.press("BROWSE")
        self.controller.handle(EncoderDelta(delta=1))
        self.release("BROWSE")
        self.assertEqual(self.handler().scene_offset, 1)
        self.assertEqual(self.handler().track_offset, 0)
        self.assertEqual(self.controller.display_value, 2)
        self.assertEqual(
            self.surface.statuses[-1],
            "F1: Session window — tracks 1-4 of 4, scenes 2-5 of 6",
        )
        self.assertEqual(self.highlights[-1], (0, 1, 4, 4, False))

    def test_browse_encoder_scene_scroll_clamps(self):
        song = self.make_song(scene_count=6)
        self.make_controller(song)
        self.press("BROWSE")
        for _ in range(10):
            self.controller.handle(EncoderDelta(delta=1))
        self.release("BROWSE")
        self.assertEqual(self.handler().scene_offset, 2)  # 6 - 4 max
        self.press("BROWSE")
        self.controller.handle(EncoderDelta(delta=-1))
        self.release("BROWSE")
        self.assertEqual(self.handler().scene_offset, 1)

    def test_browse_encoder_scrolls_multiple_steps_while_held(self):
        # BROWSE stays functional across multiple encoder steps while
        # held (one scene row per step, clamped; no track scrolling).
        song = self.make_song(scene_count=8)
        self.make_controller(song)
        self.press("BROWSE")
        for _ in range(6):
            self.controller.handle(EncoderDelta(delta=1))
        self.release("BROWSE")
        self.assertEqual(self.handler().scene_offset, 4)  # 8 - 4 max
        self.assertEqual(self.handler().track_offset, 0)

    def test_navigation_on_empty_song_is_safe(self):
        song = FakeSong()
        self.make_controller(song)
        self.controller.handle(EncoderDelta(delta=1))
        self.assertIn(
            "F1: Session window — no tracks or scenes",
            self.surface.statuses,
        )
        self.assertEqual(self.error_statuses(), [])

    def test_navigation_does_not_follow_live_selection(self):
        song = self.make_song(track_count=6)
        self.make_controller(song)
        self.controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.handler().track_offset, 1)
        song.select_track(song.tracks[0])
        self.controller.handle(Refresh())
        self.assertEqual(self.handler().track_offset, 1)

    def test_offsets_clamp_when_tracks_shrink(self):
        song = self.make_song(track_count=6)
        controller = self.make_controller(song)
        for _ in range(3):
            self.controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.handler().track_offset, 2)
        song.tracks = song.tracks[:3]
        self.controller.handle(Refresh())
        self.assertEqual(self.handler().track_offset, 0)

    def test_encoder_move_resets_mixer_scaling(self):
        song = self.make_song(track_count=6, send_count=2)
        self.make_controller(song)
        send = song.tracks[0].mixer_device.sends[0]
        send.value = 0.0
        self.knob(0, 64)
        self.knob(0, 127)
        self.assertAlmostEqual(send.value, 1.0)
        # Moving the track window resets knob scaling: the first knob CC
        # on the new lane seeds without jumping the new lane's send.
        self.controller.handle(EncoderDelta(delta=1))
        next_send = song.tracks[1].mixer_device.sends[0]
        self.assertAlmostEqual(next_send.value, 0.0)
        self.knob(0, 100)
        self.assertAlmostEqual(next_send.value, 0.0)


class SceneLaunchTests(SessionMixerTestCase):
    def make_scene_song(self, scene_count=4, scene_names=None):
        song = self.make_song(scene_count=scene_count)
        if scene_names is not None:
            for index, name in enumerate(scene_names):
                if index < len(song.scenes):
                    song.scenes[index].name = name
        for track in song.tracks:
            for slot in track.clip_slots:
                slot._clip = FakeClip(4.0, name="Clip")
        return song

    def test_browse_pad_launches_scene_across_all_tracks(self):
        song = self.make_scene_song()
        self.make_controller(song)
        self.press("BROWSE")
        self.pad(4)  # row 1 -> scene 2
        self.release("BROWSE")
        self.assertEqual(len(song.scenes[1].fire_calls), 1)
        for track in song.tracks:
            self.assertEqual(len(track.clip_slots[1].fire_calls), 1)
        self.assertEqual(self.controller.display_value, 2)
        self.assertIn(
            "F1: Launched scene 2 — Scene 2", self.surface.statuses
        )

    def test_scene_launch_without_name_omits_suffix(self):
        song = self.make_scene_song()
        song.scenes[1].name = ""
        self.make_controller(song)
        self.press("BROWSE")
        self.pad(4)
        self.release("BROWSE")
        self.assertIn("F1: Launched scene 2", self.surface.statuses)
        self.assertNotIn("F1: Launched scene 2 — ", self.surface.statuses)

    def test_missing_scene_is_safe(self):
        song = self.make_scene_song(scene_count=1)
        self.make_controller(song)
        self.press("BROWSE")
        self.pad(4)  # row 1 -> scene 2, which does not exist
        self.release("BROWSE")
        self.assertIn("F1: no scene at this position", self.surface.statuses)
        self.assertEqual(self.error_statuses(), [])

    def test_scene_launch_failure_reports_error(self):
        class FailingSceneBackend(LomLiveBackend):
            def launch_scene(self, scene_index):
                return False

        song = self.make_scene_song()
        self.make_controller(song, backend=FailingSceneBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        self.press("BROWSE")
        self.pad(0)
        self.release("BROWSE")
        self.assertIn(
            "F1HidMain: failed to launch scene", self.surface.statuses
        )
        self.assertEqual(self.controller.display_value, ERROR_CODE_OTHER)

    def test_scene_launch_keeps_highlight_and_selection(self):
        song = self.make_scene_song()
        self.make_controller(song)
        selected = song.view.selected_track
        highlighted = song.view.highlighted_clip_slot
        self.press("BROWSE")
        self.pad(0)
        self.release("BROWSE")
        self.assertIs(song.view.highlighted_clip_slot, highlighted)
        self.assertIs(song.view.selected_track, selected)

    def test_browse_release_is_suppressed_after_scene_launch(self):
        song = self.make_scene_song()
        self.make_controller(song)
        self.press("BROWSE")
        self.pad(4)
        self.release("BROWSE")
        # The consumed BROWSE never fires a stray tap: no layer change
        # and no layer-menu status.
        self.assertEqual(self.controller.active_layer, "SESSION")
        self.assertFalse(
            any(
                message.startswith("F1: Layer")
                for message in self.surface.statuses
            )
        )


class DuplicateClipTests(SessionMixerTestCase):
    def make_clip_song(self, populated_scenes=(0,), track_count=4):
        song = self.make_song(track_count=track_count)
        for scene_index in populated_scenes:
            slot = song.tracks[0].clip_slots[scene_index]
            slot._clip = FakeClip(4.0, name="Loop")
        return song

    def test_capture_pad_duplicates_to_next_empty_slot(self):
        song = self.make_clip_song(populated_scenes=(0,))
        self.make_controller(song)
        self.press("CAPTURE")
        self.pad(0)  # track 1 / scene 1
        self.release("CAPTURE")
        target = song.tracks[0].clip_slots[1]
        self.assertTrue(target.has_clip)
        self.assertEqual(target.clip.name, "Loop")
        self.assertEqual(len(target.fire_calls), 0)  # copy stays stopped
        self.assertIs(song.view.highlighted_clip_slot, target)
        self.assertEqual(self.controller.display_value, 2)
        self.assertIn(
            "F1: Duplicated clip — Track 1 / Scene 1 → Scene 2 — Loop",
            self.surface.statuses,
        )

    def test_duplicate_scans_forward_and_wraps_once(self):
        song = self.make_clip_song(populated_scenes=(1, 2, 3))
        self.make_controller(song)
        self.press("CAPTURE")
        self.pad(3 * 4)  # row 3 -> scene 4 on track 1
        self.release("CAPTURE")
        self.assertTrue(song.tracks[0].clip_slots[0].has_clip)
        self.assertEqual(
            "F1: Duplicated clip — Track 1 / Scene 4 → Scene 1 — Loop",
            self.surface.statuses[-1],
        )

    def test_duplicate_refuses_empty_source(self):
        song = self.make_clip_song(populated_scenes=())
        self.make_controller(song)
        self.press("CAPTURE")
        self.pad(0)
        self.release("CAPTURE")
        self.assertIn("F1: clip slot is empty", self.surface.statuses)
        self.assertEqual(self.error_statuses(), [])

    def test_duplicate_refuses_recording_clip(self):
        song = self.make_clip_song(populated_scenes=(0,))
        song.tracks[0].clip_slots[0].is_recording = True
        self.make_controller(song)
        self.press("CAPTURE")
        self.pad(0)
        self.release("CAPTURE")
        self.assertIn(
            "F1: cannot change a recording clip", self.surface.statuses
        )

    def test_duplicate_refuses_queued_to_record_clip(self):
        song = self.make_clip_song(populated_scenes=(0,))
        slot = song.tracks[0].clip_slots[0]
        slot.is_triggered = True
        slot.will_record_on_start = True
        self.make_controller(song)
        self.press("CAPTURE")
        self.pad(0)
        self.release("CAPTURE")
        self.assertIn(
            "F1: cannot change a recording clip", self.surface.statuses
        )

    def test_duplicate_no_empty_slot(self):
        song = self.make_clip_song(populated_scenes=(0, 1, 2, 3))
        self.make_controller(song)
        self.press("CAPTURE")
        self.pad(0)
        self.release("CAPTURE")
        self.assertIn(
            "F1: no empty clip slot on this track", self.surface.statuses
        )

    def test_duplicate_failure_reports_error(self):
        class FailingDuplicateBackend(LomLiveBackend):
            def duplicate_session_clip(
                self, track_index, scene_index, target_scene_index
            ):
                return False

        song = self.make_clip_song(populated_scenes=(0,))
        self.make_controller(song, backend=FailingDuplicateBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        self.press("CAPTURE")
        self.pad(0)
        self.release("CAPTURE")
        self.assertIn(
            "F1HidMain: failed to duplicate clip", self.surface.statuses
        )
        self.assertEqual(self.controller.display_value, ERROR_CODE_CLIP)

    def test_duplicate_uses_one_undo_group(self):
        song = self.make_clip_song(populated_scenes=(0,))
        self.make_controller(song)
        self.press("CAPTURE")
        self.pad(0)
        self.release("CAPTURE")
        self.assertTrue(song.tracks[0].clip_slots[1].has_clip)
        self.assertEqual(len(song.undo_groups), 1)

    def test_capture_release_does_not_toggle_record_after_duplicate(self):
        song = self.make_clip_song(populated_scenes=(0,))
        self.make_controller(song)
        self.press("CAPTURE")
        self.pad(0)
        self.release("CAPTURE")
        self.assertFalse(self.song.session_record)

    def test_duplicate_failure_still_consumes_capture(self):
        class FailingDuplicateBackend(LomLiveBackend):
            def duplicate_session_clip(
                self, track_index, scene_index, target_scene_index
            ):
                return False

        song = self.make_clip_song(populated_scenes=(0,))
        self.make_controller(song, backend=FailingDuplicateBackend(song))
        self.press("CAPTURE")
        self.pad(0)
        self.release("CAPTURE")
        # The failed combo still consumed the modifier: no record toggle.
        self.assertFalse(self.song.session_record)


class DeleteClipTests(SessionMixerTestCase):
    def make_clip_song(self, scene=0, playing=False):
        song = self.make_song()
        slot = song.tracks[0].clip_slots[scene]
        slot._clip = FakeClip(4.0, name="X")
        if playing:
            slot.fire()
        return song, slot

    def test_reverse_pad_deletes_clip(self):
        song, slot = self.make_clip_song()
        self.make_controller(song)
        self.press("REVERSE")
        self.pad(0)
        self.release("REVERSE")
        self.assertFalse(slot.has_clip)
        self.assertIn(
            "F1: Deleted clip — Track 1 / Scene 1 — X", self.surface.statuses
        )

    def test_deleting_playing_clip_stops_playback(self):
        song, slot = self.make_clip_song(playing=True)
        self.make_controller(song)
        self.press("REVERSE")
        self.pad(0)
        self.release("REVERSE")
        self.assertFalse(slot.is_playing)
        self.assertEqual(song.tracks[0].playing_slot_index, -1)

    def test_delete_refuses_empty_source(self):
        song = self.make_song()
        self.make_controller(song)
        self.press("REVERSE")
        self.pad(0)
        self.release("REVERSE")
        self.assertIn("F1: clip slot is empty", self.surface.statuses)

    def test_delete_refuses_recording_clip(self):
        song, slot = self.make_clip_song()
        slot.is_recording = True
        self.make_controller(song)
        self.press("REVERSE")
        self.pad(0)
        self.release("REVERSE")
        self.assertIn(
            "F1: cannot change a recording clip", self.surface.statuses
        )
        self.assertTrue(slot.has_clip)

    def test_delete_failure_reports_error(self):
        class FailingDeleteBackend(LomLiveBackend):
            def delete_session_clip(self, track_index, scene_index):
                return False

        song, slot = self.make_clip_song()
        self.make_controller(song, backend=FailingDeleteBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        self.press("REVERSE")
        self.pad(0)
        self.release("REVERSE")
        self.assertIn(
            "F1HidMain: failed to delete clip", self.surface.statuses
        )
        self.assertEqual(self.controller.display_value, ERROR_CODE_CLIP)

    def test_delete_uses_one_undo_group(self):
        song, slot = self.make_clip_song()
        self.make_controller(song)
        self.press("REVERSE")
        self.pad(0)
        self.release("REVERSE")
        self.assertFalse(slot.has_clip)
        self.assertEqual(len(song.undo_groups), 1)

    def test_reverse_release_does_not_undo_after_delete(self):
        song, _slot = self.make_clip_song()
        self.make_controller(song)
        self.press("REVERSE")
        self.pad(0)
        self.release("REVERSE")
        self.assertEqual(self.song.undo_calls, 0)


class ModifierSemanticsTests(SessionMixerTestCase):
    def make_clip_song(self):
        song = self.make_song()
        for scene_index in range(4):
            slot = song.tracks[0].clip_slots[scene_index]
            slot._clip = FakeClip(4.0, name="Loop")
        return song

    def test_multiple_modifiers_are_a_safe_no_op(self):
        song = self.make_clip_song()
        highlighted = song.view.highlighted_clip_slot
        self.make_controller(song)
        self.press("BROWSE")
        self.press("CAPTURE")  # ignored: only one modifier active
        self.pad(0)
        self.assertIn(
            "F1: use one Clip Grid modifier at a time",
            self.surface.statuses,
        )
        # No clip action fired.
        self.assertEqual(len(song.scenes[0].fire_calls), 0)
        self.assertIs(song.view.highlighted_clip_slot, highlighted)
        self.release("BROWSE")
        self.release("CAPTURE")
        # Neither release fires its tap action.
        self.assertFalse(self.song.session_record)
        self.assertEqual(self.song.undo_calls, 0)
        self.assertEqual(self.error_statuses(), [])

    def test_browse_with_knob_rides_lane_send(self):
        song = self.make_song(send_count=2)
        self.make_controller(song)
        send = song.tracks[0].mixer_device.sends[0]
        # BROWSE + knob is forgiving: it rides the lane send even
        # without a locked device target, so a wrong mode guess never
        # blocks the move.
        self.press("BROWSE")
        self.knob(0, 64)
        self.knob(0, 127)
        self.assertIn("Send A", " ".join(self.surface.statuses))
        self.assertGreater(send.value, 0.5)
        self.release("BROWSE")

    def test_browse_with_fader_is_safe_no_op(self):
        song = self.make_song()
        self.make_controller(song)
        volume = song.tracks[0].mixer_device.volume
        self.press("BROWSE")
        self.fader(0, 100)
        self.assertIn(
            "F1: BROWSE + F1 has no action", self.surface.statuses
        )
        self.assertAlmostEqual(volume.value, 0.75)
        self.release("BROWSE")

    def test_capture_with_encoder_is_safe_no_op(self):
        song = self.make_song(scene_count=6)
        self.make_controller(song)
        self.press("CAPTURE")
        self.controller.handle(EncoderDelta(delta=1))
        self.assertIn(
            "F1: CAPTURE + the encoder has no action",
            self.surface.statuses,
        )
        self.assertEqual(self.handler().scene_offset, 0)
        self.assertEqual(self.handler().track_offset, 0)
        self.release("CAPTURE")

    def test_browse_with_s_button_is_safe_no_op(self):
        song, _slot = LaneStopTests.make_playing_song(self)
        self.make_controller(song)
        self.press("BROWSE")
        self.press("S1")
        self.assertIn(
            "F1: BROWSE + S1 has no action", self.surface.statuses
        )
        self.assertEqual(song.tracks[0].stop_all_calls, 0)
        self.release("BROWSE")

    def test_browse_with_size_is_safe_no_op(self):
        song = self.make_song(send_count=2)
        self.make_controller(song)
        self.press("BROWSE")
        self.tap("SIZE")
        self.assertIn(
            "F1: BROWSE + SIZE has no action", self.surface.statuses
        )
        self.assertEqual(self.handler().send_index, 0)
        self.release("BROWSE")

    def test_held_modifier_stays_functional_after_consumption(self):
        song = self.make_song()
        song.tracks[0].clip_slots[0]._clip = FakeClip(4.0, name="Loop")
        self.make_controller(song)
        # Consume BROWSE with the encoder first; it stays functional
        # while physically held (V2 pressed-button semantics), so the
        # pad press still launches the scene and the BROWSE release
        # stays suppressed.
        self.press("BROWSE")
        self.controller.handle(EncoderDelta(delta=1))
        self.controller.handle(EncoderDelta(delta=-1))
        self.controller.handle(PadPress(index=0))
        self.controller.handle(PadRelease(index=0))
        self.release("BROWSE")
        self.assertEqual(len(song.scenes[0].fire_calls), 1)
        self.assertEqual(len(song.tracks[0].clip_slots[0].fire_calls), 1)
        self.assertFalse(
            any(
                message.startswith("F1: Layer")
                for message in self.surface.statuses
            )
        )


class SnapshotReuseTests(SessionMixerTestCase):
    def test_mixer_cc_stream_reuses_snapshot_without_full_refresh(self):
        song = self.make_song(send_count=2)
        self.make_controller(song)
        calls = []
        original = self.backend.session_window_state

        def counting_window_state(*args, **kwargs):
            calls.append(args)
            return original(*args, **kwargs)

        self.backend.session_window_state = counting_window_state
        for value in (0, 32, 64, 96, 127, 100, 80):
            self.fader(0, value)
            self.knob(1, value)
        # The snapshot is not rebuilt for the high-rate mixer CC
        # stream (V2 performance note).
        self.assertEqual(len(calls), 0)


if __name__ == "__main__":
    unittest.main()
