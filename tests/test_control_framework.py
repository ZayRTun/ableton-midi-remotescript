import unittest

from F1Main.controller import (
    OVERLAY_ACTIVE_MESSAGE,
    ROOT_WRITE_FAILED_MESSAGE,
    TYPE_HOLD_SECONDS,
    TYPE_UNAVAILABLE_MESSAGE,
    MelodicPickerMode,
    OverlayMode,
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
from tests.fakes.live import FakeClip, FakeDevice, FakeSong, FakeTrack
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import (
    FakeClock,
    build_controller,
    drum_song,
    make_device,
    melodic_device_song,
    melodic_song,
)


def _tap_type(controller):
    controller.handle(ButtonPress(name="TYPE"))
    controller.handle(ButtonRelease(name="TYPE"))


def _enter_overlay(controller, clock):
    controller.handle(ButtonPress(name="TYPE"))
    clock.advance(TYPE_HOLD_SECONDS)
    controller.tick()
    controller.handle(ButtonRelease(name="TYPE"))
    return controller


class TypeGestureTests(unittest.TestCase):
    def test_tap_toggles_picker_on_release_not_press(self):
        song, track = melodic_song(root_note=0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )

        controller.handle(ButtonPress(name="TYPE"))
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
        self.assertEqual(controller.button_led("TYPE"), LedState.OFF)

        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))
        self.assertEqual(controller.button_led("TYPE"), LedState.BRIGHT)
        self.assertEqual(surface.button_leds["TYPE"], LedState.BRIGHT)

        _tap_type(controller)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.button_led("TYPE"), LedState.OFF)

    def test_hold_opens_overlay_at_half_second_through_tick(self):
        song, track = melodic_song(root_note=0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )

        controller.handle(ButtonPress(name="TYPE"))
        clock.advance(TYPE_HOLD_SECONDS - 0.01)
        controller.tick()
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)

        clock.advance(0.01)
        controller.tick()
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(controller.button_led("TYPE"), LedState.DIM)
        self.assertEqual(surface.button_leds["TYPE"], LedState.DIM)

        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)

    def test_hold_opens_overlay_from_chords_with_dim_type_led(self):
        song, track = melodic_song(root_note=0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _tap_type(controller)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)

        _enter_overlay(controller, clock)

        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.button_led("TYPE"), LedState.DIM)

    def test_short_tap_in_overlay_exits_and_restores_prior_picker_and_selection(self):
        for picker in ("notes", "chords"):
            with self.subTest(picker=picker):
                song, track = melodic_song(root_note=0)
                clock = FakeClock()
                controller, surface, logs, backend = build_controller(
                    song=song, clock=clock
                )
                if picker == "chords":
                    _tap_type(controller)
                controller.handle(PadPress(index=4))
                controller.handle(PadRelease(index=4))
                selection_before = controller.active_selection
                _enter_overlay(controller, clock)

                _tap_type(controller)

                self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
                self.assertEqual(
                    controller.picker_mode,
                    MelodicPickerMode.CHORDS
                    if picker == "chords"
                    else MelodicPickerMode.NOTES,
                )
                self.assertEqual(controller.active_selection.notes, selection_before.notes)
                self.assertEqual(
                    controller.pad_colour(selection_before.pad_index),
                    PadColour.BRIGHT_GREEN,
                )
                self.assertEqual(
                    controller.button_led("TYPE"),
                    LedState.BRIGHT if picker == "chords" else LedState.OFF,
                )

    def test_type_tap_and_hold_are_unavailable_in_drum_and_steps(self):
        drum_song_obj, track = drum_song()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=drum_song_obj, clock=clock
        )
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.status_message, TYPE_UNAVAILABLE_MESSAGE)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)

        controller.handle(ButtonPress(name="TYPE"))
        clock.advance(TYPE_HOLD_SECONDS)
        controller.tick()
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.status_message, TYPE_UNAVAILABLE_MESSAGE)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)

        song, track = melodic_song(root_note=0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.status_message, TYPE_UNAVAILABLE_MESSAGE)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)

        controller.handle(ButtonPress(name="TYPE"))
        clock.advance(TYPE_HOLD_SECONDS)
        controller.tick()
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.status_message, TYPE_UNAVAILABLE_MESSAGE)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
        self.assertEqual(controller.pad_mode, PadMode.STEPS)

    def test_other_buttons_do_not_gain_hold_gestures(self):
        song, track = melodic_song(root_note=0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _tap_type(controller)
        self.assertEqual(controller.button_led("S1"), LedState.OFF)

        controller.handle(ButtonPress(name="S1"))
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)
        clock.advance(TYPE_HOLD_SECONDS * 3)
        controller.tick()
        controller.handle(ButtonRelease(name="S1"))

        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)
        self.assertEqual(controller.active_selection.notes, (60, 64, 67, 71))


