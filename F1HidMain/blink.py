"""Beat-synced pad/LED blink scheduling on the helper pulse pipeline.

Live's embedded Python tick runs at ~10 Hz, so blink phases sampled per
render land their edges up to ~100 ms late and unevenly. This module moves
beat-synced blinking onto the Rust helper's 60 Hz pulse clock: one pulse per
upcoming beat boundary (bright for the first half of the beat), scheduled on
a monotonic song-time tracker with the same lookahead/horizon refill, tempo
drift rebase, retention and invalidation lifecycle as the Keys clip flashes
and the Steps playhead.
"""

import math

from .feedback import PadColour
from .playback import ClipPlaybackTracker
from .safety import finite_float, safe_bool, safe_call

BLINK_LOOKAHEAD_SECONDS = 0.75
BLINK_MIN_LOOKAHEAD_SECONDS = 0.25
BLINK_TEMPO_REBASE_SECONDS = 0.02
BLINK_MAX_PULSES = 64
# Transport heartbeat on the SYNC button: bright for this long at each
# beat boundary while the song plays (base LED stays dim).
HEARTBEAT_PULSE_MS = 100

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
        self._tracker = ClipPlaybackTracker()
        self._schedule_key = None
        self._scheduled = {}
        self._horizon_beats = None
        self._pending = ()
        self._tempo = None
        self.pulses_active = False

    # -- lifecycle ---------------------------------------------------------

    def invalidate(self):
        """Forget local schedule state (controller cleared the surface)."""
        self._schedule_key = None
        self._scheduled.clear()
        self._horizon_beats = None
        self._pending = ()
        self._tempo = None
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

    # -- scheduling --------------------------------------------------------

    def _song_timeline(self):
        """Return ``(tempo, unwrapped_beats)`` while the transport runs."""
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
        now = safe_call(self._context.clock, default=0.0)
        unwrapped = self._tracker.advance(
            ("song", round(tempo, 6)),
            finite_float(position, 0.0),
            finite_float(now, 0.0),
            tempo,
            BEAT_LOOP_BEATS,
            True,
        )
        if unwrapped is None:
            self._tracker.reset()
            return None
        return tempo, unwrapped

    def _blink_events(
        self, tempo, unwrapped, pad_targets, led_targets, button_targets
    ):
        seconds_per_beat = 60.0 / tempo
        lookahead_beats = BLINK_LOOKAHEAD_SECONDS / seconds_per_beat
        low = unwrapped
        high = unwrapped + lookahead_beats
        duration_ms = max(
            1,
            min(
                2000,
                int(
                    round(
                        0.5 * seconds_per_beat * 1000.0
                    )
                ),
            ),
        )
        epoch = self._tracker.epoch
        events = []
        beat_low = int(math.ceil(low - 1e-9))
        beat_high = int(math.floor(high + 1e-9))
        for beat in range(beat_low, beat_high + 1):
            occurrence = float(beat)
            if occurrence < low - 1e-9:
                continue
            if occurrence > high + 1e-9:
                continue
            delay_beats = max(0.0, occurrence - unwrapped)
            delay_ms = int(
                round(delay_beats * seconds_per_beat * 1000.0)
            )
            for pad, colour in sorted(pad_targets.items()):
                red, green, blue = _pulse_rgb(colour)
                events.append((
                    ("pad", pad, beat),
                    (pad, delay_ms, duration_ms, red, green, blue),
                    occurrence,
                ))
            for led in sorted(led_targets):
                brightness = led_targets[led]
                events.append((
                    ("led", led, beat),
                    (led, delay_ms, duration_ms, brightness),
                    occurrence,
                ))
            for name in sorted(button_targets):
                brightness = button_targets[name]
                events.append((
                    ("btn", name, beat),
                    (
                        name,
                        delay_ms,
                        HEARTBEAT_PULSE_MS,
                        brightness,
                    ),
                    occurrence,
                ))
        events.sort(key=lambda item: (item[2], item[0]))
        return events

    def _queued_drift_seconds(self, tempo, unwrapped):
        scheduled_tempo = self._tempo
        if scheduled_tempo is None or scheduled_tempo <= 0.0:
            return 0.0
        highest = unwrapped
        for occurrence in self._scheduled.values():
            if occurrence > highest:
                highest = occurrence
        for _event_id, _pulse, occurrence in self._pending:
            if occurrence > highest:
                highest = occurrence
        remaining_beats = max(0.0, highest - unwrapped)
        old_seconds_per_beat = 60.0 / scheduled_tempo
        new_seconds_per_beat = 60.0 / tempo
        return remaining_beats * abs(
            new_seconds_per_beat - old_seconds_per_beat
        )

    def _drain_pending(self, surface, tempo, unwrapped):
        pending = self._pending
        if not pending:
            return
        pad_appender = getattr(
            surface, "append_flash_pulses", None
        )
        led_appender = getattr(
            surface, "append_led_pulses", None
        )
        button_appender = getattr(
            surface, "append_button_pulses", None
        )
        if not callable(pad_appender) or not callable(led_appender):
            self._pending = ()
            return
        seconds_per_beat = 60.0 / tempo
        batch = pending[:BLINK_MAX_PULSES]
        remainder = pending[BLINK_MAX_PULSES:]
        pad_batch = []
        led_batch = []
        button_batch = []
        for event_id, pulse, occurrence in batch:
            delay_ms = int(
                round(
                    max(0.0, occurrence - unwrapped)
                    * seconds_per_beat
                    * 1000.0
                )
            )
            if event_id[0] == "pad":
                pad, _old_delay, duration, red, green, blue = pulse
                pad_batch.append((
                    event_id,
                    (pad, delay_ms, duration, red, green, blue),
                    occurrence,
                ))
            elif event_id[0] == "led":
                led, _old_delay, duration, brightness = pulse
                led_batch.append((
                    event_id,
                    (led, delay_ms, duration, brightness),
                    occurrence,
                ))
            else:
                name, _old_delay, duration, brightness = pulse
                button_batch.append((
                    event_id,
                    (name, delay_ms, duration, brightness),
                    occurrence,
                ))
        sent = True
        if pad_batch:
            sent = pad_appender(
                [pulse for _id, pulse, _occ in pad_batch]
            ) and sent
        if led_batch:
            sent = led_appender(
                [pulse for _id, pulse, _occ in led_batch]
            ) and sent
        if button_batch and callable(button_appender):
            sent = button_appender(
                [pulse for _id, pulse, _occ in button_batch]
            ) and sent
        if not sent:
            return
        for event_id, _pulse, occurrence in batch:
            self._scheduled[event_id] = occurrence
        self._pending = tuple(remainder)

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
        tempo, unwrapped = timeline
        key = (
            self._tracker.epoch,
            self._tracker.revision,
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
                event_id: occurrence
                for event_id, occurrence
                in self._scheduled.items()
                if occurrence >= prune_before
            }
            if (
                self._queued_drift_seconds(tempo, unwrapped)
                > BLINK_TEMPO_REBASE_SECONDS
            ):
                self.clear(force=True)
                self._schedule_key = key
        if self._pending:
            self._drain_pending(surface, tempo, unwrapped)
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
        self._tempo = tempo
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
        self._pending = tuple(new_events[BLINK_MAX_PULSES:])
        pad_appender = getattr(
            surface, "append_flash_pulses", None
        )
        led_appender = getattr(
            surface, "append_led_pulses", None
        )
        button_appender = getattr(
            surface, "append_button_pulses", None
        )
        pad_batch = [
            (event_id, pulse, occurrence)
            for event_id, pulse, occurrence in send_events
            if event_id[0] == "pad"
        ]
        led_batch = [
            (event_id, pulse, occurrence)
            for event_id, pulse, occurrence in send_events
            if event_id[0] == "led"
        ]
        button_batch = [
            (event_id, pulse, occurrence)
            for event_id, pulse, occurrence in send_events
            if event_id[0] == "btn"
        ]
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
        if sent:
            for event_id, _pulse, occurrence in send_events:
                scheduled[event_id] = occurrence
        else:
            self._pending = tuple(new_events)


def _pulse_rgb(colour):
    if isinstance(colour, PadColour):
        rgb = colour.rgb
    else:
        rgb = tuple(colour)
    red, green, blue = (
        max(0, min(127, int(channel))) for channel in rgb
    )
    return red, green, blue
