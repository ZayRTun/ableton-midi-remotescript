"""Recording session and record-quantization state for F1HidMain.

Ported from ``F1Main/recording.py`` for parity: CAPTURE begins a recording
session by remembering the previous Live quantization and track arm state,
applying the F1 quantization choice, arming the selected track, enabling
``Song.session_record`` and starting recording in the selected clip slot;
stopping or a context change restores the remembered arm/quantization state.
QUANT cycles the F1 recording-quantization choice and applies it to Live
while recording. Status messages use the ``F1HidMain:`` error prefix.
"""

from .backend import ClipKind, RecordQuantization, TrackMode
from .safety import safe_bool, safe_call


def _same_live_object(first, second) -> bool:
    if first is None or second is None:
        return False
    if first is second:
        return True
    for obj in (first, second):
        ptr = getattr(obj, "_live_ptr", None)
        if ptr is not None:
            try:
                first_ptr = getattr(first, "_live_ptr", None)
                second_ptr = getattr(second, "_live_ptr", None)
                return (
                    first_ptr is not None
                    and second_ptr is not None
                    and int(first_ptr) == int(second_ptr)
                )
            except (TypeError, ValueError):
                return False
    return False

DEFAULT_RECORD_QUANTIZATION = RecordQuantization.SIXTEENTH
RECORD_QUANTIZATION_CYCLE = (
    RecordQuantization.OFF,
    RecordQuantization.QUARTER,
    RecordQuantization.EIGHTH,
    RecordQuantization.EIGHTH_TRIPLET,
    RecordQuantization.SIXTEENTH,
    RecordQuantization.SIXTEENTH_TRIPLET,
    RecordQuantization.THIRTY_SECOND,
)
# Display codes flashed on QUANT press; values >= 100 show a dot on the F1.
RECORD_QUANTIZATION_DISPLAY_CODES = {
    RecordQuantization.OFF: 0,
    RecordQuantization.QUARTER: 4,
    RecordQuantization.EIGHTH: 8,
    RecordQuantization.EIGHTH_TRIPLET: 108,
    RecordQuantization.SIXTEENTH: 16,
    RecordQuantization.SIXTEENTH_TRIPLET: 116,
    RecordQuantization.THIRTY_SECOND: 32,
}
RECORD_UNAVAILABLE_MESSAGE = (
    "F1HidMain: record requires a selected MIDI track clip slot"
)
RECORD_FAILED_MESSAGE = "F1HidMain: failed to update Live recording state"
RECORD_STEPS_MODE_MESSAGE = "F1HidMain: record is only available in Select mode"


class RecordingSession:
    def __init__(self, backend, log_message=None):
        self._backend = backend
        self._log_message = (
            log_message if log_message is not None else (lambda message: None)
        )
        self._recording = False
        self._quantization = DEFAULT_RECORD_QUANTIZATION
        self._previous_quantization = None
        self._context_track = None
        self._context_slot = None
        self._previous_armed = None

    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def quantization(self) -> RecordQuantization:
        return self._quantization

    def begin(
        self,
        track_mode: TrackMode,
        clip_state,
        report_status,
        record_length=None,
    ) -> bool:
        if track_mode is TrackMode.NONE or clip_state.kind not in (
            ClipKind.EMPTY,
            ClipKind.MIDI,
        ):
            report_status(RECORD_UNAVAILABLE_MESSAGE)
            return False
        track = safe_call(self._backend.selected_track)
        slot = safe_call(self._backend.selected_clip_slot)
        if track is None or slot is None:
            report_status(RECORD_UNAVAILABLE_MESSAGE)
            return False
        previous = safe_call(self._backend.song_recording_quantization)
        quantization_applied = False
        if previous is None:
            self._log_message(
                "F1HidMain: records: quantization read unavailable; "
                "using current quantization"
            )
        elif not self._write_quantization(self._quantization):
            self._log_message(
                "F1HidMain: records: failed to apply quantization; "
                "using current quantization"
            )
            previous = None
        else:
            quantization_applied = True
        previous_armed = self._track_armed(track)
        if not self._set_track_armed(track, True):
            self._log_message(
                "F1HidMain: records: failed to arm selected track"
            )
            if quantization_applied:
                self._write_quantization(previous)
            report_status(RECORD_FAILED_MESSAGE)
            return False
        if not safe_bool(self._backend.set_song_session_record, True):
            self._log_message(
                "F1HidMain: records: failed to enable Song.session_record"
            )
            if quantization_applied:
                self._write_quantization(previous)
            self._set_track_armed(track, previous_armed)
            report_status(RECORD_FAILED_MESSAGE)
            return False
        if record_length is None:
            started = safe_bool(
                self._backend.start_recording_into_selected_slot
            )
        else:
            started = safe_bool(
                self._backend.start_recording_into_selected_slot,
                record_length,
            )
        if not started:
            self._log_message(
                "F1HidMain: records: clip slot fire failed for selected slot"
            )
            safe_bool(self._backend.set_song_session_record, False)
            if quantization_applied:
                self._write_quantization(previous)
            self._set_track_armed(track, previous_armed)
            report_status(RECORD_FAILED_MESSAGE)
            return False
        self._recording = True
        self._previous_quantization = previous
        self._context_track = track
        self._context_slot = slot
        self._previous_armed = previous_armed
        return True

    def stop(self, report_status) -> bool:
        if not self._recording:
            return False
        previous = self._previous_quantization
        previous_armed = self._previous_armed
        context_track = self._context_track
        self._recording = False
        self._previous_quantization = None
        self._previous_armed = None
        self._context_track = None
        self._context_slot = None
        session_ok = safe_bool(self._backend.set_song_session_record, False)
        quant_ok = self._write_quantization(previous)
        arm_ok = True
        if previous_armed is False:
            arm_ok = self._set_track_armed(context_track, False)
        if not (session_ok and quant_ok and arm_ok):
            report_status(RECORD_FAILED_MESSAGE)
        return True

    def _track_armed(self, track) -> bool:
        setter = getattr(self._backend, "track_armed", None)
        if callable(setter):
            return safe_bool(setter, track)
        return safe_bool(self._backend.selected_track_armed)

    def _set_track_armed(self, track, armed: bool) -> bool:
        setter = getattr(self._backend, "set_track_armed_for", None)
        if callable(setter):
            return safe_bool(setter, track, bool(armed))
        return safe_bool(self._backend.set_selected_track_armed, bool(armed))

    def handle_context_change(self, report_status) -> bool:
        if not self._recording:
            return False
        track = safe_call(self._backend.selected_track)
        slot = safe_call(self._backend.selected_clip_slot)
        if not (
            _same_live_object(track, self._context_track)
            and _same_live_object(slot, self._context_slot)
        ):
            return self.stop(report_status)
        return False

    def cycle_quantization(self, show_display, report_status) -> None:
        index = RECORD_QUANTIZATION_CYCLE.index(self._quantization)
        self._quantization = RECORD_QUANTIZATION_CYCLE[
            (index + 1) % len(RECORD_QUANTIZATION_CYCLE)
        ]
        show_display(RECORD_QUANTIZATION_DISPLAY_CODES[self._quantization])
        if self._recording:
            if not self._write_quantization(self._quantization):
                report_status(RECORD_FAILED_MESSAGE)

    def _write_quantization(self, quantization) -> bool:
        if quantization is None:
            return True
        return safe_bool(
            self._backend.set_song_recording_quantization, quantization
        )
