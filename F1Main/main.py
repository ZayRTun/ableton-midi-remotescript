"""Thin Live `_Framework` shell for the F1 Sequencer page.

It registers every control in the F1 Controller Editor template on MIDI
channel 12 (zero-based), translates forwarded CC messages into controller
semantic events, and routes controller feedback to the F1 output port.
"""

from __future__ import absolute_import, print_function, unicode_literals

import os
import time

from _Framework import Task
from _Framework.ButtonElement import ButtonElement
from _Framework.ControlSurface import ControlSurface
from _Framework.InputControlElement import MIDI_CC_TYPE

from .backend import LomLiveBackend
from .control_map import (
    MIDI_CHANNEL,
    PAGE_BASIC,
    REGISTERED_CCS,
    flip_pad_rows,
)
from .controller import PadMode, SequencerController
from .events import PadPress, PadRelease, Refresh
from .midi_output import F1MidiOutput
from .midi_translation import translate_cc

try:
    from .hid_transport import (
        DEFAULT_DESTINATION as HID_MIDI_DESTINATION,
        F1HidHelper,
        F1HidOutput,
        HELPER_FILENAME as HID_HELPER_FILENAME,
    )
except Exception:
    F1HidHelper = None
    F1HidOutput = None
    HID_HELPER_FILENAME = "f1-hid-helper"
    HID_MIDI_DESTINATION = "IAC Driver Bus 1"

PLAYBACK_POLL_INTERVAL = 0.05


