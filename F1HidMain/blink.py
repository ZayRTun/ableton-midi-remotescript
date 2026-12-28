"""Beat-synced pad/LED blink scheduling on the helper pulse pipeline.

Live's embedded Python tick runs at ~10 Hz, so blink phases sampled per
render land their edges up to ~100 ms late and unevenly. This module moves
beat-synced blinking onto the Rust helper's 60 Hz pulse clock: one pulse per
upcoming beat boundary (bright for the first part of the beat), scheduled on
a monotonic song-time tracker with the same lookahead/horizon refill and
invalidation lifecycle as the Keys clip flashes and the Steps playhead.

Live's ``current_song_time`` observations jitter by tens of milliseconds, so
the tracker phase-corrects often. The scheduler therefore never requeues on
tracker corrections: it keys only on epoch resets (stop/seek) and target
changes, and instead measures the accumulated timing error of already-queued
pulses against the current timeline, rebasing (scoped clear + rebuild) only
when that error exceeds ``BLINK_REBASE_SECONDS``. Rebuilds always include
the beat in progress, trimmed to its remaining bright time, so a rebase is
visually continuous instead of dropping the current pulse.
"""

import math

from .feedback import PadColour
from .playback import ClipPlaybackTracker
from .safety import finite_float, safe_bool, safe_call

BLINK_LOOKAHEAD_SECONDS = 0.75
BLINK_MIN_LOOKAHEAD_SECONDS = 0.25
# Requeue when a queued pulse's expected fire time deviates from the
# current timeline by more than this many seconds (phase corrections and
# tempo drift both show up here, so no separate tempo threshold is needed).
BLINK_REBASE_SECONDS = 0.025
BLINK_MAX_PULSES = 64
# Timeline smoothing: song-time observations may wobble by tens of
# milliseconds, so only re-anchor past this deadband or on seek-like jumps.
BLINK_PHASE_DEADBAND_SECONDS = 0.1
BLINK_RESYNC_BEATS = 2.0
# Pads/LEDs blink bright for the first half of each beat.
BLINK_BRIGHT_BEATS = 0.5
# Transport heartbeat on the SYNC button: bright for this long at each
# beat boundary while the song plays (base LED stays dim).
HEARTBEAT_PULSE_MS = 100
# Helper pulse duration bounds (milliseconds), mirroring the protocol.
PULSE_MIN_MS = 1
PULSE_MAX_MS = 2000

# The beat grid wraps every beat; the tracker unwrapped value is the
# continuous beat position used to schedule boundary pulses.
BEAT_LOOP_BEATS = 1.0


