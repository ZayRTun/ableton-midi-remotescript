"""Sequencer Steps view core tests for F1HidMain (ticket 29).

Covers the 64-step 4x16 grid and pages, S1-S4 page selection, S1+encoder
loop length and pending-loop inheritance, S3/S4+encoder Drum page jumps,
auto-follow (SIZE tap, page transitions, lock while a step is held,
manual-off), playhead wrap/loop origin, draft/commit step pad toggling,
single undo groups, empty clip creation once, direct K1-K4 relative step
parameters (no jump), encoder Pitch / Drum voice selection, live F1-F4
device controls, TYPE+S preset-parameter arming and S1-S4 presets, SIZE+pads
batch toggle, outside-loop steps, pad colours/priorities/red record state,
display transients/idle/error codes, failure/guard paths, layer validation
and the page-copy seam.
"""

import unittest

from F1HidMain import (
    device_layer,
    mixer_layer,
    sequencer_layer,
    session_layer,
)
from F1HidMain.backend import STEP_BEATS, LomLiveBackend, TrackMode
from F1HidMain.controller import (
    ERROR_CODE_BRIDGE,
    ERROR_CODE_CLIP,
    ERROR_CODE_PARAMETER,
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
from F1HidMain.feedback import LedState, PadColour
from F1HidMain.layers import (
    RESERVED,
    declarations_from_modules,
    layer_problems,
    validate_layers,
)
from F1HidMain.palette import (
    STEP_MATCHED_RGB,
    STEP_OTHER_DIM_BLUE_RGB,
    STEP_OUTSIDE_LOOP_RGB,
    STEP_PLAYHEAD_RGB,
    STEP_RECORD_RGB,
    WHITE_RGB,
)
from F1HidMain.sequencer_state import (
    EMPTY_DRUM_PAD_MESSAGE,
    MISSING_BRIDGE_MESSAGE,
    PickerMode,
)
from F1HidMain.sequencer_steps import (
    AUDIO_CLIP_MESSAGE,
    CLIP_CREATE_FAILED_MESSAGE,
    COPY_NOTHING_MESSAGE,
    LOOP_WRITE_FAILED_MESSAGE,
    MULTI_STEP_EDIT_MESSAGE,
    NON_MIDI_CLIP_MESSAGE,
    NO_TARGET_CLIP_MESSAGE,
    STEP_EDIT_FAILED_MESSAGE,
    STEP_PARAMETER_NO_TARGET_MESSAGE,
    PRESET_ASSIGNMENT_BY_BUTTON,
)
from F1HidMain.settings import SettingsStore
from F1HidMain.step_editing import StepParameter
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import (
    FakeDevice,
    FakeDeviceParameter,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge


def make_melodic_song(parameters=8, clip_length=None, notes=None):
    params = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(parameters)
    ]
    device = FakeDevice(name="Drift", parameters=params)
    track = FakeTrack(name="Synth", devices=[device], clip_slots_count=1)
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=0,
        scale_name="Major",
        scale_intervals=(0, 2, 4, 5, 7, 9, 11),
        scale_catalog=[
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Minor", [0, 2, 3, 5, 7, 8, 10]),
        ],
    )
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes(
                {"notes": list(notes)}
            )
    return song, track, device, params


def make_drum_song(populated=(36, 38), clip_length=None, notes=None):
    rack = make_drum_rack(populated)
    track = FakeTrack(name="Drums", devices=[rack], clip_slots_count=1)
    song = FakeSong(tracks=[track])
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes(
                {"notes": list(notes)}
            )
    return song, track, rack


def note(pitch, start, duration=0.25, velocity=100):
    return {
        "pitch": pitch,
        "start_time": start,
        "duration": duration,
        "velocity": velocity,
    }


class StepsTestCase(unittest.TestCase):
    def make_controller(self, song=None, with_bridge=True, clock=None,
                        backend=None):
        if song is None:
            song = make_melodic_song()[0]
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock()
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        # Fixed-velocity fixtures: Steps humanization variation is covered
        # by tests/test_f1hidmain_humanization_steps.py with seeded RNG.
        self.settings = SettingsStore(path=None)
        self.settings.set("VEL", 0)
        self.settings.set("TILT", 0)
        self.settings.set("STRM", 0)
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
            settings=self.settings,
        )
        self.bridge = None
        if with_bridge:
            self.bridge = FakeNoteBridge()
            self.controller.set_bridge(self.bridge)
        return self.controller

    @property
    def steps(self):
        return self.controller._handlers["SEQUENCER"]._steps

    @property
    def engine(self):
        return self.controller._handlers["SEQUENCER"]._model

    def enter_steps(self, clear=False):
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=3))
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.controller.handle(ButtonPress(name="BROWSE"))
        self.controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(self.controller.active_layer, "SEQUENCER")
        if clear:
            self.surface.statuses.clear()
            self.surface.displays.clear()

    def tap(self, name):
        self.controller.handle(ButtonPress(name=name))
        self.controller.handle(ButtonRelease(name=name))

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def pad_press(self, hardware_index):
        self.controller.handle(PadPress(index=hardware_index))

    def pad_release(self, hardware_index):
        self.controller.handle(PadRelease(index=hardware_index))

    def pad_tap(self, hardware_index):
        self.pad_press(hardware_index)
        self.pad_release(hardware_index)

    def encoder(self, delta):
        self.controller.handle(EncoderDelta(delta=delta))

    def knob(self, index, cc):
        self.controller.handle(
            KnobValue(index=index, value=int(cc) << 7)
        )

    def fader(self, index, cc):
        self.controller.handle(
            FaderValue(index=index, value=int(cc) << 7)
        )

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def last_display(self):
        return self.surface.last_display()

    def display_pair(self):
        display = self.last_display()
        return None if display is None else display[:2]

    def arm_preset_parameter(self, s_name):
        self.press("TYPE")
        self.press(s_name)
        self.release(s_name)
        self.release("TYPE")

    def settle_display(self):
        self.clock.advance(2.1)
        self.controller.tick()

    def playhead_pulses(self):
        """Helper playhead pulses (yellow) currently recorded by the fake."""
        return [
            pulse
            for pulse in self.surface.flash_pulses
            if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
        ]

    def clip_notes(self, track, slot_index=0):
        slot = track.clip_slots[slot_index]
        return list(slot.clip.notes) if slot.has_clip else []


# ---------------------------------------------------------------------------
# Grid, pages, display and status
# ---------------------------------------------------------------------------


