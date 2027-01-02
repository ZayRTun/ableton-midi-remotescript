# Global idle beat readout

The F1 display settles to a contextual idle value after every transient, but
while the song is playing the display just repeats the layer's page, selection,
bank or menu value. The performer asked for the covered 2-digit display to show
the global song beat when the controller is untouched and the transport is
running, without disturbing interaction feedback, latched errors, holds or
layer-specific idle values when the transport is stopped.

## Decision

- After 5.0 s with no controller input while `Song.is_playing` is true, the
  display idle value becomes the current song beat as a single digit 1-4.
  The threshold is `IDLE_BEAT_TIMEOUT_SECONDS = 5.0` in `controller.py`.
- The readout is global across every layer and mode: Session, Mixer/Track,
  Device, Sequencer Keys, Sequencer Steps, and the open Settings Menu when
  idle. Per-layer `display_idle_value` stays unchanged; while the beat is not
  active every layer renders exactly its previous idle value (Session send
  slot, Keys selection/scale code, Steps page, Device bank, Settings menu
  value/code alternation, etc.).
- The beat uses the global song transport, four beats per bar:
  `beat = int(floor(max(0.0, Song.current_song_time))) % 4 + 1`. It is shown
  as the right digit only with the left digit off, i.e. display value strings
  `" 1"` through `" 4"` (`display_parts` yields `(" ", "1")` etc.), never as
  zero-padded `"01"`. The beat follows the song transport, not the selected
  clip's loop or the layer's page.
- `HidController._refresh_display` computes the beat idle value before calling
  `DisplayState.refresh(None, idle, allow_idle_early=beat is not None)`. The
  controller tracks idle state with its injected `self._clock` and backend
  calls `song_is_playing`, `song_current_time` and `song_tempo`; no layer
  handler knows about the readout.
- The beat idle is explicitly allowed before any display transient has been
  shown. `DisplayState.refresh` gains an opt-in `allow_idle_early` flag passed
  only while the beat value is active; all other callers keep the existing
  transient-first layer-idle gate (`_has_shown_value`). Once an early idle
  beat is selected, `DisplayState` marks normal idle values eligible so
  transport stop or the next input restores the layer idle display (Session
  send slot `01`, Steps page, Keys selection, etc.) instead of leaving the
  beat stuck.
- Precedence is unchanged. `DisplayState` transient (2.0 s) > transport step >
  latched error > idle value; display hold suppresses the beat, and errors and
  holds must never be hidden by it. A 2 s transient expires to the normal idle
  value first; the beat takes over only once the 5 s quiet period is also met.
  An input event while the beat is visible restores the normal/idle or
  interaction display promptly.
- The idle timer is reset by any controller input event: `PadPress`,
  `PadRelease`, `ButtonPress`, `ButtonRelease`, `EncoderDelta`, `KnobValue`,
  `FaderValue`, and by a layer switch. `Refresh` events and song-time callback
  ticks are not input activity. While any controller input is held
  (`_has_pressed_input_state`, including held pads/buttons/modifiers and
  SHIFT), the controller keeps resetting the idle timestamp, so the 5 s quiet
  period starts after release.
- Transport start (`is_playing` false -> true) resets the idle timer to now,
  so the beat appears 5 s after play starts rather than immediately. A seek,
  detected as a large `Song.current_song_time` discontinuity relative to the
  expected tempo-based advance (at least 2 beats of jump and deviation),
  resets the timer; normal song-time jitter and ordinary playback advance do
  not. Transport stop immediately makes the beat unavailable and the normal
  idle display returns.
- Timing uses the existing Python controller tick display refresh (Q1 choice
  A). The display beat changes on the next controller/display refresh after a
  beat boundary (poll/song-time tick scale, roughly 50-80 ms), and no helper
  protocol command is added. That latency is accepted because the readout is
  an informational idle display, not a metronome; beat-accurate animation
  stays on the existing helper pulse path (SYNC heartbeat, blinks, playhead).

## Considered Options

- **Per-layer idle beat**: rejected. Each layer handler would need to know
  transport, quiet time, held input and seek state, duplicating the same rule
  in six places and risking layer-by-layer drift; keeping selection in the
  controller gives one global rule for free.
- **Helper display scheduling / helper pulse protocol**: rejected. The helper
  is a dumb frame writer and extending its protocol with timed display
  commands would grow the helper/controller contract for an informational
  readout; the Python controller tick already refreshes the display and Q1
  accepted the resulting boundary latency.
- **Bar/page or compound readout (for example bar plus beat or beat plus
  page)**: rejected. The display has only two 7-segment digits and layer idle
  values already use both; a compound value would compete with page/selection
  idle feedback and be harder to read at a glance. The single right digit 1-4
  keeps the beat legible and leaves the left digit blank.
- **Always show the beat while playing, or show it immediately on transport
  start/input**: rejected. It would hide page/selection/bank idle feedback
  during interaction pauses and make the display jump on every start; the
  5 s quiet gate keeps normal idle visible until the performer is genuinely
  inactive.
- **Reset the idle timer on every tick or refresh**: rejected. Song-time
  callbacks and `Refresh` events (track/slot/clip updates, periodic polls)
  fire without performer activity and would keep the beat hidden indefinitely.

## Consequences

- `HidController` shows the current layer number (Session `01`) as a 2.0 s
  startup transient when the script loads, so the display is never blank
  before playback or the first input. On a cold start the beat therefore
  follows that transient: the startup layer number shows first, normal layer
  idle applies once the transient expires after 2.0 s, and the beat takes
  over after 5 s quiet (5 s after transport start when it is already playing
  at launch). Once the beat has appeared, stopping transport or any input
  restores the normal interaction/layer idle display (for example Session
  send slot `01`); normal contextual idle values stay gated behind a
  transient or that early beat for every other caller.
- Normal interaction feedback is unchanged: knob/fader values, encoder and
  pan/page transients, layer numbers, bank numbers, error codes and held
  control values keep their current display behavior; existing tests that
  play for less than 5 s are unaffected.
- The display has a documented accepted latency of up to one controller tick
  after a beat boundary and after transport/seek edges; hardware verification
  covers the 5 s threshold, single-digit readout, input/transient/error/hold
  precedence, stop behavior and seek reset.
- No per-layer `display_idle_value`, `F1Bridge`, helper or Settings Menu code
  changes are required. The Settings Menu idle alternation simply yields to
  the beat when idle while playing, and resumes when input or stop returns.
