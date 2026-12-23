import unittest

from F1Main.backend import TrackMode
from F1Main.control_map import flip_pad_rows
from F1Main.display import DISPLAY_TRANSIENT_SECONDS
from F1Main.controller import (
    AUDIO_CLIP_MESSAGE,
    CLIP_CREATE_FAILED_MESSAGE,
    EMPTY_DRUM_PAD_MESSAGE,
    INPUT_STALE_TIMEOUT_SECONDS,
    MISSING_BRIDGE_MESSAGE,
    NO_TARGET_CLIP_MESSAGE,
    NON_MIDI_CLIP_MESSAGE,
    OCTAVE_UNAVAILABLE_MESSAGE,
    PANIC_MESSAGE,
    STALE_INPUT_MESSAGE,
    STEP_AUDITION_DURATION,
    STEP_EDIT_FAILED_MESSAGE,
    MelodicPickerMode,
    PadMode,
)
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
from F1Main.feedback import LedState, PadColour
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import FakeClock, build_controller, drum_song, melodic_song


def _press_each_pad(controller, bridge, surface):
    notes = []
    degrees = []
    for index in range(16):
        bridge.events.clear()
        controller.handle(PadPress(index=index))
        notes.append(bridge.events[0][1])
        degrees.append(controller.display_value)
        controller.handle(PadRelease(index=index))
    return notes, degrees


class BridgeAvailabilityTests(unittest.TestCase):
    def test_unavailable_bridge_is_treated_as_missing_and_silent(self):
        song, track = melodic_song()

        class DisconnectedBridge(FakeNoteBridge):
            is_available = False

        bridge = DisconnectedBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertFalse(controller.bridge_available)
        self.assertEqual(bridge.events, [])

class InputWatchdogAndPanicTests(unittest.TestCase):
    def test_stale_held_pad_is_released_by_watchdog(self):
        song, track = melodic_song()
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        controller.handle(PadPress(index=0))
        self.assertEqual(bridge.events[0][0], "on")

        clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 0.1)
        controller.tick()

        self.assertEqual(bridge.events[-1][0], "off")
        self.assertIn(STALE_INPUT_MESSAGE, logs)
        self.assertIn(STALE_INPUT_MESSAGE, surface.status_messages)
        # A later release is harmless.
        controller.handle(PadRelease(index=0))

    def test_type_plus_encoder_push_releases_inputs_without_type_action(self):
        song, track = melodic_song()
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(PadPress(index=0))
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonPress(name="ENCODER_PUSH"))

        self.assertEqual(bridge.events[-1][0], "off")
        self.assertIn(PANIC_MESSAGE, logs)
        self.assertIn(PANIC_MESSAGE, surface.status_messages)
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)

    def test_missing_bridge_error_code_latches_on_display_after_attempt(self):
        song, track = melodic_song()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=None, clock=clock
        )
        self.assertIsNone(controller.display_value)  # load error log only
        controller.handle(PadPress(index=0))
        self.assertEqual(controller.display_value, 1)  # transient selection
        clock.advance(DISPLAY_TRANSIENT_SECONDS)
        controller.tick()
        self.assertEqual(controller.display_value, 90)

    def test_watchdog_does_not_fire_for_idle_controller(self):
        song, track = melodic_song()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        clock.advance(INPUT_STALE_TIMEOUT_SECONDS * 2)
        controller.tick()
        self.assertNotIn(STALE_INPUT_MESSAGE, logs)

