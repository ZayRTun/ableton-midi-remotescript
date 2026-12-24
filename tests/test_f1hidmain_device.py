"""Device layer tests for F1HidMain (ticket 25).

Covers the device/bank pad grid and colours, device selection through the
backend, parameter control with the 14-bit -> 0-127 conversion and
value-scaling takeover, device/bank window scrolling with more than eight
entries, device on/off toggling (is_active and Device On parameter), SIZE
bank cycling with wrap, safe statuses for missing devices/banks/parameters,
reserved controls (BROWSE tap, S1-S4, modifier combinations), shared button
jobs and the display/status conventions.
"""

import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import HidController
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
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import FakeDevice, FakeDeviceParameter, FakeSong, FakeTrack

# Spec colours: populated device slots dim blue, populated bank slots dim
# amber, selected device/bank bright white, empty off.
DEVICE_SLOT_DIM_RGB = (0, 0, 32)
DEVICE_BANK_DIM_RGB = (32, 21, 0)
SELECTED_RGB = (127, 127, 127)
OFF_RGB = (0, 0, 0)


def make_device(name="Device", parameter_count=8, value=0.5, parameters=None):
    if parameters is None:
        parameters = [
            FakeDeviceParameter(
                name="P%d" % index, value=value, min=0.0, max=1.0
            )
            for index in range(parameter_count)
        ]
    return FakeDevice(name=name, parameters=parameters)


def device_song(devices, selected=None, track_name="Synth"):
    track = FakeTrack(name=track_name, devices=list(devices))
    if devices and selected is None:
        selected = devices[0]
    track.view.selected_device = selected
    song = FakeSong(tracks=[track])
    song.select_track(track)
    return song


def send_control(controller, position, value14):
    """Send a 14-bit value at control position 1-8 (K1-K4, F1-F4)."""
    if 1 <= position <= 4:
        controller.handle(KnobValue(index=position - 1, value=value14))
    else:
        controller.handle(FaderValue(index=position - 5, value=value14))


class DeviceLayerTestCase(unittest.TestCase):
    def make_controller(self, song, backend=None, clock=None):
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.clock = clock if clock is not None else FakeClock(0.0)
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=lambda message: None,
            clock=self.clock,
        )
        return self.controller

    def enter_device_layer(self, controller):
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=2))
        controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(controller.active_layer, "DEVICE")
        self.surface.statuses.clear()
        self.surface.displays.clear()

    def make_device_controller(self, devices, selected=None, backend=None):
        song = device_song(devices, selected=selected)
        controller = self.make_controller(song, backend=backend)
        self.enter_device_layer(controller)
        return controller

    def pad_press(self, controller, index):
        controller.handle(PadPress(index=index))
        controller.handle(PadRelease(index=index))

    def press(self, controller, name):
        controller.handle(ButtonPress(name=name))
        controller.handle(ButtonRelease(name=name))

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None


