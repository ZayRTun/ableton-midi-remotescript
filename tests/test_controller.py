import unittest

from F1Main.backend import TrackMode
from F1Main.controller import MISSING_BRIDGE_MESSAGE, SequencerController
from F1Main.events import (
    ButtonPress,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
    Refresh,
)
from F1Main.feedback import LedState, PadColour
from tests.fakes.live import (
    FakeDevice,
    FakeLiveBackend,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge, FakeSurfaceOutput


def build_controller(song=None, bridge=None):
    if song is None:
        song = FakeSong()
    backend = FakeLiveBackend(song)
    surface = FakeSurfaceOutput()
    logs = []
    controller = SequencerController(
        backend=backend,
        bridge=bridge,
        surface=surface,
        log_message=logs.append,
    )
    return controller, surface, logs, backend


class PadAuditionTests(unittest.TestCase):
    def test_drum_pad_press_sends_note_on_and_release_sends_note_off(self):
        drum_rack = make_drum_rack((36, 37, 38, 39))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.active_selection.display_code, 1)

        controller.handle(PadPress(index=0))
        self.assertEqual(bridge.events, [("on", 36, 100, 0)])
        self.assertEqual(controller.display_value, 1)

        controller.handle(PadRelease(index=0))
        self.assertEqual(
            bridge.events,
            [("on", 36, 100, 0), ("off", 36, 0)],
        )

    def test_active_pad_is_bright_and_other_pads_dim_in_select_mode(self):
        drum_rack = make_drum_rack((36, 37, 38, 39))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)

        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(surface.pad_colours[0], PadColour.BRIGHT_GREEN)
        self.assertEqual(surface.pad_colours[1], PadColour.DIM_BLUE)

    def test_drum_default_selection_is_lowest_populated_rack_pad(self):
        drum_rack = make_drum_rack((40, 42), empty_notes=(36, 37))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.active_selection.notes, (40,))
        self.assertEqual(controller.active_selection.pad_index, 4)
        self.assertEqual(controller.active_selection.display_code, 5)
        controller.handle(PadPress(index=0))
        self.assertEqual(bridge.events, [("on", 40, 100, 0)])

    def test_melodic_default_selection_is_scale_root(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(tracks=[track], root_note=0)
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.track_mode, TrackMode.MELODIC)
        self.assertEqual(controller.active_selection.notes, (60,))
        controller.handle(PadPress(index=3))
        controller.handle(PadRelease(index=3))
        self.assertEqual(bridge.events, [("on", 60, 100, 0), ("off", 60, 0)])
        self.assertEqual(controller.display_value, 1)

    def test_melodic_default_selection_follows_song_root_note(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(tracks=[track], root_note=2)
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.active_selection.notes, (62,))
        controller.handle(PadPress(index=0))
        self.assertEqual(bridge.events, [("on", 62, 100, 0)])

    def test_audio_track_is_safe_no_op(self):
        track = FakeTrack(name="Audio", has_midi_input=False)
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.track_mode, TrackMode.NONE)
        self.assertIsNone(controller.active_selection)
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

    def test_empty_midi_track_is_safe_no_op(self):
        track = FakeTrack(name="Empty MIDI", devices=[])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.track_mode, TrackMode.NONE)
        self.assertIsNone(controller.active_selection)
        controller.handle(PadPress(index=0))
        self.assertEqual(bridge.events, [])

    def test_drum_rack_without_pads_is_safe_no_op(self):
        drum_rack = make_drum_rack(())
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        self.assertIsNone(controller.active_selection)
        controller.handle(PadPress(index=0))
        self.assertEqual(bridge.events, [])

    def test_missing_bridge_is_safe_and_logged(self):
        drum_rack = make_drum_rack((36, 37))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)

        controller, surface, logs, backend = build_controller(song=song, bridge=None)

        self.assertFalse(controller.bridge_available)
        self.assertIn(MISSING_BRIDGE_MESSAGE, logs)
        self.assertIn(MISSING_BRIDGE_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, MISSING_BRIDGE_MESSAGE)

        # Pad presses must not raise or emit anything, and selection stays intact.
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertFalse(controller.bridge_available)
        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.display_value, 1)

    def test_bridge_can_be_attached_after_construction(self):
        drum_rack = make_drum_rack((36, 37))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)

        controller, surface, logs, backend = build_controller(song=song, bridge=None)
        bridge = FakeNoteBridge()
        controller.set_bridge(bridge)

        self.assertTrue(controller.bridge_available)
        controller.handle(PadPress(index=0))
        self.assertEqual(bridge.events, [("on", 36, 100, 0)])

    def test_pad_release_without_press_emits_nothing(self):
        drum_rack = make_drum_rack((36,))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        controller.handle(PadRelease(index=0))

        self.assertEqual(bridge.events, [])

    def test_out_of_range_pad_index_is_ignored(self):
        drum_rack = make_drum_rack((36,))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        controller.handle(PadPress(index=16))
        controller.handle(PadRelease(index=-1))

        self.assertEqual(bridge.events, [])

    def test_refresh_recomputes_mode_and_selection(self):
        drum_track = FakeTrack(
            name="Drums", devices=[make_drum_rack((36, 37))]
        )
        synth_track = FakeTrack(
            name="Synth", devices=[FakeDevice(name="Drift")]
        )
        song = FakeSong(tracks=[drum_track, synth_track], root_note=0)
        song.select_track(drum_track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        self.assertEqual(controller.track_mode, TrackMode.DRUM)

        song.select_track(synth_track)
        controller.handle(Refresh())

        self.assertEqual(controller.track_mode, TrackMode.MELODIC)
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

    def test_placeholder_button_and_continuous_events_are_safe_no_ops(self):
        drum_rack = make_drum_rack((36,))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=2))
        controller.handle(KnobValue(index=0, value=64))
        controller.handle(FaderValue(index=3, value=127))

        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.button_led("BROWSE"), LedState.OFF)
        self.assertEqual(controller.button_led("S4"), LedState.OFF)


if __name__ == "__main__":
    unittest.main()