class StepsModeTests(unittest.TestCase):
    def test_empty_slot_first_on_step_creates_one_bar_clip_without_audition(self):
        song, track = drum_song()
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        slot = track.clip_slots[0]
        self.assertFalse(slot.has_clip)
        self.assertTrue(
            all(controller.pad_colour(i) == PadColour.OFF for i in range(16))
        )

        controller.handle(PadPress(index=0))

        # New steps are drafted in memory until release.
        self.assertFalse(slot.has_clip)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in controller.held_step_notes
            ],
            [(36, 0.0, 0.25, 100)],
        )
        # Steps-mode pad presses are silent: no audition notes are sent.
        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)
        self.assertEqual(surface.pad_colours[flip_pad_rows(0)], PadColour.CYAN)

        # Releasing commits the new step without a Note Off.
        controller.handle(PadRelease(index=0))
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in slot.clip.notes
            ],
            [(36, 0.0, 0.25, 100)],
        )
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(surface.pad_colours[flip_pad_rows(0)], PadColour.BRIGHT_GREEN)
        self.assertEqual(bridge.events, [])

        # Pressing the ON step removes it silently and keeps the clip.
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)
    def test_releasing_select_pad_after_switching_to_steps_sends_note_off(self):
        song, track = drum_song()
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )

        controller.handle(PadPress(index=0))
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        self.assertEqual(bridge.events, [("on", 36, 100, 0)])

        controller.handle(PadRelease(index=0))

        self.assertEqual(
            bridge.events, [("on", 36, 100, 0), ("off", 36, 0)]
        )

    def test_steps_map_pads_to_sixteenth_positions(self):
        song, track = drum_song()
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=15))
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in controller.held_step_notes
            ],
            [(36, 3.75, 0.25, 100)],
        )
        controller.handle(PadRelease(index=15))
        clip = track.clip_slots[0].clip
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in clip.notes
            ],
            [(36, 3.75, 0.25, 100)],
        )
        self.assertEqual(controller.pad_colour(15), PadColour.BRIGHT_GREEN)

        controller.handle(PadPress(index=4))
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in controller.held_step_notes
            ],
            [(36, 1.0, 0.25, 100)],
        )
        controller.handle(PadRelease(index=4))
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in clip.notes
            ],
            [(36, 1.0, 0.25, 100), (36, 3.75, 0.25, 100)],
        )
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
        self.assertEqual(bridge.events, [])

    def test_steps_mode_step_matching_uses_pitch_and_start_time_epsilon(self):
        song, track = drum_song(populated=(36, 38))
        slot = track.clip_slots[0]
        slot.create_clip(8.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 36, "start_time": 0.5004, "duration": 0.25, "velocity": 100},
                    {"pitch": 38, "start_time": 0.5, "duration": 0.25, "velocity": 100},
                    {"pitch": 36, "start_time": 0.75, "duration": 0.25, "velocity": 100},
                    {"pitch": 40, "start_time": 4.5, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="BROWSE"))

        # Step 3 (pad index 2) starts at beat 0.5.
        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)

        controller.handle(PadPress(index=2))
        controller.handle(PadRelease(index=2))

        remaining = [(n.pitch, n.start_time) for n in slot.clip.notes]
        self.assertEqual(
            remaining,
            [(38, 0.5), (36, 0.75), (40, 4.5)],
        )
        self.assertEqual(slot.clip.length, 8.0)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)
        self.assertEqual(bridge.events, [])

    def test_steps_mode_colours_distinguish_active_other_and_empty_steps(self):
        song, track = drum_song(populated=(36, 38))
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 38, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                    {"pitch": 36, "start_time": 0.5, "duration": 0.25, "velocity": 100},
                    {"pitch": 38, "start_time": 0.5, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="BROWSE"))

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(3), PadColour.OFF)
        self.assertEqual(controller.pad_colour(15), PadColour.OFF)
        self.assertEqual(surface.pad_colours[flip_pad_rows(1)], PadColour.DIM_GREEN)

    def test_steps_mode_off_step_adds_note_to_existing_clip_keeping_length(self):
        song, track = drum_song(populated=(36, 38))
        slot = track.clip_slots[0]
        slot.create_clip(8.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 38, "start_time": 4.5, "duration": 0.25, "velocity": 90},
                ]
            }
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="BROWSE"))

        # Pad index 5 = step 6 at beat 1.25.
        controller.handle(PadPress(index=5))
        controller.handle(PadRelease(index=5))

        self.assertEqual(slot.clip.length, 8.0)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in slot.clip.notes
            ],
            [
                (36, 1.25, 0.25, 100),
                (38, 4.5, 0.25, 90),
            ],
        )
        self.assertEqual(bridge.events, [])

        # Tapping the occupied active-drum step clears only that hit; the
        # other drum voice remains layered in the step.
        controller.handle(PadPress(index=5))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(36, 1.25), (38, 4.5)],
        )
        controller.handle(PadRelease(index=5))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(38, 4.5)],
        )
        self.assertEqual(slot.clip.length, 8.0)
        self.assertEqual(len(bridge.events), 0)

    def test_steps_mode_audio_clip_is_safe_and_reported(self):
        song, track = drum_song()
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.is_audio_clip = True
        slot.clip.is_midi_clip = False
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )

        controller.handle(ButtonPress(name="BROWSE"))

        self.assertTrue(all(controller.pad_colour(i) == PadColour.OFF for i in range(16)))
        self.assertIn(AUDIO_CLIP_MESSAGE, logs)
        self.assertIn(AUDIO_CLIP_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, AUDIO_CLIP_MESSAGE)

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.status_message, AUDIO_CLIP_MESSAGE)

    def test_steps_mode_unsupported_clip_is_safe_and_reported(self):
        song, track = drum_song()
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.is_audio_clip = False
        slot.clip.is_midi_clip = False
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )

        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))

        self.assertIn(NON_MIDI_CLIP_MESSAGE, logs)
        self.assertEqual(controller.status_message, NON_MIDI_CLIP_MESSAGE)
        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(bridge.events, [])

    def test_steps_mode_remove_note_failure_is_logged_and_keeps_note(self):
        song, track = drum_song()
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {"notes": [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}]}
        )

        def boom(note_ids):
            raise RuntimeError("note remove failed")

        slot.clip.remove_notes_by_id = boom
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(36, 0.0)],
        )
        self.assertEqual(bridge.events, [])
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, logs)
        self.assertEqual(controller.status_message, STEP_EDIT_FAILED_MESSAGE)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

    def test_steps_mode_audio_and_empty_tracks_are_safe_no_ops(self):
        audio_track = FakeTrack(name="Audio", has_midi_input=False)
        audio_slot = audio_track.clip_slots[0]
        audio_slot.create_clip(4.0)
        audio_slot.clip.is_audio_clip = True
        audio_slot.clip.is_midi_clip = False
        empty_midi_track = FakeTrack(name="Empty MIDI", devices=[])
        song = FakeSong(tracks=[audio_track, empty_midi_track])
        song.select_track(audio_track)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertIn(AUDIO_CLIP_MESSAGE, logs)
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(audio_slot.clip.notes, [])
        self.assertEqual(bridge.events, [])

        song.select_track(empty_midi_track)
        controller.handle(Refresh())
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertFalse(empty_midi_track.clip_slots[0].has_clip)
        self.assertIn(NO_TARGET_CLIP_MESSAGE, logs)
        self.assertEqual(bridge.events, [])

    def test_steps_mode_create_clip_failure_is_logged_and_silent(self):
        song, track = drum_song()
        slot = track.clip_slots[0]

        def boom(length):
            raise RuntimeError("clip creation failed")

        slot.create_clip = boom
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        self.assertFalse(slot.has_clip)
        self.assertEqual(bridge.events, [])
        self.assertIn(CLIP_CREATE_FAILED_MESSAGE, logs)
        self.assertIn(CLIP_CREATE_FAILED_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, CLIP_CREATE_FAILED_MESSAGE)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

    def test_steps_mode_add_note_failure_is_logged_and_silent(self):
        song, track = drum_song()
        slot = track.clip_slots[0]
        slot.create_clip(4.0)

        def boom(notes):
            raise RuntimeError("note add failed")

        slot.clip.add_new_notes = boom
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(bridge.events, [])
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, logs)
        self.assertEqual(controller.status_message, STEP_EDIT_FAILED_MESSAGE)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

    def test_steps_mode_missing_bridge_still_edits_clip(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=None
        )
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        slot = track.clip_slots[0]
        self.assertTrue(slot.has_clip)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(36, 0.0)],
        )
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertIn(MISSING_BRIDGE_MESSAGE, logs)

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

    def test_steps_mode_encoder_cycles_voice_and_rerenders_steps(self):
        song, track = drum_song(populated=(36, 38))
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 38, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="BROWSE"))

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)

        controller.handle(EncoderDelta(delta=2))

        self.assertEqual(controller.active_selection.notes, (38,))
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.BRIGHT_GREEN)
    def test_steps_mode_refreshes_when_selected_clip_slot_changes(self):
        song, track = drum_song(clip_slots_count=3)
        slot_a = track.clip_slots[0]
        slot_a.create_clip(4.0)
        slot_a.clip.add_new_notes(
            {"notes": [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}]}
        )
        slot_b = track.clip_slots[1]
        slot_b.create_clip(4.0)
        slot_b.clip.add_new_notes(
            {"notes": [{"pitch": 36, "start_time": 0.25, "duration": 0.25, "velocity": 100}]}
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)

        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())

        self.assertEqual(controller.pad_colour(0), PadColour.OFF)
        self.assertEqual(controller.pad_colour(1), PadColour.BRIGHT_GREEN)

        song.select_track(track, clip_slot_index=2)
        controller.handle(Refresh())
        self.assertTrue(
            all(controller.pad_colour(i) == PadColour.OFF for i in range(16))
        )
        self.assertEqual(bridge.events, [])

    def test_browse_back_to_select_restores_select_picker_colours(self):
        song, track = drum_song(populated=(36, 38))
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {"notes": [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}]}
        )
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)

        controller.handle(ButtonPress(name="BROWSE"))

        self.assertEqual(controller.pad_mode, PadMode.SELECT)
        self.assertEqual(controller.button_led("BROWSE"), LedState.OFF)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_BLUE)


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

    def test_drum_default_selection_is_c1_even_when_empty(self):
        drum_rack = make_drum_rack((40, 42), empty_notes=(36, 37))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertIsNotNone(controller.active_selection)
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.display_code, 1)
        self.assertIsNone(controller.display_value)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_BLUE)

        # Pad 1 (note 36) is empty: pressing it neither selects nor auditions.
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(bridge.events, [])
        self.assertIn(EMPTY_DRUM_PAD_MESSAGE, logs)

        # Pad 5 (index 4) is the populated note 40 pad.
        controller.handle(PadPress(index=4))
        self.assertEqual(controller.active_selection.notes, (40,))
        self.assertEqual(controller.active_selection.drum_note, 40)
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)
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

    def test_drum_presence_hint_scans_full_clip_beyond_first_bar(self):
        drum_rack = make_drum_rack((36, 38))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        slot = track.clip_slots[0]
        slot.create_clip(8.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 38, "start_time": 4.5, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_GREEN)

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
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.display_code, 1)
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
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
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())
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
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.active_selection.drum_note, 41)
        self.assertEqual(controller.display_value, 6)

        controller.handle(EncoderDelta(delta=-5))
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
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_BLUE)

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
        controller.handle(KnobValue(index=0, value=64))
        controller.handle(FaderValue(index=3, value=127))

        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.button_led("S4"), LedState.OFF)
        self.assertEqual(controller.pad_mode, PadMode.SELECT)


