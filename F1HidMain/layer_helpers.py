"""Shared pure helpers for F1HidMain layers and backends.

Value-scaling takeover math, the V2 track-volume ceiling, the 4x4
Session/Track window constants and status message, and Live object identity
helpers used across layers and backend modules. This module must stay
dependency-free (no Live APIs, controller or layer imports) so both
``backend`` and layer handlers can import it.
"""

MIDI_CC_MAX = 127
VALUE_SCALING_LATCH_TOLERANCE_CC = 1.5
VALUE_SCALING_LATCH_TOLERANCE = (
    VALUE_SCALING_LATCH_TOLERANCE_CC / float(MIDI_CC_MAX)
)
# V2 track-volume fader ceiling: physical CC values above 108 clamp the
# written normalized volume (and the displayed code) to 108/127. Only
# track volumes are capped; sends, pans and device parameters are not.
TRACK_VOLUME_FADER_MAX_CC = 108
TRACK_VOLUME_FADER_MAX_NORM = (
    TRACK_VOLUME_FADER_MAX_CC / float(MIDI_CC_MAX)
)

# The Session Window is the same 4x4 viewport of regular tracks and scenes
# in the Session and Mixer/Track layers.
WINDOW_WIDTH = 4
WINDOW_HEIGHT = 4
SESSION_WINDOW_EMPTY_MESSAGE = "F1: Session window — no tracks or scenes"
MODIFIER_NOOP_MESSAGE_TEMPLATE = "F1: %s + %s has no action"


def value_scaling_norm(parameter_norm, previous_norm, delta):
    """Scale a parameter value by a control delta (V2 takeover math)."""
    if delta > 0:
        remaining = max(1.0 - previous_norm, 1.0 / MIDI_CC_MAX)
        target_norm = parameter_norm + (
            delta * (1.0 - parameter_norm) / remaining
        )
    else:
        remaining = max(previous_norm, 1.0 / MIDI_CC_MAX)
        target_norm = parameter_norm + (
            delta * parameter_norm / remaining
        )
    return max(0.0, min(1.0, target_norm))


def scaled_absolute_target(
    parameter_norm, previous_cc, cc, engaged, max_norm=1.0
):
    """Absolute-CC takeover target (V2 ShiftPage mixer math).

    Returns ``(target_norm, engaged_now)``; ``target_norm`` is ``None``
    when the movement must not write (seeding or scaling toward the
    parameter). ``max_norm`` caps the reachable range (track volumes use
    the 108/127 ceiling; sends are uncapped).
    """
    max_norm = max(0.0, min(1.0, float(max_norm)))
    raw_control_norm = cc / float(MIDI_CC_MAX)
    control_norm = min(raw_control_norm, max_norm)
    if engaged:
        return control_norm, True
    if previous_cc is None:
        if abs(control_norm - parameter_norm) <= VALUE_SCALING_LATCH_TOLERANCE:
            return None, True
        return None, False
    previous_norm = max(0.0, min(1.0, previous_cc / float(MIDI_CC_MAX)))
    delta = raw_control_norm - previous_norm
    if delta == 0:
        return None, False
    target_norm = min(
        max_norm,
        value_scaling_norm(parameter_norm, previous_norm, delta),
    )
    engaged_now = (
        abs(target_norm - control_norm) <= VALUE_SCALING_LATCH_TOLERANCE
    )
    return target_norm, engaged_now


def track_volume_display_code(norm):
    """Displayed CC code for a track volume (capped at 108/127)."""
    return min(
        TRACK_VOLUME_FADER_MAX_CC,
        int(round(norm * MIDI_CC_MAX)),
    )


def read_session_window_state(backend, track_offset, scene_offset):
    """Read the 4x4 Session Window snapshot from the backend safely."""
    if not callable(getattr(backend, "session_window_state", None)):
        return None
    try:
        return backend.session_window_state(
            track_offset, scene_offset, WINDOW_WIDTH, WINDOW_HEIGHT
        )
    except Exception:
        return None


def lane_track_identities(state):
    """Per-lane track identities for a window snapshot."""
    if state is None:
        return ()
    return tuple(
        getattr(track, "identity", None)
        if track is not None
        else None
        for track in state.tracks
    )


def session_window_message(state):
    """Status line for a 4x4 Session/Track window snapshot."""
    if (
        state is None
        or state.track_count <= 0
        or state.scene_count <= 0
    ):
        return SESSION_WINDOW_EMPTY_MESSAGE
    track_end = min(
        state.track_count, state.track_offset + WINDOW_WIDTH
    )
    scene_end = min(
        state.scene_count, state.scene_offset + WINDOW_HEIGHT
    )
    return (
        "F1: Session window — tracks %d-%d of %d, scenes %d-%d of %d"
        % (
            state.track_offset + 1,
            track_end,
            state.track_count,
            state.scene_offset + 1,
            scene_end,
            state.scene_count,
        )
    )


def effective_held_modifier(held_buttons, modifier, modifier_buttons):
    """Resolve a consumed modifier across a physically held press.

    A consumed modifier stays functional while physically held (V2
    pressed-button semantics); consumption only suppresses its release
    tap. ``modifier`` takes precedence when supplied by the controller.
    """
    held = []
    if held_buttons:
        held = [
            name for name in modifier_buttons if name in held_buttons
        ]
    if modifier is not None and modifier not in held:
        held = held + [modifier]
    if modifier is not None:
        return modifier
    return held[0] if held else None


def show_modifier_noop(context, modifier, control_label):
    """Report an undefined modifier combo on the throttled status path."""
    context.show_control_info(
        MODIFIER_NOOP_MESSAGE_TEMPLATE % (modifier, control_label)
    )


def live_object_identity(obj):
    """Stable identity for a Live object (``_live_ptr`` else ``id``)."""
    if obj is None:
        return None
    try:
        ptr = getattr(obj, "_live_ptr", None)
    except Exception:
        ptr = None
    if ptr is not None:
        try:
            return ("ptr", int(ptr))
        except (TypeError, ValueError):
            pass
    return ("obj", id(obj))


def live_pointer_or_id(obj):
    """Raw ``_live_ptr`` value when present, else the object id."""
    if obj is None:
        return None
    try:
        ptr = getattr(obj, "_live_ptr", None)
    except Exception:
        ptr = None
    if ptr is None:
        return id(obj)
    return ptr


def same_live_object(first, second):
    """True when two Live wrappers refer to the same underlying object."""
    if first is None or second is None:
        return False
    if first is second:
        return True
    first_id = live_object_identity(first)
    second_id = live_object_identity(second)
    return first_id is not None and first_id == second_id
