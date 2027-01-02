# F1HidMain hardware verification and manual checklist

Date: 2026-12-24

## Status summary

- **Verified automatically in this session:** helper build and Rust unit
  tests, full Python suite, helper device enumeration, help output, real-F1
  `--test-lights` frame writes (HID reports accepted), bridge `READY`/`PONG`
  handshake and frame-command writes to the real F1, stdin-close and
  SIGINT/SIGTERM/quit cleanup exit paths, invalid-command and missing-IAC
  error paths, `--fps 30` bridge mode, and helper/controller performance
  measurements (see [f1hidmain-performance.md](f1hidmain-performance.md)).
- **Verified only by automated headless/Live-shell/fake-helper tests:**
  `F1HidMain` script loading/shell registration, input translation,
  all layer mappings/gestures, display/feedback rendering, Live-show
  safeguards, error-code latching, helper restart/resend logic, the pure
  humanization engine, the Settings Menu gestures/display, `settings.json`
  load/save/error handling, Velocity Variation, Voicing Tilt, Strum
  scheduling/cancellation/recording, Dub chord set/voicing toggles and Steps
  recognition, the global idle beat readout, and per-Set
  `sequencer_state.json` persistence. The worktree
  package was **not installed or loaded in Ableton Live** during this session
  (Live 12.4.17 was running
  with the legacy `F1Main` + `F1Bridge` scripts instead).
- **Not hardware/human-verified in this session (manual checklist below):**
  physical button/pad/knob/fader input delivery and gestures, audible
  F1Bridge notes/recording and humanization/strum/tilt by ear (including the
  Strum 5 ms vs 12–18 ms A/B), Settings Menu gestures and display legibility,
  `settings.json` persistence/failed-save on the installed folder, visible
  LED/display colours and orientation, hotplug/unplug/reconnect, 60 Hz visual
  flicker stability, real Live LOM behavior/latency, and all Live end-to-end
  interactions.

Environment:

- macOS 27.2.1 (build 26B131), Apple M1 Pro, 8 cores (shared machine).
- Traktor Kontrol F1 connected in native mode: serial `E56F529B`, USB
  VID/PID `0x17CC/0x1120`, usage page `0xFF01` (from `ioreg` and helper
  `--list`).
- Live 12.4.17 running in the background with the legacy `F1Main` and
  `F1Bridge` Remote Scripts (and legacy `F1Main/f1-hid-helper`); do not
  confuse this with `F1HidMain` being loaded.
- macOS **Input Monitoring** permission was **not granted** to the worktree
  helper binary during these runs, so input-report delivery to the helper
  could not be verified here (`warning: Input Monitoring is not granted...`).

## A. Recorded automatic/helper verification evidence

Commands were run from worktree root
`/Users/zayar/py_code/ableton-12-remotescript/worktrees/f1hidmain-ticket-34`
on branch `ticket/34`.

### A1. Build and test suites

| Command | Observed result |
|---|---|
| `bash F1HidMain/build_helper.sh` | Compiled release crate and printed `Built .../F1HidMain/f1-hid-helper`; exit 0. Binary `F1HidMain/f1-hid-helper` is gitignored. |
| `cd F1HidMain/helper && cargo test` | `15 passed; 0 failed` (includes new `loop_wait_hits_frame_and_keepalive_deadlines` test; 14 prior helper tests). |
| `python3 -m unittest discover -s tests -q` | `Ran 1374 tests ... OK`. |

Review-fixes pass on branch `ticket/f1hidmain-review-fixes`: `cargo test`
reported `17 passed; 0 failed` (adds the watch-mode pure-observation tests)
and `python3 -m unittest discover -s tests -q` reported `Ran 1387 tests ...
OK` (adds Device BROWSE-hold, Mixer lane-scaling reset and helper startup
failure regression tests). `bash F1HidMain/build_helper.sh` also succeeded.

### A2. Device detection/enumeration

```text
$ ioreg -p IOUSB -l -w 0 | grep -i -B2 -A10 "Kontrol F1"
... "USB Product Name" = "Traktor Kontrol F1"
    "kUSBSerialNumberString" = "E56F529B"
    "idVendor" = 6092  (0x17CC)
    "idProduct" = 4384 (0x1120)
$ hidutil list | grep -i "17cc\|1120\|kontrol\|f1"
0x17cc   0x1120    0x2130000  65281     0     0x1001393be USB AppleUserHIDDevice Traktor Kontrol F1 ...
```

```text
$ F1HidMain/f1-hid-helper --list
warning: Input Monitoring is not granted. Grant it in System Settings > Privacy & Security > Input Monitoring.
0: serial=E56F529B product=Traktor Kontrol F1 usage_page=0xFF01 usage=0x0
EXIT=0
```

`usage_page=0xFF01` confirms the connected F1 is in native HID mode.

### A3. Help and debug modes

```text
$ F1HidMain/f1-hid-helper --help        # EXIT=0
f1-hid-helper: dumb HID bridge for F1HidMain
modes:
  (bridge)                 read frame commands on stdin, send inputs as MIDI (default)
  --watch                 print decoded controls to stdout (no MIDI)
  --test-lights           cycle pads, display segments and button LEDs
  --list                  list matching F1 HID interfaces
options:
  --seize                 open the HID device exclusively
  --midi <substring>      CoreMIDI destination (default "IAC Driver Bus 1")
  --channel <0-15>        MIDI channel (default 12)
  --fps <1-240>            output frame rate (default 60; use 30 if 60 flickers)
  --interval-ms <ms>      delay between --test-lights steps (default 600)
  --verbose, -v           log events and commands to stderr
  --help, -h              this help
```

`--watch` ran for 3 s, attached the real F1 and exited 0 on SIGINT:

```text
$ F1HidMain/f1-hid-helper --watch --verbose
warning: Input Monitoring is not granted. ...
watching F1 HID input (Ctrl-C to stop); no MIDI is sent
attached F1 E56F529B
```

No decoded input lines appeared because no physical control was pressed and
Input Monitoring was not granted. Input decoding itself is covered by Rust
unit tests (`decodes_input_report`, `rejects_bad_input_reports`,
`maps_controls_to_fixed_ccs`, `analog14_emits_only_on_change`,
`encoder_delta_wraps_and_clamps`, etc.).

Real-F1 light test (output report writes accepted by the device):

```text
$ F1HidMain/f1-hid-helper --test-lights --interval-ms 120
warning: Input Monitoring is not granted. ...
F1 E56F529B test lights
[1/11] all display segments on
[2/11] display glyphs L / r
[3/11] pads red
[4/11] pads green
[5/11] pads blue
[6/11] pads white
[7/11] pad corners: top-left red, top-right green, bottom-left blue, bottom-right white
[8/11] top buttons on
[9/11] bottom buttons LED a only
[10/11] bottom buttons LED b only
[11/11] all off
done
EXIT=0
```

The helper wrote every 81-byte output report to the real F1 without error;
visual colour/orientation confirmation remains a human checklist item.

### A4. Bridge mode handshake, frame writes and error paths

```text
$ printf 'ping\ndisp 55 121 0 0 127\npad 0 127 0 0\npad 15 0 127 0\nbtn shift 127\nbottom 1 127 0\nresend\nping\nquit\n' | \
    F1HidMain/f1-hid-helper --verbose
warning: Input Monitoring is not granted. ...
READY midi=IAC Driver Bus 1
PONG
ok disp 55 121 0 0 127
ok pad 0 127 0 0
ok pad 15 0 127 0
ok btn shift 127
ok bottom 1 127 0
ok resend
PONG
attached F1 E56F529B
EXIT=0
```

- `READY midi=IAC Driver Bus 1` confirms CoreMIDI found the `IAC Driver
  Bus 1` destination and the helper sent input-side setup successfully.
- All frame commands were accepted (`ok ...`) and the helper attached the
  real F1 (`attached F1 E56F529B`) and wrote the frames.
- `ping` -> `PONG` works; `quit` exits 0 and writes the all-off frame on the
  exit path.

Exit/cleanup paths exercised on the running helper after attach:

| Scenario | Observed |
|---|---|
| stdin EOF after `pad`/`disp` commands (after attach) | helper exited 0; both commands `ok`; clear-frame exit path executed. |
| SIGTERM after attach | helper exited 0. |
| SIGINT after attach | helper exited 0. |
| `quit` after `ping` | `PONG`, exit 0 (stdin close path too). |
| malformed/out-of-range commands then `ping`/`quit` | `ERROR malformed command: bogus command`, `ERROR pad index out of range 0..15: 99`, then `PONG`, exit 0; helper stayed alive. |
| `--midi "No Such Destination XYZ"` | exit 1; `error: no MIDI destination matches "No Such Destination XYZ"; available destinations: ["IAC Driver Bus 1", "IAC Driver from_python"]` (also confirms both IAC ports exist). |
| `printf 'ping\npad 0 127 0 0\nquit\n' \| helper --fps 30` | `READY midi=IAC Driver Bus 1`, `PONG`, exit 0. |

### A5. Performance measurements (summary)

Full methodology/results are in
[f1hidmain-performance.md](f1hidmain-performance.md). Key figures (real F1
attached, sequential runs):

