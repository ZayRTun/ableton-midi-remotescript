"""Global SHIFT overlay tests: device targets and parameter banks.

Covers the SHIFT overlay layout across all layers, device-target assignment,
selection, two-second hold clearing, bank selection (up to eight banks),
Miss key/fader device-control mode in Session/Mixer, SHIFT priority over a
held step, and stale target cleanup.
"""

import json
import os
import tempfile
import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import (
    NO_BANK_SLOT_MESSAGE,
    NO_DEVICE_TO_LOCK_MESSAGE,
    TARGET_CLEAR_HOLD_SECONDS,
    TARGET_STALE_MESSAGE_TEMPLATE,
    HidController,
)
from F1HidMain.device_controls import NO_CONTEXT_DEVICE_MESSAGE
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
    Refresh,
)
from F1HidMain.feedback import LedState, PadColour
from F1HidMain.target_store import DeviceTargetStore
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import (
    FakeDevice,
    FakeDeviceParameter,
    FakeSong,
    FakeTrack,
)


def make_track(name, device_name, parameter_count=8):
    parameters = [
        FakeDeviceParameter(
            name="%s P%d" % (device_name, index),
            value=0.5,
            min=0.0,
            max=1.0,
        )
        for index in range(parameter_count)
    ]
    device = FakeDevice(name=device_name, parameters=parameters)
    track = FakeTrack(
        name=name,
        devices=[device],
        clip_slots_count=1,
    )
    track.view.selected_device = device
    return track, device, parameters


class ShiftOverlayTestCase(unittest.TestCase):
    def make_controller(
        self,
        tracks,
        selected_track=None,
        send_count=0,
        target_store=None,
        set_name="",
    ):
        self.tracks = list(tracks)
        for track in self.tracks:
            if track.view.selected_device is None and track.devices:
                track.view.selected_device = track.devices[0]
        return_tracks = [
            FakeTrack(name="Return %d" % (index + 1), clip_slots_count=0)
            for index in range(send_count)
        ]
        self.song = FakeSong(
            tracks=self.tracks,
            return_tracks=return_tracks,
            set_name=set_name,
        )
        if selected_track is not None:
            self.song.select_track(selected_track)
        elif self.tracks:
            self.song.select_track(self.tracks[0])
        self.surface = FakeSurfaceOutput()
        self.clock = FakeClock()
        self.logs = []
        self.backend = LomLiveBackend(self.song)
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
            target_store=target_store,
        )
        return self.controller

    def make_store(self, directory):
        return DeviceTargetStore(
            path=os.path.join(directory, "device_targets.json")
        )

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def pad_press(self, index):
        self.controller.handle(PadPress(index=index))

    def pad_release(self, index):
        self.controller.handle(PadRelease(index=index))

    def pad_tap(self, index):
        self.pad_press(index)
        self.pad_release(index)

    def knob(self, index, value):
        self.controller.handle(KnobValue(index=index, value=value))

    def fader(self, index, value):
        self.controller.handle(FaderValue(index=index, value=value))

    def knob_cc(self, index, cc):
        self.knob(index, cc << 7)

    def fader_cc(self, index, cc):
        self.fader(index, cc << 7)

    def tick(self, seconds=0.0):
        if seconds:
            self.clock.advance(seconds)
        self.controller.tick()

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def select_layer(self, layer_index):
        self.press("SHIFT")
        self.pad_press(layer_index)
        self.pad_release(layer_index)
        self.release("SHIFT")

    def enter_sequencer_keys(self):
        self.select_layer(3)
        self.assertEqual(self.controller.active_layer, "SEQUENCER")

    def enter_sequencer_steps(self):
        self.enter_sequencer_keys()
        self.tap("BROWSE")


class ShiftOverlayLayoutTests(ShiftOverlayTestCase):
    def test_overlay_shows_layers_targets_and_banks_in_every_layer(self):
        track, _device, _params = make_track(
            "Track 1", "Device A", parameter_count=16
        )
        self.make_controller([track])
        for layer_index, layer in enumerate(
            ("SESSION", "MIXER", "DEVICE", "SEQUENCER")
        ):
            if self.controller.active_layer != layer:
                self.select_layer(layer_index)
            self.press("SHIFT")
            # Top row layer pads.
            for index in range(4):
                if index == layer_index:
                    expected = {
                        "SESSION": PadColour.LAYER_SESSION,
                        "MIXER": PadColour.LAYER_MIXER,
                        "DEVICE": PadColour.LAYER_DEVICE,
                        "SEQUENCER": PadColour.LAYER_SEQUENCER,
                    }[layer]
                else:
                    expected = {
                        "SESSION": PadColour.LAYER_SESSION_DIM,
                        "MIXER": PadColour.LAYER_MIXER_DIM,
                        "DEVICE": PadColour.LAYER_DEVICE_DIM,
                        "SEQUENCER": PadColour.LAYER_SEQUENCER_DIM,
                    }[("SESSION", "MIXER", "DEVICE", "SEQUENCER")[index]]
                self.assertEqual(
                    self.surface.pad_colours[index],
                    expected,
                    "%s layer pad %d" % (layer, index),
                )
            # Second row: four empty target slots.
            for index in range(4, 8):
                self.assertEqual(
                    self.surface.pad_colours[index],
                    PadColour.OFF,
                    "%s target pad %d" % (layer, index),
                )
            # Bottom two rows: bank 1 selected, bank 2 populated, rest off.
            self.assertEqual(
                self.surface.pad_colours[8], PadColour.WHITE
            )
            self.assertEqual(
                self.surface.pad_colours[9], PadColour.DEVICE_BANK_DIM
            )
            for index in range(10, 16):
                self.assertEqual(
                    self.surface.pad_colours[index],
                    PadColour.OFF,
                    "%s bank pad %d" % (layer, index),
                )
            self.release("SHIFT")

    def test_overlay_bank_rows_are_off_without_a_context_device(self):
        track = FakeTrack(name="Empty", devices=[], clip_slots_count=1)
        self.make_controller([track])
        self.press("SHIFT")
        for index in range(4, 16):
            self.assertEqual(
                self.surface.pad_colours[index], PadColour.OFF
            )

    def test_bank_overlay_exposes_first_eight_banks_only(self):
        track, _device, _params = make_track(
            "Track 1", "Big Device", parameter_count=80
        )
        self.make_controller([track])
        self.press("SHIFT")
        for index in range(8, 16):
            self.assertEqual(
                self.surface.pad_colours[index],
                PadColour.WHITE if index == 8 else PadColour.DEVICE_BANK_DIM,
            )
        # Pad 15 selects bank 8.
        self.pad_press(15)
        self.pad_release(15)
        self.assertEqual(self.controller._device_controls.bank_number, 8)
        self.assertEqual(self.surface.pad_colours[15], PadColour.WHITE)
        self.assertIn(
            "Parameter bank 8/10", self.last_status()
        )
        self.release("SHIFT")


