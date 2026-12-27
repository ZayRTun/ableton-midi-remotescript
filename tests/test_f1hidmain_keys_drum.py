"""Sequencer Keys view (Drum) tests for F1HidMain (ticket 28).

Covers Drum Keys mode detection (including a Drum Rack nested inside an
Instrument Rack), the Keys/Steps shell, the cyclic 16-note pages anchored
at C1/MIDI 36, local pad numbering and bottom-left-up mapping, within-page
encoder wrap, empty selectable pads and safe empty statuses, layered voice
selection, audible pad/encoder-push audition via F1Bridge (missing bridge
code 90), S3/S4 octave jumps, S3/S4+encoder page jumps (including repeated
encoder steps while held and relative-to-shifted-window jumps), reserved
S1/S2/SIZE and unavailable TYPE, Drum colours, display page/local numbers
including the >99 dot convention, and K1-K4/F1-F4 active pad device
contexts.
"""

import unittest

from F1HidMain.backend import LomLiveBackend, TrackMode
from F1HidMain.controller import ERROR_CODE_BRIDGE, HidController
from F1HidMain.device_controls import NO_CONTEXT_DEVICE_MESSAGE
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
from F1HidMain.palette import (
    DRUM_DIM_GREEN_RGB,
    KEY_DIM_BLUE_RGB,
    KEY_ROOT_RGB,
    SESSION_LAYER_RGB,
    WHITE_RGB,
)
from F1HidMain.sequencer_keys import keys_pad_index
from F1HidMain.sequencer_state import (
    DEFAULT_DRUM_NOTE,
    EMPTY_DRUM_PAD_MESSAGE,
    MISSING_BRIDGE_MESSAGE,
    TYPE_HOLD_SECONDS,
    TYPE_UNAVAILABLE_MESSAGE,
)
from F1HidMain.settings import SettingsStore
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import (
    FakeChain,
    FakeClip,
    FakeDevice,
    FakeDeviceParameter,
    FakeDrumPad,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge

OFF_RGB = (0, 0, 0)


def make_drum_song(
    populated=(36, 38, 40),
    empty_notes=(),
    clip_notes=None,
    clip_length=4.0,
    devices=None,
):
    rack = make_drum_rack(populated, empty_notes=empty_notes)
    track = FakeTrack(
        name="Drums",
        devices=list(devices) if devices is not None else [rack],
        clip_slots_count=1,
    )
    song = FakeSong(tracks=[track])
    song.select_track(track)
    if clip_notes is not None:
        clip = FakeClip(length=clip_length, song=song)
        clip.add_new_notes({"notes": list(clip_notes)})
        track.clip_slots[0]._clip = clip
    return song, track, rack


def hardware(local_index):
    return keys_pad_index(local_index)


def make_pad_device(name, parameter_count=8):
    parameters = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(parameter_count)
    ]
    return FakeDevice(name=name, parameters=parameters), parameters


class DrumKeysTestCase(unittest.TestCase):
    def make_controller(self, song=None, with_bridge=True, clock=None,
                        backend=None, enter=True):
        if song is None:
            song, track, rack = make_drum_song()
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock()
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        settings = SettingsStore(path=None)
        settings.set("VEL", 0)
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
        if enter:
            self.enter_sequencer()
        return self.controller

    @property
    def keys(self):
        return self.controller._handlers["SEQUENCER"]._keys

    @property
    def model(self):
        return self.keys.model

    @property
    def selection(self):
        return self.model.active_selection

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

    def refresh(self):
        self.controller.handle(Refresh())

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def last_display(self):
        return self.surface.last_display()

    def display_pair(self):
        display = self.last_display()
        return None if display is None else display[:2]

    def audition_notes(self):
        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        return [
            event[1]
            for event in self.bridge.events
            if event[0] == "short"
        ]


# ---------------------------------------------------------------------------
# Drum mode detection, Keys shell, default selection and pad mapping
# ---------------------------------------------------------------------------


