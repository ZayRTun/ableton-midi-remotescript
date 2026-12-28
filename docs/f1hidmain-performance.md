# F1HidMain performance and latency measurements

Measurements recorded on 2026-12-24 for ticket #34 on:

- macOS 27.2.1 (build 26B131), Apple M1 Pro, 8 cores.
- Real Traktor Kontrol F1 connected: serial `E56F529B`, USB VID/PID
  `0x17CC/0x1120`, HID usage page `0xFF01` (native mode).
- Live 12.4.17 was running in the background with the legacy `F1Main` /
  `F1Bridge` Remote Scripts loaded (including the legacy `F1Main/f1-hid-helper`
  sending keepalives to the same IAC bus). That background load and the
  shared machine (load average roughly 4-9 during measurements) are a caveat
  on the absolute numbers; the relative measurements and all hardware writes
  still exercise the real F1 USB output path.
- Python controller measurements use Python 3.11.15 to match Live 12's
  embedded Python.

The helper measurements were taken **sequentially** after building
`F1HidMain/f1-hid-helper` with `bash F1HidMain/build_helper.sh`.

## 1. Helper cadence scheduling (code inspection and fix)

While auditing the helper against the 60 Hz output target, the fixed 10 ms
`CFRunLoopRunInMode(..., 0.01, 0)` polling slice was found to quantize dirty
frame writes: a 16 ms (60 Hz) deadline could only be serviced on the next
10 ms tick (typically 20 ms = ~50 Hz), and a 33 ms (30 Hz) deadline on a
40 ms tick (~25 Hz).

Fix in `F1HidMain/helper/src/main.rs`:

- Compute the wait from the next frame/keepalive deadline
  (`loop_wait`), capped at 10 ms for exit/signal latency.
- Wake the run loop from the stdin reader thread (`CFRunLoopWakeUp`) when a
  frame command or `quit`/EOF arrives, so frames are written on their
  deadline instead of an arbitrary poll boundary.
- Rust unit test `loop_wait_hits_frame_and_keepalive_deadlines` asserts exact
  16 ms / 33 ms / 4 ms write offsets for 60 / 30 / 240 FPS and the keepalive
  deadline (15 tests total in `cargo test`).

Actual USB report write timestamps are not exposed by the helper (there is no
per-write log or stats command), so the measurement below is host-side frame
delivery plus write-error checking rather than an oscilloscope capture of the
USB bus. The helper's scheduling math is covered by the Rust test above and
all streamed commands were accepted by the running helper (`--verbose`
reported one `ok` per command and zero write errors).

## 2. Helper CPU, memory and frame delivery

Method:

- A Python driver spawns `F1HidMain/f1-hid-helper` in bridge mode, reads the
  `READY midi=...` line, checks `ping` -> `PONG`, then drives commands on
  stdin.
- `stream` mode sends `fps * duration` animated frames. Each frame sends 16
  `pad` RGB updates (all 16 pads changing), one `disp` mask update with dot,
  one `btn sync` update and one `bottom 1` update (19 lines/frame). This is
  heavier than normal F1HidMain animation, which only repaints changed state.
- The driver paces frames with a sleep/busy-wait hybrid and records lateness
  relative to its own target schedule. That lateness is the Python driver's
  scheduling jitter, not helper output jitter.
- Helper CPU and peak RSS are read after `wait()` with
  `resource.getrusage(RUSAGE_CHILDREN)` (user+sys time and `ru_maxrss`),
  including helper startup (`READY` took 23-30 ms) and exit.
- `idle` mode keeps the helper attached for 10 s with no stdin frames (only
  the attach frame and 1 s keepalive writes).
- `--fps 30` selects the 30 Hz fallback.
- The 200k-update burst sends single-line pad updates as fast as possible to
  check stdin/pipe throughput and frame coalescing (no per-update USB write
  burst).

Results:

