import unittest

from F1Main import control_map
from F1Main.backend import ClipKind, SelectedClipState, TrackMode
from F1Main.controller import PadMode
from F1Main.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
    Refresh,
)
from F1Main.feedback import LedState
from tests.fakes.live import (
    FakeChain,
    FakeDevice,
    FakeDeviceParameter,
    FakeDrumPad,
    FakeLomBackend,
    FakeSong,
    FakeTrack,
)
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import (
    build_controller,
    drum_pad_song,
    make_device,
    melodic_device_song,
)


def send_control(controller, control_index, value):
    if control_index < 4:
        controller.handle(KnobValue(index=control_index, value=value))
    else:
        controller.handle(FaderValue(index=control_index - 4, value=value))


def latch_control(controller, control_index, parameter_value=0.5):
    """Send the CC that matches a normalized 0.5 parameter position."""
    cc = int(round(parameter_value * 127.0))
    send_control(controller, control_index, cc)


class DeviceContextResolutionTests(unittest.TestCase):
    def test_melodic_selected_device_supplies_parameters(self):
        song, track, device = melodic_device_song()
        controller, surface, logs, backend = build_controller(song)


        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 1.0)

    def test_melodic_missing_selected_device_falls_back_to_track_device(self):
        device = make_device("Drift", 8)
        track = FakeTrack(name="Synth", devices=[device])
        track.view.selected_device = None
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        for control in range(8):
            latch_control(controller, control)
            send_control(controller, control, 127)
        self.assertEqual([p.value for p in device.parameters], [1.0] * 8)
        self.assertIn("F1: P7 — 127", surface.status_messages[-1])
        self.assertNotIn(
            "F1Main: no context device parameter available", logs
        )

    def test_melodic_fallback_uses_first_device_with_real_parameters(self):
        empty = FakeDevice(name="Empty", parameters=[])
        power_only = FakeDevice(
            name="Only Power",
            parameters=[
                FakeDeviceParameter(
                    name="Device On", value=1.0, min=0.0, max=1.0
                )
            ],
        )
        rack = FakeDevice(
            name="Analog Piano",
            parameters=[
                FakeDeviceParameter(
                    name="Device On", value=1.0, min=0.0, max=1.0
                ),
                *[
                    FakeDeviceParameter(
                        name="Macro %d" % index,
                        value=0.5,
                        min=0.0,
                        max=1.0,
                    )
                    for index in range(1, 9)
                ],
            ],
        )
        track = FakeTrack(
            name="Track 3", devices=[empty, power_only, rack]
        )
        track.view.selected_device = None
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(rack.parameters[0].value, 1.0)
        self.assertEqual(rack.parameters[1].value, 1.0)
        self.assertIn("F1: Macro 1 — 127", surface.status_messages[-1])
        self.assertNotIn(
            "F1Main: no context device parameter available", logs
        )

    def test_melodic_fallback_with_no_real_device_parameters_is_idle(self):
        track = FakeTrack(
            name="Empty MIDI",
            devices=[
                FakeDevice(
                    name="Only Power",
                    parameters=[
                        FakeDeviceParameter(
                            name="Device On", value=1.0, min=0.0, max=1.0
                        )
                    ],
                )
            ],
        )
        track.view.selected_device = None
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        send_control(controller, 0, 64)
        send_control(controller, 0, 127)
        self.assertEqual(surface.displays, [])
        self.assertIn(
            "F1Main: no context device parameter available", logs
        )

    def test_melodic_fallback_finds_nested_device_in_paramless_rack(self):
        nested = make_device("Nested", 8)
        rack = FakeDevice(name="Rack", parameters=[])
        rack.chains = [FakeChain(devices=[nested])]
        track = FakeTrack(name="Synth", devices=[rack])
        track.view.selected_device = None
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(nested.parameters[0].value, 1.0)

    def test_selected_device_without_parameters_is_idle(self):
        device = make_device("Empty", 0)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        send_control(controller, 0, 64)
        send_control(controller, 0, 127)
        self.assertEqual(surface.displays, [])

    def test_melodic_mode_uses_track_view_selected_device_not_first_device(self):
        first = make_device("First", 8, value=0.5)
        selected = make_device("Selected", 8, value=0.5)
        track = FakeTrack(name="Synth", devices=[first, selected])
        track.view.selected_device = selected
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 0)

        self.assertEqual(selected.parameters[0].value, 0.0)
        self.assertEqual(first.parameters[0].value, 0.5)

    def test_drum_mode_uses_first_device_in_active_pad_first_chain(self):
        device_a = make_device("PadDevice", 8, value=0.5)
        second_device = make_device("SecondInChain", 8, value=0.5)
        other_chain_device = make_device("OtherChain", 8, value=0.5)
        device_b = make_device("OtherPadDevice", 8, value=0.5)
        pads = [
            FakeDrumPad(
                note=36,
                chains=[
                    FakeChain(devices=[device_a, second_device]),
                    FakeChain(devices=[other_chain_device]),
                ],
            ),
            FakeDrumPad(note=37, chains=[FakeChain(devices=[device_b])]),
        ]
        song, track, rack = drum_pad_song(pads)
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        latch_control(controller, 0)
        send_control(controller, 0, 127)

        self.assertEqual(device_a.parameters[0].value, 1.0)
        self.assertEqual(second_device.parameters[0].value, 0.5)
        self.assertEqual(other_chain_device.parameters[0].value, 0.5)
        self.assertEqual(device_b.parameters[0].value, 0.5)

    def test_drum_mode_active_pad_change_resolves_new_context_device(self):
        device_a = make_device("PadA", 8, value=0.5)
        device_b = make_device("PadB", 8, value=0.5)
        pads = [
            FakeDrumPad(note=36, chains=[FakeChain(devices=[device_a])]),
            FakeDrumPad(note=37, chains=[FakeChain(devices=[device_b])]),
        ]
        song, track, rack = drum_pad_song(pads)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device_a.parameters[0].value, 1.0)

        controller.handle(PadPress(index=1))
        controller.handle(PadRelease(index=1))
        latch_control(controller, 0)
        send_control(controller, 0, 0)

        self.assertEqual(device_b.parameters[0].value, 0.0)
        self.assertEqual(device_a.parameters[0].value, 1.0)

    def test_drum_pad_with_chain_without_devices_is_idle(self):
        pad = FakeDrumPad.populated(36)
        song, track, rack = drum_pad_song([pad])
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        for control in range(8):
            send_control(controller, control, 0)
            send_control(controller, control, 127)
        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(surface.displays, [])
        self.assertFalse(hasattr(pad, "parameters"))

    def test_drum_pad_without_populated_pad_is_idle(self):
        song, track, rack = drum_pad_song([])
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        send_control(controller, 0, 64)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(surface.displays, [])

    def test_non_midi_track_has_idle_device_controls(self):
        track = FakeTrack(name="Audio", has_midi_input=False)
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.track_mode, TrackMode.NONE)
        send_control(controller, 0, 64)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(surface.displays, [])


