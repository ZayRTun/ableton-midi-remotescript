"""F1 Controller Editor Page 1 control map (Sequencer page).

All controls arrive on MIDI channel 13 in the Controller Editor template, which
is zero-based channel 12. Every input control must be registered on that
channel so Live forwards its MIDI messages to the script.

Encoder push CC 41, encoder turn CC 42 and display CC 43 are the Page 1
assignments documented in docs/setup.md.
"""

MIDI_CHANNEL = 12  # zero-based; channel 13 one-based
MIDI_CC_STATUS = 0xB0

# Pad CCs in Select-mode order: physical bottom row left-to-right (CC 20-23),
# then upward row by row (24-27, 28-31, top row 32-35). Select mode reads this
# order directly (bottom-left = pad 1). Steps mode reads top-left to
# bottom-right, so rows are flipped for step indices (see flip_pad_rows).
PAD_CCS = tuple(range(20, 36))
PAD_COUNT = len(PAD_CCS)


def flip_pad_rows(pad_index: int) -> int:
    """Flip pad rows between bottom-up (Select) and top-down (Steps) order.

    The mapping swaps row 0 <-> 3 and row 1 <-> 2 while keeping columns; it
    is its own inverse.
    """
    row, column = divmod(pad_index, 4)
    return (3 - row) * 4 + column

KNOB_CCS = (2, 3, 4, 5)
FADER_CCS = (6, 7, 8, 9)

SYNC_CC = 12
QUANT_CC = 13
CAPTURE_CC = 14
REVERSE_CC = 15
TYPE_CC = 16
SIZE_CC = 17
BROWSE_CC = 18

S1_CC = 37
S2_CC = 38
S3_CC = 39
S4_CC = 40
ENCODER_PUSH_CC = 41

# Encoder turn is relative (see midi_translation.encoder_turn_delta); display
# CC is output-only from the script to the F1 7-segment display.
ENCODER_TURN_CC = 42
DISPLAY_CC = 43

BUTTON_CCS = {
    "SYNC": SYNC_CC,
    "QUANT": QUANT_CC,
    "CAPTURE": CAPTURE_CC,
    "REVERSE": REVERSE_CC,
    "TYPE": TYPE_CC,
    "SIZE": SIZE_CC,
    "BROWSE": BROWSE_CC,
    "S1": S1_CC,
    "S2": S2_CC,
    "S3": S3_CC,
    "S4": S4_CC,
    "ENCODER_PUSH": ENCODER_PUSH_CC,
}
BUTTON_NAMES = tuple(BUTTON_CCS)

PAD_CC_TO_INDEX = {cc: index for index, cc in enumerate(PAD_CCS)}
KNOB_CC_TO_INDEX = {cc: index for index, cc in enumerate(KNOB_CCS)}
FADER_CC_TO_INDEX = {cc: index for index, cc in enumerate(FADER_CCS)}
BUTTON_CC_TO_NAME = {cc: name for name, cc in BUTTON_CCS.items()}

# Every CC the script registers with Live. The display CC is output-only but is
# included so the whole control map is registered on the template channel.
REGISTERED_CCS = (
    PAD_CCS
    + KNOB_CCS
    + FADER_CCS
    + tuple(BUTTON_CCS.values())
    + (ENCODER_TURN_CC, DISPLAY_CC)
)


# ---------------------------------------------------------------------------
# Controller Editor Shift page
# ---------------------------------------------------------------------------
# The Shift page uses a fully isolated CC range so no Shift control can be
# confused with a Basic page control or feedback message. All CCs remain on
# zero-based channel 12 (one-based MIDI channel 13).

PAGE_BASIC = "basic"
PAGE_SHIFT = "shift"

SHIFT_KNOB_CCS = (44, 45, 46, 47)
SHIFT_FADER_CCS = (48, 49, 50, 51)
# Physical rows top -> bottom, left -> right.
SHIFT_PAD_CCS = tuple(range(52, 68))
SHIFT_PAD_COUNT = len(SHIFT_PAD_CCS)

SHIFT_SYNC_CC = 68
SHIFT_QUANT_CC = 69
SHIFT_CAPTURE_CC = 70
SHIFT_REVERSE_CC = 71
SHIFT_TYPE_CC = 72
SHIFT_SIZE_CC = 73
SHIFT_BROWSE_CC = 74
SHIFT_S1_CC = 75
SHIFT_S2_CC = 76
SHIFT_S3_CC = 77
SHIFT_S4_CC = 78
SHIFT_ENCODER_TURN_CC = 79
SHIFT_ENCODER_PUSH_CC = 80
SHIFT_DISPLAY_CC = 81

SHIFT_BUTTON_CCS = {
    "SYNC": SHIFT_SYNC_CC,
    "QUANT": SHIFT_QUANT_CC,
    "CAPTURE": SHIFT_CAPTURE_CC,
    "REVERSE": SHIFT_REVERSE_CC,
    "TYPE": SHIFT_TYPE_CC,
    "SIZE": SHIFT_SIZE_CC,
    "BROWSE": SHIFT_BROWSE_CC,
    "S1": SHIFT_S1_CC,
    "S2": SHIFT_S2_CC,
    "S3": SHIFT_S3_CC,
    "S4": SHIFT_S4_CC,
    "ENCODER_PUSH": SHIFT_ENCODER_PUSH_CC,
}
SHIFT_BUTTON_CC_TO_NAME = {
    cc: name for name, cc in SHIFT_BUTTON_CCS.items()
}

SHIFT_PAD_CC_TO_INDEX = {
    cc: index for index, cc in enumerate(SHIFT_PAD_CCS)
}
SHIFT_KNOB_CC_TO_INDEX = {
    cc: index for index, cc in enumerate(SHIFT_KNOB_CCS)
}
SHIFT_FADER_CC_TO_INDEX = {
    cc: index for index, cc in enumerate(SHIFT_FADER_CCS)
}

BASIC_REGISTERED_CCS = (
    PAD_CCS
    + KNOB_CCS
    + FADER_CCS
    + tuple(BUTTON_CCS.values())
    + (ENCODER_TURN_CC, DISPLAY_CC)
)
SHIFT_REGISTERED_CCS = (
    SHIFT_PAD_CCS
    + SHIFT_KNOB_CCS
    + SHIFT_FADER_CCS
    + tuple(SHIFT_BUTTON_CCS.values())
    + (SHIFT_ENCODER_TURN_CC, SHIFT_DISPLAY_CC)
)
# Every CC both pages need registered with Live, on channel 12 zero-based.
REGISTERED_CCS = BASIC_REGISTERED_CCS + SHIFT_REGISTERED_CCS

PAD_CCS_BY_PAGE = {PAGE_BASIC: PAD_CCS, PAGE_SHIFT: SHIFT_PAD_CCS}
KNOB_CCS_BY_PAGE = {PAGE_BASIC: KNOB_CCS, PAGE_SHIFT: SHIFT_KNOB_CCS}
FADER_CCS_BY_PAGE = {PAGE_BASIC: FADER_CCS, PAGE_SHIFT: SHIFT_FADER_CCS}
BUTTON_CCS_BY_PAGE = {PAGE_BASIC: BUTTON_CCS, PAGE_SHIFT: SHIFT_BUTTON_CCS}
DISPLAY_CC_BY_PAGE = {PAGE_BASIC: DISPLAY_CC, PAGE_SHIFT: SHIFT_DISPLAY_CC}