| Run | Frames / commands | Achieved driver rate | Driver lateness median / p95 / max | Helper CPU user+sys | % of one core | Max RSS | Exit |
|---|---:|---:|---|---:|---:|---:|---:|
| Idle 10 s | 0 / 0 | n/a | n/a | 0.026 + 0.066 = 0.093 s | 0.93% | 7.75 MB | 0 |
| 60 Hz stream 10 s | 600 / 11,400 | 60.07 Hz | 3.80 / 6.07 / 12.19 ms | 0.063 + 0.234 = 0.297 s | 2.98% | 7.78 MB | 0 |
| 30 Hz fallback stream 10 s | 300 / 5,700 | 30.09 Hz | 6.30 / 8.74 / 11.85 ms | 0.046 + 0.145 = 0.191 s | 1.92% | 7.73 MB | 0 |
| `--verbose` 60 Hz 3 s | 180 / 3,420 | 60.33 Hz | 3.69 / 6.33 / 7.08 ms | 0.028 + 0.090 = 0.118 s | 3.94% | 7.67 MB | 0 |
| 200k-update burst | 200,000 updates | 1,091,106 updates/s (0.183 s) | n/a | 0.234 s over ~0.29 s | 79.82% | 7.56 MB | 0 |

Additional observations:

- `READY` handshake latency: 23.0-30.2 ms across runs; `ping` -> `PONG`
  round trip: 0.020-0.037 ms.
- `quit` exit latency (including clearing lights): 8.6-20.8 ms.
- The `--verbose` 3 s run logged 3,420 `ok <command>` lines, one for every
  command, plus `attached F1 E56F529B`; there were zero `ERROR`, write-error,
  crash or traceback lines.
- RSS stays flat at about 7.6-7.8 MB across idle, 60 Hz, 30 Hz, verbose and
  burst runs.
- Coalescing: 200,000 frame updates were parsed in ~0.18 s (~1.09M lines/s)
  while the 60 Hz scheduler limits actual USB frame writes to the configured
  deadline. All runs exited cleanly with code 0 and wrote the final clear
  frame on exit.

Caveat: visible LED/display flicker at 60 Hz cannot be judged without a human
watching the hardware. The 30 Hz fallback (`--fps 30`) is verified to start,
deliver frames, answer ping and exit cleanly, but the decision to use it on a
flickering unit remains a manual visual check (see the checklist).

## 3. Python controller event handling latency

Method:

- Headless `F1HidMain.controller.HidController` driven by
  `F1HidMain.events` semantic events, with `tests/fakes/live.py`
  (`FakeSong`/`FakeTrack`/`FakeDevice`), `tests/fakes/f1hid.py`
  `FakeSurfaceOutput` and `F1HidMain.backend.LomLiveBackend`.
- Timed with `time.perf_counter_ns()` around the `controller.handle(...)`
  call(s) for one logical gesture (after 25-50 warm-up iterations), 1,000
  iterations per scenario except 500 for `Refresh` and 20,000 for the pure
  translator microbenchmark. Numbers are microseconds per gesture.
- This measures controller + backend-adapter + feedback-encoding work against
  in-memory fakes. It does **not** include real Live LOM calls, real
  ControlSurface output/MIDI delivery, or helper pipe/USB time.

