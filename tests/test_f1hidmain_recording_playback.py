"""Recording, quantization, playback and F1Bridge parity tests (ticket 32).

Covers the V2 recording session port (QUANT cycling, CAPTURE arm/restore and
failure rollback, record lengths, context change), recording/queued clip
guards for delete/duplicate/page copy/loop edits, playhead/auto-follow rules,
clip note-field preservation, F1Bridge discovery/audition/recording notes with
missing-bridge error code 90, and shell rediscovery/record-context hooks.
"""

import sys
import types
import unittest
from enum import Enum
from unittest import mock

from F1HidMain.backend import (
    BAR_BEATS,
    ClipKind,
    ClipNoteUpdate,
    LomLiveBackend,
    RecordQuantization,
    SelectedClipState,
    TrackMode,
)
from F1HidMain import control_map
from F1HidMain.controller import (
    DEFAULT_RECORD_QUANTIZATION,
    ERROR_CODE_ACTION,
    ERROR_CODE_BRIDGE,
    ERROR_CODE_CLIP,
    ERROR_CODE_RECORD,
    QUANTIZATION_FAILED_MESSAGE,
    RECORD_FAILED_MESSAGE,
    RECORD_QUANTIZATION_CYCLE,
    RECORD_QUANTIZATION_DISPLAY_CODES,
    RECORD_STEPS_MODE_MESSAGE,
    RECORD_UNAVAILABLE_MESSAGE,
    UNDO_FAILED_MESSAGE,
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
from F1HidMain.palette import STEP_PLAYHEAD_RGB
from F1HidMain.recording import RecordingSession
from F1HidMain.sequencer_keys import keys_pad_index
from F1HidMain.sequencer_state import MISSING_BRIDGE_MESSAGE
from F1HidMain.sequencer_steps import (
    COPY_NOTHING_MESSAGE,
    COPY_RECORDING_MESSAGE,
    LOOP_RECORDING_MESSAGE,
)
from F1HidMain.settings import SettingsStore
from F1HidMain.session_layer import CLIP_RECORDING_MESSAGE
from tests.fakes.f1hid import (
    FakeClock,
    FakeSurfaceOutput,
    SpawnedFakeHidHelper as FakeSpawnedHelper,
    find_control,
)
from tests.fakes.framework import (
    FakeCInstance,
    install_fake_framework,
    reset_fake_framework,
)
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeDeviceParameter,
    FakeScene,
    FakeSong,
    FakeTrack,
    RecordingQuantization,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge

install_fake_framework()


def make_melodic_song(
    clip_length=None,
    notes=None,
    clip_slots_count=2,
    root_note=2,
    scale_name="Major",
):
    parameters = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(8)
    ]
    device = FakeDevice(name="Drift", parameters=parameters)
    track = FakeTrack(
        name="Synth",
        devices=[device],
        clip_slots_count=clip_slots_count,
    )
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=root_note,
        scale_name=scale_name,
        scale_intervals=(0, 2, 4, 5, 7, 9, 11),
    )
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes({"notes": list(notes)})
    return song, track, device, parameters


def make_drum_song(
    populated=(36, 38), clip_length=None, notes=None, clip_slots_count=2
):
    rack = make_drum_rack(populated)
    track = FakeTrack(
        name="Drums",
        devices=[rack],
        clip_slots_count=clip_slots_count,
    )
    song = FakeSong(tracks=[track])
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes({"notes": list(notes)})
    return song, track, rack, []


def note(pitch, start, duration=0.25, velocity=100, **extra):
    payload = {
        "pitch": pitch,
        "start_time": start,
        "duration": duration,
        "velocity": velocity,
    }
    payload.update(extra)
    return payload


class RecordingPlaybackTestCase(unittest.TestCase):
    def make_controller(
        self,
        song=None,
        backend=None,
        with_bridge=True,
        clock=None,
    ):
        if song is None:
            song = make_melodic_song()[0]
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock()
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        settings = SettingsStore(path=None)
        settings.set("VEL", 0)
        # These playback tests assert immediate chord notes; strum scheduling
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

    @property
    def handler(self):
        return self.controller._active_handler()

    @property
    def sequencer(self):
        return self.controller._handlers["SEQUENCER"]

    @property
    def steps(self):
        return self.sequencer._steps

    @property
    def engine(self):
        return self.sequencer._model

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def pad_press(self, index):
        self.controller.handle(PadPress(index=index))

    def pad_release(self, index):
        self.controller.handle(PadRelease(index=index))

    def pad_tap(self, index):
        self.pad_press(index)
        self.pad_release(index)

    def encoder(self, delta):
        self.controller.handle(EncoderDelta(delta=delta))

    def knob(self, index, cc):
        self.controller.handle(
            KnobValue(index=index, value=int(cc) << 7)
        )

    def fader(self, index, cc):
        self.controller.handle(
            FaderValue(index=index, value=int(cc) << 7)
        )

    def tick(self, seconds=0.0):
        if seconds:
            self.clock.advance(seconds)
        self.controller.tick()

    def playhead_pulse_pads(self):
        """Pads targeted by yellow helper playhead pulses right now."""
        return {
            pulse[0]
            for pulse in self.surface.flash_pulses
            if tuple(pulse[3:6]) == PadColour.STEP_PLAYHEAD.rgb
        }

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def enter_sequencer(self):
        self.press("SHIFT")
        self.pad_press(3)
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "SEQUENCER")

    def enter_steps(self):
        self.enter_sequencer()
        self.tap("BROWSE")
        self.assertEqual(self.sequencer.mode, "STEPS")

    def enter_keys(self):
        self.enter_sequencer()
        self.assertEqual(self.sequencer.mode, "KEYS")

    def select_layer(self, pad_index):
        self.press("SHIFT")
        self.pad_press(pad_index)
        self.release("SHIFT")


# ---------------------------------------------------------------------------
# Quantization cycling
# ---------------------------------------------------------------------------


def _live12_recording_quantization_enum():
    """Build a Boost.Python-like enum with Live 12's real rec_q_* names."""

    class RecordingQuantizationEnum:
        def __init__(self, name, value):
            self.name = name
            self.value = value

        def __repr__(self):
            return "RecordingQuantization.%s" % self.name

    members = [
        ("rec_q_no_q", 0),
        ("rec_q_quarter", 1),
        ("rec_q_eight", 2),
        ("rec_q_eight_triplet", 3),
        ("rec_q_eight_eight_triplet", 4),
        ("rec_q_sixtenth", 5),
        ("rec_q_sixtenth_triplet", 6),
        ("rec_q_sixtenth_sixtenth_triplet", 7),
        ("rec_q_thirtysecond", 8),
    ]
    for name, value in members:
        setattr(
            RecordingQuantizationEnum,
            name,
            RecordingQuantizationEnum(name, value),
        )
    RecordingQuantizationEnum.names = {
        name: getattr(RecordingQuantizationEnum, name)
        for name, _ in members
    }
    RecordingQuantizationEnum.values = {
        value: getattr(RecordingQuantizationEnum, name)
        for name, value in members
    }
    return RecordingQuantizationEnum


