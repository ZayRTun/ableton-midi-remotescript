"""Live ControlSurface shell for F1HidMain.

Registers the fixed helper input map on MIDI channel 12 (zero-based),
starts the bundled dumb HID helper and waits for its READY handshake,
translates forwarded CC messages into semantic events (combining 14-bit
MSB/LSB pairs), routes controller feedback to the helper over its stdin
frame protocol, and keeps every Live callback inside an exception
boundary.

HID is the only transport: if the helper is missing or fails to start the
script stays loaded with the (silent) HID surface, and the poll task
rate-limits restart attempts and resends full feedback after a restart.
"""

from __future__ import absolute_import, print_function, unicode_literals

import os
import time

from _Framework import Task
from _Framework.ButtonElement import ButtonElement
from _Framework.ControlSurface import ControlSurface
from _Framework.InputControlElement import MIDI_CC_TYPE

from .backend import LomLiveBackend
from .control_map import REGISTERED_CCS, MIDI_CHANNEL, ControlTranslator
from .controller import HidController
from .events import FaderValue, KnobValue, Refresh
from .helper_client import (
    F1HidHelper,
    F1HidSurface,
    HELPER_FILENAME as HID_HELPER_FILENAME,
)
from .sequencer_store import SequencerStateStore
from .settings import SettingsStore
from .target_store import DeviceTargetStore

POLL_INTERVAL_SECONDS = 0.05
ANALOG_FLUSH_INTERVAL_SECONDS = 0.016
ANALOG_MIN_INTERVAL_SECONDS = 0.016
SONG_TIME_TICK_MIN_INTERVAL_SECONDS = 0.08