class OverlayEntryTests(unittest.TestCase):
    def test_entering_overlay_releases_held_audition_notes(self):
        for picker in ("notes", "chords"):
            with self.subTest(picker=picker):
                song, track = melodic_song(root_note=0)
                bridge = FakeNoteBridge()
                clock = FakeClock()
                controller, surface, logs, backend = build_controller(
                    song=song, bridge=bridge, clock=clock
                )
                if picker == "chords":
                    _tap_type(controller)
                controller.handle(PadPress(index=0))
                expected_notes = (
                    (60, 64, 67)
                    if picker == "chords"
                    else (60,)
                )
                self.assertEqual(
                    bridge.events,
                    [("on", note, 100, 0) for note in expected_notes],
                )

                _enter_overlay(controller, clock)

                self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
                self.assertEqual(
                    bridge.events[-len(expected_notes):],
                    [("off", note, 0) for note in expected_notes],
                )
                bridge.events.clear()
                controller.handle(PadRelease(index=0))
                self.assertEqual(bridge.events, [])

    def test_enter_overlay_without_bridge_is_safe(self):
        song, track = melodic_song(root_note=0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=None, clock=clock
        )
        controller.handle(PadPress(index=0))

        _enter_overlay(controller, clock)

        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)


class FlakyRootSong(FakeSong):
    def __init__(self, *args, fail_writes=True, **kwargs):
        self.fail_writes = fail_writes
        self.root_write_attempts = 0
        super().__init__(*args, **kwargs)

    @property
    def root_note(self):
        return self._root_note

    @root_note.setter
    def root_note(self, value):
        self.root_write_attempts += 1
        if self.fail_writes:
            raise RuntimeError("root write blocked")
        self._root_note = value
        self._notify_scale_listeners("root_note")


class FlakyRootClip(FakeClip):
    @property
    def root_note(self):
        return self._root_note

    @root_note.setter
    def root_note(self, value):
        song = self._song
        if song is not None:
            song.root_write_attempts += 1
            if song.fail_writes:
                raise RuntimeError("root write blocked")
        FakeClip.root_note.fset(self, value)


def _clip_note_snapshot(slot):
    return [
        (note.pitch, note.start_time, note.duration, note.velocity)
        for note in slot.clip.notes
    ]


