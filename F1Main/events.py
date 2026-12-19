"""Semantic input events accepted by the headless controller.

The Live shell translates MIDI/CC messages into these events; tests drive the
controller with the same events directly.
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


@dataclass(frozen=True)
class ButtonRelease:
    name: str


@dataclass(frozen=True)
class EncoderDelta:
    delta: int


@dataclass(frozen=True)
class KnobValue:
    index: int
    value: int


@dataclass(frozen=True)
class FaderValue:
    index: int
    value: int


@dataclass(frozen=True)
class Refresh:
    pass
