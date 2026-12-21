"""Context device parameters, banks, value scaling, and CC display feedback."""

from dataclasses import dataclass

from .backend import DeviceParameter, TrackMode
from .safety import safe_bool, safe_call

PARAMETER_BANK_SIZE = 8
KNOB_INDEX_COUNT = 4
CONTROL_COUNT = PARAMETER_BANK_SIZE
MIDI_CC_MAX = 127
VALUE_SCALING_LATCH_TOLERANCE_CC = 1.5
VALUE_SCALING_LATCH_TOLERANCE = VALUE_SCALING_LATCH_TOLERANCE_CC / MIDI_CC_MAX
PARAMETER_WRITE_FAILED_MESSAGE = "F1Main: failed to set device parameter"
NO_CONTEXT_DEVICE_MESSAGE = "F1Main: no context device parameter available"


@dataclass(frozen=True)
class DeviceParameterBank:
    """Snapshot of the current 8-control device bank for UI feedback."""

    number: int
    count: int
    labels: tuple[str, ...]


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


class DeviceControls:
    def __init__(self, backend):
        self._backend = backend
        self._track = None
        self._device = None
        self._parameters = ()
        self._context_key = None
        self._bank_by_context = {}
        self._bank_index = 0
        self._positions = [None] * CONTROL_COUNT
        self._engaged = [False] * CONTROL_COUNT

    @property
    def bank_number(self) -> int:
        return self._bank_index + 1 if self._parameters else 0

    @property
    def bank_count(self) -> int:
        return self._bank_count()

    def reset_value_scaling(self) -> None:
        self._engaged = [False] * CONTROL_COUNT

    def refresh_context(self, track_mode: TrackMode, active_selection) -> None:
        track = safe_call(self._backend.selected_track)
        if track_mode is TrackMode.DRUM:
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
        key = self._context_key_for(track, device)
        if key != self._context_key:
            self._context_key = key
            self.reset_value_scaling()
            self._bank_index = self._remembered_bank(key, len(parameters))
        elif len(parameters) != len(self._parameters):
            self._parameters = parameters
            previous = self._bank_index
            self._clamp_bank()
            self.reset_value_scaling()
            if self._bank_index != previous:
                self._store_bank()
        self._track = track
        self._device = device
        self._parameters = parameters

    def navigate_bank(
        self,
        track_mode: TrackMode,
        active_selection,
        delta: int,
        report_status,
    ) -> DeviceParameterBank | None:
        try:
            turn = int(delta)
        except (TypeError, ValueError):
            return None
        if turn == 0:
            return None
        self.refresh_context(track_mode, active_selection)
        if not self._parameters:
            report_status(NO_CONTEXT_DEVICE_MESSAGE)
            return None
        count = self._bank_count()
        direction = 1 if turn > 0 else -1
        previous = self._bank_index
        self._bank_index = (previous + direction) % count
        if self._bank_index != previous:
            self.reset_value_scaling()
            self._store_bank()
        return self._bank_info()

    def handle_knob(
        self, track_mode, active_selection, index: int, raw_value, report_status
    ) -> int | None:
        if not 0 <= index < KNOB_INDEX_COUNT:
            return None
        return self.handle_control(
            track_mode, active_selection, index, raw_value, report_status
        )

    def handle_fader(
        self, track_mode, active_selection, index: int, raw_value, report_status
    ) -> int | None:
        if not 0 <= index < KNOB_INDEX_COUNT:
            return None
        return self.handle_control(
            track_mode,
            active_selection,
            KNOB_INDEX_COUNT + index,
            raw_value,
            report_status,
        )

    def handle_control(
        self,
        track_mode: TrackMode,
        active_selection,
        control_index: int,
        raw_value,
        report_status,
    ) -> int | None:
        if not 0 <= control_index < CONTROL_COUNT:
            return None
        try:
            cc = int(raw_value)
        except (TypeError, ValueError):
            return None
        cc = max(0, min(MIDI_CC_MAX, cc))
        previous_cc = self._positions[control_index]
        self._positions[control_index] = cc
        self.refresh_context(track_mode, active_selection)
        parameter = self._parameter_for_control(control_index)
        if parameter is None:
            if not self._parameters:
                report_status(NO_CONTEXT_DEVICE_MESSAGE)
            return None
        low, high = _parameter_range(parameter)
        if high <= low:
            if not self._write_parameter(parameter, low, report_status):
                return None
            self._engaged[control_index] = True
            return 0

        if self._engaged[control_index]:
            target = _cc_to_parameter_value(cc, low, high)
            if not self._write_parameter(parameter, target, report_status):
                return None
            return _parameter_display_code(target, low, high)

        parameter_norm = _normalize_value(parameter.value, low, high)
        control_norm = cc / float(MIDI_CC_MAX)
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
        target_norm = max(0.0, min(1.0, target_norm))
        target = low + target_norm * (high - low)
        if not self._write_parameter(parameter, target, report_status):
            return None
        if abs(target_norm - control_norm) <= VALUE_SCALING_LATCH_TOLERANCE:
            self._engaged[control_index] = True
        return int(round(target_norm * MIDI_CC_MAX))

    def _context_key_for(self, track, device):
        if device is None:
            return None
        return (_object_identity(track), _object_identity(device))

    def _bank_count(self) -> int:
        if not self._parameters:
            return 0
        return (len(self._parameters) + PARAMETER_BANK_SIZE - 1) // PARAMETER_BANK_SIZE

    def _remembered_bank(self, key, parameter_count: int) -> int:
        count = (
            (parameter_count + PARAMETER_BANK_SIZE - 1) // PARAMETER_BANK_SIZE
            if parameter_count
            else 0
        )
        if key is None or count <= 0:
            return 0
        stored = self._bank_by_context.get(key, 0)
        try:
            stored = int(stored)
        except (TypeError, ValueError):
            stored = 0
        return max(0, min(count - 1, stored))

    def _clamp_bank(self) -> None:
        count = self._bank_count()
        if count <= 0:
            self._bank_index = 0
            return
        self._bank_index = max(0, min(count - 1, self._bank_index))

    def _store_bank(self) -> None:
        if self._context_key is not None and self._parameters:
            self._bank_by_context[self._context_key] = self._bank_index

    def _bank_info(self) -> DeviceParameterBank:
        start = self._bank_index * PARAMETER_BANK_SIZE
        end = min(start + PARAMETER_BANK_SIZE, len(self._parameters))
        labels = []
        for position in range(start, end):
            name = self._parameters[position].name.strip()
            labels.append(name or ("Parameter %d" % (position + 1)))
        return DeviceParameterBank(
            number=self._bank_index + 1,
            count=self._bank_count(),
            labels=tuple(labels),
        )

    def _parameter_for_control(self, control_index: int):
        if not self._parameters:
            return None
        parameter_index = (
            self._bank_index * PARAMETER_BANK_SIZE + control_index
        )
        if not 0 <= parameter_index < len(self._parameters):
            return None
        return self._parameters[parameter_index]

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