class DrumModeAndShellTests(DrumKeysTestCase):
    def test_drum_track_enters_keys_shell_with_default_c1_selection(self):
        song, track, rack = make_drum_song(
            populated=(36, 38), empty_notes=(37, 39)
        )
        self.make_controller(song=song, enter=False)
        self.enter_sequencer()

        self.assertEqual(self.model.track_mode, TrackMode.DRUM)
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertIn("Keys view", self.last_status() or "")
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.assertTrue(self.surface.is_off("TYPE"))
        self.assertTrue(self.surface.is_off("SIZE"))

        # Default page 36-51 and default selection C1/note 36.
        self.assertEqual(self.model.drum_window_start, DEFAULT_DRUM_NOTE)
        self.assertEqual(self.selection.drum_note, 36)
        self.assertEqual(self.selection.notes, (36,))
        self.assertEqual(self.selection.pad_index, 0)
        self.assertEqual(self.selection.display_code, 1)

        # Local pad 1 = bottom-left hardware pad 12 = note 36 active white.
        self.assertEqual(
            self.surface.pad_colours[hardware(0)], PadColour.WHITE
        )
        # Local pad 2 = hardware 13 = note 37 (empty) stays off.
        self.assertEqual(
            self.surface.pad_colours[hardware(1)], PadColour.OFF
        )
        # Local pad 3 = hardware 14 = note 38 (populated, absent) dim blue.
        self.assertEqual(
            self.surface.pad_colours[hardware(2)],
            PadColour.KEY_DIM_BLUE,
        )
        # Top-right local pad 16 (hardware 3) = note 51 (absent) off.
        self.assertEqual(self.surface.pad_colours[hardware(15)], PadColour.OFF)
        # Top-left hardware 0 = local pad 13 = note 48 (absent) off.
        self.assertEqual(self.surface.pad_colours[0], PadColour.OFF)

    def test_default_selection_is_c1_even_when_pad_1_is_empty(self):
        song, track, rack = make_drum_song(
            populated=(37, 40), empty_notes=(36,)
        )
        self.make_controller(song=song)
        self.assertEqual(self.selection.drum_note, 36)
        self.assertEqual(self.selection.notes, ())
        self.assertEqual(self.selection.pad_index, 0)
        self.assertEqual(self.selection.display_code, 1)
        # Empty active pad stays off; populated other pads hint dim blue.
        for index in range(16):
            expected = (
                PadColour.KEY_DIM_BLUE
                if index in (1, 4)
                else PadColour.OFF
            )
            self.assertEqual(
                self.surface.pad_colours[hardware(index)], expected, index
            )

        # Pressing the empty pad reports empty without changing selection.
        self.surface.statuses.clear()
        self.pad_tap(hardware(0))
        self.assertEqual(self.last_status(), EMPTY_DRUM_PAD_MESSAGE)
        self.assertEqual(self.selection.drum_note, 36)
        self.assertEqual(self.selection.notes, ())
        self.assertEqual(self.bridge.events, [])
        self.assertIsNone(self.controller._display.error_code)

        # Auditioning the empty selection is safe and reports empty.
        self.surface.statuses.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.last_status(), EMPTY_DRUM_PAD_MESSAGE)
        self.assertEqual(
            [
                event
                for event in self.bridge.events
                if event[0] == "short"
            ],
            [],
        )
        self.assertIsNone(self.controller._display.error_code)

    def test_drum_rack_nested_in_rack_chain_is_detected(self):
        inner = make_drum_rack((36, 38))
        outer = FakeDevice(name="Instrument Rack")
        outer.chains = [FakeChain(devices=[inner])]
        track = FakeTrack(name="Nested Drums", devices=[outer])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        self.make_controller(song=song)

        self.assertEqual(self.model.track_mode, TrackMode.DRUM)
        self.assertEqual(self.selection.drum_note, 36)
        self.assertEqual(self.selection.notes, (36,))
        self.assertEqual(
            self.surface.pad_colours[hardware(0)], PadColour.WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(2)],
            PadColour.KEY_DIM_BLUE,
        )
        self.assertEqual(self.audition_notes(), [36])

    def test_local_pad_numbers_1_to_16_and_bottom_left_mapping(self):
        song, track, rack = make_drum_song(
            populated=tuple(range(36, 52))
        )
        self.make_controller(song=song)

        for local_index in range(16):
            self.bridge.events.clear()
            self.pad_tap(hardware(local_index))
            self.assertEqual(
                self.display_pair(),
                (str((local_index + 1) // 10), str((local_index + 1) % 10)),
                local_index,
            )
            self.assertEqual(self.selection.pad_index, local_index)
            self.assertEqual(self.selection.drum_note, 36 + local_index)
            self.assertEqual(
                self.surface.pad_colours[hardware(local_index)],
                PadColour.WHITE,
            )
            self.assertIn(("on", 36 + local_index, 100, 0),
                          self.bridge.events)
            self.assertIn(("off", 36 + local_index, 0),
                          self.bridge.events)

    def test_browse_toggles_keys_and_steps_in_drum_mode(self):
        song, track, rack = make_drum_song(populated=(36,))
        self.make_controller(song=song)

        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("S", "t"))
        self.assertEqual(self.last_status(), "F1: Steps view")
        self.assertTrue(self.surface.is_bright("BROWSE"))
        for index in range(16):
            self.assertEqual(
                self.surface.pad_colours[index], PadColour.OFF
            )

        self.tap("BROWSE")
        self.assertEqual(self.display_pair(), ("K", "E"))
        self.assertEqual(self.last_status(), "F1: Keys view")
        self.assertTrue(self.surface.is_off("BROWSE"))
        self.assertEqual(self.selection.drum_note, 36)
        self.assertEqual(
            self.surface.pad_colours[hardware(0)], PadColour.WHITE
        )


# ---------------------------------------------------------------------------
# Cyclic pages, within-page encoder navigation, empty pads, selection
# ---------------------------------------------------------------------------


class DrumNavigationTests(DrumKeysTestCase):
    def test_cyclic_pages_anchor_36_and_page_116_wraps_modulo_128(self):
        song, track, rack = make_drum_song(
            populated=(36, 0, 3, 116, 52, 68, 84, 100, 4, 20)
        )
        self.make_controller(song=song)

        self.press("S4")
        expected_starts = (52, 68, 84, 100, 116, 4, 20, 36)
        for start in expected_starts:
            self.encoder(1)
            self.assertEqual(self.model.drum_window_start, start)
            self.assertEqual(self.selection.drum_note, start)
            self.assertEqual(self.selection.pad_index, 0)
            if start == 100:
                self.assertEqual(
                    self.last_display(), ("0", "0", False, True, 127)
                )
            elif start == 116:
                self.assertEqual(
                    self.last_display(), ("1", "6", False, True, 127)
                )
            else:
                self.assertEqual(
                    self.display_pair(),
                    (str(start // 10), str(start % 10)),
                )
        self.release("S4")

        # Page 116-127 + 0-3 maps local pads 13-16 to notes 0-3.
        self.press("S4")
        for _ in range(5):
            self.encoder(1)
        self.assertEqual(self.model.drum_window_start, 116)
        self.release("S4")
        self.encoder(12)
        self.assertEqual(self.selection.drum_note, 0)
        self.assertEqual(self.selection.pad_index, 12)
        self.assertEqual(self.selection.notes, (0,))
        self.assertEqual(self.display_pair(), ("1", "3"))
        self.assertEqual(
            self.surface.pad_colours[hardware(12)], PadColour.WHITE
        )
        self.encoder(3)
        self.assertEqual(self.selection.drum_note, 3)
        self.assertEqual(self.selection.pad_index, 15)
        self.assertEqual(self.selection.notes, (3,))
        self.assertEqual(self.display_pair(), ("1", "6"))

    def test_plain_encoder_cycles_16_notes_with_wrap_inside_page(self):
        song, track, rack = make_drum_song(populated=(36, 38, 51))
        self.make_controller(song=song)

        self.encoder(1)
        self.assertEqual(self.selection.drum_note, 37)
        self.assertEqual(self.selection.notes, ())
        self.assertEqual(self.selection.pad_index, 1)
        self.assertEqual(self.selection.display_code, 2)
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertEqual(
            self.surface.pad_colours[hardware(1)], PadColour.OFF
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(0)],
            PadColour.KEY_DIM_BLUE,
        )

        self.encoder(1)
        self.assertEqual(self.selection.drum_note, 38)
        self.assertEqual(self.selection.notes, (38,))
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(
            self.surface.pad_colours[hardware(2)], PadColour.WHITE
        )

        self.encoder(13)
        self.assertEqual(self.selection.drum_note, 51)
        self.assertEqual(self.selection.notes, (51,))
        self.assertEqual(self.selection.pad_index, 15)
        self.assertEqual(self.display_pair(), ("1", "6"))
        self.assertEqual(self.model.drum_window_start, 36)

        # Pad 16 -> pad 1 and pad 1 -> pad 16 wrap inside the same page.
        self.encoder(1)
        self.assertEqual(self.selection.drum_note, 36)
        self.assertEqual(self.selection.pad_index, 0)
        self.assertEqual(self.display_pair(), ("0", "1"))
        self.encoder(-1)
        self.assertEqual(self.selection.drum_note, 51)
        self.assertEqual(self.selection.pad_index, 15)
        self.assertEqual(self.display_pair(), ("1", "6"))
        self.assertEqual(self.model.drum_window_start, 36)
        self.assertEqual(self.bridge.events, [])

    def test_empty_pads_selectable_and_empty_pad_press_is_safe(self):
        song, track, rack = make_drum_song(
            populated=(36, 40), empty_notes=(38,)
        )
        self.make_controller(song=song)

        # Encoder selects the empty note 38; pad colour stays off.
        self.encoder(2)
        self.assertEqual(self.selection.drum_note, 38)
        self.assertEqual(self.selection.notes, ())
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(
            self.surface.pad_colours[hardware(2)], PadColour.OFF
        )
        self.assertFalse(
            any(
                message.startswith("F1HidMain:")
                for message in self.surface.statuses
            )
        )

        # Pressing another empty pad (note 39) reports empty, keeps selection.
        self.surface.statuses.clear()
        self.pad_tap(hardware(3))
        self.assertEqual(self.last_status(), EMPTY_DRUM_PAD_MESSAGE)
        self.assertEqual(self.selection.drum_note, 38)
        self.assertEqual(self.selection.notes, ())
        self.assertEqual(self.bridge.events, [])
        self.assertIsNone(self.controller._display.error_code)

        # Encoder push on the selected empty pad also reports empty safely.
        self.surface.statuses.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.last_status(), EMPTY_DRUM_PAD_MESSAGE)
        self.assertEqual(self.bridge.events, [])

    def test_populated_pad_press_selects_auditions_and_tracks_held_notes(self):
        song, track, rack = make_drum_song(populated=(36, 38, 40))
        self.make_controller(song=song)
        self.surface.statuses.clear()
        self.bridge.events.clear()

        pad = hardware(2)
        self.pad_press(pad)
        self.assertEqual(self.bridge.events, [("on", 38, 100, 0)])
        self.assertEqual(self.selection.drum_note, 38)
        self.assertEqual(self.selection.notes, (38,))
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(
            self.last_status(), "F1: Drum D1 — local pad 3"
        )
        self.assertEqual(self.surface.pad_colours[pad], PadColour.WHITE)
        self.assertEqual(
            self.surface.pad_colours[hardware(0)],
            PadColour.KEY_DIM_BLUE,
        )

        self.pad_release(pad)
        self.assertEqual(
            self.bridge.events, [("on", 38, 100, 0), ("off", 38, 0)]
        )

        # Held pad note releases when the selection changes via encoder.
        self.bridge.events.clear()
        self.pad_press(pad)
        self.assertEqual(self.bridge.events, [("on", 38, 100, 0)])
        self.encoder(1)
        self.assertIn(("off", 38, 0), self.bridge.events)
        self.assertEqual(self.selection.drum_note, 39)
        self.pad_release(pad)
        self.assertEqual(
            sum(1 for event in self.bridge.events if event[0] == "off"), 1
        )

        # Held pad note releases when the layer changes.
        self.press("SHIFT")
        self.controller.handle(PadPress(index=0))
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "SESSION")
        self.bridge.events.clear()
        self.enter_sequencer()
        self.pad_press(hardware(0))
        self.assertEqual(self.bridge.events, [("on", 36, 100, 0)])
        self.press("SHIFT")
        self.controller.handle(PadPress(index=1))
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "MIXER")
        self.assertIn(("off", 36, 0), self.bridge.events)

    def test_layered_drum_hits_keep_active_single_voice_selection(self):
        song, track, rack = make_drum_song(
            populated=(36, 38),
            clip_notes=[
                {
                    "pitch": 36,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                },
                {
                    "pitch": 38,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 90,
                },
            ],
        )
        self.make_controller(song=song)

        # Both layered voices are present hints; active note 36 is white.
        self.assertEqual(
            self.surface.pad_colours[hardware(0)], PadColour.WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(2)],
            PadColour.DRUM_DIM_GREEN,
        )
        self.assertEqual(self.selection.notes, (36,))
        self.assertEqual(self.selection.drum_note, 36)

        self.pad_tap(hardware(2))
        self.assertEqual(self.selection.notes, (38,))
        self.assertEqual(self.selection.drum_note, 38)
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(
            self.surface.pad_colours[hardware(2)], PadColour.WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(0)],
            PadColour.DRUM_DIM_GREEN,
        )

        # Repeated selection/cycle stays consistent.
        self.pad_tap(hardware(2))
        self.assertEqual(self.selection.notes, (38,))
        self.assertEqual(self.selection.drum_note, 38)
        self.encoder(-2)
        self.assertEqual(self.selection.notes, (36,))
        self.assertEqual(self.selection.drum_note, 36)
        self.encoder(2)
        self.assertEqual(self.selection.notes, (38,))
        self.assertEqual(self.selection.drum_note, 38)


