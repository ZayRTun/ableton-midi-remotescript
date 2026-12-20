import unittest

from F1Main.controller import (
    NO_ACTIVE_SELECTION_MESSAGE,
    SCALE_WRITE_FAILED_MESSAGE,
    TYPE_HOLD_SECONDS,
    MelodicPickerMode,
    OverlayMode,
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
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import (
    FakeClock,
    build_controller,
    make_device,
    melodic_song,
)


CATALOG = [
    ("Major", [0, 2, 4, 5, 7, 9, 11]),
    ("Minor", [0, 2, 3, 5, 7, 8, 10]),
    ("Dorian", [0, 2, 3, 5, 7, 9, 10]),
    ("Whole Tone", [0, 2, 4, 6, 8, 10]),
    ("Major Pentatonic", [0, 2, 4, 7, 9]),
    ("Chromatic", list(range(12))),
    ("Zeta", [0, 2, 4, 5, 7, 9, 11]),
    ("alpha", [0, 2, 3]),
    ("Beta", [0, 2, 4, 7]),
    ("Gamma", [0, 4, 7]),
]
CATALOG_INTERVALS = {name: tuple(intervals) for name, intervals in CATALOG}


def _tap_type(controller):
    controller.handle(ButtonPress(name="TYPE"))
    controller.handle(ButtonRelease(name="TYPE"))


def _enter_overlay(controller, clock):
    controller.handle(ButtonPress(name="TYPE"))
    clock.advance(TYPE_HOLD_SECONDS)
    controller.tick()
    controller.handle(ButtonRelease(name="TYPE"))


def _press_encoder(controller, delta):
    controller.handle(EncoderDelta(delta=delta))


def _clip_note_snapshot(slot):
    return [
        (note.pitch, note.start_time, note.duration, note.velocity)
        for note in slot.clip.notes
    ]


class FlakyScaleClip(FakeClip):
    @property
    def scale_name(self):
        return self._scale_name

    @scale_name.setter
    def scale_name(self, value):
        song = self._song
        if song is not None:
            song.scale_write_attempts += 1
            if song.fail_writes:
                raise RuntimeError("scale write blocked")
        FakeClip.scale_name.fset(self, value)


class NoChromaticClip(FakeClip):
    @property
    def scale_name(self):
        return self._scale_name

    @scale_name.setter
    def scale_name(self, value):
        if value == "Chromatic":
            raise RuntimeError("Chromatic unsupported by Live clip")
        FakeClip.scale_name.fset(self, value)


class OverlayScaleEntryTests(unittest.TestCase):
    def test_overlay_entry_shows_active_scale_global_index_code(self):
        cases = (
            ("Major", CATALOG_INTERVALS["Major"], 1),
            ("Beta", CATALOG_INTERVALS["Beta"], 8),
            ("gamma", CATALOG_INTERVALS["Gamma"], 9),
        )
        for scale_name, intervals, expected_code in cases:
            with self.subTest(scale=scale_name):
                song, track = melodic_song(
                    scale_name=scale_name,
                    scale_intervals=list(intervals),
                    scale_catalog=CATALOG,
                )
                clock = FakeClock()
                controller, surface, logs, backend = build_controller(
                    song=song, clock=clock
                )

                _enter_overlay(controller, clock)

                self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
                self.assertEqual(controller.display_value, expected_code)
                self.assertEqual(surface.displays[-1], expected_code)

    def test_duplicate_scale_names_returning_different_case_are_merged(self):
        catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("major", [0, 2, 3]),
            ("Chromatic", list(range(12))),
        ]
        song, track = melodic_song(
            root_note=0, scale_name="Major", scale_catalog=catalog
        )
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 1)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual(controller.display_value, 2)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(controller.display_value, 1)

    def test_overlay_opens_in_bank_containing_active_other_scale(self):
        song, track = melodic_song(
            scale_name="Beta",
            scale_intervals=list(CATALOG_INTERVALS["Beta"]),
            scale_catalog=CATALOG,
        )
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )

        _enter_overlay(controller, clock)
        _press_encoder(controller, 1)

        self.assertEqual(controller.scale_name, "Gamma")
        self.assertEqual(controller.display_value, 9)


