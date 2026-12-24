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

from F1HidMain.backend import (
    DeviceParameter,
    LomLiveBackend,
    TrackMode,
)
from F1HidMain.controller import ERROR_CODE_PARAMETER, HidController
from F1HidMain.device_banks import resolve_device_banks
from F1HidMain.device_controls import (
    DeviceControls,
    PARAMETER_WRITE_FAILED_MESSAGE,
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
    FakeDrumPad,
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


def make_numbered_device(name="Device", count=8, value=0.5):
    return FakeDevice(
        name=name,
        parameters=[
            FakeDeviceParameter(
                name="P%d" % index,
                value=value,
                min=0.0,
                max=1.0,
            )
            for index in range(count)
        ],
    )


def make_drift_parameters(
    extras=DRIFT_EXTRA_NAMES,
    omit=(),
    quantized=False,
    include_active=True,
):
    names = ["Device On"]
    if include_active:
        names.append("Device Active")
    names.extend(reversed(DRIFT_PERSONAL_NAMES))
    names.extend(extras)
    parameters = []
    for name in names:
        if name in omit:
            continue
        kwargs = {
            "name": name,
            "value": 0.5,
            "min": 0.0,
            "max": 1.0,
        }
        if name in ("Device On", "Device Active"):
            kwargs["value"] = 1.0
        elif quantized and name in ("Osc 1 Wave", "Osc 2 Wave"):
            kwargs.update(
                value=0.0,
                min=0.0,
                max=4.0,
                is_quantized=True,
                value_items=[
                    "Sine",
                    "Triangle",
                    "Saw",
                    "Square",
                    "Wavetable",
                ],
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
    return parameters


def make_drift_device(
    extras=DRIFT_EXTRA_NAMES,
    omit=(),
    quantized=False,
    include_active=True,
):
    return FakeDevice(
        name="Drift",
        parameters=make_drift_parameters(
            extras=extras,
            omit=omit,
            quantized=quantized,
            include_active=include_active,
        ),
    )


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


_NO_SELECTION = object()


class DeviceParityTestCase(unittest.TestCase):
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

    def make_device_song(self, devices, selected=_NO_SELECTION):
        track = FakeTrack(name="Synth", devices=list(devices))
        if selected is _NO_SELECTION:
            selected = devices[0] if devices else None
        track.view.selected_device = selected
        song = FakeSong(tracks=[track])
        song.select_track(track)
        return song, track

    def enter_with_devices(self, devices, selected=_NO_SELECTION):
        song, track = self.make_device_song(devices, selected)
        controller = self.make_controller(song)
        enter_device_layer(controller)
        return controller, song, track

    def enter_drift(self, **kwargs):
        device = make_drift_device(**kwargs)
        controller, song, track = self.enter_with_devices([device])
        return controller, song, track, device

    def handler(self):
        return self.controller._handlers["DEVICE"]

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))
        self.controller.handle(ButtonRelease(name=name))

    def pad_tap(self, index):
        self.controller.handle(PadPress(index=index))
        self.controller.handle(PadRelease(index=index))

    def select_bank(self, index):
        self.pad_tap(8 + index)

    def assert_controls_write(self, controller, by_name, names):
        self.assertEqual(len(names), 8)
        for control_index, name in enumerate(names):
            send_control(controller, control_index + 1, 64)
            send_control(controller, control_index + 1, 127)
            self.assertAlmostEqual(
                by_name[name].value,
                1.0,
                msg="%s at control %d" % (name, control_index),
            )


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

    def test_select_device_alignment_when_song_view_lacks_selector(self):
        device = FakeDevice(
            name="Drift",
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)],
        )
        track = FakeTrack(name="Synth", devices=[device])
        track.view.selected_device = None
        song = FakeSong(tracks=[track])
        song.select_track(track)

        class PlainView:
            selected_track = None

            def __init__(self):
                self.highlighted_clip_slot = None

        view = PlainView()
        view.selected_track = track
        song.view = view
        backend = LomLiveBackend(song)

        self.assertTrue(backend.select_selected_track_device(device))
        self.assertIs(track.view.selected_device, device)
        self.assertIs(backend.selected_device(), device)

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


