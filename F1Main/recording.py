"""Recording session and record-quantization state for Select mode."""

from .backend import ClipKind, RecordQuantization, TrackMode
from .safety import safe_bool, safe_call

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
    "F1Main: record requires a selected MIDI track clip slot"
)
RECORD_FAILED_MESSAGE = "F1Main: failed to update Live recording state"
RECORD_STEPS_MODE_MESSAGE = "F1Main: record is only available in Select mode"


class RecordingSession:
    def __init__(self, backend):
        self._backend = backend
        self._recording = False
        self._quantization = DEFAULT_RECORD_QUANTIZATION
        self._previous_quantization = None
        self._context_track = None
        self._context_slot = None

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
        if previous is None:
            report_status(RECORD_FAILED_MESSAGE)
            return False
        if not safe_bool(self._backend.set_selected_track_armed, True):
            report_status(RECORD_FAILED_MESSAGE)
            return False
        if not self._write_quantization(self._quantization):
            report_status(RECORD_FAILED_MESSAGE)
            return False
        if not safe_bool(self._backend.set_song_session_record, True):
            self._write_quantization(previous)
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
            safe_bool(self._backend.set_song_session_record, False)
            self._write_quantization(previous)
            report_status(RECORD_FAILED_MESSAGE)
            return False
        self._recording = True
        self._previous_quantization = previous
        self._context_track = track
        self._context_slot = slot
        return True

    def stop(self, report_status) -> bool:
        if not self._recording:
            return False
        previous = self._previous_quantization
        self._recording = False
        self._previous_quantization = None
        self._context_track = None
        self._context_slot = None
        session_ok = safe_bool(self._backend.set_song_session_record, False)
        quant_ok = self._write_quantization(previous)
        if not (session_ok and quant_ok):
            report_status(RECORD_FAILED_MESSAGE)
        return True

    def handle_context_change(self, report_status) -> bool:
        if not self._recording:
            return False
        track = safe_call(self._backend.selected_track)
        slot = safe_call(self._backend.selected_clip_slot)
        if track != self._context_track or slot != self._context_slot:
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
