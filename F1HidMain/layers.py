"""Declarative layer/action tables, layer handler base class and validation.

Every physical F1 control (16 pads, the top buttons, S1-S4, the encoder,
four knobs and four faders) is declared exactly once per layer in that
layer's own module (``session_layer.py``, ``mixer_layer.py``,
``device_layer.py``, ``sequencer_layer.py``). A binding is either a
canonical action ID (dotted lowercase string, unique within the layer and
pinned to one physical control across all layers) or the explicit
``RESERVED`` marker for controls that intentionally have no action in the
layer.

``validate_layers`` enforces the four table rules from the architecture
contract: complete control coverage, unique bindings within a layer,
explicit reserved controls, and the same-action-same-button rule across
layers.

This module also defines ``LayerHandler`` (the inert-default handler base
class concrete layers override) and ``LayerContext`` (the services the
controller hands to handlers). None of them import Live APIs.
"""

from typing import Callable, Optional, Sequence

from .feedback import LedState, PadColour

# Marker binding for controls with no action in a layer. Explicit in every
# table so reserved controls are a declaration, not an accident.
RESERVED = "RESERVED"

# Layer names in SHIFT menu order (top-row pads 0-3, left to right).
LAYERS = ("SESSION", "MIXER", "DEVICE", "SEQUENCER")

# Canonical shared action IDs: bound to the same button in every layer
# that offers them, so a job always lives on the same physical control.
ACTION_LAYER_MENU = "layers.menu"
ACTION_TRANSPORT_TOGGLE = "transport.toggle"
ACTION_RECORD_QUANTIZATION_CYCLE = "record.quantization_cycle"
ACTION_RECORD_TOGGLE = "record.toggle"
ACTION_UNDO = "history.undo"
ACTION_DETAIL_VIEW_TOGGLE = "view.toggle_detail"
ACTION_STOP_ALL_CLIPS = "transport.stop_all_clips"

SHARED_ACTIONS = frozenset(
    {
        ACTION_LAYER_MENU,
        ACTION_TRANSPORT_TOGGLE,
        ACTION_RECORD_QUANTIZATION_CYCLE,
        ACTION_RECORD_TOGGLE,
        ACTION_UNDO,
        ACTION_DETAIL_VIEW_TOGGLE,
        ACTION_STOP_ALL_CLIPS,
    }
)

# Physical control identifiers. Button control IDs equal the semantic
# ButtonPress/ButtonRelease event names.
PAD_CONTROLS = tuple("PAD%d" % index for index in range(16))
TOP_BUTTON_CONTROLS = (
    "SYNC",
    "QUANT",
    "CAPTURE",
    "REVERSE",
    "TYPE",
    "SIZE",
    "BROWSE",
    "SHIFT",
)
S_BUTTON_CONTROLS = ("S1", "S2", "S3", "S4")
ENCODER_BUTTON_CONTROLS = ("ENCODER_PUSH",)
BUTTON_CONTROLS = (
    TOP_BUTTON_CONTROLS + S_BUTTON_CONTROLS + ENCODER_BUTTON_CONTROLS
)
ANALOG_CONTROLS = (
    "ENCODER_TURN",
    "K1",
    "K2",
    "K3",
    "K4",
    "F1",
    "F2",
    "F3",
    "F4",
)
PHYSICAL_CONTROLS = PAD_CONTROLS + BUTTON_CONTROLS + ANALOG_CONTROLS

_PHYSICAL_CONTROL_SET = frozenset(PHYSICAL_CONTROLS)


def pad_control(index):
    """Control ID for pad ``index`` (0 top-left, row-major)."""
    return "PAD%d" % int(index)


def knob_control(index):
    """Control ID for knob ``index`` (0-3 -> K1-K4)."""
    return "K%d" % (int(index) + 1)


def fader_control(index):
    """Control ID for fader ``index`` (0-3 -> F1-F4)."""
    return "F%d" % (int(index) + 1)


class LayerValidationError(ValueError):
    """Raised by ``validate_layers``; the message lists every problem."""