class QuantizationCycleParityTests(RecordingPlaybackTestCase):
    def test_live12_rec_q_enum_names_resolve_and_round_trip(self):
        namespace = _live12_recording_quantization_enum()
        live_module = types.SimpleNamespace(
            Song=types.SimpleNamespace(
                RecordingQuantization=namespace
            )
        )
        mapping = (
            (RecordQuantization.OFF, namespace.rec_q_no_q),
            (RecordQuantization.QUARTER, namespace.rec_q_quarter),
            (RecordQuantization.EIGHTH, namespace.rec_q_eight),
            (
                RecordQuantization.EIGHTH_TRIPLET,
                namespace.rec_q_eight_triplet,
            ),
            (
                RecordQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET,
                namespace.rec_q_eight_eight_triplet,
            ),
            (RecordQuantization.SIXTEENTH, namespace.rec_q_sixtenth),
            (
                RecordQuantization.SIXTEENTH_TRIPLET,
                namespace.rec_q_sixtenth_triplet,
            ),
            (
                RecordQuantization.SIXTEENTH_PLUS_SIXTEENTH_TRIPLET,
                namespace.rec_q_sixtenth_sixtenth_triplet,
            ),
            (
                RecordQuantization.THIRTY_SECOND,
                namespace.rec_q_thirtysecond,
            ),
        )
        song = types.SimpleNamespace(
            midi_recording_quantization=namespace.rec_q_sixtenth
        )
        backend = LomLiveBackend(song)
        with mock.patch.dict(sys.modules, {"Live": live_module}):
            self.assertEqual(
                backend.song_recording_quantization(),
                RecordQuantization.SIXTEENTH,
            )
            for neutral, member in mapping:
                self.assertTrue(
                    backend.set_song_recording_quantization(neutral)
                )
                self.assertIs(song.midi_recording_quantization, member)
                self.assertEqual(
                    backend.song_recording_quantization(), neutral
                )

    def test_live12_enum_falls_back_to_current_value_type(self):
        namespace = _live12_recording_quantization_enum()
        song = types.SimpleNamespace(
            midi_recording_quantization=namespace.rec_q_no_q
        )
        backend = LomLiveBackend(song)
        # Without an importable Live module, the runtime value type still
        # supplies the enum class.
        with mock.patch.dict(sys.modules, {"Live": None}):
            self.assertEqual(
                backend.song_recording_quantization(),
                RecordQuantization.OFF,
            )
            self.assertTrue(
                backend.set_song_recording_quantization(
                    RecordQuantization.THIRTY_SECOND
                )
            )
        self.assertIs(
            song.midi_recording_quantization,
            namespace.rec_q_thirtysecond,
        )

    def test_quant_while_recording_with_live12_rec_q_enum(self):
        namespace = _live12_recording_quantization_enum()
        live_module = types.SimpleNamespace(
            Song=types.SimpleNamespace(
                RecordingQuantization=namespace
            )
        )
        song, track, _, _ = make_drum_song()
        original = namespace.rec_q_eight_eight_triplet
        song.midi_recording_quantization = original
        self.make_controller(song=song)
        with mock.patch.dict(sys.modules, {"Live": live_module}):
            self.tap("CAPTURE")
            self.assertTrue(self.controller.recording)
            self.assertIs(
                song.midi_recording_quantization,
                namespace.rec_q_sixtenth,
            )
            self.assertNotIn(
                "failed to apply quantization",
                "\n".join(self.logs),
            )
            self.surface.statuses.clear()
            self.press("QUANT")
            self.assertIs(
                song.midi_recording_quantization,
                namespace.rec_q_sixtenth_triplet,
            )
            self.assertEqual(
                self.surface.statuses[-1],
                "F1: Record quantization — 1/16T",
            )
            self.assertNotIn(RECORD_FAILED_MESSAGE, self.surface.statuses)
            self.tap("CAPTURE")
            self.assertIs(song.midi_recording_quantization, original)

    def test_quant_cycle_wraps_all_seven_codes_with_status(self):
        song, track, _, _ = make_drum_song()
        self.make_controller(song=song)
        self.assertEqual(
            self.controller.record_quantization,
            DEFAULT_RECORD_QUANTIZATION,
        )
        self.assertEqual(
            [RECORD_QUANTIZATION_DISPLAY_CODES[q] for q in RECORD_QUANTIZATION_CYCLE],
            [0, 4, 8, 108, 16, 116, 32],
        )
        expected_codes = [116, 32, 0, 4, 8, 108, 16]
        expected_names = ["1/16T", "1/32", "off", "1/4", "1/8", "1/8T", "1/16"]
        self.surface.displays.clear()
        self.surface.statuses.clear()
        for code, name in zip(expected_codes, expected_names):
            self.press("QUANT")
            self.assertEqual(self.controller.display_value, code)
            self.assertEqual(self.surface.statuses[-1], "F1: Record quantization — %s" % name)
        # Cycling while stopped changes only the F1 stored choice.
        self.assertEqual(
            self.song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH,
        )

    def test_quant_choice_applies_while_recording_and_restores_on_stop(self):
        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = (
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET
        )
        self.make_controller(song=song)
        self.press("QUANT")  # cycles 1/16 -> 1/16T while stopped
        self.assertEqual(
            self.controller.record_quantization,
            RecordQuantization.SIXTEENTH_TRIPLET,
        )
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET,
        )
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH_TRIPLET,
        )
        # QUANT while recording updates Live immediately and shows code/status.
        self.press("QUANT")
        self.assertEqual(
            self.controller.record_quantization,
            RecordQuantization.THIRTY_SECOND,
        )
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.THIRTY_SECOND,
        )
        self.assertEqual(self.controller.display_value, 32)
        self.assertEqual(
            self.surface.statuses[-1], "F1: Record quantization — 1/32"
        )
        # Stopping restores the Live value captured before recording; the F1
        # choice persists for the next recording session.
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET,
        )
        self.assertEqual(
            self.controller.record_quantization,
            RecordQuantization.THIRTY_SECOND,
        )
        self.tap("CAPTURE")
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.THIRTY_SECOND,
        )
        self.tap("CAPTURE")
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET,
        )

    def test_quant_read_unavailable_logs_and_recording_continues(self):
        class NoQuantReadBackend(LomLiveBackend):
            def song_recording_quantization(self):
                return None

            def set_song_recording_quantization(self, quantization):
                return False

        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        self.make_controller(song=song, backend=NoQuantReadBackend(song))
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.assertTrue(track.clip_slots[0].has_clip)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )
        self.assertTrue(
            any(
                "quantization read unavailable" in line
                for line in self.logs
            )
        )
        self.assertTrue(
            any(line.startswith("F1HidMain:") for line in self.logs)
        )
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(song.session_record)
        self.assertFalse(track.arm)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )

    def test_quant_apply_unavailable_logs_and_recording_continues(self):
        class NoQuantWriteBackend(LomLiveBackend):
            def set_song_recording_quantization(self, quantization):
                return False

        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        self.make_controller(song=song, backend=NoQuantWriteBackend(song))
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )
        self.assertTrue(
            any(
                "failed to apply quantization" in line
                for line in self.logs
            )
        )
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )

    def test_quant_cycle_write_failure_reports_error_code_and_clears(self):
        class FailingQuantWriteBackend(LomLiveBackend):
            def __init__(self, song):
                super(FailingQuantWriteBackend, self).__init__(song)
                self.fail_writes = False

            def set_song_recording_quantization(self, quantization):
                if self.fail_writes:
                    return False
                return super(
                    FailingQuantWriteBackend, self
                ).set_song_recording_quantization(quantization)

        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = RecordingQuantization.EIGHTH
        backend = FailingQuantWriteBackend(song)
        self.make_controller(song=song, backend=backend)
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH,
        )
        backend.fail_writes = True
        self.surface.statuses.clear()
        self.logs.clear()
        self.press("QUANT")
        self.assertEqual(self.controller.display_value, 116)
        self.assertIn(RECORD_FAILED_MESSAGE, self.surface.statuses)
        self.assertIn(RECORD_FAILED_MESSAGE, self.logs)
        # The write failed but recording/arm/session state stays coherent.
        self.assertTrue(self.controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.assertEqual(
            self.controller.record_quantization,
            RecordQuantization.SIXTEENTH_TRIPLET,
        )
        # Error code latches after the transient and clears on next display.
        self.tick(2.5)
        self.assertEqual(self.controller.display_value, ERROR_CODE_RECORD)
        self.press("QUANT")
        self.assertEqual(self.controller.display_value, 32)

    def test_stop_restore_failure_reports_status_and_clears_recording(self):
        class FailingRestoreBackend(LomLiveBackend):
            def __init__(self, song):
                super(FailingRestoreBackend, self).__init__(song)
                self.fail_restore = False

            def set_song_recording_quantization(self, quantization):
                if self.fail_restore:
                    return False
                return super(
                    FailingRestoreBackend, self
                ).set_song_recording_quantization(quantization)

        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        backend = FailingRestoreBackend(song)
        self.make_controller(song=song, backend=backend)
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        backend.fail_restore = True
        self.surface.statuses.clear()
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(song.session_record)
        self.assertFalse(track.arm)
        self.assertIn(RECORD_FAILED_MESSAGE, self.surface.statuses)
        self.assertTrue(self.surface.is_off("CAPTURE"))


# ---------------------------------------------------------------------------
# Recording session: begin/stop/arm restore/failures
# ---------------------------------------------------------------------------


class RecordingSessionParityTests(RecordingPlaybackTestCase):
    def test_capture_arms_track_enables_session_record_and_creates_clip(self):
        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = (
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET
        )
        self.make_controller(song=song)
        slot = track.clip_slots[0]
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH,
        )
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, BAR_BEATS)
        self.assertTrue(slot.is_recording)
        self.assertEqual(slot.fire_calls, [((), {"record_length": BAR_BEATS})])
        self.assertTrue(self.surface.is_bright("CAPTURE"))
        # Recording start adds no display action; the startup layer-number
        # transient is still visible.
        self.assertEqual(self.controller.display_value, 1)
        self.assertNotIn(RECORD_FAILED_MESSAGE, self.surface.statuses)

    def test_capture_stop_restores_unarmed_track_and_quantization(self):
        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = (
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET
        )
        self.make_controller(song=song)
        slot = track.clip_slots[0]
        self.tap("CAPTURE")
        clip = slot.clip
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(song.session_record)
        self.assertFalse(track.arm)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.EIGHTH_PLUS_EIGHTH_TRIPLET,
        )
        self.assertTrue(self.surface.is_off("CAPTURE"))
        self.assertTrue(slot.has_clip)
        self.assertIs(slot.clip, clip)
        self.assertEqual(slot.clip.length, BAR_BEATS)
        self.assertTrue(slot.is_playing)
        # No stop or second fire call on record off.
        self.assertEqual(slot.fire_calls, [((), {"record_length": BAR_BEATS})])

    def test_capture_stop_keeps_prearmed_track_armed(self):
        song, track, _, _ = make_drum_song()
        track.arm = True
        self.make_controller(song=song)
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertTrue(track.arm)
        self.assertFalse(song.session_record)

    def test_capture_overdubs_existing_midi_clip_without_recreating(self):
        song, track, _, _ = make_drum_song(
            clip_length=4.0,
            notes=[note(36, 0.0, 0.25, 100)],
        )
        self.make_controller(song=song)
        slot = track.clip_slots[0]
        clip = slot.clip
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.assertEqual(slot.fire_calls, [((), {})])
        self.assertIs(slot.clip, clip)
        self.assertEqual(slot.clip.length, 4.0)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in slot.clip.notes],
            [(36, 0.0, 0.25)],
        )
        self.assertTrue(slot.is_recording)
        self.assertTrue(self.surface.is_bright("CAPTURE"))
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)

    def test_capture_records_into_empty_slot_with_pending_loop_and_scale(self):
        song, track, _, _ = make_melodic_song(root_note=2)
        self.make_controller(song=song)
        slot = track.clip_slots[0]
        # Pending loop length 32 steps set from Steps.
        self.enter_steps()
        self.press("S1")
        self.encoder(1)
        self.release("S1")
        self.assertEqual(self.steps.sequence_steps, 32)
        self.assertEqual(self.steps.pending_loop_beats, 8.0)
        self.assertFalse(slot.has_clip)
        self.select_layer(0)  # back to Session
        self.surface.statuses.clear()
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.length, 8.0)
        self.assertEqual(
            slot.fire_calls, [((), {"record_length": 8.0})]
        )
        self.assertEqual(slot.clip.root_note, 2)
        self.assertEqual(slot.clip.scale_name, "Major")
        self.assertTrue(
            any("New clip inherited D Major" in status for status in self.surface.statuses)
        )
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.SIXTEENTH,
        )

    def test_session_created_one_bar_clip_overdubs_without_pending_loop(self):
        song, track, _, _ = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        self.press("S1")
        self.encoder(2)  # 48-step pending loop
        self.release("S1")
        self.assertEqual(self.steps.pending_loop_beats, 12.0)
        # Session grid creates an explicit 1-bar clip.
        self.assertTrue(self.backend.create_session_clip(0, 0, BAR_BEATS))
        slot = track.clip_slots[0]
        self.assertEqual(slot.clip.length, 4.0)
        self.select_layer(0)
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertEqual(slot.fire_calls, [((), {})])
        self.assertEqual(slot.clip.length, 4.0)

    def test_capture_guards_audio_empty_and_missing_context(self):
        def audio_song():
            track = FakeTrack(
                name="Audio", has_midi_input=False, clip_slots_count=1
            )
            song = FakeSong(tracks=[track])
            song.select_track(track)
            return song, track

        def empty_midi_song():
            track = FakeTrack(
                name="Empty MIDI", devices=[], clip_slots_count=1
            )
            song = FakeSong(tracks=[track])
            song.select_track(track)
            return song, track

        def audio_clip_song():
            song, track, _, _ = make_drum_song()
            slot = track.clip_slots[0]
            slot.create_clip(4.0)
            slot.clip.is_audio_clip = True
            slot.clip.is_midi_clip = False
            return song, track

        cases = (
            ("audio_track", audio_song()),
            ("empty_midi_track", empty_midi_song()),
            ("audio_clip", audio_clip_song()),
        )
        for label, (song, track) in cases:
            with self.subTest(context=label):
                song.midi_recording_quantization = (
                    RecordingQuantization.QUARTER
                )
                self.make_controller(song=song)
                self.tap("CAPTURE")
                self.assertFalse(self.controller.recording)
                self.assertFalse(track.arm)
                self.assertFalse(song.session_record)
                self.assertEqual(
                    song.midi_recording_quantization,
                    RecordingQuantization.QUARTER,
                )
                self.assertEqual(track.clip_slots[0].fire_calls, [])
                self.assertIn(RECORD_UNAVAILABLE_MESSAGE, self.surface.statuses)
                self.assertIn(RECORD_UNAVAILABLE_MESSAGE, self.logs)
                self.assertTrue(self.surface.is_off("CAPTURE"))

        song, track, _, _ = make_drum_song()
        self.make_controller(song=song)
        song.view.highlighted_clip_slot = None
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertIn(RECORD_UNAVAILABLE_MESSAGE, self.surface.statuses)
        self.assertEqual(track.clip_slots[0].fire_calls, [])

    def test_capture_steps_mode_refused_and_entering_steps_stops_recording(self):
        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = RecordingQuantization.EIGHTH
        self.make_controller(song=song)
        self.enter_keys()
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.tap("BROWSE")
        self.assertEqual(self.sequencer.mode, "STEPS")
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.EIGHTH,
        )
        self.assertTrue(self.surface.is_off("CAPTURE"))
        # CAPTURE in Steps remains refused with the V2 status.
        fire_before = list(track.clip_slots[0].fire_calls)
        self.surface.statuses.clear()
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertIn(RECORD_STEPS_MODE_MESSAGE, self.surface.statuses)
        self.assertEqual(track.clip_slots[0].fire_calls, fire_before)

    def test_capture_works_in_every_layer_and_quant_shared(self):
        song, track, _, _ = make_drum_song()
        self.make_controller(song=song)
        for pad_index, layer in ((1, "MIXER"), (2, "DEVICE"), (3, "SEQUENCER")):
            with self.subTest(layer=layer):
                self.select_layer(pad_index)
                self.assertEqual(self.controller.active_layer, layer)
                self.tap("CAPTURE")
                self.assertTrue(self.controller.recording)
                self.assertTrue(song.session_record)
                self.tap("CAPTURE")
                self.assertFalse(self.controller.recording)
                self.assertFalse(song.session_record)
                self.select_layer(0)
                self.assertEqual(self.controller.active_layer, "SESSION")

    def test_quantization_cycle_failure_constants_are_shared(self):
        self.assertEqual(
            QUANTIZATION_FAILED_MESSAGE, RECORD_FAILED_MESSAGE
        )
        self.assertTrue(RECORD_FAILED_MESSAGE.startswith("F1HidMain:"))
        self.assertTrue(RECORD_UNAVAILABLE_MESSAGE.startswith("F1HidMain:"))
        self.assertTrue(RECORD_STEPS_MODE_MESSAGE.startswith("F1HidMain:"))

    def test_failure_at_arm_stage_restores_quantization(self):
        class FailingArmBackend(LomLiveBackend):
            def set_track_armed_for(self, track, armed):
                return False

        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = RecordingQuantization.EIGHTH
        self.make_controller(song=song, backend=FailingArmBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.EIGHTH,
        )
        self.assertFalse(track.clip_slots[0].has_clip)
        self.assertEqual(track.clip_slots[0].fire_calls, [])
        self.assertIn(RECORD_FAILED_MESSAGE, self.surface.statuses)
        self.assertIn(RECORD_FAILED_MESSAGE, self.logs)
        self.assertTrue(
            any("failed to arm selected track" in line for line in self.logs)
        )
        self.assertEqual(self.controller.display_value, ERROR_CODE_RECORD)
        self.assertTrue(self.surface.is_off("CAPTURE"))

    def test_failure_at_session_record_stage_restores_arm_and_quantization(self):
        class FailingSessionBackend(LomLiveBackend):
            def set_song_session_record(self, enabled):
                if enabled:
                    return False
                return super(
                    FailingSessionBackend, self
                ).set_song_session_record(enabled)

        song, track, _, _ = make_drum_song()
        track.arm = True  # pre-armed stays armed on rollback
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        self.make_controller(song=song, backend=FailingSessionBackend(song))
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertTrue(track.arm)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )
        self.assertFalse(track.clip_slots[0].has_clip)
        self.assertIn(RECORD_FAILED_MESSAGE, self.surface.statuses)
        self.assertTrue(
            any(
                "failed to enable Song.session_record" in line
                for line in self.logs
            )
        )

    def test_failure_at_clip_fire_stage_rolls_back_all_state(self):
        class FailingStartBackend(LomLiveBackend):
            def start_recording_into_selected_slot(self, record_length=BAR_BEATS):
                return False

        song, track, _, _ = make_drum_song()
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        self.make_controller(song=song, backend=FailingStartBackend(song))
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )
        self.assertFalse(track.clip_slots[0].has_clip)
        self.assertIn(RECORD_FAILED_MESSAGE, self.surface.statuses)
        self.assertTrue(
            any("clip slot fire failed" in line for line in self.logs)
        )
        self.assertTrue(self.surface.is_off("CAPTURE"))

    def test_recording_context_change_track_and_slot_stop_and_restore(self):
        song, track, _, _ = make_drum_song()
        other = FakeTrack(
            name="Other", devices=[FakeDevice(name="Synth")], clip_slots_count=1
        )
        song.tracks.append(other)
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        self.make_controller(song=song)
        old_slot = track.clip_slots[0]
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(track.arm)
        song.select_track(other)
        self.controller.handle(Refresh())
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )
        self.assertTrue(old_slot.has_clip)
        self.assertFalse(other.arm)
        self.assertFalse(other.clip_slots[0].has_clip)
        self.assertTrue(self.surface.is_off("CAPTURE"))

        # Clip-slot change on the same track also stops recording.
        song.select_track(track, clip_slot_index=0)
        self.controller.handle(Refresh())
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        song.select_track(track, clip_slot_index=1)
        self.controller.handle(Refresh())
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )
        self.assertFalse(track.clip_slots[1].has_clip)
        self.assertEqual(track.clip_slots[1].fire_calls, [])

    def test_tick_detects_recording_context_change(self):
        song, track, _, _ = make_drum_song()
        other = FakeTrack(
            name="Other", devices=[FakeDevice(name="Synth")], clip_slots_count=1
        )
        song.tracks.append(other)
        self.make_controller(song=song)
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        song.select_track(other)
        self.tick()
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertTrue(self.surface.is_off("CAPTURE"))

    def test_recording_invalidated_mode_or_clip_stops_on_refresh(self):
        song, track, _, _ = make_drum_song()
        self.make_controller(song=song)
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        # Selected clip turns into an audio/unsupported clip.
        track.clip_slots[0].clip.is_audio_clip = True
        track.clip_slots[0].clip.is_midi_clip = False
        self.controller.handle(Refresh())
        self.assertFalse(self.controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)

    def test_live_object_pointer_identity_context_compare(self):
        class PtrObject:
            def __init__(self, ptr):
                self._live_ptr = ptr
                self.arm = False

        class SessionBackend:
            def __init__(self):
                self.track = PtrObject(101)
                self.slot = PtrObject(201)
                self.session_record = False
                self.quantization = RecordQuantization.QUARTER
                self.fired = []

            def selected_track(self):
                return self.track

            def selected_clip_slot(self):
                return self.slot

            def track_armed(self, track):
                return bool(track.arm)

            def set_track_armed_for(self, track, armed):
                track.arm = bool(armed)
                return True

            def song_recording_quantization(self):
                return self.quantization

            def set_song_recording_quantization(self, quantization):
                self.quantization = quantization
                return True

            def set_song_session_record(self, enabled):
                self.session_record = bool(enabled)
                return True

            def start_recording_into_selected_slot(
                self, record_length=BAR_BEATS
            ):
                self.fired.append(record_length)
                return True

        statuses = []
        backend = SessionBackend()
        session = RecordingSession(backend, log_message=lambda message: None)
        self.assertTrue(
            session.begin(
                TrackMode.MELODIC,
                SelectedClipState(ClipKind.EMPTY),
                statuses.append,
                record_length=4.0,
            )
        )
        # Fresh Live objects with the same _live_ptr are the same context.
        backend.track = PtrObject(101)
        backend.slot = PtrObject(201)
        self.assertFalse(session.handle_context_change(statuses.append))
        self.assertTrue(session.recording)
        # A changed track pointer stops safely and restores quantization.
        backend.track = PtrObject(102)
        self.assertTrue(session.handle_context_change(statuses.append))
        self.assertFalse(session.recording)
        self.assertFalse(backend.session_record)
        self.assertEqual(backend.quantization, RecordQuantization.QUARTER)

        # Slot pointer change also stops.
        backend = SessionBackend()
        session = RecordingSession(backend, log_message=lambda message: None)
        self.assertTrue(
            session.begin(
                TrackMode.MELODIC,
                SelectedClipState(ClipKind.EMPTY),
                statuses.append,
                record_length=4.0,
            )
        )
        backend.slot = PtrObject(202)
        self.assertTrue(session.handle_context_change(statuses.append))
        self.assertFalse(session.recording)
        self.assertFalse(backend.session_record)

    def test_external_session_record_led_tracks_song(self):
        song, track, _, _ = make_drum_song()
        self.make_controller(song=song)
        song.session_record = True
        self.tick()
        self.assertTrue(self.surface.is_bright("CAPTURE"))
        self.assertEqual(self.controller.recording, False)
        song.session_record = False
        self.tick()
        self.assertTrue(self.surface.is_off("CAPTURE"))


