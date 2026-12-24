import unittest

from F1Main import control_map
from F1Main.controller import (
    DISPLAY_TRANSIENT_SECONDS,
    PadMode,
)
from F1Main.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    PadPress,
    PadRelease,
    Refresh,
)
from F1Main.control_map import flip_pad_rows as flip_step_pad
from F1Main.feedback import PAD_COLOUR_MIDI_VALUES, PadColour
from tests.fakes.framework import (
    disable_f1bridge_coremidi,
    disable_f1hid_helper,
    FakeCInstance,
    install_fake_framework,
    reset_fake_framework,
)
from tests.fakes.live import (
    FakeDevice,
    FakeLomBackend,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import FakeClock, build_controller

install_fake_framework()


def _drum_clip_song(populated=(36, 38), notes=()):
    track = FakeTrack(
        name="Drums",
        devices=[make_drum_rack(populated)],
        clip_slots_count=2,
    )
    slot = track.clip_slots[0]
    slot.create_clip(4.0)
    if notes:
        slot.clip.add_new_notes({"notes": list(notes)})
    song = FakeSong(tracks=[track])
    song.select_track(track)
    return song, track, slot


def _melodic_clip_song(root_note=0):
    track = FakeTrack(
        name="Synth",
        devices=[FakeDevice(name="Drift")],
        clip_slots_count=2,
    )
    slot = track.clip_slots[0]
    slot.create_clip(4.0)
    song = FakeSong(tracks=[track], root_note=root_note)
    song.select_track(track)
    return song, track, slot


def _start_playback(song, slot, position=0.0):
    song.start_playing()
    slot.is_playing = True
    slot.clip.playing_position = float(position)


class PlaybackBackendTests(unittest.TestCase):
    def test_backend_exposes_song_and_selected_clip_playback_state(self):
        song, track, slot = _drum_clip_song()
        backend = FakeLomBackend(song)

        self.assertFalse(backend.song_is_playing())
        self.assertEqual(backend.song_current_time(), 0.0)
        self.assertFalse(backend.selected_clip_is_playing())

        song.current_song_time = 1.5
        song.start_playing()
        slot.is_playing = True
        slot.clip.playing_position = 0.75

        self.assertTrue(backend.song_is_playing())
        self.assertEqual(backend.song_current_time(), 1.5)
        self.assertTrue(backend.selected_clip_is_playing())
        self.assertEqual(backend.selected_clip_playing_position(), 0.75)

    def test_selected_clip_playback_falls_back_defensively(self):
        song, track, slot = _drum_clip_song()
        song.start_playing()
        song.current_song_time = 1.25
        slot.is_playing = True
        del slot.clip.playing_position
        del slot.is_playing
        backend = FakeLomBackend(song)

        self.assertTrue(backend.selected_clip_is_playing())
        self.assertEqual(backend.selected_clip_playing_position(), 1.25)

        song.select_track(track, clip_slot_index=1)
        self.assertFalse(backend.selected_clip_is_playing())

    def test_selected_clip_playback_falls_back_to_song_time_when_negative_position(self):
        song, track, slot = _drum_clip_song()
        song.start_playing()
        song.current_song_time = 2.5
        slot.is_playing = True
        slot.clip.playing_position = -1.0
        backend = FakeLomBackend(song)

        self.assertEqual(backend.selected_clip_playing_position(), 2.5)


class PlayheadControllerTests(unittest.TestCase):
    def test_playhead_step_calculation_uses_first_bar_sixteenth_grid_and_wraps(self):
        song, track, slot = _drum_clip_song()
        controller, surface, _, backend = build_controller(song, clock=FakeClock())
        controller.handle(ButtonPress(name="BROWSE"))
        _start_playback(song, slot, 0.0)

        cases = [
            (0.0, 1),
            (0.249, 1),
            (0.25, 2),
            (0.5, 3),
            (3.75, 16),
            (4.0, 1),
            (4.25, 2),
            (7.75, 16),
            (8.1, 1),
        ]
        for position, expected in cases:
            with self.subTest(position=position):
                slot.clip.playing_position = position
                controller.tick()
                self.assertEqual(controller.playhead_step, expected)

    def test_playhead_uses_song_time_when_clip_position_unavailable(self):
        song, track, slot = _drum_clip_song()
        controller, surface, _, backend = build_controller(song, clock=FakeClock())
        controller.handle(ButtonPress(name="BROWSE"))
        song.start_playing()
        slot.is_playing = True
        del slot.clip.playing_position
        song.current_song_time = 0.5

        controller.tick()

        self.assertEqual(controller.playhead_step, 3)
        self.assertEqual(controller.pad_colour(2), PadColour.PLAYHEAD)

    def test_playhead_is_relative_to_clip_loop_and_start_markers(self):
        song, track, slot = _drum_clip_song()
        controller, surface, _, backend = build_controller(song, clock=FakeClock())
        controller.handle(ButtonPress(name="BROWSE"))
        slot.clip.loop_start = 1.0
        slot.clip.loop_end = 5.0
        slot.clip._end_marker = 5.0
        _start_playback(song, slot, 1.0)

        cases = [
            (1.0, 1),
            (1.25, 2),
            (4.75, 16),
            (5.0, 1),
        ]
        for position, expected in cases:
            with self.subTest(position=position):
                slot.clip.playing_position = position
                controller.tick()
                self.assertEqual(controller.playhead_step, expected)

        slot.clip.looping = False
        slot.clip.start_marker = 1.0
        slot.clip._end_marker = 5.0
        slot.clip.loop_start = 0.0
        slot.clip.loop_end = 4.0
        slot.clip.playing_position = 1.25
        controller.tick()
        self.assertEqual(controller.playhead_step, 2)

    def test_playhead_highlights_current_step_and_overrides_step_colours(self):
        song, track, slot = _drum_clip_song(
            populated=(36, 38),
            notes=[
                {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 38, "start_time": 0.5, "duration": 0.25, "velocity": 100},
                {"pitch": 36, "start_time": 0.75, "duration": 0.25, "velocity": 100},
            ],
        )
        controller, surface, _, backend = build_controller(song, clock=FakeClock())
        controller.handle(ButtonPress(name="BROWSE"))
        _start_playback(song, slot, 0.0)

        controller.tick()

        # Playhead overrides an active step (bright green).
        self.assertEqual(controller.pad_colour(0), PadColour.PLAYHEAD)
        self.assertEqual(surface.pad_colours[flip_step_pad(0)], PadColour.PLAYHEAD)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(4), PadColour.OFF)

        # Moving the playhead restores the old pad colour and overrides other-notes.
        slot.clip.playing_position = 0.5
        controller.tick()
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(2), PadColour.PLAYHEAD)
        self.assertEqual(surface.pad_colours[flip_step_pad(0)], PadColour.BRIGHT_GREEN)
        self.assertEqual(surface.pad_colours[flip_step_pad(2)], PadColour.PLAYHEAD)

        # Playhead overrides an empty step too.
        slot.clip.playing_position = 1.0
        controller.tick()
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(4), PadColour.PLAYHEAD)

        # Refresh also re-reads playback position.
        slot.clip.playing_position = 0.75
        controller.handle(Refresh())
        self.assertEqual(controller.pad_colour(3), PadColour.PLAYHEAD)
        self.assertEqual(controller.pad_colour(4), PadColour.OFF)

    def test_no_playhead_when_stopped_or_selected_clip_not_playing(self):
        song, track, slot = _drum_clip_song(
            notes=[
                {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}
            ]
        )
        controller, surface, _, backend = build_controller(song, clock=FakeClock())
        controller.handle(ButtonPress(name="BROWSE"))
        _start_playback(song, slot, 0.25)
        controller.tick()
        self.assertEqual(controller.pad_colour(1), PadColour.PLAYHEAD)

        song.stop_playing()
        controller.tick()
        self.assertIsNone(controller.playhead_step)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)
        self.assertEqual(surface.pad_colours[flip_step_pad(1)], PadColour.OFF)

        song.start_playing()
        slot.is_playing = False
        controller.tick()
        self.assertIsNone(controller.playhead_step)
        self.assertNotIn(
            PadColour.PLAYHEAD,
            [controller.pad_colour(index) for index in range(16)],
        )

        # An empty selected slot has no playhead even while the song plays.
        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())
        self.assertIsNone(controller.playhead_step)
        self.assertNotIn(
            PadColour.PLAYHEAD,
            [controller.pad_colour(index) for index in range(16)],
        )

    def test_held_step_cyan_takes_precedence_over_playhead_highlight(self):
        song, track, slot = _drum_clip_song()
        controller, surface, _, backend = build_controller(song, clock=FakeClock())
        controller.handle(ButtonPress(name="BROWSE"))
        _start_playback(song, slot, 0.25)
        controller.tick()
        self.assertEqual(controller.pad_colour(1), PadColour.PLAYHEAD)

        controller.handle(PadPress(index=1))
        self.assertEqual(controller.pad_colour(1), PadColour.CYAN)
        self.assertEqual(surface.pad_colours[flip_step_pad(1)], PadColour.CYAN)

        controller.handle(PadRelease(index=1))
        self.assertEqual(controller.pad_colour(1), PadColour.PLAYHEAD)
        self.assertEqual(surface.pad_colours[flip_step_pad(1)], PadColour.PLAYHEAD)

    def test_playhead_renders_across_drum_melodic_and_chords_steps(self):
        builders = (
            ("drum", lambda: _drum_clip_song()),
            ("melodic_notes", lambda: _melodic_clip_song()),
            ("melodic_chords", lambda: _melodic_clip_song()),
        )
        for label, builder in builders:
            with self.subTest(mode=label):
                song, track, slot = builder()
                controller, surface, _, backend = build_controller(
                    song, clock=FakeClock()
                )
                if label == "melodic_chords":
                    controller.handle(ButtonPress(name="TYPE"))
                    controller.handle(ButtonRelease(name="TYPE"))
                _start_playback(song, slot, 0.25)

                # Select mode never renders the playhead colour.
                controller.tick()
                self.assertEqual(controller.pad_mode, PadMode.SELECT)
                self.assertNotIn(
                    PadColour.PLAYHEAD,
                    [controller.pad_colour(index) for index in range(16)],
                )

                controller.handle(ButtonPress(name="BROWSE"))
                self.assertEqual(controller.pad_mode, PadMode.STEPS)
                self.assertEqual(controller.pad_colour(1), PadColour.PLAYHEAD)
                self.assertNotIn(
                    PadColour.PLAYHEAD,
                    [
                        controller.pad_colour(index)
                        for index in range(16)
                        if index != 1
                    ],
                )