| Scenario | Handle calls per iteration | Mean (µs) | Median (µs) | p95 (µs) | p99 (µs) | Max (µs) |
|---|---:|---:|---:|---:|---:|---:|
| Session pad tap (launch/restart) | 2 (`PadPress`,`PadRelease`) | 212.29 | 203.65 | 267.46 | 356.25 | 752.54 |
| SHIFT layer-menu switch | 4 (SHIFT down, pad down/up, SHIFT up) | 297.99 | 285.69 | 386.38 | 451.08 | 3,950 |
| Device 14-bit knob translate + write | 2 CC + 1 `KnobValue` | 21.04 | 20.25 | 22.29 | 37.21 | 139.67 |
| Steps step-pad toggle/commit | 2 (`PadPress`,`PadRelease`) | 197.21 | 195.04 | 248.96 | 340.29 | 6,235 |
| Transport SYNC tap | 2 (`ButtonPress`,`ButtonRelease`) | 6.53 | 5.96 | 7.50 | 18.58 | 157.54 |
| `Refresh` full feedback render | 1 (`Refresh`) | 174.58 | 167.60 | 208.71 | 300.92 | 452.62 |
| Steps encoder turn | 1 (`EncoderDelta`) | 88.19 | 75.21 | 95.50 | 162.08 | 9,397 |
| `ControlTranslator` pad + 14-bit LSB | 2 `translate_cc` calls | 1.09 | 1.04 | 1.12 | 1.25 | 86.58 |

Interpretation:

- Typical controller dispatch is well under 1 ms (medians 6-286 µs in these
  fake-backed scenarios); the occasional multi-ms max values are Python GC or
  OS scheduling outliers in this run.
- The 14-bit knob path confirms `ControlTranslator` combines the MSB/LSB pair
  in ~1 µs and only then dispatches a parameter write (the Device scenario
  alternated values that produced real `F1: P0 — <value>` writes).
- These numbers leave ample headroom under the 16 ms 60 Hz frame budget, but
  real Live LOM write and CoreMIDI costs are not measured by this benchmark.

## 3b. UI responsiveness hardening (2026-12-25)

Real-F1/Live testing showed Live UI lag while turning Drift knobs. The
high-rate HID report stream was being forwarded one-for-one to 14-bit MIDI,
and each Python event re-read every device parameter, wrote the Live
parameter, updated the display, and updated Live's status bar.

The hardening changes are:

- The Rust helper coalesces knob/fader MIDI updates to ~60 Hz (latest value
  wins) and skips output resends when an input report repeats unchanged
  state. Pads, buttons and the encoder stay immediate.
- The Live shell coalesces analog events to ~60 Hz, throttles the song-time
  listener so it does not duplicate the poll tick, and relies on one
  controller tick per poll interval. Live's `_Framework.Defaults.TIMER_DELAY`
  is 0.1 s, so these `Task` loops effectively run on Live's ~10 Hz
  `update_display` cadence, not a 20 Hz/60 Hz Python cadence.
- `DeviceControls` caches parameter context and only does a full Live
  parameter/bank scan on device/track changes, explicit refresh, or a 1 s
  safety refresh; knob writes update the cached value locally.
- `F1HidSurface` deduplicates unchanged pad, button, bottom-LED and display
  commands and resets its cache on clear/helper restart. This removes most
  repeated per-tick helper pipe writes.
- Session/Mixer analog faders/knobs use a cheap track-identity check instead
  of re-reading the full 4x4 Session Window on every event; their feedback
  status updates use the throttled `show_control_status` path.

Python suite: 1412 tests OK; Rust helper: 17 tests OK.

## 3c. Beat-synced Keys clip flashes (2026-12-25)

Manual F1/Live testing showed that fast hi-hat note flashes in Drum Keys
looked random while slower kick/snare flashes looked synced. The cause was
the Python timer cadence: Live's `_Framework` calls `update_display()` with
`Defaults.TIMER_DELAY = 0.1` s, so both the main poll task and the added
fast task effectively ran at ~10 Hz. Even with playback-position crossing,
an onset could be painted up to ~100 ms late, which is very visible on
16th-note hi-hats.

Fix and reliability follow-up:

- Keep Keys clip flash timing out of the slow Python paint loop. Upcoming
  clip note onsets (within a ~0.75 s lookahead, converted from beats using
  `Song.tempo`) are sent to the Rust helper as per-note pulse deadlines.
- `ClipPlaybackTracker` smooths Live's stepped or frozen
  `clip.playing_position` with the monotonic clock between observations,
  corrects meaningful phase drift from live observations, and resyncs on
  seeks or clip/tempo/loop changes.
