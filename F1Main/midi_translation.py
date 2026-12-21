"""Translate incoming Controller Editor CC messages into semantic events."""

from .control_map import (
    BUTTON_CC_TO_NAME,
    ENCODER_TURN_CC,
    FADER_CC_TO_INDEX,
    KNOB_CC_TO_INDEX,
    PAGE_BASIC,
    PAGE_SHIFT,
    PAD_CC_TO_INDEX,
    SHIFT_BUTTON_CC_TO_NAME,
    SHIFT_ENCODER_TURN_CC,
    SHIFT_FADER_CC_TO_INDEX,
    SHIFT_KNOB_CC_TO_INDEX,
    SHIFT_PAD_CC_TO_INDEX,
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


def _translate_page(
    cc: int,
    value: int,
    page: str,
    pad_map,
    button_map,
    knob_map,
    fader_map,
    encoder_turn_cc: int,
):
    if cc in pad_map:
        index = pad_map[cc]
        if value > 0:
            return PadPress(index=index, page=page)
        return PadRelease(index=index, page=page)
    if cc in button_map:
        name = button_map[cc]
        if value > 0:
            return ButtonPress(name=name, page=page)
        return ButtonRelease(name=name, page=page)
    if cc in knob_map:
        return KnobValue(index=knob_map[cc], value=value, page=page)
    if cc in fader_map:
        return FaderValue(index=fader_map[cc], value=value, page=page)
    if cc == encoder_turn_cc:
        delta = encoder_turn_delta(value)
        if delta is None:
            return None
        return EncoderDelta(delta=delta, page=page)
    return None


def translate_cc(cc: int, value: int):
    event = _translate_page(
        cc,
        value,
        PAGE_BASIC,
        PAD_CC_TO_INDEX,
        BUTTON_CC_TO_NAME,
        KNOB_CC_TO_INDEX,
        FADER_CC_TO_INDEX,
        ENCODER_TURN_CC,
    )
    if event is not None:
        return event
    return _translate_page(
        cc,
        value,
        PAGE_SHIFT,
        SHIFT_PAD_CC_TO_INDEX,
        SHIFT_BUTTON_CC_TO_NAME,
        SHIFT_KNOB_CC_TO_INDEX,
        SHIFT_FADER_CC_TO_INDEX,
        SHIFT_ENCODER_TURN_CC,
    )
