"""Mixer/Track layer: SHIFT-menu layer 2 (ticket 24 owns the content).

Ticket 22 delivers only the declaration: the shared transport/record/
undo/detail-view jobs keep their Session buttons, BROWSE keeps its
modifier role for BROWSE+encoder scene navigation, and every
layer-specific control (pads, SIZE, S1-S4, encoder, knobs, faders) is
explicitly RESERVED until ticket 24 implements the lane columns, volumes,
pans, lane clip stops and window navigation.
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


def _mixer_bindings():
    bindings = {}
    for pad in ("PAD%d" % index for index in range(16)):
        bindings[pad] = RESERVED
    bindings["SYNC"] = ACTION_TRANSPORT_TOGGLE
    bindings["QUANT"] = ACTION_RECORD_QUANTIZATION_CYCLE
    bindings["CAPTURE"] = ACTION_RECORD_TOGGLE
    bindings["REVERSE"] = ACTION_UNDO
    bindings["TYPE"] = ACTION_DETAIL_VIEW_TOGGLE
    bindings["SHIFT"] = ACTION_LAYER_MENU
    # Reserved until ticket 24 completes the Mixer/Track layer.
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
    name="MIXER",
    bindings=_mixer_bindings(),
    # BROWSE+encoder scrolls the scene window (ticket 24).
    modifier_buttons=("BROWSE",),
)


class MixerLayerHandler(LayerHandler):
    """Reserved-default handler; ticket 24 replaces the body."""


HANDLER_CLASS = MixerLayerHandler