# ---------------------------------------------------------------------------
# Recording/queued clip guards
# ---------------------------------------------------------------------------


class RecordingClipGuardTests(RecordingPlaybackTestCase):
    def make_session_song(self, populated=(0,)):
        tracks = [
            FakeTrack(
                name="Track %d" % (index + 1),
                devices=[FakeDevice(name="Drift")],
                clip_slots_count=4,
            )
            for index in range(2)
        ]
        scenes = [FakeScene(name="Scene %d" % (i + 1)) for i in range(4)]
        song = FakeSong(tracks=tracks, scenes=scenes)
        for scene_index in populated:
            tracks[0].clip_slots[scene_index]._clip = FakeClip(
                4.0, name="Loop"
            )
        song.select_track(tracks[0])
        return song

    def test_duplicate_and_delete_refuse_recording_and_queued_clips(self):
        for flag in ("is_recording", "will_record_on_start"):
            with self.subTest(flag=flag):
                song = self.make_session_song()
                slot = song.tracks[0].clip_slots[0]
                setattr(slot, flag, True)
                self.make_controller(song=song)
                # CAPTURE + pad duplicate.
                self.press("CAPTURE")
                self.pad_press(0)
                self.pad_release(0)
                self.release("CAPTURE")
                self.assertIn(CLIP_RECORDING_MESSAGE, self.surface.statuses)
                self.assertFalse(song.tracks[0].clip_slots[1].has_clip)
                # REVERSE + pad delete.
                self.press("REVERSE")
                self.pad_press(0)
                self.pad_release(0)
                self.release("REVERSE")
                self.assertIn(CLIP_RECORDING_MESSAGE, self.surface.statuses)
                self.assertTrue(slot.has_clip)
                # A further tap does not toggle session record via the
                # consumed modifier.
                self.assertFalse(song.session_record)

    def test_page_copy_guard_refuses_recording_and_queued_clip(self):
        for flag in ("is_recording", "will_record_on_start"):
            with self.subTest(flag=flag):
                song, track, _, _ = make_melodic_song(
                    clip_length=4.0, notes=[note(60, 0.0)]
                )
                slot = track.clip_slots[0]
                setattr(slot, flag, True)
                self.make_controller(song=song)
                self.enter_steps()
                self.surface.statuses.clear()
                self.press("S1")
                self.tap("ENCODER_PUSH")
                self.release("S1")
                self.assertIn(COPY_RECORDING_MESSAGE, self.surface.statuses)
                self.assertEqual(
                    [n.start_time for n in slot.clip.notes], [0.0]
                )
                self.assertEqual(
                    self.steps.step_page, 1
                )
                self.assertTrue(
                    any(
                        message.startswith("F1HidMain:")
                        for message in self.surface.statuses
                    )
                )

    def test_page_copy_without_recording_reports_nothing_to_copy(self):
        song, track, _, _ = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()
        self.press("S1")
        self.tap("ENCODER_PUSH")
        self.release("S1")
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)

    def test_loop_length_edit_refuses_recording_and_queued_clip(self):
        for flag in ("is_recording", "will_record_on_start"):
            with self.subTest(flag=flag):
                song, track, _, _ = make_melodic_song(clip_length=4.0)
                slot = track.clip_slots[0]
                setattr(slot, flag, True)
                self.make_controller(song=song)
                self.enter_steps()
                clip = slot.clip
                self.surface.statuses.clear()
                self.press("S1")
                self.encoder(1)
                self.release("S1")
                self.assertIn(LOOP_RECORDING_MESSAGE, self.surface.statuses)
                self.assertEqual(self.steps.sequence_steps, 16)
                self.assertEqual(self.steps.working_loop_steps, 16)
                self.assertEqual(clip.loop_end, 4.0)
                self.assertEqual(clip.end_marker, 4.0)
                # Backend loop-length write is also guarded.
                self.assertFalse(
                    self.backend.set_selected_clip_loop_length(8.0)
                )
                self.assertEqual(clip.loop_end, 4.0)
                self.assertEqual(clip.end_marker, 4.0)

    def test_loop_length_edit_still_allowed_without_recording(self):
        song, track, _, _ = make_melodic_song(clip_length=4.0)
        self.make_controller(song=song)
        self.enter_steps()
        clip = track.clip_slots[0].clip
        self.press("S1")
        self.encoder(1)
        self.release("S1")
        self.assertEqual(self.steps.sequence_steps, 32)
        self.assertEqual(clip.loop_end, 8.0)
        self.assertEqual(clip.end_marker, 8.0)


