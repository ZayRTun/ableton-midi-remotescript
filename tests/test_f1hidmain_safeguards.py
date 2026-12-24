"""Live-show safeguards and error handling tests for F1HidMain.

Covers callback exception boundaries and per-source rate-limited logging,
reentrant refresh deferral, the 8-second stale-input watchdog across
layers/modes, the TYPE+ENCODER_PUSH panic release across layers/precedence,
disconnect cleanup, helper death/restart rate limiting and full-feedback
resend, latched error codes/prefix conventions, and silent-failure audits.
"""

import os
import unittest
from unittest import mock

from F1HidMain import control_map
from F1HidMain.backend import (
    BAR_BEATS,
    LomLiveBackend,
)
from F1HidMain.controller import (
    ERROR_CODE_ACTION,
    ERROR_CODE_BRIDGE,
    ERROR_CODE_CLIP,
    ERROR_CODE_OTHER,
    ERROR_CODE_PARAMETER,
    ERROR_CODE_RECORD,
    ERROR_CODE_STALE_INPUT,
    INPUT_STALE_TIMEOUT_SECONDS,
    PANIC_MESSAGE,
    STALE_INPUT_MESSAGE,
    HidController,
)
from F1HidMain.device_controls import (
    NO_CONTEXT_DEVICE_MESSAGE,
    PARAMETER_WRITE_FAILED_MESSAGE,
)
from F1HidMain.device_layer import (
    DEVICE_SELECT_FAILED_MESSAGE,
    DEVICE_TOGGLE_FAILED_MESSAGE,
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
from F1HidMain.helper_client import F1HidSurface
from F1HidMain.mixer_layer import (
    MIXER_WRITE_FAILED_MESSAGE,
    TRACK_CONTROL_FAILED_MESSAGE,
)
from F1HidMain.page_copy import COPY_FAILED_MESSAGE, COPY_RECORDING_MESSAGE
from F1HidMain.recording import (
    RECORD_FAILED_MESSAGE,
    RECORD_STEPS_MODE_MESSAGE,
    RECORD_UNAVAILABLE_MESSAGE,
)
from F1HidMain.sequencer_state import (
    MISSING_BRIDGE_MESSAGE,
    ROOT_WRITE_FAILED_MESSAGE,
    SCALE_WRITE_FAILED_MESSAGE,
)
from F1HidMain.sequencer_steps import (
    CLIP_CREATE_FAILED_MESSAGE,
    LOOP_RECORDING_MESSAGE,
    LOOP_WRITE_FAILED_MESSAGE,
    STEP_EDIT_FAILED_MESSAGE,
)
from F1HidMain.session_layer import (
    CLIP_FOCUS_FAILED_MESSAGE,
    CLIP_LAUNCH_FAILED_MESSAGE,
    STOP_TRACK_FAILED_MESSAGE,
)
from tests.fakes.f1hid import FakeHidHelper, FakeSurfaceOutput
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
    make_drum_rack,
)
from tests.fakes.surface import FakeNoteBridge

install_fake_framework()


class FakeClock:
    def __init__(self, now=0.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class TrackingBridge(FakeNoteBridge):
    def __init__(self):
        super(TrackingBridge, self).__init__()
        self.release_all_calls = 0

    def release_all_notes(self):
        self.release_all_calls += 1
        self.events.append(("release_all",))


def make_melodic_song(parameters=8, clip_length=None, notes=None):
    params = [
        FakeDeviceParameter(
            name="P%d" % index, value=0.5, min=0.0, max=1.0
        )
        for index in range(parameters)
    ]
    device = FakeDevice(name="Drift", parameters=params)
    track = FakeTrack(name="Synth", devices=[device], clip_slots_count=1)
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=0,
        scale_name="Major",
        scale_intervals=(0, 2, 4, 5, 7, 9, 11),
        scale_catalog=[
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Minor", [0, 2, 3, 5, 7, 8, 10]),
        ],
    )
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes({"notes": list(notes)})
    return song, track, device, params


def make_session_song(track_count=2, scene_count=4, with_clip=True):
    tracks = []
    for index in range(track_count):
        track = FakeTrack(
            name="Track %d" % (index + 1),
            devices=[FakeDevice(name="Drift")],
            clip_slots_count=scene_count,
        )
        tracks.append(track)
    scenes = [FakeScene(name="Scene %d" % (i + 1)) for i in range(scene_count)]
    song = FakeSong(tracks=tracks, scenes=scenes)
    if tracks:
        song.select_track(tracks[0])
    if with_clip and tracks and getattr(tracks[0], "clip_slots", None):
        tracks[0].clip_slots[0]._clip = FakeClip(4.0, name="Clip")
    return song, tracks


def make_drum_song(populated=(36, 38), clip_length=None, notes=None):
    rack = make_drum_rack(populated)
    track = FakeTrack(name="Drums", devices=[rack], clip_slots_count=1)
    song = FakeSong(tracks=[track])
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes({"notes": list(notes)})
    return song, track, rack


def note(pitch, start, duration=0.25, velocity=100):
    return {
        "pitch": pitch,
        "start_time": start,
        "duration": duration,
        "velocity": velocity,
    }


class ControllerSafetyMixin:
    def make_controller(
        self,
        song=None,
        backend=None,
        with_bridge=True,
        clock=None,
        session_highlight=None,
    ):
        if song is None:
            song = FakeSong()
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock()
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
            session_highlight=session_highlight,
        )
        self.bridge = None
        if with_bridge:
            self.bridge = TrackingBridge()
            self.controller.set_bridge(self.bridge)
        return self.controller

    @property
    def handler(self):
        return self.controller._active_handler()

    @property
    def sequencer(self):
        return self.controller._handlers["SEQUENCER"]

    @property
    def keys(self):
        return self.sequencer._keys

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

    def enter_layer(self, index):
        self.press("SHIFT")
        self.pad_press(index)
        self.pad_release(index)
        self.release("SHIFT")

    def enter_sequencer(self, clear=False):
        self.enter_layer(3)
        if clear:
            self.surface.statuses.clear()
            self.surface.displays.clear()

    def enter_steps(self, clear=False):
        self.enter_sequencer(clear=False)
        self.tap("BROWSE")
        if clear:
            self.surface.statuses.clear()
            self.surface.displays.clear()

    def enter_keys_overlay(self):
        self.enter_sequencer()
        self.press("TYPE")
        self.clock.advance(0.51)
        self.controller.tick()
        self.release("TYPE")
        self.assertTrue(self.keys.overlay_active)

    def settle_display(self):
        self.clock.advance(2.1)
        self.controller.tick()

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None


class ControllerSafetyTestCase(ControllerSafetyMixin, unittest.TestCase):
    pass


# ---------------------------------------------------------------------------
# Callback boundaries and per-source logging (Live shell)
# ---------------------------------------------------------------------------


