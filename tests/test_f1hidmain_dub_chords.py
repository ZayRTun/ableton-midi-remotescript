"""Dub Techno chord set, voicing toggles and Steps recognition tests.

Covers the workbook's eleven fixed-semitone Dub formulas, Chord Set /
Rootless / Octave Spread toggles on the Scale/Key overlay, the voicing
pipeline (rootless, spread, inversion) for Dub and scale-bound formulas,
and Steps dim-pad recognition of out-of-scale and transformed voicings.
"""

import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import HidController
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    PadPress,
    PadRelease,
)
from F1HidMain.feedback import LedState, PadColour
from F1HidMain.long_notes import find_chord_event_match
from F1HidMain.scale import (
    DUB_CHORD_FORMULAS,
    MAJOR_SCALE_INTERVALS,
    SCALE_BOUND_CHORD_FORMULAS,
    ChordFormula,
    ChordSet,
    Scale,
)
from F1HidMain.sequencer_state import (
    OVERLAY_ACTIVE_MESSAGE,
    TYPE_HOLD_SECONDS,
)
from F1HidMain.settings import SettingsStore
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeDeviceParameter,
    FakeSong,
    FakeTrack,
)
from tests.fakes.surface import FakeNoteBridge

CATALOG_BASIC = [
    ("Major", [0, 2, 4, 5, 7, 9, 11]),
    ("Minor", [0, 2, 3, 5, 7, 8, 10]),
    ("Dorian", [0, 2, 3, 5, 7, 9, 10]),
    ("Major Pentatonic", [0, 2, 4, 7, 9]),
    ("Chromatic", list(range(12))),
    ("Alpha", [0, 2, 3]),
    ("Beta", [0, 4, 7]),
]

DUB_EXPECTED = [
    ("Minor Triad", "Safe", [60, 63, 67], False),
    ("Power Chord", "Open", [60, 67], False),
    ("Sus2", "Floating", [60, 62, 67], False),
    ("Sus4", "Restless", [60, 65, 67], False),
    ("Minor 7th", "Soulful", [60, 63, 67, 70], True),
    ("Add9", "Friction", [60, 62, 63, 67], True),
    ("Minor 9th", "Cinematic", [60, 63, 67, 70, 74], True),
    ("Major 7th", "Bittersweet", [60, 64, 67, 71], True),
    ("Quartal", "Cold", [60, 65, 70], False),
    ("Cluster", "Sculptural", [60, 61, 66], False),
    ("Diminished", "Tension", [60, 63, 66], False),
]

SCALE_BOUND_EXPECTED = [
    ("Seventh", 2, [60, 64, 67, 71], True),
    ("Ninth", 3, [60, 64, 67, 71, 74], True),
    ("Sus4", 4, [60, 65, 67], False),
    ("Fifth", 5, [60, 67], False),
    ("Third", 6, [60, 64], False),
    ("1-4-7", 7, [60, 65, 71], True),
    ("Octave", 8, [60, 72], False),
    ("Triad", 1, [60, 64, 67], False),
]

CHROMATIC_LABELS = [
    "2 Minor",
    "3 Sus4",
    "4 Major 7",
    "5 Minor 7",
    "6 Dominant 7",
    "7 Dominant 9",
    "8 Minor 7b5",
    "9 Diminished 7",
    "10 Augmented",
    "11 Octave",
    "12 Perfect 4",
    "13 Perfect 5",
    "14 Quartal",
    "15 Trichord",
    "1 Major",
]


def make_song(root_note=0, scale_name="Major", scale_intervals=None):
    params = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(8)
    ]
    device = FakeDevice(name="Drift", parameters=params)
    track = FakeTrack(
        name="Synth", devices=[device], clip_slots_count=1
    )
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=root_note,
        scale_name=scale_name,
        scale_intervals=scale_intervals,
        scale_catalog=CATALOG_BASIC,
    )
    song.select_track(track)
    return song, track, device, params


def add_clip(
    track,
    root_note=0,
    scale_name="Major",
    scale_intervals=(0, 2, 4, 5, 7, 9, 11),
    notes=None,
):
    clip = FakeClip(
        length=4.0,
        song=None,
        root_note=root_note,
        scale_name=scale_name,
        scale_intervals=scale_intervals,
    )
    for item in notes or ():
        clip.add_new_notes({"notes": [item]})
    track.clip_slots[0]._clip = clip
    return clip


