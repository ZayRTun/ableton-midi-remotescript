import sys
import types
import unittest
from enum import Enum
from unittest import mock

from F1Main import control_map
from F1Main.backend import (
    BAR_BEATS,
    LomLiveBackend,
    RecordQuantization,
)
from F1Main.controller import (
    DEFAULT_RECORD_QUANTIZATION,
    MISSING_BRIDGE_MESSAGE,
    RECORD_FAILED_MESSAGE,
    RECORD_QUANTIZATION_CYCLE,
    RECORD_QUANTIZATION_DISPLAY_CODES,
    RECORD_UNAVAILABLE_MESSAGE,
    MelodicPickerMode,
    PadMode,
    SequencerController,
)
from F1Main.events import ButtonPress, ButtonRelease, PadPress, PadRelease, Refresh
from F1Main.feedback import LedState
from F1Main.midi_translation import translate_cc
from tests.fakes.live import (
    FakeDevice,
    FakeLomBackend,
    FakeSong,
    FakeTrack,
    RecordingQuantization,
    make_drum_rack,
)
from tests.fakes.framework import (
    disable_f1bridge_coremidi,
    disable_f1hid_helper,
    FakeCInstance,
    install_fake_framework,
    reset_fake_framework,
)
from tests.fakes.surface import FakeNoteBridge, FakeSurfaceOutput
from tests.fixtures import (
    build_controller,
    drum_song,
    melodic_song,
)

install_fake_framework()


class RecordingBackendTests(unittest.TestCase):
    def _drum_song(self, clip_slots_count=1):
        track = FakeTrack(
            name="Drums",
            devices=[make_drum_rack((36, 37))],
            clip_slots_count=clip_slots_count,
        )
        song = FakeSong(tracks=[track])
        song.select_track(track)
        return song, track

    def test_selected_clip_slot_and_arm_session_record_quantization_round_trip(self):
        song, track = self._drum_song(clip_slots_count=2)
        backend = FakeLomBackend(song)

        self.assertIs(backend.selected_clip_slot(), track.clip_slots[0])
        self.assertFalse(backend.selected_track_armed())
        self.assertTrue(backend.set_selected_track_armed(True))
        self.assertTrue(track.arm)
        self.assertTrue(backend.selected_track_armed())

        self.assertFalse(backend.song_session_record())
        self.assertTrue(backend.set_song_session_record(True))
        self.assertTrue(song.session_record)
        self.assertTrue(backend.song_session_record())
        self.assertTrue(backend.set_song_session_record(False))
        self.assertFalse(song.session_record)

        self.assertEqual(
            backend.song_recording_quantization(), RecordQuantization.SIXTEENTH
        )
        expected_raw = {
            RecordQuantization.OFF: RecordingQuantization.OFF,
            RecordQuantization.QUARTER: RecordingQuantization.QUARTER,
            RecordQuantization.EIGHTH: RecordingQuantization.EIGHTH,
            RecordQuantization.EIGHTH_TRIPLET: RecordingQuantization.EIGHTH_TRIPLET,
            RecordQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET: (
                RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET
            ),
            RecordQuantization.SIXTEENTH: RecordingQuantization.SIXTEENTH,
            RecordQuantization.SIXTEENTH_TRIPLET: (
                RecordingQuantization.SIXTEENTH_TRIPLET
            ),
            RecordQuantization.SIXTEENTH_PLUS_SIXTEENTH_TRIPLET: (
                RecordingQuantization.SIXTEENTH_PLUS_SIXTEENTH_TRIPLET
            ),
            RecordQuantization.THIRTY_SECOND: RecordingQuantization.THIRTY_SECOND,
        }
        for quantization, raw in expected_raw.items():
            self.assertTrue(backend.set_song_recording_quantization(quantization))
            self.assertEqual(song.midi_recording_quantization, raw)
            self.assertEqual(
                backend.song_recording_quantization(), quantization
            )

        self.assertFalse(backend.set_song_recording_quantization("not-a-grid"))
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.THIRTY_SECOND
        )

    def test_start_recording_creates_one_bar_clip_for_empty_slot(self):
        song, track = self._drum_song()
        backend = FakeLomBackend(song)
        slot = track.clip_slots[0]
        self.assertTrue(backend.set_selected_track_armed(True))
        self.assertTrue(backend.set_song_session_record(True))

        self.assertTrue(backend.start_recording_into_selected_slot())

        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, BAR_BEATS)
        self.assertTrue(slot.is_recording)
        self.assertEqual(slot.fire_calls, [((), {"record_length": BAR_BEATS})])

        self.assertTrue(backend.set_song_session_record(False))
        self.assertFalse(slot.is_recording)
        self.assertTrue(slot.is_playing)

    def test_start_recording_overdubs_existing_clip_without_recreating_it(self):
        song, track = self._drum_song()
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}
                ]
            }
        )
        backend = FakeLomBackend(song)
        self.assertTrue(backend.set_selected_track_armed(True))
        self.assertTrue(backend.set_song_session_record(True))

        self.assertTrue(backend.start_recording_into_selected_slot())

        self.assertEqual(slot.fire_calls, [((), {})])
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [(note.pitch, note.start_time) for note in slot.clip.notes],
            [(36, 0.0)],
        )
        self.assertTrue(slot.is_recording)

    def test_start_recording_without_selected_slot_or_recording_state_is_safe(self):
        song, track = self._drum_song()
        backend = FakeLomBackend(song)
        slot = track.clip_slots[0]

        # Firing without arm/session record does not create or record a clip.
        self.assertTrue(backend.start_recording_into_selected_slot())
        self.assertFalse(slot.has_clip)
        self.assertFalse(slot.is_recording)
        self.assertEqual(slot.fire_calls, [((), {"record_length": BAR_BEATS})])

        song.view.highlighted_clip_slot = None
        self.assertFalse(backend.start_recording_into_selected_slot())