class DriftCuratedBankParityTests(DeviceParityTestCase):
    def test_drift_personal_banks_map_by_name_not_raw_order(self):
        controller, song, track, device = self.enter_drift()
        handler = self.handler()
        by_name = {parameter.name: parameter for parameter in device.parameters}

        self.assertEqual(handler._device_controls.bank_number, 1)
        self.assertEqual(handler._device_controls.bank_count, 5)
        self.assertEqual(
            handler._device_controls.bank_name, "Osc 1 + Amp Env"
        )
        # Bank pads: 5 banks, bank 1 selected white, 2-5 dim amber.
        self.assertEqual(self.surface.pad_rgb(8), (127, 127, 127))
        for index in range(9, 13):
            self.assertEqual(self.surface.pad_rgb(index), (32, 21, 0))
        for index in range(13, 16):
            self.assertEqual(self.surface.pad_rgb(index), (0, 0, 0))

        self.assert_controls_write(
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
        # Utility parameters were filtered and never written.
        self.assertEqual(by_name["Device On"].value, 1.0)
        self.assertEqual(by_name["Device Active"].value, 1.0)
        # Raw LOM indexes are preserved for the filtered list.
        real_parameters = self.backend.device_parameters(device)
        self.assertEqual(real_parameters[0].name, "LP Mod Amt 2")
        self.assertEqual(real_parameters[0].index, 2)

        self.press("SIZE")
        self.assertEqual(
            self.surface.last_display()[:4], ("0", "2", False, False)
        )
        self.assertEqual(
            self.last_status(),
            "F1: Parameter bank 2/5 — Filter + Filter Env — "
            "K: LP Freq, LP Res, HP Freq, LP Mod Amt 1; "
            "F: Env 2 Attack, Env 2 Decay, Env 2 Sustain, Env 2 Release",
        )
        self.assert_controls_write(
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

        self.press("SIZE")
        self.assertEqual(
            self.last_status(),
            "F1: Parameter bank 3/5 — Osc 2 + Character — "
            "K: Osc 2 Wave, Osc 2 Oct, Osc 2 Detune, Osc 2 Gain; "
            "F: Noise Gain, LP Type, Key > LPF, LP Mod Amt 2",
        )
        self.assert_controls_write(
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

    def test_drift_default_banks_compact_remainder_and_partial_bank_inert(self):
        controller, song, track, device = self.enter_drift()
        by_name = {parameter.name: parameter for parameter in device.parameters}

        self.press("SIZE")
        self.press("SIZE")
        self.press("SIZE")
        self.assertEqual(
            self.surface.last_display()[:4], ("0", "4", False, False)
        )
        self.assertEqual(
            self.last_status(),
            "F1: Parameter bank 4/5 — Default 1 — "
            "K: Glide Time, LFO Mode, Voice Count, Drift; "
            "F: Noise On, Transpose, Osc 2 Flt On, Spread",
        )
        self.assert_controls_write(
            controller,
            by_name,
            DRIFT_EXTRA_NAMES[:8],
        )

        self.press("SIZE")
        self.assertEqual(
            self.surface.last_display()[:4], ("0", "5", False, False)
        )
        self.assertEqual(
            self.last_status(),
            "F1: Parameter bank 5/5 — Default 2 — "
            "K: Strength, Thickness, Volume",
        )
        # Slots 4-8 of the partial last bank are inert and silent.
        displays_before = len(self.surface.displays)
        statuses_before = len(self.surface.statuses)
        for position in range(4, 9):
            send_control(controller, position, 64)
            send_control(controller, position, 127)
        self.assertEqual(len(self.surface.displays), displays_before)
        self.assertEqual(len(self.surface.statuses), statuses_before)
        for name in DRIFT_EXTRA_NAMES[:8]:
            self.assertAlmostEqual(by_name[name].value, 1.0)
        # Only the assigned three controls write.
        for position, name in enumerate(
            ("Strength", "Thickness", "Volume"), start=1
        ):
            send_control(controller, position, 64)
            send_control(controller, position, 127)
            self.assertAlmostEqual(by_name[name].value, 1.0)

        # Wrap from bank 5 back to bank 1.
        self.press("SIZE")
        self.assertEqual(
            self.surface.last_display()[:4], ("0", "1", False, False)
        )
        self.assertTrue(
            self.last_status().startswith(
                "F1: Parameter bank 1/5 — Osc 1 + Amp Env"
            )
        )

    def test_drift_missing_optional_parameter_leaves_only_that_slot_inert(self):
        controller, song, track, device = self.enter_drift(
            omit=("Noise Gain",)
        )
        by_name = {parameter.name: parameter for parameter in device.parameters}
        self.press("SIZE")
        self.press("SIZE")
        self.assertEqual(
            self.last_status(),
            "F1: Parameter bank 3/5 — Osc 2 + Character — "
            "K: Osc 2 Wave, Osc 2 Oct, Osc 2 Detune, Osc 2 Gain; "
            "F: LP Type, Key > LPF, LP Mod Amt 2",
        )
        displays_before = len(self.surface.displays)
        statuses_before = len(self.surface.statuses)
        send_control(controller, 5, 64)  # F1 = missing Noise Gain slot
        send_control(controller, 5, 127)
        self.assertEqual(len(self.surface.displays), displays_before)
        self.assertEqual(len(self.surface.statuses), statuses_before)
        # F2 still maps to the following slot (LP Type).
        send_control(controller, 6, 64)
        send_control(controller, 6, 127)
        self.assertAlmostEqual(by_name["LP Type"].value, 1.0)
        self.assertEqual(
            self.last_status().split(" — ")[0], "F1: LP Type"
        )

    def test_drift_with_only_personal_parameters_has_no_default_banks(self):
        controller, song, track, device = self.enter_drift(extras=())
        handler = self.handler()
        self.assertEqual(handler._device_controls.bank_count, 3)
        self.press("SIZE")
        self.press("SIZE")
        self.assertEqual(handler._device_controls.bank_number, 3)
        self.press("SIZE")
        self.assertEqual(handler._device_controls.bank_number, 1)
        self.assertEqual(
            handler._device_controls.bank_name, "Osc 1 + Amp Env"
        )

    def test_partial_drift_signature_falls_back_to_default_banks(self):
        controller, song, track, device = self.enter_drift(
            omit=("LP Type",)
        )
        by_name = {parameter.name: parameter for parameter in device.parameters}
        handler = self.handler()
        self.assertEqual(handler._device_controls.bank_name, "Default 1")
        self.assertEqual(handler._device_controls.bank_count, 5)
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        # Raw order after filtering utilities starts with reversed personal
        # names; the first default control is LP Mod Amt 2.
        self.assertAlmostEqual(by_name["LP Mod Amt 2"].value, 1.0)
        self.assertAlmostEqual(by_name["LP Freq"].value, 0.5)

    def test_utility_parameter_filtering_and_raw_index_writes(self):
        raw = [
            FakeDeviceParameter(name=" Device ON ", value=1.0, min=0.0, max=1.0),
            FakeDeviceParameter(name="Cutoff", value=0.5, min=0.0, max=2.0),
            FakeDeviceParameter(name="device active", value=1.0, min=0.0, max=1.0),
            FakeDeviceParameter(name="Resonance", value=0.5, min=0.0, max=1.0),
            FakeDeviceParameter(name="DEVICE   ACTIVE", value=1.0, min=0.0, max=1.0),
        ]
        device = FakeDevice(name="Synth", parameters=raw)
        controller, song, track = self.enter_with_devices([device])
        parameters = self.backend.device_parameters(device)
        self.assertEqual(
            [parameter.name for parameter in parameters],
            ["Cutoff", "Resonance"],
        )
        self.assertEqual([parameter.index for parameter in parameters], [1, 3])

        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(raw[1].value, 2.0)
        self.assertEqual(raw[0].value, 1.0)
        send_control(controller, 2, 64)
        send_control(controller, 2, 127)
        self.assertAlmostEqual(raw[3].value, 1.0)
        self.assertEqual(raw[2].value, 1.0)
        self.assertEqual(raw[4].value, 1.0)
        self.assertEqual(self.last_status(), "F1: Resonance — 127")

        self.press("SIZE")
        self.assertEqual(
            self.last_status(),
            "F1: Parameter bank 1/1 — Default 1 — K: Cutoff, Resonance",
        )


class DeviceSelectionParityTests(DeviceParityTestCase):
    def test_nested_rack_fallback_and_pad_selection_alignment(self):
        inner = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name="Cutoff", value=0.5),
                FakeDeviceParameter(name="Resonance", value=0.5),
            ],
        )
        rack = FakeDevice(name="Rack", parameters=[])
        rack.chains = [FakeChain(devices=[inner])]
        controller, song, track = self.enter_with_devices(
            [rack], selected=None
        )

        # Fallback resolves the nested real device.
        self.assertIs(self.backend.selected_device(), inner)
        self.assertEqual(
            [device.name for device in self.backend.selected_track_devices()],
            ["Rack", "Drift"],
        )
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 32))
        self.assertEqual(self.surface.pad_rgb(1), (127, 127, 127))
        self.assertEqual(self.surface.pad_rgb(2), (0, 0, 0))
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(inner.parameters[0].value, 1.0)

        # Selecting the top-level rack makes K/F idle until a real device
        # is selected again.
        self.pad_tap(0)
        self.assertIs(track.view.selected_device, rack)
        self.assertIs(self.backend.selected_device(), rack)
        self.assertEqual(self.last_status(), "F1: Device 1/2 — Rack")
        self.assertIsNone(self.handler()._device_controls.current_bank(TrackMode.NONE, None, True))
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )
        self.assertAlmostEqual(inner.parameters[0].value, 1.0)

        # Selecting the nested device through its pad updates Live's view
        # and restores control of its parameters.
        self.pad_tap(1)
        self.assertIs(track.view.selected_device, inner)
        self.assertEqual(self.last_status(), "F1: Device 2/2 — Drift")
        self.assertEqual(self.surface.pad_rgb(1), (127, 127, 127))
        send_control(controller, 2, 64)
        send_control(controller, 2, 127)
        self.assertAlmostEqual(inner.parameters[1].value, 1.0)

    def test_nested_devices_are_listed_depth_first_and_selectable(self):
        volume = FakeDeviceParameter(name="Volume", value=0.5)
        inner = FakeDevice(
            name="Inner",
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)],
        )
        rack = FakeDevice(name="Rack", parameters=[volume])
        rack.chains = [FakeChain(devices=[inner])]
        eq = FakeDevice(
            name="EQ",
            parameters=[FakeDeviceParameter(name="Gain", value=0.5)],
        )
        controller, song, track = self.enter_with_devices(
            [rack, eq], selected=rack
        )
        self.assertEqual(
            [device.name for device in self.backend.selected_track_devices()],
            ["Rack", "Inner", "EQ"],
        )
        self.assertEqual(self.surface.pad_rgb(0), (127, 127, 127))
        self.assertEqual(self.surface.pad_rgb(1), (0, 0, 32))
        self.assertEqual(self.surface.pad_rgb(2), (0, 0, 32))

        self.pad_tap(1)
        self.assertIs(track.view.selected_device, inner)
        self.assertEqual(self.last_status(), "F1: Device 2/3 — Inner")
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(inner.parameters[0].value, 1.0)
        self.assertAlmostEqual(volume.value, 0.5)

        self.pad_tap(2)
        self.assertIs(track.view.selected_device, eq)
        self.assertEqual(self.last_status(), "F1: Device 3/3 — EQ")
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(eq.parameters[0].value, 1.0)
        self.assertEqual(eq.parameters[0].name, "Gain")

    def test_fallback_skips_empty_and_utility_only_devices(self):
        empty = FakeDevice(name="Empty", parameters=[])
        power_only = FakeDevice(
            name="Only Power",
            parameters=[
                FakeDeviceParameter(name="Device On", value=1.0),
                FakeDeviceParameter(name="Device Active", value=1.0),
            ],
        )
        rack = FakeDevice(
            name="Analog Piano",
            parameters=[
                FakeDeviceParameter(name="Device On", value=1.0),
                *[
                    FakeDeviceParameter(
                        name="Macro %d" % index, value=0.5
                    )
                    for index in range(1, 9)
                ],
            ],
        )
        controller, song, track = self.enter_with_devices(
            [empty, power_only, rack], selected=None
        )
        track.view.selected_device = None
        controller.handle(Refresh())
        self.assertIs(self.backend.selected_device(), rack)
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 32))
        self.assertEqual(self.surface.pad_rgb(1), (0, 0, 32))
        self.assertEqual(self.surface.pad_rgb(2), (127, 127, 127))

        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertEqual(rack.parameters[1].value, 1.0)
        self.assertEqual(rack.parameters[0].value, 1.0)
        self.assertEqual(power_only.parameters[0].value, 1.0)
        self.assertEqual(self.last_status(), "F1: Macro 1 — 127")

    def test_explicit_selected_device_without_parameters_is_idle(self):
        empty = FakeDevice(name="Empty", parameters=[])
        good = FakeDevice(
            name="Good",
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)],
        )
        controller, song, track = self.enter_with_devices(
            [empty, good], selected=empty
        )
        self.assertIs(self.backend.selected_device(), empty)
        # Explicit selection stays selected even without real parameters.
        self.assertEqual(self.surface.pad_rgb(0), (127, 127, 127))
        self.assertEqual(self.surface.pad_rgb(1), (0, 0, 32))
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )
        self.assertAlmostEqual(good.parameters[0].value, 0.5)

    def test_utility_only_track_falls_back_to_none_until_pad_selected(self):
        power_only = FakeDevice(
            name="Power Only",
            parameters=[FakeDeviceParameter(name="Device On", value=1.0)],
        )
        controller, song, track = self.enter_with_devices(
            [power_only], selected=None
        )
        track.view.selected_device = None
        controller.handle(Refresh())
        self.assertIsNone(self.backend.selected_device())
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 32))
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )
        # Pressing the pad selects the device explicitly, still idle.
        self.pad_tap(0)
        self.assertIs(track.view.selected_device, power_only)
        self.assertEqual(self.surface.pad_rgb(0), (127, 127, 127))
        self.assertEqual(self.last_status(), "F1: Device 1/1 — Power Only")
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )

    def test_external_blue_hand_change_on_tick_follows_device(self):
        device_a = make_numbered_device("A", count=1)
        device_b = make_numbered_device("B", count=1)
        controller, song, track = self.enter_with_devices(
            [device_a, device_b], selected=device_a
        )
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(device_a.parameters[0].value, 1.0)

        track.view.selected_device = device_b
        controller.tick()
        self.assertEqual(self.surface.pad_rgb(1), (127, 127, 127))
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 32))
        send_control(controller, 1, 127)  # cached position: no jump
        self.assertAlmostEqual(device_b.parameters[0].value, 0.5)
        send_control(controller, 1, 120)
        expected = value_scaling_step(0.5, 127, 120)
        self.assertAlmostEqual(device_b.parameters[0].value, expected, places=6)
        self.assertAlmostEqual(device_a.parameters[0].value, 1.0)

    def test_device_with_raising_parameters_property_is_safe(self):
        class BrokenParametersDevice:
            name = "Broken"
            can_have_drum_pads = False
            has_drum_pads = False
            chains = ()

            @property
            def parameters(self):
                raise RuntimeError("parameters unavailable")

        device = BrokenParametersDevice()
        controller, song, track = self.enter_with_devices(
            [device], selected=None
        )
        self.assertIsNone(self.backend.selected_device())
        self.assertEqual(self.surface.pad_rgb(0), (0, 0, 32))
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )
        self.pad_tap(0)
        self.assertIs(track.view.selected_device, device)
        self.assertEqual(self.surface.pad_rgb(0), (127, 127, 127))
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )

    def test_device_with_raising_drum_pad_flag_is_safe(self):
        class NarrowDrift:
            name = "Drift"
            can_have_drum_pads = False
            parameters = [
                FakeDeviceParameter(name="Cutoff", value=0.5)
            ]

            @property
            def has_drum_pads(self):
                raise RuntimeError("Only drum racks can have pads!")

            @property
            def chains(self):
                return ()

        device = NarrowDrift()
        controller, song, track = self.enter_with_devices(
            [device], selected=None
        )
        self.assertEqual(
            self.backend.selected_track_mode(), TrackMode.MELODIC
        )
        self.assertEqual(self.surface.pad_rgb(0), (127, 127, 127))
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(device.parameters[0].value, 1.0)