class ObservableSongView:
    """FakeSong view supporting every listener the shell observes."""

    def __init__(self):
        self.selected_track = None
        self.selected_scene = None
        self._highlighted_clip_slot = None
        self.listeners = {
            "highlighted_clip_slot": [],
            "selected_track": [],
            "selected_scene": [],
        }

    @property
    def highlighted_clip_slot(self):
        return self._highlighted_clip_slot

    @highlighted_clip_slot.setter
    def highlighted_clip_slot(self, value):
        self._highlighted_clip_slot = value
        for callback in list(self.listeners["highlighted_clip_slot"]):
            callback()

    def add_highlighted_clip_slot_listener(self, callback):
        self.listeners["highlighted_clip_slot"].append(callback)

    def remove_highlighted_clip_slot_listener(self, callback):
        if callback in self.listeners["highlighted_clip_slot"]:
            self.listeners["highlighted_clip_slot"].remove(callback)

    def add_selected_track_listener(self, callback):
        self.listeners["selected_track"].append(callback)

    def remove_selected_track_listener(self, callback):
        if callback in self.listeners["selected_track"]:
            self.listeners["selected_track"].remove(callback)

    def add_selected_scene_listener(self, callback):
        self.listeners["selected_scene"].append(callback)

    def remove_selected_scene_listener(self, callback):
        if callback in self.listeners["selected_scene"]:
            self.listeners["selected_scene"].remove(callback)

    def select_device(self, device, force=False):
        track = self.selected_track
        if track is not None and getattr(track, "view", None) is not None:
            track.view.selected_device = device

    def emit(self, name):
        for callback in list(self.listeners[name]):
            callback()


class ObservableSong(FakeSong):
    def __init__(self, *args, **kwargs):
        super(ObservableSong, self).__init__(*args, **kwargs)
        self.view = ObservableSongView()
        self._tracks_listeners = []
        self._scenes_listeners = []

    def add_tracks_listener(self, callback):
        self._tracks_listeners.append(callback)

    def remove_tracks_listener(self, callback):
        if callback in self._tracks_listeners:
            self._tracks_listeners.remove(callback)

    def add_scenes_listener(self, callback):
        self._scenes_listeners.append(callback)

    def remove_scenes_listener(self, callback):
        if callback in self._scenes_listeners:
            self._scenes_listeners.remove(callback)

    def emit_tracks(self):
        for callback in list(self._tracks_listeners):
            callback()

    def emit_scenes(self):
        for callback in list(self._scenes_listeners):
            callback()


class ShellBoundaryTestCase(unittest.TestCase):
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
        ShellSpawnedHelper.instances = []
        main_module.F1HidHelper = ShellSpawnedHelper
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
        self.song = ObservableSong(
            tracks=[
                FakeTrack(
                    name="Synth",
                    devices=[FakeDevice(name="Drift")],
                    clip_slots_count=2,
                )
            ],
            scenes=[FakeScene(name="Scene 1"), FakeScene(name="Scene 2")],
        )
        self.song.select_track(self.song.tracks[0])
        self.c_instance = FakeCInstance(self.song)
        self.bridge_c_instance = FakeCInstance(self.song)

    def make_main(self):
        return self.create_main(self.c_instance)

    def find_control(self, main, cc):
        for control in main.controls:
            if control.message_identifier() == cc:
                return control
        raise AssertionError("No registered control for CC %d" % cc)

    def send(self, main, cc, value):
        self.find_control(main, cc).receive_value(value)

    def tap_cc(self, main, cc):
        self.send(main, cc, 127)
        self.send(main, cc, 0)


class ShellSpawnedHelper(FakeHidHelper):
    instances = []

    def __init__(self, helper_path, *args, **kwargs):
        super(ShellSpawnedHelper, self).__init__(helper_path, *args, **kwargs)
        ShellSpawnedHelper.instances.append(self)


class ListenerRegistrationTests(ShellBoundaryTestCase):
    def test_all_live_listeners_register_and_remove_on_disconnect(self):
        main = self.make_main()
        song = self.song
        view = song.view
        self.assertEqual(len(view.listeners["highlighted_clip_slot"]), 1)
        self.assertEqual(len(view.listeners["selected_track"]), 1)
        self.assertEqual(len(view.listeners["selected_scene"]), 1)
        self.assertEqual(len(song._tracks_listeners), 1)
        self.assertEqual(len(song._scenes_listeners), 1)
        self.assertEqual(len(song._is_playing_listeners), 1)
        self.assertEqual(len(song._current_song_time_listeners), 1)

        main.disconnect()

        for name in (
            "highlighted_clip_slot",
            "selected_track",
            "selected_scene",
        ):
            self.assertEqual(view.listeners[name], [], name)
        self.assertEqual(song._tracks_listeners, [])
        self.assertEqual(song._scenes_listeners, [])
        self.assertEqual(song._is_playing_listeners, [])
        self.assertEqual(song._current_song_time_listeners, [])

    def test_listeners_survive_missing_optional_view_methods(self):
        # FakeSongView in the base fakes only offers highlighted_clip_slot;
        # registering must stay defensive and not crash.
        class PlainView:
            def __init__(self):
                self.callbacks = []

            @property
            def highlighted_clip_slot(self):
                return None

            def add_highlighted_clip_slot_listener(self, callback):
                self.callbacks.append(callback)

            def remove_highlighted_clip_slot_listener(self, callback):
                if callback in self.callbacks:
                    self.callbacks.remove(callback)

        song = FakeSong()
        song.view = PlainView()
        main = self.create_main(FakeCInstance(song))
        self.assertEqual(len(song.view.callbacks), 1)
        main.disconnect()
        self.assertEqual(song.view.callbacks, [])