class DevicePadSelectionTests(DeviceLayerTestCase):
    def test_pads_show_populated_selected_and_empty_slots(self):
        devices = [make_device("Dev %d" % index) for index in range(3)]
        controller = self.make_device_controller(devices, selected=devices[1])
        self.assertEqual(self.surface.pad_rgb(0), DEVICE_SLOT_DIM_RGB)
        self.assertEqual(self.surface.pad_rgb(1), SELECTED_RGB)
        self.assertEqual(self.surface.pad_rgb(2), DEVICE_SLOT_DIM_RGB)
        for index in range(3, 8):
            self.assertEqual(self.surface.pad_rgb(index), OFF_RGB)
        # One bank of 8 parameters: bank pad 8 selected, 9-15 empty.
        self.assertEqual(self.surface.pad_rgb(8), SELECTED_RGB)
        for index in range(9, 16):
            self.assertEqual(self.surface.pad_rgb(index), OFF_RGB)

    def test_pressing_device_pad_selects_device_in_live(self):
        devices = [make_device("Device A"), make_device("Device B")]
        controller = self.make_device_controller(devices)
        self.pad_press(controller, 1)
        self.assertIs(self.song.tracks[0].view.selected_device, devices[1])
        self.assertIs(self.backend.selected_device(), devices[1])
        self.assertEqual(self.surface.pad_rgb(1), SELECTED_RGB)
        self.assertEqual(self.surface.pad_rgb(0), DEVICE_SLOT_DIM_RGB)
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))
        self.assertEqual(self.last_status(), "F1: Device 2/2 — Device B")

    def test_selecting_device_updates_parameter_context(self):
        devices = [make_device("Device A"), make_device("Device B")]
        controller = self.make_device_controller(devices)
        self.pad_press(controller, 1)
        # K1 now controls Device B's first parameter (latch at 0.5, then
        # full clockwise writes the maximum without jumping).
        send_control(controller, 1, 8191)
        send_control(controller, 1, 16383)
        self.assertAlmostEqual(devices[0].parameters[0].value, 0.5)
        self.assertAlmostEqual(devices[1].parameters[0].value, 1.0)

    def test_empty_device_slot_press_reports_safely(self):
        devices = [make_device("Device A")]
        controller = self.make_device_controller(devices)
        self.pad_press(controller, 5)
        self.assertEqual(self.last_status(), "F1: no device at this slot")
        self.assertIs(self.backend.selected_device(), devices[0])

    def test_press_without_devices_reports_safely(self):
        track = FakeTrack(name="Empty")
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller = self.make_controller(song)
        self.enter_device_layer(controller)
        self.pad_press(controller, 0)
        self.assertEqual(self.last_status(), "F1: selected track has no devices")

    def test_select_failure_reports_error(self):
        class FailingSelectBackend(LomLiveBackend):
            def select_selected_track_device(self, device):
                return False

        devices = [make_device("Device A"), make_device("Device B")]
        song = device_song(devices)
        controller = self.make_device_controller(
            devices, backend=FailingSelectBackend(song)
        )
        self.pad_press(controller, 1)
        self.assertEqual(self.last_status(), "F1HidMain: failed to select device")
        self.assertIs(self.backend.selected_device(), devices[0])

    def test_selected_device_context_follows_backend_on_refresh(self):
        devices = [make_device("Dev %d" % index) for index in range(3)]
        controller = self.make_device_controller(devices)
        self.song.tracks[0].view.selected_device = devices[2]
        controller.handle(Refresh())
        self.assertEqual(self.surface.pad_rgb(2), SELECTED_RGB)
        self.assertEqual(self.surface.pad_rgb(0), DEVICE_SLOT_DIM_RGB)
        self.song.tracks[0].view.selected_device = devices[0]
        controller.tick()
        self.assertEqual(self.surface.pad_rgb(0), SELECTED_RGB)


class BankPadSelectionTests(DeviceLayerTestCase):
    def test_bank_pads_show_banks_of_selected_device(self):
        device = make_device("Drift", parameter_count=16)
        controller = self.make_device_controller([device])
        self.assertEqual(self.surface.pad_rgb(8), SELECTED_RGB)
        self.assertEqual(self.surface.pad_rgb(9), DEVICE_BANK_DIM_RGB)
        for index in range(10, 16):
            self.assertEqual(self.surface.pad_rgb(index), OFF_RGB)

    def test_pressing_bank_pad_selects_bank(self):
        device = make_device("Drift", parameter_count=16)
        controller = self.make_device_controller([device])
        self.pad_press(controller, 9)
        self.assertEqual(self.surface.pad_rgb(9), SELECTED_RGB)
        self.assertEqual(self.surface.pad_rgb(8), DEVICE_BANK_DIM_RGB)
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))
        self.assertEqual(
            self.last_status(),
            "F1: Parameter bank 2/2 — Default 2 — "
            "K: P8, P9, P10, P11; F: P12, P13, P14, P15",
        )

    def test_bank_selection_changes_parameter_mapping(self):
        device = make_device("Drift", parameter_count=16)
        controller = self.make_device_controller([device])
        self.pad_press(controller, 9)
        send_control(controller, 1, 8191)
        send_control(controller, 1, 16383)
        self.assertAlmostEqual(device.parameters[8].value, 1.0)
        self.assertAlmostEqual(device.parameters[0].value, 0.5)

    def test_empty_bank_slot_press_reports_safely(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        self.pad_press(controller, 10)
        self.assertEqual(self.last_status(), "F1: no parameter bank at this slot")

    def test_bank_pad_without_parameters_reports_error(self):
        device = make_device("Empty", parameter_count=0)
        controller = self.make_device_controller([device])
        self.pad_press(controller, 8)
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )


