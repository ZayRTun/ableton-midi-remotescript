"""Per-Live-Set sequencer state persistence tests.

Covers the versioned ``sequencer_state.json`` store, round-trip restore of
the Dub chord set, formula indices, inversion, Rootless, Octave Spread,
picker layer, working root/scale and melodic window position, clip-scale
precedence, boundary validation, per-Set isolation, throttled window saves,
immediate discrete writes, and in-session defaults when no store is given.
"""

import json
import os
import tempfile
import unittest

from F1HidMain.backend import LomLiveBackend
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
from F1HidMain.scale import ChordSet
from F1HidMain.sequencer_store import (
    SEQUENCER_STATE_FILENAME,
    STORE_VERSION,
    SequencerStateStore,
    default_sequencer_state_path,
)
from F1HidMain.sequencer_state import TYPE_HOLD_SECONDS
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

CATALOG_MINIMAL = [
    ("Major", [0, 2, 4, 5, 7, 9, 11]),
    ("Minor", [0, 2, 3, 5, 7, 8, 10]),
    ("Chromatic", list(range(12))),
]
MAJOR_INTERVALS = (0, 2, 4, 5, 7, 9, 11)
MINOR_INTERVALS = (0, 2, 3, 5, 7, 8, 10)
DORIAN_INTERVALS = (0, 2, 3, 5, 7, 9, 10)


def make_song(
    root_note=0,
    scale_name="Major",
    scale_intervals=None,
    set_name="",
):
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
        scale_catalog=CATALOG_MINIMAL,
        set_name=set_name,
    )
    song.select_track(track)
    return song, track, device, params


def add_clip(
    track,
    root_note=0,
    scale_name="Major",
    scale_intervals=MAJOR_INTERVALS,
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


class CountingStore(SequencerStateStore):
    def __init__(self, path=None):
        super(CountingStore, self).__init__(path=path)
        self.saves = 0

    def save_set(self, set_key, state):
        self.saves += 1
        return super(CountingStore, self).save_set(set_key, state)


class PersistenceTestCase(unittest.TestCase):
    def make_controller(
        self, song, sequencer_store=None, clock=None
    ):
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock()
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
            sequencer_store=sequencer_store,
        )
        self.bridge = FakeNoteBridge()
        self.controller.set_bridge(self.bridge)
        return self.controller

    @property
    def engine(self):
        return self.controller._handlers["SEQUENCER"]._model

    def enter_sequencer(self):
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=3))
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.assertEqual(self.controller.active_layer, "SEQUENCER")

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

    def audition_notes(self):
        self.bridge.events.clear()
        self.press("ENCODER_PUSH")
        return [
            event[1]
            for event in self.bridge.events
            if event[0] == "short"
        ]

    def state_path(self, directory, name="sequencer_state.json"):
        return os.path.join(directory, name)

    def read_state(self, path, set_key=""):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data["sets"][set_key]

    def write_state(self, path, state, set_key="", version=STORE_VERSION):
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(
                {"version": version, "sets": {set_key: state}},
                handle,
            )