# ---------------------------------------------------------------------------
# Octave jumps and page jumps
# ---------------------------------------------------------------------------


class DrumOctaveAndPageJumpTests(DrumKeysTestCase):
    def test_s3_s4_octave_jumps_wrap_preserve_pad_and_report_status(self):
        song, track, rack = make_drum_song(populated=(36, 24, 48))
        self.make_controller(song=song)

        # Down an octave: 36 -> 24 (C0), display shows window start.
        self.tap("S3")
        self.assertEqual(self.model.drum_window_start, 24)
        self.assertEqual(self.selection.drum_note, 24)
        self.assertEqual(self.selection.pad_index, 0)
        self.assertEqual(self.display_pair(), ("2", "4"))
        self.assertEqual(
            self.last_status(), "F1: Octave down — Drum C0"
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(0)], PadColour.WHITE
        )

        # Back up two octaves: 24 -> 36 -> 48 (C2).
        self.tap("S4")
        self.assertEqual(self.model.drum_window_start, 36)
        self.assertEqual(self.selection.drum_note, 36)
        self.assertEqual(self.display_pair(), ("3", "6"))
        self.assertEqual(
            self.last_status(), "F1: Octave up — Drum C1"
        )
        self.tap("S4")
        self.assertEqual(self.model.drum_window_start, 48)
        self.assertEqual(self.selection.drum_note, 48)
        self.assertEqual(self.display_pair(), ("4", "8"))
        self.assertEqual(
            self.last_status(), "F1: Octave up — Drum C2"
        )

        # Wrap modulo 128 downward from the default window: 36 -> 24 ->
        # 12 -> 0 -> 116 (displayed with the >99 dot).
        song2, track2, rack2 = make_drum_song(populated=(36, 24, 12, 0))
        self.make_controller(song=song2)
        for expected in (24, 12, 0):
            self.tap("S3")
            self.assertEqual(self.model.drum_window_start, expected)
            self.assertEqual(self.selection.drum_note, expected)
        self.tap("S3")
        self.assertEqual(self.model.drum_window_start, 116)
        self.assertEqual(self.selection.drum_note, 116)
        self.assertEqual(
            self.last_display(), ("1", "6", False, True, 127)
        )
        self.assertEqual(
            self.last_status(), "F1: Octave down — Drum G#7"
        )
        self.tap("S4")
        self.assertEqual(self.model.drum_window_start, 0)
        self.assertEqual(self.selection.drum_note, 0)
        self.assertEqual(self.display_pair(), ("0", "0"))

        # Preserve the local pad position while jumping.
        song3, track3, rack3 = make_drum_song(populated=(36, 38, 50))
        self.make_controller(song=song3)
        self.encoder(2)
        self.assertEqual(self.selection.drum_note, 38)
        self.assertEqual(self.selection.pad_index, 2)
        self.tap("S4")
        self.assertEqual(self.model.drum_window_start, 48)
        self.assertEqual(self.selection.drum_note, 50)
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(self.selection.notes, (50,))
        self.assertEqual(self.display_pair(), ("4", "8"))
        self.assertEqual(
            self.last_status(), "F1: Octave up — Drum D2"
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(2)], PadColour.WHITE
        )

    def test_octave_page_display_override_survives_tick_and_refresh(self):
        song, track, rack = make_drum_song(populated=(36, 38, 50, 51, 63))
        clock = FakeClock()
        self.make_controller(song=song, clock=clock)

        # Local pad 16 note 51, then jump up: window 48, pad 16 = 63.
        self.encoder(-1)
        self.assertEqual(self.selection.drum_note, 51)
        self.assertEqual(self.selection.pad_index, 15)
        self.tap("S4")
        self.assertEqual(self.model.drum_window_start, 48)
        self.assertEqual(self.selection.drum_note, 63)
        self.assertEqual(self.selection.pad_index, 15)
        self.assertEqual(self.display_pair(), ("4", "8"))

        clock.advance(10.0)
        self.controller.tick()
        self.assertEqual(self.display_pair(), ("4", "8"))
        self.refresh()
        self.assertEqual(self.model.drum_window_start, 48)
        self.assertEqual(self.selection.drum_note, 63)
        self.assertEqual(self.selection.pad_index, 15)
        self.assertEqual(self.display_pair(), ("4", "8"))
        self.assertEqual(
            self.surface.pad_colours[hardware(15)], PadColour.WHITE
        )

        # Next within-page encoder turn returns to local pad numbers and
        # wraps inside the shifted 48-63 window.
        self.encoder(1)
        self.assertEqual(self.selection.drum_note, 48)
        self.assertEqual(self.selection.pad_index, 0)
        self.assertEqual(self.display_pair(), ("0", "1"))

        # Next octave down from the shifted window sets a new override.
        self.tap("S3")
        self.assertEqual(self.model.drum_window_start, 36)
        self.assertEqual(self.selection.drum_note, 36)
        self.assertEqual(self.display_pair(), ("3", "6"))

    def test_s3_s4_plus_encoder_jumps_pages_and_preserves_pad(self):
        song, track, rack = make_drum_song(
            populated=(36, 38, 52, 54, 70, 116, 4)
        )
        self.make_controller(song=song)

        self.encoder(2)
        self.assertEqual(self.selection.drum_note, 38)
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(self.display_pair(), ("0", "3"))

        self.press("S4")
        self.encoder(1)
        self.assertEqual(self.model.drum_window_start, 52)
        self.assertEqual(self.selection.drum_note, 54)
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(self.display_pair(), ("5", "2"))
        self.assertEqual(
            self.surface.pad_colours[hardware(2)], PadColour.WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(0)],
            PadColour.KEY_DIM_BLUE,
        )

        # Repeated encoder steps while S4 stays held keep jumping pages.
        self.encoder(1)
        self.assertEqual(self.model.drum_window_start, 68)
        self.assertEqual(self.selection.drum_note, 70)
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(self.display_pair(), ("6", "8"))

        # Releasing S4 after the encoder combo must not add an octave jump.
        self.release("S4")
        self.assertEqual(self.model.drum_window_start, 68)
        self.assertEqual(self.selection.drum_note, 70)
        self.assertEqual(self.display_pair(), ("6", "8"))
        self.assertFalse(
            any(
                "Octave" in message
                for message in self.surface.statuses
            )
        )

        # Next within-page encoder turn returns to local pad numbers.
        self.encoder(1)
        self.assertEqual(self.selection.drum_note, 71)
        self.assertEqual(self.selection.pad_index, 3)
        self.assertEqual(self.display_pair(), ("0", "4"))

        # Next populated pad press also returns to local pad numbers.
        self.pad_tap(hardware(2))
        self.assertEqual(self.selection.drum_note, 70)
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(self.display_pair(), ("0", "3"))

    def test_page_jump_backwards_wraps_all_cyclic_pages(self):
        song, track, rack = make_drum_song(populated=(36, 4, 20))
        self.make_controller(song=song)

        self.press("S3")
        self.encoder(-2)
        self.assertEqual(self.model.drum_window_start, 4)
        self.assertEqual(self.selection.drum_note, 4)
        self.assertEqual(self.selection.pad_index, 0)
        self.assertEqual(self.display_pair(), ("0", "4"))
        self.encoder(-1)
        self.release("S3")
        self.assertEqual(self.model.drum_window_start, 116)
        self.assertEqual(self.selection.drum_note, 116)
        self.assertEqual(
            self.last_display(), ("1", "6", False, True, 127)
        )
        self.assertFalse(
            any("Octave" in message for message in self.surface.statuses)
        )

    def test_page_display_override_lasts_until_next_action(self):
        song, track, rack = make_drum_song(populated=(36, 38, 52, 54))
        clock = FakeClock()
        self.make_controller(song=song, clock=clock)
        self.encoder(2)  # pad 3 = note 38
        self.press("S4")
        self.encoder(1)
        self.release("S4")

        self.assertEqual(self.model.drum_window_start, 52)
        self.assertEqual(self.selection.drum_note, 54)
        self.assertEqual(self.display_pair(), ("5", "2"))

        clock.advance(10.0)
        self.controller.tick()
        self.assertEqual(self.display_pair(), ("5", "2"))
        self.refresh()
        self.assertEqual(self.display_pair(), ("5", "2"))

        # Next within-page encoder move returns to local pad number 4.
        self.encoder(1)
        self.assertEqual(self.selection.drum_note, 55)
        self.assertEqual(self.selection.pad_index, 3)
        self.assertEqual(self.display_pair(), ("0", "4"))

    def test_page_jumps_are_relative_to_shifted_window_after_octave(self):
        song, track, rack = make_drum_song(populated=(36, 38, 50, 66))
        self.make_controller(song=song)
        self.encoder(2)  # pad 3 note 38
        self.tap("S4")
        self.assertEqual(self.model.drum_window_start, 48)
        self.assertEqual(self.selection.drum_note, 50)
        self.assertEqual(self.selection.pad_index, 2)

        self.press("S4")
        self.encoder(1)
        self.assertEqual(self.model.drum_window_start, 64)
        self.assertEqual(self.selection.drum_note, 66)
        self.assertEqual(self.selection.pad_index, 2)
        self.assertEqual(self.display_pair(), ("6", "4"))
        self.release("S4")
        self.assertEqual(
            self.last_status(), "F1: Octave up — Drum D2"
        )