class LayerDeclaration:
    """One layer's declarative binding table.

    ``bindings`` maps every physical control ID to a canonical action ID
    or ``RESERVED``. ``modifier_buttons`` lists the button controls that
    act as modifiers in this layer: their tap action fires on release
    unless the modifier was consumed by another control first.
    """

    __module__ = __name__

    def __init__(self, name, bindings, modifier_buttons=()):
        self.name = str(name)
        self.bindings = dict(bindings)
        self.modifier_buttons = frozenset(modifier_buttons)

    def binding(self, control):
        """Action ID (or ``RESERVED``) bound to ``control``."""
        return self.bindings[control]

    def is_modifier(self, button_control):
        return button_control in self.modifier_buttons

    def __repr__(self):
        return "LayerDeclaration(%r, %d bindings, %d modifiers)" % (
            self.name,
            len(self.bindings),
            len(self.modifier_buttons),
        )


def _is_action_id(value):
    return (
        isinstance(value, str)
        and value != ""
        and value.islower()
        and value == value.strip()
    )


def layer_problems(declarations):
    """Return the list of rule violations in ``declarations`` (empty=OK)."""
    problems = []
    names_seen = set()
    action_controls = {}
    for declaration in declarations:
        name = declaration.name
        if name in names_seen:
            problems.append("duplicate layer name %s" % name)
        names_seen.add(name)
        prefix = "%s:" % name
        bindings = declaration.bindings
        for control in PHYSICAL_CONTROLS:
            if control not in bindings:
                problems.append(
                    "%s %s has no binding (declare the action or RESERVED)"
                    % (prefix, control)
                )
        for control, action in bindings.items():
            if control not in _PHYSICAL_CONTROL_SET:
                problems.append(
                    "%s binds unknown control %s" % (prefix, control)
                )
                continue
            if action is RESERVED:
                continue
            if not _is_action_id(action):
                problems.append(
                    "%s %s has invalid action %r (use a lowercase dotted "
                    "action ID or RESERVED)" % (prefix, control, action)
                )
                continue
            if action in action_controls:
                other_layer, other_control = action_controls[action]
                if other_control != control:
                    problems.append(
                        "action %s is bound to %s in layer %s but %s in "
                        "layer %s"
                        % (
                            action,
                            other_control,
                            other_layer,
                            control,
                            name,
                        )
                    )
            else:
                action_controls[action] = (name, control)
        # Unique bindings within the layer: each action on exactly one
        # control (RESERVED may repeat; it is not an action).
        controls_by_action = {}
        for control, action in bindings.items():
            if action is RESERVED:
                continue
            controls_by_action.setdefault(action, []).append(control)
        for action, controls in controls_by_action.items():
            if len(controls) > 1:
                problems.append(
                    "%s action %s is bound to %s"
                    % (prefix, action, " and ".join(sorted(controls)))
                )
        for button in declaration.modifier_buttons:
            if button not in _PHYSICAL_CONTROL_SET:
                problems.append(
                    "%s modifier %s is not a physical control"
                    % (prefix, button)
                )
            elif button not in BUTTON_CONTROLS:
                problems.append(
                    "%s modifier %s is not a button" % (prefix, button)
                )
            elif button == "SHIFT":
                problems.append(
                    "%s SHIFT cannot be a modifier; it opens the layer menu"
                    % prefix
                )
            elif button not in bindings:
                problems.append(
                    "%s modifier %s has no binding" % (prefix, button)
                )
        shift_binding = bindings.get("SHIFT")
        if shift_binding != ACTION_LAYER_MENU:
            problems.append(
                "%s SHIFT must be bound to %s (got %r)"
                % (prefix, ACTION_LAYER_MENU, shift_binding)
            )
    return problems


def validate_layers(declarations):
    """Raise ``LayerValidationError`` unless every table rule holds."""
    problems = layer_problems(declarations)
    if problems:
        raise LayerValidationError(
            "invalid layer tables: %s" % "; ".join(problems)
        )


