"""Dub Techno chord set, voicing toggles and Steps recognition tests.

Covers the workbook's eleven fixed-semitone Dub formulas, Chord Set /
Rootless / Octave Spread toggles on the Scale/Key overlay, the voicing
pipeline (rootless, spread, inversion) for Dub and scale-bound formulas,
and Steps dim-pad recognition of out-of-scale and transformed voicings.
"""

import unittest

from F1HidMain.backend import LomLiveBackend, TrackMode
from F1HidMain.controller import HidController
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    PadPress,
    PadRelease,
    Refresh,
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

MINOR_SCALE_INTERVALS = (0, 2, 3, 5, 7, 8, 10)
from F1HidMain.sequencer_keys import keys_pad_index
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
    make_drum_rack,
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


def make_song(
    root_note=0, scale_name="Major", scale_intervals=None, clip_slots=1
):
    params = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(8)
    ]
    device = FakeDevice(name="Drift", parameters=params)
    track = FakeTrack(
        name="Synth", devices=[device], clip_slots_count=clip_slots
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


class RejectChromaticClip(FakeClip):
    @property
    def scale_name(self):
        return self._scale_name

    @scale_name.setter
    def scale_name(self, value):
        if value == "Chromatic":
            raise RuntimeError("Chromatic unsupported by Live clip")
        FakeClip.scale_name.fset(self, value)


def add_clip(
    track,
    slot_index=0,
    root_note=0,
    scale_name="Major",
    scale_intervals=(0, 2, 4, 5, 7, 9, 11),
    notes=None,
    clip_class=FakeClip,
):
    clip = clip_class(
        length=4.0,
        song=None,
        root_note=root_note,
        scale_name=scale_name,
        scale_intervals=scale_intervals,
    )
    for item in notes or ():
        clip.add_new_notes({"notes": [item]})
    track.clip_slots[slot_index]._clip = clip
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

    @property
    def keys(self):
        return self.controller._handlers["SEQUENCER"]._keys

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
            "F1: Dub chord set on — C Chromatic (scale 5, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.KEY_ROOT
        )

        self.pad_tap(1)
        self.assertTrue(self.engine.rootless)
        self.assertEqual(
            self.last_status(),
            "F1: Rootless on — C Chromatic (scale 5, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[1], PadColour.KEY_ROOT
        )

        self.pad_tap(2)
        self.assertTrue(self.engine.octave_spread)
        self.assertEqual(
            self.last_status(),
            "F1: Octave Spread on — C Chromatic (scale 5, root 1)",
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
    def test_s1_cycles_all_eleven_dub_formulas_after_major_switches_to_chromatic(
        self,
    ):
        song, _track, _device, _params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertIn("C Major", self.last_status())
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")
        self.assertIn("Chords picker — C Chromatic", self.last_status())
        self.assertTrue(self.engine.scale.is_chromatic)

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
                "C Chromatic (scale 5, root 1)"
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
            "C Chromatic (scale 5, root 1)",
        )
        self.assertEqual(self.audition_notes(), [60, 63, 67])

    def test_dub_formulas_stay_fixed_semitones_after_minor_switches_to_chromatic(
        self,
    ):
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
        self.assertTrue(self.engine.scale.is_chromatic)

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