class StepsGridPageTests(StepsTestCase):
    def test_enter_steps_shows_st_then_page_idle_and_pads_off(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()

        self.assertEqual(self.display_pair(), ("S", "t"))
        self.assertEqual(self.last_status(), "F1: Steps view")
        self.assertTrue(self.surface.is_bright("BROWSE"))
        for index in range(16):
            self.assertEqual(
                self.surface.pad_colours[index], PadColour.OFF
            )
        self.assertTrue(self.surface.is_off("TYPE"))
        self.assertTrue(self.surface.is_off("SIZE"))

        self.settle_display()
        self.assertEqual(self.display_pair(), ("0", "1"))

    def test_s_buttons_select_pages_and_show_page_status(self):
        song, track, device, params = make_melodic_song(clip_length=12.0)
        self.make_controller(song=song)
        self.enter_steps()

        # S2 is not a modifier: selects page 2 on press.
        self.press("S2")
        self.assertEqual(self.steps.step_page, 2)
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertIn("Page 2/4 — steps 17-32", self.last_status())
        self.release("S2")

        # S1/S3/S4 are modifiers: page selects on release unless consumed.
        self.press("S3")
        self.assertEqual(self.steps.step_page, 2)
        # Held S button is bright in bottom LED feedback.
        self.assertEqual(
            self.surface.bottom_leds[3],
            (LedState.BRIGHT, LedState.BRIGHT),
        )
        self.release("S3")
        self.assertEqual(self.steps.step_page, 3)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(
            self.surface.bottom_leds[3],
            (LedState.OFF, LedState.OFF),
        )
        self.assertIn("Page 3/4 — steps 33-48", self.last_status())

        self.tap("S4")
        self.assertEqual(self.steps.step_page, 4)
        self.assertIn("Page 4/4 — steps 49-64", self.last_status())
        self.tap("S1")
        self.assertEqual(self.steps.step_page, 1)
        self.assertIn("Page 1/4 — steps 1-16", self.last_status())

    def test_page_persists_across_browse_and_track_clip_changes(self):
        song, track, device, params = make_melodic_song(clip_length=12.0)
        other_track = FakeTrack(
            name="Other",
            devices=[FakeDevice("Drift")],
            clip_slots_count=1,
        )
        song.tracks.append(other_track)
        other_track.clip_slots[0].create_clip(12.0)
        self.make_controller(song=song)
        self.enter_steps()

        self.tap("S3")
        self.assertEqual(self.steps.step_page, 3)
        # Steps -> Keys -> Steps.
        self.tap("BROWSE")
        self.assertEqual(
            self.controller._handlers["SEQUENCER"].mode, "KEYS"
        )
        self.tap("BROWSE")
        self.assertEqual(self.steps.step_page, 3)
        # Track change + Refresh.
        song.select_track(other_track)
        self.controller.handle(Refresh())
        self.assertEqual(self.steps.step_page, 3)

    def test_pads_map_top_left_row_major_to_steps_1_to_16(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()

        # Hardware pad 0 (top-left) = step 1 at beat 0; pad 15 = step 16.
        self.pad_tap(0)
        self.pad_tap(15)
        notes = [
            (n.pitch, round(n.start_time, 3))
            for n in self.clip_notes(track)
        ]
        self.assertEqual(notes, [(60, 0.0), (60, 3.75)])
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        self.assertEqual(
            self.surface.pad_colours[15], PadColour.STEP_MATCHED
        )

    def test_steps_pad_presses_are_silent(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        self.bridge.events.clear()
        self.pad_press(0)
        self.pad_release(0)
        self.assertEqual(self.bridge.events, [])


# ---------------------------------------------------------------------------
# Loop length and pending loop
# ---------------------------------------------------------------------------


class StepsLoopLengthTests(StepsTestCase):
    def test_s1_encoder_sets_clip_loop_length_clamped_keeps_page(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        self.tap("S2")
        self.assertEqual(self.steps.step_page, 2)
        self.press("S1")
        self.encoder(-1)
        self.assertEqual(self.steps.sequence_steps, 16)
        self.assertEqual(clip.length, 4.0)
        self.assertEqual(self.last_display()[:2], ("1", "6"))

        self.encoder(1)
        self.assertEqual(self.steps.sequence_steps, 32)
        self.assertEqual(clip.loop_end, 8.0)
        self.assertEqual(clip.end_marker, 8.0)
        self.assertTrue(clip.looping)
        self.assertEqual(self.last_display()[:2], ("3", "2"))
        self.assertIn(
            "Loop length 32 steps (2 bars) — clip", self.last_status()
        )
        # Held S1 stays bright while adjusting loop length.
        self.assertEqual(
            self.surface.bottom_leds[1],
            (LedState.BRIGHT, LedState.BRIGHT),
        )
        # Display stays held past the transient timeout.
        self.clock.advance(3.0)
        self.controller.tick()
        self.assertEqual(self.last_display()[:2], ("3", "2"))

        self.encoder(1)
        self.encoder(1)
        self.assertEqual(self.steps.sequence_steps, 64)
        self.assertEqual(clip.length, 16.0)
        self.encoder(1)
        self.assertEqual(self.steps.sequence_steps, 64)
        self.encoder(-10)
        self.assertEqual(self.steps.sequence_steps, 16)
        self.release("S1")

        # Selected page stays 2; release does not page-select page 1.
        self.assertEqual(self.steps.step_page, 2)
        self.controller.tick()
        self.assertEqual(self.last_display()[:2], ("0", "2"))
        self.assertEqual(
            self.surface.bottom_leds[1],
            (LedState.OFF, LedState.OFF),
        )

    def test_pending_loop_length_inherited_by_new_clip(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]
        self.assertFalse(slot.has_clip)

        self.press("S1")
        self.encoder(1)
        self.encoder(1)
        self.release("S1")
        self.assertEqual(self.steps.sequence_steps, 48)
        self.assertEqual(
            self.steps.pending_loop_beats, 12.0
        )
        self.assertIn("pending clip", self.last_status())
        self.assertFalse(slot.has_clip)

        self.pad_tap(0)
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 12.0)
        self.assertEqual(self.steps.sequence_steps, 48)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in slot.clip.notes],
            [(60, 0.0)],
        )

    def test_session_created_one_bar_clip_does_not_inherit_pending_loop(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        self.press("S1")
        self.encoder(1)
        self.encoder(1)
        self.release("S1")
        self.assertEqual(self.steps.working_loop_steps, 48)
        # Create a 1-bar clip through the Session grid backend path.
        self.assertTrue(self.backend.create_session_clip(0, 0, 4.0))
        self.assertEqual(track.clip_slots[0].clip.length, 4.0)
        self.controller.tick()
        self.assertEqual(track.clip_slots[0].clip.length, 4.0)
        self.assertEqual(self.steps.sequence_steps, 16)

    def test_external_loop_change_refreshes_on_tick(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        clip.loop_end = 8.0
        clip.end_marker = 8.0
        self.controller.tick()
        self.assertEqual(self.steps.sequence_steps, 32)

    def test_loop_write_failure_reports_error_code_91(self):
        class FailLoop(LomLiveBackend):
            def set_selected_clip_loop_length(self, length):
                return False

        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song, backend=FailLoop(song))
        self.enter_steps()
        self.settle_display()
        self.press("S1")
        self.encoder(1)
        self.release("S1")
        self.assertIn(LOOP_WRITE_FAILED_MESSAGE, self.logs)
        self.assertEqual(self.last_status(), LOOP_WRITE_FAILED_MESSAGE)
        self.assertEqual(self.steps.sequence_steps, 16)
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_PARAMETER)


# ---------------------------------------------------------------------------
# Auto-follow, playhead, playhead lock
# ---------------------------------------------------------------------------


class StepsAutoFollowPlayheadTests(StepsTestCase):
    def start_playback(self, song, track, clip, position):
        song.is_playing = True
        track.clip_slots[0].is_playing = True
        track.playing_slot_index = 0
        clip.playing_position = float(position)

    def test_size_tap_toggles_auto_follow_and_confirm(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()
        self.assertFalse(self.steps.auto_follow)

        self.press("SIZE")
        self.assertFalse(self.steps.auto_follow)
        self.release("SIZE")
        self.assertTrue(self.steps.auto_follow)
        self.assertEqual(self.last_status(), "F1: Auto-follow ON")
        self.assertEqual(self.last_display()[:2], ("0", "1"))

        self.tap("SIZE")
        self.assertFalse(self.steps.auto_follow)
        self.assertEqual(self.last_status(), "F1: Auto-follow OFF")

    def test_auto_follow_follows_page_transitions_only(self):
        song, track, device, params = make_melodic_song(clip_length=16.0)
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.tap("SIZE")
        self.start_playback(song, track, clip, 0.0)
        self.controller.tick()
        self.assertEqual(self.steps.step_page, 1)
        self.assertEqual(self.steps.playhead_step, 1)
        self.assertEqual(
            self.surface.bottom_leds[1],
            (LedState.BRIGHT, LedState.BRIGHT),
        )

        # Same page movement never changes the selected page.
        clip.playing_position = 2.0
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 9)
        self.assertEqual(self.steps.step_page, 1)

        clip.playing_position = 4.25  # step 18 -> page 2
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 18)
        self.assertEqual(self.steps.step_page, 2)
        self.assertEqual(
            self.surface.bottom_leds[2],
            (LedState.BRIGHT, LedState.BRIGHT),
        )
        # Step 18 is local pad 1 on page 2; its yellow pulse is scheduled.
        self.assertIn(1, {pulse[0] for pulse in self.playhead_pulses()})

        clip.playing_position = 8.25  # step 34 -> page 3
        self.controller.tick()
        self.assertEqual(self.steps.step_page, 3)

    def test_manual_page_tap_turns_auto_follow_off(self):
        song, track, device, params = make_melodic_song(clip_length=12.0)
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.tap("SIZE")
        self.assertTrue(self.steps.auto_follow)

        self.tap("S2")
        self.assertFalse(self.steps.auto_follow)
        self.assertEqual(self.steps.step_page, 2)
        self.assertIn("auto-follow OFF", self.last_status())

        self.start_playback(song, track, clip, 8.25)  # step 34 page 3
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 34)
        self.assertEqual(self.steps.step_page, 2)

    def test_auto_follow_locks_while_step_held_then_catches_up(self):
        song, track, device, params = make_melodic_song(clip_length=8.0)
        clip = track.clip_slots[0].clip
        clip.add_new_notes({"notes": [note(60, 0.0)]})
        self.make_controller(song=song)
        self.enter_steps()
        self.tap("SIZE")
        self.assertEqual(self.steps.sequence_steps, 32)

        self.pad_press(0)
        self.assertEqual(self.steps.held_step_index, 0)
        self.start_playback(song, track, clip, 5.0)  # step 21 page 2
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 21)
        self.assertEqual(self.steps.step_page, 1)
        self.assertEqual(self.steps.held_step_index, 0)

        # Draft remains editable at its original global step.
        self.knob(0, 105)  # K1 position -> velocity 105
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [105]
        )
        self.pad_release(0)
        self.assertEqual(
            [n.velocity for n in self.clip_notes(track)], [105]
        )
        self.controller.tick()
        self.assertEqual(self.steps.step_page, 2)

    def test_playhead_wraps_at_loop_length_and_respects_loop_origin(self):
        song, track, device, params = make_melodic_song(clip_length=8.0)
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.assertEqual(self.steps.sequence_steps, 32)
        self.start_playback(song, track, clip, 0.0)

        cases = [
            (0.0, 1),
            (0.25, 2),
            (4.0, 17),
            (7.75, 32),
            (8.0, 1),
            (8.25, 2),
        ]
        for position, expected in cases:
            with self.subTest(position=position):
                clip.playing_position = position
                self.controller.tick()
                self.assertEqual(self.steps.playhead_step, expected)

        # Loop origin subtracts loop_start.
        clip.loop_start = 1.0
        clip.loop_end = 5.0
        clip.end_marker = 5.0
        clip.playing_position = 1.25
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 2)
        # Not looping uses start_marker.
        clip.looping = False
        clip.start_marker = 1.0
        clip.end_marker = 5.0
        clip.loop_start = 0.0
        clip.loop_end = 4.0
        clip.playing_position = 1.5
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 3)

        # Stopped playback clears the playhead and running S page LED.
        # Loop length is 16 steps (4 beats) and start_marker is 1.0, so
        # 5.25 - 1.0 = 4.25 wraps to step 2.
        clip.playing_position = 5.25
        self.controller.tick()
        self.assertEqual(self.steps.playhead_step, 2)
        self.assertEqual(self.steps.sequence_steps, 16)
        self.assertIn(1, {pulse[0] for pulse in self.playhead_pulses()})
        self.assertEqual(
            self.surface.bottom_leds[1],
            (LedState.BRIGHT, LedState.BRIGHT),
        )
        song.stop_playing()
        self.controller.tick()
        self.assertIsNone(self.steps.playhead_step)
        self.assertEqual(self.playhead_pulses(), [])
        self.assertGreaterEqual(self.surface.flash_pulse_clears, 1)
        for index in (1, 2, 3, 4):
            self.assertEqual(
                self.surface.bottom_leds[index],
                (LedState.OFF, LedState.OFF),
            )

    def test_playhead_renders_on_page_and_does_not_show_on_display(self):
        song, track, device, params = make_melodic_song(
            clip_length=8.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.settle_display()
        self.start_playback(song, track, clip, 0.0)
        self.controller.tick()
        # Step 1 pulses yellow on pad 0; the base frame keeps the content
        # colour and the display shows the page, never the playhead.
        self.assertIn(0, {pulse[0] for pulse in self.playhead_pulses()})
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        self.assertEqual(self.display_pair(), ("0", "1"))

        # Playhead on page 2 pulses pad 1 there; page 1 pads get nothing.
        self.tap("S2")
        clip.playing_position = 4.25
        self.controller.tick()
        self.assertEqual(self.steps.step_page, 2)
        self.assertIn(1, {pulse[0] for pulse in self.playhead_pulses()})
        self.assertNotIn(
            0, {pulse[0] for pulse in self.playhead_pulses()}
        )
        self.assertEqual(self.last_display()[:2], ("0", "2"))

    def test_playhead_priority_and_held_step_precedence(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.start_playback(song, track, clip, 0.0)
        self.controller.tick()
        # The yellow playhead pulse overlays the occupied active-green pad.
        self.assertIn(0, {pulse[0] for pulse in self.playhead_pulses()})
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        # Holding the step shows white; the pulse stays queued and the
        # helper's white guard keeps the pad white while it is active.
        self.pad_press(0)
        self.assertEqual(self.surface.pad_colours[0], PadColour.WHITE)
        self.assertIn(0, {pulse[0] for pulse in self.playhead_pulses()})
        self.knob(0, 100)  # knob movement counts as interaction (no clear)
        self.pad_release(0)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        # After moving the playhead, the pulse targets the next pad and
        # the vacated pad keeps its content colour.
        clip.playing_position = 0.25
        self.controller.tick()
        self.assertIn(1, {pulse[0] for pulse in self.playhead_pulses()})
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )


# ---------------------------------------------------------------------------
# Draft/commit toggle semantics
# ---------------------------------------------------------------------------


class StepsDraftCommitTests(StepsTestCase):
    def test_empty_step_press_drafts_and_release_creates_clip_once(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]
        song.clear_undo_log()
        self.assertFalse(slot.has_clip)

        self.pad_press(2)
        self.assertFalse(slot.has_clip)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in self.steps.held_step_notes
            ],
            [(60, 0.5, 0.25, 100)],
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.WHITE
        )
        self.assertEqual(song.undo_groups, [])

        self.pad_release(2)
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in slot.clip.notes
            ],
            [(60, 0.5, 0.25, 100)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["create_clip", "add_notes"],
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.STEP_MATCHED
        )
        self.assertEqual(
            self.last_status(),
            "F1: Step 3 added — REVERSE to restore",
        )
        self.assertFalse(
            any(m.startswith("F1HidMain:") for m in self.surface.statuses)
        )

    def test_occupied_step_press_captures_and_release_clears_one_undo(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0,
            notes=[note(60, 0.0, 0.5, 77), note(64, 0.0, 0.5, 88)],
        )
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]
        clip = slot.clip
        song.clear_undo_log()

        self.pad_press(0)
        # No Live writes on press; both event notes captured as draft.
        self.assertEqual([n.pitch for n in clip.notes], [60, 64])
        self.assertEqual(
            [(n.pitch, n.velocity) for n in self.steps.held_step_notes],
            [(60, 77), (64, 88)],
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.WHITE
        )
        self.assertEqual(song.undo_groups, [])

        self.pad_release(0)
        self.assertEqual(clip.notes, [])
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            self.last_status(),
            "F1: Step 1 cleared — REVERSE to restore",
        )
        self.assertEqual(self.surface.pad_colours[0], PadColour.OFF)

    def test_occupied_edit_commits_once_on_release_with_update_notes(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        song.clear_undo_log()
        update_calls = []
        original_update = self.backend.update_clip_notes

        def spy(updates, tolerance):
            update_calls.append(list(updates))
            return original_update(updates, tolerance)

        self.backend.update_clip_notes = spy

        self.pad_press(0)
        self.knob(0, 101)  # absolute K1 position -> velocity 101
        self.assertEqual([n.velocity for n in self.steps.held_step_notes], [101])
        self.assertEqual([n.velocity for n in clip.notes], [100])
        self.assertEqual(update_calls, [])
        self.assertEqual(self.surface.pad_colours[0], PadColour.WHITE)

        self.pad_release(0)
        self.assertEqual([n.velocity for n in clip.notes], [101])
        self.assertEqual(len(update_calls), 1)
        self.assertEqual(len(update_calls[0]), 1)
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["update_notes"],
        )
        self.assertEqual(self.surface.pad_colours[0], PadColour.STEP_MATCHED)

    def test_empty_step_press_edit_release_creates_and_adds_edited_note(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]
        song.clear_undo_log()

        self.pad_press(0)
        self.knob(0, 104)  # K1 position -> velocity 104
        self.knob(1, 73)  # K2 position -> gate 2 steps
        self.assertFalse(slot.has_clip)
        self.assertEqual(
            [(n.velocity, n.duration) for n in self.steps.held_step_notes],
            [(104, 0.5)],
        )
        self.pad_release(0)
        self.assertTrue(slot.has_clip)
        self.assertEqual(
            [(n.pitch, n.velocity, n.duration) for n in slot.clip.notes],
            [(60, 104, 0.5)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["create_clip", "add_notes"],
        )

    def test_occupied_release_after_control_interaction_keeps_note(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0, 0.25, 100)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        # A shared button press (SYNC) marks the held step interacted.
        self.pad_press(0)
        self.press("SYNC")
        self.release("SYNC")
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(60, 100)]
        )
        self.song.stop_playing()

        # A knob first-touch seed also counts as interaction (no clear).
        self.pad_press(0)
        self.knob(0, 90)
        self.pad_release(0)
        self.assertEqual([n.pitch for n in clip.notes], [60])

    def test_release_after_preset_commits_and_failed_update_keeps_original(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        def fail(updates, tolerance):
            raise RuntimeError("update failed")

        self.backend.update_clip_notes = fail
        self.pad_press(0)
        self.press("S2")
        self.release("S2")  # default armed Velocity -> 64
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [64]
        )
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(60, 100)]
        )
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, self.surface.statuses)

    def test_external_note_change_while_held_fails_without_writing(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        self.pad_press(0)
        self.knob(0, 64)
        self.knob(0, 65)
        clip.notes[0].pitch = 65
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(65, 100)]
        )
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, self.surface.statuses)

    def test_context_change_while_holding_discards_draft_without_write(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        other = FakeTrack(
            name="Other", devices=[FakeDevice("Drift")], clip_slots_count=1
        )
        song.tracks.append(other)
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        self.pad_press(0)
        self.knob(0, 106)  # draft velocity 106
        self.assertEqual(
            [n.velocity for n in self.steps.held_step_notes], [106]
        )
        song.select_track(other)
        self.controller.handle(Refresh())
        self.assertIsNone(self.steps.held_step_index)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(60, 100)]
        )

        # Track change detected on tick also discards without writing.
        song.select_track(track)
        self.controller.handle(Refresh())
        self.pad_press(0)
        self.knob(0, 106)
        song.select_track(other)
        self.controller.tick()
        self.assertIsNone(self.steps.held_step_index)
        self.assertEqual([n.velocity for n in clip.notes], [100])

    def test_clear_failure_keeps_notes_and_reports_error(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        def fail(note_ids):
            raise RuntimeError("remove failed")

        clip.remove_notes_by_id = fail
        self.pad_press(0)
        self.pad_release(0)
        self.assertEqual([n.pitch for n in clip.notes], [60])
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )


# ---------------------------------------------------------------------------
# Direct K1-K4 parameters, absolute knob positions, presets
# ---------------------------------------------------------------------------


class StepsDirectParameterTests(StepsTestCase):
    def test_k1_to_k4_edit_velocity_gate_nudge_ratchet_absolute(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        # K1 Velocity: knob position directly selects velocity.
        self.pad_press(0)
        self.knob(0, 101)
        self.assertEqual([n.velocity for n in self.steps.held_step_notes], [101])
        self.assertEqual([n.velocity for n in clip.notes], [100])
        self.assertEqual(self.last_display()[:4], ("0", "1", False, True))
        self.assertIn("Step 1 Velocity 101", self.last_status())
        self.pad_release(0)
        self.assertEqual([n.velocity for n in clip.notes], [101])

        # K2 Gate: absolute position, 1 step at the center detent.
        self.pad_press(0)
        self.knob(1, 64)
        self.assertEqual(
            [n.duration for n in self.steps.held_step_notes], [0.25]
        )
        self.knob(1, 73)  # right-side 2-step bucket
        self.assertEqual(
            [n.duration for n in self.steps.held_step_notes], [0.5]
        )
        self.assertEqual(self.last_display()[:2], ("0", "2"))
        self.assertIn("Gate 2 steps", self.last_status())
        self.pad_release(0)
        self.assertEqual([n.duration for n in clip.notes], [0.5])

        # K3 Nudge: knob position selects 0-99% across the full turn.
        self.pad_press(0)
        self.knob(2, 42)  # 33%
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].start_time, 0.25 * 0.33, places=4
        )
        self.assertEqual(self.last_display()[:2], ("3", "3"))
        self.assertIn("Nudge 33%", self.last_status())
        self.pad_release(0)
        self.assertAlmostEqual(clip.notes[0].start_time, 0.25 * 0.33, places=4)

        # K4 Ratchet: knob position selects 1-4 across the full turn.
        self.pad_press(0)
        self.knob(3, 50)  # second quarter -> 2 hits
        carried = self.steps.held_step_notes
        self.assertEqual(len(carried), 2)
        self.assertEqual(self.last_display()[:2], ("0", "2"))
        self.assertIn("Ratchet 2x", self.last_status())
        self.pad_release(0)
        self.assertEqual(len(clip.notes), 2)
        self.assertEqual([n.pitch for n in clip.notes], [60, 60])
        self.assertGreater(clip.notes[0].velocity, clip.notes[1].velocity)

    def test_held_step_knobs_are_absolute_by_knob_position(self):
        # Regression: the knob position itself selects the value. The same
        # K2 position gives the same gate on steps with different starting
        # gates, and holding a pad changes nothing until the knob moves.
        song, track, device, params = make_melodic_song(
            clip_length=4.0,
            notes=[
                note(60, 0.0, duration=0.25),
                note(64, 0.25, duration=1.0),
            ],
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        # Holding a step does not change it before the knob moves.
        self.pad_press(0)
        self.assertEqual(
            [n.duration for n in self.steps.held_step_notes], [0.25]
        )
        self.knob(1, 73)  # absolute 2-step position
        self.assertEqual(
            [n.duration for n in self.steps.held_step_notes], [0.5]
        )
        self.pad_release(0)

        self.pad_press(1)
        self.assertEqual(
            [n.duration for n in self.steps.held_step_notes], [1.0]
        )
        self.knob(1, 73)  # same position -> 2 steps, not 4 + 1
        self.assertEqual(
            [n.duration for n in self.steps.held_step_notes], [0.5]
        )
        self.pad_release(1)
        self.assertEqual(
            [round(n.duration, 6) for n in clip.notes], [0.5, 0.5]
        )

        # K2 layout: left end 25, center detent 1 step, right end Slide.
        self.pad_press(0)
        self.knob(1, 0)
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.0625
        )
        self.assertEqual(self.last_display()[:2], ("2", "5"))
        self.assertIn("Gate 1/64", self.last_status())
        self.knob(1, 64)
        self.assertEqual(self.steps.held_step_notes[0].duration, 0.25)
        self.knob(1, 65)  # still inside the 1-step detent band
        self.assertEqual(self.steps.held_step_notes[0].duration, 0.25)
        self.knob(1, 127)
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.375
        )
        self.assertEqual(self.last_display()[:4], ("2", "7", False, True))
        self.assertIn("Gate Slide", self.last_status())
        self.pad_release(0)

        # K4 Ratchet spreads 1-4 evenly across the full turn.
        self.pad_press(0)
        self.knob(3, 0)
        self.assertEqual(len(self.steps.held_step_notes), 1)
        self.knob(3, 50)
        self.assertEqual(len(self.steps.held_step_notes), 2)
        self.knob(3, 80)
        self.assertEqual(len(self.steps.held_step_notes), 3)
        self.knob(3, 127)
        self.assertEqual(len(self.steps.held_step_notes), 4)
        self.pad_release(0)

    def test_gate_substeps_25_50_75_and_center_detent(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        self.pad_press(0)
        self.knob(1, 0)  # left end -> 25
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.0625
        )
        self.assertEqual(self.last_display()[:2], ("2", "5"))
        self.assertIn("Gate 1/64", self.last_status())
        self.knob(1, 30)  # left middle -> 50
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.125
        )
        self.assertEqual(self.last_display()[:2], ("5", "0"))
        self.assertIn("Gate 1/32", self.last_status())
        self.knob(1, 50)  # left side -> 75
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.1875
        )
        self.assertEqual(self.last_display()[:2], ("7", "5"))
        self.assertIn("Gate 3/4 step", self.last_status())
        self.knob(1, 64)  # center detent -> 1 step
        self.assertEqual(self.steps.held_step_notes[0].duration, 0.25)
        self.knob(1, 122)  # right side -> 16 steps
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 4.0
        )
        self.assertEqual(self.last_display()[:2], ("1", "6"))
        self.knob(1, 127)  # right end -> Slide (Melodic Notes)
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.375
        )
        self.assertEqual(self.last_display()[:4], ("2", "7", False, True))
        self.pad_release(0)
        self.assertAlmostEqual(clip.notes[0].duration, 0.375)

    def test_gate_slide_only_melodic_notes_chords_and_drum_clamp_16(self):
        # Melodic Notes allows Slide at K2's right end.
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.knob(1, 122)  # right side -> 16 steps
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 4.0
        )
        self.assertEqual(self.last_display()[:2], ("1", "6"))
        self.knob(1, 127)  # right end -> Slide
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 0.375
        )
        self.assertEqual(self.last_display()[:4], ("2", "7", False, True))
        self.assertIn("Gate Slide", self.last_status())
        self.pad_release(0)
        self.assertAlmostEqual(track.clip_slots[0].clip.notes[0].duration, 0.375)

        # Chords: keyboard picker Chords then Steps -> Gate stops at 16 steps.
        song, track, device, params = make_melodic_song(
            clip_length=4.0,
            notes=[
                note(60, 0.0),
                note(64, 0.0),
                note(67, 0.0),
            ],
        )
        self.make_controller(song=song)
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=3))
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.tap("TYPE")  # Chords picker in Keys
        self.assertEqual(
            self.controller._handlers["SEQUENCER"]._model.picker_mode,
            PickerMode.CHORDS,
        )
        self.tap("BROWSE")  # Steps
        self.assertEqual(
            self.controller._handlers["SEQUENCER"].mode, "STEPS"
        )
        self.pad_press(0)
        self.knob(1, 127)  # right end stops at 16 steps
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 4.0
        )
        self.assertEqual(self.last_display()[:2], ("1", "6"))
        self.pad_release(0)
        self.assertFalse(
            any(
                abs(n.duration - 0.375) < 1e-6
                for n in track.clip_slots[0].clip.notes
            )
        )

        # Drum: Gate clamps at 16 as well.
        song, track, rack = make_drum_song(
            clip_length=4.0, notes=[note(36, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.knob(1, 127)  # right end stops at 16 steps
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 4.0
        )
        self.assertEqual(self.last_display()[:2], ("1", "6"))
        self.pad_release(0)

    def test_type_s_arms_presets_without_pitch_and_persists(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()
        self.tap("BROWSE")
        self.assertEqual(
            self.controller._handlers["SEQUENCER"].mode, "KEYS"
        )
        # Keys TYPE tap toggles Chords; switch back to Steps resetting check.
        self.tap("BROWSE")
        self.assertEqual(
            self.engine.picker_mode, PickerMode.NOTES
        )
        self.assertEqual(
            self.steps.armed_step_parameter, StepParameter.VELOCITY
        )
        # TYPE tap alone is a no-op in Steps (no overlay/picker toggle).
        self.surface.statuses.clear()
        self.surface.displays.clear()
        before = self.controller.display_value
        self.tap("TYPE")
        self.assertEqual(self.engine.picker_mode, PickerMode.NOTES)
        self.assertFalse(self.controller._handlers["SEQUENCER"]._keys.overlay_active)
        self.assertEqual(self.surface.statuses, [])
        self.assertEqual(self.controller.display_value, before)
        self.assertNotIn(StepParameter.PITCH, PRESET_ASSIGNMENT_BY_BUTTON.values())

        # TYPE+S2 arms Gate; S LEDs show armed target bright and others dim.
        self.press("TYPE")
        self.assertEqual(
            self.surface.bottom_leds,
            {
                1: (LedState.BRIGHT, LedState.BRIGHT),
                2: (LedState.DIM, LedState.DIM),
                3: (LedState.DIM, LedState.DIM),
                4: (LedState.DIM, LedState.DIM),
            },
        )
        self.press("S2")
        self.assertEqual(
            self.steps.armed_step_parameter, StepParameter.GATE
        )
        self.assertEqual(
            self.surface.bottom_leds,
            {
                1: (LedState.DIM, LedState.DIM),
                2: (LedState.BRIGHT, LedState.BRIGHT),
                3: (LedState.DIM, LedState.DIM),
                4: (LedState.DIM, LedState.DIM),
            },
        )
        self.assertEqual(self.last_display()[:2], ("0", "2"))
        self.assertEqual(self.last_status(), "F1: Preset parameter — Gate/Length")
        # TYPE+S suppresses S page select and TYPE tap.
        self.assertEqual(self.steps.step_page, 1)
        self.release("S2")
        self.release("TYPE")
        self.assertEqual(
            self.surface.bottom_leds,
            {
                index: (LedState.OFF, LedState.OFF)
                for index in (1, 2, 3, 4)
            },
        )
        # Assignment persists across BROWSE into Keys and back to Steps.
        self.tap("BROWSE")
        self.tap("BROWSE")
        self.assertEqual(
            self.steps.armed_step_parameter, StepParameter.GATE
        )
        # S assignments map exactly to Velocity/Gate/Nudge/Ratchet.
        for button, parameter in (
            ("S1", StepParameter.VELOCITY),
            ("S2", StepParameter.GATE),
            ("S3", StepParameter.NUDGE),
            ("S4", StepParameter.RATCHET),
        ):
            self.arm_preset_parameter(button)
            self.assertEqual(
                self.steps.armed_step_parameter, parameter
            )
        self.assertEqual(self.steps.step_page, 1)

    def test_type_s_works_with_step_held_and_does_not_apply_preset(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        self.pad_press(0)
        self.press("TYPE")
        self.press("S3")
        self.release("S3")
        self.release("TYPE")
        self.assertEqual(
            self.steps.armed_step_parameter, StepParameter.NUDGE
        )
        # Draft untouched by assignment; release keeps the note.
        self.assertAlmostEqual(self.steps.held_step_notes[0].start_time, 0.0)
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(60, 100)]
        )

    def test_s_presets_velocity_gate_nudge_ratchet_on_held_step(self):
        # Velocity presets on a fresh held step.
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        self.pad_press(0)
        for index, name in enumerate(("S1", "S2", "S3", "S4")):
            expected = (32, 64, 96, 127)[index]
            self.press(name)
            self.assertEqual(
                [n.velocity for n in self.steps.held_step_notes],
                [expected],
            )
            self.assertEqual(
                [n.velocity for n in clip.notes], [100]
            )
            self.assertEqual(self.controller.display_value, expected)
            self.assertIn("Velocity %d" % expected, self.last_status())
            self.release(name)
        self.assertEqual(self.steps.step_page, 1)
        self.pad_release(0)
        self.assertEqual([n.velocity for n in clip.notes], [127])

        # Gate presets in Melodic Notes: 1/2/4 steps then Slide.
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        self.arm_preset_parameter("S2")
        self.pad_press(0)
        for index, name in enumerate(("S1", "S2", "S3", "S4")):
            expected = (1, 2, 4, 127)[index]
            self.press(name)
            duration = (
                0.375 if expected == 127 else expected * STEP_BEATS
            )
            self.assertAlmostEqual(
                self.steps.held_step_notes[0].duration, duration
            )
            self.assertEqual(self.controller.display_value, expected)
            if expected == 127:
                self.assertIn("Gate Slide", self.last_status())
            else:
                self.assertIn(
                    "Gate %d steps" % expected, self.last_status()
                )
            self.release(name)
        self.pad_release(0)
        self.assertAlmostEqual(clip.notes[0].duration, 0.375)

        # Gate presets in Chords: S4 uses 16 steps.
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0), note(64, 0.0), note(67, 0.0)]
        )
        self.make_controller(song=song)
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=3))
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.tap("TYPE")  # Chords
        self.tap("BROWSE")  # Steps
        self.arm_preset_parameter("S2")
        self.pad_press(0)
        self.press("S4")
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 4.0
        )
        self.assertEqual(self.controller.display_value, 16)
        self.assertIn("Gate 16 steps", self.last_status())
        self.release("S4")
        self.pad_release(0)
        self.assertAlmostEqual(
            track.clip_slots[0].clip.notes[0].duration, 4.0
        )

        # Nudge presets.
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        self.arm_preset_parameter("S3")
        self.pad_press(0)
        for index, name in enumerate(("S1", "S2", "S3", "S4")):
            expected = (0, 33, 66, 99)[index]
            self.press(name)
            self.assertAlmostEqual(
                self.steps.held_step_notes[0].start_time,
                0.25 * expected / 100.0,
                places=4,
            )
            self.assertEqual(self.controller.display_value, expected)
            self.assertIn("Nudge %d%%" % expected, self.last_status())
            self.release(name)
        self.pad_release(0)
        self.assertAlmostEqual(
            clip.notes[0].start_time, 0.25 * 0.99, places=4
        )

        # Ratchet presets 1-4 with velocity ramp.
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0, velocity=100)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        self.arm_preset_parameter("S4")
        self.pad_press(0)
        for index, name in enumerate(("S1", "S2", "S3", "S4")):
            expected = index + 1
            self.press(name)
            self.assertEqual(
                len(self.steps.held_step_notes), expected
            )
            self.assertEqual(self.controller.display_value, expected)
            if expected == 1:
                self.assertIn("Ratchet off", self.last_status())
            else:
                self.assertIn(
                    "Ratchet %dx" % expected, self.last_status()
                )
            self.release(name)
        velocities = [
            n.velocity for n in self.steps.held_step_notes
        ]
        self.assertEqual(velocities, [100, 83, 67, 50])
        self.pad_release(0)
        self.assertEqual(len(clip.notes), 4)
        self.assertEqual(
            [n.velocity for n in clip.notes], [100, 83, 67, 50]
        )


