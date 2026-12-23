import unittest

from F1Main.controller import (
    LOOP_WRITE_FAILED_MESSAGE,
    MULTI_STEP_EDIT_MESSAGE,
    OCTAVE_UNAVAILABLE_MESSAGE,
    STEP_EDIT_FAILED_MESSAGE,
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
from F1Main.feedback import LedState, PadColour
from F1Main.step_editing import StepParameter
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeSong,
    FakeTrack,
)
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import FakeClock, build_controller, melodic_song


CATALOG = [
    ("Major", [0, 2, 4, 5, 7, 9, 11]),
    ("Minor", [0, 2, 3, 5, 7, 8, 10]),
    ("Chromatic", list(range(12))),
]


def _make_track(name="Synth", slots=1, drums=False):
    if drums:
        from tests.fakes.live import make_drum_rack
        devices = [make_drum_rack((36, 38))]
    else:
        devices = [FakeDevice(name="Drift")]
    return FakeTrack(name=name, devices=devices, clip_slots_count=slots)


def _make_song(tracks, root_note=0, scale_name="Major"):
    song = FakeSong(
        tracks=tracks,
        root_note=root_note,
        scale_name=scale_name,
        scale_intervals=dict(CATALOG)[scale_name],
        scale_catalog=CATALOG,
    )
    for track in tracks:
        track._song = song
    return song


def _clip(track, slot_index=0, length=4.0, scale_name="Major", root_note=0, notes=None):
    clip = FakeClip(
        length,
        song=None,
        scale_name=scale_name,
        root_note=root_note,
    )
    if notes:
        clip.add_new_notes({"notes": notes})
    track.clip_slots[slot_index]._clip = clip
    return clip


def _tap(controller, name):
    controller.handle(ButtonPress(name=name))
    controller.handle(ButtonRelease(name=name))


def _arm_parameter(controller, parameter):
    for _ in range(8):
        if controller.armed_step_parameter is parameter:
            return
        controller.handle(ButtonPress(name="SIZE"))
    raise AssertionError("Could not arm %r" % (parameter,))


def _step_pad(controller, index, hold=False):
    controller.handle(PadPress(index=index))
    if not hold:
        controller.handle(PadRelease(index=index))


class StepAutoFollowHoldTests(unittest.TestCase):
    def test_auto_follow_page_change_is_locked_while_step_held(self):
        track = _make_track(slots=1)
        clip = _clip(
            track,
            0,
            length=8.0,
            notes=[
                {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
            ],
        )
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonRelease(name="BROWSE"))
        for name in ("S1", "S2", "S3", "S4"):
            controller.handle(ButtonPress(name=name))
        for name in ("S1", "S2", "S3", "S4"):
            controller.handle(ButtonRelease(name=name))
        self.assertTrue(controller.auto_follow)
        self.assertEqual(controller.sequence_steps, 32)

        controller.handle(PadPress(index=0))
        self.assertEqual(controller.step_page, 1)
        self.assertEqual(len(controller.held_step_notes), 1)

        slot = track.clip_slots[0]
        slot.is_playing = True
        track.playing_slot_index = 0
        song.start_playing()
        clip.playing_position = 5.0  # step 21 -> page 2
        controller.tick()

        self.assertEqual(controller.playhead_step, 21)
        self.assertEqual(controller.step_page, 1)
        before = controller.held_step_notes
        controller.handle(EncoderDelta(delta=1))
        self.assertNotEqual(controller.held_step_notes, before)
        self.assertNotEqual(
            controller.status_message,
            "F1Main: no held step notes to edit",
        )

        controller.handle(PadRelease(index=0))
        controller.tick()
        self.assertEqual(controller.step_page, 2)

class SequenceLengthTests(unittest.TestCase):
    def _setup(self, length=4.0, pending=False):
        track = _make_track()
        clip = None
        if not pending:
            clip = _clip(track, length=length)
        song = _make_song([track])
        if clip is not None:
            clip._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        controller.handle(ButtonPress(name="BROWSE"))
        return song, track, clip, controller, surface, logs, backend

    def test_clip_loop_length_is_sequence_length(self):
        song, track, clip, controller, surface, logs, backend = self._setup(8.0)
        self.assertEqual(controller.sequence_steps, 32)
        clip_loop = backend.selected_clip_loop_state()
        self.assertEqual(clip_loop.length_beats, 8.0)

    def test_s1_encoder_changes_loop_length_without_wrap_and_clamps(self):
        song, track, clip, controller, surface, logs, backend = self._setup(4.0)
        self.assertEqual(controller.sequence_steps, 16)

        controller.handle(ButtonPress(name="S1"))
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.sequence_steps, 16)
        self.assertEqual(clip.length, 4.0)
        self.assertEqual(controller.display_value, 16)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.sequence_steps, 32)
        self.assertEqual(clip.length, 8.0)
        self.assertEqual(controller.display_value, 32)
        # Held S1 stays lit for loop-length adjustment feedback.
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)
        self.assertIn("Loop length 32 steps", logs[-1] if False else surface.status_messages[-1])

        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.sequence_steps, 64)
        self.assertEqual(clip.length, 16.0)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.sequence_steps, 64)
        self.assertEqual(clip.length, 16.0)
        self.assertEqual(controller.display_value, 64)

        controller.handle(EncoderDelta(delta=-3))
        self.assertEqual(controller.sequence_steps, 16)
        controller.handle(EncoderDelta(delta=-1))
        self.assertEqual(controller.sequence_steps, 16)
        controller.handle(ButtonRelease(name="S1"))
        # Releasing S1 after an encoder turn must not jump to page 1.
        self.assertEqual(controller.step_page, 1)
        self.assertEqual(controller.auto_follow, False)
        self.assertEqual(controller.button_led("S1"), LedState.OFF)

    def test_held_s1_loop_length_display_stays_until_release(self):
        song, track, clip, controller, surface, logs, backend = self._setup(4.0)
        clock = controller._clock
        controller.handle(ButtonPress(name="S1"))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.display_value, 32)
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)

        clock.advance(3.0)
        controller.tick()
        self.assertEqual(controller.display_value, 32)

        controller.handle(ButtonRelease(name="S1"))
        controller.tick()
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.button_led("S1"), LedState.OFF)

    def test_page_stays_selected_while_changing_length(self):
        song, track, clip, controller, surface, logs, backend = self._setup(8.0)
        _tap(controller, "S2")
        self.assertEqual(controller.step_page, 2)
        controller.handle(ButtonPress(name="S1"))
        controller.handle(EncoderDelta(delta=1))  # 32 -> 48
        self.assertEqual(controller.sequence_steps, 48)
        self.assertEqual(controller.step_page, 2)
        controller.handle(EncoderDelta(delta=-1))  # back to 32
        controller.handle(ButtonRelease(name="S1"))
        self.assertEqual(controller.sequence_steps, 32)
        self.assertEqual(controller.step_page, 2)

    def test_pending_loop_length_inherited_by_new_clip_and_capture(self):
        song, track, clip, controller, surface, logs, backend = self._setup(pending=True)
        self.assertEqual(controller.sequence_steps, 16)
        controller.handle(ButtonPress(name="S1"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="S1"))
        self.assertEqual(controller.sequence_steps, 48)
        self.assertIsNone(track.clip_slots[0].clip)

        # Create clip through Steps pad 0; pending 48-step length applies.
        _step_pad(controller, 0)
        created = track.clip_slots[0].clip
        self.assertIsNotNone(created)
        self.assertEqual(created.length, 12.0)
        self.assertEqual(controller.sequence_steps, 48)
        self.assertEqual(created.notes[0].start_time, 0.0)
        self.assertEqual(song.scale_name, "Major")

    def test_capture_recording_uses_pending_loop_length(self):
        track = _make_track()
        song = _make_song([track])
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=FakeNoteBridge(), clock=clock
        )
        # Set pending loop length in Steps mode on the empty slot, return to
        # Select, then record into the slot.
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonPress(name="S1"))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=1))
        controller.handle(ButtonRelease(name="S1"))
        self.assertEqual(controller.sequence_steps, 48)
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.SELECT)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        created = track.clip_slots[0].clip
        self.assertIsNotNone(created)
        self.assertEqual(created.length, 12.0)
        self.assertEqual(controller.sequence_steps, 48)

    def test_external_clip_loop_change_detected_by_poll(self):
        song, track, clip, controller, surface, logs, backend = self._setup(4.0)
        self.assertEqual(controller.sequence_steps, 16)
        clip.loop_end = 8.0
        clip.end_marker = 8.0
        controller.tick()
        self.assertEqual(controller.sequence_steps, 32)
        # No playhead running: all S page LEDs are off.
        self.assertEqual(controller.button_led("S1"), LedState.OFF)


