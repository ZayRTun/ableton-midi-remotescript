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

        # Pad 1 (note 36) is an empty rack pad: it neither selects nor auditions.
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(controller.active_selection.notes, (40,))
        self.assertEqual(bridge.events, [])

        # Pad 5 (index 4) is the populated note 40 pad.
        controller.handle(PadPress(index=4))
        self.assertEqual(controller.active_selection.notes, (40,))
        self.assertEqual(bridge.events, [("on", 40, 100, 0)])
        controller.handle(PadRelease(index=4))
        self.assertEqual(
            bridge.events,
            [("on", 40, 100, 0), ("off", 40, 0)],
        )

    def test_drum_pad_press_selects_and_auditions_its_mapped_voice(self):
        drum_rack = make_drum_rack((36, 38, 40))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        controller.handle(PadPress(index=2))

        self.assertEqual(controller.active_selection.notes, (38,))
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.active_selection.display_code, 3)
        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(surface.displays[-1], 3)
        self.assertEqual(bridge.events, [("on", 38, 100, 0)])

        controller.handle(PadRelease(index=2))
        self.assertEqual(
            bridge.events,
            [("on", 38, 100, 0), ("off", 38, 0)],
        )

    def test_drum_pad_index_15_maps_to_note_51_bottom_left_ascending(self):
        drum_rack = make_drum_rack((36, 51))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        controller.handle(PadPress(index=15))

        self.assertEqual(controller.active_selection.notes, (51,))
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.active_selection.display_code, 16)
        self.assertEqual(controller.pad_colour(15), PadColour.BRIGHT_GREEN)
        self.assertEqual(bridge.events, [("on", 51, 100, 0)])
        controller.handle(PadRelease(index=15))
        self.assertEqual(bridge.events, [("on", 51, 100, 0), ("off", 51, 0)])

    def test_drum_pad_colours_show_active_presence_hint_and_empty_states(self):
        drum_rack = make_drum_rack((36, 37, 38, 40))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        track.clip_slots[0].create_clip(4.0)
        track.clip_slots[0].clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 38, "start_time": 0.5, "duration": 0.25, "velocity": 100},
                ]
            }
        )

        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(3), PadColour.OFF)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(15), PadColour.OFF)
        self.assertEqual(surface.pad_colours[2], PadColour.DIM_GREEN)

        controller.handle(PadPress(index=2))

        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)
        self.assertEqual(surface.pad_colours[2], PadColour.BRIGHT_GREEN)
        controller.handle(PadRelease(index=2))

    def test_empty_drum_rack_pad_does_not_select_or_audition(self):
        drum_rack = make_drum_rack((36, 40), empty_notes=(38,))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)
        self.assertEqual(controller.pad_colour(2), PadColour.OFF)
        self.assertEqual(controller.pad_colour(15), PadColour.OFF)

        for index in (1, 2, 15):
            controller.handle(PadPress(index=index))
            controller.handle(PadRelease(index=index))

        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertIsNone(controller.display_value)
        self.assertEqual(bridge.events, [])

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

    def test_missing_bridge_still_selects_and_cycles_drum_voice(self):
        drum_rack = make_drum_rack((36, 40))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)

        controller, surface, logs, backend = build_controller(song=song, bridge=None)

        controller.handle(PadPress(index=4))
        self.assertEqual(controller.active_selection.notes, (40,))
        self.assertEqual(controller.active_selection.pad_index, 4)
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)
        self.assertEqual(controller.display_value, 5)
        controller.handle(PadRelease(index=4))

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.display_value, 1)
        self.assertFalse(controller.bridge_available)
        self.assertEqual(controller.status_message, MISSING_BRIDGE_MESSAGE)
        self.assertIn(MISSING_BRIDGE_MESSAGE, surface.status_messages)

    def test_refresh_re_evaluates_drum_rack_target_and_default_voice(self):
        drum_a = FakeTrack(name="Drums A", devices=[make_drum_rack((36, 37))])
        drum_b = FakeTrack(name="Drums B", devices=[make_drum_rack((40, 42))])
        audio_track = FakeTrack(name="Audio", has_midi_input=False)
        empty_midi = FakeTrack(name="Empty MIDI", devices=[])
        song = FakeSong(
            tracks=[drum_a, drum_b, audio_track, empty_midi],
        )
        song.select_track(drum_a)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)

        song.select_track(drum_b)
        controller.handle(Refresh())

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        self.assertEqual(controller.active_selection.notes, (40,))
        self.assertEqual(controller.active_selection.pad_index, 4)
        self.assertEqual(controller.active_selection.display_code, 5)
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

        song.select_track(audio_track)
        controller.handle(Refresh())
        self.assertEqual(controller.track_mode, TrackMode.NONE)
        self.assertIsNone(controller.active_selection)
        self.assertTrue(all(controller.pad_colour(i) == PadColour.OFF for i in range(16)))
        for index in range(16):
            controller.handle(PadPress(index=index))
            controller.handle(PadRelease(index=index))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(bridge.events, [])

        song.select_track(empty_midi)
        controller.handle(Refresh())
        self.assertEqual(controller.track_mode, TrackMode.NONE)
        self.assertIsNone(controller.active_selection)

        song.select_track(drum_a)
        controller.handle(Refresh())
        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        self.assertEqual(controller.active_selection.notes, (36,))
        controller.handle(PadPress(index=1))
        self.assertEqual(bridge.events, [("on", 37, 100, 0)])
        controller.handle(PadRelease(index=1))
        self.assertEqual(bridge.events, [("on", 37, 100, 0), ("off", 37, 0)])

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
        controller.handle(KnobValue(index=0, value=64))
        controller.handle(FaderValue(index=3, value=127))

        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.button_led("BROWSE"), LedState.OFF)
        self.assertEqual(controller.button_led("S4"), LedState.OFF)

    def test_encoder_turn_cycles_active_drum_pad_next_and_previous_wrapping(self):
        drum_rack = make_drum_rack((36, 38, 51))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        self.assertEqual(controller.active_selection.notes, (36,))

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.notes, (38,))
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.active_selection.display_code, 3)
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.notes, (51,))
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 16)
        self.assertEqual(controller.pad_colour(15), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_BLUE)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.active_selection.notes, (51,))
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 16)

        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.active_selection.notes, (38,))
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.display_value, 3)

        self.assertEqual(surface.displays, [3, 16, 1, 16, 3])
        self.assertEqual(bridge.events, [])

    def test_encoder_turn_delta_can_move_several_populated_pads(self):
        drum_rack = make_drum_rack((36, 38, 51))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)

        controller, surface, logs, backend = build_controller(song=song)

        controller.handle(EncoderDelta(delta=2))
        self.assertEqual(controller.active_selection.notes, (51,))
        self.assertEqual(controller.display_value, 16)

        controller.handle(EncoderDelta(delta=-2))
        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.display_value, 1)

    def test_encoder_turn_with_no_populated_drum_pads_is_safe_no_op(self):
        drum_rack = make_drum_rack(())
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        self.assertIsNone(controller.active_selection)

        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=-1))

        self.assertIsNone(controller.active_selection)
        self.assertIsNone(controller.display_value)
        self.assertTrue(all(controller.pad_colour(i) == PadColour.OFF for i in range(16)))
        self.assertEqual(bridge.events, [])

    def test_encoder_turn_on_non_drum_tracks_is_safe_no_op(self):
        audio_track = FakeTrack(name="Audio", has_midi_input=False)
        melodic_track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(tracks=[audio_track, melodic_track])
        song.select_track(audio_track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)
        controller.handle(EncoderDelta(delta=1))
        self.assertIsNone(controller.active_selection)
        self.assertIsNone(controller.display_value)

        song.select_track(melodic_track)
        controller.handle(Refresh())
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertIsNone(controller.display_value)
        self.assertEqual(surface.displays, [])
        self.assertEqual(bridge.events, [])


if __name__ == "__main__":
    unittest.main()