# ---------------------------------------------------------------------------
# Encoder pitch / drum voice / page and device controls
# ---------------------------------------------------------------------------


class StepsEncoderAndDeviceTests(StepsTestCase):
    def test_encoder_pitch_transposes_draft_and_follows_after_commit(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        self.pad_press(0)
        self.encoder(1)
        self.assertEqual(
            [n.pitch for n in self.steps.held_step_notes], [62]
        )
        self.assertEqual([n.pitch for n in clip.notes], [60])
        self.assertEqual(self.controller.display_value, 2)
        self.assertIn("Pitch degree 2", self.last_status())
        # Active selection follows only after successful commit.
        self.assertEqual(
            self.engine.active_selection.notes, (60,)
        )
        self.pad_release(0)
        self.assertEqual([n.pitch for n in clip.notes], [62])
        self.assertEqual(
            self.engine.active_selection.notes, (62,)
        )

    def test_encoder_pitch_edit_on_new_empty_step_commits_pitched_note(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.encoder(1)
        self.assertEqual(
            [n.pitch for n in self.steps.held_step_notes], [62]
        )
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in self.clip_notes(track)],
            [(62, 0.0)],
        )
        self.assertEqual(
            self.engine.active_selection.notes, (62,)
        )

    def test_out_of_scale_pitch_edit_reports_and_keeps_note(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(61, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.encoder(1)
        self.assertEqual(
            [n.pitch for n in self.steps.held_step_notes], [61]
        )
        self.assertIn(
            "pitch unavailable outside scale", self.last_status()
        )
        self.pad_release(0)
        self.assertEqual(
            [n.pitch for n in self.clip_notes(track)], [61]
        )

    def test_drum_encoder_selects_voice_while_step_held(self):
        song, track, rack = make_drum_song(
            populated=(36, 37, 38),
            clip_length=4.0,
            notes=[note(36, 0.0)],
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.assertEqual(self.engine.active_selection.drum_note, 36)

        self.pad_press(0)
        self.assertEqual(
            [n.pitch for n in self.steps.held_step_notes], [36]
        )
        self.encoder(2)  # cycle within page: 36 -> 38 (local pad 3)
        self.assertEqual(self.engine.active_selection.drum_note, 38)
        self.assertEqual(self.last_display()[:2], ("0", "3"))
        self.assertEqual(
            [n.pitch for n in self.steps.held_step_notes], [38]
        )
        self.pad_release(0)
        self.assertEqual(
            sorted((n.pitch, round(n.start_time, 3)) for n in self.clip_notes(track)),
            [(36, 0.0), (38, 0.0)],
        )

    def test_drum_s3_s4_encoder_jumps_pages_and_suppresses_page_select(self):
        song, track, rack = make_drum_song(populated=(36, 52, 68))
        clip = None
        track.clip_slots[0].create_clip(4.0)
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.assertEqual(self.steps.step_page, 1)

        self.press("S4")
        self.encoder(1)
        self.assertEqual(self.engine.drum_window_start, 52)
        self.assertEqual(self.last_display()[:2], ("5", "2"))
        # Repeated encoder turns while S4 stays held keep jumping pages.
        self.encoder(1)
        self.assertEqual(self.engine.drum_window_start, 68)
        self.encoder(1)
        self.assertEqual(self.engine.drum_window_start, 84)
        self.assertEqual(self.last_display()[:2], ("8", "4"))
        self.release("S4")
        self.assertEqual(self.steps.step_page, 1)

        # The page-start override survives transient expiry until next action.
        self.settle_display()
        self.assertEqual(self.last_display()[:2], ("8", "4"))
        # Next within-page encoder turn returns to local pad numbering
        # (selection stayed on local pad 1; +1 moves to local pad 2).
        self.encoder(1)
        self.assertEqual(self.last_display()[:2], ("0", "2"))

    def test_device_faders_live_while_step_held_and_f_step_works(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        # No step held: K1 still controls the context device (value scaling).
        self.knob(0, 63)
        self.knob(0, 127)
        self.assertAlmostEqual(params[0].value, 1.0)

        # Held step: F1 controls device param 5, draft/clip untouched.
        self.pad_press(0)
        self.fader(0, 63)
        self.fader(0, 127)
        self.assertAlmostEqual(params[4].value, 1.0)
        self.assertEqual([n.velocity for n in clip.notes], [100])
        self.assertEqual(self.surface.pad_colours[0], PadColour.WHITE)
        # Interaction (even device-only) prevents clearing on release.
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(60, 100)]
        )

    def test_encoder_push_auditions_selection_and_held_draft(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()
        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [60],
        )

        self.bridge.events.clear()
        self.pad_press(0)
        self.encoder(1)  # draft pitch 62
        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            [event[1] for event in self.bridge.events if event[0] == "short"],
            [62],
        )
        self.pad_release(0)
        self.assertEqual(
            [n.pitch for n in self.clip_notes(track)], [62]
        )

    def test_missing_bridge_audition_code_90_and_clears(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song, with_bridge=False)
        self.enter_steps()
        self.settle_display()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_BRIDGE)
        # Next display action clears the latched error code.
        self.tap("S2")
        self.assertEqual(self.controller.display_value, 2)
        self.assertEqual(self.last_display()[:2], ("0", "2"))

    def test_s1_encoder_push_copy_hook_does_not_audition(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()
        self.bridge.events.clear()
        self.press("S1")
        self.tap("ENCODER_PUSH")
        self.release("S1")
        self.assertEqual(self.bridge.events, [])
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)
        self.assertEqual(self.steps.step_page, 1)


