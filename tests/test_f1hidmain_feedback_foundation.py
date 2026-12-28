"""Regression tests for Keys/Steps feedback lifecycle and shared caches."""

import unittest

from F1HidMain.backend import ClipNote, LomLiveBackend, STEP_BEATS
from F1HidMain.clip_index import ClipContentIndex
from F1HidMain.controller import HidController
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    PadPress,
    PadRelease,
)
from F1HidMain.feedback import LedState, PadColour
from F1HidMain.long_notes import continuation_source_step
from F1HidMain.playback import ClipPlaybackTracker
from F1HidMain.sequencer_keys import keys_pad_index
from F1HidMain.settings import SettingsStore
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.surface import FakeNoteBridge
from tests.test_f1hidmain_keys_melodic import (
    CATALOG_BASIC,
    add_clip,
    make_song,
)


def note(pitch, start, duration=0.25, velocity=100, mute=False):
    return {
        "pitch": pitch,
        "start_time": start,
        "duration": duration,
        "velocity": velocity,
        "mute": bool(mute),
    }


class CountingBackend(LomLiveBackend):
    def __init__(self, song):
        super(CountingBackend, self).__init__(song)
        self.slot_resolves = 0
        self.mode_resolves = 0
        self.track_resolves = 0

    def _resolve_selected_clip_slot(self):
        self.slot_resolves += 1
        return super(CountingBackend, self)._resolve_selected_clip_slot()

    def _resolve_selected_track_mode(self):
        self.mode_resolves += 1
        return super(CountingBackend, self)._resolve_selected_track_mode()

    def _resolve_selected_track(self):
        self.track_resolves += 1
        return super(CountingBackend, self)._resolve_selected_track()


class FeedbackTestCase(unittest.TestCase):
    def make_controller(
        self, notes=None, chords=False, backend_class=None
    ):
        song, track, _device, _params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(track, notes=notes or [])
        self.song = song
        self.track = track
        self.clip = clip
        self.surface = FakeSurfaceOutput()
        self.clock = FakeClock()
        self.settings = SettingsStore(path=None)
        self.settings.set("VEL", 0)
        self.settings.set("TILT", 0)
        self.settings.set("STRM", 0)
        backend = (
            backend_class(song)
            if backend_class is not None
            else LomLiveBackend(song)
        )
        self.controller = HidController(
            backend=backend,
            surface=self.surface,
            log_message=lambda message: None,
            clock=self.clock,
            settings=self.settings,
        )
        self.bridge = FakeNoteBridge()
        self.controller.set_bridge(self.bridge)
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=3))
        self.controller.handle(ButtonRelease(name="SHIFT"))
        if chords:
            self.tap("TYPE")
        return self.controller

    @property
    def handler(self):
        return self.controller._handlers["SEQUENCER"]

    @property
    def keys(self):
        return self.handler._keys

    @property
    def steps(self):
        return self.handler._steps

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def start_clip(self, position=0.0):
        self.song.start_playing()
        self.track.clip_slots[0].is_playing = True
        self.clip.playing_position = float(position)

    def pad_press(self, hardware):
        self.controller.handle(PadPress(index=hardware))

    def pad_release(self, hardware):
        self.controller.handle(PadRelease(index=hardware))