class OverlayRootSelectionTests(unittest.TestCase):
    def test_overlay_pads_map_c_through_b_to_codes_1_through_12(self):
        for root in range(12):
            with self.subTest(root=root):
                song, track = melodic_song(root_note=0)
                clock = FakeClock()
                controller, surface, logs, backend = build_controller(
                    song=song, clock=clock
                )
                _enter_overlay(controller, clock)

                controller.handle(PadPress(index=root))
                controller.handle(PadRelease(index=root))

                self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
                self.assertEqual(controller.scale_root_note, root)
                self.assertEqual(song.root_note, 0)
                self.assertEqual(controller.display_value, root + 1)
                self.assertEqual(surface.displays[-1], root + 1)
                self.assertEqual(
                    controller.active_selection.notes, (60 + root,)
                )
                self.assertEqual(controller.active_selection.pad_index, 0)
                self.assertEqual(
                    controller.pad_colour(root), PadColour.BRIGHT_WARM_YELLOW
                )
                for index in range(12):
                    if index != root:
                        self.assertEqual(
                            controller.pad_colour(index), PadColour.DIM_BLUE
                        )
                for index in range(12, 16):
                    self.assertEqual(controller.pad_colour(index), PadColour.OFF)

    def test_overlay_opens_with_current_root_bright_and_others_dim_blue(self):
        song, track = melodic_song(root_note=3)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)

        self.assertEqual(controller.pad_colour(3), PadColour.BRIGHT_WARM_YELLOW)
        for index in range(12):
            if index != 3:
                self.assertEqual(controller.pad_colour(index), PadColour.DIM_BLUE)
        for index in range(12, 16):
            self.assertEqual(controller.pad_colour(index), PadColour.OFF)

    def test_overlay_pads_13_to_16_are_off_and_inert(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        _enter_overlay(controller, clock)
        display_before = controller.display_value
        selection_before = controller.active_selection

        for index in range(12, 16):
            controller.handle(PadPress(index=index))
            controller.handle(PadRelease(index=index))

        self.assertEqual(song.root_note, 0)
        self.assertEqual(controller.display_value, display_before)
        self.assertEqual(controller.active_selection, selection_before)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(bridge.events, [])
        for index in range(12, 16):
            self.assertEqual(controller.pad_colour(index), PadColour.OFF)

    def test_selecting_already_active_root_shows_code_without_writing_or_reset(self):
        song, track = melodic_song(root_note=2)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        writes = []
        backend.set_song_root_note = lambda value: writes.append(value) or False
        controller.handle(PadPress(index=5))
        controller.handle(PadRelease(index=5))
        selection_before = controller.active_selection
        _enter_overlay(controller, clock)

        controller.handle(PadPress(index=2))
        controller.handle(PadRelease(index=2))

        self.assertEqual(writes, [])
        self.assertEqual(song.root_note, 2)
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(surface.displays[-1], 3)
        self.assertEqual(controller.active_selection.notes, selection_before.notes)
        self.assertEqual(controller.active_selection.pad_index, selection_before.pad_index)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.pad_colour(2), PadColour.BRIGHT_WARM_YELLOW)

        _tap_type(controller)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
        self.assertEqual(controller.active_selection.notes, selection_before.notes)

    def test_successful_root_change_resets_notes_picker_and_preserves_clip_notes(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 64, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 67, "start_time": 0.25, "duration": 0.5, "velocity": 90},
                ]
            }
        )
        notes_before = _clip_note_snapshot(slot)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=5))
        controller.handle(PadRelease(index=5))
        _enter_overlay(controller, clock)

        controller.handle(PadPress(index=7))
        controller.handle(PadRelease(index=7))

        self.assertEqual(slot.clip.root_note, 7)
        self.assertEqual(song.root_note, 0)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.active_selection.notes, (67,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 8)
        self.assertEqual(controller.pad_colour(7), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(_clip_note_snapshot(slot), notes_before)

    def test_successful_root_change_in_chords_resets_degree_one_and_retains_voicing(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 65, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        notes_before = _clip_note_snapshot(slot)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _tap_type(controller)
        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonPress(name="S2"))
        controller.handle(PadPress(index=4))
        controller.handle(PadRelease(index=4))
        _enter_overlay(controller, clock)

        controller.handle(PadPress(index=1))
        controller.handle(PadRelease(index=1))

        self.assertEqual(slot.clip.root_note, 1)
        self.assertEqual(song.root_note, 0)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(
            controller.active_selection.notes, (65, 68, 72, 73)
        )
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)
        self.assertEqual(controller.button_led("TYPE"), LedState.DIM)
        self.assertEqual(_clip_note_snapshot(slot), notes_before)

        _tap_type(controller)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.active_selection.notes, (65, 68, 72, 73))
        self.assertEqual(controller.button_led("TYPE"), LedState.BRIGHT)

    def test_failed_root_write_reports_status_keeps_overlay_and_allows_retry(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(tracks=[track], root_note=0)
        song.select_track(track)
        song.fail_writes = True
        song.root_write_attempts = 0
        clip = FlakyRootClip(4.0, song=song, scale_name="Major")
        track.clip_slots[0]._clip = clip
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        display_before_attempt = controller.display_value
        selection_before = controller.active_selection

        controller.handle(PadPress(index=5))
        controller.handle(PadRelease(index=5))

        self.assertEqual(controller.status_message, ROOT_WRITE_FAILED_MESSAGE)
        self.assertEqual(surface.status_messages[-1], ROOT_WRITE_FAILED_MESSAGE)
        self.assertIn(ROOT_WRITE_FAILED_MESSAGE, logs)
        self.assertEqual(clip.root_note, 0)
        self.assertEqual(controller.display_value, display_before_attempt)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.active_selection, selection_before)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(5), PadColour.DIM_BLUE)

        song.fail_writes = False
        controller.handle(PadPress(index=5))
        controller.handle(PadRelease(index=5))

        self.assertEqual(clip.root_note, 5)
        self.assertEqual(controller.display_value, 6)
        self.assertEqual(controller.active_selection.notes, (65,))
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(song.root_write_attempts, 2)
        self.assertNotEqual(display_before_attempt, 6)

    def test_tick_detects_external_root_change_while_overlay_open(self):
        song, track = melodic_song(root_note=0)
        clip = FakeClip(4.0, song=song, scale_name="Major")
        track.clip_slots[0]._clip = clip
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)

        clip.root_note = 4
        controller.tick()

        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.button_led("TYPE"), LedState.DIM)
        self.assertEqual(controller.active_selection.notes, (64,))
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)

        _tap_type(controller)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
        self.assertEqual(controller.active_selection.notes, (64,))

    def test_external_root_change_while_overlay_open_resets_and_stays_open(self):
        song, track = melodic_song(root_note=0)
        clip = FakeClip(4.0, song=song, scale_name="Major")
        track.clip_slots[0]._clip = clip
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)

        clip.root_note = 4
        controller.handle(Refresh())

        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.button_led("TYPE"), LedState.DIM)
        self.assertEqual(controller.active_selection.notes, (64,))
        self.assertEqual(controller.pad_colour(4), PadColour.BRIGHT_WARM_YELLOW)
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_BLUE)

        _tap_type(controller)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
        self.assertEqual(controller.active_selection.notes, (64,))


