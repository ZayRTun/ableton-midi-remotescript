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
modifiers); their taps fire on release unless consumed. S2 stays a
non-modifier (selects the Steps page / inverts the Keys chord on press).
BROWSE is a non-modifier whose tap fires on release: a quick tap toggles
Keys/Steps as before, holding it for 0.5 s opens the Settings Menu, and a
tap exits the menu from any state (including edit).

Controls whose jobs are shared across layers keep their canonical buttons:
SYNC transport, QUANT record quantization, CAPTURE record, REVERSE undo,
SHIFT layer menu. K1-K4/F1-F4 reuse the Device layer action IDs
``device.parameter.1``-``device.parameter.8`` so a parameter always lives on
the same physical control.
"""

from .backend import TrackMode
from .feedback import LedState, PadColour
from .safety import finite_float, safe_call
from .settings import SettingsStore
from .settings_menu import SETTINGS_HOLD_SECONDS, SettingsMenu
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


class _SettingsMenuView:
    """Input/feedback view that owns the surface while Settings Menu is open.

    All Sequencer public input and feedback methods dispatch through
    :meth:`SequencerLayerHandler._active_view`, so this view is the single
    place that defines how the open menu absorbs events and renders.
    """

    __module__ = __name__

    def __init__(self, menu):
        self._menu = menu

    def refresh(self):
        return None

    def tick(self):
        return None

    def tick_note_activity(self):
        return False

    def handle_pad_press(self, index, modifier):
        return True

    def handle_pad_release(self, index):
        return None

    def handle_button_press(self, name, action, modifier):
        return True

    def handle_button_action(self, action, name, modifier):
        if name == "ENCODER_PUSH":
            return self._menu.handle_push()
        return True

    def handle_button_release(self, name, action):
        return None

    def handle_encoder(self, delta, modifier):
        return self._menu.handle_turn(delta)

    def handle_knob(self, index, value, modifier):
        return True

    def handle_fader(self, index, value, modifier):
        return True

    def handle_shared_button_press(self, name):
        return None

    def render_pads(self, surface):
        for index in range(16):
            surface.set_pad_colour(index, PadColour.OFF)

    def render_bottom_leds(self, surface):
        for index in range(1, 5):
            surface.set_bottom_leds(index, LedState.OFF, LedState.OFF)

    def button_led_state(self, name):
        if name == "BROWSE":
            return LedState.BRIGHT
        if name in ("TYPE", "SIZE"):
            return LedState.OFF
        return None

    def display_hold(self):
        return False

    def display_idle_value(self):
        return self._menu.display_idle_value()


class SequencerLayerHandler(LayerHandler):
    """Routes Keys/Steps sub-modes and shared Sequencer context."""

    __module__ = __name__

    def __init__(self, context):
        super(SequencerLayerHandler, self).__init__(context)
        settings = getattr(context, "settings", None)
        if settings is None:
            settings = SettingsStore(path=None)
            context.settings = settings
        self._settings_menu = SettingsMenu(context, settings)
        self._menu_view = _SettingsMenuView(self._settings_menu)
        self._browse_pressed_at = None
        self._browse_hold_triggered = False
        self._browse_started_in_menu = False
        self._model = SequencerEngine(context)
        self._keys = KeysSubMode(context, self._model)
        self._steps = StepsSubMode(context, self._model)
        self._mode = KEYS_MODE
        self._rendered_steps_view = False
        self._announce_activation = False

    @property
    def mode(self):
        return self._mode

    def _active_view(self):
        """Return the single input/feedback target for the current state."""
        if self._settings_menu.active:
            return self._menu_view
        if self._mode == KEYS_MODE:
            return self._keys
        return self._steps

    # -- lifecycle ---------------------------------------------------------

    def on_layer_activated(self):
        self._reset_browse_gesture()
        self._settings_menu.close()
        self._mode = KEYS_MODE
        self._announce_activation = True

    def on_layer_deactivated(self):
        self._reset_browse_gesture()
        self._settings_menu.close()
        self._keys.on_deactivated()
        self._steps.on_layer_deactivated()
        self._model.flush_pending_state()

    def release_holds(self):
        self._reset_browse_gesture()
        self._settings_menu.close()
        self._keys.release_holds()
        self._steps.release_holds()

    def has_held_state(self):
        # The open Settings Menu is not stale held input: a BROWSE tap exits
        # it, and SHIFT/layer/panic close it through release_holds.
        return bool(
            self._browse_pressed_at is not None
            or self._keys.has_held_state()
            or self._steps.has_held_state()
        )

    def has_overlay_state(self):
        return self._settings_menu.active

    def refresh(self):
        view = self._active_view()
        view.refresh()
        if view is self._keys and self._announce_activation:
            self._announce_activation = False
            self._announce_keys()

    def tick(self):
        self._model.tick()
        if self._update_browse_hold():
            return
        self._active_view().tick()

    def tick_note_activity(self):
        if self._mode == KEYS_MODE:
            return self._active_view().tick_note_activity()
        return False

    # -- shared recording seams --------------------------------------------

    def recording_available(self):
        # CAPTURE record is only available outside Steps (V2 Keys mode).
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
            if not self._model.dub_auto_disabled_in_refresh:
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
            invalidate = getattr(
                self._steps, "invalidate_feedback_cache", None
            )
            if callable(invalidate):
                invalidate()
            invalidate = getattr(
                self._steps, "invalidate_feedback_cache", None
            )
            if callable(invalidate):
                invalidate()
            self._steps.refresh()
            self._announce_steps()
            hint = self._steps.pending_copy_hint()
            if hint is not None:
                self._context.show_info(
                    PENDING_COPY_REMINDER_PREFIX + hint
                )
        else:
            # Leaving Steps must drop helper playhead pulses so they cannot
            # fire over the Keys pad layout; the controller-level clear also
            # resets the Steps render cache.
            clear_pulses = getattr(
                self._steps, "clear_playhead_pulses", None
            )
            if callable(clear_pulses):
                clear_pulses()
            self._steps.release_holds()
            self._mode = KEYS_MODE
            self._keys.refresh()
            self._announce_keys()
        self._context.refresh_feedback()

    # -- Settings Menu / BROWSE gesture -----------------------------------

    def defers_tap_to_release(self, name):
        return name == "BROWSE"

    def _now(self):
        return finite_float(safe_call(self._context.clock, default=0.0), 0.0)

    def _reset_browse_gesture(self):
        self._browse_pressed_at = None
        self._browse_hold_triggered = False
        self._browse_started_in_menu = False

    def _start_browse_gesture(self):
        if self._settings_menu.active:
            self._browse_started_in_menu = True
            self._browse_pressed_at = None
            self._browse_hold_triggered = False
            return
        self._browse_started_in_menu = False
        self._browse_pressed_at = self._now()
        self._browse_hold_triggered = False

    def _update_browse_hold(self):
        if self._settings_menu.active:
            return False
        if self._browse_pressed_at is None:
            return False
        if self._browse_hold_triggered:
            return False
        if (
            self._now()
            < self._browse_pressed_at + SETTINGS_HOLD_SECONDS
        ):
            return False
        self._browse_hold_triggered = True
        self._open_settings_menu()
        return True

    def _open_settings_menu(self):
        self._keys.release_holds()
        clear_pulses = getattr(
            self._steps, "clear_playhead_pulses", None
        )
        if callable(clear_pulses):
            clear_pulses()
        self._steps.release_holds()
        self._settings_menu.open()

    def _close_settings_menu(self):
        if not self._settings_menu.close():
            return
        if self._mode == KEYS_MODE:
            self._context.display.show(KEYS_DISPLAY)
            self._context.show_info("F1: Keys view")
        else:
            self._context.display.show(STEPS_DISPLAY)
            self._context.show_info("F1: Steps view")
        self._context.refresh_feedback()

    def _resolve_browse_tap(self, action, modifier):
        pressed_at = self._browse_pressed_at
        hold_triggered = self._browse_hold_triggered
        started_in_menu = self._browse_started_in_menu
        self._reset_browse_gesture()
        if self._settings_menu.active:
            if hold_triggered:
                # Release of the hold that opened the menu keeps it open.
                return True
            self._close_settings_menu()
            return True
        if started_in_menu:
            return True
        if pressed_at is None:
            # A release whose press was never routed to this layer (for
            # example BROWSE pressed during the SHIFT overlay) is inert.
            return True
        if self._now() >= pressed_at + SETTINGS_HOLD_SECONDS:
            self._open_settings_menu()
            return True
        if self._mode == KEYS_MODE and self._keys.overlay_active:
            return self._keys.handle_button_action(
                action, "BROWSE", modifier
            )
        self._toggle_mode()
        return True

    # -- input -------------------------------------------------------------

    def handle_pad_press(self, index, modifier):
        return self._active_view().handle_pad_press(index, modifier)

    def handle_pad_release(self, index):
        self._active_view().handle_pad_release(index)

    def handle_button_press(self, name, action, modifier):
        if name == "BROWSE":
            self._start_browse_gesture()
        return self._active_view().handle_button_press(
            name, action, modifier
        )

    def handle_button_action(self, action, name, modifier):
        if name == "BROWSE":
            return self._resolve_browse_tap(action, modifier)
        return self._active_view().handle_button_action(
            action, name, modifier
        )

    def handle_button_release(self, name, action):
        self._active_view().handle_button_release(name, action)

    def handle_encoder(self, delta, modifier):
        return self._active_view().handle_encoder(delta, modifier)

    def handle_knob(self, index, value, modifier):
        return self._active_view().handle_knob(index, value, modifier)

    def handle_fader(self, index, value, modifier):
        return self._active_view().handle_fader(index, value, modifier)

    def handle_shared_button_press(self, name):
        if self._mode == STEPS_MODE:
            self._active_view().handle_shared_button_press(name)

    def before_undo(self):
        if self._mode == STEPS_MODE:
            return self._steps.before_undo()
        return None

    def after_undo(self, token, succeeded):
        if self._mode == STEPS_MODE:
            self._steps.after_undo(token, succeeded)

    # -- feedback ----------------------------------------------------------

    def invalidate_feedback_cache(self):
        self._keys.invalidate_feedback_cache()
        invalidate = getattr(self._steps, "invalidate_feedback_cache", None)
        if callable(invalidate):
            invalidate()

    def render_pads(self, surface):
        view = self._active_view()
        if view is not self._steps and self._rendered_steps_view:
            # Only invalidate when the previous render came from Steps;
            # the Steps base frame was overwritten by another view.
            invalidate = getattr(
                self._steps, "invalidate_feedback_cache", None
            )
            if callable(invalidate):
                invalidate()
        self._rendered_steps_view = view is self._steps
        view.render_pads(surface)

    def render_bottom_leds(self, surface):
        self._active_view().render_bottom_leds(surface)

    def button_led_state(self, name):
        state = self._active_view().button_led_state(name)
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
            return self._active_view().display_hold()
        return False

    def display_idle_value(self):
        return self._active_view().display_idle_value()


HANDLER_CLASS = SequencerLayerHandler