class StepsPageNavigationTests(unittest.TestCase):
    def setUp(self):
        track = _make_track()
        clip = _clip(track, length=12.0)
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        self.clock = FakeClock()
        self.controller, self.surface, self.logs, self.backend = build_controller(
            song=song, clock=self.clock
        )
        self.track = track
        self.clip = clip
        self.song = song
        self.controller.handle(ButtonPress(name="BROWSE"))

    def test_tap_pages_on_release_and_run_page_leds(self):
        c = self.controller
        self.assertEqual(c.step_page, 1)
        # Selected page is not shown on S LEDs; no playhead means all off.
        self.assertEqual(c.button_led("S1"), LedState.OFF)
        self.assertEqual(c.button_led("S2"), LedState.OFF)

        c.handle(ButtonPress(name="S3"))
        self.assertEqual(c.step_page, 1)  # not on press
        # Pressed S button lights temporarily until release.
        self.assertEqual(c.button_led("S3"), LedState.BRIGHT)
        c.handle(ButtonRelease(name="S3"))
        self.assertEqual(c.step_page, 3)
        self.assertEqual(c.button_led("S3"), LedState.OFF)
        self.assertEqual(c.display_value, 3)
        self.assertIn("Page 3/4", self.surface.status_messages[-1])

        c.handle(ButtonPress(name="S1"))
        self.assertEqual(c.step_page, 3)  # still selects on release
        self.assertEqual(c.button_led("S1"), LedState.BRIGHT)
        c.handle(ButtonRelease(name="S1"))
        self.assertEqual(c.step_page, 1)
        self.assertEqual(c.button_led("S1"), LedState.OFF)
        self.assertEqual(c.display_value, 1)

    def test_all_four_s_buttons_toggle_auto_follow_without_page_jump(self):
        c = self.controller
        self.assertFalse(c.auto_follow)
        for name in ("S1", "S2", "S3", "S4"):
            c.handle(ButtonPress(name=name))
        self.assertTrue(c.auto_follow)
        self.assertEqual(c.step_page, 1)
        self.assertIn("Auto-follow ON", self.surface.status_messages[-1])
        for name in ("S1", "S2", "S3", "S4"):
            c.handle(ButtonRelease(name=name))
        self.assertEqual(c.step_page, 1)
        # Toggle off again.
        for name in ("S1", "S2", "S3", "S4"):
            c.handle(ButtonPress(name=name))
        self.assertFalse(c.auto_follow)
        for name in ("S1", "S2", "S3", "S4"):
            c.handle(ButtonRelease(name=name))

    def test_playhead_uses_sequence_steps_and_auto_follow(self):
        c = self.controller
        self.song.is_playing = True
        self.track.clip_slots[0].is_playing = True
        self.clip.playing_position = 4.25  # beat 4.25 = step 18
        c.tick()
        self.assertEqual(c.playhead_step, 18)
        # Auto-follow off: grid remains on page 1; only the running page
        # S2 is lit (selected page 1 is not shown on S LEDs).
        self.assertEqual(c.step_page, 1)
        self.assertEqual(c.button_led("S1"), LedState.OFF)
        self.assertEqual(c.button_led("S2"), LedState.BRIGHT)
        self.assertEqual(c.pad_colour(0), PadColour.OFF)

        # Turn auto-follow on: jumps to page 2 and highlights local step 2.
        for name in ("S1", "S2", "S3", "S4"):
            c.handle(ButtonPress(name=name))
        for name in ("S1", "S2", "S3", "S4"):
            c.handle(ButtonRelease(name=name))
        self.assertEqual(c.step_page, 2)
        self.assertEqual(c.button_led("S2"), LedState.BRIGHT)
        self.assertEqual(c.button_led("S1"), LedState.OFF)
        self.assertEqual(c.pad_colour(1), PadColour.PLAYHEAD)

        # Moving to step 34 (page 3) follows because auto-follow is on.
        self.clip.playing_position = 8.25
        c.tick()
        self.assertEqual(c.playhead_step, 34)
        self.assertEqual(c.step_page, 3)
        self.assertEqual(c.button_led("S3"), LedState.BRIGHT)

        # Stopped playback clears playhead and all page-run LEDs.
        self.song.is_playing = False
        self.track.clip_slots[0].is_playing = False
        c.tick()
        self.assertIsNone(c.playhead_step)
        self.assertEqual(c.button_led("S3"), LedState.OFF)
        self.assertEqual(c.button_led("S1"), LedState.OFF)
        self.assertEqual(c.button_led("S2"), LedState.OFF)
        self.assertEqual(c.button_led("S4"), LedState.OFF)


