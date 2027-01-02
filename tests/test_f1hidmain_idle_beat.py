"""Global idle beat readout on the F1 display.

After 5 s without controller input while ``Song.is_playing`` is true, the
display idle value becomes the current song beat as a single right digit
1-4 (left digit blank). Any input, transport stop, transient, error, hold,
transport start or seek suppresses or resets it.
"""

import unittest

from F1HidMain import controller as controller_module
from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import (
    ERROR_CODE_ACTION,
    HidController,
)
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    KnobValue,
    PadPress,
    PadRelease,
)
from F1HidMain.settings import SettingsStore
from F1HidMain.settings_menu import SETTINGS_HOLD_SECONDS
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import FakeTrack
from tests.fakes.surface import FakeNoteBridge
from tests.test_f1hidmain_keys_melodic import (
    CATALOG_BASIC,
    add_clip,
    make_song,
)


NORMAL_IDLE = ("0", "1", False, False)


class FailingStopBackend(LomLiveBackend):
    def stop_playing(self):
        return False


class IdleBeatTestCase(unittest.TestCase):
    def make_controller(
        self, playing=False, backend_class=None, seed_display=True
    ):
        song, track, _device, _params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        add_clip(track, notes=[])
        track.mixer_device.ensure_sends(1)
        song.return_tracks.append(
            FakeTrack(name="Return A", clip_slots_count=0)
        )
        self.song = song
        self.track = track
        self.clock = FakeClock(0.0)
        self.surface = FakeSurfaceOutput()
        self.settings = SettingsStore(path=None)
        self.backend = (
            backend_class(song)
            if backend_class is not None
            else LomLiveBackend(song)
        )
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=lambda message: None,
            clock=self.clock,
            settings=self.settings,
        )
        self.controller.set_bridge(FakeNoteBridge())
        if seed_display:
            # Seed the display so contextual idle values are already
            # eligible before the 5 s beat; cold-start tests pass
            # seed_display=False to prove the beat needs no prior press.
            self.controller.handle(ButtonPress(name="SIZE"))
            self.controller.handle(ButtonRelease(name="SIZE"))
        if playing:
            self.song.is_playing = True
            self.song.current_song_time = 0.0
            self.controller.tick()
        return self.controller

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def advance_and_tick(self, seconds):
        self.clock.advance(seconds)
        self.controller.tick()

    def start_playback(self):
        self.song.is_playing = True
        self.controller.tick()

    def stop_playback(self):
        self.song.is_playing = False
        self.controller.tick()

    def enter_layer(self, layer_index):
        self.press("SHIFT")
        self.controller.handle(PadPress(index=layer_index))
        self.controller.handle(PadRelease(index=layer_index))
        self.release("SHIFT")

    def enter_sequencer(self):
        self.enter_layer(3)

    def enter_steps(self):
        self.enter_sequencer()
        self.tap("BROWSE")

    def enter_settings_menu(self):
        self.enter_sequencer()
        self.press("BROWSE")
        self.clock.advance(SETTINGS_HOLD_SECONDS + 0.01)
        self.controller.tick()
        self.release("BROWSE")

    def display_parts(self):
        display = self.surface.last_display()
        return None if display is None else display[:4]

    def assert_beat(self, digit):
        self.assertEqual(
            self.display_parts(),
            (" ", str(digit), False, False),
        )
        self.assertEqual(
            self.controller.display_value, " %d" % digit
        )

    def assert_not_beat(self):
        self.assertNotEqual(
            (self.display_parts() or ("",))[0], " "
        )


class IdleBeatConstantTests(IdleBeatTestCase):
    def test_timeout_constant_is_five_seconds(self):
        self.assertEqual(
            controller_module.IDLE_BEAT_TIMEOUT_SECONDS, 5.0
        )


