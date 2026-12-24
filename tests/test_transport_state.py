import unittest

from F1Main import control_map
from F1Main.backend import ClipKind, TrackMode
from F1Main.controller import (
    AUDIO_CLIP_MESSAGE,
    EMPTY_DRUM_PAD_MESSAGE,
    MISSING_BRIDGE_MESSAGE,
    MODIFIER_UNAVAILABLE_MESSAGE,
    NO_ACTIVE_SELECTION_MESSAGE,
    NO_CONTEXT_DEVICE_MESSAGE,
    NO_TRACK_MODE_MESSAGE,
    NON_MIDI_CLIP_MESSAGE,
    RECORD_STEPS_MODE_MESSAGE,
    STEP_EDIT_FAILED_MESSAGE,
    STEP_PARAMETER_NO_TARGET_MESSAGE,
    TRANSPORT_FAILED_MESSAGE,
    TYPE_UNAVAILABLE_MESSAGE,
    UNDO_FAILED_MESSAGE,
    MelodicPickerMode,
    PadMode,
    SequencerController,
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
from F1Main.midi_translation import translate_cc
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
    FakeDeviceParameter,
    FakeLomBackend,
    FakeSong,
    FakeTrack,
    RecordingQuantization,
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import (
    FakeClock,
    build_controller,
    drum_song,
    make_device,
    melodic_device_song,
)

install_fake_framework()


def seed_notes(track, slot_index, notes):
    slot = track.clip_slots[slot_index]
    if not slot.has_clip:
        slot.create_clip(4.0)
    slot.clip.add_new_notes({"notes": list(notes)})
    return slot


class BackendTransportUndoTests(unittest.TestCase):
    def test_backend_delegates_transport_undo_and_undo_steps(self):
        song = FakeSong()
        backend = FakeLomBackend(song)

        self.assertFalse(backend.song_is_playing())
        self.assertTrue(backend.start_playing())
        self.assertTrue(song.is_playing)
        self.assertTrue(backend.song_is_playing())
        self.assertTrue(backend.stop_playing())
        self.assertFalse(song.is_playing)

        self.assertTrue(backend.begin_undo_step())
        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertTrue(backend.end_undo_step())
        self.assertEqual(song.end_undo_step_calls, 1)

        self.assertTrue(backend.undo())
        self.assertEqual(song.undo_calls, 1)

    def test_backend_transport_and_undo_fail_safely(self):
        song = FakeSong()

        def boom(*args, **kwargs):
            raise RuntimeError("song gone")

        song.start_playing = boom
        song.stop_playing = boom
        song.undo = boom
        song.begin_undo_step = boom
        song.end_undo_step = boom
        backend = FakeLomBackend(song)

        self.assertFalse(backend.start_playing())
        self.assertFalse(backend.stop_playing())
        self.assertFalse(backend.undo())
        self.assertFalse(backend.begin_undo_step())
        self.assertFalse(backend.end_undo_step())


class SyncTransportTests(unittest.TestCase):
    def test_sync_toggles_play_stop_and_updates_led(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())

        self.assertFalse(song.is_playing)
        self.assertEqual(controller.button_led("SYNC"), LedState.OFF)
        self.assertEqual(surface.button_leds["SYNC"], LedState.OFF)

        controller.handle(ButtonPress(name="SYNC"))

        self.assertTrue(song.is_playing)
        self.assertEqual(controller.button_led("SYNC"), LedState.BRIGHT)
        self.assertEqual(surface.button_leds["SYNC"], LedState.BRIGHT)

        controller.handle(ButtonPress(name="SYNC"))

        self.assertFalse(song.is_playing)
        self.assertEqual(controller.button_led("SYNC"), LedState.OFF)
        self.assertEqual(surface.button_leds["SYNC"], LedState.OFF)

    def test_sync_led_follows_external_transport_on_tick_and_refresh(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())

        song.start_playing()
        controller.tick()
        self.assertEqual(controller.button_led("SYNC"), LedState.BRIGHT)
        self.assertEqual(surface.button_leds["SYNC"], LedState.BRIGHT)

        song.stop_playing()
        controller.tick()
        self.assertEqual(controller.button_led("SYNC"), LedState.OFF)
        self.assertEqual(surface.button_leds["SYNC"], LedState.OFF)

        song.start_playing()
        controller.handle(Refresh())
        self.assertEqual(controller.button_led("SYNC"), LedState.BRIGHT)

        song.stop_playing()
        controller.handle(Refresh())
        self.assertEqual(controller.button_led("SYNC"), LedState.OFF)

    def test_sync_failure_is_safe_and_reports_status(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())

        def boom():
            raise RuntimeError("transport unavailable")

        backend.start_playing = boom
        controller.handle(ButtonPress(name="SYNC"))

        self.assertFalse(song.is_playing)
        self.assertEqual(controller.button_led("SYNC"), LedState.OFF)
        self.assertIn(TRANSPORT_FAILED_MESSAGE, logs)
        self.assertIn(TRANSPORT_FAILED_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, TRANSPORT_FAILED_MESSAGE)


class ReverseUndoTests(unittest.TestCase):
    def test_reverse_calls_song_undo_and_refreshes_clip_feedback(self):
        song, track = drum_song(populated=(36,))
        seed_notes(
            track,
            0,
            [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}],
        )
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

        slot = track.clip_slots[0]

        def undo_action():
            slot.clip.notes.clear()

        song.push_undo(undo_action)
        controller.handle(ButtonPress(name="REVERSE"))

        self.assertEqual(song.undo_calls, 1)
        self.assertEqual(slot.clip.notes, [])
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)

    def test_reverse_failure_is_safe_and_reports_status(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())

        def boom():
            raise RuntimeError("undo unavailable")

        backend.undo = boom
        controller.handle(ButtonPress(name="REVERSE"))

        self.assertIn(UNDO_FAILED_MESSAGE, logs)
        self.assertIn(UNDO_FAILED_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, UNDO_FAILED_MESSAGE)


