import unittest

from F1Main.control_map import PAGE_BASIC, PAGE_SHIFT, flip_pad_rows
from F1Main.display import DISPLAY_TRANSIENT_SECONDS
from F1Main.device_controls import (
    NO_CONTEXT_DEVICE_MESSAGE,
    VALUE_SCALING_LATCH_TOLERANCE,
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
from F1Main.palette import (
    ACTIVATOR_OFF,
    ACTIVATOR_ON,
    ARM_OFF,
    ARM_ON,
    F1BaseColour,
    IndexedPadColour,
    PadFlashState,
    SELECT_OFF,
    SELECT_ON,
    SOLO_OFF,
    SOLO_ON,
)
from F1Main.controller import PANIC_MESSAGE
from F1Main.shift_page import (
    BANK_LAYER_MESSAGE,
    TRACK_VOLUME_FADER_MAX_CC,
    TRACK_VOLUME_FADER_MAX_NORM,
    CLIP_ACTIONS_LAYER_MESSAGE,
    CLIP_CREATE_FAILED_MESSAGE,
    CLIP_DEVICE_VIEW_FAILED_MESSAGE,
    CLIP_LAUNCH_FAILED_MESSAGE,
    CLIP_RECORDING_MESSAGE,
    DELETE_CLIP_FAILED_MESSAGE,
    DUPLICATE_CLIP_FAILED_MESSAGE,
    EMPTY_CLIP_SLOT_MESSAGE,
    MULTIPLE_CLIP_MODIFIERS_MESSAGE,
    NO_EMPTY_CLIP_SLOT_MESSAGE,
    NO_SCENE_MESSAGE,
    SCENE_LAUNCH_FAILED_MESSAGE,
    DEVICE_SELECT_FAILED_MESSAGE,
    MIXER_WRITE_FAILED_MESSAGE,
    NO_CLIP_SLOT_MESSAGE,
    NO_LANE_TRACK_MESSAGE,
    NO_SENDS_MESSAGE,
    NO_TRACK_DEVICES_MESSAGE,
    PAN_WRITE_FAILED_MESSAGE,
    SELECT_TRACK_FAILED_MESSAGE,
    ShiftControlLayer,
    ShiftPadLayer,
    STOP_ALL_FAILED_MESSAGE,
    STOP_TRACK_FAILED_MESSAGE,
    TRACK_CONTROL_FAILED_MESSAGE,
)
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeDeviceParameter,
    FakeScene,
    FakeSong,
    FakeTrack,
)
from tests.fixtures import FakeClock, build_controller


def make_parameters(count=8, value=0.5):
    return [
        FakeDeviceParameter(
            name="Param %d" % (index + 1),
            value=value,
            min=0.0,
            max=1.0,
        )
        for index in range(count)
    ]


def make_shift_tracks(count=8, scene_count=16, return_count=2):
    tracks = [
        FakeTrack(
            name="Track %d" % (index + 1),
            devices=[FakeDevice(name="Device %d" % (index + 1), parameters=make_parameters())],
            clip_slots_count=scene_count,
        )
        for index in range(count)
    ]
    returns = [
        FakeTrack(
            name="Return %s" % chr(ord("A") + index),
            has_midi_input=False,
            clip_slots_count=0,
        )
        for index in range(return_count)
    ]
    return tracks, returns


def make_shift_song(
    track_count=8,
    scene_count=16,
    return_count=2,
    with_devices=True,
):
    tracks, returns = make_shift_tracks(
        track_count, scene_count, return_count
    )
    if not with_devices:
        for track in tracks:
            track.devices = []
    song = FakeSong(
        tracks=tracks,
        scenes=[
            FakeScene("Scene %d" % (index + 1))
            for index in range(scene_count)
        ],
        return_tracks=returns,
    )
    song.select_track(tracks[0])
    return song, tracks, returns


def add_clip(
    track,
    scene_index,
    name="Clip",
    color=0xFF3636,
    color_index=None,
    audio=False,
):
    slot = track.clip_slots[scene_index]
    slot._clip = FakeClip(
        4.0,
        name=name,
        color=color,
        color_index=color_index,
        is_audio_clip=audio,
    )
    return slot


def shift_pad(index):
    return PadPress(index=index, page=PAGE_SHIFT)


def shift_pad_release(index):
    return PadRelease(index=index, page=PAGE_SHIFT)


def shift_button(name):
    return ButtonPress(name=name, page=PAGE_SHIFT)


def shift_button_release(name):
    return ButtonRelease(name=name, page=PAGE_SHIFT)


def shift_encoder(delta):
    return EncoderDelta(delta=delta, page=PAGE_SHIFT)


def shift_knob(index, value):
    return KnobValue(index=index, value=value, page=PAGE_SHIFT)


def shift_fader(index, value):
    return FaderValue(index=index, value=value, page=PAGE_SHIFT)


def activate_shift(controller):
    controller.handle(shift_pad_release(0))


def tap_shift_button(controller, name):
    controller.handle(shift_button(name))
    controller.handle(shift_button_release(name))


def value_scaling_step(parameter_norm, previous_cc, cc):
    previous = previous_cc / 127.0
    control = cc / 127.0
    delta = control - previous
    if delta > 0:
        remaining = max(1.0 - previous, 1.0 / 127.0)
        target = parameter_norm + delta * (1.0 - parameter_norm) / remaining
    else:
        remaining = max(previous, 1.0 / 127.0)
        target = parameter_norm + delta * parameter_norm / remaining
    return max(0.0, min(1.0, target))


class ShiftPageActivationTests(unittest.TestCase):
    def test_shift_event_activates_shift_feedback_and_session_highlight(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        highlights = []
        controller, surface, logs, backend = build_controller(
            song, session_highlight=lambda *args: highlights.append(args)
        )
        self.assertEqual(controller.active_page, PAGE_BASIC)
        self.assertEqual(controller.shift_page.active, True)
        self.assertEqual(highlights, [(0, 0, 4, 4, False)])
        self.assertIn(0, surface.shift_pad_colours)

        controller.handle(shift_pad(15))

        self.assertEqual(controller.active_page, PAGE_SHIFT)
        self.assertEqual(highlights[-1], (0, 0, 4, 4, False))
        self.assertEqual(controller.shift_pad_layer, ShiftPadLayer.CLIP_GRID)
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.MIXER)
        self.assertIn(0, surface.shift_pad_colours)
        self.assertEqual(len(surface.shift_pad_colours), 16)

    def test_basic_event_returns_renders_basic_page_and_keeps_session_highlight(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        highlights = []
        controller, surface, logs, backend = build_controller(
            song, session_highlight=lambda *args: highlights.append(args)
        )
        activate_shift(controller)
        self.assertEqual(highlights[-1], (0, 0, 4, 4, False))

        controller.handle(PadPress(index=0, page=PAGE_BASIC))

        self.assertEqual(controller.active_page, PAGE_BASIC)
        self.assertEqual(highlights[-1], (0, 0, 4, 4, False))
        self.assertNotIn((-1, -1, -1, -1, False), highlights)
        self.assertIn(0, surface.pad_colours)
        controller.handle(PadRelease(index=0, page=PAGE_BASIC))

    def test_basic_encoder_keeps_session_highlight_visible(self):
        song, tracks, _returns = make_shift_song(8, 4, 2)
        highlights = []
        controller, surface, logs, backend = build_controller(
            song, session_highlight=lambda *args: highlights.append(args)
        )
        controller.handle(ButtonPress(name="BROWSE", page=PAGE_BASIC))
        controller.handle(ButtonRelease(name="BROWSE", page=PAGE_BASIC))
        controller.handle(EncoderDelta(delta=1, page=PAGE_BASIC))

        self.assertEqual(controller.active_page, PAGE_BASIC)
        self.assertEqual(controller.shift_page.active, False)
        self.assertEqual(highlights[-1], (0, 0, 4, 4, False))
        self.assertNotIn((-1, -1, -1, -1, False), highlights)

        # Returning to session controls keeps the same box; first event
        # activates Shift feedback without needing a hide/show cycle.
        controller.handle(shift_encoder(1))
        self.assertEqual(controller.active_page, PAGE_SHIFT)
        self.assertEqual(highlights[-1], (1, 0, 4, 4, False))
        self.assertNotIn((-1, -1, -1, -1, False), highlights)

    def test_basic_page_state_is_preserved_while_shift_page_is_active(self):
        song, tracks, _returns = make_shift_song(8, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        controller.handle(ButtonPress(name="BROWSE", page=PAGE_BASIC))
        controller.handle(ButtonRelease(name="BROWSE", page=PAGE_BASIC))
        self.assertEqual(controller.pad_mode.name, "STEPS")

        activate_shift(controller)
        self.assertEqual(controller.shift_page.active, True)
        self.assertEqual(controller.pad_mode.name, "STEPS")
        controller.handle(shift_encoder(1))
        self.assertEqual(controller.shift_track_offset, 1)
        controller.handle(PadRelease(index=0, page=PAGE_BASIC))
        controller.handle(PadRelease(index=0, page=PAGE_BASIC))

    def test_release_all_hides_shift_highlight(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        highlights = []
        controller, surface, logs, backend = build_controller(
            song, session_highlight=lambda *args: highlights.append(args)
        )
        activate_shift(controller)
        controller.release_all()
        self.assertEqual(controller.active_page, PAGE_SHIFT)
        self.assertEqual(controller.shift_page.active, False)
        self.assertEqual(highlights[-1], (-1, -1, -1, -1, False))


class ShiftPageLayerTests(unittest.TestCase):
    def test_paired_mode_toggle_and_type_override(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        self.assertEqual(controller.shift_button_led("BROWSE"), LedState.DIM)
        self.assertEqual(controller.shift_button_led("TYPE"), LedState.OFF)

        tap_shift_button(controller, "BROWSE")
        self.assertEqual(controller.shift_pad_layer, ShiftPadLayer.TRACK_CONTROLS)
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.DEVICE)
        self.assertEqual(controller.shift_button_led("BROWSE"), LedState.BRIGHT)
        self.assertEqual(controller.shift_button_led("TYPE"), LedState.BRIGHT)
        self.assertIn("Track/Device mode", surface.status_messages[-1])

        tap_shift_button(controller, "TYPE")
        self.assertEqual(controller.shift_pad_layer, ShiftPadLayer.TRACK_CONTROLS)
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.MIXER)
        self.assertEqual(controller.shift_button_led("TYPE"), LedState.OFF)
        self.assertIn("Mixer layer", surface.status_messages[-1])

        tap_shift_button(controller, "BROWSE")
        self.assertEqual(controller.shift_pad_layer, ShiftPadLayer.CLIP_GRID)
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.MIXER)
        self.assertEqual(controller.shift_button_led("BROWSE"), LedState.DIM)
        self.assertIn("Session mode", surface.status_messages[-1])


    def test_size_button_led_lights_while_held_and_clears_on_release(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        self.assertEqual(controller.shift_button_led("SIZE"), LedState.OFF)

        controller.handle(shift_button("SIZE"))
        self.assertEqual(controller.shift_button_led("SIZE"), LedState.BRIGHT)
        controller.handle(shift_button_release("SIZE"))
        self.assertEqual(controller.shift_button_led("SIZE"), LedState.OFF)
        self.assertEqual(controller.shift_page.send_index, 1)

        # SIZE+encoder in Mixer is a no-op but still clears press feedback.
        controller.handle(shift_button("SIZE"))
        self.assertEqual(controller.shift_button_led("SIZE"), LedState.BRIGHT)
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("SIZE"))
        self.assertEqual(controller.shift_button_led("SIZE"), LedState.OFF)
        self.assertEqual(controller.shift_page.send_index, 1)

    def test_type_stale_press_recovers_without_waiting_for_release(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.MIXER)

        # First press has no release (lost release). Next press must still
        # toggle immediately; its release must not toggle a second time.
        controller.handle(shift_button("TYPE"))
        controller.handle(shift_button("TYPE"))
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.DEVICE)
        self.assertEqual(controller.shift_button_led("TYPE"), LedState.BRIGHT)
        controller.handle(shift_button_release("TYPE"))
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.DEVICE)

        # Normal press/release still toggles once on release.
        controller.handle(shift_button("TYPE"))
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.DEVICE)
        controller.handle(shift_button_release("TYPE"))
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.MIXER)
        self.assertEqual(controller.shift_button_led("TYPE"), LedState.OFF)