class BankMemoryParityTests(DeviceParityTestCase):
    def test_bank_memory_restores_per_track(self):
        device_a = make_numbered_device("A", count=16)
        device_b = make_numbered_device("B", count=16)
        track_a = FakeTrack(name="A", devices=[device_a])
        track_a.view.selected_device = device_a
        track_b = FakeTrack(name="B", devices=[device_b])
        track_b.view.selected_device = device_b
        song = FakeSong(tracks=[track_a, track_b])
        song.select_track(track_a)
        controller = self.make_controller(song)
        enter_device_layer(controller)
        handler = self.handler()

        self.pad_tap(9)  # Track A bank 2
        self.assertEqual(handler._device_controls.bank_number, 2)
        self.assertEqual(self.surface.pad_rgb(9), (127, 127, 127))

        song.select_track(track_b)
        controller.handle(Refresh())
        self.assertEqual(handler._device_controls.bank_number, 1)
        self.assertEqual(self.surface.pad_rgb(8), (127, 127, 127))

        song.select_track(track_a)
        controller.handle(Refresh())
        self.assertEqual(handler._device_controls.bank_number, 2)
        self.assertEqual(self.surface.pad_rgb(9), (127, 127, 127))
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(device_a.parameters[8].value, 1.0)
        self.assertAlmostEqual(device_a.parameters[0].value, 0.5)

    def test_bank_memory_is_separate_per_device_on_same_track(self):
        device_a = make_numbered_device("A", count=16)
        device_b = make_numbered_device("B", count=16)
        controller, song, track = self.enter_with_devices(
            [device_a, device_b], selected=device_a
        )
        handler = self.handler()

        self.pad_tap(9)  # Device A bank 2
        self.assertEqual(handler._device_controls.bank_number, 2)

        self.pad_tap(1)  # Select Device B: new device starts bank 1
        self.assertIs(track.view.selected_device, device_b)
        self.assertEqual(handler._device_controls.bank_number, 1)
        self.assertEqual(self.surface.pad_rgb(8), (127, 127, 127))
        self.assertEqual(self.surface.pad_rgb(9), (32, 21, 0))

        self.pad_tap(0)  # Back to Device A restores bank 2
        self.assertEqual(handler._device_controls.bank_number, 2)
        self.assertEqual(self.surface.pad_rgb(9), (127, 127, 127))

    def test_bank_memory_is_in_memory_only_per_script_instance(self):
        device = make_numbered_device("A", count=16)
        song, track = self.make_device_song([device])
        first = self.make_controller(song)
        enter_device_layer(first)
        self.pad_tap(9)
        self.assertEqual(self.handler()._device_controls.bank_number, 2)

        second = self.make_controller(song)
        enter_device_layer(second)
        self.assertEqual(self.handler()._device_controls.bank_number, 1)
        self.assertEqual(self.surface.pad_rgb(8), (127, 127, 127))

    def test_bank_memory_survives_layer_switch(self):
        device = make_numbered_device("A", count=16)
        controller, song, track = self.enter_with_devices([device])
        self.pad_tap(9)
        self.assertEqual(self.handler()._device_controls.bank_number, 2)

        # SHIFT -> Session -> SHIFT -> Device.
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=0))
        controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(controller.active_layer, "SESSION")
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=2))
        controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(controller.active_layer, "DEVICE")
        self.assertEqual(self.handler()._device_controls.bank_number, 2)
        self.assertEqual(self.surface.pad_rgb(9), (127, 127, 127))

    def test_bank_clamps_when_parameter_count_shrinks(self):
        device = make_numbered_device("A", count=24)
        controller, song, track = self.enter_with_devices([device])
        handler = self.handler()
        self.pad_tap(10)  # bank 3
        self.assertEqual(handler._device_controls.bank_number, 3)

        device.parameters = device.parameters[:16]  # 2 banks
        controller.handle(Refresh())
        self.assertEqual(handler._device_controls.bank_count, 2)
        self.assertEqual(handler._device_controls.bank_number, 2)
        self.assertEqual(self.surface.pad_rgb(9), (127, 127, 127))
        self.assertEqual(self.surface.pad_rgb(10), (0, 0, 0))
        self.clock.advance(2.5)
        controller.tick()
        self.assertEqual(
            self.surface.last_display()[:4], ("0", "2", False, False)
        )
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(device.parameters[8].value, 1.0)
        self.assertAlmostEqual(device.parameters[0].value, 0.5)

        # The clamped bank becomes the remembered bank when params grow.
        device.parameters = [
            FakeDeviceParameter(name="P%d" % index, value=0.5)
            for index in range(24)
        ]
        controller.handle(Refresh())
        self.assertEqual(handler._device_controls.bank_count, 3)
        self.assertEqual(handler._device_controls.bank_number, 2)

    def test_bank_clamps_remembered_value_after_count_change_while_away(self):
        device_a = make_numbered_device("A", count=24)
        device_b = make_numbered_device("B", count=8)
        track_a = FakeTrack(name="A", devices=[device_a])
        track_a.view.selected_device = device_a
        track_b = FakeTrack(name="B", devices=[device_b])
        track_b.view.selected_device = device_b
        song = FakeSong(tracks=[track_a, track_b])
        song.select_track(track_a)
        controller = self.make_controller(song)
        enter_device_layer(controller)
        handler = self.handler()

        self.pad_tap(10)  # Track A bank 3
        self.assertEqual(handler._device_controls.bank_number, 3)
        song.select_track(track_b)
        controller.handle(Refresh())
        self.assertEqual(handler._device_controls.bank_number, 1)

        device_a.parameters = device_a.parameters[:16]  # 2 banks while away
        song.select_track(track_a)
        controller.handle(Refresh())
        self.assertEqual(handler._device_controls.bank_count, 2)
        self.assertEqual(handler._device_controls.bank_number, 2)

    def test_bank_clamps_to_empty_when_parameters_disappear(self):
        device = make_numbered_device("A", count=24)
        controller, song, track = self.enter_with_devices([device])
        handler = self.handler()
        self.pad_tap(10)
        self.assertEqual(handler._device_controls.bank_number, 3)

        device.parameters = []
        controller.handle(Refresh())
        self.assertEqual(handler._device_controls.bank_count, 0)
        self.assertEqual(handler._device_controls.bank_number, 0)
        for index in range(8, 16):
            self.assertEqual(self.surface.pad_rgb(index), (0, 0, 0))
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertEqual(
            self.last_status(),
            "F1HidMain: no context device parameter available",
        )