class CallbackExceptionBoundaryTests(ShellBoundaryTestCase, ControllerSafetyMixin):
    def _assert_boundary(self, source, trigger):
        main = self.make_main()
        try:
            with self.subTest(source=source):
                trigger(main)
        finally:
            main.disconnect()
        self.assertTrue(
            any(
                ("F1HidMain: %s callback failed" % source) in line
                for line in self.c_instance.logs
            ),
            (source, self.c_instance.logs),
        )

    def test_control_event_callback_exception_is_contained(self):
        def trigger(main):
            def fail(event):
                raise RuntimeError("control boom")

            main._controller.handle = fail
            self.send(main, control_map.SYNC_CC, 127)

        self._assert_boundary("control", trigger)

    def test_highlighted_clip_listener_exception_is_contained(self):
        def trigger(main):
            def fail():
                raise RuntimeError("view boom")

            main._backend.prefer_highlighted_clip_slot = fail
            self.song.view.emit("highlighted_clip_slot")

        self._assert_boundary("highlighted_clip_slot", trigger)

    def test_selected_track_listener_exception_is_contained(self):
        def trigger(main):
            def fail():
                raise RuntimeError("track selection boom")

            main._backend.prefer_selected_track = fail
            self.song.view.emit("selected_track")

        self._assert_boundary("selected_track", trigger)

    def test_selected_scene_listener_exception_is_contained(self):
        def trigger(main):
            def fail(event):
                raise RuntimeError("scene selection boom")

            main._controller.handle = fail
            self.song.view.emit("selected_scene")

        self._assert_boundary("selected_scene", trigger)

    def test_track_list_listener_exception_is_contained(self):
        def trigger(main):
            def fail(event):
                raise RuntimeError("tracks boom")

            main._controller.handle = fail
            self.song.emit_tracks()

        self._assert_boundary("track_list", trigger)

    def test_scene_list_listener_exception_is_contained(self):
        def trigger(main):
            def fail(event):
                raise RuntimeError("scenes boom")

            main._controller.handle = fail
            self.song.emit_scenes()

        self._assert_boundary("scene_list", trigger)

    def test_transport_listener_exception_is_contained(self):
        def trigger(main):
            def fail():
                raise RuntimeError("transport boom")

            main._controller.refresh_transport_led = fail
            self.song.is_playing = True

        self._assert_boundary("transport", trigger)

    def test_song_time_listener_exception_is_contained(self):
        def trigger(main):
            def fail():
                raise RuntimeError("song time boom")

            main._controller.tick = fail
            self.song.current_song_time = 1.0

        self._assert_boundary("song_time", trigger)

    def test_refresh_helper_exception_is_contained(self):
        def trigger(main):
            def fail(event):
                raise RuntimeError("refresh boom")

            main._controller.handle = fail
            main._refresh_from_live()

        self._assert_boundary("refresh", trigger)

    def test_poll_tick_exception_is_contained(self):
        def trigger(main):
            def fail():
                raise RuntimeError("poll boom")

            main._controller.tick = fail
            main._poll_playback()

        self._assert_boundary("poll", trigger)

    def test_helper_poll_exception_is_contained_and_tick_still_runs(self):
        main = self.make_main()
        ticks = []
        original_tick = main._controller.tick

        def fail_poll():
            raise RuntimeError("helper poll boom")

        def count_tick():
            ticks.append(1)
            return original_tick()

        try:
            main._output.poll = fail_poll
            main._controller.tick = count_tick
            main._poll_playback()  # must not raise
        finally:
            main.disconnect()
        self.assertTrue(
            any(
                "F1HidMain: hid_poll callback failed" in line
                for line in self.c_instance.logs
            )
        )
        self.assertEqual(ticks, [1])

    def test_helper_resend_exception_is_contained_and_tick_still_runs(self):
        main = self.make_main()
        ticks = []
        original_tick = main._controller.tick

        def count_tick():
            ticks.append(1)
            return original_tick()

        try:
            main._output.poll = lambda: True
            main._controller.resend_all_feedback = lambda: (_ for _ in ()).throw(
                RuntimeError("resend boom")
            )
            main._controller.tick = count_tick
            main._poll_playback()
        finally:
            main.disconnect()
        self.assertTrue(
            any(
                "F1HidMain: hid_poll callback failed" in line
                for line in self.c_instance.logs
            )
        )
        self.assertEqual(ticks, [1])

    def test_callback_errors_are_rate_limited_per_source(self):
        main = self.make_main()
        try:
            with mock.patch(
                "F1HidMain.main.time.monotonic",
                side_effect=[0.0, 0.5, 1.0, 2.1, 2.2],
            ):
                main._log_callback_error("alpha", ValueError("one"))
                main._log_callback_error("beta", ValueError("two"))
                main._log_callback_error("alpha", ValueError("again"))
                main._log_callback_error("alpha", ValueError("later"))
                main._log_callback_error("beta", ValueError("later beta"))
        finally:
            main.disconnect()
        alpha_lines = [
            line for line in self.c_instance.logs
            if "alpha callback failed" in line
        ]
        beta_lines = [
            line for line in self.c_instance.logs
            if "beta callback failed" in line
        ]
        self.assertEqual(len(alpha_lines), 2)
        self.assertIn("'one'", alpha_lines[0])
        self.assertIn("'later'", alpha_lines[1])
        self.assertEqual(len(beta_lines), 1)
        self.assertIn("'two'", beta_lines[0])

    def test_controller_event_and_tick_boundaries_contain_exceptions(self):
        controller = self.make_controller()
        handler = controller._active_handler()

        def fail_pad(*args, **kwargs):
            raise RuntimeError("handler event boom")

        handler.handle_pad_press = fail_pad
        controller.handle(PadPress(index=0))  # must not raise
        self.assertTrue(
            any(
                "F1HidMain: event callback failed" in line
                for line in self.logs
            )
        )

        def fail_tick():
            raise RuntimeError("handler tick boom")

        handler.tick = fail_tick
        controller.tick()  # must not raise
        self.assertTrue(
            any(
                "F1HidMain: tick callback failed" in line
                for line in self.logs
            )
        )
        self.assertFalse(controller._handling_event)


# ---------------------------------------------------------------------------
# Reentrancy and deferred refresh
# ---------------------------------------------------------------------------


class RefreshingSessionBackend(LomLiveBackend):
    def __init__(self, song):
        super(RefreshingSessionBackend, self).__init__(song)
        self.controller = None
        self.refresh_triggered = 0
        self.refresh_count_inside_listener = None

    def launch_session_clip(self, track_index, scene_index):
        result = super(RefreshingSessionBackend, self).launch_session_clip(
            track_index, scene_index
        )
        if self.controller is not None and self.refresh_triggered == 0:
            self.refresh_triggered += 1
            before = len(self.controller._surface.statuses)
            self.controller.handle(Refresh())
            self.refresh_count_inside_listener = (
                len(self.controller._surface.statuses) == before
            )
        return result


class ReentrancyTests(ControllerSafetyTestCase):
    def test_nested_refresh_from_backend_write_is_deferred_processed_once(self):
        song, tracks = make_session_song()
        backend = RefreshingSessionBackend(song)
        self.make_controller(song=song, backend=backend)
        backend.controller = self.controller
        refresh_calls = []
        original_refresh = self.handler.refresh

        def counting_refresh():
            refresh_calls.append(1)
            return original_refresh()

        self.handler.refresh = counting_refresh
        self.pad_press(0)
        self.assertEqual(backend.refresh_triggered, 1)
        # The nested Refresh returned without running refresh_state inside the
        # event handler (deferred), then the pending refresh ran once after.
        self.assertTrue(backend.refresh_count_inside_listener)
        self.assertEqual(len(refresh_calls), 2)  # handler refresh + pending
        self.assertFalse(self.controller._handling_event)
        self.assertFalse(self.controller._refresh_pending)
        self.assertEqual(tracks[0].clip_slots[0].fire_calls[0][0], ())
        self.assertEqual(self.last_status()[:2], "F1")
        self.assertIn("Launched", self.last_status())

    def test_nested_refresh_from_inside_refresh_state_is_deferred_once(self):
        self.make_controller(song=FakeSong())
        refresh_calls = []
        original_refresh = self.handler.refresh

        def nested_refresh():
            refresh_calls.append(1)
            original_refresh()
            if len(refresh_calls) == 1:
                self.controller.handle(Refresh())

        self.handler.refresh = nested_refresh
        self.controller.handle(Refresh())
        self.assertEqual(len(refresh_calls), 2)
        self.assertFalse(self.controller._in_refresh_state)
        self.assertFalse(self.controller._refresh_pending)

    def test_reentrant_refresh_during_step_edit_keeps_state_coherent(self):
        song, track, _device, _params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        backend = LomLiveBackend(song)
        self.make_controller(song=song, backend=backend)
        self.enter_steps()
        original_update = backend.update_clip_notes
        triggered = []

        def update_with_refresh(updates, tolerance):
            result = original_update(updates, tolerance)
            if not triggered:
                triggered.append(1)
                self.controller.handle(Refresh())
            return result

        backend.update_clip_notes = update_with_refresh
        clip = track.clip_slots[0].clip
        self.pad_press(0)
        self.controller.handle(KnobValue(index=0, value=64 << 7))
        self.controller.handle(KnobValue(index=0, value=65 << 7))
        self.assertFalse(triggered)
        self.pad_release(0)
        self.assertEqual(len(triggered), 1)
        self.assertEqual(
            [(n.pitch, n.start_time, n.velocity) for n in clip.notes],
            [(60, 0.0, 101)],
        )
        self.assertIsNone(self.steps.held_step_index)
        self.assertFalse(self.controller._handling_event)
        self.assertFalse(self.controller._refresh_pending)


# ---------------------------------------------------------------------------
# Stale-input watchdog
# ---------------------------------------------------------------------------