# ---------------------------------------------------------------------------
# Multi-step batch toggle
# ---------------------------------------------------------------------------


class StepsBatchTests(StepsTestCase):
    def test_size_pads_batch_adds_multiple_steps_one_undo_group(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]
        song.clear_undo_log()

        self.press("SIZE")
        self.pad_press(0)
        self.pad_press(2)
        self.pad_press(4)
        for index in (0, 2, 4):
            self.assertEqual(
                self.surface.pad_colours[index], PadColour.WHITE
            )
        self.assertFalse(slot.has_clip)

        self.pad_release(0)
        self.assertFalse(slot.has_clip)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.OFF
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.WHITE
        )
        self.pad_release(2)
        self.assertFalse(slot.has_clip)
        self.pad_release(4)
        self.release("SIZE")

        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in slot.clip.notes],
            [(60, 0.0), (60, 0.5), (60, 1.0)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["create_clip", "add_notes"],
        )
        self.assertEqual(
            self.last_status(),
            "F1: Steps 1, 3, 5 added — REVERSE to restore",
        )
        # SIZE was consumed by the batch pads; it did not toggle auto-follow.
        self.assertFalse(self.steps.auto_follow)
        self.assertEqual(self.steps.step_page, 1)

    def test_batch_mixed_clear_and_add_and_drum_active_voice(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0,
            notes=[note(60, 0.0), note(60, 1.0)],
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        song.clear_undo_log()

        self.press("SIZE")
        self.pad_press(0)  # step 1 clear
        self.pad_press(4)  # step 5 already occupied -> clear too
        self.pad_press(6)  # step 7 add
        self.pad_release(0)
        self.pad_release(4)
        self.pad_release(6)
        self.release("SIZE")
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in clip.notes],
            [(60, 1.5)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            self.last_status(),
            "F1: Steps 1, 5, 7 toggled — REVERSE to restore",
        )

        # Drum batch clears/adds only the active voice hit.
        song, track, rack = make_drum_song(
            populated=(36, 38),
            clip_length=4.0,
            notes=[note(36, 0.0), note(38, 0.0)],
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        self.press("SIZE")
        self.pad_press(0)  # clear active 36 at step 1
        self.pad_press(4)  # add active 36 at step 5
        self.pad_release(0)
        self.pad_release(4)
        self.release("SIZE")
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 3)) for n in clip.notes
            ),
            [(36, 1.0), (38, 0.0)],
        )

    def test_batch_clears_occupied_steps_and_ignores_edits_with_status(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0,
            notes=[note(60, 0.0), note(60, 0.5)],
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        params_before = params[4].value

        self.press("SIZE")
        self.pad_press(0)
        self.pad_press(2)
        self.surface.statuses.clear()
        self.encoder(1)
        self.assertEqual(self.last_status(), MULTI_STEP_EDIT_MESSAGE)
        self.encoder(-1)
        self.assertEqual(self.last_status(), MULTI_STEP_EDIT_MESSAGE)
        self.knob(0, 64)
        self.knob(0, 65)
        self.assertEqual(self.last_status(), MULTI_STEP_EDIT_MESSAGE)
        self.fader(0, 64)
        self.fader(0, 100)
        self.assertEqual(self.last_status(), MULTI_STEP_EDIT_MESSAGE)
        self.assertAlmostEqual(params[4].value, params_before)
        self.press("S1")
        self.assertEqual(self.last_status(), MULTI_STEP_EDIT_MESSAGE)
        self.release("S1")
        self.release("SIZE")
        self.press("SIZE")
        self.assertEqual(self.last_status(), MULTI_STEP_EDIT_MESSAGE)
        self.release("SIZE")
        self.assertEqual(len(clip.notes), 2)
        self.assertEqual(self.steps.step_page, 1)
        self.assertFalse(self.steps.auto_follow)

        self.pad_release(0)
        self.assertEqual(len(clip.notes), 2)
        self.pad_release(2)
        self.assertEqual(clip.notes, [])
        self.assertEqual(
            self.last_status(),
            "F1: Steps 1, 3 cleared — REVERSE to restore",
        )

    def test_batch_mixed_failure_restores_cleared_notes(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        original_add = self.backend.add_clip_notes

        def fail_batch(notes):
            notes = list(notes)
            if any(abs(float(n.start_time) - 1.0) < 1e-6 for n in notes):
                return False
            return original_add(notes)

        self.backend.add_clip_notes = fail_batch
        self.press("SIZE")
        self.pad_press(0)
        self.pad_press(4)
        self.pad_release(0)
        self.pad_release(4)
        self.release("SIZE")
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in clip.notes],
            [(60, 0.0)],
        )
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, self.surface.statuses)

    def test_single_edited_step_ignores_second_pad_until_release(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        self.pad_press(0)
        self.knob(0, 104)  # K1 position -> velocity 104
        self.pad_press(2)
        self.pad_release(2)
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(60, 104)]
        )
        self.assertEqual(len(clip.notes), 1)

    def test_batch_empty_clip_create_once_and_add_failure_guard(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]

        self.press("SIZE")
        self.pad_press(0)
        self.pad_press(2)
        self.pad_release(0)
        self.pad_release(2)
        self.release("SIZE")
        self.assertTrue(slot.has_clip)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in slot.clip.notes],
            [(60, 0.0), (60, 0.5)],
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.STEP_MATCHED
        )

        # Single empty-step add failure reports error and leaves no note.
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        track.clip_slots[0].create_clip(4.0)
        clip = track.clip_slots[0].clip

        def fail_add(notes):
            return False

        self.backend.add_clip_notes = fail_add
        self.pad_tap(0)
        self.assertEqual(clip.notes, [])
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, self.surface.statuses)


