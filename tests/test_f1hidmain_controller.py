"""Headless HidController tests for the F1HidMain layer router.

Ticket 21 delivered the router foundation (SHIFT layer menu and the
shared transport jobs); ticket 22 turns it into the real layer router:
declarative tables drive dispatch, modifier-role buttons fire their tap
on release unless consumed, the Session clip grid owns the pads and the
minimal Mixer/Device/Sequencer layers keep their controls reserved.
"""

import unittest

from F1HidMain.backend import LomLiveBackend, RecordQuantization
from F1HidMain.controller import (
    ERROR_CODE_ACTION,
    HidController,
    LAYERS,
    RECORD_FAILED_MESSAGE,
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
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import FakeDevice, FakeSong, FakeTrack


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
    def make_controller(self, song=None, backend=None, clock=None):
        self.song = song if song is not None else FakeSong()
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock(0.0)
        self.backend = (
            backend if backend is not None else LomLiveBackend(self.song)
        )
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
        )
        return self.controller

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def make_record_song(self):
        track = FakeTrack(
            name="Synth",
            devices=[FakeDevice(name="Drift")],
            clip_slots_count=1,
        )
        song = FakeSong(tracks=[track])
        song.select_track(track)
        return song, track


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

    def test_poll_tick_keeps_layer_menu_pads_visible_while_shift_held(self):
        controller = self.make_controller()
        for layer_index, layer in enumerate(LAYERS):
            controller.handle(ButtonPress(name="SHIFT"))
            controller.handle(PadPress(index=layer_index))
            controller.handle(PadRelease(index=layer_index))
            controller.handle(ButtonRelease(name="SHIFT"))
            self.assertEqual(controller.active_layer, layer)
            controller.handle(ButtonPress(name="SHIFT"))
            self.assertEqual(
                self.surface.pad_colours[layer_index],
                {
                    "SESSION": PadColour.LAYER_SESSION,
                    "MIXER": PadColour.LAYER_MIXER,
                    "DEVICE": PadColour.LAYER_DEVICE,
                    "SEQUENCER": PadColour.LAYER_SEQUENCER,
                }[layer],
            )
            for _ in range(3):
                controller.tick()
            expected = (
                PadColour.LAYER_SESSION,
                PadColour.LAYER_MIXER,
                PadColour.LAYER_DEVICE,
                PadColour.LAYER_SEQUENCER,
            )
            for index in range(4):
                expected_colour = (
                    expected[index]
                    if index == layer_index
                    else {
                        "SESSION": PadColour.LAYER_SESSION_DIM,
                        "MIXER": PadColour.LAYER_MIXER_DIM,
                        "DEVICE": PadColour.LAYER_DEVICE_DIM,
                        "SEQUENCER": PadColour.LAYER_SEQUENCER_DIM,
                    }[LAYERS[index]]
                )
                self.assertEqual(
                    self.surface.pad_colours[index],
                    expected_colour,
                    "layer %s pad %d after tick" % (layer, index),
                )
            for index in range(4, 16):
                self.assertEqual(
                    self.surface.pad_colours[index], PadColour.OFF
                )
            controller.handle(ButtonRelease(name="SHIFT"))

    def test_pads_without_shift_are_owned_by_the_session_grid(self):
        controller = self.make_controller()
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(controller.active_layer, "SESSION")
        # Empty song: no slot at this position, pad stays off.
        self.assertEqual(self.surface.pad_colours[0], PadColour.OFF)
        self.assertIn(
            "F1: no clip slot at this position", self.surface.statuses
        )

    def test_layer_change_clears_held_state(self):
        controller = self.make_controller()
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=3))
        controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(controller.active_layer, "SEQUENCER")
        controller.release_all()
        self.assertFalse(controller.shift_menu_open)


