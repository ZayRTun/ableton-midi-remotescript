# F1HidMain installation and setup (HID-native F1 controller)

`F1HidMain` is the HID-native control-surface package for the Native
Instruments Traktor Kontrol F1 (mk1) on Ableton Live 12 on macOS. It uses its own
dumb Rust HID helper.

- **Input:** the helper reads the F1's native 22-byte HID input report and
  sends a fixed MIDI CC map on channel 13 (zero-based 12) to IAC
  `IAC Driver Bus 1`. Pads, buttons (including SHIFT) and the encoder are
  7-bit; knobs and faders are 14-bit MSB/LSB CC pairs.
- **Output:** the script sends line-oriented frame commands (`pad`, `btn`,
  `bottom`, `disp`, `clear`, `resend`, ...) over the helper's stdin. The
  helper owns the F1's 81-byte RGB/display output report, targets 60 Hz with
  coalescing (a 30 Hz fallback is available), resends the frame after every
  input report, and keeps the frame alive every second.
- **No Controller Editor template or pages:** SHIFT is a normal input and
  opens the layer menu (Session, Mixer/Track, Device, Sequencer). Do not
  configure a Controller Editor template for `F1HidMain`.
- **Tickets/features:** four SHIFT-menu layers (Session, Mixer/Track,
  Device, Sequencer Keys/Steps), exact RGB pad colours, 2-digit 7-segment
  display, V2 parity step editing/long notes/dim-pad pick/presets/scale/
  chords/recording/playback, V2 live-show safeguards, and Humanization
  (Velocity Variation, Chords layer Strum and Voicing Tilt via the hold-BROWSE
  Settings Menu).

The legacy `F1Main` package, its Controller Editor template and its own
setup/checklist docs (`setup.md`, `manual-verification-checklist.md`,
`hid-mode.md`) were removed in the 2026-12-27 cleanup (git history retains
them); the V1/V2 design-history docs (`control-framework.md`, `specs/`,
`research/`) stay unchanged, while current-behavior
docs (`current-features.md`, this setup guide,
[f1hidmain-humanization.md](f1hidmain-humanization.md), and the verification
checklist) track the current `F1HidMain` behavior.
`F1Bridge` is still required for audible audition and recording notes.
Hardware verification evidence and the manual checklist are in
[f1hidmain-verification-checklist.md](f1hidmain-verification-checklist.md);
performance measurements are in
[f1hidmain-performance.md](f1hidmain-performance.md).

## 1. Requirements

| Requirement | Details |
|---|---|
| Computer | macOS (Apple Silicon or Intel). Tested on macOS 27.2.1 / Apple M1 Pro. |
| Ableton Live | Live 12 Lite (target Live 12.x; earlier V1/V2 docs target 12.1.11). |
| Hardware | One Native Instruments Traktor Kontrol F1 (mk1), USB VID/PID `0x17CC/0x1120`, native HID usage page `0xFF01`. |
| Rust toolchain | `cargo` available to build `F1HidMain/f1-hid-helper`. |
| Xcode CLT | Only if rebuilding `F1Bridge`'s macOS Swift CoreMIDI helper (`swiftc`). |
| macOS MIDI | Audio MIDI Setup > IAC Driver online with ports `Bus 1` and `from_python`. |
| Permissions | macOS **Input Monitoring** permission for the helper process (or the terminal/Live that launches it) so HID input reports are delivered. |
| NI software | Quit Controller Editor and Traktor; disable `NIHardwareAgent` so it does not compete for the F1. |

## 2. Build the HID helper

From the repository root:

```sh
bash F1HidMain/build_helper.sh
```

The script builds the Rust crate `F1HidMain/helper` in release mode with
`cargo` and copies the binary to `F1HidMain/f1-hid-helper` (executable,
gitignored). It prints `Built <path>/f1-hid-helper`. You need this binary in
the installed package; rebuilding is required after changing the helper
source. `F1HidMain` launches the helper automatically when Live loads the
script.

If `cargo` is missing, the build script exits 1 with
`cargo (Rust toolchain) is required to build the F1HidMain helper.`

## 3. Install the packages

1. Copy the **whole `F1HidMain` folder** (including all `.py` files and the
   built `f1-hid-helper` binary) into Live's User Library Remote Scripts
   folder:

   ```text
   ~/Music/Ableton/User Library/Remote Scripts/F1HidMain
   ```

   The folder name becomes the Control Surface name and must be
   `F1HidMain`; `F1HidMain/__init__.py` exposes `create_instance`.
   The installed folder must be writable: the Settings Menu saves
   `settings.json` next to the script (`F1HidMain/settings.json`) on each
   confirmed edit, and loads it at startup. Deleting that file resets the
   humanization settings to defaults (VEL 8, STRM 12, TILT +6). Per-Set
   sequencer state saves separately to `F1HidMain/sequencer_state.json`
   beside it (see section 7); deleting that file resets every Set's saved
   sequencer state.