class UndoGroupingTests(unittest.TestCase):
    def test_first_on_step_wraps_clip_creation_and_note_add_in_one_group(self):
        song, track = drum_song(populated=(36,))
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        song.clear_undo_log()
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=0))
        self.assertEqual(song.undo_groups, [])
        controller.handle(PadRelease(index=0))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            song.undo_groups[0].mutations,
            [("create_clip", 4.0), ("add_notes", (36,))],
        )
        self.assertEqual(song.ungrouped_mutations, [])

    def test_existing_clip_step_on_is_one_group(self):
        song, track = drum_song(populated=(36,))
        seed_notes(track, 0, [])
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        song.clear_undo_log()
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=1))
        self.assertEqual(song.undo_groups, [])
        controller.handle(PadRelease(index=1))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(
            [group.mutations for group in song.undo_groups],
            [[("add_notes", (36,))]],
        )
        self.assertEqual(song.ungrouped_mutations, [])

    def test_step_off_removal_is_one_group(self):
        song, track = drum_song(populated=(36,))
        seed_notes(
            track,
            0,
            [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}],
        )
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        song.clear_undo_log()
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=0))
        self.assertEqual(
            [(n.pitch, n.start_time) for n in track.clip_slots[0].clip.notes],
            [(36, 0.0)],
        )
        controller.handle(PadRelease(index=0))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(
            song.undo_groups[0].mutations,
            [("remove_notes", (36,))],
        )
        self.assertEqual(song.ungrouped_mutations, [])

    def test_chord_step_on_and_off_each_use_one_group_with_all_tones(self):
        song, track, device = melodic_device_song()
        seed_notes(track, 0, [])
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(ButtonPress(name="BROWSE"))
        song.clear_undo_log()

        controller.handle(PadPress(index=0))
        self.assertEqual(song.undo_groups, [])
        controller.handle(PadRelease(index=0))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(
            song.undo_groups[0].mutations,
            [("add_notes", (60, 64, 67))],
        )

        song.clear_undo_log()
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(len(song.undo_groups), 1)
        removed_pitches = tuple(
            pitch
            for kind, payload in song.undo_groups[0].mutations
            if kind == "remove_notes"
            for pitch in payload
        )
        self.assertEqual(kind_set(song.undo_groups[0].mutations), {"remove_notes"})
        self.assertEqual(removed_pitches, (60, 64, 67))
        self.assertEqual(song.ungrouped_mutations, [])

    def test_parameter_edit_creates_one_group_per_hold(self):
        song, track = drum_song(populated=(36,))
        seed_notes(
            track,
            0,
            [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}],
        )
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        song.clear_undo_log()

        controller.handle(EncoderDelta(delta=1))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(song.undo_groups, [])
        self.assertEqual(
            [n.velocity for n in controller.held_step_notes], [102]
        )
        self.assertEqual(
            [n.velocity for n in track.clip_slots[0].clip.notes], [100]
        )
        controller.handle(PadRelease(index=0))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(len(song.undo_groups), 1)
        group = song.undo_groups[0]
        self.assertEqual(len(group.mutations), 1)
        kind, payload = group.mutations[0]
        self.assertEqual(kind, "update_notes")
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0][1], 36)
        self.assertEqual(payload[0][2], 0.0)
        self.assertEqual(payload[0][3], 0.25)
        self.assertEqual(payload[0][4], 102)
        self.assertEqual(song.ungrouped_mutations, [])

    def test_chord_pitch_edit_updates_all_tones_in_one_group(self):
        song, track, device = melodic_device_song()
        seed_notes(
            track,
            0,
            [
                {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 64, "start_time": 0.0, "duration": 0.25, "velocity": 100},
                {"pitch": 67, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            ],
        )
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        self.assertEqual(controller.armed_step_parameter.value, "pitch")
        song.clear_undo_log()

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(song.undo_groups, [])
        self.assertEqual(
            tuple(n.pitch for n in controller.held_step_notes),
            (62, 65, 69),
        )
        self.assertEqual(
            tuple(n.pitch for n in track.clip_slots[0].clip.notes),
            (60, 64, 67),
        )
        controller.handle(PadRelease(index=0))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(len(song.undo_groups), 1)
        kind, payload = song.undo_groups[0].mutations[0]
        self.assertEqual(kind, "update_notes")
        self.assertEqual(
            tuple(entry[1] for entry in payload),
            (62, 65, 69),
        )

    def test_no_target_parameter_edit_does_not_open_group_or_change_display(self):
        song, track = drum_song(populated=())
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))  # no active selection target
        display_before = controller.display_value
        song.clear_undo_log()

        controller.handle(EncoderDelta(delta=1))

        self.assertEqual(song.undo_groups, [])
        self.assertEqual(song.begin_undo_step_calls, 0)
        self.assertEqual(controller.display_value, display_before)
        self.assertIn(STEP_PARAMETER_NO_TARGET_MESSAGE, logs)
        self.assertIn(STEP_PARAMETER_NO_TARGET_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, STEP_PARAMETER_NO_TARGET_MESSAGE)

    def test_existing_on_step_edit_updates_notes_in_one_group(self):
        song, track = drum_song(populated=(36,))
        seed_notes(
            track,
            0,
            [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}],
        )
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        self.assertEqual(len(track.clip_slots[0].clip.notes), 1)
        song.clear_undo_log()

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(song.undo_groups, [])
        self.assertEqual(
            [n.velocity for n in controller.held_step_notes], [101]
        )
        self.assertEqual(
            [n.velocity for n in track.clip_slots[0].clip.notes], [100]
        )
        self.assertEqual(controller.display_value, 101)
        controller.handle(PadRelease(index=0))

        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(len(song.undo_groups[0].mutations), 1)
        kind, payload = song.undo_groups[0].mutations[0]
        self.assertEqual(kind, "update_notes")
        self.assertEqual(
            [(entry[1], entry[4]) for entry in payload], [(36, 101)]
        )
        self.assertEqual(song.ungrouped_mutations, [])
        updated = track.clip_slots[0].clip.notes
        self.assertEqual(
            [(n.pitch, n.velocity) for n in updated], [(36, 101)]
        )
        self.assertEqual(len(track.clip_slots[0].clip.notes), 1)

    def test_failed_parameter_update_still_closes_group_and_reports(self):
        song, track = drum_song(populated=(36,))
        seed_notes(
            track,
            0,
            [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}],
        )
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))
        song.clear_undo_log()

        def boom(updates, tolerance):
            raise RuntimeError("update failed")

        backend.update_clip_notes = boom
        controller.handle(PadRelease(index=0))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            [n.velocity for n in track.clip_slots[0].clip.notes], [100]
        )
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, logs)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)

    def test_failed_note_add_after_clip_creation_still_closes_group(self):
        song, track = drum_song(populated=(36,))
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        song.clear_undo_log()

        def boom(notes):
            raise RuntimeError("add failed")

        backend.add_clip_notes = boom
        controller.handle(PadPress(index=0))
        self.assertEqual(song.undo_groups, [])
        controller.handle(PadRelease(index=0))

        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        self.assertEqual(
            song.undo_groups[0].mutations,
            [("create_clip", 4.0)],
        )
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, logs)
        self.assertIn(STEP_EDIT_FAILED_MESSAGE, surface.status_messages)

    def test_audio_clip_and_missing_selection_do_not_open_undo_groups(self):
        song, track = drum_song(populated=(36,))
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.is_audio_clip = True
        slot.clip.is_midi_clip = False
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        song.clear_undo_log()

        controller.handle(PadPress(index=0))

        self.assertEqual(song.begin_undo_step_calls, 0)
        self.assertEqual(song.undo_groups, [])
        self.assertIn(AUDIO_CLIP_MESSAGE, surface.status_messages)