class KeysPulseLifecycleTests(FeedbackTestCase):
    def test_pad_press_keeps_same_clip_pulse_schedule(self):
        self.make_controller(
            notes=[
                note(60, 0.0, 0.5),
                note(64, 0.5, 0.5),
                note(67, 1.0, 0.5),
            ],
            chords=True,
        )
        self.start_clip()
        self.controller.tick()
        self.assertTrue(self.surface.flash_pulses)
        schedule_key = self.keys._clip_flash_schedule_key
        scheduled_events = dict(
            self.keys._clip_flash_scheduled_events
        )
        clears = self.surface.flash_pulse_clears
        appends = len(self.surface.flash_pulse_appends)
        self.pad_press(keys_pad_index(2))
        self.pad_release(keys_pad_index(2))
        self.assertEqual(self.surface.flash_pulse_clears, clears)
        self.assertEqual(self.keys._clip_flash_schedule_key, schedule_key)
        self.assertEqual(
            self.keys._clip_flash_scheduled_events, scheduled_events
        )
        self.clock.advance(0.016)
        self.clip.playing_position = 0.032
        self.controller.tick_keys_notes()
        self.assertEqual(self.surface.flash_pulse_clears, clears)
        self.assertEqual(self.keys._clip_flash_schedule_key, schedule_key)
        self.assertEqual(len(self.surface.flash_pulse_appends), appends)

    def test_shift_overlay_round_trip_requeues_clip_pulses(self):
        self.make_controller(
            notes=[note(60, 0.0, 0.5), note(64, 0.5, 0.5)]
        )
        self.start_clip()
        self.controller.tick()
        self.assertTrue(self.surface.flash_pulses)
        self.press("SHIFT")
        self.assertEqual(self.surface.flash_pulses, [])
        self.release("SHIFT")
        self.assertTrue(self.surface.flash_pulses)
        self.assertIsNotNone(self.keys._clip_flash_schedule_key)
        for pulse in self.surface.flash_pulses:
            self.assertEqual(
                tuple(pulse[3:6]), PadColour.CLIP_NOTE_FLASH.rgb
            )

    def test_resend_after_helper_restart_requeues_clip_pulses(self):
        self.make_controller(
            notes=[note(60, 0.0, 0.5), note(64, 0.5, 0.5)]
        )
        self.start_clip()
        self.controller.tick()
        self.assertTrue(self.surface.flash_pulses)
        # A fresh helper process has an empty pulse queue.
        self.surface.flash_pulses.clear()
        clears = self.surface.flash_pulse_clears
        self.controller.resend_all_feedback()
        self.assertGreater(self.surface.flash_pulse_clears, clears)
        self.assertTrue(self.surface.flash_pulses)
        self.assertIsNotNone(self.keys._clip_flash_schedule_key)

    def test_muted_clip_notes_do_not_flash(self):
        self.make_controller(
            notes=[
                note(64, 0.0, 0.5, mute=True),
                note(67, 0.0, 0.5, mute=False),
            ]
        )
        self.start_clip()
        self.controller.tick()
        pads = {pulse[0] for pulse in self.surface.flash_pulses}
        self.assertIn(keys_pad_index(4), pads)
        self.assertNotIn(keys_pad_index(2), pads)

    def test_dense_onset_burst_drains_backlog_without_loss_or_duplicates(self):
        self.make_controller(
            notes=[note(67, 0.0, 0.5) for _ in range(80)]
        )
        self.start_clip()
        self.controller.tick()
        self.assertEqual(len(self.surface.flash_pulses), 64)
        # Advance past the 30 ms late-grace window before draining. Retained
        # overflow pulses must still be sent with delay 0 instead of being
        # dropped when they slide out of the moving event window.
        self.clock.advance(0.05)
        self.clip.playing_position = 0.1
        self.controller.tick()
        self.assertEqual(len(self.surface.flash_pulses), 80)
        self.assertEqual(
            len({pulse for pulse in self.surface.flash_pulses}), 1
        )
        self.assertEqual(len(self.surface.flash_pulse_appends[-1]), 16)
        self.assertTrue(
            all(pulse[1] == 0 for pulse in self.surface.flash_pulse_appends[-1])
        )
        self.controller.tick()
        self.assertEqual(len(self.surface.flash_pulses), 80)

    def test_schedule_key_change_clears_pending_backlog(self):
        self.make_controller(
            notes=[note(67, 0.0, 0.5) for _ in range(80)]
        )
        self.start_clip()
        self.controller.tick()
        self.assertEqual(len(self.surface.flash_pulses), 64)
        # A seek past the resync threshold changes epoch/key and invalidates
        # the retained overflow instead of delivering stale pulses.
        self.clock.advance(0.5)
        self.clip.playing_position = 2.0
        self.controller.tick()
        self.assertEqual(self.surface.flash_pulses, [])
        self.controller.tick()
        self.assertEqual(self.surface.flash_pulses, [])

    def test_phase_correction_clears_and_rebases_queued_pulses(self):
        self.make_controller(notes=[note(64, 2.0, 0.5)])
        self.start_clip(0.0)
        self.controller.tick()
        clears = self.surface.flash_pulse_clears
        # Half a second at 120 BPM predicts beat 1.0; observed beat 1.4 is
        # below the 0.5-beat seek-resync threshold but above the 20 ms
        # phase-correction deadband, so the pulse queue must be rebased.
        self.clock.advance(0.5)
        self.clip.playing_position = 1.4
        self.controller.tick()
        self.assertGreater(self.surface.flash_pulse_clears, clears)
        pulses = [
            pulse
            for pulse in self.surface.flash_pulses
            if pulse[0] == keys_pad_index(2)
        ]
        self.assertTrue(pulses)
        self.assertAlmostEqual(pulses[-1][1], 300, delta=2)


    def test_tempo_change_drift_rebases_queued_pulses_above_threshold(self):
        self.make_controller(notes=[note(64, 1.0, 0.5)])
        self.start_clip()
        self.controller.tick()
        clears = self.surface.flash_pulse_clears
        self.song.tempo = 121.0
        self.controller.tick()
        self.assertEqual(self.surface.flash_pulse_clears, clears)
        self.song.tempo = 125.0
        self.controller.tick()
        self.assertGreater(self.surface.flash_pulse_clears, clears)
        pulses = [
            pulse
            for pulse in self.surface.flash_pulses
            if pulse[0] == keys_pad_index(2)
        ]
        self.assertTrue(pulses)
        self.assertAlmostEqual(pulses[-1][1], 480, delta=2)


