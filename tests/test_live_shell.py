import unittest

from F1Main import control_map
from F1Main.controller import EMPTY_DRUM_PAD_MESSAGE, MISSING_BRIDGE_MESSAGE
from F1Main.backend import TrackMode
from F1Main.feedback import PAD_COLOUR_MIDI_VALUES, PadColour
from tests.fakes.framework import (
    FakeCInstance,
    install_fake_framework,
    reset_fake_framework,
)
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)

install_fake_framework()


def find_control(surface, cc):
    for control in surface.controls:
        if control.message_identifier() == cc:
            return control
    raise AssertionError("No registered control for CC %d" % cc)


class F1MainShellTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        import F1Bridge
        import F1Main
        from F1Bridge import bridge as bridge_module

        self.bridge_module = bridge_module
        self._original_coremidi = bridge_module.HelperMidiOutput
        # Shell tests use the legacy Control Surface output seam (fake c_instance).
        bridge_module.HelperMidiOutput = None
        self.addCleanup(
            setattr,
            bridge_module,
            "HelperMidiOutput",
            self._original_coremidi,
        )

        self.create_main = F1Main.create_instance
        self.create_bridge = F1Bridge.create_instance

        self.drum_track = FakeTrack(
            name="Drums",
            devices=[make_drum_rack((36, 37, 38, 39))],
            clip_slots_count=2,
        )
        self.melodic_track = FakeTrack(
            name="Synth", devices=[FakeDevice(name="Drift")]
        )
        self.song = FakeSong(
            tracks=[self.drum_track, self.melodic_track], root_note=0
        )
        self.song.select_track(self.drum_track)
        self.main_c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)

    def _create_with_bridge(self):
        bridge = self.create_bridge(self.bridge_c_instance)
        main = self.create_main(self.main_c_instance)
        return main, bridge

    def test_create_instance_returns_control_surface(self):
        main = self.create_main(self.main_c_instance)
        self.assertIsNotNone(main)
        self.assertIsNotNone(main.controls)

    def test_registers_every_control_on_channel_12(self):
        main, bridge = self._create_with_bridge()

        identifiers = [control.message_identifier() for control in main.controls]
        channels = [control.message_channel() for control in main.controls]
        self.assertEqual(set(identifiers), set(control_map.REGISTERED_CCS))
        self.assertEqual(len(identifiers), len(control_map.REGISTERED_CCS))
        self.assertEqual(set(channels), {12})

    def test_pad_press_and_release_send_notes_through_discovered_bridge(self):
        main, bridge = self._create_with_bridge()

        self.assertTrue(
            any(
                getattr(surface, "is_f1_note_bridge", False)
                for surface in main._control_surfaces()
            )
        )

        pad_1 = find_control(main, control_map.PAD_CCS[0])
        pad_1.receive_value(127)
        self.assertEqual(self.bridge_c_instance.sent_midi, [(0x90, 36, 100)])

        pad_1.receive_value(0)
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 36, 100), (0x80, 36, 0)],
        )

        # Hardware feedback for the selected pad and display is routed to main's F1 port.
        self.assertIn((0xBC, 43, 1), self.main_c_instance.sent_midi)
        pad_cc_messages = [
            message for message in self.main_c_instance.sent_midi if message[1] == control_map.PAD_CCS[0]
        ]
        self.assertTrue(any(message[2] > 0 for message in pad_cc_messages))

    def test_shell_loads_with_device_whose_has_drum_pads_raises(self):
        class DriftLikeDevice:
            can_have_drum_pads = False
            name = "Drift"

            @property
            def has_drum_pads(self):
                raise RuntimeError("Only drum racks can have pads!")

            @property
            def chains(self):
                return ()

        track = FakeTrack(name="Drift", devices=[DriftLikeDevice()])
        self.song = FakeSong(tracks=[track])
        self.song.select_track(track)
        self.main_c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)
        main, bridge = self._create_with_bridge()

        self.assertEqual(main._controller.track_mode, TrackMode.MELODIC)
        self.assertIn("F1Main loaded controls=76", self.main_c_instance.logs)

    def test_selected_track_context_wins_at_startup_over_stale_slot(self):
        self.song.select_track(self.drum_track)
        self.song.view.selected_track = self.melodic_track
        main, bridge = self._create_with_bridge()

        self.assertEqual(main._controller.track_mode, TrackMode.MELODIC)
        pad_1 = find_control(main, control_map.PAD_CCS[4])
        pad_1.receive_value(127)
        pad_1.receive_value(0)
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 60, 100), (0x80, 60, 0)],
        )

    def test_double_clicked_clip_on_other_track_switches_f1_context(self):
        main, bridge = self._create_with_bridge()
        slot = self.melodic_track.clip_slots[0]
        slot.create_clip(4.0)
        # Live leaves Song.view.selected_track on the drum track when a clip
        # is created by double-clicking a slot on another track.
        self.song.view.highlighted_clip_slot = slot

        self.assertIs(self.song.view.selected_track, self.drum_track)
        self.assertEqual(main._controller.track_mode, TrackMode.MELODIC)

        pad_1 = find_control(main, control_map.PAD_CCS[4])
        pad_1.receive_value(127)
        pad_1.receive_value(0)
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 60, 100), (0x80, 60, 0)],
        )
        self.assertNotIn(EMPTY_DRUM_PAD_MESSAGE, self.main_c_instance.messages)

        # Clicking the drum track header still selects the drum track even
        # while the previous clip slot remains highlighted.
        self.bridge_c_instance.sent_midi.clear()
        main._on_selected_track_changed()
        self.assertEqual(main._controller.track_mode, TrackMode.DRUM)
        drum_pad_1 = find_control(main, control_map.PAD_CCS[0])
        drum_pad_1.receive_value(127)
        self.assertEqual(self.bridge_c_instance.sent_midi, [(0x90, 36, 100)])
        drum_pad_1.receive_value(0)

    def test_melodic_track_pad_press_sends_scale_root(self):
        self.song.select_track(self.melodic_track)
        main, bridge = self._create_with_bridge()

        pad_1 = find_control(main, control_map.PAD_CCS[4])
        pad_1.receive_value(127)
        pad_1.receive_value(0)

        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 60, 100), (0x80, 60, 0)],
        )

    def test_selected_track_change_refreshes_pad_notes(self):
        main, bridge = self._create_with_bridge()

        self.song.select_track(self.melodic_track)
        main._on_selected_track_changed()

        pad_1 = find_control(main, control_map.PAD_CCS[4])
        pad_1.receive_value(127)
        self.assertEqual(self.bridge_c_instance.sent_midi, [(0x90, 60, 100)])

    def test_control_callback_exception_is_logged_and_does_not_escape(self):
        main, _bridge = self._create_with_bridge()

        def fail_handle(event):
            raise RuntimeError("controller boom")

        original = main._controller.handle
        main._controller.handle = fail_handle
        try:
            pad_1 = find_control(main, control_map.PAD_CCS[0])
            pad_1.receive_value(127)  # must not raise into Live
        finally:
            main._controller.handle = original

        self.assertTrue(
            any(
                "F1Main: control callback failed" in line
                for line in self.main_c_instance.logs
            )
        )
        # Recovery: normal input handling still works after the failure.
        pad_1.receive_value(0)
        pad_1.receive_value(127)
        pad_1.receive_value(0)

    def test_poll_callback_exception_is_logged_and_does_not_escape(self):
        main, _bridge = self._create_with_bridge()

        def fail_tick():
            raise RuntimeError("poll boom")

        original = main._controller.tick
        main._controller.tick = fail_tick
        try:
            main._poll_playback()  # must not raise
        finally:
            main._controller.tick = original

        self.assertTrue(
            any(
                "F1Main: poll callback failed" in line
                for line in self.main_c_instance.logs
            )
        )

    def test_missing_bridge_is_safe_and_logged(self):
        main = self.create_main(self.main_c_instance)

        self.assertIn(MISSING_BRIDGE_MESSAGE, self.main_c_instance.logs)
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.main_c_instance.messages)

        pad_1 = find_control(main, control_map.PAD_CCS[0])
        pad_1.receive_value(127)
        pad_1.receive_value(0)

        self.assertEqual(self.bridge_c_instance.sent_midi, [])
        # Main still sends its own hardware feedback.
        self.assertIn((0xBC, 43, 1), self.main_c_instance.sent_midi)

    def test_late_loaded_bridge_is_discovered_on_next_pad_event(self):
        main = self.create_main(self.main_c_instance)
        self.create_bridge(self.bridge_c_instance)

        pad_1 = find_control(main, control_map.PAD_CCS[0])
        pad_1.receive_value(127)
        pad_1.receive_value(0)

        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 36, 100), (0x80, 36, 0)],
        )

    def test_disconnect_releases_held_pad_notes(self):
        main, bridge = self._create_with_bridge()

        pad_1 = find_control(main, control_map.PAD_CCS[0])
        pad_1.receive_value(127)
        self.assertEqual(self.bridge_c_instance.sent_midi, [(0x90, 36, 100)])

        main.disconnect()

        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 36, 100), (0x80, 36, 0)],
        )

    def test_selected_track_change_enters_drum_mode_and_encoder_cycles_pad(self):
        self.song.select_track(self.melodic_track)
        main, bridge = self._create_with_bridge()

        self.song.select_track(self.drum_track)
        main._on_selected_track_changed()

        pad_3 = find_control(main, control_map.PAD_CCS[2])
        pad_3.receive_value(127)
        self.assertEqual(self.bridge_c_instance.sent_midi, [(0x90, 38, 100)])
        self.assertIn((0xBC, 43, 3), self.main_c_instance.sent_midi)

        pad_3.receive_value(0)
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 38, 100), (0x80, 38, 0)],
        )

        encoder_turn = find_control(main, control_map.ENCODER_TURN_CC)
        encoder_turn.receive_value(1)
        self.assertEqual(self.bridge_c_instance.sent_midi, [(0x90, 38, 100), (0x80, 38, 0)])
        display_messages = [
            value
            for status, cc, value in self.main_c_instance.sent_midi
            if status == (0xB0 | control_map.MIDI_CHANNEL)
            and cc == control_map.DISPLAY_CC
        ]
        self.assertEqual(display_messages, [3, 4])

        self.song.select_track(FakeTrack(name="Audio", has_midi_input=False))
        main._on_selected_track_changed()
        self.bridge_c_instance.sent_midi.clear()
        pad_1 = find_control(main, control_map.PAD_CCS[0])
        pad_1.receive_value(127)
        pad_1.receive_value(0)
        encoder_turn.receive_value(1)
        self.assertEqual(self.bridge_c_instance.sent_midi, [])

    def test_melodic_scale_change_refreshes_picker_through_clip_poll(self):
        clip = FakeClip(4.0, song=self.song, scale_name="Major")
        self.melodic_track.clip_slots[0]._clip = clip
        self.song.select_track(self.melodic_track)
        main, bridge = self._create_with_bridge()
        pad_1 = find_control(main, control_map.PAD_CCS[4])

        clip.root_note = 2  # D major
        main._poll_playback()
        pad_1.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi, [(0x90, 62, 100)]
        )
        pad_1.receive_value(0)
        self.bridge_c_instance.sent_midi.clear()

        clip.scale_intervals = [0, 2, 4, 7, 9]  # D pentatonic
        main._poll_playback()
        # D major pentatonic starts A2; D3 repeats on pad index 4? Verify by
        # pressing pad 5 (index 4) -> D4? Use controller note lookup.
        note_index = next(
            i for i in range(16)
            if main._controller._melodic_note_at(i) == 74
        )
        pad_6 = find_control(main, control_map.PAD_CCS[note_index])
        pad_6.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi, [(0x90, 74, 100)]
        )
        pad_6.receive_value(0)

    def test_melodic_scale_name_change_refreshes_picker_through_clip_poll(self):
        self.song.scale_catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Dorian", [0, 2, 3, 5, 7, 9, 10]),
        ]
        clip = FakeClip(4.0, song=self.song, scale_name="Major")
        self.melodic_track.clip_slots[0]._clip = clip
        self.song.select_track(self.melodic_track)
        main, bridge = self._create_with_bridge()

        clip.scale_name = "Dorian"
        main._poll_playback()

        pad_3 = find_control(main, control_map.PAD_CCS[6])
        pad_3.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi, [(0x90, 63, 100)]
        )
        pad_3.receive_value(0)

    def test_melodic_scale_and_root_changes_refresh_through_poll(self):
        clip = FakeClip(4.0, song=self.song, scale_name="Major")
        self.melodic_track.clip_slots[0]._clip = clip
        self.song.select_track(self.melodic_track)
        for name in (
            "add_root_note_listener",
            "add_scale_name_listener",
            "add_scale_intervals_listener",
        ):
            setattr(self.song, name, None)
        main, bridge = self._create_with_bridge()
        pad_1 = find_control(main, control_map.PAD_CCS[4])

        clip.root_note = 2
        main._poll_playback()
        pad_1.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi, [(0x90, 62, 100)]
        )
        pad_1.receive_value(0)
        self.bridge_c_instance.sent_midi.clear()

        clip.scale_intervals = [0, 2, 4, 7, 9]
        main._poll_playback()
        note_index = next(
            i for i in range(16)
            if main._controller._melodic_note_at(i) == 74
        )
        pad_6 = find_control(main, control_map.PAD_CCS[note_index])
        pad_6.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi, [(0x90, 74, 100)]
        )
        pad_6.receive_value(0)

    def test_melodic_encoder_turn_scrolls_note_by_note_and_shows_degree(self):
        self.song.select_track(self.melodic_track)
        main, bridge = self._create_with_bridge()
        encoder_turn = find_control(main, control_map.ENCODER_TURN_CC)

        encoder_turn.receive_value(1)

        display_messages = [
            value
            for status, cc, value in self.main_c_instance.sent_midi
            if status == (0xB0 | control_map.MIDI_CHANNEL)
            and cc == control_map.DISPLAY_CC
        ]
        self.assertIn(2, display_messages)

        # Seven ticks move the active selection to degree 1 of the next octave (72).
        for _ in range(6):
            encoder_turn.receive_value(1)
        self.assertIn(1, display_messages + [
            value
            for status, cc, value in self.main_c_instance.sent_midi
            if status == (0xB0 | control_map.MIDI_CHANNEL)
            and cc == control_map.DISPLAY_CC
        ])
        note_index = next(
            i for i in range(16)
            if main._controller._melodic_note_at(i) == 72
        )
        pad_8 = find_control(main, control_map.PAD_CCS[note_index])
        pad_8.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi, [(0x90, 72, 100)]
        )
    def test_other_control_ccs_are_forwarded_without_errors(self):
        main, bridge = self._create_with_bridge()

        find_control(main, control_map.KNOB_CCS[0]).receive_value(64)
        find_control(main, control_map.FADER_CCS[0]).receive_value(127)
        find_control(main, control_map.ENCODER_TURN_CC).receive_value(1)

        self.assertEqual(self.bridge_c_instance.sent_midi, [])

    def test_browse_toggles_steps_mode_led_and_edits_clip_through_bridge(self):
        main, bridge = self._create_with_bridge()

        browse = find_control(main, control_map.BROWSE_CC)
        browse.receive_value(127)
        browse.receive_value(0)
        self.assertIn((0xBC, control_map.BROWSE_CC, 127), self.main_c_instance.sent_midi)

        step_1_cc = control_map.PAD_CCS[control_map.flip_pad_rows(0)]
        find_control(main, step_1_cc).receive_value(127)
        find_control(main, step_1_cc).receive_value(0)

        slot = self.drum_track.clip_slots[0]
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(36, 0.0)],
        )
        # Steps mode step presses are silent: no bridge notes are emitted.
        self.assertEqual(self.bridge_c_instance.sent_midi, [])
        self.assertEqual(len(bridge._tasks.tasks), 0)
        self.assertIn(
            (0xBC, step_1_cc, PAD_COLOUR_MIDI_VALUES[PadColour.BRIGHT_GREEN]),
            self.main_c_instance.sent_midi,
        )

        self.main_c_instance.sent_midi.clear()
        browse.receive_value(127)
        self.assertIn(
            (0xBC, control_map.BROWSE_CC, 0), self.main_c_instance.sent_midi
        )

    def test_size_cc_arms_parameter_and_encoder_edits_held_step(self):
        slot = self.drum_track.clip_slots[0]
        slot.create_clip(4.0)
        main, bridge = self._create_with_bridge()

        find_control(main, control_map.BROWSE_CC).receive_value(127)
        pad_1 = find_control(
            main, control_map.PAD_CCS[control_map.flip_pad_rows(0)]
        )
        pad_1.receive_value(127)
        find_control(main, control_map.SIZE_CC).receive_value(127)
        find_control(main, control_map.ENCODER_TURN_CC).receive_value(2)
        pad_1.receive_value(0)

        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in slot.clip.notes
            ],
            [(36, 0.0, 0.75, 100)],
        )
        display_messages = [
            value
            for status, cc, value in self.main_c_instance.sent_midi
            if status == (0xB0 | control_map.MIDI_CHANNEL)
            and cc == control_map.DISPLAY_CC
        ]
        self.assertEqual(display_messages[-2:], [2, 3])

    def test_selected_scene_change_refreshes_steps_grid(self):
        slot_a = self.drum_track.clip_slots[0]
        slot_a.create_clip(4.0)
        slot_a.clip.add_new_notes(
            {"notes": [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}]}
        )
        slot_b = self.drum_track.clip_slots[1]
        slot_b.create_clip(4.0)
        slot_b.clip.add_new_notes(
            {"notes": [{"pitch": 36, "start_time": 0.25, "duration": 0.25, "velocity": 100}]}
        )
        main, bridge = self._create_with_bridge()
        find_control(main, control_map.BROWSE_CC).receive_value(127)

        self.main_c_instance.sent_midi.clear()
        self.song.select_track(self.drum_track, clip_slot_index=1)
        main._on_selected_scene_changed()

        pad_messages = {
            cc: value
            for status, cc, value in self.main_c_instance.sent_midi
            if status == (0xB0 | control_map.MIDI_CHANNEL)
            and cc in control_map.PAD_CCS
        }
        step_1_cc = control_map.PAD_CCS[control_map.flip_pad_rows(0)]
        step_2_cc = control_map.PAD_CCS[control_map.flip_pad_rows(1)]
        self.assertEqual(
            pad_messages[step_1_cc], PAD_COLOUR_MIDI_VALUES[PadColour.OFF]
        )
        self.assertEqual(
            pad_messages[step_2_cc],
            PAD_COLOUR_MIDI_VALUES[PadColour.BRIGHT_GREEN],
        )
    def test_type_toggles_chords_and_auditions_triad_through_bridge(self):
        self.song.select_track(self.melodic_track)
        main, bridge = self._create_with_bridge()

        type_button = find_control(main, control_map.TYPE_CC)
        type_button.receive_value(127)
        type_button.receive_value(0)
        self.assertIn(
            (0xBC, control_map.TYPE_CC, 127), self.main_c_instance.sent_midi
        )

        pad_1 = find_control(main, control_map.PAD_CCS[4])
        pad_1.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 60, 100), (0x90, 64, 100), (0x90, 67, 100)],
        )
        pad_1.receive_value(0)
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [
                (0x90, 60, 100),
                (0x90, 64, 100),
                (0x90, 67, 100),
                (0x80, 60, 0),
                (0x80, 64, 0),
                (0x80, 67, 0),
            ],
        )
        self.assertIn(
            (0xBC, control_map.DISPLAY_CC, 1), self.main_c_instance.sent_midi
        )

    def test_type_press_waits_for_release_before_toggling_picker(self):
        self.song.select_track(self.melodic_track)
        main, bridge = self._create_with_bridge()
        type_button = find_control(main, control_map.TYPE_CC)
        pad_1 = find_control(main, control_map.PAD_CCS[4])

        type_button.receive_value(127)
        pad_1.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi, [(0x90, 60, 100)]
        )
        pad_1.receive_value(0)
        self.bridge_c_instance.sent_midi.clear()

        type_button.receive_value(0)
        pad_1.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 60, 100), (0x90, 64, 100), (0x90, 67, 100)],
        )

    def test_encoder_push_cc_auditions_chord_through_bridge_in_both_modes(self):
        self.song.select_track(self.melodic_track)
        main, bridge = self._create_with_bridge()
        find_control(main, control_map.TYPE_CC).receive_value(127)
        find_control(main, control_map.TYPE_CC).receive_value(0)
        encoder_push = find_control(main, control_map.ENCODER_PUSH_CC)

        encoder_push.receive_value(127)

        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 60, 100), (0x90, 64, 100), (0x90, 67, 100)],
        )
        self.assertEqual(len(bridge._tasks.tasks), 3)
        bridge._tasks.run_all()
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [
                (0x90, 60, 100),
                (0x90, 64, 100),
                (0x90, 67, 100),
                (0x80, 60, 0),
                (0x80, 64, 0),
                (0x80, 67, 0),
            ],
        )

        self.bridge_c_instance.sent_midi.clear()
        bridge._tasks.tasks.clear()
        find_control(main, control_map.BROWSE_CC).receive_value(127)
        encoder_push.receive_value(127)
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [(0x90, 60, 100), (0x90, 64, 100), (0x90, 67, 100)],
        )
        bridge._tasks.run_all()
        self.assertEqual(
            self.bridge_c_instance.sent_midi,
            [
                (0x90, 60, 100),
                (0x90, 64, 100),
                (0x90, 67, 100),
                (0x80, 60, 0),
                (0x80, 64, 0),
                (0x80, 67, 0),
            ],
        )


if __name__ == "__main__":
    unittest.main()