class OverlayModalityTests(unittest.TestCase):
    def test_blocked_buttons_report_one_status_and_do_not_leak_edits(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        notes_before = _clip_note_snapshot(slot)
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        _enter_overlay(controller, clock)
        bridge.events.clear()
        selection_before = controller.active_selection
        armed_before = controller.armed_step_parameter
        seventh_led_before = controller.button_led("S1")

        for name in ("BROWSE", "SIZE", "S1", "S2", "ENCODER_PUSH"):
            with self.subTest(button=name):
                controller.handle(ButtonPress(name=name))
                controller.handle(ButtonRelease(name=name))
                self.assertEqual(controller.status_message, OVERLAY_ACTIVE_MESSAGE)
                self.assertEqual(
                    surface.status_messages[-1], OVERLAY_ACTIVE_MESSAGE
                )
                self.assertIn(OVERLAY_ACTIVE_MESSAGE, logs)

        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.pad_mode, PadMode.SELECT)
        self.assertEqual(controller.armed_step_parameter, armed_before)
        self.assertEqual(controller.button_led("S1"), seventh_led_before)
        self.assertEqual(controller.active_selection, selection_before)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(_clip_note_snapshot(slot), notes_before)
        self.assertEqual(bridge.events, [])

    def test_overlay_encoder_and_s3_s4_change_scales_not_device_bank(self):
        song, track, device = melodic_device_song(
            device=make_device("Drift", parameter_count=16, value=0.5)
        )
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.bank_number, 2)
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 1)
        surface.displays.clear()
        bridge.events.clear()

        controller.handle(EncoderDelta(delta=1))

        self.assertEqual(controller.scale_name, "Minor")
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.bank_number, 2)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(surface.displays, [2])
        self.assertEqual(bridge.events, [])

        controller.handle(ButtonPress(name="S3"))
        self.assertEqual(controller.scale_name, "Major Pentatonic")
        self.assertEqual(controller.display_value, 10)
        self.assertEqual(controller.bank_number, 2)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.bank_number, 2)

        _tap_type(controller)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.bank_number, 1)

    def test_transport_device_and_global_controls_stay_live_in_overlay(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)

        controller.handle(ButtonPress(name="SYNC"))
        self.assertTrue(song.is_playing)
        controller.handle(ButtonPress(name="SYNC"))
        self.assertFalse(song.is_playing)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)

        displays_before = len(surface.displays)
        controller.handle(ButtonPress(name="QUANT"))
        self.assertGreater(len(surface.displays), displays_before)

        controller.handle(ButtonPress(name="REVERSE"))
        self.assertEqual(song.undo_calls, 1)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)

        controller.handle(ButtonPress(name="CAPTURE"))
        self.assertTrue(controller.recording)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        controller.handle(ButtonPress(name="CAPTURE"))
        self.assertFalse(controller.recording)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)

    def test_knobs_and_faders_stay_live_in_overlay(self):
        song, track, device = melodic_device_song(
            device=make_device("Drift", parameter_count=8, value=0.5)
        )
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)

        controller.handle(KnobValue(index=0, value=64))
        controller.handle(KnobValue(index=0, value=64))
        controller.handle(FaderValue(index=0, value=64))
        controller.handle(FaderValue(index=0, value=64))

        self.assertNotEqual(device.parameters[0].value, 0.5)
        self.assertNotEqual(device.parameters[4].value, 0.5)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)


if __name__ == "__main__":
    unittest.main()