- Python uses append-only `pulse` commands (`append_flash_pulses`) for each
  new note occurrence and identifies occurrences by loop index, so each hit
  is queued once instead of replaced on every tick; `pulseclear` runs only on
  stop, seek, or schedule changes. This removes the reschedule churn that
  made fast 16-note hi-hat patterns jitter or drop out.
- The helper stores pulse deadlines (`pulse`, `pulsereplace`, `pulseclear`),
  wakes its loop at the next pulse transition, renders the 50 ms blue clip
  pulse directly on its 60 Hz output frames, and forces an immediate frame
  write on pulse start/end edges even between regular frame slots, so rapid
  hi-hat onsets do not wait for the next 60 Hz write.
- The helper never overrides a white pad, preserving the active-selection
  indicator.
- Pad-held chord notes remain lit bright green by the Python render while the
  root pad is held and clear immediately on release; clip playback pulses use
  bright blue `(0,0,127)` so the two feedback layers stay visually distinct.
  Only clip playback pulses use the helper scheduler.

Python suite: 1420 tests OK; Rust helper: 21 tests OK.

## 3d. Feedback layering and Keys/Steps caches (2026-12-27)

### Correctness changes

- Selection/held state no longer changes the clip pulse schedule: all visible
  pitches map to pads regardless of the white active-selection pad, and the
  helper keeps white on top. Pressing pads while a clip plays no longer sends
  `pulseclear` or rebuilds queued pulses.
- The controller now owns pulse invalidation: SHIFT overlay open/close, layer
  changes, helper resend/restart, and surface clears call every handler's
  `invalidate_feedback_cache()`. Keys forgets its local schedule so the next
  refresh requeues upcoming pulses; Steps resets its per-pad render cache.
- Playback tracker phase corrections bump a revision counter, which changes
  the pulse schedule key and rebases queued helper pulses. Tempo changes
  update the rate without resetting the epoch; expected observation progress
  integrates the rate history per interval so large tempo jumps do not
  trigger false resyncs. Queued pulses are rebased only when accumulated
  tempo drift for the furthest queued onset exceeds 15 ms.
- Muted clip notes are skipped. Strummed encoder auditions flash each pad when
  its note actually fires.
- Palette: third role is red `(127,0,0)`/dim `(32,0,0)`, replacing cyan so
  cyan and green are not mixed on pads; held/audition feedback stays green
  and clip pulses use blue `(0,0,127)`.

### Cache and renderer changes

- `F1HidMain/clip_index.py` builds immutable per-step note buckets, pitch
  sets, and long-note continuation sources once per clip revision. The shared
  Sequencer model exposes that index; Keys chord presence caches per pitch
  set and Steps step-event/continuation lookups are O(1).
- Keys flash scheduling caches prepared note descriptors per clip revision and
  visible pad map, keeps a scheduled-event horizon, and only rebuilds events
  when refilling the lookahead (minimum 0.25 s remaining), when schedule
  inputs change, or while draining a >64-pulse backlog. Unsent overflow
  events are retained in order and retimed to the current timeline when the
  next batch drains, so near-term pulses are never dropped by the moving
  grace window.
- Steps render caches per-pad colours and skips unchanged pad commands;
  breathing level and recording state are read once per render.
  `StepsSubMode.tick` reads the loop state once and passes it to playback
  refresh.
- Controller periodic ticks open a per-tick backend memo for expensive stable
  Live lookups (highlighted slot, selected track, selected track mode, and
  selected clip slot). Microtasks within one `tick()` or `tick_keys_notes()`
  share one resolution; event-time lookups remain uncached so selection
  changes are immediate.
- Steps playhead uses the monotonic `ClipPlaybackTracker` with a half-step
  resync threshold; auto-follow follows predicted step transitions.
- External clip-note edits are detected by a bounded 1 s content poll in
  `SequencerEngine.poll_external_change`; our own mutations update immediately
  via `reload_clip_state`.
