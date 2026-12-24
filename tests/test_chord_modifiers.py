import unittest

from F1Main.backend import TrackMode
from F1Main.controller import (
    NO_ACTIVE_SELECTION_MESSAGE,
    STEP_AUDITION_DURATION,
    MelodicPickerMode,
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
from tests.fakes.framework import (
    disable_f1bridge_coremidi,
    disable_f1hid_helper,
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
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import build_controller, melodic_song

install_fake_framework()


def _press(controller, name):
    controller.handle(ButtonPress(name=name))
    if name == "TYPE":
        controller.handle(ButtonRelease(name="TYPE"))


class ChordFormulaSelectionTests(unittest.TestCase):
    def test_s1_cycles_scale_bound_formulas_with_display_led_and_voicing(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _press(controller, "TYPE")
        expected = (
            ((60, 64, 67), LedState.OFF),
            ((60, 64, 67, 71), LedState.BRIGHT),
            ((60, 64, 67, 71, 74), LedState.BRIGHT),
            ((60, 65, 67), LedState.OFF),
            ((60, 67), LedState.OFF),
            ((60, 64), LedState.OFF),
            ((60, 65, 71), LedState.BRIGHT),
            ((60, 72), LedState.OFF),
        )
        self.assertEqual(controller.active_selection.notes, expected[0][0])
        self.assertEqual(controller.button_led("S1"), LedState.OFF)
        self.assertEqual(surface.button_leds.get("S1"), LedState.OFF)

        for press_count in range(1, len(expected) + 1):
            _press(controller, "S1")
            formula_index = press_count % len(expected)
            notes, led = expected[formula_index]
            self.assertEqual(controller.active_selection.notes, notes)
            self.assertEqual(controller.display_value, formula_index + 1)
            self.assertEqual(
                surface.displays[-1], formula_index + 1
            )
            self.assertEqual(controller.button_led("S1"), led)
            self.assertEqual(surface.button_leds["S1"], led)

    def test_s1_cycles_chromatic_formulas_with_display_led_and_voicing(self):
        song, track = melodic_song(
            root_note=0, scale_intervals=list(range(12))
        )
        controller, surface, logs, backend = build_controller(song=song)
        _press(controller, "TYPE")
        expected = (
            ((60, 64, 67), LedState.OFF),
            ((60, 63, 67), LedState.OFF),
            ((60, 65, 67), LedState.OFF),
            ((60, 64, 67, 71), LedState.BRIGHT),
            ((60, 63, 67, 70), LedState.BRIGHT),
            ((60, 64, 67, 70), LedState.BRIGHT),
            ((60, 64, 67, 70, 74), LedState.BRIGHT),
            ((60, 63, 66, 70), LedState.BRIGHT),
            ((60, 63, 66, 69), LedState.BRIGHT),
            ((60, 64, 68), LedState.OFF),
            ((60, 72), LedState.OFF),
            ((60, 65), LedState.OFF),
            ((60, 67), LedState.OFF),
            ((60, 65, 70, 75), LedState.BRIGHT),
            ((60, 65, 71), LedState.OFF),
        )
        self.assertEqual(controller.active_selection.notes, expected[0][0])
        self.assertEqual(controller.button_led("S1"), LedState.OFF)

        for press_count in range(1, len(expected) + 1):
            _press(controller, "S1")
            formula_index = press_count % len(expected)
            notes, led = expected[formula_index]
            self.assertEqual(controller.active_selection.notes, notes)
            self.assertEqual(controller.display_value, formula_index + 1)
            self.assertEqual(
                surface.displays[-1], formula_index + 1
            )
            self.assertEqual(controller.button_led("S1"), led)
            self.assertEqual(surface.button_leds["S1"], led)

    def test_formula_change_updates_audition_voicing_and_pad_colours(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _press(controller, "TYPE")
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))

        _press(controller, "S1")

        self.assertEqual(controller.active_selection.notes, (60, 64, 67, 71))
        self.assertEqual(controller.active_selection.display_code, 1)
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)
        self.assertEqual(surface.button_leds["S1"], LedState.BRIGHT)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)

        bridge.events.clear()
        controller.handle(PadPress(index=1))  # degree 2 seventh chord
        self.assertEqual(
            bridge.events,
            [
                ("on", 62, 100, 0),
                ("on", 65, 100, 0),
                ("on", 69, 100, 0),
                ("on", 72, 100, 0),
            ],
        )
        controller.handle(PadRelease(index=1))
        self.assertEqual(
            bridge.events,
            [
                ("on", 62, 100, 0),
                ("on", 65, 100, 0),
                ("on", 69, 100, 0),
                ("on", 72, 100, 0),
                ("off", 62, 0),
                ("off", 65, 0),
                ("off", 69, 0),
                ("off", 72, 0),
            ],
        )

    def test_formula_indices_and_inversion_retain_across_context_changes(self):
        song, track = melodic_song(root_note=0, clip_slots_count=2)
        clip = FakeClip(4.0, song=song, scale_name="Major")
        track.clip_slots[0]._clip = clip
        track2 = FakeTrack(name="Synth 2", devices=[FakeDevice(name="Drift")])
        controller, surface, logs, backend = build_controller(song=song)
        _press(controller, "TYPE")
        _press(controller, "S1")  # Seventh
        _press(controller, "S1")  # Ninth
        _press(controller, "S2")  # 1st inversion
        scale_bound_ninth_inverted = (64, 67, 71, 72, 74)
        self.assertEqual(
            controller.active_selection.notes, scale_bound_ninth_inverted
        )

        _press(controller, "TYPE")  # Notes
        _press(controller, "TYPE")  # Chords
        self.assertEqual(
            controller.active_selection.notes, scale_bound_ninth_inverted
        )
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)

        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())
        self.assertEqual(
            controller.active_selection.notes, scale_bound_ninth_inverted
        )

        song.select_track(track2)
        controller.handle(Refresh())
        self.assertEqual(
            controller.active_selection.notes, scale_bound_ninth_inverted
        )

        song.select_track(track, clip_slot_index=0)
        clip.scale_name = "Chromatic"
        clip.scale_intervals = list(range(12))
        controller.handle(Refresh())
        self.assertEqual(controller.active_selection.notes, (64, 67, 72))
        self.assertEqual(controller.button_led("S1"), LedState.OFF)

        for _ in range(4):
            _press(controller, "S1")  # Minor 7 (chromatic formula index 5)
        self.assertEqual(controller.display_value, 5)
        self.assertEqual(
            controller.active_selection.notes, (63, 67, 70, 72)
        )
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)

        clip.scale_name = "Major"
        clip.scale_intervals = [0, 2, 4, 5, 7, 9, 11]
        controller.handle(Refresh())
        self.assertEqual(
            controller.active_selection.notes, scale_bound_ninth_inverted
        )
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)

        clip.scale_name = "Chromatic"
        clip.scale_intervals = list(range(12))
        controller.handle(Refresh())
        self.assertEqual(
            controller.active_selection.notes, (63, 67, 70, 72)
        )

        clip.scale_name = "Major"
        clip.scale_intervals = [0, 2, 4, 5, 7, 9, 11]
        clip.root_note = 2
        controller.handle(Refresh())
        self.assertEqual(
            controller.active_selection.notes, (66, 69, 73, 74, 76)
        )

    def test_formula_and_inversion_defaults_reset_on_reload(self):
        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(song=song)
        _press(controller, "TYPE")
        _press(controller, "S1")
        _press(controller, "S1")
        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (64, 67, 71, 72, 74))

        reloaded, surface, logs, backend = build_controller(song=song)
        _press(reloaded, "TYPE")
        self.assertEqual(reloaded.active_selection.notes, (60, 64, 67))
        self.assertEqual(reloaded.button_led("S1"), LedState.OFF)
        _press(reloaded, "S2")
        self.assertEqual(reloaded.display_value, 1)
        self.assertEqual(reloaded.active_selection.notes, (64, 67, 72))