class WatchdogTests(ControllerSafetyTestCase):
    def test_timeout_constant_is_eight_seconds(self):
        self.assertEqual(INPUT_STALE_TIMEOUT_SECONDS, 8.0)
        self.assertEqual(
            STALE_INPUT_MESSAGE, "F1HidMain: released stale input state"
        )

    def test_idle_controller_never_triggers_watchdog(self):
        self.make_controller(song=FakeSong())
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS * 3)
        self.controller.tick()
        self.assertNotIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertIsNone(self.controller._display.error_code)

    def test_held_input_does_not_trigger_before_8s_and_refresh_resets_on_input(self):
        self.make_controller(song=FakeSong())
        self.pad_press(0)  # Session grid: creates/launches or empty status
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS - 0.1)
        self.controller.tick()
        self.assertEqual(self.controller.held_pads, frozenset({0}))
        self.clock.advance(0.05)
        # A non-Refresh input resets the stale timer.
        self.controller.handle(EncoderDelta(delta=1))
        self.clock.advance(7.0)
        self.controller.tick()
        self.assertEqual(self.controller.held_pads, frozenset({0}))
        # Refresh must not reset the input timer.
        self.clock.advance(1.0)
        self.controller.handle(Refresh())
        self.clock.advance(0.5)
        self.controller.tick()
        self.assertEqual(self.controller.held_pads, frozenset())
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )
        self.assertEqual(
            self.surface.last_display()[:2], ("9", "6")
        )
        self.assertAlmostEqual(
            self.controller.last_input_at, self.clock.now, places=6
        )

    def test_shift_layer_menu_is_released_as_stale(self):
        self.make_controller(song=FakeSong())
        self.press("SHIFT")
        self.assertTrue(self.controller.shift_menu_open)
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 0.1)
        self.controller.tick()
        self.assertFalse(self.controller.shift_menu_open)
        self.assertEqual(self.controller.held_buttons, frozenset())
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertIn(STALE_INPUT_MESSAGE, self.logs)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )
        # No repeated stale reports while idle afterwards.
        status_count = self.surface.statuses.count(STALE_INPUT_MESSAGE)
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 1.0)
        self.controller.tick()
        self.assertEqual(
            self.surface.statuses.count(STALE_INPUT_MESSAGE), status_count
        )

    def test_held_session_modifier_is_released_without_firing_tap(self):
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        self.press("CAPTURE")
        self.assertTrue(self.surface.is_bright("CAPTURE"))
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 0.1)
        self.controller.tick()
        self.assertEqual(self.controller.held_buttons, frozenset())
        self.assertIsNone(self.controller.active_modifier)
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )
        # Late release must not consume or toggle pathologically.
        self.release("CAPTURE")
        self.assertFalse(self.song.session_record)
        self.assertFalse(self.controller.recording)

    def test_held_keys_pad_audition_note_is_released_by_watchdog(self):
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.bridge.events.clear()
        self.bridge.release_all_calls = 0
        self.pad_press(12)  # hardware pad 12 = Keys local pad 1 (C3)
        self.assertIn(("on", 60, 100, 0), self.bridge.events)
        self.assertTrue(self.keys.has_held_state())

        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS - 0.2)
        self.controller.tick()
        self.assertTrue(self.keys.has_held_state())
        self.not_a_status = None
        self.clock.advance(0.3)
        self.controller.tick()

        self.assertFalse(self.keys.has_held_state())
        self.assertEqual(self.controller.held_pads, frozenset())
        self.assertIn(("off", 60, 0), self.bridge.events)
        self.assertEqual(self.bridge.release_all_calls, 1)
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertEqual(self.last_status(), STALE_INPUT_MESSAGE)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )
        self.settle_display()
        self.assertEqual(
            self.surface.last_display()[:2], ("9", "6")
        )
        self.pad_release(12)  # harmless late release

    def test_held_keys_overlay_is_cleared_by_watchdog(self):
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_keys_overlay()
        self.assertTrue(self.keys.has_held_state())
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 0.1)
        self.controller.tick()
        self.assertFalse(self.keys.overlay_active)
        self.assertFalse(self.keys.has_held_state())
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )
        # Later tick must not report stale again for the same cleared state.
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 1.0)
        self.controller.tick()
        self.assertEqual(
            self.surface.statuses.count(STALE_INPUT_MESSAGE), 1
        )

    def test_type_hold_gesture_is_cleared_by_watchdog(self):
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.press("TYPE")
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 0.1)
        self.controller.tick()
        self.assertFalse(self.keys.overlay_active)
        self.assertIsNone(self.keys._type_pressed_at)
        self.assertEqual(self.controller.held_buttons, frozenset())
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )

    def test_steps_held_step_draft_is_discarded_without_writes(self):
        song, track, _device, _params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        before = [(n.pitch, n.start_time, n.id) for n in clip.notes]
        song.clear_undo_log()
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.assertIsNotNone(self.steps.held_step_index)
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 0.1)
        self.controller.tick()
        self.assertIsNone(self.steps.held_step_index)
        self.assertFalse(self.steps.has_held_state())
        self.assertEqual(
            [(n.pitch, n.start_time, n.id) for n in clip.notes], before
        )
        self.assertEqual(song.undo_groups, [])
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )
        # Late pad release must not commit anything.
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.start_time, n.id) for n in clip.notes], before
        )
        self.assertEqual(song.undo_groups, [])

    def test_steps_batch_toggle_is_discarded_without_writes(self):
        song, track, _device, _params = make_melodic_song(clip_length=4.0)
        clip = track.clip_slots[0].clip
        song.clear_undo_log()
        self.make_controller(song=song)
        self.enter_steps()
        self.press("SIZE")
        self.pad_press(0)
        self.pad_press(1)
        self.assertTrue(self.steps.batch_active)
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 0.1)
        self.controller.tick()
        self.assertFalse(self.steps.batch_active)
        self.assertFalse(self.steps.has_held_state())
        self.assertEqual(clip.notes, [])
        self.assertEqual(song.undo_groups, [])
        self.assertEqual(self.controller.held_pads, frozenset())
        self.assertEqual(self.controller.held_buttons, frozenset())
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )

    def test_steps_long_note_gesture_is_discarded_without_writes(self):
        song, track, _device, _params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        before = [(n.pitch, n.start_time, n.duration) for n in clip.notes]
        song.clear_undo_log()
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.pad_press(2)
        self.assertIsNotNone(self.steps.long_note_range)
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 0.1)
        self.controller.tick()
        self.assertIsNone(self.steps.long_note_range)
        self.assertFalse(self.steps.has_held_state())
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            before,
        )
        self.assertEqual(song.undo_groups, [])
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )

    def test_steps_dim_pad_pick_state_is_cleared_by_watchdog(self):
        song, track, _device, _params = make_melodic_song(
            clip_length=4.0, notes=[note(64, 0.0)]
        )
        clip = track.clip_slots[0].clip
        before = [(n.pitch, n.start_time, n.duration) for n in clip.notes]
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.tap("ENCODER_PUSH")
        self.assertEqual(self.engine.active_selection.notes, (64,))
        self.assertIn("Picked", self.last_status())
        self.clock.advance(INPUT_STALE_TIMEOUT_SECONDS + 0.1)
        self.controller.tick()
        self.assertFalse(self.steps.has_held_state())
        self.assertIsNone(self.steps.held_step_index)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            before,
        )
        self.assertIn(STALE_INPUT_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )


# ---------------------------------------------------------------------------
# Panic gesture (TYPE + ENCODER_PUSH)
# ---------------------------------------------------------------------------


