"""Session layer: SHIFT-menu layer 1, the 4x4 Session Clip Grid.

Ticket 22 scope: the clip grid window display (exact Live clip colours
with track and dim-white fallbacks), plain pad taps (launch/restart under
Live launch quantization, 1-bar clip creation in empty MIDI slots), clip
state feedback (stopped ~25%, playing full, queued beat pulse, recording
red beat pulse), the shared transport/record/undo/detail-view jobs and
stop-all-clips on the encoder push, plus the native Live session
highlight hook.

Ticket 23 completes the layer: fader volumes, knob sends with SIZE send
slot cycling, S1-S4 lane clip stops with LED feedback, encoder track/
scene window navigation, BROWSE+pad scene launch, CAPTURE+pad duplicate
and REVERSE+pad delete. Those controls are explicitly RESERVED in the
table below until then.
"""

from .feedback import PadColour
from .layers import (
    ACTION_DETAIL_VIEW_TOGGLE,
    ACTION_LAYER_MENU,
    ACTION_RECORD_QUANTIZATION_CYCLE,
    ACTION_RECORD_TOGGLE,
    ACTION_STOP_ALL_CLIPS,
    ACTION_TRANSPORT_TOGGLE,
    ACTION_UNDO,
    RESERVED,
    LayerDeclaration,
    LayerHandler,
    pad_control,
)
from .palette import CLIP_STOPPED_BRIGHTNESS, clip_pad_rgb, dim_rgb

# The Session window is a 4x4 viewport of regular tracks and scenes.
WINDOW_WIDTH = 4
WINDOW_HEIGHT = 4

NO_CLIP_SLOT_MESSAGE = "F1: no clip slot at this position"
CLIP_CREATE_FAILED_MESSAGE = (
    "F1HidMain: failed to create a clip in the selected clip slot"
)
CLIP_LAUNCH_FAILED_MESSAGE = "F1HidMain: failed to launch clip"
STOP_ALL_CLIPS_FAILED_MESSAGE = "F1HidMain: failed to stop all clips"


def _session_bindings():
    bindings = {}
    # Pads are the clip grid (pad 0 top-left = top scene / left lane,
    # row-major); each pad carries its own canonical action ID so the
    # same-action-same-button rule stays checkable.
    for index in range(WINDOW_WIDTH * WINDOW_HEIGHT):
        bindings[pad_control(index)] = "session.clip.tap.%d" % index
    bindings["SYNC"] = ACTION_TRANSPORT_TOGGLE
    bindings["QUANT"] = ACTION_RECORD_QUANTIZATION_CYCLE
    bindings["CAPTURE"] = ACTION_RECORD_TOGGLE
    bindings["REVERSE"] = ACTION_UNDO
    bindings["TYPE"] = ACTION_DETAIL_VIEW_TOGGLE
    bindings["ENCODER_PUSH"] = ACTION_STOP_ALL_CLIPS
    bindings["SHIFT"] = ACTION_LAYER_MENU
    # Reserved until ticket 23 completes the Session layer.
    bindings["SIZE"] = RESERVED
    bindings["BROWSE"] = RESERVED
    for button in ("S1", "S2", "S3", "S4"):
        bindings[button] = RESERVED
    bindings["ENCODER_TURN"] = RESERVED
    for knob in ("K1", "K2", "K3", "K4"):
        bindings[knob] = RESERVED
    for fader in ("F1", "F2", "F3", "F4"):
        bindings[fader] = RESERVED
    return bindings


DECLARATION = LayerDeclaration(
    name="SESSION",
    bindings=_session_bindings(),
    # BROWSE/CAPTURE/REVERSE act as pad modifiers (scene launch,
    # duplicate, delete) from ticket 23 on; their taps fire on release.
    modifier_buttons=("BROWSE", "CAPTURE", "REVERSE"),
)