class _UnknownNamesQuantization(Enum):
    ALPHA = "alpha"
    BETA = "beta"
    GAMMA = "gamma"
    DELTA = "delta"
    EPSILON = "epsilon"
    ZETA = "zeta"
    ETA = "eta"
    THETA = "theta"
    IOTA = "iota"


class _NamedQuantization(Enum):
    q_no_quantization = "off"
    q_quarter = "1/4"
    q_eighth = "1/8"
    q_eighth_triplet = "1/8T"
    q_eighth_plus_eighth_triplet = "1/8+1/8T"
    q_sixteenth = "1/16"
    q_sixteenth_triplet = "1/16T"
    q_sixteenth_plus_sixteenth_triplet = "1/16+1/16T"
    q_thirty_second = "1/32"


class _LiveSongWithQuantization:
    def __init__(self, quantization):
        self.midi_recording_quantization = quantization


class LomQuantizationMappingTests(unittest.TestCase):
    def _install_live_namespace(self, namespace):
        live_module = types.ModuleType("Live")
        song_module = types.SimpleNamespace(RecordingQuantization=namespace)
        live_module.Song = song_module
        return mock.patch.dict(sys.modules, {"Live": live_module})

    def test_maps_neutral_quantization_to_live_enum_member_names(self):
        song = _LiveSongWithQuantization(_NamedQuantization.q_sixteenth)
        with self._install_live_namespace(_NamedQuantization):
            backend = LomLiveBackend(song)

            self.assertEqual(
                backend.song_recording_quantization(), RecordQuantization.SIXTEENTH
            )
            self.assertTrue(
                backend.set_song_recording_quantization(
                    RecordQuantization.EIGHTH_TRIPLET
                )
            )
            self.assertIs(
                song.midi_recording_quantization,
                _NamedQuantization.q_eighth_triplet,
            )
            self.assertEqual(
                backend.song_recording_quantization(),
                RecordQuantization.EIGHTH_TRIPLET,
            )
            self.assertTrue(
                backend.set_song_recording_quantization(RecordQuantization.THIRTY_SECOND)
            )
            self.assertIs(
                song.midi_recording_quantization,
                _NamedQuantization.q_thirty_second,
            )

    def test_falls_back_to_documented_enum_order_for_unknown_member_names(self):
        ordered_raw = (
            _UnknownNamesQuantization.ALPHA,
            _UnknownNamesQuantization.BETA,
            _UnknownNamesQuantization.GAMMA,
            _UnknownNamesQuantization.DELTA,
            _UnknownNamesQuantization.EPSILON,
            _UnknownNamesQuantization.ZETA,
            _UnknownNamesQuantization.ETA,
            _UnknownNamesQuantization.THETA,
            _UnknownNamesQuantization.IOTA,
        )
        ordered_neutral = (
            RecordQuantization.OFF,
            RecordQuantization.QUARTER,
            RecordQuantization.EIGHTH,
            RecordQuantization.EIGHTH_TRIPLET,
            RecordQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET,
            RecordQuantization.SIXTEENTH,
            RecordQuantization.SIXTEENTH_TRIPLET,
            RecordQuantization.SIXTEENTH_PLUS_SIXTEENTH_TRIPLET,
            RecordQuantization.THIRTY_SECOND,
        )
        song = _LiveSongWithQuantization(_UnknownNamesQuantization.ALPHA)
        with self._install_live_namespace(_UnknownNamesQuantization):
            backend = LomLiveBackend(song)

            self.assertEqual(
                backend.song_recording_quantization(), RecordQuantization.OFF
            )
            for quantization, raw in zip(ordered_neutral, ordered_raw):
                self.assertTrue(backend.set_song_recording_quantization(quantization))
                self.assertIs(song.midi_recording_quantization, raw)
                self.assertEqual(
                    backend.song_recording_quantization(), quantization
                )




