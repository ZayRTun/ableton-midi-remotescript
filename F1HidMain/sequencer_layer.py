"""Sequencer layer: SHIFT-menu layer 4 (tickets 27-32 own the content).

Ticket 22 delivers only the declaration: the shared transport/record/
undo jobs keep their Session buttons and every layer-specific control
(pads, TYPE, SIZE, BROWSE, S1-S4, encoder, knobs, faders) is explicitly
RESERVED until tickets 27-32 implement the Keys and Steps sub-modes.
TYPE stays reserved here (it toggles Notes/Chords in Keys and arms the
preset parameter in Steps) instead of toggling the detail view, and the
modifier roles (TYPE, SIZE, S1, S3, S4) are declared by those tickets
together with their actions.
"""

from .layers import (
    ACTION_LAYER_MENU,
    ACTION_RECORD_QUANTIZATION_CYCLE,
    ACTION_RECORD_TOGGLE,
    ACTION_TRANSPORT_TOGGLE,
    ACTION_UNDO,
    RESERVED,
    LayerDeclaration,
    LayerHandler,
)


def _sequencer_bindings():
    bindings = {}
    for pad in ("PAD%d" % index for index in range(16)):
        bindings[pad] = RESERVED
    bindings["SYNC"] = ACTION_TRANSPORT_TOGGLE
    bindings["QUANT"] = ACTION_RECORD_QUANTIZATION_CYCLE
    bindings["CAPTURE"] = ACTION_RECORD_TOGGLE
    bindings["REVERSE"] = ACTION_UNDO
    bindings["SHIFT"] = ACTION_LAYER_MENU
    # Reserved until tickets 27-32 complete the Sequencer layer.
    bindings["TYPE"] = RESERVED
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
    name="SEQUENCER",
    bindings=_sequencer_bindings(),
)


class SequencerLayerHandler(LayerHandler):
    """Reserved-default handler; tickets 27-32 replace the body."""


HANDLER_CLASS = SequencerLayerHandler