- Python 3.11.15 dense-clip benchmark (fake backend, no Live LOM/USB; 64-step
  clip with a 4-note chord on every 16th, 256 notes; 100 iterations, GC
  disabled, shared machine load average about 10, medians in microseconds):

| Path | Before (`c09b9d3`) | After | Speedup |
|---|---:|---:|---:|
| Keys Chords `tick_keys_notes()` | 32,155 | 81 | ~400x |
| Keys `render_pads()` | 29,772 | 459 | ~65x |
| Keys `_clip_flash_schedule()` | 29,820 | 328 | ~91x |
| Steps `controller.tick()` | 1,378 | 392 | ~3.5x |
| Steps `render_pads()` | 2,219 | 200 | ~11x |

The absolute timings include host contention and fake-surface call recording;
the relative improvement is the relevant result. Before this change, a dense
Chords clip could spend tens of milliseconds per Python tick in
`_visible_pitch_pads()`/`_chord_is_present()` scanning every note for all 16
pads. The after numbers leave the 16 ms/100 ms frame paths dominated by real
Live API/serial I/O rather than Python note scanning.

Python suite: 1598 tests OK; Rust helper: 22 tests OK.

## 3e. Helper-pulsed Steps playhead (2026-12-27)

Manual testing showed the running Steps playhead looked laggy: it was painted
from the Python base frame, and Live's embedded framework runs
`update_display()` at `Defaults.TIMER_DELAY = 0.1` (~10 Hz), while a 16th
step lasts 125 ms at 120 BPM — each step lit 25-100 ms late with drifting
phase, and faster tempos skipped steps visually.

Fix: the playhead is now scheduled through the same helper pulse pipeline as
Keys clip flashes. `StepsSubMode` tracks the playhead on its monotonic
`ClipPlaybackTracker` and queues one yellow `(127,127,0)` pulse per upcoming
step boundary (duration = one full 16th step) with a ~0.75 s lookahead,
0.25 s refill horizon, 15 ms tempo-drift rebase, and the same
retention/invalidation lifecycle as Keys pulses (page jumps, seeks, loop and
clip changes, SHIFT round-trips, Settings Menu, helper restarts, stop). The
Python render no longer paints `STEP_PLAYHEAD`; the base frame keeps content
colours, so playhead movement causes no Python pad writes at all. The pulse
overlays recording red like the old precedence, and the helper's white guard
keeps a held step white. Auto-follow and the running-page S LED still use the
Python-side predicted step.

Python suite: 1602 tests OK; Rust helper: 22 tests OK.

## 3f. Beat-synced blinks on the pulse pipeline (2026-12-27)

The remaining Python-sampled blink phases (Session/Mixer pending-stop S LEDs,
Session queued-clip and recording pad blinks) landed 0-100 ms late and
unevenly on the ~10 Hz tick. They now ride the same helper pulse pipeline:
`F1HidMain/blink.py` adds a shared `BeatBlinkScheduler` (monotonic song-time
tracker, one pulse per beat boundary bright for the first half-beat, 0.75 s
lookahead, 0.25 s refill horizon, 20 ms tempo-drift rebase, retention and
invalidation lifecycle) used by the Session and Mixer handlers. The helper
protocol gained `ledpulse <1-4> <delay> <duration> <brightness>` with a
generalized pulse target (pad RGB or bottom LED brightness, separate edge
masks). Base frames keep blinking targets off while the transport runs; the
free-running Python blink remains the stopped-transport fallback.

Python suite: 1603 tests OK; Rust helper: 24 tests OK.

## 3g. Transport heartbeat and scoped pulse clears (2026-12-27)

The SYNC button LED now beats on the song beat grid while the transport runs
(dim base, bright 100 ms `btnpulse` per beat) via the shared
`BeatBlinkScheduler`; stopped keeps the LED off. The helper protocol gained
`btnpulse <name> <delay> <duration> <brightness>` for the eight top-button
LEDs (offset + edge-mask bit per button) and scope-aware `pulseclear`
(`pads` / `leds` / `buttons`, bare `pulseclear` = all).