def build_recording_controller(song=None, bridge="default"):
    if song is None:
        song = FakeSong()
    if bridge == "default":
        bridge = FakeNoteBridge()
    controller, surface, logs, backend = build_controller(
        song=song, bridge=bridge
    )
    return controller, surface, logs, backend, bridge


def _drum_song(populated=(36, 37), clip_slots_count=2):
    return drum_song(
        populated=populated, clip_slots_count=clip_slots_count
    )


def _melodic_song(clip_slots_count=1):
    return melodic_song(clip_slots_count=clip_slots_count)


def _audio_song():
    track = FakeTrack(name="Audio", has_midi_input=False, clip_slots_count=1)
    song = FakeSong(tracks=[track])
    song.select_track(track)
    return song, track


def _empty_midi_song():
    track = FakeTrack(name="Empty MIDI", devices=[], clip_slots_count=1)
    song = FakeSong(tracks=[track])
    song.select_track(track)
    return song, track


class QuantizationCycleTests(unittest.TestCase):
    def test_default_is_sixteenth_and_cycle_flashes_display_codes(self):
        song, track = _drum_song()
        controller, surface, logs, backend, bridge = build_recording_controller(song)

        self.assertEqual(controller.record_quantization, DEFAULT_RECORD_QUANTIZATION)
        self.assertEqual(controller.record_quantization, RecordQuantization.SIXTEENTH)
        self.assertEqual(
            RECORD_QUANTIZATION_CYCLE,
            (
                RecordQuantization.OFF,
                RecordQuantization.QUARTER,
                RecordQuantization.EIGHTH,
                RecordQuantization.EIGHTH_TRIPLET,
                RecordQuantization.SIXTEENTH,
                RecordQuantization.SIXTEENTH_TRIPLET,
                RecordQuantization.THIRTY_SECOND,
            ),
        )
        self.assertEqual(
            [RECORD_QUANTIZATION_DISPLAY_CODES[q] for q in RECORD_QUANTIZATION_CYCLE],
            [0, 4, 8, 108, 16, 116, 32],
        )

        surface.displays.clear()
        for _ in range(7):
            controller.handle(ButtonPress(name="QUANT"))

        self.assertEqual(surface.displays, [116, 32, 0, 4, 8, 108, 16])
        self.assertEqual(controller.display_value, 16)
        self.assertEqual(controller.record_quantization, RecordQuantization.SIXTEENTH)
        # Cycling without recording leaves Live's quantization untouched.
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.SIXTEENTH
        )

    def test_quant_cycle_starts_from_off_and_wraps(self):
        controller, surface, logs, backend, bridge = build_recording_controller(
            _drum_song()[0]
        )
        # Advance to Off: default 1/16 -> 1/16T -> 1/32 -> Off.
        for _ in range(3):
            controller.handle(ButtonPress(name="QUANT"))
        self.assertEqual(controller.record_quantization, RecordQuantization.OFF)
        self.assertEqual(controller.display_value, 0)

        controller.handle(ButtonPress(name="QUANT"))
        self.assertEqual(controller.record_quantization, RecordQuantization.QUARTER)
        self.assertEqual(controller.display_value, 4)

    def test_quant_while_recording_applies_and_choice_persists_after_record_off(self):
        song, track = _drum_song()
        song.midi_recording_quantization = (
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET
        )
        controller, surface, logs, backend, bridge = build_recording_controller(song)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.SIXTEENTH
        )
        controller.handle(ButtonPress(name="QUANT"))
        self.assertEqual(
            controller.record_quantization, RecordQuantization.SIXTEENTH_TRIPLET
        )
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH_TRIPLET,
        )
        self.assertEqual(controller.display_value, 116)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET,
        )
        self.assertEqual(
            controller.record_quantization, RecordQuantization.SIXTEENTH_TRIPLET
        )

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH_TRIPLET,
        )
        self.assertTrue(song.session_record)


