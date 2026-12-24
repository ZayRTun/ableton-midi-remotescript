"""Context device parameters, curated banks, value scaling, and feedback."""

from dataclasses import dataclass

from .backend import DeviceParameter, TrackMode
from .device_banks import PARAMETER_BANK_SIZE, resolve_device_banks
from .safety import safe_bool, safe_call

KNOB_INDEX_COUNT = 4
CONTROL_COUNT = PARAMETER_BANK_SIZE
MIDI_CC_MAX = 127
VALUE_SCALING_LATCH_TOLERANCE_CC = 1.5
VALUE_SCALING_LATCH_TOLERANCE = VALUE_SCALING_LATCH_TOLERANCE_CC / MIDI_CC_MAX
PARAMETER_WRITE_FAILED_MESSAGE = "F1HidMain: failed to set device parameter"
NO_CONTEXT_DEVICE_MESSAGE = "F1HidMain: no context device parameter available"


@dataclass(frozen=True)
class DeviceParameterBank:
    """Snapshot of the current 8-control device bank for UI feedback."""

    number: int
    count: int
    name: str
    labels: tuple[str, ...]


@dataclass(frozen=True)
class ControlFeedback:
    """Result of a successful knob or fader parameter write."""

    display_value: int
    parameter_name: str
    value_label: str


def _object_identity(obj):
    if obj is None:
        return None
    ptr = getattr(obj, "_live_ptr", None)
    if ptr is not None:
        try:
            return ("ptr", int(ptr))
        except (TypeError, ValueError):
            pass
    return ("obj", id(obj))


def _parameter_display_name(parameter: DeviceParameter) -> str:
    name = parameter.name.strip()
    if name:
        return name
    return "Parameter %d" % (parameter.index + 1)


def parameter_bank_status_message(bank: DeviceParameterBank) -> str:
    knobs = [name for name in bank.labels[:KNOB_INDEX_COUNT] if name]
    faders = [
        name
        for name in bank.labels[KNOB_INDEX_COUNT:PARAMETER_BANK_SIZE]
        if name
    ]
    parts = []
    if knobs:
        parts.append("K: " + ", ".join(knobs))
    if faders:
        parts.append("F: " + ", ".join(faders))
    message = "F1: Parameter bank %d/%d — %s" % (
        bank.number,
        bank.count,
        bank.name,
    )
    if parts:
        message += " — " + "; ".join(parts)
    return message


def _quantized_steps(parameter: DeviceParameter, low: float, high: float):
    if not parameter.is_quantized:
        return None
    if len(parameter.value_items) >= 2:
        return len(parameter.value_items)
    span = high - low
    if span <= 0:
        return None
    rounded = int(round(span))
    if (
        1 <= rounded <= MIDI_CC_MAX
        and abs(span - rounded) <= 1e-6
    ):
        return rounded + 1
    return None


def _choice_index(normalized: float, steps: int) -> int:
    if steps <= 1:
        return 0
    position = normalized * (steps - 1)
    return max(0, min(steps - 1, int(position + 0.5)))


def _choice_normalized(index: int, steps: int) -> float:
    if steps <= 1:
        return 0.0
    return index / float(steps - 1)


def _choice_raw_value(
    low: float, high: float, index: int, steps: int
) -> float:
    if steps <= 1:
        return low
    return low + (high - low) * index / float(steps - 1)


def _quantized_feedback(
    parameter: DeviceParameter, index: int
) -> ControlFeedback:
    code = max(0, min(MIDI_CC_MAX, index + 1))
    items = parameter.value_items
    label = ""
    if 0 <= index < len(items):
        label = str(items[index]).strip()
    if not label:
        label = str(index + 1)
    return ControlFeedback(
        display_value=code,
        parameter_name=_parameter_display_name(parameter),
        value_label=label,
    )


def _continuous_feedback(
    parameter: DeviceParameter, value: float, low: float, high: float
) -> ControlFeedback:
    code = _parameter_display_code(value, low, high)
    return ControlFeedback(
        display_value=code,
        parameter_name=_parameter_display_name(parameter),
        value_label=str(code),
    )