class DeviceTargetTests(ShiftOverlayTestCase):
    def test_empty_slot_locks_live_device_and_bank_rows_follow_target(self):
        track_a, device_a, _params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, device_b, _params_b = make_track(
            "Track B", "Device B", parameter_count=16
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.enter_sequencer_keys()

        self.press("SHIFT")
        self.pad_press(4)  # target slot 1
        self.pad_release(4)
        self.assertEqual(self.surface.pad_colours[4], PadColour.WHITE)
        targets = self.controller.device_targets
        self.assertEqual(targets.active_index, 0)
        self.assertIs(targets.slot(0).track, track_a)
        self.assertIs(targets.slot(0).device, device_a)
        self.assertIn("Device target 1 locked", self.last_status())
        # Target A has one bank.
        self.assertEqual(self.surface.pad_colours[8], PadColour.WHITE)
        for index in range(9, 16):
            self.assertEqual(self.surface.pad_colours[index], PadColour.OFF)
        self.release("SHIFT")

        # Select Track B in Live while Target A remains active, then lock B
        # into empty target slot 2: capture follows Live's current device.
        self.song.select_track(track_b)
        self.controller.handle(Refresh())
        self.press("SHIFT")
        self.pad_press(5)
        self.pad_release(5)
        self.assertEqual(targets.active_index, 1)
        self.assertIs(targets.slot(1).device, device_b)
        self.assertIs(targets.slot(0).device, device_a)
        self.assertEqual(self.surface.pad_colours[5], PadColour.WHITE)
        self.assertEqual(self.surface.pad_colours[4], PadColour.DEVICE_SLOT_DIM)
        # Target B has two banks and is now selected.
        self.assertEqual(self.surface.pad_colours[8], PadColour.WHITE)
        self.assertEqual(self.surface.pad_colours[9], PadColour.DEVICE_BANK_DIM)
        self.release("SHIFT")

        # Select bank 2 for Target B, then jump back to Target A and check
        # remembered banks.
        self.press("SHIFT")
        self.pad_press(9)
        self.pad_release(9)
        self.assertEqual(self.controller._device_controls.bank_number, 2)
        self.pad_press(4)
        self.pad_release(4)
        self.assertEqual(targets.active_index, 0)
        self.assertEqual(self.controller._device_controls.bank_number, 1)
        self.assertEqual(self.surface.pad_colours[9], PadColour.OFF)
        self.pad_press(5)
        self.pad_release(5)
        self.assertEqual(targets.active_index, 1)
        self.assertEqual(self.controller._device_controls.bank_number, 2)
        self.release("SHIFT")

    def test_target_device_controls_kf_without_changing_live_selection(self):
        track_a, _device_a, params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.enter_sequencer_keys()
        # Lock Target A then select Track B in Live.
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        self.song.select_track(track_b)
        self.controller.handle(Refresh())

        # K1 controls the locked Device A, not selected-track Device B.
        self.knob(0, 8191)
        self.knob(0, 16383)
        self.assertGreater(params_a[0].value, 0.95)
        self.assertAlmostEqual(params_b[0].value, 0.5)
        self.assertIs(self.song.view.selected_track, track_b)

        # F1 controls parameter 5 of the locked device.
        self.fader(0, 8191)
        self.fader(0, 16383)
        self.assertGreater(params_a[4].value, 0.95)
        self.assertAlmostEqual(params_b[4].value, 0.5)

    def test_target_clear_hold_two_seconds_and_fallback(self):
        track_a, device_a, _params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, device_b, _params_b = make_track(
            "Track B", "Device B", parameter_count=16
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.enter_sequencer_keys()
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.pad_press(5)
        self.pad_release(5)
        # Target B active; clear inactive Target A via two-second hold.
        self.pad_press(4)
        self.tick(TARGET_CLEAR_HOLD_SECONDS + 0.1)
        targets = self.controller.device_targets
        self.assertIsNone(targets.slot(0))
        self.assertEqual(targets.active_index, 1)
        self.assertIn("Device target 1 cleared", self.last_status())
        self.pad_release(4)
        self.assertEqual(targets.active_index, 1)

        # Clear the active Target B: falls back to Live's current device.
        self.pad_press(5)
        self.tick(TARGET_CLEAR_HOLD_SECONDS + 0.1)
        self.assertIsNone(targets.slot(1))
        self.assertIsNone(targets.active_index)
        self.assertFalse(self.controller._device_controls.has_target_override)
        self.pad_release(5)
        # Overlay now shows live selected Track A's one bank.
        self.assertEqual(self.surface.pad_colours[8], PadColour.WHITE)
        self.assertEqual(self.surface.pad_colours[9], PadColour.OFF)
        self.release("SHIFT")

    def test_target_display_shows_track_number_not_slot_number(self):
        track_a, _device_a, _params_a = make_track(
            "Track 1", "Device A", parameter_count=8
        )
        track_b, _device_b, _params_b = make_track(
            "Track 2", "Device B", parameter_count=8
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.enter_sequencer_keys()
        self.press("SHIFT")
        # Lock Track 1 into target slot 2: display shows track 1, not slot 2.
        self.pad_press(5)
        self.pad_release(5)
        self.assertEqual(self.controller.display_value, 1)
        self.release("SHIFT")
        # Switch to Track 2 and lock it into target slot 1.
        self.song.select_track(track_b)
        self.controller.handle(Refresh())
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.assertEqual(self.controller.display_value, 2)
        # Selecting Track 1's stored target shows track 1 again.
        self.pad_press(5)
        self.pad_release(5)
        self.assertEqual(self.controller.display_value, 1)
        # Unselecting returns to the current Live track (Track 2, display 2).
        self.pad_press(5)
        self.pad_release(5)
        self.assertEqual(self.controller.display_value, 2)
        self.release("SHIFT")

    def test_short_press_active_target_unselects_and_keeps_slot(self):
        track_a, device_a, params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, params_b = make_track(
            "Track B", "Device B", parameter_count=16
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.enter_sequencer_keys()
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.assertEqual(self.controller.device_targets.active_index, 0)
        self.release("SHIFT")
        # Move Live selection to Track B while Target A stays locked.
        self.song.select_track(track_b)
        self.controller.handle(Refresh())
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        targets = self.controller.device_targets
        self.assertIsNone(targets.active_index)
        self.assertIs(targets.slot(0).device, device_a)
        self.assertIn("unselected", self.last_status())
        self.assertEqual(self.surface.pad_colours[4], PadColour.DEVICE_SLOT_DIM)
        self.assertFalse(self.controller._device_controls.has_target_override)
        # Overlay bank rows now show current selected Track B's two banks.
        self.assertEqual(self.surface.pad_colours[8], PadColour.WHITE)
        self.assertEqual(self.surface.pad_colours[9], PadColour.DEVICE_BANK_DIM)
        self.release("SHIFT")
        # K/F now control current Track B device, not the stored target.
        self.knob(0, 8191)
        self.knob(0, 16383)
        self.assertGreater(params_b[0].value, 0.95)
        self.assertAlmostEqual(params_a[0].value, 0.5)
        # Pressing the stored target pad again re-selects Target A.
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.assertEqual(targets.active_index, 0)
        self.assertIs(self.controller._device_controls.context_device, device_a)
        self.release("SHIFT")

    def test_target_hold_short_release_selects_not_clears(self):
        track_a, device_a, _params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, device_b, _params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.enter_sequencer_keys()
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.pad_press(5)
        self.pad_release(5)
        self.assertEqual(self.controller.device_targets.active_index, 1)
        self.pad_press(4)
        self.tick(0.5)
        self.pad_release(4)
        self.assertEqual(self.controller.device_targets.active_index, 0)
        self.assertIs(self.controller.device_targets.slot(0).device, device_a)
        self.release("SHIFT")

    def test_clearing_target_in_session_device_mode_uses_current_device(self):
        track_a, _device_a, params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        self.song.select_track(track_b)
        # Clearing active target while in Session device mode keeps device
        # control mode active and now follows Live's current device.
        self.press("SHIFT")
        self.pad_press(4)
        self.tick(TARGET_CLEAR_HOLD_SECONDS + 0.1)
        self.pad_release(4)
        self.assertIsNone(self.controller.device_targets.active_index)
        self.assertIsNone(self.controller.device_targets.slot(0))
        self.release("SHIFT")
        params_a[0].value = 0.5
        params_b[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params_b[0].value, 0.95)
        self.assertAlmostEqual(params_a[0].value, 0.5)

    def test_stale_target_clears_with_error_status(self):
        track_a, _device_a, _params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        self.make_controller([track_a], selected_track=track_a)
        self.enter_sequencer_keys()
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        # Device disappears from the track.
        track_a.devices = []
        track_a.view.selected_device = None
        self.press("SHIFT")
        self.assertIsNone(self.controller.device_targets.slot(0))
        self.assertIsNone(self.controller.device_targets.active_index)
        self.assertFalse(self.controller._device_controls.has_target_override)
        self.assertEqual(
            self.last_status(), TARGET_STALE_MESSAGE_TEMPLATE % 1
        )
        self.release("SHIFT")

    def test_device_pad_selection_clears_active_target(self):
        dev_a = FakeDevice(
            name="Device A",
            parameters=[
                FakeDeviceParameter(name="A P%d" % i, value=0.5)
                for i in range(8)
            ],
        )
        dev_b = FakeDevice(
            name="Device B",
            parameters=[
                FakeDeviceParameter(name="B P%d" % i, value=0.5)
                for i in range(8)
            ],
        )
        track = FakeTrack(
            name="Track", devices=[dev_a, dev_b], clip_slots_count=1
        )
        track.view.selected_device = dev_a
        self.make_controller([track], selected_track=track)
        self.select_layer(2)  # Device layer
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.assertEqual(self.controller.device_targets.active_index, 0)
        self.release("SHIFT")
        self.pad_tap(1)  # select Device B on the selected track
        self.assertIsNone(self.controller.device_targets.active_index)
        self.assertIsNone(self.controller.device_targets.slot(0))
        self.assertIs(track.view.selected_device, dev_b)

    def test_bank_selection_without_device_and_beyond_bank_count(self):
        track, _device, _params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track)
        self.press("SHIFT")
        self.pad_press(9)  # bank 2 does not exist
        self.pad_release(9)
        self.assertEqual(self.last_status(), NO_BANK_SLOT_MESSAGE)
        self.assertEqual(self.controller._device_controls.bank_number, 1)
        # Pressing a bank pad on a track with no device reports missing
        # context without changing anything.
        self.release("SHIFT")
        empty = FakeTrack(name="Empty", devices=[], clip_slots_count=1)
        self.song.tracks.append(empty)
        self.song.select_track(empty)
        self.tracks.append(empty)
        self.press("SHIFT")
        self.pad_press(8)
        self.pad_release(8)
        self.assertEqual(self.last_status(), NO_CONTEXT_DEVICE_MESSAGE)
        self.release("SHIFT")


class SessionMixerDeviceModeTests(ShiftOverlayTestCase):
    def test_session_target_selection_enters_and_layer_pad_toggles_device_control_mode(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=16
        )
        self.make_controller([track], selected_track=track, send_count=2)
        send = track.mixer_device.sends[0]
        self.assertEqual(self.controller.active_layer, "SESSION")
        # Default Session K1 rides the lane send, not a device parameter.
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(send.value, 0.95)
        self.assertAlmostEqual(params[0].value, 0.5)
        send.value = 0.0
        # Selecting a target in SHIFT overlay enters device control mode.
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.assertIn("F1: Device controls", self.last_status())
        self.release("SHIFT")
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params[0].value, 0.95)
        self.assertAlmostEqual(send.value, 0.0)
        # Pressing the active Session layer pad returns track controls.
        self.press("SHIFT")
        self.pad_press(0)
        self.pad_release(0)
        self.assertEqual(self.last_status(), "F1: Track controls — Session")
        self.release("SHIFT")
        params[0].value = 0.5
        send.value = 0.0
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(send.value, 0.95)
        self.assertAlmostEqual(params[0].value, 0.5)
        # Pressing the same layer pad again re-engages device mode.
        self.press("SHIFT")
        self.pad_press(0)
        self.pad_release(0)
        self.assertIn("F1: Device controls", self.last_status())
        self.release("SHIFT")
        params[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params[0].value, 0.95)

    def test_same_layer_pad_without_active_target_does_not_engage(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track, send_count=1)
        send = track.mixer_device.sends[0]
        self.press("SHIFT")
        self.pad_press(0)
        self.pad_release(0)
        self.assertEqual(self.last_status(), "F1: Layer — Session")
        self.release("SHIFT")
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(send.value, 0.95)
        self.assertAlmostEqual(params[0].value, 0.5)

    def test_mixer_bank_selection_enters_device_control_mode_and_layer_leave_restores(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=16
        )
        self.make_controller([track], selected_track=track)
        self.select_layer(1)  # Mixer/Track
        pan = track.mixer_device.panning
        # Default Mixer K1 rides lane pan, not a device parameter.
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(pan.value, 0.9)
        self.assertAlmostEqual(params[0].value, 0.5)
        self.press("SHIFT")
        self.pad_press(9)  # bank 2
        self.pad_release(9)
        self.assertTrue(
            self.last_status().startswith("F1: Device controls — ")
        )
        self.assertIn("Parameter bank 2/2", self.last_status())
        self.release("SHIFT")
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params[8].value, 0.95)
        # Leaving Mixer and returning restores device-control mode on bank 2.
        pan_before = pan.value
        self.select_layer(2)
        self.select_layer(1)
        params[8].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params[8].value, 0.95)
        self.assertAlmostEqual(pan.value, pan_before)
        self.assertAlmostEqual(params[0].value, 0.5)

    def test_sequencer_target_redirection_survives_session_and_mixer_visits(self):
        track_a, _device_a, params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.select_layer(3)  # Sequencer
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        for layer_index in (0, 1):  # Session, then Mixer/Track
            self.select_layer(layer_index)
            self.select_layer(3)
            self.song.select_track(track_b)
            self.controller.handle(Refresh())
            params_a[0].value = 0.5
            params_b[0].value = 0.5
            params_a[4].value = 0.5
            params_b[4].value = 0.5
            self.knob_cc(0, 64)
            self.knob_cc(0, 127)
            self.assertGreater(params_a[0].value, 0.95)
            self.assertAlmostEqual(params_b[0].value, 0.5)
            self.fader_cc(0, 64)
            self.fader_cc(0, 127)
            self.assertGreater(params_a[4].value, 0.95)
            self.assertAlmostEqual(params_b[4].value, 0.5)

    def test_device_target_redirection_survives_session_visit(self):
        track_a, _device_a, params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.select_layer(2)  # Device
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        self.select_layer(0)  # Session
        self.select_layer(2)  # Device
        self.song.select_track(track_b)
        self.controller.handle(Refresh())
        params_a[0].value = 0.5
        params_b[0].value = 0.5
        params_a[4].value = 0.5
        params_b[4].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params_a[0].value, 0.95)
        self.assertAlmostEqual(params_b[0].value, 0.5)
        self.fader_cc(0, 64)
        self.fader_cc(0, 127)
        self.assertGreater(params_a[4].value, 0.95)
        self.assertAlmostEqual(params_b[4].value, 0.5)

    def test_device_target_lock_survives_session_bank_pad_selection(self):
        track_a, _device_a, params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.select_layer(2)  # Device
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        # A Session visit that selects a parameter bank must not
        # discard the Device-layer target lock.
        self.press("SHIFT")
        self.pad_tap(0)  # Session
        self.pad_tap(8)  # parameter bank 1
        self.release("SHIFT")
        self.select_layer(2)  # Device
        self.song.select_track(track_b)
        self.controller.handle(Refresh())
        params_a[0].value = 0.5
        params_b[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(
            params_a[0].value,
            0.95,
            "bank-pad selection dropped the Device-layer target lock",
        )
        self.assertAlmostEqual(params_b[0].value, 0.5)

    def test_session_browse_knob_takeover_reseeds_on_same_layer_entry(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track, send_count=1)
        send = track.mixer_device.sends[0]
        send.value = 0.0
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(send.value, 0.95)
        # Entering device-control mode in the same layer changes what the
        # knob means; the lane knob takeover state must re-seed.
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        params[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params[0].value, 0.95)
        # The lane send was ridden high before the mode switch; an
        # external Live-side change drops it back to zero. The re-seed
        # must clear the stale lane takeover position so BROWSE+K can
        # pick the send up again instead of ignoring the knob.
        send.value = 0.0
        self.press("BROWSE")
        self.knob_cc(0, 64)
        self.assertAlmostEqual(send.value, 0.0)
        self.knob_cc(0, 127)
        self.release("BROWSE")
        self.assertGreater(send.value, 0.9)

    def test_mixer_browse_knob_takeover_reseeds_on_layer_pad_reengage(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track)
        self.select_layer(1)  # Mixer/Track
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        # Toggle device-control mode off, latch lane pan takeover in
        # default mode, then re-engage with the layer pad (same layer).
        self.press("SHIFT")
        self.pad_press(1)
        self.pad_release(1)
        self.release("SHIFT")
        pan = track.mixer_device.panning
        pan.value = 0.0
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(pan.value, 0.9)
        self.press("SHIFT")
        self.pad_press(1)
        self.pad_release(1)
        self.release("SHIFT")
        params[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params[0].value, 0.95)
        # The default-mode pan ride left the lane takeover latched high;
        # the layer-pad re-engage must re-seed it so BROWSE+K can pick
        # the pan up from an externally reset value.
        pan.value = 0.0
        self.press("BROWSE")
        self.knob_cc(0, 64)
        self.assertAlmostEqual(pan.value, 0.0)
        self.knob_cc(0, 127)
        self.release("BROWSE")
        self.assertGreater(pan.value, 0.9)

    def test_device_layer_takeover_keeps_positions_across_layer_switch(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track)
        self.select_layer(2)  # Device
        params[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params[0].value, 0.95)
        self.select_layer(3)  # Sequencer: neither layer is device-control
        self.select_layer(2)
        params[0].value = 0.5
        self.knob_cc(0, 0)
        self.assertAlmostEqual(params[0].value, 0.0)

    def test_layer_round_trip_restores_session_device_control_mode_and_active_target(self):
        track_a, _device_a, params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, params_b = make_track(
            "Track B", "Device B", parameter_count=16
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        self.select_layer(3)  # Sequencer
        self.song.select_track(track_b)
        self.controller.handle(Refresh())
        self.select_layer(0)  # Session
        params_a[0].value = 0.5
        params_b[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params_a[0].value, 0.95)
        self.assertAlmostEqual(params_b[0].value, 0.5)

    def test_session_and_mixer_remember_their_own_active_target(self):
        track_a, _device_a, params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        self.make_controller([track_a, track_b], selected_track=track_a)
        # Session locks Target A.
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        # Mixer locks Target B separately.
        self.select_layer(1)
        self.song.select_track(track_b)
        self.controller.handle(Refresh())
        self.press("SHIFT")
        self.pad_press(5)
        self.pad_release(5)
        self.release("SHIFT")
        params_a[0].value = 0.5
        params_b[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params_b[0].value, 0.95)
        self.assertAlmostEqual(params_a[0].value, 0.5)
        # Session restores its own Target A.
        self.select_layer(0)
        params_a[0].value = 0.5
        params_b[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params_a[0].value, 0.95)
        self.assertAlmostEqual(params_b[0].value, 0.5)
        # Mixer restores its own Target B.
        self.select_layer(1)
        params_a[0].value = 0.5
        params_b[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params_b[0].value, 0.95)
        self.assertAlmostEqual(params_a[0].value, 0.5)

    def test_session_fader_stays_lane_volume_while_device_control_mode_engaged(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=16
        )
        self.make_controller([track], selected_track=track)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        volume = track.mixer_device.volume
        volume.value = 0.75
        params[4].value = 0.5
        self.fader_cc(0, 64)
        self.fader_cc(0, 127)
        self.assertGreater(volume.value, 0.84)
        self.assertAlmostEqual(params[4].value, 0.5)

    def test_mixer_fader_stays_lane_volume_while_device_control_mode_engaged(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=16
        )
        self.make_controller([track], selected_track=track)
        self.select_layer(1)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        volume = track.mixer_device.volume
        volume.value = 0.75
        params[4].value = 0.5
        self.fader_cc(0, 64)
        self.fader_cc(0, 127)
        self.assertGreater(volume.value, 0.84)
        self.assertAlmostEqual(params[4].value, 0.5)

    def test_session_browse_knob_rides_send_in_default_mode(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track, send_count=1)
        send = track.mixer_device.sends[0]
        send.value = 0.0
        params[0].value = 0.5
        # No target locked and no device-control mode: BROWSE+K is
        # forgiving and still rides the lane send instead of no-op.
        self.press("BROWSE")
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.release("BROWSE")
        self.assertGreater(send.value, 0.5)
        self.assertAlmostEqual(params[0].value, 0.5)

    def test_session_browse_plus_knob_rides_send_while_device_engaged(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track, send_count=2)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        send = track.mixer_device.sends[0]
        send.value = 0.0
        params[0].value = 0.5
        self.press("BROWSE")
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.release("BROWSE")
        self.assertGreater(send.value, 0.95)
        self.assertAlmostEqual(params[0].value, 0.5)
        self.assertTrue(
            self.last_status().startswith("F1: Track Send A")
        )

    def test_mixer_browse_plus_knob_rides_pan_while_device_engaged(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track)
        self.select_layer(1)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        pan = track.mixer_device.panning
        pan.value = 0.0
        params[0].value = 0.5
        self.press("BROWSE")
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.release("BROWSE")
        self.assertGreater(pan.value, 0.9)
        self.assertAlmostEqual(params[0].value, 0.5)

    def test_session_browse_plus_fader_is_safe_no_op_while_device_engaged(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        volume = track.mixer_device.volume
        volume.value = 0.75
        params[4].value = 0.5
        self.press("BROWSE")
        self.fader_cc(0, 64)
        self.fader_cc(0, 127)
        self.release("BROWSE")
        self.assertAlmostEqual(volume.value, 0.75)
        self.assertAlmostEqual(params[4].value, 0.5)
        self.assertIn(
            "F1: BROWSE + F1 has no action", self.surface.statuses
        )


    def test_mixer_browse_plus_fader_is_safe_no_op_while_device_engaged(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track)
        self.select_layer(1)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        volume = track.mixer_device.volume
        volume.value = 0.75
        params[4].value = 0.5
        self.press("BROWSE")
        self.fader_cc(0, 64)
        self.fader_cc(0, 127)
        self.release("BROWSE")
        self.assertAlmostEqual(volume.value, 0.75)
        self.assertAlmostEqual(params[4].value, 0.5)
        self.assertIn(
            "F1: BROWSE + F1 has no action", self.surface.statuses
        )


    def test_session_size_cycles_send_slot_while_device_engaged(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track, send_count=2)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        send_a, send_b = track.mixer_device.sends
        send_a.value = 0.0
        send_b.value = 0.0
        self.tap("SIZE")
        self.assertEqual(self.controller.display_value, 2)
        self.assertEqual(self.last_status(), "F1: Send slot 2/2 — Send B")
        params[0].value = 0.5
        self.press("BROWSE")
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.release("BROWSE")
        self.assertGreater(send_b.value, 0.95)
        self.assertAlmostEqual(send_a.value, 0.0)
        self.assertAlmostEqual(params[0].value, 0.5)
        # Wrapping forward returns to Send A while staying engaged.
        self.tap("SIZE")
        self.assertEqual(self.controller.display_value, 1)
        self.assertEqual(self.last_status(), "F1: Send slot 1/2 — Send A")

    def test_device_control_mode_value_scaling_reseeds_after_layer_switch(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        params[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertGreater(params[0].value, 0.95)
        self.select_layer(3)
        params[0].value = 0.5
        self.select_layer(0)
        # First touch after the layer switch only seeds takeover.
        self.knob_cc(0, 0)
        self.assertAlmostEqual(params[0].value, 0.5)
        self.knob_cc(0, 127)
        self.assertGreater(params[0].value, 0.95)

    def test_session_fader_scaling_reseeds_after_layer_switch(self):
        track, _device, _params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track)
        volume = track.mixer_device.volume
        volume.value = 0.5
        self.fader_cc(0, 64)
        self.fader_cc(0, 127)
        self.assertGreater(volume.value, 0.84)
        self.select_layer(3)
        self.select_layer(0)
        volume.value = 0.5
        self.fader_cc(0, 0)
        self.assertAlmostEqual(volume.value, 0.5)
        self.fader_cc(0, 127)
        self.assertGreater(volume.value, 0.8)

    def test_target_unselect_is_remembered_across_layer_round_trip(self):
        track, _device, params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")
        # Short press on the active target unselects it, keeps the slot
        # stored and drops device-control mode: the lamp goes off and
        # the knobs return to the layer's lane controls.
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.assertIn("unselected", self.last_status())
        self.assertIn("track controls", self.last_status())
        self.assertEqual(
            self.surface.pad_colours[4], PadColour.DEVICE_SLOT_DIM
        )
        self.release("SHIFT")
        self.assertIs(self.surface.button_leds.get("BROWSE"), LedState.OFF)
        # The deliberate exit is remembered across a layer round trip;
        # re-engaging needs the stored target, which unselect removed.
        self.select_layer(3)
        self.select_layer(0)
        self.assertIs(self.surface.button_leds.get("BROWSE"), LedState.OFF)
        self.press("SHIFT")
        self.assertEqual(
            self.surface.pad_colours[4], PadColour.DEVICE_SLOT_DIM
        )
        self.pad_press(0)
        self.pad_release(0)
        self.assertFalse(
            (self.last_status() or "").startswith("F1: Device controls")
        )
        self.assertFalse(
            (self.last_status() or "").startswith("F1: Track controls")
        )
        self.release("SHIFT")
        params[0].value = 0.5
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertAlmostEqual(params[0].value, 0.5)


class DeviceModeVisibilityTests(ShiftOverlayTestCase):
    def engage_current_layer_with_target(self):
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.release("SHIFT")

    def test_browse_lamp_follows_active_layer_device_control_mode_memory(self):
        track, _device, _params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track, send_count=1)
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.engage_current_layer_with_target()
        self.assertTrue(self.surface.is_bright("BROWSE"))
        # Switching to the default Mixer/Track layer turns the lamp off,
        # and returning restores Session's engaged lamp.
        self.select_layer(1)
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.select_layer(0)
        self.assertTrue(self.surface.is_bright("BROWSE"))
        # Mixer/Track remembers its own engagement independently.
        self.select_layer(1)
        self.engage_current_layer_with_target()
        self.assertTrue(self.surface.is_bright("BROWSE"))
        # Toggling Session device mode off turns the lamp off while
        # Mixer/Track's memory keeps its own lamp bright when restored.
        self.select_layer(0)
        self.press("SHIFT")
        self.pad_press(0)
        self.pad_release(0)
        self.release("SHIFT")
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.select_layer(1)
        self.assertTrue(self.surface.is_bright("BROWSE"))

    def test_browse_lamp_held_modifier_override_with_device_control_mode(self):
        track, _device, _params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track, send_count=1)
        # Default mode: bright only while the modifier is held.
        self.press("BROWSE")
        self.assertTrue(self.surface.is_bright("BROWSE"))
        self.release("BROWSE")
        self.assertTrue(self.surface.is_off("BROWSE"))
        # Engaged mode: bright at rest, and stays bright through a held
        # and consumed BROWSE gesture.
        self.engage_current_layer_with_target()
        self.assertTrue(self.surface.is_bright("BROWSE"))
        self.press("BROWSE")
        self.knob_cc(0, 64)
        self.knob_cc(0, 127)
        self.assertTrue(self.surface.is_bright("BROWSE"))
        self.release("BROWSE")
        self.assertTrue(self.surface.is_bright("BROWSE"))

    def test_overlay_layer_pads_indicate_engaged_layers_while_shift_held(self):
        track, _device, _params = make_track(
            "Track", "Device", parameter_count=8
        )
        self.make_controller([track], selected_track=track, send_count=1)
        self.engage_current_layer_with_target()
        # Session active and engaged: its engaged state renders
        # distinctly from the default active colour; unengaged layers
        # stay dim.
        self.press("SHIFT")
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.LAYER_MIXER_DIM
        )
        self.release("SHIFT")
        # With Mixer/Track active and default, Session's engaged state
        # shows dim white (not current) while Mixer/Track keeps its
        # solid active colour.
        self.select_layer(1)
        self.press("SHIFT")
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.DIM_WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.LAYER_MIXER
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.LAYER_DEVICE_DIM
        )
        self.assertEqual(
            self.surface.pad_colours[3], PadColour.LAYER_SEQUENCER_DIM
        )
        # Engaging Mixer/Track from the open overlay: the engaged
        # current layer is bright white, the engaged other layer dim
        # white, so the current layer stays identifiable.
        self.pad_press(4)
        self.pad_release(4)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.DIM_WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.WHITE
        )
        self.release("SHIFT")
        # With Device active, both engaged layers are indicated: the
        # current layer keeps its solid colour, engaged layers use
        # white states.
        self.select_layer(2)
        self.press("SHIFT")
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.DIM_WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.DIM_WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.LAYER_DEVICE
        )
        self.assertEqual(
            self.surface.pad_colours[3], PadColour.LAYER_SEQUENCER_DIM
        )
        self.release("SHIFT")