class PlaybackTrackerTempoTests(unittest.TestCase):
    KEY = ("clip", True, 4.0, 0.0)

    def test_tempo_change_updates_rate_without_resetting_epoch(self):
        tracker = ClipPlaybackTracker()
        self.assertEqual(
            tracker.advance(
                self.KEY, 0.0, 0.0, 120.0, 4.0, True
            ),
            0.0,
        )
        self.assertEqual(
            tracker.advance(
                self.KEY, 1.0, 0.5, 120.0, 4.0, True
            ),
            1.0,
        )
        epoch = tracker.epoch
        revision = tracker.revision
        # At t=1.0 a tempo of 121 BPM starts. The anchor advances at the
        # previous rate first, then predicts with the new rate.
        predicted = tracker.advance(
            self.KEY, 2.0083, 1.0, 121.0, 4.0, True
        )
        self.assertAlmostEqual(predicted, 2.0, delta=0.002)
        self.assertEqual(tracker.epoch, epoch)
        self.assertEqual(tracker.revision, revision)
        predicted_later = tracker.advance(
            self.KEY, 3.0167, 1.5, 121.0, 4.0, True
        )
        self.assertAlmostEqual(predicted_later, 3.0083, delta=0.002)
        self.assertEqual(tracker.epoch, epoch)
        self.assertEqual(tracker.revision, revision)


    def test_large_tempo_jump_with_frozen_observation_does_not_resync(self):
        tracker = ClipPlaybackTracker(resync_beats=0.125)
        self.assertEqual(
            tracker.advance(
                self.KEY, 0.0, 0.0, 120.0, 4.0, True
            ),
            0.0,
        )
        epoch = tracker.epoch
        revision = tracker.revision
        # Observation stays frozen at 0 while half a second passes at 120,
        # then the tempo jumps to 180 for the next half second. The actual
        # position at t=1.0 is 1.0 + 1.5 = 2.5 beats.
        self.assertAlmostEqual(
            tracker.advance(self.KEY, 0.0, 0.5, 180.0, 4.0, True),
            1.0,
            delta=1e-6,
        )
        self.assertAlmostEqual(
            tracker.advance(self.KEY, 2.5, 1.0, 180.0, 4.0, True),
            2.5,
            delta=1e-6,
        )
        self.assertEqual(tracker.epoch, epoch)
        self.assertEqual(tracker.revision, revision)