| Run | Result |
|---|---|
| Idle 10 s | 0.093 s helper CPU (0.93% of one core), 7.75 MB max RSS, exit 0. |
| 60 Hz stream 10 s (600 frames / 11,400 commands, all 16 pads animated every frame) | Driver achieved 60.07 Hz; helper CPU 0.297 s (2.98% of one core), 7.78 MB max RSS, exit 0, no errors. |
| 30 Hz fallback (`--fps 30`) 10 s (300 frames / 5,700 commands) | Driver achieved 30.09 Hz; helper CPU 0.191 s (1.92%), 7.73 MB max RSS, exit 0, no errors. |
| `--verbose` 60 Hz 3 s | 3,420 `ok` lines (one per command), `attached F1 E56F529B`, zero errors/write failures, exit 0. |
| 200k-update burst | 200,000 frame updates accepted in 0.183 s (~1.09M lines/s); 7.56 MB max RSS; exit 0. |
| Python `HidController.handle` (Python 3.11.15, fake backend/surface) | Medians 6-286 µs per representative gesture (e.g. Session pad tap 204 µs, SHIFT layer switch 286 µs, Steps pad commit 195 µs, Device 14-bit knob 20 µs, Refresh render 168 µs); max outliers up to ~9.4 ms from GC/scheduler. |

Scheduling audit fix: a fixed 10 ms run-loop poll was quantizing dirty frame
writes (20 ms / ~50 Hz at the 60 Hz target, 40 ms / ~25 Hz at 30 Hz). The
helper now computes the next deadline, wakes the run loop from the stdin
thread, and clamps waits to 10 ms; the Rust scheduling test asserts exact
16/33/4 ms offsets for 60/30/240 FPS. Actual USB write timestamps are not
instrumented; verbose command acceptance and zero write errors are the
available hardware write evidence.

### A6. Not verified automatically (must be done by a human)

- Physical input reports arriving from the F1 (`--watch` and bridge MIDI
  input) — currently blocked by macOS Input Monitoring permission and absence
  of physical interaction; verify `--watch --verbose` prints events after
  granting permission and pressing controls.
- Visual LED/display colours, orientation, pad rows/columns, brightness,
  flicker, and display glyph/dot legibility on the physical F1.
- Any actual `F1HidMain` load in Ableton Live (Control Surface row,
  `Log.txt` lines, LOM behavior, timing, recording).
- Physical hotplug/unplug/reconnect behavior.
- All manual gestures and audible F1Bridge audition/recording.
- Settings Menu hold-BROWSE/tap/scroll/edit/confirm/exit gestures, two-digit
  code/value alternation and negative TILT minus/dot display legibility.
- Audible humanization (Velocity Variation, Voicing Tilt, Strum), strum
  cancellation timing, and the by-ear Strum 5 ms vs 12–18 ms A/B.
- `settings.json` persistence across Live restart and failed-save reporting
  on the installed writable/unwritable folder.

## B. Manual hardware/Live verification checklist (human required)

Tick only after observing the real F1 and Live. Record observed colours,
display values, status texts, timing, and Log.txt excerpts in section B13.

### B0. Setup and test material

- [ ] `F1HidMain` copied with built `f1-hid-helper`; new Control Surface row
  configured `Input = IAC Driver (Bus 1)`, `Output = None`; `F1Bridge` row
  unchanged (`Input/Output = None`); old `F1Main` row disabled/removed.
- [ ] IAC Driver online with `Bus 1` and `from_python`; MIDI Ports has
  `IAC Driver (Bus 1)` input enabled (Track off) and `IAC Driver
  (from_python)` input Track ON.
- [ ] F1 native mode confirmed (`--list` usage_page `0xFF01`), Controller
  Editor/Traktor quit, `NIHardwareAgent` disabled, macOS **Input
  Monitoring** granted to the helper/Live/terminal.
- [ ] Test Set prepared: a MIDI track with a Drum Rack (populated pads),
  a MIDI track with a melodic device (e.g. Drift), an audio track with an
  audio clip, an empty MIDI track with no devices, at least 4 tracks/scenes,
  clips with distinct clip colours, and a target track routed from
  `IAC Driver (from_python)` / Monitor In / Armed / audible for F1Bridge.

### B1. Install, helper startup and debug modes

- [ ] Log.txt after Live loads: `F1HidMain: transport=hid
  destination='IAC Driver Bus 1'`, `F1HidMain loaded controls=46`, status
  `F1HidMain loaded`, no Python traceback; `F1Bridge: helper output ready ->
  IAC Driver from_python` and `F1Bridge loaded` still present.
- [ ] With the F1 attached, Live loads with the display immediately showing
  the startup layer number `01` (Session), never blank; after ~2 s it settles
  to the Session idle display (`01` for the send slot, or the startup layer
  number when the Set has no sends) until playback or the first input.
- [ ] `F1HidMain/f1-hid-helper --test-lights --interval-ms 150`: observe
  every step visually: all segments on; `L / r` glyphs; all pads red, green,
  blue, white; pad corners top-left red, top-right green, bottom-left blue,
  bottom-right white; top button LEDs on; bottom LED halves step through
  A-only then B-only; final all-off. Confirms RGB order and row orientation.
- [ ] `--watch --verbose`: pressing each pad/button and turning knobs,
  faders and encoder prints the expected decoded lines and CCs (pads 0-15
  row-major, buttons, 14-bit pairs, relative encoder, SHIFT as CC 47); no
  MIDI is sent and no HID output frames/keepalive/exit clear are written in
  watch mode.
- [ ] Bridge mode manual: `READY midi=IAC Driver Bus 1`, `ping` -> `PONG`,
  scripted `pad`/`btn`/`bottom`/`disp` commands change the F1, `quit` and
  stdin close clear all lights; SIGINT/SIGTERM clear all lights.
- [ ] Missing helper/IAC/device errors: temporarily rename helper or use a
  bad `--midi`; confirm logged error texts from `docs/f1hidmain-setup.md`
  and script stays loaded; restore.
- [ ] With Live loaded, physically disconnect/reconnect the F1: helper logs
  detach/release, reattach on reconnect, lights redraw and controls resume
  without restarting Live.
- [ ] With Live loaded, kill the helper process: next poll restarts it
  (rate-limited ~2 s), logs `F1HidMain: HID helper restarted`, and pads/LEDs/
  display repaint to current state.

### B2. SHIFT layer menu and global input policy

- [ ] Startup always enters Session layer (clip grid), not a previously used
  layer; layer/sub-mode/window state and the Session/Mixer device-control
  memory reset on Live reload.
- [ ] Hold SHIFT: top row pads show Session **green**, Mixer/Track **blue**,
  Device **amber**, Sequencer **fuchsia**; active layer pad bright in its
  layer colour, other three dim; layers whose device-control mode is engaged
  show white instead (including the active layer, see B2b); SHIFT LED bright
  only while held; display shows the layer number
  (1-4); status shows `F1: Layer — <name>`. The second row shows four device
  targets and the bottom two rows show parameter banks 1-8 (see B2b).
- [ ] Press a layer pad while SHIFT held: that layer latches; display/status
  confirm; releasing SHIFT returns all pads to the new layer; pressing SHIFT
  alone and releasing does nothing else; only one modifier can be active and
  its LED is bright.
- [ ] Changing layers cancels uncommitted step holds/drafts, releases
  audition notes, and leaves no partial clip edits; no automatic layer jump
  when Live selection/context changes.
- [ ] Tap/hold policy: non-modifier buttons fire on press (e.g. SYNC, QUANT,
  S2 in Steps); modifier-role buttons fire their tap on release unless
  consumed (e.g. Session BROWSE/CAPTURE/REVERSE, Sequencer TYPE/S1/S3/S4/
  SIZE, Mixer/Device BROWSE); pads react on press immediately.
- [ ] Reserved controls do nothing and keep normal LED state: Session
  BROWSE tap, Mixer BROWSE/SIZE taps, Device BROWSE tap and S1-S4.

### B2b. Global SHIFT overlay: device targets, parameter banks, and track select

Items marked **Hardware-only (real F1)** require observing the physical F1
LEDs, gestures, and Live feedback; their automated counterparts live in the
headless tests.

- [ ] Holding SHIFT from any layer shows all three groups: top row layers,
  second row four device targets, bottom two rows eight bank pads. Empty
  target slots are off; populated banks dim amber, active bank bright white,
  banks above 8 are not exposed.
- [ ] On a track with a multi-bank device, press SHIFT and tap a bank pad:
  K1-K4/F1-F4 switch to that bank; display shows bank number; status shows
  `F1: Parameter bank N/M — <name> — K: ...; F: ...`. Banks >8 are not
  reachable from the overlay.
- [ ] With two tracks/devices (e.g. Track 2 Drift and Track 4 Drift), hold
  SHIFT and press an empty target pad (second row 1-4) to lock the current
  Live context device; status shows `F1: Device target N locked — <Track> /
  <Device>`; the pad turns bright white when active.
- [ ] Change Live selected track/device to another device while Target 1 is
  active, then assign it to an empty target pad 2: slot 2 captures the newly
  selected Live device, not the active target; both slots remain assigned.
- [ ] Press an assigned target pad briefly: it becomes the active target
  (bright white; other assigned targets dim blue); status shows
  `F1: Device target N — <Track> / <Device>`; display shows the target
  device's Live track number (1-based regular track position). Live's
  selected track/clip/step page/Keys/Steps mode does not change.
- [ ] Press the active target pad again briefly: it unselects while keeping
  the slot stored (pad turns dim blue). In Device/Keys/Steps the status is
  `F1: Device target N unselected — current device`, the display shows the
  current track number and K/F return to the current Live context device.
  In Session/Mixer/Track it also drops device-control mode (status
  `F1: Device target N unselected — track controls`, BROWSE lamp off, knobs
  back on lane sends/pans and volumes). Pressing the pad again re-selects
  the stored target.