class ParameterBankMappingTests(unittest.TestCase):
    def test_knobs_and_faders_map_to_bank_parameters_1_to_8(self):
        device = make_device("Drift", 8, value=0.5)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        for control in range(8):
            latch_control(controller, control)
            send_control(controller, control, 127)
            self.assertAlmostEqual(device.parameters[control].value, 1.0)
            send_control(controller, control, 0)
            self.assertAlmostEqual(device.parameters[control].value, 0.0)

    def test_absolute_cc_maps_to_parameter_min_max_range(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Cutoff", value=15.0, min=10.0, max=20.0),
            ],
        )
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        # Current normalized value is 0.5 -> target CC 63.5; 64 catches.
        send_control(controller, 0, 64)
        self.assertEqual(device.parameters[0].value, 15.0)
        send_control(controller, 0, 64)
        self.assertAlmostEqual(device.parameters[0].value, 10.0 + (64 / 127.0) * 10.0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 20.0)
        send_control(controller, 0, 0)
        self.assertEqual(device.parameters[0].value, 10.0)


    def test_device_parameters_beyond_first_eight_require_bank_navigation(self):
        device = make_device("Drift", 12, value=0.5)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 1.0)
        controller.handle(ButtonPress(name="S4"))
        latch_control(controller, 7)
        send_control(controller, 7, 127)
        self.assertEqual(device.parameters[7].value, 1.0)
        self.assertEqual(device.parameters[8].value, 0.5)
        self.assertEqual(device.parameters[11].value, 0.5)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="CAPTURE"))
        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[8].value, 1.0)
        self.assertEqual(device.parameters[0].value, 1.0)

    def test_controls_work_in_select_and_steps_modes(self):
        device = make_device("Drift", 8, value=0.5)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 1.0)

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        latch_control(controller, 4)
        send_control(controller, 4, 0)
        self.assertEqual(device.parameters[4].value, 0.0)

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.SELECT)
        latch_control(controller, 3)
        send_control(controller, 3, 0)
        self.assertEqual(device.parameters[3].value, 0.0)

    def test_drum_mode_controls_work_in_select_and_steps_modes(self):
        device = make_device("PadDevice", 8, value=0.5)
        pad = FakeDrumPad(note=36, chains=[FakeChain(devices=[device])])
        song, track, rack = drum_pad_song([pad])
        controller, surface, logs, backend = build_controller(song)

        controller.handle(ButtonPress(name="BROWSE"))
        latch_control(controller, 5)
        send_control(controller, 5, 127)
        self.assertEqual(device.parameters[5].value, 1.0)

        controller.handle(ButtonPress(name="BROWSE"))
        latch_control(controller, 2)
        send_control(controller, 2, 0)
        self.assertEqual(device.parameters[2].value, 0.0)




def value_scaling_step(parameter_norm, previous_cc, cc):
    """Expected normalized value-scaling target for one CC movement."""
    previous_norm = max(0.0, min(1.0, previous_cc / 127.0))
    control_norm = max(0.0, min(1.0, cc / 127.0))
    delta = control_norm - previous_norm
    if delta > 0:
        remaining = max(1.0 - previous_norm, 1.0 / 127.0)
        norm = parameter_norm + delta * (1.0 - parameter_norm) / remaining
    else:
        remaining = max(previous_norm, 1.0 / 127.0)
        norm = parameter_norm + delta * parameter_norm / remaining
    return max(0.0, min(1.0, norm))