class TakeoverParityTests(DeviceParityTestCase):
    def test_first_cc_seeds_without_jump_then_scales_and_converges(self):
        level = FakeDeviceParameter(name="Level", value=50.0, min=0.0, max=127.0)
        device = FakeDevice(name="Synth", parameters=[level])
        controller, song, track = self.enter_with_devices([device])
        displays_before = len(self.surface.displays)
        statuses_before = len(self.surface.statuses)

        send_control(controller, 1, 10)
        self.assertEqual(level.value, 50.0)
        self.assertEqual(len(self.surface.displays), displays_before)
        self.assertEqual(len(self.surface.statuses), statuses_before)

        send_control(controller, 1, 20)
        expected_norm = value_scaling_step(50.0 / 127.0, 10, 20)
        self.assertAlmostEqual(level.value, expected_norm * 127.0, places=6)
        self.assertNotEqual(level.value, 50.0)
        code = int(round(expected_norm * 127.0))
        self.assertEqual(
            self.surface.last_display()[:4],
            (str(code // 10), str(code % 10), False, False),
        )
        self.assertEqual(self.last_status(), "F1: Level — %d" % code)

        # Moving to the rail converges and then follows 1:1 absolute.
        send_control(controller, 1, 127)
        self.assertEqual(level.value, 127.0)
        self.assertEqual(self.surface.last_display()[:4], ("2", "7", False, True))
        self.assertEqual(self.last_status(), "F1: Level — 127")
        send_control(controller, 1, 64)
        self.assertAlmostEqual(level.value, 64.0)
        self.assertEqual(self.surface.last_display()[:4], ("6", "4", False, False))
        self.assertEqual(self.last_status(), "F1: Level — 64")

    def test_refresh_with_same_device_keeps_engaged_control(self):
        level = FakeDeviceParameter(name="Level", value=50.0, min=0.0, max=127.0)
        device = FakeDevice(name="Synth", parameters=[level])
        controller, song, track = self.enter_with_devices([device])
        send_control(controller, 1, 50)
        controller.handle(Refresh())
        send_control(controller, 1, 100)
        self.assertAlmostEqual(level.value, 100.0)

    def test_bank_change_resets_takeover_without_jump(self):
        device = make_numbered_device("Synth", count=16)
        controller, song, track = self.enter_with_devices([device])
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(device.parameters[0].value, 1.0)

        self.pad_tap(9)  # bank 2
        self.assertEqual(self.handler()._device_controls.bank_number, 2)
        send_control(controller, 1, 120)
        expected = value_scaling_step(0.5, 127, 120)
        self.assertAlmostEqual(device.parameters[8].value, expected, places=6)
        self.assertNotEqual(device.parameters[8].value, 120.0 / 127.0)
        self.assertAlmostEqual(device.parameters[0].value, 1.0)
        code = int(round(expected * 127.0))
        self.assertEqual(self.last_status(), "F1: P8 — %d" % code)

    def test_device_change_resets_takeover_without_jump(self):
        device_a = make_numbered_device("A", count=1)
        device_b = make_numbered_device("B", count=1)
        controller, song, track = self.enter_with_devices(
            [device_a, device_b], selected=device_a
        )
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(device_a.parameters[0].value, 1.0)

        self.pad_tap(1)  # select Device B
        self.assertEqual(self.last_status(), "F1: Device 2/2 — B")
        send_control(controller, 1, 127)  # same physical position: no jump
        self.assertAlmostEqual(device_b.parameters[0].value, 0.5)
        send_control(controller, 1, 120)
        expected = value_scaling_step(0.5, 127, 120)
        self.assertAlmostEqual(device_b.parameters[0].value, expected, places=6)
        self.assertNotEqual(device_b.parameters[0].value, 120.0 / 127.0)
        self.assertAlmostEqual(device_a.parameters[0].value, 1.0)

    def test_track_change_resets_takeover_without_jump(self):
        device_a = make_numbered_device("A", count=1)
        device_b = make_numbered_device("B", count=1)
        track_a = FakeTrack(name="A", devices=[device_a])
        track_a.view.selected_device = device_a
        track_b = FakeTrack(name="B", devices=[device_b])
        track_b.view.selected_device = device_b
        song = FakeSong(tracks=[track_a, track_b])
        song.select_track(track_a)
        controller = self.make_controller(song)
        enter_device_layer(controller)
        latch_control(controller, 1, 0.5)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(device_a.parameters[0].value, 1.0)

        song.select_track(track_b)
        controller.handle(Refresh())
        send_control(controller, 1, 127)  # same physical position: no jump
        self.assertAlmostEqual(device_b.parameters[0].value, 0.5)
        send_control(controller, 1, 120)
        expected = value_scaling_step(0.5, 127, 120)
        self.assertAlmostEqual(device_b.parameters[0].value, expected, places=6)
        self.assertNotEqual(device_b.parameters[0].value, 120.0 / 127.0)
        self.assertAlmostEqual(device_a.parameters[0].value, 1.0)

    def test_parameter_structure_change_resets_takeover(self):
        level = FakeDeviceParameter(name="Level", value=50.0, min=0.0, max=127.0)
        device = FakeDevice(name="Synth", parameters=[level])
        controller, song, track = self.enter_with_devices([device])
        send_control(controller, 1, 50)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(level.value, 127.0)

        # Change the parameter range: same device/context, new structure.
        level.max = 254.0
        level.value = 127.0
        controller.handle(Refresh())
        send_control(controller, 1, 120)
        expected_norm = value_scaling_step(0.5, 127, 120)
        self.assertAlmostEqual(level.value, expected_norm * 254.0, places=4)
        self.assertNotAlmostEqual(level.value, (120.0 / 127.0) * 254.0, places=2)


class QuantizedSelectorParityTests(DeviceParityTestCase):
    def make_wave_device(self, **kwargs):
        parameter = FakeDeviceParameter(
            name="Wave",
            value=kwargs.get("value", 0.0),
            min=0.0,
            max=kwargs.get("max", 4.0),
            is_quantized=True,
            value_items=kwargs.get(
                "items",
                ["Sine", "Triangle", "Saw", "Square", "Wavetable"],
            ),
        )
        device = FakeDevice(name="Synth", parameters=[parameter])
        controller, song, track = self.enter_with_devices([device])
        return controller, parameter

    def test_value_items_step_options_with_display_and_status(self):
        controller, wave = self.make_wave_device()
        displays_before = len(self.surface.displays)
        statuses_before = len(self.surface.statuses)
        send_control(controller, 1, 0)  # latch at option 1 (Sine)
        self.assertEqual(wave.value, 0.0)
        self.assertEqual(len(self.surface.displays), displays_before)
        self.assertEqual(len(self.surface.statuses), statuses_before)

        send_control(controller, 1, 127)
        self.assertEqual(wave.value, 4.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "5", False, False))
        self.assertEqual(self.last_status(), "F1: Wave — Wavetable")

        send_control(controller, 1, 32)
        self.assertEqual(wave.value, 1.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))
        self.assertEqual(self.last_status(), "F1: Wave — Triangle")

        # Repeated CC for the same option is inert.
        displays_before = len(self.surface.displays)
        statuses_before = len(self.surface.statuses)
        send_control(controller, 1, 32)
        self.assertEqual(len(self.surface.displays), displays_before)
        self.assertEqual(len(self.surface.statuses), statuses_before)

        send_control(controller, 1, 64)
        self.assertEqual(wave.value, 2.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "3", False, False))
        self.assertEqual(self.last_status(), "F1: Wave — Saw")

        send_control(controller, 1, 0)
        self.assertEqual(wave.value, 0.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "1", False, False))
        self.assertEqual(self.last_status(), "F1: Wave — Sine")

    def test_quantized_value_scaling_from_mid_option(self):
        controller, wave = self.make_wave_device(
            value=1.0,
            max=2.0,
            items=["Sine", "Triangle", "Saw"],
        )
        send_control(controller, 1, 0)  # seeds physical position only
        self.assertEqual(wave.value, 1.0)
        displays_after_seed = len(self.surface.displays)
        send_control(controller, 1, 127)
        self.assertEqual(wave.value, 2.0)
        self.assertGreater(len(self.surface.displays), displays_after_seed)
        self.assertEqual(self.last_status(), "F1: Wave — Saw")

        displays_before = len(self.surface.displays)
        statuses_before = len(self.surface.statuses)
        send_control(controller, 1, 127)
        self.assertEqual(len(self.surface.displays), displays_before)
        self.assertEqual(len(self.surface.statuses), statuses_before)

        send_control(controller, 1, 64)
        self.assertEqual(wave.value, 1.0)
        self.assertEqual(self.last_status(), "F1: Wave — Triangle")

    def test_quantized_boolean_without_value_items_steps_two_values(self):
        gate = FakeDeviceParameter(
            name="Gate",
            value=1.0,
            min=0.0,
            max=1.0,
            is_quantized=True,
        )
        device = FakeDevice(name="Synth", parameters=[gate])
        controller, song, track = self.enter_with_devices([device])
        send_control(controller, 1, 127)
        self.assertEqual(gate.value, 1.0)
        send_control(controller, 1, 0)
        self.assertEqual(gate.value, 0.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "1", False, False))
        self.assertEqual(self.last_status(), "F1: Gate — 1")
        send_control(controller, 1, 127)
        self.assertEqual(gate.value, 1.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))
        self.assertEqual(self.last_status(), "F1: Gate — 2")

    def test_quantized_integer_range_without_value_items(self):
        count = FakeDeviceParameter(
            name="Count",
            value=2.0,
            min=0.0,
            max=4.0,
            is_quantized=True,
        )
        device = FakeDevice(name="Synth", parameters=[count])
        controller, song, track = self.enter_with_devices([device])
        send_control(controller, 1, 64)  # matches current 2/4 position
        send_control(controller, 1, 127)
        self.assertEqual(count.value, 4.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "5", False, False))
        self.assertEqual(self.last_status(), "F1: Count — 5")
        send_control(controller, 1, 0)
        self.assertEqual(count.value, 0.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "1", False, False))
        self.assertEqual(self.last_status(), "F1: Count — 1")

    def test_blank_option_name_falls_back_to_option_number(self):
        mode = FakeDeviceParameter(
            name="Mode",
            value=0.0,
            min=0.0,
            max=1.0,
            is_quantized=True,
            value_items=["", "Echo"],
        )
        device = FakeDevice(name="Synth", parameters=[mode])
        controller, song, track = self.enter_with_devices([device])
        send_control(controller, 1, 0)
        send_control(controller, 1, 127)
        self.assertEqual(self.last_status(), "F1: Mode — Echo")
        send_control(controller, 1, 0)
        self.assertEqual(self.last_status(), "F1: Mode — 1")