class RoundTripTests(PersistenceTestCase):
    def _configure_d_chromatic_and_dub(self, store):
        song, track, _device, _params = make_song()
        self.make_controller(song, sequencer_store=store)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(14)  # pending root D
        self.encoder(1)  # Major -> Minor
        self.tap("TYPE")  # exit overlay (Notes)
        self.assertIn("D Minor", self.last_status())
        self.enter_chords()
        # Scale-bound index 2 (Ninth).
        self.tap("S1")
        self.tap("S1")
        self.assertIn("Chord formula 3 Ninth", self.last_status())
        # Chromatic index 1 (Minor).
        self.enter_overlay()
        self.tap("S4")  # Main -> Pentatonic first Chromatic
        self.assertIn("Scale Chromatic", self.last_status())
        self.tap("TYPE")
        self.assertIn("D Chromatic", self.last_status())
        self.tap("S1")
        self.assertIn("Chord formula 2 Minor", self.last_status())
        # Back to D Minor.
        self.enter_overlay()
        self.tap("S3")  # Pentatonic -> Main first Major
        self.encoder(1)  # -> Minor
        self.assertIn("Scale Minor", self.last_status())
        # Dub on from D Minor switches to D Chromatic and remembers D Minor.
        self.pad_tap(0)
        self.pad_tap(1)
        self.pad_tap(2)
        self.assertEqual(
            self.engine.previous_scale, ("Minor", MINOR_INTERVALS)
        )
        self.tap("TYPE")  # exit overlay (Chords)
        self.assertIn("Chords picker — D Chromatic", self.last_status())
        # Dub index 3 (Sus4), inversion 2.
        for _ in range(3):
            self.tap("S1")
        self.assertIn("Chord formula 4 Sus4 (Restless)", self.last_status())
        self.tap("S2")
        self.tap("S2")
        self.assertIn("Chord inversion 2", self.last_status())
        # Scroll the chromatic window: base degree 60 -> 76, window start
        # 61 (D#3, MIDI 63).
        self.encoder(16)
        self.clock.advance(0.6)
        self.controller.tick()
        return song, track

    def test_round_trip_restores_dub_voicing_picker_window_and_indices(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            store = SequencerStateStore(path=path)
            self._configure_d_chromatic_and_dub(store)
            self.assertIs(self.controller.sequencer_store, store)
            state = self.read_state(path)
            self.assertEqual(state["working_root"], 2)
            self.assertEqual(state["working_scale_name"], "Chromatic")
            self.assertEqual(
                state["working_intervals"], list(range(12))
            )
            self.assertEqual(state["picker_mode"], "chords")
            self.assertEqual(state["chord_set"], "dub")
            self.assertEqual(
                state["chord_formula_indices"],
                {"scale_bound": 2, "chromatic": 1, "dub": 3},
            )
            self.assertEqual(state["chord_inversion"], 2)
            self.assertTrue(state["rootless"])
            self.assertTrue(state["octave_spread"])
            self.assertEqual(state["window_root_pitch"], 63)
            # Previous-scale memory is in-session only.
            self.assertNotIn("previous_scale", state)

            # Restart: a fresh Song/track with no clip uses the saved
            # pending D Chromatic and the restored window/chord selection.
            fresh_song, _track, _device, _params = make_song()
            self.make_controller(
                fresh_song,
                sequencer_store=SequencerStateStore(path=path),
            )
            self.enter_sequencer()
            self.assertEqual(
                self.last_status(),
                "F1: Keys view — D Chromatic (scale 3, root 3)",
            )
            self.assertEqual(self.engine.chord_set, ChordSet.DUB)
            self.assertIsNone(self.engine.previous_scale)
            self.assertTrue(self.surface.is_bright("TYPE"))
            # Root MIDI 63 (D#3) is the restored bottom-left pitch; Dub
            # Sus4 rootless + spread + inversion 2 gives (82, 92).
            self.assertEqual(self.audition_notes(), [82, 92])

            self.enter_overlay()
            self.assertEqual(
                self.surface.pad_colours[14], PadColour.KEY_ROOT
            )
            self.assertEqual(
                self.surface.pad_colours[0], PadColour.KEY_ROOT
            )
            self.assertEqual(
                self.surface.pad_colours[1], PadColour.KEY_ROOT
            )
            self.assertEqual(
                self.surface.pad_colours[2], PadColour.KEY_ROOT
            )
            self.assertEqual(
                self.surface.pad_colours[3], PadColour.OFF
            )
            self.tap("TYPE")
            self.assertEqual(
                self.last_status(),
                "F1: Chords picker — D Chromatic (scale 3, root 3)",
            )
            # Dub index 3 was restored: S1 advances to 5 Minor 7th.
            self.tap("S1")
            self.assertIn(
                "F1: Chord formula 5 Minor 7th (Soulful) — "
                "D Chromatic (scale 3, root 3)",
                self.last_status(),
            )
            # Previous-scale memory was not persisted: Dub off stays
            # Chromatic. Chromatic index 1 was retained: S1 advances to 3
            # Sus4.
            self.enter_overlay()
            self.pad_tap(0)  # Dub chord set off
            self.assertIn(
                "F1: Dub chord set off — D Chromatic (scale 3, root 3)",
                self.last_status(),
            )
            self.tap("TYPE")
            self.tap("S1")
            self.assertIn(
                "F1: Chord formula 3 Sus4 — D Chromatic (scale 3, root 3)",
                self.last_status(),
            )
            # Scale-bound index 2 was retained: S1 advances to 4 Sus4.
            self.enter_overlay()
            self.tap("S3")  # Pentatonic -> Main first Major
            self.encoder(1)  # -> Minor
            self.assertIn("Scale Minor", self.last_status())
            self.tap("TYPE")
            self.tap("S1")
            self.assertIn(
                "F1: Chord formula 4 Sus4 — D Minor (scale 2, root 3)",
                self.last_status(),
            )

    def test_clip_scale_wins_pending_uses_saved_and_new_clip_inherits(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            store = SequencerStateStore(path=path)
            song, _track, _device, _params = make_song()
            self.make_controller(song, sequencer_store=store)
            self.enter_sequencer()
            self.enter_overlay()
            self.pad_tap(14)  # D
            self.encoder(1)  # Minor
            self.assertIn(
                "Scale Minor (2) — pending clip", self.last_status()
            )

            # Restart with a selected empty clip in the song's own scale:
            # the clip's scale still wins over saved pending D Minor.
            default_song, default_track, _d, _p = make_song()
            default_clip = add_clip(default_track)
            self.make_controller(
                default_song,
                sequencer_store=SequencerStateStore(path=path),
            )
            self.enter_sequencer()
            self.assertIn("C Major", self.last_status())
            self.assertEqual(default_clip.root_note, 0)
            self.assertEqual(default_clip.scale_name, "Major")

            # Restart with a selected clip that has its own scale.
            clip_song, clip_track, _d, _p = make_song()
            add_clip(
                clip_track,
                root_note=5,
                scale_name="Dorian",
                scale_intervals=DORIAN_INTERVALS,
                notes=[note(65, 0.0)],
            )
            self.make_controller(
                clip_song,
                sequencer_store=SequencerStateStore(path=path),
            )
            self.enter_sequencer()
            self.assertIn("F Dorian", self.last_status())
            # Saved window pitch 62 (D3) converts through the clip scale.
            self.assertEqual(self.audition_notes(), [62])

            # Restart without a clip uses the saved pending scale.
            pending_song, _t, _d, _p = make_song()
            self.make_controller(
                pending_song,
                sequencer_store=SequencerStateStore(path=path),
            )
            self.enter_sequencer()
            self.assertIn("D Minor", self.last_status())
            self.assertEqual(self.audition_notes(), [62])

            # Restart without a clip, then create an empty clip: it
            # inherits the saved pending scale.
            inherit_song, inherit_track, _d, _p = make_song()
            self.make_controller(
                inherit_song,
                sequencer_store=SequencerStateStore(path=path),
            )
            self.enter_sequencer()
            inherit_track.clip_slots[0].create_clip(4.0)
            clip = inherit_track.clip_slots[0].clip
            clip._song = inherit_song
            self.controller.tick()
            self.assertEqual(clip.root_note, 2)
            self.assertEqual(clip.scale_name, "Minor")
            self.assertEqual(
                self.last_status(), "F1: New clip inherited D Minor"
            )


class DubRestoreValidationTests(PersistenceTestCase):
    def _valid_dub_state(self, **overrides):
        state = {
            "working_root": 0,
            "working_scale_name": "Chromatic",
            "working_intervals": list(range(12)),
            "picker_mode": "chords",
            "chord_set": "dub",
            "chord_formula_indices": {
                "scale_bound": 0,
                "chromatic": 0,
                "dub": 0,
            },
        }
        state.update(overrides)
        return state

    def test_restored_dub_with_non_chromatic_clip_auto_disables_and_persists(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            self.write_state(path, self._valid_dub_state())
            song, track, _device, _params = make_song()
            clip = add_clip(track, root_note=0, scale_name="Major")
            clip._song = song
            self.make_controller(
                song, sequencer_store=SequencerStateStore(path=path)
            )
            self.enter_sequencer()
            self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
            self.assertFalse(self.engine.scale.is_chromatic)
            self.assertEqual(self.engine.scale_name, "Major")
            self.assertEqual(clip.scale_name, "Major")
            self.assertIsNone(self.engine.previous_scale)
            self.assertIn(
                "F1: Dub chord set off — C Major (scale 1, root 1)",
                self.surface.statuses,
            )
            # The corrected state is persisted, and later ticks do not
            # report the auto-disable again.
            state = self.read_state(path)
            self.assertEqual(state["chord_set"], "scale")
            self.assertEqual(state["working_scale_name"], "Major")
            self.assertEqual(
                state["working_intervals"], list(MAJOR_INTERVALS)
            )
            self.assertEqual(self.audition_notes(), [60, 64, 67])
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

    def test_restored_dub_with_chromatic_clip_keeps_dub_on(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            self.write_state(path, self._valid_dub_state())
            song, track, _device, _params = make_song()
            clip = add_clip(
                track,
                root_note=0,
                scale_name="Chromatic",
                scale_intervals=tuple(range(12)),
            )
            clip._song = song
            self.make_controller(
                song, sequencer_store=SequencerStateStore(path=path)
            )
            self.enter_sequencer()
            self.assertEqual(self.engine.chord_set, ChordSet.DUB)
            self.assertTrue(self.engine.scale.is_chromatic)
            self.assertEqual(clip.scale_name, "Chromatic")
            self.assertEqual(
                self.last_status(),
                "F1: Keys view — C Chromatic (scale 3, root 1)",
            )
            self.assertEqual(self.audition_notes(), [60, 63, 67])
            # Previous-scale memory is not restored: Dub off leaves
            # Chromatic active.
            self.enter_overlay()
            self.pad_tap(0)
            self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
            self.assertTrue(self.engine.scale.is_chromatic)
            self.assertIsNone(self.engine.previous_scale)
            self.assertEqual(
                self.last_status(),
                "F1: Dub chord set off — C Chromatic (scale 3, root 1)",
            )

    def test_restored_dub_with_non_chromatic_working_scale_auto_disables(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            self.write_state(
                path,
                self._valid_dub_state(
                    working_scale_name="Minor",
                    working_intervals=list(MINOR_INTERVALS),
                ),
            )
            song, _track, _device, _params = make_song()
            self.make_controller(
                song, sequencer_store=SequencerStateStore(path=path)
            )
            self.enter_sequencer()
            self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
            self.assertEqual(self.engine.scale_name, "Minor")
            self.assertIn(
                "F1: Dub chord set off — C Minor (scale 2, root 1)",
                self.surface.statuses,
            )
            state = self.read_state(path)
            self.assertEqual(state["chord_set"], "scale")
            self.assertEqual(state["working_scale_name"], "Minor")

    def test_auto_disable_after_window_scroll_persists_settled_window_pitch(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            song, track, _device, _params = make_song()
            clip = add_clip(track, root_note=0, scale_name="Major")
            clip._song = song
            self.make_controller(
                song, sequencer_store=SequencerStateStore(path=path)
            )
            self.enter_sequencer()
            self.enter_chords()
            self.enter_overlay()
            self.pad_tap(0)  # Dub on -> C Chromatic
            self.tap("TYPE")  # exit overlay
            self.assertEqual(self.engine.chord_set, ChordSet.DUB)
            self.assertTrue(self.engine.scale.is_chromatic)

            # Scroll the Chromatic window away from the base root.
            self.encoder(16)
            self.assertEqual(self.engine.melodic_window_start, 61)
            self.assertEqual(self.engine.melodic_note_at(0), 61)

            # External clip scale change to D Minor triggers auto-disable.
            clip.root_note = 2
            clip.scale_name = "Minor"
            self.controller.handle(Refresh())
            self.assertEqual(self.engine.chord_set, ChordSet.SCALE)
            self.assertEqual(self.engine.scale_name, "Minor")
            self.assertEqual(self.engine.scale_root_note, 2)
            self.assertEqual(self.engine.melodic_window_start, 35)
            self.assertEqual(self.engine.melodic_note_at(0), 62)

            state = self.read_state(path)
            self.assertEqual(state["chord_set"], "scale")
            self.assertEqual(state["working_root"], 2)
            self.assertEqual(state["working_scale_name"], "Minor")
            self.assertEqual(
                state["working_intervals"], list(MINOR_INTERVALS)
            )
            self.assertEqual(state["window_root_pitch"], 62)


class StoreValidationTests(PersistenceTestCase):
    def test_corrupt_missing_and_unknown_version_start_clean(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = self.state_path(directory, "missing.json")
            corrupt = self.state_path(directory, "corrupt.json")
            with open(corrupt, "w", encoding="utf-8") as handle:
                handle.write("{not json")
            unknown = self.state_path(directory, "unknown.json")
            self.write_state(
                unknown,
                {"chord_set": "dub", "rootless": True},
                version=STORE_VERSION + 1,
            )
            for path in (missing, corrupt, unknown):
                with self.subTest(path=os.path.basename(path)):
                    song, _t, _d, _p = make_song()
                    store = SequencerStateStore(path=path)
                    self.make_controller(song, sequencer_store=store)
                    self.enter_sequencer()
                    self.assertEqual(
                        self.last_status(),
                        "F1: Keys view — C Major (scale 1, root 1)",
                    )
                    self.assertTrue(self.surface.is_off("TYPE"))
                    self.assertEqual(self.audition_notes(), [60])
                    self.enter_overlay()
                    for hardware in (0, 1, 2):
                        self.assertEqual(
                            self.surface.pad_colours[hardware],
                            PadColour.KEY_DIM_BLUE,
                        )
                    self.assertEqual(
                        self.surface.pad_colours[3], PadColour.OFF
                    )

    def test_invalid_working_fields_fall_back_individually(self):
        with tempfile.TemporaryDirectory() as directory:
            # Invalid root falls back to the song root; valid Minor scale
            # stays on the song's E root.
            path = self.state_path(directory, "root.json")
            self.write_state(
                path,
                {
                    "working_root": 99,
                    "working_scale_name": "Minor",
                    "working_intervals": list(MINOR_INTERVALS),
                },
            )
            song, _t, _d, _p = make_song(
                root_note=4, scale_name="Major"
            )
            self.make_controller(
                song, sequencer_store=SequencerStateStore(path=path)
            )
            self.enter_sequencer()
            self.assertIn("E Minor", self.last_status())
            self.assertEqual(self.audition_notes(), [64])

            # Invalid scale name and unsorted intervals fall back to the
            # song's Major scale while a valid root is kept.
            path2 = self.state_path(directory, "scale.json")
            self.write_state(
                path2,
                {
                    "working_root": 2,
                    "working_scale_name": 123,
                    "working_intervals": [2, 0, 5],
                },
            )
            song2, _t, _d, _p = make_song()
            self.make_controller(
                song2, sequencer_store=SequencerStateStore(path=path2)
            )
            self.enter_sequencer()
            self.assertIn("D Major", self.last_status())
            self.assertEqual(self.audition_notes(), [62])

            # Unknown enums, wrong-typed booleans/inversion fall back.
            path3 = self.state_path(directory, "fields.json")
            self.write_state(
                path3,
                {
                    "working_root": 2,
                    "working_scale_name": "Minor",
                    "working_intervals": list(MINOR_INTERVALS),
                    "picker_mode": "drum",
                    "chord_set": "weird",
                    "chord_inversion": "bad",
                    "rootless": "yes",
                    "octave_spread": 1,
                },
            )
            song3, _t, _d, _p = make_song()
            self.make_controller(
                song3, sequencer_store=SequencerStateStore(path=path3)
            )
            self.enter_sequencer()
            self.assertIn("D Minor", self.last_status())
            self.assertTrue(self.surface.is_off("TYPE"))
            self.enter_overlay()
            for hardware in (0, 1, 2):
                self.assertEqual(
                    self.surface.pad_colours[hardware],
                    PadColour.KEY_DIM_BLUE,
                )
            self.tap("TYPE")
            self.enter_chords()
            self.assertEqual(self.audition_notes(), [62, 65, 69])

    def test_formula_indices_and_inversion_clamp_to_ranges(self):
        with tempfile.TemporaryDirectory() as directory:
            cases = (
                (
                    "scale_bound.json",
                    {
                        "working_root": 0,
                        "working_scale_name": "Major",
                        "working_intervals": list(MAJOR_INTERVALS),
                        "picker_mode": "chords",
                        "chord_set": "scale",
                        "chord_formula_indices": {
                            "scale_bound": 99
                        },
                    },
                    5,
                    [60, 72],
                    "Chord formula 1 Triad",
                ),
                (
                    "chromatic.json",
                    {
                        "working_root": 0,
                        "working_scale_name": "Chromatic",
                        "working_intervals": list(range(12)),
                        "picker_mode": "chords",
                        "chord_set": "scale",
                        "chord_formula_indices": {
                            "chromatic": -5
                        },
                    },
                    3,
                    [60, 64, 67],
                    "Chord formula 2 Minor",
                ),
                (
                    "dub.json",
                    {
                        "working_root": 0,
                        "working_scale_name": "Chromatic",
                        "working_intervals": list(range(12)),
                        "picker_mode": "chords",
                        "chord_set": "dub",
                        "chord_formula_indices": {"dub": 100},
                    },
                    1,
                    [60, 63, 66],
                    "Chord formula 1 Minor Triad (Safe)",
                ),
                (
                    "inversion.json",
                    {
                        "working_root": 0,
                        "working_scale_name": "Major",
                        "working_intervals": list(MAJOR_INTERVALS),
                        "picker_mode": "chords",
                        "chord_set": "scale",
                        "chord_formula_indices": {
                            "scale_bound": 0
                        },
                        "chord_inversion": 9,
                    },
                    1,
                    [67, 72, 76],
                    "Chord inversion 0",
                ),
            )
            for filename, state, _code, notes, label in cases:
                with self.subTest(filename=filename):
                    path = self.state_path(directory, filename)
                    self.write_state(path, state)
                    song, _t, _d, _p = make_song()
                    self.make_controller(
                        song,
                        sequencer_store=SequencerStateStore(path=path),
                    )
                    self.enter_sequencer()
                    self.assertEqual(self.audition_notes(), notes)
                    self.tap("S1" if "inversion" not in filename else "S2")
                    self.assertIn(label, self.last_status())

            # Negative inversion clamps to root position.
            path = self.state_path(directory, "neg_inversion.json")
            self.write_state(
                path,
                {
                    "working_root": 0,
                    "working_scale_name": "Major",
                    "working_intervals": list(MAJOR_INTERVALS),
                    "picker_mode": "chords",
                    "chord_set": "scale",
                    "chord_formula_indices": {"scale_bound": 0},
                    "chord_inversion": -3,
                },
            )
            song, _t, _d, _p = make_song()
            self.make_controller(
                song, sequencer_store=SequencerStateStore(path=path)
            )
            self.enter_sequencer()
            self.assertEqual(self.audition_notes(), [60, 64, 67])


class WindowRestoreTests(PersistenceTestCase):
    def _restore_window(self, directory, name, state, song=None, clip=None):
        path = self.state_path(directory, name)
        self.write_state(path, state)
        if song is None:
            song, track, _d, _p = make_song()
        else:
            song, track, _d, _p = song
        if clip is not None:
            add_clip(track, **clip)
        self.make_controller(
            song, sequencer_store=SequencerStateStore(path=path)
        )
        self.enter_sequencer()

    def test_window_pitch_restores_and_skips_pitch_not_in_scale(self):
        with tempfile.TemporaryDirectory() as directory:
            base = {
                "working_root": 0,
                "working_scale_name": "Major",
                "working_intervals": list(MAJOR_INTERVALS),
                "picker_mode": "notes",
            }
            self._restore_window(
                directory,
                "g3.json",
                dict(base, window_root_pitch=67),
            )
            self.assertEqual(self.audition_notes(), [67])

            self._restore_window(
                directory,
                "out_of_scale.json",
                dict(base, window_root_pitch=61),
            )
            self.assertEqual(self.audition_notes(), [60])

            self._restore_window(
                directory,
                "low.json",
                dict(base, window_root_pitch=0),
            )
            self.assertEqual(self.audition_notes(), [0])

            self._restore_window(
                directory,
                "high.json",
                {
                    "working_root": 0,
                    "working_scale_name": "Chromatic",
                    "working_intervals": list(range(12)),
                    "picker_mode": "notes",
                    "window_root_pitch": 127,
                },
            )
            self.assertEqual(self.audition_notes(), [127])

    def test_window_pitch_converts_through_the_active_clip_scale(self):
        with tempfile.TemporaryDirectory() as directory:
            song_tuple = make_song()
            song = song_tuple[0]
            self._restore_window(
                directory,
                "clip_scale.json",
                {
                    "working_root": 0,
                    "working_scale_name": "Major",
                    "working_intervals": list(MAJOR_INTERVALS),
                    "picker_mode": "notes",
                    "window_root_pitch": 67,
                },
                song=song_tuple,
                clip={
                    "root_note": 2,
                    "scale_name": "Major",
                    "scale_intervals": MAJOR_INTERVALS,
                },
            )
            # Pitch 67 (G3) converts to degree 38 in the active D Major
            # clip scale and still maps to 67.
            self.assertIn("D Major", self.last_status())
            self.assertEqual(self.audition_notes(), [67])


class SetIsolationTests(PersistenceTestCase):
    def test_sets_are_isolated_and_other_sets_survive_saves(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            store = SequencerStateStore(path=path)
            song_a, _t, _d, _p = make_song(set_name="Set A")
            self.make_controller(song_a, sequencer_store=store)
            self.enter_sequencer()
            self.enter_chords()
            self.enter_overlay()
            self.pad_tap(0)  # Dub
            self.pad_tap(1)  # Rootless
            self.tap("TYPE")
            self.tap("S1")
            self.tap("S1")
            self.assertIn("Chord formula 3 Sus2 (Floating)", self.last_status())

            # Set B starts clean and saves its own unrelated state.
            song_b, _t, _d, _p = make_song(set_name="Set B")
            self.make_controller(
                song_b, sequencer_store=SequencerStateStore(path=path)
            )
            self.enter_sequencer()
            self.assertEqual(
                self.last_status(),
                "F1: Keys view — C Major (scale 1, root 1)",
            )
            self.assertTrue(self.surface.is_off("TYPE"))
            self.assertEqual(self.audition_notes(), [60])
            self.enter_chords()
            self.tap("S1")
            self.assertIn("Chord formula 2 Seventh", self.last_status())

            with open(path, encoding="utf-8") as handle:
                raw = json.load(handle)
            self.assertEqual(raw["version"], STORE_VERSION)
            self.assertIn("Set A", raw["sets"])
            self.assertIn("Set B", raw["sets"])
            self.assertEqual(
                raw["sets"]["Set A"]["chord_set"], "dub"
            )
            self.assertTrue(raw["sets"]["Set A"]["rootless"])
            self.assertEqual(
                raw["sets"]["Set A"]["chord_formula_indices"]["dub"], 2
            )
            self.assertEqual(
                raw["sets"]["Set B"]["chord_formula_indices"][
                    "scale_bound"
                ],
                1,
            )

            # Reopening Set A restores its own Dub state.
            fresh_a, _t, _d, _p = make_song(set_name="Set A")
            self.make_controller(
                fresh_a, sequencer_store=SequencerStateStore(path=path)
            )
            self.enter_sequencer()
            self.assertTrue(self.surface.is_bright("TYPE"))
            # Dub Sus2 index 2 rooted at C3 rootless: (62,67).
            self.assertEqual(self.audition_notes(), [62, 67])
            self.enter_overlay()
            self.assertEqual(
                self.surface.pad_colours[0], PadColour.KEY_ROOT
            )
            self.assertEqual(
                self.surface.pad_colours[1], PadColour.KEY_ROOT
            )
            self.assertEqual(
                self.surface.pad_colours[2], PadColour.KEY_DIM_BLUE
            )


class SaveTimingTests(PersistenceTestCase):
    def test_encoder_scroll_window_save_is_throttled_and_tick_flushed(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            store = CountingStore(path=path)
            song, _t, _d, _p = make_song()
            self.make_controller(song, sequencer_store=store)
            self.enter_sequencer()
            self.assertEqual(store.saves, 0)
            self.assertFalse(os.path.exists(path))

            self.encoder(20)
            self.assertEqual(store.saves, 0)
            self.controller.tick()
            self.assertEqual(store.saves, 1)
            self.assertEqual(
                self.read_state(path)["window_root_pitch"], 69
            )

            # A second scroll writes only after the 0.5 s throttle.
            self.encoder(1)
            self.controller.tick()
            self.assertEqual(store.saves, 1)
            self.clock.advance(0.2)
            self.controller.tick()
            self.assertEqual(store.saves, 1)
            self.clock.advance(0.4)
            self.controller.tick()
            self.assertEqual(store.saves, 2)
            self.assertEqual(
                self.read_state(path)["window_root_pitch"], 71
            )

            # Several scrolls inside one throttle window produce one write.
            self.clock.advance(1.0)
            self.encoder(1)
            self.encoder(1)
            self.assertEqual(store.saves, 2)
            self.controller.tick()
            self.assertEqual(store.saves, 3)
            self.controller.tick()
            self.assertEqual(store.saves, 3)

    def test_failing_store_window_save_retry_is_throttled(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(
                directory, "missing", SEQUENCER_STATE_FILENAME
            )
            store = CountingStore(path=path)
            song, _t, _d, _p = make_song()
            self.make_controller(song, sequencer_store=store)
            self.enter_sequencer()
            self.assertEqual(store.saves, 0)

            self.encoder(20)
            self.controller.tick()
            self.assertEqual(store.saves, 1)
            # Repeated 50 ms ticks inside the 0.5 s throttle attempt once.
            for _ in range(4):
                self.clock.advance(0.05)
                self.controller.tick()
            self.assertEqual(store.saves, 1)
            # A tick after the throttle window retries the failing save.
            self.clock.advance(0.35)
            self.controller.tick()
            self.assertEqual(store.saves, 2)

    def test_layer_switch_flushes_pending_window_save(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            store = CountingStore(path=path)
            song, _t, _d, _p = make_song()
            self.make_controller(song, sequencer_store=store)
            self.enter_sequencer()
            self.assertEqual(store.saves, 0)
            self.encoder(20)
            self.assertEqual(store.saves, 0)
            self.assertFalse(os.path.exists(path))

            # Switching layers without a tick flushes the pending window
            # save on deactivation.
            self.press("SHIFT")
            self.pad_press(2)
            self.release("SHIFT")
            self.assertEqual(self.controller.active_layer, "DEVICE")
            self.assertEqual(store.saves, 1)
            self.assertEqual(
                self.read_state(path)["window_root_pitch"], 69
            )

    def test_steps_dim_pad_pick_persists_synced_chord_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            store = CountingStore(path=path)
            song, track, _d, _p = make_song()
            clip = add_clip(
                track,
                notes=[note(70, 0.0), note(75, 0.0), note(79, 0.0)],
            )
            clip._song = song
            self.make_controller(song, sequencer_store=store)
            self.enter_sequencer()
            self.enter_chords()
            self.enter_overlay()
            self.pad_tap(0)  # Dub chord set
            self.tap("TYPE")
            self.tap("BROWSE")  # Steps view
            self.assertEqual(
                self.controller._handlers["SEQUENCER"].mode, "STEPS"
            )
            # Out-of-scale Dub voicing: Minor 7th (index 4), inversion 1,
            # rootless + spread.
            self.pad_press(0)
            self.tap("ENCODER_PUSH")
            self.pad_release(0)
            state = self.read_state(path)
            self.assertEqual(state["chord_formula_indices"]["dub"], 4)
            self.assertEqual(state["chord_inversion"], 1)
            self.assertTrue(state["rootless"])
            self.assertTrue(state["octave_spread"])

    def test_discrete_changes_write_through_immediately(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.state_path(directory)
            store = CountingStore(path=path)
            song, _t, _d, _p = make_song()
            self.make_controller(song, sequencer_store=store)
            self.enter_sequencer()
            self.assertEqual(store.saves, 0)

            self.enter_chords()
            self.assertEqual(store.saves, 1)  # picker toggle
            self.enter_overlay()
            self.pad_tap(0)
            self.assertEqual(store.saves, 2)  # chord set
            self.pad_tap(1)
            self.assertEqual(store.saves, 3)  # rootless
            self.pad_tap(2)
            self.assertEqual(store.saves, 4)  # octave spread
            self.tap("TYPE")
            self.tap("S1")
            self.assertEqual(store.saves, 5)  # formula
            self.tap("S2")
            self.assertEqual(store.saves, 6)  # inversion
            self.tap("S4")
            self.assertEqual(store.saves, 7)  # octave jump
            self.enter_overlay()
            self.tap("S3")  # Pentatonic -> Main first Major; auto-disables Dub
            self.assertEqual(store.saves, 8)  # scale + auto-disable correction
            self.pad_tap(14)
            self.assertEqual(store.saves, 9)  # root

    def test_controller_without_store_keeps_defaults_and_writes_nothing(
        self,
    ):
        default_path = default_sequencer_state_path()
        existed = os.path.exists(default_path)
        song, _t, _d, _p = make_song()
        self.make_controller(song, sequencer_store=None)
        self.assertIsNone(self.controller.sequencer_store)
        self.enter_sequencer()
        self.assertEqual(
            self.last_status(),
            "F1: Keys view — C Major (scale 1, root 1)",
        )
        self.assertTrue(self.surface.is_off("TYPE"))
        self.assertEqual(self.audition_notes(), [60])
        self.enter_overlay()
        self.pad_tap(0)
        self.pad_tap(1)
        self.pad_tap(2)
        self.tap("TYPE")
        self.enter_chords()
        self.tap("S1")
        self.encoder(20)
        self.controller.tick()
        self.assertEqual(os.path.exists(default_path), existed)
        self.assertEqual(
            os.path.basename(default_path), SEQUENCER_STATE_FILENAME
        )


if __name__ == "__main__":
    unittest.main()