class ValueScalingTakeoverTests(unittest.TestCase):
    def test_value_scaling_moves_immediately_and_displays_value(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Level", value=50.0, min=0.0, max=127.0),
            ],
        )
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        # First CC seeds the physical position without changing the parameter.
        send_control(controller, 0, 10)
        self.assertEqual(device.parameters[0].value, 50.0)
        self.assertEqual(surface.displays, [])

        # The next movement changes the parameter immediately (no pickup wait).
        send_control(controller, 0, 20)
        expected_norm = value_scaling_step(50.0 / 127.0, 10, 20)
        self.assertAlmostEqual(
            device.parameters[0].value, expected_norm * 127.0, places=6
        )
        self.assertNotEqual(device.parameters[0].value, 50.0)
        self.assertEqual(controller.display_value, int(round(expected_norm * 127)))

        # Moving to the rail converges and engages 1:1 absolute tracking.
        send_control(controller, 0, 127)
        self.assertAlmostEqual(device.parameters[0].value, 127.0)
        self.assertEqual(controller.display_value, 127)
        send_control(controller, 0, 64)
        self.assertAlmostEqual(device.parameters[0].value, 64.0)
        self.assertEqual(controller.display_value, 64)

    def test_value_scaling_downward_converges_smoothly(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Level", value=100.0, min=0.0, max=127.0),
            ],
        )
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        send_control(controller, 0, 80)
        self.assertEqual(device.parameters[0].value, 100.0)
        send_control(controller, 0, 60)
        expected = value_scaling_step(100.0 / 127.0, 80, 60)
        self.assertAlmostEqual(
            device.parameters[0].value, expected * 127.0, places=6
        )
        self.assertLess(device.parameters[0].value, 100.0)
        send_control(controller, 0, 0)
        self.assertAlmostEqual(device.parameters[0].value, 0.0)
        self.assertEqual(controller.display_value, 0)

    def test_first_control_event_seeds_position_without_jump(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Level", value=64.0, min=0.0, max=127.0),
            ],
        )
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        send_control(controller, 0, 0)
        self.assertEqual(device.parameters[0].value, 64.0)
        self.assertEqual(surface.displays, [])
        send_control(controller, 0, 127)
        self.assertAlmostEqual(device.parameters[0].value, 127.0)
        self.assertEqual(controller.display_value, 127)

    def test_value_scaling_is_per_control(self):
        device = make_device("Drift", 8, value=0.5)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 1.0)

        # F1 has not been used yet; its first CC only seeds the position.
        send_control(controller, 4, 10)
        self.assertEqual(device.parameters[4].value, 0.5)
        self.assertEqual(device.parameters[0].value, 1.0)
        send_control(controller, 4, 20)
        expected = value_scaling_step(0.5, 10, 20)
        self.assertAlmostEqual(
            device.parameters[4].value, expected, places=6
        )
        self.assertNotEqual(device.parameters[4].value, 0.5)
        send_control(controller, 4, 127)
        self.assertAlmostEqual(device.parameters[4].value, 1.0)

    def test_device_change_value_scales_without_pickup_wait(self):
        device_a = FakeDevice(
            name="A",
            parameters=[FakeDeviceParameter(name="P0", value=100.0, min=0.0, max=127.0)],
        )
        device_b = FakeDevice(
            name="B",
            parameters=[FakeDeviceParameter(name="P0", value=50.0, min=0.0, max=127.0)],
        )
        track = FakeTrack(name="Synth", devices=[device_a, device_b])
        track.view.selected_device = device_a
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0, 100.0 / 127.0)
        send_control(controller, 0, 127)
        self.assertEqual(device_a.parameters[0].value, 127.0)

        track.view.selected_device = device_b
        controller.handle(Refresh())
        send_control(controller, 0, 120)
        expected = value_scaling_step(50.0 / 127.0, 127, 120)
        self.assertAlmostEqual(
            device_b.parameters[0].value, expected * 127.0, places=6
        )
        self.assertNotEqual(device_b.parameters[0].value, 50.0)
        self.assertNotEqual(device_b.parameters[0].value, 127.0)

    def test_refresh_with_same_device_keeps_engaged_control(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Level", value=50.0, min=0.0, max=127.0),
            ],
        )
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0, 50.0 / 127.0)
        controller.handle(Refresh())
        send_control(controller, 0, 100)
        self.assertEqual(device.parameters[0].value, 100.0)


class DeviceParameterDisplayTests(unittest.TestCase):
    def test_knob_and_fader_movements_show_normalized_parameter_values(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Cutoff", value=15.0, min=10.0, max=20.0),
                FakeDeviceParameter(name="P2", value=0.5),
                FakeDeviceParameter(name="P3", value=0.5),
                FakeDeviceParameter(name="P4", value=0.5),
                FakeDeviceParameter(name="Level", value=64.0, min=0.0, max=127.0),
                FakeDeviceParameter(name="P6", value=0.5),
                FakeDeviceParameter(name="P7", value=0.5),
                FakeDeviceParameter(name="P8", value=0.5),
            ],
        )
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        # Matching baseline engages K1, then the next CC writes and displays 127.
        send_control(controller, 0, 64)
        send_control(controller, 0, 127)
        self.assertAlmostEqual(device.parameters[0].value, 20.0)
        self.assertEqual(controller.display_value, 127)
        self.assertEqual(surface.status_messages[-1], "F1: Cutoff — 127")

        # F1 maps to the fifth parameter; its display also uses 0-127.
        send_control(controller, 4, 64)
        send_control(controller, 4, 0)
        self.assertAlmostEqual(device.parameters[4].value, 0.0)
        self.assertEqual(controller.display_value, 0)
        self.assertEqual(surface.status_messages[-1], "F1: Level — 0")
        send_control(controller, 4, 32)
        self.assertEqual(controller.display_value, 32)
        self.assertEqual(surface.status_messages[-1], "F1: Level — 32")

    def test_failed_parameter_write_does_not_change_display(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Level", value=64.0, min=0.0, max=127.0),
            ],
        )
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)
        send_control(controller, 0, 64)
        before = controller.display_value
        backend.set_device_parameter = lambda *args: False
        send_control(controller, 0, 100)
        self.assertEqual(controller.display_value, 91)
        self.assertIn(
            "F1Main: failed to set device parameter", surface.status_messages
        )