# ---------------------------------------------------------------------------
# Reserved controls, TYPE unavailable, colours, bridge/audition
# ---------------------------------------------------------------------------


class DrumControlsAndColourTests(DrumKeysTestCase):
    def test_s1_s2_and_size_are_reserved_in_drum_keys(self):
        song, track, rack = make_drum_song(populated=(36, 38))
        self.make_controller(song=song)
        self.encoder(2)
        self.assertEqual(self.selection.drum_note, 38)
        selection_before = self.selection
        display_before = self.display_pair()
        self.surface.statuses.clear()

        for name in ("S1", "S2", "SIZE"):
            self.tap(name)
            self.assertEqual(self.selection, selection_before, name)
            self.assertEqual(self.display_pair(), display_before, name)
            self.assertEqual(self.surface.bottom_leds[1],
                             (LedState.OFF, LedState.OFF))
        self.assertEqual(self.surface.statuses, [])
        self.assertEqual(
            self.controller._handlers["SEQUENCER"].mode, "KEYS"
        )

    def test_type_is_unavailable_in_drum_keys_without_overlay(self):
        song, track, rack = make_drum_song(populated=(36, 38))
        self.make_controller(song=song)
        self.encoder(2)
        selection_before = self.selection
        self.surface.statuses.clear()

        self.tap("TYPE")
        self.assertEqual(self.last_status(), TYPE_UNAVAILABLE_MESSAGE)
        self.assertEqual(self.selection, selection_before)
        self.assertFalse(self.keys.overlay_active)

        # Holding TYPE never opens the Scale/Key overlay in Drum Keys.
        self.surface.statuses.clear()
        self.press("TYPE")
        self.clock.advance(TYPE_HOLD_SECONDS + 0.1)
        self.controller.tick()
        self.assertFalse(self.keys.overlay_active)
        self.assertFalse(
            any(
                "Scale/Key overlay" in message
                for message in self.surface.statuses
            )
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(2)], PadColour.WHITE
        )
        self.release("TYPE")
        self.assertFalse(self.keys.overlay_active)

    def test_drum_colours_white_active_dim_presence_and_empty_off(self):
        self.assertEqual(DRUM_DIM_GREEN_RGB, (0, 48, 0))
        for colour in (
            DRUM_DIM_GREEN_RGB,
            KEY_DIM_BLUE_RGB,
            WHITE_RGB,
        ):
            self.assertNotEqual(colour, SESSION_LAYER_RGB)
            for channel in colour:
                self.assertGreaterEqual(channel, 0)
                self.assertLessEqual(channel, 127)
        self.assertNotEqual(DRUM_DIM_GREEN_RGB, WHITE_RGB)
        self.assertNotEqual(DRUM_DIM_GREEN_RGB, KEY_DIM_BLUE_RGB)
        self.assertNotEqual(DRUM_DIM_GREEN_RGB, KEY_ROOT_RGB)
        self.assertEqual(
            PadColour.DRUM_DIM_GREEN.rgb, DRUM_DIM_GREEN_RGB
        )
        self.assertEqual(PadColour.WHITE.rgb, WHITE_RGB)
        self.assertEqual(PadColour.KEY_DIM_BLUE.rgb, KEY_DIM_BLUE_RGB)
        self.assertEqual(PadColour.OFF.rgb, OFF_RGB)

        song, track, rack = make_drum_song(
            populated=(36, 37, 38, 40, 41),
            empty_notes=(39,),
            clip_notes=[
                # Present at 0.0 and beyond the first bar (4.5 beats).
                {
                    "pitch": 38,
                    "start_time": 0.0,
                    "duration": 0.25,
                    "velocity": 100,
                },
                {
                    "pitch": 40,
                    "start_time": 4.5,
                    "duration": 0.25,
                    "velocity": 100,
                },
            ],
            clip_length=8.0,
        )
        self.make_controller(song=song)

        # Active note 36 is white; populated absent 37/41 dim blue;
        # populated present 38/40 dim green; empty 39 off; 51 off.
        self.assertEqual(
            self.surface.pad_colours[hardware(0)], PadColour.WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(1)],
            PadColour.KEY_DIM_BLUE,
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(2)],
            PadColour.DRUM_DIM_GREEN,
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(3)], PadColour.OFF
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(4)],
            PadColour.DRUM_DIM_GREEN,
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(5)],
            PadColour.KEY_DIM_BLUE,
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(15)], PadColour.OFF
        )

        # Selecting another populated pad turns it white and restores the
        # previous populated active pad to its presence hint.
        self.encoder(2)
        self.assertEqual(
            self.surface.pad_colours[hardware(2)], PadColour.WHITE
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(0)],
            PadColour.KEY_DIM_BLUE,
        )

        # Selecting an empty pad leaves its pad off; populated pads keep
        # their presence hints and no pad uses bright green/red.
        self.encoder(1)
        self.assertEqual(self.selection.drum_note, 39)
        self.assertEqual(self.selection.notes, ())
        self.assertEqual(
            self.surface.pad_colours[hardware(3)], PadColour.OFF
        )
        self.assertEqual(
            self.surface.pad_colours[hardware(2)],
            PadColour.DRUM_DIM_GREEN,
        )
        for index in range(16):
            self.assertNotIn(
                self.surface.pad_colours[index],
                (PadColour.LAYER_SESSION, PadColour.RED),
            )

    def test_drum_audition_missing_bridge_reports_code_90_safely(self):
        song, track, rack = make_drum_song(populated=(36, 38))
        self.make_controller(song=song, with_bridge=False)

        self.tap("ENCODER_PUSH")
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.logs)
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(
            self.controller.display_value, ERROR_CODE_BRIDGE
        )

        # Missing bridge still selects populated pads safely and resets
        # the latched error on the next display action.
        self.pad_tap(hardware(2))
        self.assertEqual(self.selection.drum_note, 38)
        self.assertEqual(self.selection.notes, (38,))
        self.assertEqual(self.display_pair(), ("0", "3"))
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        self.clock.advance(2.5)
        self.controller.tick()

        self.encoder(-1)
        self.assertEqual(self.display_pair(), ("0", "2"))
        self.assertIsNone(self.controller._display.error_code)

        # Empty pads report the empty status even without a bridge.
        self.encoder(2)  # note 39 empty
        self.surface.statuses.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.last_status(), EMPTY_DRUM_PAD_MESSAGE)