def kind_set(mutations):
    return {kind for kind, _payload in mutations}


class StateResetTests(unittest.TestCase):
    def test_selected_track_change_resets_mode_selection_context_and_pads(self):
        pad_device = make_device("PadDevice", 16, value=0.5)
        rack = make_drum_rack((36, 40))
        for pad in rack.drum_pads:
            if pad.note in (36, 40):
                pad.chains[0].devices = [pad_device]
        drum_track = FakeTrack(name="Drums", devices=[rack])
        device = make_device("SynthDevice", 16, value=0.5)
        melodic_track = FakeTrack(name="Synth", devices=[device])
        melodic_track.view.selected_device = device
        song = FakeSong(tracks=[drum_track, melodic_track], root_note=0)
        song.select_track(drum_track)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())

        controller.handle(PadPress(index=4))  # select higher drum pad 40
        self.assertEqual(controller.active_selection.notes, (40,))
        controller.handle(PadRelease(index=4))

        song.select_track(melodic_track)
        controller.handle(Refresh())

        self.assertEqual(controller.track_mode, TrackMode.MELODIC)
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertIs(backend.selected_device(), device)
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.DIM_BLUE)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_FUCHSIA)

    def test_track_change_to_audio_or_empty_track_is_safe_and_reports(self):
        audio_track = FakeTrack(
            name="Audio", has_midi_input=False, clip_slots_count=1
        )
        empty_midi = FakeTrack(name="Empty MIDI", devices=[], clip_slots_count=1)
        song = FakeSong(tracks=[audio_track, empty_midi])
        song.select_track(audio_track)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())

        self.assertEqual(controller.track_mode, TrackMode.NONE)
        self.assertIsNone(controller.active_selection)
        self.assertIn(NO_TRACK_MODE_MESSAGE, logs)
        self.assertIn(NO_TRACK_MODE_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, NO_TRACK_MODE_MESSAGE)

        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.status_message, NO_TRACK_MODE_MESSAGE)

        song.select_track(empty_midi)
        controller.handle(Refresh())
        self.assertEqual(controller.track_mode, TrackMode.NONE)
        self.assertIsNone(controller.active_selection)
        self.assertTrue(
            all(controller.pad_colour(i) == PadColour.OFF for i in range(16))
        )
        self.assertIn(NO_TRACK_MODE_MESSAGE, logs)

    def test_held_step_and_playhead_clear_across_track_change(self):
        song, track = drum_song(populated=(36, 38))
        other = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song.tracks.append(other)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        self.assertEqual(controller.held_step_index, 0)

        song.select_track(other)
        controller.handle(Refresh())

        self.assertIsNone(controller.held_step_index)
        self.assertIsNone(controller.playhead_step)
        self.assertEqual(controller.track_mode, TrackMode.MELODIC)
        self.assertEqual(controller.active_selection.notes, (60,))

    def test_track_type_change_on_same_track_re_evaluates_mode(self):
        track = FakeTrack(
            name="Mixed",
            devices=[FakeDevice(name="Drift")],
            clip_slots_count=1,
        )
        song = FakeSong(tracks=[track], root_note=0)
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        self.assertEqual(controller.track_mode, TrackMode.MELODIC)
        self.assertEqual(controller.active_selection.notes, (60,))

        rack = make_drum_rack((40, 42))
        track.devices.append(rack)
        controller.handle(Refresh())

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        # Default drum selection is always C1 (note 36), even when empty.
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.active_selection.pad_index, 0)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_BLUE)

        track.devices.remove(rack)
        controller.handle(Refresh())
        self.assertEqual(controller.track_mode, TrackMode.MELODIC)
        self.assertEqual(controller.active_selection.notes, (60,))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)
    def test_tick_detects_track_type_change_without_refresh(self):
        track = FakeTrack(
            name="Mixed",
            devices=[FakeDevice(name="Drift")],
            clip_slots_count=2,
        )
        song = FakeSong(tracks=[track], root_note=0)
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        self.assertEqual(controller.track_mode, TrackMode.MELODIC)

        rack = make_drum_rack((40, 42))
        track.devices.append(rack)
        controller.tick()

        self.assertEqual(controller.track_mode, TrackMode.DRUM)
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())
        self.assertEqual(controller.pad_colour(4), PadColour.DIM_BLUE)
    def test_track_change_clears_pending_transient_while_playing(self):
        clock = FakeClock()
        song, track = drum_song(populated=(36,))
        seed_notes(
            track,
            0,
            [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}],
        )
        other = FakeTrack(name="Synth", devices=[FakeDevice(name="Drift")])
        song.tracks.append(other)
        controller, surface, logs, backend = build_controller(
            song, bridge=FakeNoteBridge(), clock=clock
        )
        slot = track.clip_slots[0]
        song.start_playing()
        slot.is_playing = True
        slot.clip.playing_position = 0.0
        controller.handle(ButtonPress(name="BROWSE"))
        controller.tick()
        self.assertIsNone(controller.display_value)

        controller.handle(ButtonPress(name="SIZE"))
        self.assertEqual(controller.display_value, 2)
        song.select_track(other)
        controller.handle(Refresh())

        # Playing no longer drives the display; after the transient clears the
        # display settles on the new context (melodic default degree 1).
        self.assertEqual(controller.display_value, 1)

    def test_melodic_track_change_in_chords_submode_selects_degree_one(self):
        first_device = make_device("SynthA", 16)
        first_track = FakeTrack(name="Synth A", devices=[first_device])
        first_track.view.selected_device = first_device
        second_device = make_device("SynthB", 16)
        second_track = FakeTrack(name="Synth B", devices=[second_device])
        second_track.view.selected_device = second_device
        song = FakeSong(
            tracks=[first_track, second_track],
            root_note=0,
        )
        first_track.clip_slots[0]._clip = FakeClip(
            4.0, song=song, scale_name="Major", root_note=0
        )
        second_track.clip_slots[0]._clip = FakeClip(
            4.0, song=song, scale_name="Major", root_note=2
        )
        song.select_track(first_track)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        controller.handle(PadPress(index=2))
        self.assertEqual(controller.active_selection.pad_index, 2)
        controller.handle(PadRelease(index=2))

        song.select_track(second_track)
        controller.handle(Refresh())

        self.assertEqual(controller.track_mode, TrackMode.MELODIC)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.CHORDS)
        self.assertEqual(controller.active_selection.notes, (62, 66, 69))
        self.assertEqual(controller.active_selection.pad_index, 0)

    def test_selected_clip_slot_change_refreshes_grid_keeps_selection_and_clears_held_step(self):
        pad_device = make_device("PadDevice", 16)
        rack = make_drum_rack((36, 38))
        for pad in rack.drum_pads:
            if pad.note in (36, 38):
                pad.chains[0].devices = [pad_device]
        track = FakeTrack(
            name="Drums",
            devices=[rack],
            clip_slots_count=2,
        )
        seed_notes(
            track,
            0,
            [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}],
        )
        seed_notes(
            track,
            1,
            [{"pitch": 38, "start_time": 0.25, "duration": 0.25, "velocity": 100}],
        )
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(EncoderDelta(delta=2))  # active voice 38
        self.assertEqual(controller.active_selection.notes, (38,))
        self.assertEqual(controller.pad_colour(0), PadColour.DIM_GREEN)
        self.assertEqual(controller.pad_colour(1), PadColour.OFF)
        controller.handle(ButtonPress(name="BROWSE"))  # back to Select
        controller.handle(ButtonPress(name="S4"))  # bank 2
        controller.handle(ButtonPress(name="BROWSE"))  # Steps again
        controller.handle(PadPress(index=2))  # hold step 3
        self.assertEqual(controller.held_step_index, 2)
        controller.handle(PadRelease(index=2))
        controller.handle(PadPress(index=1))  # hold step 2
        self.assertEqual(controller.held_step_index, 1)

        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())

        self.assertEqual(controller.held_step_index, None)
        self.assertEqual(controller.active_selection.notes, (38,))
        self.assertEqual(controller.pad_colour(1), PadColour.BRIGHT_GREEN)
        self.assertEqual(controller.pad_colour(0), PadColour.OFF)
    def test_selected_clip_slot_change_to_audio_clip_reports_and_clears_grid(self):
        song, track = drum_song(populated=(36,), clip_slots_count=2)
        seed_notes(
            track,
            0,
            [{"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100}],
        )
        seed_notes(track, 1, [])
        track.clip_slots[1].clip.is_audio_clip = True
        track.clip_slots[1].clip.is_midi_clip = False
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_colour(0), PadColour.BRIGHT_GREEN)

        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())

        self.assertEqual(controller.clip_kind, ClipKind.AUDIO)
        self.assertTrue(
            all(controller.pad_colour(i) == PadColour.OFF for i in range(16))
        )
        self.assertIn(AUDIO_CLIP_MESSAGE, logs)
        self.assertIn(AUDIO_CLIP_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, AUDIO_CLIP_MESSAGE)

    def test_selected_clip_slot_change_while_recording_stops_record_safely(self):
        song, track = drum_song(populated=(36,), clip_slots_count=2)
        song.midi_recording_quantization = RecordingQuantization.QUARTER
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        self.assertTrue(controller.recording)

        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())

        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)
        self.assertEqual(
            song.midi_recording_quantization, RecordingQuantization.QUARTER
        )
        self.assertTrue(track.clip_slots[0].has_clip)
        self.assertFalse(track.clip_slots[1].has_clip)