class ShiftNavigationTests(unittest.TestCase):
    def test_encoder_navigates_one_track_at_a_time_and_clamps(self):
        song, tracks, _returns = make_shift_song(8, 16, 2)
        highlights = []
        controller, surface, logs, backend = build_controller(
            song, session_highlight=lambda *args: highlights.append(args)
        )
        activate_shift(controller)

        controller.handle(shift_encoder(1))
        self.assertEqual(controller.shift_track_offset, 1)
        self.assertEqual(controller.shift_display_value, 2)
        self.assertIn("tracks 2-5 of 8", surface.status_messages[-1])
        self.assertEqual(highlights[-1], (1, 0, 4, 4, False))

        controller.handle(shift_encoder(-1))
        controller.handle(shift_encoder(-1))
        self.assertEqual(controller.shift_track_offset, 0)

        for _ in range(10):
            controller.handle(shift_encoder(1))
        self.assertEqual(controller.shift_track_offset, 4)
        self.assertEqual(controller.shift_display_value, 5)
        self.assertIn("tracks 5-8 of 8", surface.status_messages[-1])
        self.assertEqual(highlights[-1], (4, 0, 4, 4, False))

    def test_browse_plus_encoder_navigates_scenes_without_toggling_layer(self):
        song, tracks, _returns = make_shift_song(8, 16, 2)
        highlights = []
        controller, surface, logs, backend = build_controller(
            song, session_highlight=lambda *args: highlights.append(args)
        )
        activate_shift(controller)
        controller.handle(shift_button("BROWSE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("BROWSE"))

        self.assertEqual(controller.shift_scene_offset, 2)
        self.assertEqual(controller.shift_track_offset, 0)
        self.assertEqual(controller.shift_pad_layer, ShiftPadLayer.CLIP_GRID)
        self.assertEqual(controller.shift_control_layer, ShiftControlLayer.MIXER)
        self.assertEqual(highlights[-1], (0, 2, 4, 4, False))
        self.assertIn("scenes 3-6 of 16", surface.status_messages[-1])

        for _ in range(20):
            controller.handle(shift_button("BROWSE"))
            controller.handle(shift_encoder(1))
            controller.handle(shift_button_release("BROWSE"))
        self.assertEqual(controller.shift_scene_offset, 12)
        self.assertIn("scenes 13-16 of 16", surface.status_messages[-1])

    def test_navigation_clamps_in_small_song_and_missing_pads_are_inert(self):
        song, tracks, _returns = make_shift_song(2, 3, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_encoder(1))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button("BROWSE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("BROWSE"))

        self.assertEqual(controller.shift_track_offset, 0)
        self.assertEqual(controller.shift_scene_offset, 0)
        self.assertIsNone(controller.shift_page.window_state.tracks[2])
        controller.handle(shift_pad(2))
        self.assertIn(NO_CLIP_SLOT_MESSAGE, surface.status_messages)

    def test_offsets_persist_across_basic_switch_and_refresh(self):
        song, tracks, _returns = make_shift_song(8, 16, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        controller.handle(shift_encoder(1))
        controller.handle(shift_button("BROWSE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("BROWSE"))
        self.assertEqual(
            (controller.shift_track_offset, controller.shift_scene_offset),
            (1, 1),
        )

        controller.handle(PadRelease(index=0, page=PAGE_BASIC))
        activate_shift(controller)
        self.assertEqual(
            (controller.shift_track_offset, controller.shift_scene_offset),
            (1, 1),
        )

        # Shrinking the timeline clamps offsets on refresh.
        song.tracks = song.tracks[:5]
        song.scenes = song.scenes[:4]
        controller.handle(Refresh())
        self.assertEqual(
            (controller.shift_track_offset, controller.shift_scene_offset),
            (1, 0),
        )

    def test_shrink_to_zero_tracks_or_scenes_hides_highlight(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        highlights = []
        controller, surface, logs, backend = build_controller(
            song, session_highlight=lambda *args: highlights.append(args)
        )
        activate_shift(controller)
        self.assertEqual(highlights[-1], (0, 0, 4, 4, False))

        song.scenes = []
        controller.handle(Refresh())
        self.assertEqual(highlights[-1], (-1, -1, -1, -1, False))


class ShiftClipGridTests(unittest.TestCase):
    def test_clip_pad_always_launches_and_never_toggles_stop(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        slot = add_clip(tracks[0], 0, name="Verse")
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_pad(0))
        self.assertEqual(len(slot.fire_calls), 1)
        self.assertEqual(controller.shift_display_value, 1)
        self.assertIn("F1: Launched", surface.status_messages[-1])
        self.assertIn("Verse", surface.status_messages[-1])

        controller.handle(shift_pad(0))
        self.assertEqual(len(slot.fire_calls), 2)
        self.assertEqual(tracks[0].stop_all_calls, 0)
        self.assertIn("F1: Relaunched", surface.status_messages[-1])

    def test_clip_pad_launch_retargets_step_and_select_clip(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        clip0 = add_clip(tracks[0], 0, name="Clip 1")
        clip1 = add_clip(tracks[0], 1, name="Clip 2")
        add_clip(tracks[0], 2, name="Clip 3")
        controller, surface, logs, backend = build_controller(song)

        # Enter Steps with no playing clip: highlight stays on clip 1.
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertIs(song.view.highlighted_clip_slot, clip0)

        # On the session page, launch clip 2 from its clip pad. The launched
        # slot immediately becomes the highlighted Step/Select target.
        activate_shift(controller)
        controller.handle(shift_pad(4))  # row 1, column 0 -> track 1, scene 2

        self.assertEqual(len(clip1.fire_calls), 1)
        self.assertIs(song.view.highlighted_clip_slot, clip1)
        self.assertIs(backend.selected_clip_slot(), clip1)
        self.assertEqual(controller.clip_kind.name, "MIDI")

        # Pressing an empty slot creates a 1-bar MIDI clip and targets it.
        created_slot = tracks[0].clip_slots[3]
        controller.handle(shift_pad(12))  # track 1, scene 4 (empty)
        self.assertTrue(created_slot.has_clip)
        self.assertEqual(created_slot.clip.length, 4.0)
        self.assertIs(song.view.highlighted_clip_slot, created_slot)
        self.assertIs(backend.selected_clip_slot(), created_slot)
        self.assertIn("F1: Created 1-bar clip", surface.status_messages[-1])

        # Relaunching clip 2 restores it as the target; the step page keeps it.
        controller.handle(shift_pad(4))
        self.assertIs(song.view.highlighted_clip_slot, clip1)
        controller.handle(ButtonPress(name="SIZE", page=PAGE_BASIC))
        self.assertIs(song.view.highlighted_clip_slot, clip1)
        self.assertIs(backend.selected_clip_slot(), clip1)

    def test_empty_clip_pad_creates_clip_without_stopping_playing_clip(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        playing_slot = add_clip(tracks[0], 0, name="Playing")
        playing_slot.fire()
        song.start_playing()
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        empty_slot = tracks[0].clip_slots[2]
        controller.handle(shift_pad(8))  # row 2, column 0 -> track 1, scene 3

        self.assertTrue(empty_slot.has_clip)
        self.assertEqual(empty_slot.clip.length, 4.0)
        self.assertTrue(empty_slot.clip.is_midi_clip)
        self.assertFalse(empty_slot.is_playing)
        self.assertTrue(playing_slot.is_playing)
        self.assertIs(song.view.highlighted_clip_slot, empty_slot)
        self.assertEqual(controller.clip_kind.name, "MIDI")
        self.assertEqual(controller.sequence_steps, 16)
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(
            song.undo_groups[-1].mutations[0][0], "create_clip"
        )

        # Switching to the step page keeps the new empty clip ready to edit.
        controller.handle(ButtonPress(name="BROWSE", page=PAGE_BASIC))
        controller.handle(ButtonRelease(name="BROWSE", page=PAGE_BASIC))
        self.assertEqual(controller.pad_mode.name, "STEPS")
        self.assertIs(song.view.highlighted_clip_slot, empty_slot)
        self.assertEqual(controller.sequence_steps, 16)

    def test_empty_clip_pad_creation_stays_one_bar_despite_working_loop(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        long_slot = add_clip(tracks[0], 0, name="Long")
        long_slot.clip._loop_end = 8.0
        controller, surface, logs, backend = build_controller(song)
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(controller.sequence_steps, 32)
        activate_shift(controller)

        controller.handle(shift_pad(8))  # create at track 1, scene 3

        created = tracks[0].clip_slots[2]
        self.assertTrue(created.has_clip)
        self.assertEqual(created.clip.length, 4.0)
        self.assertEqual(created.clip.loop_end, 4.0)
        self.assertEqual(controller.sequence_steps, 16)

    def test_empty_clip_pad_on_non_midi_track_reports_failure(self):
        song, tracks, _returns = make_shift_song(2, 2, 2)
        tracks[0].has_midi_input = False
        add_clip(tracks[0], 0, name="Audio")
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_pad(4))  # empty scene 2 on track 1

        self.assertFalse(tracks[0].clip_slots[1].has_clip)
        self.assertIn(CLIP_CREATE_FAILED_MESSAGE, logs)
        self.assertIn(CLIP_CREATE_FAILED_MESSAGE, surface.status_messages)


    def test_hidden_shift_page_feedback_updates_while_basic_page_active(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        slot = add_clip(tracks[0], 0, color=0xFF3636, name="Verse")
        controller, surface, logs, backend = build_controller(song)
        # Startup preview rendered the stopped clip dim.
        self.assertIn(0, surface.shift_pad_colours)
        # First Basic-page event leaves the Shift preview and returns to Basic.
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertFalse(controller.shift_page.active)
        self.assertEqual(controller.active_page, PAGE_BASIC)

        slot.is_playing = True
        controller.tick()

        self.assertEqual(
            surface.shift_pad_colours[0],
            IndexedPadColour(F1BaseColour.RED, PadFlashState.BRIGHT),
        )
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonRelease(name="BROWSE"))

    def test_playhead_updates_hidden_basic_steps_grid_while_shift_page_active(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        add_clip(tracks[0], 0, name="Clip 1")
        slot1 = add_clip(tracks[0], 1, name="Clip 2")
        controller, surface, logs, backend = build_controller(song)

        # Steps mode latched on the step page, then switch to the session page.
        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(controller.pad_mode.name, "STEPS")

        slot1.clip.playing_position = 0.0
        song.start_playing()
        controller.handle(shift_pad(4))  # launch clip 2 on track 1 from session page
        self.assertEqual(controller.active_page, PAGE_SHIFT)
        self.assertIs(song.view.highlighted_clip_slot, slot1)
        self.assertEqual(controller.playhead_step, 1)
        self.assertEqual(
            surface.pad_colours[flip_pad_rows(0)], PadColour.PLAYHEAD
        )

        # Background tick while still on the session page must pre-render the
        # playhead movement for the hidden Basic step page.
        slot1.clip.playing_position = 0.25
        controller.tick()

        self.assertEqual(controller.active_page, PAGE_SHIFT)
        self.assertEqual(controller.playhead_step, 2)
        self.assertEqual(
            surface.pad_colours[flip_pad_rows(1)], PadColour.PLAYHEAD
        )

    def test_audio_clip_launch_and_missing_or_empty_slots(self):
        song, tracks, _returns = make_shift_song(2, 2, 2)
        audio_slot = add_clip(
            tracks[0], 0, name="Drums.wav", color=0x00E676, audio=True
        )
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_pad(0))
        self.assertEqual(len(audio_slot.fire_calls), 1)
        self.assertIn("Drums.wav", surface.status_messages[-1])

        controller.handle(shift_pad(1))  # empty slot on track 2
        created = tracks[1].clip_slots[0]
        self.assertTrue(created.has_clip)
        self.assertEqual(created.clip.length, 4.0)
        self.assertFalse(created.is_playing)
        self.assertIn("F1: Created 1-bar clip", surface.status_messages[-1])

        controller.handle(shift_pad(3))  # missing track/scene window cell
        self.assertIn(NO_CLIP_SLOT_MESSAGE, surface.status_messages)

    def test_clip_launch_failure_reports_status(self):
        song, tracks, _returns = make_shift_song(2, 2, 2)
        add_clip(tracks[0], 0)
        controller, surface, logs, backend = build_controller(song)
        backend.launch_session_clip = lambda *args: False
        activate_shift(controller)

        controller.handle(shift_pad(0))

        self.assertIn(CLIP_LAUNCH_FAILED_MESSAGE, logs)
        self.assertIn(CLIP_LAUNCH_FAILED_MESSAGE, surface.status_messages)

    def test_clip_pad_colours_and_state_transitions(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        red = add_clip(tracks[0], 0, color=0xFF3636)
        green = add_clip(tracks[1], 0, color=0x00E676)
        blue = add_clip(tracks[2], 0, color=0x3C78FF)
        color_index_clip = add_clip(
            tracks[3], 0, color=None, color_index=4
        )
        no_color = add_clip(tracks[0], 1, color=None)
        tracks[0].color = 0x00F2FF  # fallback track colour -> cyan
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song, clock=clock
        )
        activate_shift(controller)

        # stopped clips show dim clip colour
        self.assertEqual(
            controller.shift_pad_colour(0),
            IndexedPadColour(F1BaseColour.RED, PadFlashState.DIM),
        )
        self.assertEqual(
            controller.shift_pad_colour(1),
            IndexedPadColour(F1BaseColour.GREEN, PadFlashState.DIM),
        )
        self.assertEqual(
            controller.shift_pad_colour(2),
            IndexedPadColour(F1BaseColour.BLUE, PadFlashState.DIM),
        )
        self.assertEqual(
            controller.shift_pad_colour(3),
            IndexedPadColour(F1BaseColour.LIME, PadFlashState.DIM),
        )
        # clip without colour falls back to track colour
        self.assertEqual(
            controller.shift_pad_colour(4),
            IndexedPadColour(F1BaseColour.CYAN, PadFlashState.DIM),
        )
        # empty slot is off
        self.assertEqual(controller.shift_pad_colour(5), PadColour.OFF)

        # playing clip -> bright
        red.is_playing = True
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(0),
            IndexedPadColour(F1BaseColour.RED, PadFlashState.BRIGHT),
        )

        # triggered clip -> software blink bright/off
        green.is_triggered = True
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(1),
            IndexedPadColour(F1BaseColour.GREEN, PadFlashState.BRIGHT),
        )
        clock.advance(0.25)
        controller.tick()
        self.assertEqual(controller.shift_pad_colour(1), PadColour.OFF)
        clock.advance(0.25)
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(1),
            IndexedPadColour(F1BaseColour.GREEN, PadFlashState.BRIGHT),
        )

        # triggered recording -> red blink
        green.will_record_on_start = True
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(1),
            IndexedPadColour(F1BaseColour.RED, PadFlashState.BRIGHT),
        )
        clock.advance(0.25)
        controller.tick()
        self.assertEqual(controller.shift_pad_colour(1), PadColour.OFF)

        # recording -> red blink regardless of clip colour
        clock.advance(0.25)
        blue.is_recording = True
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(2),
            IndexedPadColour(F1BaseColour.RED, PadFlashState.BRIGHT),
        )
        clock.advance(0.25)
        controller.tick()
        self.assertEqual(controller.shift_pad_colour(2), PadColour.OFF)

        # track colour missing and clip colour missing -> default blue
        clock.advance(0.25)
        tracks[0].color = None
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(4),
            IndexedPadColour(F1BaseColour.BLUE, PadFlashState.DIM),
        )

    def test_blink_phase_syncs_to_current_song_beats(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        green = add_clip(tracks[0], 0, color=0x00E676)
        clock = FakeClock(12.34)  # free-running clock phase differs from beat phase
        controller, surface, logs, backend = build_controller(
            song, clock=clock
        )
        activate_shift(controller)
        green.is_triggered = True
        song.start_playing()

        song.current_song_time = 0.10
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(0),
            IndexedPadColour(F1BaseColour.GREEN, PadFlashState.BRIGHT),
        )

        song.current_song_time = 0.60
        controller.tick()
        self.assertEqual(controller.shift_pad_colour(0), PadColour.OFF)

        song.current_song_time = 0.90
        controller.tick()
        self.assertEqual(controller.shift_pad_colour(0), PadColour.OFF)

        song.current_song_time = 1.10
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(0),
            IndexedPadColour(F1BaseColour.GREEN, PadFlashState.BRIGHT),
        )

    def test_audio_clip_and_triggered_not_recording_colors(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        slot = add_clip(tracks[0], 0, color=0xFF3636, audio=True)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song, clock=clock
        )
        activate_shift(controller)
        self.assertEqual(
            controller.shift_pad_colour(0),
            IndexedPadColour(F1BaseColour.RED, PadFlashState.DIM),
        )
        slot.is_triggered = True
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(0),
            IndexedPadColour(F1BaseColour.RED, PadFlashState.BRIGHT),
        )
        clock.advance(0.25)
        controller.tick()
        self.assertEqual(controller.shift_pad_colour(0), PadColour.OFF)
        clock.advance(0.25)
        controller.tick()
        self.assertEqual(
            controller.shift_pad_colour(0),
            IndexedPadColour(F1BaseColour.RED, PadFlashState.BRIGHT),
        )


class ShiftTrackControlsTests(unittest.TestCase):
    def test_track_control_pad_colours_and_actions(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        tracks[0].view.selected_device = tracks[0].devices[0]
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")
        self.assertEqual(controller.shift_pad_layer, ShiftPadLayer.TRACK_CONTROLS)

        self.assertEqual(controller.shift_pad_colour(0), SELECT_ON)
        self.assertEqual(controller.shift_pad_colour(1), SELECT_OFF)
        self.assertEqual(controller.shift_pad_colour(4), ACTIVATOR_ON)
        self.assertEqual(controller.shift_pad_colour(8), SOLO_OFF)
        self.assertEqual(controller.shift_pad_colour(12), ARM_OFF)

        controller.handle(shift_pad(12))  # arm track 1
        self.assertTrue(tracks[0].arm)
        self.assertEqual(controller.shift_pad_colour(12), ARM_ON)
        self.assertIn("F1: Track 1 Arm ON", surface.status_messages[-1])
        controller.handle(shift_pad(12))
        self.assertFalse(tracks[0].arm)

        controller.handle(shift_pad(9))  # solo track 2
        self.assertTrue(tracks[1].solo)
        self.assertEqual(controller.shift_pad_colour(9), SOLO_ON)
        self.assertIn("F1: Track 2 Solo ON", surface.status_messages[-1])
        controller.handle(shift_pad(9))
        self.assertFalse(tracks[1].solo)

        controller.handle(shift_pad(5))  # activator track 2 off
        self.assertTrue(tracks[1].mute)
        self.assertEqual(controller.shift_pad_colour(5), ACTIVATOR_OFF)
        self.assertIn("Track Activator OFF", surface.status_messages[-1])
        controller.handle(shift_pad(5))
        self.assertFalse(tracks[1].mute)
        self.assertEqual(controller.shift_pad_colour(5), ACTIVATOR_ON)

        controller.handle(shift_pad(1))  # select track 2
        self.assertIs(song.view.selected_track, tracks[1])
        self.assertEqual(controller.shift_track_offset, 0)
        self.assertEqual(controller.shift_pad_colour(1), SELECT_ON)
        self.assertEqual(controller.shift_pad_colour(0), SELECT_OFF)
        self.assertIn("Selected track — Track 2", surface.status_messages[-1])

        # releasing a pad does not repeat the action
        controller.handle(shift_pad_release(1))

    def test_selecting_track_sets_device_layer_target(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        device1 = FakeDevice(name="Device One", parameters=make_parameters(2, 0.25))
        device2 = FakeDevice(name="Device Two", parameters=make_parameters(2, 0.75))
        tracks[0].devices = [device1]
        tracks[0].view.selected_device = device1
        tracks[1].devices = [device2]
        tracks[1].view.selected_device = device2
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")  # Track/Device mode

        controller.handle(shift_pad(1))  # select track 2
        self.assertIs(song.view.selected_track, tracks[1])
        controller.handle(shift_knob(0, 96))  # seed 0.75 at 96/127 ~= .756
        self.assertAlmostEqual(device2.parameters[0].value, 0.75)
        controller.handle(shift_knob(0, 127))
        self.assertAlmostEqual(device2.parameters[0].value, 1.0)
        self.assertAlmostEqual(device1.parameters[0].value, 0.25)

    def test_selecting_track_updates_basic_clip_target_and_live_highlight(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        track1_slot = add_clip(tracks[0], 1, name="Track 1 scene 2")
        track2_slot = add_clip(tracks[1], 1, name="Track 2 scene 2")
        song.select_track(tracks[0], 1)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")  # Track/Device layer

        controller.handle(shift_pad(1))  # select track 2 (row 0, column 1)

        self.assertIs(song.view.selected_track, tracks[1])
        self.assertIs(song.view.highlighted_clip_slot, track2_slot)
        self.assertIs(backend.selected_clip_slot(), track2_slot)
        self.assertIsNot(track1_slot, track2_slot)
        self.assertEqual(controller.clip_kind.name, "MIDI")

    def test_missing_lane_and_write_failures_report_status(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")

        controller.handle(shift_pad(2))  # column 3 has no track
        self.assertIn(NO_LANE_TRACK_MESSAGE, surface.status_messages)

        backend.set_track_armed = lambda *args: False
        controller.handle(shift_pad(12))
        self.assertIn(TRACK_CONTROL_FAILED_MESSAGE, logs)
        self.assertIn(TRACK_CONTROL_FAILED_MESSAGE, surface.status_messages)

        backend.select_regular_track = lambda *args: False
        controller.handle(shift_pad(0))
        self.assertIn(SELECT_TRACK_FAILED_MESSAGE, logs)
        self.assertIn(SELECT_TRACK_FAILED_MESSAGE, surface.status_messages)

    def test_external_track_state_changes_refresh_control_pads(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")

        tracks[1].solo = True
        tracks[2].mute = True
        controller.tick()

        self.assertEqual(controller.shift_pad_colour(9), SOLO_ON)
        self.assertEqual(controller.shift_pad_colour(6), ACTIVATOR_OFF)


class ShiftDeviceLayerTests(unittest.TestCase):
    def test_knob_and_fader_control_selected_device_with_feedback(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        device = FakeDevice(name="Synth", parameters=make_parameters(8, 0.5))
        tracks[0].devices = [device]
        tracks[0].view.selected_device = device
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")  # Track/Device mode

        controller.handle(shift_knob(0, 64))  # seed
        self.assertEqual(device.parameters[0].value, 0.5)
        controller.handle(shift_knob(0, 127))
        self.assertEqual(device.parameters[0].value, 1.0)
        self.assertEqual(controller.shift_display_value, 127)
        self.assertEqual(surface.status_messages[-1], "F1: Param 1 — 127")

        controller.handle(shift_fader(0, 64))
        self.assertAlmostEqual(device.parameters[4].value, 0.5)
        controller.handle(shift_fader(0, 0))
        self.assertAlmostEqual(device.parameters[4].value, 0.0)
        self.assertEqual(surface.status_messages[-1], "F1: Param 5 — 0")

    def test_device_navigation_walks_rack_chain_and_wraps(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        inner = FakeDevice(name="Drift", parameters=make_parameters(2))
        rack = FakeDevice(name="Analog Rack", parameters=[])
        rack.chains = [type("Chain", (), {"devices": [inner]})()]
        effect = FakeDevice(name="EQ", parameters=make_parameters(2))
        tracks[0].devices = [rack, effect]
        tracks[0].view.selected_device = inner
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")

        controller.handle(shift_button("SIZE"))
        controller.handle(shift_encoder(1))
        self.assertIs(tracks[0].view.selected_device, effect)
        self.assertIn("Device 3/3 — EQ", surface.status_messages[-1])
        controller.handle(shift_button_release("SIZE"))

        controller.handle(shift_button("SIZE"))
        controller.handle(shift_encoder(1))
        self.assertIs(tracks[0].view.selected_device, rack)
        self.assertIn("Device 1/3 — Analog Rack", surface.status_messages[-1])
        controller.handle(shift_button_release("SIZE"))

    def test_size_tap_shows_current_device_and_bank_without_changing(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        device = FakeDevice(name="Synth", parameters=make_parameters(12))
        tracks[0].devices = [device]
        tracks[0].view.selected_device = device
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")

        tap_shift_button(controller, "SIZE")

        self.assertIs(tracks[0].view.selected_device, device)
        self.assertEqual(controller.shift_display_value, 1)
        self.assertIn("Device 1/1 — Synth — bank 1/2 Default 1", surface.status_messages[-1])

    def test_parameter_bank_navigation_only_in_device_layer(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        device = FakeDevice(name="Synth", parameters=make_parameters(12))
        tracks[0].devices = [device]
        tracks[0].view.selected_device = device
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")

        controller.handle(shift_button("CAPTURE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("CAPTURE"))
        self.assertEqual(controller.shift_display_value, 2)
        self.assertIn("Parameter bank 2/2", surface.status_messages[-1])
        self.assertFalse(song.session_record)

        # Wrong layer: safe no-op with status and no record toggle.
        tap_shift_button(controller, "TYPE")  # Mixer layer
        controller.handle(shift_button("CAPTURE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("CAPTURE"))
        self.assertEqual(surface.status_messages[-1], BANK_LAYER_MESSAGE)
        self.assertFalse(song.session_record)

    def test_capture_tap_toggles_recording(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        device = FakeDevice(name="Synth", parameters=make_parameters(8))
        tracks[0].devices = [device]
        tracks[0].view.selected_device = device
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")

        tap_shift_button(controller, "CAPTURE")
        self.assertTrue(song.session_record)
        self.assertTrue(tracks[0].arm)
        self.assertEqual(controller.shift_button_led("CAPTURE"), LedState.BRIGHT)

        tap_shift_button(controller, "CAPTURE")
        self.assertFalse(song.session_record)
        self.assertEqual(controller.shift_button_led("CAPTURE"), LedState.OFF)

    def test_no_devices_and_device_select_failure_report_status(self):
        song, tracks, _returns = make_shift_song(2, 4, 2, with_devices=False)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")

        controller.handle(shift_button("SIZE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("SIZE"))
        self.assertIn(NO_TRACK_DEVICES_MESSAGE, surface.status_messages)
        tap_shift_button(controller, "SIZE")
        self.assertIn(NO_TRACK_DEVICES_MESSAGE, surface.status_messages)

        # Add devices and force select failure
        inner = FakeDevice(name="Inner", parameters=make_parameters(1))
        tracks[0].devices = [inner]
        tracks[0].view.selected_device = inner
        controller.handle(Refresh())
        backend.select_selected_track_device = lambda device: False
        controller.handle(shift_button("SIZE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("SIZE"))
        self.assertIn(DEVICE_SELECT_FAILED_MESSAGE, logs)
        self.assertIn(DEVICE_SELECT_FAILED_MESSAGE, surface.status_messages)

    def test_device_power_and_bank_feedback_for_curated_drift(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        drift_names = [
            ("Osc 1 Wave", 0.0),
            ("Osc 1 Oct", 0.5),
            ("Osc 1 Shape", 0.5),
            ("Osc 1 Gain", 0.5),
            ("Env 1 Attack", 0.25),
            ("LP Freq", 0.5),
            ("LP Res", 0.25),
            ("Env 2 Attack", 0.25),
            ("Osc 2 Wave", 0.0),
            ("LP Type", 0.0),
        ]
        drift = FakeDevice(
            name="Drift",
            parameters=[
                FakeDeviceParameter(name, value)
                for name, value in drift_names
            ],
        )
        tracks[0].devices = [drift]
        tracks[0].view.selected_device = drift
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tap_shift_button(controller, "BROWSE")

        controller.handle(shift_button("CAPTURE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("CAPTURE"))

        self.assertIn("Parameter bank 2/", surface.status_messages[-1])
        self.assertIn("Filter + Filter Env", surface.status_messages[-1])
        self.assertIn("K: LP Freq", surface.status_messages[-1])


class ShiftMixerTests(unittest.TestCase):
    def test_fader_value_scaling_and_feedback(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        mixer = tracks[0].mixer_device
        mixer.volume.value = 0.75

        controller.handle(shift_fader(0, 60))  # seed physical position
        self.assertAlmostEqual(mixer.volume.value, 0.75)
        displays_before = len(surface.shift_displays)
        controller.handle(shift_fader(0, 80))
        expected = value_scaling_step(0.75, 60, 80)
        self.assertAlmostEqual(mixer.volume.value, expected)
        self.assertEqual(controller.shift_display_value, round(expected * 127))
        self.assertEqual(
            surface.status_messages[-1],
            "F1: Track 1 Volume — %d" % round(expected * 127),
        )

        # Once engaged, movement is 1:1.
        while abs(mixer.volume.value - 80 / 127.0) > VALUE_SCALING_LATCH_TOLERANCE:
            controller.handle(shift_fader(0, 90))
            controller.handle(shift_fader(0, 80))
        controller.handle(shift_fader(0, 0))
        self.assertAlmostEqual(mixer.volume.value, 0.0)
        self.assertEqual(surface.status_messages[-1], "F1: Track 1 Volume — 0")

    def test_volume_fader_caps_at_108_without_affecting_other_controls(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        mixer = tracks[0].mixer_device
        mixer.volume.value = 0.5

        # Seed takeover, then move to the physical top: capped at 108/127.
        controller.handle(shift_fader(0, 64))
        controller.handle(shift_fader(0, 127))
        self.assertAlmostEqual(
            mixer.volume.value, TRACK_VOLUME_FADER_MAX_NORM
        )
        self.assertEqual(controller.shift_display_value, 108)
        self.assertEqual(surface.status_messages[-1], "F1: Track 1 Volume — 108")

        # Engagement remains capped while the physical fader is above 108,
        # and responds normally below the cap.
        controller.handle(shift_fader(0, 120))
        self.assertAlmostEqual(
            mixer.volume.value, TRACK_VOLUME_FADER_MAX_NORM
        )
        controller.handle(shift_fader(0, 100))
        self.assertAlmostEqual(mixer.volume.value, 100 / 127.0)
        self.assertEqual(controller.shift_display_value, 100)
        controller.handle(shift_fader(0, 127))
        self.assertAlmostEqual(
            mixer.volume.value, TRACK_VOLUME_FADER_MAX_NORM
        )
        # Send knobs are not capped by the track-volume fader limit.
        send = tracks[0].mixer_device.sends[0]
        send.value = 0.0
        controller.handle(shift_knob(0, 64))
        controller.handle(shift_knob(0, 127))
        self.assertGreater(send.value, TRACK_VOLUME_FADER_MAX_NORM)

        # Device-layer faders are not capped either.
        device = FakeDevice(name="Synth", parameters=make_parameters(8, 0.5))
        tracks[0].devices = [device]
        tracks[0].view.selected_device = device
        tap_shift_button(controller, "TYPE")  # Device Controls layer
        controller.handle(shift_fader(0, 64))
        controller.handle(shift_fader(0, 127))
        self.assertAlmostEqual(device.parameters[4].value, 1.0)
        self.assertEqual(controller.shift_display_value, 127)

    def test_send_slot_cycle_knob_scaling_and_feedback(self):
        song, tracks, _returns = make_shift_song(4, 4, 3)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        self.assertEqual(controller.shift_page.send_index, 0)

        tap_shift_button(controller, "SIZE")
        self.assertEqual(controller.shift_page.send_index, 1)
        self.assertEqual(controller.shift_display_value, 2)
        self.assertEqual(surface.status_messages[-1], "F1: Send slot 2/3 — Send B")

        send = tracks[0].mixer_device.sends[1]
        send.value = 0.0
        controller.handle(shift_knob(0, 64))  # seed
        self.assertAlmostEqual(send.value, 0.0)
        controller.handle(shift_knob(0, 127))
        self.assertGreater(send.value, 0.0)
        self.assertEqual(
            surface.status_messages[-1].split(" — ")[0],
            "F1: Track 1 Send B",
        )

        # SIZE tap cycles forward with wrap; SIZE+encoder is a no-op in Mixer.
        tap_shift_button(controller, "SIZE")
        self.assertEqual(controller.shift_page.send_index, 2)
        tap_shift_button(controller, "SIZE")
        self.assertEqual(controller.shift_page.send_index, 0)
        self.assertEqual(controller.shift_display_value, 1)
        self.assertIn("Send slot 1/3 — Send A", surface.status_messages[-1])

        controller.handle(shift_button("SIZE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("SIZE"))
        self.assertEqual(controller.shift_page.send_index, 0)
        self.assertEqual(controller.shift_track_offset, 0)

    def test_no_sends_is_safe_and_reports_status(self):
        song, tracks, _returns = make_shift_song(4, 4, 0)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_knob(0, 64))
        self.assertIn(NO_SENDS_MESSAGE, surface.status_messages)
        tap_shift_button(controller, "SIZE")
        self.assertIn(NO_SENDS_MESSAGE, surface.status_messages)
        controller.handle(shift_button("SIZE"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("SIZE"))
        self.assertEqual(controller.shift_page.send_index, 0)

    def test_send_slot_change_reengages_value_scaling(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        send_a = tracks[0].mixer_device.sends[0]
        send_b = tracks[0].mixer_device.sends[1]
        send_a.value = 1.0
        send_b.value = 0.0

        # Move knob on Send A to full engagement/write 0.
        controller.handle(shift_knob(0, 127))
        self.assertEqual(send_a.value, 1.0)
        controller.handle(shift_knob(0, 0))
        self.assertAlmostEqual(send_a.value, 0.0)

        tap_shift_button(controller, "SIZE")
        self.assertEqual(controller.shift_page.send_index, 1)
        # First CC after send target change seeds without jumping Send B.
        controller.handle(shift_knob(0, 127))
        self.assertAlmostEqual(send_b.value, 0.0)

    def test_lane_pan_with_s_encoder_all_layers_and_clamping(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        active = add_clip(tracks[0], 0)
        active.fire()
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("S1"))
        controller.handle(shift_encoder(10))
        controller.handle(shift_button_release("S1"))
        self.assertGreater(tracks[0].mixer_device.panning.value, 0.0)
        self.assertEqual(tracks[0].stop_all_calls, 0)
        self.assertIn("Track 1 Pan —", surface.status_messages[-1])

        # Works in Device Controls layer too.
        tap_shift_button(controller, "BROWSE")
        controller.handle(shift_button("S2"))
        controller.handle(shift_encoder(-10))
        controller.handle(shift_button_release("S2"))
        self.assertLess(tracks[1].mixer_device.panning.value, 0.0)
        self.assertIn("Track 2 Pan —", surface.status_messages[-1])

        # Clamp at rails.
        controller.handle(shift_button("S3"))
        for _ in range(400):
            controller.handle(shift_encoder(10))
        controller.handle(shift_button_release("S3"))
        self.assertAlmostEqual(tracks[2].mixer_device.panning.value, 1.0)
        self.assertEqual(controller.shift_display_value, 127)

        controller.handle(shift_button("S4"))
        for _ in range(400):
            controller.handle(shift_encoder(-10))
        controller.handle(shift_button_release("S4"))
        self.assertAlmostEqual(tracks[3].mixer_device.panning.value, -1.0)
        self.assertEqual(controller.shift_display_value, 0)

    def test_lane_pan_failure_and_missing_lane(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        controller.handle(shift_button("S3"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("S3"))
        self.assertIn(NO_LANE_TRACK_MESSAGE, surface.status_messages)

        backend.set_track_pan_normalized = lambda *args: False
        controller.handle(shift_button("S1"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("S1"))
        self.assertIn(PAN_WRITE_FAILED_MESSAGE, logs)
        self.assertIn(PAN_WRITE_FAILED_MESSAGE, surface.status_messages)

    def test_s_buttons_stop_lane_clips_and_leds_track_active_clips(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        slot = add_clip(tracks[0], 0)
        slot.fire()
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        controller.tick()
        self.assertEqual(controller.shift_button_led("S1"), LedState.BRIGHT)
        self.assertEqual(controller.shift_button_led("S2"), LedState.OFF)

        controller.handle(shift_button("S1"))
        self.assertEqual(tracks[0].stop_all_calls, 0)  # stop waits for release
        controller.handle(shift_button_release("S1"))
        self.assertEqual(tracks[0].stop_all_calls, 1)
        self.assertFalse(slot.is_playing)
        self.assertIn("Stopped clips — Track 1", surface.status_messages[-1])
        controller.tick()
        self.assertEqual(controller.shift_button_led("S1"), LedState.OFF)

        controller.handle(shift_button("S2"))
        controller.handle(shift_button_release("S2"))
        self.assertIn("no clip playing", surface.status_messages[-1])

    def test_shift_type_plus_encoder_push_triggers_panic_not_stop_all(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        slot = add_clip(tracks[0], 0)
        slot.fire()
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("TYPE"))
        self.assertTrue(controller.shift_page.has_pressed_controls)
        controller.handle(shift_button("ENCODER_PUSH"))

        self.assertFalse(controller.shift_page.has_pressed_controls)
        self.assertIn(PANIC_MESSAGE, logs)
        self.assertIn(PANIC_MESSAGE, surface.status_messages)
        self.assertTrue(slot.is_playing)
        self.assertEqual(tracks[0].stop_all_calls, 0)

    def test_s_button_blinks_while_stop_is_pending(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        slot = add_clip(tracks[0], 0)
        slot.fire()
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song, clock=clock
        )
        activate_shift(controller)
        controller.tick()
        self.assertEqual(controller.shift_button_led("S1"), LedState.BRIGHT)

        def begin_pending_stop(track_index):
            if track_index != 0:
                return False
            tracks[0].fired_slot_index = -2
            return True

        backend.stop_track_clips = begin_pending_stop
        controller.handle(shift_button("S1"))
        controller.handle(shift_button_release("S1"))
        self.assertTrue(tracks[0].fired_slot_index == -2)
        self.assertEqual(controller.shift_button_led("S1"), LedState.BRIGHT)

        clock.advance(0.25)
        controller.tick()
        self.assertEqual(controller.shift_button_led("S1"), LedState.OFF)

        clock.advance(0.25)
        controller.tick()
        self.assertEqual(controller.shift_button_led("S1"), LedState.BRIGHT)

        # Stop completes: pending flag clears and the LED turns off.
        tracks[0].fired_slot_index = -1
        slot.is_playing = False
        slot.is_triggered = False
        tracks[0].playing_slot_index = -1
        controller.tick()
        self.assertEqual(controller.shift_button_led("S1"), LedState.OFF)

    def test_s_button_pending_stop_blinks_on_song_beats(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        slot = add_clip(tracks[0], 0)
        slot.fire()
        clock = FakeClock(3.7)
        controller, surface, logs, backend = build_controller(
            song, clock=clock
        )
        activate_shift(controller)
        tracks[0].fired_slot_index = -2
        song.start_playing()

        song.current_song_time = 0.10
        controller.tick()
        self.assertEqual(controller.shift_button_led("S1"), LedState.BRIGHT)

        song.current_song_time = 0.60
        controller.tick()
        self.assertEqual(controller.shift_button_led("S1"), LedState.OFF)

        song.current_song_time = 2.10
        controller.tick()
        self.assertEqual(controller.shift_button_led("S1"), LedState.BRIGHT)

    def test_stop_track_failure_and_stop_all(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        slot_a = add_clip(tracks[0], 0)
        slot_b = add_clip(tracks[1], 0)
        slot_a.fire()
        slot_b.fire()
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        backend.stop_track_clips = lambda index: False
        controller.handle(shift_button("S1"))
        controller.handle(shift_button_release("S1"))
        self.assertIn(STOP_TRACK_FAILED_MESSAGE, logs)

        controller.handle(shift_button("ENCODER_PUSH"))
        controller.handle(shift_button_release("ENCODER_PUSH"))
        self.assertFalse(slot_a.is_playing)
        self.assertFalse(slot_b.is_playing)
        self.assertIn("Stopped all clips", surface.status_messages[-1])

        backend.stop_all_clips = lambda: False
        controller.handle(shift_button("ENCODER_PUSH"))
        controller.handle(shift_button_release("ENCODER_PUSH"))
        self.assertIn(STOP_ALL_FAILED_MESSAGE, logs)
        self.assertIn(STOP_ALL_FAILED_MESSAGE, surface.status_messages)

    def test_mixer_cc_stream_reuses_snapshot_without_full_refresh(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        calls = []
        original = backend.session_window_state

        def counting_window_state(*args, **kwargs):
            calls.append(args)
            return original(*args, **kwargs)

        backend.session_window_state = counting_window_state
        for value in (0, 32, 64, 96, 127, 100, 80):
            controller.handle(shift_fader(0, value))
            controller.handle(shift_knob(1, value))
            controller.handle(shift_button("S1"))
            controller.handle(shift_encoder(1))
            controller.handle(shift_button_release("S1"))

        # The snapshot is not rebuilt for the high-rate mixer CC stream.
        self.assertEqual(len(calls), 0)

    def test_mixer_follows_track_window_and_resets_scaling(self):
        song, tracks, _returns = make_shift_song(8, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        tracks[0].mixer_device.volume.value = 0.5
        tracks[1].mixer_device.volume.value = 0.25
        tracks[2].mixer_device.volume.value = 0.9

        controller.handle(shift_fader(0, 64))
        controller.handle(shift_fader(0, 127))
        self.assertAlmostEqual(
            tracks[0].mixer_device.volume.value,
            TRACK_VOLUME_FADER_MAX_NORM,
        )

        controller.handle(shift_encoder(1))  # track window moves right
        self.assertEqual(controller.shift_track_offset, 1)
        # First fader after window change seeds track 2 without jumping.
        controller.handle(shift_fader(0, 64))
        self.assertAlmostEqual(tracks[1].mixer_device.volume.value, 0.25)
        self.assertAlmostEqual(tracks[2].mixer_device.volume.value, 0.9)

    def test_layer_toggle_resets_mixer_value_scaling(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        volume = tracks[0].mixer_device.volume
        volume.value = 0.75
        controller.handle(shift_fader(0, 64))
        controller.handle(shift_fader(0, 127))
        self.assertAlmostEqual(
            volume.value, TRACK_VOLUME_FADER_MAX_NORM
        )

        tap_shift_button(controller, "TYPE")  # Device layer
        tap_shift_button(controller, "TYPE")  # back to Mixer
        volume.value = 0.25
        controller.handle(shift_fader(0, 64))
        self.assertAlmostEqual(volume.value, 0.25)
        controller.handle(shift_fader(0, 127))
        self.assertAlmostEqual(
            volume.value, TRACK_VOLUME_FADER_MAX_NORM
        )

    def test_shift_display_shows_send_slot_context_after_transient_and_error_code(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song, clock=clock
        )
        activate_shift(controller)
        controller.handle(shift_button("S1"))
        controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("S1"))
        self.assertEqual(controller.shift_display_value, 64)

        clock.advance(DISPLAY_TRANSIENT_SECONDS)
        controller.tick()
        self.assertEqual(controller.shift_display_value, 1)  # Send A context

        controller.handle(shift_fader(0, 64))  # seed takeover position
        backend.set_track_volume_normalized = lambda *args: False
        controller.handle(shift_fader(0, 80))
        self.assertEqual(controller.shift_display_value, 99)

    def test_shift_display_holds_while_s_encoder_pan_is_held(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song, clock=clock
        )
        activate_shift(controller)
        controller.handle(shift_button("S1"))
        controller.handle(shift_encoder(1))
        self.assertEqual(controller.shift_display_value, 64)

        clock.advance(DISPLAY_TRANSIENT_SECONDS + 1.0)
        controller.tick()
        self.assertEqual(controller.shift_display_value, 64)

        controller.handle(shift_button_release("S1"))
        controller.tick()
        self.assertEqual(controller.shift_display_value, 1)

    def test_mixer_write_failures_report_status(self):
        song, tracks, _returns = make_shift_song(4, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        backend.set_track_volume_normalized = lambda *args: False
        controller.handle(shift_fader(0, 64))
        controller.handle(shift_fader(0, 127))
        self.assertIn(MIXER_WRITE_FAILED_MESSAGE, logs)
        self.assertIn(MIXER_WRITE_FAILED_MESSAGE, surface.status_messages)

        backend.set_track_send_normalized = lambda *args: False
        send = tracks[0].mixer_device.sends[0]
        send.value = 1.0
        controller.handle(shift_knob(0, 127))
        controller.handle(shift_knob(0, 0))
        self.assertIn(MIXER_WRITE_FAILED_MESSAGE, surface.status_messages)

    def test_knob_alignment_with_sends_and_window(self):
        song, tracks, _returns = make_shift_song(8, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        for track in tracks:
            track.mixer_device.sends[0].value = 0.0
        # Seed at 0 then move to 127 on knob 1 (track 1)
        controller.handle(shift_knob(1, 0))
        controller.handle(shift_knob(1, 127))
        self.assertGreater(tracks[1].mixer_device.sends[0].value, 0.0)
        self.assertEqual(tracks[0].mixer_device.sends[0].value, 0.0)


class ShiftClipModifierTests(unittest.TestCase):
    def test_browse_pad_launches_scene_across_all_tracks_without_changing_target(self):
        song, tracks, _returns = make_shift_song(6, 4, 2)
        anchor = add_clip(tracks[0], 0, name="Anchor")
        scene_slots = [
            add_clip(track, 1, name="Scene 2 Clip")
            for track in tracks
        ]
        song.select_track(tracks[0], 0)
        selected_before = song.view.selected_track
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("BROWSE"))
        controller.handle(shift_pad(5))  # row 1, column 1 -> scene 2
        controller.handle(shift_pad_release(5))
        controller.handle(shift_button_release("BROWSE"))

        self.assertEqual(len(song.scenes[1].fire_calls), 1)
        self.assertEqual(len(anchor.fire_calls), 0)
        for slot in scene_slots:
            self.assertEqual(len(slot.fire_calls), 1)
        self.assertIs(song.view.highlighted_clip_slot, anchor)
        self.assertIs(song.view.selected_track, selected_before)
        self.assertEqual(controller.shift_pad_layer, ShiftPadLayer.CLIP_GRID)
        self.assertEqual(controller.shift_display_value, 2)
        self.assertIn(
            "F1: Launched scene 2 — Scene 2",
            surface.status_messages[-1],
        )

    def test_browse_pad_launches_scene_using_visible_scene_offset(self):
        song, tracks, _returns = make_shift_song(2, 8, 2)
        slots = []
        for scene_index in range(8):
            slots.append(add_clip(tracks[0], scene_index, name="S%d" % scene_index))
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        # Move the 4-row window down to scenes 5-8.
        controller.handle(shift_button("BROWSE"))
        for _ in range(4):
            controller.handle(shift_encoder(1))
        controller.handle(shift_button_release("BROWSE"))
        self.assertEqual(controller.shift_scene_offset, 4)

        controller.handle(shift_button("BROWSE"))
        controller.handle(shift_pad(4))  # row 1 -> global scene index 5
        controller.handle(shift_button_release("BROWSE"))

        self.assertEqual(len(song.scenes[5].fire_calls), 1)
        self.assertEqual(controller.shift_display_value, 6)
        self.assertIn(
            "F1: Launched scene 6 — Scene 6",
            surface.status_messages[-1],
        )

    def test_browse_pad_reports_missing_and_failed_scene(self):
        song, tracks, _returns = make_shift_song(4, 3, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        controller.handle(shift_button("BROWSE"))
        controller.handle(shift_pad(12))  # row 3 -> scene index 3 missing
        controller.handle(shift_button_release("BROWSE"))
        self.assertIn(NO_SCENE_MESSAGE, surface.status_messages)
        self.assertEqual(controller.shift_pad_layer, ShiftPadLayer.CLIP_GRID)

        backend.launch_scene = lambda *args: False
        controller.handle(shift_button("BROWSE"))
        controller.handle(shift_pad(0))
        controller.handle(shift_button_release("BROWSE"))
        self.assertIn(SCENE_LAUNCH_FAILED_MESSAGE, logs)
        self.assertIn(SCENE_LAUNCH_FAILED_MESSAGE, surface.status_messages)

    def test_capture_pad_duplicates_clip_and_suppresses_record_toggle(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        source = add_clip(tracks[0], 0, name="Source")
        source.clip.add_new_notes(
            {
                "notes": [
                    {
                        "pitch": 60,
                        "start_time": 0.0,
                        "duration": 0.25,
                        "velocity": 100,
                    }
                ]
            }
        )
        add_clip(tracks[0], 1, name="Occupied")
        other_playing = add_clip(tracks[1], 0, name="Other")
        other_playing.fire()
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("CAPTURE"))
        controller.handle(shift_pad(0))
        controller.handle(shift_pad_release(0))
        controller.handle(shift_button_release("CAPTURE"))

        target = tracks[0].clip_slots[2]
        self.assertTrue(target.has_clip)
        self.assertEqual(target.clip.name, "Source")
        self.assertEqual(len(target.clip.notes), 1)
        self.assertFalse(target.is_playing)
        self.assertTrue(other_playing.is_playing)
        self.assertIs(song.view.highlighted_clip_slot, target)
        self.assertIs(backend.selected_clip_slot(), target)
        self.assertEqual(controller.clip_kind.name, "MIDI")
        self.assertEqual(controller.shift_display_value, 3)
        self.assertIn(
            "F1: Duplicated clip — Track 1 / Scene 1 → Scene 3 — Source",
            surface.status_messages[-1],
        )
        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)

        # Basic REVERSE undoes the duplicate.
        controller.handle(PadRelease(index=0, page=PAGE_BASIC))
        controller.handle(ButtonPress(name="REVERSE", page=PAGE_BASIC))
        controller.handle(ButtonRelease(name="REVERSE", page=PAGE_BASIC))
        self.assertFalse(target.has_clip)
        self.assertEqual(song.undo_calls, 1)

    def test_capture_pad_duplicate_refusals_and_suppression(self):
        song, tracks, _returns = make_shift_song(1, 3, 2)
        slot = add_clip(tracks[0], 0, name="Source")
        add_clip(tracks[0], 1, name="Occupied")
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("CAPTURE"))
        slot.is_recording = True
        controller.handle(shift_pad(0))
        self.assertIn(CLIP_RECORDING_MESSAGE, surface.status_messages)
        slot.is_recording = False

        slot.is_triggered = True
        slot.will_record_on_start = True
        controller.handle(shift_pad(0))
        self.assertIn(CLIP_RECORDING_MESSAGE, surface.status_messages)
        slot.is_triggered = False
        slot.will_record_on_start = False

        # Empty source is refused.
        controller.handle(shift_pad(8))  # row 2 -> scene 3, empty slot
        self.assertIn(EMPTY_CLIP_SLOT_MESSAGE, surface.status_messages)

        # Occupied scene 2 plus occupied scene 1? Make all slots full.
        add_clip(tracks[0], 2, name="Last")
        controller.handle(shift_pad(0))
        self.assertIn(NO_EMPTY_CLIP_SLOT_MESSAGE, surface.status_messages)

        backend.next_empty_clip_slot_index = lambda *args: 1
        backend.duplicate_session_clip = lambda *args: False
        controller.handle(shift_pad(0))
        controller.handle(shift_button_release("CAPTURE"))
        self.assertIn(DUPLICATE_CLIP_FAILED_MESSAGE, logs)
        self.assertIn(DUPLICATE_CLIP_FAILED_MESSAGE, surface.status_messages)
        self.assertFalse(controller.recording)
        self.assertFalse(song.session_record)

    def test_reverse_pad_deletes_clip_without_toggling_detail_view(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        source = add_clip(tracks[0], 0, name="Delete Me")
        song.view.highlighted_clip_slot = source
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("REVERSE"))
        controller.handle(shift_pad(0))
        controller.handle(shift_pad_release(0))
        controller.handle(shift_button_release("REVERSE"))

        self.assertFalse(source.has_clip)
        self.assertEqual(backend.detail_view_state(), "hidden")
        self.assertEqual(controller.clip_kind.name, "EMPTY")
        self.assertIn(
            "F1: Deleted clip — Track 1 / Scene 1 — Delete Me",
            surface.status_messages[-1],
        )

    def test_reverse_pad_delete_stops_playing_clip_and_is_undoable(self):
        song, tracks, _returns = make_shift_song(1, 2, 2)
        source = add_clip(tracks[0], 0, name="Playing")
        source.fire()
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("REVERSE"))
        controller.handle(shift_pad(0))
        controller.handle(shift_button_release("REVERSE"))

        self.assertFalse(source.has_clip)
        self.assertFalse(source.is_playing)
        self.assertFalse(source.is_triggered)
        song.undo()
        self.assertTrue(source.has_clip)
        self.assertEqual(source.clip.name, "Playing")

    def test_reverse_pad_delete_refusals_and_suppression(self):
        song, tracks, _returns = make_shift_song(1, 3, 2)
        slot = add_clip(tracks[0], 0, name="Source")
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("REVERSE"))
        controller.handle(shift_pad(4))  # empty scene 2
        self.assertIn(EMPTY_CLIP_SLOT_MESSAGE, surface.status_messages)

        slot.is_recording = True
        controller.handle(shift_pad(0))
        self.assertIn(CLIP_RECORDING_MESSAGE, surface.status_messages)
        self.assertTrue(slot.has_clip)
        slot.is_recording = False
        slot.is_triggered = True
        slot.will_record_on_start = True
        controller.handle(shift_pad(0))
        self.assertIn(CLIP_RECORDING_MESSAGE, surface.status_messages)
        slot.is_triggered = False
        slot.will_record_on_start = False

        backend.delete_session_clip = lambda *args: False
        controller.handle(shift_pad(0))
        controller.handle(shift_button_release("REVERSE"))
        self.assertIn(DELETE_CLIP_FAILED_MESSAGE, logs)
        self.assertIn(DELETE_CLIP_FAILED_MESSAGE, surface.status_messages)
        self.assertTrue(slot.has_clip)
        self.assertEqual(backend.detail_view_state(), "hidden")

    def test_multiple_or_wrong_layer_modifiers_are_safe_noops(self):
        song, tracks, _returns = make_shift_song(2, 2, 2)
        slot = add_clip(tracks[0], 0, name="Source")
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("BROWSE"))
        controller.handle(shift_button("CAPTURE"))
        controller.handle(shift_pad(0))
        controller.handle(shift_button_release("CAPTURE"))
        controller.handle(shift_button_release("BROWSE"))
        self.assertEqual(len(slot.fire_calls), 0)
        self.assertEqual(controller.shift_pad_layer, ShiftPadLayer.CLIP_GRID)
        self.assertFalse(controller.recording)
        self.assertIn(MULTIPLE_CLIP_MODIFIERS_MESSAGE, surface.status_messages)

        tap_shift_button(controller, "BROWSE")
        self.assertEqual(
            controller.shift_pad_layer, ShiftPadLayer.TRACK_CONTROLS
        )
        controller.handle(shift_button("BROWSE"))
        controller.handle(shift_pad(1))  # select track 2 in Track Controls
        controller.handle(shift_button_release("BROWSE"))
        self.assertIs(song.view.selected_track, tracks[0])
        self.assertEqual(
            controller.shift_pad_layer, ShiftPadLayer.TRACK_CONTROLS
        )
        self.assertIn(CLIP_ACTIONS_LAYER_MESSAGE, surface.status_messages)


class ShiftViewToggleTests(unittest.TestCase):
    def test_reverse_toggles_detail_view_and_led_states(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        add_clip(tracks[0], 0)
        song.view.highlighted_clip_slot = tracks[0].clip_slots[0]
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)
        self.assertEqual(controller.shift_button_led("REVERSE"), LedState.OFF)

        tap_shift_button(controller, "REVERSE")
        self.assertEqual(backend.detail_view_state(), "clip")
        self.assertEqual(controller.shift_button_led("REVERSE"), LedState.DIM)
        self.assertIn("Clip View", surface.status_messages[-1])

        tap_shift_button(controller, "REVERSE")
        self.assertEqual(backend.detail_view_state(), "device")
        self.assertEqual(controller.shift_button_led("REVERSE"), LedState.BRIGHT)
        self.assertIn("Device View", surface.status_messages[-1])

        tap_shift_button(controller, "REVERSE")
        self.assertEqual(backend.detail_view_state(), "clip")
        self.assertEqual(controller.shift_button_led("REVERSE"), LedState.DIM)

    def test_hidden_view_without_clip_opens_device_view(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        song.view.highlighted_clip_slot = tracks[0].clip_slots[1]
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("REVERSE"))
        controller.handle(shift_button_release("REVERSE"))
        self.assertEqual(backend.detail_view_state(), "device")
        self.assertIn("Device View", surface.status_messages[-1])

    def test_view_toggle_failure_reports_status(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        backend.toggle_clip_device_view = lambda: None
        activate_shift(controller)

        controller.handle(shift_button("REVERSE"))
        controller.handle(shift_button_release("REVERSE"))
        self.assertIn(CLIP_DEVICE_VIEW_FAILED_MESSAGE, logs)
        self.assertIn(CLIP_DEVICE_VIEW_FAILED_MESSAGE, surface.status_messages)

    def test_basic_reverse_still_undoes(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        controller.handle(ButtonPress(name="REVERSE", page=PAGE_BASIC))
        controller.handle(ButtonRelease(name="REVERSE", page=PAGE_BASIC))
        self.assertEqual(song.undo_calls, 1)
        self.assertEqual(backend.detail_view_state(), "hidden")


class ShiftGlobalControlsTests(unittest.TestCase):
    def test_sync_and_quant_on_shift_page(self):
        song, tracks, _returns = make_shift_song(2, 4, 2)
        controller, surface, logs, backend = build_controller(song)
        activate_shift(controller)

        controller.handle(shift_button("SYNC"))
        self.assertTrue(song.is_playing)
        self.assertEqual(controller.shift_button_led("SYNC"), LedState.BRIGHT)
        controller.handle(shift_button_release("SYNC"))

        controller.handle(shift_button("SYNC"))
        self.assertFalse(song.is_playing)
        self.assertEqual(controller.shift_button_led("SYNC"), LedState.OFF)
        controller.handle(shift_button_release("SYNC"))

        controller.handle(shift_button("QUANT"))
        controller.handle(shift_button_release("QUANT"))
        self.assertEqual(
            controller.record_quantization.name, "SIXTEENTH_TRIPLET"
        )
        self.assertEqual(controller.shift_display_value, 116)


if __name__ == "__main__":
    unittest.main()