class ClipContentIndexTests(unittest.TestCase):
    def test_step_buckets_pitches_and_continuation_match_helpers(self):
        notes = (
            ClipNote(pitch=60, start_time=0.0, duration=0.75),
            ClipNote(pitch=64, start_time=0.25, duration=0.6),
            ClipNote(pitch=67, start_time=1.0, duration=0.1),
            ClipNote(pitch=72, start_time=1.0, duration=0.25),
        )
        index = ClipContentIndex(notes, tolerance=1e-3)
        self.assertEqual(
            [n.pitch for n in index.notes_at(0)], [60]
        )
        self.assertEqual(
            [n.pitch for n in index.notes_at(1)], [64]
        )
        self.assertEqual(
            [n.pitch for n in index.notes_at(4)], [67, 72]
        )
        self.assertEqual(index.pitches_at(4), frozenset({67, 72}))
        self.assertEqual(index.notes_at(99), ())
        for cell in range(0, 10):
            self.assertEqual(
                index.continuation_source(cell),
                continuation_source_step(notes, cell),
                cell,
            )
        self.assertEqual(index.continuation_source(1), 0)
        self.assertEqual(index.continuation_source(2), 1)
        self.assertEqual(index.continuation_source(3), 1)
        self.assertIsNone(index.continuation_source(4))

    def test_chord_presence_requires_same_step_subset(self):
        notes = (
            ClipNote(pitch=60, start_time=0.0, duration=0.25),
            ClipNote(pitch=64, start_time=0.0, duration=0.25),
            ClipNote(pitch=67, start_time=0.25, duration=0.25),
        )
        index = ClipContentIndex(notes, tolerance=1e-3)
        self.assertTrue(index.chord_present((60, 64), 4))
        self.assertFalse(index.chord_present((60, 67), 4))
        self.assertFalse(index.chord_present((), 4))

    def test_model_clip_revision_changes_only_with_content(self):
        controller = FeedbackTestCase()
        controller.make_controller(
            notes=[note(60, 0.0), note(64, 0.25)]
        )
        model = controller.keys.model
        revision = model.clip_revision
        model.reload_clip_state()
        self.assertEqual(model.clip_revision, revision)
        controller.clip.add_new_notes(
            {"notes": [note(67, 0.5)]}
        )
        model.reload_clip_state()
        self.assertGreater(model.clip_revision, revision)
        self.assertEqual(
            [n.pitch for n in model.clip_index.notes_at(2)],
            [67],
        )


