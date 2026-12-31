"""Sequencer Keys view (Melodic) tests for F1HidMain (ticket 27).

Covers the Sequencer sub-mode shell (Keys default, BROWSE Keys/Steps,
display ``KE``/``St``), the Melodic 16-pad window and full-range encoder
scroll, scale catalog/banks/pending inheritance/Chromatic local mode, chord
formula families (8 scale-bound, 15 Chromatic), inversion and octave jumps,
TYPE tap/hold and the Scale/Key overlay, encoder push and pad audition via
F1Bridge (missing bridge code 90), retuned role/selection colours, context
device controls on K/F with value-scaling takeover (write failure code 91),
layer validation and status/error conventions.
"""

import unittest

from F1HidMain import (
    device_layer,
    mixer_layer,
    sequencer_layer,
    session_layer,
)
from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import (
    ERROR_CODE_BRIDGE,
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
    ACTION_LAYER_MENU,
    ACTION_RECORD_QUANTIZATION_CYCLE,
    ACTION_RECORD_TOGGLE,
    ACTION_TRANSPORT_TOGGLE,
    ACTION_UNDO,
    RESERVED,
    declarations_from_modules,
    layer_problems,
    validate_layers,
)
from F1HidMain.palette import (
    KEY_DIM_BLUE_RGB,
    KEY_FIFTH_DIM_RGB,
    KEY_FIFTH_RGB,
    KEY_FOURTH_DIM_RGB,
    KEY_FOURTH_RGB,
    KEY_ROOT_DIM_RGB,
    KEY_ROOT_RGB,
    KEY_SEVENTH_DIM_RGB,
    KEY_SEVENTH_RGB,
    KEY_SIXTH_DIM_RGB,
    KEY_SIXTH_RGB,
    KEY_THIRD_DIM_RGB,
    KEY_THIRD_RGB,
    WHITE_RGB,
)
from F1HidMain.sequencer_keys import keys_pad_index
from F1HidMain.sequencer_state import (
    MISSING_BRIDGE_MESSAGE,
    MODIFIER_UNAVAILABLE_MESSAGE,
    NO_ACTIVE_SELECTION_MESSAGE,
    NO_TRACK_MODE_MESSAGE,
    OCTAVE_UNAVAILABLE_MESSAGE,
    OVERLAY_ACTIVE_MESSAGE,
    ROOT_WRITE_FAILED_MESSAGE,
    SCALE_WRITE_FAILED_MESSAGE,
    TYPE_HOLD_SECONDS,
    TYPE_UNAVAILABLE_MESSAGE,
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

OFF_RGB = (0, 0, 0)
SESSION_GREEN_RGB = (0, 127, 0)
RED_RGB = (127, 0, 0)

CATALOG_BASIC = [
    ("Major", [0, 2, 4, 5, 7, 9, 11]),
    ("Minor", [0, 2, 3, 5, 7, 8, 10]),
    ("Dorian", [0, 2, 3, 5, 7, 9, 10]),
    ("Major Pentatonic", [0, 2, 4, 7, 9]),
    ("Chromatic", list(range(12))),
    ("Alpha", [0, 2, 3]),
    ("Beta", [0, 4, 7]),
]
CATALOG_INTERVALS = {name: tuple(values) for name, values in CATALOG_BASIC}

FALLBACK_INTERVALS = {
    "Major": (0, 2, 4, 5, 7, 9, 11),
    "Minor": (0, 2, 3, 5, 7, 8, 10),
    "Dorian": (0, 2, 3, 5, 7, 9, 10),
    "Phrygian": (0, 1, 3, 5, 7, 8, 10),
    "Lydian": (0, 2, 4, 6, 7, 9, 11),
    "Mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "Locrian": (0, 1, 3, 5, 6, 8, 10),
    "Harmonic Minor": (0, 2, 3, 5, 7, 8, 11),
    "Melodic Minor": (0, 2, 3, 5, 7, 9, 11),
    "Major Pentatonic": (0, 2, 4, 7, 9),
    "Minor Pentatonic": (0, 3, 5, 7, 10),
    "Minor Blues": (0, 3, 5, 6, 7, 10),
    "Whole Tone": (0, 2, 4, 6, 8, 10),
    "Half-whole Dim.": (0, 1, 3, 4, 6, 7, 9, 10),
    "Whole-half Dim.": (0, 2, 3, 5, 6, 8, 9, 11),
    "Chromatic": tuple(range(12)),
}


def make_song(
    root_note=0,
    scale_name="Major",
    scale_intervals=None,
    scale_catalog=None,
    device_parameters=8,
    clip_slots=1,
    with_device=True,
):
    parameters = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(device_parameters)
    ]
    devices = []
    device = None
    if with_device:
        device = FakeDevice(name="Drift", parameters=parameters)
        devices.append(device)
    track = FakeTrack(
        name="Synth", devices=devices, clip_slots_count=clip_slots
    )
    if device is not None:
        track.view.selected_device = device
    if scale_intervals is None and scale_name != "Major":
        intervals = None
        if scale_catalog is not None:
            for name, values in scale_catalog:
                if name == scale_name:
                    intervals = values
                    break
        if intervals is None:
            intervals = FALLBACK_INTERVALS.get(scale_name)
        if intervals is not None:
            scale_intervals = list(intervals)
    song = FakeSong(
        tracks=[track],
        root_note=root_note,
        scale_name=scale_name,
        scale_intervals=scale_intervals,
        scale_catalog=scale_catalog,
    )
    song.select_track(track)
    return song, track, device, parameters


def add_clip(track, slot_index=0, root_note=0, scale_name="Major",
             scale_intervals=None, notes=None, clip_class=FakeClip):
    interval_map = dict(CATALOG_BASIC)
    if scale_intervals is None:
        scale_intervals = interval_map.get(
            scale_name, FALLBACK_INTERVALS.get(scale_name, (0, 2, 4, 5, 7, 9, 11))
        )
    clip = clip_class(
        length=4.0,
        song=None,
        root_note=root_note,
        scale_name=scale_name,
        scale_intervals=scale_intervals,
    )
    for note in notes or ():
        clip.add_new_notes({"notes": [note]})
    track.clip_slots[slot_index]._clip = clip
    return clip


class NoChromaticClip(FakeClip):
    @property
    def scale_name(self):
        return self._scale_name

    @scale_name.setter
    def scale_name(self, value):
        if value == "Chromatic":
            raise RuntimeError("Chromatic unsupported by Live clip")
        FakeClip.scale_name.fset(self, value)


class FlakyRootClip(FakeClip):
    def __init__(self, *args, **kwargs):
        super(FlakyRootClip, self).__init__(*args, **kwargs)
        self.fail_root = False
        self.root_writes = 0

    @property
    def root_note(self):
        return self._root_note

    @root_note.setter
    def root_note(self, value):
        self.root_writes += 1
        if self.fail_root:
            raise RuntimeError("root write blocked")
        FakeClip.root_note.fset(self, value)


class FlakyScaleClip(FakeClip):
    def __init__(self, *args, **kwargs):
        super(FlakyScaleClip, self).__init__(*args, **kwargs)
        self.fail_scale = False
        self.scale_writes = 0

    @property
    def scale_name(self):
        return self._scale_name

    @scale_name.setter
    def scale_name(self, value):
        self.scale_writes += 1
        if self.fail_scale:
            raise RuntimeError("scale write blocked")
        FakeClip.scale_name.fset(self, value)


class KeysTestCase(unittest.TestCase):
    def make_controller(self, song=None, backend=None, with_bridge=True,
                        clock=None):
        if song is None:
            song = make_song()[0]
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock()
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        settings = SettingsStore(path=None)
        settings.set("VEL", 0)
        # These Keys tests assert immediate chord note-ons; strum scheduling
        # is covered by test_f1hidmain_humanization_strum.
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

    def enter_sequencer(self, clear=False):
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=3))
        self.controller.handle(ButtonRelease(name="SHIFT"))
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

    def pad_tap(self, hardware_index):
        self.controller.handle(PadPress(index=hardware_index))
        self.controller.handle(PadRelease(index=hardware_index))

    def pad_press(self, hardware_index):
        self.controller.handle(PadPress(index=hardware_index))

    def pad_release(self, hardware_index):
        self.controller.handle(PadRelease(index=hardware_index))

    def encoder(self, delta):
        self.controller.handle(EncoderDelta(delta=delta))

    def enter_overlay(self):
        self.press("TYPE")
        self.clock.advance(TYPE_HOLD_SECONDS + 0.01)
        self.controller.tick()
        self.release("TYPE")
        self.assertIn("Scale/Key overlay", self.last_status() or "")

    def enter_chords(self):
        self.tap("TYPE")
        self.assertIn("Chords picker", self.last_status() or "")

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


# ---------------------------------------------------------------------------
# Sequencer shell: Keys default, BROWSE Keys/Steps, KE/St display
# ---------------------------------------------------------------------------