class RecordToggleTests(unittest.TestCase):
    def test_capture_arms_track_enables_session_record_and_creates_clip(self):
        song, track = _drum_song()
        song.midi_recording_quantization = (
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET
        )
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        slot = track.clip_slots[0]
        self.assertFalse(controller.recording)
        self.assertEqual(controller.button_led("CAPTURE"), LedState.OFF)
        self.assertEqual(surface.button_leds["CAPTURE"], LedState.OFF)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertTrue(controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.SIXTEENTH
        )
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, BAR_BEATS)
        self.assertTrue(slot.is_recording)
        self.assertEqual(slot.fire_calls, [((), {"record_length": BAR_BEATS})])
        self.assertEqual(controller.button_led("CAPTURE"), LedState.BRIGHT)
        self.assertEqual(surface.button_leds["CAPTURE"], LedState.BRIGHT)
        self.assertEqual(controller.status_message, None)

    def test_capture_again_stops_record_restores_quantization_and_keeps_clip(self):
        song, track = _drum_song()
        song.midi_recording_quantization = (
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET
        )
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        slot = track.clip_slots[0]

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        clip = slot.clip
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET,
        )
        self.assertEqual(controller.button_led("CAPTURE"), LedState.OFF)
        self.assertEqual(surface.button_leds["CAPTURE"], LedState.OFF)
        self.assertTrue(slot.has_clip)
        self.assertIs(slot.clip, clip)
        self.assertEqual(slot.clip.length, BAR_BEATS)
        self.assertFalse(track.arm)
        self.assertTrue(slot.is_playing)
        # No stop or second fire call on record off.
        self.assertEqual(slot.fire_calls, [((), {"record_length": BAR_BEATS})])

    def test_capture_stop_keeps_track_armed_if_it_was_already_armed(self):
        song, track = _drum_song()
        track.arm = True
        controller, surface, logs, backend, bridge = build_recording_controller(song)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertFalse(controller.recording)
        self.assertTrue(track.arm)

    def test_capture_overdubs_existing_midi_clip_without_creating_new_clip(self):
        song, track = _drum_song()
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}
                ]
            }
        )
        controller, surface, logs, backend, bridge = build_recording_controller(song)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertTrue(controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.assertEqual(slot.fire_calls, [((), {})])
        self.assertIs(slot._clip, slot.clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [(note.pitch, note.start_time, note.duration) for note in slot.clip.notes],
            [(36, 0.0, 0.25)],
        )
        self.assertTrue(slot.is_recording)
        self.assertEqual(controller.button_led("CAPTURE"), LedState.BRIGHT)

    def test_capture_ignored_in_steps_mode(self):
        song, track = _drum_song()
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        slot = track.clip_slots[0]

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertFalse(controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertEqual(song.midi_recording_quantization, RecordingQuantization.QUARTER)
        self.assertEqual(controller.button_led("CAPTURE"), LedState.OFF)
        self.assertFalse(slot.has_clip)
        self.assertEqual(slot.fire_calls, [])

    def test_entering_steps_while_recording_turns_record_off_and_restores(self):
        song, track = _drum_song()
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        slot = track.clip_slots[0]
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertTrue(controller.recording)

        controller.handle(ButtonPress(name="BROWSE"))

        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        self.assertEqual(song.midi_recording_quantization, RecordingQuantization.QUARTER)
        self.assertEqual(controller.button_led("CAPTURE"), LedState.OFF)
        self.assertEqual(surface.button_leds["CAPTURE"], LedState.OFF)
        self.assertEqual(controller.button_led("BROWSE"), LedState.BRIGHT)
        self.assertTrue(slot.has_clip)

        # CAPTURE in Steps remains ignored after leaving Select.
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)

    def test_refresh_with_same_track_and_slot_keeps_recording(self):
        song, track = _drum_song()
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        controller.handle(Refresh())

        self.assertTrue(controller.recording)
        self.assertTrue(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.SIXTEENTH
        )
        self.assertEqual(controller.button_led("CAPTURE"), LedState.BRIGHT)

    def test_selected_track_change_turns_record_off_and_restores_quantization(self):
        song, track = _drum_song()
        other = FakeTrack(
            name="Synth", devices=[FakeDevice(name="Drift")], clip_slots_count=1
        )
        song.tracks.append(other)
        song.midi_recording_quantization = RecordingQuantization.OFF
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertTrue(controller.recording)
        old_slot = track.clip_slots[0]

        song.select_track(other)
        controller.handle(Refresh())

        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        self.assertEqual(song.midi_recording_quantization, RecordingQuantization.OFF)
        self.assertEqual(controller.button_led("CAPTURE"), LedState.OFF)
        self.assertTrue(old_slot.has_clip)
        self.assertEqual(old_slot.clip.length, BAR_BEATS)
        self.assertFalse(other.arm)
        self.assertFalse(other.clip_slots[0].has_clip)

    def test_selected_clip_slot_change_turns_record_off_and_restores_quantization(self):
        song, track = _drum_song()
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        old_slot = track.clip_slots[0]
        self.assertTrue(controller.recording)

        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())

        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        self.assertEqual(song.midi_recording_quantization, RecordingQuantization.QUARTER)
        self.assertEqual(controller.button_led("CAPTURE"), LedState.OFF)
        self.assertTrue(old_slot.has_clip)
        new_slot = track.clip_slots[1]
        self.assertFalse(new_slot.has_clip)
        self.assertEqual(new_slot.fire_calls, [])

    def test_capture_on_audio_and_empty_tracks_and_missing_slot_is_safe(self):
        for song, track in (_audio_song(), _empty_midi_song()):
            song.midi_recording_quantization = RecordingQuantization.QUARTER
            controller, surface, logs, backend, bridge = build_recording_controller(song)

            controller.handle(ButtonPress(name="CAPTURE"))
            controller.handle(ButtonRelease(name="CAPTURE"))

            self.assertFalse(controller.recording)
            self.assertFalse(track.arm)
            self.assertFalse(song.session_record)
            self.assertEqual(
                song.midi_recording_quantization, RecordingQuantization.QUARTER
            )
            self.assertEqual(controller.button_led("CAPTURE"), LedState.OFF)
            self.assertIn(RECORD_UNAVAILABLE_MESSAGE, logs)
            self.assertIn(RECORD_UNAVAILABLE_MESSAGE, surface.status_messages)
            self.assertEqual(track.clip_slots[0].fire_calls, [])

        song, track = _drum_song()
        song.view.highlighted_clip_slot = None
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertFalse(controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertIn(RECORD_UNAVAILABLE_MESSAGE, logs)
        self.assertIn(RECORD_UNAVAILABLE_MESSAGE, surface.status_messages)

    def test_capture_on_audio_clip_slot_is_safe(self):
        song, track = _drum_song()
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.is_audio_clip = True
        slot.clip.is_midi_clip = False
        controller, surface, logs, backend, bridge = build_recording_controller(song)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertFalse(controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertIn(RECORD_UNAVAILABLE_MESSAGE, logs)
        self.assertIn(RECORD_UNAVAILABLE_MESSAGE, surface.status_messages)
        self.assertEqual(slot.fire_calls, [])

    def test_record_start_failure_rolls_back_session_record_and_quantization(self):
        class _FailingStartBackend(FakeLomBackend):
            def start_recording_into_selected_slot(self):
                return False

        song, track = _drum_song()
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        surface = FakeSurfaceOutput()
        logs = []
        controller = SequencerController(
            backend=_FailingStartBackend(song),
            bridge=FakeNoteBridge(),
            surface=surface,
            log_message=logs.append,
        )

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.QUARTER
        )
        self.assertEqual(controller.button_led("CAPTURE"), LedState.OFF)
        self.assertFalse(track.arm)
        self.assertIn(RECORD_FAILED_MESSAGE, logs)
        self.assertIn(RECORD_FAILED_MESSAGE, surface.status_messages)

    def test_capture_continues_when_recording_quantization_unavailable(self):
        class _NoQuantReadBackend(FakeLomBackend):
            def song_recording_quantization(self):
                return None

            def set_song_recording_quantization(self, quantization):
                return False

        song, track = _drum_song()
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        surface = FakeSurfaceOutput()
        logs = []
        controller = SequencerController(
            backend=_NoQuantReadBackend(song),
            bridge=FakeNoteBridge(),
            surface=surface,
            log_message=logs.append,
        )

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertTrue(controller.recording)
        self.assertTrue(song.session_record)
        self.assertTrue(track.arm)
        self.assertTrue(track.clip_slots[0].has_clip)
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.QUARTER
        )
        self.assertTrue(
            any("quantization read unavailable" in line for line in logs)
        )

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        self.assertFalse(track.arm)
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.QUARTER
        )

    def test_session_record_enable_failure_rolls_back_quantization(self):
        class _FailingSessionBackend(FakeLomBackend):
            def set_song_session_record(self, enabled):
                if enabled:
                    return False
                return super().set_song_session_record(enabled)

        song, track = _drum_song()
        song.midi_recording_quantization = RecordingQuantization.EIGHTH
        surface = FakeSurfaceOutput()
        logs = []
        controller = SequencerController(
            backend=_FailingSessionBackend(song),
            bridge=FakeNoteBridge(),
            surface=surface,
            log_message=logs.append,
        )

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.EIGHTH
        )
        self.assertEqual(controller.button_led("CAPTURE"), LedState.OFF)
        self.assertFalse(track.arm)
        self.assertIn(RECORD_FAILED_MESSAGE, logs)
        self.assertIn(RECORD_FAILED_MESSAGE, surface.status_messages)
        self.assertEqual(track.clip_slots[0].fire_calls, [])

    def test_capture_without_bridge_is_safe_and_reports_missing_bridge(self):
        song, track = _drum_song()
        controller, surface, logs, backend, bridge = build_recording_controller(
            song, bridge=None
        )
        logs.clear()
        surface.status_messages.clear()

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertTrue(controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.assertTrue(track.clip_slots[0].has_clip)
        self.assertEqual(controller.button_led("CAPTURE"), LedState.BRIGHT)
        self.assertIn(MISSING_BRIDGE_MESSAGE, logs)
        self.assertIn(MISSING_BRIDGE_MESSAGE, surface.status_messages)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)