def note(pitch, start, duration=0.25, velocity=100):
    return {
        "pitch": pitch,
        "start_time": start,
        "duration": duration,
        "velocity": velocity,
    }


class DubTestCase(unittest.TestCase):
    def make_controller(self, song=None, with_bridge=True):
        if song is None:
            song = make_song()[0]
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = FakeClock()
        self.backend = LomLiveBackend(song)
        settings = SettingsStore(path=None)
        settings.set("VEL", 0)
        settings.set("STRM", 0)
        settings.set("TILT", 0)
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
            settings=settings,
        )
        self.bridge = None
        if with_bridge:
            self.bridge = FakeNoteBridge()
            self.controller.set_bridge(self.bridge)
        return self.controller

    @property
    def engine(self):
        return self.controller._handlers["SEQUENCER"]._model

    @property
    def steps(self):
        return self.controller._handlers["SEQUENCER"]._steps

    def enter_sequencer(self, clear=False):
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=3))
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(self.controller.active_layer, "SEQUENCER")
        if clear:
            self.surface.statuses.clear()
            self.surface.displays.clear()

    def enter_overlay(self):
        self.press("TYPE")
        self.clock.advance(TYPE_HOLD_SECONDS + 0.01)
        self.controller.tick()
        self.release("TYPE")
        self.assertIn("Scale/Key overlay", self.last_status() or "")

    def enter_chords(self):
        self.tap("TYPE")
        self.assertIn("Chords picker", self.last_status() or "")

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

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def display_pair(self):
        display = self.surface.last_display()
        return None if display is None else display[:2]

    def audition_notes(self):
        self.bridge.events.clear()
        self.press("ENCODER_PUSH")
        return [
            event[1]
            for event in self.bridge.events
            if event[0] == "short"
        ]


class OverlayToggleTests(DubTestCase):
    def test_overlay_pads_13_15_toggle_with_colours_status_and_pad_16_inert(
        self,
    ):
        song, _track, _device, _params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()

        # Local pads 12-14 (hardware 0-2) start off; pad 16 (hardware 3)
        # stays off and inert.
        for hardware in (0, 1, 2):
            self.assertEqual(
                self.surface.pad_colours[hardware],
                PadColour.KEY_DIM_BLUE,
            )
        self.assertEqual(self.surface.pad_colours[3], PadColour.OFF)
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.KEY_ROOT
        )

        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set on — C Major (scale 1, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.KEY_ROOT
        )

        self.pad_tap(1)
        self.assertTrue(self.engine.rootless)
        self.assertEqual(
            self.last_status(),
            "F1: Rootless on — C Major (scale 1, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.KEY_ROOT
        )

        self.pad_tap(2)
        self.assertTrue(self.engine.octave_spread)
        self.assertEqual(
            self.last_status(),
            "F1: Octave Spread on — C Major (scale 1, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.KEY_ROOT
        )

        statuses = len(self.surface.statuses)
        self.bridge.events.clear()
        self.pad_tap(3)
        self.assertEqual(len(self.surface.statuses), statuses)
        self.assertEqual(self.bridge.events, [])
        self.assertEqual(self.surface.pad_colours[3], PadColour.OFF)

        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Major (scale 1, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.KEY_DIM_BLUE
        )
        self.pad_tap(1)
        self.assertFalse(self.engine.rootless)
        self.assertEqual(
            self.last_status(),
            "F1: Rootless off — C Major (scale 1, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.KEY_DIM_BLUE
        )
        self.pad_tap(2)
        self.assertFalse(self.engine.octave_spread)
        self.assertEqual(
            self.last_status(),
            "F1: Octave Spread off — C Major (scale 1, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[2], PadColour.KEY_DIM_BLUE
        )

        # Overlay still blocks the Keys modifiers and navigation.
        for name in ("BROWSE", "SIZE", "S1", "S2", "ENCODER_PUSH"):
            self.surface.statuses.clear()
            self.tap(name)
            self.assertEqual(
                self.last_status(), OVERLAY_ACTIVE_MESSAGE, name
            )

    def test_overlay_toggles_refresh_active_chord_voicing_in_chords_mode(
        self,
    ):
        song, _track, _device, _params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.assertEqual(self.audition_notes(), [60, 64, 67])

        self.enter_overlay()
        self.pad_tap(0)  # Dub chord set on
        self.pad_tap(1)  # Rootless on
        self.pad_tap(2)  # Octave Spread on
        self.tap("TYPE")  # exit overlay back to Chords
        self.assertIn("Chords picker", self.last_status())
        # C Minor Triad rootless (63,67), spread raises the minor third
        # (63 -> 75): (67,75).
        self.assertEqual(self.audition_notes(), [67, 75])

    def test_overlay_toggles_work_from_notes_mode(self):
        song, _track, _device, _params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertEqual(self.audition_notes(), [60])
        self.enter_overlay()
        self.pad_tap(0)
        self.pad_tap(1)
        self.pad_tap(2)
        self.tap("TYPE")
        self.assertIn("Notes picker", self.last_status())
        # Notes-mode selection is untouched by voicing toggles.
        self.assertEqual(self.audition_notes(), [60])
        # Entering Chords uses the toggled active set.
        self.tap("TYPE")
        self.assertEqual(self.audition_notes(), [67, 75])


