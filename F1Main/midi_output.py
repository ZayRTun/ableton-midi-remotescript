"""Route controller feedback to the F1 hardware over MIDI CCs."""

from .control_map import (
    BUTTON_CCS,
    DISPLAY_CC,
    MIDI_CC_STATUS,
    MIDI_CHANNEL,
    PAD_CCS,
)
from .feedback import BUTTON_LED_MIDI_VALUES, PAD_COLOUR_MIDI_VALUES


class F1MidiOutput:
    def __init__(self, send_midi, show_status=None):
        self._send_midi = send_midi
        self._show_status = show_status if show_status is not None else (lambda message: None)

    def _send_cc(self, cc: int, value: int) -> None:
        self._send_midi((MIDI_CC_STATUS | MIDI_CHANNEL, cc, value & 0x7F))

    def set_pad_colour(self, index: int, colour) -> None:
        if not 0 <= index < len(PAD_CCS):
            return
        self._send_cc(PAD_CCS[index], PAD_COLOUR_MIDI_VALUES[colour])

    def set_button_led(self, button_name: str, state) -> None:
        cc = BUTTON_CCS.get(button_name)
        if cc is None:
            return
        self._send_cc(cc, BUTTON_LED_MIDI_VALUES[state])

    def show_display(self, value) -> None:
        if value is None:
            return
        self._send_cc(DISPLAY_CC, int(value))

    def show_status(self, message: str) -> None:
        self._show_status(message)