class DeviceParameterFilterTests(unittest.TestCase):
    def test_backend_filters_device_on_and_preserves_raw_index_for_writes(self):
        raw = [
            FakeDeviceParameter(name="Device On", value=1.0, min=0.0, max=1.0),
            FakeDeviceParameter(name="Cutoff", value=0.25, min=0.0, max=2.0),
            FakeDeviceParameter(name="Device Active", value=1.0, min=0.0, max=1.0),
            FakeDeviceParameter(name="Resonance", value=0.5, min=0.0, max=1.0),
        ]
        device = FakeDevice(name="Drift", parameters=raw)
        backend = FakeLomBackend(FakeSong())

        parameters = backend.device_parameters(device)
        self.assertEqual([p.name for p in parameters], ["Cutoff", "Resonance"])
        self.assertEqual([p.index for p in parameters], [1, 3])

        self.assertTrue(backend.set_device_parameter(device, parameters[0].index, 1.5))
        self.assertEqual(raw[1].value, 1.5)
        self.assertEqual(raw[0].value, 1.0)
        self.assertTrue(backend.set_device_parameter(device, parameters[1].index, 0.25))
        self.assertEqual(raw[3].value, 0.25)

    def test_first_control_maps_to_first_real_parameter_not_power(self):
        raw = [
            FakeDeviceParameter(name="Device On", value=1.0, min=0.0, max=1.0),
            FakeDeviceParameter(name="Cutoff", value=0.5, min=0.0, max=1.0),
            FakeDeviceParameter(name="Resonance", value=0.5, min=0.0, max=1.0),
        ]
        device = FakeDevice(name="Drift", parameters=raw)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(raw[0].value, 1.0)
        self.assertEqual(raw[1].value, 1.0)
        self.assertEqual(raw[2].value, 0.5)

    def test_rack_power_filtered_and_banks_map_macros(self):
        raw = [FakeDeviceParameter(name="Device On", value=1.0, min=0.0, max=1.0)]
        raw.extend(
            FakeDeviceParameter(
                name="Macro %d" % index, value=0.5, min=0.0, max=1.0
            )
            for index in range(1, 17)
        )
        device = FakeDevice(name="Instrument Rack", parameters=raw)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(raw[0].value, 1.0)
        self.assertEqual(raw[1].value, 1.0)
        self.assertEqual(raw[2].value, 0.5)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="CAPTURE"))
        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(raw[1].value, 1.0)
        self.assertEqual(raw[9].value, 1.0)
        self.assertEqual(raw[2].value, 0.5)


class DeviceBankNavigationTests(unittest.TestCase):
    @staticmethod
    def _enter_bank(controller, delta):
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(EncoderDelta(delta=delta))
        controller.handle(ButtonRelease(name="CAPTURE"))

    def test_capture_toggles_record_on_release_not_press(self):
        device = make_device("Drift", 8, value=0.5)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        controller.handle(ButtonPress(name="CAPTURE"))
        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertTrue(controller.recording)
        self.assertTrue(song.session_record)

        controller.handle(ButtonPress(name="CAPTURE"))
        self.assertTrue(controller.recording)
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)

    def test_capture_encoder_wraps_banks_and_shows_display_and_status(self):
        device = make_device("Drift", 16, value=0.5)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        self._enter_bank(controller, 1)
        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        self.assertEqual(controller.display_value, 2)
        self.assertIn(
            "F1: Parameter bank 2/2 — Default 2 — K: P8, P9, P10, P11; F: P12, P13, P14, P15",
            surface.status_messages[-1],
        )

        self._enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 1)
        self.assertIn("F1: Parameter bank 1/2", surface.status_messages[-1])

        self._enter_bank(controller, -1)
        self.assertEqual(controller.display_value, 2)
        self.assertIn("F1: Parameter bank 2/2", surface.status_messages[-1])

    def test_capture_encoder_with_single_bank_is_feedback_only(self):
        device = make_device("Drift", 8, value=0.5)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        self._enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 1)
        self.assertIn("F1: Parameter bank 1/1", surface.status_messages[-1])
        self.assertFalse(controller.recording)
        self.assertEqual(controller._device_controls.bank_number, 1)

    def test_capture_encoder_without_context_device_reports_error(self):
        track = FakeTrack(name="Audio", has_midi_input=False)
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        self._enter_bank(controller, 1)
        self.assertFalse(controller.recording)
        self.assertIn(
            "F1Main: no context device parameter available",
            surface.status_messages,
        )
        self.assertIn(
            "F1Main: no context device parameter available", logs
        )

    def test_capture_encoder_takes_precedence_in_steps_and_overlay(self):
        from F1Main.controller import OverlayMode
        from tests.fixtures import make_device as fixture_device

        device = make_device("Drift", 16, value=0.5)
        song, track, _ = melodic_device_song(device=device)
        from tests.fixtures import FakeClock

        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        # Enter Scale/Key overlay.
        controller.handle(ButtonPress(name="TYPE"))
        clock.advance(0.6)
        controller.handle(Refresh())
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        scale_before = controller._scale_name

        self._enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller._scale_name, scale_before)

        # Exit overlay, then Steps: capture+encoder still navigates banks.
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        self._enter_bank(controller, -1)
        self.assertEqual(controller.display_value, 1)

    def test_bank_change_reengages_value_scaling(self):
        device = make_device("Drift", 16, value=0.5)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 1.0)

        self._enter_bank(controller, 1)
        send_control(controller, 0, 120)
        expected = value_scaling_step(0.5, 127, 120)
        self.assertAlmostEqual(
            device.parameters[8].value, expected, places=6
        )
        self.assertNotEqual(device.parameters[8].value, 1.0)

    def test_bank_memory_restores_per_track_and_device(self):
        device_a = make_device("A", 16, value=0.5)
        device_b = make_device("B", 8, value=0.5)
        track_a = FakeTrack(name="A", devices=[device_a])
        track_a.view.selected_device = device_a
        track_b = FakeTrack(name="B", devices=[device_b])
        track_b.view.selected_device = device_b
        song = FakeSong(tracks=[track_a, track_b])
        song.select_track(track_a)
        controller, surface, logs, backend = build_controller(song)

        self._enter_bank(controller, 1)
        self.assertEqual(controller._device_controls.bank_number, 2)
        self.assertEqual(controller._device_controls.bank_count, 2)

        song.select_track(track_b)
        controller.handle(Refresh())
        self.assertEqual(controller._device_controls.bank_number, 1)

        song.select_track(track_a)
        controller.handle(Refresh())
        self.assertEqual(controller._device_controls.bank_number, 2)
        self.assertEqual(controller._device_controls.bank_count, 2)

        # Bank 2 still maps K1 to parameter index 8.
        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device_a.parameters[8].value, 1.0)
        self.assertEqual(device_a.parameters[0].value, 0.5)

    def test_bank_memory_is_separate_per_device_on_same_track(self):
        device_a = make_device("A", 16, value=0.5)
        device_b = make_device("B", 16, value=0.5)
        track = FakeTrack(name="Track", devices=[device_a, device_b])
        track.view.selected_device = device_a
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        self._enter_bank(controller, 1)
        self.assertEqual(controller._device_controls.bank_number, 2)

        track.view.selected_device = device_b
        controller.handle(Refresh())
        self.assertEqual(controller._device_controls.bank_number, 1)

        track.view.selected_device = device_a
        controller.handle(Refresh())
        self.assertEqual(controller._device_controls.bank_number, 2)