class LayerContext:
    """Services the controller hands to layer handlers.

    Handlers receive everything through this context: the Live backend
    adapter, the feedback surface, the shared display state, a monotonic
    clock, status/error reporting (with latched display error codes), a
    feedback refresh request, the native session highlight callback, the
    beat-synced blink phase used by clip/stop pulse animation, the currently
    held button names (modifier-combo detection), the F1Bridge surface used
    for audition notes (``bridge()`` returns it when available, else
    ``None``) and a log callback for controller-level diagnostics.
    """

    __module__ = __name__

    def __init__(self, backend, surface, display, clock):
        self.backend = backend
        self.surface = surface
        self.display = display
        self.clock = clock
        self.show_info: Callable[[str], None] = lambda message: None
        # High-rate knob/fader value feedback; surfaces may throttle it.
        self.show_control_info: Callable[[str], None] = (
            lambda message: self.show_info(message)
        )
        self.report_error: Callable[[str], None] = lambda message: None
        self.refresh_feedback: Callable[[], None] = lambda: None
        self.session_highlight: Optional[
            Callable[[int, int, int, int, bool], None]
        ] = None
        # Currently held button names (layers detect how many modifier
        # buttons are held for combo gestures).
        self.held_buttons: Callable[[], frozenset] = frozenset
        # Whether the active layer's device-control mode is engaged.
        self.device_control_engaged: Callable[[], bool] = lambda: False
        # F1Bridge access for Sequencer audition notes; returns the
        # available F1Bridge or None. Log callback for diagnostics.
        self.bridge: Callable[[], object] = lambda: None
        self.log_message: Callable[[str], None] = lambda message: None
        # Optional shared DeviceControls instance and target-clearing hook
        # installed by the controller; direct handler tests create their own.
        self.device_controls = None
        # Persisted script settings (SettingsStore); controllers install the
        # loaded store before creating handlers.
        self.settings = None
        # Optional per-Set sequencer state store and Set identity callback;
        # direct handler tests leave them absent/empty.
        self.sequencer_store = None
        self.sequencer_set_key: Callable[[], str] = lambda: ""
        # Pure humanization engine (HumanizationEngine) with the controller's
        # injected random generator; handlers install one when absent.
        self.humanization = None
        self.clear_device_target: Callable[[], None] = lambda: None
        # Layers may consume the active modifier themselves for combo
        # gestures that controller dispatch does not infer (e.g. Steps
        # TYPE + S preset-parameter assignment). Suppresses only the
        # modifier's release-time tap.
        self.consume_modifier: Callable[[str], None] = lambda name: None

    def blink_on(self):
        """Beat-synced pulse phase: bright first half of each beat.

        While the transport runs the phase follows the song's beat
        position; with the transport stopped it falls back to a
        free-running 0.25 s half-period clock (V2 convention).
        """
        backend = self.backend
        playing = False
        if callable(getattr(backend, "song_is_playing", None)):
            playing = bool(backend.song_is_playing())
        if playing:
            beats = 0.0
            if callable(getattr(backend, "song_current_time", None)):
                try:
                    beats = float(backend.song_current_time())
                except (TypeError, ValueError):
                    beats = 0.0
            return (beats % 1.0) < 0.5
        now = 0.0
        if callable(self.clock):
            try:
                now = float(self.clock())
            except (TypeError, ValueError):
                now = 0.0
        return int(now / 0.25) % 2 == 0


