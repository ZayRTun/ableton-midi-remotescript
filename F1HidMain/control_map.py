"""Fixed helper input MIDI encoding for F1HidMain.

The dumb HID helper sends every physical control on MIDI channel 12
(zero-based, status ``0xBC``) using the single native input map below.
There are no Controller Editor pages: pads, buttons (including SHIFT), the
encoder and the knobs/faders all use one fixed CC layout.

Knobs and faders arrive as 14-bit CC pairs (MSB + LSB); the helper scales
the 12-bit HID value to 14 bits (``raw12 << 2``). The script keeps the
latest 14-bit value per control and emits an event only when the combined
value changes.
"""

from .events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
)

MIDI_CHANNEL = 12  # zero-based; channel 13 one-based
MIDI_CC_STATUS = 0xB0 | MIDI_CHANNEL

# Pads 0-15, top-left row-major (pad 0 = top-left).
PAD_CCS = tuple(range(20, 36))
PAD_COUNT = len(PAD_CCS)

# Top buttons left-to-right, then the four bottom S buttons, then the
# encoder push. SHIFT is a normal button event, not a page switch.
SYNC_CC = 40
QUANT_CC = 41
CAPTURE_CC = 42
REVERSE_CC = 43
TYPE_CC = 44
SIZE_CC = 45
BROWSE_CC = 46
SHIFT_CC = 47
S1_CC = 48
S2_CC = 49
S3_CC = 50
S4_CC = 51
ENCODER_PUSH_CC = 52

BUTTON_CCS = {
    "SYNC": SYNC_CC,
    "QUANT": QUANT_CC,
    "CAPTURE": CAPTURE_CC,
    "REVERSE": REVERSE_CC,
    "TYPE": TYPE_CC,
    "SIZE": SIZE_CC,
    "BROWSE": BROWSE_CC,
    "SHIFT": SHIFT_CC,
    "S1": S1_CC,
    "S2": S2_CC,
    "S3": S3_CC,
    "S4": S4_CC,
    "ENCODER_PUSH": ENCODER_PUSH_CC,
}
BUTTON_NAMES = tuple(BUTTON_CCS)

# Encoder turn is relative: 1-63 clockwise, 65-127 counter-clockwise,
# 0/64 none (see encoder_turn_delta).
ENCODER_TURN_CC = 60

# Knobs K1-K4 and faders F1-F4 as 14-bit MSB/LSB CC pairs.
KNOB_MSB_CCS = (70, 71, 72, 73)
KNOB_LSB_CCS = (86, 87, 88, 89)
FADER_MSB_CCS = (74, 75, 76, 77)
FADER_LSB_CCS = (90, 91, 92, 93)

PAD_CC_TO_INDEX = {cc: index for index, cc in enumerate(PAD_CCS)}
BUTTON_CC_TO_NAME = {cc: name for name, cc in BUTTON_CCS.items()}
KNOB_MSB_CC_TO_INDEX = {
    cc: index for index, cc in enumerate(KNOB_MSB_CCS)
}
KNOB_LSB_CC_TO_INDEX = {
    cc: index for index, cc in enumerate(KNOB_LSB_CCS)
}
FADER_MSB_CC_TO_INDEX = {
    cc: index for index, cc in enumerate(FADER_MSB_CCS)
}
FADER_LSB_CC_TO_INDEX = {
    cc: index for index, cc in enumerate(FADER_LSB_CCS)
}

# Every CC the helper can send, registered with Live on channel 12.
REGISTERED_CCS = (
    PAD_CCS
    + tuple(BUTTON_CCS.values())
    + (ENCODER_TURN_CC,)
    + KNOB_MSB_CCS
    + KNOB_LSB_CCS
    + FADER_MSB_CCS
    + FADER_LSB_CCS
)


def encoder_turn_delta(value):
    """Interpret a relative encoder CC value as a signed step delta.

    Two's-complement style: 1-63 are clockwise steps, 65-127 are counter-
    clockwise steps; 0 and 64 are centre/no-move values.
    """
    if value == 0 or value == 64:
        return None
    if value < 64:
        return value
    return value - 128


def translate_cc(cc, value):
    """Translate one 7-bit input CC into a semantic event (or None).

    Only pads, buttons and the encoder turn translate here; knob and fader
    CCs are 14-bit pair halves and are combined by ``ControlTranslator``.
    """
    if cc in PAD_CC_TO_INDEX:
        index = PAD_CC_TO_INDEX[cc]
        if value > 0:
            return PadPress(index=index)
        return PadRelease(index=index)
    if cc in BUTTON_CC_TO_NAME:
        name = BUTTON_CC_TO_NAME[cc]
        if value > 0:
            return ButtonPress(name=name)
        return ButtonRelease(name=name)
    if cc == ENCODER_TURN_CC:
        delta = encoder_turn_delta(value)
        if delta is None:
            return None
        return EncoderDelta(delta=delta)
    return None


class ControlTranslator:
    """Stateful translation of the fixed input map into semantic events.

    Combines 14-bit MSB/LSB CC pairs for knobs and faders. The helper sends
    the MSB first and the LSB second for every value change, so the combined
    event is emitted when the LSB arrives (the pair is then complete) and
    only when the combined 14-bit value changed.
    """

    def __init__(self):
        self._knob_msb = {}
        self._knob_lsb = {}
        self._knob_last = {}
        self._fader_msb = {}
        self._fader_lsb = {}
        self._fader_last = {}

    def translate_cc(self, cc, value):
        """Feed one CC message; return the semantic event or None."""
        value = int(value) & 0x7F
        cc = int(cc)
        if cc in KNOB_MSB_CC_TO_INDEX:
            index = KNOB_MSB_CC_TO_INDEX[cc]
            self._knob_msb[index] = value
            return None
        if cc in KNOB_LSB_CC_TO_INDEX:
            index = KNOB_LSB_CC_TO_INDEX[cc]
            self._knob_lsb[index] = value
            return self._combined(
                self._knob_msb,
                self._knob_lsb,
                self._knob_last,
                index,
                KnobValue,
            )
        if cc in FADER_MSB_CC_TO_INDEX:
            index = FADER_MSB_CC_TO_INDEX[cc]
            self._fader_msb[index] = value
            return None
        if cc in FADER_LSB_CC_TO_INDEX:
            index = FADER_LSB_CC_TO_INDEX[cc]
            self._fader_lsb[index] = value
            return self._combined(
                self._fader_msb,
                self._fader_lsb,
                self._fader_last,
                index,
                FaderValue,
            )
        return translate_cc(cc, value)

    def _combined(self, msb_map, lsb_map, last_map, index, event_class):
        if index not in msb_map or index not in lsb_map:
            return None
        combined = (msb_map[index] << 7) | lsb_map[index]
        if last_map.get(index) == combined:
            return None
        last_map[index] = combined
        return event_class(index=index, value=combined)
