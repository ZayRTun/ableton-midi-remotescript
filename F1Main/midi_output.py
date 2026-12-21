"""Route controller feedback to the F1 hardware over MIDI CCs."""

from .control_map import (
    BUTTON_CCS_BY_PAGE,
    DISPLAY_CC_BY_PAGE,
    MIDI_CC_STATUS,
    MIDI_CHANNEL,
    PAD_CCS_BY_PAGE,
    PAGE_BASIC,
)
from .feedback import (
    BUTTON_LED_MIDI_VALUES,
    pad_colour_midi_value,
)


class F1MidiOutput:
    def __init__(self, send_midi, show_status=None):
        self._send_midi = send_midi
        self._show_status = show_status if show_status is not None else (lambda message: None)

    def _send_cc(self, cc: int, value: int) -> None:
        self._send_midi((MIDI_CC_STATUS | MIDI_CHANNEL, cc, value & 0x7F))

    def _pad_ccs(self, page):
        return PAD_CCS_BY_PAGE.get(page, PAD_CCS_BY_PAGE[PAGE_BASIC])

    def set_pad_colour(self, index: int, colour, page: str = PAGE_BASIC) -> None:
        pad_ccs = self._pad_ccs(page)
        if not 0 <= index < len(pad_ccs):
            return
        value = pad_colour_midi_value(colour)
        self._send_cc(pad_ccs[index], value)

    def set_button_led(
        self, button_name: str, state, page: str = PAGE_BASIC
    ) -> None:
        button_ccs = BUTTON_CCS_BY_PAGE.get(
            page, BUTTON_CCS_BY_PAGE[PAGE_BASIC]
        )
        cc = button_ccs.get(button_name)
        if cc is None:
            return
        self._send_cc(cc, BUTTON_LED_MIDI_VALUES[state])

    def show_display(self, value, page: str = PAGE_BASIC) -> None:
        if value is None:
            return
        display_cc = DISPLAY_CC_BY_PAGE.get(
            page, DISPLAY_CC_BY_PAGE[PAGE_BASIC]
        )
        self._send_cc(display_cc, int(value))

    def show_status(self, message: str) -> None:
        self._show_status(message)
