"""Device parity tests for F1HidMain (ticket 26).

Covers the ticket #26 acceptance criteria on top of the ticket #25 Device
layer core: Drift curated and automatic default banks, utility parameter
filtering with raw LOM indexes, selected/blue-hand device resolution with
fallback and nested rack chains, per track+device bank memory and clamping,
value-scaling takeover seed/reset, quantized/selector stepping, continuous
display/status, parameter write failures and missing device/parameter
safety.
"""

import unittest

from F1HidMain.backend import LomLiveBackend, TrackMode
from F1HidMain.controller import (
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
from tests.fakes.f1hid import FakeSurfaceOutput
from tests.fakes.live import (
    FakeChain,
    FakeDevice,
    FakeDeviceParameter,
    FakeSong,
    FakeTrack,
)


class FakeClock:
    def __init__(self, now=0.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def send_control(controller, position, cc):
    """Send a 0-127 CC at control position 1-8 via the 14-bit event."""
    if not 0 <= cc <= 127:
        raise ValueError("cc must be 0-127")
    value14 = (cc << 7) | (cc & 0x7F)
    if 1 <= position <= 4:
        controller.handle(KnobValue(index=position - 1, value=value14))
    else:
        controller.handle(FaderValue(index=position - 5, value=value14))


def latch_control(controller, position, normalized=0.5):
    """Send the 0-127 CC matching a normalized parameter position."""
    send_control(controller, position, int(round(normalized * 127.0)))


def enter_device_layer(controller):
    controller.handle(ButtonPress(name="SHIFT"))
    controller.handle(PadPress(index=2))
    controller.handle(ButtonRelease(name="SHIFT"))
    assert controller.active_layer == "DEVICE"


class BrokenViewTrack(FakeTrack):
    @property
    def view(self):
        raise RuntimeError("view unavailable")

    @view.setter
    def view(self, value):
        pass


class BrokenDevicesTrack(FakeTrack):
    @property
    def devices(self):
        raise RuntimeError("devices unavailable")

    @devices.setter
    def devices(self, value):
        pass


class BrokenNameDevice:
    """Device whose name property raises while parameters still work."""

    def __init__(self, parameters=None, chains=None):
        self.parameters = list(parameters or ())
        self.chains = list(chains or ())
        self.can_have_drum_pads = False
        self.has_drum_pads = False

    @property
    def name(self):
        raise RuntimeError("name unavailable")


class DeviceBackendDefensiveTests(unittest.TestCase):
    def test_selected_device_survives_view_access_error_and_falls_back(self):
        device = FakeDevice(
            name="Drift",
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)],
        )
        track = BrokenViewTrack(name="Synth", devices=[device])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = LomLiveBackend(song)

        self.assertIs(backend.selected_device(), device)
        self.assertEqual(
            [item.name for item in backend.selected_track_devices()],
            ["Drift"],
        )

    def test_selected_track_queries_survive_broken_device_list(self):
        track = BrokenDevicesTrack(name="Broken")
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = LomLiveBackend(song)

        self.assertEqual(backend.selected_track_devices(), ())
        self.assertEqual(backend.selected_track_mode(), TrackMode.NONE)
        self.assertIsNone(backend.selected_device())

    def test_selected_track_queries_survive_broken_song_view(self):
        class BrokenViewSong(FakeSong):
            @property
            def view(self):
                raise RuntimeError("song view unavailable")

            @view.setter
            def view(self, value):
                self._view = value

        song = BrokenViewSong(tracks=[])
        backend = LomLiveBackend(song)

        self.assertIsNone(backend.selected_track())
        self.assertIsNone(backend.selected_device())
        self.assertEqual(backend.selected_track_devices(), ())

    def test_non_drum_device_raising_has_drum_pads_stays_melodic(self):
        class NarrowDrift:
            name = "Drift"
            can_have_drum_pads = False
            parameters = [FakeDeviceParameter(name="Cutoff", value=0.5)]

            @property
            def has_drum_pads(self):
                raise RuntimeError("Only drum racks can have pads!")

            @property
            def chains(self):
                raise RuntimeError("chains unavailable")

        device = NarrowDrift()
        track = FakeTrack(name="Synth", devices=[device])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = LomLiveBackend(song)

        self.assertEqual(backend.selected_track_mode(), TrackMode.MELODIC)
        self.assertIs(backend.selected_device(), device)


class DeviceLayerDefensiveTests(unittest.TestCase):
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

    def test_device_with_raising_name_still_renders_and_selects(self):
        device = BrokenNameDevice(
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)]
        )
        track = FakeTrack(name="Synth", devices=[device])
        track.view.selected_device = device
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller = self.make_controller(song)
        enter_device_layer(controller)

        # Selected device is bright white and the controls still work.
        self.assertEqual(self.surface.pad_rgb(0), (127, 127, 127))
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(device.parameters[0].value, 1.0)
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            self.surface.statuses[-1], "F1: Device 1/1 — Device"
        )

    def test_encoder_zero_delta_does_not_scroll_windows(self):
        devices = [
            FakeDevice(
                name="Dev %d" % index,
                parameters=[
                    FakeDeviceParameter(name="P0", value=0.5)
                ],
            )
            for index in range(10)
        ]
        track = FakeTrack(name="Synth", devices=devices)
        track.view.selected_device = devices[0]
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller = self.make_controller(song)
        enter_device_layer(controller)
        handler = controller._handlers["DEVICE"]
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(handler.device_offset, 1)
        statuses_before = len(self.surface.statuses)
        displays_before = list(self.surface.displays)

        controller.handle(EncoderDelta(delta=0))

        self.assertEqual(handler.device_offset, 1)
        self.assertEqual(handler.bank_offset, 0)
        self.assertEqual(len(self.surface.statuses), statuses_before)
        self.assertEqual(self.surface.displays, displays_before)


if __name__ == "__main__":
    unittest.main()
