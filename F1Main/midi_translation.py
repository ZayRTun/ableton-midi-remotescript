"""Translate incoming Controller Editor CC messages into semantic events."""

from .control_map import (
    BUTTON_CC_TO_NAME,
    ENCODER_TURN_CC,
    FADER_CC_TO_INDEX,
    KNOB_CC_TO_INDEX,
    PAD_CC_TO_INDEX,
)
from .events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
)


def encoder_turn_delta(value: int):
    """Interpret a relative encoder CC value as a signed step delta.

    Two's-complement style: 1-63 are clockwise steps, 65-127 are counter-
    clockwise steps; 0 and 64 are centre/no-move values.
    """
    if value == 0 or value == 64:
        return None
    if value < 64:
        return value
    return value - 128


def translate_cc(cc: int, value: int):
    if cc in PAD_CC_TO_INDEX:
        index = PAD_CC_TO_INDEX[cc]
        if value > 0:
            return PadPress(index=index)
        return PadRelease(index=index)
    if cc in BUTTON_CC_TO_NAME:
        if value > 0:
            return ButtonPress(name=BUTTON_CC_TO_NAME[cc])
        return ButtonRelease(name=BUTTON_CC_TO_NAME[cc])
    if cc in KNOB_CC_TO_INDEX:
        return KnobValue(index=KNOB_CC_TO_INDEX[cc], value=value)
    if cc in FADER_CC_TO_INDEX:
        return FaderValue(index=FADER_CC_TO_INDEX[cc], value=value)
    if cc == ENCODER_TURN_CC:
        delta = encoder_turn_delta(value)
        if delta is None:
            return None
        return EncoderDelta(delta=delta)
    return None