DRIFT_PERSONAL_NAMES = (
    "Osc 1 Wave",
    "Osc 1 Oct",
    "Osc 1 Shape",
    "Osc 1 Gain",
    "Env 1 Attack",
    "Env 1 Decay",
    "Env 1 Sustain",
    "Env 1 Release",
    "LP Freq",
    "LP Res",
    "HP Freq",
    "LP Mod Amt 1",
    "Env 2 Attack",
    "Env 2 Decay",
    "Env 2 Sustain",
    "Env 2 Release",
    "Osc 2 Wave",
    "Osc 2 Oct",
    "Osc 2 Detune",
    "Osc 2 Gain",
    "Noise Gain",
    "LP Type",
    "Key > LPF",
    "LP Mod Amt 2",
)

DRIFT_EXTRA_NAMES = (
    "Glide Time",
    "LFO Mode",
    "Voice Count",
    "Drift",
    "Noise On",
    "Transpose",
    "Osc 2 Flt On",
    "Spread",
    "Strength",
    "Thickness",
    "Volume",
)


def make_drift_device(
    extras=DRIFT_EXTRA_NAMES, omit=(), quantized=False
):
    names = ["Device On", *reversed(DRIFT_PERSONAL_NAMES), *extras]
    parameters = []
    for name in names:
        if name in omit:
            continue
        kwargs = {"name": name, "value": 0.5, "min": 0.0, "max": 1.0}
        if quantized and name in ("Osc 1 Wave", "Osc 2 Wave"):
            kwargs.update(
                value=0.0,
                min=0.0,
                max=4.0,
                is_quantized=True,
                value_items=["Sine", "Triangle", "Saw", "Square", "Wavetable"],
            )
        elif quantized and name == "LP Type":
            kwargs.update(
                value=0.0,
                min=0.0,
                max=2.0,
                is_quantized=True,
                value_items=["Lowpass", "Highpass", "Bandpass"],
            )
        parameters.append(FakeDeviceParameter(**kwargs))
    return FakeDevice(name="Drift", parameters=parameters)


def _enter_bank(controller, delta):
    controller.handle(ButtonPress(name="CAPTURE"))
    controller.handle(EncoderDelta(delta=delta))
    controller.handle(ButtonRelease(name="CAPTURE"))