2. Keep `F1Bridge` installed as before (Input = None, Output = None). If you
   need to rebuild its bundled helper:

   ```sh
   bash F1Bridge/build_helper.sh
   ```

   Copy the whole `F1Bridge` folder (including `f1bridge-midi-helper`) to the
   same Remote Scripts folder. Do not modify `F1Bridge` or its IAC port name.

3. Remove any legacy `F1Main` (or spike) script folders and Control Surface
   rows from Live. The package was deleted from this repository in the
   2026-12-27 cleanup and must not run alongside `F1HidMain` (both would
   claim the F1 HID device and use `IAC Driver Bus 1`, causing competing LED
   frames and duplicate/conflicting input).

Live has no hot reload: restart Live (or toggle the Control Surface rows
off/on) after copying files or editing the installed script.

## 4. F1 hardware mode and macOS preparation

1. Put the F1 in **native mode** (HID usage page `0xFF01`). The F1 can
   otherwise remain in MIDI mode after using Controller Editor/Traktor.
   - Verify native mode with `F1HidMain/f1-hid-helper --list`; it must show
     `usage_page=0xFF01`. A F1 in MIDI mode does not expose the native HID
     interface (usage page `0xFF01`) and `--list` reports no matching F1.
   - If the F1 is in MIDI mode, press **SHIFT + BROWSE** once to return it
     to native mode. Avoid holding SHIFT and BROWSE together accidentally
     during normal use, because that hardware combination toggles the F1
     between native and MIDI modes.
2. Quit Controller Editor and Traktor while using `F1HidMain`.
3. Disable **NIHardwareAgent** (System Settings > General > Login Items /
   Allow in Background as named on your macOS version) so NI's agent does
   not seize or overwrite the F1 lights.
4. Grant **Input Monitoring** permission when macOS asks for it (System
   Settings > Privacy & Security > Input Monitoring), or to the terminal
   application when running the helper from a shell. If permission is not
   granted, the helper starts with:

   ```text
   warning: Input Monitoring is not granted. Grant it in System Settings > Privacy & Security > Input Monitoring.
   ```

   Output frames (`--test-lights`, bridge mode LED/display writes) still
   work without it, but input reports may not be delivered, so controls do
   nothing. The helper also accepts `--seize` for troubleshooting when
   another process holds the device.
5. If a helper open fails with `IOHIDDeviceOpen failed`, close Controller
   Editor/Traktor, confirm NIHardwareAgent is off, and retry (optionally
   with `--seize`).

## 5. IAC MIDI setup

Open **Audio MIDI Setup > Window > Show MIDI Studio > IAC Driver**:

1. Ensure **Device is online** is checked.
2. Ensure a port named **`Bus 1`** exists (used by `F1HidMain`'s helper).
3. Ensure a port named **`from_python`** exists and keep it unchanged
   (used by `F1Bridge` for audition/recording notes; do not rename it).
4. If an IAC port is missing, click `+` to add and rename it. The helper
   reports the available destinations when its destination is missing:

   ```text
   error: no MIDI destination matches "IAC Driver Bus 1"; available destinations: ["IAC Driver Bus 1", "IAC Driver from_python"]
   ```

   (The exact list reflects the ports configured on that Mac.)

## 6. Ableton Live Control Surface and MIDI Ports

In Live **Preferences > Link, Tempo & MIDI**:

### Control Surface rows

| Row | Input | Output | Notes |
|---|---|---|---|
| `F1HidMain` | `IAC Driver (Bus 1)` | `None` | New HID-native package; helper owns feedback over its stdin pipe. |
| `F1Bridge` | `None` | `None` | Unchanged; launch its bundled helper for audition/recording notes. |

### MIDI Ports

- Enable **Input** for `IAC Driver (Bus 1)` so it is selectable as the
  `F1HidMain` Control Surface input. Leave its **Track** routing off so the
  helper's raw control CCs are not recorded as MIDI notes by tracks.
- Keep `IAC Driver (from_python)` Input **Track** ON for the target track
  that receives F1Bridge audition/recording notes.

### Target track for F1Bridge notes

Configure the audition/recording track as in
[setup.md section 6](setup.md): a MIDI track with MIDI From
`IAC Driver (from_python)` / All Channels, Monitor **In**, Armed, with an
instrument loaded and audible. `F1HidMain` itself does not send notes to
tracks; `F1Bridge` does.

## 7. Load and verify in Live

1. Restart Live after installing/copying `F1HidMain` and its helper.
2. Open `~/Library/Preferences/Ableton/Live <version>/Log.txt` (for example
   `~/Library/Preferences/Ableton/Live 12.1.11/Log.txt`).
3. Expected lines on a healthy load:

   ```text
   F1HidMain: transport=hid destination='IAC Driver Bus 1'
   F1HidMain loaded controls=46
   F1Bridge: helper output ready -> IAC Driver from_python
   F1Bridge loaded
   ```

   Live's status bar briefly shows `F1HidMain loaded` and `F1Bridge
   loaded`; there must be no Python traceback. The script starts on the
   **Session** layer, with the display showing the active send slot once a
   send exists.

4. If `F1Bridge` is missing, the log/status reports
   `F1HidMain: F1Bridge control surface not found; audition will be silent`
   and the display latches error code `90` until the next display action.
   Selection and step editing still work; audition/recording need F1Bridge.

### Global SHIFT overlay: device targets, parameter banks, and track select

Holding `SHIFT` from any layer shows three pad groups:

```text
Top row:      Layer 1-4       (Session / Mixer / Device / Sequencer)
Second row:   Target 1-4      (locked devices)
Bottom rows:  Parameter bank 1-8
```

- **Parameter banks:** bottom two rows show the active device's banks 1-8
  (populated dim amber, active bright white, empty off). Banks above 8 are
  not exposed. Selecting a bank changes the active device's bank and shows
  its number/status.
- **Device targets:** the second row holds up to four locked track/device
  pairs. Press an empty target pad to lock the device currently under Live's
  selected-track/device context (even when another target is active). Press
  an assigned target pad briefly to make it the active target; press the
  active target pad again briefly to unselect it while keeping the slot
  stored (control returns to the current Live context device; in
  Session/Mixer/Track this also drops device-control mode, knobs back on
  lane controls); hold an
  assigned target pad for 2 seconds to clear it. Clearing the active target
  also returns control to the current Live context device. Pressing a target
  pad shows the target device's Live track number on the display (and the
  current track number after unselecting/clearing).
- **Target lock behavior:** an active target changes only the F1's K1-K4 /
  F1-F4 and bank context. It does not change Live's selected track, clip,
  step page, or Keys/Steps mode. Assigned targets are dim blue; the active
  target is bright white.
- **Session/Mixer device-control mode:** in Session and Mixer/Track K/F
  normally control track sends/pans and volumes. Selecting a target or bank
  from the SHIFT overlay switches that layer's K/F to device controls for the
  active target/current device, and pressing the current layer's pad in the
  overlay toggles device-control mode off, or on again when a target is
  active. While engaged, K1-K4 drive bank positions 1-4, F1-F4 stay lane
  volume, and holding `BROWSE` + knob returns the layer's default knob job
  (send in Session, pan in Mixer/Track; the ride also works in default
  mode, so a wrong mode guess never blocks the move); the BROWSE LED is the
  mode lamp.
  Session and Mixer/Track each remember their own engagement and active
  target, so returning through the overlay restores what you left;
  deliberate exits and target unselect are remembered too. The targets
  and both layer memories persist to `device_targets.json` next to the
  script and survive Live restarts by track/device name, including the
  parameter bank last used with each locked target; the state is kept
  per Live Set (Set file path, else Set name; unsaved Sets share one
  bucket), so other projects never inherit a Set's locks (ADR 0005).
  While `SHIFT` is held, overlay layer
  pads show which layers will restore device-control mode: bright white for
  the engaged current layer, dim white for other engaged layers. See
  ADR 0004.
- **Track select with S1-S4:** while `SHIFT` is held, `S1`-`S4` select the
  four lane tracks of the active layer's Session/Mixer track window (or the
  Session window when the current layer has no track window). The current
  layer and Keys/Steps mode do not change; the display shows the
  1-based track number and the status shows `F1: Selected track — <name>`.
  If the selected track has a playing MIDI clip (Drum or Melodic), that
  clip slot becomes the highlighted/selected clip, so after releasing
  `SHIFT` the current Keys or Steps mode is immediately targeting the
  played clip on that track. Selecting a track also arms it exclusively
  (Track Arm ON, other tracks disarmed), and if no clip is playing, normal
  track selection applies (the
  corresponding scene slot on the track). During the SHIFT
  overlay the S1-S4 LEDs show only the selected lane: the selected track's
  S LED is bright and the other lane LEDs are off; selecting another track
  moves the lit LED, and releasing SHIFT restores the active layer's normal
  S LED feedback. A missing lane shows `F1: no track in this lane`; a failed
  selection reports `F1HidMain: failed to select track`. Pressing `S1`-`S4`
  while `SHIFT` is held never triggers their normal layer actions (lane
  stops, page/loop controls, presets, or chord modifiers).
- **SHIFT priority:** pressing `SHIFT` while a step or note is held cancels
  the uncommitted draft/audition, opens the overlay, and ignores the held
  step until release; no partial clip writes occur.
- **Overlay pulse quiescence:** opening the SHIFT overlay clears all
  helper pulses, and while it is open every layer pulse scheduler (Steps
  playhead, Keys clip flashes, Session/Mixer blinks) stays quiesced — even
  when an event refreshes its layer, as SHIFT+S track selection does by
  reloading the model for the newly selected clip. No pulse can draw over
  the overlay; releasing SHIFT requeues everything through the invalidation
  hooks. The transport heartbeat (SYNC button) is button feedback, not pad
  content, and is unaffected.
- Stale targets whose track/device disappears clear safely with an error
  status.

### Per-Set sequencer state (`sequencer_state.json`)

`F1HidMain` stores the performer's chord vocabulary and keyboard position per
Live Set in `sequencer_state.json` next to `settings.json` and
`device_targets.json` in the installed folder. Global preferences (`VE`,
`Sr`, `tL`) still live in `settings.json`; device locks still live in
`device_targets.json`.

- **Saved per Set:** working root and scale, picker layer (Notes or Chords),
  active Chord Set (Scale or Dub), chord formula index for each family
  (scale-bound, Chromatic, Dub), chord inversion (0-2), Rootless, Octave
  Spread, and the melodic window's bottom-left pad MIDI pitch.
- **Transient:** active selection, held pads, pitch-edit state, and the
  previous-scale memory used by in-session Dub toggles are not saved.
- **Set identity:** same as `device_targets.json` — the Set's file path, else
  Set name, else one shared bucket for unsaved Sets. Save As starts a new
  identity; moving or renaming the `.als` loses the saved sequencer state;
  unsaved Sets share their bucket.
- **Restore rules:** loads once on the first Sequencer refresh before scale
  resolution. A selected MIDI clip's own scale still wins; the saved working
  root/scale drives the no-clip/pending path and new empty clip inheritance.
  The saved window pitch converts through the active scale (a pitch not in
  that scale leaves the default window). Invalid individual fields fall back
  to defaults; missing, corrupt, or unknown-version files start clean. A
  restored Dub Chord Set is valid only when the saved working scale is
  Chromatic with no clip, or the selected clip's own scale is Chromatic; if a
  non-Chromatic clip scale wins (or local Chromatic is unavailable on reload),
  Dub auto-disables through the Chromatic-only invariant and the corrected
  state is persisted. The previous scale is not restored across a restart, so
  turning Dub off after restart leaves Chromatic active.
- **Writes:** discrete changes (root/scale, Chord Set, formula, inversion,
  Rootless, Octave Spread, picker toggle, octave jump) write through
  immediately. Melodic window movement from encoder scrolling/selection
  follows is throttled to at most one write per 0.5 s and flushed on the
  periodic tick. Saves are best-effort and never raise into the Live callback
  loop; a failed write leaves the in-session state active.

### Keys view playing and recent-note highlight

In Keys view (Melodic Notes, Melodic Chords, and Drum), feedback uses three
visually distinct layers so they do not cancel each other:

- **User-held/auditioned notes:** bright green `(0, 127, 0)`, shown while a
  pad is held and for about 0.05 s after an encoder-push audition. A strummed
  encoder audition lights each chord-tone pad when that note actually fires,
  not all tones on the press.
- **Clip playback onsets:** bright blue `(0, 0, 127)`, delivered by the Rust
  helper as 50 ms pulses. Blue is distinct from held/audition green, so a
  clip note hitting a pad that is already green from a held chord is visible.
- **Active selection:** bright white, always on top. The helper never
  overrides a white pad with a pulse; the pulse is still queued so it appears
  if the selection moves away while the pulse is active.

The Keys palette keeps green for feedback and matched steps and does not use
cyan on pads: third-role pads are red `(127, 0, 0)` (dim `(32, 0, 0)`) instead
of the old cyan/teal, because cyan and green are hard to distinguish on the
F1 pads. Root is warm yellow, fifth fuchsia, seventh violet.

Clip flashes are queued once per note occurrence to the Rust helper with a
~0.75 s lookahead on a monotonic playback timeline (synced to song tempo and
live clip position), and the helper writes pulse start/end edges immediately,
so 16-note hi-hat patterns and fast notes stay beat-synced instead of
depending on the slower Live Python timer. The schedule is independent of
pad selection/held state, so pressing or releasing pads never clears or
rebuilds the clip pulse queue. Muted clip notes do not pulse. Phase
corrections bump the schedule revision and requeue clip pulses with
corrected timings; tempo moves update the tracker rate continuously and
queued pulses are rebased only when the accumulated timing error exceeds
15 ms. Large simultaneous onset bursts retain overflow pulses in order and
drain them on the next feedback tick instead of dropping them past the late
window. Hard seeks, loop/clip changes, SHIFT overlay round-trips, and helper
restarts invalidate and requeue pulses cleanly. Pads do not stay lit for the note duration and there is no
after-release trail; releasing an F1 pad clears its held flash immediately.
In the Chords layer, holding a root chord pad keeps the other matching
chord-tone pads green for the whole hold (they clear on release), and clip
chord onsets pulse the matching pads, not only the root pad. Empty or
unpopulated Drum pads stay off even if the clip contains that MIDI note;
the Scale/Key overlay keeps its existing rendering.

### Steps playback and feedback updates

The Steps playhead uses the same monotonic `ClipPlaybackTracker` as Keys:
between coarse or frozen `clip.playing_position` observations it advances
from the clock at song tempo, resyncs on seeks and loop/clip changes, and
still drives auto-follow page turns. The moving yellow playhead itself is
delivered as helper pulses (one pulse per upcoming step boundary, lit for
exactly one 16th step) with a ~0.75 s lookahead, so its timing follows the
helper's 60 Hz clock with immediate edge writes instead of Live's ~10 Hz
Python paint loop — the playhead no longer looks laggy at any tempo. The
Python base frame keeps content colours only; the pulse overlays recording
red exactly like the old precedence, and a held white step stays white (the
helper never overrides white). Pulses are requeued on page jumps, seeks,
loop/clip changes, tempo drift above 15 ms, SHIFT round-trips, Settings
Menu open/close, and helper restarts; stopped playback clears them. Clip
note edits made outside the F1 (overdub/external edits) are detected by a
bounded 1 s content poll and refresh the grid and Keys caches. Pad rendering
uses a shared step-cell index and per-pad repaint cache; SHIFT overlay,
layer/mode changes, Settings Menu, and helper restarts invalidate the cache
so every pad repaints correctly. Long-note breathing computes its level
once per render, and while the selected clip plays the breathe cycle is
musical: one full swell per bar, locked to the clip's beat grid (low on the
downbeat, peak mid-bar) and following tempo automatically. When the
transport or the clip is stopped nothing is sounding, so the continuation
cells hold static at their lowest level instead of animating.

### Transport heartbeat (SYNC button)

While the song plays, the SYNC button LED beats like a metronome: the base
LED stays dim and a bright 100 ms helper pulse fires on every beat boundary
on the song beat grid (60 Hz clock, ~0.75 s lookahead). The blink timeline
deliberately ignores small song-time read wobble (100 ms phase deadband,
seek-sized resync) and rebases queued pulses only when their measured
timing error exceeds ~25 ms, re-firing the beat in progress with its
remaining bright time — so jittery `current_song_time` reads cannot make
the heartbeat random or mostly dim. When the transport stops the LED is off
as before. The heartbeat owns only the button-LED pulse segment: pulse
clears are scoped (`pulseclear pads` / `leds` / `buttons`, bare `pulseclear`
still clears everything for surface resets), so the heartbeat, Session/Mixer
blinks, Keys clip flashes, and the Steps playhead share one helper queue
without ever wiping each other's pulses.

### Beat-synced blinks on the helper pulse pipeline

Queued-clip pad blinks, recording red pad blinks, and pending-stop S LED
blinks (Session and Mixer layers) are scheduled on the song beat grid as
helper pulses: one pulse per upcoming beat boundary, bright for the first
half of the beat, queued with a ~0.75 s lookahead on a monotonic song-time
tracker and rebased when tempo drift exceeds ~20 ms. The timing follows the
helper's 60 Hz clock, so blinks stay evenly beat-locked at any tempo instead
of being quantized by Live's ~10 Hz Python tick. While the transport runs
the base frame keeps blinking targets off (the pulses own the blink); with
the transport stopped the layers fall back to the previous free-running
Python blink. SHIFT round-trips, layer changes, and helper restarts clear
and requeue the blink pulses. The helper command `ledpulse <1-4> <delay_ms>
<duration_ms> <brightness>` extends the pulse protocol to the four bottom
LEDs (both halves).

### Settings Menu and humanization

`F1HidMain` adds Humanization to the Sequencer layer; details, display
conventions, and rationale are in
[f1hidmain-humanization.md](f1hidmain-humanization.md).

- Hold `BROWSE` for 0.5 s from Keys mode or Steps mode to open the flat
  encoder-driven **Settings Menu**; a quick `BROWSE` tap still toggles
  Keys ↔ Steps. While browsing, encoder turn scrolls entries; push enters
  edit, turn changes the value, push confirms and saves; `BROWSE` tap exits
  from browse or edit (discarding an unconfirmed edit).
- Entries: `VEL` (`VE`, 0–15%, default 8), `STRM` (`Sr`, 0–25 ms, default
  12), `TILT` (`tL`, -12…+12, default +6). Each neutral `0` value is that
  setting's off state and the settings are independent (no separate toggle);
  `VEL 0` removes random variation only, so set `TILT 0` and `STRM 0` as well
  for flat block chords. The two-digit display alternates the entry code
  and value while browsing; negative TILT uses a left-digit minus sign (`-6`)
  and a right dot for -10…-12 (`-0.`/`-1.`/`-2.`).
- **Baked values:** Velocity Variation writes varied velocities directly into
  note-ons and clip notes (no `velocity_deviation` expression or playback
  scaling); manual velocity edits stay exact and each loop pass replays the
  stored values. Voicing Tilt shapes chord bases first; Strum staggers Chords
  layer notes low-to-high without delaying note-offs.
- On confirm the values are saved to `settings.json` next to the script
  (`~/Music/Ableton/User Library/Remote Scripts/F1HidMain/settings.json`). If
  the save fails, the status/log report
  `F1HidMain: failed to save settings`, display latches code `99`, the
  confirmed value stays active in memory, and Live continues without a
  traceback.

### What to do after a helper problem

`F1HidMain` stays loaded even when the helper is missing or fails. It logs
one of:

- `F1HidMain: HID helper not found at <path>` (binary missing next to
  `main.py`; rerun `bash F1HidMain/build_helper.sh` and recopy the folder)
- `F1HidMain: helper launch failed: ...`
- `F1HidMain: helper startup timed out[: ...]` (5 s READY timeout; includes
  helper stderr if any was written)
- `F1HidMain: helper startup failed: ...` (includes helper stderr, e.g.
  missing IAC destination; reported promptly when the helper exits before
  READY instead of waiting for the timeout)
- `F1HidMain: HID helper unavailable; feedback disabled until it starts`

The poll task retries at most once every 2 s (`HELPER_RESTART_INTERVAL_SECONDS`).
A successful restart logs `F1HidMain: HID helper restarted` and resends the
full pad/LED/display feedback state. Failed send/restart attempts log
rate-limited lines (`... send failed; restart pending`,
`... restart failed`) rather than crashing or spamming.

## 8. Helper debug modes and manual smoke tests

Run these from the repo root (or from the installed `F1HidMain` folder).
With `F1HidMain` active in Live, its automatically started helper already
owns the device; use these modes for setup/troubleshooting, or temporarily
disable the `F1HidMain` Control Surface row when testing bridge mode
manually.

```sh
F1HidMain/f1-hid-helper --help
F1HidMain/f1-hid-helper --list
F1HidMain/f1-hid-helper --test-lights
F1HidMain/f1-hid-helper --test-lights --interval-ms 120
F1HidMain/f1-hid-helper --watch --verbose
F1HidMain/f1-hid-helper --bridge --verbose
F1HidMain/f1-hid-helper --fps 30
```

| Mode / option | What it does |
|---|---|
| default / `--bridge` | Bridge mode. Prints `READY midi=<destination>` on stdout after CoreMIDI setup, then reads line commands from stdin. Exits 0 on `quit`, stdin close, SIGINT or SIGTERM, clearing all lights. |
| `--list` | Lists matching F1 HID interfaces (`serial`, `product`, `usage_page`, `usage`). Exit 0 with a device (e.g. `0: serial=E56F529B product=Traktor Kontrol F1 usage_page=0xFF01 usage=0x0`), exit 1 with `no Kontrol F1 HID device found ...` if none. |
| `--test-lights` | Cycles light steps on the real F1: all display segments, display glyphs `L/r`, pads red/green/blue/white, pad corners, top buttons on, bottom LED A only, bottom LED B only, all off. Prints `F1 <serial> test lights`, each step, and `done`. `--interval-ms` controls delay (default 600 ms). |
| `--watch` | Pure observation: prints decoded input events (`pad N down/up cc C`, `btn name down/up cc C`, knob/fader 14-bit values, encoder delta) to stdout, sends no MIDI and never writes HID output frames/keepalive. `--verbose` also prints attach/release diagnostics on stderr. `--watch --midi ...` is rejected. |
| `--midi <substring>` | CoreMIDI destination substring (default `IAC Driver Bus 1`). Missing destination exits 1 and lists available destinations. |
| `--channel 0-15` | MIDI channel zero-based (default 12 = channel 13). |
| `--fps 1-240` | Output frame-rate target; default 60. Use `--fps 30` if the unit flickers. |
| `--seize` | Open the HID device with `IOHIDDeviceOpen` seize option for troubleshooting competing processes. |
| `--verbose`, `-v` | Log `attached F1 <serial>`, `detached F1; released held CCs`, `ok <command>`, `ERROR <reason>` and write errors to stderr; raw decoded input goes to stdout only in `--watch`. |

Bridge stdin protocol (`pad`, `btn`, `bottom`, `disp`, `raw`, `clear`,
`resend`, `ping`, `quit`) and the fixed input CC map, segment bit order,
output report layout and hotplug/release behavior are documented in
[F1HidMain/helper/README.md](../F1HidMain/helper/README.md). In short:

- Pads 0-15 (top-left row-major): CC 20-35.
- SYNC/QUANT/CAPTURE/REVERSE/TYPE/SIZE/BROWSE/SHIFT: CC 40-47.
- S1-S4: CC 48-51; encoder push CC 52; encoder turn relative CC 60.
- Knobs K1-K4: 14-bit MSB/LSB CC 70-73 / 86-89; faders F1-F4:
  74-77 / 90-93.
- Pads/buttons send 127 on press, 0 on release; a held control is released
  with CC 0 if the F1 is removed.
- `disp` takes two 7-bit segment masks (`g=1,c=2,b=4,a=8,f=16,e=32,d=64`),
  dot flags and brightness. Example: `disp 55 121 0 0 127` displays `KE`.
- Frame cadence: the helper coalesces dirty frame commands onto the next
  configured deadline, wakes on stdin commands, resends after input reports,
  and writes a keepalive every second.

### 30 Hz flicker fallback

The default output target is 60 Hz. If the real F1 shows visible LED or
display flicker/instability at 60 Hz, use the helper's 30 Hz fallback:

- Manual helper test: `F1HidMain/f1-hid-helper --fps 30` (bridge mode prints
  `READY midi=IAC Driver Bus 1` and accepts frame/ping/quit commands), or
  `printf 'ping\nquit\n' | F1HidMain/f1-hid-helper --fps 30`.
- In Live, `F1HidMain` auto-starts the helper without extra arguments. To
  apply the fallback, edit the installed copy of
  `~/Music/Ableton/User Library/Remote Scripts/F1HidMain/main.py` in
  `_create_helper`:

  ```python
  # default
  return F1HidHelper(helper_path, log_message=self.log_message)
  # 30 Hz flicker fallback
  return F1HidHelper(
      helper_path,
      log_message=self.log_message,
      args=["--fps", "30"],
  )
  ```

  Restart Live (or toggle the Control Surface row off/on). The repository
  default remains 60 Hz.

## 9. Legacy `F1Main` removal

The legacy `F1Main` package (and its Controller Editor template) was removed
from this repository in the 2026-12-27 cleanup. Remove its Live Control
Surface row and installed folder, along with any old spike scripts
(`F1SpikeMain`, `F1SpikeBridge`, `AAA_KF1_SEQ`, `F1Bsp`, `KontrolF1`).
`F1HidMain` has no MIDI-mode fallback: it always uses the native HID helper.
`F1Bridge` stays installed and routed to IAC `from_python` as before; it
still provides audible audition/recording notes.

## 10. Status prefixes, error codes and troubleshooting

### Status prefixes

- Informational messages use the `F1:` prefix (shown in Live's status bar,
  not logged individually), e.g. `F1: Layer — Session`,
  `F1: Send slot 1/2 — Send A`, `F1: Loop length 32 steps (2 bars) — clip`,
  `F1: Panic — released held controls`.
- Errors and blocked/failed actions use the `F1HidMain:` prefix and are
  logged with the same text, e.g.
  `F1HidMain: failed to toggle Song transport`,
  `F1HidMain: failed to set device parameter`,
  `F1HidMain: failed to save settings`,
  `F1HidMain: F1Bridge control surface not found; audition will be silent`.
- The display latches the error code after the 2-second transient expires.
  The next display action clears the latch and shows the new value.

| Display code | Meaning |
|---:|---|
| `90` | F1Bridge unavailable (missing control surface/bridge). |
| `91` | Device parameter, clip root/scale, loop-length or parameter write failed. |
| `93` | Clip-related failure (create/edit/copy/focus/launch/duplicate/delete/lane stop) or copy/loop blocked by a recording/queued clip. |
| `94` | Recording/quantization session operation failed. |
| `95` | Transport, undo, detail-view or stop-all-clips action failed. |
| `96` | Panic or 8-second stale-input release occurred. |
| `99` | Other failed status not matched above (e.g. device select/toggle, track state/pan, scene launch, failed settings save). |

### Common problems

| Symptom | Likely cause | Fix |
|---|---|---|
| `F1HidMain` missing from Control Surface dropdown | Wrong folder path/name, copied contents instead of the folder, missing `__init__.py`, or Live not restarted. | Verify `~/Music/Ableton/User Library/Remote Scripts/F1HidMain/__init__.py` and `f1-hid-helper`; recopy the folder; restart Live. |
| Script loads but pads/display never light | Helper missing/not executable, IAC destination missing, helper failed to open HID, or another F1 control-surface row is still active and competing. | Check Log.txt for `F1HidMain: HID helper ...` lines and no traceback; run `bash F1HidMain/build_helper.sh` and recopy; verify IAC `Bus 1`, F1 native mode, NIHardwareAgent off, Controller Editor/Traktor closed; disable any other F1 row. |
| Helper log says `HID helper not found at ...` | Binary not built/copied or wrong folder. | Run `bash F1HidMain/build_helper.sh`, copy `F1HidMain/f1-hid-helper` into the installed folder, restart Live. |
| Helper log says `helper startup failed: error: no MIDI destination matches ...` | IAC `Bus 1` missing/offline or renamed. | Open Audio MIDI Setup, enable IAC Driver and ensure port `Bus 1` exists (keep `from_python` for F1Bridge); restart/toggle row. |
| Helper log says `IOHIDDeviceOpen failed` | Another app owns the F1 (Controller Editor/Traktor/NIHardwareAgent) or F1 not in native mode. | Close others, disable NIHardwareAgent, confirm `--list` shows usage_page `0xFF01`; retry; `--seize` for diagnosis. |
| Lights update but buttons/pads do nothing | Input Monitoring not granted, or Control Surface Input not `IAC Driver (Bus 1)`/MIDI Ports input disabled. | Grant Input Monitoring to the helper/Live/terminal; verify row Input `IAC Driver (Bus 1)`, Output `None`; enable `IAC Driver (Bus 1)` input in MIDI Ports (Track off); use `--watch` to verify input delivery. |
| `warning: Input Monitoring is not granted...` | macOS TCC permission missing for that binary/terminal. | System Settings > Privacy & Security > Input Monitoring; grant and restart the helper/Live. Output modes (`--list`, `--test-lights`) may still work. |
| `F1HidMain: HID helper send failed; restart pending` / `Hid helper restarted` | Helper died (crash, killed, USB reset). | Script retries every 2 s, logs `F1HidMain: HID helper restarted` and resends full feedback. If repeated, check for another process grabbing F1, USB connection, or build corruption. |
| `F1HidMain: F1Bridge control surface not found; audition will be silent` + display `90` | F1Bridge row missing/disabled or package not loaded. | Enable/add `F1Bridge` row (Input/Output None), confirm `F1Bridge loaded` in Log.txt; selection/editing still work without it. |
| F1Bridge logs notes but target track is silent | IAC `from_python` offline/renamed, target MIDI track not routed/monitored/armed, bridge helper missing. | Check `F1Bridge: helper output ready -> IAC Driver from_python`; rebuild with `bash F1Bridge/build_helper.sh` if missing; verify Audio MIDI Setup port `from_python`, Live Input Track ON, target track MIDI From `from_python`, Monitor In, Armed, volume/instrument audible. |
| Display shows an error code after a failed action | Latched error code (90-96/99) from `_report_status`. | Fix the cause; the next display action clears the latch. Codes are listed above. |
| `F1HidMain: failed to save settings` after confirming a Settings Menu edit | Installed `F1HidMain` folder or `settings.json` is not writable, or the disk is full. | Make the installed `F1HidMain` folder writable and remove a stale read-only `settings.json`; the confirmed value already stays active in memory for the current session. Re-confirm to save it. |
| Pads blink/flicker or LEDs unstable at 60 Hz | Hardware 60 Hz sensitivity. | Apply the 30 Hz fallback (`args=["--fps", "30"]` in installed `main.py` or helper `--fps 30`); verify stability visually. |
| Lights stay lit after closing Live/crashing | Helper was killed without its clear frame. | The helper clears on `quit`, stdin close and SIGINT/SIGTERM. If the script/OS killed it, unplug/replug the F1 or run `F1HidMain/f1-hid-helper --test-lights --interval-ms 50` (ends all off). |
