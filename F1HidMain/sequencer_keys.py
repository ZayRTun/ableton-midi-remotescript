"""Sequencer Keys view (ticket 27 Melodic; ticket 28 Drum).

The 16 physical pads are mapped from the helper's canonical top-left
row-major hardware order to the musical Keys order (local pad 0 = bottom-left
= pad 1, ascending left-to-right then bottom-to-top). Feedback is rendered
back to the same hardware indices.

Melodic Keys uses the shared ``SequencerEngine`` for the scale catalog,
pending clip inheritance, chord formulas/inversion, window scrolling, octave
jumps and pad colours. Drum Keys uses the same engine for the cyclic
16-note drum window anchored at C1/MIDI 36, local pad numbers 1-16, empty
selectable pads, octave jumps and S3/S4+encoder page jumps. This module owns
the Keys-only gestures: TYPE tap/hold and the Scale/Key overlay, S1/S2 chord
modifiers, S3/S4 octave jumps, pad selection/audition with held-note
tracking, and encoder push audition.
"""

from .backend import ClipKind, TrackMode
from .feedback import LedState
from .safety import finite_float, safe_bool, safe_call
from .sequencer_state import (
    EMPTY_DRUM_PAD_MESSAGE,
    MISSING_BRIDGE_MESSAGE,
    NO_ACTIVE_SELECTION_MESSAGE,
    OVERLAY_ACTIVE_MESSAGE,
    OVERLAY_BLOCKED_BUTTONS,
    OVERLAY_ROOT_PAD_COUNT,
    PANIC_MESSAGE,
    ROOT_NAMES,
    ROOT_WRITE_FAILED_MESSAGE,
    TYPE_HOLD_SECONDS,
    TYPE_UNAVAILABLE_MESSAGE,
    PickerMode,
    SequencerEngine,
)

KEYS_DISPLAY = "KE"


def keys_pad_index(local_index):
    """Map a Keys local pad (0 = bottom-left) to the hardware index.

    The helper pads are top-left row-major (0 = top-left); the Keys window
    is bottom-up (pad 1 bottom-left, ascending left-to-right, bottom-to-top).
    The row flip is its own inverse.
    """
    row, column = divmod(int(local_index), 4)
    return (3 - row) * 4 + column


