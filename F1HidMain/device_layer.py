"""Device layer: SHIFT-menu layer 3, device selection and parameter banks.

The top two pad rows (pads 0-7) select up to eight devices on the selected
track (populated dim blue, selected bright white, empty off); the bottom
two rows (pads 8-15) select up to eight parameter banks of the selected
device (populated dim amber, selected bright white, empty off). K1-K4 and
F1-F4 drive the eight parameters of the current bank through
``DeviceControls`` with value-scaling takeover. A plain encoder turn
scrolls the device window when there are more than eight devices,
BROWSE+encoder scrolls the bank window when there are more than eight
banks, the encoder push toggles the selected device on/off, SIZE taps
cycle the parameter bank, TYPE toggles the Clip/Device detail view and
BROWSE tap / S1-S4 are intentionally reserved. Drift curated banks,
automatic default banks, selected/blue-hand device following and
per-track/device bank memory follow the V2 parity rules.

Knob/fader events carry 14-bit values (0-16383) while ``DeviceControls``
works on the 0-127 CC scale, so the layer converts with ``value >> 7``
before dispatching (0 -> 0, 16383 -> 127); one documented, consistent
conversion shared by knobs and faders.
"""

from .backend import TrackMode
from .device_controls import (
    NO_CONTEXT_DEVICE_MESSAGE,
    DeviceControls,
    parameter_bank_status_message,
)
from .feedback import PadColour
from .layer_helpers import (
    effective_held_modifier,
    live_object_identity,
)
from .layers import (
    ACTION_DETAIL_VIEW_TOGGLE,
    ACTION_LAYER_MENU,
    ACTION_RECORD_QUANTIZATION_CYCLE,
    ACTION_RECORD_TOGGLE,
    ACTION_TRANSPORT_TOGGLE,
    ACTION_UNDO,
    RESERVED,
    LayerDeclaration,
    LayerHandler,
    pad_control,
)

# Eight pads per window: devices on rows 0-1, parameter banks on rows 2-3.
DEVICE_WINDOW_SIZE = 8
BANK_WINDOW_SIZE = 8
# Knob/fader events are 14-bit (0-16383); DeviceControls uses 0-127 CCs.
CONTROL_VALUE_SHIFT = 7

DEVICE_MODIFIER_BUTTONS = ("BROWSE",)

NO_TRACK_DEVICES_MESSAGE = "F1: selected track has no devices"
NO_DEVICE_SLOT_MESSAGE = "F1: no device at this slot"
NO_BANK_SLOT_MESSAGE = "F1: no parameter bank at this slot"
DEVICE_SELECT_FAILED_MESSAGE = "F1HidMain: failed to select device"
DEVICE_TOGGLE_FAILED_MESSAGE = "F1HidMain: failed to toggle device"


def _device_name(device):
    try:
        name = getattr(device, "name", "")
    except Exception:
        name = ""
    try:
        name = "" if name is None else str(name).strip()
    except Exception:
        name = ""
    return name or "Device"


def _device_bindings():
    bindings = {}
    # Pads 0-7 = device slots 1-8, pads 8-15 = parameter bank slots 1-8;
    # per-pad action IDs keep the same-action-same-button rule checkable.
    for index in range(DEVICE_WINDOW_SIZE):
        bindings[pad_control(index)] = "device.select.%d" % index
    for index in range(BANK_WINDOW_SIZE):
        bindings[pad_control(DEVICE_WINDOW_SIZE + index)] = (
            "device.bank.select.%d" % index
        )
    bindings["SYNC"] = ACTION_TRANSPORT_TOGGLE
    bindings["QUANT"] = ACTION_RECORD_QUANTIZATION_CYCLE
    bindings["CAPTURE"] = ACTION_RECORD_TOGGLE
    bindings["REVERSE"] = ACTION_UNDO
    bindings["TYPE"] = ACTION_DETAIL_VIEW_TOGGLE
    bindings["SHIFT"] = ACTION_LAYER_MENU
    bindings["SIZE"] = "device.bank.cycle"
    bindings["ENCODER_TURN"] = "device.window.scroll"
    bindings["ENCODER_PUSH"] = "device.toggle"
    # K1-K4 = parameter positions 1-4, F1-F4 = positions 5-8 of the
    # current bank (the Sequencer layer reuses these action IDs for its
    # live device controls).
    for index in range(4):
        bindings["K%d" % (index + 1)] = "device.parameter.%d" % (index + 1)
    for index in range(4):
        bindings["F%d" % (index + 1)] = (
            "device.parameter.%d" % (index + 5)
        )
    # Reserved: BROWSE keeps its modifier role (bank window scrolling)
    # but its tap does nothing; S1-S4 have no Device layer job.
    bindings["BROWSE"] = RESERVED
    for button in ("S1", "S2", "S3", "S4"):
        bindings[button] = RESERVED
    return bindings