class NoOpErrorFeedbackTests(unittest.TestCase):
    def test_type_outside_melodic_select_logs_and_shows_status(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        display_before = controller.display_value

        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))

        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertEqual(controller.display_value, display_before)
        self.assertEqual(controller.button_led("TYPE"), LedState.OFF)
        self.assertIn(TYPE_UNAVAILABLE_MESSAGE, logs)
        self.assertIn(TYPE_UNAVAILABLE_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, TYPE_UNAVAILABLE_MESSAGE)

        song, track, device = melodic_device_song()
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonPress(name="TYPE"))
        controller.handle(ButtonRelease(name="TYPE"))
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)
        self.assertIn(TYPE_UNAVAILABLE_MESSAGE, logs)
        self.assertIn(TYPE_UNAVAILABLE_MESSAGE, surface.status_messages)

    def test_s1_s2_outside_chords_log_and_show_status_without_display_change(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonPress(name="S2"))
        self.assertIn(MODIFIER_UNAVAILABLE_MESSAGE, logs)
        self.assertIn(MODIFIER_UNAVAILABLE_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, MODIFIER_UNAVAILABLE_MESSAGE)
        self.assertIsNone(controller.display_value)

        # In Steps mode S1/S2 are page controls (on release) and never touch
        # the chord formula/inversion state.
        song, track, device = melodic_device_song()
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        displays_before = list(surface.displays)
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonRelease(name="S1"))
        controller.handle(ButtonPress(name="S2"))
        controller.handle(ButtonRelease(name="S2"))
        self.assertEqual(controller.step_page, 2)
        # Steps page taps now show the selected page number on the display.
        self.assertEqual(surface.displays, displays_before + [1, 2])
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.picker_mode, MelodicPickerMode.NOTES)

    def test_capture_in_steps_logs_and_shows_status(self):
        song, track = drum_song()
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))

        self.assertFalse(controller.recording)
        self.assertFalse(track.arm)
        self.assertFalse(song.session_record)
        self.assertIn(RECORD_STEPS_MODE_MESSAGE, logs)
        self.assertIn(RECORD_STEPS_MODE_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, RECORD_STEPS_MODE_MESSAGE)

    def test_missing_context_device_and_banks_report_status(self):
        parameter = FakeDeviceParameter(
            name="Device On", value=1.0, min=0.0, max=1.0
        )
        device = FakeDevice(name="Only Power", parameters=[parameter])
        track = FakeTrack(name="Synth", devices=[device])
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())

        controller.handle(KnobValue(index=0, value=64))
        controller.handle(FaderValue(index=3, value=127))
        self.assertIn(NO_CONTEXT_DEVICE_MESSAGE, logs)
        self.assertIn(NO_CONTEXT_DEVICE_MESSAGE, surface.status_messages)
        self.assertEqual(parameter.value, 1.0)

    def test_empty_drum_pads_cycle_and_report_when_pressed_or_auditioned(self):
        song, track = drum_song(populated=())
        controller, surface, logs, backend = build_controller(
            song, bridge=FakeNoteBridge()
        )
        self.assertEqual(controller.active_selection.drum_note, 36)
        self.assertEqual(controller.active_selection.notes, ())

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.active_selection.drum_note, 37)
        self.assertEqual(controller.display_value, 2)
        self.assertEqual(controller.active_selection.notes, ())
        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        controller.handle(ButtonRelease(name="ENCODER_PUSH"))
        self.assertIn(EMPTY_DRUM_PAD_MESSAGE, surface.status_messages)

        song, track = drum_song(populated=(36,))
        controller, surface, logs, backend = build_controller(
            song, bridge=FakeNoteBridge()
        )
        controller.handle(PadPress(index=5))
        self.assertIn(EMPTY_DRUM_PAD_MESSAGE, logs)
        self.assertIn(EMPTY_DRUM_PAD_MESSAGE, surface.status_messages)
        self.assertEqual(controller.active_selection.notes, (36,))
    def test_encoder_push_without_selection_reports_status(self):
        track = FakeTrack(name="Audio", has_midi_input=False)
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())

        controller.handle(ButtonPress(name="ENCODER_PUSH"))

        self.assertIn(NO_ACTIVE_SELECTION_MESSAGE, logs)
        self.assertIn(NO_ACTIVE_SELECTION_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, NO_ACTIVE_SELECTION_MESSAGE)
    def test_audio_track_pad_and_encoder_noops_report_track_status(self):
        track = FakeTrack(name="Audio", has_midi_input=False, clip_slots_count=1)
        song = FakeSong(tracks=[track])
        song.select_track(track)
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())

        controller.handle(PadPress(index=0))
        controller.handle(EncoderDelta(delta=1))

        self.assertIn(NO_TRACK_MODE_MESSAGE, logs)
        self.assertIn(NO_TRACK_MODE_MESSAGE, surface.status_messages)
        self.assertEqual(controller.status_message, NO_TRACK_MODE_MESSAGE)

    def test_missing_bridge_step_edits_still_work_with_status(self):
        song, track = drum_song(populated=(36,))
        controller, surface, logs, backend = build_controller(
            song, bridge=None
        )
        self.assertIn(MISSING_BRIDGE_MESSAGE, logs)
        self.assertIn(MISSING_BRIDGE_MESSAGE, surface.status_messages)

        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        self.assertTrue(track.clip_slots[0].has_clip)
        self.assertEqual(
            [(note.pitch, note.start_time) for note in track.clip_slots[0].clip.notes],
            [(36, 0.0)],
        )
        self.assertIn(MISSING_BRIDGE_MESSAGE, surface.status_messages)

    def test_unsupported_clip_and_missing_target_report_status(self):
        song, track = drum_song(populated=(36,))
        slot = track.clip_slots[0]
        slot.create_clip(4.0)
        slot.clip.is_audio_clip = False
        slot.clip.is_midi_clip = False
        controller, surface, logs, backend = build_controller(song, bridge=FakeNoteBridge())
        controller.handle(ButtonPress(name="BROWSE"))

        controller.handle(PadPress(index=0))

        self.assertIn(NON_MIDI_CLIP_MESSAGE, logs)
        self.assertIn(NON_MIDI_CLIP_MESSAGE, surface.status_messages)