class DriftPersonalBankTests(unittest.TestCase):
    def _setup(self, **kwargs):
        device = make_drift_device(**kwargs)
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)
        by_name = {parameter.name: parameter for parameter in device.parameters}
        return device, by_name, controller, surface

    def _assert_bank_controls(self, controller, by_name, expected):
        self.assertEqual(len(expected), 8)
        for control_index, name in enumerate(expected):
            send_control(controller, control_index, 64)
            send_control(controller, control_index, 127)
            self.assertAlmostEqual(
                by_name[name].value,
                1.0,
                msg="%s at control %d" % (name, control_index),
            )

    def test_drift_personal_banks_map_by_name_not_raw_order(self):
        device, by_name, controller, surface = self._setup()

        self.assertEqual(controller._device_controls.bank_number, 1)
        self.assertEqual(
            controller._device_controls.bank_name, "Osc 1 + Amp Env"
        )
        self._assert_bank_controls(
            controller,
            by_name,
            (
                "Osc 1 Wave",
                "Osc 1 Oct",
                "Osc 1 Shape",
                "Osc 1 Gain",
                "Env 1 Attack",
                "Env 1 Decay",
                "Env 1 Sustain",
                "Env 1 Release",
            ),
        )
        self.assertEqual(by_name["LP Freq"].value, 0.5)

        _enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 2)
        self.assertIn(
            "F1: Parameter bank 2/5 — Filter + Filter Env — K: LP Freq, LP Res, HP Freq, LP Mod Amt 1; F: Env 2 Attack, Env 2 Decay, Env 2 Sustain, Env 2 Release",
            surface.status_messages[-1],
        )
        self._assert_bank_controls(
            controller,
            by_name,
            (
                "LP Freq",
                "LP Res",
                "HP Freq",
                "LP Mod Amt 1",
                "Env 2 Attack",
                "Env 2 Decay",
                "Env 2 Sustain",
                "Env 2 Release",
            ),
        )
        self.assertEqual(by_name["Osc 2 Wave"].value, 0.5)

        _enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 3)
        self.assertIn(
            "F1: Parameter bank 3/5 — Osc 2 + Character — K: Osc 2 Wave, Osc 2 Oct, Osc 2 Detune, Osc 2 Gain; F: Noise Gain, LP Type, Key > LPF, LP Mod Amt 2",
            surface.status_messages[-1],
        )
        self._assert_bank_controls(
            controller,
            by_name,
            (
                "Osc 2 Wave",
                "Osc 2 Oct",
                "Osc 2 Detune",
                "Osc 2 Gain",
                "Noise Gain",
                "LP Type",
                "Key > LPF",
                "LP Mod Amt 2",
            ),
        )
        self.assertEqual(by_name["LP Freq"].value, 1.0)

    def test_drift_default_banks_compact_remaining_parameters(self):
        device, by_name, controller, surface = self._setup()

        _enter_bank(controller, 1)
        _enter_bank(controller, 1)
        _enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 4)
        self.assertIn(
            "F1: Parameter bank 4/5 — Default 1 — K: Glide Time, LFO Mode, Voice Count, Drift; F: Noise On, Transpose, Osc 2 Flt On, Spread",
            surface.status_messages[-1],
        )
        self._assert_bank_controls(
            controller,
            by_name,
            DRIFT_EXTRA_NAMES[:8],
        )

        _enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 5)
        self.assertIn(
            "F1: Parameter bank 5/5 — Default 2 — K: Strength, Thickness, Volume",
            surface.status_messages[-1],
        )
        send_control(controller, 0, 64)
        send_control(controller, 0, 127)
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        send_control(controller, 2, 64)
        send_control(controller, 2, 127)
        self.assertAlmostEqual(by_name["Strength"].value, 1.0)
        self.assertAlmostEqual(by_name["Thickness"].value, 1.0)
        self.assertAlmostEqual(by_name["Volume"].value, 1.0)

        # Wrap back to bank 1 and confirm personal bank name.
        _enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 1)
        self.assertIn(
            "F1: Parameter bank 1/5 — Osc 1 + Amp Env", surface.status_messages[-1]
        )

    def test_drift_missing_non_signature_parameter_leaves_control_empty(self):
        device, by_name, controller, surface = self._setup(omit=("Noise Gain",))
        _enter_bank(controller, 1)
        _enter_bank(controller, 1)  # bank 3, Osc 2 + Character

        displays_before = len(surface.displays)
        status_before = surface.status_messages[-1]
        send_control(controller, 4, 64)  # F1 Noise Gain placeholder
        send_control(controller, 4, 127)
        self.assertEqual(len(surface.displays), displays_before)
        self.assertEqual(surface.status_messages[-1], status_before)

        # Following slot F2 still maps to LP Type.
        send_control(controller, 5, 64)
        send_control(controller, 5, 127)
        self.assertAlmostEqual(by_name["LP Type"].value, 1.0)

    def test_drift_with_only_personal_parameters_has_no_default_banks(self):
        device, by_name, controller, surface = self._setup(extras=())
        self.assertEqual(controller._device_controls.bank_count, 3)
        _enter_bank(controller, 1)
        _enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 3)
        _enter_bank(controller, 1)
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(
            controller._device_controls.bank_name, "Osc 1 + Amp Env"
        )

    def test_partial_drift_signature_falls_back_to_default_banks(self):
        device, by_name, controller, surface = self._setup(omit=("LP Type",))
        self.assertEqual(
            controller._device_controls.bank_name, "Default 1"
        )
        # Raw order after filtered Device On begins with reversed personal list.
        send_control(controller, 0, 64)
        send_control(controller, 0, 127)
        self.assertAlmostEqual(by_name["LP Mod Amt 2"].value, 1.0)

    def test_drift_bank_memory_restores_between_tracks(self):
        device = make_drift_device()
        track_a = FakeTrack(name="DriftTrack", devices=[device])
        track_a.view.selected_device = device
        other = make_device("Other", 8, value=0.5)
        track_b = FakeTrack(name="OtherTrack", devices=[other])
        track_b.view.selected_device = other
        song = FakeSong(tracks=[track_a, track_b])
        song.select_track(track_a)
        controller, surface, logs, backend = build_controller(song)
        by_name = {parameter.name: parameter for parameter in device.parameters}

        _enter_bank(controller, 1)
        _enter_bank(controller, 1)
        self.assertEqual(controller._device_controls.bank_number, 3)

        song.select_track(track_b)
        controller.handle(Refresh())
        self.assertEqual(controller._device_controls.bank_number, 1)

        song.select_track(track_a)
        controller.handle(Refresh())
        self.assertEqual(controller._device_controls.bank_number, 3)
        self.assertEqual(
            controller._device_controls.bank_name, "Osc 2 + Character"
        )
        send_control(controller, 0, 64)
        send_control(controller, 0, 127)
        self.assertAlmostEqual(by_name["Osc 2 Wave"].value, 1.0)
        self.assertEqual(by_name["LP Freq"].value, 0.5)

    def test_drift_quantized_parameters_display_option_names(self):
        device, by_name, controller, surface = self._setup(quantized=True)
        wave = by_name["Osc 1 Wave"]

        # Seed the physical position at option 0, then choose option 5.
        send_control(controller, 0, 0)
        send_control(controller, 0, 127)
        self.assertEqual(wave.value, 4.0)
        self.assertEqual(controller.display_value, 5)
        self.assertEqual(
            surface.status_messages[-1], "F1: Osc 1 Wave — Wavetable"
        )

        send_control(controller, 0, 32)
        self.assertEqual(wave.value, 1.0)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(
            surface.status_messages[-1], "F1: Osc 1 Wave — Triangle"
        )

        _enter_bank(controller, 1)
        _enter_bank(controller, 1)  # Bank 3; F2 = LP Type
        lp_type = by_name["LP Type"]
        send_control(controller, 5, 0)
        send_control(controller, 5, 127)
        self.assertEqual(lp_type.value, 2.0)
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(surface.status_messages[-1], "F1: LP Type — Bandpass")