class ContinuousFeedbackParityTests(DeviceParityTestCase):
    def test_non_unit_range_displays_0_to_127_with_dot_above_99(self):
        cutoff = FakeDeviceParameter(
            name="Cutoff", value=15.0, min=10.0, max=20.0
        )
        device = FakeDevice(name="Synth", parameters=[cutoff])
        controller, song, track = self.enter_with_devices([device])
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(cutoff.value, 20.0)
        self.assertEqual(self.surface.last_display()[:4], ("2", "7", False, True))
        self.assertEqual(self.last_status(), "F1: Cutoff — 127")

        send_control(controller, 1, 0)
        self.assertAlmostEqual(cutoff.value, 10.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "0", False, False))
        self.assertEqual(self.last_status(), "F1: Cutoff — 0")

        send_control(controller, 1, 32)
        self.assertAlmostEqual(cutoff.value, 10.0 + (32.0 / 127.0) * 10.0)
        self.assertEqual(self.surface.last_display()[:4], ("3", "2", False, False))
        self.assertEqual(self.last_status(), "F1: Cutoff — 32")

    def test_blank_parameter_name_falls_back_to_raw_position(self):
        raw = [
            FakeDeviceParameter(name="Device On", value=1.0),
            FakeDeviceParameter(name="", value=0.5, min=0.0, max=1.0),
        ]
        device = FakeDevice(name="Synth", parameters=raw)
        controller, song, track = self.enter_with_devices([device])
        send_control(controller, 1, 64)
        send_control(controller, 1, 127)
        self.assertAlmostEqual(raw[1].value, 1.0)
        self.assertEqual(self.last_status(), "F1: Parameter 2 — 127")