class TransportHeartbeatTests(FeedbackTestCase):
    def test_sync_heartbeat_steady_under_jittered_song_time(self):
        import random

        self.make_controller(notes=[note(60, 0.0)])
        self.song.tempo = 120.0
        self.start_clip(0.0)
        self.controller.tick()
        rng = random.Random(11)
        t = 0.0
        fire_times = []
        # Include the initial batch so beat 1's queued pulse is counted.
        for batch in self.surface.button_pulse_appends:
            for pulse in batch:
                if pulse[0] == "sync":
                    fire_times.append(pulse[1] / 1000.0)
        clears = self.surface.button_pulse_clears
        for _ in range(60):  # 3 s at ~20 Hz controller ticks
            self.clock.advance(0.05)
            t += 0.05
            # Live-like coarse reads: current_song_time wobbles +-60 ms.
            self.song.current_song_time = (
                t * 2.0 + rng.uniform(-0.06, 0.06)
            )
            appends = len(self.surface.button_pulse_appends)
            self.controller.tick()
            for batch in self.surface.button_pulse_appends[appends:]:
                for pulse in batch:
                    if pulse[0] == "sync":
                        fire_times.append(t + pulse[1] / 1000.0)
        # One pulse on every beat boundary, within 40 ms, and no more
        # than two per beat (a rebase may re-fire the beat in progress).
        for beat_index in range(1, 7):
            with self.subTest(beat=beat_index):
                boundary = beat_index * 0.5
                hits = [
                    fire
                    for fire in fire_times
                    if abs(fire - boundary) < 0.04
                ]
                self.assertTrue(1 <= len(hits) <= 2, fire_times)
        # No rekey churn: at most a couple of measured-error rebases in
        # 3 s (the pre-fix bug cleared ~15 times per second).
        self.assertLessEqual(
            self.surface.button_pulse_clears - clears, 2
        )

    def test_breathing_locks_to_one_bar_while_playing(self):
        self.make_controller(notes=[note(60, 0.0, 1.0)])
        self.tap("BROWSE")  # enter Steps view
        self.song.tempo = 120.0
        self.start_clip(0.0)
        self.controller.tick()
        # Step 2 is a continuation cell of the 1-beat long note at step 1.
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_MATCHED_LOW,
        )
        for position, expected in (
            (1.0, PadColour.STEP_CONT_MATCHED_MID),
            (2.0, PadColour.STEP_CONT_MATCHED_HIGH),
            (3.75, PadColour.STEP_CONT_MATCHED_LOW),
        ):
            with self.subTest(position=position):
                self.clock.advance(0.25)
                self.clip.playing_position = position
                self.controller.tick()
                self.assertEqual(
                    self.surface.pad_colours[1], expected
                )
        # Transport stopped: the breathing holds static at the lowest
        # level instead of animating a silent clip.
        self.song.stop_playing()
        self.track.clip_slots[0].is_playing = False
        self.controller.tick()
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_MATCHED_LOW,
        )
        self.clock.advance(1.5)
        self.controller.tick()
        self.assertEqual(
            self.surface.pad_colours[1],
            PadColour.STEP_CONT_MATCHED_LOW,
        )
    def test_sync_led_beats_on_the_song_beat_while_playing(self):
        self.make_controller(notes=[note(60, 0.0)])
        self.song.tempo = 120.0
        self.start_clip(0.0)
        self.controller.tick()
        # Base SYNC LED is dim while the heartbeat pulses own the beat.
        self.assertEqual(
            self.surface.button_leds.get("SYNC"), LedState.DIM
        )
        beats = [
            pulse
            for pulse in self.surface.button_pulses
            if pulse[0] == "sync"
        ]
        self.assertTrue(beats)
        for pulse in beats:
            self.assertEqual(pulse[2], 100)
            self.assertEqual(pulse[3], 127)
        self.assertTrue(any(pulse[1] == 0 for pulse in beats))
        self.assertTrue(any(pulse[1] == 500 for pulse in beats))

    def test_sync_heartbeat_stops_and_clears_with_transport(self):
        self.make_controller(notes=[note(60, 0.0)])
        self.start_clip(0.0)
        self.controller.tick()
        self.assertTrue(self.surface.button_pulses)
        self.song.stop_playing()
        self.track.clip_slots[0].is_playing = False
        self.controller.tick()
        self.assertEqual(self.surface.button_pulses, [])
        self.assertGreaterEqual(self.surface.button_pulse_clears, 1)
        self.assertEqual(
            self.surface.button_leds.get("SYNC"), LedState.OFF
        )

    def test_heartbeat_and_layer_blinks_share_queue_without_wiping(self):
        from tests.fakes.live import FakeScene, FakeTrack

        song, track, _device, _params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        other = FakeTrack(
            name="T2", has_midi_input=True, clip_slots_count=4
        )
        song.tracks.append(other)
        song.scenes.extend(
            FakeScene(name="S%d" % index)
            for index in range(len(song.scenes), 4)
        )
        slot = other.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.color = 0x0000FF
        slot.is_triggered = True
        other.fired_slot_index = -2
        song.is_playing = True
        song.current_song_time = 0.25
        self.song = song
        self.track = track
        self.clip = track.clip_slots[0].clip
        self.surface = FakeSurfaceOutput()
        self.clock = FakeClock()
        self.settings = SettingsStore(path=None)
        self.settings.set("VEL", 0)
        self.settings.set("TILT", 0)
        self.settings.set("STRM", 0)
        self.controller = HidController(
            backend=LomLiveBackend(song),
            surface=self.surface,
            log_message=lambda message: None,
            clock=self.clock,
            settings=self.settings,
        )
        self.controller.set_bridge(FakeNoteBridge())
        # Session layer default: blink pads/LEDs + heartbeat buttons all
        # share the queue. Repeated ticks must never wipe each other.
        for _ in range(3):
            self.controller.tick()
        # T2 is lane 2: its queued slot is grid pad 1 (row 0, column 1)
        # and its pending stop blinks bottom LED 2.
        self.assertTrue(
            any(
                pulse[0] == 1 and tuple(pulse[3:6]) == (0, 0, 127)
                for pulse in self.surface.flash_pulses
            )
        )
        self.assertTrue(
            any(
                pulse[0] == 2 and pulse[3] == 127
                for pulse in self.surface.led_pulses
            )
        )
        self.assertTrue(
            any(
                pulse[0] == "sync"
                for pulse in self.surface.button_pulses
            )
        )