class ParameterControlTests(DeviceLayerTestCase):
    def test_knob_controls_first_parameter_with_display_and_status(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        send_control(controller, 1, 8191)
        send_control(controller, 1, 16383)
        self.assertAlmostEqual(device.parameters[0].value, 1.0)
        self.assertEqual(self.surface.last_display()[:4], ("2", "7", False, True))
        self.assertEqual(self.last_status(), "F1: P0 — 127")

    def test_fader_controls_fifth_parameter(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        send_control(controller, 5, 8191)
        send_control(controller, 5, 16383)
        self.assertAlmostEqual(device.parameters[4].value, 1.0)
        self.assertAlmostEqual(device.parameters[0].value, 0.5)

    def test_14bit_values_convert_to_the_127_cc_scale(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        # 8191 >> 7 = 63 latches the 0.5 parameter position without a
        # write; 8319 >> 7 = 64 then writes 64/127 with display code 64.
        send_control(controller, 1, 8191)
        self.assertAlmostEqual(device.parameters[0].value, 0.5)
        send_control(controller, 1, 8319)
        self.assertAlmostEqual(
            device.parameters[0].value, 64.0 / 127.0, places=5
        )
        self.assertEqual(self.surface.last_display()[:4], ("6", "4", False, False))
        self.assertEqual(self.last_status(), "F1: P0 — 64")

    def test_touching_a_control_never_jumps_the_parameter(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        # Far physical position seeds without writing...
        send_control(controller, 1, 0)
        self.assertAlmostEqual(device.parameters[0].value, 0.5)
        # ...and a small physical move changes the parameter only
        # slightly, scaled toward the nearest rail.
        send_control(controller, 1, 512)
        value = device.parameters[0].value
        self.assertTrue(0.49 < value < 0.54, value)
        self.assertNotAlmostEqual(value, 0.5)

    def test_bank_change_re_engages_scaling_without_jump(self):
        device = make_device("Drift", parameter_count=16)
        controller = self.make_device_controller([device])
        self.press(controller, "SIZE")
        self.assertEqual(self.last_status().split(" — ")[0], "F1: Parameter bank 2/2")
        send_control(controller, 1, 0)
        self.assertAlmostEqual(device.parameters[8].value, 0.5)
        send_control(controller, 1, 512)
        value = device.parameters[8].value
        self.assertTrue(0.49 < value < 0.54, value)

    def test_device_change_re_engages_scaling_without_jump(self):
        devices = [make_device("Device A"), make_device("Device B")]
        controller = self.make_device_controller(devices)
        self.pad_press(controller, 1)
        send_control(controller, 1, 0)
        self.assertAlmostEqual(devices[1].parameters[0].value, 0.5)
        send_control(controller, 1, 512)
        value = devices[1].parameters[0].value
        self.assertTrue(0.49 < value < 0.54, value)

    def test_write_failure_reports_error_and_keeps_display(self):
        class FailingWriteBackend(LomLiveBackend):
            def set_device_parameter(self, device, index, value):
                return False

        device = make_device("Drift", parameter_count=8)
        song = device_song([device])
        controller = self.make_device_controller(
            [device], backend=FailingWriteBackend(song)
        )
        send_control(controller, 1, 8191)
        displays_before = list(self.surface.displays)
        send_control(controller, 1, 16383)
        self.assertEqual(
            self.last_status(), "F1HidMain: failed to set device parameter"
        )
        self.assertEqual(self.surface.displays, displays_before)

    def test_quantized_parameter_shows_option_number_and_name(self):
        parameters = [FakeDeviceParameter(
            name="P0", value=0.0, min=0.0, max=1.0,
            is_quantized=True, value_items=["Sine", "Saw"],
        )]
        parameters.extend(
            FakeDeviceParameter(name="P%d" % index, value=0.5)
            for index in range(1, 8)
        )
        device = make_device("Drift", parameters=parameters)
        controller = self.make_device_controller([device])
        send_control(controller, 1, 8191)
        send_control(controller, 1, 16383)
        self.assertAlmostEqual(parameters[0].value, 1.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))
        self.assertEqual(self.last_status(), "F1: P0 — Saw")

    def test_knob_without_parameters_reports_no_context(self):
        device = make_device("Empty", parameter_count=0)
        controller = self.make_device_controller([device])
        controller.handle(KnobValue(index=0, value=8191))
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )


class DeviceWindowScrollTests(DeviceLayerTestCase):
    def test_encoder_turn_scrolls_device_window(self):
        devices = [make_device("Dev %d" % index) for index in range(10)]
        controller = self.make_device_controller(devices)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))
        self.assertEqual(
            self.last_status(), "F1: Device window — devices 2-9 of 10"
        )
        # Pad 0 now shows device 2; the selected device (device 1) is
        # outside the window, so no pad is white.
        self.assertEqual(self.surface.pad_rgb(0), DEVICE_SLOT_DIM_RGB)
        self.assertEqual(self.surface.pad_rgb(7), DEVICE_SLOT_DIM_RGB)
        self.assertNotIn(SELECTED_RGB, [self.surface.pad_rgb(i) for i in range(8)])

    def test_device_window_scrolls_back_and_clamps(self):
        devices = [make_device("Dev %d" % index) for index in range(10)]
        controller = self.make_device_controller(devices)
        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(
            self.last_status(), "F1: Device window — devices 3-10 of 10"
        )
        for _ in range(3):
            controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(
            self.last_status(), "F1: Device window — devices 1-8 of 10"
        )
        self.assertEqual(self.surface.last_display()[:4], ("0", "1", False, False))
        # Scrolling past the first window is clamped: nothing changes.
        displays_before = list(self.surface.displays)
        statuses_before = len(self.surface.statuses)
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(self.surface.displays, displays_before)
        self.assertEqual(len(self.surface.statuses), statuses_before)

    def test_window_scroll_shows_window_start_on_return(self):
        devices = [make_device("Dev %d" % index) for index in range(12)]
        controller = self.make_device_controller(devices)
        for _ in range(3):
            controller.handle(EncoderDelta(delta=1))
        self.assertEqual(
            self.last_status(), "F1: Device window — devices 4-11 of 12"
        )
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(
            self.last_status(), "F1: Device window — devices 3-10 of 12"
        )
        self.assertEqual(self.surface.last_display()[:4], ("0", "3", False, False))

    def test_eight_or_fewer_devices_do_not_scroll(self):
        devices = [make_device("Dev %d" % index) for index in range(8)]
        controller = self.make_device_controller(devices)
        statuses_before = len(self.surface.statuses)
        displays_before = list(self.surface.displays)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(len(self.surface.statuses), statuses_before)
        self.assertEqual(self.surface.displays, displays_before)

    def test_plain_turn_without_devices_reports_safely(self):
        track = FakeTrack(name="Empty")
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller = self.make_controller(song)
        self.enter_device_layer(controller)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(self.last_status(), "F1: selected track has no devices")