- [ ] With an active target, K1-K4/F1-F4 in Device, Keys, and Steps control
  that locked device even when Live's selected track is another track; bank
  memory is remembered per target device; MIDI does not jump on switch.
- [ ] Hold an assigned target pad for 2 seconds: it clears (status `F1:
  Device target N cleared`); holding the active target clears it and control
  returns to the current Live context device; releasing after the clear does
  not re-select it. Short release selects instead of clearing.
- [ ] With `SHIFT` held from any layer, press `S1`-`S4`: each selects the
  corresponding lane track (1-4) of the active layer's Session/Mixer track
  window (Session window when the active layer has no window). Display shows
  the track number; status `F1: Selected track — <name>`; layer and
  Keys/Steps mode stay unchanged. With tracks 1-2 both playing MIDI clips,
  selecting track 2 from Steps mode highlights track 2's playing clip slot
  (even when it is in a different scene) and releasing `SHIFT` leaves Steps
  mode targeting that clip's mode/notes. Selecting the track also arms it
  exclusively (Track Arm ON, other armed tracks disarmed). No lane clip is stopped and no
  S-button layer action (page/loop/preset/chord modifier) fires; missing lane
  shows `F1: no track in this lane`. While SHIFT is held, only the selected
  track's S1-S4 LED is bright and the other three are off; pressing another
  S button moves the lit LED to that lane; releasing SHIFT restores the
  active layer's normal S LED states.
- [ ] In Session and Mixer/Track, default K/F track controls remain sends+
  volumes (Session) and pans+volumes (Mixer). When one of those layers is
  active, selecting a target or bank pad from the SHIFT overlay automatically
  enters device-control mode for that layer; status starts with
  `F1: Device controls — ...`; K/F now drive the active target/current device
  with takeover.
- [x] **Hardware-only (real F1):** layer-pad toggle in the SHIFT overlay. In
  Session or Mixer/Track device-control mode, pressing the **same active
  layer pad** again while SHIFT is held exits device-control mode and restores
  default track controls; status shows `F1: Track controls — <Layer>`.
  Pressing that layer pad again in default mode re-engages device-control
  mode in one
  press when a target is active (status starts with `F1: Device controls —
  ...`); without an active target it shows the current layer info as today
  and leaves the layer in default mode. Target pads keep their own
  assign/select/unselect/2-second-clear behavior.
- [x] **Hardware-only (real F1):** per-layer device-control memory. Session
  and Mixer/Track each remember their own engagement and active target.
  Engage device-control mode in Session with a target, leave Session
  through the SHIFT overlay (for example a quick Steps edit), and return via
  the overlay: Session restores device-control mode with the same active target,
  knobs still driving its bank positions 1-4, and the BROWSE lamp bright.
  Engaging or exiting one layer never changes the other layer's remembered
  state. Deliberate exits (layer-pad toggle off, active target unselect) are
  remembered on return. Locks and layer memory persist to
  `device_targets.json` next to the script (ADR 0005): restart Live with
  the same Set and the targets, the shared lock and both layer memories
  come back (renamed or deleted tracks drop their locks silently;
  corrupt files start clean). The locked target's parameter bank rides
  the lock: after a restart the knobs grab the same bank parameters as
  before (unlocked devices keep in-session bank memory only). Locks are
  per Live Set (Set file path, else Set name): open a different project
  with the same track names and it starts with no inherited locks;
  reopen the first Set and its locks return (unsaved Sets share one
  bucket).
- [x] **Hardware-only (real F1):** control split and mode lamp in the overlay
  layers. While Session or Mixer/Track device-control mode is engaged, plain
  K1-K4 drive the active target/current device bank positions 1-4, F1-F4
  keep lane volume, and holding BROWSE + knob gives the layer's default knob
  job (the ride also works in default mode, so a wrong mode guess never
  blocks a live send or pan move; Session: lane send to the active Send
  Slot; Mixer/Track: lane pan).
  Banks are effectively 4-wide in device-control mode (positions 5-8 are
  unreachable); the Device layer keeps its full 8-parameter K/F mapping.
- [x] **Hardware-only (real F1):** BROWSE mode lamp. With Session or
  Mixer/Track active, the BROWSE LED is bright at rest while that layer's
  device-control mode is engaged and off at rest otherwise; the existing
  bright-while-held modifier rendering still applies (for example holding
  BROWSE + knob for the lane job or BROWSE + pad for scene launch). The lamp
  updates immediately on layer switch or mode toggle; Session/Mixer BROWSE
  taps stay inert.
- [x] **Hardware-only (real F1):** overlay layer-pad mode indication. While
  SHIFT is held, the top-row layer pads render the four-state rule: bright
  white for the engaged current layer, dim white for other engaged layers,
  the solid layer colour for an unengaged current layer, and dim layer
  colours elsewhere, so both the mode about to be restored and the
  current layer are readable before choosing.
- [x] **Hardware-only (real F1):** value-scaling takeover re-seeds when
  entering Session/Mixer or switching device-control mode, so restoring
  device-control mode never jumps a device parameter or lane value on first
  touch. `SIZE` keeps cycling the Send Slot in Session (default and
  device-control mode); BROWSE+pad scene launch and CAPTURE/REVERSE pad
  modifiers stay unchanged; BROWSE+fader is a safe no-op (best-effort status
  on the 40 ms control-status floor) in both Session and Mixer/Track
  (Mixer/Track BROWSE+fader previously moved lane volume), as are other
  undefined modifier combos.
- [ ] Pressing SHIFT while a step pad is held cancels/discards the uncommitted
  step draft/audition and shows the overlay; releasing the held step while
  SHIFT is held does not write to the clip; after release, the step is not
  committed.
- [ ] Delete a locked track/device or remove its parameters and open the
  overlay: the stale target clears safely with an error status and no crash.

### B2c. Global idle beat readout

- [ ] Load Live with the transport already playing: the display shows the
  startup layer number `01` first, returns to normal Session idle after
  ~2 s, and switches to the single-digit idle beat `1` after 5 s quiet.
- [ ] With the song transport playing, leave the F1 untouched for 5 s in
  Session, Keys, Steps, Device, Mixer/Track, and the idle Settings Menu: the
  display changes to the global song beat as a single right digit `1`-`4`
  with the left digit blank (no zero-padded `01`), cycling `1 -> 2 -> 3 ->
  4 -> 1` on the song beat. Before 5 s of quiet the normal layer idle value
  stays visible (Session send slot, Keys selection/scale code, Steps page,
  Device bank, Settings menu value/code).
- [ ] Press/turn/release any control (pad, button, encoder, knob or fader)
  while the beat is shown: the interaction/normal display returns
  immediately and the 5 s quiet timer restarts; the beat returns after
  another 5 quiet seconds. Switching layers also restarts the timer.
- [ ] Trigger a 2 s display transient (for example a page/selection change
  or `QUANT` code) while the transport plays: the transient shows first,
  then the normal layer idle value after ~2 s, then the beat at 5 s idle.
- [ ] Hold a pad or button (including a modifier such as `BROWSE` or
  `SHIFT`) past 5 s while playing: the beat is suppressed and only appears
  5 s after release.
- [ ] Latch a display error (for example missing F1Bridge `90`, failed
  write `91`/`95`) while playing: the error code keeps precedence over the
  beat on idle ticks until a display action clears it.
- [ ] Stop the transport: the beat disappears immediately and the normal
  layer idle display returns. Start the transport again: the beat does not
  appear until 5 s after start.
- [ ] Seek the song (large `current_song_time` jump) while idle: the beat
  disappears and returns 5 s later with the new beat position; normal
  playback advance and song-time jitter do not reset the timer.

### B3. Session layer (clip grid and mixer)

- [ ] Grid shows a 4x4 window of regular tracks/scenes; top-left pad = first
  visible track/scene; clips show exact Live clip colours; clips without a
  usable colour fall back to track colour then dim white; empty slots off.
- [ ] Tap an occupied clip pad: launches/restarts under Live launch
  quantization; selected/highlighted clip follows; playing clip full
  brightness, stopped clip about 25% brightness, queued clip beat-synced
  brightness pulse, recording clip red beat-synced pulse.
- [ ] Tap an empty MIDI clip slot pad: creates a 1-bar MIDI clip, targets
  it, and arms that track exclusively (Track Arm ON, other armed tracks
  disarmed) so Keys/Steps recording works immediately; status
  `F1: Created 1-bar clip — <Track> / Scene <N>`; empty audio/
  unsupported slot gives safe status and no crash.
- [ ] `BROWSE`+pad launches the scene across all regular tracks (not just
  visible four lanes); `CAPTURE`+pad duplicates the clip to the first empty
  same-track slot scanning forward with one wrap; `REVERSE`+pad deletes the
  clip; recording/queued-to-record clip refuses duplicate/delete with status.
- [ ] Using two clip-grid modifiers together reports `F1: use one Clip Grid
  modifier at a time` and does not act.
- [ ] Default (device-control mode off): Faders control lane track volumes
  with value-scaling takeover (no jumps), display `F1: <Track> Volume —
  <0-108>`, values above 108 clamp at 108/127; knobs control lane track
  sends for the active send slot; `SIZE` tap cycles active send slots
  (wrapping) with display slot number and `F1: Send slot N/M — <name>`; no
  sends reports `F1: no sends available`.
