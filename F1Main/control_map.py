"""F1 Controller Editor Page 1 control map (Sequencer page).

All controls arrive on MIDI channel 13 in the Controller Editor template, which
is zero-based channel 12. Every input control must be registered on that
channel so Live forwards its MIDI messages to the script.

Encoder push CC 41, encoder turn CC 42 and display CC 43 are the Page 1
assignments documented in docs/setup.md.
"""

MIDI_CHANNEL = 12  # zero-based; channel 13 one-based
MIDI_CC_STATUS = 0xB0

# Pads 1-16 in reading order: top row left-to-right, then down row by row.
# In the F1Main_Sequencer Controller Editor template the physical rows carry
# CCs top->bottom: 32-35, 28-31, 24-27, 20-23, hence pad 1 (top-left) = 32
# and pad 16 (bottom-right) = 23.
PAD_CCS = (32, 33, 34, 35, 28, 29, 30, 31, 24, 25, 26, 27, 20, 21, 22, 23)
PAD_COUNT = len(PAD_CCS)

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