# ---------------------------------------------------------------------------
# Playback / playhead / auto-follow
# ---------------------------------------------------------------------------


class PlaybackPlayheadParityTests(RecordingPlaybackTestCase):
    def start_playback(self, song, track, clip, position):
        song.is_playing = True
        track.clip_slots[0].is_playing = True
        clip.playing_position = float(position)

    def test_playhead_wraps_at_loop_length_and_uses_loop_or_start_origin(self):
        song, track, _, _ = make_melodic_song(clip_length=8.0)
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.assertEqual(self.steps.sequence_steps, 32)
        self.start_playback(song, track, clip, 0.0)
        for position, expected in (
            (0.0, 1),
            (0.25, 2),
            (4.0, 17),
            (7.75, 32),
            (8.0, 1),
            (8.25, 2),
        ):
            with self.subTest(position=position):
                clip.playing_position = position
                self.tick()
                self.assertEqual(self.steps.playhead_step, expected)

        # Looping uses Clip.loop_start as origin.
        clip.loop_start = 1.0
        clip.loop_end = 9.0
        clip.end_marker = 9.0
        self.assertEqual(clip.length, 8.0)
        for position, expected in (
            (1.0, 1),
            (1.25, 2),
            (5.0, 17),
            (8.75, 32),
            (9.0, 1),
        ):
            with self.subTest(loop_start=position):
                clip.playing_position = position
                self.tick()
                self.assertEqual(self.steps.playhead_step, expected)

        # Non-looping uses Clip.start_marker as origin.
        clip.looping = False
        clip.start_marker = 1.0
        clip.end_marker = 9.0
        clip.loop_start = 0.0
        clip.loop_end = 4.0
        self.assertEqual(clip.length, 8.0)
        clip.playing_position = 1.5
        self.tick()
        self.assertEqual(self.steps.playhead_step, 3)
        self.assertEqual(self.steps.sequence_steps, 32)

    def test_playhead_updates_on_tick_and_refresh_and_clears_on_stop(self):
        song, track, _, _ = make_melodic_song(
            clip_length=16.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.start_playback(song, track, clip, 0.0)
        self.tick()
        self.assertEqual(self.steps.playhead_step, 1)
        self.assertIn(0, self.playhead_pulse_pads())
        clip.playing_position = 4.25  # step 18 page 2
        self.controller.handle(Refresh())
        self.assertEqual(self.steps.playhead_step, 18)
        clip.playing_position = 8.25  # step 34 page 3 (64-step loop)
        self.tick()
        self.assertEqual(self.steps.playhead_step, 34)
        song.stop_playing()
        self.tick()
        self.assertIsNone(self.steps.playhead_step)
        self.assertEqual(self.playhead_pulse_pads(), set())
        self.assertNotIn(
            PadColour.STEP_PLAYHEAD,
            [self.surface.pad_colours[i] for i in range(16)],
        )
        # Stopped selected clip shows no playhead even while song plays.
        song.start_playing()
        track.clip_slots[0].is_playing = False
        self.tick()
        self.assertIsNone(self.steps.playhead_step)
        self.assertEqual(self.playhead_pulse_pads(), set())
        self.assertNotIn(
            PadColour.STEP_PLAYHEAD,
            [self.surface.pad_colours[i] for i in range(16)],
        )

    def test_auto_follow_manual_off_and_held_step_lock(self):
        song, track, _, _ = make_melodic_song(
            clip_length=16.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.tap("SIZE")
        self.assertTrue(self.steps.auto_follow)
        self.start_playback(song, track, clip, 0.0)
        self.tick()
        self.assertEqual(self.steps.step_page, 1)
        self.assertEqual(self.steps.playhead_step, 1)
        # Page transition follows the playing page.
        clip.playing_position = 4.25  # step 18 -> page 2
        self.tick()
        self.assertEqual(self.steps.step_page, 2)
        self.assertEqual(self.steps.playhead_step, 18)
        self.assertIn(1, self.playhead_pulse_pads())
        # While a step pad is held, auto-follow locks and the draft remains
        # at its original global step.
        self.tap("S2")  # manual page tap turns auto-follow off
        self.assertFalse(self.steps.auto_follow)
        self.assertEqual(self.steps.step_page, 2)
        self.tap("SIZE")  # back on
        self.assertTrue(self.steps.auto_follow)
        self.pad_press(0)  # hold step 17 on page 2
        self.assertEqual(self.steps.held_step_index, 0)
        clip.playing_position = 8.25  # step 34 -> page 3
        self.tick()
        self.assertEqual(self.steps.playhead_step, 34)
        self.assertEqual(self.steps.step_page, 2)
        self.pad_release(0)
        self.tick()
        self.assertEqual(self.steps.step_page, 3)
        # Manual page tap disables auto-follow.
        self.tap("S4")
        self.assertEqual(self.steps.step_page, 4)
        self.assertFalse(self.steps.auto_follow)
        clip.playing_position = 0.25
        self.tick()
        self.assertEqual(self.steps.playhead_step, 2)
        self.assertEqual(self.steps.step_page, 4)

    def test_playhead_clears_on_track_or_clip_change(self):
        song, track, _, _ = make_melodic_song(clip_length=8.0)
        other = FakeTrack(
            name="Other", devices=[FakeDevice(name="Synth")], clip_slots_count=2
        )
        song.tracks.append(other)
        clip = track.clip_slots[0].clip
        self.make_controller(song=song)
        self.enter_steps()
        self.start_playback(song, track, clip, 0.25)
        self.tick()
        self.assertEqual(self.steps.playhead_step, 2)
        song.select_track(other, clip_slot_index=0)
        self.controller.handle(Refresh())
        self.assertIsNone(self.steps.playhead_step)
        self.assertEqual(self.playhead_pulse_pads(), set())
        self.assertNotIn(
            PadColour.STEP_PLAYHEAD,
            [self.surface.pad_colours[i] for i in range(16)],
        )
        song.select_track(track, clip_slot_index=1)  # stopped slot
        self.controller.handle(Refresh())
        self.assertIsNone(self.steps.playhead_step)


# ---------------------------------------------------------------------------
# Clip note-field preservation
# ---------------------------------------------------------------------------


class ClipNoteFieldPreservationTests(RecordingPlaybackTestCase):
    def make_rich_clip_song(self):
        song, track, _, _ = make_melodic_song(root_note=0)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    note(
                        60,
                        0.0,
                        mute=True,
                        probability=0.5,
                        velocity_deviation=12.0,
                        release_velocity=80.0,
                    ),
                    note(
                        62,
                        0.5,
                        velocity=90,
                        mute=False,
                        probability=0.75,
                        velocity_deviation=-3.0,
                        release_velocity=40.0,
                    ),
                ]
            }
        )
        return song, track, slot

    def test_step_edit_preserves_probability_mute_deviation_release_and_ids(self):
        song, track, slot = self.make_rich_clip_song()
        clip = slot.clip
        original_first = clip.notes[0]
        original_second = clip.notes[1]
        first_id = original_first.id
        second_id = original_second.id
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)  # hold step 1
        self.knob(0, 104)  # absolute K1 position -> velocity 104
        self.assertEqual(self.steps.held_step_notes[0].velocity, 104)
        self.pad_release(0)
        first = clip.notes[0]
        self.assertEqual(first.velocity, 104)
        self.assertEqual(first.id, first_id)
        self.assertTrue(first.mute)
        self.assertAlmostEqual(first.probability, 0.5)
        self.assertAlmostEqual(first.velocity_deviation, 12.0)
        self.assertAlmostEqual(first.release_velocity, 80.0)
        # Untouched second note retains every field.
        second = clip.notes[1]
        self.assertEqual(second.id, second_id)
        self.assertEqual(second.velocity, 90)
        self.assertAlmostEqual(second.probability, 0.75)
        self.assertAlmostEqual(second.velocity_deviation, -3.0)
        self.assertAlmostEqual(second.release_velocity, 40.0)

        # Pitch edit via encoder also preserves non-F1 fields and note id.
        self.pad_press(0)
        self.encoder(1)  # C -> D
        self.pad_release(0)
        first = next(n for n in clip.notes if n.id == first_id)
        self.assertEqual(first.pitch, 62)
        self.assertTrue(first.mute)
        self.assertAlmostEqual(first.probability, 0.5)
        self.assertAlmostEqual(first.velocity_deviation, 12.0)
        self.assertAlmostEqual(first.release_velocity, 80.0)

    def test_long_note_occupied_start_preserves_non_f1_fields(self):
        song, track, _, _ = make_melodic_song()
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        clip = slot.clip
        clip.add_new_notes(
            {
                "notes": [
                    note(
                        60,
                        0.0,
                        velocity=77,
                        mute=True,
                        probability=0.5,
                        velocity_deviation=5.0,
                        release_velocity=99.0,
                    ),
                    note(
                        64,
                        0.25,
                        velocity=88,
                        mute=False,
                        probability=0.25,
                        velocity_deviation=1.0,
                        release_velocity=30.0,
                    ),
                    note(67, 0.5),
                ]
            }
        )
        start_id = clip.notes[0].id
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.pad_press(2)
        self.assertEqual(self.steps.long_note_range.length_steps, 3)
        self.pad_release(2)
        self.pad_release(0)
        self.assertEqual(len(clip.notes), 1)
        kept = clip.notes[0]
        self.assertEqual(kept.id, start_id)
        self.assertEqual(kept.pitch, 60)
        self.assertAlmostEqual(kept.start_time, 0.0)
        self.assertAlmostEqual(kept.duration, 0.75)
        self.assertEqual(kept.velocity, 77)
        self.assertTrue(kept.mute)
        self.assertAlmostEqual(kept.probability, 0.5)
        self.assertAlmostEqual(kept.velocity_deviation, 5.0)
        self.assertAlmostEqual(kept.release_velocity, 99.0)

    def test_backend_update_preserves_non_f1_fields_when_omitted(self):
        song, track, slot = self.make_rich_clip_song()
        clip = slot.clip
        first_id = clip.notes[0].id
        backend = LomLiveBackend(song)
        self.make_controller(song=song, backend=backend)
        self.assertTrue(
            backend.update_clip_notes(
                [
                    ClipNoteUpdate(
                        note_id=first_id,
                        original_pitch=60,
                        original_start_time=0.0,
                        velocity=77,
                    )
                ],
                0.01,
            )
        )
        first = next(n for n in clip.notes if n.id == first_id)
        self.assertEqual(first.velocity, 77)
        self.assertAlmostEqual(first.probability, 0.5)
        self.assertTrue(first.mute)
        self.assertAlmostEqual(first.velocity_deviation, 12.0)
        self.assertAlmostEqual(first.release_velocity, 80.0)

    def test_page_copy_preserves_non_f1_note_fields(self):
        song, track, _, _ = make_melodic_song(clip_length=4.0)
        slot = track.clip_slots[0]
        clip = slot.clip
        clip.add_new_notes(
            {
                "notes": [
                    note(
                        60,
                        0.0,
                        mute=True,
                        probability=0.4,
                        velocity_deviation=9.0,
                        release_velocity=70.0,
                    ),
                    note(
                        64,
                        1.0,
                        velocity=88,
                        mute=False,
                        probability=0.7,
                        velocity_deviation=-2.0,
                        release_velocity=35.0,
                    ),
                ]
            }
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.press("S1")
        self.encoder(1)  # extend to 32 steps (pending copy P1 -> P2)
        self.release("S1")
        self.assertEqual(self.steps.sequence_steps, 32)
        self.press("S1")
        self.tap("ENCODER_PUSH")
        self.release("S1")
        self.assertIn("F1: Copied P1 into P2", self.surface.statuses)
        copied = sorted(clip.notes, key=lambda item: item.start_time)
        self.assertEqual(len(copied), 4)
        source = [item for item in copied if item.start_time < 4.0]
        target = [item for item in copied if item.start_time >= 4.0]
        self.assertEqual(
            [(item.pitch, round(item.start_time, 3)) for item in target],
            [(60, 4.0), (64, 5.0)],
        )
        for original, copy in ((source[0], target[0]), (source[1], target[1])):
            self.assertEqual(copy.mute, original.mute)
            self.assertAlmostEqual(copy.probability, original.probability)
            self.assertAlmostEqual(
                copy.velocity_deviation, original.velocity_deviation
            )
            self.assertAlmostEqual(
                copy.release_velocity, original.release_velocity
            )
        self.assertTrue(target[0].mute)
        self.assertAlmostEqual(target[0].probability, 0.4)
        self.assertAlmostEqual(target[0].velocity_deviation, 9.0)
        self.assertAlmostEqual(target[0].release_velocity, 70.0)
        self.assertAlmostEqual(target[1].probability, 0.7)
        self.assertAlmostEqual(target[1].velocity_deviation, -2.0)
        self.assertAlmostEqual(target[1].release_velocity, 35.0)

    def test_duplicate_session_clip_preserves_note_fields(self):
        # Build a scene-backed session song with two slots.
        track = FakeTrack(
            name="Track 1",
            devices=[FakeDevice(name="Drift")],
            clip_slots_count=2,
        )
        song = FakeSong(
            tracks=[track],
            scenes=[FakeScene(name="Scene 1"), FakeScene(name="Scene 2")],
        )
        song.select_track(track)
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.add_new_notes(
            {
                "notes": [
                    note(
                        60,
                        0.0,
                        mute=True,
                        probability=0.4,
                        velocity_deviation=9.0,
                        release_velocity=70.0,
                    )
                ]
            }
        )
        self.make_controller(song=song)
        self.press("CAPTURE")
        self.pad_press(0)
        self.pad_release(0)
        self.release("CAPTURE")
        target = track.clip_slots[1]
        self.assertTrue(target.has_clip)
        copied = target.clip.notes[0]
        self.assertEqual(copied.pitch, 60)
        self.assertTrue(copied.mute)
        self.assertAlmostEqual(copied.probability, 0.4)
        self.assertAlmostEqual(copied.velocity_deviation, 9.0)
        self.assertAlmostEqual(copied.release_velocity, 70.0)


# ---------------------------------------------------------------------------
# F1Bridge parity (controller + shell)
# ---------------------------------------------------------------------------


class F1BridgeParityTests(RecordingPlaybackTestCase):
    def test_audition_notes_and_recording_notes_use_discovered_bridge(self):
        song, track, _, _ = make_melodic_song(root_note=0)
        self.make_controller(song=song)
        self.enter_keys()
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(song.session_record)
        self.bridge.events.clear()
        hardware_index = keys_pad_index(0)
        self.pad_press(hardware_index)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])
        self.pad_release(hardware_index)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 100, 0), ("off", 60, 0)],
        )
        # Encoder push auditions the active selection as a short note.
        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events,
            [("short", 60, 100, 0, 0.25)],
        )
        # Chords send all chord tones on press and off on release.
        self.tap("TYPE")
        self.bridge.events.clear()
        self.pad_press(hardware_index)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 100, 0), ("on", 64, 100, 0), ("on", 67, 100, 0)],
        )
        self.pad_release(hardware_index)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
                ("off", 60, 0),
                ("off", 64, 0),
                ("off", 67, 0),
            ],
        )
        self.assertTrue(self.controller.recording)
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)

    def test_missing_bridge_reports_code_90_for_audition_and_record(self):
        song, track, _, _ = make_melodic_song()
        self.make_controller(song=song, with_bridge=False)
        self.enter_keys()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.logs)
        self.tick(2.5)
        self.assertEqual(self.controller.display_value, ERROR_CODE_BRIDGE)
        # Recording still starts safely while bridge is missing.
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(track.arm)
        self.assertTrue(song.session_record)
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.surface.statuses)
        # Missing bridge audition still reports code 90 and sends nothing.
        self.logs.clear()
        self.surface.statuses.clear()
        self.pad_tap(keys_pad_index(0))
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.logs)
        self.tap("CAPTURE")
        self.assertFalse(self.controller.recording)

    def test_unavailable_bridge_property_or_callable_is_silent(self):
        class UnavailablePropertyBridge:
            def __init__(self, available):
                self.available = available

            @property
            def is_available(self):
                return self.available

            def send_note_on(self, *args, **kwargs):
                raise AssertionError("unavailable bridge must not sound")

            def send_note_off(self, *args, **kwargs):
                raise AssertionError("unavailable bridge must not sound")

        song, track, _, _ = make_melodic_song()
        self.make_controller(song=song)
        self.controller.set_bridge(UnavailablePropertyBridge(False))
        self.assertFalse(self.controller.bridge_available)
        self.enter_keys()
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.last_status(), MISSING_BRIDGE_MESSAGE)
        property_bridge = UnavailablePropertyBridge(True)
        self.controller.set_bridge(property_bridge)
        self.assertTrue(self.controller.bridge_available)
        self.controller.set_bridge(FakeNoteBridge())
        self.assertTrue(self.controller.bridge_available)

    def test_undo_failure_reports_error_code_and_clears(self):
        class FailingUndoBackend(LomLiveBackend):
            def undo(self):
                return False

        song, track, _, _ = make_drum_song()
        self.make_controller(song=song, backend=FailingUndoBackend(song))
        self.clock.advance(2.1)
        self.controller.tick()
        self.tap("REVERSE")
        self.assertIn(UNDO_FAILED_MESSAGE, self.surface.statuses)
        self.assertEqual(self.controller.display_value, ERROR_CODE_ACTION)
        self.tap("QUANT")
        self.assertEqual(
            self.controller.display_value,
            RECORD_QUANTIZATION_DISPLAY_CODES[
                RecordQuantization.SIXTEENTH_TRIPLET
            ],
        )