class BeatBlinkScheduler:
    """Queue beat-synced pad/LED brightness pulses for one layer handler."""

    __module__ = __name__

    def __init__(self, context, scopes=("pads", "leds")):
        # Scopes bound this scheduler's pulse-clear to its own targets so
        # schedulers sharing the helper queue (for example the transport
        # heartbeat's button pulses) never wipe each other's state.
        self._scopes = tuple(scopes) or ("pads", "leds")
        self._context = context
        # Blink-grade timeline: wide phase deadband and a seek-sized
        # resync threshold, because Live's current_song_time reads wobble
        # by tens of milliseconds and chasing them churned the schedule.
        self._tracker = ClipPlaybackTracker(
            resync_beats=BLINK_RESYNC_BEATS,
            phase_deadband_seconds=BLINK_PHASE_DEADBAND_SECONDS,
        )
        self._schedule_key = None
        # event_id -> (occurrence_beats, expected_fire_at_clock_seconds)
        self._scheduled = {}
        self._horizon_beats = None
        self._pending = ()
        self.pulses_active = False

    # -- lifecycle ---------------------------------------------------------

    def invalidate(self):
        """Forget local schedule state (controller cleared the surface)."""
        self._schedule_key = None
        self._scheduled.clear()
        self._horizon_beats = None
        self._pending = ()
        self.pulses_active = False

    def clear(self, force=False):
        had_schedule = bool(
            self._schedule_key is not None or self._pending
        )
        if not had_schedule and not force:
            return
        surface = getattr(self._context, "surface", None)
        clearer = getattr(surface, "clear_flash_pulses", None)
        if callable(clearer):
            clearer(self._scopes)
        self.invalidate()

    # -- timeline ----------------------------------------------------------

    def _song_timeline(self):
        """Return ``(tempo, unwrapped_beats, now)`` while transport runs."""
        backend = self._context.backend
        if not safe_bool(getattr(backend, "song_is_playing", None)):
            self._tracker.reset()
            return None
        tempo = safe_call(
            getattr(backend, "song_tempo", None), default=120.0
        )
        tempo = finite_float(tempo, 120.0)
        if tempo <= 0.0:
            tempo = 120.0
        position = safe_call(
            getattr(backend, "song_current_time", None), default=0.0
        )
        now = finite_float(
            safe_call(self._context.clock, default=0.0), 0.0
        )
        advanced = self._tracker.advance(
            SONG_TIMELINE_KEY,
            finite_float(position, 0.0),
            now,
            tempo,
            BEAT_LOOP_BEATS,
            True,
        )
        if advanced is None:
            self._tracker.reset()
            return None
        # advance() returns the position wrapped modulo the loop length;
        # with a one-beat loop that is only the beat fraction. Scheduling
        # needs the continuous unwrapped beat position (as the Keys flash
        # and Steps playhead schedulers already use).
        return tempo, self._tracker.unwrapped, now

    # -- event building ----------------------------------------------------

    def _bright_beats(self, tempo, kind):
        if kind == "btn":
            return (HEARTBEAT_PULSE_MS / 1000.0) / (
                60.0 / tempo
            )
        return BLINK_BRIGHT_BEATS

    def _pulse_for(
        self, kind, target, beat, unwrapped, tempo, colour
    ):
        """Build one pulse tuple, or None when its bright window is over.

        The beat in progress is included with its remaining bright time so
        rebuilds after a rebase continue the blink instead of dropping it.
        """
        seconds_per_beat = 60.0 / tempo
        elapsed_in_beat = max(0.0, unwrapped - beat)
        bright_beats = self._bright_beats(tempo, kind)
        remaining_beats = bright_beats - elapsed_in_beat
        if remaining_beats <= 0.0:
            return None
        delay_beats = max(0.0, beat - unwrapped)
        delay_ms = int(
            round(delay_beats * seconds_per_beat * 1000.0)
        )
        duration_ms = max(
            PULSE_MIN_MS,
            min(
                PULSE_MAX_MS,
                int(
                    round(
                        remaining_beats
                        * seconds_per_beat
                        * 1000.0
                    )
                ),
            ),
        )
        if kind == "pad":
            red, green, blue = _pulse_rgb(colour)
            return (target, delay_ms, duration_ms, red, green, blue)
        if kind == "led":
            return (target, delay_ms, duration_ms, colour)
        return (target, delay_ms, duration_ms, colour)

    def _blink_events(
        self, tempo, unwrapped, pad_targets, led_targets, button_targets
    ):
        seconds_per_beat = 60.0 / tempo
        lookahead_beats = BLINK_LOOKAHEAD_SECONDS / seconds_per_beat
        high = unwrapped + lookahead_beats
        epoch = self._tracker.epoch
        events = []
        beat_low = int(math.floor(unwrapped + 1e-9))
        beat_high = int(math.floor(high + 1e-9))
        for beat in range(beat_low, beat_high + 1):
            occurrence = float(beat)
            if occurrence > high + 1e-9:
                continue
            for pad, colour in sorted(pad_targets.items()):
                pulse = self._pulse_for(
                    "pad", pad, occurrence, unwrapped, tempo, colour
                )
                if pulse is not None:
                    events.append((
                        ("pad", pad, beat),
                        pulse,
                        occurrence,
                    ))
            for led, brightness in sorted(led_targets.items()):
                pulse = self._pulse_for(
                    "led", led, occurrence, unwrapped, tempo, brightness
                )
                if pulse is not None:
                    events.append((
                        ("led", led, beat),
                        pulse,
                        occurrence,
                    ))
            for name, brightness in sorted(
                button_targets.items()
            ):
                pulse = self._pulse_for(
                    "btn",
                    name,
                    occurrence,
                    unwrapped,
                    tempo,
                    brightness,
                )
                if pulse is not None:
                    events.append((
                        ("btn", name, beat),
                        pulse,
                        occurrence,
                    ))
        events.sort(key=lambda item: (item[2], item[0]))
        return events

    # -- timing error / rebase ---------------------------------------------

    def _queued_timing_error_seconds(
        self, tempo, unwrapped, now
    ):
        """Worst deviation between queued pulses' expected fire times and
        the current timeline (covers both phase corrections and drift)."""
        if not self._scheduled:
            return 0.0
        seconds_per_beat = 60.0 / tempo
        worst = 0.0
        for occurrence, expected_fire_at in self._scheduled.values():
            if occurrence <= unwrapped:
                # The pulse's beat already started; it fired (or was
                # skipped) and its recorded fire time is in the past by
                # design. Counting it would rebase on every beat.
                continue
            ideal_fire_at = now + (
                occurrence - unwrapped
            ) * seconds_per_beat
            error = abs(ideal_fire_at - expected_fire_at)
            if error > worst:
                worst = error
        return worst

    # -- sending ------------------------------------------------------------

    def _send_events(self, surface, events, now, tempo):
        """Send pulses, recording their expected fire times. Returns True
        when everything was sent."""
        pad_appender = getattr(
            surface, "append_flash_pulses", None
        )
        led_appender = getattr(
            surface, "append_led_pulses", None
        )
        button_appender = getattr(
            surface, "append_button_pulses", None
        )
        seconds_per_beat = 60.0 / tempo
        pad_batch = []
        led_batch = []
        button_batch = []
        for event_id, pulse, occurrence in events:
            if event_id[0] == "pad":
                pad_batch.append((event_id, pulse, occurrence))
            elif event_id[0] == "led":
                led_batch.append((event_id, pulse, occurrence))
            else:
                button_batch.append((event_id, pulse, occurrence))
        sent = True
        if pad_batch and callable(pad_appender):
            sent = pad_appender(
                [pulse for _id, pulse, _occ in pad_batch]
            ) and sent
        if led_batch and callable(led_appender):
            sent = led_appender(
                [pulse for _id, pulse, _occ in led_batch]
            ) and sent
        if button_batch and callable(button_appender):
            sent = button_appender(
                [pulse for _id, pulse, _occ in button_batch]
            ) and sent
        if not sent:
            return False
        for event_id, pulse, occurrence in events:
            delay_ms = pulse[1]
            self._scheduled[event_id] = (
                occurrence,
                now + delay_ms / 1000.0,
            )
        return True

    def _drain_pending(self, surface, tempo, unwrapped, now):
        """Retime and send retained overflow pulses (current timeline)."""
        pending = self._pending
        if not pending:
            return
        retimed = []
        pad_targets = {}
        led_targets = {}
        button_targets = {}
        for event_id, pulse, occurrence in pending:
            kind = event_id[0]
            target = pulse[0]
            if kind == "pad":
                pad_targets[target] = (pulse[3], pulse[4], pulse[5])
            elif kind == "led":
                led_targets[target] = pulse[3]
            else:
                button_targets[target] = pulse[3]
        for event_id, _pulse, occurrence in pending:
            kind = event_id[0]
            target = event_id[1]
            if kind == "pad":
                colour = pad_targets[target]
            elif kind == "led":
                colour = led_targets[target]
            else:
                colour = button_targets[target]
            pulse = self._pulse_for(
                kind, target, occurrence, unwrapped, tempo, colour
            )
            if pulse is not None:
                retimed.append((event_id, pulse, occurrence))
        batch = retimed[:BLINK_MAX_PULSES]
        if self._send_events(surface, batch, now, tempo):
            self._pending = tuple(retimed[BLINK_MAX_PULSES:])
        # Unschedulable pulses (their beat already passed entirely) drop.

    # -- main entry ---------------------------------------------------------

    def update(self, pad_targets, led_targets, button_targets=None):
        """Schedule beat blinks for pads, bottom LEDs and button LEDs.

        ``pad_targets`` maps a pad index to a blink colour (RGB tuple or
        ``PadColour``); ``led_targets`` maps a 1-based bottom LED index to a
        brightness value; ``button_targets`` maps a button LED name (for
        example ``"sync"``) to a brightness value. With the transport
        stopped the scheduler clears its pulses and callers fall back to
        painting the blink themselves.
        """
        button_targets = button_targets or {}
        surface = getattr(self._context, "surface", None)
        if surface is None:
            return
        timeline = self._song_timeline()
        if timeline is None or (
            not pad_targets and not led_targets and not button_targets
        ):
            self.clear()
            return
        tempo, unwrapped, now = timeline
        # The key deliberately excludes tracker revision and tempo: Live's
        # song-time observations jitter, phase corrections are frequent,
        # and rekeying on each one cut the pulse in progress (the heartbeat
        # looked random and mostly dim). Timing error is measured instead.
        key = (
            self._tracker.epoch,
            tuple(sorted(pad_targets.items())),
            tuple(sorted(led_targets.items())),
            tuple(sorted(button_targets.items())),
        )
        if key != self._schedule_key:
            self.clear(force=True)
            self._schedule_key = key
        else:
            prune_before = unwrapped - 4.0
            self._scheduled = {
                event_id: fire_info
                for event_id, fire_info
                in self._scheduled.items()
                if fire_info[0] >= prune_before
            }
            if (
                self._queued_timing_error_seconds(
                    tempo, unwrapped, now
                )
                > BLINK_REBASE_SECONDS
            ):
                self.clear(force=True)
                self._schedule_key = key
        if self._pending:
            self._drain_pending(surface, tempo, unwrapped, now)
            if self._pending:
                self.pulses_active = True
                return
        horizon = self._horizon_beats
        remaining_seconds = 0.0
        if horizon is not None:
            remaining_seconds = (horizon - unwrapped) * (
                60.0 / tempo
            )
        if (
            self._schedule_key is not None
            and horizon is not None
            and remaining_seconds >= BLINK_MIN_LOOKAHEAD_SECONDS
        ):
            self.pulses_active = True
            return
        events = self._blink_events(
            tempo, unwrapped, pad_targets, led_targets, button_targets
        )
        seconds_per_beat = 60.0 / tempo
        self._horizon_beats = (
            unwrapped + BLINK_LOOKAHEAD_SECONDS / seconds_per_beat
        )
        scheduled = self._scheduled
        new_events = [
            (event_id, pulse, occurrence)
            for event_id, pulse, occurrence in events
            if event_id not in scheduled
        ]
        self.pulses_active = True
        if not new_events:
            return
        send_events = new_events[:BLINK_MAX_PULSES]
        if self._send_events(surface, send_events, now, tempo):
            self._pending = tuple(new_events[BLINK_MAX_PULSES:])
        else:
            self._pending = tuple(new_events)


# Constant timeline key: rate changes are handled inside the tracker and
# timing drift by the scheduler's measured-error rebase, so a changing tempo
# must not reset the timeline identity.
SONG_TIMELINE_KEY = ("song",)


def _pulse_rgb(colour):
    if isinstance(colour, PadColour):
        rgb = colour.rgb
    else:
        rgb = tuple(colour)
    red, green, blue = (
        max(0, min(127, int(channel))) for channel in rgb
    )
    return red, green, blue