class BankWindowScrollTests(DeviceLayerTestCase):
    def test_browse_encoder_scrolls_bank_window(self):
        device = make_device("Drift", parameter_count=72)
        controller = self.make_device_controller([device])
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))
        self.assertEqual(
            self.last_status(), "F1: Parameter bank window — banks 2-9 of 9"
        )
        self.assertEqual(self.surface.pad_rgb(8), DEVICE_BANK_DIM_RGB)
        # Selected bank (bank 1) is outside the window: no white bank pad.
        for index in range(8, 16):
            self.assertNotEqual(self.surface.pad_rgb(index), SELECTED_RGB)

    def test_bank_window_clamps_at_the_last_window(self):
        device = make_device("Drift", parameter_count=72)
        controller = self.make_device_controller([device])
        controller.handle(ButtonPress(name="BROWSE"))
        for _ in range(10):
            controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(
            self.last_status(), "F1: Parameter bank window — banks 2-9 of 9"
        )

    def test_eight_or_fewer_banks_do_not_scroll(self):
        device = make_device("Drift", parameter_count=16)
        controller = self.make_device_controller([device])
        controller.handle(ButtonPress(name="BROWSE"))
        statuses_before = len(self.surface.statuses)
        displays_before = list(self.surface.displays)
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(len(self.surface.statuses), statuses_before)
        self.assertEqual(self.surface.displays, displays_before)

    def test_browse_encoder_without_parameters_reports_error(self):
        device = make_device("Empty", parameter_count=0)
        controller = self.make_device_controller([device])
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )

    def test_browse_encoder_scrolls_repeated_steps_while_held(self):
        device = make_device("Drift", parameter_count=96)
        controller = self.make_device_controller([device])
        controller.handle(ButtonPress(name="BROWSE"))
        for expected_offset, expected_last_bank in ((1, 9), (2, 10), (3, 11)):
            controller.handle(EncoderDelta(delta=1))
            handler = controller._handlers["DEVICE"]
            self.assertEqual(handler.bank_offset, expected_offset)
            self.assertEqual(
                self.last_status(),
                "F1: Parameter bank window — banks %d-%d of 12"
                % (expected_offset + 1, expected_last_bank),
            )
        statuses_before_release = list(self.surface.statuses)
        displays_before_release = list(self.surface.displays)
        controller.handle(ButtonRelease(name="BROWSE"))
        # Releasing the consumed modifier never fires a stray tap or
        # changes feedback.
        self.assertEqual(self.surface.statuses, statuses_before_release)
        self.assertEqual(self.surface.displays, displays_before_release)
        self.assertEqual(controller.active_layer, "DEVICE")
        self.assertIsNone(controller.active_modifier)
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.assertEqual(controller.held_buttons, frozenset())

    def test_plain_encoder_scrolls_devices_again_after_browse_release(self):
        devices = [make_device("Dev %d" % index) for index in range(10)]
        device = devices[0]
        device.parameters.extend(
            FakeDeviceParameter(name="Extra %d" % index, value=0.5)
            for index in range(88)
        )
        controller = self.make_device_controller(devices)
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(controller._handlers["DEVICE"].bank_offset, 1)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller._handlers["DEVICE"].device_offset, 1)
        self.assertEqual(controller._handlers["DEVICE"].bank_offset, 1)


