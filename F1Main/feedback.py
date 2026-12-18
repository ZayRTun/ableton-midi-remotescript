"""Semantic hardware feedback (pad colours, button LEDs, display)."""

from enum import Enum
from typing import Protocol


class PadColour(Enum):
    OFF = "off"
    DIM_BLUE = "dim_blue"
    DIM_GREEN = "dim_green"
    BRIGHT_GREEN = "bright_green"
    BRIGHT_WHITE = "bright_white"
    BRIGHT_YELLOW = "bright_yellow"
    PLAYHEAD = "playhead"
    CYAN = "cyan"
    DIM_BLUE_GREY = "dim_blue_grey"


class LedState(Enum):
    OFF = "off"
    DIM = "dim"
    BRIGHT = "bright"


# F1 pads use Controller Editor Indexed mode: the top 2 bits select the dim
# state and the low 5 bits select one of 32 colours. Palette indices and dim
# states below are provisional placeholders until mapped on the hardware.
PAD_COLOUR_MIDI_VALUES = {
    PadColour.OFF: 0x00,
    PadColour.DIM_BLUE: 0x21,
    PadColour.DIM_GREEN: 0x22,
    PadColour.BRIGHT_GREEN: 0x42,
    PadColour.BRIGHT_WHITE: 0x43,
    PadColour.BRIGHT_YELLOW: 0x44,
    PadColour.CYAN: 0x45,
    PadColour.PLAYHEAD: 0x46,
    PadColour.DIM_BLUE_GREY: 0x23,
}

# Button LEDs are driven by sending a CC value to the button's CC number.
BUTTON_LED_MIDI_VALUES = {
    LedState.OFF: 0,
    LedState.DIM: 1,
    LedState.BRIGHT: 127,
}


class SurfaceOutput(Protocol):
    def set_pad_colour(self, index: int, colour: PadColour) -> None: ...

    def set_button_led(self, button_name: str, state: LedState) -> None: ...

    def show_display(self, value: int | None) -> None: ...

    def show_status(self, message: str) -> None: ...


class NullSurfaceOutput:
    def set_pad_colour(self, index: int, colour: PadColour) -> None:
        pass

    def set_button_led(self, button_name: str, state: LedState) -> None:
        pass

    def show_display(self, value: int | None) -> None:
        pass

    def show_status(self, message: str) -> None:
        pass
