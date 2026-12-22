"""F1Bridge: sends audition notes to IAC via a CoreMIDI child helper."""

from __future__ import absolute_import, print_function, unicode_literals

import os
import time

from _Framework.ControlSurface import ControlSurface
from _Framework import Task

try:
    from .helper_output import HelperMidiOutput
except Exception:
    HelperMidiOutput = None

DEFAULT_IAC_DESTINATION = "from_python"
HELPER_RESTART_INTERVAL_SECONDS = 2.0


class F1Bridge(ControlSurface):
    __module__ = __name__
    __doc__ = "Note bridge Remote Script; sends notes to IAC from_python via helper"

    is_f1_note_bridge = True

    def __init__(self, c_instance, midi_output=None):
        super(F1Bridge, self).__init__(c_instance)
        self._midi_output = midi_output
        self._active_notes = set()
        self._disconnected = False
        self._helper_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "f1bridge-midi-helper",
        )
        self._last_helper_restart = -HELPER_RESTART_INTERVAL_SECONDS
        if self._midi_output is None:
            self._midi_output = self._create_helper_output()
        if self._midi_output is not None:
            try:
                name = self._midi_output.destination_name
            except Exception:
                name = DEFAULT_IAC_DESTINATION
            self.log_message("F1Bridge: helper output ready -> %s" % name)
        else:
            self.log_message(
                "F1Bridge: helper output unavailable; using Control Surface output"
            )
        self.log_message("F1Bridge loaded")
        self.show_message("F1Bridge loaded")

    @property
    def is_available(self):
        return not self._disconnected

    def _create_helper_output(self):
        if HelperMidiOutput is None:
            return None
        try:
            return HelperMidiOutput(
                self._helper_path, DEFAULT_IAC_DESTINATION
            )
        except Exception as error:
            self.log_message("F1Bridge: helper init failed: %s" % error)
            return None

    def _close_output(self, output):
        if output is None:
            return
        close = getattr(output, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    def _restart_helper_output(self):
        if HelperMidiOutput is None:
            return False
        now = time.monotonic()
        if now - self._last_helper_restart < HELPER_RESTART_INTERVAL_SECONDS:
            return False
        self._last_helper_restart = now
        output = self._create_helper_output()
        if output is None:
            return False
        self._midi_output = output
        self.log_message("F1Bridge: helper restarted")
        return True

    def _emit_midi(self, message):
        if self._midi_output is not None:
            try:
                self._midi_output.send_message(message)
                return
            except Exception as error:
                self.log_message("F1Bridge: helper send failed: %s" % error)
                failed = self._midi_output
                self._midi_output = None
                self._close_output(failed)
        if self._restart_helper_output():
            try:
                self._midi_output.send_message(message)
                return
            except Exception as error:
                self.log_message("F1Bridge: helper send failed: %s" % error)
                failed = self._midi_output
                self._midi_output = None
                self._close_output(failed)
        # Fallback for environments where the helper is unavailable.
        self._send_midi(message)

    def disconnect(self):
        self._disconnected = True
        self.release_all_notes()
        output = self._midi_output
        self._midi_output = None
        if output is not None:
            close = getattr(output, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
        try:
            super(F1Bridge, self).disconnect()
        except Exception:
            pass

    def send_note_on(self, note, velocity=100, channel=0):
        note = max(0, min(127, int(note)))
        velocity = max(1, min(127, int(velocity)))
        channel = int(channel) & 0x0F
        self._active_notes.add((channel, note))
        self._emit_midi((0x90 | channel, note, velocity))
        self.log_message("F1Bridge note on note=%d vel=%d ch=%d" % (note, velocity, channel))

    def send_note_off(self, note, channel=0):
        note = max(0, min(127, int(note)))
        channel = int(channel) & 0x0F
        self._active_notes.discard((channel, note))
        self._emit_midi((0x80 | channel, note, 0))
        self.log_message("F1Bridge note off note=%d ch=%d" % (note, channel))

    def release_all_notes(self):
        notes = sorted(self._active_notes)
        self._active_notes.clear()
        for channel, note in notes:
            self._emit_midi((0x80 | channel, note, 0))

    def send_note(self, note, velocity=100, channel=0, duration=0.25):
        note = max(0, min(127, int(note)))
        channel = int(channel) & 0x0F
        self.send_note_on(note, velocity=velocity, channel=channel)
        self._tasks.add(
            Task.sequence(
                Task.wait(float(duration)),
                Task.run(lambda: self.send_note_off(note, channel)),
            )
        )
