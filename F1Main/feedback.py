"""Semantic hardware feedback (pad colours, button LEDs, display)."""

from enum import Enum
from typing import Protocol

from .palette import IndexedPadColour


class PadColour(Enum):
    OFF = "off"
    DIM_BLUE = "dim_blue"
    DIM_GREEN = "dim_green"
    DIM_WARM_YELLOW = "dim_warm_yellow"
    DIM_CYAN = "dim_cyan"
    DIM_FUCHSIA = "dim_fuchsia"
    DIM_VIOLET = "dim_violet"
    BRIGHT_GREEN = "bright_green"
    BRIGHT_WHITE = "bright_white"
    BRIGHT_WARM_YELLOW = "bright_warm_yellow"
    BRIGHT_FUCHSIA = "bright_fuchsia"
    BRIGHT_VIOLET = "bright_violet"
    PLAYHEAD = "playhead"
    CYAN = "cyan"
    DIM_BLUE_GREY = "dim_blue_grey"


class LedState(Enum):
    OFF = "off"
    DIM = "dim"
    BRIGHT = "bright"


# F1 pads use Controller Editor Indexed mode. The Controller Editor manual's
# Indexed table assigns each colour four consecutive MIDI values:
# dim, dim-flash, bright, flash. Bases: black 0, red 4, orange 8, light
# orange 12, warm yellow 16, yellow 20, lime 24, green 28, mint 32, cyan 36,
# turquoise 40, blue 44, plum 48, violet 52, purple 56, magenta 60, fuchsia
# 64, white 68.
PAD_COLOUR_MIDI_VALUES = {
    PadColour.OFF: 0,  # black dim
    PadColour.DIM_BLUE: 44,  # blue dim
    PadColour.DIM_GREEN: 28,  # green dim
    PadColour.DIM_WARM_YELLOW: 16,  # warm yellow dim
    PadColour.DIM_CYAN: 36,  # cyan dim
    PadColour.DIM_FUCHSIA: 64,  # fuchsia dim
    PadColour.DIM_VIOLET: 52,  # violet dim
    PadColour.BRIGHT_GREEN: 30,  # green bright
    PadColour.BRIGHT_WHITE: 70,  # white bright
    PadColour.BRIGHT_WARM_YELLOW: 18,  # warm yellow bright
    PadColour.BRIGHT_FUCHSIA: 66,  # fuchsia bright
    PadColour.BRIGHT_VIOLET: 54,  # violet bright
    PadColour.PLAYHEAD: 22,  # yellow bright
    PadColour.CYAN: 38,  # cyan bright
    PadColour.DIM_BLUE_GREY: 68,  # white dim (grey)
}

# Button LEDs are driven by sending a CC value to the button's CC number.
BUTTON_LED_MIDI_VALUES = {
    LedState.OFF: 0,
    LedState.DIM: 1,
    LedState.BRIGHT: 127,
}


def pad_colour_midi_value(colour) -> int:
    if isinstance(colour, IndexedPadColour):
        return colour.midi_value
    return PAD_COLOUR_MIDI_VALUES.get(colour, 0)


class SurfaceOutput(Protocol):
    def set_pad_colour(
        self, index: int, colour, page: str = "basic"
    ) -> None: ...

    def set_button_led(
        self, button_name: str, state: LedState, page: str = "basic"
    ) -> None: ...

    def show_display(
        self, value: int | None, page: str = "basic"
    ) -> None: ...

    def show_status(self, message: str) -> None: ...


class NullSurfaceOutput:
    def set_pad_colour(self, index: int, colour, page: str = "basic") -> None:
        pass

    def set_button_led(
        self, button_name: str, state: LedState, page: str = "basic"
    ) -> None:
        pass

    def show_display(self, value: int | None, page: str = "basic") -> None:
        pass

    def show_status(self, message: str) -> None:
        pass
