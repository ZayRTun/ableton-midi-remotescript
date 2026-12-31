"""Sequencer Keys view (Melodic and Drum).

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

Chords-layer Strum scheduling rides the existing controller ticks: due
note-on deadlines are drained by ``KeysSubMode.tick`` (the controller's
50 ms poll tick) and by ``KeysSubMode.tick_note_activity`` (the ~16 ms
fast Keys path), so production and FakeClock event-seam tests observe the
stagger with no extra timer machinery. STRM 0 bypasses the scheduler
entirely. Note-offs are always sent immediately; pending scheduled note-ons
are canceled on pad release and by ``release_holds`` (mode/layer/SHIFT/panic
paths), releasing already-fired notes so no late or stuck notes sound.
"""

import math
from dataclasses import dataclass

from .backend import STEP_BEATS, ClipKind, TrackMode
from .feedback import LedState, PadColour, overlay_owns_pads
from .humanization import strum_schedule
from .playback import ClipPlaybackTracker, clip_relative_position
from .safety import (
    finite_float,
    safe_bool,
    safe_call,
    safe_float,
)
from .sequencer_state import (
    EMPTY_DRUM_PAD_MESSAGE,
    MISSING_BRIDGE_MESSAGE,
    NO_ACTIVE_SELECTION_MESSAGE,
    OVERLAY_ACTIVE_MESSAGE,
    OVERLAY_BLOCKED_BUTTONS,
    OVERLAY_CHORD_SET_PAD,
    OVERLAY_OCTAVE_SPREAD_PAD,
    OVERLAY_ROOTLESS_PAD,
    OVERLAY_ROOT_PAD_COUNT,
    ROOT_NAMES,
    ROOT_WRITE_FAILED_MESSAGE,
    STEP_AUDITION_DURATION,
    TYPE_HOLD_SECONDS,
    TYPE_UNAVAILABLE_MESSAGE,
    PickerMode,
    SequencerEngine,
)

KEYS_DISPLAY = "KE"
NOTE_FLASH_SECONDS = 0.05
FLASH_LOOKAHEAD_SECONDS = 0.75
FLASH_LATE_GRACE_SECONDS = 0.03
FLASH_MAX_PULSES = 64
# Refill the helper queue before the remaining scheduled lookahead gets this
# short. Between refills an unchanged schedule needs no event rebuild.
FLASH_MIN_LOOKAHEAD_SECONDS = 0.25
# Requeue scheduled helper pulses when the accumulated timing error from a
# tempo change would exceed this many seconds for the furthest queued onset.
# Small tempo moves accumulate in the tracker rate without clearing pulses.
FLASH_TEMPO_REBASE_SECONDS = 0.015


@dataclass(frozen=True)
class _ClipFlashContext:
    """Snapshots the playback timeline and schedule inputs for one tick."""

    looping: bool
    loop_length: float
    origin: float
    unwrapped: float
    notes: tuple
    tempo: float
    pad_by_pitch: dict
    prepared: tuple
    schedule_key: tuple
    prune_before: float
    seconds_per_beat: float
    lookahead_beats: float
    grace_beats: float


@dataclass(frozen=True)
class _StrumNote:
    """One Chords-layer note-on in low-to-high strum order.

    ``due_at`` is the absolute fire time (the first note uses ``now`` so it
    sounds immediately). ``velocity`` is the note's final velocity (Voicing
    Tilt shaped, then Velocity Variation drawn) captured when the strum
    started. ``local_index`` is None for encoder-push auditions and the Keys
    local pad index for played chord note-ons.
    """

    due_at: float
    note: int
    velocity: int
    local_index: object = None


def keys_pad_index(local_index):
    """Map a Keys local pad (0 = bottom-left) to the hardware index.

    The helper pads are top-left row-major (0 = top-left); the Keys window
    is bottom-up (pad 1 bottom-left, ascending left-to-right, bottom-to-top).
    The row flip is its own inverse.
    """
    row, column = divmod(int(local_index), 4)
    return (3 - row) * 4 + column