class OverlayScaleCyclingTests(unittest.TestCase):
    def test_encoder_cycles_scales_within_bank_with_wrap(self):
        song, track = melodic_song(
            root_note=2, scale_name="Major", scale_catalog=CATALOG
        )
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 1)

        _press_encoder(controller, 1)

        self.assertEqual(controller.scale_name, "Minor")
        self.assertEqual(
            controller.scale_intervals, CATALOG_INTERVALS["Minor"]
        )
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.notes, (62,))

        _tap_type(controller)
        bridge.events.clear()
        controller.handle(PadPress(index=2))
        controller.handle(PadRelease(index=2))
        self.assertEqual(bridge.events[0], ("on", 65, 100, 0))
        _enter_overlay(controller, clock)

        _press_encoder(controller, -1)
        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(controller.display_value, 1)

        _press_encoder(controller, -1)
        self.assertEqual(controller.scale_name, "Dorian")
        self.assertEqual(controller.display_value, 3)

        _press_encoder(controller, 1)
        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(controller.display_value, 1)

    def test_other_bank_sorted_case_insensitively_with_global_indices(self):
        catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("zeta", [0, 2, 4, 5, 7, 9, 11]),
            ("Alpha", [0, 2, 4, 7]),
            ("beta", [0, 4, 7]),
            ("Chromatic", list(range(12))),
        ]
        song, track = melodic_song(
            scale_name="Major", scale_catalog=catalog
        )
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 1)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual(controller.display_value, 2)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Alpha")
        self.assertEqual(controller.display_value, 3)

        _press_encoder(controller, 1)
        self.assertEqual(controller.scale_name, "beta")
        self.assertEqual(controller.display_value, 4)

        _press_encoder(controller, 1)
        self.assertEqual(controller.scale_name, "zeta")
        self.assertEqual(controller.display_value, 5)

        _press_encoder(controller, 1)
        self.assertEqual(controller.scale_name, "Alpha")
        self.assertEqual(controller.display_value, 3)


class OverlayBankSwitchingTests(unittest.TestCase):
    def test_s3_s4_switch_banks_cyclically_and_do_not_change_device_bank(self):
        device = make_device("Drift", parameter_count=16, value=0.5)
        track = FakeTrack(name="Synth", devices=[device])
        track.view.selected_device = device
        song = FakeSong(
            tracks=[track],
            root_note=0,
            scale_name="Major",
            scale_catalog=CATALOG,
        )
        song.select_track(track)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.bank_number, 2)
        _enter_overlay(controller, clock)

        controller.handle(ButtonPress(name="S4"))

        self.assertEqual(controller.scale_name, "Major Pentatonic")
        self.assertEqual(
            controller.scale_intervals,
            CATALOG_INTERVALS["Major Pentatonic"],
        )
        self.assertEqual(controller.display_value, 4)
        self.assertEqual(controller.bank_number, 2)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "alpha")
        self.assertEqual(controller.display_value, 7)
        self.assertEqual(controller.bank_number, 2)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.bank_number, 2)

        controller.handle(ButtonPress(name="S3"))
        self.assertEqual(controller.scale_name, "alpha")
        self.assertEqual(controller.display_value, 7)

        controller.handle(ButtonPress(name="S3"))
        self.assertEqual(controller.scale_name, "Major Pentatonic")
        self.assertEqual(controller.display_value, 4)
        self.assertEqual(controller.bank_number, 2)

        _tap_type(controller)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.bank_number, 1)

    def test_bank_switching_skips_empty_banks(self):
        catalog = [
            ("Whole Tone", [0, 2, 4, 6, 8, 10]),
            ("Zeta", [0, 2, 4, 5, 7, 9, 11]),
        ]
        song, track = melodic_song(
            scale_name="Whole Tone",
            scale_intervals=[0, 2, 4, 6, 8, 10],
            scale_catalog=catalog,
        )
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 1)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Zeta")
        self.assertEqual(controller.display_value, 3)

        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Whole Tone")
        self.assertEqual(controller.display_value, 1)

        controller.handle(ButtonPress(name="S3"))
        self.assertEqual(controller.scale_name, "Zeta")
        self.assertEqual(controller.display_value, 3)

    def test_overlay_bank_switch_failure_keeps_state_and_overlay(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(
            tracks=[track],
            root_note=0,
            scale_name="Major",
            scale_catalog=CATALOG,
        )
        song.select_track(track)
        song.fail_writes = True
        song.scale_write_attempts = 0
        slot = track.clip_slots[0]
        slot._clip = FlakyScaleClip(4.0, song=song, scale_name="Major")
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        display_before = controller.display_value
        selection_before = controller.active_selection

        controller.handle(ButtonPress(name="S4"))

        self.assertEqual(controller.status_message, SCALE_WRITE_FAILED_MESSAGE)
        self.assertEqual(surface.status_messages[-1], SCALE_WRITE_FAILED_MESSAGE)
        self.assertIn(SCALE_WRITE_FAILED_MESSAGE, logs)
        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.active_selection, selection_before)
        self.assertEqual(controller.display_value, display_before)

        song.fail_writes = False
        controller.handle(ButtonPress(name="S4"))

        self.assertEqual(controller.scale_name, "Major Pentatonic")
        self.assertEqual(controller.display_value, 4)
        self.assertEqual(song.scale_write_attempts, 2)