class PanicGestureTests(ControllerSafetyTestCase):
    def _assert_panic_state(self):
        self.assertIn(PANIC_MESSAGE, self.surface.statuses)
        self.assertEqual(self.last_status(), PANIC_MESSAGE)
        self.assertIn(PANIC_MESSAGE, self.logs)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )
        self.assertEqual(self.controller.held_buttons, frozenset())
        self.assertEqual(self.controller.held_pads, frozenset())
        self.assertIsNone(self.controller.active_modifier)
        self.assertFalse(self.controller.shift_menu_open)

    def test_session_panic_releases_inputs_without_stopping_clips(self):
        song, tracks = make_session_song()
        tracks[0].playing_slot_index = 0
        self.make_controller(song=song)
        self.enter_layer(0)
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.assertEqual(tracks[0].stop_all_calls, 0)
        self.assertEqual(song.tracks[0].clip_slots[0].fire_calls, [])
        self.release("ENCODER_PUSH")
        self.release("TYPE")

    def test_mixer_panic_does_not_stop_all_clips(self):
        song, tracks = make_session_song()
        tracks[0].playing_slot_index = 0
        self.make_controller(song=song)
        self.enter_layer(1)
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.assertEqual(tracks[0].stop_all_calls, 0)
        self.release("ENCODER_PUSH")
        self.release("TYPE")

    def test_device_panic_does_not_toggle_selected_device(self):
        song, track, device, params = make_melodic_song()
        device.is_active = True
        self.make_controller(song=song)
        self.enter_layer(2)
        toggles = []
        original_toggle = self.backend.toggle_device_active

        def toggle_spy(target):
            toggles.append(target)
            return original_toggle(target)

        self.backend.toggle_device_active = toggle_spy
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.assertEqual(toggles, [])
        self.assertIs(getattr(device, "is_active", None), True)
        self.release("ENCODER_PUSH")
        self.release("TYPE")

    def test_keys_panic_releases_held_audition_notes_and_suppresses_audition(self):
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.bridge.events.clear()
        self.bridge.release_all_calls = 0
        self.pad_press(12)
        self.assertIn(("on", 60, 100, 0), self.bridge.events)
        picker_before = self.engine.picker_mode
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.assertIn(("off", 60, 0), self.bridge.events)
        self.assertEqual(self.bridge.release_all_calls, 1)
        self.assertFalse(
            any(event[0] == "short" for event in self.bridge.events)
        )
        self.release("ENCODER_PUSH")
        self.release("TYPE")
        self.assertEqual(self.engine.picker_mode, picker_before)
        self.assertFalse(self.keys.overlay_active)
        self.assertFalse(self.keys.has_held_state())

    def test_keys_overlay_panic_takes_precedence_over_blocked_push(self):
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_keys_overlay()
        self.bridge.events.clear()
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.assertNotIn(
            "F1HidMain: Scale/Key overlay is active; tap TYPE to exit",
            self.surface.statuses,
        )
        self.assertFalse(
            any(event[0] == "short" for event in self.bridge.events)
        )
        self.release("ENCODER_PUSH")
        self.release("TYPE")
        self.assertFalse(self.keys.overlay_active)

    def test_steps_panic_discards_held_draft_without_writes(self):
        song, track, _device, _params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        clip = track.clip_slots[0].clip
        before = [(n.pitch, n.start_time, n.duration) for n in clip.notes]
        song.clear_undo_log()
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.assertIsNotNone(self.steps.held_step_index)
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.assertIsNone(self.steps.held_step_index)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            before,
        )
        self.assertEqual(song.undo_groups, [])
        self.assertFalse(self.steps.has_held_state())
        self.release("ENCODER_PUSH")
        self.release("TYPE")
        self.pad_release(0)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            before,
        )
        self.assertEqual(song.undo_groups, [])

    def test_steps_long_note_and_dim_pick_panic_suppress_actions(self):
        song, track, _device, _params = make_melodic_song(
            clip_length=4.0, notes=[note(64, 0.0)]
        )
        clip = track.clip_slots[0].clip
        before = [(n.pitch, n.start_time, n.duration) for n in clip.notes]
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)
        self.pad_press(2)
        self.assertIsNotNone(self.steps.long_note_range)
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.assertIsNone(self.steps.long_note_range)
        self.assertEqual(
            [(n.pitch, n.start_time, n.duration) for n in clip.notes],
            before,
        )
        self.release("ENCODER_PUSH")
        self.release("TYPE")
        self.pad_release(2)
        self.pad_release(0)

    def test_modifier_orderings_still_panic_and_suppress_taps(self):
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        # Hold another modifier first, then TYPE, then push.
        self.press("CAPTURE")
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.assertFalse(self.song.session_record)
        self.assertFalse(self.controller.recording)
        self.release("ENCODER_PUSH")
        self.release("TYPE")
        self.release("CAPTURE")
        self.assertFalse(self.song.session_record)

        # Release order push then TYPE must not fire TYPE or push actions.
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.release("ENCODER_PUSH")
        self.release("TYPE")
        self.assertFalse(self.song.session_record)
        self.assertEqual(self.song.undo_calls, 0)

        # In Set sequencer Keys, S1 + TYPE + push panics too.
        self.enter_sequencer()
        self.press("S1")
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self._assert_panic_state()
        self.release("ENCODER_PUSH")
        self.release("TYPE")
        self.release("S1")
        self.assertFalse(self.keys.overlay_active)

    def test_panic_error_code_latches_after_transient_and_clears(self):
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song)
        self.enter_sequencer()
        self.bridge.events.clear()
        self.pad_press(12)  # transient display selection code (1)
        transient_display = self.surface.last_display()
        self.assertIsNotNone(transient_display)
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self.assertIn(PANIC_MESSAGE, self.surface.statuses)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_STALE_INPUT
        )
        # Transient is still visible until it expires.
        self.assertEqual(self.surface.last_display(), transient_display)
        self.clock.advance(2.1)
        self.controller.tick()
        self.assertEqual(self.surface.last_display()[:2], ("9", "6"))
        # Next display action clears the error code.
        self.press("SHIFT")
        self.assertEqual(self.controller._display.error_code, None)
        self.assertEqual(self.surface.last_display()[:2], ("0", "4"))
        self.release("SHIFT")
        self.release("ENCODER_PUSH")
        self.release("TYPE")


# ---------------------------------------------------------------------------
# Disconnect cleanup
# ---------------------------------------------------------------------------