class F1BridgeShellParityTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        import F1Bridge
        import F1HidMain
        from F1Bridge import bridge as bridge_module
        from F1HidMain import main as main_module

        self.bridge_module = bridge_module
        self.main_module = main_module
        self._original_bridge_helper = bridge_module.HelperMidiOutput
        self._original_hid_helper = main_module.F1HidHelper
        bridge_module.HelperMidiOutput = None
        FakeSpawnedHelper.instances = []
        main_module.F1HidHelper = FakeSpawnedHelper
        self.addCleanup(
            setattr,
            bridge_module,
            "HelperMidiOutput",
            self._original_bridge_helper,
        )
        self.addCleanup(
            setattr,
            main_module,
            "F1HidHelper",
            self._original_hid_helper,
        )
        self.create_main = F1HidMain.create_instance
        self.create_bridge = F1Bridge.create_instance
        self.create_fake_surface = None
        self.track = FakeTrack(
            name="Synth",
            devices=[FakeDevice(name="Drift")],
            clip_slots_count=2,
        )
        self.other_track = FakeTrack(
            name="Other",
            devices=[FakeDevice(name="Drift")],
            clip_slots_count=2,
        )
        self.song = FakeSong(
            tracks=[self.track, self.other_track], root_note=0
        )
        self.song.select_track(self.track)
        self.c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)

    def _create(self, with_bridge=True):
        bridge = None
        if with_bridge:
            bridge = self.create_bridge(self.bridge_c_instance)
        main = self.create_main(self.c_instance)
        main._settings.set("VEL", 0)
        return main, bridge

    def _send(self, main, cc, value=127):
        find_control(main, cc).receive_value(value)

    def _tap(self, main, cc):
        self._send(main, cc, 127)
        self._send(main, cc, 0)

    def _enter_sequencer(self, main):
        self._send(main, control_map.SHIFT_CC, 127)
        pad = find_control(main, control_map.PAD_CCS[3])
        pad.receive_value(127)
        pad.receive_value(0)
        self._send(main, control_map.SHIFT_CC, 0)

    def _enter_steps(self, main):
        self._enter_sequencer(main)
        self._tap(main, control_map.BROWSE_CC)

    def test_missing_bridge_logs_status_without_stopping_script(self):
        main, _ = self._create(with_bridge=False)
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.c_instance.logs)
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.c_instance.messages)
        self.assertFalse(main._controller.bridge_available)
        self._tap(main, control_map.SYNC_CC)
        self.assertTrue(self.song.is_playing)
        main.disconnect()

    def test_late_bridge_discovery_and_rediscovery_after_disconnect(self):
        main, _ = self._create(with_bridge=False)
        self.assertFalse(main._controller.bridge_available)
        bridge_one = self.create_bridge(self.bridge_c_instance)
        self._tap(main, control_map.SYNC_CC)
        self.assertIs(main._controller._bridge, bridge_one)
        self.assertTrue(main._controller.bridge_available)
        bridge_one.disconnect()
        self._tap(main, control_map.SYNC_CC)
        self.assertFalse(main._controller.bridge_available)
        bridge_two = self.create_bridge(self.bridge_c_instance)
        self._tap(main, control_map.SYNC_CC)
        self.assertIs(main._controller._bridge, bridge_two)
        self.assertTrue(main._controller.bridge_available)
        main.disconnect()

    def test_shell_recording_notes_route_through_f1bridge(self):
        main, bridge = self._create()
        self._enter_sequencer(main)
        self.bridge_c_instance.sent_midi.clear()
        self._tap(main, control_map.CAPTURE_CC)
        self.assertTrue(self.song.session_record)
        self.assertTrue(self.track.arm)
        self.assertTrue(self.track.clip_slots[0].has_clip)
        hardware_pad_cc = control_map.PAD_CCS[keys_pad_index(0)]
        self._send(main, hardware_pad_cc, 127)
        self.assertIn((0x90, 60, 100), self.bridge_c_instance.sent_midi)
        self._send(main, hardware_pad_cc, 0)
        self.assertIn((0x80, 60, 0), self.bridge_c_instance.sent_midi)
        self._tap(main, control_map.CAPTURE_CC)
        self.assertFalse(self.song.session_record)
        main.disconnect()

    def test_shell_track_and_clip_context_changes_stop_recording(self):
        self.song.midi_recording_quantization = RecordingQuantization.QUARTER
        main, _ = self._create()
        self._tap(main, control_map.CAPTURE_CC)
        self.assertTrue(self.song.session_record)
        self.assertTrue(self.track.arm)
        self.song.select_track(self.other_track)
        main._on_selected_track_changed()
        self.assertFalse(self.song.session_record)
        self.assertFalse(self.track.arm)
        self.assertEqual(
            self.song.midi_recording_quantization,
            RecordingQuantization.QUARTER,
        )

        # Clip-slot change fires the highlighted-slot view listener.
        self.song.select_track(self.track, clip_slot_index=0)
        main._on_selected_track_changed()
        self._tap(main, control_map.CAPTURE_CC)
        self.assertTrue(self.song.session_record)
        self.song.select_track(self.track, clip_slot_index=1)
        self.assertFalse(self.song.session_record)
        self.assertFalse(self.track.arm)
        main.disconnect()

    def test_shell_song_time_listener_updates_playhead(self):
        main, _ = self._create()
        self._enter_steps(main)
        slot = self.track.clip_slots[0]
        slot.create_clip(8.0)
        helper = FakeSpawnedHelper.instances[-1]
        helper.lines.clear()
        self.song.start_playing()
        slot.is_playing = True
        slot.clip.playing_position = 0.25
        self.song.current_song_time = 0.25
        # The playhead reaches the helper as a scheduled pulse (60 Hz
        # clock), not as a Python base-frame pad write.
        self.assertTrue(
            any(
                line.startswith("pulse 1 ")
                and line.endswith(" 127 127 0")
                for line in helper.lines
            ),
            helper.lines,
        )
        playhead_rgb = STEP_PLAYHEAD_RGB
        self.assertEqual(playhead_rgb, (127, 127, 0))
        main.disconnect()

    def test_shell_song_time_listener_clears_playhead_and_steps_grid(self):
        main, _ = self._create()
        self._enter_steps(main)
        slot = self.track.clip_slots[0]
        slot.create_clip(8.0)
        slot.is_playing = True
        slot.clip.playing_position = 0.0
        self.song.start_playing()
        self.song.current_song_time = 0.0
        steps = main._controller._handlers["SEQUENCER"]._steps
        self.assertEqual(steps.playhead_step, 1)
        helper = FakeSpawnedHelper.instances[-1]
        helper.lines.clear()
        self.song.stop_playing()
        self.song.current_song_time = 0.25
        self.assertIsNone(steps.playhead_step)
        self.assertNotIn("pad 0 127 127 0", helper.lines)
        self.assertFalse(
            any(
                line.startswith("pulse 0 ")
                and line.endswith(" 127 127 0")
                for line in helper.lines
            )
        )
        main.disconnect()


if __name__ == "__main__":
    unittest.main()