class DeviceToggleTests(DeviceLayerTestCase):
    def test_encoder_push_toggles_settable_is_active(self):
        device = make_device("Drift", parameter_count=8)
        device.is_active = True
        controller = self.make_device_controller([device])
        self.press(controller, "ENCODER_PUSH")
        self.assertIs(device.is_active, False)
        self.assertEqual(self.surface.last_display()[:4], ("0", "0", False, False))
        self.assertEqual(self.last_status(), "F1: Drift off")
        self.press(controller, "ENCODER_PUSH")
        self.assertIs(device.is_active, True)
        self.assertEqual(self.surface.last_display()[:4], ("0", "1", False, False))
        self.assertEqual(self.last_status(), "F1: Drift on")

    def test_encoder_push_toggles_device_on_parameter(self):
        parameters = [FakeDeviceParameter(
            name="Device On", value=1.0, min=0.0, max=1.0
        )]
        parameters.extend(
            FakeDeviceParameter(name="P%d" % index, value=0.5)
            for index in range(8)
        )
        device = make_device("Drift", parameters=parameters)
        controller = self.make_device_controller([device])
        self.press(controller, "ENCODER_PUSH")
        self.assertAlmostEqual(parameters[0].value, 0.0)
        self.assertEqual(self.last_status(), "F1: Drift off")
        self.press(controller, "ENCODER_PUSH")
        self.assertAlmostEqual(parameters[0].value, 1.0)
        self.assertEqual(self.last_status(), "F1: Drift on")

    def test_device_on_parameter_stays_filtered_from_banks(self):
        parameters = [FakeDeviceParameter(
            name="Device On", value=1.0, min=0.0, max=1.0
        )]
        parameters.extend(
            FakeDeviceParameter(name="P%d" % index, value=0.5)
            for index in range(8)
        )
        device = make_device("Drift", parameters=parameters)
        controller = self.make_device_controller([device])
        # K1 latches P0 (the first real parameter), not Device On.
        send_control(controller, 1, 8191)
        send_control(controller, 1, 16383)
        self.assertAlmostEqual(parameters[1].value, 1.0)
        self.assertAlmostEqual(parameters[0].value, 1.0)

    def test_toggle_failure_reports_error(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        self.press(controller, "ENCODER_PUSH")
        self.assertEqual(self.last_status(), "F1HidMain: failed to toggle device")

    def test_toggle_without_devices_reports_safely(self):
        track = FakeTrack(name="Empty")
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller = self.make_controller(song)
        self.enter_device_layer(controller)
        self.press(controller, "ENCODER_PUSH")
        self.assertEqual(self.last_status(), "F1: selected track has no devices")


class BankCyclingTests(DeviceLayerTestCase):
    def test_size_tap_cycles_bank_forward_with_wrap(self):
        device = make_device("Drift", parameter_count=16)
        controller = self.make_device_controller([device])
        self.press(controller, "SIZE")
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))
        self.assertEqual(
            self.last_status(),
            "F1: Parameter bank 2/2 — Default 2 — "
            "K: P8, P9, P10, P11; F: P12, P13, P14, P15",
        )
        self.assertEqual(self.surface.pad_rgb(9), SELECTED_RGB)
        self.press(controller, "SIZE")
        self.assertEqual(self.surface.last_display()[:4], ("0", "1", False, False))
        self.assertTrue(
            self.last_status().startswith("F1: Parameter bank 1/2 — Default 1")
        )

    def test_size_tap_without_banks_reports_error(self):
        device = make_device("Empty", parameter_count=0)
        controller = self.make_device_controller([device])
        self.press(controller, "SIZE")
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )


class ReservedControlsTests(DeviceLayerTestCase):
    def test_browse_tap_is_reserved(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        self.press(controller, "BROWSE")
        self.assertEqual(self.surface.statuses, [])

    def test_s_buttons_are_reserved(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        for name in ("S1", "S2", "S3", "S4"):
            self.press(controller, name)
        self.assertEqual(self.surface.statuses, [])
        for index in range(1, 5):
            self.assertEqual(
                self.surface.bottom_leds[index], (LedState.OFF, LedState.OFF)
            )

    def test_browse_plus_device_pad_is_reserved(self):
        devices = [make_device("Device A"), make_device("Device B")]
        controller = self.make_device_controller(devices)
        controller.handle(ButtonPress(name="BROWSE"))
        self.pad_press(controller, 1)
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertIs(self.backend.selected_device(), devices[0])

    def test_browse_plus_knob_does_not_write(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(KnobValue(index=0, value=16383))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertAlmostEqual(device.parameters[0].value, 0.5)

    def test_browse_plus_size_is_reserved(self):
        device = make_device("Drift", parameter_count=16)
        controller = self.make_device_controller([device])
        controller.handle(ButtonPress(name="BROWSE"))
        self.press(controller, "SIZE")
        controller.handle(ButtonRelease(name="BROWSE"))
        # Bank 1 stays selected (pad 8 white, no bank status shown).
        self.assertEqual(self.surface.pad_rgb(8), SELECTED_RGB)
        self.assertEqual(self.surface.statuses, [])

    def test_browse_held_blocks_device_pad_after_encoder_consumes_it(self):
        devices = [
            make_device("Device A", parameter_count=72),
            make_device("Device B"),
        ]
        controller = self.make_device_controller(devices)
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        self.pad_press(controller, 1)
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertIs(self.backend.selected_device(), devices[0])
        self.assertEqual(
            self.surface.statuses,
            ["F1: Parameter bank window — banks 2-9 of 9"],
        )

    def test_browse_held_blocks_knob_and_fader_after_encoder_consumes_it(self):
        device = make_device("Drift", parameter_count=72)
        controller = self.make_device_controller([device])
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(KnobValue(index=0, value=16383))
        controller.handle(FaderValue(index=0, value=16383))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertAlmostEqual(device.parameters[0].value, 0.5)
        self.assertAlmostEqual(device.parameters[4].value, 0.5)

    def test_browse_held_blocks_size_and_toggle_after_encoder_consumes_it(self):
        device = make_device("Drift", parameter_count=72)
        device.is_active = True
        controller = self.make_device_controller([device])
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        self.press(controller, "SIZE")
        self.press(controller, "ENCODER_PUSH")
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertIs(device.is_active, True)
        self.assertEqual(
            controller._handlers["DEVICE"].display_idle_value(), 1
        )
        self.assertEqual(
            self.surface.statuses,
            ["F1: Parameter bank window — banks 2-9 of 9"],
        )

    def test_shared_buttons_keep_their_jobs(self):
        device = make_device("Drift", parameter_count=8)
        controller = self.make_device_controller([device])
        self.press(controller, "SYNC")
        self.assertTrue(self.song.is_playing)
        self.assertTrue(self.surface.is_bright("SYNC"))
        self.press(controller, "CAPTURE")
        self.assertTrue(self.song.session_record)
        self.press(controller, "TYPE")
        # Recording into the empty slot created a clip, so Detail opens on
        # Clip View (the V2 detail-view rule prefers the clip when present).
        self.assertEqual(self.backend.detail_view_state(), "clip")
        self.press(controller, "REVERSE")
        self.assertEqual(self.song.undo_calls, 1)


class DisplayStatusTests(DeviceLayerTestCase):
    def test_idle_display_shows_the_active_bank_number(self):
        device = make_device("Drift", parameter_count=16)
        controller = self.make_device_controller([device])
        self.press(controller, "SIZE")
        self.clock.advance(2.5)
        controller.tick()
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))

    def test_missing_bank_context_keeps_display_quiet(self):
        device = make_device("Empty", parameter_count=0)
        controller = self.make_device_controller([device])
        displays_before = list(self.surface.displays)
        self.press(controller, "SIZE")
        self.assertEqual(self.surface.displays, displays_before)
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )


class DeviceLayerDeclarationTests(unittest.TestCase):
    def test_declares_browse_as_the_bank_window_modifier(self):
        from F1HidMain import device_layer
        from F1HidMain.layers import RESERVED

        self.assertEqual(
            device_layer.DECLARATION.modifier_buttons, frozenset({"BROWSE"})
        )
        self.assertEqual(device_layer.DECLARATION.binding("BROWSE"), RESERVED)
        for button in ("S1", "S2", "S3", "S4"):
            self.assertEqual(device_layer.DECLARATION.binding(button), RESERVED)

    def test_control_actions_are_unique_and_canonical(self):
        from F1HidMain import device_layer
        from F1HidMain.layers import RESERVED

        bindings = device_layer.DECLARATION.bindings
        actions = [
            action for action in bindings.values() if action is not RESERVED
        ]
        self.assertEqual(len(actions), len(set(actions)))
        for control, action in bindings.items():
            if action is RESERVED:
                continue
            self.assertTrue(
                action.islower() and action.strip() == action,
                "%s -> %r" % (control, action),
            )


if __name__ == "__main__":
    unittest.main()
