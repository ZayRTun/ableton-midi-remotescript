"""Device parameter banks, context device selection, and CC pickup."""

from .backend import DeviceParameter, TrackMode
from .safety import safe_bool, safe_call

PARAMETER_BANK_SIZE = 8
KNOB_INDEX_COUNT = 4
CONTROL_COUNT = PARAMETER_BANK_SIZE
PICKUP_CATCH_THRESHOLD_CC = 1.0
MIDI_CC_MAX = 127
PARAMETER_WRITE_FAILED_MESSAGE = "F1Main: failed to set device parameter"
NO_CONTEXT_DEVICE_MESSAGE = "F1Main: no context device parameter available"
NO_BANK_MESSAGE = "F1Main: no device parameter banks available"


class DeviceControls:
    def __init__(self, backend):
        self._backend = backend
        self._track = None
        self._device = None
        self._parameters = ()
        self._bank_index = 0
        self._positions = [None] * CONTROL_COUNT
        self._latched = [False] * CONTROL_COUNT

    @property
    def bank_count(self) -> int:
        if self._device is None:
            return 0
        parameter_count = len(self._parameters)
        if parameter_count <= 0:
            return 0
        return (
            parameter_count + PARAMETER_BANK_SIZE - 1
        ) // PARAMETER_BANK_SIZE

    @property
    def bank_number(self) -> int:
        if self.bank_count <= 0:
            return 0
        return self._bank_index + 1

    def reset_pickup(self) -> None:
        self._latched = [False] * CONTROL_COUNT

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
        if track != self._track or device != self._device:
            self._bank_index = 0
            self.reset_pickup()
        self._track = track
        self._device = device
        self._parameters = parameters
        bank_count = self.bank_count
        if self._bank_index >= bank_count:
            self._bank_index = max(0, bank_count - 1)
            self.reset_pickup()

    def change_bank(
        self,
        delta: int,
        track_mode: TrackMode,
        active_selection,
        show_display,
        report_status,
    ) -> None:
        self.refresh_context(track_mode, active_selection)
        bank_count = self.bank_count
        if bank_count <= 1:
            report_status(NO_BANK_MESSAGE)
            return
        self._bank_index = (self._bank_index + delta) % bank_count
        self.reset_pickup()
        show_display(self._bank_index + 1)

    def handle_knob(
        self, track_mode, active_selection, index: int, raw_value, report_status
    ) -> None:
        if not 0 <= index < KNOB_INDEX_COUNT:
            return
        self.handle_control(
            track_mode, active_selection, index, raw_value, report_status
        )

    def handle_fader(
        self, track_mode, active_selection, index: int, raw_value, report_status
    ) -> None:
        if not 0 <= index < KNOB_INDEX_COUNT:
            return
        self.handle_control(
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
    ) -> None:
        if not 0 <= control_index < CONTROL_COUNT:
            return
        try:
            cc = int(raw_value)
        except (TypeError, ValueError):
            return
        cc = max(0, min(MIDI_CC_MAX, cc))
        previous_cc = self._positions[control_index]
        self._positions[control_index] = cc
        self.refresh_context(track_mode, active_selection)
        parameter = self._parameter_for_control(control_index)
        if parameter is None:
            report_status(NO_CONTEXT_DEVICE_MESSAGE)
            return
        low, high = _parameter_range(parameter)
        if high <= low:
            self._latched[control_index] = True
            self._write_parameter(parameter, low, report_status)
            return
        if not self._latched[control_index]:
            target_cc = _parameter_position_cc(parameter, low, high)
            if not _control_catches(
                previous_cc, cc, target_cc, PICKUP_CATCH_THRESHOLD_CC
            ):
                return
            self._latched[control_index] = True
            return
        self._write_parameter(
            parameter,
            _cc_to_parameter_value(cc, low, high),
            report_status,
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
    ) -> None:
        written = safe_bool(
            self._backend.set_device_parameter,
            self._device,
            parameter.index,
            value,
        )
        if not written:
            report_status(PARAMETER_WRITE_FAILED_MESSAGE)


def _parameter_range(parameter: DeviceParameter) -> tuple[float, float]:
    low = min(parameter.min, parameter.max)
    high = max(parameter.min, parameter.max)
    return low, high


def _parameter_position_cc(
    parameter: DeviceParameter, low: float, high: float
) -> float:
    span = high - low
    if span <= 0:
        return 0.0
    normalized = (parameter.value - low) / span
    normalized = max(0.0, min(1.0, normalized))
    return normalized * MIDI_CC_MAX


def _control_catches(
    previous_cc, cc: int, target_cc: float, threshold: float
) -> bool:
    if abs(cc - target_cc) <= threshold:
        return True
    if previous_cc is None or previous_cc == cc:
        return False
    low = min(previous_cc, cc)
    high = max(previous_cc, cc)
    return low <= target_cc <= high


def _cc_to_parameter_value(cc: int, low: float, high: float) -> float:
    return low + (cc / float(MIDI_CC_MAX)) * (high - low)