class DubChordSetTests(DubTestCase):
    def test_s1_cycles_all_eleven_dub_formulas_in_major_scale(self):
        song, _track, _device, _params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertIn("C Major", self.last_status())
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")
        self.assertIn("Chords picker — C Major", self.last_status())
        self.assertIn("Major", self.engine.scale_name)
        self.assertFalse(self.engine.scale.is_chromatic)

        self.assertEqual(
            self.engine.current_chord_formula().name, "Minor Triad"
        )
        self.assertEqual(self.audition_notes(), [60, 63, 67])
        self.assertFalse(
            self.surface.bottom_leds[1][0] is LedState.BRIGHT
        )

        for display_index, (name, vibe, notes, extended) in enumerate(
            DUB_EXPECTED[1:], start=2
        ):
            self.tap("S1")
            self.assertEqual(
                self.last_status(),
                "F1: Chord formula %d %s (%s) — "
                "C Major (scale 1, root 1)"
                % (display_index, name, vibe),
            )
            self.assertEqual(self.audition_notes(), notes)
            self.assertEqual(
                self.surface.bottom_leds[1][0] is LedState.BRIGHT,
                extended,
                name,
            )
            self.assertEqual(
                self.surface.pad_colours[12], PadColour.WHITE
            )
        self.tap("S1")
        self.assertEqual(
            self.last_status(),
            "F1: Chord formula 1 Minor Triad (Safe) — "
            "C Major (scale 1, root 1)",
        )
        self.assertEqual(self.audition_notes(), [60, 63, 67])

    def test_dub_formulas_stay_fixed_semitones_in_minor_scale(self):
        song, _track, _device, _params = make_song(
            scale_name="Minor", scale_intervals=(0, 2, 3, 5, 7, 8, 10)
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertIn("C Minor", self.last_status())
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")
        self.assertFalse(self.engine.scale.is_chromatic)

        # Sus2 is formula 3 (two S1 taps from Minor Triad).
        self.tap("S1")
        self.tap("S1")
        self.assertIn("Chord formula 3 Sus2 (Floating)", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 62, 67])
        # Cluster is formula 10.
        for _ in range(7):
            self.tap("S1")
        self.assertIn("Chord formula 10 Cluster", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 61, 66])
        # Diminished is formula 11.
        self.tap("S1")
        self.assertIn("Chord formula 11 Diminished", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 63, 66])

    def test_scale_bound_and_chromatic_cycles_unchanged_with_dub_off(self):
        song, _track, _device, _params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(self.audition_notes(), [60, 64, 67])
        for name, code, notes, extended in SCALE_BOUND_EXPECTED:
            self.tap("S1")
            self.assertEqual(
                self.last_status(),
                "F1: Chord formula %d %s — C Major (scale 1, root 1)"
                % (code, name),
            )
            self.assertEqual(self.audition_notes(), notes)
            self.assertEqual(
                self.surface.bottom_leds[1][0] is LedState.BRIGHT,
                extended,
                name,
            )

        song, _track, _device, _params = make_song(
            scale_name="Chromatic",
            scale_intervals=list(range(12)),
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertIn("C Chromatic", self.last_status())
        self.enter_chords()
        self.assertEqual(self.audition_notes(), [60, 64, 67])
        for label in CHROMATIC_LABELS[:3]:
            self.tap("S1")
            self.assertIn("Chord formula " + label, self.last_status())
        self.assertEqual(self.audition_notes(), [60, 64, 67, 71])
        for label in CHROMATIC_LABELS[3:]:
            self.tap("S1")
            self.assertIn("Chord formula " + label, self.last_status())
        self.assertEqual(self.audition_notes(), [60, 64, 67])


class DubVoicingRuleTests(DubTestCase):
    def test_rootless_removes_root_for_dub_and_scale_bound(self):
        major = Scale(root_note=0, intervals=MAJOR_SCALE_INTERVALS)
        degree = major.degree_position_for_pitch(60)
        minor_seventh = DUB_CHORD_FORMULAS[4]
        self.assertEqual(minor_seventh.name, "Minor 7th")
        self.assertEqual(
            major.chord_voicing_with_formula(
                degree, minor_seventh, rootless=True
            ),
            (63, 67, 70),
        )
        triad = SCALE_BOUND_CHORD_FORMULAS[0]
        self.assertEqual(
            major.chord_voicing_with_formula(
                degree, triad, rootless=True
            ),
            (64, 67),
        )

    def test_rootless_and_spread_order_gives_three_distinct_inversions(
        self,
    ):
        minor = Scale(root_note=0, intervals=(0, 2, 3, 5, 7, 8, 10))
        degree = minor.degree_position_for_pitch(60)
        triad = SCALE_BOUND_CHORD_FORMULAS[0]
        results = [
            minor.chord_voicing_with_formula(
                degree,
                triad,
                inversion=inversion,
                rootless=True,
                spread=True,
            )
            for inversion in (0, 1, 2)
        ]
        self.assertEqual(len(set(results)), 3)
        relative = [
            tuple(note - 60 for note in voicing) for voicing in results
        ]
        self.assertEqual(
            relative, [(7, 15), (15, 19), (19, 27)]
        )

    def test_octave_spread_raises_third_or_first_above_root(self):
        major = Scale(root_note=0, intervals=MAJOR_SCALE_INTERVALS)
        degree = major.degree_position_for_pitch(60)
        # Major triad: third (64) raised one octave.
        self.assertEqual(
            major.chord_voicing_with_formula(
                degree,
                ChordFormula(
                    "Major", (0, 4, 7), semitone_offsets=True
                ),
                spread=True,
            ),
            (60, 67, 76),
        )
        # Sus4 has no third: first note above root (65) raised.
        sus4 = DUB_CHORD_FORMULAS[3]
        self.assertEqual(
            major.chord_voicing_with_formula(
                degree, sus4, spread=True
            ),
            (60, 67, 77),
        )
        # Power chord fallback raises its fifth (67 -> 79).
        power = DUB_CHORD_FORMULAS[1]
        self.assertEqual(
            major.chord_voicing_with_formula(
                degree, power, spread=True
            ),
            (60, 79),
        )

    def test_octave_spread_retries_collision_and_respects_midi_limit(self):
        major = Scale(root_note=0, intervals=MAJOR_SCALE_INTERVALS)
        degree = major.degree_position_for_pitch(60)
        # Third 64 -> 76 collides with occupied 76, so it goes to 88.
        collision = ChordFormula(
            "Collision", (0, 4, 16), semitone_offsets=True
        )
        self.assertEqual(
            major.chord_voicing_with_formula(
                degree, collision, spread=True
            ),
            (60, 76, 88),
        )
        # Near MIDI 127 the spread leaves the target unchanged.
        high_degree = major.degree_position_for_pitch(120)
        minor_triad = DUB_CHORD_FORMULAS[0]
        self.assertEqual(
            major.chord_voicing_with_formula(
                high_degree, minor_triad, spread=True
            ),
            (120, 123, 127),
        )

    def test_scale_bound_recognition_prefers_untransformed_match(self):
        major = Scale(root_note=0, intervals=MAJOR_SCALE_INTERVALS)
        # (64,67) also matches a rootless C Triad, but the existing
        # scale-bound Third recognition keeps priority.
        match = find_chord_event_match(major, (64, 67))
        self.assertIsNotNone(match)
        self.assertEqual(match.formula.name, "Third")
        self.assertEqual(match.formula_index, 5)
        self.assertEqual(match.inversion, 0)
        self.assertEqual(match.degree, 37)
        self.assertFalse(match.rootless)
        self.assertFalse(match.spread)

    def test_three_argument_voicing_calls_stay_unchanged(self):
        major = Scale(root_note=0, intervals=MAJOR_SCALE_INTERVALS)
        degree = major.degree_position_for_pitch(60)
        triad = SCALE_BOUND_CHORD_FORMULAS[0]
        self.assertEqual(
            major.chord_voicing_with_formula(degree, triad),
            (60, 64, 67),
        )
        self.assertEqual(
            major.chord_voicing_with_formula(degree, triad, 1),
            (64, 67, 72),
        )
        self.assertEqual(
            major.chord_voicing_with_formula(degree, triad, 2),
            (67, 72, 76),
        )

    def test_rootless_via_controller_for_dub_and_scale_bound(self):
        song, _track, _device, _params = make_song(
            scale_name="Minor", scale_intervals=(0, 2, 3, 5, 7, 8, 10)
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)
        self.pad_tap(1)
        self.tap("TYPE")
        for _ in range(4):
            self.tap("S1")
        self.assertIn("Chord formula 5 Minor 7th", self.last_status())
        self.assertEqual(self.audition_notes(), [63, 67, 70])

        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")
        # Scale-bound Triad in C Minor rootless: (63,67).
        self.assertEqual(self.audition_notes(), [63, 67])


class DubStepsRecognitionTests(DubTestCase):
    def _activate_dub_and_enter_steps(self, notes):
        song, track, _device, _params = make_song()
        clip = add_clip(track, notes=notes)
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)  # Dub chord set on
        self.tap("TYPE")
        self.assertIn("Chords picker", self.last_status() or "")
        self.tap("BROWSE")
        self.assertEqual(
            self.controller._handlers["SEQUENCER"].mode, "STEPS"
        )
        self.surface.statuses.clear()
        return clip

    def test_steps_dim_pick_recognizes_out_of_scale_cluster_and_places(self):
        clip = self._activate_dub_and_enter_steps(
            [note(60, 0.0), note(61, 0.0), note(66, 0.0)]
        )
        self.bridge.events.clear()
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            [
                event[1]
                for event in self.bridge.events
                if event[0] == "short"
            ],
            [60, 61, 66],
        )
        self.assertEqual(self.engine.current_chord_formula().name, "Cluster")
        self.assertEqual(self.engine.current_chord_formula_index(), 9)
        self.assertEqual(self.engine.chord_inversion, 0)
        self.assertFalse(self.engine.rootless)
        self.assertFalse(self.engine.octave_spread)
        self.assertEqual(
            self.engine.active_selection.notes, (60, 61, 66)
        )
        self.pad_release(0)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )
        # Placement copies the active Dub voicing to an empty step.
        self.pad_tap(4)
        placed = sorted(
            item.pitch
            for item in clip.notes
            if abs(item.start_time - 1.0) < 1e-6
        )
        self.assertEqual(placed, [60, 61, 66])
        # Readback root resolution uses the active Dub set for an
        # out-of-scale chord event.
        self.assertEqual(
            self.steps._chord_root_for_event({60, 61, 66}), 60
        )
        self.assertEqual(
            self.steps._step_event_root_pitch(
                self.steps._raw_event_notes(0)
            ),
            60,
        )

    def test_steps_dim_pick_recognizes_rootless_dub_voicing(self):
        self._activate_dub_and_enter_steps([note(63, 0.0), note(67, 0.0)])
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            self.engine.current_chord_formula().name, "Minor Triad"
        )
        self.assertEqual(self.engine.current_chord_formula_index(), 0)
        self.assertEqual(self.engine.chord_inversion, 0)
        self.assertTrue(self.engine.rootless)
        self.assertFalse(self.engine.octave_spread)
        self.assertEqual(self.engine.active_selection.notes, (63, 67))
        self.pad_release(0)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )

    def test_steps_dim_pick_recognizes_spread_dub_voicing(self):
        self._activate_dub_and_enter_steps(
            [note(60, 0.0), note(67, 0.0), note(74, 0.0)]
        )
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.current_chord_formula().name, "Sus2")
        self.assertEqual(self.engine.current_chord_formula_index(), 2)
        self.assertEqual(self.engine.chord_inversion, 0)
        self.assertFalse(self.engine.rootless)
        self.assertTrue(self.engine.octave_spread)
        self.assertEqual(
            self.engine.active_selection.notes, (60, 67, 74)
        )
        self.pad_release(0)
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.STEP_MATCHED
        )


if __name__ == "__main__":
    unittest.main()