class UnknownActiveScaleTests(unittest.TestCase):
    def test_unknown_active_scale_is_injected_into_other_and_navigable(self):
        catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Chromatic", list(range(12))),
            ("Zeta", [0, 2, 4, 7]),
        ]
        intervals = [0, 1, 4, 5, 7, 8, 10]
        song, track = melodic_song(
            root_note=0,
            scale_name="Phrygian Dominant",
            scale_intervals=intervals,
            scale_catalog=catalog,
        )
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        controller.handle(PadPress(index=1))
        self.assertEqual(controller.active_selection.notes, (61,))
        controller.handle(PadRelease(index=1))
        bridge.events.clear()

        _enter_overlay(controller, clock)

        self.assertEqual(controller.display_value, 3)

        _press_encoder(controller, 1)

        self.assertEqual(controller.scale_name, "Zeta")
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)

    def test_unrecognized_active_scale_starts_in_other_bank(self):
        catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Zeta", [0, 2, 4, 7]),
        ]
        song, track = melodic_song(
            root_note=0,
            scale_name="Broken Scale",
            scale_intervals=[],
            scale_catalog=catalog,
        )
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        self.assertIsNone(controller.display_value)

        _press_encoder(controller, 1)

        self.assertEqual(controller.scale_name, "Zeta")
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)