class BrowseModeTests(unittest.TestCase):
    def test_browse_toggles_select_and_steps_latching_with_led(self):
        drum_rack = make_drum_rack((36, 37))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.pad_mode, PadMode.SELECT)
        self.assertEqual(controller.button_led("BROWSE"), LedState.OFF)

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        self.assertEqual(controller.button_led("BROWSE"), LedState.BRIGHT)
        self.assertEqual(surface.button_leds["BROWSE"], LedState.BRIGHT)

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.SELECT)
        self.assertEqual(controller.button_led("BROWSE"), LedState.OFF)
        self.assertEqual(surface.button_leds["BROWSE"], LedState.OFF)
        self.assertEqual(bridge.events, [])

    def test_encoder_turn_cycles_all_notes_with_note_display_within_page(self):
        drum_rack = make_drum_rack((36, 38, 51))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.display_code, 1)

        # Every note within the current 16-note page is visited, including
        # empty pads.
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 37)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.active_selection.pad_index, 1)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 38)
        self.assertEqual(controller.active_selection.notes, (38,))
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)

        controller.handle(EncoderDelta(delta=13))
        self.assertEqual(controller.active_selection.drum_note, 51)
        self.assertEqual(controller.active_selection.notes, (51,))
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 16)
        self.assertEqual(controller.pad_colour(15), PadColour.BRIGHT_GREEN)

        # Wrap inside the page: pad 16 (51) -> pad 1 (36); counter-clockwise
        # wraps 36 -> 51 instead of leaving the page.
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 1)
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.active_selection.drum_note, 51)
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 16)
        self.assertEqual(
            surface.displays, [2, 3, 16, 1, 16]
        )
        self.assertEqual(bridge.events, [])

    def test_drum_select_encoder_wrap_keeps_populated_pads_visible(self):
        drum_rack = make_drum_rack((36, 54))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.active_selection.drum_note, 51)
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 16)
        # Still on page 36-51: populated note 36 remains visible/selectable.
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)

        controller.handle(PadPress(index=0))
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, (36,))
        controller.handle(PadRelease(index=0))

    def test_drum_page_jump_reaches_notes_below_c1_and_above_127_wrap(self):
        drum_rack = make_drum_rack((10, 100))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())

        # Two pages back from C1: page 4-19; move within it to note 10.
        controller.handle(ButtonPress(name="S3"))
        controller.handle(EncoderDelta(delta=-2))
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(controller.active_selection.drum_note, 4)
        self.assertEqual(controller.display_value, 4)
        controller.handle(EncoderDelta(delta=6))
        self.assertEqual(controller.active_selection.drum_note, 10)
        self.assertEqual(controller.active_selection.notes, (10,))
        self.assertEqual(controller.active_selection.pad_index, 6)
        self.assertEqual(controller.display_value, 7)
        self.assertEqual(controller.pad_colour(6), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 11)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.display_value, 8)

    def test_encoder_turn_delta_moves_across_all_drum_notes(self):
        drum_rack = make_drum_rack((36, 38, 51))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)

        controller, surface, logs, backend = build_controller(song=song)

        controller.handle(EncoderDelta(delta=2))
        self.assertEqual(controller.active_selection.notes, (38,))
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.display_value, 3)

        controller.handle(EncoderDelta(delta=-2))
        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 1)

    def test_encoder_turn_with_no_populated_drum_pads_cycles_empty_notes(self):
        drum_rack = make_drum_rack(())
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()

        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.active_selection.pad_index, 0)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 37)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.display_value, 2)
        self.assertTrue(
            all(controller.pad_colour(i) == PadColour.OFF for i in range(16))
        )

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertIn(EMPTY_DRUM_PAD_MESSAGE, logs)
        self.assertEqual(bridge.events, [])

        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        controller.handle(ButtonRelease(name="ENCODER_PUSH"))
        self.assertIn(EMPTY_DRUM_PAD_MESSAGE, surface.status_messages)

        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        self.assertIn(EMPTY_DRUM_PAD_MESSAGE, logs)
        self.assertFalse(track.clip_slots[0].has_clip)
        controller.handle(PadRelease(index=0))
        self.assertTrue(
            all(controller.pad_colour(i) == PadColour.OFF for i in range(16))
        )

    def test_s3_s4_plus_encoder_jumps_16_note_pages_keeping_pad_position(self):
        drum_rack = make_drum_rack((36, 38, 52, 54, 116, 4))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song=song)

        # Move to pad 3 (note 38) first with single-note encoder steps.
        controller.handle(EncoderDelta(delta=2))
        self.assertEqual(controller.active_selection.drum_note, 38)
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.display_value, 3)

        # Hold S4 + clockwise: whole window advances 16 notes; pad 3 stays pad 3.
        # Page jump displays the new page start note (52).
        controller.handle(ButtonPress(name="S4"))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 54)
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.display_value, 52)
        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)
        controller.handle(ButtonRelease(name="S4"))
        # Next within-page action returns to local pad number.
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 55)
        self.assertEqual(controller.display_value, 4)

        # Page jumps wrap and show the new page start note.
        controller.handle(ButtonPress(name="S3"))
        controller.handle(EncoderDelta(delta=-2))
        self.assertEqual(controller.active_selection.drum_note, 23)
        self.assertEqual(controller.active_selection.pad_index, 3)
        self.assertEqual(controller.display_value, 20)
        controller.handle(ButtonRelease(name="S3"))
        self.assertNotIn(OCTAVE_UNAVAILABLE_MESSAGE, surface.status_messages)

    def test_drum_page_jump_wraps_and_keeps_cyclic_pad_window(self):
        drum_rack = make_drum_rack((36, 0))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song=song)

        controller.handle(ButtonPress(name="S4"))
        for expected in (52, 68, 84, 100, 116, 4, 20, 36):
            controller.handle(EncoderDelta(delta=1))
            self.assertEqual(controller.active_selection.drum_note, expected)
            self.assertEqual(controller.active_selection.pad_index, 0)
            self.assertEqual(controller.display_value, expected)
        controller.handle(ButtonRelease(name="S4"))

        # Page 116 wraps pads 13-16 to notes 0-3 cyclically.
        controller.handle(ButtonPress(name="S4"))
        for _ in range(5):
            controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.active_selection.drum_note, 116)
        # Move to local pad 13 (note 0) with single-note steps.
        controller.handle(EncoderDelta(delta=12))
        self.assertEqual(controller.active_selection.drum_note, 0)
        self.assertEqual(controller.active_selection.pad_index, 12)
        self.assertEqual(controller.display_value, 13)
        self.assertEqual(controller.pad_colour(12), PadColour.BRIGHT_GREEN)

    def test_drum_select_s3_s4_jump_whole_window_by_octave_with_wrap(self):
        drum_rack = make_drum_rack((36, 24, 48))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.active_selection.drum_note, 36)

        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(controller.active_selection.drum_note, 24)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 24)
        self.assertIn("Octave down", surface.status_messages[-1])
        self.assertNotIn(OCTAVE_UNAVAILABLE_MESSAGE, surface.status_messages)

        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(controller.active_selection.drum_note, 12)
        self.assertEqual(controller.display_value, 12)
        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(controller.active_selection.drum_note, 0)
        self.assertEqual(controller.display_value, 0)
        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(controller.active_selection.drum_note, 116)
        self.assertEqual(controller.display_value, 116)

        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.active_selection.drum_note, 0)
        self.assertEqual(controller.display_value, 0)

        # Return to the default window, then jump up past the old top page.
        for _ in range(4):
            controller.handle(ButtonPress(name="S4"))
            controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.active_selection.drum_note, 48)
        self.assertEqual(controller.display_value, 48)

        # Next action returns to local pad numbers.
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 49)
        self.assertEqual(controller.display_value, 2)

        controller.handle(ButtonPress(name="BROWSE"))
        step_page_before = controller.step_page
        controller.handle(ButtonPress(name="S3"))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 65)
        self.assertEqual(controller.active_selection.pad_index, 1)
        self.assertEqual(controller.display_value, 64)
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(controller.step_page, step_page_before)

    def test_drum_octave_jump_preserves_pad15_and_survives_tick_and_refresh(self):
        drum_rack = make_drum_rack((36, 51, 63))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )

        # Wrap to local pad 16 (note 51), then jump the window up an octave.
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.active_selection.drum_note, 51)
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 16)

        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.active_selection.drum_note, 63)
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.active_selection.notes, (63,))
        self.assertEqual(controller.pad_colour(15), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.display_value, 48)

        # Tick expiry and a poll refresh keep the shifted window and override.
        clock.advance(10.0)
        controller.tick()
        controller._refresh_state()
        self.assertEqual(controller.active_selection.drum_note, 63)
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 48)
        self.assertEqual(controller.pad_colour(15), PadColour.BRIGHT_GREEN)

        # The next encoder action clears the override and wraps locally.
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 48)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 1)

        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 36)

    def test_drum_steps_s3_s4_tap_selects_page_not_octave(self):
        drum_rack = make_drum_rack((36,))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.step_page, 1)

        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.step_page, 4)
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.display_value, 4)

        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonRelease(name="S1"))
        self.assertEqual(controller.step_page, 1)
        self.assertEqual(controller.active_selection.drum_note, 36)

    def test_drum_select_octave_jump_keeps_pad_position_and_relative_pages(self):
        drum_rack = make_drum_rack((36, 38, 50, 51))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song=song)

        controller.handle(EncoderDelta(delta=2))
        self.assertEqual(controller.active_selection.drum_note, 38)
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.display_value, 3)

        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.active_selection.drum_note, 50)
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.active_selection.notes, (50,))
        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.display_value, 48)
        self.assertIn("Octave up", surface.status_messages[-1])

        # Plain encoder operates within the shifted 16-note window.
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.active_selection.drum_note, 49)
        self.assertEqual(controller.active_selection.pad_index, 1)
        self.assertEqual(controller.display_value, 2)

        # S3/S4 + encoder page jumps are 16 notes relative to shifted window.
        controller.handle(ButtonPress(name="S4"))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 65)
        self.assertEqual(controller.active_selection.pad_index, 1)
        self.assertEqual(controller.display_value, 64)
        controller.handle(ButtonRelease(name="S4"))

    def test_encoder_turn_on_audio_track_is_safe_no_op(self):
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
        self.assertEqual(controller.active_selection.notes, (62,))
        self.assertEqual(controller.active_selection.pad_index, 1)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(surface.displays, [2])
        self.assertEqual(bridge.events, [])