class LayerHandler:
    """Base layer handler with inert defaults.

    Methods default to reserved behavior for a control with no action in
    the layer: events are not handled (``False`` return), pads render off
    and the S button LEDs stay off. Concrete layer handlers override the
    behavior their layer provides.

    Boolean returns mean "this event was handled"; ``False`` marks the
    control (or modifier combination) reserved so the controller can
    consume an active modifier without acting.

    Lifecycle hooks: ``handle_button_press``/``handle_button_release`` raw
    gesture notifications for hold timers, ``before_undo``/``after_undo``
    for undo-linked metadata, ``release_holds`` for draft/audition cleanup
    on layer changes, ``on_layer_deactivated`` for teardown such as hiding
    the session highlight.
    """

    __module__ = __name__

    def __init__(self, context):
        self._context = context

    @property
    def context(self):
        return self._context

    # -- input events ------------------------------------------------------

    def handle_pad_press(self, index, modifier):
        return False

    def handle_pad_release(self, index):
        pass

    def handle_button_press(self, name, action, modifier):
        """Raw press notification for a layer-owned button action."""
        pass

    def handle_button_action(self, action, name, modifier):
        """Tap dispatch at the policy-correct time for a layer action."""
        return False

    def defers_tap_to_release(self, name):
        """Whether a layer-owned button's tap fires on release, not press."""
        return False

    def handle_shared_button_press(self, name):
        """Raw press notification for a controller-shared button job.

        Shared actions (transport, record, quantization, undo, detail view)
        run in the controller; layers that hold gestures across button
        interactions (Steps draft commits) can observe the press here.
        """
        pass

    def handle_button_release(self, name, action):
        """Raw release notification for a layer-owned button action."""
        pass

    def before_undo(self):
        """Prepare layer undo metadata before the shared REVERSE job.

        Return an opaque token that is passed back to ``after_undo``;
        layers with undo-linked state (Steps page copy) validate and claim
        it here so stale metadata is dropped before Live undoes.
        """
        return None

    def after_undo(self, token, succeeded):
        """Restore or refresh layer state after the shared REVERSE job."""
        pass

    def handle_encoder(self, delta, modifier):
        return False

    def handle_knob(self, index, value, modifier):
        return False

    def handle_fader(self, index, value, modifier):
        return False

    # -- feedback ----------------------------------------------------------

    def render_pads(self, surface):
        for index in range(16):
            surface.set_pad_colour(index, PadColour.OFF)

    def render_bottom_leds(self, surface):
        for index in range(1, 5):
            surface.set_bottom_leds(index, LedState.OFF, LedState.OFF)

    def display_idle_value(self):
        return None

    def display_hold(self):
        """Keep the transient display value while a layer gesture is held."""
        return False

    def button_led_state(self, name):
        """Optional layer override for a top button LED (``None`` = default)."""
        return None

    def reset_knob_scaling(self):
        """Drop knob value-scaling takeover on mode/layer changes."""

    # -- shared recording seams --------------------------------------------

    def recording_available(self):
        """Whether CAPTURE recording is available in the layer's current state."""
        return True

    def pending_record_length(self):
        """Record length (beats) for a new clip, or ``None`` for the 1-bar default."""
        return None

    def apply_pending_scale_to_selected_clip(self):
        """Apply the layer's pending working scale to a newly recorded clip."""

    # -- lifecycle ---------------------------------------------------------

    def refresh(self):
        """Reload external state (Refresh event / after actions)."""

    def tick(self):
        """Animation refresh from the periodic poll."""

    def release_holds(self):
        """Cancel uncommitted holds/drafts and release audition notes."""

    def has_held_state(self):
        """Whether the layer holds draft/step/audition state (watchdog seam)."""
        return False

    def has_overlay_state(self):
        """Whether a menu/modal overlay is open that SHIFT must dismiss."""
        return False

    def on_layer_activated(self):
        pass

    def on_layer_deactivated(self):
        pass

    def invalidate_feedback_cache(self):
        """Surface armed pulses/base frame changed outside this layer."""
        pass


class LaneMixingMixin:
    """Shared lane-mixing scaling reset and BROWSE lamp for Session/Mixer.

    Both device-control mode layers initialize the ``_fader_*`` and
    ``_knob_*`` lane takeover arrays; the reset and mode-lamp seams stay
    identical between them.
    """

    def release_holds(self):
        # Dropping held state (layer change, SHIFT overlay, panic) also
        # drops the value-scaling positions so re-entry never jumps a
        # lane send, volume, or pan.
        self._reset_mixer_scaling(faders=True, knobs=True)

    def reset_knob_scaling(self):
        self._reset_mixer_scaling(faders=False, knobs=True)

    def button_led_state(self, name):
        if name == "BROWSE" and self._context.device_control_engaged():
            return LedState.BRIGHT
        return None

    def _reset_mixer_scaling(self, faders=True, knobs=True):
        if faders:
            self._fader_positions = [None] * len(self._fader_positions)
            self._fader_engaged = [False] * len(self._fader_engaged)
        if knobs:
            self._knob_positions = [None] * len(self._knob_positions)
            self._knob_engaged = [False] * len(self._knob_engaged)


def declarations_from_modules(modules: Sequence):
    """Collect ``DECLARATION`` from each layer module, in LAYERS order."""
    by_name = {module.DECLARATION.name: module.DECLARATION for module in modules}
    return tuple(by_name[layer] for layer in LAYERS)