class SessionLayerHandler(LayerHandler):
    """Renders and drives the 4x4 Session Clip Grid window."""

    __module__ = __name__

    def __init__(self, context):
        super(SessionLayerHandler, self).__init__(context)
        self._track_offset = 0
        self._scene_offset = 0
        self._window_state = None
        self._session_highlight_visible = False
        self._session_highlight_key = None

    # -- window offsets (ticket 23 wires the encoder navigation) --------

    @property
    def track_offset(self):
        return self._track_offset

    @property
    def scene_offset(self):
        return self._scene_offset

    # -- lifecycle ---------------------------------------------------------

    def on_layer_activated(self):
        self.refresh()

    def on_layer_deactivated(self):
        self._hide_session_highlight()

    def refresh(self):
        """Reload the window snapshot and sync the session highlight."""
        self._refresh_window()
        self._update_session_highlight()

    def tick(self):
        # Clip-state pulses animate with the beat, so the grid re-renders
        # from a fresh snapshot on every poll tick.
        self._refresh_window()
        self.render_pads(self._context.surface)

    def release_holds(self):
        # Ticket-22 Session holds no drafts or audition notes; the
        # controller drops held buttons/pads itself.
        pass

    # -- input -------------------------------------------------------------

    def handle_pad_press(self, index, modifier):
        if modifier is not None:
            # Modifier + pad gestures (BROWSE scene launch, CAPTURE
            # duplicate, REVERSE delete) are ticket 23; the combination is
            # reserved until then and consumes the modifier silently.
            return False
        self._press_clip_pad(index)
        return True

    def handle_button_action(self, action, name, modifier):
        if action != ACTION_STOP_ALL_CLIPS:
            return False
        backend = self._context.backend
        stopped = self._safe_bool(backend.stop_all_clips)
        if not stopped:
            self._context.report_error(STOP_ALL_CLIPS_FAILED_MESSAGE)
            return True
        self.refresh()
        self._context.refresh_feedback()
        self._context.show_info("F1: Stopped all clips")
        return True

    # -- clip grid ---------------------------------------------------------

    def _press_clip_pad(self, index):
        self._refresh_window()
        row, column = divmod(index, WINDOW_WIDTH)
        state = self._window_state
        slot = self._slot_at(state, row, column)
        track_state = self._track_at(state, column)
        if slot is None or track_state is None:
            self._context.show_info(NO_CLIP_SLOT_MESSAGE)
            return
        track_name = track_state.name or "Track %d" % (
            slot.track_index + 1
        )
        if not slot.has_clip:
            self._create_clip_at(slot, track_name)
            return
        self._launch_clip_at(slot, track_name)

    def _create_clip_at(self, slot, track_name):
        backend = self._context.backend
        created = self._safe_bool(
            backend.create_session_clip, slot.track_index, slot.scene_index
        )
        if not created:
            self._context.report_error(CLIP_CREATE_FAILED_MESSAGE)
            return
        self._focus_target(slot.track_index, slot.scene_index)
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(slot.track_index + 1)
        self._context.show_info(
            "F1: Created 1-bar clip — %s / Scene %d"
            % (track_name, slot.scene_index + 1)
        )

    def _launch_clip_at(self, slot, track_name):
        backend = self._context.backend
        was_active = bool(
            slot.is_playing or slot.is_triggered or slot.is_recording
        )
        launched = self._safe_bool(
            backend.launch_session_clip, slot.track_index, slot.scene_index
        )
        if not launched:
            self._context.report_error(CLIP_LAUNCH_FAILED_MESSAGE)
            return
        self._focus_target(slot.track_index, slot.scene_index)
        self.refresh()
        self._context.refresh_feedback()
        self._context.display.show(slot.track_index + 1)
        clip_label = slot.clip_name or "Clip"
        verb = "Relaunched" if was_active else "Launched"
        self._context.show_info(
            "F1: %s %s / Scene %d — %s"
            % (verb, track_name, slot.scene_index + 1, clip_label)
        )

    def _focus_target(self, track_index, scene_index):
        backend = self._context.backend
        self._safe_bool(
            backend.focus_session_clip, track_index, scene_index
        )

    # -- feedback ----------------------------------------------------------

    def render_pads(self, surface):
        state = self._window_state
        for index in range(WINDOW_WIDTH * WINDOW_HEIGHT):
            surface.set_pad_colour(
                index, self._clip_pad_colour(index, state)
            )

    def _clip_pad_colour(self, index, state):
        row, column = divmod(index, WINDOW_WIDTH)
        if state is None:
            return PadColour.OFF
        slot = self._slot_at(state, row, column)
        if slot is None or not slot.has_slot or not slot.has_clip:
            return PadColour.OFF
        blink_on = self._context.blink_on()
        if slot.is_recording or (
            slot.is_triggered and slot.will_record_on_start
        ):
            return PadColour.RED if blink_on else PadColour.OFF
        track_state = self._track_at(state, column)
        base = clip_pad_rgb(
            slot.color_index,
            slot.color_rgb,
            track_state.color_index if track_state is not None else None,
            track_state.color_rgb if track_state is not None else None,
        )
        if slot.is_triggered:
            # Queued clip: beat-synced brightness pulse in its colour.
            return tuple(base) if blink_on else PadColour.OFF
        if slot.is_playing:
            return tuple(base)
        return dim_rgb(base, CLIP_STOPPED_BRIGHTNESS)

    def display_idle_value(self):
        # The Session idle value (active send slot) lands with ticket 23.
        return None

    # -- session highlight ---------------------------------------------------

    def _update_session_highlight(self, force=False):
        state = self._window_state
        if (
            state is None
            or state.track_count <= 0
            or state.scene_count <= 0
        ):
            self._hide_session_highlight()
            return
        key = (
            state.track_offset,
            state.scene_offset,
            WINDOW_WIDTH,
            WINDOW_HEIGHT,
            False,
        )
        if (
            not force
            and self._session_highlight_visible
            and key == self._session_highlight_key
        ):
            return
        callback = self._context.session_highlight
        if not callable(callback):
            return
        self._session_highlight_key = key
        self._session_highlight_visible = True
        callback(
            state.track_offset,
            state.scene_offset,
            WINDOW_WIDTH,
            WINDOW_HEIGHT,
            False,
        )

    def _hide_session_highlight(self):
        if not self._session_highlight_visible:
            return
        self._session_highlight_visible = False
        self._session_highlight_key = None
        callback = self._context.session_highlight
        if callable(callback):
            callback(-1, -1, -1, -1, False)

    # -- helpers -------------------------------------------------------------

    def _refresh_window(self):
        backend = self._context.backend
        state = None
        if callable(getattr(backend, "session_window_state", None)):
            try:
                state = backend.session_window_state(
                    self._track_offset,
                    self._scene_offset,
                    WINDOW_WIDTH,
                    WINDOW_HEIGHT,
                )
            except Exception:
                state = None
        self._window_state = state
        if state is not None:
            # Offsets clamp when tracks/scenes shrink.
            self._track_offset = state.track_offset
            self._scene_offset = state.scene_offset

    @staticmethod
    def _slot_at(state, row, column):
        if state is None or row >= len(state.rows):
            return None
        slots = state.rows[row]
        if column >= len(slots):
            return None
        return slots[column]

    @staticmethod
    def _track_at(state, column):
        if state is None or column >= len(state.tracks):
            return None
        return state.tracks[column]

    @staticmethod
    def _safe_bool(callable_, *args):
        try:
            result = callable_(*args)
        except Exception:
            return False
        return bool(result)


HANDLER_CLASS = SessionLayerHandler