DECLARATION = LayerDeclaration(
    name="DEVICE",
    bindings=_device_bindings(),
    # BROWSE+encoder scrolls the bank window.
    modifier_buttons=("BROWSE",),
)


class DeviceLayerHandler(LayerHandler):
    """Renders and drives the device/bank pads and bank parameters."""

    __module__ = __name__

    def __init__(self, context):
        super(DeviceLayerHandler, self).__init__(context)
        self._device_controls = (
            getattr(context, "device_controls", None)
            or DeviceControls(context.backend)
        )
        self._device_offset = 0
        self._bank_offset = 0
        self._devices = ()
        self._bank_count = 0
        self._tick_count = 0

    # -- windows ----------------------------------------------------------

    @property
    def device_offset(self):
        return self._device_offset

    @property
    def bank_offset(self):
        return self._bank_offset

    # -- lifecycle ---------------------------------------------------------

    def on_layer_activated(self):
        self.refresh()

    def refresh(self):
        """Reload device context and clamp the window offsets."""
        self._refresh_state(force=True)

    def refresh_device_context(self):
        """Refresh the shared device/bank context for the SHIFT overlay."""
        self._refresh_state(force=True)

    def tick(self):
        # The selected device can change externally (blue-hand moves,
        # track selection), so context identity is checked on every poll;
        # the full parameter/structure scan runs once per second.
        self._tick_count += 1
        self._refresh_state(force=self._tick_count % 20 == 0)
        self.render_pads(self._context.surface)

    def release_holds(self):
        # The Device layer holds no drafts or audition notes; the device
        # control positions persist so value scaling resumes cleanly.
        pass

    def _refresh_state(self, force=True):
        backend = self._context.backend
        self._devices = self._safe_call(
            backend.selected_track_devices, default=()
        )
        # Context refresh resets value scaling on device/track changes and
        # restores the remembered bank; the selected device follows
        # backend.selected_device()/selected track.
        self._device_controls.refresh_context(
            TrackMode.NONE, None, selected_device_only=True, force=force
        )
        self._bank_count = self._device_controls.bank_count
        self._clamp_offsets()

    def _clamp_offsets(self):
        max_device_offset = max(0, len(self._devices) - DEVICE_WINDOW_SIZE)
        self._device_offset = max(
            0, min(max_device_offset, self._device_offset)
        )
        max_bank_offset = max(0, self._bank_count - BANK_WINDOW_SIZE)
        self._bank_offset = max(0, min(max_bank_offset, self._bank_offset))

    # -- input -------------------------------------------------------------

    def handle_pad_press(self, index, modifier):
        if self._effective_modifier(modifier) is not None:
            # Modifier + pad gestures are reserved in the Device layer;
            # the controller consumes the modifier without acting.
            return False
        if 0 <= index < DEVICE_WINDOW_SIZE:
            self._press_device_pad(index)
            return True
        self._press_bank_pad(index - DEVICE_WINDOW_SIZE)
        return True

    def handle_button_action(self, action, name, modifier):
        if self._effective_modifier(modifier) is not None:
            return False
        if name == "SIZE":
            self._cycle_bank()
            return True
        if name == "ENCODER_PUSH":
            self._toggle_selected_device()
            return True
        return False

    def handle_encoder(self, delta, modifier):
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return True
        if delta == 0:
            return True
        effective = self._effective_modifier(modifier)
        if effective == "BROWSE":
            self._scroll_bank_window(delta)
        elif effective is None:
            self._scroll_device_window(delta)
        else:
            # Unknown modifier + encoder combinations are reserved.
            pass
        return True

    def handle_knob(self, index, value, modifier):
        if self._effective_modifier(modifier) is not None:
            return False
        self._handle_device_control(index, value, False)

    def handle_fader(self, index, value, modifier):
        if self._effective_modifier(modifier) is not None:
            return False
        self._handle_device_control(index, value, True)

    # -- device pads ---------------------------------------------------------

    def _press_device_pad(self, index):
        self._refresh_state()
        devices = self._devices
        if not devices:
            self._context.show_info(NO_TRACK_DEVICES_MESSAGE)
            return
        slot = self._device_offset + index
        if slot >= len(devices):
            self._context.show_info(NO_DEVICE_SLOT_MESSAGE)
            return
        device = devices[slot]
        backend = self._context.backend
        if not self._safe_bool(backend.select_selected_track_device, device):
            self._context.report_error(DEVICE_SELECT_FAILED_MESSAGE)
            return
        # Selecting a device updates Live's selection (and the shared
        # context every layer reads through backend.selected_device()).
        # An active SHIFT target lock yields to an explicit device pick.
        clear_target = getattr(
            self._context, "clear_device_target", None
        )
        if callable(clear_target):
            try:
                clear_target()
            except Exception:
                pass
        self._refresh_state()
        self._context.refresh_feedback()
        self._context.display.show(slot + 1)
        self._context.show_info(
            "F1: Device %d/%d — %s"
            % (slot + 1, len(devices), _device_name(device))
        )

    # -- bank pads -----------------------------------------------------------

    def _press_bank_pad(self, index):
        self._refresh_state()
        if self._bank_count <= 0:
            self._context.report_error(NO_CONTEXT_DEVICE_MESSAGE)
            return
        slot = self._bank_offset + index
        if slot >= self._bank_count:
            self._context.show_info(NO_BANK_SLOT_MESSAGE)
            return
        bank = self._device_controls.select_bank(
            TrackMode.NONE,
            None,
            slot,
            self._context.report_error,
            selected_device_only=True,
        )
        if bank is None:
            return
        self._context.refresh_feedback()
        self._context.display.show(bank.number)
        self._context.show_info(parameter_bank_status_message(bank))

    # -- windows ---------------------------------------------------------------

    def _scroll_device_window(self, delta):
        self._refresh_state()
        devices = self._devices
        if not devices:
            self._context.show_info(NO_TRACK_DEVICES_MESSAGE)
            return
        if len(devices) <= DEVICE_WINDOW_SIZE:
            # Every device already has a pad; there is nothing to scroll.
            return
        direction = 1 if delta > 0 else -1
        max_offset = len(devices) - DEVICE_WINDOW_SIZE
        new_offset = max(
            0, min(max_offset, self._device_offset + direction)
        )
        if new_offset == self._device_offset:
            return
        self._device_offset = new_offset
        self._context.refresh_feedback()
        self._context.display.show(new_offset + 1)
        self._context.show_info(
            "F1: Device window — devices %d-%d of %d"
            % (
                new_offset + 1,
                new_offset + DEVICE_WINDOW_SIZE,
                len(devices),
            )
        )

    def _scroll_bank_window(self, delta):
        self._refresh_state()
        if self._bank_count <= 0:
            self._context.report_error(NO_CONTEXT_DEVICE_MESSAGE)
            return
        if self._bank_count <= BANK_WINDOW_SIZE:
            # Every bank already has a pad; there is nothing to scroll.
            return
        direction = 1 if delta > 0 else -1
        max_offset = self._bank_count - BANK_WINDOW_SIZE
        new_offset = max(
            0, min(max_offset, self._bank_offset + direction)
        )
        if new_offset == self._bank_offset:
            return
        self._bank_offset = new_offset
        self._context.refresh_feedback()
        self._context.display.show(new_offset + 1)
        self._context.show_info(
            "F1: Parameter bank window — banks %d-%d of %d"
            % (
                new_offset + 1,
                new_offset + BANK_WINDOW_SIZE,
                self._bank_count,
            )
        )

    # -- device on/off ---------------------------------------------------------

    def _toggle_selected_device(self):
        self._refresh_state()
        backend = self._context.backend
        device = self._device_controls.context_device
        if device is None:
            device = self._safe_call(backend.selected_device, default=None)
        if device is None:
            self._context.show_info(NO_TRACK_DEVICES_MESSAGE)
            return
        state = self._safe_call(
            backend.toggle_device_active, device, default=None
        )
        if state is None:
            self._context.report_error(DEVICE_TOGGLE_FAILED_MESSAGE)
            return
        self._refresh_state()
        self._context.refresh_feedback()
        self._context.display.show(1 if state else 0)
        self._context.show_info(
            "F1: %s %s" % (_device_name(device), "on" if state else "off")
        )

    # -- SIZE bank cycling -------------------------------------------------------

    def _cycle_bank(self):
        bank = self._device_controls.navigate_bank(
            TrackMode.NONE,
            None,
            1,
            self._context.report_error,
            selected_device_only=True,
        )
        if bank is None:
            return
        self._refresh_state()
        self._context.refresh_feedback()
        self._context.display.show(bank.number)
        self._context.show_info(parameter_bank_status_message(bank))

    # -- knobs / faders -----------------------------------------------------------

    def _handle_device_control(self, index, value, is_fader):
        cc = self._control_cc(value)
        if cc is None:
            return
        report_status = self._context.report_error
        if is_fader:
            feedback = self._device_controls.handle_fader(
                TrackMode.NONE,
                None,
                index,
                cc,
                report_status,
                selected_device_only=True,
            )
        else:
            feedback = self._device_controls.handle_knob(
                TrackMode.NONE,
                None,
                index,
                cc,
                report_status,
                selected_device_only=True,
            )
        if feedback is None:
            return
        self._context.display.show(feedback.display_value)
        self._context.show_control_info(
            "F1: %s — %s"
            % (feedback.parameter_name, feedback.value_label)
        )

    @staticmethod
    def _control_cc(value):
        """Convert a 14-bit knob/fader value to the 0-127 CC scale."""
        try:
            value = int(value)
        except (TypeError, ValueError):
            return None
        return max(0, min(127, value >> CONTROL_VALUE_SHIFT))

    # -- feedback ------------------------------------------------------------

    def render_pads(self, surface):
        devices = self._devices
        selected_identity = live_object_identity(
            self._safe_call(
                self._context.backend.selected_device, default=None
            )
        )
        for index in range(DEVICE_WINDOW_SIZE):
            surface.set_pad_colour(
                index,
                self._device_pad_colour(
                    index, devices, selected_identity
                ),
            )
        for index in range(BANK_WINDOW_SIZE):
            surface.set_pad_colour(
                DEVICE_WINDOW_SIZE + index,
                self._bank_pad_colour(index),
            )

    def _device_pad_colour(self, index, devices, selected_identity):
        slot = self._device_offset + index
        if slot >= len(devices):
            return PadColour.OFF
        if live_object_identity(devices[slot]) == selected_identity:
            return PadColour.WHITE
        return PadColour.DEVICE_SLOT_DIM

    def _bank_pad_colour(self, index):
        if self._bank_count <= 0:
            return PadColour.OFF
        slot = self._bank_offset + index
        if slot >= self._bank_count:
            return PadColour.OFF
        if slot == self._device_controls.bank_number - 1:
            return PadColour.WHITE
        return PadColour.DEVICE_BANK_DIM

    def display_idle_value(self):
        # The Device idle display shows the active parameter bank number.
        number = self._device_controls.bank_number
        return number if number > 0 else None

    # -- helpers ---------------------------------------------------------------

    def _effective_modifier(self, modifier):
        """Active Device modifier across a physically held press."""
        return effective_held_modifier(
            self._context.held_buttons(),
            modifier,
            DEVICE_MODIFIER_BUTTONS,
        )

    @staticmethod
    def _safe_call(callable_, *args, **kwargs):
        default = kwargs.pop("default", None)
        try:
            return callable_(*args)
        except Exception:
            return default

    @staticmethod
    def _safe_bool(callable_, *args):
        try:
            result = callable_(*args)
        except Exception:
            return False
        return bool(result)


HANDLER_CLASS = DeviceLayerHandler