class ModifierPolicyTests(ControllerTestCase):
    """Tap/hold policy and the single active modifier with bright LED."""

    def test_modifier_consumed_by_pad_press_does_not_fire_tap(self):
        song, track = self.make_record_song()
        controller = self.make_controller(song=song)
        self.press("CAPTURE")
        self.assertEqual(controller.active_modifier, "CAPTURE")
        # The pad gesture consumes the modifier, so the release must not
        # toggle session record.
        controller.handle(PadPress(index=0))
        self.assertIsNone(controller.active_modifier)
        self.release("CAPTURE")
        self.assertFalse(self.song.session_record)
        self.assertFalse(controller.recording)
        self.assertTrue(self.surface.is_off("CAPTURE"))

    def test_modifier_consumed_by_knob_event_does_not_fire_tap(self):
        controller = self.make_controller()
        self.press("BROWSE")
        self.assertTrue(self.surface.is_bright("BROWSE"))
        controller.handle(KnobValue(index=0, value=100))
        self.assertIsNone(controller.active_modifier)
        # BROWSE + knob now rides the lane send; with no sends it
        # reports that safely and writes nothing. The release must
        # stay silent because the tap is reserved anyway.
        self.assertEqual(
            self.surface.statuses, ["F1: no sends available"]
        )
        self.release("BROWSE")
        self.assertEqual(
            self.surface.statuses, ["F1: no sends available"]
        )

    def test_only_one_modifier_active_at_a_time(self):
        song, track = self.make_record_song()
        controller = self.make_controller(song=song)
        self.press("CAPTURE")
        self.press("BROWSE")
        self.assertEqual(controller.active_modifier, "CAPTURE")
        self.assertTrue(self.surface.is_bright("CAPTURE"))
        self.assertTrue(self.surface.is_off("BROWSE"))
        # The ignored second modifier never fires a tap on release.
        self.release("BROWSE")
        self.assertEqual(self.song.session_record, False)
        self.release("CAPTURE")
        self.assertTrue(self.song.session_record)

    def test_non_modifier_buttons_fire_on_press(self):
        controller = self.make_controller()
        self.press("SYNC")
        self.assertTrue(self.song.is_playing)
        self.release("SYNC")
        self.assertTrue(self.song.is_playing)

    def test_capture_fires_on_press_in_mixer_layer(self):
        # MIXER has no CAPTURE modifier role, so its tap fires on press.
        song, track = self.make_record_song()
        controller = self.make_controller(song=song)
        controller.handle(ButtonPress(name="SHIFT"))
        controller.handle(PadPress(index=1))
        controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(controller.active_layer, "MIXER")
        self.press("CAPTURE")
        self.assertTrue(self.song.session_record)
        self.assertTrue(controller.recording)
        self.assertIsNone(controller.active_modifier)

    def test_layer_menu_is_exclusive_for_buttons(self):
        controller = self.make_controller()
        self.press("SHIFT")
        self.press("SYNC")
        self.assertFalse(self.song.is_playing)
        self.press("CAPTURE")
        self.assertIsNone(controller.active_modifier)
        self.release("SHIFT")
        self.assertEqual(self.surface.statuses.count("F1: Layer — Session"), 1)

    def test_held_input_tracking_seams(self):
        controller = self.make_controller()
        self.press("CAPTURE")
        controller.handle(PadPress(index=5))
        self.assertEqual(controller.held_buttons, frozenset({"CAPTURE"}))
        self.assertEqual(controller.held_pads, frozenset({5}))
        self.assertIsNotNone(controller.last_input_at)