- [x] **Hardware-only (real F1):** Session device-control mode. Enter from
  the SHIFT overlay (select a target or bank pad, or press the Session layer
  pad when Session memory is off and a target is active); status starts with
  `F1: Device controls — ...`. Plain K1-K4 then drive the active
  target/current device's parameter bank positions 1-4 with value-scaling
  takeover (positions 5-8 are unreachable in this layer), while F1-F4 still
  control lane track volumes (108/127 ceiling) so the fader drum-drop stays
  live. Holding `BROWSE` + knob rides the lane send to the active Send Slot,
  and `SIZE` tap still cycles Send Slots (aim the slot, then BROWSE+knob).
  `BROWSE`+pad scene launch and `CAPTURE`/`REVERSE` clip-grid modifiers keep
  working; `BROWSE`+fader stays a safe no-op (best-effort status).
- [x] **Hardware-only (real F1):** Session device-control memory and BROWSE
  mode lamp. With Session device-control mode engaged, the BROWSE LED is
  bright at rest (off at rest when default; bright while held as a modifier)
  and `BROWSE` tap stays inert. Pressing the Session layer pad in the SHIFT
  overlay turns the mode off (`F1: Track controls — Session`); returning via
  the overlay after that restores default track controls, not device-control
  mode. Engage again, leave Session through the overlay for another layer (for
  example a Steps edit), and return: Session restores device-control mode with
  the same active target, knobs still drive the device bank, and the lamp is
  bright. Deliberate exit and target unselect are remembered (unselect also
  drops the mode, lamp off); Mixer/Track's own device-control state is
  unaffected; locks and layer memory persist across Live restarts
  (ADR 0005). While SHIFT is held,
  Session's layer pad renders its engaged state: bright white when it is the
  current engaged layer, dim white when another layer is current.
- [x] SYNC LED transport heartbeat: while the song plays the SYNC LED is dim
  and beats bright ~100 ms exactly on each beat. VERIFIED 2026-12-27 on
  real F1 hardware after the wrapped-position fix: steady one-pulse-per-beat
  metronome at every tested tempo; stopped goes fully off. (The first
  deployed build pulsed randomly and stayed mostly dim — root cause: the
  scheduler used the playback tracker's loop-wrapped return value (the beat
  fraction) instead of the continuous unwrapped beat position, so after the
  first beat wrap it kept scheduling from a 0-1 fraction.)
- [ ] While playing, verify the heartbeat never disturbs Session/Mixer
  blinks, Keys clip flashes, or the Steps playhead (scoped clears), and that
  rebases after tempo changes/seeks re-light the beat in progress cleanly.
- [ ] SHIFT overlay pulse quiescence: with a clip playing, hold SHIFT and
  press S buttons to select tracks — no playhead, clip-flash, or blink
  pulses may appear on the overlay pads (previously a running yellow
  playhead / blue note flashes appeared for ~0.75 s on each S press).
  After releasing SHIFT the playhead/flashes appear on the newly selected
  track as usual.
- [ ] Musical breathing: with a long note playing, the Steps continuation
  cells swell once per bar of the clip (lowest on the downbeat, peak
  mid-bar), following tempo changes; stopping the transport or the clip
  freezes the cells at their lowest dim level (no animation while silent).
- [ ] `S1`-`S4` stop lane clips; S LEDs show active clips and blink while a
  clip is queued to stop — the blink must look evenly beat-locked at 120-174
  BPM (helper LED pulses at the 60 Hz clock; this was uneven when sampled
  from the Python tick). Queued-clip pad blinks and recording red blinks
  must look evenly beat-locked the same way. With the transport stopped the
  free-running Python blink remains as the fallback.
  stop is pending; encoder turn scrolls tracks; `BROWSE`+encoder scrolls
  scenes; encoder push stops all clips (`F1: Stopped all clips`); window
  offsets clamp and never auto-follow Live selection.
- [ ] Session `SYNC` play/stop (LED follows live transport), `QUANT` cycles
  recording quantization, `CAPTURE` record toggle, `REVERSE` undo, `TYPE`
  toggles Clip/Device detail view (TYPE LED off hidden, dim Clip View, bright
  Device View); `BROWSE` tap is inert.
- [ ] Display transients last ~2 s then return to Session idle (active send
  slot number, when sends exist); all static states stay calm (no idle
  animation).

### B4. Mixer/Track layer

- [ ] Pads form four lane columns; physical rows bottom-to-top are Arm
  (red), Solo (blue), Track Activator (amber), Select Track (white); engaged/
  selected pads bright, other populated pads dim, empty lanes off/inert with
  `F1: no track in this lane`.
- [ ] Tapping Arm/Solo/Track Activator toggles the Live track state on the
  correct lane; status `F1: <Track> Arm/Solo/Track Activator ON/OFF`; Select Track
  selects the Live track/context without recentering the window.
- [ ] Default (device-control mode off): Faders control lane volumes
  (108/127 ceiling, value scaling); knobs control lane pans (0-127 uncapped,
  value scaling); status/display show track number and volume/pan; external
  Live changes refresh pad and S-LED state on tick.
- [x] **Hardware-only (real F1):** Mixer/Track device-control mode, memory,
  and BROWSE mode lamp. Enter from the SHIFT overlay (select a target or bank
  pad, or press the Mixer/Track layer pad when its memory is off and a
  target is active); plain K1-K4 drive the active target/current device's
  bank positions 1-4, F1-F4 still control lane volumes (108/127 ceiling),
  and holding `BROWSE` + knob adjusts lane pan for the visible tracks.
  Pressing the Mixer/Track layer pad again while SHIFT is held exits
  device-control mode (`F1: Track controls — Mixer/Track`); returning through
  the overlay after leaving an engaged Mixer/Track restores its own engagement
  and active target independent of Session's memory. The BROWSE LED is bright
  at rest while engaged and off at rest otherwise (bright while held as a
  modifier); overlay layer pads show the engaged state while SHIFT is held;
  locks and layer memory persist across Live restarts (ADR 0005).
- [ ] `S1`-`S4` stop lane clips with active/pending LED feedback; encoder
  turn scrolls tracks; `BROWSE`+encoder scrolls scenes; encoder push stops
  all clips; `SYNC`/`QUANT`/`CAPTURE`/`REVERSE`/`TYPE` keep their Session
  jobs; `BROWSE` and `SIZE` taps are reserved/inert.
- [ ] Display after transient returns to last Mixer value (no invented idle
  glyph).

### B5. Device layer

- [ ] Top two pad rows select up to eight devices on the selected track:
  populated slots dim blue, selected device bright white, empty slots off.
- [ ] Bottom two pad rows select up to eight parameter banks of the selected
  device: populated banks dim amber, selected bank bright white, empty off.
- [ ] Device selection follows Live's selected/blue-hand device; with no
  blue-hand device it falls back to the first device with real parameters
  (including nested rack chains); Drum layers use the active drum pad's
  chain context; missing devices/parameters show safe `F1:`/`F1HidMain:`
  statuses without crashing.
- [ ] `K1-K4`/`F1-F4` drive the eight parameters of the active bank
  (positions 1-4 / 5-8) with value-scaling takeover: no value jumps on
  touch, first CC seeds physical position, re-engaging after bank/device/
  track change never jumps; continuous parameters show 0-127 and status name;
  quantized parameters step through options showing option number and option
  name; write failures keep coherent state and report
  `F1HidMain: failed to set device parameter`.
- [ ] Drift device shows three curated personal banks (`Osc 1 + Amp Env`,
  `Filter + Filter Env`, `Osc 2 + Character`) then compacted `Default 1...`
  banks; other devices show automatic default banks; utility parameters
  `Device On`/`Device Active` are absent; bank memory is per track+device
  (restore, start bank 1, clamp when parameter count changes).
- [ ] Encoder turn scrolls the device window only when more than eight
  devices exist; `BROWSE`+encoder scrolls the bank window only when more
  than eight banks exist; both show window status messages.
- [ ] Encoder push toggles the selected device on/off (`F1: <device> on/off`,
  failure status); `SIZE` tap cycles parameter banks (wrapping) showing bank
  number; `TYPE` toggles Clip/Device detail view; `BROWSE` tap and `S1-S4`
  are reserved; `SYNC`/`QUANT`/`CAPTURE`/`REVERSE` keep their shared jobs.
- [ ] Device display idle shows the active parameter bank number.

### B6. Sequencer layer — Keys view (Melodic)

- [ ] `BROWSE` tap toggles Keys/Steps; entering Keys shows `KE` on display
  and status `F1: Keys view — <scale summary>`; entering Steps shows `St`
  and `F1: Steps view`; BROWSE LED bright in Steps, off in Keys.
- [ ] Melodic Keys 16-pad window starts at C3/MIDI 60 (octave 3 scale root
  for root C; bottom-left pad 1); pads ascend consecutive scale degrees
  left-to-right, bottom-to-top; encoder turn scrolls across the full MIDI
  0-127 range; default selection is bright white.
- [ ] Scale-role colours are distinct from green and white: root warm
  yellow, third red `(127, 0, 0)` (dim `(32, 0, 0)`), fifth fuchsia, seventh
  violet; bright when present in the selected clip, dim when absent; non-role
  in-scale dim blue; out-of-range/empty off. No cyan is used on pads (cyan
  and green are too similar); green is reserved for feedback/matched steps.
- [ ] Chromatic Chords interval guidance: with Dub on (Chromatic active),
  chord root pads at offsets 0/3/5/7/8/10 from the key root show root, third,
  fourth azure blue, fifth, sixth orange, and seventh colours (offsets 4 and
  9 share third/sixth; 1/2/6 stay dim blue); brightness follows clip
  presence, active selection stays white, and non-Chromatic scales plus the
  Notes layer keep their existing role colours.