class DisplayPriorityTests(unittest.TestCase):
    def test_idle_display_does_not_show_running_steps(self):
        song, track, slot = _drum_clip_song(populated=(36, 38, 51))
        clock = FakeClock()
        controller, surface, _, backend = build_controller(song, clock=clock)
        self.assertIsNone(controller.display_value)

        _start_playback(song, slot, 0.0)
        controller.tick()
        self.assertIsNone(controller.display_value)

        slot.clip.playing_position = 0.75
        controller.tick()
        self.assertIsNone(controller.display_value)
        self.assertEqual(surface.displays, [])

    def test_last_transient_stays_on_display_while_playing(self):
        song, track, slot = _drum_clip_song(populated=(36, 38, 51))
        clock = FakeClock()
        controller, surface, _, backend = build_controller(song, clock=clock)

        controller.handle(EncoderDelta(delta=2))  # selects pad 3 -> display 3
        self.assertEqual(controller.display_value, 3)
        clock.advance(DISPLAY_TRANSIENT_SECONDS)
        controller.tick()
        self.assertEqual(controller.display_value, 3)

        _start_playback(song, slot, 0.0)
        controller.tick()
        self.assertEqual(controller.display_value, 3)
        slot.clip.playing_position = 0.75
        controller.tick()
        self.assertEqual(controller.display_value, 3)
    def test_stopped_without_transient_keeps_display_blank(self):
        song, track, slot = _drum_clip_song()
        controller, surface, _, backend = build_controller(song, clock=FakeClock())
        _start_playback(song, slot, 0.75)
        controller.tick()
        self.assertIsNone(controller.display_value)

        song.stop_playing()
        controller.tick()
        self.assertIsNone(controller.display_value)
    def test_idle_display_does_not_use_song_time_when_clip_not_playing(self):
        song, track, slot = _drum_clip_song()
        controller, surface, _, backend = build_controller(song, clock=FakeClock())
        song.start_playing()
        slot.is_playing = False
        song.current_song_time = 1.0

        controller.tick()

        self.assertIsNone(controller.playhead_step)
        self.assertIsNone(controller.display_value)
    def test_transient_shows_until_expiry_and_latest_wins_without_step_display(self):
        song, track, slot = _drum_clip_song(populated=(36, 38, 51))
        clock = FakeClock()
        controller, surface, _, backend = build_controller(song, clock=clock)
        controller.handle(ButtonPress(name="BROWSE"))
        _start_playback(song, slot, 1.0)  # step 5
        controller.tick()
        self.assertIsNone(controller.display_value)

        controller.handle(EncoderDelta(delta=2))  # transient pad 3
        self.assertEqual(controller.display_value, 3)

        clock.advance(0.5)
        slot.clip.playing_position = 1.25  # step 6
        controller.tick()
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.playhead_step, 6)

        controller.handle(EncoderDelta(delta=13))  # latest transient pad 16
        self.assertEqual(controller.display_value, 16)
        clock.advance(DISPLAY_TRANSIENT_SECONDS - 0.01)
        controller.tick()
        self.assertEqual(controller.display_value, 16)

        clock.advance(0.01)
        controller.tick()
        # After the transient expires, Steps mode shows its page context.
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(surface.displays[-1], 1)
    def test_transient_expiry_while_stopped_keeps_last_transient(self):
        song, track, slot = _drum_clip_song(populated=(36, 38, 51))
        clock = FakeClock()
        controller, surface, _, backend = build_controller(song, clock=clock)
        controller.handle(EncoderDelta(delta=2))
        self.assertEqual(controller.display_value, 3)
        displays_before = list(surface.displays)

        clock.advance(DISPLAY_TRANSIENT_SECONDS)
        controller.tick()

        # Context is the active selection code, which matches the last value.
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(surface.displays, displays_before)