class BackendTickCacheTests(FeedbackTestCase):
    def test_steps_tick_resolves_slot_and_mode_once_per_tick(self):
        self.make_controller(
            notes=[note(60, 0.0), note(64, 0.25)],
            backend_class=CountingBackend,
        )
        self.tap("BROWSE")
        backend = self.controller._backend
        self.start_clip(0.0)
        backend.slot_resolves = 0
        backend.mode_resolves = 0
        backend.track_resolves = 0
        self.controller.tick()
        self.assertLessEqual(backend.slot_resolves, 1)
        self.assertLessEqual(backend.mode_resolves, 1)
        self.assertLessEqual(backend.track_resolves, 1)
        # Event-time lookups stay uncached outside periodic ticks.
        backend.slot_resolves = 0
        backend.selected_clip_slot()
        backend.selected_clip_slot()
        self.assertEqual(backend.slot_resolves, 2)

    def test_keys_fast_tick_resolves_slot_once(self):
        self.make_controller(
            notes=[note(60, 0.0), note(64, 0.5)],
            backend_class=CountingBackend,
        )
        self.start_clip(0.0)
        self.controller.tick()
        backend = self.controller._backend
        backend.slot_resolves = 0
        self.clock.advance(0.016)
        self.clip.playing_position = 0.032
        self.controller.tick_keys_notes()
        self.assertLessEqual(backend.slot_resolves, 1)