class AutoFollowOverrideTests(unittest.TestCase):
    def test_manual_page_tap_turns_off_auto_follow(self):
        track = _make_track()
        clip = _clip(track, length=12.0)  # 48 steps / 3 pages
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        c, surface, logs, backend = build_controller(song=song, clock=clock)
        c.handle(ButtonPress(name="BROWSE"))
        for name in ("S1", "S2", "S3", "S4"):
            c.handle(ButtonPress(name=name))
        for name in ("S1", "S2", "S3", "S4"):
            c.handle(ButtonRelease(name=name))
        self.assertTrue(c.auto_follow)

        song.is_playing = True
        track.clip_slots[0].is_playing = True
        clip.playing_position = 0.5  # page 1
        c.tick()
        self.assertEqual(c.step_page, 1)

        _tap(c, "S2")
        self.assertFalse(c.auto_follow)
        self.assertEqual(c.step_page, 2)
        self.assertIn("auto-follow OFF", surface.status_messages[-1])

        # Since auto-follow is off, later page transitions do not move it.
        clip.playing_position = 8.25  # step 34, page 3
        c.tick()
        self.assertEqual(c.step_page, 2)
        self.assertEqual(c.playhead_step, 34)

    def test_page_retained_across_browse_and_track_selection(self):
        track_a = _make_track("A")
        clip_a = _clip(track_a, length=12.0)
        track_b = _make_track("B")
        clip_b = _clip(track_b, length=12.0)
        song = _make_song([track_a, track_b])
        clip_a._song = song
        clip_b._song = song
        song.select_track(track_a, 0)
        clock = FakeClock()
        c, surface, logs, backend = build_controller(song=song, clock=clock)
        c.handle(ButtonPress(name="BROWSE"))
        _tap(c, "S3")
        self.assertEqual(c.step_page, 3)

        c.handle(ButtonPress(name="BROWSE"))  # Select
        self.assertEqual(c.pad_mode, PadMode.SELECT)
        song.select_track(track_b, 0)
        c.handle(Refresh())
        c.handle(ButtonPress(name="BROWSE"))  # back to Steps
        self.assertEqual(c.pad_mode, PadMode.STEPS)
        self.assertEqual(c.step_page, 3)


class InactiveStepsTests(unittest.TestCase):
    def test_out_of_loop_steps_are_editable_and_stored_dim(self):
        track = _make_track()
        clip = _clip(track, length=4.0)  # 16 steps
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        c, surface, logs, backend = build_controller(song=song, clock=clock)
        c.handle(ButtonPress(name="BROWSE"))

        # Page 2 (steps 17-32) is outside the 16-step loop.
        _tap(c, "S2")
        self.assertEqual(c.step_page, 2)
        self.assertIn("inactive", surface.status_messages[-1])

        # Pressing pad 0 (step 17, beat 4.0) adds the active selection note.
        c.handle(PadPress(index=0))
        self.assertEqual(c.pad_colour(0), PadColour.CYAN)
        c.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 4.0)],
        )
        self.assertGreaterEqual(clip.end_marker, 4.25)
        self.assertEqual(clip.length, 4.0)  # loop length unchanged
        self.assertEqual(c.pad_colour(0), PadColour.DIM_BLUE_GREY)
        self.assertEqual(c.sequence_steps, 16)

        # Shortening from 32 to 16 preserves notes in inactive pages.
        c.handle(ButtonPress(name="S1"))
        c.handle(EncoderDelta(delta=1))
        c.handle(ButtonRelease(name="S1"))
        self.assertEqual(c.sequence_steps, 32)
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)
        c.handle(ButtonPress(name="S1"))
        c.handle(EncoderDelta(delta=-1))
        c.handle(ButtonRelease(name="S1"))
        self.assertEqual(c.sequence_steps, 16)
        self.assertEqual(c.pad_colour(0), PadColour.DIM_BLUE_GREY)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 4.0)],
        )

        # Toggling the inactive step off removes it.
        c.handle(PadPress(index=0))
        c.handle(PadRelease(index=0))
        self.assertEqual(clip.notes, [])


