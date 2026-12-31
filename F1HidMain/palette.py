"""RGB colour palette for the F1HidMain pads.

All values are 7-bit per channel (0-127) matching the helper's pad RGB frame
command. Layer colours are the stable identities used by the SHIFT layer
menu: Session green, Mixer/Track blue, Device amber, Sequencer fuchsia.

Clip colours are exact: a usable Live clip colour (explicit RGB or palette
index) maps straight to 7-bit RGB, with the track colour as the next
fallback and dim white as the last resort, so every clip stays visible.
The palette also defines steps, keys, device and mixer colours.
"""

OFF_RGB = (0, 0, 0)
WHITE_RGB = (127, 127, 127)
DIM_WHITE_RGB = (32, 32, 32)
RED_RGB = (127, 0, 0)

SESSION_LAYER_RGB = (0, 127, 0)
MIXER_LAYER_RGB = (0, 0, 127)
DEVICE_LAYER_RGB = (127, 84, 0)
SEQUENCER_LAYER_RGB = (127, 0, 96)

# Device layer pad slots: populated device slots show dim blue, populated
# parameter bank slots dim amber; the selected device/bank pad is bright
# white (WHITE_RGB). Only the dim variants are used by the device grid.
DEVICE_SLOT_RGB = (0, 0, 127)
DEVICE_BANK_RGB = (127, 84, 0)

# Live 12 palette index (0-69) -> RGB, derived from Live's Push 2 colour
# table (same source as F1Main; used when a clip only exposes color_index).
LIVE_COLOR_INDEX_RGB = (
    0xED5938, 0xFF6400, 0x804713, 0xEDDA3C,
    0x94FF18, 0x009D32, 0x00B955, 0x00CC89,
    0x0071A4, 0x4932B3, 0x5260DD, 0xE157E3,
    0xFF1E32, 0xEDDA3C, 0xD1170A, 0xFF3200,
    0x582307, 0xE4C200, 0x00E631, 0x339E13,
    0x00714E, 0x00BBAD, 0x006ACA, 0x005A62,
    0xAB50FF, 0x88425B, 0xFF4A96, 0x804713,
    0xED5938, 0xFF6400, 0x804713, 0xEDDA3C,
    0x94FF18, 0x009D32, 0x00B955, 0x00CC89,
    0x0071A4, 0x4932B3, 0x5260DD, 0xAB50FF,
    0xFF1E32, 0x0071A4, 0xED5938, 0xFF6400,
    0x804713, 0xEDDA3C, 0x94FF18, 0x009D32,
    0x00B955, 0x00CC89, 0x0071A4, 0x4932B3,
    0x5260DD, 0xE157E3, 0xFF1E32, 0x5260DD,
    0xD1170A, 0xFF3200, 0x582307, 0xE4C200,
    0x00E631, 0x339E13, 0x00714E, 0x005A62,
    0x4932B3, 0x006ACA, 0xAB50FF, 0xE157E3,
    0xFF4A96, 0x582307,
)

LAYER_RGB = {
    "SESSION": SESSION_LAYER_RGB,
    "MIXER": MIXER_LAYER_RGB,
    "DEVICE": DEVICE_LAYER_RGB,
    "SEQUENCER": SEQUENCER_LAYER_RGB,
}

LAYER_DIM_FACTOR = 0.25

# Stopped clips show at about a quarter brightness (spec: ~25%).
CLIP_STOPPED_BRIGHTNESS = 0.25

# Mixer/Track track-control pad colours: four lane columns
# with physical rows bottom-to-top Arm (red), Solo (blue),
# Track Activator (amber) and Select Track (white); bright engaged or
# selected, dim otherwise (dim via ``dim_rgb``).
MIXER_ARM_RGB = RED_RGB
MIXER_SOLO_RGB = (0, 0, 127)
MIXER_ACTIVATOR_RGB = (127, 84, 0)
MIXER_SELECT_RGB = WHITE_RGB

