"""F1Bridge: sends notes to its output port (configured as IAC Driver Bus 1)."""

from __future__ import absolute_import, print_function, unicode_literals

from _Framework.ControlSurface import ControlSurface
from _Framework import Task


class F1Bridge(ControlSurface):
    __module__ = __name__
    __doc__ = "Note bridge Remote Script; Output port should be IAC Driver (Bus 1)"

    is_f1_note_bridge = True

    def __init__(self, c_instance):
        super(F1Bridge, self).__init__(c_instance)
        self.log_message("F1Bridge loaded")
        self.show_message("F1Bridge loaded")

    def send_note_on(self, note, velocity=100, channel=0):
        note = max(0, min(127, int(note)))
        velocity = max(1, min(127, int(velocity)))
        channel = int(channel) & 0x0F
        self._send_midi((0x90 | channel, note, velocity))
        self.log_message("F1Bridge note on note=%d vel=%d ch=%d" % (note, velocity, channel))

    def send_note_off(self, note, channel=0):
        note = max(0, min(127, int(note)))
        channel = int(channel) & 0x0F
        self._send_midi((0x80 | channel, note, 0))
        self.log_message("F1Bridge note off note=%d ch=%d" % (note, channel))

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