class DubChromaticRequirementTests(DubTestCase):
    def test_dub_on_from_c_major_clip_switches_to_chromatic_and_off_restores(
        self,
    ):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.assertEqual(self.audition_notes(), [60, 64, 67])

        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_name, "Chromatic")
        self.assertEqual(self.engine.scale_root_note, 0)
        self.assertEqual(self.engine.previous_scale, (
            "Major", MAJOR_SCALE_INTERVALS
        ))
        self.assertEqual(clip.root_note, 0)
        self.assertEqual(clip.scale_name, "Chromatic")
        self.assertEqual(tuple(clip.scale_intervals), tuple(range(12)))
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set on — C Chromatic (scale 5, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.KEY_ROOT
        )

        self.tap("TYPE")
        self.assertIn("Chords picker — C Chromatic", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 63, 67])
        self.tap("S1")
        self.tap("S1")
        self.assertEqual(self.audition_notes(), [60, 62, 67])
        for _ in range(7):
            self.tap("S1")
        self.assertEqual(self.audition_notes(), [60, 61, 66])
        self.tap("S1")
        self.assertEqual(self.audition_notes(), [60, 63, 66])

        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertFalse(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_name, "Major")
        self.assertEqual(self.engine.scale_root_note, 0)
        self.assertIsNone(self.engine.previous_scale)
        self.assertEqual(clip.root_note, 0)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(
            tuple(clip.scale_intervals), MAJOR_SCALE_INTERVALS
        )
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Major (scale 1, root 1)",
        )
        self.tap("TYPE")
        self.assertIn("Chords picker — C Major", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 64, 67])

    def test_dub_on_without_clip_uses_pending_chromatic_and_off_restores(
        self,
    ):
        song, track, _device, _params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertFalse(track.clip_slots[0].has_clip)
        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_root_note, 0)
        self.assertEqual(
            self.engine.working_scale_name, "Chromatic"
        )
        self.assertEqual(
            self.engine.working_intervals, tuple(range(12))
        )
        self.assertEqual(self.engine.previous_scale, (
            "Major", MAJOR_SCALE_INTERVALS
        ))
        self.assertFalse(track.clip_slots[0].has_clip)
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set on — C Chromatic (scale 5, root 1)",
        )

        self.tap("TYPE")
        self.assertIn("Notes picker — C Chromatic", self.last_status())
        self.pad_tap(13)
        self.assertEqual(self.audition_notes(), [61])
        self.pad_tap(12)

        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertFalse(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_name, "Major")
        self.assertEqual(self.engine.working_scale_name, "Major")
        self.assertEqual(
            self.engine.working_intervals, MAJOR_SCALE_INTERVALS
        )
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Major (scale 1, root 1)",
        )
        self.assertFalse(track.clip_slots[0].has_clip)
        self.tap("TYPE")
        self.pad_tap(13)
        self.assertEqual(self.audition_notes(), [62])

    def test_dub_on_from_c_minor_then_off_restores_c_minor(self):
        song, track, _device, _params = make_song(
            scale_name="Minor", scale_intervals=MINOR_SCALE_INTERVALS
        )
        clip = add_clip(
            track,
            root_note=0,
            scale_name="Minor",
            scale_intervals=MINOR_SCALE_INTERVALS,
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.previous_scale, (
            "Minor", MINOR_SCALE_INTERVALS
        ))
        self.assertEqual(clip.scale_name, "Chromatic")
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set on — C Chromatic (scale 5, root 1)",
        )
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(self.engine.scale_name, "Minor")
        self.assertEqual(clip.scale_name, "Minor")
        self.assertEqual(tuple(clip.scale_intervals), MINOR_SCALE_INTERVALS)
        self.assertIsNone(self.engine.previous_scale)
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Minor (scale 2, root 1)",
        )

    def test_root_change_while_dub_on_keeps_chromatic_and_restores_new_root(
        self,
    ):
        song, track, _device, _params = make_song(
            scale_name="Minor", scale_intervals=MINOR_SCALE_INTERVALS
        )
        clip = add_clip(
            track,
            root_note=0,
            scale_name="Minor",
            scale_intervals=MINOR_SCALE_INTERVALS,
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertTrue(self.engine.scale.is_chromatic)

        # Hardware 14 = local root pad 3 = D.
        self.pad_tap(14)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_root_note, 2)
        self.assertEqual(clip.root_note, 2)
        self.assertEqual(clip.scale_name, "Chromatic")
        self.assertEqual(self.engine.previous_scale, (
            "Minor", MINOR_SCALE_INTERVALS
        ))
        self.assertEqual(self.last_status(), "F1: Root D (3) — clip")
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.KEY_ROOT
        )

        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(self.engine.scale_name, "Minor")
        self.assertEqual(self.engine.scale_root_note, 2)
        self.assertEqual(clip.root_note, 2)
        self.assertEqual(clip.scale_name, "Minor")
        self.assertEqual(tuple(clip.scale_intervals), MINOR_SCALE_INTERVALS)
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — D Minor (scale 2, root 3)",
        )

    def test_dub_on_while_already_chromatic_changes_no_scale_and_off_stays(
        self,
    ):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.enter_overlay()
        self.tap("S4")  # Main -> Pentatonic bank first Major Pentatonic
        self.encoder(1)  # -> Chromatic
        self.assertEqual(self.engine.scale_name, "Chromatic")
        self.assertEqual(clip.scale_name, "Chromatic")

        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_root_note, 0)
        self.assertIsNone(self.engine.previous_scale)
        self.assertEqual(clip.scale_name, "Chromatic")
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set on — C Chromatic (scale 5, root 1)",
        )

        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_name, "Chromatic")
        self.assertIsNone(self.engine.previous_scale)
        self.assertEqual(clip.scale_name, "Chromatic")
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Chromatic (scale 5, root 1)",
        )

    def test_non_melodic_track_modes_do_not_clear_dub(self):
        song, track, device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)

        track.devices.clear()
        self.controller.handle(Refresh())
        self.assertIs(self.engine.track_mode, TrackMode.NONE)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertEqual(
            self.engine.previous_scale,
            ("Major", MAJOR_SCALE_INTERVALS),
        )

        track.devices.append(make_drum_rack((36,)))
        self.controller.handle(Refresh())
        self.assertIs(self.engine.track_mode, TrackMode.DRUM)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertEqual(
            self.engine.previous_scale,
            ("Major", MAJOR_SCALE_INTERVALS),
        )

        track.devices[:] = [device]
        self.controller.handle(Refresh())
        self.assertIs(self.engine.track_mode, TrackMode.MELODIC)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.assertEqual(
            self.engine.previous_scale,
            ("Major", MAJOR_SCALE_INTERVALS),
        )

    def test_local_chromatic_fallback_allows_dub_and_restores_clip_scale(
        self,
    ):
        song, track, _device, _params = make_song()
        clip = add_clip(
            track,
            root_note=0,
            scale_name="Major",
            clip_class=RejectChromaticClip,
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_root_note, 0)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set on — C Chromatic (scale 5, root 1)",
        )
        self.assertIn(
            "F1HidMain: Chromatic scale active locally; "
            "Live clip scale unchanged",
            self.logs,
        )

        # Root change in local Chromatic keeps the clip's raw scale.
        self.pad_tap(14)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_root_note, 2)
        self.assertEqual(clip.root_note, 2)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)

        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertFalse(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_name, "Major")
        self.assertEqual(self.engine.scale_root_note, 2)
        self.assertEqual(clip.root_note, 2)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — D Major (scale 1, root 3)",
        )

    def test_notes_layer_shows_chromatic_semitones_while_dub_on(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertEqual(self.audition_notes(), [60])
        self.pad_tap(13)
        self.assertEqual(self.audition_notes(), [62])
        self.pad_tap(12)

        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")
        self.assertIn("Notes picker — C Chromatic", self.last_status())
        self.pad_tap(13)
        self.assertEqual(self.audition_notes(), [61])
        self.assertEqual(
            self.last_status(),
            "F1: Note C#3 (degree 2) — C Chromatic (scale 5, root 1)",
        )

        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")
        self.assertIn("Notes picker — C Major", self.last_status())
        self.pad_tap(13)
        self.assertEqual(self.audition_notes(), [62])

    def test_first_inversion_and_root_pads_stay_coherent_with_dub(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)
        self.pad_tap(14)  # root D while overlay stays open
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.assertEqual(self.engine.scale_root_note, 2)
        self.assertEqual(self.engine.previous_scale, (
            "Major", MAJOR_SCALE_INTERVALS
        ))
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.KEY_ROOT
        )

        self.tap("TYPE")
        self.assertEqual(self.audition_notes(), [62, 65, 69])
        self.tap("S1")
        self.assertIn("Chord formula 2 Power Chord (Open)", self.last_status())
        self.assertEqual(self.audition_notes(), [62, 69])
        self.tap("S2")
        self.assertIn("Chord inversion 1", self.last_status())
        self.assertEqual(self.audition_notes(), [69, 74])

        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(self.engine.scale_name, "Major")
        self.assertEqual(self.engine.scale_root_note, 2)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(clip.root_note, 2)