class DisconnectCleanupTests(ShellBoundaryTestCase, ControllerSafetyMixin):
    def test_disconnect_stops_poll_removes_listeners_releases_notes_and_clears(self):
        song = self.song
        bridge = self.create_bridge(self.bridge_c_instance)
        song.tracks[0].clip_slots[0]._clip = FakeClip(8.0)
        self.c_instance.session_highlights.clear()
        main = self.make_main()
        helper = ShellSpawnedHelper.instances[-1]
        # Enter Sequencer Keys and hold an audition pad.
        self.send(main, control_map.SHIFT_CC, 127)
        self.send(main, control_map.PAD_CCS[3], 127)
        self.send(main, control_map.PAD_CCS[3], 0)
        self.send(main, control_map.SHIFT_CC, 0)
        self.assertEqual(main._controller.active_layer, "SEQUENCER")
        pad_cc = control_map.PAD_CCS[12]  # Keys local pad 1 (C3)
        self.send(main, pad_cc, 127)
        self.assertIn((0x90, 60, 100), self.bridge_c_instance.sent_midi)
        self.bridge_c_instance.sent_midi.clear()
        self.assertIn(
            (0, 0, 4, 4, False), self.c_instance.session_highlights
        )

        poll_task = main._poll_task
        self.assertIsNotNone(poll_task)
        helper.lines.clear()

        main.disconnect()

        self.assertTrue(poll_task.is_killed)
        self.assertIsNone(main._poll_task)
        view = song.view
        self.assertEqual(view.listeners["highlighted_clip_slot"], [])
        self.assertEqual(view.listeners["selected_track"], [])
        self.assertEqual(view.listeners["selected_scene"], [])
        self.assertEqual(song._tracks_listeners, [])
        self.assertEqual(song._scenes_listeners, [])
        self.assertEqual(song._is_playing_listeners, [])
        self.assertEqual(song._current_song_time_listeners, [])
        self.assertEqual(self.bridge_c_instance.sent_midi, [(0x80, 60, 0)])
        self.assertEqual(
            self.c_instance.session_highlights[-1],
            (-1, -1, -1, -1, False),
        )
        self.assertIn("clear", helper.lines)
        self.assertIn("quit", helper.lines)
        self.assertEqual(helper.closed, 1)
        self.assertFalse(helper.running)
        self.assertFalse(main._controller.shift_menu_open)
        self.assertEqual(main._controller.held_buttons, frozenset())
        self.assertEqual(main._controller.held_pads, frozenset())
        self.assertIsNone(main._controller.active_modifier)
        self.assertFalse(
            main._controller._handlers["SEQUENCER"].has_held_state()
        )

        # No callbacks/events can fire after disconnect.
        helper.lines.clear()
        self.send(main, control_map.SYNC_CC, 127)
        self.song.is_playing = True
        self.song.current_song_time = 1.0
        self.song.view.emit("highlighted_clip_slot")
        self.song.emit_tracks()
        main._poll_playback()
        self.assertEqual(helper.lines, [])
        self.assertFalse(main._controller.held_buttons)
        # Controller remains queryable but no input changed it.
        self.assertEqual(bridge.events if hasattr(bridge, "events") else [], [])

    def test_disconnect_clears_session_highlight_and_lights(self):
        song, tracks = make_session_song()
        song.tracks[0].clip_slots[0]._clip = FakeClip(4.0, color=0xFF3636)
        c_instance = FakeCInstance(song)
        main = self.create_main(c_instance)
        helper = ShellSpawnedHelper.instances[-1]
        self.assertIn((0, 0, 4, 4, False), c_instance.session_highlights)
        helper.lines.clear()
        main.disconnect()
        self.assertEqual(
            c_instance.session_highlights[-1], (-1, -1, -1, -1, False)
        )
        self.assertIn("clear", helper.lines)
        self.assertIn("quit", helper.lines)

    def test_controller_release_all_releases_notes_and_hides_highlight(self):
        highlights = []
        song, track, _device, _params = make_melodic_song()
        song.scenes = [FakeScene(name="Scene 1")]
        self.make_controller(
            song=song, session_highlight=lambda *args: highlights.append(args)
        )
        self.enter_sequencer()
        self.bridge.events.clear()
        self.bridge.release_all_calls = 0
        self.pad_press(12)
        self.assertIn(("on", 60, 100, 0), self.bridge.events)
        self.press("SHIFT")
        self.controller.release_all()
        self.assertIn(("off", 60, 0), self.bridge.events)
        self.assertEqual(self.bridge.release_all_calls, 1)
        self.assertFalse(self.controller.shift_menu_open)
        self.assertEqual(self.controller.held_buttons, frozenset())
        self.assertEqual(self.controller.held_pads, frozenset())
        self.assertIsNone(self.controller.active_modifier)
        self.assertTrue(highlights)
        self.assertEqual(highlights[-1], (-1, -1, -1, -1, False))
        self.assertEqual(self.surface.clears, 1)


# ---------------------------------------------------------------------------
# Helper death/restart, rate limiting, resend and log spam
# ---------------------------------------------------------------------------


class FlakyHelper(FakeHidHelper):
    def __init__(self, *args, **kwargs):
        super(FlakyHelper, self).__init__(*args, **kwargs)
        self.raise_status = None
        self.raise_start = None
        self.raise_send = None

    def is_running(self):
        if self.raise_status is not None:
            raise self.raise_status
        return super(FlakyHelper, self).is_running()

    def start(self):
        if self.raise_start is not None:
            raise self.raise_start
        return super(FlakyHelper, self).start()

    def send_line(self, line):
        if self.raise_send is not None:
            raise self.raise_send
        return super(FlakyHelper, self).send_line(line)


class HelperSurfaceResilienceTests(unittest.TestCase):
    def make_surface(self, helper, **kwargs):
        self.logs = []
        self.statuses = []
        return F1HidSurface(
            helper,
            show_status=self.statuses.append,
            log_message=self.logs.append,
            **kwargs
        )

    def test_restart_failures_are_rate_limited_and_logged_without_spam(self):
        helper = FlakyHelper("/fake/helper")
        helper.running = False
        helper.fail_start = True
        surface = self.make_surface(helper, restart_interval=2.0)
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=10.0
        ):
            self.assertFalse(surface.poll())
            for _ in range(20):
                self.assertFalse(surface.poll())
        self.assertEqual(helper.starts, 1)
        self.assertEqual(
            self.logs.count("F1HidMain: HID helper restart failed"), 1
        )
        self.assertIn("F1HidMain: HID helper restart failed", self.statuses)
        # Within 2 seconds no new attempt or repeated log.
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=11.5
        ):
            self.assertFalse(surface.poll())
        self.assertEqual(helper.starts, 1)
        self.assertEqual(
            self.logs.count("F1HidMain: HID helper restart failed"), 1
        )
        # After the interval another attempt happens (still failing).
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=12.5
        ):
            self.assertFalse(surface.poll())
        self.assertEqual(helper.starts, 2)
        self.assertEqual(
            self.logs.count("F1HidMain: HID helper restart failed"), 2
        )
        # Recovery logs once and sends work again.
        helper.fail_start = False
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=15.0
        ):
            self.assertTrue(surface.poll())
        self.assertEqual(helper.starts, 3)
        self.assertIn("F1HidMain: HID helper restarted", self.logs)
        self.assertTrue(surface.set_pad_colour(0, PadColour.WHITE))
        self.assertEqual(helper.lines[-1], "pad 0 127 127 127")
        self.assertFalse(surface.poll())

    def test_send_failure_marks_down_logs_once_and_recovers(self):
        helper = FlakyHelper("/fake/helper")
        helper.running = True
        surface = self.make_surface(helper, restart_interval=0.0)
        helper.running = False
        self.assertFalse(surface.set_pad_colour(0, PadColour.WHITE))
        self.assertFalse(surface.set_pad_colour(1, PadColour.WHITE))
        self.assertFalse(surface.set_pad_colour(2, PadColour.WHITE))
        self.assertEqual(helper.closed, 1)
        self.assertEqual(
            self.logs.count(
                "F1HidMain: HID helper send failed; restart pending"
            ),
            1,
        )
        self.assertEqual(
            self.statuses.count(
                "F1HidMain: HID helper send failed; restart pending"
            ),
            1,
        )
        self.assertTrue(surface.poll())
        self.assertTrue(surface.set_pad_colour(0, PadColour.WHITE))
        self.assertEqual(helper.lines[-1], "pad 0 127 127 127")

    def test_helper_io_exceptions_are_caught_and_reported(self):
        helper = FlakyHelper("/fake/helper")
        helper.running = True
        surface = self.make_surface(helper)
        helper.raise_send = RuntimeError("pipe exploded")
        self.assertFalse(surface.set_pad_colour(0, PadColour.WHITE))
        self.assertTrue(
            any(
                "HID helper send failed; restart pending" in line
                for line in self.logs
            )
        )
        self.assertTrue(surface._down)
        self.assertEqual(helper.closed, 1)

        helper2 = FlakyHelper("/fake/helper")
        helper2.running = False
        helper2.fail_start = True
        helper2.raise_status = RuntimeError("status check boom")
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=10.0
        ):
            surface2 = self.make_surface(helper2, restart_interval=2.0)
            self.assertFalse(surface2.poll())
            for _ in range(10):
                self.assertFalse(surface2.poll())
        self.assertTrue(
            any(
                "HID helper status check failed" in line
                for line in self.logs
            )
        )
        self.assertTrue(
            any("HID helper status check failed" in line for line in self.statuses)
        )

        helper3 = FlakyHelper("/fake/helper")
        helper3.running = False
        helper3.raise_start = RuntimeError("spawn boom")
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=10.0
        ):
            surface3 = self.make_surface(helper3, restart_interval=2.0)
            self.assertFalse(surface3.poll())
        self.assertTrue(
            any("HID helper restart failed" in line for line in self.logs)
        )