class ScaleChangeResetTests(unittest.TestCase):
    def test_successful_scale_change_retains_chord_modifiers_and_clip_notes(self):
        song, track = melodic_song(
            root_note=0, scale_name="Major", scale_catalog=CATALOG
        )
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
        _tap_type(controller)
        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonPress(name="S2"))
        controller.handle(PadPress(index=3))
        controller.handle(PadRelease(index=3))
        _enter_overlay(controller, clock)

        _press_encoder(controller, 1)

        self.assertEqual(controller.scale_name, "Minor")
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(
            controller.active_selection.notes, (63, 67, 70, 72)
        )
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)
        self.assertEqual(controller.button_led("TYPE"), LedState.DIM)
        self.assertEqual(_clip_note_snapshot(slot), notes_before)

        _tap_type(controller)
        self.assertEqual(controller.overlay_mode, OverlayMode.NONE)
        self.assertEqual(controller.active_selection.notes, (63, 67, 70, 72))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

    def test_successful_scale_change_resets_window_to_octave_three_root(self):
        song, track = melodic_song(
            root_note=0,
            scale_name="Chromatic",
            scale_intervals=list(range(12)),
            scale_catalog=CATALOG,
        )
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        _press_encoder(controller, 20)
        self.assertEqual(controller.active_selection.pad_index, 15)
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 6)

        _press_encoder(controller, 1)

        self.assertEqual(controller.scale_name, "Major Pentatonic")
        self.assertEqual(controller.display_value, 4)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.notes, (60,))

        _tap_type(controller)
        bridge.events.clear()
        controller.handle(PadPress(index=5))
        controller.handle(PadRelease(index=5))
        self.assertEqual(controller.active_selection.pad_index, 5)
        self.assertEqual(controller.active_selection.notes, (72,))
        self.assertEqual(bridge.events[0], ("on", 72, 100, 0))

    def test_short_scale_change_resets_to_octave_three_root_and_off_pads(self):
        catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Fifth", [0, 7]),
            ("Chromatic", list(range(12))),
        ]
        song, track = melodic_song(
            root_note=0, scale_name="Major", scale_catalog=catalog
        )
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        _enter_overlay(controller, clock)
        controller.handle(ButtonPress(name="S4"))
        controller.handle(ButtonPress(name="S4"))

        self.assertEqual(controller.scale_name, "Fifth")
        self.assertEqual(controller.scale_intervals, (0, 7))
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.notes, (60,))

        _tap_type(controller)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(11), PadColour.DIM_BLUE)
        for index in range(12, 16):
            self.assertEqual(controller.pad_colour(index), PadColour.OFF)

        selection_before = controller.active_selection
        bridge.events.clear()
        controller.handle(PadPress(index=12))
        controller.handle(PadRelease(index=12))
        self.assertEqual(controller.status_message, NO_ACTIVE_SELECTION_MESSAGE)
        self.assertEqual(controller.active_selection, selection_before)
        self.assertEqual(bridge.events, [])

        _tap_type(controller)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.active_selection.notes, (60, 72, 84))
        self.assertEqual(controller.pad_colour(8), PadColour.OFF)

    def test_short_scale_root_change_reset_keeps_octave_three_root(self):
        song, track = melodic_song(
            root_note=0,
            scale_name="Fifth",
            scale_intervals=[0, 7],
            scale_catalog=[
                ("Major", [0, 2, 4, 5, 7, 9, 11]),
                ("Fifth", [0, 7]),
            ],
        )
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        self.assertEqual(controller.active_selection.notes, (60,))
        _enter_overlay(controller, clock)

        controller.handle(PadPress(index=2))
        controller.handle(PadRelease(index=2))

        self.assertEqual(controller.scale_root_note, 2)
        self.assertEqual(song.root_note, 0)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.notes, (62,))
        self.assertEqual(controller.display_value, 3)

        _tap_type(controller)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(10), PadColour.BRIGHT_WARM_YELLOW)
        for index in range(11, 16):
            self.assertEqual(controller.pad_colour(index), PadColour.OFF)

    def test_selecting_already_active_scale_shows_code_without_write_or_reset(self):
        song, track = melodic_song(
            root_note=0, scale_name="Major", scale_catalog=CATALOG
        )
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        controller.handle(PadPress(index=4))
        controller.handle(PadRelease(index=4))
        selection_before = controller.active_selection
        writes = []
        backend.set_song_scale_name = (
            lambda name: writes.append(name) or False
        )
        _enter_overlay(controller, clock)

        _press_encoder(controller, 3)

        self.assertEqual(writes, [])
        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.active_selection, selection_before)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)

    def test_scale_write_failure_keeps_state_and_allows_retry(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(
            tracks=[track],
            root_note=0,
            scale_name="Major",
            scale_catalog=CATALOG,
        )
        song.select_track(track)
        song.fail_writes = True
        song.scale_write_attempts = 0
        slot = track.clip_slots[0]
        slot._clip = FlakyScaleClip(4.0, song=song, scale_name="Major")
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        controller.handle(PadPress(index=4))
        controller.handle(PadRelease(index=4))
        selection_before = controller.active_selection
        _enter_overlay(controller, clock)
        display_before = controller.display_value

        _press_encoder(controller, 1)

        self.assertEqual(controller.status_message, SCALE_WRITE_FAILED_MESSAGE)
        self.assertEqual(surface.status_messages[-1], SCALE_WRITE_FAILED_MESSAGE)
        self.assertIn(SCALE_WRITE_FAILED_MESSAGE, logs)
        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(
            controller.scale_intervals, CATALOG_INTERVALS["Major"]
        )
        self.assertEqual(controller.display_value, display_before)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.active_selection, selection_before)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_WARM_YELLOW)

        song.fail_writes = False
        _press_encoder(controller, 1)

        self.assertEqual(controller.scale_name, "Minor")
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(song.scale_write_attempts, 2)