class TranslationWiringTests(unittest.TestCase):
    def test_sync_and_reverse_ccs_translate_to_button_presses(self):
        self.assertEqual(
            translate_cc(control_map.SYNC_CC, 127),
            ButtonPress(name="SYNC"),
        )
        self.assertEqual(
            translate_cc(control_map.REVERSE_CC, 127),
            ButtonPress(name="REVERSE"),
        )


class TransportShellTests(unittest.TestCase):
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
            devices=[make_drum_rack((36, 38))],
            clip_slots_count=1,
        )
        self.song = FakeSong(tracks=[self.track])
        self.song.select_track(self.track)
        self.main_c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)

    def _create(self):
        self.create_bridge(self.bridge_c_instance)
        return self.create_main(self.main_c_instance)

    @staticmethod
    def _find_control(surface, cc):
        for control in surface.controls:
            if control.message_identifier() == cc:
                return control
        raise AssertionError("No registered control for CC %d" % cc)

    def test_shell_sync_button_toggles_song_and_updates_sync_led(self):
        main = self._create()
        sync = self._find_control(main, control_map.SYNC_CC)

        sync.receive_value(127)
        sync.receive_value(0)
        self.assertTrue(self.song.is_playing)
        self.assertIn(
            (0xBC, control_map.SYNC_CC, 127),
            self.main_c_instance.sent_midi,
        )

        self.main_c_instance.sent_midi.clear()
        sync.receive_value(127)
        sync.receive_value(0)
        self.assertFalse(self.song.is_playing)
        self.assertIn(
            (0xBC, control_map.SYNC_CC, 0),
            self.main_c_instance.sent_midi,
        )

    def test_shell_sync_led_follows_external_transport_via_listener_and_poll(self):
        main = self._create()
        self.main_c_instance.sent_midi.clear()

        self.song.start_playing()
        self.assertIn(
            (0xBC, control_map.SYNC_CC, 127),
            self.main_c_instance.sent_midi,
        )

        self.main_c_instance.sent_midi.clear()
        self.song.stop_playing()
        self.assertIn(
            (0xBC, control_map.SYNC_CC, 0),
            self.main_c_instance.sent_midi,
        )
        main._tasks.run_all()
        self.assertIn(
            (0xBC, control_map.SYNC_CC, 0),
            self.main_c_instance.sent_midi,
        )

    def test_shell_reverse_button_calls_undo(self):
        main = self._create()
        reverse = self._find_control(main, control_map.REVERSE_CC)

        reverse.receive_value(127)
        reverse.receive_value(0)

        self.assertEqual(self.song.undo_calls, 1)

    def test_shell_track_change_applies_state_reset(self):
        device = make_device("SynthDevice", 16, value=0.5)
        synth_track = FakeTrack(name="Synth", devices=[device])
        synth_track.view.selected_device = device
        self.song.tracks.append(synth_track)
        main = self._create()
        self.main_c_instance.sent_midi.clear()

        self.song.select_track(synth_track)
        main._on_selected_track_changed()

        pad_messages = [
            message
            for message in self.main_c_instance.sent_midi
            if message[0] == (0xB0 | control_map.MIDI_CHANNEL)
            and message[1] in control_map.PAD_CCS
        ]
        self.assertTrue(pad_messages)


if __name__ == "__main__":
    unittest.main()