class ChordInversionTests(unittest.TestCase):
    def test_s2_cycles_triads_root_first_second_and_shows_number(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _press(controller, "TYPE")

        self.assertEqual(controller.active_selection.notes, (60, 64, 67))
        self.assertIsNone(controller.display_value)

        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (64, 67, 72))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(surface.displays[-1], 1)

        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (67, 72, 76))
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(surface.displays[-1], 2)

        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))
        self.assertEqual(controller.display_value, 0)
        self.assertEqual(surface.displays[-1], 0)

    def test_inversion_applies_to_selected_degree_and_auditions_voicing(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _press(controller, "TYPE")
        controller.handle(PadPress(index=1))  # degree 2: D F A
        controller.handle(PadRelease(index=1))
        bridge.events.clear()

        _press(controller, "S2")

        self.assertEqual(controller.active_selection.notes, (65, 69, 74))
        self.assertEqual(controller.active_selection.pad_index, 1)
        self.assertEqual(controller.display_value, 1)
        controller.handle(PadPress(index=1))
        self.assertEqual(
            bridge.events,
            [
                ("on", 65, 100, 0),
                ("on", 69, 100, 0),
                ("on", 74, 100, 0),
            ],
        )
        controller.handle(PadRelease(index=1))
        self.assertEqual(
            bridge.events[-3:],
            [("off", 65, 0), ("off", 69, 0), ("off", 74, 0)],
        )

    def test_chord_voicings_across_scales_triads_sevenths_and_inversions(self):
        cases = [
            (
                "major",
                0,
                (0, 2, 4, 5, 7, 9, 11),
                {
                    "triad": (
                        (60, 64, 67),
                        (64, 67, 72),
                        (67, 72, 76),
                    ),
                    "seventh": (
                        (60, 64, 67, 71),
                        (64, 67, 71, 72),
                        (67, 71, 72, 76),
                    ),
                },
            ),
            (
                "minor",
                9,
                (0, 2, 3, 5, 7, 8, 10),
                {
                    "triad": (
                        (69, 72, 76),
                        (72, 76, 81),
                        (76, 81, 84),
                    ),
                    "seventh": (
                        (69, 72, 76, 79),
                        (72, 76, 79, 81),
                        (76, 79, 81, 84),
                    ),
                },
            ),
            (
                "pentatonic",
                0,
                (0, 2, 4, 7, 9),
                {
                    "triad": (
                        (60, 64, 69),
                        (64, 69, 72),
                        (69, 72, 76),
                    ),
                    "seventh": (
                        (60, 64, 69, 74),
                        (64, 69, 72, 74),
                        (69, 72, 74, 76),
                    ),
                },
            ),
            (
                "three-note",
                0,
                (0, 4, 7),
                {
                    "triad": (
                        (60, 67, 76),
                        (67, 72, 76),
                        (72, 76, 79),
                    ),
                    "seventh": (
                        (60, 67, 76, 84),
                        (67, 72, 76, 84),
                        (72, 76, 79, 84),
                    ),
                },
            ),
        ]
        for (
            label,
            root_note,
            intervals,
            expected,
        ) in cases:
            with self.subTest(scale=label):
                song, _ = melodic_song(
                    root_note=root_note, scale_intervals=list(intervals)
                )
                controller, surface, logs, backend = build_controller(song=song)
                _press(controller, "TYPE")

                for inversion in (0, 1, 2):
                    if inversion > 0:
                        _press(controller, "S2")
                    self.assertEqual(
                        controller.active_selection.notes,
                        expected["triad"][inversion],
                    )
                    if inversion > 0:
                        self.assertEqual(controller.display_value, inversion)

                _press(controller, "S2")  # wrap back to root inversion
                self.assertEqual(controller.display_value, 0)
                _press(controller, "S1")
                self.assertEqual(
                    controller.active_selection.notes,
                    expected["seventh"][0],
                )
                for inversion in (1, 2):
                    _press(controller, "S2")
                    self.assertEqual(
                        controller.active_selection.notes,
                        expected["seventh"][inversion],
                    )
                    self.assertEqual(controller.display_value, inversion)


class ChordModifierPresenceAndStepsTests(unittest.TestCase):
    def test_presence_hint_reflects_current_seventh_and_inversion_voicing(self):
        song, track = melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    # Degree 2 root-position triad (D F A) at step 1.
                    {"pitch": 62, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 65, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 69, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                    # Degree 2 first-inversion triad (F A D+12) at step 2.
                    {"pitch": 65, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                    {"pitch": 69, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                    {"pitch": 74, "start_time": 0.25, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        controller, surface, logs, backend = build_controller(song=song)
        _press(controller, "TYPE")

        # Degree 1 is active; degree 2's root triad is present.
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)

        # Seventh formula: the degree 2 seventh chord is not present.
        _press(controller, "S1")
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)

        # Cycling through the remaining scale-bound formulas wraps to Triad.
        for _ in range(7):
            _press(controller, "S1")
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)

        # First inversion: degree 2's first-inversion triad is present.
        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (64, 67, 72))
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_GREEN)

        # Second inversion: degree 2's second-inversion triad is not present.
        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (67, 72, 76))
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)

    def test_steps_placed_with_seventh_and_inversion_match_and_remove_as_voicing(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _press(controller, "TYPE")
        _press(controller, "S1")
        _press(controller, "S2")
        self.assertEqual(
            controller.active_selection.notes,
            (64, 67, 71, 72),
        )
        _press(controller, "BROWSE")

        controller.handle(PadPress(index=0))

        slot = track.clip_slots[0]
        self.assertFalse(slot.has_clip)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in controller.held_step_notes
            ],
            [
                (64, 0.0, 0.25, 100),
                (67, 0.0, 0.25, 100),
                (71, 0.0, 0.25, 100),
                (72, 0.0, 0.25, 100),
            ],
        )
        self.assertEqual(bridge.events, [])
        self.assertEqual(controller.held_step_index, 0)
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)
        controller.handle(PadRelease(index=0))
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in slot.clip.notes
            ],
            [
                (64, 0.0, 0.25, 100),
                (67, 0.0, 0.25, 100),
                (71, 0.0, 0.25, 100),
                (72, 0.0, 0.25, 100),
            ],
        )
        self.assertEqual(controller.held_step_index, None)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

        controller.handle(PadPress(index=0))  # OFF: silent removal
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)
        controller.handle(PadRelease(index=0))

        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(len(bridge.events), 0)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

    def test_switching_voicing_updates_selection_and_never_rewrites_clip_notes(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _press(controller, "TYPE")
        _press(controller, "BROWSE")
        controller.handle(PadPress(index=0))  # place root triad at step 1
        controller.handle(PadRelease(index=0))
        clip = track.clip_slots[0].clip
        placed = [
            (n.pitch, n.start_time, n.duration, n.velocity)
            for n in clip.notes
        ]
        self.assertEqual(
            placed,
            [
                (60, 0.0, 0.25, 100),
                (64, 0.0, 0.25, 100),
                (67, 0.0, 0.25, 100),
            ],
        )

        _press(controller, "BROWSE")  # back to Select
        _press(controller, "S2")  # 1st inversion
        self.assertEqual(controller.active_selection.notes, (64, 67, 72))
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in clip.notes
            ],
            placed,
        )
        _press(controller, "S1")  # seventh + 1st inversion
        self.assertEqual(
            controller.active_selection.notes,
            (64, 67, 71, 72),
        )
        self.assertEqual(
            [
                (n.pitch, n.start_time, n.duration, n.velocity)
                for n in clip.notes
            ],
            placed,
        )

        # The old step is occupied by another voicing: visible dim green.
        # Holding it keeps notes; releasing without an edit clears it.
        _press(controller, "BROWSE")
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_GREEN)
        controller.handle(PadPress(index=0))
        self.assertEqual(len(clip.notes), 3)
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)
        controller.handle(PadRelease(index=0))
        self.assertEqual(clip.notes, [])
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

        # The next press on the empty step adds the active voicing as one event.
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(64, 0.0), (67, 0.0), (71, 0.0), (72, 0.0)],
        )
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

        events_before_off = len(bridge.events)
        controller.handle(PadPress(index=0))  # hold does not delete yet
        self.assertEqual(len(clip.notes), 4)
        self.assertEqual(len(bridge.events), events_before_off)
        self.assertEqual(controller.pad_colour(0), PadColour.CYAN)
        controller.handle(PadRelease(index=0))
        self.assertEqual(clip.notes, [])
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)


