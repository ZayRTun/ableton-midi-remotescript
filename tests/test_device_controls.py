import unittest

from F1Main import control_map
from F1Main.backend import ClipKind, SelectedClipState, TrackMode
from F1Main.controller import PadMode, SequencerController
from F1Main.events import (
    ButtonPress,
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
    FakeLiveBackend,
    FakeSong,
    FakeTrack,
)
from tests.fakes.surface import FakeNoteBridge, FakeSurfaceOutput


def make_device(name="Device", parameter_count=8, value=0.5):
    parameters = [
        FakeDeviceParameter(
            name="P%d" % index,
            value=value,
            min=0.0,
            max=1.0,
        )
        for index in range(parameter_count)
    ]
    return FakeDevice(name=name, parameters=parameters)


def melodic_song(device=None, value=0.5):
    if device is None:
        device = make_device("Drift", parameter_count=8, value=value)
    track = FakeTrack(name="Synth", devices=[device])
    track.view.selected_device = device
    song = FakeSong(tracks=[track])
    song.select_track(track)
    return song, track, device


def drum_song(pads, devices=None):
    rack = FakeDevice(
        name="Drum Rack",
        drum_pads=list(pads),
        has_drum_pads=True,
        can_have_drum_pads=True,
    )
    track = FakeTrack(name="Drums", devices=list(devices or [rack]))
    song = FakeSong(tracks=[track])
    song.select_track(track)
    return song, track, rack


def build_controller(song):
    backend = FakeLiveBackend(song)
    surface = FakeSurfaceOutput()
    logs = []
    controller = SequencerController(
        backend=backend,
        bridge=FakeNoteBridge(),
        surface=surface,
        log_message=logs.append,
    )
    return controller, surface, logs, backend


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
        song, track, device = melodic_song()
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.bank_count, 1)
        self.assertEqual(controller.bank_number, 1)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 1.0)

    def test_melodic_missing_selected_device_is_idle(self):
        device = make_device("Drift", 8)
        track = FakeTrack(name="Synth", devices=[device])
        track.view.selected_device = None
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.bank_count, 0)
        for control in range(8):
            send_control(controller, control, 0)
            send_control(controller, control, 127)
        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonPress(name="S4"))

        self.assertEqual(surface.displays, [])
        self.assertEqual([p.value for p in device.parameters], [0.5] * 8)

    def test_selected_device_without_parameters_is_idle(self):
        device = make_device("Empty", 0)
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.bank_count, 0)
        send_control(controller, 0, 64)
        send_control(controller, 0, 127)
        controller.handle(ButtonPress(name="S4"))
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
        song, track, rack = drum_song(pads)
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
        song, track, rack = drum_song(pads)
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
        song, track, rack = drum_song([pad])
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        self.assertEqual(controller.bank_count, 0)
        for control in range(8):
            send_control(controller, control, 0)
            send_control(controller, control, 127)
        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(surface.displays, [])
        self.assertFalse(hasattr(pad, "parameters"))

    def test_drum_pad_without_populated_pad_is_idle(self):
        song, track, rack = drum_song([])
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        self.assertEqual(controller.bank_count, 0)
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
        song, track, _ = melodic_song(device=device)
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
        song, track, _ = melodic_song(device=device)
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

    def test_s4_and_s3_page_across_banks_and_wrap(self):
        device = make_device("Drift", 17, value=0.5)
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        self.assertEqual(controller.bank_count, 3)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.display_value, 2)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.display_value, 3)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.display_value, 1)
        controller.handle(ButtonPress(name="S3"))
        self.assertEqual(controller.display_value, 3)
        controller.handle(ButtonPress(name="S3"))
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(surface.displays, [2, 3, 1, 3, 2])

    def test_bank_change_remaps_controls_without_writing_parameters(self):
        device = make_device("Drift", 16, value=0.5)
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.bank_number, 2)
        self.assertEqual([p.value for p in device.parameters], [0.5] * 16)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[8].value, 1.0)
        self.assertEqual(device.parameters[0].value, 0.5)

        latch_control(controller, 7)
        send_control(controller, 7, 0)
        self.assertEqual(device.parameters[15].value, 0.0)

        controller.handle(ButtonPress(name="S3"))
        self.assertEqual(controller.display_value, 1)
        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 1.0)
        self.assertEqual(device.parameters[8].value, 1.0)

    def test_last_partial_bank_ignores_missing_parameters(self):
        device = make_device("Drift", 17, value=0.5)
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.bank_number, 3)
        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[16].value, 1.0)
        for control in range(1, 8):
            latch_control(controller, control)
            send_control(controller, control, 127)
        self.assertEqual(
            [p.value for p in device.parameters[:16]], [0.5] * 16
        )

    def test_single_bank_s3_s4_are_no_ops(self):
        device = make_device("Drift", 8, value=0.5)
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonPress(name="S4"))

        self.assertEqual(controller.bank_number, 1)
        self.assertEqual(surface.displays, [])
        self.assertEqual([p.value for p in device.parameters], [0.5] * 8)

    def test_controls_work_in_select_and_steps_modes(self):
        device = make_device("Drift", 8, value=0.5)
        song, track, _ = melodic_song(device=device)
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
        song, track, rack = drum_song([pad])
        controller, surface, logs, backend = build_controller(song)

        controller.handle(ButtonPress(name="BROWSE"))
        latch_control(controller, 5)
        send_control(controller, 5, 127)
        self.assertEqual(device.parameters[5].value, 1.0)

        controller.handle(ButtonPress(name="BROWSE"))
        latch_control(controller, 2)
        send_control(controller, 2, 0)
        self.assertEqual(device.parameters[2].value, 0.0)


