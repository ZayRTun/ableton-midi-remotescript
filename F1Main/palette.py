"""F1 Indexed pad palette and clip-colour approximation.

The Kontrol F1 in Controller Editor Indexed mode provides 18 base colours and
four brightness states per base. Live clips carry an RGB colour and a Live
palette index; Live 12's Push 2 colour table supplies the RGB value for that
index when a clip only exposes ``color_index``.
"""

from dataclasses import dataclass
from enum import IntEnum


class F1BaseColour(IntEnum):
    BLACK = 0
    RED = 4
    ORANGE = 8
    LIGHT_ORANGE = 12
    WARM_YELLOW = 16
    YELLOW = 20
    LIME = 24
    GREEN = 28
    MINT = 32
    CYAN = 36
    TURQUOISE = 40
    BLUE = 44
    PLUM = 48
    VIOLET = 52
    PURPLE = 56
    MAGENTA = 60
    FUCHSIA = 64
    WHITE = 68


class PadFlashState(IntEnum):
    """Low two bits of an F1 Indexed colour value."""

    DIM = 0
    DIM_FLASH = 1
    BRIGHT = 2
    FLASH = 3


@dataclass(frozen=True)
class IndexedPadColour:
    base: F1BaseColour
    state: PadFlashState = PadFlashState.DIM

    def __post_init__(self):
        if not isinstance(self.base, F1BaseColour):
            object.__setattr__(self, "base", F1BaseColour(int(self.base)))
        if not isinstance(self.state, PadFlashState):
            object.__setattr__(self, "state", PadFlashState(int(self.state)))

    @property
    def midi_value(self) -> int:
        return int(self.base) + int(self.state)


# Approximate RGB anchors for the F1 base colours, used only to choose the
# nearest hardware colour for a Live clip colour.
F1_BASE_COLOUR_RGB = {
    F1BaseColour.BLACK: 0x000000,
    F1BaseColour.RED: 0xFF3636,
    F1BaseColour.ORANGE: 0xFF7A00,
    F1BaseColour.LIGHT_ORANGE: 0xFF9E40,
    F1BaseColour.WARM_YELLOW: 0xFFCC66,
    F1BaseColour.YELLOW: 0xFFEB00,
    F1BaseColour.LIME: 0xAAFF3B,
    F1BaseColour.GREEN: 0x00E676,
    F1BaseColour.MINT: 0x57FFB0,
    F1BaseColour.CYAN: 0x00F2FF,
    F1BaseColour.TURQUOISE: 0x00BBAD,
    F1BaseColour.BLUE: 0x3C78FF,
    F1BaseColour.PLUM: 0xA050A0,
    F1BaseColour.VIOLET: 0x8A64FF,
    F1BaseColour.PURPLE: 0xB950FF,
    F1BaseColour.MAGENTA: 0xFF40FF,
    F1BaseColour.FUCHSIA: 0xFF40A0,
    F1BaseColour.WHITE: 0xFFFFFF,
}

# Live 12 palette index (0-69) -> RGB, derived from Live's Push 2 colour table.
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

_DEFAULT_CLIP_BASE = F1BaseColour.BLUE
_CLIP_CANDIDATE_BASES = tuple(
    base for base in F1BaseColour if base is not F1BaseColour.BLACK
)


def _channels(rgb: int):
    return ((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF)


def _valid_rgb(value):
    if isinstance(value, bool):
        return None
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    if not 0 <= value <= 0xFFFFFF:
        return None
    return value


def _valid_color_index(value):
    if isinstance(value, bool):
        return None
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    if not 0 <= value < len(LIVE_COLOR_INDEX_RGB):
        return None
    return value


def rgb_for_live_color(color_index=None, rgb=None):
    """Return an RGB int for a Live colour, preferring the explicit RGB value."""
    parsed_rgb = _valid_rgb(rgb)
    if parsed_rgb is not None and parsed_rgb != 0:
        return parsed_rgb
    index = _valid_color_index(color_index)
    if index is not None:
        return LIVE_COLOR_INDEX_RGB[index]
    return None


def nearest_f1_base(rgb) -> F1BaseColour:
    value = _valid_rgb(rgb)
    if value is None:
        return _DEFAULT_CLIP_BASE
    source_r, source_g, source_b = _channels(value)
    best = _DEFAULT_CLIP_BASE
    best_distance = None
    for base in _CLIP_CANDIDATE_BASES:
        palette_rgb = F1_BASE_COLOUR_RGB[base]
        target_r, target_g, target_b = _channels(palette_rgb)
        distance = (
            (source_r - target_r) ** 2
            + (source_g - target_g) ** 2
            + (source_b - target_b) ** 2
        )
        if best_distance is None or distance < best_distance:
            best = base
            best_distance = distance
    return best


def clip_base_colour(
    clip_color_index=None,
    clip_rgb=None,
    track_color_index=None,
    track_rgb=None,
) -> F1BaseColour:
    """Choose a clip's F1 base colour, falling back to the track colour."""
    for index, rgb in (
        (clip_color_index, clip_rgb),
        (track_color_index, track_rgb),
    ):
        resolved = rgb_for_live_color(index, rgb)
        if resolved is not None:
            return nearest_f1_base(resolved)
    return _DEFAULT_CLIP_BASE


def clip_pad_colour(
    clip_color_index,
    clip_rgb,
    track_color_index,
    track_rgb,
    state: PadFlashState,
) -> IndexedPadColour:
    return IndexedPadColour(
        clip_base_colour(
            clip_color_index, clip_rgb, track_color_index, track_rgb
        ),
        state,
    )


# Semantic Track Controls pad colours.
ARM_ON = IndexedPadColour(F1BaseColour.RED, PadFlashState.BRIGHT)
ARM_OFF = IndexedPadColour(F1BaseColour.RED, PadFlashState.DIM)
SOLO_ON = IndexedPadColour(F1BaseColour.BLUE, PadFlashState.BRIGHT)
SOLO_OFF = IndexedPadColour(F1BaseColour.BLUE, PadFlashState.DIM)
ACTIVATOR_ON = IndexedPadColour(F1BaseColour.YELLOW, PadFlashState.BRIGHT)
ACTIVATOR_OFF = IndexedPadColour(F1BaseColour.YELLOW, PadFlashState.DIM)
SELECT_ON = IndexedPadColour(F1BaseColour.CYAN, PadFlashState.BRIGHT)
SELECT_OFF = IndexedPadColour(F1BaseColour.BLUE, PadFlashState.DIM)
