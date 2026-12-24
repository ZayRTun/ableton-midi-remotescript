"""Headless HidController tests for the F1HidMain minimal router.

Ticket 21 delivers the router foundation: the SHIFT layer menu, the
layer-independent transport jobs (SYNC/QUANT/CAPTURE/REVERSE/TYPE) and the
end-to-end input -> semantic event -> feedback path. Layer handlers arrive
with tickets 22+; until then every layer-specific control is reserved.
"""

import unittest

from F1HidMain.backend import LomLiveBackend, RecordQuantization
from F1HidMain.controller import (
    ERROR_CODE_ACTION,
    HidController,
    LAYERS,
    RECORD_QUANTIZATION_CYCLE,
    RECORD_QUANTIZATION_DISPLAY_CODES,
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
from F1HidMain.feedback import LedState, PadColour
from tests.fakes.f1hid import FakeSurfaceOutput
from tests.fakes.live import FakeSong


class FakeBridge:
    def __init__(self, available=True):
        self._available = available
        self.sent = []

    def is_available(self):
        return self._available

    def send_note_on(self, note, channel=0):
        self.sent.append(("on", note, channel))

    def send_note_off(self, note, channel=0):
        self.sent.append(("off", note, channel))


class FailingTransportBackend(LomLiveBackend):
    def start_playing(self):
        return False

    def stop_playing(self):
        return False


class FailingUndoBackend(LomLiveBackend):
    def undo(self):
        return False


class FailingRecordBackend(LomLiveBackend):
    def set_song_session_record(self, enabled):
        return False


class FailingQuantizationBackend(LomLiveBackend):
    def set_song_recording_quantization(self, quantization):
        return False


class ControllerTestCase(unittest.TestCase):
    def make_controller(self, song=None, backend=None):
        self.song = song if song is not None else FakeSong()
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.backend = (
            backend if backend is not None else LomLiveBackend(self.song)
        )
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
        )
        return self.controller


class ShiftLayerMenuTests(ControllerTestCase):
    def test_startup_layer_is_session(self):
        controller = self.make_controller()
        self.assertEqual(controller.active_layer, "SESSION")
        self.assertEqual(LAYERS[0], "SESSION")
        self.assertEqual(len(LAYERS), 4)

    def test_shift_press_opens_layer_menu(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="SHIFT"))
        self.assertTrue(controller.shift_menu_open)
        # Layer pads 0-3: active bright, others dim; other pads off.
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.LAYER_SESSION
        )
        self.assertEqual(self.surface.pad_colours[1], PadColour.LAYER_MIXER_DIM)
        self.assertEqual(self.surface.pad_colours[2], PadColour.LAYER_DEVICE_DIM)
        self.assertEqual(
            self.surface.pad_colours[3], PadColour.LAYER_SEQUENCER_DIM
        )
        for index in range(4, 16):
            self.assertEqual(self.surface.pad_colours[index], PadColour.OFF)
        self.assertTrue(self.surface.is_bright("SHIFT"))
        # Display shows the active layer number and status names the layer.
        self.assertEqual(self.surface.last_display()[:4], ("0", "1", False, False))
        self.assertTrue(
            any("Session" in message for message in self.surface.statuses)
        )

    def test_layer_pad_press_latches_layer_and_release_returns_to_it(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=2))
        self.assertEqual(controller.active_layer, "DEVICE")
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.LAYER_DEVICE
        )
        self.assertEqual(self.surface.last_display()[:4], ("0", "3", False, False))
        self.assertTrue(
            any("Device" in message for message in self.surface.statuses)
        )
        controller.handle(ButtonRelease(name="SHIFT"))
        self.assertFalse(controller.shift_menu_open)
        self.assertEqual(controller.active_layer, "DEVICE")
        # Pads return to the (layer-handler free) normal render: all off.
        for index in range(16):
            self.assertEqual(self.surface.pad_colours[index], PadColour.OFF)
        self.assertTrue(self.surface.is_off("SHIFT"))

    def test_shift_tap_alone_keeps_layer(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(controller.active_layer, "SESSION")
        self.assertFalse(controller.shift_menu_open)

    def test_menu_pads_four_to_fifteen_do_nothing(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="SHIFT"))
        for index in range(4, 16):
            controller.handle(PadPress(index=index))
            controller.handle(PadRelease(index=index))
        self.assertEqual(controller.active_layer, "SESSION")

    def test_pads_without_shift_are_reserved_for_layer_handlers(self):
        controller = self.make_controller()
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(controller.active_layer, "SESSION")
        self.assertEqual(self.surface.pad_colours[0], PadColour.OFF)

    def test_layer_change_clears_held_state(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=3))
        controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(controller.active_layer, "SEQUENCER")
        controller.release_all()
        self.assertFalse(controller.shift_menu_open)