class DrumPageDisplayTests(unittest.TestCase):
    def test_page_jump_shows_page_start_note_until_next_action(self):
        song, track, slot = _drum_clip_song(populated=(36, 38, 52, 54))
        clock = FakeClock()
        controller, surface, _, backend = build_controller(song, clock=clock)

        # Pad 3 within page 36-51.
        controller.handle(EncoderDelta(delta=2))
        self.assertEqual(controller.display_value, 3)

        # Page jump forward displays the new page start note (52), not active 54.
        controller.handle(ButtonPress(name="S4"))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 54)
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.display_value, 52)
        controller.handle(ButtonRelease(name="S4"))

        # The page start note stays visible beyond the normal transient expiry
        # until the next action.
        clock.advance(DISPLAY_TRANSIENT_SECONDS + 1.0)
        controller.tick()
        self.assertEqual(controller.display_value, 52)

        # Next within-page encoder move returns to local pad number 4.
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 55)
        self.assertEqual(controller.display_value, 4)


class StalePlayheadClearingTests(unittest.TestCase):
    def test_stale_playhead_clears_on_track_clip_and_mode_changes(self):
        song, track, slot = _drum_clip_song(
            notes=[
                {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}
            ]
        )
        other_track = FakeTrack(
            name="Synth", devices=[FakeDevice(name="Drift")], clip_slots_count=2
        )
        song.tracks.append(other_track)
        controller, surface, _, backend = build_controller(song, clock=FakeClock())
        controller.handle(ButtonPress(name="BROWSE"))
        _start_playback(song, slot, 0.25)
        controller.tick()
        self.assertEqual(controller.pad_colour(1), PadColour.PLAYHEAD)

        # Selected track changes to a melodic track with an empty slot.
        song.select_track(other_track, clip_slot_index=0)
        controller.handle(Refresh())
        self.assertIsNone(controller.playhead_step)
        self.assertNotIn(
            PadColour.PLAYHEAD,
            [controller.pad_colour(index) for index in range(16)],
        )

        # Returning to the playing clip restores the highlight at the current step.
        song.select_track(track, clip_slot_index=0)
        controller.handle(Refresh())
        self.assertEqual(controller.playhead_step, 2)
        self.assertEqual(controller.pad_colour(1), PadColour.PLAYHEAD)

        # Selected clip slot changes to a stopped slot.
        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())
        self.assertIsNone(controller.playhead_step)
        self.assertNotIn(
            PadColour.PLAYHEAD,
            [controller.pad_colour(index) for index in range(16)],
        )

        # Mode change to Select hides the playhead; back to Steps restores it.
        song.select_track(track, clip_slot_index=0)
        controller.handle(Refresh())
        self.assertEqual(controller.pad_colour(1), PadColour.PLAYHEAD)

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.SELECT)
        self.assertNotIn(
            PadColour.PLAYHEAD,
            [controller.pad_colour(index) for index in range(16)],
        )
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_colour(1), PadColour.PLAYHEAD)


class PlaybackShellTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        import F1Bridge
        import F1Main
        disable_f1bridge_coremidi(self)
        disable_f1hid_helper(self)

        self.create_main = F1Main.create_instance
        self.create_bridge = F1Bridge.create_instance
        self.track = FakeTrack(
            name="Drums",
            devices=[make_drum_rack((36, 38))],
            clip_slots_count=2,
        )
        self.slot = self.track.clip_slots[0]
        self.slot.create_clip(4.0)
        self.melodic_track = FakeTrack(
            name="Synth", devices=[FakeDevice(name="Drift")]
        )
        self.song = FakeSong(tracks=[self.track, self.melodic_track])
        self.song.select_track(self.track)
        self.main_c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)

    def _create_with_bridge(self):
        self.create_bridge(self.bridge_c_instance)
        return self.create_main(self.main_c_instance)

    @staticmethod
    def _find_control(surface, cc):
        for control in surface.controls:
            if control.message_identifier() == cc:
                return control
        raise AssertionError("No registered control for CC %d" % cc)

    def _enter_steps(self, main):
        browse = self._find_control(main, control_map.BROWSE_CC)
        browse.receive_value(127)
        browse.receive_value(0)

    def _pad_colour_messages(self):
        status = 0xB0 | control_map.MIDI_CHANNEL
        return [
            message
            for message in self.main_c_instance.sent_midi
            if message[0] == status and message[1] in control_map.PAD_CCS
        ]

    def test_shell_poll_updates_playhead_then_clears_on_stop_without_step_display(self):
        main = self._create_with_bridge()
        self._enter_steps(main)
        self.song.start_playing()
        self.slot.is_playing = True
        self.slot.clip.playing_position = 0.0
        self.main_c_instance.sent_midi.clear()
        self.assertTrue(main._tasks.tasks)

        main._tasks.run_all()

        playhead_step_1 = (
            0xBC,
            control_map.PAD_CCS[flip_step_pad(0)],
            PAD_COLOUR_MIDI_VALUES[PadColour.PLAYHEAD],
        )
        self.assertIn(playhead_step_1, self.main_c_instance.sent_midi)
        self.assertNotIn(
            control_map.DISPLAY_CC,
            [message[1] for message in self.main_c_instance.sent_midi],
        )

        self.main_c_instance.sent_midi.clear()
        self.slot.clip.playing_position = 0.25
        main._tasks.run_all()

        self.assertIn(
            (
                0xBC,
                control_map.PAD_CCS[flip_step_pad(0)],
                PAD_COLOUR_MIDI_VALUES[PadColour.OFF],
            ),
            self.main_c_instance.sent_midi,
        )
        self.assertIn(
            (
                0xBC,
                control_map.PAD_CCS[flip_step_pad(1)],
                PAD_COLOUR_MIDI_VALUES[PadColour.PLAYHEAD],
            ),
            self.main_c_instance.sent_midi,
        )
        self.assertNotIn(
            control_map.DISPLAY_CC,
            [message[1] for message in self.main_c_instance.sent_midi],
        )

        self.main_c_instance.sent_midi.clear()
        self.song.stop_playing()
        main._tasks.run_all()

        self.assertIn(
            (
                0xBC,
                control_map.PAD_CCS[flip_step_pad(1)],
                PAD_COLOUR_MIDI_VALUES[PadColour.OFF],
            ),
            self.main_c_instance.sent_midi,
        )
        self.assertNotIn(
            PAD_COLOUR_MIDI_VALUES[PadColour.PLAYHEAD],
            [message[2] for message in self._pad_colour_messages()],
        )

    def test_song_time_listener_updates_playhead_without_poll_tick(self):
        main = self._create_with_bridge()
        self._enter_steps(main)
        self.song.start_playing()
        self.slot.is_playing = True
        self.slot.clip.playing_position = 0.25
        self.main_c_instance.sent_midi.clear()

        self.song.current_song_time = 0.25

        self.assertIn(
            (
                0xBC,
                control_map.PAD_CCS[flip_step_pad(1)],
                PAD_COLOUR_MIDI_VALUES[PadColour.PLAYHEAD],
            ),
            self.main_c_instance.sent_midi,
        )

    def test_disconnect_stops_poll_task(self):
        main = self._create_with_bridge()
        self._enter_steps(main)
        self.song.start_playing()
        self.slot.is_playing = True
        self.slot.clip.playing_position = 0.0
        main._tasks.run_all()
        poll_task = main._tasks.tasks[0]
        self.assertFalse(poll_task.is_killed)

        self.main_c_instance.sent_midi.clear()
        main.disconnect()
        self.assertTrue(poll_task.is_killed)

        self.slot.clip.playing_position = 0.25
        self.song.current_song_time = 0.25
        main._tasks.run_all()
        self.assertEqual(self.main_c_instance.sent_midi, [])

    def test_shell_observes_highlighted_clip_slot_changes(self):
        main = self._create_with_bridge()
        self._enter_steps(main)
        self.song.start_playing()
        self.slot.is_playing = True
        self.slot.clip.playing_position = 0.0
        main._tasks.run_all()
        self.main_c_instance.sent_midi.clear()

        self.song.select_track(self.track, clip_slot_index=1)

        pad_messages = self._pad_colour_messages()
        self.assertTrue(pad_messages)
        self.assertNotIn(
            PAD_COLOUR_MIDI_VALUES[PadColour.PLAYHEAD],
            [message[2] for message in pad_messages],
        )

    def test_shell_refresh_on_track_and_clip_change_clears_stale_playhead(self):
        main = self._create_with_bridge()
        self._enter_steps(main)
        self.song.start_playing()
        self.slot.is_playing = True
        self.slot.clip.playing_position = 0.0
        main._tasks.run_all()
        self.main_c_instance.sent_midi.clear()

        self.song.select_track(self.track, clip_slot_index=1)
        main._on_selected_scene_changed()
        pad_messages = self._pad_colour_messages()
        self.assertTrue(pad_messages)
        self.assertNotIn(
            PAD_COLOUR_MIDI_VALUES[PadColour.PLAYHEAD],
            [message[2] for message in pad_messages],
        )

        self.main_c_instance.sent_midi.clear()
        self.song.select_track(self.track, clip_slot_index=0)
        main._on_selected_scene_changed()
        self.assertIn(
            (
                0xBC,
                control_map.PAD_CCS[flip_step_pad(0)],
                PAD_COLOUR_MIDI_VALUES[PadColour.PLAYHEAD],
            ),
            self._pad_colour_messages(),
        )

        self.main_c_instance.sent_midi.clear()
        self.song.select_track(self.melodic_track)
        main._on_selected_track_changed()
        pad_messages = self._pad_colour_messages()
        self.assertTrue(pad_messages)
        self.assertNotIn(
            PAD_COLOUR_MIDI_VALUES[PadColour.PLAYHEAD],
            [message[2] for message in pad_messages],
        )


if __name__ == "__main__":
    unittest.main()