class RecordPadAuditionTests(unittest.TestCase):
    def test_drum_pads_while_recording_send_note_on_and_release_sends_off(self):
        song, track = _drum_song(populated=(36, 37))
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        bridge.events.clear()

        controller.handle(PadPress(index=1))
        self.assertEqual(bridge.events, [("on", 37, 100, 0)])
        self.assertTrue(controller.recording)

        controller.handle(PadRelease(index=1))
        self.assertEqual(bridge.events, [("on", 37, 100, 0), ("off", 37, 0)])
        self.assertTrue(controller.recording)
        self.assertTrue(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.SIXTEENTH
        )

    def test_melodic_note_pad_while_recording_holds_and_releases_note(self):
        song, track = _melodic_song()
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        bridge.events.clear()

        controller.handle(PadPress(index=1))
        self.assertEqual(bridge.events, [("on", 62, 100, 0)])
        controller.handle(PadRelease(index=1))
        self.assertEqual(bridge.events, [("on", 62, 100, 0), ("off", 62, 0)])
        self.assertTrue(controller.recording)

    def test_chord_pad_while_recording_sends_all_chord_tones_on_and_off(self):
        song, track = _melodic_song()
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        bridge.events.clear()

        controller.handle(PadPress(index=0))
        self.assertEqual(
            bridge.events,
            [("on", 60, 100, 0), ("on", 64, 100, 0), ("on", 67, 100, 0)],
        )
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
                ("off", 60, 0),
                ("off", 64, 0),
                ("off", 67, 0),
            ],
        )
        self.assertTrue(controller.recording)
        self.assertTrue(song.session_record)

    def test_chord_with_seventh_and_inversion_while_recording_sends_all_tones(self):
        song, track = _melodic_song()
        controller, surface, logs, backend, bridge = build_recording_controller(song)
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonPress(name="S2"))
        self.assertEqual(controller.active_selection.notes, (64, 67, 71, 72))
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        bridge.events.clear()

        controller.handle(PadPress(index=0))
        self.assertEqual(
            bridge.events,
            [
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
                ("on", 71, 100, 0),
                ("on", 72, 100, 0),
            ],
        )
        controller.handle(PadRelease(index=0))
        self.assertEqual(
            bridge.events,
            [
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
                ("on", 71, 100, 0),
                ("on", 72, 100, 0),
                ("off", 64, 0),
                ("off", 67, 0),
                ("off", 71, 0),
                ("off", 72, 0),
            ],
        )
        self.assertTrue(controller.recording)
        self.assertTrue(song.session_record)