class HeldStepPresetTests(unittest.TestCase):
    def _setup(self, chords=True):
        track = _make_track()
        clip = _clip(track, length=4.0)
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        c, surface, logs, backend = build_controller(song=song, clock=clock)
        if chords:
            c.handle(ButtonPress(name="TYPE"))  # Chords
            c.handle(ButtonRelease(name="TYPE"))
        c.handle(ButtonPress(name="BROWSE"))  # Steps
        return c, surface, clip, track, backend

    def test_velocity_presets_apply_to_all_notes_at_held_step(self):
        c, surface, clip, track, backend = self._setup()
        _arm_parameter(c, StepParameter.VELOCITY)
        # Hold pad 0: chord C-E-G is drafted in memory until release.
        c.handle(PadPress(index=0))
        self.assertEqual(clip.notes, [])
        self.assertEqual(
            [n.velocity for n in c.held_step_notes], [100, 100, 100]
        )
        for name, expected in (("S1", 32), ("S2", 64), ("S3", 96), ("S4", 127)):
            c.handle(ButtonPress(name=name))
            self.assertEqual(
                [n.velocity for n in c.held_step_notes], [expected] * 3
            )
            self.assertEqual(c.display_value, expected)
            self.assertIn("Velocity %d" % expected, surface.status_messages[-1])
            c.handle(ButtonRelease(name=name))
        self.assertEqual(c.step_page, 1)
        c.handle(PadRelease(index=0))
        self.assertEqual([n.velocity for n in clip.notes], [127] * 3)

        # Step already ON: holding it keeps notes; S2 edits draft.
        c.handle(PadPress(index=0))
        self.assertEqual([n.velocity for n in clip.notes], [127] * 3)
        c.handle(ButtonPress(name="S2"))
        self.assertEqual(
            [n.velocity for n in c.held_step_notes], [64] * 3
        )
        self.assertEqual([n.velocity for n in clip.notes], [127] * 3)
        c.handle(ButtonRelease(name="S2"))
        c.handle(PadRelease(index=0))
        self.assertEqual([n.velocity for n in clip.notes], [64] * 3)

    def test_gate_presets_respect_size_gate(self):
        c, surface, clip, track, backend = self._setup()
        _arm_parameter(c, StepParameter.GATE)
        self.assertEqual(c.armed_step_parameter, StepParameter.GATE)
        c.handle(PadPress(index=0))
        # In Chords, slide is unavailable; S4 falls back to the 16-step gate.
        for name, expected in (("S1", 1), ("S2", 2), ("S3", 4), ("S4", 16)):
            c.handle(ButtonPress(name=name))
            self.assertEqual(
                [n.duration for n in c.held_step_notes],
                [expected * 0.25] * 3,
            )
            self.assertEqual(clip.notes, [])
            self.assertEqual(c.display_value, expected)
            self.assertIn("Gate %d steps" % expected, surface.status_messages[-1])
            c.handle(ButtonRelease(name=name))
        c.handle(PadRelease(index=0))
        self.assertEqual([n.duration for n in clip.notes], [4.0] * 3)

    def test_gate_slide_in_melodic_notes_and_encoder_entry(self):
        c, surface, clip, track, backend = self._setup(chords=False)
        _arm_parameter(c, StepParameter.GATE)
        self.assertEqual(c.armed_step_parameter, StepParameter.GATE)
        c.handle(PadPress(index=0))
        for name, expected in (("S1", 1), ("S2", 2), ("S3", 4)):
            c.handle(ButtonPress(name=name))
            self.assertAlmostEqual(
                c.held_step_notes[0].duration, expected * 0.25
            )
            self.assertEqual(c.display_value, expected)
            c.handle(ButtonRelease(name=name))

        c.handle(ButtonPress(name="S4"))
        self.assertAlmostEqual(c.held_step_notes[0].duration, 0.375)
        self.assertEqual(c.display_value, 127)
        self.assertIn("Gate Slide", surface.status_messages[-1])
        c.handle(ButtonRelease(name="S4"))

        # One encoder step down from Slide lands on 16 steps; one up from 16
        # returns to Slide.
        c.handle(EncoderDelta(delta=-1))
        self.assertAlmostEqual(c.held_step_notes[0].duration, 4.0)
        self.assertEqual(c.display_value, 16)
        c.handle(EncoderDelta(delta=1))
        self.assertAlmostEqual(c.held_step_notes[0].duration, 0.375)
        self.assertEqual(c.display_value, 127)
        self.assertIn("Gate Slide", surface.status_messages[-1])
        self.assertEqual(clip.notes, [])
        c.handle(PadRelease(index=0))
        self.assertAlmostEqual(clip.notes[0].duration, 0.375)

    def test_pitch_presets_respect_size_pitch(self):
        c, surface, clip, track, backend = self._setup()
        _arm_parameter(c, StepParameter.PITCH)
        self.assertEqual(c.armed_step_parameter, StepParameter.PITCH)
        c.handle(PadPress(index=0))
        original = sorted(n.pitch for n in c.held_step_notes)
        self.assertEqual(original, [60, 64, 67])
        self.assertEqual(clip.notes, [])
        c.handle(ButtonPress(name="S3"))  # +1 octave
        self.assertEqual(
            sorted(n.pitch for n in c.held_step_notes), [72, 76, 79]
        )
        self.assertIn("Pitch degree 1", surface.status_messages[-1])
        c.handle(ButtonRelease(name="S3"))
        c.handle(ButtonPress(name="S2"))  # -1 octave from current -> back
        self.assertEqual(sorted(n.pitch for n in c.held_step_notes), original)
        c.handle(ButtonRelease(name="S2"))
        c.handle(PadRelease(index=0))
        self.assertEqual(sorted(n.pitch for n in clip.notes), original)

    def test_nudge_presets_respect_size_nudge(self):
        c, surface, clip, track, backend = self._setup()
        _arm_parameter(c, StepParameter.NUDGE)
        self.assertEqual(c.armed_step_parameter, StepParameter.NUDGE)
        c.handle(PadPress(index=0))
        for name, expected in (("S1", 0), ("S2", 33), ("S3", 66), ("S4", 99)):
            c.handle(ButtonPress(name=name))
            offset = c.held_step_notes[0].start_time
            self.assertAlmostEqual(offset, 0.25 * expected / 100.0)
            self.assertEqual(c.display_value, expected)
            self.assertIn("Nudge %d%%" % expected, surface.status_messages[-1])
            c.handle(ButtonRelease(name=name))
        self.assertEqual(clip.notes, [])
        c.handle(PadRelease(index=0))
        self.assertAlmostEqual(clip.notes[0].start_time, 0.25 * 0.99)

    def test_held_step_encoder_fine_tunes_after_preset(self):
        c, surface, clip, track, backend = self._setup()
        _arm_parameter(c, StepParameter.VELOCITY)
        c.handle(PadPress(index=0))
        c.handle(ButtonPress(name="S1"))
        c.handle(ButtonRelease(name="S1"))
        self.assertEqual([n.velocity for n in c.held_step_notes], [32] * 3)
        c.handle(EncoderDelta(delta=1))
        self.assertEqual([n.velocity for n in c.held_step_notes], [33] * 3)
        self.assertEqual(c.display_value, 33)
        self.assertEqual(clip.notes, [])
        c.handle(PadRelease(index=0))
        self.assertEqual([n.velocity for n in clip.notes], [33] * 3)


