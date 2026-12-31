"""S1-S4 bottom LED ownership regression tests for F1HidMain.

The bottom S LEDs are owned by the active layer's bottom-LED renderer.
Pressing an S modifier must not also address the same physical LED through
the top-button ``btn sN`` command, because ``F1HidSurface`` caches button
and bottom commands separately and the two caches can otherwise disagree.
"""

import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import HidController
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    PadPress,
)
from F1HidMain.feedback import LedState
from F1HidMain.helper_client import F1HidSurface
from F1HidMain.settings import SettingsStore
from tests.fakes.f1hid import FakeClock, FakeHidHelper, FakeSurfaceOutput
from tests.fakes.live import (
    FakeDevice,
    FakeDeviceParameter,
    FakeSong,
    FakeTrack,
)


def make_melodic_song(clip_length=None):
    parameters = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(8)
    ]
    device = FakeDevice(name="Drift", parameters=parameters)
    track = FakeTrack(name="Synth", devices=[device], clip_slots_count=1)
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=0,
        scale_name="Major",
        scale_intervals=(0, 2, 4, 5, 7, 9, 11),
    )
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
    return song, track


def quiet_settings():
    settings = SettingsStore(path=None)
    settings.set("VEL", 0)
    settings.set("TILT", 0)
    settings.set("STRM", 0)
    return settings


class SButtonLedTestCase(unittest.TestCase):
    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def pad_tap(self, index):
        self.controller.handle(PadPress(index=index))

    def encoder(self, delta):
        self.controller.handle(EncoderDelta(delta=delta))

    def enter_sequencer(self):
        self.press("SHIFT")
        self.pad_tap(3)
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "SEQUENCER")

    def bottom_commands(self, index):
        prefix = "bottom %d " % index
        return [
            line for line in self.helper.lines if line.startswith(prefix)
        ]


class HardwareCommandStreamTests(SButtonLedTestCase):
    def make_hardware_controller(self, clip_length=None):
        song, _track = make_melodic_song(clip_length=clip_length)
        self.helper = FakeHidHelper("/fake/f1-hid-helper")
        self.helper.running = True
        self.surface = F1HidSurface(self.helper)
        self.controller = HidController(
            backend=LomLiveBackend(song),
            surface=self.surface,
            log_message=lambda message: None,
            clock=FakeClock(),
            settings=quiet_settings(),
        )

    def test_keys_s3_emits_bottom_led_commands_and_no_btn_s_command(self):
        self.make_hardware_controller()
        self.enter_sequencer()

        self.press("S3")
        self.assertIn("bottom 3 127 127", self.helper.lines)
        self.release("S3")
        self.assertEqual(self.bottom_commands(3)[-1], "bottom 3 0 0")
        for token in ("s1", "s3", "s4"):
            self.assertFalse(
                any(
                    line.startswith("btn %s " % token)
                    for line in self.helper.lines
                ),
                "unexpected btn %s command in %r"
                % (token, self.helper.lines),
            )

    def test_keys_s4_command_stream_and_switch_to_steps_keeps_off(self):
        self.make_hardware_controller(clip_length=12.0)
        self.enter_sequencer()

        self.press("S3")
        self.assertIn("bottom 3 127 127", self.helper.lines)
        self.release("S3")
        self.assertEqual(self.bottom_commands(3)[-1], "bottom 3 0 0")
        self.press("S4")
        self.assertIn("bottom 4 127 127", self.helper.lines)
        self.release("S4")
        self.assertEqual(self.bottom_commands(4)[-1], "bottom 4 0 0")

        # Switching Keys -> Steps while stopped must not relight S3/S4 or
        # address the physical bottom LEDs via btn sN.
        self.tap("BROWSE")
        self.assertEqual(self.bottom_commands(3)[-1], "bottom 3 0 0")
        self.assertEqual(self.bottom_commands(4)[-1], "bottom 4 0 0")
        for token in ("s1", "s3", "s4"):
            self.assertFalse(
                any(
                    line.startswith("btn %s " % token)
                    for line in self.helper.lines
                ),
                "unexpected btn %s command in %r"
                % (token, self.helper.lines),
            )

    def test_steps_held_s3_lights_bottom_3_and_release_restores(self):
        self.make_hardware_controller(clip_length=12.0)
        self.enter_sequencer()
        self.tap("BROWSE")

        self.press("S3")
        self.assertIn("bottom 3 127 127", self.helper.lines)
        self.release("S3")
        self.assertEqual(self.bottom_commands(3)[-1], "bottom 3 0 0")
        self.assertFalse(
            any(
                line.startswith("btn s3 ") for line in self.helper.lines
            ),
            "unexpected btn s3 command in %r" % (self.helper.lines,),
        )