# ---------------------------------------------------------------------------
# Outside-loop steps and pad colours / record state
# ---------------------------------------------------------------------------


class StepsColoursOutsideLoopTests(StepsTestCase):
    def test_outside_loop_steps_dim_grey_editable_and_status_inactive(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip

        self.tap("S2")
        self.assertEqual(self.steps.step_page, 2)
        self.assertIn("inactive", self.last_status())

        # Empty step 17 adds the active selection; loop length unchanged.
        self.pad_tap(0)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes], [(60, 4.0)]
        )
        self.assertEqual(clip.length, 4.0)
        self.assertGreaterEqual(clip.end_marker, 4.25)
        self.assertEqual(
            self.surface.pad_colours[0],
            PadColour.STEP_OUTSIDE_LOOP,
        )
        self.assertEqual(
            PadColour.STEP_OUTSIDE_LOOP.rgb, STEP_OUTSIDE_LOOP_RGB
        )
        self.assertIn("(inactive)", self.last_status())
        self.assertIn("added", self.last_status())

        # Longer loop turns it into matching bright green; shrinking returns.
        self.press("S1")
        self.encoder(1)
        self.release("S1")
        self.assertEqual(self.steps.sequence_steps, 32)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        self.press("S1")
        self.encoder(-1)
        self.release("S1")
        self.assertEqual(self.steps.sequence_steps, 16)
        self.assertEqual(
            self.surface.pad_colours[0],
            PadColour.STEP_OUTSIDE_LOOP,
        )

        # Inactive presets/parameter edits still work with (inactive) status.
        self.pad_press(0)
        self.press("S2")  # default Velocity 64
        self.assertIn("(inactive)", self.last_status())
        self.release("S2")
        self.pad_release(0)
        self.assertEqual(clip.notes[0].velocity, 64)

        # Toggling inactive step off removes it.
        self.pad_tap(0)
        self.assertEqual(clip.notes, [])
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.OFF
        )

    def test_pad_colours_priorities_and_palette_values(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0,
            notes=[
                note(60, 0.0),   # step 1 active match
                note(64, 0.25),  # step 2 other note
            ],
        )
        self.make_controller(song=song)
        self.enter_steps()

        self.assertEqual(PadColour.WHITE.rgb, WHITE_RGB)
        self.assertEqual(PadColour.STEP_MATCHED.rgb, STEP_MATCHED_RGB)
        self.assertEqual(
            PadColour.STEP_OTHER.rgb, STEP_OTHER_DIM_BLUE_RGB
        )
        self.assertEqual(
            PadColour.STEP_OUTSIDE_LOOP.rgb, STEP_OUTSIDE_LOOP_RGB
        )
        self.assertEqual(
            PadColour.STEP_PLAYHEAD.rgb, STEP_PLAYHEAD_RGB
        )
        self.assertEqual(PadColour.STEP_RECORD.rgb, STEP_RECORD_RGB)

        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.STEP_OTHER
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.OFF
        )
        # Held white overrides active green.
        self.pad_press(0)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.WHITE
        )
        self.pad_release(0)

    def test_drum_colours_active_voice_and_other_hits(self):
        song, track, rack = make_drum_song(
            populated=(36, 38),
            clip_length=4.0,
            notes=[note(36, 0.0), note(38, 0.0), note(38, 0.25)],
        )
        self.make_controller(song=song)
        self.enter_steps()
        # Step 1 has active 36 match (36 present, subset) -> matched green.
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        # Step 2 has only 38 (other voice) -> other dim blue.
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.STEP_OTHER
        )

    def test_red_record_and_queued_state_with_priority(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()

        track.clip_slots[0].is_recording = True
        self.controller.tick()
        for index in range(16):
            self.assertEqual(
                self.surface.pad_colours[index], PadColour.STEP_RECORD
            )
        # Held white overrides red.
        self.pad_press(0)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.WHITE
        )
        self.pad_release(0)
        # Playhead yellow overlays red: every base pad stays red while
        # the playhead pulse targets the current step's pad.
        song.is_playing = True
        track.clip_slots[0].is_playing = True
        clip.playing_position = 0.25
        self.controller.tick()
        self.assertIn(1, {pulse[0] for pulse in self.playhead_pulses()})
        for index in range(16):
            self.assertEqual(
                self.surface.pad_colours[index], PadColour.STEP_RECORD
            )

        # Queued-to-record slot also renders red.
        track.clip_slots[0].is_recording = False
        track.clip_slots[0].is_playing = False
        song.is_playing = False
        track.clip_slots[0].will_record_on_start = True
        self.controller.tick()
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_RECORD
        )


