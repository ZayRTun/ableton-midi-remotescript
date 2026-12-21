"""Semantic input events accepted by the headless controller.

The Live shell translates MIDI/CC messages into these events; tests drive the
controller with the same events directly.
"""

from dataclasses import dataclass

from .control_map import PAGE_BASIC


@dataclass(frozen=True)
class PadPress:
    index: int
    page: str = PAGE_BASIC


@dataclass(frozen=True)
class PadRelease:
    index: int
    page: str = PAGE_BASIC


@dataclass(frozen=True)
class ButtonPress:
    name: str
    page: str = PAGE_BASIC


@dataclass(frozen=True)
class ButtonRelease:
    name: str
    page: str = PAGE_BASIC


@dataclass(frozen=True)
class EncoderDelta:
    delta: int
    page: str = PAGE_BASIC


@dataclass(frozen=True)
class KnobValue:
    index: int
    value: int
    page: str = PAGE_BASIC


@dataclass(frozen=True)
class FaderValue:
    index: int
    value: int
    page: str = PAGE_BASIC


@dataclass(frozen=True)
class Refresh:
    pass