class NotIdleBeforeFiveSecondsTests(IdleBeatTestCase):
    def test_session_normal_idle_until_five_seconds_then_beat(self):
        self.make_controller(playing=True)
        self.advance_and_tick(4.9)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_keys_normal_selection_idle_until_five_seconds_then_beat(self):
        self.make_controller()
        self.enter_sequencer()
        self.start_playback()
        self.advance_and_tick(4.9)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_steps_page_idle_until_five_seconds_then_beat(self):
        self.make_controller()
        self.enter_steps()
        self.start_playback()
        self.advance_and_tick(4.9)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(0.1)
        self.assert_beat(1)


class ColdStartBeatTests(IdleBeatTestCase):
    def test_beat_appears_after_five_seconds_with_no_prior_input(self):
        self.make_controller(playing=True, seed_display=False)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(4.9)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_startup_layer_then_idle_then_beat_at_five_seconds(self):
        self.make_controller(playing=True, seed_display=False)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.assertIsNotNone(
            self.controller._display._transient_display_value
        )
        self.advance_and_tick(2.0)
        self.assertIsNone(
            self.controller._display._transient_display_value
        )
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(2.9)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_transport_stop_after_cold_start_beat_restores_session_idle(self):
        self.make_controller(playing=True, seed_display=False)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.stop_playback()
        self.assertEqual(self.display_parts(), NORMAL_IDLE)

    def test_input_after_cold_start_beat_restores_session_idle(self):
        self.make_controller(playing=True, seed_display=False)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.press("TYPE")
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.release("TYPE")
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(4.9)
        self.assert_not_beat()
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_button_input_after_cold_start_beat_shows_interaction_display(
        self,
    ):
        self.make_controller(playing=True, seed_display=False)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.press("QUANT")
        # Record quantization code 116 (SIXTEENTH_TRIPLET) with right dot.
        self.assertEqual(
            self.display_parts(), ("1", "6", False, True)
        )
        self.release("QUANT")


class BeatDisplayTests(IdleBeatTestCase):
    def test_beat_readout_cycles_one_to_four_single_right_digit(self):
        self.make_controller(playing=True)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        for position, digit in (
            (1.0, 2),
            (2.0, 3),
            (3.0, 4),
            (4.0, 1),
        ):
            with self.subTest(position=position):
                self.song.current_song_time = position
                self.controller.tick()
                self.assert_beat(digit)
        # The left digit stays blank: no zero-padded beat code.
        self.assertNotEqual(self.controller.display_value, "01")


class InputResetTests(IdleBeatTestCase):
    def _assert_restarts_timer_after_input(self):
        self.advance_and_tick(4.9)
        self.assert_not_beat()
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_pad_input_restores_display_and_restarts_timer(self):
        self.make_controller(playing=True)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.controller.handle(PadPress(index=0))
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.controller.handle(PadRelease(index=0))
        self._assert_restarts_timer_after_input()

    def test_knob_input_restores_display_and_restarts_timer(self):
        self.make_controller(playing=True)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.controller.handle(KnobValue(index=0, value=8191))
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self._assert_restarts_timer_after_input()

    def test_encoder_input_restores_display_and_restarts_timer(self):
        self.make_controller(playing=True)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self._assert_restarts_timer_after_input()

    def test_button_input_restores_display_and_restarts_timer(self):
        self.make_controller(playing=True)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.controller.handle(ButtonPress(name="QUANT"))
        # Record quantization code 116 (SIXTEENTH_TRIPLET) with right dot.
        self.assertEqual(
            self.display_parts(), ("1", "6", False, True)
        )
        self.controller.handle(ButtonRelease(name="QUANT"))
        self._assert_restarts_timer_after_input()


class GlobalLayersTests(IdleBeatTestCase):
    def test_beat_shows_in_device_layer_when_idle(self):
        self.make_controller()
        self.enter_layer(2)
        self.start_playback()
        self.advance_and_tick(4.9)
        self.assert_not_beat()
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_beat_shows_in_settings_menu_when_idle(self):
        self.make_controller()
        self.enter_settings_menu()
        self.start_playback()
        self.advance_and_tick(4.9)
        self.assert_not_beat()
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_switching_layers_resets_idle_timer(self):
        self.make_controller(playing=True)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.enter_sequencer()
        self.assert_not_beat()
        self.advance_and_tick(4.9)
        self.assert_not_beat()
        self.advance_and_tick(0.1)
        self.assert_beat(1)


