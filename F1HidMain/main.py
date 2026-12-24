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
from .events import Refresh
from .helper_client import (
    F1HidHelper,
    F1HidSurface,
    HELPER_FILENAME as HID_HELPER_FILENAME,
)

POLL_INTERVAL_SECONDS = 0.05


class F1HidMain(ControlSurface):
    __module__ = __name__
    __doc__ = "F1HidMain HID-native Remote Script (main control surface)"

    def __init__(self, c_instance):
        super(F1HidMain, self).__init__(c_instance)
        self._controller = None
        with self.component_guard():
            self._register_controls()
        self._translator = ControlTranslator()
        self._helper = self._create_helper()
        self._output = F1HidSurface(
            self._helper,
            show_status=self.show_message,
            log_message=self.log_message,
        )
        if self._helper.start():
            self.log_message(
                "F1HidMain: transport=hid destination=%r"
                % self._helper.destination_name
            )
        else:
            self.log_message(
                "F1HidMain: HID helper unavailable; feedback disabled "
                "until it starts"
            )
        self._backend = LomLiveBackend(self.song())
        self._last_callback_error_at = 0.0
        self._last_callback_error_source = None
        self._controller = HidController(
            backend=self._backend,
            surface=self._output,
            log_message=self.log_message,
            session_highlight=self._set_native_session_highlight,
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
            if self._controller is None or sender is None:
                return
            event = self._translator.translate_cc(
                sender.message_identifier(), value
            )
            if event is None:
                return
            self._ensure_bridge()
            self._controller.handle(event)
        except Exception as error:
            self._log_callback_error("control", error)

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
        if self._controller is None or self._controller.bridge_available:
            return
        bridge = self._find_bridge()
        if bridge is not None:
            self._controller.set_bridge(bridge)

    # -- callback boundaries -------------------------------------------------------

    def _log_callback_error(self, source, error):
        now = time.monotonic()
        if (
            source == self._last_callback_error_source
            and now - self._last_callback_error_at < 2.0
        ):
            return
        self._last_callback_error_source = source
        self._last_callback_error_at = now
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

    def _poll_playback(self):
        try:
            if self._controller is None:
                return
            try:
                if self._output.poll():
                    self._controller.resend_all_feedback()
            except Exception as error:
                self._log_callback_error("hid_poll", error)
            self._controller.tick()
        except Exception as error:
            self._log_callback_error("poll", error)

    def _stop_poll(self):
        task = self._poll_task
        self._poll_task = None
        if task is None:
            return
        try:
            task.kill()
        except Exception:
            pass

    # -- transport listeners ------------------------------------------------------------

    # -- view / track / scene listeners -----------------------------------------

    def _observe_view(self):
        view = getattr(self.song(), "view", None)
        if view is None:
            return
        attribute = "highlighted_clip_slot"
        add_listener = getattr(view, "add_%s_listener" % attribute, None)
        remove_listener = getattr(
            view, "remove_%s_listener" % attribute, None
        )
        if not callable(add_listener) or not callable(remove_listener):
            return
        callback = self._on_highlighted_clip_slot_changed
        try:
            add_listener(callback)
            self._view_listeners.append((remove_listener, callback))
        except Exception:
            self.log_message(
                "F1HidMain: could not observe Song.view.%s" % attribute
            )

    def _on_highlighted_clip_slot_changed(self, *args):
        try:
            if self._backend is not None:
                self._backend.prefer_highlighted_clip_slot()
            self._refresh_from_live()
        except Exception as error:
            self._log_callback_error("highlighted_clip_slot", error)

    def _remove_view_listeners(self):
        for remove_listener, callback in self._view_listeners:
            try:
                remove_listener(callback)
            except Exception:
                pass
        self._view_listeners = []

    def _on_track_list_changed(self, *args):
        try:
            super_method = getattr(
                super(F1HidMain, self), "_on_track_list_changed", None
            )
            if callable(super_method):
                try:
                    super_method()
                except Exception:
                    pass
            self._refresh_from_live()
        except Exception as error:
            self._log_callback_error("track_list", error)

    def _on_scene_list_changed(self, *args):
        try:
            super_method = getattr(
                super(F1HidMain, self), "_on_scene_list_changed", None
            )
            if callable(super_method):
                try:
                    super_method()
                except Exception:
                    pass
            self._refresh_from_live()
        except Exception as error:
            self._log_callback_error("scene_list", error)

    def _on_selected_track_changed(self):
        try:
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
            self._refresh_from_live()
        except Exception as error:
            self._log_callback_error("selected_track", error)

    def _on_selected_scene_changed(self):
        try:
            super_method = getattr(
                super(F1HidMain, self), "_on_selected_scene_changed", None
            )
            if callable(super_method):
                try:
                    super_method()
                except Exception:
                    pass
            self._refresh_from_live()
        except Exception as error:
            self._log_callback_error("selected_scene", error)

    def _refresh_from_live(self):
        try:
            if self._controller is None:
                return
            self._ensure_bridge()
            self._controller.handle(Refresh())
        except Exception as error:
            self._log_callback_error("refresh", error)

    def _observe_song_time(self):
        song = self.song()
        callback = self._on_current_song_time_changed
        add_listener = getattr(song, "add_current_song_time_listener", None)
        remove_listener = getattr(
            song, "remove_current_song_time_listener", None
        )
        if not callable(add_listener) or not callable(remove_listener):
            return
        try:
            add_listener(callback)
            self._song_time_listeners.append((remove_listener, callback))
        except Exception:
            self.log_message(
                "F1HidMain: could not observe Song.current_song_time"
            )

    def _on_current_song_time_changed(self, *args):
        try:
            if self._controller is not None:
                self._controller.tick()
        except Exception as error:
            self._log_callback_error("song_time", error)

    def _remove_song_time_listeners(self):
        for remove_listener, callback in self._song_time_listeners:
            try:
                remove_listener(callback)
            except Exception:
                pass
        self._song_time_listeners = []

    def _observe_transport(self):
        song = self.song()
        callback = self._on_song_is_playing_changed
        add_listener = getattr(song, "add_is_playing_listener", None)
        remove_listener = getattr(
            song, "remove_is_playing_listener", None
        )
        if not callable(add_listener) or not callable(remove_listener):
            return
        try:
            add_listener(callback)
            self._transport_listeners.append((remove_listener, callback))
        except Exception:
            self.log_message("F1HidMain: could not observe Song.is_playing")

    def _on_song_is_playing_changed(self, *args):
        try:
            if self._controller is not None:
                self._controller.refresh_transport_led()
        except Exception as error:
            self._log_callback_error("transport", error)

    def _remove_transport_listeners(self):
        for remove_listener, callback in self._transport_listeners:
            try:
                remove_listener(callback)
            except Exception:
                pass
        self._transport_listeners = []

    # -- teardown --------------------------------------------------------------------------

    def disconnect(self):
        self._stop_poll()
        self._remove_view_listeners()
        self._remove_transport_listeners()
        self._remove_song_time_listeners()
        if self._controller is not None:
            self._controller.release_all()
        try:
            self._output.close()
        except Exception as error:
            self.log_message("F1HidMain: output close failed: %s" % error)
        super(F1HidMain, self).disconnect()