class MelodicPickerTests(unittest.TestCase):
    MAJOR_16_FROM_C3 = [
        60, 62, 64, 65, 67, 69, 71, 72,
        74, 76, 77, 79, 81, 83, 84, 86,
    ]

    def test_melodic_notes_picker_maps_sixteen_major_scale_notes_in_pad_order(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.track_mode, TrackMode.MELODIC)
        notes, degrees = _press_each_pad(controller, bridge, surface)

        self.assertEqual(notes, self.MAJOR_16_FROM_C3)
        self.assertEqual(
            degrees,
            [1, 2, 3, 4, 5, 6, 7, 1, 2, 3, 4, 5, 6, 7, 1, 2],
        )

    def test_default_melodic_window_is_c3_to_d5_notes_and_chords(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        notes = [controller._melodic_note_at(i) for i in range(16)]
        self.assertEqual(notes, self.MAJOR_16_FROM_C3)
        self.assertEqual(notes[0], 60)  # C3
        self.assertEqual(notes[15], 86)  # D5
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.active_selection.pad_index, 0)

        # Chords share the same default window and C3 root chord at pad 1.
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller._chord_selection(0).notes, (60, 64, 67))
        self.assertEqual(controller._chord_selection(15).notes, (86, 89, 93))

    def test_encoder_scrolls_beyond_16_pads_and_window_follows_notes_and_chords(self):
        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(
            song=song, bridge=FakeNoteBridge()
        )
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller._melodic_window_start, 35)

        controller.handle(EncoderDelta(delta=12))
        self.assertEqual(controller.active_selection.notes, (81,))
        self.assertEqual(controller.active_selection.pad_index, 12)
        self.assertEqual(controller.display_value, 6)
        self.assertEqual(controller._melodic_window_start, 35)

        # One degree beyond the initial 16 pads scrolls the window.
        controller.handle(EncoderDelta(delta=4))
        self.assertEqual(controller.active_selection.notes, (88,))
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller._melodic_window_start, 36)
        self.assertEqual(controller._melodic_note_at(0), 62)
        self.assertEqual(controller._melodic_note_at(15), 88)

        # Chords scroll the same way beyond the initial 16 pads.
        song2, track2 = melodic_song(root_note=0)
        controller2, surface2, logs2, backend2 = build_controller(
            song=song2, bridge=FakeNoteBridge()
        )
        controller2.handle(ButtonPress(name="TYPE"))
        controller2.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller2.active_selection.notes, (60, 64, 67))
        controller2.handle(EncoderDelta(delta=16))
        self.assertEqual(controller2.active_selection.notes, (88, 91, 95))
        self.assertEqual(controller2.active_selection.pad_index, 15)
        self.assertEqual(controller2.display_value, 3)
        self.assertEqual(controller2._melodic_window_start, 36)
        self.assertEqual(controller2._melodic_note_at(0), 62)

    def test_melodic_picker_handles_pentatonic_and_minor_scales(self):
        pentatonic, _ = melodic_song(
            root_note=0, scale_intervals=[0, 2, 4, 7, 9]
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=pentatonic, bridge=bridge
        )
        notes, degrees = _press_each_pad(controller, bridge, surface)
        self.assertEqual(
            notes,
            [
                60, 62, 64, 67, 69,
                72, 74, 76, 79, 81,
                84, 86, 88, 91, 93,
                96,
            ],
        )
        self.assertEqual(
            degrees,
            [1, 2, 3, 4, 5, 1, 2, 3, 4, 5, 1, 2, 3, 4, 5, 1],
        )

        a_minor, _ = melodic_song(
            root_note=9,
            scale_intervals=[0, 2, 3, 5, 7, 8, 10],
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=a_minor, bridge=bridge
        )
        notes, _ = _press_each_pad(controller, bridge, surface)
        self.assertEqual(
            notes,
            [
                69, 71, 72, 74, 76, 77, 79,
                81, 83, 84, 86, 88, 89, 91,
                93, 95,
            ],
        )

    def test_invalid_or_empty_scale_intervals_fall_back_to_major(self):
        for bad_intervals in ([], [0, 2, "x"], [0, 2, 99]):
            song, track = melodic_song(
                root_note=0, scale_intervals=bad_intervals
            )
            bridge = FakeNoteBridge()
            controller, surface, logs, backend = build_controller(
                song=song, bridge=bridge
            )
            notes, _ = _press_each_pad(controller, bridge, surface)
            self.assertEqual(notes, self.MAJOR_16_FROM_C3)

    def test_refresh_picks_up_changed_song_root_and_scale(self):
        song, track = melodic_song(root_note=0)
        clip = FakeClip(4.0, song=song, scale_name="Major")
        track.clip_slots[0]._clip = clip
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        clip.root_note = 4  # E
        controller.handle(Refresh())
        self.assertEqual(controller.active_selection.notes, (64,))
        self.assertEqual(controller.active_selection.display_code, 1)
        notes, _ = _press_each_pad(controller, bridge, surface)
        self.assertEqual(
            notes,
            [
                64, 66, 68, 69, 71, 73, 75,
                76, 78, 80, 81, 83, 85, 87,
                88, 90,
            ],
        )

        clip.root_note = 0
        clip.scale_intervals = [0, 2, 4, 7, 9]
        controller.handle(Refresh())
        notes, _ = _press_each_pad(controller, bridge, surface)
        self.assertEqual(
            notes,
            [
                60, 62, 64, 67, 69,
                72, 74, 76, 79, 81,
                84, 86, 88, 91, 93,
                96,
            ],
        )

        clip.scale_intervals = []
        controller.handle(Refresh())
        notes, _ = _press_each_pad(controller, bridge, surface)
        self.assertEqual(notes, self.MAJOR_16_FROM_C3)

    def test_pad_press_selects_note_and_auditions_held_through_bridge(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        controller.handle(PadPress(index=7))  # second-octave root
        self.assertEqual(controller.active_selection.notes, (72,))
        self.assertEqual(controller.active_selection.pad_index, 7)
        self.assertEqual(controller.active_selection.display_code, 1)
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_GREEN)
        self.assertEqual(
            controller.pad_colour(0), PadColour.DIM_WARM_YELLOW
        )
        self.assertEqual(bridge.events, [("on", 72, 100, 0)])

        controller.handle(PadRelease(index=7))
        self.assertEqual(
            bridge.events, [("on", 72, 100, 0), ("off", 72, 0)]
        )

    def test_melodic_select_colours_show_tonic_presence_and_dim_states(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 65, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 72, "start_time": 0.5, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(3), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(15), PadColour.DIM_BLUE)

        controller.handle(PadPress(index=3))
        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)
        self.assertEqual(
            controller.pad_colour(0), PadColour.DIM_WARM_YELLOW
        )
        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_WARM_YELLOW)
        controller.handle(PadRelease(index=3))

    def test_melodic_pad_press_without_bridge_still_selects_and_shows_degree(self):
        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(song=song, bridge=None)

        controller.handle(PadPress(index=4))  # G, degree 5
        controller.handle(PadRelease(index=4))

        self.assertEqual(controller.active_selection.notes, (67,))
        self.assertEqual(controller.active_selection.display_code, 5)
        self.assertEqual(controller.display_value, 5)
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)

    def test_encoder_scrolls_melodic_selection_and_clamps_at_midi_limits(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        self.assertEqual(controller.active_selection.notes, (60,))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.notes, (62,))
        self.assertEqual(controller.active_selection.pad_index, 1)
        self.assertEqual(controller.active_selection.display_code, 2)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.pad_colour(1), PadColour.BRIGHT_GREEN)
        self.assertEqual(
            controller.pad_colour(0), PadColour.DIM_WARM_YELLOW
        )

        # Moving past the window edge scrolls the 16-pad window by degrees.
        controller.handle(EncoderDelta(delta=6))
        self.assertEqual(controller.active_selection.notes, (72,))
        self.assertEqual(controller.active_selection.pad_index, 7)
        self.assertEqual(controller.display_value, 1)

        controller.handle(EncoderDelta(delta=9))
        self.assertEqual(controller.active_selection.notes, (88,))
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.pad_colour(15), PadColour.BRIGHT_GREEN)

        # Window scrolled so pad 1 now holds degree 36 (note 62, dim blue).
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)

        # Huge turns clamp at lowest/highest in-scale MIDI notes (0 and 127).
        controller.handle(EncoderDelta(delta=-200))
        self.assertEqual(controller.active_selection.notes, (0,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 1)

        controller.handle(EncoderDelta(delta=200))
        self.assertEqual(controller.active_selection.notes, (127,))
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 5)
        self.assertEqual(controller.pad_colour(15), PadColour.BRIGHT_GREEN)
        self.assertEqual(bridge.events, [])
    def test_melodic_scroll_clamps_to_scale_notes_inside_midi_range(self):
        song, track = melodic_song(root_note=11)  # B major
        controller, surface, logs, backend = build_controller(song=song)

        self.assertEqual(controller.active_selection.notes, (71,))
        controller.handle(EncoderDelta(delta=200))
        # Highest B-major scale note <= 127 is 126 (degree 5).
        self.assertEqual(controller.active_selection.notes, (126,))
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 5)

        controller.handle(EncoderDelta(delta=-400))
        # Lowest B-major scale note >= 0 is 1 (degree 2).
        self.assertEqual(controller.active_selection.notes, (1,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 2)
    def test_melodic_steps_toggle_active_scale_note_without_audition(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        controller.handle(PadPress(index=2))  # E, degree 3, active selection
        controller.handle(PadRelease(index=2))
        bridge.events.clear()

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        controller.handle(PadPress(index=1))  # step 2 at beat 0.25

        slot = track.clip_slots[0]
        self.assertFalse(slot.has_clip)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in controller.held_step_notes
            ],
            [(64, 0.25, 0.25, 100)],
        )
        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.pad_colour(1), PadColour.CYAN)

        controller.handle(PadRelease(index=1))
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in slot.clip.notes
            ],
            [(64, 0.25, 0.25, 100)],
        )
        self.assertEqual(controller.pad_colour(1), PadColour.BRIGHT_GREEN)
        self.assertEqual(bridge.events, [])

        controller.handle(PadPress(index=1))  # OFF: silent removal
        controller.handle(PadRelease(index=1))
        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)
    def test_melodic_steps_presence_hint_refreshes_when_returning_to_select(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(song=song, bridge=bridge)

        controller.handle(PadPress(index=3))  # F (65)
        controller.handle(PadRelease(index=3))
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        self.assertEqual(controller.pad_mode, PadMode.SELECT)
        self.assertEqual(controller.pad_colour(3), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)


class ChordsPickerTests(unittest.TestCase):
    def test_type_toggles_melodic_notes_and_chords_with_led_and_default_triad(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )

        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(controller.button_led("TYPE"), LedState.OFF)
        self.assertEqual(controller.active_selection.notes, (60,))

        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.button_led("TYPE"), LedState.BRIGHT)
        self.assertEqual(surface.button_leds["TYPE"], LedState.BRIGHT)
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.display_code, 1)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(6), PadColour.DIM_VIOLET)
        # All 16 pads present diatonic chords across octaves.
        self.assertEqual(
            controller.pad_colour(7), PadColour.DIM_WARM_YELLOW
        )
        self.assertEqual(controller.pad_colour(15), PadColour.DIM_BLUE)

        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(controller.button_led("TYPE"), LedState.OFF)
        self.assertEqual(surface.button_leds["TYPE"], LedState.OFF)
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(15), PadColour.DIM_BLUE)
        self.assertEqual(bridge.events, [])
    def test_type_is_no_op_in_drum_mode_and_steps_mode(self):
        drum_rack = make_drum_rack((36, 37))
        drum_track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[drum_track])
        song.select_track(drum_track)
        controller, surface, logs, backend = build_controller(song=song)

        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(controller.button_led("TYPE"), LedState.OFF)
        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)

        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)

        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))
        self.assertEqual(controller.button_led("TYPE"), LedState.BRIGHT)

    def test_chord_picker_presents_sixteen_diatonic_triads_across_octaves(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        expected_triads = [
            (60, 64, 67), (62, 65, 69), (64, 67, 71), (65, 69, 72),
            (67, 71, 74), (69, 72, 76), (71, 74, 77),
            (72, 76, 79), (74, 77, 81), (76, 79, 83), (77, 81, 84),
            (79, 83, 86), (81, 84, 88), (83, 86, 89),
            (84, 88, 91), (86, 89, 93),
        ]
        expected_degrees = [1, 2, 3, 4, 5, 6, 7, 1, 2, 3, 4, 5, 6, 7, 1, 2]
        for index, expected in enumerate(expected_triads):
            bridge.events.clear()
            controller.handle(PadPress(index=index))

            self.assertEqual(
                bridge.events,
                [
                    ("on", expected[0], 100, 0),
                    ("on", expected[1], 100, 0),
                    ("on", expected[2], 100, 0),
                ],
            )
            self.assertEqual(controller.active_selection.notes, expected)
            self.assertEqual(controller.active_selection.pad_index, index)
            self.assertEqual(
                controller.active_selection.display_code,
                expected_degrees[index],
            )
            self.assertEqual(controller.display_value, expected_degrees[index])
            self.assertEqual(controller.pad_colour(index), PadColour.BRIGHT_GREEN)

            controller.handle(PadRelease(index=index))
            self.assertEqual(
                bridge.events,
                [
                    ("on", expected[0], 100, 0),
                    ("on", expected[1], 100, 0),
                    ("on", expected[2], 100, 0),
                    ("off", expected[0], 0),
                    ("off", expected[1], 0),
                    ("off", expected[2], 0),
                ],
            )
    def test_chord_picker_follows_live_root_and_scale(self):
        song, track = melodic_song(root_note=2)  # D major
        clip = FakeClip(4.0, song=song, scale_name="Major", root_note=2)
        track.clip_slots[0]._clip = clip
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        self.assertEqual(controller.active_selection.notes, (62, 66, 69))
        controller.handle(PadPress(index=1))
        self.assertEqual(
            [event[1] for event in bridge.events], [64, 67, 71]
        )
        controller.handle(PadRelease(index=1))
        bridge.events.clear()
        controller.handle(PadPress(index=6))
        self.assertEqual(
            [event[1] for event in bridge.events], [73, 76, 79]
        )
        controller.handle(PadRelease(index=6))

        clip.root_note = 9
        clip.scale_name = "Minor"
        clip.scale_intervals = [0, 2, 3, 5, 7, 8, 10]  # A natural minor
        controller.handle(Refresh())
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.active_selection.notes, (69, 72, 76))
        bridge.events.clear()
        controller.handle(PadPress(index=1))
        self.assertEqual(
            [event[1] for event in bridge.events], [71, 74, 77]
        )
        controller.handle(PadRelease(index=1))

    def test_chord_picker_wraps_safely_for_non_seven_note_scales(self):
        song, track = melodic_song(
            root_note=0, scale_intervals=[0, 2, 4, 7, 9]
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        expected_pentatonic = [
            (60, 64, 69), (62, 67, 72), (64, 69, 74), (67, 72, 76),
            (69, 74, 79), (72, 76, 81), (74, 79, 84), (76, 81, 86),
            (79, 84, 88), (81, 86, 91), (84, 88, 93), (86, 91, 96),
            (88, 93, 98), (91, 96, 100), (93, 98, 103), (96, 100, 105),
        ]
        for index, expected in enumerate(expected_pentatonic):
            bridge.events.clear()
            controller.handle(PadPress(index=index))
            self.assertEqual(
                [event[1] for event in bridge.events], list(expected)
            )
            self.assertEqual(
                controller.display_value, index % 5 + 1
            )
            controller.handle(PadRelease(index=index))

        three_note_song, _ = melodic_song(
            root_note=0, scale_intervals=[0, 4, 7]
        )
        controller, surface, logs, backend = build_controller(
            song=three_note_song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        expected_three = [
            (60, 67, 76), (64, 72, 79), (67, 76, 84),
            (72, 79, 88), (76, 84, 91), (79, 88, 96),
            (84, 91, 100), (88, 96, 103), (91, 100, 108),
            (96, 103, 112), (100, 108, 115), (103, 112, 120),
            (108, 115, 124), (112, 120, 127),
        ]
        for index, expected in enumerate(expected_three):
            bridge.events.clear()
            controller.handle(PadPress(index=index))
            self.assertEqual(
                [event[1] for event in bridge.events], list(expected)
            )
            controller.handle(PadRelease(index=index))
        # Pads above the highest valid chord root are off and select nothing.
        self.assertTrue(
            all(controller.pad_colour(index) == PadColour.OFF for index in range(14, 16))
        )
        active_before = controller.active_selection
        display_before = controller.display_value
        bridge.events.clear()
        controller.handle(PadPress(index=14))
        controller.handle(PadPress(index=15))
        self.assertEqual(controller.active_selection, active_before)
        self.assertEqual(controller.display_value, display_before)
        self.assertEqual(bridge.events, [])
    def test_chord_pad_press_selects_and_auditions_all_tones_together(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        controller.handle(PadPress(index=3))

        self.assertEqual(controller.active_selection.notes, (65, 69, 72))
        self.assertEqual(controller.active_selection.pad_index, 3)
        self.assertEqual(controller.active_selection.display_code, 4)
        self.assertEqual(controller.display_value, 4)
        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)
        self.assertEqual(
            controller.pad_colour(0), PadColour.DIM_WARM_YELLOW
        )
        self.assertEqual(
            bridge.events,
            [("on", 65, 100, 0), ("on", 69, 100, 0), ("on", 72, 100, 0)],
        )

        controller.handle(PadRelease(index=3))
        self.assertEqual(
            bridge.events,
            [
                ("on", 65, 100, 0),
                ("on", 69, 100, 0),
                ("on", 72, 100, 0),
                ("off", 65, 0),
                ("off", 69, 0),
                ("off", 72, 0),
            ],
        )

    def test_chord_pad_press_without_bridge_still_selects_and_shows_degree(self):
        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(
            song=song, bridge=None
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        controller.handle(PadPress(index=5))
        controller.handle(PadRelease(index=5))

        self.assertEqual(controller.active_selection.notes, (69, 72, 76))
        self.assertEqual(controller.active_selection.display_code, 6)
        self.assertEqual(controller.display_value, 6)
        self.assertEqual(controller.pad_colour(5), PadColour.BRIGHT_GREEN)
        self.assertIn(MISSING_BRIDGE_MESSAGE, logs)

    def test_chord_pad_colours_show_presence_hint_for_complete_chords_only(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    # Complete degree 1 triad at step 1.
                    {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 64, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 67, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    # Partial degree 2 chord at step 2 (only root 62).
                    {"pitch": 62, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                    # Degree 3 tones spread across separate steps, never together.
                    {"pitch": 64, "start_time": 0.5, "duration": 0.25, "velocity": 100},
                    {"pitch": 67, "start_time": 0.75, "duration": 0.25, "velocity": 100},
                    {"pitch": 71, "start_time": 1.0, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        # Active degree 1 overrides its own presence hint.
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_CYAN)
        # Higher-octave tonic chord roots keep the warm-yellow root hue.
        expected_roles = {
            7: PadColour.DIM_WARM_YELLOW,
            8: PadColour.DIM_BLUE,
            9: PadColour.DIM_CYAN,
            10: PadColour.DIM_BLUE,
            11: PadColour.DIM_FUCHSIA,
            12: PadColour.DIM_BLUE,
            13: PadColour.DIM_VIOLET,
            14: PadColour.DIM_WARM_YELLOW,
            15: PadColour.DIM_BLUE,
        }
        for index, expected in expected_roles.items():
            self.assertEqual(controller.pad_colour(index), expected)

        # Selecting degree 4 leaves the present tonic triad bright warm yellow.
        controller.handle(PadPress(index=3))
        controller.handle(PadRelease(index=3))
        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_CYAN)
        self.assertEqual(surface.pad_colours[0], PadColour.BRIGHT_WARM_YELLOW)
    def test_chord_presence_hint_updates_after_adding_chord_step(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(PadPress(index=1))  # degree 2 triad: 62, 65, 69
        controller.handle(PadRelease(index=1))
        controller.handle(ButtonPress(name="BROWSE"))
        bridge.events.clear()

        controller.handle(PadPress(index=0))  # add degree 2 chord at step 1
        controller.handle(PadRelease(index=0))
        controller.handle(ButtonPress(name="BROWSE"))

        self.assertEqual(controller.pad_mode, PadMode.SELECT)
        self.assertEqual(controller.pad_colour(1), PadColour.BRIGHT_GREEN)
        controller.handle(PadPress(index=0))  # select degree 1
        controller.handle(PadRelease(index=0))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_CYAN)

    def test_chord_presence_hint_scans_full_clip_beyond_first_bar(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(8.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    # Complete degree 2 triad beyond the first bar.
                    {"pitch": 62, "start_time": 4.5, "duration": 0.25, "velocity": 100},
                    {"pitch": 65, "start_time": 4.5, "duration": 0.25, "velocity": 100},
                    {"pitch": 69, "start_time": 4.5, "duration": 0.25, "velocity": 100},
                    # Partial degree 3 triad: not a complete chord.
                    {"pitch": 64, "start_time": 6.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 67, "start_time": 6.0, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        # Degree 2 is present anywhere in the clip, matching clip-wide hints.
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)
        # Degree 3 has only two of three tones, so no presence brightness.
        self.assertEqual(controller.pad_colour(2), PadColour.DIM_CYAN)

    def test_encoder_scrolls_chords_across_octaves(self):
        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        self.assertEqual(controller.active_selection.notes, (60, 64, 67))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.active_selection.notes, (62, 65, 69))
        self.assertEqual(controller.active_selection.pad_index, 1)

        controller.handle(PadPress(index=2))
        controller.handle(PadRelease(index=2))
        self.assertEqual(controller.active_selection.notes, (64, 67, 71))
        self.assertEqual(controller.active_selection.display_code, 3)

        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.active_selection.notes, (62, 65, 69))
        self.assertEqual(controller.active_selection.pad_index, 1)

        # Scroll to the first chord of the next octave (pad 8 = degree 1).
        controller.handle(EncoderDelta(delta=6))
        self.assertEqual(controller.active_selection.notes, (72, 76, 79))
        self.assertEqual(controller.active_selection.pad_index, 7)
        self.assertEqual(controller.active_selection.display_code, 1)
        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_GREEN)

        # Scroll past the 16-pad window: window shifts, active stays on pad 16.
        controller.handle(EncoderDelta(delta=10))
        self.assertEqual(controller.active_selection.notes, (89, 93, 96))
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.active_selection.display_code, 4)
        self.assertEqual(controller.pad_colour(15), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_CYAN)
    def test_chord_steps_on_adds_all_triad_tones_as_unit_without_audition(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=1))  # step 2 at beat 0.25

        slot = track.clip_slots[0]
        self.assertFalse(slot.has_clip)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in controller.held_step_notes
            ],
            [
                (60, 0.25, 0.25, 100),
                (64, 0.25, 0.25, 100),
                (67, 0.25, 0.25, 100),
            ],
        )
        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.pad_colour(1), PadColour.CYAN)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

        controller.handle(PadRelease(index=1))
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in slot.clip.notes
            ],
            [
                (60, 0.25, 0.25, 100),
                (64, 0.25, 0.25, 100),
                (67, 0.25, 0.25, 100),
            ],
        )
        self.assertEqual(controller.pad_colour(1), PadColour.BRIGHT_GREEN)
        self.assertEqual(len(bridge.events), 0)

        controller.handle(PadPress(index=1))  # OFF: silent removal of chord tones
        controller.handle(PadRelease(index=1))
        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(len(bridge.events), 0)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)
    def test_chord_steps_occupied_step_removes_whole_event(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 62, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 60, "start_time": 0.75, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(ButtonPress(name="BROWSE"))

        # Step 1 already contains a non-chord note: pressing it removes the
        # whole step event; the next press adds the active chord there.
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(60, 0.75)],
        )
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        controller.handle(PadPress(index=4))
        controller.handle(PadRelease(index=4))
        self.assertEqual(len(bridge.events), 0)

        controller.handle(PadPress(index=0))  # step 1 chord OFF
        controller.handle(PadRelease(index=0))

        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(60, 0.75), (60, 1.0), (64, 1.0), (67, 1.0)],
        )
        self.assertEqual(len(bridge.events), 0)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_GREEN)

    def test_steps_partial_chord_step_is_dim_green_and_removes_as_event(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    # Only one tone of the active degree-1 triad (60, 64, 67).
                    {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    # A note unrelated to the active triad at step 2.
                    {"pitch": 62, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(ButtonPress(name="BROWSE"))

        self.assertEqual(controller.pad_colour(0), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(2), PadColour.OFF)

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        self.assertEqual(controller.pad_colour(0), PadColour.OFF)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(62, 0.25)],
        )

    def test_chord_step_with_existing_note_removes_instead_of_stacking(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 60, "start_time": 0.0, "duration": 0.5, "velocity": 90},
                ]
            }
        )
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)