class BankResetTests(unittest.TestCase):
    def test_bank_resets_to_first_bank_on_selected_device_change(self):
        device_a = make_device("A", 16, value=0.5)
        device_b = make_device("B", 16, value=0.5)
        track = FakeTrack(name="Synth", devices=[device_a, device_b])
        track.view.selected_device = device_a
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.bank_number, 2)

        track.view.selected_device = device_b
        controller.handle(Refresh())
        self.assertEqual(controller.bank_number, 1)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.display_value, 2)

    def test_bank_resets_to_first_bank_on_selected_track_change(self):
        device = make_device("Shared", 16, value=0.5)
        track_a = FakeTrack(name="TrackA", devices=[device])
        track_a.view.selected_device = device
        track_b = FakeTrack(name="TrackB", devices=[device])
        track_b.view.selected_device = device
        song = FakeSong(tracks=[track_a, track_b])
        song.select_track(track_a)
        controller, surface, logs, backend = build_controller(song)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.bank_number, 2)

        song.select_track(track_b)
        controller.handle(Refresh())
        self.assertEqual(controller.bank_number, 1)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.display_value, 2)

    def test_bank_resets_on_drum_active_pad_context_device_change(self):
        device_a = make_device("PadA", 16, value=0.5)
        device_b = make_device("PadB", 16, value=0.5)
        pads = [
            FakeDrumPad(note=36, chains=[FakeChain(devices=[device_a])]),
            FakeDrumPad(note=37, chains=[FakeChain(devices=[device_b])]),
        ]
        song, track, rack = drum_song(pads)
        controller, surface, logs, backend = build_controller(song)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.bank_number, 2)

        controller.handle(PadPress(index=1))
        controller.handle(PadRelease(index=1))
        self.assertEqual(controller.bank_number, 1)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.display_value, 2)


