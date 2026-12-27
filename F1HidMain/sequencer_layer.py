"""Sequencer layer: SHIFT-menu layer 4 (Keys and Steps).

Keys is the default sub-mode on entering the layer and BROWSE tap toggles
Keys/Steps (display ``KE``/``St``). Keys owns the Melodic and Drum 16-pad
windows, scale catalog/banks/pending inheritance, chord formulas/inversion,
octave jumps, TYPE tap/hold and the Scale/Key overlay, encoder push
audition via F1Bridge, retuned role colours and live context device
controls on K1-K4 / F1-F4. Steps owns the 64-step grid, pages, loop length,
auto-follow, playhead, draft/commit step editing, direct K1-K4 parameters,
encoder Pitch/Drum voice/page, TYPE+S preset arming, S presets, batch
toggle, long notes, dim-pad pick and step pad feedback.

Modifier roles: TYPE (tap Notes/Chords, hold Scale/Key overlay), SIZE
(Steps batch toggle), and S1/S3/S4 (Steps combos and Keys S-button
modifiers); their taps fire on release unless consumed. S2 and BROWSE stay
non-modifiers: S2 selects the Steps page / inverts the Keys chord on press,
and BROWSE toggles Keys/Steps on press.

Controls whose jobs are shared across layers keep their canonical buttons:
SYNC transport, QUANT record quantization, CAPTURE record, REVERSE undo,
SHIFT layer menu. K1-K4/F1-F4 reuse the Device layer action IDs
``device.parameter.1``-``device.parameter.8`` so a parameter always lives on
the same physical control.
"""

from .backend import TrackMode
from .feedback import LedState
from .safety import safe_call
from .layers import (
    ACTION_LAYER_MENU,
    ACTION_RECORD_QUANTIZATION_CYCLE,
    ACTION_RECORD_TOGGLE,
    ACTION_TRANSPORT_TOGGLE,
    ACTION_UNDO,
    LayerDeclaration,
    LayerHandler,
)
from .sequencer_keys import KEYS_DISPLAY, KeysSubMode
from .sequencer_state import NO_TRACK_MODE_MESSAGE, SequencerEngine
from .sequencer_steps import (
    PENDING_COPY_REMINDER_PREFIX,
    STEPS_DISPLAY,
    StepsSubMode,
)

KEYS_MODE = "KEYS"
STEPS_MODE = "STEPS"


def _sequencer_bindings():
    bindings = {}
    for index in range(16):
        bindings["PAD%d" % index] = "sequencer.pad.%d" % index
    bindings["SYNC"] = ACTION_TRANSPORT_TOGGLE
    bindings["QUANT"] = ACTION_RECORD_QUANTIZATION_CYCLE
    bindings["CAPTURE"] = ACTION_RECORD_TOGGLE
    bindings["REVERSE"] = ACTION_UNDO
    bindings["SHIFT"] = ACTION_LAYER_MENU
    bindings["TYPE"] = "sequencer.type"
    bindings["SIZE"] = "sequencer.size"
    bindings["BROWSE"] = "sequencer.browse"
    for button in ("S1", "S2", "S3", "S4"):
        bindings[button] = "sequencer.%s" % button.lower()
    bindings["ENCODER_TURN"] = "sequencer.encoder.turn"
    bindings["ENCODER_PUSH"] = "sequencer.encoder.push"
    # Reuse the Device layer canonical action IDs (K = positions 1-4,
    # F = positions 5-8) so the same-action-same-button rule holds.
    for index in range(4):
        bindings["K%d" % (index + 1)] = "device.parameter.%d" % (index + 1)
    for index in range(4):
        bindings["F%d" % (index + 1)] = (
            "device.parameter.%d" % (index + 5)
        )
    return bindings


DECLARATION = LayerDeclaration(
    name="SEQUENCER",
    bindings=_sequencer_bindings(),
    modifier_buttons=("TYPE", "SIZE", "S1", "S3", "S4"),
)