- [ ] Dub Chords pad-press status shows note, interval label, formula and
  vibe, and scale summary, e.g.
  `F1: Chord F3 — 4th (iv/IV) — Sus2 (Floating) — C Chromatic (scale 5, root 1)`;
  display shows the Chromatic degree code (offset+1); non-Dub Chords and
  Notes keep the old status format.
- [ ] Scale catalog has three banks; selecting a root/scale writes the
  selected clip's root/scale (never global Song root/scale); new empty MIDI
  clips created later inherit the pending F1 scale/root; Chromatic runs in
  F1-local mode and exits on clip change/external scale change; selected
  scale already active is a safe no-op.
- [ ] `TYPE` tap toggles Notes/Chords (TYPE LED state confirms); holding
  `TYPE` ~0.5 s opens the Scale/Key overlay: pads 1-12 select roots C-B;
  pads 13-15 toggle Dub Chord Set, Rootless, and Octave Spread (active pads
  root-yellow, inactive dim blue, status `F1: Dub chord set on/off — ...`,
  `F1: Rootless on/off — ...`, `F1: Octave Spread on/off — ...`); pad 16 is
  off and inert; encoder cycles scales in the active bank, `S3`/`S4` switch
  scale banks, `TYPE` tap exits; while open, conflicting controls report
  status and do nothing; overlay only opens in Melodic Keys (not Drum/Steps);
  the `TYPE` LED stays bright for the whole open overlay, including after the
  opening hold releases and across ticks.
- [ ] Dub requires Chromatic: enabling Dub from a non-Chromatic clip or
  pending scale (e.g. C Major) switches to Chromatic at the same root (clip
  write or pending state, status `F1: Dub chord set on — C Chromatic ...`),
  and disabling Dub restores the previous scale at the current root with
  `F1: Dub chord set off — <restored scale summary>`; enabling Dub while
  already Chromatic changes no scale and disabling it leaves Chromatic. Root
  pads 1-12 still change root while Dub is on (keeping Chromatic/Dub and the
  remembered scale) and the restore uses the new root.
- [ ] Chromatic local fallback: on a clip whose Live clip scale write rejects
  Chromatic, enabling Dub still enters local Chromatic and plays the workbook
  shapes; disabling Dub restores the clip's previous scale cleanly.
- [ ] Dub auto-disable: while Dub is on, changing away from Chromatic via the
  overlay encoder, `S3`/`S4` bank switch, selecting another clip/track with
  a non-Chromatic scale, or an external clip scale change auto-disables Dub
  once with `F1: Dub chord set off — <new scale summary>`, clears the
  remembered scale, keeps the new scale, and later ticks do not repeat the
  status; root pads and S1/S2 stay coherent. Toggling Dub while the overlay
  is open syncs the scale bank so the next encoder turn acts on the current
  bank (Chromatic is in Pentatonic).
- [ ] Notes while Dub is on shows chromatic semitones (C3, C#3, D3) instead
  of Major/Minor scale notes; disabling Dub restores the scale-note grid and
  scale-bound chord family. Drum/None tracks clear nothing when Dub is on;
  returning to a non-Chromatic melodic scale auto-disables Dub.
- [ ] `S1` cycles chord formulas for the active Chord Set; `S2` cycles
  inversions 0-2; status/display report formula/inversion; scale-bound
  families (8) and Chromatic families (15) behave unchanged with the Dub set
  off; the Dub set cycles its 11 workbook shapes in order with names/vibes
  (e.g. `F1: Chord formula 3 Sus2 (Floating) — D Chromatic`) and exact
  fixed-semitone voicings while Chromatic is active (e.g. C Sus2 60,62,67;
  Cluster 60,61,66; Diminished 60,63,66); extended 4+ note shapes light the
  bottom LED; selected chord voicing matches pad highlight; `S3`/`S4` jump
  the whole 16-note window down/up one octave keeping pad position and show
  octave status/display, with limit/wrap behavior as expected.
- [ ] Keys `S1`-`S4` LEDs: holding an S button lights its bottom LED bright
  immediately; releasing returns `S1` to the extended-formula indicator and
  `S2`-`S4` off. No S LED sticks lit after release, a consumed modifier
  gesture (e.g. `S1`+encoder), a `SHIFT`/layer switch, or toggling `BROWSE`
  Keys <-> Steps while stopped (S3/S4 stay off). Steps S feedback matches:
  holding `S1`-`S4` lights that bottom LED, release returns to the running
  page or off when stopped, and mode/layer switches leave no stale S LED.
- [ ] Rootless and Octave Spread audibly transform the Chords layer for both
  chord sets (order Rootless, Octave Spread, Inversion): C Minor 7th rootless
  is 63,67,70; C-minor Rootless+Spread gives three distinct inversion
  positions with root 60: 67,75 / 75,79 / 79,87; a chord with a third
  raises the third by an octave, a chord without a third raises its first
  note above the root, collisions retry an octave, and a target near MIDI 127
  stays unchanged.
- [ ] `S1`/`S2` in Drum Keys are reserved (no chord editing); `S3`/`S4` act
  as drum octave/page controls (see B7).
- [ ] Pad tap selects and auditions the note/chord through F1Bridge (note
  on/off audible on routed target track; release stops note); encoder push
  auditions the active selection; empty/unsupported targets give safe
  status; missing F1Bridge reports `F1HidMain: F1Bridge control surface not
  found; audition will be silent` and latches display `90` until the next
  display action.
- [ ] `K1-K4`/`F1-F4` stay live context device controls with value-scaling
  takeover while in Keys view.
- [ ] Humanization in Keys view: pad presses and encoder-push auditions vary
  velocity (VEL), Chords layer strums low-to-high (STRM) and applies Voicing
  Tilt (TILT); hold `BROWSE` 0.5 s opens the Settings Menu and its tap exits;
  see the detailed checks in B12b.

- [ ] Playing-note flash (Melodic Notes, Melodic Chords, and Drum):
  user-held/auditioned notes flash bright green `(0,127,0)` for about 0.05 s
  (held pads stay green for the hold), and clip note onsets pulse bright blue
  `(0,0,127)` for 50 ms; the two layers are visually distinct and do not
  cancel each other when a clip note hits a pad already green from a hold.
  Pads return to their normal role/content colour; no note-duration tail.
  Releasing an F1 pad clears its green flash immediately. The active-selection
  pad stays white, including when it is one of the triggered notes; a pulse
  queued for a white pad does not override white. The Scale/Key overlay keeps
  its own root/toggle pad rendering. In the Chords layer, holding a root/chord pad keeps all
  matching chord-tone pads green for the hold and clears on release; a
  strummed encoder audition lights each tone's pad when that note actually
  fires. Drum Keys flashes populated pads and keeps empty/unpopulated pads
  off.
- [ ] Clip pulse stability: press different chord pads repeatedly while a
  chord clip plays in Keys. Presses must not clear/cut active clip pulses or
  reset the pulse schedule; clip blue onsets keep timing while held green
  tones remain visible. Open and close SHIFT (no pad held) while playing:
  pulses return after SHIFT release. Restart/attach a helper while playing
  (or force a resend): pulses are requeued, not lost. Muted clip notes never
  pulse. A 16-note hi-hat pattern and fast 1/32 notes flash evenly from the
  first loop through several loops with no dropped beats or double-flashes.
- [ ] Dense burst and tempo drift: queue more than 64 onsets in one lookahead
  window (for example repeated same-pad notes on one step); the first 64
  pulse immediately and the retained remainder drains on the next feedback
  tick with no lost onsets. Under small gradual tempo moves queued pulses stay
  in place; once accumulated timing drift for the furthest queued onset
  exceeds about 15 ms the queue clears and requeues at the new tempo without
  doubled pulses. Large simultaneous bursts do not stall Steps/Keys pad
  response or change recording red / held-white precedence.

### B6b. Per-Set sequencer state (`sequencer_state.json`)

- [ ] On a Set, set a non-default Dub Chord Set, a distinct formula index in
  each family, inversion, Rootless, Octave Spread, Chords picker layer, a
  non-default working root/scale (with no clip or a pending clip), and scroll
  the melodic window; restart Live or reload the script on the same Set and
  enter Melodic Keys: the picker LED, overlay toggle pads, scale/status and
  bottom-left note/chord audition match the saved state, including the
  scrolled window position. Valid Dub restore shows Chromatic in the scale
  summary.
- [ ] With a selected MIDI clip carrying its own scale, restart: the clip
  scale wins over the saved working root/scale; with no clip the saved
  working root/scale drives the pending Keys view; creating a new empty clip
  inherits it. A restored Dub state that meets a non-Chromatic clip scale (or
  a clip where local Chromatic is unavailable on reload) auto-disables Dub
  and persists the corrected `chord_set: "scale"` state; a clip whose own
  scale is Chromatic keeps Dub on.
- [ ] Previous-scale memory is in-session only: after restarting a valid Dub
  state, turning Dub off leaves Chromatic active (the previous scale is not
  restored across reload).
- [ ] Per-Set isolation: a second Set with the same track names starts clean;
  changing and saving it preserves the first Set's entry (check both in
  `sequencer_state.json`); Save As starts a new identity, moving/renaming the
  `.als` loses the saved state, and unsaved Sets share one bucket.
- [ ] Missing, corrupt, or unknown-version `sequencer_state.json` starts
  clean with defaults and does not disturb `settings.json` or
  `device_targets.json`; encoder scrolling does not write the file on every
  tick, and discrete changes (formula, inversion, toggles, picker, scale/root,
  octave jump) persist immediately without waiting for a tick.

### B7. Sequencer layer — Keys view (Drum)