class SequencerShellTests(KeysTestCase):
    def test_enter_sequencer_defaults_to_keys_ke_display_and_status(self):
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer(clear=False)

        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertTrue(
            any("Keys view" in message for message in self.surface.statuses)
        )
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.assertTrue(self.surface.is_off("TYPE"))
        # Default C3/MIDI 60 selection on the bottom-left hardware pad 12.
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )

    def test_shift_menu_shows_layer_number_until_shift_released(self):
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.press("SHIFT")
        self.controller.handle(PadPress(index=3))
        self.assertEqual(self.controller.active_layer, "SEQUENCER")
        self.assertEqual(self.display_pair(), ("0", "4"))
        self.assertIn(
            "F1: Layer — Sequencer", self.surface.statuses
        )
        self.release("SHIFT")
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertTrue(
            any("Keys view" in message for message in self.surface.statuses)
        )

    def test_browse_toggles_keys_and_steps_with_st_display_and_pads_off(self):
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()

        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("S", "t"))
        self.assertEqual(self.last_status(), "F1: Steps view")
        self.assertTrue(self.surface.is_bright("BROWSE"))
        for index in range(16):
            self.assertEqual(
                self.surface.pad_colours[index], PadColour.OFF
            )
        self.assertEqual(
            self.surface.bottom_leds,
            {
                index: (LedState.OFF, LedState.OFF)
                for index in (1, 2, 3, 4)
            },
        )
        # Initial selected Keys pad is no longer rendered in Steps.
        self.pad_tap(12)
        self.assertEqual(self.display_pair(), ("S", "t"))

        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertIn("Keys view", self.last_status())
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )

    def test_reentering_keys_refreshes_context_after_steps(self):
        song, track, device, params = make_song(scale_catalog=CATALOG_BASIC)
        self.make_controller(song=song)
        self.enter_sequencer()
        self.tap("BROWSE")
        # External clip change while Steps view is active (existing clip
        # with notes is adopted, not overwritten).
        clip = add_clip(
            track, 0, root_note=2, scale_name="Minor",
            scale_intervals=CATALOG_INTERVALS["Minor"],
            notes=[
                {"pitch": 62, "start_time": 0.0, "duration": 0.25}
            ],
        )
        clip._song = song
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertIn("D Minor", self.last_status())
        # Bottom-left pad 1 is degree 1 of D Minor: D3 = MIDI 62.
        self.assertEqual(self.audition_notes(), [62])
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )

    def test_entering_keys_default_on_layer_entry_after_using_steps(self):
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("S", "t"))
        # Switch to Session and back to Sequencer: Keys is the default.
        self.press("SHIFT")
        self.controller.handle(PadPress(index=0))
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "SESSION")
        self.enter_sequencer()
        self.assertEqual(self.display_pair(), ("K", "E"))

    def test_steps_core_controls_are_safe_without_errors(self):
        # Ticket 29 replaces the ticket-27 Steps shell with the real Steps
        # core: S/SIZE/TYPE/pads/encoder all act through F1: statuses and
        # never report F1HidMain: errors on a normal track/clip context.
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.tap("BROWSE")
        self.surface.statuses.clear()
        for name in ("S1", "S2", "S3", "S4", "SIZE", "TYPE"):
            self.tap(name)
        self.pad_tap(0)
        self.encoder(1)
        self.press("ENCODER_PUSH")
        self.release("ENCODER_PUSH")
        self.assertFalse(
            any(
                message.startswith("F1HidMain:")
                for message in self.surface.statuses
            )
        )
        self.assertEqual(self.controller.active_layer, "SEQUENCER")


# ---------------------------------------------------------------------------
# Melodic 16-pad window, mapping, full-range scroll, held notes
# ---------------------------------------------------------------------------


class MelodicWindowTests(KeysTestCase):
    def test_default_window_c3_midi_60_bottom_left_and_pad_mapping(self):
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()

        # Hardware 12 = bottom-left local pad 1 = C3/MIDI 60 active white.
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )
        self.assertEqual(self.audition_notes(), [60])
        # Local pad 2 (D3, non-role) -> hardware 13 dim blue.
        self.assertEqual(
            self.surface.pad_colours[13], PadColour.KEY_DIM_BLUE
        )
        # Local pad 3 (E3, third) -> hardware 14 dim cyan.
        self.assertEqual(
            self.surface.pad_colours[14], PadColour.KEY_THIRD_DIM
        )
        # Local pad 5 (G3, fifth) -> hardware 8 dim fuchsia.
        self.assertEqual(
            self.surface.pad_colours[8], PadColour.KEY_FIFTH_DIM
        )
        # Local pad 8 (C4, root) -> hardware 11 dim warm yellow.
        self.assertEqual(
            self.surface.pad_colours[11], PadColour.KEY_ROOT_DIM
        )
        # Top-left hardware 0 = local pad 13 (degree 13: D5 non-role).
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.KEY_DIM_BLUE
        )

        # Pad press selects and plays note-on/off on the mapped hardware pad.
        self.bridge.events.clear()
        self.pad_press(12)
        self.assertEqual(
            self.bridge.events, [("on", 60, 100, 0)]
        )
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.assertIn("Note C3 (degree 1)", self.last_status())
        self.pad_release(12)
        self.assertEqual(
            self.bridge.events, [("on", 60, 100, 0), ("off", 60, 0)]
        )

    def test_encoder_scrolls_full_midi_range_and_clamps_without_wrap(self):
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()

        self.encoder(1)
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertIn("Note D3 (degree 2)", self.last_status())
        self.assertEqual(
            self.surface.pad_colours[13], PadColour.WHITE
        )
        self.assertEqual(self.audition_notes(), [62])

        # Scroll well past the top of the MIDI range: clamps at degree 74.
        self.encoder(100)
        self.assertEqual(self.audition_notes(), [127])
        self.assertEqual(
            self.surface.pad_colours[3], PadColour.WHITE
        )
        self.assertEqual(self.display_pair(), ("0", "5"))
        # Further clockwise turns stay clamped at the same note.
        self.encoder(1)
        self.assertEqual(self.audition_notes(), [127])

        # Scroll back past the bottom: clamps at MIDI 0 with no wrap.
        self.encoder(-200)
        self.assertEqual(self.audition_notes(), [0])
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.encoder(-1)
        self.assertEqual(self.audition_notes(), [0])

    def test_scroll_moves_window_when_selection_passes_pad_16(self):
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()

        self.encoder(16)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertIn("Note E5 (degree 3)", self.last_status())
        self.assertEqual(self.audition_notes(), [88])
        # Window shifted one pad: top-right local pad 16 holds the active
        # selection, bottom-left local pad 1 is now D3.
        self.assertEqual(
            self.surface.pad_colours[3], PadColour.WHITE
        )
        self.assertNotEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )
        self.pad_tap(12)
        self.assertEqual(self.audition_notes(), [62])

    def test_held_pad_notes_release_on_selection_and_layer_change(self):
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.bridge.events.clear()

        self.pad_press(14)
        self.assertEqual(
            self.bridge.events, [("on", 64, 100, 0)]
        )
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.encoder(1)
        # Selection changed to F3: the held E3 note must be released.
        self.assertIn(("off", 64, 0), self.bridge.events)
        self.assertFalse(
            any(event[0] == "on" for event in self.bridge.events[1:])
        )
        self.pad_release(14)
        self.assertEqual(
            sum(1 for event in self.bridge.events if event[0] == "off"),
            1,
        )

        self.bridge.events.clear()
        self.pad_press(12)
        self.assertEqual(
            self.bridge.events, [("on", 60, 100, 0)]
        )
        self.press("SHIFT")
        self.controller.handle(PadPress(index=0))
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "SESSION")
        self.assertIn(("off", 60, 0), self.bridge.events)

    def test_pad_press_auditions_chord_voicing_and_releases_all_notes(self):
        song, track, device, params = make_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.pad_press(12)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
            ],
        )
        self.pad_release(12)
        self.assertEqual(
            self.bridge.events[-3:],
            [("off", 60, 0), ("off", 64, 0), ("off", 67, 0)],
        )


# ---------------------------------------------------------------------------
# Scale catalog/banks, pending inheritance, Chromatic local mode, writes
# ---------------------------------------------------------------------------