class TransportButtonTests(ControllerTestCase):
    def test_sync_toggles_transport_and_led(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="SYNC"))
        self.assertTrue(self.song.is_playing)
        self.assertTrue(self.surface.is_bright("SYNC"))
        controller.handle(ButtonRelease(name="SYNC"))
        controller.handle(ButtonPress(name="SYNC"))
        self.assertFalse(self.song.is_playing)
        self.assertTrue(self.surface.is_off("SYNC"))

    def test_refresh_transport_led_follows_backend(self):
        controller = self.make_controller()
        self.song.is_playing = True
        controller.refresh_transport_led()
        self.assertTrue(self.surface.is_bright("SYNC"))
        self.song.is_playing = False
        controller.tick()
        self.assertTrue(self.surface.is_off("SYNC"))

    def test_transport_failure_reports_error_code(self):
        song = FakeSong()
        controller = self.make_controller(
            backend=FailingTransportBackend(song)
        )
        controller.handle(ButtonPress(name="SYNC"))
        self.assertTrue(
            any(
                message.startswith("F1HidMain:")
                for message in self.surface.statuses
            )
        )
        self.assertEqual(controller.display_value, ERROR_CODE_ACTION)
        self.assertEqual(
            self.surface.last_display()[:4], ("9", "5", False, False)
        )

    def test_capture_toggles_session_record_and_led(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="CAPTURE"))
        self.assertTrue(self.song.session_record)
        self.assertTrue(self.surface.is_bright("CAPTURE"))
        controller.handle(ButtonPress(name="CAPTURE"))
        self.assertFalse(self.song.session_record)
        self.assertTrue(self.surface.is_off("CAPTURE"))

    def test_record_failure_reports_error(self):
        song = FakeSong()
        controller = self.make_controller(
            backend=FailingRecordBackend(song)
        )
        controller.handle(ButtonPress(name="CAPTURE"))
        self.assertTrue(
            any(
                "failed" in message for message in self.surface.statuses
            )
        )

    def test_quant_cycles_record_quantization_with_display_code(self):
        controller = self.make_controller()
        self.assertEqual(
            self.backend.song_recording_quantization(),
            RecordQuantization.SIXTEENTH,
        )
        controller.handle(ButtonPress(name="QUANT"))
        self.assertEqual(
            self.backend.song_recording_quantization(),
            RecordQuantization.SIXTEENTH_TRIPLET,
        )
        self.assertEqual(
            controller.display_value,
            RECORD_QUANTIZATION_DISPLAY_CODES[
                RecordQuantization.SIXTEENTH_TRIPLET
            ],
        )
        # Cycling wraps back around to OFF after the full cycle.
        for _ in range(len(RECORD_QUANTIZATION_CYCLE) - 1):
            controller.handle(ButtonPress(name="QUANT"))
        self.assertEqual(
            self.backend.song_recording_quantization(),
            RecordQuantization.SIXTEENTH,
        )

    def test_quantization_failure_reports_error(self):
        song = FakeSong()
        controller = self.make_controller(
            backend=FailingQuantizationBackend(song)
        )
        controller.handle(ButtonPress(name="QUANT"))
        self.assertTrue(
            any(
                "failed" in message for message in self.surface.statuses
            )
        )

    def test_reverse_calls_undo(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="REVERSE"))
        self.assertEqual(self.song.undo_calls, 1)

    def test_undo_failure_reports_error(self):
        song = FakeSong()
        controller = self.make_controller(
            backend=FailingUndoBackend(song)
        )
        controller.handle(ButtonPress(name="REVERSE"))
        self.assertTrue(
            any(
                "failed" in message for message in self.surface.statuses
            )
        )

    def test_type_toggles_detail_view_and_led(self):
        song = FakeSong()
        song.application_view.show_view("Detail")
        song.application_view.show_view("Detail/Clip")
        controller = self.make_controller(song=song)
        controller.handle(ButtonPress(name="TYPE"))
        self.assertEqual(self.backend.detail_view_state(), "device")
        self.assertTrue(self.surface.is_bright("TYPE"))
        controller.handle(ButtonPress(name="TYPE"))
        self.assertEqual(self.backend.detail_view_state(), "clip")
        self.assertTrue(self.surface.is_dim("TYPE"))

    def test_type_led_off_when_detail_view_hidden(self):
        controller = self.make_controller()
        self.assertEqual(self.backend.detail_view_state(), "hidden")
        controller.handle(Refresh())
        self.assertTrue(self.surface.is_off("TYPE"))

    def test_view_toggle_failure_reports_error(self):
        class FailingViewBackend(LomLiveBackend):
            def toggle_clip_device_view(self):
                return None

        song = FakeSong()
        controller = self.make_controller(
            backend=FailingViewBackend(song)
        )
        controller.handle(ButtonPress(name="TYPE"))
        self.assertTrue(
            any(
                "failed" in message for message in self.surface.statuses
            )
        )


