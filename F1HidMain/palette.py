"""RGB colour palette for the F1HidMain pads.

All values are 7-bit per channel (0-127) matching the helper's pad RGB frame
command. Layer colours are the stable identities used by the SHIFT layer
menu: Session green, Mixer/Track blue, Device amber, Sequencer fuchsia.
Later tickets extend this module with clip, steps, keys, device and mixer
colours.
"""

OFF_RGB = (0, 0, 0)
WHITE_RGB = (127, 127, 127)
DIM_WHITE_RGB = (32, 32, 32)

SESSION_LAYER_RGB = (0, 127, 0)
MIXER_LAYER_RGB = (0, 0, 127)
DEVICE_LAYER_RGB = (127, 84, 0)
SEQUENCER_LAYER_RGB = (127, 0, 96)

LAYER_RGB = {
    "SESSION": SESSION_LAYER_RGB,
    "MIXER": MIXER_LAYER_RGB,
    "DEVICE": DEVICE_LAYER_RGB,
    "SEQUENCER": SEQUENCER_LAYER_RGB,
}

LAYER_DIM_FACTOR = 0.25


def dim_rgb(rgb, factor=LAYER_DIM_FACTOR):
    """Scale every channel of an RGB tuple down by ``factor``."""
    return tuple(
        max(0, min(127, int(round(channel * factor)))) for channel in rgb
    )