- [ ] On a Drum track, Keys shows a cyclic 16-note page anchored at C1/MIDI
  36 (bottom-left local pad 1); local pad numbers 1-16 are shown on
  display/status; populated pads not in clip are dim blue, populated pads
  present in clip dim green, empty pads off, active populated pad bright
  white.
- [ ] Plain encoder turn moves selection one note at a time within the
  current 16-note page, wrapping within the page and showing local pad
  number 1-16; empty pads are selectable and encoder push gives
  `F1HidMain: drum pad is empty` without crashing.
- [ ] `S3`/`S4` tap jump the whole 16-note window down/up one octave keeping
  the same local pad position, display the new window start note (including
  dot convention >99/100-127), and show octave/status; repeated jumps wrap
  through the documented page starts (`36↔52↔68↔84↔100↔116↔4↔20↔36`).
- [ ] `S3`/`S4` + encoder turn jump 16-note drum pages, display the new page
  start note and suppress the S page-select tap on release; S3/S4 do not
  show octave-unavailable errors when held for page jumps.
- [ ] Encoder push on a populated pad auditions it; layered voices at the
  same step/selection behave consistently; drum rack detection works when
  the Drum Rack is nested inside a rack chain.

### B8. Sequencer layer — Steps view core

- [ ] `BROWSE` from Keys enters Steps (`St`); pads are steps 1-16 of the
  selected page; four pages cover 64 steps; display idle shows the current
  page number 1-4; `S1`-`S4` tap page select 1-4 (S2 fires on press, S1/S3/S4
  on release) with status `F1: Page N/4 — steps X-Y`.
- [ ] Holding `S1` and turning the encoder changes loop length 16/32/48/64
  with clamping and status `F1: Loop length ...`; `S1`+encoder push while
  S1 held (no step held) copies extended pages (see B10); loop edits and copy
  are refused/guarded on recording or queued-to-record clips.
- [ ] `SIZE` tap toggles auto-follow with status `F1: Auto-follow ON/OFF`;
  when ON the visible page follows the playing clip's page transitions,
  locks while a step is held, and manual page tap turns auto-follow OFF.
- [x] Playhead is bright solid yellow on the playing selected clip's
  current step for exactly one 16th step, delivered by helper pulses at the
  60 Hz clock: at 120-174 BPM watch the playhead move step to step — it must
  look evenly timed with no visible lag or skipped steps (this was laggy
  when painted from the Python tick). VERIFIED 2026-12-27 on real F1
  hardware: smooth and evenly timed through 174 BPM. It follows the clip
  loop/wrap
  correctly, overlays recording red, and a held white step stays white while
  the playhead passes. A recording/armed selected clip shows red underneath;
  no idle animation appears when nothing is playing. Between coarse/frozen
  clip position updates the playhead advances from the monotonic clock at
  song tempo; manual seeks, loop changes, page jumps, and tempo drift resync
  or requeue the pulses. Auto-follow page turns use the same predicted
  playhead and the playhead follows onto the new page immediately.
- [ ] Editing the selected clip externally (for example adding a note in
  Live while on Keys or Steps) refreshes the grid/Keypad content within about
  one second via the bounded content poll, without waiting for a track/slot
  change. Mode/layer/SHIFT switching and Settings Menu exit repaint every
  Steps pad completely (no stale cached colours).
- [ ] Step colours: held/active selection bright white; occupied matching
  the active selection bright green; occupied other-notes dim blue; occupied
  outside current loop very dim grey; playhead bright yellow; recording/
  armed red; long-note continuation steps breathe low brightness in the
  start event's content colour.
- [ ] Pressing a step pad reacts immediately; releasing without any other
  interaction toggles the step (empty step adds active selection, occupied
  step clears), committed as one undo action; empty-clip creation happens
  once inside that same undo group.
- [ ] Pressing a step pad then touching any knob/fader/encoder/S button
  while held commits the draft on release as one undo action; no partial
  writes occur before release; outside-loop occupied steps remain visible
  and editable with a status message; invalid/no-target operations report
  status.
- [ ] `SIZE`+multiple step pads batch-toggles them; while multiple step pads
  are held, knob/fader/encoder movement is ignored with status
  `F1: Multi-step toggle — release step pads before editing`.
- [ ] Step editing while a step is held: `K1` Velocity, `K2` Gate
  (25%/50%/75% sub-steps, whole steps 1-16, Slide in Melodic), `K3` Nudge
  0-99, `K4` Ratchet 1-4; display/status identify step and parameter;
  Gate/Ratchet readback/caps and ratchet velocity ramp to 50% at last hit
  behave; `F1-F4` stay live device parameters; encoder edits Pitch
  diatonically on Melodic tracks (updating active selection and Keys
  window) or drum voice/page on Drum tracks; held-step knobs map absolutely
  by position and encoder movement never jumps.
- [x] Held-step knobs are absolute on real F1: moving `K2` to the center
  detent sets Gate to 1 step (display `01`), left end sets 25 (`25`), right
  end sets Slide (`27.` in Melodic Notes) or 16 steps (Chords/Drum); holding
  a step without moving a knob leaves its Gate unchanged; the same `K2`
  position gives the same Gate on steps with different starting Gates;
  `K1` position maps to Velocity 0-127, `K3` spreads Nudge 0-99 across the
  turn, `K4` spreads Ratchet 1-4 evenly (left end 1x, right end 4x); the
  display shows each value while turning. Verified on real F1 by the
  performer on 2026-12-29.
- [ ] `TYPE`+`S1`/`S2`/`S3`/`S4` assigns the preset target Velocity/Gate/
  Nudge/Ratchet (works with or without a step held, persists in memory,
  suppresses TYPE tap/overlay and S page-select; S LEDs show armed target
  bright while TYPE held and others dim); no Pitch preset target exists.
- [ ] While a step is held, `S1`-`S4` apply presets for the armed parameter:
  Velocity 32/64/96/127; Gate 1/2/4/Slide (or 16 for Drum); Nudge 0/33/66/
  99; Ratchet 1/2/3/4, with status confirmation; presets do not edit other
  parameters.
- [ ] Humanization in Steps view: newly placed steps (including chord notes
  and Drum voice retargets) and Velocity presets write varied velocities
  relative to their base/preset level; re-applying the same preset re-rolls;
  `K1` manual Velocity edits stay exact. Melodic chord steps also apply Tilt
  and Strum at placement (lowest note on the step start, higher notes delayed
  inside the same step cell); `STRM 0`/`TILT 0` disable each independently;
  Drum steps apply Velocity Variation only. See the detailed checks in B12b.

### B9. Long notes and dim-pad pick

- [ ] On Melodic Notes/Chords, hold a start step pad and press a later end
  step pad on the same 16-step page: range draft covers inclusive steps on
  release; empty start creates active selection notes, occupied start keeps
  its pitches; covered later events are cleared and start Gate spans the
  inclusive length; one undo restores the original range; continuation pads
  breathe in the start event colour with low brightness; status confirms
  long-note range and commit/undo.
- [ ] Invalid long-note ranges (end before/at start, other page) do nothing
  except status; Drum tracks disable the long-note gesture with status and
  suppress toggle; Gate remains editable on Drum via K2.
- [ ] Dim-pad pick (Melodic): hold an occupied dim step (dim blue/grey) and
  press encoder push -> auditions its notes and makes its exact notes the
  active selection without modifying/clearing the step; on release the step
  remains and turns bright because it matches the active selection; a
  recognizable chord pick in the active Chord Set syncs chord formula,
  inversion and Rootless/Octave Spread flags so new steps reuse the voicing;
  subsequent Pitch edits transpose diatonically and update the Keys
  window/selection.
- [ ] Dub chord recognition in Steps: with the Dub set active (Chromatic
  active), a step holding an exact Dub voicing (e.g. C Cluster 60,61,66) or a
  transformed Rootless/Octave Spread voicing picks as its recognized Dub
  formula/root, placement copies the active Dub voicing to empty steps, and
  readback keeps that root; Steps pitch editing moves chromatically while
  Dub is on. Existing steps holding Dub shapes while Dub is off and the
  scale is non-Chromatic fall back to the active Scale set recognition; with
  the Scale set active, existing scale-bound and Chromatic
  recognition/priority is unchanged.
- [ ] Drum voice pick: hold any unedited occupied Drum step (dim or lit) and
  press encoder push -> first audition the currently active voice if it is
  present at the step, then subsequent pushes cycle all voices present at
  that step in ascending MIDI pitch order with wrap-around (e.g. active snare
  -> hi-hat -> kick); each push auditions only the chosen voice, the clip is
  not modified, and release keeps the last auditioned voice as the active
  selection for new steps.
- [ ] Drum voice pick on a dim step whose active voice is absent starts at
  the lowest voice present; empty and already-edited held steps keep the
  original draft-audition behavior (encoder push auditions the held draft).

### B10. Page copy and extension

- [ ] Prepare a clip with notes on page 1 (and for 32/48/64 targets, notes
  across source pages); extend loop with `S1`+encoder then hold `S1` and
  press encoder push (no step held) to copy source pages into target pages:
  tiling map `16→32`, `16→48`, `32→64`, `48→64`, accumulating from the
  original baseline on repeated extensions.
- [ ] Copied notes preserve pitch/chords/drums/velocity/gate/slide/nudge/
  ratchet/timing and non-F1 note fields; overlapping notes are untouched;
  target pages are atomically replaced.