class ChordModifierNoOpTests(unittest.TestCase):
    def test_s1_s2_are_noops_in_drum_mode(self):
        drum_rack = make_drum_rack((36, 37))
        track = FakeTrack(name="Drums", devices=[drum_rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        self.assertEqual(controller.active_selection.notes, (36,))

        _press(controller, "S1")
        _press(controller, "S2")

        self.assertEqual(controller.active_selection.notes, (36,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.button_led("S1"), LedState.OFF)
        self.assertIsNone(controller.display_value)
        self.assertEqual(surface.displays, [])
        self.assertEqual(bridge.events, [])

    def test_s1_s2_are_noops_in_melodic_notes_submode(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        display_before = controller.display_value
        displays_before = list(surface.displays)
        bridge.events.clear()

        _press(controller, "S1")
        _press(controller, "S2")

        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(controller.active_selection.display_code, 1)
        self.assertEqual(controller.button_led("S1"), LedState.OFF)
        self.assertEqual(controller.display_value, display_before)
        self.assertEqual(surface.displays, displays_before)
        self.assertEqual(bridge.events, [])

    def test_s1_s2_in_steps_mode_navigate_pages_not_formulas(self):
        song, track = melodic_song(root_note=0)
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _press(controller, "TYPE")
        _press(controller, "BROWSE")
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))

        controller.handle(ButtonPress(name="S2"))
        controller.handle(ButtonRelease(name="S2"))

        self.assertEqual(controller.step_page, 2)
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))
        # S LEDs show only the running playhead page; selected page is on
        # the display.
        self.assertEqual(controller.button_led("S1"), LedState.OFF)
        self.assertEqual(controller.button_led("S2"), LedState.OFF)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(surface.displays, [2])
        self.assertEqual(bridge.events, [])

        # Returning to Select keeps the selected Steps page; S2 now works.
        _press(controller, "BROWSE")
        self.assertEqual(controller.step_page, 2)
        self.assertEqual(controller.active_selection.notes, (60, 64, 67))
        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (64, 67, 72))
        self.assertEqual(controller.display_value, 1)

    def test_s2_in_steps_mode_does_not_advance_inversion_with_formula_enabled(self):
        song, track = melodic_song(root_note=0)
        controller, surface, logs, backend = build_controller(song=song)
        _press(controller, "TYPE")
        _press(controller, "S1")
        seventh_root = controller.active_selection.notes
        self.assertEqual(seventh_root, (60, 64, 67, 71))
        self.assertEqual(controller.display_value, 2)
        _press(controller, "BROWSE")
        surface.displays.clear()

        _press(controller, "S2")

        self.assertEqual(controller.active_selection.notes, seventh_root)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(surface.displays, [])

        _press(controller, "BROWSE")
        self.assertEqual(controller.active_selection.notes, seventh_root)
        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (64, 67, 71, 72))
        self.assertEqual(controller.display_value, 1)