class DeviceControls:
    def __init__(self, backend):
        self._backend = backend
        self._track = None
        self._device = None
        self._parameters = ()
        self._banks = ()
        self._structure_signature = ()
        self._context_key = None
        self._bank_by_context = {}
        self._bank_index = 0
        self._positions = [None] * CONTROL_COUNT
        self._engaged = [False] * CONTROL_COUNT

    @property
    def bank_number(self) -> int:
        return self._bank_index + 1 if self._banks else 0

    @property
    def bank_count(self) -> int:
        return len(self._banks)

    @property
    def bank_name(self) -> str:
        if not self._banks or not 0 <= self._bank_index < len(self._banks):
            return ""
        return self._banks[self._bank_index].name

    def reset_value_scaling(self) -> None:
        self._engaged = [False] * CONTROL_COUNT

    def refresh_context(
        self,
        track_mode: TrackMode,
        active_selection,
        selected_device_only: bool = False,
    ) -> None:
        track = safe_call(self._backend.selected_track)
        if selected_device_only:
            device = safe_call(self._backend.selected_device)
        elif track_mode is TrackMode.DRUM:
            note = (
                getattr(active_selection, "drum_note", None)
                if active_selection is not None
                else None
            )
            device = (
                safe_call(self._backend.drum_pad_device_for_note, note)
                if note is not None
                else None
            )
        elif track_mode is TrackMode.MELODIC:
            device = safe_call(self._backend.selected_device)
        else:
            device = None
        parameters = (
            safe_call(
                lambda: tuple(self._backend.device_parameters(device)),
                default=(),
            )
            if device is not None
            else ()
        )
        banks = resolve_device_banks(parameters)
        structure = tuple(
            (
                parameter.index,
                parameter.name,
                parameter.min,
                parameter.max,
                parameter.is_quantized,
                parameter.value_items,
            )
            for parameter in parameters
        )
        key = self._context_key_for(track, device)
        context_changed = key != self._context_key
        structure_changed = (
            not context_changed
            and structure != self._structure_signature
        )
        self._track = track
        self._device = device
        self._parameters = parameters
        self._banks = banks
        if context_changed:
            self._context_key = key
            self._structure_signature = structure
            self.reset_value_scaling()
            self._bank_index = self._remembered_bank(key, len(banks))
            return
        if structure_changed:
            self._structure_signature = structure
            self.reset_value_scaling()
            previous = self._bank_index
            self._clamp_bank()
            if self._bank_index != previous:
                self._store_bank()

    def navigate_bank(
        self,
        track_mode: TrackMode,
        active_selection,
        delta: int,
        report_status,
        selected_device_only: bool = False,
    ) -> DeviceParameterBank | None:
        try:
            turn = int(delta)
        except (TypeError, ValueError):
            return None
        if turn == 0:
            return None
        self.refresh_context(
            track_mode, active_selection, selected_device_only
        )
        if not self._banks:
            report_status(NO_CONTEXT_DEVICE_MESSAGE)
            return None
        count = len(self._banks)
        direction = 1 if turn > 0 else -1
        previous = self._bank_index
        self._bank_index = (previous + direction) % count
        if self._bank_index != previous:
            self.reset_value_scaling()
            self._store_bank()
        return self._bank_info()

    def select_bank(
        self,
        track_mode: TrackMode,
        active_selection,
        bank_index: int,
        report_status,
        selected_device_only: bool = False,
    ) -> DeviceParameterBank | None:
        """Select bank ``bank_index`` (0-based) directly, clamped, no wrap.

        Device layer bank pads address a bank by index; unlike
        ``navigate_bank`` this jumps straight to the target so it stays
        reachable from a windowed pad grid. Selecting the current bank
        re-reports it without resetting value scaling.
        """
        try:
            bank_index = int(bank_index)
        except (TypeError, ValueError):
            return None
        if bank_index < 0:
            return None
        self.refresh_context(
            track_mode, active_selection, selected_device_only
        )
        if not self._banks:
            report_status(NO_CONTEXT_DEVICE_MESSAGE)
            return None
        bank_index = min(bank_index, len(self._banks) - 1)
        previous = self._bank_index
        self._bank_index = bank_index
        if self._bank_index != previous:
            self.reset_value_scaling()
            self._store_bank()
        return self._bank_info()

    def handle_knob(
        self,
        track_mode,
        active_selection,
        index: int,
        raw_value,
        report_status,
        selected_device_only: bool = False,
    ) -> ControlFeedback | None:
        if not 0 <= index < KNOB_INDEX_COUNT:
            return None
        return self.handle_control(
            track_mode,
            active_selection,
            index,
            raw_value,
            report_status,
            selected_device_only,
        )

    def handle_fader(
        self,
        track_mode,
        active_selection,
        index: int,
        raw_value,
        report_status,
        selected_device_only: bool = False,
    ) -> ControlFeedback | None:
        if not 0 <= index < KNOB_INDEX_COUNT:
            return None
        return self.handle_control(
            track_mode,
            active_selection,
            KNOB_INDEX_COUNT + index,
            raw_value,
            report_status,
            selected_device_only,
        )

    def handle_control(
        self,
        track_mode: TrackMode,
        active_selection,
        control_index: int,
        raw_value,
        report_status,
        selected_device_only: bool = False,
    ) -> ControlFeedback | None:
        if not 0 <= control_index < CONTROL_COUNT:
            return None
        try:
            cc = int(raw_value)
        except (TypeError, ValueError):
            return None
        cc = max(0, min(MIDI_CC_MAX, cc))
        previous_cc = self._positions[control_index]
        self._positions[control_index] = cc
        self.refresh_context(
            track_mode, active_selection, selected_device_only
        )
        parameter = self._parameter_for_control(control_index)
        if parameter is None:
            if not self._banks:
                report_status(NO_CONTEXT_DEVICE_MESSAGE)
            return None
        low, high = _parameter_range(parameter)
        if high <= low:
            if not self._write_parameter(parameter, low, report_status):
                return None
            self._engaged[control_index] = True
            return _continuous_feedback(parameter, low, low, high)

        control_norm = cc / float(MIDI_CC_MAX)
        parameter_norm = _normalize_value(parameter.value, low, high)
        steps = _quantized_steps(parameter, low, high)
        if steps is not None:
            return self._handle_quantized_control(
                control_index,
                parameter,
                low,
                high,
                steps,
                previous_cc,
                cc,
                control_norm,
                parameter_norm,
                report_status,
            )

        if self._engaged[control_index]:
            target = _cc_to_parameter_value(cc, low, high)
            if not self._write_parameter(parameter, target, report_status):
                return None
            return _continuous_feedback(parameter, target, low, high)

        if previous_cc is None:
            if (
                abs(control_norm - parameter_norm)
                <= VALUE_SCALING_LATCH_TOLERANCE
            ):
                self._engaged[control_index] = True
            return None

        previous_norm = max(
            0.0, min(1.0, previous_cc / float(MIDI_CC_MAX))
        )
        delta = control_norm - previous_norm
        if delta == 0:
            return None
        target_norm = _value_scaling_norm(
            parameter_norm, previous_norm, delta
        )
        target = low + target_norm * (high - low)
        if not self._write_parameter(parameter, target, report_status):
            return None
        if abs(target_norm - control_norm) <= VALUE_SCALING_LATCH_TOLERANCE:
            self._engaged[control_index] = True
        return _continuous_feedback(parameter, target, low, high)

    def _handle_quantized_control(
        self,
        control_index: int,
        parameter: DeviceParameter,
        low: float,
        high: float,
        steps: int,
        previous_cc,
        cc: int,
        control_norm: float,
        parameter_norm: float,
        report_status,
    ) -> ControlFeedback | None:
        current_index = _choice_index(parameter_norm, steps)
        if self._engaged[control_index]:
            target_index = _choice_index(control_norm, steps)
            if target_index == current_index:
                return None
            target = _choice_raw_value(low, high, target_index, steps)
            if not self._write_parameter(parameter, target, report_status):
                return None
            return _quantized_feedback(parameter, target_index)

        if previous_cc is None:
            if (
                abs(control_norm - parameter_norm)
                <= VALUE_SCALING_LATCH_TOLERANCE
            ):
                self._engaged[control_index] = True
            return None

        previous_norm = max(
            0.0, min(1.0, previous_cc / float(MIDI_CC_MAX))
        )
        delta = control_norm - previous_norm
        if delta == 0:
            return None
        target_norm = _value_scaling_norm(
            parameter_norm, previous_norm, delta
        )
        target_index = _choice_index(target_norm, steps)
        effective_norm = _choice_normalized(target_index, steps)
        if (
            abs(effective_norm - control_norm)
            <= VALUE_SCALING_LATCH_TOLERANCE
        ):
            self._engaged[control_index] = True
        if target_index == current_index:
            return None
        target = _choice_raw_value(low, high, target_index, steps)
        if not self._write_parameter(parameter, target, report_status):
            return None
        return _quantized_feedback(parameter, target_index)

    def current_bank(
        self,
        track_mode: TrackMode,
        active_selection,
        selected_device_only: bool = False,
    ) -> DeviceParameterBank | None:
        self.refresh_context(
            track_mode, active_selection, selected_device_only
        )
        if not self._banks:
            return None
        return self._bank_info()

    def _context_key_for(self, track, device):
        if device is None:
            return None
        return (_object_identity(track), _object_identity(device))

    def _remembered_bank(self, key, bank_count: int) -> int:
        if key is None or bank_count <= 0:
            return 0
        stored = self._bank_by_context.get(key, 0)
        try:
            stored = int(stored)
        except (TypeError, ValueError):
            stored = 0
        return max(0, min(bank_count - 1, stored))

    def _clamp_bank(self) -> None:
        count = len(self._banks)
        if count <= 0:
            self._bank_index = 0
            return
        self._bank_index = max(0, min(count - 1, self._bank_index))

    def _store_bank(self) -> None:
        if self._context_key is not None and self._banks:
            self._bank_by_context[self._context_key] = self._bank_index

    def _bank_info(self) -> DeviceParameterBank:
        bank = self._banks[self._bank_index]
        labels = []
        for parameter in bank.parameters:
            if parameter is None:
                labels.append("")
            else:
                labels.append(_parameter_display_name(parameter))
        return DeviceParameterBank(
            number=self._bank_index + 1,
            count=len(self._banks),
            name=bank.name,
            labels=tuple(labels),
        )

    def _parameter_for_control(self, control_index: int):
        if not 0 <= self._bank_index < len(self._banks):
            return None
        bank = self._banks[self._bank_index]
        if not 0 <= control_index < len(bank.parameters):
            return None
        return bank.parameters[control_index]

    def _write_parameter(
        self, parameter: DeviceParameter, value: float, report_status
    ) -> bool:
        written = safe_bool(
            self._backend.set_device_parameter,
            self._device,
            parameter.index,
            value,
        )
        if not written:
            report_status(PARAMETER_WRITE_FAILED_MESSAGE)
        return written


def _value_scaling_norm(
    parameter_norm: float, previous_norm: float, delta: float
) -> float:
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


def _parameter_range(parameter: DeviceParameter) -> tuple[float, float]:
    low = min(parameter.min, parameter.max)
    high = max(parameter.min, parameter.max)
    return low, high


def _normalize_value(value: float, low: float, high: float) -> float:
    span = high - low
    if span <= 0:
        return 0.0
    return max(0.0, min(1.0, (value - low) / span))


def _parameter_display_code(value: float, low: float, high: float) -> int:
    return int(round(_normalize_value(value, low, high) * MIDI_CC_MAX))


def _cc_to_parameter_value(cc: int, low: float, high: float) -> float:
    return low + (cc / float(MIDI_CC_MAX)) * (high - low)