class QuantizedParameterEdgeTests(unittest.TestCase):
    def test_quantized_value_scaling_and_duplicate_option_coalescing(self):
        wave = FakeDeviceParameter(
            name="Wave",
            value=2.0,
            min=0.0,
            max=3.0,
            is_quantized=True,
            value_items=["Sine", "Triangle", "Saw", "Square"],
        )
        device = FakeDevice(name="Synth", parameters=[wave])
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        send_control(controller, 0, 0)
        self.assertEqual(wave.value, 2.0)
        send_control(controller, 0, 127)
        self.assertEqual(wave.value, 3.0)
        self.assertEqual(controller.display_value, 4)
        self.assertEqual(surface.status_messages[-1], "F1: Wave — Square")

        # Direct absolute movement now; repeated CC for the same option is inert.
        send_control(controller, 0, 64)
        self.assertEqual(wave.value, 2.0)
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(surface.status_messages[-1], "F1: Wave — Saw")
        count = len(surface.status_messages)
        send_control(controller, 0, 64)
        self.assertEqual(len(surface.status_messages), count)

        send_control(controller, 0, 0)
        self.assertEqual(wave.value, 0.0)
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(surface.status_messages[-1], "F1: Wave — Sine")

    def test_quantized_boolean_without_value_items_steps_in_two_values(self):
        gate = FakeDeviceParameter(
            name="Gate",
            value=1.0,
            min=0.0,
            max=1.0,
            is_quantized=True,
        )
        device = FakeDevice(name="Synth", parameters=[gate])
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        send_control(controller, 0, 127)  # baseline matches current 1.0
        send_control(controller, 0, 0)
        self.assertEqual(gate.value, 0.0)
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(surface.status_messages[-1], "F1: Gate — 1")
        send_control(controller, 0, 127)
        self.assertEqual(gate.value, 1.0)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(surface.status_messages[-1], "F1: Gate — 2")

    def test_quantized_write_failure_leaves_display_and_status_intact(self):
        wave = FakeDeviceParameter(
            name="Wave",
            value=0.0,
            min=0.0,
            max=2.0,
            is_quantized=True,
            value_items=["Sine", "Triangle", "Saw"],
        )
        device = FakeDevice(name="Synth", parameters=[wave])
        song, track, _ = melodic_device_song(device=device)
        controller, surface, logs, backend = build_controller(song)
        send_control(controller, 0, 0)
        send_control(controller, 0, 127)
        display_before = controller.display_value
        status_before = surface.status_messages[-1]
        backend.set_device_parameter = lambda *args: False
        send_control(controller, 0, 64)
        self.assertEqual(controller.display_value, display_before)
        self.assertEqual(surface.status_messages[-1], "F1Main: failed to set device parameter")
        self.assertNotEqual(surface.status_messages[-1], status_before)
        self.assertEqual(wave.value, 2.0)


class DeviceParameterMetadataTests(unittest.TestCase):
    def test_backend_reads_quantized_and_value_items_metadata(self):
        raw = FakeDeviceParameter(
            name="Wave",
            value=2.0,
            min=0.0,
            max=3.0,
            is_quantized=True,
            value_items=["Sine", "Triangle", "Saw", "Square"],
        )
        device = FakeDevice(name="Synth", parameters=[raw])
        backend = FakeLomBackend(FakeSong())
        parameters = backend.device_parameters(device)
        self.assertEqual(len(parameters), 1)
        self.assertTrue(parameters[0].is_quantized)
        self.assertEqual(
            parameters[0].value_items, ("Sine", "Triangle", "Saw", "Square")
        )

    def test_backend_malformed_value_items_is_safe(self):
        class BadItems:
            name = "Wave"
            min = 0.0
            max = 1.0
            value = 0.5
            is_quantized = True

            @property
            def value_items(self):
                raise RuntimeError("unavailable")

        class StringItems(BadItems):
            value_items = "not-a-list"

        backend = FakeLomBackend(FakeSong())
        first = backend.device_parameters(FakeDevice(parameters=[BadItems()]))[0]
        self.assertEqual(first.value_items, ())
        second = backend.device_parameters(FakeDevice(parameters=[StringItems()]))[0]
        self.assertEqual(second.value_items, ())