class ToggleFailBackend(LomLiveBackend):
    def __init__(self, song, fail=False, raise_error=False):
        super(ToggleFailBackend, self).__init__(song)
        self.fail = fail
        self.raise_error = raise_error

    def set_device_parameter(self, device, index, value):
        if self.raise_error:
            raise RuntimeError("parameter write failed")
        if self.fail:
            return False
        return super(ToggleFailBackend, self).set_device_parameter(
            device, index, value
        )


class WriteFailureParityTests(DeviceParityTestCase):
    def make_level_controller(self, value=64.0):
        level = FakeDeviceParameter(
            name="Level", value=value, min=0.0, max=127.0
        )
        device = FakeDevice(name="Synth", parameters=[level])
        song, track = self.make_device_song([device])
        backend = ToggleFailBackend(song)
        controller = self.make_controller(song, backend=backend)
        enter_device_layer(controller)
        return controller, backend, level

    def test_continuous_write_failure_preserves_display_and_recovers(self):
        controller, backend, level = self.make_level_controller(64.0)
        send_control(controller, 1, 64)
        send_control(controller, 1, 80)
        self.assertAlmostEqual(level.value, 80.0)
        self.assertEqual(self.surface.last_display()[:4], ("8", "0", False, False))
        self.assertEqual(self.last_status(), "F1: Level — 80")
        displays_before = list(self.surface.displays)

        backend.fail = True
        send_control(controller, 1, 100)
        self.assertAlmostEqual(level.value, 80.0)
        self.assertEqual(self.surface.displays, displays_before)
        self.assertEqual(
            self.last_status(), "F1HidMain: failed to set device parameter"
        )
        self.assertIsNotNone(controller._display.error_code)

        backend.fail = False
        send_control(controller, 1, 90)
        self.assertAlmostEqual(level.value, 90.0)
        self.assertEqual(self.surface.last_display()[:4], ("9", "0", False, False))
        self.assertEqual(self.last_status(), "F1: Level — 90")
        self.assertIsNone(controller._display.error_code)

    def test_failed_write_does_not_falsely_engage_scaling(self):
        controller, backend, level = self.make_level_controller(50.0)
        send_control(controller, 1, 10)
        self.assertEqual(level.value, 50.0)
        backend.fail = True
        send_control(controller, 1, 20)
        self.assertEqual(level.value, 50.0)
        self.assertEqual(
            self.last_status(), "F1HidMain: failed to set device parameter"
        )

        backend.fail = False
        send_control(controller, 1, 30)
        expected_norm = value_scaling_step(50.0 / 127.0, 20, 30)
        self.assertAlmostEqual(level.value, expected_norm * 127.0, places=5)
        self.assertNotAlmostEqual(level.value, 30.0, places=2)
        code = int(round(expected_norm * 127.0))
        self.assertEqual(self.last_status(), "F1: Level — %d" % code)

    def test_quantized_write_failure_retries_same_option(self):
        wave = FakeDeviceParameter(
            name="Wave",
            value=0.0,
            min=0.0,
            max=2.0,
            is_quantized=True,
            value_items=["Sine", "Triangle", "Saw"],
        )
        device = FakeDevice(name="Synth", parameters=[wave])
        song, track = self.make_device_song([device])
        backend = ToggleFailBackend(song)
        controller = self.make_controller(song, backend=backend)
        enter_device_layer(controller)
        send_control(controller, 1, 0)
        send_control(controller, 1, 127)
        self.assertEqual(wave.value, 2.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "3", False, False))
        self.assertEqual(self.last_status(), "F1: Wave — Saw")
        displays_before = list(self.surface.displays)

        backend.fail = True
        send_control(controller, 1, 64)
        self.assertEqual(wave.value, 2.0)
        self.assertEqual(self.surface.displays, displays_before)
        self.assertEqual(
            self.last_status(), "F1HidMain: failed to set device parameter"
        )

        backend.fail = False
        send_control(controller, 1, 64)
        self.assertEqual(wave.value, 1.0)
        self.assertEqual(self.surface.last_display()[:4], ("0", "2", False, False))
        self.assertEqual(self.last_status(), "F1: Wave — Triangle")
        self.assertIsNone(controller._display.error_code)

    def test_raising_write_backend_reports_error_without_crash(self):
        level = FakeDeviceParameter(
            name="Level", value=64.0, min=0.0, max=127.0
        )
        device = FakeDevice(name="Synth", parameters=[level])
        song, track = self.make_device_song([device])
        backend = ToggleFailBackend(song, raise_error=True)
        controller = self.make_controller(song, backend=backend)
        enter_device_layer(controller)
        send_control(controller, 1, 64)
        displays_before = list(self.surface.displays)
        send_control(controller, 1, 100)
        self.assertAlmostEqual(level.value, 64.0)
        self.assertEqual(self.surface.displays, displays_before)
        self.assertEqual(
            self.last_status(), "F1HidMain: failed to set device parameter"
        )

    def test_failed_write_after_transient_does_not_show_fake_value(self):
        controller, backend, level = self.make_level_controller(64.0)
        self.clock.advance(2.5)
        controller.tick()
        send_control(controller, 1, 64)  # engages 1:1 without writing
        backend.fail = True
        send_control(controller, 1, 100)
        self.assertAlmostEqual(level.value, 64.0)
        self.assertEqual(
            self.last_status(), "F1HidMain: failed to set device parameter"
        )
        # No fake 100 normalized value is shown; the latched error code is.
        self.assertEqual(controller.display_value, ERROR_CODE_PARAMETER)
        self.assertNotEqual(controller.display_value, 100)

        backend.fail = False
        send_control(controller, 1, 90)
        self.assertAlmostEqual(level.value, 90.0)
        self.assertEqual(controller.display_value, 90)
        self.assertIsNone(controller._display.error_code)