class StepEventRedesignTests(unittest.TestCase):
    def _setup_with_three_notes(self):
        track = _make_track()
        clip = _clip(
            track,
            length=4.0,
            notes=[
                {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 60, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                {"pitch": 60, "start_time": 0.5, "duration": 0.25, "velocity": 100},
            ],
        )
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        controller, surface, logs, backend = build_controller(
            song=song, clock=FakeClock()
        )
        controller.handle(ButtonPress(name="BROWSE"))
        return controller, surface, clip, track, song

    def test_held_pitch_edit_keeps_step_lit_and_follows_new_note(self):
        c, surface, clip, track, song = self._setup_with_three_notes()
        self.assertEqual(c.armed_step_parameter, StepParameter.PITCH)

        # Hold step 3 (C), repitch draft to D, then release to commit.
        c.handle(PadPress(index=2))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 0.0), (60, 0.25), (60, 0.5)],
        )
        c.handle(EncoderDelta(delta=1))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in c.held_step_notes],
            [(62, 0.5)],
        )
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 0.0), (60, 0.25), (60, 0.5)],
        )
        self.assertEqual(c.active_selection.notes, (60,))
        c.handle(PadRelease(index=2))

        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 0.0), (60, 0.25), (62, 0.5)],
        )
        self.assertEqual(c.active_selection.notes, (62,))
        # Active note remains bright green; other occupied steps stay visible.
        self.assertEqual(c.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(c.pad_colour(0), PadColour.DIM_GREEN)
        self.assertEqual(c.pad_colour(1), PadColour.DIM_GREEN)

        # Select mode shows the followed note as the active selection.
        _tap(c, "BROWSE")
        self.assertEqual(c.pad_mode, PadMode.SELECT)
        self.assertEqual(c.active_selection.notes, (62,))
        self.assertEqual(c.pad_colour(5), PadColour.BRIGHT_GREEN)

    def test_occupied_step_removes_whole_event_regardless_of_active_note(self):
        c, surface, clip, track, song = self._setup_with_three_notes()
        # Move active selection from C to E.
        c.handle(EncoderDelta(delta=2))
        self.assertEqual(c.active_selection.notes, (64,))
        self.assertEqual(c.pad_colour(0), PadColour.DIM_GREEN)
        self.assertEqual(c.pad_colour(1), PadColour.DIM_GREEN)
        self.assertEqual(c.pad_colour(2), PadColour.DIM_GREEN)

        # Holding step 1 keeps its C event; releasing without an edit clears it.
        c.handle(PadPress(index=0))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 0.0), (60, 0.25), (60, 0.5)],
        )
        self.assertEqual(c.pad_colour(0), PadColour.CYAN)
        c.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 0.25), (60, 0.5)],
        )
        self.assertEqual(c.pad_colour(0), PadColour.OFF)

        # Pressing it again adds the active E note as the step event.
        c.handle(PadPress(index=0))
        c.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(64, 0.0), (60, 0.25), (60, 0.5)],
        )
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(c.pad_colour(1), PadColour.DIM_GREEN)
        self.assertEqual(c.pad_colour(2), PadColour.DIM_GREEN)