- [ ] Status/display show copy result and pending-copy reminders; success
  updates baseline; undo restores old target notes and pending state; copy
  failure restores originals, keeps pending copy and reports failure;
  recording/queued-to-record clips are refused; empty source/no pending copy
  gives safe status; copy does nothing while a step is held; pending-copy
  memory is per clip identity.

### B11. Recording, playback and F1Bridge parity

- [ ] `QUANT` cycles Live's recording quantization (while stopped stores
  choice; applies on record or immediately if recording); display/status
  confirm; failures report `F1HidMain:` and latched error code.
- [ ] `CAPTURE` toggles recording from Keys mode on a valid selected MIDI
  slot: arms/restores the selected track, uses Live/recording length rules
  (empty clip created as required), applies pending quantization, stops and
  restores arm state; already-armed track stays armed; blocked in Steps with
  `F1HidMain: record is only available in Keys mode`; audio/empty slots
  rejected with status; recording/queued clips refuse delete/duplicate/page
  copy/loop edits.
- [ ] Recorded Keys mode notes preserve the humanized velocities (and
  low-to-high Chords layer strum stagger with Voicing Tilt applied) in the
  recorded clip; VEL 0 removes velocity variation (base 100; Chords layer
  TILT/STRM still apply as configured).
- [ ] F1Bridge audition/recording actually produces sound on the target
  track (MIDI From `IAC Driver (from_python)`, Monitor In, Armed, instrument
  audible); Log.txt shows `F1Bridge note on`/`note off`; missing F1Bridge
  shows status/message and latched code `90` and recovers when F1Bridge is
  enabled.
- [ ] Playback/playhead: start playback and verify playhead moves correctly
  across loop length/pages/loop origin; auto-follow follows page transitions
  and locks while a step is held; manual page tap turns auto-follow off;
  edited/copied clips keep note fields and loop length; selected clip
  targeting follows Live's highlighted clip slot and manual clip selection
  wins; audio/non-MIDI statuses are safe.

### B12. Live-show safeguards and error paths

- [ ] Panic: hold any controls/step/overlay/menu then press
  `TYPE`+`ENCODER_PUSH` -> all held inputs/notes release, pending Strum
  note-ons cancel with already-fired chord notes released and `release_all_notes`
  called so no late/stuck notes sound, drafts cancelled,
  display clears held transient, status `F1: Panic — released held controls`,
  error code `96` latches on display until next display action; works across
  all four layers and Keys/Steps/overlay; suppresses audition/pick/TYPE tap.
- [ ] Watchdog: hold a pad/button/note without releasing for >8 s ->
  held state/notes release automatically with
  `F1HidMain: released stale input state` and latched code `96`; next input
  works normally. An open Settings Menu alone is not stale held input and
  stays open until exited or dismissed.
- [ ] Disconnect cleanup: quit/disable the `F1HidMain` Control Surface row
  or disconnect Live -> held notes/inputs release, session highlight hides,
  helper stops, all F1 lights clear, no stuck notes/LEDs; reconnect/restore
  reloads cleanly on Session.
- [ ] Physical USB hotplug: unplug F1 while Live runs -> helper releases held
  CCs (no stuck notes), pads/LEDs clear; replug -> helper reattaches
  automatically, full state resumes without restarting Live.
- [ ] Helper restart: kill helper while Live runs -> no crash, rate-limited
  restart (~2 s), log `F1HidMain: HID helper restarted`, entire pad/LED/
  display feedback resent; repeated failures log rate-limited status rather
  than spamming.
- [ ] Error-code latching and prefixes: trigger representative errors
  (missing bridge 90, parameter/root/scale/loop write failure 91, clip-related
  failure or copy/loop blocked by recording 93, record/quantization failure
  94, transport/undo/detail/stop-all failure 95, panic/stale release 96,
  other failure such as device select/toggle/track state/pan/scene launch 99); display
  latches the code after transient and clears on next display action;
  informational status is `F1: ...`, errors/blocked statuses are
  `F1HidMain: ...`; Log.txt has no traceback. Check callback/log rate limiting
  does not spam during rapid control changes.
- [ ] Reserved controls and safe failure paths: pressing unused/reserved
  controls (Session BROWSE tap; Mixer BROWSE/SIZE taps; Device BROWSE/S1-S4;
  etc.) does nothing and leaves LEDs in their normal state; failed Live
  operations show status/error instead of crashing or silently doing nothing.

### B12b. Humanization and Settings Menu

See [F1HidMain Humanization and Settings Menu](f1hidmain-humanization.md)
for the authoritative behaviour, display conventions, and ADR 0001/0002
rationale. All items below require the installed `F1HidMain` package.

#### Settings Menu gestures and display

- [ ] From Keys mode, hold `BROWSE` for 0.5 s (without turning anything else):
  the Settings Menu opens at the first entry (`VE`), status
  `F1: Settings — VEL 8%`, `BROWSE` LED bright. Releasing the hold keeps the
  menu open.
- [ ] From Steps mode, hold `BROWSE` 0.5 s: the menu opens the same way; tap
  `BROWSE` exits back to Steps (`St`, status `F1: Steps view`).
- [ ] Quick `BROWSE` tap (<0.5 s) still toggles Keys ↔ Steps and never opens
  the menu.
- [ ] Leave the open Settings Menu idle for more than 8 s: it stays open with
  no stale-input error (`96` or `F1HidMain: released stale input state`); a
  `BROWSE` tap then exits back to the current mode.
- [ ] While the menu is open, pads are off and pads/knobs/faders/`S1`-`S4`/
  `TYPE`/`SIZE` do not change clips or mode; shared `SYNC`/`QUANT`/`CAPTURE`/
  `REVERSE` remain live, and pressing `SHIFT` opens the layer menu and closes
  the Settings Menu.
- [ ] Encoder turn scrolls entries with wrap-around `VE` → `Sr` → `tL` →
  `VE` (reverse too); status shows `F1: Settings — VEL 8%`, `F1: Settings —
  STRM 12 ms`, `F1: Settings — TILT 6`; scrolling resets the code transient.
- [ ] Browsing display: after opening/scrolling, the two-character code is
  shown for ~2 s, then idle ticks alternate the formatted value and the code
  each second (e.g. `08` then `VE`); editing shows the live value.
- [ ] Encoder push enters edit (display `08`, status `F1: Edit VEL — 8%`);
  encoder turn changes by one per step and clamps at range limits; encoder
  push confirms, saves, and returns to browse status `F1: Settings — ...`.
- [ ] `BROWSE` tap exits the menu from browse and from edit; an unconfirmed
  edit is discarded (not saved and not applied), display returns to `KE` or
  `St`.
- [ ] Negative TILT display: `-1`..`-9` show minus on the left digit and the
  magnitude digit on the right; `-10`/`-11`/`-12` show `-0.`/`-1.`/`-2.`
  (right dot marks two-digit magnitude) and are distinguishable from
  `-0`..`-2`; positive values show `06`/`12`.

#### Ranges, defaults and off states

- [ ] `VEL` 0–15 (default 8): at 0, Velocity Variation is off — repeated pad
  presses/auditions/step placements make no random draws and keep the base
  velocity (single notes 100; S presets 32/64/96/127). Chords still apply the
  independent `TILT` (default +6) and `STRM` (default 12) shaping; set
  `TILT 0` and `STRM 0` as well for fully fixed, flat block chords at the
  fixed base.
- [ ] `STRM` 0–25 ms (default 12): at 0, Strum is off — Chords layer notes and
  encoder-push auditions fire together immediately with no tick delay.
- [ ] `TILT` -12…+12 (default +6): at 0, Voicing Tilt is off — all chord notes
  keep the same base velocity before Velocity Variation.
- [ ] Values clamp at both ends (VEL 15/0, STRM 25/0, TILT +12/-12) and
  persist as confirmed.

#### Persistence and failed save

- [ ] Confirm an edit: `settings.json` appears/updates next to the installed
  package (`~/Music/Ableton/User Library/Remote Scripts/F1HidMain/settings.json`)
  with keys `VEL`, `STRM`, `TILT`; restart Live/script and confirm the menu
  and note behavior use the saved values (defaults 8/12/+6 when absent).
- [ ] Delete `settings.json` and reload: defaults return; corrupt/truncated
  JSON, non-object JSON, or out-of-range/bad values load safely (defaults or
  clamped) with no traceback.
- [ ] Failed save (e.g. make the installed `settings.json` read-only/folder
  unwritable, confirm an edit): status/log show
  `F1HidMain: failed to save settings`, display latches code `99` after the
  transient, no traceback, the confirmed value stays active in memory, and
  the controller stays responsive (exit/reopen works).

#### Velocity Variation (baked values)

- [ ] Keys mode Notes layer, Chords layer, and Drum pads: repeated presses of
  the same pad emit slightly different velocities around 100 (default VEL 8;
  range scales with base, ±1 minimum, clamped 1–127); encoder-push auditions
  vary the same way; with VEL 0 they keep the base velocity (single notes
  exactly 100; Chords layer still follows TILT/STRM as above).
- [ ] Velocity Variation also applies on a Drum Rack track in Drum Keys and
  Steps mode (Drums have no chord tilt/strum, only Velocity Variation).
- [ ] With CAPTURE armed and F1Bridge routed to an audible instrument, recorded
  notes carry the emitted varied velocities; the recorded clip loops with the
  same baked velocities (no `velocity_deviation` expression needed).
- [ ] Steps mode new step placement (Melodic Notes/Chords, Drum, drum voice
  retarget) writes varied velocities into the clip notes; chord notes vary
  independently. Drum and single-note Starts stay on the grid; chord step
  Strum offsets are covered below.