class PickupTakeoverTests(unittest.TestCase):
    def test_pickup_ignores_movement_until_control_catches_value(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Level", value=50.0, min=0.0, max=127.0),
            ],
        )
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        send_control(controller, 0, 10)
        send_control(controller, 0, 20)
        self.assertEqual(device.parameters[0].value, 50.0)

        # Exactly at the parameter value: latch without jumping.
        send_control(controller, 0, 50)
        self.assertEqual(device.parameters[0].value, 50.0)

        send_control(controller, 0, 100)
        self.assertEqual(device.parameters[0].value, 100.0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 127.0)
        send_control(controller, 0, 0)
        self.assertEqual(device.parameters[0].value, 0.0)

    def test_pickup_latches_when_crossing_current_value(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Level", value=50.0, min=0.0, max=127.0),
            ],
        )
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        send_control(controller, 0, 10)
        send_control(controller, 0, 90)
        self.assertEqual(device.parameters[0].value, 50.0)

        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 127.0)

    def test_pickup_is_per_control(self):
        device = make_device("Drift", 8, value=0.5)
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 1.0)

        # F1 has not been used yet and must still catch its own value.
        send_control(controller, 4, 127)
        self.assertEqual(device.parameters[4].value, 0.5)
        send_control(controller, 4, 0)
        self.assertEqual(device.parameters[4].value, 0.5)
        latch_control(controller, 4)
        send_control(controller, 4, 0)
        self.assertEqual(device.parameters[4].value, 0.0)

    def test_bank_change_does_not_write_a_jump_and_requires_pickup(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="P%d" % i, value=value, min=0.0, max=127.0)
                for i, value in enumerate([60.0] * 8 + [20.0] * 8)
            ],
        )
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0, 60.0 / 127.0)
        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[0].value, 127.0)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(
            [p.value for p in device.parameters],
            [127.0] + [60.0] * 7 + [20.0] * 8,
        )

        # Physical control is still at 127, target is 20: ignored.
        send_control(controller, 0, 120)
        self.assertEqual(device.parameters[8].value, 20.0)
        # Crossing the target latches without a jump.
        send_control(controller, 0, 10)
        self.assertEqual(device.parameters[8].value, 20.0)

        send_control(controller, 0, 127)
        self.assertEqual(device.parameters[8].value, 127.0)
        send_control(controller, 0, 0)
        self.assertEqual(device.parameters[8].value, 0.0)

    def test_device_change_requires_pickup_again(self):
        device_a = FakeDevice(
            name="A",
            parameters=[FakeDeviceParameter(name="P0", value=100.0, min=0.0, max=127.0)],
        )
        device_b = FakeDevice(
            name="B",
            parameters=[FakeDeviceParameter(name="P0", value=0.0, min=0.0, max=127.0)],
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
        send_control(controller, 0, 127)
        self.assertEqual(device_b.parameters[0].value, 0.0)
        send_control(controller, 0, 0)
        self.assertEqual(device_b.parameters[0].value, 0.0)
        send_control(controller, 0, 127)
        self.assertEqual(device_b.parameters[0].value, 127.0)

    def test_refresh_with_same_device_keeps_latched_control(self):
        device = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Level", value=50.0, min=0.0, max=127.0),
            ],
        )
        song, track, _ = melodic_song(device=device)
        controller, surface, logs, backend = build_controller(song)

        latch_control(controller, 0, 50.0 / 127.0)
        controller.handle(Refresh())
        send_control(controller, 0, 100)
        self.assertEqual(device.parameters[0].value, 100.0)


class DeviceBackendTests(unittest.TestCase):
    def test_backend_device_parameters_read_and_write_with_clamping(self):
        parameter = FakeDeviceParameter(
            name="Cutoff", value=0.25, min=0.0, max=2.0
        )
        device = FakeDevice(name="Drift", parameters=[parameter])
        backend = FakeLiveBackend(FakeSong())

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
        backend = FakeLiveBackend(FakeSong())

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
        backend = FakeLiveBackend(song)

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
            FakeCInstance,
            install_fake_framework,
            reset_fake_framework,
        )

        reset_fake_framework()
        install_fake_framework()
        import F1Bridge
        import F1Main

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

    def test_s4_and_s3_buttons_change_bank_and_show_bank_number(self):
        main = self._create_with_bridge()

        s4 = self.find_control(main, control_map.S4_CC)
        s4.receive_value(127)
        self.assertIn((0xBC, control_map.DISPLAY_CC, 2), self.main_c_instance.sent_midi)

        knob_1 = self.find_control(main, control_map.KNOB_CCS[0])
        knob_1.receive_value(64)
        knob_1.receive_value(127)
        self.assertEqual(self.device.parameters[8].value, 1.0)
        self.assertEqual(self.device.parameters[0].value, 0.5)

        s3 = self.find_control(main, control_map.S3_CC)
        s3.receive_value(127)
        self.assertIn((0xBC, control_map.DISPLAY_CC, 1), self.main_c_instance.sent_midi)

        knob_1.receive_value(64)
        knob_1.receive_value(127)
        self.assertEqual(self.device.parameters[0].value, 1.0)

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
