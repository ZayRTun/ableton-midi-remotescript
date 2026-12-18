"""Spike: verify the in-Live bridge (Path C) on Live 12.1.10/12.1.11 Lite.

Registers every MIDI CC and Note on channel 1 (zero-based channel 0) so
Live forwards F1 pad/button messages to this script regardless of the
Controller Editor template. On a press it asks the F1SpikeBridge control
surface to emit a test note through its output port (expected to be IAC).
"""
from __future__ import absolute_import, print_function, unicode_literals

from _Framework.ControlSurface import ControlSurface
from _Framework.ButtonElement import ButtonElement
from _Framework.InputControlElement import MIDI_CC_TYPE, MIDI_NOTE_TYPE
from _Framework.SubjectSlot import subject_slot


class F1SpikeMain(ControlSurface):
    __module__ = __name__
    __doc__ = "F1 spike main script (bridge test)"
    CHANNEL = 12  # F1 Controller Editor template is sending on MIDI channel 13 (0xBC)

    def __init__(self, c_instance):
        super(F1SpikeMain, self).__init__(c_instance)
        self._spike_controls = []
        with self.component_guard():
            for cc in range(128):
                self._add_probe_control(MIDI_CC_TYPE, cc, "cc_%d" % cc)
            for note in range(128):
                self._add_probe_control(MIDI_NOTE_TYPE, note, "note_%d" % note)
        self._on_received_midi.subject = self
        self.request_rebuild_midi_map()
        self.log_message("F1SpikeMain loaded controls=%d" % len(self.controls))
        self.show_message("F1SpikeMain loaded")

    def disconnect(self):
        self._on_received_midi.subject = None
        self._spike_controls = []
        super(F1SpikeMain, self).disconnect()

    def _add_probe_control(self, message_type, identifier, name):
        button = ButtonElement(True, message_type, self.CHANNEL, identifier)
        button.name = name
        button.add_value_listener(self._on_probe_value, identify_sender=True)
        self._spike_controls.append(button)

    def build_midi_map(self, midi_map_handle):
        self.log_message(
            "F1SpikeMain build_midi_map controls=%d" % len(self.controls)
        )
        super(F1SpikeMain, self).build_midi_map(midi_map_handle)
        self.log_message(
            "F1SpikeMain build_midi_map forwarding=%d"
            % len(getattr(self, "_forwarding_registry", {}) or {})
        )

    def port_settings_changed(self):
        self.log_message("F1SpikeMain port_settings_changed")
        super(F1SpikeMain, self).port_settings_changed()

    def receive_midi(self, midi_bytes):
        self.log_message("F1SpikeMain receive_midi %s" % (midi_bytes,))
        super(F1SpikeMain, self).receive_midi(midi_bytes)

    def _on_probe_value(self, value, sender=None):
        name = getattr(sender, "name", "?")
        note = sender.message_identifier() if sender is not None else -1
        self.log_message(
            "F1SpikeMain probe value=%s sender=%s identifier=%s"
            % (value, name, note)
        )
        if value > 0:
            self._trigger_bridge()

    @subject_slot("received_midi")
    def _on_received_midi(self, *midi_bytes):
        self.log_message("F1SpikeMain raw midi: %s" % (midi_bytes,))

    def _find_bridge(self):
        for control_surface in self._control_surfaces():
            if getattr(control_surface, "is_f1_note_bridge", False):
                return control_surface
        return None

    def _trigger_bridge(self):
        bridge = self._find_bridge()
        self.log_message("F1SpikeMain bridge found: %s" % (bridge,))
        if bridge is not None:
            bridge.send_note(60, velocity=100, channel=0)
            self.show_message("F1SpikeMain: bridge sent note 60")
        else:
            self.show_message("F1SpikeMain: NO BRIDGE FOUND")
            self.log_message("F1SpikeMain: no bridge control surface found")