class ArbitraryIntervalSelectionTests(unittest.TestCase):
    def test_chromatic_and_three_note_scales_work_in_notes_chords_and_steps(self):
        catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Chromatic", list(range(12))),
            ("Triad", [0, 4, 7]),
        ]
        song, track = melodic_song(
            root_note=0, scale_name="Major", scale_catalog=catalog
        )
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        _enter_overlay(controller, clock)

        controller.handle(ButtonPress(name="S4"))

        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual(controller.display_value, 2)
        _tap_type(controller)

        controller.handle(PadPress(index=3))
        controller.handle(PadRelease(index=3))
        self.assertEqual(controller.active_selection.notes, (63,))
        self.assertEqual(bridge.events[0], ("on", 63, 100, 0))
        bridge.events.clear()

        _tap_type(controller)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))

        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            [(note.pitch, note.start_time) for note in track.clip_slots[0].clip.notes],
            [(60, 0.0), (64, 0.0), (67, 0.0)],
        )

        controller.handle(ButtonPress(name="BROWSE"))
        _enter_overlay(controller, clock)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Triad")
        self.assertEqual(controller.display_value, 3)
        _tap_type(controller)
        _tap_type(controller)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(controller.active_selection.notes, (60,))

        controller.handle(PadPress(index=3))
        controller.handle(PadRelease(index=3))
        self.assertEqual(controller.active_selection.notes, (72,))

        _tap_type(controller)
        self.assertEqual(controller.active_selection.notes, (60, 67, 76))


class ExternalScaleRefreshTests(unittest.TestCase):
    def test_external_scale_change_while_overlay_open_syncs_bank_and_stays_open(self):
        catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Chromatic", list(range(12))),
            ("Alpha", [0, 2, 4, 7]),
            ("Zeta", [0, 2, 3]),
        ]
        song, track = melodic_song(
            root_note=0, scale_name="Major", scale_catalog=catalog
        )
        clip = FakeClip(4.0, song=song, scale_name="Major")
        track.clip_slots[0]._clip = clip
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 1)

        clip.scale_name = "Zeta"
        clip.scale_intervals = [0, 2, 3]
        controller.handle(Refresh())

        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.button_led("TYPE"), LedState.DIM)
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_WARM_YELLOW)

        _press_encoder(controller, 1)

        self.assertEqual(controller.scale_name, "Alpha")
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)

    def test_tick_detects_external_scale_change_and_syncs_open_overlay(self):
        catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Chromatic", list(range(12))),
            ("Alpha", [0, 2, 4, 7]),
            ("Zeta", [0, 2, 3]),
        ]
        song, track = melodic_song(
            root_note=0, scale_name="Major", scale_catalog=catalog
        )
        clip = FakeClip(4.0, song=song, scale_name="Major")
        track.clip_slots[0]._clip = clip
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 1)

        clip.scale_name = "Zeta"
        clip.scale_intervals = [0, 2, 3]
        controller.tick()

        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.button_led("TYPE"), LedState.DIM)
        self.assertEqual(controller.active_selection.notes, (60,))

        _press_encoder(controller, 1)

        self.assertEqual(controller.scale_name, "Alpha")
        self.assertEqual(controller.display_value, 3)
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)