class HelperRestartShellTests(ShellBoundaryTestCase):
    def test_shell_poll_restart_resends_all_feedback_including_display(self):
        song, tracks = make_session_song()
        song.tracks[0].clip_slots[0]._clip = FakeClip(4.0, color=0xFF3636)
        c_instance = FakeCInstance(song)
        main = self.create_main(c_instance)
        helper = ShellSpawnedHelper.instances[-1]
        # Produce a display value + active feedback.
        self.send(main, control_map.SHIFT_CC, 127)
        self.assertTrue(main._controller.shift_menu_open)
        helper.lines.clear()
        helper.running = False
        main._output._restart_interval = 0.0
        main._poll_playback()
        self.assertEqual(helper.starts, 2)
        self.assertIn("resend", helper.lines)
        self.assertTrue(
            any(line.startswith("pad 0 ") for line in helper.lines)
        )
        self.assertTrue(
            any(line.startswith("pad 15 ") for line in helper.lines)
        )
        self.assertTrue(
            any(line.startswith("btn shift ") for line in helper.lines)
        )
        self.assertTrue(
            any(line.startswith("bottom ") for line in helper.lines)
        )
        self.assertTrue(
            any(line.startswith("disp ") for line in helper.lines)
        )
        self.assertIn("disp 126 6 0 0 127", helper.lines)  # "01" layer menu
        main.disconnect()

    def test_startup_failure_is_reported_and_rate_limited_until_restart(self):
        class StartupFailHelper(ShellSpawnedHelper):
            def __init__(self, *args, **kwargs):
                super(StartupFailHelper, self).__init__(*args, **kwargs)
                self.fail_start = True

            def start(self):
                self.starts += 1
                if self.fail_start:
                    return False
                self.running = True
                return True

        self.main_module.F1HidHelper = StartupFailHelper
        c_instance = FakeCInstance(FakeSong(tracks=[FakeTrack(name="T")]))
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=10.0
        ):
            main = self.create_main(c_instance)
            helper = StartupFailHelper.instances[-1]
            self.assertEqual(helper.starts, 1)
            self.assertIn(
                "F1HidMain: HID helper unavailable; feedback disabled "
                "until it starts",
                c_instance.logs,
            )
            self.assertIn(
                "F1HidMain: HID helper unavailable; feedback disabled "
                "until it starts",
                c_instance.messages,
            )
            # Immediate poll is rate-limited relative to the startup attempt.
            main._poll_playback()
            self.assertEqual(helper.starts, 1)
            with mock.patch(
                "F1HidMain.helper_client.time.monotonic", return_value=12.5
            ):
                main._poll_playback()
            self.assertEqual(helper.starts, 2)
            self.assertTrue(
                any(
                    "HID helper restart failed" in line
                    for line in c_instance.logs
                )
            )
            helper.fail_start = False
            with mock.patch(
                "F1HidMain.helper_client.time.monotonic", return_value=15.0
            ):
                main._poll_playback()
            self.assertEqual(helper.starts, 3)
        self.assertTrue(
            any(line.startswith("pad 0 ") for line in helper.lines)
        )
        main.disconnect()

    def test_startup_helper_exception_is_contained_and_reported(self):
        class RaisingStartupHelper(ShellSpawnedHelper):
            def start(self):
                self.starts += 1
                raise RuntimeError("spawn exploded")

        self.main_module.F1HidHelper = RaisingStartupHelper
        c_instance = FakeCInstance(FakeSong(tracks=[FakeTrack(name="T")]))
        main = self.create_main(c_instance)
        helper = RaisingStartupHelper.instances[-1]
        self.assertEqual(helper.starts, 1)
        self.assertIn(
            "F1HidMain: HID helper start failed: RuntimeError('spawn exploded')",
            c_instance.logs,
        )
        self.assertIn(
            "F1HidMain: HID helper unavailable; feedback disabled "
            "until it starts",
            c_instance.messages,
        )
        # Controller still operates safely with no helper feedback.
        sync = self.find_control(main, control_map.SYNC_CC)
        sync.receive_value(127)
        self.assertTrue(c_instance.song.is_playing)
        main.disconnect()

    def test_shell_helper_send_exception_does_not_escape_control_event(self):
        main = self.make_main()
        helper = ShellSpawnedHelper.instances[-1]

        def exploding_send(line):
            raise RuntimeError("pipe gone")

        helper.send_line = exploding_send
        # Control event triggers feedback send; must not escape.
        self.send(main, control_map.SYNC_CC, 127)
        self.assertTrue(self.song.is_playing)
        self.assertTrue(
            any(
                "HID helper send failed; restart pending" in line
                for line in self.c_instance.logs
            )
        )
        main.disconnect()


# ---------------------------------------------------------------------------
# Error code latching, display ordering/transients/hold, prefixes
# ---------------------------------------------------------------------------