- [ ] Steps mode Velocity `S1`–`S4` presets (32/64/96/127) humanize relative
  to each preset level (ghost 32 varies less than accent 127); re-applying
  the same S preset draws fresh values and commits them.
- [ ] Ratcheted step: Velocity `S1`–`S4` humanizes every ramp hit around its
  ramp base; manual `K1` Velocity edits after placement or on an existing
  humanized step write the exact dialed value (no re-roll); Gate/Pitch/Nudge/
  Ratchet edits preserve baked velocities; page copy preserves baked values.

#### Voicing Tilt

- [ ] Positive TILT (default +6 or +12): Chords layer pad press and
  encoder-push audition keep the highest note at base velocity and lower the
  other notes by the tilt amount (clamp 1); no note is raised above base.
- [ ] Negative TILT (-6 or -12): the chord's root pitch keeps base velocity
  and other notes are lowered; use S2 to invert the chord (e.g. second
  inversion) and confirm the true root is still emphasized even when it is no
  longer the lowest/highest note; use `Octave` formula (S1 cycle) and confirm
  both doubled root pitches keep base velocity together.
- [ ] Single-note Notes layer selections and unisons skip tilt (velocity
  unchanged before Velocity Variation); TILT 0 leaves all chord notes equal.
- [ ] With VEL >0, tilt then variation applies: target notes vary around the
  base and non-target notes vary around the lowered base, preserving the
  emphasis and never exceeding base headroom.
- [ ] Steps mode Melodic chord placement and Velocity `S1`–`S4` presets apply
  Tilt before Velocity Variation; positive Tilt keeps the top note at base and
  lowers the other notes, negative Tilt keeps the true root (including under
  inversion) and lowers the rest; single/drum/unison steps skip Tilt; TILT 0
  leaves chord notes equal; manual K1 edits stay exact.

#### Strum

- [ ] Chords layer pad press staggers notes low-to-high: lowest sounds on
  press, later notes on ticks at `i × STRM` ms (default 12 ms, e.g. C-E-G at
  press / 12 ms / 24 ms); encoder-push chord audition staggers the same way;
  note-offs on pad release are immediate for all fired notes.
- [ ] Tick-quantization expectation: due note-ons fire on the existing ~16 ms
  fast Keys tick (or the 50 ms controller poll when the fast path is
  unavailable), so audible spacing is rounded up to the next tick; for example
  `STRM 5` and `STRM 12` may sound the same while `STRM 12` and `STRM 24`
  differ by one fast tick. Schedule values are exact in tests; judge by ear
  with this limitation in mind (no dedicated timer is added).
- [ ] Set `STRM 0`: Chords layer pad/audition fires the full chord immediately
  with no delay and no later scheduled notes.
- [ ] Release the chord pad before the final note is due: remaining pending
  notes are canceled (no late note-ons), already-fired notes receive note-offs
  immediately, and later ticks emit no stray notes or note-offs.
- [ ] Switch Keys ↔ Steps during a pending strum, leave the Sequencer layer
  via SHIFT/another layer pad, or open the SHIFT overlay: pending strum notes
  cancel immediately, fired notes release, and no late notes sound.
- [ ] Panic `TYPE`+`ENCODER_PUSH` during a pending strum: pending notes cancel
  and already-fired notes release along with `release_all_notes` (all notes
  silent, no stuck/late notes); panic status/error code `96` behaves as in
  B12.
- [ ] With CAPTURE recording armed, a Chords layer strum records the notes
  low-to-high with the staggered timing in the recorded clip (and humanized/
  tilted velocities), consistent with what is heard.
- [ ] Steps mode Melodic chord placement with STRM >0 bakes low-to-high note
  start offsets: lowest note is on the step start, later notes are delayed by
  `rank × STRM ms` converted at the current Song tempo (e.g. 12 ms at 120 BPM
  gives 0.024-beat steps: 0 / 0.024 / 0.048 for a triad), capped at 75% of one
  16th step; STRM 0 writes all notes on the step start. Step 1 shows matched
  and step 2 stays off (default one-step Gate trims delayed note durations to
  end at the step boundary, so no continuation cell lights); changing tempo
  after placement scales the baked beat offsets.
- [ ] On a strummed chord step, Gate/Pitch/Velocity edits, long-note gestures,
  page copy, and undo/redo preserve the relative start offsets; Gate `<= 1`
  step clamps delayed note ends to the cell and keeps step 2 off, while Gate
  `2`+ steps and long-note gestures still light continuation step 2 on purpose;
  Nudge preserves the spread and clamps its maximum so the last note stays
  inside the step; Ratchet preserves per-pitch offsets (scaling them if needed),
  clamps hit ends inside the cell, and Ratchet readback still reports the count.
  Drum and single-note melodic steps never strum.
- [ ] By-ear A/B (tick-quantized): on typical chords/patches/tempos, set
  `STRM 5` and compare against `STRM 12–18`. Because due notes fire on the
  next ~16 ms fast tick (50 ms poll fallback), 5 and 12 ms can quantize to the
  same tick, so repeat across patterns/tempos and also compare `STRM 0` and
  `STRM 25` to hear the tick steps. Record the preferred feel in B13. If the
  ear decides a different default is better, change the `STRM` default in
  `F1HidMain/settings.py` (`SETTINGS_ENTRIES`) and update tests/docs to match;
  otherwise keep the 12 ms default.

### B13. Performance, flicker and sign-off

- [ ] 60 Hz animation stability on real F1/Live: run an animated state
  (playing/queued clips, breathing long note, moving playhead) continuously
  for at least 60 s; no visible flicker, LED resets/blanking, stuck pads, or
  display glitches; helper stays alive (record helper CPU/RSS with
  `ps -o pid=,pcpu=,rss=,time= -p <helper-pid>` and any observed issues).
- [ ] Input latency: measure press-to-sound/feedback latency with physical
  controls (e.g. `--watch --verbose` receipt plus timestamped MIDI monitor on
  IAC Bus 1, and Live audio/visual observation); record typical and worst
  values under the same 60 Hz animation load.
- [ ] 30 Hz fallback if flicker appears: apply `--fps 30` as documented in
  [f1hidmain-setup.md](f1hidmain-setup.md) (installed `main.py` args or
  manual helper test), restart/toggle row, verify visuals stabilize with no
  flicker/blanking, record observations. Confirm normal 60 Hz works on the
  test unit.
- [ ] Record a summary of hardware results here (date, unit serial, Live
  version, pass/fail per section, observed latencies/CPU/RSS, flicker
  observations, Strum 5 ms vs 12–18 ms A/B preference, any humanization
  observations, and any deviations): ________________________________________.

## C. Known verification status for this commit

- 2026-12-29, real F1 hardware, held-step knob pass: the absolute K1-K4
  held-step mapping is verified in Live. K2 gate dialing is predictable,
  the values match the knob position on any held step, and the other three
  knobs behave as documented. No defects reported.
- 2026-12-29, real F1 hardware, performer jam-session pass (Live 12.4
  Lite, installed User Library build of `fix/42-review-round-2`): the
  Session/Mixer device-control items above are verified — layer-pad
  toggle, per-layer memory across overlay round trips, the control
  split (knob device positions 1-4, fader lane volume, BROWSE+knob lane
  job), the BROWSE mode lamp, the overlay layer-pad four-state
  indication, value-scaling re-seed in use, restart restore with the
  parameter bank, and per-Live-Set isolation (a second project with the
  same track names starts clean). No defects reported. Found and fixed
  during the pass: the bank did not ride the lock (commit b818787) and
  the store was not per-Set (commit 8602c7a).
- Humanization (Velocity Variation, Strum, Voicing Tilt), the Settings Menu
  gestures/display, and `settings.json` persistence/save-failure handling are
  covered by headless event-seam, engine-seam, and settings-store tests only.
  No human/F1 hardware verification of the Settings Menu, audible humanization,
  recorded stagger, or the Strum 5 ms vs 12–18 ms A/B has been performed yet;
  see B12b.
- Dub chord set/voicing toggles, the Chromatic-only Dub requirement and
  previous-scale restore, auto-disable, interval pad colours/status, Steps
  recognition across the active chord set and voicing transforms, and
  per-Set `sequencer_state.json` persistence are covered by headless
  controller/engine/store tests only. No human/F1 hardware verification of
  overlay pads 13-15, Rootless/Octave Spread audibility, Dub-on scale switch
  from Major/Minor, interval pad colours and status text, Chromatic Notes
  grid, local Chromatic fallback, auto-disable, or restart restore of
  sequencer state has been performed yet; see B6, B6b, and B9.
- The global idle beat readout (5 s quiet gate, single right digit 1-4,
  global across layers, input/transport/seek resets, transient/error/hold
  precedence, and stop behavior) is covered by headless controller tests
  only. No human/F1 hardware verification of the display readout legibility,
  timing on the Python tick refresh, or the 5 s threshold behavior has been
  performed yet; see B2c.
- Helper output frame path, debug modes, exit cleanup code path, error
  handling, 60 Hz/30 Hz streams, coalescing burst, and host-side performance
  were exercised on real F1 serial `E56F529B`.
- Input-report hardware delivery, visual LED/display verification, Live
  integration, hotplug, flicker, physical gestures, audible audition/
  recording, and all manual checklist items remain pending human execution
  because:
  1. the worktree helper binary lacked macOS Input Monitoring permission;
  2. no physical human interaction was performed (do not fake presses);
  3. `F1HidMain` was intentionally kept in the worktree and not installed
     into Live's User Library during automated work (Live 12.4.17 was running
     the legacy `F1Main`/`F1Bridge` setup).