class DeviceTargetPersistenceTests(ShiftOverlayTestCase):
    def test_device_targets_survive_a_full_restart(self):
        track_a, _device_a, _params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, _params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        with tempfile.TemporaryDirectory() as directory:
            # First session: lock Track B's device from the Device
            # layer, then engage Session device-control on it.
            self.make_controller(
                [track_a, track_b],
                selected_track=track_b,
                target_store=self.make_store(directory),
            )
            self.select_layer(2)  # Device
            self.press("SHIFT")
            self.pad_tap(4)
            self.release("SHIFT")
            self.select_layer(0)  # Session
            self.press("SHIFT")
            self.pad_tap(4)
            self.release("SHIFT")
            self.assertIs(
                self.surface.button_leds.get("BROWSE"), LedState.BRIGHT
            )
            # Restart: fresh Live objects with the same names.
            fresh_a, _fresh_device_a, fresh_params_a = make_track(
                "Track A", "Device A", parameter_count=8
            )
            fresh_b, fresh_device_b, fresh_params_b = make_track(
                "Track B", "Device B", parameter_count=8
            )
            self.make_controller(
                [fresh_a, fresh_b],
                selected_track=fresh_a,
                target_store=self.make_store(directory),
            )
            # The lock and the Session engagement come back by name.
            restored = self.controller.device_targets.slot(0)
            self.assertIs(restored.device, fresh_device_b)
            self.assertEqual(restored.track_name, "Track B")
            self.assertIs(
                self.surface.button_leds.get("BROWSE"), LedState.BRIGHT
            )
            fresh_params_a[0].value = 0.5
            fresh_params_b[0].value = 0.5
            self.knob_cc(0, 64)
            self.knob_cc(0, 127)
            self.assertGreater(fresh_params_b[0].value, 0.95)
            self.assertAlmostEqual(fresh_params_a[0].value, 0.5)

    def test_locked_target_bank_survives_restart(self):
        track_a, _device_a, _params_a = make_track(
            "Track A", "Device A", parameter_count=16
        )
        track_b, _device_b, params_b = make_track(
            "Track B", "Device B", parameter_count=16
        )
        with tempfile.TemporaryDirectory() as directory:
            # First session: lock Track B's device and pick its bank 2.
            self.make_controller(
                [track_a, track_b],
                selected_track=track_b,
                target_store=self.make_store(directory),
            )
            self.select_layer(2)  # Device
            self.press("SHIFT")
            self.pad_tap(4)
            self.pad_tap(9)  # parameter bank 2
            self.release("SHIFT")
            params_b[8].value = 0.5
            self.knob_cc(0, 64)
            self.knob_cc(0, 127)
            self.assertGreater(params_b[8].value, 0.5)
            # Engage Session device-control on the same target.
            self.select_layer(0)
            self.press("SHIFT")
            self.pad_tap(4)
            self.release("SHIFT")
            # Restart: the lock and its bank come back by name, so the
            # knobs grab the same parameters as before the restart.
            fresh_a, _fresh_device_a, _fresh_params_a = make_track(
                "Track A", "Device A", parameter_count=16
            )
            fresh_b, _fresh_device_b, fresh_params_b = make_track(
                "Track B", "Device B", parameter_count=16
            )
            self.make_controller(
                [fresh_a, fresh_b],
                selected_track=fresh_a,
                target_store=self.make_store(directory),
            )
            fresh_params_b[0].value = 0.5
            fresh_params_b[8].value = 0.5
            self.knob_cc(0, 64)
            self.knob_cc(0, 127)
            self.assertGreater(
                fresh_params_b[8].value,
                0.5,
                "the locked target's bank did not survive the restart",
            )
            self.assertAlmostEqual(fresh_params_b[0].value, 0.5)

    def test_targets_are_persisted_per_set(self):
        track_a, _device_a, _params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, _params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        with tempfile.TemporaryDirectory() as directory:
            # Set A: lock Track B's device.
            self.make_controller(
                [track_a, track_b],
                selected_track=track_b,
                target_store=self.make_store(directory),
                set_name="Set A",
            )
            self.press("SHIFT")
            self.pad_tap(4)
            self.release("SHIFT")
            # A different project with the same track names must not
            # inherit Set A's locks.
            other_a, _other_device_a, _other_params_a = make_track(
                "Track A", "Device A", parameter_count=8
            )
            other_b, _other_device_b, _other_params_b = make_track(
                "Track B", "Device B", parameter_count=8
            )
            self.make_controller(
                [other_a, other_b],
                selected_track=other_a,
                target_store=self.make_store(directory),
                set_name="Set B",
            )
            self.assertIsNone(self.controller.device_targets.slot(0))
            # Reopening Set A restores its own locks.
            fresh_a, _fresh_device_a, _fresh_params_a = make_track(
                "Track A", "Device A", parameter_count=8
            )
            fresh_b, fresh_device_b, _fresh_params_b = make_track(
                "Track B", "Device B", parameter_count=8
            )
            self.make_controller(
                [fresh_a, fresh_b],
                selected_track=fresh_a,
                target_store=self.make_store(directory),
                set_name="Set A",
            )
            restored = self.controller.device_targets.slot(0)
            self.assertIsNotNone(restored)
            self.assertEqual(restored.track_name, "Track B")
            self.assertIs(restored.device, fresh_device_b)

    def test_v1_store_migrates_into_the_loading_set(self):
        track_a, _device_a, _params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, _params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        with tempfile.TemporaryDirectory() as directory:
            # A v1 file held one global state; the Set that first loads
            # it inherits it, and the next save rewrites the file in v2.
            path = os.path.join(directory, "device_targets.json")
            with open(path, "w") as handle:
                json.dump(
                    {
                        "version": 1,
                        "targets": [
                            {
                                "track": "Track B",
                                "device": "Device B",
                                "bank": 0,
                            },
                            None,
                            None,
                            None,
                        ],
                        "shared_active_target": 0,
                        "layers": {
                            "SESSION": {
                                "engaged": False,
                                "active_target": None,
                            },
                            "MIXER": {
                                "engaged": False,
                                "active_target": None,
                            },
                        },
                    },
                    handle,
                )
            self.make_controller(
                [track_a, track_b],
                selected_track=track_a,
                target_store=self.make_store(directory),
                set_name="Set A",
            )
            restored = self.controller.device_targets.slot(0)
            self.assertIsNotNone(restored)
            self.assertEqual(restored.track_name, "Track B")

    def test_stale_persisted_target_drops_on_restart(self):
        track_a, _device_a, _params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        track_b, _device_b, _params_b = make_track(
            "Track B", "Device B", parameter_count=8
        )
        with tempfile.TemporaryDirectory() as directory:
            self.make_controller(
                [track_a, track_b],
                selected_track=track_b,
                target_store=self.make_store(directory),
            )
            self.press("SHIFT")
            self.pad_tap(4)
            self.release("SHIFT")
            # Restart without Track B: the stored lock and the
            # engagement it belonged to drop cleanly.
            fresh_a, _fresh_device_a, fresh_params_a = make_track(
                "Track A", "Device A", parameter_count=8
            )
            self.make_controller(
                [fresh_a],
                selected_track=fresh_a,
                target_store=self.make_store(directory),
            )
            self.assertIsNone(self.controller.device_targets.slot(0))
            self.assertIs(
                self.surface.button_leds.get("BROWSE"), LedState.OFF
            )
            self.press("SHIFT")
            self.assertEqual(
                self.surface.pad_colours[4], PadColour.OFF
            )
            self.release("SHIFT")
            fresh_params_a[0].value = 0.5
            self.knob_cc(0, 64)
            self.knob_cc(0, 127)
            self.assertAlmostEqual(fresh_params_a[0].value, 0.5)

    def test_corrupt_target_store_starts_clean(self):
        track_a, _device_a, params_a = make_track(
            "Track A", "Device A", parameter_count=8
        )
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "device_targets.json")
            with open(path, "w") as handle:
                handle.write("{not json")
            self.make_controller(
                [track_a],
                selected_track=track_a,
                target_store=DeviceTargetStore(path=path),
            )
            self.assertIsNone(self.controller.device_targets.slot(0))
            self.assertIs(
                self.surface.button_leds.get("BROWSE"), LedState.OFF
            )
            params_a[0].value = 0.5
            self.knob_cc(0, 64)
            self.knob_cc(0, 127)
            self.assertAlmostEqual(params_a[0].value, 0.5)