class ErrorCodeAndDisplayTests(ControllerSafetyTestCase):
    def test_error_code_mapping_covers_every_documented_code(self):
        self.make_controller(song=FakeSong())
        expected = {
            90: [MISSING_BRIDGE_MESSAGE],
            91: [
                PARAMETER_WRITE_FAILED_MESSAGE,
                ROOT_WRITE_FAILED_MESSAGE,
                SCALE_WRITE_FAILED_MESSAGE,
                LOOP_WRITE_FAILED_MESSAGE,
            ],
            93: [
                CLIP_CREATE_FAILED_MESSAGE,
                CLIP_LAUNCH_FAILED_MESSAGE,
                CLIP_FOCUS_FAILED_MESSAGE,
                STEP_EDIT_FAILED_MESSAGE,
                COPY_FAILED_MESSAGE,
                COPY_RECORDING_MESSAGE,
                LOOP_RECORDING_MESSAGE,
            ],
            94: [RECORD_FAILED_MESSAGE],
            95: [
                "F1HidMain: failed to toggle Song transport",
                "F1HidMain: failed to undo the last action",
                "F1HidMain: failed to stop all clips",
            ],
            96: [STALE_INPUT_MESSAGE, PANIC_MESSAGE],
            99: [
                MIXER_WRITE_FAILED_MESSAGE,
                TRACK_CONTROL_FAILED_MESSAGE,
                "F1HidMain: failed to select track",
                "F1HidMain: failed to stop track clip",
                "F1HidMain: failed to launch scene",
                "F1HidMain: failed to duplicate clip",
                "F1HidMain: failed to delete clip",
                DEVICE_SELECT_FAILED_MESSAGE,
                DEVICE_TOGGLE_FAILED_MESSAGE,
            ],
        }
        for code, messages in expected.items():
            for message in messages:
                with self.subTest(message=message):
                    got = self.controller._error_display_code_for(message)
                    if code == 99 and message == "F1HidMain: failed to stop track clip":
                        self.assertEqual(got, ERROR_CODE_CLIP)
                    elif code == 99 and message == "F1HidMain: failed to duplicate clip":
                        self.assertEqual(got, ERROR_CODE_CLIP)
                    elif code == 99 and message == "F1HidMain: failed to delete clip":
                        self.assertEqual(got, ERROR_CODE_CLIP)
                    else:
                        self.assertEqual(got, code, message)
        # Blocked/no-op statuses do not latch error codes.
        for message in (
            RECORD_UNAVAILABLE_MESSAGE,
            RECORD_STEPS_MODE_MESSAGE,
            NO_CONTEXT_DEVICE_MESSAGE,
            "F1: Layer — Session",
        ):
            self.assertIsNone(
                self.controller._error_display_code_for(message), message
            )

    def test_error_latches_after_transient_and_clears_on_next_display_action(self):
        self.make_controller(song=FakeSong())
        self.press("SHIFT")  # show layer number 1 transient + hold
        self.release("SHIFT")  # transient remains visible for ~2s
        self.controller._report_status(MISSING_BRIDGE_MESSAGE)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_BRIDGE
        )
        self.assertEqual(self.surface.last_display()[:2], ("0", "1"))
        # Information status does not clear the latched error or display.
        self.controller._show_info("F1: informational")
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_BRIDGE
        )
        self.assertEqual(self.surface.last_display()[:2], ("0", "1"))
        # After transient expiry the error appears instead of idle.
        self.clock.advance(2.1)
        self.controller.tick()
        self.assertEqual(self.surface.last_display()[:2], ("9", "0"))
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_BRIDGE
        )
        # Still displayed over idle ticks.
        self.clock.advance(1.0)
        self.controller.tick()
        self.assertEqual(self.surface.last_display()[:2], ("9", "0"))
        # Next display action clears the code.
        self.press("SHIFT")
        self.assertEqual(self.controller._display.error_code, None)
        self.assertEqual(self.surface.last_display()[:2], ("0", "1"))
        self.release("SHIFT")

    def test_error_latches_immediately_when_no_transient_is_active(self):
        self.make_controller(song=FakeSong())
        self.assertIsNone(self.controller._display.error_code)
        self.controller.handle(EncoderDelta(delta=0))
        self.controller._report_status(MISSING_BRIDGE_MESSAGE)
        self.assertEqual(self.controller._display.error_code, ERROR_CODE_BRIDGE)
        self.assertEqual(self.surface.last_display()[:2], ("9", "0"))

    def test_display_hold_defers_error_until_hold_releases(self):
        song, track, _device, _params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.pad_press(0)  # hold active -> display_hold True
        self.controller._display.show(16)
        self.controller._report_status(
            "F1HidMain: failed to toggle Song transport"
        )
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_ACTION
        )
        self.clock.advance(2.5)
        self.controller.tick()
        # Still held: transient stays (not error yet).
        self.assertEqual(self.surface.last_display()[:2], ("1", "6"))
        self.pad_release(0)  # release hold -> transient ends, error shows
        self.assertEqual(self.surface.last_display()[:2], ("9", "5"))
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_ACTION
        )
        # Next display action (page select) clears.
        self.tap("S2")
        self.assertEqual(self.controller._display.error_code, None)
        self.assertEqual(self.surface.last_display()[:2], ("0", "2"))

    def test_action_failures_latch_codes_for_each_layer_action(self):
        # 90 bridge missing on Keys audition.
        song, track, _device, _params = make_melodic_song()
        self.make_controller(song=song, with_bridge=False)
        self.enter_sequencer()
        self.pad_press(12)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_BRIDGE
        )
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.surface.statuses)
        self.assertIn(MISSING_BRIDGE_MESSAGE, self.logs)
        self.pad_release(12)

        # 93 clip launch failure in Session.
        song, tracks = make_session_song()
        backend = LomLiveBackend(song)
        backend.launch_session_clip = lambda t, s: False
        self.make_controller(song=song, backend=backend)
        self.pad_press(0)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_CLIP
        )
        self.assertIn(CLIP_LAUNCH_FAILED_MESSAGE, self.surface.statuses)

        # 91 loop write failure in Steps.
        song, track, _device, _params = make_melodic_song(clip_length=4.0)
        backend = LomLiveBackend(song)
        backend.set_selected_clip_loop_length = lambda length: False
        self.make_controller(song=song, backend=backend)
        self.enter_steps()
        self.press("S1")
        self.encoder(1)
        self.release("S1")
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_PARAMETER
        )
        self.assertIn(LOOP_WRITE_FAILED_MESSAGE, self.surface.statuses)

        # 94 recording failure on CAPTURE.
        song, tracks = make_session_song()
        backend = LomLiveBackend(song)
        backend.set_song_session_record = lambda enabled: False
        self.make_controller(song=song, backend=backend)
        self.tap("CAPTURE")
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_RECORD
        )
        self.assertIn(RECORD_FAILED_MESSAGE, self.surface.statuses)

        # 95 transport failure.
        song = FakeSong()
        backend = LomLiveBackend(song)
        backend.start_playing = lambda: False
        self.make_controller(song=song, backend=backend)
        self.press("SYNC")
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_ACTION
        )
        self.assertIn(
            "F1HidMain: failed to toggle Song transport",
            self.surface.statuses,
        )

        # 99 mixer write failure.
        song, tracks = make_session_song()
        backend = LomLiveBackend(song)
        backend.set_track_volume_normalized = (
            lambda track_index, normalized: False
        )
        self.make_controller(song=song, backend=backend)
        self.controller.handle(FaderValue(index=0, value=9600))
        self.controller.handle(FaderValue(index=0, value=16383))
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_OTHER
        )
        self.assertIn(MIXER_WRITE_FAILED_MESSAGE, self.surface.statuses)

    def test_clip_focus_failure_is_reported_not_silent(self):
        song, tracks = make_session_song(with_clip=False)
        backend = LomLiveBackend(song)
        backend.focus_session_clip = lambda track_index, scene_index: False
        self.make_controller(song=song, backend=backend)
        self.pad_press(0)  # creates a 1-bar clip, then focus fails
        self.assertIn(CLIP_FOCUS_FAILED_MESSAGE, self.surface.statuses)
        self.assertIn(CLIP_FOCUS_FAILED_MESSAGE, self.logs)
        self.assertEqual(
            self.controller._display.error_code, ERROR_CODE_CLIP
        )
        self.assertTrue(tracks[0].clip_slots[0].has_clip)

    def test_status_prefix_conventions_across_layers(self):
        # Informational statuses use "F1: " and errors use "F1HidMain: ".
        song, track, device, params = make_melodic_song(
            clip_length=4.0, notes=[note(60, 0.0)]
        )
        self.make_controller(song=song, with_bridge=False)
        self.press("SHIFT")
        self.assertIn("F1: Layer — Session", self.surface.statuses)
        self.release("SHIFT")
        self.tap("SIZE")  # info (no sends)
        self.assertIn("F1: no sends available", self.surface.statuses)
        self.enter_sequencer()
        self.assertTrue(self.last_status().startswith("F1: "))
        self.pad_press(12)  # missing bridge error
        self.assertTrue(self.last_status().startswith("F1HidMain: "))
        self.pad_release(12)
        self.tap("BROWSE")
        self.assertTrue(self.last_status().startswith("F1: "))
        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self.assertEqual(self.last_status(), PANIC_MESSAGE)
        self.release("ENCODER_PUSH")
        self.release("TYPE")
        # Source audit: no stale F1Main prefixes anywhere in F1HidMain.
        package_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "F1HidMain",
        )
        for name in os.listdir(package_dir):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(package_dir, name), "r") as handle:
                self.assertNotIn(
                    "F1Main:", handle.read(), "%s has F1Main prefix" % name
                )


if __name__ == "__main__":
    unittest.main()