class StepEventRobustnessTests(unittest.TestCase):
    def _setup(self, notes=None, drums=False, chords=False):
        track = _make_track(drums=drums)
        clip = _clip(track, length=4.0, notes=notes or [])
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        controller, surface, logs, backend = build_controller(
            song=song, clock=FakeClock()
        )
        if chords:
            _tap(controller, "TYPE")
        controller.handle(ButtonPress(name="BROWSE"))
        return song, track, clip, controller, surface, logs, backend

    def test_occupied_release_without_edit_clears_and_undo_restores_event(self):
        note = {
            "pitch": 60,
            "start_time": 0.0,
            "duration": 0.5,
            "velocity": 77,
        }
        song, track, clip, c, surface, logs, backend = self._setup([note])

        c.handle(PadPress(index=0))
        self.assertEqual(
            [(n.pitch, n.velocity, n.duration) for n in clip.notes],
            [(60, 77, 0.5)],
        )
        self.assertEqual(c.pad_colour(0), PadColour.CYAN)
        self.assertEqual(song.begin_undo_step_calls, 0)
        before_clear = list(clip.notes)
        song.push_undo(lambda: setattr(clip, "notes", list(before_clear)))

        c.handle(PadRelease(index=0))
        self.assertEqual(clip.notes, [])
        self.assertEqual(c.pad_colour(0), PadColour.OFF)
        self.assertTrue(surface.status_messages)
        self.assertIn("cleared", surface.status_messages[-1])
        self.assertEqual(song.begin_undo_step_calls, 1)

        c.handle(ButtonPress(name="REVERSE"))
        c.handle(ButtonRelease(name="REVERSE"))
        self.assertEqual(
            [(n.pitch, n.velocity, n.duration) for n in clip.notes],
            [(60, 77, 0.5)],
        )
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)

        # Clearing and pressing again adds the current active selection with
        # default values; it does not restore the edited old event.
        c.handle(PadPress(index=0))
        c.handle(PadRelease(index=0))
        self.assertEqual(clip.notes, [])
        c.handle(PadPress(index=0))
        c.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, n.velocity, n.duration) for n in clip.notes],
            [(60, 100, 0.25)],
        )

    def test_occupied_edit_updates_in_place_and_undo_restores_one_step(self):
        note = {
            "pitch": 60,
            "start_time": 0.0,
            "duration": 0.25,
            "velocity": 100,
        }
        song, track, clip, c, surface, logs, backend = self._setup([note])
        _arm_parameter(c, StepParameter.VELOCITY)
        song.clear_undo_log()
        before_edit = list(clip.notes)
        song.push_undo(lambda: setattr(clip, "notes", list(before_edit)))

        c.handle(PadPress(index=0))
        c.handle(EncoderDelta(delta=1))
        self.assertEqual([n.velocity for n in c.held_step_notes], [101])
        self.assertEqual([n.velocity for n in clip.notes], [100])
        self.assertEqual(c.pad_colour(0), PadColour.CYAN)
        self.assertEqual(song.undo_groups, [])
        c.handle(PadRelease(index=0))
        self.assertEqual([n.velocity for n in clip.notes], [101])
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["update_notes"],
        )

        c.handle(ButtonPress(name="REVERSE"))
        c.handle(ButtonRelease(name="REVERSE"))
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(60, 100)]
        )

    def test_edit_survives_note_id_change_from_backend_fallback(self):
        note = {
            "pitch": 60,
            "start_time": 0.0,
            "duration": 0.25,
            "velocity": 100,
        }
        song, track, clip, c, surface, logs, backend = self._setup([note])
        _arm_parameter(c, StepParameter.VELOCITY)

        def fail_apply(notes):
            raise RuntimeError("apply failed")

        clip.apply_note_modifications = fail_apply
        c.handle(PadPress(index=0))
        c.handle(EncoderDelta(delta=1))
        c.handle(EncoderDelta(delta=1))
        self.assertEqual([n.velocity for n in c.held_step_notes], [102])
        self.assertEqual([n.velocity for n in clip.notes], [100])
        c.handle(PadRelease(index=0))
        self.assertEqual([n.velocity for n in clip.notes], [102])
        self.assertEqual(len(clip.notes), 1)

    def test_failed_occupied_edit_keeps_event_and_does_not_clear_on_release(self):
        note = {
            "pitch": 60,
            "start_time": 0.0,
            "duration": 0.25,
            "velocity": 100,
        }
        song, track, clip, c, surface, logs, backend = self._setup([note])
        _arm_parameter(c, StepParameter.VELOCITY)
        c.handle(PadPress(index=0))

        def fail(updates, tolerance):
            raise RuntimeError("update failed")

        backend.update_clip_notes = fail
        c.handle(EncoderDelta(delta=1))
        self.assertEqual([n.velocity for n in c.held_step_notes], [101])
        self.assertEqual([n.velocity for n in clip.notes], [100])
        self.assertEqual([n.pitch for n in clip.notes], [60])
        self.assertNotIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)

        c.handle(PadRelease(index=0))
        self.assertEqual([n.pitch for n in clip.notes], [60])
        self.assertEqual([n.velocity for n in clip.notes], [100])
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)

    def test_external_change_while_held_fails_safely_without_clearing(self):
        note = {
            "pitch": 60,
            "start_time": 0.0,
            "duration": 0.25,
            "velocity": 100,
        }
        song, track, clip, c, surface, logs, backend = self._setup([note])
        _arm_parameter(c, StepParameter.VELOCITY)
        c.handle(PadPress(index=0))
        clip.notes[0].pitch = 65

        c.handle(EncoderDelta(delta=1))
        self.assertEqual(
            [(n.pitch, n.velocity) for n in c.held_step_notes], [(60, 101)]
        )
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(65, 100)]
        )
        self.assertNotIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)

        c.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes], [(65, 100)]
        )
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)

    def test_context_change_while_holding_occupied_step_keeps_notes(self):
        note = {
            "pitch": 60,
            "start_time": 0.0,
            "duration": 0.25,
            "velocity": 100,
        }
        song, track, clip, c, surface, logs, backend = self._setup([note])
        other = _make_track("Other")
        song.tracks.append(other)
        c.handle(PadPress(index=0))
        self.assertEqual(len(clip.notes), 1)

        song.select_track(other, 0)
        c.handle(Refresh())
        self.assertIsNone(c.held_step_index)
        self.assertEqual(len(clip.notes), 1)
        self.assertEqual([(n.pitch, n.velocity) for n in clip.notes], [(60, 100)])

    def test_clear_failure_keeps_notes_and_reports_error(self):
        note = {
            "pitch": 60,
            "start_time": 0.0,
            "duration": 0.25,
            "velocity": 100,
        }
        song, track, clip, c, surface, logs, backend = self._setup([note])

        def fail(note_ids):
            raise RuntimeError("remove failed")

        backend.remove_clip_notes_by_ids = fail
        c.handle(PadPress(index=0))
        c.handle(PadRelease(index=0))
        self.assertEqual([n.pitch for n in clip.notes], [60])
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)

    def test_control_interaction_while_holding_prevents_clear_on_release(self):
        note = {
            "pitch": 60,
            "start_time": 0.0,
            "duration": 0.25,
            "velocity": 100,
        }
        song, track, clip, c, surface, logs, backend = self._setup([note])
        c.handle(PadPress(index=0))
        _tap(c, "SIZE")  # interacting with a control while held means keep
        c.handle(PadRelease(index=0))
        self.assertEqual([n.pitch for n in clip.notes], [60])
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)

        # Pressing a second pad before any edit enters batch toggle mode:
        # step 1 clears and step 2 adds, committed together when both release.
        c.handle(PadPress(index=0))
        c.handle(PadPress(index=1))
        self.assertEqual(c.held_step_index, 0)
        self.assertEqual(c.pad_colour(0), PadColour.CYAN)
        self.assertEqual(c.pad_colour(1), PadColour.CYAN)
        c.handle(PadRelease(index=0))
        # Still pending while pad 2 remains held; nothing committed yet.
        self.assertEqual([n.pitch for n in clip.notes], [60])
        self.assertEqual([round(n.start_time, 3) for n in clip.notes], [0.0])
        c.handle(PadRelease(index=1))
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in clip.notes],
            [(60, 0.25)],
        )
        self.assertEqual(c.held_step_index, None)

    def test_drum_steps_keep_layered_hits_and_edit_active_hit_only(self):
        notes = [
            {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            {"pitch": 38, "start_time": 0.0, "duration": 0.25, "velocity": 90},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(
            notes, drums=True
        )
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)

        # Hold edits only the active drum voice (36), leaving 38 untouched.
        c.handle(PadPress(index=0))
        c.handle(EncoderDelta(delta=1))
        self.assertEqual(
            [(n.pitch, n.velocity) for n in c.held_step_notes],
            [(36, 101)],
        )
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes],
            [(36, 100), (38, 90)],
        )
        c.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes],
            [(36, 101), (38, 90)],
        )
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)

        # Release without edit on the occupied active hit clears only 36.
        c.handle(PadPress(index=0))
        c.handle(PadRelease(index=0))
        self.assertEqual([(n.pitch, n.velocity) for n in clip.notes], [(38, 90)])
        self.assertEqual(c.pad_colour(0), PadColour.DIM_GREEN)

        # Pressing the step again layers active hit 36 on top of existing 38.
        c.handle(PadPress(index=0))
        c.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, n.velocity) for n in clip.notes],
            [(36, 100), (38, 90)],
        )
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)

    def test_out_of_scale_pitch_edit_reports_and_keeps_note(self):
        note = {
            "pitch": 61,
            "start_time": 0.0,
            "duration": 0.25,
            "velocity": 100,
        }
        song, track, clip, c, surface, logs, backend = self._setup([note])
        self.assertEqual(c.armed_step_parameter, StepParameter.PITCH)
        c.handle(PadPress(index=0))
        c.handle(EncoderDelta(delta=1))
        self.assertEqual([n.pitch for n in clip.notes], [61])
        self.assertIn("pitch unavailable outside scale", surface.status_messages[-1])
        c.handle(PadRelease(index=0))
        self.assertEqual([n.pitch for n in clip.notes], [61])

    def test_imported_chord_event_root_derived_for_pitch_edit_and_follow(self):
        notes = [
            {"pitch": 62, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            {"pitch": 65, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            {"pitch": 69, "start_time": 0.0, "duration": 0.25, "velocity": 100},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(
            notes, chords=True
        )
        self.assertEqual(c.active_selection.notes, (60, 64, 67))
        self.assertEqual(c.pad_colour(0), PadColour.DIM_GREEN)
        self.assertEqual(c.armed_step_parameter, StepParameter.PITCH)

        c.handle(PadPress(index=0))
        c.handle(EncoderDelta(delta=1))
        self.assertEqual(
            [n.pitch for n in c.held_step_notes], [64, 67, 71]
        )
        self.assertEqual(len(clip.notes), 3)
        self.assertEqual([n.pitch for n in clip.notes], [62, 65, 69])
        self.assertEqual(c.display_value, 3)
        self.assertEqual(c.active_selection.notes, (60, 64, 67))
        c.handle(PadRelease(index=0))
        self.assertEqual([n.pitch for n in clip.notes], [64, 67, 71])
        self.assertEqual(c.active_selection.notes, (64, 67, 71))
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)


class StepParameterStatusTests(unittest.TestCase):
    def test_size_cycles_and_reports_parameter_in_status_bar(self):
        track = _make_track()
        clip = _clip(track, length=4.0)
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        c, surface, logs, backend = build_controller(song=song, clock=clock)
        c.handle(ButtonPress(name="BROWSE"))
        for expected_label in (
            "Ratchet",
            "Nudge",
            "Velocity",
            "Gate/Length",
            "Pitch",
        ):
            c.handle(ButtonPress(name="SIZE"))
            self.assertIn(expected_label, surface.status_messages[-1])


class SelectOctaveTests(unittest.TestCase):
    def test_s3_s4_shift_octave_in_melodic_notes_and_chords(self):
        track = _make_track()
        clip = _clip(track, length=4.0)
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        c, surface, logs, backend = build_controller(song=song, clock=clock)
        self.assertEqual(c.active_selection.notes, (60,))

        c.handle(ButtonPress(name="S4"))
        self.assertEqual(c.active_selection.notes, (72,))
        self.assertIn("Octave up", surface.status_messages[-1])
        c.handle(ButtonPress(name="S3"))
        self.assertEqual(c.active_selection.notes, (60,))
        self.assertIn("Octave down", surface.status_messages[-1])

        # Chords mode retains formula/inversion; octave shifts chord root.
        _tap(c, "TYPE")
        c.handle(ButtonPress(name="S1"))  # Seventh
        c.handle(ButtonPress(name="S4"))
        self.assertEqual(c.active_selection.notes[-1], 72 + 11)
        self.assertEqual(c.active_selection.notes[0], 72)
        c.handle(ButtonPress(name="S3"))
        self.assertEqual(c.active_selection.notes[0], 60)

    def test_s3_s4_jump_whole_16_pad_window_by_octave_keeping_pad(self):
        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(song=song)
        initial_window = [
            controller._melodic_note_at(index) for index in range(16)
        ]
        self.assertEqual(initial_window[0], 53)  # F2
        self.assertEqual(initial_window[15], 79)  # G4
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.active_selection.pad_index, 4)  # C3 pad 5

        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonRelease(name="S4"))

        shifted_window = [
            controller._melodic_note_at(index) for index in range(16)
        ]
        self.assertEqual(shifted_window[0], 65)  # F3
        self.assertEqual(shifted_window[15], 91)  # G5
        self.assertEqual(controller.active_selection.notes, (72,))  # C4 pad 5
        self.assertEqual(controller.active_selection.pad_index, 4)
        self.assertIn("Octave up", surface.status_messages[-1])

        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(
            [controller._melodic_note_at(index) for index in range(16)],
            initial_window,
        )
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.active_selection.pad_index, 4)

        # Chords jump the whole chord-root window and keep the same pad.
        _tap(controller, "TYPE")
        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.active_selection.notes, (72, 76, 79))
        self.assertEqual(controller.active_selection.pad_index, 4)
        self.assertEqual(controller._melodic_note_at(0), 65)
        self.assertEqual(controller._melodic_note_at(15), 91)

    def test_drum_select_s3_s4_jump_octave_and_keep_pad_position(self):
        track = _make_track(drums=True)
        song = _make_song([track])
        song.select_track(track, 0)
        controller, surface, logs, backend = build_controller(song=song)
        controller.handle(ButtonPress(name="S3"))
        controller.handle(ButtonRelease(name="S3"))
        self.assertEqual(controller.active_selection.drum_note, 24)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 24)
        self.assertIn("Octave down", surface.status_messages[-1])
        self.assertNotIn(OCTAVE_UNAVAILABLE_MESSAGE, logs)

        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonRelease(name="S4"))
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.display_value, 36)
        self.assertIn("Octave up", surface.status_messages[-1])