class DrumNoteActivityTests(DrumKeysTestCase):
    def test_clip_playback_pulses_populated_drum_pads_only(self):
        song, track, rack = make_drum_song(
            populated=(36, 38, 40),
            clip_notes=[
                {"pitch": 36, "start_time": 0.0, "duration": 0.5, "velocity": 100},
                {"pitch": 38, "start_time": 0.25, "duration": 0.5, "velocity": 100},
            ],
        )
        self.make_controller(song=song)
        clip = track.clip_slots[0].clip
        snare_pad = hardware(2)
        hat_pad = hardware(4)
        self.assertNotEqual(self.surface.pad_colours[snare_pad], PadColour.NOTE_FLASH)
        song.start_playing()
        track.clip_slots[0].is_playing = True
        clip.playing_position = 0.0
        self.controller.tick()
        # Snare onset 0.25 beat later at 120 BPM = 125 ms. The Kick keeps
        # its scheduled pulse even though it is the white active selection;
        # the helper white guard prevents the pulse from overriding it.
        self.assertEqual(self.surface.pad_colours[hardware(0)], PadColour.WHITE)
        by_pad = {pulse[0]: pulse for pulse in self.surface.flash_pulses}
        self.assertIn(hardware(0), by_pad)
        self.assertIn(snare_pad, by_pad)
        self.assertAlmostEqual(by_pad[snare_pad][1], 125, delta=2)
        self.assertEqual(by_pad[snare_pad][2], 50)
        self.assertEqual(
            tuple(by_pad[snare_pad][3:6]),
            PadColour.CLIP_NOTE_FLASH.rgb,
        )
        self.assertNotIn(hat_pad, by_pad)
        self.assertNotEqual(self.surface.pad_colours[snare_pad], PadColour.NOTE_FLASH)
        # Stopping playback clears scheduled pulses immediately; no tail.
        song.stop_playing()
        track.clip_slots[0].is_playing = False
        self.controller.tick()
        self.assertEqual(self.surface.flash_pulses, [])
        self.assertGreaterEqual(self.surface.flash_pulse_clears, 1)

    def test_clip_playback_does_not_flash_empty_drum_pads(self):
        song, track, rack = make_drum_song(
            populated=(36, 38),
            empty_notes=(37,),
            clip_notes=[
                {"pitch": 37, "start_time": 0.0, "duration": 0.5, "velocity": 100},
            ],
        )
        self.make_controller(song=song)
        clip = track.clip_slots[0].clip
        empty_pad = hardware(1)
        song.start_playing()
        track.clip_slots[0].is_playing = True
        clip.playing_position = 0.0
        self.controller.tick()
        self.assertEqual(self.surface.pad_colours[empty_pad], PadColour.OFF)
        self.assertNotIn(
            empty_pad, {pulse[0] for pulse in self.surface.flash_pulses}
        )


