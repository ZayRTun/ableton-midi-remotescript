"""Spike: verify the in-Live bridge (Path C) on Live 12.1.10 Lite.

This script has no controls of its own. It must be configured as a second
Control Surface row whose Output port is the IAC virtual MIDI bus. The main
F1 spike script finds this instance and calls send_note().
"""
from __future__ import absolute_import, print_function, unicode_literals

from _Framework.ControlSurface import ControlSurface
from _Framework import Task


class F1SpikeBridge(ControlSurface):
    __module__ = __name__
    __doc__ = "F1 spike note bridge script (sends notes to its output port)"

    is_f1_note_bridge = True

    def __init__(self, c_instance):
        super(F1SpikeBridge, self).__init__(c_instance)
        self.log_message("F1SpikeBridge loaded")
        self.show_message("F1SpikeBridge loaded")

    def send_note(self, note, velocity=100, channel=0, duration=0.25):
        note = max(0, min(127, int(note)))
        velocity = max(1, min(127, int(velocity)))
        channel = int(channel) & 0x0F
        self.log_message(
            "F1SpikeBridge sending note=%d vel=%d ch=%d" % (note, velocity, channel)
        )
        self._send_midi((0x90 | channel, note, velocity))
        self._tasks.add(
            Task.sequence(
                Task.wait(duration),
                Task.run(lambda: self._note_off(note, channel)),
            )
        )

    def _note_off(self, note, channel):
        self._send_midi((0x80 | (channel & 0x0F), note, 0))
        self.log_message("F1SpikeBridge note off note=%d ch=%d" % (note, channel))