class ShiftPriorityTests(ShiftOverlayTestCase):
    def test_shift_cancels_held_step_draft_without_writing_clip(self):
        track, _device, _params = make_track(
            "Synth", "Drift", parameter_count=8
        )
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {
                        "pitch": 60,
                        "start_time": 0.0,
                        "duration": 0.25,
                        "velocity": 100,
                    }
                ]
            }
        )
        self.make_controller([track], selected_track=track)
        self.enter_sequencer_steps()
        before = [
            (note.pitch, note.start_time, note.duration, note.velocity)
            for note in slot.clip.notes
        ]
        self.pad_press(0)
        self.press("SHIFT")
        self.assertTrue(self.controller.shift_menu_open)
        self.pad_release(0)
        self.release("SHIFT")
        self.assertEqual(
            [
                (note.pitch, note.start_time, note.duration, note.velocity)
                for note in slot.clip.notes
            ],
            before,
        )
        self.assertEqual(self.song.undo_groups, [])

    def test_empty_target_press_without_device_reports_error(self):
        track = FakeTrack(name="Empty", devices=[], clip_slots_count=1)
        self.make_controller([track], selected_track=track)
        self.press("SHIFT")
        self.pad_press(4)
        self.pad_release(4)
        self.assertEqual(self.last_status(), NO_DEVICE_TO_LOCK_MESSAGE)
        self.assertIsNone(self.controller.device_targets.slot(0))
        self.release("SHIFT")


if __name__ == "__main__":
    unittest.main()