class DrumDeviceControlTests(DrumKeysTestCase):
    def send_control(self, position, value14):
        if 1 <= position <= 4:
            self.controller.handle(
                KnobValue(index=position - 1, value=value14)
            )
        else:
            self.controller.handle(
                FaderValue(index=position - 5, value=value14)
            )

    def test_k_f_follow_active_drum_pad_device_context(self):
        device_a, params_a = make_pad_device("PadA")
        device_b, params_b = make_pad_device("PadB")
        pad_36 = FakeDrumPad(
            note=36, chains=[FakeChain(devices=[device_a])]
        )
        pad_38 = FakeDrumPad(
            note=38, chains=[FakeChain(devices=[device_b])]
        )
        rack = FakeDevice(
            name="Drum Rack",
            drum_pads=[pad_36, pad_38],
            has_drum_pads=True,
            can_have_drum_pads=True,
        )
        track = FakeTrack(name="Drums", devices=[rack])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        self.make_controller(song=song)

        # Default selection note 36 controls device A on the active pad.
        self.send_control(1, 8191)
        self.assertAlmostEqual(params_a[0].value, 0.5)
        self.send_control(1, 16383)
        self.assertAlmostEqual(params_a[0].value, 1.0)
        self.assertEqual(self.last_status(), "F1: P0 — 127")
        self.assertEqual(
            self.last_display()[:4], ("2", "7", False, True)
        )
        self.send_control(5, 8191)
        self.send_control(5, 16383)
        self.assertAlmostEqual(params_a[4].value, 1.0)

        # Selecting the next populated pad switches to device B; takeover
        # continues from the physical knob position without jumping.
        self.pad_tap(hardware(2))
        self.assertEqual(self.selection.drum_note, 38)
        params_a_before = [parameter.value for parameter in params_a]
        self.send_control(1, 8191)
        self.assertAlmostEqual(
            params_b[0].value, 0.5 * 63 / 127.0
        )
        self.assertEqual(
            params_a[0].value, params_a_before[0]
        )
        self.send_control(1, 16383)
        self.assertAlmostEqual(params_b[0].value, 1.0)
        self.assertEqual(
            params_a[0].value, params_a_before[0]
        )

        # Selecting an empty pad makes the device context idle safely.
        self.encoder(1)  # local pad 4 -> note 39 (no rack pad)
        self.assertEqual(self.selection.drum_note, 39)
        self.assertEqual(self.selection.notes, ())
        values_before = [parameter.value for parameter in params_b]
        self.surface.statuses.clear()
        self.send_control(1, 8191)
        self.send_control(1, 16383)
        self.send_control(5, 8191)
        self.send_control(5, 16383)
        self.assertEqual(
            [parameter.value for parameter in params_b], values_before
        )
        self.assertIn(NO_CONTEXT_DEVICE_MESSAGE, self.surface.statuses)

        # Returning to page/octave jumps keeps the active pad's device
        # context consistent (local pad 4 note 39 -> page jump +16 -> 55).
        self.press("S4")
        self.encoder(1)
        self.release("S4")
        self.assertEqual(self.selection.drum_note, 55)
        self.assertEqual(self.selection.pad_index, 3)
        self.assertEqual(self.selection.notes, ())


if __name__ == "__main__":
    unittest.main()