class ChordVoicingEdgeTests(unittest.TestCase):
    def test_inversion_and_extended_formula_clamp_at_maximum_octave(self):
        song, track = melodic_song(
            root_note=0, scale_intervals=list(range(12))
        )
        controller, surface, logs, backend = build_controller(song=song)
        _press(controller, "TYPE")
        controller.handle(PadPress(index=6))
        controller.handle(PadRelease(index=6))
        controller.handle(EncoderDelta(delta=48))
        self.assertEqual(controller.display_value, 7)
        self.assertEqual(controller.active_selection.notes, (114, 118, 121))

        _press(controller, "S2")
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.active_selection.notes, (118, 121, 126))

        # Second inversion would exceed MIDI 127: fall back to root voicing.
        _press(controller, "S2")
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.active_selection.notes, (114, 118, 121))

        _press(controller, "S2")
        self.assertEqual(controller.display_value, 0)
        self.assertEqual(controller.active_selection.notes, (114, 118, 121))

        _press(controller, "S1")  # Minor
        _press(controller, "S1")  # Sus4
        _press(controller, "S1")  # Major 7
        self.assertEqual(controller.display_value, 4)
        self.assertEqual(controller.button_led("S1"), LedState.BRIGHT)
        self.assertEqual(
            controller.active_selection.notes, (114, 118, 121, 125)
        )
        _press(controller, "S2")
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(
            controller.active_selection.notes, (118, 121, 125, 126)
        )
        _press(controller, "S2")
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(
            controller.active_selection.notes, (114, 118, 121, 125)
        )

    def test_out_of_range_pads_off_and_selection_falls_back_to_pad_zero(self):
        song, track = melodic_song(
            root_note=0, scale_intervals=list(range(12))
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _press(controller, "TYPE")
        controller.handle(EncoderDelta(delta=60))
        self.assertEqual(controller.display_value, 1)
        self.assertEqual(controller.active_selection.pad_index, 15)
        self.assertEqual(controller.active_selection.notes, (120, 124, 127))

        for _ in range(6):
            _press(controller, "S1")  # Dominant 9, formula index 7
        self.assertEqual(controller.display_value, 7)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(
            controller.active_selection.notes, (105, 109, 112, 115, 119)
        )
        for index in range(9):
            self.assertNotEqual(controller.pad_colour(index), PadColour.OFF)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        for index in range(9, 16):
            self.assertEqual(controller.pad_colour(index), PadColour.OFF)

        bridge.events.clear()
        selection_before = controller.active_selection
        controller.handle(PadPress(index=13))
        controller.handle(PadRelease(index=13))

        self.assertEqual(controller.status_message, NO_ACTIVE_SELECTION_MESSAGE)
        self.assertEqual(surface.status_messages[-1], NO_ACTIVE_SELECTION_MESSAGE)
        self.assertEqual(controller.active_selection, selection_before)
        self.assertEqual(bridge.events, [])

    def test_short_scale_pads_repeat_degrees_and_octave_formula_marks_high_pad_off(self):
        song, track = melodic_song(
            root_note=0, scale_intervals=[0, 2, 4]
        )
        bridge = FakeNoteBridge()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=bridge
        )
        _press(controller, "TYPE")
        for _ in range(7):
            _press(controller, "S1")  # Octave (0,N) with N=3
        self.assertEqual(controller.display_value, 8)
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.active_selection.notes, (60, 72))

        controller.handle(PadPress(index=1))
        controller.handle(PadRelease(index=1))
        self.assertEqual(controller.active_selection.notes, (62, 74))
        controller.handle(PadPress(index=3))
        controller.handle(PadRelease(index=3))
        self.assertEqual(controller.active_selection.notes, (72, 84))
        self.assertEqual(controller.active_selection.display_code, 1)
        self.assertEqual(controller.pad_colour(14), PadColour.DIM_CYAN)
        self.assertEqual(controller.pad_colour(15), PadColour.OFF)

        bridge.events.clear()
        selection_before = controller.active_selection
        controller.handle(PadPress(index=15))
        controller.handle(PadRelease(index=15))
        self.assertEqual(controller.status_message, NO_ACTIVE_SELECTION_MESSAGE)
        self.assertEqual(controller.active_selection, selection_before)
        self.assertEqual(bridge.events, [])

    def test_short_scale_inversions_stay_ascending_and_duplicate_free(self):
        song, track = melodic_song(
            root_note=0, scale_intervals=[0, 2, 4, 6]
        )
        controller, surface, logs, backend = build_controller(song=song)
        _press(controller, "TYPE")
        self.assertEqual(controller.active_selection.notes, (60, 64, 72))

        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (64, 72, 84))
        _press(controller, "S2")
        self.assertEqual(controller.active_selection.notes, (72, 76, 84))
        _press(controller, "S2")  # wrap
        _press(controller, "S1")
        self.assertEqual(
            controller.active_selection.notes, (60, 64, 72, 76)
        )
        for expected in ((64, 72, 76, 84), (72, 76, 84, 88)):
            _press(controller, "S2")
            notes = controller.active_selection.notes
            self.assertEqual(notes, expected)
            self.assertEqual(list(notes), sorted(notes))
            self.assertEqual(len(notes), len(set(notes)))
            self.assertTrue(all(0 <= note <= 127 for note in notes))


class ChordModifierShellTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        import F1Bridge
        import F1Main
        disable_f1bridge_coremidi(self)
        disable_f1hid_helper(self)

        self.create_main = F1Main.create_instance
        self.create_bridge = F1Bridge.create_instance

    def test_s1_and_s2_buttons_drive_chord_modifiers_through_bridge(self):
        from F1Main import control_map

        track = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song = FakeSong(tracks=[track], root_note=0)
        song.select_track(track)
        main_c_instance = FakeCInstance(song)
        bridge_c_instance = FakeCInstance(song)
        bridge = self.create_bridge(bridge_c_instance)
        main = self.create_main(main_c_instance)

        def find_control(cc):
            for control in main.controls:
                if control.message_identifier() == cc:
                    return control
            raise AssertionError("No registered control for CC %d" % cc)

        find_control(control_map.TYPE_CC).receive_value(127)
        find_control(control_map.TYPE_CC).receive_value(0)
        s1 = find_control(control_map.S1_CC)
        s1.receive_value(127)
        self.assertIn(
            (0xBC, control_map.S1_CC, 127), main_c_instance.sent_midi
        )
        pad_1 = find_control(control_map.PAD_CCS[0])
        pad_1.receive_value(127)
        self.assertEqual(
            bridge_c_instance.sent_midi,
            [(0x90, 60, 100), (0x90, 64, 100), (0x90, 67, 100), (0x90, 71, 100)],
        )
        pad_1.receive_value(0)
        self.assertEqual(
            bridge_c_instance.sent_midi[-4:],
            [(0x80, 60, 0), (0x80, 64, 0), (0x80, 67, 0), (0x80, 71, 0)],
        )

        bridge_c_instance.sent_midi.clear()
        main_c_instance.sent_midi.clear()
        s2 = find_control(control_map.S2_CC)
        s2.receive_value(127)
        self.assertIn(
            (0xBC, control_map.DISPLAY_CC, 1), main_c_instance.sent_midi
        )
        pad_1.receive_value(127)
        self.assertEqual(
            bridge_c_instance.sent_midi,
            [(0x90, 64, 100), (0x90, 67, 100), (0x90, 71, 100), (0x90, 72, 100)],
        )
        pad_1.receive_value(0)