class ControlWiringTests(unittest.TestCase):
    def test_capture_and_quant_ccs_translate_to_button_presses(self):
        self.assertEqual(control_map.CAPTURE_CC, 14)
        self.assertEqual(control_map.QUANT_CC, 13)
        self.assertEqual(
            translate_cc(control_map.CAPTURE_CC, 127),
            ButtonPress(name="CAPTURE"),
        )
        self.assertEqual(
            translate_cc(control_map.QUANT_CC, 127),
            ButtonPress(name="QUANT"),
        )
        self.assertEqual(
            translate_cc(control_map.CAPTURE_CC, 0),
            ButtonRelease(name="CAPTURE"),
        )



def _find_shell_control(surface, cc):
    for control in surface.controls:
        if control.message_identifier() == cc:
            return control
    raise AssertionError("No registered control for CC %d" % cc)


class ShellRecordWiringTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        import F1Bridge
        import F1Main
        disable_f1bridge_coremidi(self)
        disable_f1hid_helper(self)

        self.create_main = F1Main.create_instance
        self.create_bridge = F1Bridge.create_instance
        self.track = FakeTrack(
            name="Drums",
            devices=[make_drum_rack((36, 37))],
            clip_slots_count=2,
        )
        self.other_track = FakeTrack(
            name="Synth", devices=[FakeDevice(name="Drift")], clip_slots_count=1
        )
        self.song = FakeSong(tracks=[self.track, self.other_track], root_note=0)
        self.song.select_track(self.track)
        self.main_c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)

    def _create(self):
        bridge = self.create_bridge(self.bridge_c_instance)
        main = self.create_main(self.main_c_instance)
        return main, bridge

    def test_capture_and_quant_ccs_drive_record_and_display_through_shell(self):
        main, bridge = self._create()
        capture = _find_shell_control(main, control_map.CAPTURE_CC)
        quant = _find_shell_control(main, control_map.QUANT_CC)
        self.main_c_instance.sent_midi.clear()

        capture.receive_value(127)
        capture.receive_value(0)

        self.assertTrue(self.track.arm)
        self.assertTrue(self.song.session_record)
        self.assertEqual(
            self.song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH,
        )
        slot = self.track.clip_slots[0]
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertIn(
            (0xBC, control_map.CAPTURE_CC, 127),
            self.main_c_instance.sent_midi,
        )

        quant.receive_value(127)
        quant.receive_value(0)
        self.assertEqual(
            self.song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH_TRIPLET,
        )
        self.assertIn(
            (0xBC, control_map.DISPLAY_CC, 116),
            self.main_c_instance.sent_midi,
        )

        self.main_c_instance.sent_midi.clear()
        capture.receive_value(127)
        capture.receive_value(0)
        self.assertFalse(self.song.session_record)
        self.assertEqual(
            self.song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH,
        )
        self.assertIn(
            (0xBC, control_map.CAPTURE_CC, 0),
            self.main_c_instance.sent_midi,
        )

    def test_track_change_hook_stops_recording_and_restores_quantization(self):
        self.song.midi_recording_quantization = RecordingQuantization.QUARTER
        main, bridge = self._create()
        capture = _find_shell_control(main, control_map.CAPTURE_CC)
        capture.receive_value(127)
        capture.receive_value(0)
        self.assertTrue(self.song.session_record)
        self.assertEqual(
            self.song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH,
        )

        self.song.select_track(self.other_track)
        self.main_c_instance.sent_midi.clear()
        main._on_selected_track_changed()

        self.assertFalse(self.song.session_record)
        self.assertEqual(
            self.song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )
        self.assertIn(
            (0xBC, control_map.CAPTURE_CC, 0),
            self.main_c_instance.sent_midi,
        )

    def test_clip_slot_change_hook_stops_recording_and_restores_quantization(self):
        self.song.midi_recording_quantization = RecordingQuantization.EIGHTH
        main, bridge = self._create()
        capture = _find_shell_control(main, control_map.CAPTURE_CC)
        capture.receive_value(127)
        capture.receive_value(0)
        self.assertTrue(self.song.session_record)
        self.assertEqual(
            self.song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH,
        )

        self.song.select_track(self.track, clip_slot_index=1)
        self.main_c_instance.sent_midi.clear()
        main._on_selected_scene_changed()

        self.assertFalse(self.song.session_record)
        self.assertEqual(
            self.song.midi_recording_quantization,
            RecordingQuantization.EIGHTH,
        )
        self.assertIn(
            (0xBC, control_map.CAPTURE_CC, 0),
            self.main_c_instance.sent_midi,
        )
        self.assertFalse(self.track.clip_slots[1].has_clip)
        self.assertEqual(self.track.clip_slots[1].fire_calls, [])


if __name__ == "__main__":
    unittest.main()