class KeysSubMode:
    """Melodic and Drum Keys view handler (tickets 27-28)."""

    __module__ = __name__

    def __init__(self, context, engine=None):
        self._context = context
        self._model = (
            engine if engine is not None else SequencerEngine(context)
        )
        self._overlay_active = False
        self._overlay_bank_index = None
        self._type_pressed_at = None
        self._type_hold_triggered = False
        self._held_pads = {}

    # -- observable state --------------------------------------------------

    @property
    def model(self):
        return self._model

    @property
    def overlay_active(self):
        return self._overlay_active

    @property
    def overlay_bank_index(self):
        return self._overlay_bank_index

    # -- lifecycle ---------------------------------------------------------

    def refresh(self):
        previous = self._model.active_selection
        self._model.refresh()
        self._after_model_refresh(previous)

    def tick(self):
        changed = False
        if self._model.poll_external_change():
            previous = self._model.active_selection
            self._model.refresh()
            self._after_model_refresh(previous)
            changed = True
        if self._update_type_hold():
            changed = True
        if changed:
            self._context.refresh_feedback()

    def release_holds(self):
        self._release_held_pads()
        self.cancel_type_gesture()
        self._model.clear_drum_page_display_override()

    def on_deactivated(self):
        self.release_holds()
        self._overlay_active = False
        self._overlay_bank_index = None

    def _after_model_refresh(self, previous_selection):
        if (
            self._overlay_active
            and self._model.track_mode is not TrackMode.MELODIC
        ):
            self._overlay_active = False
            self._overlay_bank_index = None
        elif self._overlay_active:
            self._sync_overlay_bank()
        if self._model.active_selection != previous_selection:
            self._release_held_pads()

    # -- input: pads -------------------------------------------------------

    def handle_pad_press(self, hardware_index, modifier):
        if modifier is not None:
            if modifier == "TYPE":
                self.cancel_type_gesture()
            return False
        if not 0 <= hardware_index < 16:
            return False
        local_index = keys_pad_index(hardware_index)
        if self._overlay_active:
            self._press_overlay_pad(local_index)
            return True
        if self._in_drum_keys():
            self._model.clear_drum_page_display_override()
        self._press_selection_pad(local_index)
        return True

    def handle_pad_release(self, hardware_index):
        if self._overlay_active:
            return
        if not 0 <= hardware_index < 16:
            return
        local_index = keys_pad_index(hardware_index)
        notes = self._held_pads.pop(local_index, None)
        if notes and self._model.bridge_available():
            for note in notes:
                self._model.send_note_off(note)

    def _press_selection_pad(self, local_index):
        if local_index in self._held_pads:
            return
        selection = self._model.selection_at(local_index)
        if selection is None:
            self._context.report_error(NO_ACTIVE_SELECTION_MESSAGE)
            return
        if self._in_drum_keys() and not selection.notes:
            self._context.report_error(EMPTY_DRUM_PAD_MESSAGE)
            return
        self._release_held_pads()
        self._model.set_selection(selection)
        self._context.refresh_feedback()
        if selection.display_code is not None:
            self._context.display.show(selection.display_code)
        if self._in_drum_keys():
            self._context.show_info(
                "F1: %s — local pad %d"
                % (
                    self._model.selection_label(selection),
                    int(selection.pad_index) + 1,
                )
            )
        else:
            self._context.show_info(
                "F1: %s — %s"
                % (
                    self._model.selection_label(selection),
                    self._model.scale_summary(),
                )
            )
        if not self._model.bridge_available():
            self._context.report_error(MISSING_BRIDGE_MESSAGE)
            return
        sent = []
        for note in selection.notes:
            if not self._model.send_note_on(note):
                break
            sent.append(note)
        if len(sent) == len(selection.notes):
            self._held_pads[local_index] = selection.notes
            return
        for note in sent:
            self._model.send_note_off(note)
        self._context.report_error(MISSING_BRIDGE_MESSAGE)

    def _release_held_pads(self):
        if not self._held_pads:
            return
        held = self._held_pads
        self._held_pads = {}
        if not self._model.bridge_available():
            return
        for notes in held.values():
            for note in notes:
                self._model.send_note_off(note)

    # -- input: buttons ----------------------------------------------------

    def handle_button_press(self, name, action, modifier):
        if name == "TYPE":
            if modifier is None:
                self._start_type_hold()
            return True
        if self._type_pressed_at is not None:
            self.cancel_type_gesture()
        if self._in_drum_keys() and name in ("ENCODER_PUSH", "BROWSE"):
            self._model.clear_drum_page_display_override()
        return False

    def handle_button_action(self, action, name, modifier):
        if name == "TYPE":
            self._resolve_type_release()
            return True
        if name == "ENCODER_PUSH" and (
            modifier == "TYPE" or self._type_pressed_at is not None
        ):
            self._panic_release()
            return True
        if self._overlay_active:
            if name == "S3":
                if modifier is None:
                    self._switch_overlay_bank(-1)
                return True
            if name == "S4":
                if modifier is None:
                    self._switch_overlay_bank(1)
                return True
            if name in OVERLAY_BLOCKED_BUTTONS:
                self._context.report_error(OVERLAY_ACTIVE_MESSAGE)
                return True
            return True
        if modifier is not None:
            return True
        if self._in_drum_keys() and name in ("S1", "S2"):
            # S1/S2 are reserved in Drum Keys (no chord formula/inversion).
            return True
        if name == "S1":
            previous = self._model.active_selection
            self._model.cycle_chord_formula()
            if self._model.active_selection != previous:
                self._release_held_pads()
            self._context.refresh_feedback()
            return True
        if name == "S2":
            previous = self._model.active_selection
            self._model.cycle_chord_inversion()
            if self._model.active_selection != previous:
                self._release_held_pads()
            self._context.refresh_feedback()
            return True
        if name == "S3":
            self._octave_jump(-1)
            return True
        if name == "S4":
            self._octave_jump(1)
            return True
        if name == "ENCODER_PUSH":
            self._audition_selection()
            return True
        return False

    def handle_button_release(self, name, action):
        if name == "TYPE":
            self._discard_type_gesture()

            return
        if name != "TYPE" and self._type_pressed_at is not None:
            self.cancel_type_gesture()

    def _octave_jump(self, direction):
        previous = self._model.active_selection
        after = self._model.select_octave(direction)
        if after is not None and after != previous:
            self._release_held_pads()
        self._context.refresh_feedback()
        return after

    # -- input: encoder ----------------------------------------------------

    def handle_encoder(self, delta, modifier):
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return True
        if modifier == "TYPE":
            self.cancel_type_gesture()
        if self._overlay_active:
            if modifier is not None:
                return True
            self._overlay_encoder_turn(delta)
            return True
        if self._in_drum_keys():
            if delta == 0:
                return True
            if self._drum_page_modifier_active(modifier):
                previous = self._model.active_selection
                selection = self._model.jump_drum_page(delta)
                if selection is not None and selection != previous:
                    self._release_held_pads()
                self._context.refresh_feedback()
                return True
        if modifier is not None:
            return True
        if delta == 0:
            return True
        previous = self._model.active_selection
        selection = self._model.cycle_selection(delta)
        if selection is not None and selection != previous:
            self._release_held_pads()
        self._context.refresh_feedback()
        return True

    def _drum_page_modifier_active(self, modifier):
        if modifier is not None:
            return modifier in ("S3", "S4")
        getter = getattr(self._context, "held_buttons", None)
        if not callable(getter):
            return False
        try:
            held = getter() or frozenset()
        except Exception:
            return False
        return "S3" in held or "S4" in held

    def _in_drum_keys(self):
        return self._model.track_mode is TrackMode.DRUM

    # -- TYPE tap/hold and Scale/Key overlay -------------------------------

    def _now(self):
        return finite_float(safe_call(self._context.clock, default=0.0), 0.0)

    def _in_melodic_keys(self):
        return self._model.track_mode is TrackMode.MELODIC

    def _start_type_hold(self):
        if self._type_pressed_at is not None:
            return
        if self._overlay_active or self._in_melodic_keys():
            self._type_pressed_at = self._now()
            self._type_hold_triggered = False
            return
        self._context.report_error(TYPE_UNAVAILABLE_MESSAGE)

    def cancel_type_gesture(self):
        self._type_pressed_at = None
        self._type_hold_triggered = False

    _discard_type_gesture = cancel_type_gesture

    def _update_type_hold(self):
        if self._type_pressed_at is None or self._type_hold_triggered:
            return False
        if self._now() < self._type_pressed_at + TYPE_HOLD_SECONDS:
            return False
        self._type_hold_triggered = True
        if self._overlay_active:
            return False
        if self._in_melodic_keys():
            self._enter_overlay()
            return True
        self._context.report_error(TYPE_UNAVAILABLE_MESSAGE)
        return False

    def _resolve_type_release(self):
        if self._type_pressed_at is None:
            return
        self._update_type_hold()
        hold_triggered = self._type_hold_triggered
        self.cancel_type_gesture()
        if hold_triggered:
            return
        if self._overlay_active:
            self._exit_overlay()
        elif self._in_melodic_keys():
            self._toggle_picker()
        else:
            self._context.report_error(TYPE_UNAVAILABLE_MESSAGE)

    def _toggle_picker(self):
        previous = self._model.active_selection
        self._model.toggle_picker_mode()
        if self._model.active_selection != previous:
            self._release_held_pads()
        selection = self._model.active_selection
        if selection is not None and selection.display_code is not None:
            self._context.display.show(selection.display_code)
        self._context.refresh_feedback()

    def _enter_overlay(self):
        if self._overlay_active or not self._in_melodic_keys():
            return
        self._release_held_pads()
        self._overlay_active = True
        self._sync_overlay_bank()
        self._context.refresh_feedback()
        code = self._model.current_scale_code()
        if code is not None:
            self._context.display.show(code)
        self._context.show_info(
            "F1: Scale/Key overlay — %s (tap TYPE to exit)"
            % self._model.scale_summary()
        )

    def _exit_overlay(self):
        if not self._overlay_active:
            return
        self._overlay_active = False
        self._overlay_bank_index = None
        self._context.refresh_feedback()
        picker = (
            "Chords"
            if self._model.picker_mode is PickerMode.CHORDS
            else "Notes"
        )
        self._context.show_info(
            "F1: %s picker — %s" % (picker, self._model.scale_summary())
        )

    def _sync_overlay_bank(self):
        self._overlay_bank_index = self._model.active_bank_index()

    def _press_overlay_pad(self, local_index):
        if not 0 <= local_index < OVERLAY_ROOT_PAD_COUNT:
            return
        root_name = ROOT_NAMES[local_index % 12]
        if local_index == self._model.current_root_pitch_class():
            self._context.display.show(local_index + 1)
            self._context.show_info(
                "F1: Root %s (%d) already active"
                % (root_name, local_index + 1)
            )
            return
        if self._model.clip_kind is ClipKind.MIDI:
            if not safe_bool(
                self._context.backend.set_selected_clip_root_note,
                local_index,
            ):
                self._context.report_error(ROOT_WRITE_FAILED_MESSAGE)
                return
            source = "clip"
        else:
            self._model.set_pending_root(local_index)
            source = "pending clip"
        previous = self._model.active_selection
        self._model.refresh()
        self._after_model_refresh(previous)
        self._context.refresh_feedback()
        self._context.display.show(local_index + 1)
        self._context.show_info(
            "F1: Root %s (%d) — %s"
            % (root_name, local_index + 1, source)
        )

    def _overlay_encoder_turn(self, delta):
        if delta == 0:
            return
        catalog = self._model.scale_catalog
        if catalog is None:
            return
        bank_index = self._overlay_bank_index
        if bank_index is None:
            self._sync_overlay_bank()
            bank_index = self._overlay_bank_index
        target = catalog.next_scale(
            bank_index, self._model.scale_name, delta
        )
        if target is None:
            return
        self._apply_overlay_scale(target)

    def _switch_overlay_bank(self, delta):
        catalog = self._model.scale_catalog
        if catalog is None:
            return
        current = self._overlay_bank_index
        if current is None:
            current = catalog.active_bank_index(self._model.scale_name)
        target_bank = catalog.next_nonempty_bank(current, delta)
        if target_bank is None:
            return
        first = catalog.first_in_bank(target_bank)
        if first is None:
            return
        self._apply_overlay_scale(first)

    def _apply_overlay_scale(self, scale):
        previous = self._model.active_selection
        self._model.select_scale(scale)
        if self._overlay_active:
            self._sync_overlay_bank()
        if self._model.active_selection != previous:
            self._release_held_pads()
        self._context.refresh_feedback()

    # -- audition ----------------------------------------------------------

    def _audition_selection(self):
        selection = self._model.active_selection
        if selection is None:
            self._context.report_error(NO_ACTIVE_SELECTION_MESSAGE)
            return
        self._model.audition_selection(selection)

    def _panic_release(self):
        self.cancel_type_gesture()
        self._release_held_pads()
        self._context.show_info(PANIC_MESSAGE)

    # -- feedback ----------------------------------------------------------

    def render_pads(self, surface):
        active_root = self._model.current_root_pitch_class()
        for local_index in range(16):
            hardware_index = keys_pad_index(local_index)
            if self._overlay_active:
                colour = self._model.overlay_pad_colour(
                    local_index, active_root
                )
            else:
                colour = self._model.pad_colour(local_index)
            surface.set_pad_colour(hardware_index, colour)

    def render_bottom_leds(self, surface):
        state = LedState.OFF
        if (
            self._model.scale is not None
            and self._model.current_chord_formula() is not None
            and self._model.current_chord_formula().extended
        ):
            state = LedState.BRIGHT
        surface.set_bottom_leds(1, state, state)
        for index in (2, 3, 4):
            surface.set_bottom_leds(index, LedState.OFF, LedState.OFF)

    def button_led_state(self, name):
        if name == "TYPE":
            if self._overlay_active:
                return LedState.DIM
            if (
                self._model.track_mode is TrackMode.MELODIC
                and self._model.picker_mode is PickerMode.CHORDS
            ):
                return LedState.BRIGHT
            return LedState.OFF
        if name in ("BROWSE", "SIZE"):
            return LedState.OFF
        return None

    def display_idle_value(self):
        if self._overlay_active:
            return self._model.current_root_pitch_class() + 1
        if self._in_drum_keys():
            override = self._model.drum_page_display_override
            if override is not None:
                return override
        selection = self._model.active_selection
        if selection is not None and selection.display_code is not None:
            return selection.display_code
        code = self._model.current_scale_code()
        return code if code is not None else None