class DeviceBackendTests(unittest.TestCase):
    def test_backend_device_parameters_read_and_write_with_clamping(self):
        parameter = FakeDeviceParameter(
            name="Cutoff", value=0.25, min=0.0, max=2.0
        )
        device = FakeDevice(name="Drift", parameters=[parameter])
        backend = FakeLomBackend(FakeSong())

        parameters = backend.device_parameters(device)
        self.assertEqual(len(parameters), 1)
        self.assertEqual(parameters[0].index, 0)
        self.assertEqual(parameters[0].name, "Cutoff")
        self.assertEqual(parameters[0].min, 0.0)
        self.assertEqual(parameters[0].max, 2.0)
        self.assertEqual(parameters[0].value, 0.25)

        self.assertTrue(backend.set_device_parameter(device, 0, 1.5))
        self.assertEqual(parameter.value, 1.5)
        self.assertEqual(backend.device_parameters(device)[0].value, 1.5)

        self.assertTrue(backend.set_device_parameter(device, 0, 5.0))
        self.assertEqual(parameter.value, 2.0)
        self.assertTrue(backend.set_device_parameter(device, 0, -1.0))
        self.assertEqual(parameter.value, 0.0)

        self.assertFalse(backend.set_device_parameter(device, 1, 0.5))
        self.assertFalse(backend.set_device_parameter(device, -1, 0.5))
        self.assertFalse(backend.set_device_parameter(None, 0, 0.5))

    def test_backend_device_parameter_access_is_defensive(self):
        backend = FakeLomBackend(FakeSong())

        self.assertEqual(backend.device_parameters(None), ())
        self.assertEqual(backend.device_parameters(object()), ())

        class BrokenDevice:
            @property
            def parameters(self):
                raise RuntimeError("device gone")

        self.assertEqual(backend.device_parameters(BrokenDevice()), ())
        self.assertFalse(backend.set_device_parameter(BrokenDevice(), 0, 0.5))

        class UnsettableParameter:
            name = "Frozen"
            min = 0.0
            max = 1.0
            value = 0.5

            def __setattr__(self, key, value):
                raise RuntimeError("read only")

        device = FakeDevice(name="Frozen", parameters=[])
        device.parameters = [UnsettableParameter()]
        parameters = backend.device_parameters(device)
        self.assertEqual(len(parameters), 1)
        self.assertEqual(parameters[0].name, "Frozen")
        self.assertFalse(backend.set_device_parameter(device, 0, 1.0))

    def test_backend_drum_pad_device_returns_first_device_of_first_chain(self):
        device_a = make_device("PadA", 8)
        device_b = make_device("PadB", 8)
        device_c = make_device("OtherChain", 8)
        rack = FakeDevice(
            name="Drum Rack",
            drum_pads=[
                FakeDrumPad(
                    note=36,
                    chains=[
                        FakeChain(devices=[device_a, device_b]),
                        FakeChain(devices=[device_c]),
                    ],
                ),
                FakeDrumPad(note=37, chains=[]),
            ],
            has_drum_pads=True,
            can_have_drum_pads=True,
        )
        track = FakeTrack(name="Drums", devices=[rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = FakeLomBackend(song)

        self.assertIs(backend.drum_pad_device(0), device_a)
        self.assertIsNone(backend.drum_pad_device(1))
        self.assertIsNone(backend.drum_pad_device(2))
        self.assertIsNone(backend.drum_pad_device(-1))
        self.assertIsNone(backend.drum_pad_device(99))

        selected = make_device("Selected", 8)
        track.view.selected_device = selected
        self.assertIs(backend.selected_device(), selected)
        track.view.selected_device = None
        self.assertIsNone(backend.selected_device())


class DeviceControlsShellTests(unittest.TestCase):
    def setUp(self):
        from tests.fakes.framework import (
            disable_f1bridge_coremidi,
            disable_f1hid_helper,
            FakeCInstance,
            install_fake_framework,
            reset_fake_framework,
        )

        reset_fake_framework()
        install_fake_framework()
        import F1Bridge
        import F1Main
        disable_f1bridge_coremidi(self)
        disable_f1hid_helper(self)

        self.create_main = F1Main.create_instance
        self.create_bridge = F1Bridge.create_instance
        self.FakeCInstance = FakeCInstance
        self.device = make_device("Drift", 16, value=0.5)
        self.track = FakeTrack(name="Synth", devices=[self.device])
        self.track.view.selected_device = self.device
        self.song = FakeSong(tracks=[self.track])
        self.song.select_track(self.track)
        self.main_c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)

    @staticmethod
    def find_control(surface, cc):
        for control in surface.controls:
            if control.message_identifier() == cc:
                return control
        raise AssertionError("No registered control for CC %d" % cc)

    def _create_with_bridge(self):
        self.create_bridge(self.bridge_c_instance)
        return self.create_main(self.main_c_instance)

    def test_knob_and_fader_ccs_control_selected_device_parameters(self):
        main = self._create_with_bridge()

        knob_1 = self.find_control(main, control_map.KNOB_CCS[0])
        knob_1.receive_value(64)
        knob_1.receive_value(127)
        self.assertEqual(self.device.parameters[0].value, 1.0)

        fader_1 = self.find_control(main, control_map.FADER_CCS[0])
        fader_1.receive_value(64)
        fader_1.receive_value(0)
        self.assertEqual(self.device.parameters[4].value, 0.0)

    def test_s4_and_s3_buttons_shift_octave_not_device_parameters(self):
        main = self._create_with_bridge()

        s4 = self.find_control(main, control_map.S4_CC)
        s4.receive_value(127)
        s4.receive_value(0)
        self.assertIsNotNone(main._controller)
        self.assertEqual(main._controller.active_selection.notes, (72,))
        self.assertIn((0xBC, control_map.DISPLAY_CC, 1), self.main_c_instance.sent_midi)

        s3 = self.find_control(main, control_map.S3_CC)
        s3.receive_value(127)
        s3.receive_value(0)
        self.assertEqual(main._controller.active_selection.notes, (60,))
        self.assertEqual(self.device.parameters[0].value, 0.5)
        self.assertEqual(self.device.parameters[8].value, 0.5)

    def test_controls_remain_active_in_steps_mode_via_shell(self):
        main = self._create_with_bridge()

        browse = self.find_control(main, control_map.BROWSE_CC)
        browse.receive_value(127)
        browse.receive_value(0)

        knob_1 = self.find_control(main, control_map.KNOB_CCS[0])
        knob_1.receive_value(64)
        knob_1.receive_value(0)
        self.assertEqual(self.device.parameters[0].value, 0.0)


if __name__ == "__main__":
    unittest.main()