class SequencerLayerHandler(LayerHandler):
    """Routes Keys/Steps sub-modes and shared Sequencer context."""

    __module__ = __name__

    def __init__(self, context):
        super(SequencerLayerHandler, self).__init__(context)
        self._model = SequencerEngine(context)
        self._keys = KeysSubMode(context, self._model)
        self._steps = StepsSubMode(context, self._model)
        self._mode = KEYS_MODE
        self._announce_activation = False

    @property
    def mode(self):
        return self._mode

    # -- lifecycle ---------------------------------------------------------

    def on_layer_activated(self):
        self._mode = KEYS_MODE
        self._announce_activation = True

    def on_layer_deactivated(self):
        self._keys.on_deactivated()
        self._steps.on_layer_deactivated()

    def release_holds(self):
        self._keys.release_holds()
        self._steps.release_holds()

    def has_held_state(self):
        return bool(
            self._keys.has_held_state() or self._steps.has_held_state()
        )

    def refresh(self):
        if self._mode == KEYS_MODE:
            self._keys.refresh()
            if self._announce_activation:
                self._announce_activation = False
                self._announce_keys()
            return
        self._steps.refresh()

    def tick(self):
        if self._mode == KEYS_MODE:
            self._keys.tick()
        else:
            self._steps.tick()

    def tick_note_activity(self):
        if self._mode == KEYS_MODE:
            return self._keys.tick_note_activity()
        return False

    # -- shared recording seams --------------------------------------------

    def recording_available(self):
        # CAPTURE record is only available outside Steps (V2 Select mode).
        return self._mode == KEYS_MODE

    def pending_record_length(self):
        return self._steps.pending_loop_beats

    def apply_pending_scale_to_selected_clip(self):
        backend_mode = safe_call(
            self._context.backend.selected_track_mode,
            default=TrackMode.NONE,
        )
        if backend_mode is not TrackMode.MELODIC:
            return
        self._model.ensure_working_initialized()
        self._model.apply_working_scale_to_clip()

    # -- sub-mode switching ------------------------------------------------

    def _announce_keys(self):
        self._context.display.show(KEYS_DISPLAY)
        if self._model.scale is not None:
            self._context.show_info(
                "F1: Keys view — %s" % self._model.scale_summary()
            )
        else:
            self._context.show_info("F1: Keys view")
        if self._model.track_mode is TrackMode.NONE:
            self._context.report_error(NO_TRACK_MODE_MESSAGE)

    def _announce_steps(self):
        self._context.display.show(STEPS_DISPLAY)
        self._context.show_info("F1: Steps view")

    def _toggle_mode(self):
        if self._mode == KEYS_MODE:
            self._keys.release_holds()
            self._keys.cancel_type_gesture()
            self._mode = STEPS_MODE
            self._steps.refresh()
            self._announce_steps()
            hint = self._steps.pending_copy_hint()
            if hint is not None:
                self._context.show_info(
                    PENDING_COPY_REMINDER_PREFIX + hint
                )
        else:
            self._steps.release_holds()
            self._mode = KEYS_MODE
            self._keys.refresh()
            self._announce_keys()
        self._context.refresh_feedback()

    # -- input -------------------------------------------------------------

    def handle_pad_press(self, index, modifier):
        if self._mode == KEYS_MODE:
            return self._keys.handle_pad_press(index, modifier)
        return self._steps.handle_pad_press(index, modifier)

    def handle_pad_release(self, index):
        if self._mode == KEYS_MODE:
            self._keys.handle_pad_release(index)
        else:
            self._steps.handle_pad_release(index)

    def handle_button_press(self, name, action, modifier):
        if self._mode == KEYS_MODE:
            return self._keys.handle_button_press(name, action, modifier)
        return self._steps.handle_button_press(name, action, modifier)

    def handle_button_action(self, action, name, modifier):
        if name == "BROWSE":
            if self._mode == KEYS_MODE and self._keys.overlay_active:
                return self._keys.handle_button_action(
                    action, name, modifier
                )
            self._toggle_mode()
            return True
        if self._mode == KEYS_MODE:
            return self._keys.handle_button_action(
                action, name, modifier
            )
        return self._steps.handle_button_action(action, name, modifier)

    def handle_button_release(self, name, action):
        if self._mode == KEYS_MODE:
            self._keys.handle_button_release(name, action)
        else:
            self._steps.handle_button_release(name, action)

    def handle_encoder(self, delta, modifier):
        if self._mode == KEYS_MODE:
            return self._keys.handle_encoder(delta, modifier)
        return self._steps.handle_encoder(delta, modifier)

    def handle_knob(self, index, value, modifier):
        if self._mode == STEPS_MODE:
            return self._steps.handle_knob(index, value, modifier)
        if modifier is not None:
            if modifier == "TYPE":
                self._keys.cancel_type_gesture()
            return False
        self._model.handle_knob(index, value)
        return True

    def handle_fader(self, index, value, modifier):
        if self._mode == STEPS_MODE:
            return self._steps.handle_fader(index, value, modifier)
        if modifier is not None:
            if modifier == "TYPE":
                self._keys.cancel_type_gesture()
            return False
        self._model.handle_fader(index, value)
        return True

    def handle_shared_button_press(self, name):
        if self._mode == STEPS_MODE:
            self._steps.handle_shared_button_press(name)

    def before_undo(self):
        if self._mode == STEPS_MODE:
            return self._steps.before_undo()
        return None

    def after_undo(self, token, succeeded):
        if self._mode == STEPS_MODE:
            self._steps.after_undo(token, succeeded)

    # -- feedback ----------------------------------------------------------

    def render_pads(self, surface):
        if self._mode == KEYS_MODE:
            self._keys.render_pads(surface)
        else:
            self._steps.render_pads(surface)

    def render_bottom_leds(self, surface):
        if self._mode == KEYS_MODE:
            self._keys.render_bottom_leds(surface)
        else:
            self._steps.render_bottom_leds(surface)

    def button_led_state(self, name):
        if self._mode == KEYS_MODE:
            state = self._keys.button_led_state(name)
            if state is not None:
                return state
        else:
            state = self._steps.button_led_state(name)
            if state is not None:
                return state
        if name == "BROWSE":
            return (
                LedState.BRIGHT
                if self._mode == STEPS_MODE
                else LedState.OFF
            )
        if name in ("TYPE", "SIZE"):
            return LedState.OFF
        return None

    def display_hold(self):
        if self._mode == STEPS_MODE:
            return self._steps.display_hold()
        return False

    def display_idle_value(self):
        if self._mode == KEYS_MODE:
            return self._keys.display_idle_value()
        return self._steps.display_idle_value()


HANDLER_CLASS = SequencerLayerHandler