class EncoderNavigationTests(unittest.TestCase):
    def test_steps_drum_encoder_cycles_within_page_and_s3_s4_jumps_pages(self):
        song, track = drum_song(populated=(36, 38, 51))
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 37)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.pad_mode, PadMode.STEPS)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 38)
        self.assertEqual(controller.active_selection.notes, (38,))
        self.assertEqual(controller.display_value, 3)

        controller.handle(EncoderDelta(delta=13))
        self.assertEqual(controller.active_selection.drum_note, 51)
        self.assertEqual(controller.display_value, 16)

        # Wrap inside the page (51 -> 36), not out to the next MIDI page.
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.display_value, 1)
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.active_selection.drum_note, 51)
        self.assertEqual(controller.display_value, 16)

        # S3/S4 + encoder changes the 16-note drum page (displaying the new
        # page start note) and suppresses the step-page tap on release.
        step_page_before = controller.step_page
        controller.handle(ButtonPress(name="S3"))
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.active_selection.drum_note, 35)
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.display_value, 20)
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(controller.step_page, step_page_before)
        # Next within-page move returns to local pad number.
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.active_selection.drum_note, 34)
        self.assertEqual(controller.display_value, 15)

        controller.handle(ButtonPress(name="S4"))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 50)
        self.assertEqual(controller.active_selection.pad_index, 14)
        self.assertEqual(controller.display_value, 36)
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.step_page, step_page_before)

    def test_melodic_steps_held_step_edits_velocity_instead_of_cycling(self):
        for picker_mode in ("notes", "chords"):
            with self.subTest(picker_mode=picker_mode):
                song, track = melodic_song(root_note=0)
                bridge = FakeNoteBridge()
                controller, surface, logs, backend = build_controller(
                    song=song, bridge=bridge
                )
                if picker_mode == "chords":
                    controller.handle(ButtonPress(name="TYPE"))
                    controller.handle(ButtonRelease(name="TYPE"))
                # Melodic tracks default SIZE to Pitch; arm Velocity for this
                # velocity/no-cycling assertion (Pitch -> Ratchet -> Nudge ->
                # Velocity).
                for _ in range(3):
                    controller.handle(ButtonPress(name="SIZE"))
                self.assertEqual(
                    controller.armed_step_parameter.value, "velocity"
                )
                controller.handle(ButtonPress(name="BROWSE"))
                initial_notes = controller.active_selection.notes

                controller.handle(PadPress(index=1))
                self.assertEqual(controller.held_step_index, 1)
                controller.handle(EncoderDelta(delta=1))
                self.assertEqual(
                    controller.active_selection.notes, initial_notes
                )
                self.assertEqual(controller.active_selection.pad_index, 0)
                self.assertEqual(controller.display_value, 101)
                self.assertIsNone(track.clip_slots[0].clip)
                self.assertTrue(
                    all(
                        note.velocity == 101
                        for note in controller.held_step_notes
                    )
                )

                controller.handle(PadRelease(index=1))
                self.assertTrue(
                    all(
                        note.velocity == 101
                        for note in track.clip_slots[0].clip.notes
                    )
                )
                controller.handle(EncoderDelta(delta=1))
                self.assertEqual(controller.active_selection.pad_index, 1)
                self.assertEqual(controller.display_value, 2)

    def test_held_step_clears_on_mode_clip_and_track_changes(self):
        song, track = drum_song(populated=(36, 38), clip_slots_count=2)
        other = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song.tracks.append(other)
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        self.assertEqual(controller.held_step_index, 0)

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertIsNone(controller.held_step_index)

        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=1))
        self.assertEqual(controller.held_step_index, 1)
        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())
        self.assertIsNone(controller.held_step_index)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)

        controller.handle(PadPress(index=2))
        self.assertEqual(controller.held_step_index, 2)
        song.select_track(other)
        controller.handle(Refresh())
        self.assertIsNone(controller.held_step_index)

    def test_select_encoder_behaviour_remains_intact_after_steps_cycling(self):
        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.notes, (62,))

        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.pad_mode, PadMode.SELECT)
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.active_selection.notes, (64,))
        self.assertEqual(controller.active_selection.pad_index, 2)
        self.assertEqual(controller.active_selection.display_code, 3)