class F1Main(ControlSurface):
    __module__ = __name__
    __doc__ = "F1 Sequencer page Remote Script (main control surface)"

    def __init__(self, c_instance):
        super(F1Main, self).__init__(c_instance)
        self._hid_helper = None
        self._output = self._create_output()
        self._controller = None
        with self.component_guard():
            self._register_controls()
        self._backend = LomLiveBackend(self.song())
        self._controller = SequencerController(
            backend=self._backend,
            bridge=self._find_bridge(),
            surface=self._output,
            log_message=self.log_message,
            session_highlight=self._set_shift_session_highlight,
        )
        self._poll_task = None
        self._last_callback_error_at = 0.0
        self._last_callback_error_source = None
        self._start_playback_poll()
        self._view_listeners = []
        self._transport_listeners = []
        self._song_time_listeners = []
        self._observe_view()
        self._observe_transport()
        self._observe_song_time()
        self._log_context("init")
        self.request_rebuild_midi_map()
        self.log_message("F1Main loaded controls=%d" % len(self.controls))
        self.show_message("F1Main loaded")

    def _create_output(self):
        if F1HidHelper is not None and F1HidOutput is not None:
            try:
                helper_path = os.path.join(
                    os.path.dirname(os.path.abspath(__file__)),
                    HID_HELPER_FILENAME,
                )
                helper = F1HidHelper(
                    helper_path,
                    HID_MIDI_DESTINATION,
                    self.log_message,
                )
                if helper.start():
                    self._hid_helper = helper
                    self.log_message(
                        "F1Main: transport=hid destination=%r"
                        % helper.destination_name
                    )
                    return F1HidOutput(
                        helper,
                        self.show_message,
                        self.log_message,
                    )
                self.log_message(
                    "F1Main: HID helper unavailable; using MIDI output"
                )
            except Exception as error:
                self.log_message(
                    "F1Main: HID helper init failed: %s" % error
                )
        return F1MidiOutput(self._send_midi, self.show_message)

    def _register_controls(self):
        for cc in REGISTERED_CCS:
            control = ButtonElement(True, MIDI_CC_TYPE, MIDI_CHANNEL, cc)
            control.name = "f1_cc_%d" % cc
            control.add_value_listener(self._on_control_value, identify_sender=True)

    def _log_callback_error(self, source, error) -> None:
        now = time.monotonic()
        if (
            source == self._last_callback_error_source
            and now - self._last_callback_error_at < 2.0
        ):
            return
        self._last_callback_error_source = source
        self._last_callback_error_at = now
        self.log_message(
            "F1Main: %s callback failed: %r" % (source, error)
        )

    def _on_control_value(self, value, sender=None):
        try:
            if self._controller is None or sender is None:
                return
            event = translate_cc(sender.message_identifier(), value)
            if event is None:
                return
            if (
                getattr(event, "page", PAGE_BASIC) == PAGE_BASIC
                and self._controller.pad_mode is PadMode.STEPS
            ):
                if isinstance(event, PadPress):
                    event = PadPress(index=flip_pad_rows(event.index))
                elif isinstance(event, PadRelease):
                    event = PadRelease(index=flip_pad_rows(event.index))
            self._ensure_bridge()
            self._controller.handle(event)
        except Exception as error:
            self._log_callback_error("control", error)

    def _set_shift_session_highlight(
        self,
        track_offset,
        scene_offset,
        width,
        height,
        include_return_tracks=False,
    ):
        """Expose the 4x4 Shift session window through Live's session box."""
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
            except Exception:
                pass

    def _find_bridge(self):
        for control_surface in self._control_surfaces():
            if not getattr(
                control_surface, "is_f1_note_bridge", False
            ):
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

    def _on_track_list_changed(self, *args):
        try:
            super_method = getattr(
                super(F1Main, self), "_on_track_list_changed", None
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
                super(F1Main, self), "_on_scene_list_changed", None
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
            super(F1Main, self)._on_selected_track_changed()
            self._backend.prefer_selected_track()
            self._refresh_from_live()
            self._log_context("selected_track")
        except Exception as error:
            self._log_callback_error("selected_track", error)

    def _log_context(self, source):
        if self._controller is None:
            return
        track = self._backend.selected_track()
        mode = self._backend.selected_track_mode()
        self.log_message(
            "F1Main: %s context track=%r mode=%s"
            % (
                source,
                getattr(track, "name", track),
                getattr(mode, "name", mode),
            )
        )

    def _on_selected_scene_changed(self):
        try:
            super(F1Main, self)._on_selected_scene_changed()
            self._refresh_from_live()
        except Exception as error:
            self._log_callback_error("selected_scene", error)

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
                "F1Main: could not observe Song.view.%s" % attribute
            )

    def _on_highlighted_clip_slot_changed(self, *args):
        try:
            self._backend.prefer_highlighted_clip_slot()
            self._refresh_from_live()
            self._log_context("highlighted_clip_slot")
        except Exception as error:
            self._log_callback_error("highlighted_clip_slot", error)

    def _remove_view_listeners(self):
        for remove_listener, callback in self._view_listeners:
            try:
                remove_listener(callback)
            except Exception:
                pass
        self._view_listeners = []

    def _start_playback_poll(self):
        self._poll_task = self._tasks.add(
            Task.loop(
                Task.wait(PLAYBACK_POLL_INTERVAL),
                Task.run(self._poll_playback),
            )
        )

    def _poll_playback(self):
        try:
            if self._controller is None:
                return
            poll = getattr(self._output, "poll", None)
            if callable(poll):
                try:
                    if poll():
                        self._controller.resend_all_feedback()
                except Exception as error:
                    self._log_callback_error("hid_poll", error)
            self._controller.tick()
        except Exception as error:
            self._log_callback_error("poll", error)

    def _stop_playback_poll(self):
        task = self._poll_task
        self._poll_task = None
        if task is None:
            return
        try:
            task.kill()
        except Exception:
            pass

    def _refresh_from_live(self):
        try:
            if self._controller is None:
                return
            self._ensure_bridge()
            self._controller.handle(Refresh())
        except Exception as error:
            self._log_callback_error("refresh", error)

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
            self.log_message("F1Main: could not observe Song.is_playing")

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
                "F1Main: could not observe Song.current_song_time"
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

    def disconnect(self):
        self._stop_playback_poll()
        self._remove_view_listeners()
        self._remove_transport_listeners()
        self._remove_song_time_listeners()
        if self._controller is not None:
            self._controller.release_all()
            self._controller = None
        close = getattr(self._output, "close", None)
        if callable(close):
            try:
                close()
            except Exception as error:
                self.log_message("F1Main: output close failed: %s" % error)
        super(F1Main, self).disconnect()