The scoped clears fix a real hazard the heartbeat exposed: independent
schedulers share one helper pulse queue, and a global `pulseclear` from any
one of them wiped the others' pulses while their refill early-outs kept them
from noticing (reproduced: session blink pulses silently disappeared one
tick after a heartbeat re-key). Each scheduler now clears only its own
segment — Keys flashes and the Steps playhead clear `pads`, Session/Mixer
blinks clear `pads leds`, the heartbeat clears `buttons` — and the full
clear stays reserved for controller-level surface resets (SHIFT, layer
change, helper restart) which invalidate every scheduler at once.

Python suite: 1607 tests OK; Rust helper: 27 tests OK.

## 3h. Heartbeat root cause: wrapped timeline position (2026-12-27)

The first heartbeat build pulsed randomly and stayed mostly dim on real
hardware. Root cause: `BeatBlinkScheduler._song_timeline` used
`ClipPlaybackTracker.advance()`'s return value as the timeline position —
but that value is the position **wrapped modulo the tracker's loop length**,
and the blink tracker uses a one-beat loop, so after the first beat wrap the
scheduler received only the 0-1 beat fraction and kept scheduling pulses
from it (wrong beats, wrong delays, re-sent repeatedly). The Keys flash and
Steps playhead schedulers never hit this because they read
`tracker.unwrapped` directly.

Fixes, all verified by a seeded jitter simulation (±60/±120 ms read wobble,
60 ticks over 3 s):

- Use `tracker.unwrapped` (the continuous beat position) for scheduling.
- The blink tracker gets a 100 ms phase deadband and a seek-sized resync
  threshold (`ClipPlaybackTracker` gained an optional
  `phase_deadband_seconds`), so song-time read wobble is absorbed instead
  of chased. Result: 0 clears/rebases in the simulation (the pre-fix churn
  cleared ~15 times per second).
- Rebase on measured timing error of queued pulses (>25 ms) rather than
  tracker revisions; the error metric skips beats already in progress
  (their recorded fire time is in the past by design and previously forced
  a false rebase every beat).
- Rebuilds always include the beat in progress, trimmed to its remaining
  bright time, so any rebase is visually continuous.

Also: long-note breathing is now bar-locked to the clip's beat grid while
the selected clip plays (one swell per bar, tempo-following,
`song_breathing_level` in `long_notes.py`). When the transport or the clip
is stopped the cells hold static at the lowest level — breathing depicts a
sounding note, so a silent clip does not animate (this also removes the
periodic repaints the old free-running wall-clock cycle caused while
idle). The old wall-clock `breathing_level` helper was deleted.
Breathing stays on the base frame: its level changes are ~1 s apart at
120 BPM, which the ~10 Hz tick oversamples, so the pulse pipeline would add
cost for no visible gain.

Python suite: 1609 tests OK; Rust helper: 27 tests OK.

## 4. What is not measured automatically

- Physical input -> IAC MIDI -> Live -> feedback latency. The worktree helper
  binary does not have macOS Input Monitoring permission in this environment
  (see the verification checklist), and no human physical press was available.
  Manual procedure: grant Input Monitoring, run `--watch --verbose` to observe
  input receipt, and use a timestamped MIDI monitor on IAC `Bus 1` plus a
  visual/audio check in Live to measure end-to-end latency.
- Real visible flicker/refresh stability of pads/display at 60 Hz and 30 Hz.
  Manual procedure: run continuous animation in Live (queued/playing clips,
  breathing long note, moving playhead) for at least 60 s in dim light and
  watch for flicker or blanking; compare with `--fps 30` fallback.
- Real Live scheduling/task jitter. See the verification checklist manual
  section; record observed values there when hardware testing is performed.