class MultiStepToggleTests(unittest.TestCase):
    def _setup(self, notes=None, drums=False, with_clip=True):
        track = _make_track(drums=drums)
        clip = None
        if with_clip:
            clip = _clip(track, notes=notes)
        song = _make_song([track])
        if clip is not None:
            clip._song = song
        song.select_track(track, 0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _tap(controller, "BROWSE")
        return song, track, clip, controller, surface, logs, backend

    def test_batch_adds_multiple_empty_steps_in_one_undo_group(self):
        song, track, clip, c, surface, logs, backend = self._setup()
        song.clear_undo_log()

        c.handle(PadPress(index=0))
        c.handle(PadPress(index=2))
        c.handle(PadPress(index=4))
        self.assertEqual(c.held_step_index, 0)
        self.assertEqual(c.pad_colour(0), PadColour.CYAN)
        self.assertEqual(c.pad_colour(2), PadColour.CYAN)
        self.assertEqual(c.pad_colour(4), PadColour.CYAN)
        self.assertEqual(clip.notes, [])

        c.handle(PadRelease(index=0))
        self.assertEqual(clip.notes, [])
        self.assertEqual(c.pad_colour(0), PadColour.OFF)
        self.assertEqual(c.pad_colour(2), PadColour.CYAN)
        self.assertEqual(c.pad_colour(4), PadColour.CYAN)

        c.handle(PadRelease(index=2))
        self.assertEqual(clip.notes, [])
        c.handle(PadRelease(index=4))

        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in clip.notes],
            [(60, 0.0), (60, 0.5), (60, 1.0)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["add_notes"],
        )
        self.assertEqual(
            surface.status_messages[-1],
            "F1: Steps 1, 3, 5 added — REVERSE to restore",
        )
        self.assertEqual(c.held_step_index, None)
        self.assertEqual(c.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(c.pad_colour(2), PadColour.BRIGHT_GREEN)
        self.assertEqual(c.pad_colour(4), PadColour.BRIGHT_GREEN)

    def test_batch_clears_occupied_steps_in_one_undo_group(self):
        notes = [
            {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            {"pitch": 60, "start_time": 0.5, "duration": 0.25, "velocity": 100},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(notes=notes)
        song.clear_undo_log()
        c.handle(PadPress(index=0))
        c.handle(PadPress(index=2))
        c.handle(PadRelease(index=0))
        self.assertEqual(len(clip.notes), 2)
        c.handle(PadRelease(index=2))
        self.assertEqual(clip.notes, [])
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            surface.status_messages[-1],
            "F1: Steps 1, 3 cleared — REVERSE to restore",
        )

    def test_batch_mixed_add_and_clear_in_one_undo_group(self):
        notes = [
            {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(notes=notes)
        song.clear_undo_log()
        c.handle(PadPress(index=0))  # clear step 1
        c.handle(PadPress(index=4))  # add step 5
        c.handle(PadRelease(index=0))
        c.handle(PadRelease(index=4))
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in clip.notes],
            [(60, 1.0)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            surface.status_messages[-1],
            "F1: Steps 1, 5 toggled — REVERSE to restore",
        )

    def test_batch_mixed_failure_restores_cleared_notes(self):
        notes = [
            {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(notes=notes)
        original_add = backend.add_clip_notes

        def fail_batch(notes):
            notes = list(notes)
            if any(abs(float(n.start_time) - 1.0) < 1e-6 for n in notes):
                return False
            return original_add(notes)

        backend.add_clip_notes = fail_batch
        c.handle(PadPress(index=0))
        c.handle(PadPress(index=4))
        c.handle(PadRelease(index=0))
        c.handle(PadRelease(index=4))
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in clip.notes],
            [(60, 0.0)],
        )
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)

    def test_batch_empty_clip_creates_clip_once_and_adds_notes(self):
        song, track, _clip_obj, c, surface, logs, backend = self._setup(
            with_clip=False
        )
        slot = track.clip_slots[0]
        self.assertFalse(slot.has_clip)
        song.clear_undo_log()
        c.handle(PadPress(index=0))
        c.handle(PadPress(index=2))
        c.handle(PadRelease(index=0))
        c.handle(PadRelease(index=2))
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in slot.clip.notes],
            [(60, 0.0), (60, 0.5)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [kind for kind, _payload in song.undo_groups[0].mutations],
            ["create_clip", "add_notes"],
        )
        self.assertEqual(
            surface.status_messages[-1],
            "F1: Steps 1, 3 added — REVERSE to restore",
        )

    def test_batch_drum_clears_and_adds_only_active_voice(self):
        notes = [
            {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            {"pitch": 38, "start_time": 0.0, "duration": 0.25, "velocity": 90},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(
            notes=notes, drums=True
        )
        c.handle(PadPress(index=0))  # clear active hit 36 at step 1
        c.handle(PadPress(index=4))  # add active hit 36 at step 5
        c.handle(PadRelease(index=0))
        c.handle(PadRelease(index=4))
        self.assertEqual(
            sorted((n.pitch, round(n.start_time, 3)) for n in clip.notes),
            [(36, 1.0), (38, 0.0)],
        )

    def test_batch_blocks_edit_controls_and_single_edit_ignores_second_pad(self):
        song, track, clip, c, surface, logs, backend = self._setup()
        armed_before = c.armed_step_parameter
        c.handle(PadPress(index=0))
        c.handle(PadPress(index=2))
        c.handle(EncoderDelta(delta=1))
        self.assertEqual(surface.status_messages[-1], MULTI_STEP_EDIT_MESSAGE)
        self.assertEqual(clip.notes, [])
        c.handle(ButtonPress(name="SIZE"))
        self.assertEqual(c.armed_step_parameter, armed_before)
        self.assertEqual(surface.status_messages[-1], MULTI_STEP_EDIT_MESSAGE)
        step_page_before = c.step_page
        tap_s1 = ButtonPress(name="S1")
        c.handle(tap_s1)
        c.handle(ButtonRelease(name="S1"))
        self.assertEqual(c.step_page, step_page_before)
        self.assertEqual(surface.status_messages[-1], MULTI_STEP_EDIT_MESSAGE)
        c.handle(PadRelease(index=0))
        c.handle(PadRelease(index=2))
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3)) for n in clip.notes],
            [(60, 0.0), (60, 0.5)],
        )

        # Single pad + encoder edit locks out a second pad until release.
        track2 = _make_track()
        clip2 = _clip(
            track2,
            notes=[
                {
                    "pitch": 60,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                }
            ],
        )
        song2 = _make_song([track2])
        song2.select_track(track2, 0)
        c2, surface2, logs2, backend2 = build_controller(
            song=song2, bridge=FakeNoteBridge()
        )
        _tap(c2, "BROWSE")
        _arm_parameter(c2, StepParameter.VELOCITY)
        c2.handle(PadPress(index=0))
        c2.handle(EncoderDelta(delta=1))
        self.assertEqual(
            [n.velocity for n in c2.held_step_notes], [101]
        )
        c2.handle(PadPress(index=2))
        c2.handle(PadRelease(index=2))
        c2.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, round(n.start_time, 3), n.velocity) for n in clip2.notes],
            [(60, 0.0, 101)],
        )


if __name__ == "__main__":
    unittest.main()