class LayerSwitchCleanupTests(ControllerTestCase):
    """Layer changes cancel holds, release state and never act on scraps."""

    def test_layer_switch_releases_held_modifier_and_pad(self):
        controller = self.make_controller()
        self.press("CAPTURE")
        controller.handle(PadPress(index=7))
        self.assertEqual(controller.held_pads, frozenset({7}))
        self.press("SHIFT")
        controller.handle(PadPress(index=2))
        self.assertEqual(controller.active_layer, "DEVICE")
        self.assertEqual(controller.held_buttons, frozenset())
        self.assertEqual(controller.held_pads, frozenset())
        self.assertIsNone(controller.active_modifier)
        # The stale CAPTURE release must not toggle record afterwards.
        self.release("CAPTURE")
        self.assertFalse(self.song.session_record)
        # The stale pad release lands on the new layer harmlessly.
        controller.handle(PadRelease(index=7))
        self.assertEqual(controller.active_layer, "DEVICE")

    def test_release_all_clears_menu_and_holds(self):
        controller = self.make_controller()
        self.press("CAPTURE")
        controller.handle(PadPress(index=7))
        controller.release_all()
        self.assertFalse(controller.shift_menu_open)
        self.assertEqual(controller.held_buttons, frozenset())
        self.assertEqual(controller.held_pads, frozenset())
        self.assertIsNone(controller.active_modifier)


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
        self.clock.advance(2.1)
        controller.tick()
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
        # CAPTURE has a modifier role in Session, so its tap fires on
        # release unless a pad/encoder gesture consumed it first.
        song, track = self.make_record_song()
        controller = self.make_controller(song=song)
        self.press("CAPTURE")
        self.assertFalse(self.song.session_record)
        self.assertTrue(self.surface.is_bright("CAPTURE"))
        self.release("CAPTURE")
        self.assertTrue(self.song.session_record)
        self.assertTrue(self.surface.is_bright("CAPTURE"))
        self.assertEqual(
            [tuple((note.pitch, note.start_time)) for note in track.clip_slots[0].clip.notes],
            [],
        )
        self.tap("CAPTURE")
        self.assertFalse(self.song.session_record)
        self.assertTrue(self.surface.is_off("CAPTURE"))

    def test_capture_press_alone_does_not_toggle_record(self):
        song, track = self.make_record_song()
        controller = self.make_controller(song=song)
        self.press("CAPTURE")
        self.assertFalse(self.song.session_record)
        self.release("CAPTURE")
        self.assertTrue(self.song.session_record)

    def test_record_failure_reports_error(self):
        song, track = self.make_record_song()
        controller = self.make_controller(
            backend=FailingRecordBackend(song)
        )
        self.tap("CAPTURE")
        self.assertIn(RECORD_FAILED_MESSAGE, self.surface.statuses)
        self.assertFalse(controller.recording)
        self.assertFalse(self.song.session_record)
        self.assertFalse(track.arm)

    def test_quant_cycles_record_quantization_with_display_code(self):
        controller = self.make_controller()
        self.assertEqual(
            controller.record_quantization,
            RecordQuantization.SIXTEENTH,
        )
        self.assertEqual(
            self.backend.song_recording_quantization(),
            RecordQuantization.SIXTEENTH,
        )
        controller.handle(ButtonPress(name="QUANT"))
        self.assertEqual(
            controller.record_quantization,
            RecordQuantization.SIXTEENTH_TRIPLET,
        )
        self.assertEqual(
            controller.display_value,
            RECORD_QUANTIZATION_DISPLAY_CODES[
                RecordQuantization.SIXTEENTH_TRIPLET
            ],
        )
        # Cycling without recording leaves Live's quantization untouched.
        self.assertEqual(
            self.backend.song_recording_quantization(),
            RecordQuantization.SIXTEENTH,
        )
        # Cycling wraps back around to the default after the full cycle.
        for _ in range(len(RECORD_QUANTIZATION_CYCLE) - 1):
            controller.handle(ButtonPress(name="QUANT"))
        self.assertEqual(
            controller.record_quantization,
            RecordQuantization.SIXTEENTH,
        )
        self.assertEqual(
            self.backend.song_recording_quantization(),
            RecordQuantization.SIXTEENTH,
        )

    def test_quantization_failure_reports_error(self):
        song, track = self.make_record_song()
        controller = self.make_controller(
            backend=FailingQuantizationBackend(song)
        )
        # Starting recording logs the failed initial quantization write and
        # continues with the current Live quantization.
        self.tap("CAPTURE")
        self.assertTrue(controller.recording)
        self.surface.statuses.clear()
        controller.handle(ButtonPress(name="QUANT"))
        self.assertIn(RECORD_FAILED_MESSAGE, self.surface.statuses)
        self.assertTrue(controller.recording)
        self.assertEqual(
            controller.record_quantization,
            RecordQuantization.SIXTEENTH_TRIPLET,
        )

    def test_reverse_calls_undo(self):
        # REVERSE has a modifier role in Session: undo fires on release.
        controller = self.make_controller()
        self.press("REVERSE")
        self.assertEqual(self.song.undo_calls, 0)
        self.release("REVERSE")
        self.assertEqual(self.song.undo_calls, 1)

    def test_undo_failure_reports_error(self):
        song = FakeSong()
        controller = self.make_controller(
            backend=FailingUndoBackend(song)
        )
        self.tap("REVERSE")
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
    def test_browse_tap_reserved_and_size_safe_without_sends(self):
        controller = self.make_controller()
        # BROWSE tap is reserved in Session (it is the pad/encoder
        # modifier): no status, no layer change, LED stays off.
        self.tap("BROWSE")
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.assertEqual(
            [
                message
                for message in self.surface.statuses
                if not message.startswith("F1: Layer")
            ],
            [],
        )
        # SIZE tap reaches the Session layer; with no sends available it
        # reports the safe informational status and keeps its LED off.
        self.tap("SIZE")
        self.assertTrue(self.surface.is_off("SIZE"))
        self.assertIn("F1: no sends available", self.surface.statuses)
        # BROWSE is a modifier-role button: while held (unconsumed) its
        # LED is bright; back off once released.
        self.press("BROWSE")
        self.assertTrue(self.surface.is_bright("BROWSE"))
        self.release("BROWSE")
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.assertFalse(
            any(
                message.startswith("F1HidMain:")
                for message in self.surface.statuses
            )
        )

    def test_reserved_s_buttons_keep_bottom_leds_off(self):
        from F1HidMain.feedback import LedState

        controller = self.make_controller()
        for name in ("S1", "S2", "S3", "S4"):
            self.tap(name)
        self.assertEqual(
            self.surface.bottom_leds,
            {index: (LedState.OFF, LedState.OFF)
             for index in (1, 2, 3, 4)},
        )

    def test_encoder_push_stops_all_clips_in_session(self):
        from tests.fakes.live import FakeTrack

        song = FakeSong(tracks=[FakeTrack(clip_slots_count=1)])
        controller = self.make_controller(song=song)
        self.press("ENCODER_PUSH")
        self.assertEqual(song.tracks[0].stop_all_calls, 1)
        self.assertIn("F1: Stopped all clips", self.surface.statuses)

    def test_stop_all_failure_reports_error_code(self):
        class FailingStopBackend(LomLiveBackend):
            def stop_all_clips(self):
                return False

        controller = self.make_controller(
            backend=FailingStopBackend(FakeSong())
        )
        self.press("ENCODER_PUSH")
        self.assertIn(
            "F1HidMain: failed to stop all clips", self.surface.statuses
        )

    def test_analog_events_on_empty_song_are_safe(self):
        controller = self.make_controller()
        controller.handle(EncoderDelta(delta=3))
        controller.handle(KnobValue(index=0, value=8191))
        controller.handle(FaderValue(index=3, value=0))
        # Ticket 23: the encoder and knobs reach the Session layer; on an
        # empty song they only report safe informational statuses.
        self.assertIn(
            "F1: Session window — no tracks or scenes",
            self.surface.statuses,
        )
        self.assertIn("F1: no sends available", self.surface.statuses)
        self.assertFalse(
            any(
                message.startswith("F1HidMain:")
                for message in self.surface.statuses
            )
        )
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