# ---------------------------------------------------------------------------
# Guard/error paths and layer validation
# ---------------------------------------------------------------------------


class StepsGuardErrorTests(StepsTestCase):
    def test_audio_unsupported_and_no_target_clips_are_safe(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        clip = track.clip_slots[0].clip
        clip.is_audio_clip = True
        clip.is_midi_clip = False
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.assertIn(AUDIO_CLIP_MESSAGE, self.surface.statuses)
        self.pad_release(0)
        self.assertEqual(clip.notes, [])

        song, track, device, params = make_melodic_song(clip_length=4.0)
        clip = track.clip_slots[0].clip
        clip.is_audio_clip = False
        clip.is_midi_clip = False
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.assertIn(NON_MIDI_CLIP_MESSAGE, self.surface.statuses)
        self.pad_release(0)

        empty_track = FakeTrack(name="Empty MIDI", devices=[])
        song = FakeSong(tracks=[empty_track])
        song.select_track(empty_track)
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_tap(0)
        self.assertIn(NO_TARGET_CLIP_MESSAGE, self.surface.statuses)
        self.assertFalse(empty_track.clip_slots[0].has_clip)

    def test_empty_drum_selection_step_press_reports_empty_pad(self):
        song, track, rack = make_drum_song(populated=(38,))
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.assertEqual(self.last_status(), EMPTY_DRUM_PAD_MESSAGE)
        self.pad_release(0)

    def test_clip_create_failure_reports_error(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]

        def boom(length):
            raise RuntimeError("clip create failed")

        slot.create_clip = boom
        self.pad_tap(0)
        self.assertFalse(slot.has_clip)
        self.assertEqual(self.last_status(), CLIP_CREATE_FAILED_MESSAGE)

    def test_missing_bridge_editing_still_works(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song, with_bridge=False)
        self.enter_steps()
        self.pad_tap(0)
        self.assertTrue(track.clip_slots[0].has_clip)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in self.clip_notes(track)],
            [(60, 0.0)],
        )

    def test_held_step_with_no_target_parameter_edit_is_safe(self):
        song, track, device, params = make_melodic_song(clip_length=4.0)
        clip = track.clip_slots[0].clip
        clip.is_audio_clip = True
        clip.is_midi_clip = False
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        before = self.controller.display_value
        self.knob(0, 64)
        self.knob(0, 65)
        self.encoder(1)
        self.assertIn(STEP_PARAMETER_NO_TARGET_MESSAGE, self.surface.statuses)
        self.pad_release(0)

    def test_layer_table_has_real_steps_actions_and_seams(self):
        modules = (
            session_layer,
            mixer_layer,
            device_layer,
            sequencer_layer,
        )
        declarations = declarations_from_modules(modules)
        self.assertEqual(layer_problems(declarations), [])
        validate_layers(declarations)
        declaration = sequencer_layer.DECLARATION
        self.assertEqual(
            declaration.modifier_buttons,
            frozenset({"TYPE", "SIZE", "S1", "S3", "S4"}),
        )
        self.assertNotIn("BROWSE", declaration.modifier_buttons)
        self.assertNotIn("S2", declaration.modifier_buttons)
        for control in declaration.bindings:
            self.assertNotEqual(
                declaration.bindings[control], RESERVED, control
            )
        self.assertEqual(
            declaration.binding("TYPE"), "sequencer.type"
        )
        self.assertEqual(
            declaration.binding("SIZE"), "sequencer.size"
        )
        self.assertEqual(
            declaration.binding("BROWSE"), "sequencer.browse"
        )
        for control in ("K1", "K2", "K3", "K4", "F1", "F2", "F3", "F4"):
            self.assertTrue(
                declaration.binding(control).startswith("device.parameter.")
            )

    def test_display_transients_and_held_step_value_until_release(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clock = FakeClock()
        self.make_controller(song=song, clock=clock)
        self.enter_steps()
        self.assertEqual(self.display_pair(), ("S", "t"))
        clock.advance(2.01)
        self.controller.tick()
        self.assertEqual(self.display_pair(), ("0", "1"))

        self.pad_press(0)
        self.press("S2")  # Velocity preset 64
        self.assertEqual(self.controller.display_value, 64)
        self.assertEqual(self.display_pair(), ("6", "4"))
        self.release("S2")
        clock.advance(3.0)
        self.controller.tick()
        # Held step keeps the transient display value beyond 2 s.
        self.assertEqual(self.controller.display_value, 64)
        self.pad_release(0)
        clock.advance(0.01)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, 1)
        self.assertEqual(self.display_pair(), ("0", "1"))

        # Latest transient wins; settles after expiry.
        self.tap("S3")
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.tap("S4")
        self.assertEqual(self.display_pair(), ("0", "4"))
        clock.advance(2.01)
        self.controller.tick()
        self.assertEqual(self.display_pair(), ("0", "4"))

    def test_window_size_mismatch_not_supported_picker_does_not_toggle_in_steps(self):
        song, track, device, params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        self.assertEqual(self.engine.picker_mode, PickerMode.NOTES)
        self.tap("TYPE")
        self.assertEqual(self.engine.picker_mode, PickerMode.NOTES)
        self.assertFalse(
            any("overlay" in message for message in self.surface.statuses)
        )