class StepsFeedbackFoundationTests(FeedbackTestCase):
    def enter_steps(self):
        self.tap("BROWSE")
        self.assertIs(self.handler._active_view(), self.steps)

    def test_playhead_predicts_between_frozen_observations_and_resyncs(self):
        self.make_controller(
            notes=[note(60, 0.0)], chords=False
        )
        self.enter_steps()
        self.start_clip(0.0)
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 1)
        self.clock.advance(0.25)
        # Frozen clip position: monotonic clock predicts 0.5 beat -> step 3.
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 3)
        # A large observed seek still resyncs immediately.
        self.clip.playing_position = 3.0
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 13)

    def test_render_reads_recording_state_once_for_all_pads(self):
        self.make_controller(notes=[note(60, 0.0)])
        self.enter_steps()
        calls = [0]

        def record_state():
            calls[0] += 1
            return False

        self.steps._record_state_active = record_state
        self.steps.invalidate_feedback_cache()
        self.steps.render_pads(self.surface)
        self.assertEqual(calls[0], 1)

    def test_steps_render_cache_skips_unchanged_pads_and_invalidates(self):
        self.make_controller(
            notes=[note(60, 0.0), note(64, 0.25)]
        )
        self.enter_steps()
        self.controller.tick()
        calls = len(self.surface.pad_calls)
        self.steps.render_pads(self.surface)
        self.assertEqual(len(self.surface.pad_calls), calls)
        # SHIFT overlay overwrites the pads; release must repaint all of them.
        self.press("SHIFT")
        self.release("SHIFT")
        self.assertGreater(len(self.surface.pad_calls), calls)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.STEP_OTHER
        )

    def test_playhead_pulse_timing_covers_full_step_at_60hz_helper(self):
        self.make_controller(
            notes=[note(60, 0.0), note(64, 1.0)]
        )
        self.enter_steps()
        self.start_clip(0.0)
        self.controller.tick()
        by_pad = {
            pulse[0]: pulse
            for pulse in self.surface.flash_pulses
            if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
        }
        # Step 1 on pad 0 fires immediately and stays lit for one full
        # 16th step (125 ms at 120 BPM); step 2 follows 125 ms later.
        self.assertIn(0, by_pad)
        self.assertIn(1, by_pad)
        self.assertEqual(by_pad[0][1], 0)
        self.assertEqual(by_pad[0][2], 125)
        self.assertEqual(by_pad[1][1], 125)
        self.assertEqual(by_pad[1][2], 125)

    def test_playhead_pulses_refill_without_duplicates_and_clear_on_stop(self):
        self.make_controller(notes=[note(60, 0.0)])
        self.enter_steps()
        self.start_clip(0.0)
        self.controller.tick()
        first = [
            pulse
            for pulse in self.surface.flash_pulses
            if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
        ]
        self.assertTrue(first)
        self.clock.advance(0.3)
        self.clip.playing_position = 0.6
        self.controller.tick()
        appended = [
            pulse
            for batch in self.surface.flash_pulse_appends
            for pulse in batch
            if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
        ]
        # Every step occurrence was queued exactly once across refills.
        occurrences = [
            (pulse[0], pulse[1]) for pulse in appended
        ]
        self.assertEqual(len(occurrences), len(set(occurrences)))
        # Stopping playback clears scheduled and active pulses.
        self.song.stop_playing()
        self.track.clip_slots[0].is_playing = False
        self.controller.tick()
        self.assertEqual(self.surface.flash_pulses, [])
        self.assertGreaterEqual(self.surface.flash_pulse_clears, 1)

    def test_playhead_seek_rebases_pulse_timing(self):
        self.make_controller(notes=[note(60, 0.0)])
        self.enter_steps()
        self.start_clip(0.0)
        self.controller.tick()
        self.clock.advance(0.5)
        # A two-beat seek past the resync threshold re-anchors the
        # timeline; pulses are cleared and requeued from the new position.
        self.clip.playing_position = 2.0
        self.controller.tick()
        by_pad = {
            pulse[0]: pulse
            for pulse in self.surface.flash_pulses
            if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
        }
        self.assertIn(8, by_pad)  # beat 2.0 = step 9
        self.assertEqual(by_pad[8][1], 0)

    def test_playhead_pulses_retarget_on_manual_page_jump(self):
        self.make_controller(notes=[note(60, 0.0)])
        self.clip.loop_end = 16.0
        self.clip.end_marker = 16.0
        self.enter_steps()
        self.assertEqual(self.steps.sequence_steps, 64)
        self.start_clip(0.0)
        self.controller.tick()
        pads = {
            pulse[0]
            for pulse in self.surface.flash_pulses
            if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
        }
        self.assertTrue(pads)
        self.assertTrue(pads <= set(range(16)))
        # Move the playhead to step 17 (page 2) with page 1 still shown:
        # no yellow pulses target the visible page-1 pads.
        self.clip.playing_position = 4.0
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 17)
        self.assertEqual(
            {
                pulse[0]
                for pulse in self.surface.flash_pulses
                if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
            },
            set(),
        )
        # Jump to page 2: the schedule rebuilds for the page-2 pads and
        # step 17 (local pad 0) pulses immediately.
        self.tap("S2")
        pulses = [
            pulse
            for pulse in self.surface.flash_pulses
            if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
        ]
        self.assertEqual(
            {pulse[0] for pulse in pulses}, set(range(7))
        )
        for pulse in pulses:
            self.assertEqual(pulse[1], pulse[0] * 125)
            self.assertEqual(pulse[2], 125)

    def test_external_clip_note_edit_refreshes_on_content_poll(self):
        self.make_controller(notes=[note(60, 0.0)])
        self.enter_steps()
        self.controller.tick()
        self.assertEqual(self.surface.pad_colours[1], PadColour.OFF)
        self.clip.add_new_notes({"notes": [note(64, 0.25)]})
        self.clock.advance(1.05)
        self.controller.tick()
        self.assertEqual(len(self.keys.model.clip_notes), 2)
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.STEP_OTHER
        )


if __name__ == "__main__":
    unittest.main()