class F1HidMain(ControlSurface):
    __module__ = __name__
    __doc__ = "F1HidMain HID-native Remote Script (main control surface)"

    def __init__(self, c_instance):
        super(F1HidMain, self).__init__(c_instance)
        self._controller = None
        self._disconnected = False
        self._callback_error_times = {}
        self._active_refresh_source = "refresh"
        with self.component_guard():
            self._register_controls()
        self._translator = ControlTranslator()
        self._pending_analog = {}
        self._last_analog_dispatch = -ANALOG_MIN_INTERVAL_SECONDS
        self._analog_task = None
        self._last_controller_tick_at = -1.0
        self._helper = self._create_helper()
        self._output = F1HidSurface(
            self._helper,
            show_status=self.show_message,
            log_message=self.log_message,
        )
        try:
            started = self._helper.start()
        except Exception as error:
            self.log_message(
                "F1HidMain: HID helper start failed: %r" % (error,)
            )
            started = False
        if started:
            self.log_message(
                "F1HidMain: transport=hid destination=%r"
                % self._helper.destination_name
            )
        else:
            message = (
                "F1HidMain: HID helper unavailable; feedback disabled "
                "until it starts"
            )
            self.log_message(message)
            self.show_message(message)
            note_failure = getattr(
                self._output, "note_initial_start_failure", None
            )
            if callable(note_failure):
                try:
                    note_failure()
                except Exception:
                    pass
        self._backend = LomLiveBackend(self.song())
        self._settings = SettingsStore().load()
        self._controller = HidController(
            backend=self._backend,
            surface=self._output,
            log_message=self.log_message,
            session_highlight=self._set_native_session_highlight,
            settings=self._settings,
            target_store=DeviceTargetStore(),
            sequencer_store=SequencerStateStore(),
        )
        self._controller.set_bridge(self._find_bridge())
        if not self._controller.bridge_available:
            self._controller.report_missing_bridge()
        self._poll_task = None
        self._view_listeners = []
        self._transport_listeners = []
        self._song_time_listeners = []
        self._start_poll()
        self._observe_view()
        self._observe_transport()
        self._observe_song_time()
        self.request_rebuild_midi_map()
        self.log_message("F1HidMain loaded controls=%d" % len(self.controls))
        self.show_message("F1HidMain loaded")

    # -- setup ---------------------------------------------------------------

    def _create_helper(self):
        helper_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            HID_HELPER_FILENAME,
        )
        return F1HidHelper(helper_path, log_message=self.log_message)

    def _register_controls(self):
        for cc in REGISTERED_CCS:
            control = ButtonElement(True, MIDI_CC_TYPE, MIDI_CHANNEL, cc)
            control.name = "f1_cc_%d" % cc
            control.add_value_listener(
                self._on_control_value, identify_sender=True
            )

    # -- input handling --------------------------------------------------------

    def _on_control_value(self, value, sender=None):
        try:
            if self._disconnected or self._controller is None or sender is None:
                return
            event = self._translator.translate_cc(
                sender.message_identifier(), value
            )
            if event is None:
                return
            if isinstance(event, (KnobValue, FaderValue)):
                self._queue_analog_event(event)
                return
            self._ensure_bridge()
            self._controller.handle(event)
        except Exception as error:
            self._log_callback_error("control", error)

    def _queue_analog_event(self, event):
        """Coalesce high-rate 12-bit knob/fader events to ~60 Hz."""
        key = (type(event).__name__, event.index)
        self._pending_analog[key] = event
        now = time.monotonic()
        if now - self._last_analog_dispatch >= ANALOG_MIN_INTERVAL_SECONDS:
            self._flush_pending_analog(now)

    def _flush_pending_analog(self, now=None):
        if not self._pending_analog:
            return
        pending = list(self._pending_analog.values())
        self._pending_analog.clear()
        self._last_analog_dispatch = (
            time.monotonic() if now is None else now
        )
        for event in pending:
            try:
                if self._disconnected or self._controller is None:
                    return
                self._ensure_bridge()
                self._controller.handle(event)
            except Exception as error:
                self._log_callback_error("analog", error)

    # -- native session highlight ------------------------------------------

    def _set_native_session_highlight(
        self,
        track_offset,
        scene_offset,
        width,
        height,
        include_return_tracks=False,
    ):
        """Expose the Session layer window through Live's session box."""
        include_returns = bool(include_return_tracks)
        setter = getattr(self, "_set_session_highlight", None)
        if callable(setter):
            try:
                setter(
                    track_offset,
                    scene_offset,
                    width,
                    height,
                    include_returns,
                )
                return
            except Exception:
                pass
        c_instance = getattr(self, "_c_instance", None)
        setter = getattr(c_instance, "set_session_highlight", None)
        if callable(setter):
            try:
                setter(
                    track_offset,
                    scene_offset,
                    width,
                    height,
                    include_returns,
                )
            except Exception as error:
                self._log_callback_error("session_highlight", error)

    # -- F1Bridge discovery ------------------------------------------------------

    def _find_bridge(self):
        for control_surface in self._control_surfaces():
            if not getattr(control_surface, "is_f1_note_bridge", False):
                continue
            available = getattr(control_surface, "is_available", True)
            if callable(available):
                try:
                    available = available()
                except Exception:
                    available = True
            if available:
                return control_surface
        return None

    def _ensure_bridge(self):
        if (
            self._disconnected
            or self._controller is None
            or self._controller.bridge_available
        ):
            return
        bridge = self._find_bridge()
        if bridge is not None:
            self._controller.set_bridge(bridge)

    # -- callback boundaries -------------------------------------------------------

    def _log_callback_error(self, source, error):
        now = time.monotonic()
        times = getattr(self, "_callback_error_times", None)
        if times is None:
            times = {}
            self._callback_error_times = times
        last = times.get(source)
        if last is not None and now - last < 2.0:
            return
        times[source] = now
        self.log_message(
            "F1HidMain: %s callback failed: %r" % (source, error)
        )

    # -- poll task -------------------------------------------------------------------

    def _start_poll(self):
        self._poll_task = self._tasks.add(
            Task.loop(
                Task.wait(POLL_INTERVAL_SECONDS),
                Task.run(self._poll_playback),
            )
        )
        self._analog_task = self._tasks.add(
            Task.loop(
                Task.wait(ANALOG_FLUSH_INTERVAL_SECONDS),
                Task.run(self._fast_tick),
            )
        )

    def _fast_tick(self):
        self._flush_pending_analog()
        if self._disconnected or self._controller is None:
            return
        try:
            self._controller.tick_keys_notes()
        except Exception as error:
            self._log_callback_error("keys_notes", error)

    def _poll_playback(self):
        try:
            if self._disconnected or self._controller is None:
                return
            try:
                if self._output.poll():
                    self._controller.resend_all_feedback()
            except Exception as error:
                self._log_callback_error("hid_poll", error)
            self._last_controller_tick_at = time.monotonic()
            self._controller.tick()
        except Exception as error:
            self._log_callback_error("poll", error)

    def _stop_poll(self):
        for name in ("_poll_task", "_analog_task"):
            task = getattr(self, name)
            setattr(self, name, None)
            if task is not None:
                try:
                    task.kill()
                except Exception:
                    pass
        self._pending_analog.clear()

    # -- transport listeners ------------------------------------------------------------

    # -- view / track / scene listeners -----------------------------------------

    def _observe_view(self):
        song = self.song()
        view = getattr(song, "view", None)
        view_first_owners = (
            (view, "Song.view"),
            (song, "Song"),
        )
        song_first_owners = (
            (song, "Song"),
            (view, "Song.view"),
        )
        self._observe_attribute(
            view_first_owners,
            "highlighted_clip_slot",
            self._on_highlighted_clip_slot_changed,
        )
        self._observe_attribute(
            view_first_owners,
            "selected_track",
            self._on_selected_track_changed,
        )
        self._observe_attribute(
            view_first_owners,
            "selected_scene",
            self._on_selected_scene_changed,
        )
        self._observe_attribute(
            song_first_owners,
            "tracks",
            self._on_track_list_changed,
        )
        self._observe_attribute(
            song_first_owners,
            "scenes",
            self._on_scene_list_changed,
        )

    def _observe_attribute(self, owners, attribute, callback):
        add_name = "add_%s_listener" % attribute
        remove_name = "remove_%s_listener" % attribute
        for owner, label in owners:
            if owner is None:
                continue
            add_listener = getattr(owner, add_name, None)
            remove_listener = getattr(owner, remove_name, None)
            if not callable(add_listener) or not callable(remove_listener):
                continue
            self._add_listener(
                self._view_listeners,
                add_listener,
                remove_listener,
                callback,
                "F1HidMain: could not observe %s.%s" % (label, attribute),
            )
            return True
        return False

    def _add_listener(
        self, listeners, add_listener, remove_listener, callback,
        failure_message,
    ):
        try:
            add_listener(callback)
            listeners.append((remove_listener, callback))
        except Exception:
            self.log_message(failure_message)

    @staticmethod
    def _remove_listeners(listeners):
        for remove_listener, callback in listeners:
            try:
                remove_listener(callback)
            except Exception:
                pass
        listeners.clear()

    def _on_highlighted_clip_slot_changed(self, *args):
        try:
            if self._disconnected:
                return
            if self._backend is not None:
                self._backend.prefer_highlighted_clip_slot()
            self._refresh_with_source("highlighted_clip_slot")
        except Exception as error:
            self._log_callback_error("highlighted_clip_slot", error)

    def _remove_view_listeners(self):
        self._remove_listeners(self._view_listeners)

    def _on_track_list_changed(self, *args):
        try:
            if self._disconnected:
                return
            super_method = getattr(
                super(F1HidMain, self), "_on_track_list_changed", None
            )
            if callable(super_method):
                try:
                    super_method()
                except Exception:
                    pass
            self._refresh_with_source("track_list")
        except Exception as error:
            self._log_callback_error("track_list", error)

    def _on_scene_list_changed(self, *args):
        try:
            if self._disconnected:
                return
            super_method = getattr(
                super(F1HidMain, self), "_on_scene_list_changed", None
            )
            if callable(super_method):
                try:
                    super_method()
                except Exception:
                    pass
            self._refresh_with_source("scene_list")
        except Exception as error:
            self._log_callback_error("scene_list", error)

    def _on_selected_track_changed(self, *args):
        try:
            if self._disconnected:
                return
            super_method = getattr(
                super(F1HidMain, self), "_on_selected_track_changed", None
            )
            if callable(super_method):
                try:
                    super_method()
                except Exception:
                    pass
            if self._backend is not None:
                self._backend.prefer_selected_track()
            self._refresh_with_source("selected_track")
        except Exception as error:
            self._log_callback_error("selected_track", error)

    def _on_selected_scene_changed(self, *args):
        try:
            if self._disconnected:
                return
            super_method = getattr(
                super(F1HidMain, self), "_on_selected_scene_changed", None
            )
            if callable(super_method):
                try:
                    super_method()
                except Exception:
                    pass
            self._refresh_with_source("selected_scene")
        except Exception as error:
            self._log_callback_error("selected_scene", error)

    def _refresh_with_source(self, source):
        previous = self._active_refresh_source
        self._active_refresh_source = source
        try:
            self._refresh_from_live()
        finally:
            self._active_refresh_source = previous

    def _refresh_from_live(self):
        try:
            if self._disconnected or self._controller is None:
                return
            self._ensure_bridge()
            self._controller.handle(Refresh())
        except Exception as error:
            self._log_callback_error(
                getattr(self, "_active_refresh_source", "refresh"), error
            )

    def _observe_song_time(self):
        song = self.song()
        callback = self._on_current_song_time_changed
        add_listener = getattr(song, "add_current_song_time_listener", None)
        remove_listener = getattr(
            song, "remove_current_song_time_listener", None
        )
        if not callable(add_listener) or not callable(remove_listener):
            return
        self._add_listener(
            self._song_time_listeners,
            add_listener,
            remove_listener,
            callback,
            "F1HidMain: could not observe Song.current_song_time",
        )

    def _on_current_song_time_changed(self, *args):
        try:
            if self._disconnected:
                return
            if self._controller is not None:
                now = time.monotonic()
                if (
                    now - self._last_controller_tick_at
                    < SONG_TIME_TICK_MIN_INTERVAL_SECONDS
                ):
                    return
                self._last_controller_tick_at = now
                self._controller.tick()
        except Exception as error:
            self._log_callback_error("song_time", error)

    def _remove_song_time_listeners(self):
        self._remove_listeners(self._song_time_listeners)

    def _observe_transport(self):
        song = self.song()
        callback = self._on_song_is_playing_changed
        add_listener = getattr(song, "add_is_playing_listener", None)
        remove_listener = getattr(
            song, "remove_is_playing_listener", None
        )
        if not callable(add_listener) or not callable(remove_listener):
            return
        self._add_listener(
            self._transport_listeners,
            add_listener,
            remove_listener,
            callback,
            "F1HidMain: could not observe Song.is_playing",
        )

    def _on_song_is_playing_changed(self, *args):
        try:
            if self._disconnected:
                return
            if self._controller is not None:
                self._controller.refresh_transport_led()
                # Schedule/clear upcoming Keys playback flashes immediately
                # on start/stop edges; then let the next song-time event
                # update playhead/transport.
                self._controller.tick_keys_notes()
                self._last_controller_tick_at = -1.0
        except Exception as error:
            self._log_callback_error("transport", error)

    def _remove_transport_listeners(self):
        self._remove_listeners(self._transport_listeners)

    # -- teardown --------------------------------------------------------------------------

    def disconnect(self):
        self._disconnected = True
        self._stop_poll()
        self._remove_view_listeners()
        self._remove_transport_listeners()
        self._remove_song_time_listeners()
        if self._controller is not None:
            try:
                self._controller.release_all()
            except Exception as error:
                self.log_message(
                    "F1HidMain: controller release failed: %s" % error
                )
                try:
                    self._output.clear()
                except Exception:
                    pass
        try:
            self._output.close()
        except Exception as error:
            self.log_message("F1HidMain: output close failed: %s" % error)
        super(F1HidMain, self).disconnect()