class StepsExtraSeamTests(StepsTestCase):
    def test_type_s_persists_across_layer_change(self):
        song, track, device, params = make_melodic_song(clip_length=12.0)
        self.make_controller(song=song)
        self.enter_steps()
        self.press("TYPE")
        self.press("S3")
        self.release("S3")
        self.release("TYPE")
        self.assertEqual(
            self.steps.armed_step_parameter, StepParameter.NUDGE
        )
        self.assertEqual(self.steps.step_page, 1)
        self.press("SHIFT")
        self.controller.handle(PadPress(index=0))
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "SESSION")
        self.enter_steps()
        self.assertEqual(
            self.steps.armed_step_parameter, StepParameter.NUDGE
        )
        self.assertEqual(self.steps.step_page, 1)

    def test_drum_gate_preset_clamps_to_16_steps(self):
        song, track, rack = make_drum_song(
            clip_length=4.0, notes=[note(36, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.arm_preset_parameter("S2")
        self.pad_press(0)
        self.press("S4")
        self.assertAlmostEqual(
            self.steps.held_step_notes[0].duration, 4.0
        )
        self.assertEqual(self.controller.display_value, 16)
        self.assertIn("Gate 16 steps", self.last_status())
        self.release("S4")
        self.pad_release(0)
        self.assertAlmostEqual(
            self.clip_notes(track)[0].duration, 4.0
        )

    def test_failed_edit_latches_clip_error_code_and_clears(self):
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.settle_display()

        def fail(updates, tolerance):
            return False

        self.backend.update_clip_notes = fail
        self.pad_press(0)
        self.knob(0, 64)
        self.knob(0, 65)
        self.pad_release(0)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, self.surface.statuses)
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_CLIP)
        self.tap("S3")
        self.assertEqual(self.controller.display_value, 3)
        self.assertEqual(self.last_display()[:2], ("0", "3"))

    def test_refresh_event_updates_playhead_and_page(self):
        song, track, device, params = make_melodic_song(
            clip_length=8.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        song.is_playing = True
        track.clip_slots[0].is_playing = True
        clip.playing_position = 4.25  # step 18
        self.controller.handle(Refresh())
        self.assertEqual(self.steps.playhead_step, 18)
        self.tap("S2")
        self.assertEqual(self.steps.step_page, 2)
        self.assertIn(1, {pulse[0] for pulse in self.playhead_pulses()})


if __name__ == "__main__":
    unittest.main()
