"""Semantic input events accepted by the headless HID controller.

The Live shell translates the helper's fixed MIDI encoding into these
events; tests drive the controller with the same events directly. No event
carries a page field: F1HidMain has layers, not Controller Editor pages.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PadPress:
    index: int


@dataclass(frozen=True)
class PadRelease:
    index: int


@dataclass(frozen=True)
class ButtonPress:
    name: str
    # SYNC, QUANT, CAPTURE, REVERSE, TYPE, SIZE, BROWSE, SHIFT, S1..S4,
    # ENCODER_PUSH


@dataclass(frozen=True)
class ButtonRelease:
    name: str


@dataclass(frozen=True)
class EncoderDelta:
    delta: int


@dataclass(frozen=True)
class KnobValue:
    index: int
    value: int  # 0-16383, 14-bit


@dataclass(frozen=True)
class FaderValue:
    index: int
    value: int  # 0-16383, 14-bit


@dataclass(frozen=True)
class Refresh:
    pass