class FakeSurfaceSButtonLedTests(SButtonLedTestCase):
    def make_controller(self, clip_length=None):
        song, _track = make_melodic_song(clip_length=clip_length)
        self.surface = FakeSurfaceOutput()
        self.clock = FakeClock()
        self.controller = HidController(
            backend=LomLiveBackend(song),
            surface=self.surface,
            log_message=lambda message: None,
            clock=self.clock,
            settings=quiet_settings(),
        )

    def test_keys_held_s3_and_s4_bottom_leds_bright_then_off(self):
        self.make_controller()
        self.enter_sequencer()

        for name, index in (("S3", 3), ("S4", 4)):
            self.press(name)
            self.assertEqual(
                self.surface.bottom_leds[index],
                (LedState.BRIGHT, LedState.BRIGHT),
            )
            self.release(name)
            self.assertEqual(
                self.surface.bottom_leds[index],
                (LedState.OFF, LedState.OFF),
            )
        for name in ("S1", "S3", "S4"):
            self.assertNotIn(name, self.surface.button_leds)

    def test_keys_held_s1_returns_to_formula_led_state(self):
        self.make_controller()
        self.enter_sequencer()
        self.tap("TYPE")  # enter Chords Keys where S1 cycles formulas

        # Default Triad is not extended: held S1 is bright, then off after a
        # consumed release that leaves the formula unchanged.
        self.press("S1")
        self.assertEqual(
            self.surface.bottom_leds[1],
            (LedState.BRIGHT, LedState.BRIGHT),
        )
        self.encoder(1)
        self.release("S1")
        self.assertEqual(
            self.surface.bottom_leds[1],
            (LedState.OFF, LedState.OFF),
        )

        # Extended formula: held S1 is bright and stays bright after release.
        self.tap("S1")  # Triad -> Seventh (extended)
        self.assertEqual(
            self.surface.bottom_leds[1],
            (LedState.BRIGHT, LedState.BRIGHT),
        )
        self.press("S1")
        self.assertEqual(
            self.surface.bottom_leds[1],
            (LedState.BRIGHT, LedState.BRIGHT),
        )
        self.encoder(1)
        self.release("S1")
        self.assertEqual(
            self.surface.bottom_leds[1],
            (LedState.BRIGHT, LedState.BRIGHT),
        )

    def test_keys_to_steps_while_stopped_leaves_s3_s4_off(self):
        self.make_controller(clip_length=12.0)
        self.enter_sequencer()
        self.tap("S3")
        self.tap("S4")
        self.tap("BROWSE")
        self.assertEqual(
            self.controller._handlers["SEQUENCER"].mode, "STEPS"
        )
        for index in (3, 4):
            self.assertEqual(
                self.surface.bottom_leds[index],
                (LedState.OFF, LedState.OFF),
            )
        for name in ("S1", "S3", "S4"):
            self.assertNotIn(name, self.surface.button_leds)

    def test_shift_layer_switch_after_held_s3_leaves_no_stale_bottom_led(self):
        self.make_controller()
        self.enter_sequencer()
        self.press("S3")
        self.assertEqual(
            self.surface.bottom_leds[3],
            (LedState.BRIGHT, LedState.BRIGHT),
        )
        self.press("SHIFT")
        self.assertEqual(
            self.surface.bottom_leds[3],
            (LedState.OFF, LedState.OFF),
        )
        self.pad_tap(0)  # switch Keys -> Session while SHIFT is open
        self.release("SHIFT")
        self.release("S3")
        for index in (1, 2, 3, 4):
            self.assertEqual(
                self.surface.bottom_leds[index],
                (LedState.OFF, LedState.OFF),
            )


if __name__ == "__main__":
    unittest.main()