class KeysSubMode:
    """Melodic and Drum Keys view handler."""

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
        self._strum_fired_pad_notes = {}
        self._pending_strum = []
        self._audition_flash_until = {}
        self._clip_pulses_scheduled = False
        self._clip_playback_tracker = ClipPlaybackTracker()
        self._clip_flash_schedule_key = None
        self._clip_flash_scheduled_events = {}
        self._clip_flash_prepared = None
        self._clip_flash_horizon_beats = None
        self._clip_flash_pending = ()
        self._clip_flash_tempo = None
        self._last_highlighted = frozenset()
        self._last_track_mode = None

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
        self._update_note_activity()

    def tick(self):
        changed = False
        if self._model.poll_external_change():
            previous = self._model.active_selection
            self._model.refresh()
            self._after_model_refresh(previous)
            changed = True
        if self._update_type_hold():
            changed = True
        if self._update_strum():
            changed = True
        if self._update_note_activity():
            changed = True
        if changed:
            self._context.refresh_feedback()

    def release_holds(self):
        self._release_held_pads()
        self.cancel_type_gesture()
        self._overlay_active = False
        self._overlay_bank_index = None
        self._clear_note_activity()
        self._clear_clip_flash_pulses()
        self._model.clear_drum_page_display_override()

    def has_held_state(self):
        return bool(
            self._held_pads
            or self._pending_strum
            or self._type_pressed_at is not None
            or self._overlay_active
        )

    def on_deactivated(self):
        self.release_holds()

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
        self._cancel_pending_strum(local_index)
        fired = self._strum_fired_pad_notes.pop(local_index, None)
        if notes:
            if self._model.bridge_available():
                self._send_note_offs(fired if fired is not None else notes)
            self._context.refresh_feedback()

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
        schedule = self._chord_strum_schedule(selection.notes)
        if not schedule:
            self._send_selection_notes_immediately(local_index, selection)
            return
        self._start_chord_strum(local_index, selection, schedule)

    def _send_selection_notes_immediately(self, local_index, selection):
        velocities = self._model.selection_velocities(selection)
        sent = []
        for note, velocity in zip(selection.notes, velocities):
            if not self._model.send_note_on(
                note, final_velocity=velocity
            ):
                break
            sent.append(note)
        if len(sent) == len(selection.notes):
            self._held_pads[local_index] = selection.notes
            self._context.refresh_feedback()
            return
        for note in sent:
            self._model.send_note_off(note)
        self._context.report_error(MISSING_BRIDGE_MESSAGE)

    def _release_held_pads(self):
        self._cancel_pending_strum()
        fired_by_pad = self._strum_fired_pad_notes
        self._strum_fired_pad_notes = {}
        if not self._held_pads:
            return
        held = self._held_pads
        self._held_pads = {}
        if not self._model.bridge_available():
            return
        for local_index, notes in held.items():
            fired = fired_by_pad.get(local_index)
            self._send_note_offs(fired if fired is not None else notes)

    def _send_note_offs(self, notes):
        for note in notes:
            self._model.send_note_off(note)

    # -- Chords-layer strum scheduling -------------------------------------

    def _is_chords_layer(self):
        return (
            self._in_melodic_keys()
            and self._model.picker_mode is PickerMode.CHORDS
        )

    def _strum_ms(self):
        settings = getattr(self._context, "settings", None)
        if settings is None:
            return 0
        try:
            return max(0, int(settings.strum_ms))
        except (TypeError, ValueError):
            return 0

    def _chord_strum_schedule(self, notes):
        """Return ``((note, delay), ...)`` sorted low-to-high, or empty.

        Empty when not on the Chords layer or STRM is 0, which bypasses
        strum scheduling entirely.
        """
        if not self._is_chords_layer():
            return ()
        strum_ms = self._strum_ms()
        if strum_ms <= 0:
            return ()
        return strum_schedule(notes, strum_ms)

    def _strum_entries(self, selection, schedule, now, local_index):
        """Build ordered strum entries with final velocities and fire times.

        Velocities apply Voicing Tilt then Velocity Variation once per note
        when the strum actually starts.
        """
        notes = tuple(int(note) for note in selection.notes or ())
        velocities = dict(
            zip(notes, self._model.selection_velocities(selection))
        )
        return tuple(
            _StrumNote(
                due_at=now + delay,
                note=note,
                velocity=velocities[note],
                local_index=local_index,
            )
            for note, delay in schedule
        )

    def _start_chord_strum(self, local_index, selection, schedule):
        entries = self._strum_entries(
            selection, schedule, self._now(), local_index
        )
        first = entries[0]
        if not self._model.send_note_on(
            first.note, final_velocity=first.velocity
        ):
            self._context.report_error(MISSING_BRIDGE_MESSAGE)
            return
        self._held_pads[local_index] = selection.notes
        self._strum_fired_pad_notes[local_index] = [first.note]
        self._pending_strum.extend(entries[1:])
        self._context.refresh_feedback()

    def _cancel_pending_strum(self, local_index=None):
        if not self._pending_strum:
            return
        if local_index is None:
            self._pending_strum = []
            return
        self._pending_strum = [
            entry
            for entry in self._pending_strum
            if entry.local_index != local_index
        ]

    def _update_strum(self):
        pending = self._pending_strum
        if not pending:
            return False
        now = self._now()
        due = [entry for entry in pending if entry.due_at <= now]
        if not due:
            return False
        due.sort(key=lambda entry: entry.due_at)
        self._pending_strum = [
            entry for entry in pending if entry.due_at > now
        ]
        for entry in due:
            self._fire_strum_note(entry, now)
        return True

    def _fire_strum_note(self, entry, now=None):
        if entry.local_index is None:
            if self._send_audition_note(entry.note, entry.velocity):
                self._flash_audition_note(entry.note, now)
            return
        local_index = entry.local_index
        if local_index not in self._held_pads:
            return
        if not self._model.send_note_on(
            entry.note, final_velocity=entry.velocity
        ):
            self._abort_pad_strum(local_index)
            return
        self._strum_fired_pad_notes.setdefault(local_index, []).append(
            entry.note
        )

    def _abort_pad_strum(self, local_index):
        self._cancel_pending_strum(local_index)
        self._held_pads.pop(local_index, None)
        fired = self._strum_fired_pad_notes.pop(local_index, None) or ()
        if self._model.bridge_available():
            for note in fired:
                self._model.send_note_off(note)
        self._context.report_error(MISSING_BRIDGE_MESSAGE)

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

    def handle_knob(self, index, value, modifier):
        if modifier is not None:
            if modifier == "TYPE":
                self.cancel_type_gesture()
            return False
        self._model.handle_knob(index, value)
        return True

    def handle_fader(self, index, value, modifier):
        if modifier is not None:
            if modifier == "TYPE":
                self.cancel_type_gesture()
            return False
        self._model.handle_fader(index, value)
        return True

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

    def _held_buttons(self):
        getter = getattr(self._context, "held_buttons", None)
        if not callable(getter):
            return frozenset()
        try:
            return frozenset(getter() or ())
        except Exception:
            return frozenset()

    def _drum_page_modifier_active(self, modifier):
        if modifier is not None:
            return modifier in ("S3", "S4")
        return bool(self._held_buttons().intersection(("S3", "S4")))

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
        self._clear_clip_flash_pulses()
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

    def _toggle_overlay_setting(self, toggle):
        previous = self._model.active_selection
        toggle()
        if self._overlay_active:
            self._sync_overlay_bank()
        if self._model.active_selection != previous:
            self._release_held_pads()
        self._context.refresh_feedback()

    def _press_overlay_pad(self, local_index):
        if local_index == OVERLAY_CHORD_SET_PAD:
            self._toggle_overlay_setting(self._model.toggle_chord_set)
            return
        if local_index == OVERLAY_ROOTLESS_PAD:
            self._toggle_overlay_setting(self._model.toggle_rootless)
            return
        if local_index == OVERLAY_OCTAVE_SPREAD_PAD:
            self._toggle_overlay_setting(
                self._model.toggle_octave_spread
            )
            return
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
        self._model.persist_state_now()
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
        now = self._now()
        schedule = self._chord_strum_schedule(selection.notes)
        if not schedule:
            if not self._model.audition_selection(selection):
                return
            for note in selection.notes:
                self._flash_audition_note(note, now)
        elif not self._start_audition_strum(selection, schedule, now):
            return
        self._context.refresh_feedback()

    def _flash_audition_note(self, note, now=None):
        current = self._now() if now is None else float(now)
        self._audition_flash_until[int(note)] = (
            current + NOTE_FLASH_SECONDS
        )

    def _start_audition_strum(self, selection, schedule, now=None):
        current = self._now() if now is None else float(now)
        entries = self._strum_entries(
            selection, schedule, current, None
        )
        first = entries[0]
        if not self._send_audition_note(first.note, first.velocity):
            return False
        self._flash_audition_note(first.note, current)
        self._pending_strum.extend(entries[1:])
        return True

    def _send_audition_note(self, note, velocity):
        if not self._model.bridge_available():
            self._context.report_error(MISSING_BRIDGE_MESSAGE)
            return False
        bridge = self._model.bridge()
        sender = getattr(bridge, "send_note", None)
        if not callable(sender):
            self._context.report_error(MISSING_BRIDGE_MESSAGE)
            return False
        try:
            sender(
                note,
                velocity=velocity,
                channel=0,
                duration=STEP_AUDITION_DURATION,
            )
        except Exception:
            self._context.report_error(MISSING_BRIDGE_MESSAGE)
            return False
        return True

    # -- playing / recent note activity -----------------------------------

    def _in_keys_views(self):
        return self._model.track_mode in (
            TrackMode.MELODIC,
            TrackMode.DRUM,
        )

    def _highlighted_pitches(self, now=None):
        if not self._in_keys_views():
            return frozenset()
        now = self._now() if now is None else float(now)
        pitches = set()
        for note, expiry in self._audition_flash_until.items():
            if expiry > now:
                pitches.add(int(note))
        # Pad-held notes stay lit for the whole hold (chord root holds all
        # chord-tone pads). Release clears them immediately.
        for notes in self._held_pads.values():
            for note in notes or ():
                pitches.add(int(note))
        return frozenset(pitches)

    def _clip_playback_state(self):
        tracker = self._clip_playback_tracker
        if not self._in_keys_views():
            tracker.reset()
            return None
        backend = self._context.backend
        if not safe_bool(getattr(backend, "song_is_playing", None)):
            tracker.reset()
            return None
        if not safe_bool(
            getattr(backend, "selected_clip_is_playing", None)
        ):
            tracker.reset()
            return None
        if self._model.clip_kind is not ClipKind.MIDI:
            tracker.reset()
            return None
        notes = self._model.clip_notes
        if not notes:
            tracker.reset()
            return None
        position = safe_float(
            getattr(
                backend,
                "selected_clip_playing_position",
                lambda: 0.0,
            ),
            default=0.0,
        )
        loop_state = safe_call(
            getattr(backend, "selected_clip_loop_state", None),
            default=None,
        )
        looping = True
        origin = 0.0
        loop_length = None
        if loop_state is not None:
            looping = bool(getattr(loop_state, "looping", True))
            if looping:
                origin = finite_float(
                    getattr(loop_state, "loop_start", 0.0), 0.0
                )
                end = finite_float(
                    getattr(loop_state, "loop_end", 0.0), 0.0
                )
                if end > origin:
                    loop_length = end - origin
            else:
                origin = finite_float(
                    getattr(loop_state, "start_marker", 0.0), 0.0
                )
                end = finite_float(
                    getattr(loop_state, "end_marker", 0.0), 0.0
                )
                if end > origin:
                    loop_length = end - origin
        if loop_length is None or loop_length <= 0.0:
            loop_length = max(
                STEP_BEATS, self._model.sequence_steps * STEP_BEATS
            )
        tempo = safe_call(
            getattr(backend, "song_tempo", None), default=120.0
        )
        tempo = finite_float(tempo, 120.0)
        if tempo <= 0.0:
            tempo = 120.0
        observed_relative = clip_relative_position(
            position, origin, loop_length, looping
        )
        if observed_relative is None:
            tracker.reset()
            return None
        key = (
            self._model.clip_identity,
            bool(looping),
            round(finite_float(loop_length, 0.0), 6),
            round(finite_float(origin, 0.0), 6),
        )
        relative = tracker.advance(
            key,
            position - origin,
            self._now(),
            tempo,
            loop_length,
            looping,
        )
        if relative is None:
            tracker.reset()
            return None
        return looping, loop_length, origin, tracker.unwrapped, notes, tempo

    def _visible_pitch_pads(self):
        """Map every visible pitch to its hardware pad.

        Selection/held state is deliberately excluded so pad presses never
        change the pulse schedule key. The helper keeps a white active pad
        white even when a pulse targets it.
        """
        pads = {}
        if self._overlay_active:
            return pads
        if self._in_melodic_keys():
            for local_index in range(16):
                note = self._model.melodic_note_at(local_index)
                if note is None:
                    continue
                pads[int(note)] = keys_pad_index(local_index)
        elif self._in_drum_keys():
            for local_index in range(16):
                note = self._model.drum_note_for_pad(local_index)
                if not self._model.drum_note_populated(note):
                    continue
                pads[int(note)] = keys_pad_index(local_index)
        return pads

    def _prepared_clip_flash_notes(self, notes, pad_by_pitch):
        """Filter/sort visible playable notes once per clip revision."""
        pad_key = tuple(sorted(pad_by_pitch.items()))
        cache_key = (self._model.clip_revision, pad_key)
        cache = self._clip_flash_prepared
        if (
            cache is not None
            and cache[0] == cache_key
            and cache[1] is notes
        ):
            return cache[2]
        prepared = []
        for note_index, note in enumerate(notes):
            if bool(getattr(note, "mute", False)):
                continue
            raw_pitch = getattr(note, "pitch", None)
            if raw_pitch is None:
                continue
            try:
                pitch = int(raw_pitch)
            except (TypeError, ValueError):
                continue
            pad = pad_by_pitch.get(pitch)
            if pad is None:
                continue
            duration = finite_float(
                getattr(note, "duration", 0.0), 0.0
            )
            if duration <= 0.0:
                continue
            start = finite_float(
                getattr(note, "start_time", 0.0), 0.0
            )
            prepared.append((note_index, start, pad))
        prepared.sort(key=lambda item: (item[1], item[0]))
        prepared = tuple(prepared)
        self._clip_flash_prepared = (cache_key, notes, prepared)
        return prepared

    def _clip_flash_context(self):
        state = self._clip_playback_state()
        if state is None:
            return None
        looping, loop_length, origin, unwrapped, notes, tempo = state
        pad_by_pitch = self._visible_pitch_pads()
        visible_key = tuple(sorted(pad_by_pitch.items()))
        prepared = self._prepared_clip_flash_notes(notes, pad_by_pitch)
        tracker = self._clip_playback_tracker
        schedule_key = (
            self._model.clip_identity,
            bool(looping),
            round(finite_float(loop_length, 0.0), 6),
            round(finite_float(origin, 0.0), 6),
            self._model.clip_revision,
            tracker.epoch,
            tracker.revision,
            visible_key,
        )
        seconds_per_beat = 60.0 / tempo
        return _ClipFlashContext(
            looping=bool(looping),
            loop_length=loop_length,
            origin=origin,
            unwrapped=unwrapped,
            notes=notes,
            tempo=tempo,
            pad_by_pitch=pad_by_pitch,
            prepared=prepared,
            schedule_key=schedule_key,
            prune_before=unwrapped - loop_length * 2.0,
            seconds_per_beat=seconds_per_beat,
            lookahead_beats=FLASH_LOOKAHEAD_SECONDS / seconds_per_beat,
            grace_beats=FLASH_LATE_GRACE_SECONDS / seconds_per_beat,
        )

    def _clip_flash_events(self, context):
        if not context.pad_by_pitch:
            return []
        unwrapped = context.unwrapped
        loop_length = context.loop_length
        origin = context.origin
        seconds_per_beat = context.seconds_per_beat
        low = unwrapped - context.grace_beats
        high = unwrapped + context.lookahead_beats
        duration_ms = max(1, int(round(NOTE_FLASH_SECONDS * 1000.0)))
        red, green, blue = PadColour.CLIP_NOTE_FLASH.rgb
        epoch = self._clip_playback_tracker.epoch
        events = []
        for note_index, start_raw, pad in context.prepared:
            start_time = start_raw - origin
            if context.looping:
                if not (0.0 <= start_time < loop_length):
                    continue
                k_min = int(
                    math.ceil((low - start_time) / loop_length)
                )
                k_max = int(
                    math.floor((high - start_time) / loop_length)
                )
                for loop_index in range(k_min, k_max + 1):
                    occurrence = (
                        start_time + loop_index * loop_length
                    )
                    if occurrence < low - 1e-9:
                        continue
                    if occurrence > high + 1e-9:
                        continue
                    delay_beats = max(0.0, occurrence - unwrapped)
                    delay_ms = int(
                        round(
                            delay_beats
                            * seconds_per_beat
                            * 1000.0
                        )
                    )
                    event_id = (epoch, note_index, loop_index)
                    pulse = (
                        pad,
                        delay_ms,
                        duration_ms,
                        red,
                        green,
                        blue,
                    )
                    events.append((occurrence, pad, event_id, pulse))
            else:
                if start_time < 0.0 or start_time > loop_length:
                    continue
                if start_time < low - 1e-9:
                    continue
                if start_time > high + 1e-9:
                    continue
                delay_beats = max(0.0, start_time - unwrapped)
                delay_ms = int(
                    round(delay_beats * seconds_per_beat * 1000.0)
                )
                event_id = (epoch, note_index, 0)
                pulse = (
                    pad,
                    delay_ms,
                    duration_ms,
                    red,
                    green,
                    blue,
                )
                events.append((start_time, pad, event_id, pulse))
        events.sort(key=lambda item: (item[0], item[1], item[2]))
        return [
            (event_id, pulse, occurrence)
            for occurrence, _pad, event_id, pulse in events
        ]

    def _clip_flash_schedule(self):
        """Return ``(schedule_key, events, prune_before)``.

        ``events`` are ``(event_id, pulse, occurrence_beats)`` for note
        occurrences inside the lookahead window. ``event_id`` identifies a
        specific loop occurrence, so each occurrence is queued exactly once
        instead of being replaced on every tick. The schedule key changes on
        clip/loop/tempo/visibility/note edits or tracker re-anchors, telling
        the caller to clear the helper queue and schedule a fresh window.
        """
        context = self._clip_flash_context()
        if context is None:
            return None, None, None
        return (
            context.schedule_key,
            self._clip_flash_events(context),
            context.prune_before,
        )

    def _upcoming_clip_flashes(self):
        _key, events, _prune = self._clip_flash_schedule()
        if events is None:
            return None
        return [pulse for _event_id, pulse, _occurrence in events]

    def _forget_clip_flash_pulses(self):
        """Drop local pulse-schedule tracking without touching the helper."""
        self._clip_pulses_scheduled = False
        self._clip_flash_schedule_key = None
        self._clip_flash_scheduled_events.clear()
        self._clip_flash_horizon_beats = None
        self._clip_flash_pending = ()
        self._clip_flash_tempo = None

    def invalidate_feedback_cache(self):
        """Controller cleared helper pulses or reset the surface."""
        self._forget_clip_flash_pulses()

    def _clear_clip_flash_pulses(self, force=False):
        had_schedule = bool(
            self._clip_pulses_scheduled
            or self._clip_flash_schedule_key is not None
        )
        if not had_schedule and not force:
            return
        surface = getattr(self._context, "surface", None)
        clearer = getattr(surface, "clear_flash_pulses", None)
        if callable(clearer):
            # Scoped clear: only this scheduler's pad pulses, so other
            # schedulers sharing the queue keep theirs.
            clearer(("pads",))
        self._forget_clip_flash_pulses()

    def _queued_tempo_drift_seconds(self, context):
        tempo = self._clip_flash_tempo
        if tempo is None or tempo <= 0.0:
            return 0.0
        highest_occurrence = context.unwrapped
        for occurrence in self._clip_flash_scheduled_events.values():
            if occurrence > highest_occurrence:
                highest_occurrence = occurrence
        for _event_id, _pulse, occurrence in self._clip_flash_pending:
            if occurrence > highest_occurrence:
                highest_occurrence = occurrence
        remaining_beats = max(
            0.0, highest_occurrence - context.unwrapped
        )
        old_seconds_per_beat = 60.0 / tempo
        return remaining_beats * abs(
            context.seconds_per_beat - old_seconds_per_beat
        )

    def _drain_clip_flash_pending(self, surface, context):
        """Send retained overflow pulses using the current timeline/tempo."""
        pending = self._clip_flash_pending
        if not pending:
            return True
        appender = getattr(surface, "append_flash_pulses", None)
        if not callable(appender):
            self._clip_flash_pending = ()
            return False
        batch = pending[:FLASH_MAX_PULSES]
        remainder = pending[FLASH_MAX_PULSES:]
        timed = []
        for event_id, pulse, occurrence in batch:
            pad, _old_delay, duration, red, green, blue = pulse
            delay_beats = max(0.0, occurrence - context.unwrapped)
            delay_ms = int(
                round(
                    delay_beats
                    * context.seconds_per_beat
                    * 1000.0
                )
            )
            timed.append((
                event_id,
                (pad, delay_ms, duration, red, green, blue),
                occurrence,
            ))
        sent = appender([pulse for _id, pulse, _occ in timed])
        if not sent:
            self._clip_flash_pending = tuple(batch) + tuple(remainder)
            return False
        for event_id, _pulse, occurrence in timed:
            self._clip_flash_scheduled_events[event_id] = occurrence
        self._clip_flash_pending = tuple(remainder)
        return True

    def _update_clip_flash_schedule(self):
        surface = getattr(self._context, "surface", None)
        if surface is None:
            return
        if overlay_owns_pads(self._context):
            # The SHIFT overlay owns the pads while it is open (opening it
            # cleared all pulses). Event-driven refreshes during the
            # overlay - SHIFT+S track selection reloads the model and
            # would otherwise re-queue clip flashes for the newly
            # selected playing clip - must stay quiesced; releasing SHIFT
            # requeues through the invalidation hooks.
            self._clear_clip_flash_pulses()
            return
        context = self._clip_flash_context()
        if context is None:
            self._clear_clip_flash_pulses()
            return
        key_changed = (
            context.schedule_key != self._clip_flash_schedule_key
        )
        tempo_rebase = False
        if key_changed:
            if (
                self._clip_pulses_scheduled
                or self._clip_flash_schedule_key is not None
            ):
                self._clear_clip_flash_pulses(force=True)
            self._clip_flash_schedule_key = context.schedule_key
            self._clip_flash_scheduled_events = {}
            self._clip_flash_pending = ()
            self._clip_flash_horizon_beats = None
        else:
            prune_before = context.prune_before
            scheduled = self._clip_flash_scheduled_events
            self._clip_flash_scheduled_events = {
                event_id: occurrence
                for event_id, occurrence in scheduled.items()
                if occurrence >= prune_before
            }
            tempo_rebase = (
                self._queued_tempo_drift_seconds(context)
                > FLASH_TEMPO_REBASE_SECONDS
            )
            if tempo_rebase:
                self._clear_clip_flash_pulses(force=True)
                self._clip_flash_schedule_key = context.schedule_key
                self._clip_flash_scheduled_events = {}
                self._clip_flash_pending = ()
                self._clip_flash_horizon_beats = None
        if self._clip_flash_pending:
            self._clip_pulses_scheduled = True
            self._drain_clip_flash_pending(surface, context)
            if self._clip_flash_pending:
                return
        horizon = self._clip_flash_horizon_beats
        remaining_seconds = 0.0
        if horizon is not None:
            remaining_seconds = (
                horizon - context.unwrapped
            ) * context.seconds_per_beat
        if (
            self._clip_pulses_scheduled
            and remaining_seconds >= FLASH_MIN_LOOKAHEAD_SECONDS
        ):
            return
        events = self._clip_flash_events(context)
        self._clip_flash_horizon_beats = (
            context.unwrapped + context.lookahead_beats
        )
        self._clip_flash_tempo = context.tempo
        scheduled = self._clip_flash_scheduled_events
        new_events = [
            (event_id, pulse, occurrence)
            for event_id, pulse, occurrence in events
            if event_id not in scheduled
        ]
        self._clip_pulses_scheduled = True
        if not new_events:
            return
        new_events.sort(
            key=lambda item: (item[1][1], item[1][0], item[0])
        )
        send_events = new_events[:FLASH_MAX_PULSES]
        self._clip_flash_pending = tuple(
            new_events[FLASH_MAX_PULSES:]
        )
        appender = getattr(surface, "append_flash_pulses", None)
        if callable(appender):
            sent = appender(
                [pulse for _event_id, pulse, _occ in send_events]
            )
            if sent:
                for event_id, _pulse, occurrence in send_events:
                    scheduled[event_id] = occurrence
            else:
                self._clip_flash_pending = tuple(new_events)
            return
        scheduler = getattr(surface, "schedule_flash_pulses", None)
        if not callable(scheduler):
            return
        sent = scheduler([pulse for _id, pulse, _occ in events])
        if sent:
            for event_id, _pulse, occurrence in events:
                scheduled[event_id] = occurrence
            self._clip_flash_pending = ()

    def _clear_note_activity(self):
        self._audition_flash_until.clear()
        self._clip_playback_tracker.reset()
        self._last_highlighted = frozenset()

    def _update_note_activity(self):
        now = self._now()
        mode = self._model.track_mode
        if mode != self._last_track_mode:
            self._last_track_mode = mode
            self._clear_note_activity()
            self._clear_clip_flash_pulses()
        if not self._in_keys_views():
            had_state = bool(
                self._audition_flash_until
                or self._clip_pulses_scheduled
                or self._last_highlighted
            )
            self._clear_note_activity()
            self._clear_clip_flash_pulses()
            return had_state
        for pitch, expiry in list(self._audition_flash_until.items()):
            if expiry <= now:
                del self._audition_flash_until[pitch]
        self._update_clip_flash_schedule()
        highlighted = self._highlighted_pitches(now)
        if highlighted != self._last_highlighted:
            self._last_highlighted = highlighted
            return True
        return False

    def tick_note_activity(self):
        changed = self._update_strum()
        if self._update_note_activity():
            changed = True
        return changed

    # -- feedback ----------------------------------------------------------

    def render_pads(self, surface):
        active_root = self._model.current_root_pitch_class()
        highlighted = self._highlighted_pitches()
        self._last_highlighted = highlighted
        for local_index in range(16):
            hardware_index = keys_pad_index(local_index)
            if self._overlay_active:
                colour = self._model.overlay_pad_colour(
                    local_index, active_root
                )
            else:
                colour = self._model.pad_colour(local_index)
                note = None
                if self._in_melodic_keys():
                    note = self._model.melodic_note_at(local_index)
                elif self._in_drum_keys():
                    drum_note = self._model.drum_note_for_pad(local_index)
                    if self._model.drum_note_populated(drum_note):
                        note = drum_note
                if (
                    colour != PadColour.WHITE
                    and note is not None
                    and int(note) in highlighted
                ):
                    colour = PadColour.NOTE_FLASH
            surface.set_pad_colour(hardware_index, colour)

    def render_bottom_leds(self, surface):
        held = self._held_buttons()
        extended = (
            self._model.scale is not None
            and self._model.current_chord_formula() is not None
            and self._model.current_chord_formula().extended
        )
        for index, name in enumerate(("S1", "S2", "S3", "S4"), start=1):
            if name in held or (index == 1 and extended):
                state = LedState.BRIGHT
            else:
                state = LedState.OFF
            surface.set_bottom_leds(index, state, state)

    def button_led_state(self, name):
        if name == "TYPE":
            if self._overlay_active:
                return LedState.BRIGHT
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
