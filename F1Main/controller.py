"""Pure-Python F1 Sequencer controller."""

from dataclasses import dataclass

from .backend import TrackMode
from .control_map import BUTTON_NAMES, PAD_COUNT
from .events import (
    ButtonPress,
    EncoderDelta,
    FaderValue,
    KnobValue,
    PadPress,
    PadRelease,
    Refresh,
)
from .feedback import LedState, NullSurfaceOutput, PadColour

PAD_VELOCITY = 100
MELODIC_BASE_NOTE = 60
DRUM_PAD_BASE_NOTE = 36
MISSING_BRIDGE_MESSAGE = (
    "F1Main: F1Bridge control surface not found; pad audition will be silent"
)


@dataclass(frozen=True)
class ActiveSelection:
    notes: tuple[int, ...]
    pad_index: int
    display_code: int | None


class SequencerController:
    def __init__(self, backend, bridge=None, surface=None, log_message=None):
        self._backend = backend
        self._bridge = bridge
        self._surface = surface if surface is not None else NullSurfaceOutput()
        self._log_message = log_message if log_message is not None else (lambda message: None)
        self._track_mode = TrackMode.NONE
        self._active_selection = None
        self._display_value = None
        self._status_message = None
        self._pad_colours = [PadColour.OFF] * PAD_COUNT
        self._button_leds = {name: LedState.OFF for name in BUTTON_NAMES}
        self._held_pads = {}
        self._refresh_state()
        if self._bridge is None:
            self._report_missing_bridge(log=True)

    @property
    def track_mode(self) -> TrackMode:
        return self._track_mode

    @property
    def active_selection(self):
        return self._active_selection

    @property
    def bridge_available(self) -> bool:
        return self._bridge is not None

    @property
    def display_value(self):
        return self._display_value

    @property
    def status_message(self):
        return self._status_message

    def pad_colour(self, index: int) -> PadColour:
        return self._pad_colours[index]

    def button_led(self, button_name: str) -> LedState:
        return self._button_leds[button_name]

    def set_bridge(self, bridge) -> None:
        self._bridge = bridge
        if bridge is None:
            self._report_missing_bridge(log=True)

    def release_all(self) -> None:
        held = self._held_pads
        self._held_pads = {}
        if self._bridge is None:
            return
        for notes in held.values():
            for note in notes:
                self._bridge.send_note_off(note, channel=0)

    def handle(self, event) -> None:
        if isinstance(event, PadPress):
            self._on_pad_press(event.index)
        elif isinstance(event, PadRelease):
            self._on_pad_release(event.index)
        elif isinstance(event, ButtonPress):
            self._on_button_press(event.name)
        elif isinstance(event, EncoderDelta):
            self._on_encoder_turn(event.delta)
        elif isinstance(event, KnobValue):
            self._on_knob_value(event.index, event.value)
        elif isinstance(event, FaderValue):
            self._on_fader_value(event.index, event.value)
        elif isinstance(event, Refresh):
            self._refresh_state()

    def _refresh_state(self) -> None:
        self._track_mode = self._backend.selected_track_mode()
        self._active_selection = self._default_selection(self._track_mode)
        self._render_pads()
        self._render_button_leds()

    def _default_selection(self, track_mode: TrackMode):
        if track_mode is TrackMode.DRUM:
            notes = self._backend.drum_pad_notes()
            if not notes:
                return None
            note = min(notes)
            pad_index = min(max(note - DRUM_PAD_BASE_NOTE, 0), PAD_COUNT - 1)
            return ActiveSelection(
                notes=(note,),
                pad_index=pad_index,
                display_code=pad_index + 1,
            )
        if track_mode is TrackMode.MELODIC:
            root = self._backend.song_root_note() % 12
            return ActiveSelection(
                notes=(MELODIC_BASE_NOTE + root,),
                pad_index=0,
                display_code=1,
            )
        return None

    def _render_pads(self) -> None:
        for index in range(PAD_COUNT):
            if self._active_selection is None:
                colour = PadColour.OFF
            elif index == self._active_selection.pad_index:
                colour = PadColour.BRIGHT_GREEN
            else:
                colour = PadColour.DIM_BLUE
            self._pad_colours[index] = colour
            self._surface.set_pad_colour(index, colour)

    def _render_button_leds(self) -> None:
        for name in BUTTON_NAMES:
            state = self._button_leds[name]
            self._surface.set_button_led(name, state)

    def _on_pad_press(self, index: int) -> None:
        if not 0 <= index < PAD_COUNT:
            return
        selection = self._active_selection
        if selection is None:
            return
        if index in self._held_pads:
            return
        if self._bridge is None:
            self._report_missing_bridge(log=False)
        else:
            for note in selection.notes:
                self._bridge.send_note_on(note, velocity=PAD_VELOCITY, channel=0)
            self._held_pads[index] = selection.notes
        self._show_display(selection.display_code)

    def _on_pad_release(self, index: int) -> None:
        notes = self._held_pads.pop(index, None)
        if notes is None or self._bridge is None:
            return
        for note in notes:
            self._bridge.send_note_off(note, channel=0)

    def _on_button_press(self, name: str) -> None:
        # Button behaviours belong to later tickets; safe no-op placeholder.
        return

    def _on_encoder_turn(self, delta: int) -> None:
        return

    def _on_knob_value(self, index: int, value: int) -> None:
        return

    def _on_fader_value(self, index: int, value: int) -> None:
        return

    def _show_display(self, value) -> None:
        self._display_value = value
        self._surface.show_display(value)

    def _report_missing_bridge(self, log: bool) -> None:
        self._status_message = MISSING_BRIDGE_MESSAGE
        if log:
            self._log_message(MISSING_BRIDGE_MESSAGE)
        self._surface.show_status(MISSING_BRIDGE_MESSAGE)