class DeviceBackendParityTests(unittest.TestCase):
    def test_device_parameters_filter_utilities_and_preserve_raw_indexes(self):
        raw = [
            FakeDeviceParameter(name="Device On", value=1.0, min=0.0, max=1.0),
            FakeDeviceParameter(name="Cutoff", value=0.25, min=0.0, max=2.0),
            FakeDeviceParameter(name="Device Active", value=1.0, min=0.0, max=1.0),
            FakeDeviceParameter(name="Resonance", value=0.5, min=0.0, max=1.0),
        ]
        device = FakeDevice(name="Drift", parameters=raw)
        backend = LomLiveBackend(FakeSong())
        parameters = backend.device_parameters(device)
        self.assertEqual(
            [parameter.name for parameter in parameters],
            ["Cutoff", "Resonance"],
        )
        self.assertEqual([parameter.index for parameter in parameters], [1, 3])

        self.assertTrue(
            backend.set_device_parameter(device, parameters[0].index, 1.5)
        )
        self.assertEqual(raw[1].value, 1.5)
        self.assertEqual(raw[0].value, 1.0)
        self.assertTrue(
            backend.set_device_parameter(device, parameters[1].index, 0.25)
        )
        self.assertEqual(raw[3].value, 0.25)
        self.assertEqual(raw[2].value, 1.0)

    def test_backend_parameter_metadata_and_malformed_value_items(self):
        raw = FakeDeviceParameter(
            name="Wave",
            value=2.0,
            min=0.0,
            max=3.0,
            is_quantized=True,
            value_items=["Sine", "Triangle", "Saw", "Square"],
        )
        backend = LomLiveBackend(FakeSong())
        parameters = backend.device_parameters(
            FakeDevice(name="Synth", parameters=[raw])
        )
        self.assertTrue(parameters[0].is_quantized)
        self.assertEqual(
            parameters[0].value_items,
            ("Sine", "Triangle", "Saw", "Square"),
        )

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

        first = backend.device_parameters(
            FakeDevice(parameters=[BadItems()])
        )[0]
        self.assertEqual(first.value_items, ())
        second = backend.device_parameters(
            FakeDevice(parameters=[StringItems()])
        )[0]
        self.assertEqual(second.value_items, ())

    def test_backend_device_parameter_access_is_defensive_and_clamps(self):
        parameter = FakeDeviceParameter(
            name="Cutoff", value=0.25, min=0.0, max=2.0
        )
        device = FakeDevice(name="Drift", parameters=[parameter])
        backend = LomLiveBackend(FakeSong())
        self.assertEqual(backend.device_parameters(None), ())
        self.assertEqual(backend.device_parameters(object()), ())

        class BrokenParameters:
            @property
            def parameters(self):
                raise RuntimeError("device gone")

        broken = BrokenParameters()
        self.assertEqual(backend.device_parameters(broken), ())
        self.assertFalse(backend.set_device_parameter(broken, 0, 0.5))
        self.assertFalse(backend.set_device_parameter(None, 0, 0.5))
        self.assertFalse(backend.set_device_parameter(device, -1, 0.5))
        self.assertFalse(backend.set_device_parameter(device, 1, 0.5))

        self.assertTrue(backend.set_device_parameter(device, 0, 5.0))
        self.assertEqual(parameter.value, 2.0)
        self.assertTrue(backend.set_device_parameter(device, 0, -1.0))
        self.assertEqual(parameter.value, 0.0)

        class UnsettableParameter:
            name = "Frozen"
            min = 0.0
            max = 1.0
            value = 0.5

            def __setattr__(self, key, value):
                raise RuntimeError("read only")

        frozen_device = FakeDevice(name="Frozen", parameters=[])
        frozen_device.parameters = [UnsettableParameter()]
        parameters = backend.device_parameters(frozen_device)
        self.assertEqual(len(parameters), 1)
        self.assertEqual(parameters[0].name, "Frozen")
        self.assertFalse(
            backend.set_device_parameter(frozen_device, 0, 1.0)
        )

    def test_selected_track_devices_walks_rack_chain_and_selects(self):
        inner = FakeDevice(
            name="Drift",
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)],
        )
        rack = FakeDevice(name="Analog Rack", parameters=[])
        rack.chains = [FakeChain(devices=[inner])]
        effect = FakeDevice(
            name="EQ",
            parameters=[FakeDeviceParameter(name="Gain", value=0.5)],
        )
        track = FakeTrack(name="Synth", devices=[rack, effect])
        track.view.selected_device = None
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = LomLiveBackend(song)

        devices = backend.selected_track_devices()
        self.assertEqual(
            [device.name for device in devices], ["Analog Rack", "Drift", "EQ"]
        )
        self.assertIs(backend.selected_device(), inner)
        self.assertTrue(backend.select_selected_track_device(inner))
        self.assertIs(track.view.selected_device, inner)
        self.assertIs(backend.selected_device(), inner)
        self.assertTrue(backend.select_selected_track_device(effect))
        self.assertIs(track.view.selected_device, effect)
        self.assertFalse(backend.select_selected_track_device(None))

    def test_select_device_failure_paths_return_false(self):
        class RejectingTrackView:
            def __init__(self):
                self._selected = None

            @property
            def selected_device(self):
                return self._selected

            @selected_device.setter
            def selected_device(self, value):
                raise RuntimeError("cannot select")

        class NoSelectView:
            selected_track = None

            def select_device(self, device, force=False):
                raise RuntimeError("cannot select")

        track = FakeTrack(name="Synth", devices=[FakeDevice(name="D")])
        track.view = RejectingTrackView()
        song = FakeSong(tracks=[track])
        song.select_track(track)
        view = NoSelectView()
        view.selected_track = track
        song.view = view
        backend = LomLiveBackend(song)
        self.assertFalse(
            backend.select_selected_track_device(FakeDevice(name="D"))
        )
        self.assertFalse(backend.select_selected_track_device(None))

    def test_selected_device_fallback_skips_missing_parameters(self):
        empty = FakeDevice(name="Empty", parameters=[])
        power_only = FakeDevice(
            name="Only Power",
            parameters=[FakeDeviceParameter(name="Device On", value=1.0)],
        )

        class MissingParameters:
            name = "Gone"

        rack = FakeDevice(
            name="Macro Rack",
            parameters=[
                FakeDeviceParameter(name="Macro 1", value=0.5)
            ],
        )
        track = FakeTrack(
            name="Synth",
            devices=[empty, power_only, MissingParameters(), rack],
        )
        track.view.selected_device = None
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = LomLiveBackend(song)
        self.assertIs(backend.selected_device(), rack)