class EncoderPushAuditionTests(unittest.TestCase):
    def test_encoder_push_auditions_active_drum_voice_in_select_and_steps(self):
        song, track = drum_song()
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )

        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        self.assertEqual(
            bridge.events,
            [("short", 36, 100, 0, STEP_AUDITION_DURATION)],
        )

        controller.handle(EncoderDelta(delta=2))
        bridge.events.clear()
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        self.assertEqual(
            bridge.events,
            [("short", 38, 100, 0, STEP_AUDITION_DURATION)],
        )
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
    def test_encoder_push_auditions_active_melodic_note_in_select_and_steps(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )

        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        self.assertEqual(
            bridge.events,
            [("short", 60, 100, 0, STEP_AUDITION_DURATION)],
        )

        bridge.events.clear()
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        self.assertEqual(
            bridge.events,
            [("short", 62, 100, 0, STEP_AUDITION_DURATION)],
        )
        self.assertEqual(controller.display_value, 2)

    def test_encoder_push_auditions_all_chord_tones_in_select_and_steps(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        self.assertEqual(
            bridge.events,
            [
                ("short", 60, 100, 0, STEP_AUDITION_DURATION),
                ("short", 64, 100, 0, STEP_AUDITION_DURATION),
                ("short", 67, 100, 0, STEP_AUDITION_DURATION),
            ],
        )

        bridge.events.clear()
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        self.assertEqual(
            bridge.events,
            [
                ("short", 62, 100, 0, STEP_AUDITION_DURATION),
                ("short", 65, 100, 0, STEP_AUDITION_DURATION),
                ("short", 69, 100, 0, STEP_AUDITION_DURATION),
            ],
        )
        self.assertEqual(controller.active_selection.notes, (62, 65, 69))

    def test_encoder_push_without_bridge_is_safe_in_select_and_steps(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=None
        )
        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonPress(name="ENCODER_PUSH"))

        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        self.assertIn(MISSING_BRIDGE_MESSAGE, logs)
        self.assertIn(MISSING_BRIDGE_MESSAGE, surface.status_messages)

    def test_encoder_push_with_no_active_selection_is_safe_no_op(self):
        track = FakeTrack(name="Drums", devices=[make_drum_rack(())])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())

        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonPress(name="ENCODER_PUSH"))

        self.assertEqual(bridge.events, [])
        self.assertIsNone(controller.display_value)