class DubAutoDisableTests(DubTestCase):
    def test_overlay_encoder_scale_change_auto_disables_dub(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertEqual(
            self.engine.previous_scale, ("Major", MAJOR_SCALE_INTERVALS)
        )

        self.encoder(1)  # Pentatonic bank: Chromatic wraps to Major Pentatonic
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(self.engine.scale_name, "Major Pentatonic")
        self.assertEqual(self.engine.scale_root_note, 0)
        self.assertIsNone(self.engine.previous_scale)
        self.assertEqual(clip.scale_name, "Major Pentatonic")
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Major Pentatonic (scale 4, root 1)",
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.KEY_DIM_BLUE
        )

    def test_overlay_bank_switch_away_auto_disables_dub(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(0)
        self.tap("S4")  # Pentatonic -> Other first Alpha
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(self.engine.scale_name, "Alpha")
        self.assertIsNone(self.engine.previous_scale)
        self.assertEqual(clip.scale_name, "Alpha")
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Alpha (scale 6, root 1)",
        )

        self.pad_tap(0)  # Dub on again from C Alpha -> Chromatic
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)
        self.assertTrue(self.engine.scale.is_chromatic)
        self.tap("S3")  # Pentatonic -> Main first Major
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(self.engine.scale_name, "Major")
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Major (scale 1, root 1)",
        )

    def test_selecting_other_clip_with_non_chromatic_scale_auto_disables(
        self,
    ):
        song, track, _device, _params = make_song(clip_slots=2)
        clip_a = add_clip(track, slot_index=0, root_note=0, scale_name="Major")
        clip_b = add_clip(
            track,
            slot_index=1,
            root_note=0,
            scale_name="Minor",
            scale_intervals=MINOR_SCALE_INTERVALS,
        )
        clip_a._song = song
        clip_b._song = song
        song.select_track(track, 0)
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(0)
        self.assertEqual(clip_a.scale_name, "Chromatic")

        song.select_track(track, 1)
        self.controller.handle(Refresh())
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(self.engine.scale_name, "Minor")
        self.assertIsNone(self.engine.previous_scale)
        self.assertEqual(clip_a.scale_name, "Chromatic")
        self.assertEqual(clip_b.scale_name, "Minor")
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Minor (scale 2, root 1)",
        )
        dub_statuses = [
            message
            for message in self.surface.statuses
            if "Dub chord set off" in message
        ]
        self.assertEqual(len(dub_statuses), 1)
        for _ in range(3):
            self.clock.advance(0.2)
            self.controller.tick()
        self.assertEqual(
            len(
                [
                    message
                    for message in self.surface.statuses
                    if "Dub chord set off" in message
                ]
            ),
            1,
        )

    def test_external_clip_scale_change_auto_disables_dub_once(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")
        self.assertEqual(self.engine.chord_set, ChordSet.DUB)

        clip.scale_name = "Minor"
        self.controller.handle(Refresh())
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(self.engine.scale_name, "Minor")
        self.assertEqual(self.engine.scale_root_note, 0)
        self.assertIsNone(self.engine.previous_scale)
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Minor (scale 2, root 1)",
        )
        # The scale-bound chord family is active and editable again.
        self.tap("S1")
        self.assertIn(
            "Chord formula 2 Seventh — C Minor (scale 2, root 1)",
            self.last_status(),
        )
        self.tap("S2")
        self.assertIn("Chord inversion 1", self.last_status())

        self.controller.handle(Refresh())
        for _ in range(4):
            self.clock.advance(0.2)
            self.controller.tick()
        self.assertEqual(
            len(
                [
                    message
                    for message in self.surface.statuses
                    if "Dub chord set off" in message
                ]
            ),
            1,
        )

    def test_toggling_dub_syncs_overlay_bank_for_next_encoder_turn(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.assertEqual(self.keys.overlay_bank_index, 0)
        self.pad_tap(0)
        self.assertEqual(self.engine.scale_name, "Chromatic")
        self.assertEqual(self.keys.overlay_bank_index, 1)
        self.encoder(1)
        self.assertEqual(self.engine.scale_name, "Major Pentatonic")
        self.assertEqual(clip.scale_name, "Major Pentatonic")
        self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
        self.assertEqual(
            self.last_status(),
            "F1: Dub chord set off — C Major Pentatonic (scale 4, root 1)",
        )

    def test_toggling_dub_off_restores_scale_and_syncs_overlay_bank(self):
        song, track, _device, _params = make_song(
            scale_name="Minor", scale_intervals=MINOR_SCALE_INTERVALS
        )
        clip = add_clip(
            track,
            root_note=0,
            scale_name="Minor",
            scale_intervals=MINOR_SCALE_INTERVALS,
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.assertEqual(self.keys.overlay_bank_index, 0)
        self.pad_tap(0)
        self.assertEqual(self.keys.overlay_bank_index, 1)
        self.pad_tap(0)
        self.assertEqual(self.engine.scale_name, "Minor")
        self.assertEqual(self.keys.overlay_bank_index, 0)
        self.encoder(1)
        self.assertEqual(self.engine.scale_name, "Dorian")
        self.assertEqual(clip.scale_name, "Dorian")
        self.assertEqual(
            self.last_status(), "F1: Scale Dorian (3) — clip"
        )


INTERVAL_LABELS = (
    "root (i)",
    "flat 2nd",
    "2nd",
    "minor 3rd (III)",
    "major 3rd",
    "4th (iv/IV)",
    "tritone",
    "5th (v)",
    "minor 6th (VI)",
    "major 6th",
    "minor 7th (VII)",
    "major 7th",
)
NOTE_NAMES_C3 = (
    "C3", "C#3", "D3", "D#3", "E3", "F3",
    "F#3", "G3", "G#3", "A3", "A#3", "B3",
)


class IntervalGuidanceTests(DubTestCase):
    def test_chromatic_chord_pads_use_interval_role_colours(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)  # Dub on switches to C Chromatic
        self.tap("TYPE")
        self.assertTrue(self.engine.scale.is_chromatic)

        expected = {
            0: PadColour.KEY_ROOT_DIM,
            1: PadColour.KEY_DIM_BLUE,
            2: PadColour.KEY_DIM_BLUE,
            3: PadColour.KEY_THIRD_DIM,
            4: PadColour.KEY_THIRD_DIM,
            5: PadColour.KEY_FOURTH_DIM,
            6: PadColour.KEY_DIM_BLUE,
            7: PadColour.KEY_FIFTH_DIM,
            8: PadColour.KEY_SIXTH_DIM,
            9: PadColour.KEY_SIXTH_DIM,
            10: PadColour.KEY_SEVENTH_DIM,
            11: PadColour.KEY_SEVENTH_DIM,
        }
        # Empty clip: every pad is absent/dim; active pad 0 stays white.
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(0)],
            PadColour.WHITE,
        )
        for offset in range(1, 12):
            self.assertEqual(
                self.surface.pad_colours[keys_pad_index(offset)],
                expected[offset],
                offset,
            )

        # Selecting pad 5 (F) makes it white and restores pad 0's dim root.
        self.pad_tap(keys_pad_index(5))
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(5)], PadColour.WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(0)],
            PadColour.KEY_ROOT_DIM,
        )
        for offset in (3, 4, 5, 7, 8, 9, 10, 11):
            if offset == 5:
                continue
            self.assertEqual(
                self.surface.pad_colours[keys_pad_index(offset)],
                expected[offset],
                offset,
            )

    def test_chromatic_chord_pad_brightness_follows_clip_presence(self):
        song, track, _device, _params = make_song()
        clip = add_clip(
            track,
            root_note=0,
            scale_name="Major",
            notes=[
                note(60, 0.0), note(63, 0.0), note(67, 0.0),
                note(65, 1.0), note(68, 1.0), note(72, 1.0),
                note(68, 2.0), note(71, 2.0), note(75, 2.0),
            ],
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")

        # Select C# so the C, F, and G# role pads are not active white.
        self.pad_tap(keys_pad_index(1))
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(0)],
            PadColour.KEY_ROOT,
        )
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(5)],
            PadColour.KEY_FOURTH,
        )
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(8)],
            PadColour.KEY_SIXTH,
        )
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(3)],
            PadColour.KEY_THIRD_DIM,
        )
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(1)], PadColour.WHITE
        )

    def test_dub_pad_press_status_reports_interval_formula_and_vibe(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")
        self.tap("S1")
        self.tap("S1")  # Sus2 (Floating)

        for offset in range(12):
            self.pad_tap(keys_pad_index(offset))
            self.assertEqual(
                self.last_status(),
                "F1: Chord %s — %s — Sus2 (Floating) — "
                "C Chromatic (scale 5, root 1)"
                % (NOTE_NAMES_C3[offset], INTERVAL_LABELS[offset]),
                offset,
            )
        self.pad_tap(keys_pad_index(5))
        self.assertEqual(self.display_pair(), ("0", "6"))
        self.pad_tap(keys_pad_index(11))
        self.assertEqual(self.display_pair(), ("1", "2"))

        # Non-Dub Chords and Notes pad-press status stay unchanged.
        self.enter_overlay()
        self.pad_tap(0)  # Dub off restores C Major
        self.tap("TYPE")
        self.pad_tap(keys_pad_index(0))
        self.assertEqual(
            self.last_status(),
            "F1: Chord C3 (degree 1) — C Major (scale 1, root 1)",
        )
        self.tap("TYPE")  # Notes picker
        self.pad_tap(keys_pad_index(0))
        self.assertEqual(
            self.last_status(),
            "F1: Note C3 (degree 1) — C Major (scale 1, root 1)",
        )

    def test_notes_layer_role_colours_stay_unchanged_with_dub_on(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(0)
        self.tap("TYPE")
        self.assertIn("Notes picker — C Chromatic", self.last_status())
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(0)], PadColour.WHITE
        )
        for offset in (3, 4):
            self.assertEqual(
                self.surface.pad_colours[keys_pad_index(offset)],
                PadColour.KEY_THIRD_DIM,
                offset,
            )
        for offset in (5, 8, 9):
            self.assertEqual(
                self.surface.pad_colours[keys_pad_index(offset)],
                PadColour.KEY_DIM_BLUE,
                offset,
            )
        for offset in (7,):
            self.assertEqual(
                self.surface.pad_colours[keys_pad_index(offset)],
                PadColour.KEY_FIFTH_DIM,
            )
        for offset in (10, 11):
            self.assertEqual(
                self.surface.pad_colours[keys_pad_index(offset)],
                PadColour.KEY_SEVENTH_DIM,
                offset,
            )

    def test_non_chromatic_chord_pad_colours_unchanged(self):
        song, track, _device, _params = make_song()
        clip = add_clip(track, root_note=0, scale_name="Major")
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.assertFalse(self.engine.scale.is_chromatic)
        # C Major Chords: local pad 3 (F3, offset 5) stays dim blue, not
        # a fourth role; local pad 4 (G3, offset 7) stays a dim fifth.
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(3)],
            PadColour.KEY_DIM_BLUE,
        )
        self.assertNotEqual(
            self.surface.pad_colours[keys_pad_index(3)],
            PadColour.KEY_FOURTH_DIM,
        )
        self.assertEqual(
            self.surface.pad_colours[keys_pad_index(4)],
            PadColour.KEY_FIFTH_DIM,
        )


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

    def test_steps_dim_pick_recognizes_chromatic_cluster_and_places(self):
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
        # Readback root resolution uses the active Dub set under Chromatic.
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

    def test_steps_pitch_edit_is_chromatic_while_dub_on(self):
        clip = self._activate_dub_and_enter_steps([note(60, 0.0)])
        self.assertTrue(self.engine.scale.is_chromatic)
        self.pad_press(0)
        self.encoder(1)
        self.assertEqual(
            [item.pitch for item in self.steps.held_step_notes], [61]
        )
        self.pad_release(0)
        self.assertEqual(sorted(item.pitch for item in clip.notes), [61])


if __name__ == "__main__":
    unittest.main()