class PrecedenceTests(IdleBeatTestCase):
    def test_transient_then_normal_idle_then_beat_at_five_seconds(self):
        self.make_controller(playing=True)
        self.tap("QUANT")
        self.assertEqual(
            self.display_parts(), ("1", "6", False, True)
        )
        self.advance_and_tick(1.9)
        self.assertEqual(
            self.display_parts(), ("1", "6", False, True)
        )
        self.advance_and_tick(0.2)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(2.8)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_error_latch_overrides_beat_until_display_action(self):
        self.make_controller(
            playing=True, backend_class=FailingStopBackend
        )
        self.tap("SYNC")
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_ACTION
        )
        self.advance_and_tick(2.1)
        self.assertEqual(
            self.controller.display_value, ERROR_CODE_ACTION
        )
        self.assertEqual(
            self.display_parts(), ("9", "5", False, False)
        )
        self.advance_and_tick(2.9)
        self.assertEqual(
            self.controller.display_value, ERROR_CODE_ACTION
        )
        self.assertEqual(
            self.display_parts(), ("9", "5", False, False)
        )
        self.tap("QUANT")
        self.assertIsNone(self.controller._display.error_code)
        self.assertEqual(
            self.display_parts(), ("1", "6", False, True)
        )
        self.advance_and_tick(2.1)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(2.9)
        self.assert_beat(1)

    def test_held_pad_suppresses_beat_and_delays_after_release(self):
        self.make_controller(playing=True)
        self.controller.handle(PadPress(index=0))
        self.advance_and_tick(6.0)
        self.assert_not_beat()
        self.controller.handle(PadRelease(index=0))
        self.advance_and_tick(4.9)
        self.assert_not_beat()
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_held_button_suppresses_beat_and_delays_after_release(self):
        self.make_controller(playing=True)
        self.press("BROWSE")
        self.advance_and_tick(6.0)
        self.assert_not_beat()
        self.release("BROWSE")
        self.advance_and_tick(4.9)
        self.assert_not_beat()
        self.advance_and_tick(0.1)
        self.assert_beat(1)


class TransportTests(IdleBeatTestCase):
    def test_stopped_transport_never_shows_beat(self):
        self.make_controller()
        self.advance_and_tick(10.0)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.assert_not_beat()

    def test_transport_start_resets_five_second_timer(self):
        self.make_controller()
        self.advance_and_tick(10.0)
        self.start_playback()
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(4.9)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(0.1)
        self.assert_beat(1)

    def test_transport_stop_immediately_removes_beat(self):
        self.make_controller(playing=True)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.stop_playback()
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(10.0)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)


class SeekTests(IdleBeatTestCase):
    def test_seek_resets_five_second_timer(self):
        self.make_controller(playing=True)
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        self.song.current_song_time = 9.0
        self.controller.tick()
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(4.9)
        self.assertEqual(self.display_parts(), NORMAL_IDLE)
        self.advance_and_tick(0.1)
        self.assert_beat(2)

    def test_normal_song_time_jitter_does_not_reset_timer(self):
        self.make_controller(playing=True)
        self.song.tempo = 120.0
        self.advance_and_tick(5.0)
        self.assert_beat(1)
        elapsed = 0.0
        for step in range(12):
            self.clock.advance(0.05)
            elapsed += 0.05
            jitter = 0.04 if step % 2 == 0 else -0.04
            self.song.current_song_time = elapsed * 2.0 + jitter
            self.controller.tick()
            # The beat stays visible: jitter never resets the quiet timer.
            self.assertEqual(self.display_parts()[0], " ")
        # 1.2 beats into the bar at stable idle: beat 2, not a reset.
        self.assert_beat(2)


if __name__ == "__main__":
    unittest.main()