class PortedDeviceControlsParityTests(unittest.TestCase):
    def test_resolve_device_banks_normalizes_names_and_compacts_remainder(self):
        def param(index, name):
            return DeviceParameter(
                index=index,
                name=name,
                min=0.0,
                max=1.0,
                value=0.5,
            )

        parameters = (
            param(0, "Device On"),
            param(1, "  osc 1 wave "),
            param(2, "OSC 1 OCT"),
            param(3, "Osc 1 Shape"),
            param(4, "Osc 1 Gain"),
            param(5, "Env 1 Attack"),
            param(6, "Env 1 Decay"),
            param(7, "Env 1 Sustain"),
            param(8, "Env 1 Release"),
            param(9, "LP Freq"),
            param(10, "LP Res"),
            param(11, "Env 2 Attack"),
            param(12, "Osc 2 Wave"),
            param(13, "LP Type"),
            param(14, "Extra A"),
            param(15, "Extra B"),
        )
        # Device On is not filtered here; resolve only sees given params.
        banks = resolve_device_banks(parameters)
        self.assertEqual(
            [bank.name for bank in banks],
            [
                "Osc 1 + Amp Env",
                "Filter + Filter Env",
                "Osc 2 + Character",
                "Default 1",
            ],
        )
        first = banks[0]
        self.assertEqual(
            [slot.index if slot is not None else None for slot in first.parameters],
            [1, 2, 3, 4, 5, 6, 7, 8],
        )
        self.assertEqual(banks[-1].parameters[0].index, 0)
        self.assertEqual(banks[-1].parameters[1].index, 14)
        self.assertEqual(banks[-1].parameters[2].index, 15)
        self.assertEqual(len(banks[-1].parameters), 3)

    def test_device_controls_drum_mode_uses_active_pad_first_chain(self):
        device_a = FakeDevice(
            name="PadA",
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)],
        )
        device_b = FakeDevice(
            name="PadB",
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)],
        )
        second_in_chain = FakeDevice(
            name="Second",
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)],
        )
        other_chain = FakeDevice(
            name="OtherChain",
            parameters=[FakeDeviceParameter(name="Cutoff", value=0.5)],
        )
        rack = FakeDevice(
            name="Drum Rack",
            drum_pads=[
                FakeDrumPad(
                    note=36,
                    chains=[
                        FakeChain(devices=[device_a, second_in_chain]),
                        FakeChain(devices=[other_chain]),
                    ],
                ),
                FakeDrumPad(
                    note=37,
                    chains=[FakeChain(devices=[device_b])],
                ),
            ],
            has_drum_pads=True,
            can_have_drum_pads=True,
        )
        track = FakeTrack(name="Drums", devices=[rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        backend = LomLiveBackend(song)
        controls = DeviceControls(backend)
        statuses = []

        class Selection:
            def __init__(self, drum_note):
                self.drum_note = drum_note

        feedback = controls.handle_knob(
            TrackMode.DRUM,
            Selection(36),
            0,
            64,
            statuses.append,
        )
        self.assertIsNone(feedback)  # first CC seeds the position
        feedback = controls.handle_knob(
            TrackMode.DRUM,
            Selection(36),
            0,
            127,
            statuses.append,
        )
        self.assertIsNotNone(feedback)
        self.assertAlmostEqual(device_a.parameters[0].value, 1.0)
        self.assertAlmostEqual(second_in_chain.parameters[0].value, 0.5)
        self.assertAlmostEqual(other_chain.parameters[0].value, 0.5)
        self.assertAlmostEqual(device_b.parameters[0].value, 0.5)

        feedback = controls.handle_knob(
            TrackMode.DRUM,
            Selection(37),
            0,
            64,
            statuses.append,
        )
        self.assertIsNotNone(feedback)
        feedback = controls.handle_knob(
            TrackMode.DRUM,
            Selection(37),
            0,
            127,
            statuses.append,
        )
        self.assertIsNotNone(feedback)
        self.assertAlmostEqual(device_b.parameters[0].value, 1.0)
        self.assertAlmostEqual(device_a.parameters[0].value, 1.0)

    def test_device_controls_write_failure_status_message(self):
        level = FakeDeviceParameter(name="Level", value=0.5)
        device = FakeDevice(name="Synth", parameters=[level])
        track = FakeTrack(name="Synth", devices=[device])
        track.view.selected_device = device
        song = FakeSong(tracks=[track])
        song.select_track(track)

        class FailBackend(LomLiveBackend):
            def set_device_parameter(self, device, index, value):
                return False

        controls = DeviceControls(FailBackend(song))
        statuses = []
        controls.handle_knob(
            TrackMode.NONE, None, 0, 64, statuses.append, True
        )
        feedback = controls.handle_fader(
            TrackMode.NONE, None, 0, 0, statuses.append, True
        )
        self.assertIsNone(feedback)
        self.assertNotIn(PARAMETER_WRITE_FAILED_MESSAGE, statuses)
        feedback = controls.handle_knob(
            TrackMode.NONE, None, 0, 127, statuses.append, True
        )
        self.assertIsNone(feedback)
        self.assertEqual(statuses[-1], PARAMETER_WRITE_FAILED_MESSAGE)
        self.assertEqual(level.value, 0.5)

    def test_backend_drum_pad_device_returns_first_device_of_first_chain(self):
        device_a = make_numbered_device("PadA", count=1)
        device_b = make_numbered_device("PadB", count=1)
        device_c = make_numbered_device("OtherChain", count=1)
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
        backend = LomLiveBackend(song)

        self.assertIs(backend.drum_pad_device(0), device_a)
        self.assertIsNone(backend.drum_pad_device(1))
        self.assertIsNone(backend.drum_pad_device(2))
        self.assertIsNone(backend.drum_pad_device(-1))
        self.assertIsNone(backend.drum_pad_device(99))


if __name__ == "__main__":
    unittest.main()
