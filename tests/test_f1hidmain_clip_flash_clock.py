"""Clip playback flash timing under stale/stepped clip position updates.

The F1 helper renders short 50 ms note flashes from scheduled pulse delays.
Live's clip playing position can stay frozen for a while or update only on
coarse callbacks, so the Python scheduler must advance the playback timeline
from the monotonic clock between observations instead of rescheduling future
notes from a stale position until ``pulsereplace`` clears them again.
"""

import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import HidController
from F1HidMain.events import ButtonPress, PadPress, ButtonRelease
from F1HidMain.playback import ClipPlaybackTracker
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.surface import FakeNoteBridge
from tests.test_f1hidmain_keys_melodic import (
    CATALOG_BASIC,
    add_clip,
    make_song,
)

SCALE_PITCHES = [
    60, 62, 64, 65, 67, 69, 71, 72,
    74, 76, 77, 79, 81, 83, 84, 86,
]
TICK_SECONDS = 0.016
TEMPO = 120.0
LOOP_BEATS = 4.0
LOOP_SECONDS = LOOP_BEATS * 60.0 / TEMPO


class SimulatedPulseSurface(FakeSurfaceOutput):
    """Fake surface that models helper pulse replacement and expiry."""

    def __init__(self, clock):
        super().__init__()
        self._clock = clock
        self._pulses = []
        self.active_samples = []

    def schedule_flash_pulses(self, pulses):
        now = self._clock()
        self._pulses = [
            pulse for pulse in self._pulses
            if pulse[0] <= now < pulse[1]
        ]
        for pad, delay_ms, duration_ms, red, green, blue in pulses:
            start = now + delay_ms / 1000.0
            end = start + duration_ms / 1000.0
            self._pulses.append((start, end, pad))
        self.flash_pulses = list(pulses)
        self.flash_pulse_schedules.append(list(pulses))
        return True

    def sample(self):
        now = self._clock()
        self.active_samples.append((
            now,
            [pad for start, end, pad in self._pulses if start <= now < end],
        ))


class ClipPlaybackTrackerTests(unittest.TestCase):
    KEY = ("clip", True, 4.0, 0.0, TEMPO)

    def test_frozen_observation_predicts_forward_with_monotonic_clock(self):
        tracker = ClipPlaybackTracker()
        self.assertEqual(
            tracker.advance(self.KEY, 0.0, 0.0, TEMPO, 4.0, True), 0.0
        )
        # 0.5 s at 120 BPM = 1 beat; the stale observation stays at 0.
        self.assertAlmostEqual(
            tracker.advance(self.KEY, 0.0, 0.5, TEMPO, 4.0, True),
            1.0,
            delta=1e-6,
        )
        self.assertAlmostEqual(
            tracker.advance(self.KEY, 0.0, 1.0, TEMPO, 4.0, True),
            2.0,
            delta=1e-6,
        )

    def test_coarse_observation_catchup_does_not_jump_timeline(self):
        tracker = ClipPlaybackTracker()
        tracker.advance(self.KEY, 0.0, 0.0, TEMPO, 4.0, True)
        # 0.4 s later predicted position is 0.8 beats; the observation
        # catches up to it without a discontinuity.
        self.assertAlmostEqual(
            tracker.advance(self.KEY, 0.8, 0.4, TEMPO, 4.0, True),
            0.8,
            delta=1e-6,
        )

    def test_seek_jump_resyncs_to_observation(self):
        tracker = ClipPlaybackTracker()
        tracker.advance(self.KEY, 0.0, 0.0, TEMPO, 4.0, True)
        # A two-beat seek must not be smoothed away.
        self.assertAlmostEqual(
            tracker.advance(self.KEY, 2.5, 0.1, TEMPO, 4.0, True),
            2.5,
            delta=1e-6,
        )
        self.assertAlmostEqual(
            tracker.advance(self.KEY, 2.5, 0.2, TEMPO, 4.0, True),
            2.7,
            delta=1e-6,
        )

    def test_loop_wrap_and_key_reset(self):
        tracker = ClipPlaybackTracker()
        tracker.advance(self.KEY, 3.5, 0.0, TEMPO, 4.0, True)
        self.assertAlmostEqual(
            tracker.advance(self.KEY, 3.5, 0.5, TEMPO, 4.0, True),
            0.5,
            delta=1e-6,
        )
        changed = ("other", True, 4.0, 0.0, TEMPO)
        self.assertAlmostEqual(
            tracker.advance(changed, 1.0, 1.0, TEMPO, 4.0, True),
            1.0,
            delta=1e-6,
        )

    def test_non_looping_clip_returns_none_past_end(self):
        key = ("clip", False, 4.0, 0.0, TEMPO)
        tracker = ClipPlaybackTracker()
        tracker.advance(key, 3.0, 0.0, TEMPO, 4.0, False)
        self.assertIsNone(
            tracker.advance(key, 3.0, 2.0, TEMPO, 4.0, False)
        )


class ClipFlashTimingTests(unittest.TestCase):
    def _run_clip(self, observation_at):
        clock = FakeClock()
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        notes = [
            {
                "pitch": SCALE_PITCHES[index + 1],
                "start_time": index * 0.25,
                "duration": 0.1,
                "velocity": 100,
            }
            for index in range(15)
        ]
        clip = add_clip(track, notes=notes)
        surface = SimulatedPulseSurface(clock)
        backend = LomLiveBackend(song)
        controller = HidController(
            backend=backend,
            surface=surface,
            log_message=lambda message: None,
            clock=clock,
        )
        controller.set_bridge(FakeNoteBridge())
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=3))
        controller.handle(ButtonRelease(name="SHIFT"))
        slot = track.clip_slots[0]
        song.start_playing()
        slot.is_playing = True
        keys = [
            handler._keys
            for handler in controller._handlers.values()
            if hasattr(handler, "_keys")
        ][0]
        visible = keys._visible_pitch_pads()
        # Run two full loops at the fast Keys tick rate.
        steps = int((2 * LOOP_SECONDS) / TICK_SECONDS)
        for step in range(steps + 1):
            now = step * TICK_SECONDS
            if step:
                clock.advance(TICK_SECONDS)
            clip.playing_position = observation_at(now)
            controller.tick_keys_notes()
            surface.sample()
        missed = []
        for loop in range(2):
            for index in range(15):
                onset = loop * LOOP_SECONDS + index * 0.25 * (
                    60.0 / TEMPO
                )
                pad = visible.get(SCALE_PITCHES[index + 1])
                found = any(
                    onset - 0.002 <= sample_at <= onset + 0.07
                    and pad in active
                    for sample_at, active in surface.active_samples
                )
                if not found:
                    missed.append((round(onset, 3), pad))
        return missed

    def test_coarse_position_updates_keep_all_note_flashes(self):
        def observation_at(now):
            # Live-like coarse update every 200 ms (stepped position).
            return ((now // 0.2) * 0.2 / 0.5) % LOOP_BEATS

        self.assertEqual(self._run_clip(observation_at), [])

    def test_position_freeze_for_two_beats_keeps_all_note_flashes(self):
        def observation_at(now):
            if now < 1.0:
                return 0.0
            return (now / 0.5) % LOOP_BEATS

        self.assertEqual(self._run_clip(observation_at), [])


if __name__ == "__main__":
    unittest.main()
