"""Device layer: SHIFT-menu layer 3 (tickets 25-26 own the content).

Ticket 22 delivers only the declaration: the shared transport/record/
undo/detail-view jobs keep their Session buttons, BROWSE keeps its
modifier role for BROWSE+encoder bank window scrolling, and every
layer-specific control (pads, SIZE, S1-S4, encoder, knobs, faders) is
explicitly RESERVED until tickets 25-26 implement device selection,
parameter banks and the eight bank parameters.
"""

from .layers import (
    ACTION_DETAIL_VIEW_TOGGLE,
    ACTION_LAYER_MENU,
    ACTION_RECORD_QUANTIZATION_CYCLE,
    ACTION_RECORD_TOGGLE,
    ACTION_TRANSPORT_TOGGLE,
    ACTION_UNDO,
    RESERVED,
    LayerDeclaration,
    LayerHandler,
)


def _device_bindings():
    bindings = {}
    for pad in ("PAD%d" % index for index in range(16)):
        bindings[pad] = RESERVED
    bindings["SYNC"] = ACTION_TRANSPORT_TOGGLE
    bindings["QUANT"] = ACTION_RECORD_QUANTIZATION_CYCLE
    bindings["CAPTURE"] = ACTION_RECORD_TOGGLE
    bindings["REVERSE"] = ACTION_UNDO
    bindings["TYPE"] = ACTION_DETAIL_VIEW_TOGGLE
    bindings["SHIFT"] = ACTION_LAYER_MENU
    # Reserved until tickets 25-26 complete the Device layer.
    bindings["SIZE"] = RESERVED
    bindings["BROWSE"] = RESERVED
    for button in ("S1", "S2", "S3", "S4"):
        bindings[button] = RESERVED
    bindings["ENCODER_TURN"] = RESERVED
    bindings["ENCODER_PUSH"] = RESERVED
    for knob in ("K1", "K2", "K3", "K4"):
        bindings[knob] = RESERVED
    for fader in ("F1", "F2", "F3", "F4"):
        bindings[fader] = RESERVED
    return bindings


DECLARATION = LayerDeclaration(
    name="DEVICE",
    bindings=_device_bindings(),
    # BROWSE+encoder scrolls the bank window (ticket 25).
    modifier_buttons=("BROWSE",),
)


class DeviceLayerHandler(LayerHandler):
    """Reserved-default handler; tickets 25-26 replace the body."""


HANDLER_CLASS = DeviceLayerHandler