class LiveCatalogCompatibilityTests(unittest.TestCase):
    def test_live_diminished_names_map_to_pentatonic_bank_before_other(self):
        catalog = [
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Minor", [0, 2, 3, 5, 7, 8, 10]),
            ("Dorian", [0, 2, 3, 5, 7, 9, 10]),
            ("Phrygian", [0, 1, 3, 5, 7, 8, 10]),
            ("Lydian", [0, 2, 4, 6, 7, 9, 11]),
            ("Mixolydian", [0, 2, 4, 5, 7, 9, 10]),
            ("Locrian", [0, 1, 3, 5, 6, 8, 10]),
            ("Harmonic Minor", [0, 2, 3, 5, 7, 8, 11]),
            ("Melodic Minor", [0, 2, 3, 5, 7, 9, 11]),
            ("Major Pentatonic", [0, 2, 4, 7, 9]),
            ("Minor Pentatonic", [0, 3, 5, 7, 10]),
            ("Minor Blues", [0, 3, 5, 6, 7, 10]),
            ("Whole Tone", [0, 2, 4, 6, 8, 10]),
            ("Half-whole Dim.", [0, 1, 3, 4, 6, 7, 9, 10]),
            ("Whole-half Dim.", [0, 2, 3, 5, 6, 8, 9, 11]),
            ("8-Tone Spanish", [0, 1, 3, 4, 5, 6, 8, 10]),
        ]
        song, track = melodic_song(
            root_note=0,
            scale_name="Major",
            scale_intervals=[0, 2, 4, 5, 7, 9, 11],
            scale_catalog=catalog,
        )
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 1)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Major Pentatonic")
        self.assertEqual(controller.display_value, 10)
        # Penta has six curated scales plus synthesized Chromatic (16).
        for _ in range(6):
            _press_encoder(controller, 1)
        self.assertEqual(controller.display_value, 16)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "8-Tone Spanish")
        self.assertEqual(controller.display_value, 17)

    def test_chromatic_rejected_by_live_uses_f1_local_chromatic_mode(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(
            tracks=[track],
            root_note=0,
            scale_name="Major",
            scale_catalog=CATALOG,
        )
        song.select_track(track)
        clip = NoChromaticClip(4.0, song=song, scale_name="Major")
        track.clip_slots[0]._clip = clip
        bridge = FakeNoteBridge()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge, clock=clock
        )
        _enter_overlay(controller, clock)
        controller.handle(ButtonPress(name="S4"))
        self.assertEqual(controller.scale_name, "Major Pentatonic")
        # Encoder counter-clockwise wraps from Major Pentatonic to Chromatic.
        _press_encoder(controller, -1)

        self.assertEqual(controller.display_value, 6)
        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual(clip.scale_name, "Major Pentatonic")
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertNotEqual(controller.status_message, SCALE_WRITE_FAILED_MESSAGE)

        controller.handle(PadPress(index=1))
        controller.handle(PadRelease(index=1))
        self.assertEqual(clip.root_note, 1)
        _tap_type(controller)

        bridge.events.clear()
        controller.handle(PadPress(index=2))
        controller.handle(PadRelease(index=2))
        self.assertEqual(controller.active_selection.notes, (63,))
        self.assertEqual(bridge.events[0], ("on", 63, 100, 0))

        # Selecting a Live scale exits local Chromatic mode.
        _enter_overlay(controller, clock)
        self.assertEqual(controller.display_value, 6)
        controller.handle(ButtonPress(name="S3"))
        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(controller.display_value, 1)
        _tap_type(controller)
        controller.handle(PadPress(index=2))
        controller.handle(PadRelease(index=2))
        self.assertEqual(controller.active_selection.notes, (65,))

    def test_local_chromatic_exits_on_external_live_scale_change(self):
        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(
            tracks=[track],
            root_note=0,
            scale_name="Major",
            scale_catalog=CATALOG,
        )
        song.select_track(track)
        clip = NoChromaticClip(4.0, song=song, scale_name="Major")
        track.clip_slots[0]._clip = clip
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, clock=clock
        )
        _enter_overlay(controller, clock)
        controller.handle(ButtonPress(name="S4"))
        _press_encoder(controller, -1)
        self.assertEqual(controller.display_value, 6)
        self.assertEqual(controller.scale_name, "Chromatic")

        clip.scale_name = "Minor"
        controller.handle(Refresh())
        self.assertEqual(controller.overlay_mode, OverlayMode.SCALE_KEY)
        self.assertEqual(controller.scale_name, "Minor")
        self.assertEqual(controller.active_selection.notes, (60,))
        _tap_type(controller)
        controller.handle(PadPress(index=1))
        controller.handle(PadRelease(index=1))
        self.assertEqual(controller.active_selection.notes, (62,))

if __name__ == "__main__":
    unittest.main()