class ScaleContextTests(KeysTestCase):
    def test_clip_scale_is_adopted_without_touching_song(self):
        song, track, device, params = make_song(
            root_note=0, scale_name="Major", scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track, 0, root_note=2, scale_name="Minor",
            scale_intervals=CATALOG_INTERVALS["Minor"],
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()

        self.assertIn("D Minor", self.last_status())
        self.assertEqual(self.audition_notes(), [62])
        self.assertEqual(clip.root_note, 2)
        self.assertEqual(clip.scale_name, "Minor")
        self.assertEqual(song.root_note, 0)
        self.assertEqual(song.scale_name, "Major")

    def test_existing_clip_with_notes_is_adopted_not_overwritten(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC, clip_slots=2
        )
        clip_a = add_clip(
            track, 0, root_note=0, scale_name="Minor",
            scale_intervals=CATALOG_INTERVALS["Minor"],
            notes=[
                {"pitch": 63, "start_time": 0.0, "duration": 0.25}
            ],
        )
        clip_b = add_clip(
            track, 1, root_note=2, scale_name="Dorian",
            scale_intervals=CATALOG_INTERVALS["Dorian"],
            notes=[
                {"pitch": 65, "start_time": 0.0, "duration": 0.25}
            ],
        )
        clip_a._song = song
        clip_b._song = song
        song.select_track(track, 0)
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertIn("C Minor", self.last_status())
        self.assertEqual(clip_a.scale_name, "Minor")

        song.select_track(track, 1)
        self.controller.handle(Refresh())
        self.assertIn("D Dorian", self.last_status())
        self.assertEqual(clip_b.scale_name, "Dorian")
        self.assertEqual(clip_b.root_note, 2)
        self.assertEqual([note.pitch for note in clip_b.notes], [65])

        song.select_track(track, 0)
        self.controller.handle(Refresh())
        self.assertEqual(clip_a.scale_name, "Minor")
        self.assertEqual(clip_a.root_note, 0)
        self.assertEqual([note.pitch for note in clip_a.notes], [63])
        self.assertEqual(song.scale_name, "Major")

    def test_pending_scale_inherited_by_new_empty_clip(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.encoder(1)  # Main bank: Major -> Minor (code 2)
        self.assertEqual(self.last_status(), "F1: Scale Minor (2) — pending clip")
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.tap("TYPE")
        self.assertIn("Notes picker — C Minor", self.last_status())

        track.clip_slots[0].create_clip(4.0)
        clip = track.clip_slots[0].clip
        clip._song = song
        self.assertEqual(clip.scale_name, "Major")
        self.controller.tick()
        self.assertEqual(clip.scale_name, "Minor")
        self.assertEqual(clip.root_note, 0)
        self.assertEqual(self.last_status(), "F1: New clip inherited C Minor")
        self.assertEqual(song.scale_name, "Major")
        self.assertEqual(song.root_note, 0)
        # The picker now uses C Minor: local pad 2 = D3 (62), pad 3 = D#3 (63).
        self.pad_tap(12)
        self.assertEqual(self.audition_notes(), [60])
        self.pad_tap(14)
        self.assertEqual(self.audition_notes(), [63])

    def test_existing_clip_with_notes_not_overwritten_by_pending_scale(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC, clip_slots=2
        )
        clip = add_clip(
            track, 1, root_note=0, scale_name="Major",
            notes=[
                {"pitch": 60, "start_time": 0.0, "duration": 0.25}
            ],
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.encoder(1)  # pending C Minor
        self.tap("TYPE")

        song.select_track(track, 1)
        self.controller.handle(Refresh())
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(clip.root_note, 0)
        self.assertIn("C Major", self.last_status())

    def test_defensive_scale_catalog_fallbacks(self):
        class RaisingCatalogBackend(LomLiveBackend):
            def scale_catalog(self):
                raise RuntimeError("catalog unavailable")

        song, track, device, params = make_song()
        backend = RaisingCatalogBackend(song)
        self.make_controller(song=song, backend=backend)
        self.enter_sequencer()
        self.assertIn("C Major (scale 1, root 1)", self.last_status())
        self.enter_overlay()
        self.encoder(1)
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertIn("Scale Minor (2)", self.last_status())
        # Fallback catalog still reaches Chromatic in the symmetric bank.
        self.tap("S4")  # Main -> Pentatonic first Major Pentatonic (10)
        self.assertEqual(self.display_pair(), ("1", "0"))
        self.encoder(-1)  # wrap backward to last Pentatonic entry Chromatic (16)
        self.assertEqual(self.display_pair(), ("1", "6"))
        self.assertIn("Scale Chromatic (16)", self.last_status())

        class MalformedCatalogBackend(LomLiveBackend):
            def scale_catalog(self):
                return (
                    ("Major", (0, 2, 4, 5, 7, 9, 11)),
                    ("Minor", (0, 2, 3, 5, 7, 8, 10)),
                    ("Broken", (3, 1)),
                    ("Unsorted", (0, 5, 2)),
                    ("Dup", (0, 2, 2)),
                    ("NoRoot", (2, 4, 7)),
                    ("Empty", ()),
                    (None, None),
                )

        song2, track2, device2, params2 = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(
            song=song2, backend=MalformedCatalogBackend(song2)
        )
        self.enter_sequencer()
        self.enter_overlay()
        self.encoder(1)
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertIn("Scale Minor (2)", self.last_status())
        # Chromatic is synthesized and remains reachable (code 3).
        self.tap("S4")
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertIn("Scale Chromatic (3)", self.last_status())

    def test_local_chromatic_mode_when_live_rejects_clip_scale(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC, clip_slots=2
        )
        clip_a = add_clip(
            track, 0, root_note=0, scale_name="Major",
            clip_class=NoChromaticClip,
        )
        clip_b = add_clip(
            track, 1, root_note=0, scale_name="Major",
            notes=[
                {"pitch": 62, "start_time": 0.0, "duration": 0.25}
            ],
        )
        clip_a._song = song
        clip_b._song = song
        song.select_track(track, 0)
        self.make_controller(song=song)
        self.enter_sequencer()

        self.enter_overlay()
        self.tap("S4")  # Pentatonic bank -> Major Pentatonic
        self.assertEqual(self.display_pair(), ("0", "4"))
        self.encoder(1)  # Chromatic (code 5)
        self.assertEqual(clip_a.scale_name, "Major Pentatonic")
        self.assertEqual(self.display_pair(), ("0", "5"))
        self.assertEqual(
            self.last_status(),
            "F1: Chromatic (5) local mode — clip scale unchanged",
        )
        self.assertIn(
            "F1HidMain: Chromatic scale active locally; "
            "Live clip scale unchanged",
            self.logs,
        )
        self.tap("TYPE")
        self.assertIn("C Chromatic (scale 5, root 1)", self.last_status())
        self.pad_tap(13)  # local pad 2 = C#3 = MIDI 61
        self.assertEqual(self.audition_notes(), [61])

        # Clip identity change exits local Chromatic mode.
        song.select_track(track, 1)
        self.controller.handle(Refresh())
        self.assertIn("C Major (scale 1, root 1)", self.last_status())
        self.pad_tap(13)
        self.assertEqual(self.audition_notes(), [62])
        self.assertEqual(clip_a.scale_name, "Major Pentatonic")

    def test_external_clip_scale_change_exits_local_chromatic_mode(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track, 0, root_note=0, scale_name="Major",
            clip_class=NoChromaticClip,
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.tap("S4")
        self.encoder(1)
        self.assertEqual(self.display_pair(), ("0", "5"))
        self.tap("TYPE")

        clip.scale_name = "Minor"
        self.controller.handle(Refresh())
        self.pad_tap(14)  # C Minor local pad 3 = D#3 = 63
        self.assertEqual(self.audition_notes(), [63])

    def test_pending_chromatic_local_mode_without_clip(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.tap("S4")
        self.encoder(1)  # Chromatic pending
        self.assertEqual(self.display_pair(), ("0", "5"))
        self.assertEqual(
            self.last_status(), "F1: Scale Chromatic (5) — local mode"
        )
        self.tap("TYPE")

        track.clip_slots[0].create_clip(4.0)
        clip = track.clip_slots[0].clip
        clip._song = song
        self.controller.tick()
        # Live clip keeps its raw Major scale; root is written locally.
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(clip.root_note, 0)
        self.assertEqual(
            self.last_status(),
            "F1: New clip uses local Chromatic — root C",
        )
        self.pad_tap(13)
        self.assertEqual(self.audition_notes(), [61])
        self.assertEqual(song.scale_name, "Major")

    def test_overlay_root_and_scale_writes_are_per_clip_and_latched(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC, clip_slots=2
        )
        clip_a = add_clip(
            track, 0, root_note=0, scale_name="Major",
            clip_class=FlakyRootClip,
        )
        clip_b = add_clip(
            track, 1, root_note=0, scale_name="Major"
        )
        clip_a._song = song
        clip_b._song = song
        song.select_track(track, 0)
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()

        # Selecting an already-active root does not write Live again.
        self.pad_tap(keys_pad_index(0))
        writes_before = clip_a.root_writes
        self.pad_tap(keys_pad_index(0))
        self.assertEqual(clip_a.root_writes, writes_before)
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.assertEqual(self.last_status(), "F1: Root C (1) already active")

        # Root D (root 2): hardware 14 (local pad 3) writes only clip A.
        self.pad_tap(keys_pad_index(2))
        self.assertEqual(clip_a.root_note, 2)
        self.assertEqual(clip_b.root_note, 0)
        self.assertEqual(song.root_note, 0)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(self.last_status(), "F1: Root D (3) — clip")
        # Encoder +1 cycles Major -> Minor on the clip only.
        self.encoder(1)
        self.assertEqual(clip_a.scale_name, "Minor")
        self.assertEqual(clip_b.scale_name, "Major")
        self.assertEqual(song.scale_name, "Major")
        self.assertEqual(
            tuple(clip_a.scale_intervals), CATALOG_INTERVALS["Minor"]
        )
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertEqual(self.last_status(), "F1: Scale Minor (2) — clip")

        # Root write failure reports status, latches 91, keeps overlay open.
        clip_a.fail_root = True
        self.pad_tap(keys_pad_index(4))
        self.assertEqual(self.last_status(), ROOT_WRITE_FAILED_MESSAGE)
        self.assertIn(ROOT_WRITE_FAILED_MESSAGE, self.logs)
        self.assertEqual(clip_a.root_note, 2)
        # Overlay remains open (root pad colours still overlay): the next
        # scale selection still works.
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_PARAMETER)
        clip_a.fail_root = False
        self.encoder(1)  # Minor -> Dorian
        self.assertEqual(clip_a.scale_name, "Dorian")
        self.assertEqual(self.controller.display_value, 3)
        self.assertIsNone(self.controller._display.error_code)

    def test_scale_write_failure_reports_status_and_latches_91(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track, 0, root_note=0, scale_name="Major",
            clip_class=FlakyScaleClip,
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        clip.fail_scale = True
        display_before = self.controller.display_value
        self.encoder(1)
        self.assertEqual(self.last_status(), SCALE_WRITE_FAILED_MESSAGE)
        self.assertIn(SCALE_WRITE_FAILED_MESSAGE, self.logs)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(self.controller.display_value, display_before)
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_PARAMETER)

        clip.fail_scale = False
        self.encoder(1)
        self.assertEqual(clip.scale_name, "Minor")
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertIsNone(self.controller._display.error_code)


# ---------------------------------------------------------------------------
# Chord formulas, inversion, octave jumps, picker
# ---------------------------------------------------------------------------


class ChordTests(KeysTestCase):
    def test_s1_cycles_scale_bound_formulas_with_led_and_voicings(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()

        expected = [
            ("Seventh", [60, 64, 67, 71], 2, True),
            ("Ninth", [60, 64, 67, 71, 74], 3, True),
            ("Sus4", [60, 65, 67], 4, False),
            ("Fifth", [60, 67], 5, False),
            ("Third", [60, 64], 6, False),
            ("1-4-7", [60, 65, 71], 7, True),
            ("Octave", [60, 72], 8, False),
            ("Triad", [60, 64, 67], 1, False),
        ]
        for name, notes, code, extended in expected:
            self.tap("S1")
            self.assertIn(
                "Chord formula %d %s" % (code, name), self.last_status()
            )
            self.assertEqual(self.display_pair(), ("0", str(code)))
            self.assertEqual(self.audition_notes(), notes)
            bright = self.surface.bottom_leds[1][0] is LedState.BRIGHT
            self.assertEqual(bright, extended, name)
            self.assertEqual(
                self.surface.pad_colours[12], PadColour.WHITE
            )

    def test_s2_cycles_shared_inversion_and_voicings(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()

        self.tap("S2")
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.assertEqual(
            self.last_status(), "F1: Chord inversion 1 (first inversion)"
        )
        self.assertEqual(self.audition_notes(), [64, 67, 72])
        self.tap("S2")
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertEqual(
            self.last_status(), "F1: Chord inversion 2 (second inversion)"
        )
        self.assertEqual(self.audition_notes(), [67, 72, 76])
        self.tap("S2")
        self.assertEqual(self.display_pair(), ("0", "0"))
        self.assertEqual(
            self.last_status(), "F1: Chord inversion 0 (root position)"
        )
        self.assertEqual(self.audition_notes(), [60, 64, 67])
        self.assertEqual(self.surface.pad_colours[12], PadColour.WHITE)

    def test_s1_s2_unavailable_in_notes_mode(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.tap("S1")
        self.assertEqual(self.last_status(), MODIFIER_UNAVAILABLE_MESSAGE)
        self.tap("S2")
        self.assertEqual(self.last_status(), MODIFIER_UNAVAILABLE_MESSAGE)
        self.assertEqual(self.audition_notes(), [60])

    def test_s3_s4_octave_jumps_keep_local_pad_in_notes_and_chords(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()

        # Notes: select local pad 3 (E3) on hardware 14.
        self.pad_tap(14)
        self.assertEqual(self.audition_notes(), [64])
        self.tap("S4")
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(
            self.last_status(), "F1: Octave up — Note E4 (degree 3)"
        )
        self.assertEqual(self.audition_notes(), [76])
        self.assertEqual(self.surface.pad_colours[14], PadColour.WHITE)
        self.tap("S3")
        self.assertEqual(self.audition_notes(), [64])
        self.assertEqual(
            self.last_status(), "F1: Octave down — Note E3 (degree 3)"
        )

        # Chords: retain formula and inversion, move the whole window.
        self.pad_tap(12)
        self.enter_chords()
        self.tap("S1")  # Seventh
        self.tap("S2")  # first inversion
        self.assertEqual(self.audition_notes(), [64, 67, 71, 72])
        self.tap("S4")
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.assertEqual(
            self.last_status(), "F1: Octave up — Chord C4 (degree 1)"
        )
        self.assertEqual(self.audition_notes(), [76, 79, 83, 84])
        self.assertEqual(self.surface.pad_colours[12], PadColour.WHITE)
        self.tap("S3")
        self.assertEqual(self.audition_notes(), [64, 67, 71, 72])

        # Clamps at the MIDI limit with a status, no wrap.
        for _ in range(6):
            self.tap("S3")
        self.assertIn("F1: Octave limit —", self.last_status())
        first_clamped = self.audition_notes()
        self.tap("S3")
        self.assertEqual(self.audition_notes(), first_clamped)

    def test_s3_s4_octave_jumps_in_notes_preserve_local_pad(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.tap("S4")
        # Pad 1 is now C4 = MIDI 72, still on the bottom-left hardware pad.
        self.assertEqual(self.audition_notes(), [72])
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.assertEqual(self.surface.pad_colours[12], PadColour.WHITE)

    def test_formula_families_cover_8_and_15_and_retain_indices(self):
        song, track, device, params = make_song(
            scale_name="Chromatic",
            scale_intervals=list(range(12)),
            scale_catalog=CATALOG_BASIC,
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertIn("C Chromatic", self.last_status())
        self.enter_chords()

        # Chromatic family starts at 1 Major.
        self.assertEqual(self.audition_notes(), [60, 64, 67])
        self.tap("S1")
        self.assertIn("Chord formula 2 Minor", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 63, 67])
        self.tap("S1")
        self.assertIn("Chord formula 3 Sus4", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 65, 67])

        # Chromatic -> Major via overlay: scale-bound family defaults to 1 Triad.
        self.enter_overlay()
        self.tap("S4")  # Pentatonic -> Main? active Pentatonic -> Other(empty)...
        self.tap("S4")  # Main -> Major
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.assertIn("Scale Major (1)", self.last_status())
        self.tap("TYPE")
        self.assertIn("Chords picker — C Major", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 64, 67])
        self.tap("S1")
        self.assertIn("Chord formula 2 Seventh", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 64, 67, 71])

        # Back to Chromatic: its retained index 2 advances to 4 Major 7.
        self.enter_overlay()
        self.tap("S4")  # Main -> Pentatonic (Major Pentatonic)
        self.encoder(1)  # -> Chromatic
        self.assertEqual(self.display_pair(), ("0", "5"))
        self.tap("TYPE")
        self.assertIn("Chords picker — C Chromatic", self.last_status())
        self.tap("S1")
        self.assertIn("Chord formula 4 Major 7", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 64, 67, 71])

        # Remaining Chromatic formulas 5-15 cycle back to 1 Major.
        names = [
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
        ]
        for label in names:
            self.tap("S1")
            self.assertIn("Chord formula " + label, self.last_status())
        self.tap("S1")
        self.assertIn("Chord formula 1 Major", self.last_status())
        self.assertEqual(self.audition_notes(), [60, 64, 67])


# ---------------------------------------------------------------------------
# TYPE tap/hold and Scale/Key overlay
# ---------------------------------------------------------------------------


class TypeAndOverlayTests(KeysTestCase):
    def test_type_tap_toggles_picker_on_release_and_updates_led(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.press("TYPE")
        # Press alone does not toggle yet.
        self.assertFalse(
            any("picker" in message for message in self.surface.statuses)
        )
        self.release("TYPE")
        self.assertEqual(
            self.last_status(),
            "F1: Chords picker — C Major (scale 1, root 1)",
        )
        self.assertTrue(self.surface.is_bright("TYPE"))
        self.assertEqual(
            self.audition_notes(), [60, 64, 67]
        )
        self.tap("TYPE")
        self.assertEqual(
            self.last_status(),
            "F1: Notes picker — C Major (scale 1, root 1)",
        )
        self.assertTrue(self.surface.is_off("TYPE"))
        self.assertEqual(self.audition_notes(), [60])

    def test_type_hold_opens_overlay_at_half_second_on_tick(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.surface.statuses.clear()

        self.press("TYPE")
        self.clock.advance(TYPE_HOLD_SECONDS - 0.1)
        self.controller.tick()
        self.assertFalse(
            any("Scale/Key overlay" in message for message in self.surface.statuses)
        )
        self.clock.advance(0.2)
        self.controller.tick()
        self.assertIn("Scale/Key overlay", self.last_status())
        self.assertEqual(self.display_pair(), ("0", "1"))
        # Releasing after the hold does not also fire the tap toggle.
        self.surface.statuses.clear()
        self.release("TYPE")
        self.assertFalse(
            any("picker" in message for message in self.surface.statuses)
        )
        self.assertEqual(self.surface.statuses, [])
        self.assertTrue(self.surface.is_bright("TYPE"))
        self.controller.tick()
        self.assertTrue(self.surface.is_bright("TYPE"))
        # Short TYPE tap exits the overlay back to Notes.
        self.tap("TYPE")
        self.assertEqual(
            self.last_status(),
            "F1: Notes picker — C Major (scale 1, root 1)",
        )
        self.assertTrue(self.surface.is_off("TYPE"))
        self.assertEqual(self.audition_notes(), [60])

    def test_release_after_hold_without_tick_opens_overlay_not_tap(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.press("TYPE")
        self.clock.advance(TYPE_HOLD_SECONDS + 0.05)
        self.release("TYPE")
        self.assertIn("Scale/Key overlay", self.last_status())
        self.assertTrue(self.surface.is_bright("TYPE"))
        self.controller.tick()
        self.assertTrue(self.surface.is_bright("TYPE"))
        self.tap("TYPE")
        self.assertEqual(self.audition_notes(), [60])

    def test_overlay_root_pads_map_c_to_b_with_colours_and_writes(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track, 0, root_note=0, scale_name="Major"
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.bridge.events.clear()

        # Local root pads 1-12 map to hardware 12,13,14,15,8..7; pads
        # 13-15 are toggles off and pad 16 (hardware 3) is off.
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.KEY_ROOT
        )
        for hardware in (0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 13, 14, 15):
            self.assertEqual(
                self.surface.pad_colours[hardware], PadColour.KEY_DIM_BLUE
            )
        self.assertEqual(
            self.surface.pad_colours[3], PadColour.OFF
        )

        # Root D (pitch class 2) = local pad 3 = hardware 14.
        self.pad_tap(14)
        self.assertEqual(clip.root_note, 2)
        self.assertEqual(song.root_note, 0)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(self.last_status(), "F1: Root D (3) — clip")
        self.assertEqual(
            self.surface.pad_colours[14], PadColour.KEY_ROOT
        )
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.KEY_DIM_BLUE
        )
        self.assertEqual(
            self.surface.pad_colours[0], PadColour.KEY_DIM_BLUE
        )
        # Pad 16 is off and inert.
        self.pad_tap(3)
        self.assertEqual(clip.root_note, 2)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(self.bridge.events, [])
        self.assertEqual(
            self.surface.pad_colours[14], PadColour.KEY_ROOT
        )
        self.assertEqual(
            self.surface.pad_colours[3], PadColour.OFF
        )

        # Same root again reports already active without writing.
        writes = clip.root_writes if hasattr(clip, "root_writes") else None
        self.surface.statuses.clear()
        self.pad_tap(14)
        self.assertEqual(self.last_status(), "F1: Root D (3) already active")
        self.assertEqual(clip.root_note, 2)
        if writes is not None:
            self.assertEqual(clip.root_writes, writes)
        # Active selection reset to degree 1 root = D3 (MIDI 62).
        self.tap("TYPE")
        self.assertEqual(self.audition_notes(), [62])

    def test_overlay_pending_root_without_clip_then_new_clip_inherits(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.pad_tap(14)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(self.last_status(), "F1: Root D (3) — pending clip")
        self.assertFalse(track.clip_slots[0].has_clip)
        self.tap("TYPE")

        track.clip_slots[0].create_clip(4.0)
        clip = track.clip_slots[0].clip
        clip._song = song
        self.controller.tick()
        self.assertEqual(clip.root_note, 2)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(song.root_note, 0)
        self.assertEqual(self.last_status(), "F1: New clip inherited D Major")

    def test_overlay_encoder_cycles_scales_with_wrap_and_resets_selection(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track, 0, root_note=0, scale_name="Major",
            notes=[
                {"pitch": 60, "start_time": 0.0, "duration": 0.25},
                {"pitch": 64, "start_time": 0.0, "duration": 0.25},
            ],
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        # Move selection away from pad 0 before entering overlay.
        self.encoder(3)
        self.enter_overlay()

        self.encoder(1)
        self.assertEqual(clip.scale_name, "Minor")
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertEqual(self.last_status(), "F1: Scale Minor (2) — clip")
        self.assertEqual(
            tuple(clip.scale_intervals), CATALOG_INTERVALS["Minor"]
        )
        # Window and selection reset to degree 1 root (C3 = 60).
        self.encoder(-1)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.encoder(-1)  # wraps backward to last Main scale Dorian (3)
        self.assertEqual(clip.scale_name, "Dorian")
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(
            self.last_status(), "F1: Scale Dorian (3) — clip"
        )
        self.assertEqual(song.scale_name, "Major")
        # Clip notes are never rewritten by scale changes.
        self.assertEqual(
            [(note.pitch, note.start_time) for note in clip.notes],
            [(60, 0.0), (64, 0.0)],
        )
        self.tap("TYPE")
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )
        self.assertEqual(self.audition_notes(), [60])

    def test_overlay_s3_s4_switch_banks_cyclically_and_skip_empty(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track, 0, root_note=0, scale_name="Major"
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()

        self.tap("S4")  # Main -> Pentatonic first Major Pentatonic (4)
        self.assertEqual(clip.scale_name, "Major Pentatonic")
        self.assertEqual(self.display_pair(), ("0", "4"))
        self.assertEqual(
            self.last_status(), "F1: Scale Major Pentatonic (4) — clip"
        )
        self.tap("S4")  # Pentatonic -> Other first Alpha (6)
        self.assertEqual(clip.scale_name, "Alpha")
        self.assertEqual(self.display_pair(), ("0", "6"))
        self.tap("S4")  # Other -> Main first Major (1)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.tap("S3")  # Main -> Other first Alpha (6)
        self.assertEqual(clip.scale_name, "Alpha")
        self.assertEqual(self.display_pair(), ("0", "6"))
        self.tap("S3")  # Other -> Pentatonic first Major Pentatonic (4)
        self.assertEqual(clip.scale_name, "Major Pentatonic")
        self.assertEqual(self.display_pair(), ("0", "4"))
        self.tap("S3")  # Pentatonic -> Main first Major (1)
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(self.display_pair(), ("0", "1"))

        # Catalog whose Main bank is empty skips Main cyclically.
        catalog = [
            ("Zeta", [0, 2, 4, 5, 7, 9, 11]),
            ("Chromatic", list(range(12))),
        ]
        song2, track2, device2, params2 = make_song(
            scale_name="Zeta",
            scale_intervals=[0, 2, 4, 5, 7, 9, 11],
            scale_catalog=catalog,
        )
        self.make_controller(song=song2)
        self.enter_sequencer()
        self.enter_overlay()
        # Main empty, Pentatonic Chromatic (1), Other Zeta (2).
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.tap("S4")
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.assertIn("Scale Chromatic (1)", self.last_status())
        self.tap("S4")
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertIn("Scale Zeta (2)", self.last_status())

    def test_overlay_blocks_conflicting_controls_and_keeps_live_controls(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track, 0, root_note=0, scale_name="Major",
            notes=[
                {"pitch": 60, "start_time": 0.0, "duration": 0.25}
            ],
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.bridge.events.clear()
        selection_root = clip.root_note
        selection_scale = clip.scale_name

        for name in ("BROWSE", "SIZE", "S1", "S2", "ENCODER_PUSH"):
            self.surface.statuses.clear()
            self.tap(name)
            self.assertEqual(
                self.last_status(), OVERLAY_ACTIVE_MESSAGE, name
            )
            self.assertTrue(
                self.last_status().startswith("F1HidMain:"), name
            )
            self.assertIn("Scale/Key overlay", self.last_status() or "")
        self.assertEqual(clip.root_note, selection_root)
        self.assertEqual(clip.scale_name, selection_scale)
        self.assertEqual(self.bridge.events, [])
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.KEY_ROOT
        )

        # Live controls keep working while the overlay stays open.
        self.press("SYNC")
        self.assertTrue(song.is_playing)
        self.press("SYNC")
        self.assertFalse(song.is_playing)
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.KEY_ROOT
        )

        displays_before = len(self.surface.displays)
        self.press("QUANT")
        self.assertGreater(len(self.surface.displays), displays_before)
        self.assertEqual(self.surface.displays[-1][:4], ("1", "6", False, True))

        undo_before = song.undo_calls
        self.press("REVERSE")
        self.assertEqual(song.undo_calls, undo_before + 1)

        self.tap("CAPTURE")
        self.assertTrue(song.session_record)
        self.tap("CAPTURE")
        self.assertFalse(song.session_record)

        # K/F device controls stay live in the overlay.
        self.controller.handle(KnobValue(index=0, value=8191))
        self.controller.handle(KnobValue(index=0, value=16383))
        self.assertAlmostEqual(params[0].value, 1.0)
        self.controller.handle(FaderValue(index=0, value=8191))
        self.controller.handle(FaderValue(index=0, value=16383))
        self.assertAlmostEqual(params[4].value, 1.0)
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.KEY_ROOT
        )
        # Overlay still active and exit with TYPE still works.
        self.tap("TYPE")
        self.assertIn("Notes picker", self.last_status())
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )

    def test_overlay_entry_releases_held_audition_notes(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.bridge.events.clear()
        self.pad_press(12)
        self.assertIn(("on", 60, 100, 0), self.bridge.events)
        self.press("TYPE")
        self.clock.advance(TYPE_HOLD_SECONDS + 0.01)
        self.controller.tick()
        self.assertIn(("off", 60, 0), self.bridge.events)
        self.release("TYPE")
        self.assertIn("Scale/Key overlay", self.last_status())

    def test_type_available_only_in_melodic_keys_and_panic_hook(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.bridge.events.clear()
        # TYPE + ENCODER_PUSH hook releases held notes and suppresses tap.
        self.pad_press(12)
        self.press("TYPE")
        self.tap("ENCODER_PUSH")
        self.assertIn("Panic", self.last_status())
        self.assertIn(("off", 60, 0), self.bridge.events)
        self.assertFalse(
            any(event[0] == "short" for event in self.bridge.events)
        )
        self.release("TYPE")
        self.assertNotIn("picker", self.last_status())

        # Empty/audio track: TYPE unavailable and safe statuses.
        empty_song, empty_track, _, _ = make_song(with_device=False)
        self.make_controller(song=empty_song)
        self.enter_sequencer()
        self.assertEqual(self.last_status(), NO_TRACK_MODE_MESSAGE)
        self.tap("TYPE")
        self.assertEqual(self.last_status(), TYPE_UNAVAILABLE_MESSAGE)
        self.tap("S1")
        self.assertEqual(self.last_status(), MODIFIER_UNAVAILABLE_MESSAGE)
        self.tap("S4")
        self.assertEqual(self.last_status(), OCTAVE_UNAVAILABLE_MESSAGE)
        self.encoder(1)
        self.assertEqual(self.last_status(), NO_TRACK_MODE_MESSAGE)
        self.pad_tap(12)
        self.assertEqual(self.last_status(), NO_ACTIVE_SELECTION_MESSAGE)


# ---------------------------------------------------------------------------
# Audition via F1Bridge / missing bridge error code 90
# ---------------------------------------------------------------------------


class AuditionTests(KeysTestCase):
    def test_encoder_push_auditions_notes_and_chords(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.assertEqual(self.audition_notes(), [60])
        self.assertEqual(
            [event for event in self.bridge.events if event[0] == "short"][0],
            ("short", 60, 100, 0, 0.25),
        )
        self.enter_chords()
        self.assertEqual(self.audition_notes(), [60, 64, 67])

    def test_missing_bridge_reports_error_code_90_and_clears(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song, with_bridge=False)
        self.enter_sequencer()
        self.press("ENCODER_PUSH")
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.logs)
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_BRIDGE)
        # Pad press still selects but reports the missing bridge safely.
        self.pad_tap(14)
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertIsNone(self.bridge)
        # Next display action clears the latched error code.
        self.clock.advance(2.5)
        self.controller.tick()
        self.encoder(1)
        self.assertEqual(self.display_pair(), ("0", "4"))
        self.assertIsNone(self.controller._display.error_code)

    def test_bridge_marked_unavailable_reports_code_90(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.bridge.is_available = lambda: False
        self.enter_sequencer()
        self.bridge.events.clear()
        self.press("ENCODER_PUSH")
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        self.assertEqual(self.bridge.events, [])
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_BRIDGE)


# ---------------------------------------------------------------------------
# Retuned scale-role and presence colours
# ---------------------------------------------------------------------------


class ColourTests(KeysTestCase):
    def test_retuned_palette_values_are_distinct_from_green_and_white(self):
        self.assertEqual(KEY_ROOT_RGB, (127, 96, 0))
        self.assertEqual(KEY_THIRD_RGB, (127, 0, 0))
        self.assertEqual(KEY_THIRD_DIM_RGB, (32, 0, 0))
        self.assertEqual(KEY_FOURTH_RGB, (0, 64, 127))
        self.assertEqual(KEY_FOURTH_DIM_RGB, (0, 16, 32))
        self.assertEqual(KEY_FIFTH_RGB, (127, 0, 127))
        self.assertEqual(KEY_SIXTH_RGB, (127, 64, 0))
        self.assertEqual(KEY_SIXTH_DIM_RGB, (32, 16, 0))
        self.assertEqual(KEY_SEVENTH_RGB, (96, 0, 127))
        self.assertEqual(KEY_DIM_BLUE_RGB, (0, 0, 48))
        role_colours = [
            KEY_ROOT_RGB,
            KEY_THIRD_RGB,
            KEY_FOURTH_RGB,
            KEY_FIFTH_RGB,
            KEY_SIXTH_RGB,
            KEY_SEVENTH_RGB,
        ]
        for colour in role_colours:
            self.assertNotEqual(colour, WHITE_RGB)
            self.assertNotEqual(colour, SESSION_GREEN_RGB)
            # Pads use green for feedback; cyan-like colours (zero red with
            # green at or above blue) must not also be role colours because
            # they are too close on the F1 LEDs. Azure blue keeps green
            # below blue.
            self.assertFalse(
                colour[0] == 0
                and colour[1] > 0
                and colour[1] >= colour[2],
                colour,
            )
            for channel in colour:
                self.assertGreaterEqual(channel, 0)
                self.assertLessEqual(channel, 127)
        self.assertEqual(len(set(role_colours)), 6)
        dim_colours = [
            KEY_ROOT_DIM_RGB,
            KEY_THIRD_DIM_RGB,
            KEY_FOURTH_DIM_RGB,
            KEY_FIFTH_DIM_RGB,
            KEY_SIXTH_DIM_RGB,
            KEY_SEVENTH_DIM_RGB,
            KEY_DIM_BLUE_RGB,
        ]
        self.assertEqual(len(set(dim_colours)), 7)
        for bright, dim in (
            (KEY_ROOT_RGB, KEY_ROOT_DIM_RGB),
            (KEY_THIRD_RGB, KEY_THIRD_DIM_RGB),
            (KEY_FOURTH_RGB, KEY_FOURTH_DIM_RGB),
            (KEY_FIFTH_RGB, KEY_FIFTH_DIM_RGB),
            (KEY_SIXTH_RGB, KEY_SIXTH_DIM_RGB),
            (KEY_SEVENTH_RGB, KEY_SEVENTH_DIM_RGB),
        ):
            self.assertGreater(sum(bright), sum(dim))
        self.assertEqual(PadColour.KEY_ROOT.rgb, KEY_ROOT_RGB)
        self.assertEqual(PadColour.KEY_THIRD.rgb, KEY_THIRD_RGB)
        self.assertEqual(PadColour.KEY_FOURTH.rgb, KEY_FOURTH_RGB)
        self.assertEqual(PadColour.KEY_FIFTH.rgb, KEY_FIFTH_RGB)
        self.assertEqual(PadColour.KEY_SIXTH.rgb, KEY_SIXTH_RGB)
        self.assertEqual(PadColour.KEY_SEVENTH.rgb, KEY_SEVENTH_RGB)
        self.assertEqual(PadColour.KEY_DIM_BLUE.rgb, KEY_DIM_BLUE_RGB)
        self.assertEqual(PadColour.NOTE_FLASH.rgb, (0, 127, 0))
        self.assertEqual(PadColour.CLIP_NOTE_FLASH.rgb, (0, 0, 127))
        self.assertNotEqual(
            PadColour.CLIP_NOTE_FLASH.rgb,
            PadColour.NOTE_FLASH.rgb,
        )
        self.assertEqual(PadColour.WHITE.rgb, WHITE_RGB)
        self.assertEqual(PadColour.OFF.rgb, OFF_RGB)
        # Active selection no longer uses bright green anywhere.
        self.assertNotIn(
            PadColour.BRIGHT_GREEN if hasattr(PadColour, "BRIGHT_GREEN") else None,
            list(PadColour),
        )

    def test_notes_roles_presence_brightness_and_white_active_selection(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track, 0, root_note=0, scale_name="Major",
            notes=[
                # E3 (third), G3 (fifth), C4 (root), F3 non-role present.
                {"pitch": 64, "start_time": 0.0, "duration": 0.25},
                {"pitch": 67, "start_time": 0.0, "duration": 0.25},
                {"pitch": 72, "start_time": 0.0, "duration": 0.25},
                {"pitch": 65, "start_time": 0.25, "duration": 0.25},
            ],
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()

        # Hardware mapping: local 0=12, 2=14 (E3 third), 3=15 (F3 non-role),
        # 4=8 (G3 fifth), 6=10 (B3 seventh), 7=11 (C4 root).
        self.assertEqual(self.surface.pad_colours[12], PadColour.WHITE)
        self.assertEqual(
            self.surface.pad_colours[14], PadColour.KEY_THIRD
        )
        self.assertEqual(
            self.surface.pad_colours[8], PadColour.KEY_FIFTH
        )
        self.assertEqual(
            self.surface.pad_colours[11], PadColour.KEY_ROOT
        )
        self.assertEqual(
            self.surface.pad_colours[15], PadColour.KEY_DIM_BLUE
        )
        self.assertEqual(
            self.surface.pad_colours[10], PadColour.KEY_SEVENTH_DIM
        )
        # Root C3 (local 0) is active; absent roles are dim.
        self.assertEqual(
            self.surface.pad_colours[13], PadColour.KEY_DIM_BLUE
        )

        # Selecting another pad turns it white and restores previous role.
        self.pad_tap(14)
        self.assertEqual(self.surface.pad_colours[14], PadColour.WHITE)
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.KEY_ROOT_DIM
        )
        # No pad uses session green or red.
        for index in range(16):
            self.assertNotIn(
                self.surface.pad_colours[index],
                (PadColour.LAYER_SESSION, PadColour.RED),
            )

    def test_chords_role_presence_uses_complete_current_voicing(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track, 0, root_note=0, scale_name="Major",
            notes=[
                # Complete E minor triad (chord-root degree 3, third role).
                {"pitch": 64, "start_time": 0.0, "duration": 0.25},
                {"pitch": 67, "start_time": 0.0, "duration": 0.25},
                {"pitch": 71, "start_time": 0.0, "duration": 0.25},
            ],
        )
        clip._song = song
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()

        # Local pad 3 (E3) = hardware 14: complete triad -> bright third.
        self.assertEqual(
            self.surface.pad_colours[14], PadColour.KEY_THIRD
        )
        # Local pad 5 (G3) = hardware 8: G major triad incomplete -> dim fifth.
        self.assertEqual(
            self.surface.pad_colours[8], PadColour.KEY_FIFTH_DIM
        )
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )

        # S1 -> Fifth formula (intervals 0, 4): E fifth is E+B (64,71).
        # Both are present, so the incomplete triad becomes a complete
        # fifth chord and the third-role pad brightens.
        for _ in range(4):
            self.tap("S1")
        self.assertIn("Chord formula 5 Fifth", self.last_status())
        self.assertEqual(
            self.surface.pad_colours[14], PadColour.KEY_THIRD
        )
        self.assertEqual(
            self.surface.pad_colours[8], PadColour.KEY_FIFTH_DIM
        )

        # S2 inversion changes the current voicing: first inversion of the
        # fifth formula on E is still E+B; on G root -> G+D (67,74) missing D
        # so local pad 5 stays dim, while S2 shifts active selection voicing.
        self.tap("S2")
        self.assertIn(
            "Chord inversion 1", self.last_status()
        )
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.WHITE
        )

    def test_overlay_pad_colours_use_root_bright_and_dim_blue(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_overlay()
        self.assertEqual(
            self.surface.pad_colours[12], PadColour.KEY_ROOT
        )
        for hardware in (0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 13, 14, 15):
            self.assertEqual(
                self.surface.pad_colours[hardware], PadColour.KEY_DIM_BLUE
            )
        # Pad 16 (top-right hardware pad 3) stays off.
        self.assertEqual(
            self.surface.pad_colours[3], PadColour.OFF
        )


# ---------------------------------------------------------------------------
# K1-K4/F1-F4 context device controls
# ---------------------------------------------------------------------------


class DeviceControlTests(KeysTestCase):
    def send_control(self, position, value14):
        if 1 <= position <= 4:
            self.controller.handle(
                KnobValue(index=position - 1, value=value14)
            )
        else:
            self.controller.handle(
                FaderValue(index=position - 5, value=value14)
            )

    def test_k1_k4_f1_f4_control_context_device_with_takeover(self):
        song, track, device, params = make_song(device_parameters=8)
        self.make_controller(song=song)
        self.enter_sequencer()
        self.surface.statuses.clear()

        # First K1 CC at mid seeds takeover without jumping/writing.
        self.send_control(1, 8191)
        self.assertAlmostEqual(params[0].value, 0.5)
        self.assertEqual(self.surface.statuses, [])
        # Moving further converges and writes the normalized value.
        self.send_control(1, 16383)
        self.assertAlmostEqual(params[0].value, 1.0)
        self.assertEqual(self.last_status(), "F1: P0 — 127")
        self.assertEqual(
            self.surface.last_display()[:4], ("2", "7", False, True)
        )

        # Map K1-K4 = positions 1-4, F1-F4 = positions 5-8.
        for position in range(2, 9):
            self.send_control(position, 8191)
            self.send_control(position, 16383)
            self.assertAlmostEqual(
                params[position - 1].value, 1.0, msg="position %d" % position
            )
            self.assertEqual(
                self.last_status(), "F1: P%d — 127" % (position - 1)
            )
        self.assertEqual(self.controller.active_layer, "SEQUENCER")

    def test_device_control_write_failure_latches_91(self):
        class FailWriteBackend(LomLiveBackend):
            def set_device_parameter(self, device, index, value):
                return False

        song, track, device, params = make_song(device_parameters=8)
        backend = FailWriteBackend(song)
        self.make_controller(song=song, backend=backend)
        self.enter_sequencer()
        self.send_control(1, 8191)  # seed takeover, no write
        self.send_control(1, 16383)
        self.assertAlmostEqual(params[0].value, 0.5)
        self.assertEqual(
            self.last_status(), "F1HidMain: failed to set device parameter"
        )
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_PARAMETER)

    def test_k_f_work_in_steps_shell_and_are_consumed_by_modifiers(self):
        song, track, device, params = make_song(device_parameters=8)
        self.make_controller(song=song)
        self.enter_sequencer()
        self.tap("BROWSE")
        self.send_control(1, 8191)
        self.send_control(1, 16383)
        self.assertAlmostEqual(params[0].value, 1.0)

        # TYPE + K1 is a reserved combo: consumes TYPE, no parameter write.
        self.tap("BROWSE")
        before = params[1].value
        self.press("TYPE")
        self.send_control(2, 8191)
        self.release("TYPE")
        self.assertAlmostEqual(params[1].value, before)
        self.assertNotIn("picker", self.last_status() or "")


# ---------------------------------------------------------------------------
# Layer declaration validation
# ---------------------------------------------------------------------------


class LayerDeclarationTests(KeysTestCase):
    def test_sequencer_table_validates_with_real_action_ids(self):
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
            declaration.binding("SYNC"), ACTION_TRANSPORT_TOGGLE
        )
        self.assertEqual(
            declaration.binding("QUANT"), ACTION_RECORD_QUANTIZATION_CYCLE
        )
        self.assertEqual(declaration.binding("CAPTURE"), ACTION_RECORD_TOGGLE)
        self.assertEqual(declaration.binding("REVERSE"), ACTION_UNDO)
        self.assertEqual(declaration.binding("SHIFT"), ACTION_LAYER_MENU)
        self.assertEqual(declaration.binding("TYPE"), "sequencer.type")
        self.assertEqual(declaration.binding("SIZE"), "sequencer.size")
        self.assertEqual(declaration.binding("BROWSE"), "sequencer.browse")
        for name in ("S1", "S2", "S3", "S4"):
            self.assertEqual(
                declaration.binding(name), "sequencer.%s" % name.lower()
            )
        self.assertEqual(
            declaration.binding("ENCODER_TURN"), "sequencer.encoder.turn"
        )
        self.assertEqual(
            declaration.binding("ENCODER_PUSH"), "sequencer.encoder.push"
        )
        # K1-K4/F1-F4 reuse the Device layer canonical action IDs.
        for index in range(4):
            self.assertEqual(
                declaration.binding("K%d" % (index + 1)),
                "device.parameter.%d" % (index + 1),
            )
            self.assertEqual(
                declaration.binding("F%d" % (index + 1)),
                "device.parameter.%d" % (index + 5),
            )
            self.assertEqual(
                declaration.binding("K%d" % (index + 1)),
                device_layer.DECLARATION.binding("K%d" % (index + 1)),
            )
            self.assertEqual(
                declaration.binding("F%d" % (index + 1)),
                device_layer.DECLARATION.binding("F%d" % (index + 1)),
            )
        pad_actions = [
            declaration.binding("PAD%d" % index) for index in range(16)
        ]
        self.assertEqual(len(set(pad_actions)), 16)


class NoteActivityTests(KeysTestCase):
    def test_chord_root_hold_lights_chord_tones_until_release(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        root_pad = keys_pad_index(0)
        third_pad = keys_pad_index(2)
        fifth_pad = keys_pad_index(4)
        other_pad = keys_pad_index(1)
        self.assertNotEqual(self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH)
        self.assertNotEqual(self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH)
        self.pad_press(root_pad)
        # C chord = C3 (60) + E3 (64) + G3 (67): active root stays white
        # and the other chord-tone pads light green while root is held.
        self.assertEqual(self.surface.pad_colours[root_pad], PadColour.WHITE)
        self.assertEqual(self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH)
        self.assertEqual(self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH)
        self.assertNotEqual(self.surface.pad_colours[other_pad], PadColour.NOTE_FLASH)
        # Chord-tone pads stay lit for the whole root hold.
        self.clock.advance(0.5)
        self.controller.tick()
        self.assertEqual(self.surface.pad_colours[root_pad], PadColour.WHITE)
        self.assertEqual(self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH)
        self.assertEqual(self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH)
        self.pad_release(root_pad)
        self.assertEqual(self.surface.pad_colours[root_pad], PadColour.WHITE)
        self.assertNotEqual(self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH)
        self.assertNotEqual(self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH)
        # Quick release still clears immediately; no tail.
        self.pad_press(root_pad)
        self.assertEqual(self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH)
        self.pad_release(root_pad)
        self.assertNotEqual(self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH)
        self.assertNotEqual(self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH)

    def test_encoder_audition_flashes_chord_tones_briefly(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        self.pad_tap(keys_pad_index(2))
        self.clock.advance(0.2)
        self.controller.tick()
        root_pad = keys_pad_index(2)
        fifth_pad = keys_pad_index(4)
        seventh_pad = keys_pad_index(6)
        self.assertEqual(self.surface.pad_colours[root_pad], PadColour.WHITE)
        self.assertNotEqual(self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH)
        self.assertNotEqual(self.surface.pad_colours[seventh_pad], PadColour.NOTE_FLASH)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.surface.pad_colours[root_pad], PadColour.WHITE)
        self.assertEqual(self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH)
        self.assertEqual(self.surface.pad_colours[seventh_pad], PadColour.NOTE_FLASH)
        self.clock.advance(0.2)
        self.controller.tick()
        self.assertEqual(self.surface.pad_colours[root_pad], PadColour.WHITE)
        self.assertNotEqual(self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH)
        self.assertNotEqual(self.surface.pad_colours[seventh_pad], PadColour.NOTE_FLASH)

    def test_clip_playback_schedules_short_note_pulses_without_active_white(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track,
            notes=[
                {"pitch": 60, "start_time": 0.0, "duration": 0.5, "velocity": 100},
                {"pitch": 64, "start_time": 1.0, "duration": 0.5, "velocity": 100},
                {"pitch": 67, "start_time": 2.0, "duration": 0.5, "velocity": 100},
            ],
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        slot = track.clip_slots[0]
        e_pad = keys_pad_index(2)
        g_pad = keys_pad_index(4)
        c_pad = keys_pad_index(0)
        song.start_playing()
        slot.is_playing = True
        clip.playing_position = 0.9
        self.controller.tick()
        pulses = self.surface.flash_pulses
        by_pad = {pulse[0]: pulse for pulse in pulses}
        # E onset is 0.1 beat away at 120 BPM = 50 ms; G is 1.1 beats = 550 ms.
        self.assertIn(e_pad, by_pad)
        self.assertIn(g_pad, by_pad)
        self.assertAlmostEqual(by_pad[e_pad][1], 50, delta=2)
        self.assertAlmostEqual(by_pad[g_pad][1], 550, delta=2)
        self.assertEqual(by_pad[e_pad][2], 50)
        self.assertEqual(pad_rgb(by_pad[e_pad]), PadColour.CLIP_NOTE_FLASH.rgb)
        # C at beat 0 is already past the late-grace window here. The
        # active selection pad is white in the base frame; the helper's
        # white guard keeps it white even when a pulse targets it.
        self.assertNotIn(c_pad, by_pad)
        # Pulses are helper-rendered, not painted into the cached base frame.
        self.assertNotEqual(self.surface.pad_colours[e_pad], PadColour.NOTE_FLASH)
        # Stopping playback clears scheduled and active pulses immediately.
        song.stop_playing()
        slot.is_playing = False
        self.controller.tick()
        self.assertEqual(self.surface.flash_pulses, [])
        self.assertGreaterEqual(self.surface.flash_pulse_clears, 1)

    def test_fast_hihat_notes_schedule_multiple_synced_pulses(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track,
            notes=[
                {"pitch": 67, "start_time": 0.0, "duration": 0.01, "velocity": 100},
                {"pitch": 67, "start_time": 0.25, "duration": 0.01, "velocity": 100},
                {"pitch": 67, "start_time": 0.5, "duration": 0.01, "velocity": 100},
            ],
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        slot = track.clip_slots[0]
        g_pad = keys_pad_index(4)
        song.start_playing()
        slot.is_playing = True
        clip.playing_position = 0.0
        self.controller.tick()
        delays = sorted(
            pulse[1]
            for pulse in self.surface.flash_pulses
            if pulse[0] == g_pad
        )
        # 16th notes at 120 BPM = 125 ms apart; each gets a 50 ms pulse.
        self.assertEqual(len(delays), 3)
        self.assertAlmostEqual(delays[0], 0, delta=2)
        self.assertAlmostEqual(delays[1], 125, delta=2)
        self.assertAlmostEqual(delays[2], 250, delta=2)
        for pulse in self.surface.flash_pulses:
            if pulse[0] == g_pad:
                self.assertEqual(pulse[2], 50)
                self.assertEqual(pad_rgb(pulse), PadColour.CLIP_NOTE_FLASH.rgb)

    def test_strummed_audition_flashes_each_note_when_it_fires(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.controller.settings.set("STRM", 12)
        self.enter_sequencer()
        self.enter_chords()
        root_pad = keys_pad_index(0)
        third_pad = keys_pad_index(2)
        fifth_pad = keys_pad_index(4)
        self.assertEqual(
            self.surface.pad_colours[root_pad], PadColour.WHITE
        )
        self.assertNotEqual(
            self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH
        )
        self.assertNotEqual(
            self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH
        )
        self.tap("ENCODER_PUSH")
        # Only the first note has fired; delayed chord tones are not green.
        self.assertNotEqual(
            self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH
        )
        self.assertNotEqual(
            self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH
        )
        self.clock.advance(0.012)
        self.controller.tick_keys_notes()
        self.assertEqual(
            self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH
        )
        self.assertNotEqual(
            self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH
        )
        self.clock.advance(0.012)
        self.controller.tick_keys_notes()
        self.assertEqual(
            self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH
        )
        self.assertEqual(
            self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH
        )
        self.clock.advance(0.06)
        self.controller.tick_keys_notes()
        self.assertNotEqual(
            self.surface.pad_colours[third_pad], PadColour.NOTE_FLASH
        )
        self.assertNotEqual(
            self.surface.pad_colours[fifth_pad], PadColour.NOTE_FLASH
        )

    def test_clip_playback_in_chords_mode_pulses_chord_tone_pads(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        clip = add_clip(
            track,
            notes=[
                {"pitch": 60, "start_time": 0.0, "duration": 1.0, "velocity": 100},
                {"pitch": 64, "start_time": 0.0, "duration": 1.0, "velocity": 100},
                {"pitch": 67, "start_time": 0.0, "duration": 1.0, "velocity": 100},
            ],
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.enter_chords()
        c_pad = keys_pad_index(0)
        e_pad = keys_pad_index(2)
        g_pad = keys_pad_index(4)
        song.start_playing()
        track.clip_slots[0].is_playing = True
        clip.playing_position = 0.0
        self.controller.tick()
        self.assertEqual(self.surface.pad_colours[c_pad], PadColour.WHITE)
        flashed = {pulse[0] for pulse in self.surface.flash_pulses}
        self.assertIn(e_pad, flashed)
        self.assertIn(g_pad, flashed)
        # The active root still gets a scheduled pulse; its white base
        # colour is guarded by the helper while selection remains active.
        self.assertIn(c_pad, flashed)
        self.assertEqual(
            self.surface.pad_colours[c_pad], PadColour.WHITE
        )
        for pulse in self.surface.flash_pulses:
            self.assertEqual(pad_rgb(pulse), PadColour.CLIP_NOTE_FLASH.rgb)
        song.stop_playing()
        track.clip_slots[0].is_playing = False
        self.controller.tick()
        self.assertEqual(self.surface.flash_pulses, [])


def pad_rgb(pulse):
    return tuple(pulse[3:6])


class StatusConventionTests(KeysTestCase):
    def test_info_and_error_status_prefixes(self):
        song, track, device, params = make_song(
            scale_catalog=CATALOG_BASIC
        )
        self.make_controller(song=song)
        self.enter_sequencer()
        self.pad_tap(12)
        self.assertTrue(self.last_status().startswith("F1: "))
        self.enter_overlay()
        self.assertTrue(self.last_status().startswith("F1: "))
        self.pad_tap(14)
        self.assertTrue(self.last_status().startswith("F1: "))
        self.tap("BROWSE")
        self.assertTrue(self.last_status().startswith("F1HidMain: "))
        self.assertEqual(self.last_status(), OVERLAY_ACTIVE_MESSAGE)
        self.assertIsNone(self.controller._display.error_code)

    def test_status_helpers_use_expected_message_constants(self):
        self.assertTrue(MISSING_BRIDGE_MESSAGE.startswith("F1HidMain:"))
        self.assertTrue(ROOT_WRITE_FAILED_MESSAGE.startswith("F1HidMain:"))
        self.assertTrue(SCALE_WRITE_FAILED_MESSAGE.startswith("F1HidMain:"))
        self.assertTrue(OVERLAY_ACTIVE_MESSAGE.startswith("F1HidMain:"))
        self.assertTrue(TYPE_UNAVAILABLE_MESSAGE.startswith("F1HidMain:"))
        self.assertTrue(MODIFIER_UNAVAILABLE_MESSAGE.startswith("F1HidMain:"))
        self.assertTrue(OCTAVE_UNAVAILABLE_MESSAGE.startswith("F1HidMain:"))
        self.assertIn("failed", ROOT_WRITE_FAILED_MESSAGE)
        self.assertIn("failed", SCALE_WRITE_FAILED_MESSAGE)


if __name__ == "__main__":
    unittest.main()
