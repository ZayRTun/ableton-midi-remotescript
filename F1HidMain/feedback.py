"""Semantic hardware feedback protocol for F1HidMain (RGB pads, LEDs).

The controller and layers speak semantic colours and LED states; the
surface implementation (``helper_client.F1HidSurface`` in bridge mode, a
recording fake in tests) maps them to the helper's frame commands.
"""

from enum import Enum
from typing import Protocol

from .palette import (
    DEVICE_BANK_RGB,
    DEVICE_LAYER_RGB,
    DEVICE_SLOT_RGB,
    DIM_WHITE_RGB,
    DRUM_DIM_GREEN_RGB,
    KEY_DIM_BLUE_RGB,
    CLIP_NOTE_FLASH_RGB,
    NOTE_FLASH_RGB,
    KEY_FIFTH_DIM_RGB,
    KEY_FIFTH_RGB,
    KEY_ROOT_DIM_RGB,
    KEY_ROOT_RGB,
    STEP_CONT_MATCHED_RGBS,
    STEP_CONT_OTHER_RGBS,
    STEP_MATCHED_RGB,
    STEP_OTHER_DIM_BLUE_RGB,
    STEP_OUTSIDE_LOOP_RGB,
    STEP_PLAYHEAD_RGB,
    STEP_RECORD_RGB,
    KEY_SEVENTH_DIM_RGB,
    KEY_SEVENTH_RGB,
    KEY_THIRD_DIM_RGB,
    KEY_THIRD_RGB,
    MIXER_LAYER_RGB,
    OFF_RGB,
    RED_RGB,
    SEQUENCER_LAYER_RGB,
    SESSION_LAYER_RGB,
    WHITE_RGB,
    dim_rgb,
)


class PadColour(Enum):
    """Semantic pad colours; each carries a 7-bit ``(r, g, b)`` tuple."""

    OFF = OFF_RGB
    WHITE = WHITE_RGB
    DIM_WHITE = DIM_WHITE_RGB
    RED = RED_RGB
    LAYER_SESSION = SESSION_LAYER_RGB
    LAYER_SESSION_DIM = dim_rgb(SESSION_LAYER_RGB)
    LAYER_MIXER = MIXER_LAYER_RGB
    LAYER_MIXER_DIM = dim_rgb(MIXER_LAYER_RGB)
    LAYER_DEVICE = DEVICE_LAYER_RGB
    LAYER_DEVICE_DIM = dim_rgb(DEVICE_LAYER_RGB)
    LAYER_SEQUENCER = SEQUENCER_LAYER_RGB
    LAYER_SEQUENCER_DIM = dim_rgb(SEQUENCER_LAYER_RGB)
    DEVICE_SLOT_DIM = dim_rgb(DEVICE_SLOT_RGB)
    DEVICE_BANK_DIM = dim_rgb(DEVICE_BANK_RGB)
    KEY_ROOT = KEY_ROOT_RGB
    KEY_ROOT_DIM = KEY_ROOT_DIM_RGB
    KEY_THIRD = KEY_THIRD_RGB
    KEY_THIRD_DIM = KEY_THIRD_DIM_RGB
    KEY_FIFTH = KEY_FIFTH_RGB
    KEY_FIFTH_DIM = KEY_FIFTH_DIM_RGB
    KEY_SEVENTH = KEY_SEVENTH_RGB
    KEY_SEVENTH_DIM = KEY_SEVENTH_DIM_RGB
    KEY_DIM_BLUE = KEY_DIM_BLUE_RGB
    NOTE_FLASH = NOTE_FLASH_RGB
    CLIP_NOTE_FLASH = CLIP_NOTE_FLASH_RGB
    DRUM_DIM_GREEN = DRUM_DIM_GREEN_RGB
    STEP_MATCHED = STEP_MATCHED_RGB
    STEP_OTHER = STEP_OTHER_DIM_BLUE_RGB
    STEP_OUTSIDE_LOOP = STEP_OUTSIDE_LOOP_RGB
    STEP_PLAYHEAD = STEP_PLAYHEAD_RGB
    STEP_RECORD = STEP_RECORD_RGB
    STEP_CONT_MATCHED_LOW = STEP_CONT_MATCHED_RGBS[0]
    STEP_CONT_MATCHED_MID = STEP_CONT_MATCHED_RGBS[1]
    STEP_CONT_MATCHED_HIGH = STEP_CONT_MATCHED_RGBS[2]
    STEP_CONT_OTHER_LOW = STEP_CONT_OTHER_RGBS[0]
    STEP_CONT_OTHER_MID = STEP_CONT_OTHER_RGBS[1]
    STEP_CONT_OTHER_HIGH = STEP_CONT_OTHER_RGBS[2]

    @property
    def rgb(self):
        return self.value


class LedState(Enum):
    OFF = "off"
    DIM = "dim"
    BRIGHT = "bright"


# Button LED brightness values sent to the helper (0-127).
BUTTON_LED_BRIGHTNESS = {
    LedState.OFF: 0,
    LedState.DIM: 20,
    LedState.BRIGHT: 127,
}


class SurfaceOutput(Protocol):
    def set_pad_colour(self, index: int, colour) -> None: ...

    def set_button_led(self, name: str, state: LedState) -> None: ...

    def set_bottom_leds(self, index: int, a: LedState, b: LedState) -> None: ...

    def show_display(
        self,
        left,
        right,
        left_dot: bool = False,
        right_dot: bool = False,
        brightness: int = 127,
    ) -> None: ...

    def show_status(self, message: str) -> None: ...

    def clear(self) -> None: ...

    def resend(self) -> None: ...

    def ping(self) -> bool: ...

    def schedule_flash_pulses(self, pulses) -> bool: ...

    def append_flash_pulses(self, pulses) -> bool: ...

    def append_led_pulses(self, pulses) -> bool: ...

    def append_button_pulses(self, pulses) -> bool: ...

    def clear_flash_pulses(self, scopes=None) -> bool: ...


class NullSurfaceOutput:
    """Safe no-op surface used when no feedback sink is available."""

    __module__ = __name__

    def set_pad_colour(self, index: int, colour) -> None:
        pass

    def set_button_led(self, name: str, state: LedState) -> None:
        pass

    def set_bottom_leds(self, index: int, a: LedState, b: LedState) -> None:
        pass

    def show_display(
        self,
        left,
        right,
        left_dot: bool = False,
        right_dot: bool = False,
        brightness: int = 127,
    ) -> None:
        pass

    def show_status(self, message: str) -> None:
        pass

    def clear(self) -> None:
        pass

    def resend(self) -> None:
        pass

    def ping(self) -> bool:
        return False

    def schedule_flash_pulses(self, pulses) -> bool:
        return True

    def append_flash_pulses(self, pulses) -> bool:
        return True

    def append_led_pulses(self, pulses) -> bool:
        return True

    def append_button_pulses(self, pulses) -> bool:
        return True

    def clear_flash_pulses(self, scopes=None) -> bool:
        return True