# Melodic Keys view (spec story 103): scale roles stay distinct from green
# and white. Tonic chord tones use warm yellow, third red, fourth azure blue,
# fifth fuchsia, sixth orange, seventh violet; brightness encodes clip
# presence (bright = present, dim = absent). Non-role in-scale notes stay dim
# blue. The active selection is bright white (WHITE_RGB), never bright green.
# Cyan and green are not mixed on pads: green is reserved for note feedback
# and matched steps, so the old cyan third role was replaced with red; the
# azure fourth keeps green below blue so it stays distinct from cyan.
KEY_ROOT_RGB = (127, 96, 0)
KEY_ROOT_DIM_RGB = (32, 24, 0)
KEY_THIRD_RGB = (127, 0, 0)
KEY_THIRD_DIM_RGB = (32, 0, 0)
KEY_FOURTH_RGB = (0, 64, 127)
KEY_FOURTH_DIM_RGB = (0, 16, 32)
KEY_FIFTH_RGB = (127, 0, 127)
KEY_FIFTH_DIM_RGB = (32, 0, 32)
KEY_SIXTH_RGB = (127, 64, 0)
KEY_SIXTH_DIM_RGB = (32, 16, 0)
KEY_SEVENTH_RGB = (96, 0, 127)
KEY_SEVENTH_DIM_RGB = (24, 0, 32)
KEY_DIM_BLUE_RGB = (0, 0, 48)
# Keys note-on flash: bright green is reserved for user-triggered note
# feedback (pad holds/auditions) and stays distinct from the white active
# selection and all role colours.
NOTE_FLASH_RGB = (0, 127, 0)
# Clip playback flash: bright pure blue keeps clip onsets visually distinct
# from held/audition green and from every Keys role colour.
CLIP_NOTE_FLASH_RGB = (0, 0, 127)

# Drum Keys view: populated pads that are not in the selected clip
# stay dim blue; populated pads present in the clip show a dim green presence
# hint. Empty pads stay off and the active populated selection is WHITE_RGB.
DRUM_DIM_GREEN_RGB = (0, 48, 0)

# Steps view palette (spec story 101): held steps are bright white
# (WHITE_RGB); occupied steps matching the active selection are bright green;
# occupied steps containing other notes are dim blue; occupied steps outside
# the current loop are very dim grey; the running playhead is bright yellow;
# a recording/queued-to-record selected clip slot shows red.
STEP_MATCHED_RGB = (0, 127, 0)
STEP_OTHER_DIM_BLUE_RGB = (0, 0, 48)
STEP_OUTSIDE_LOOP_RGB = (24, 24, 24)
STEP_PLAYHEAD_RGB = (127, 127, 0)
STEP_RECORD_RGB = (127, 0, 0)

KEY_ROLE_RGB = {
    "root": (KEY_ROOT_DIM_RGB, KEY_ROOT_RGB),
    "third": (KEY_THIRD_DIM_RGB, KEY_THIRD_RGB),
    "fourth": (KEY_FOURTH_DIM_RGB, KEY_FOURTH_RGB),
    "fifth": (KEY_FIFTH_DIM_RGB, KEY_FIFTH_RGB),
    "sixth": (KEY_SIXTH_DIM_RGB, KEY_SIXTH_RGB),
    "seventh": (KEY_SEVENTH_DIM_RGB, KEY_SEVENTH_RGB),
}


def dim_rgb(rgb, factor=LAYER_DIM_FACTOR):
    """Scale every channel of an RGB tuple down by ``factor``."""
    return tuple(
        max(0, min(127, int(round(channel * factor)))) for channel in rgb
    )


# Long-note continuation breathing: low-brightness variants of
# the start event colours at three levels (slow triangular breathing).
STEP_CONT_MATCHED_RGBS = tuple(
    dim_rgb(STEP_MATCHED_RGB, factor) for factor in (0.20, 0.35, 0.50)
)
STEP_CONT_OTHER_RGBS = tuple(
    dim_rgb(STEP_OTHER_DIM_BLUE_RGB, factor)
    for factor in (0.20, 0.35, 0.50)
)


def _channels_8bit(rgb):
    return ((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF)


def _to_7bit(rgb):
    """Convert a 24-bit RGB int to a 7-bit-per-channel tuple."""
    red, green, blue = _channels_8bit(rgb)
    return (red >> 1, green >> 1, blue >> 1)


def _valid_live_rgb(value):
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number != value or not 0 < number <= 0xFFFFFF:
        return None
    return number


def _valid_live_color_index(value):
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number != value or not 0 <= number < len(LIVE_COLOR_INDEX_RGB):
        return None
    return number


def rgb_for_live_color(color_index=None, rgb=None):
    """Resolve a Live colour to a 24-bit RGB int (explicit RGB wins)."""
    parsed = _valid_live_rgb(rgb)
    if parsed is not None:
        return parsed
    index = _valid_live_color_index(color_index)
    if index is not None:
        return LIVE_COLOR_INDEX_RGB[index]
    return None


def clip_pad_rgb(
    clip_color_index=None,
    clip_rgb=None,
    track_color_index=None,
    track_rgb=None,
):
    """Exact 7-bit pad RGB for a clip: clip colour, track colour, dim white."""
    for index, rgb in (
        (clip_color_index, clip_rgb),
        (track_color_index, track_rgb),
    ):
        resolved = rgb_for_live_color(index, rgb)
        if resolved is not None:
            return _to_7bit(resolved)
    return DIM_WHITE_RGB