class ReservedControlTests(ControllerTestCase):
    def test_reserved_buttons_do_nothing_and_keep_led_state(self):
        controller = self.make_controller()
        for name in ("BROWSE", "SIZE", "S1", "S2", "S3", "S4",
                     "ENCODER_PUSH"):
            controller.handle(ButtonPress(name=name))
            controller.handle(ButtonRelease(name=name))
            self.assertTrue(self.surface.is_off(name))
        self.assertEqual(self.surface.statuses, [])

    def test_reserved_analog_events_do_nothing(self):
        controller = self.make_controller()
        controller.handle(EncoderDelta(delta=3))
        controller.handle(KnobValue(index=0, value=8191))
        controller.handle(FaderValue(index=3, value=0))
        self.assertEqual(self.surface.statuses, [])
        self.assertEqual(controller.active_layer, "SESSION")


class RefreshAndLifecycleTests(ControllerTestCase):
    def test_refresh_event_rerenders_feedback(self):
        controller = self.make_controller()
        self.song.is_playing = True
        controller.handle(Refresh())
        self.assertTrue(self.surface.is_bright("SYNC"))

    def test_refresh_during_handling_is_deferred_not_reentrant(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(Refresh())
        self.assertTrue(controller.shift_menu_open)

    def test_resend_all_feedback_repaints_leds_and_display(self):
        controller = self.make_controller()
        self.song.is_playing = True
        self.song.session_record = True
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=1))
        controller.handle(ButtonRelease(name="SHIFT"))
        self.surface.displays.clear()
        controller.resend_all_feedback()
        self.assertTrue(self.surface.is_bright("SYNC"))
        self.assertTrue(self.surface.is_bright("CAPTURE"))
        self.assertEqual(self.surface.resends, 1)
        self.assertEqual(self.controller.display_value, 2)

    def test_release_all_closes_menu(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="SHIFT"))
        controller.release_all()
        self.assertFalse(controller.shift_menu_open)
        self.assertTrue(self.surface.is_off("SHIFT"))

    def test_set_bridge_and_availability(self):
        controller = self.make_controller()
        self.assertFalse(controller.bridge_available)
        bridge = FakeBridge()
        controller.set_bridge(bridge)
        self.assertTrue(controller.bridge_available)
        controller.set_bridge(FakeBridge(available=False))
        self.assertFalse(controller.bridge_available)


if __name__ == "__main__":
    unittest.main()
