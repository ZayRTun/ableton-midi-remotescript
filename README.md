# ableton-midi-remotescript

Custom Ableton Live MIDI Remote Scripts for using a **Native Instruments
Traktor Kontrol F1 (mk1)** as a step sequencer in **Ableton Live 12 Lite** on
macOS.

## Current features

- **F1HidMain (HID-native rewrite)**: new separate package `F1HidMain/` with
  its own dumb Rust helper (`bash F1HidMain/build_helper.sh`). It owns the
  F1 HID transport directly: fixed single-map input CCs on channel 13
  (14-bit MSB/LSB knobs and faders, real SHIFT input), exact RGB pad
  feedback, a 2-digit 7-segment display, 60 Hz output with 30 Hz fallback,
  1 s keepalive, hotplug release/reattach, and automatic helper
  start/restart with full feedback resend. Four SHIFT-menu layers —
  Session, Mixer/Track, Device, and Sequencer (Keys/Steps) — preserve the
  V2 domain feature set (clip grid/mixer, device banks/takeover, scale/
  chords/Melodic and Drum Keys, 64-step editing, long notes, dim-pad pick,
  TYPE+S presets, page copy, recording/playback, live-show safeguards).
  The global SHIFT overlay adds four device-target lock pads, direct
  parameter-bank pads 1–8, and S1–S4 lane track selection: selecting a track
  focuses its playing MIDI clip (so Keys/Steps follows it after SHIFT
  release), arms that track exclusively, and shows only the selected lane's
  S LED while SHIFT is held. Selecting a target or bank in Session/Mixer
  switches K/F into device-control mode until the active layer pad is
  pressed again. Drum voice pick cycles all voices at a held unedited step
  starting from the active voice and auditions only the selected voice.
  Empty MIDI slot creation in Session also arms that track exclusively.
  Install it as a separate Control Surface row with Input
  `IAC Driver (Bus 1)` and Output `None`. The old `F1Main` package,
  template and tests remain untouched and should be disabled while
  `F1HidMain` runs; `F1Bridge` remains unchanged for audition/recording
  notes. Humanization adds Velocity Variation, Chords layer Strum and Voicing
  Tilt, adjustable in the hold-BROWSE Settings Menu and persisted to
  `settings.json` next to the script. In Steps mode, Velocity Variation,
  Voicing Tilt, and chord Strum are baked into placed clip notes (Strum as
  low-to-high start offsets inside the step cell, with one-step-gate note ends
  trimmed to the boundary so the next step does not light). Keys user
  feedback uses green and clip playback pulses use blue, with red for the
  third-role pads (no cyan/green mix on pads). Keys clip-playback flashes
  use a monotonic playback tracker, selection-independent one-shot
  helper-queued pulses with immediate start/end frame writes, and shared
  clip-note indexing/render caches for Keys and Steps; the Steps playhead
  itself is helper-pulsed at 60 Hz so it stays evenly timed at any tempo.
  See
  [F1HidMain setup](docs/f1hidmain-setup.md),
  [Humanization and Settings Menu](docs/f1hidmain-humanization.md) and the
  [verification checklist](docs/f1hidmain-verification-checklist.md).
- **HID transport (F1Main)**: a bundled Rust helper (`F1Main/helper`, built
  with `F1Main/build_helper.sh`) owns the F1 native HID device. It sends input
  as the existing two-page MIDI CC maps to IAC `Bus 1` and writes RGB pad,
  button, and 7-segment display frames from a stdin pipe. `F1Main` starts the
  helper automatically and falls back to the MIDI output path if the helper is
  unavailable. See [HID mode setup](docs/hid-mode.md).
- **F1Main**: 64-step (4 x 16) Steps sequencer with loop-length control,
  auto-follow, 64-step playback, active page persistence, and page-copy tiling
  for extended loops.
- **Step event editing**: hold a step to edit an in-memory draft with
  Velocity/Gate/Pitch/Ratchet/Nudge via encoder and S1-S4 presets;
  the Live clip is untouched until release, then the whole gesture commits
  once as one undo action (or clears on tap-release with no interaction).
  Melodic/Chords use one event per step; Drum keeps layered hits and edits the
  active voice. Empty steps are drafted until release as well.
- **Ratchet**: per-step repeat count 1-4; Velocity on a ratcheted step sets
  the first-hit base and automatically ramps repeated hits linearly to 50% at
  the last hit. Invertible Gate/Nudge timing inside the 1/16 step, readback
  heuristics for existing notes, and full note-field/page-copy preservation.
- **Gate sub-steps**: Gate encoder spans 25%, 50%, 75% of a 1/16 step, whole
  steps 1-16, and TB-303-style Slide in Melodic Notes. Display codes 25/50/75
  identify sub-steps.
- **Steps targets Live's highlighted clip**: launching or relaunching a clip
  from the session Clip Grid immediately highlights that launched slot in
  Live and refreshes the Keys/Steps context, so switching to the step page
  already targets the launched clip. Manual clip selection in Live always
  wins.
- **Keys mode and scales**: per-clip root/scale control with pending
  inheritance for new clips, defensive Live scale catalog, three scale banks,
  a Scale/Key overlay (TYPE hold), chord formula families (scale-bound 8 /
  Chromatic 15), shared inversion, and S3/S4 whole-window octave jumps in Melodic and Drum Keys.
- **Drum / Melodic / none context detection**, including Drum Racks nested in
  rack chains, plus defensive handling of Live's non-drum pad query exception.
- **Session page / Shift page swap**: the template's default **Basic** page now
  carries the Session controls, so F1 starts immediately on clip launching and
  the native 4x4 session box/pads render on project load before any input and
  the session highlight stays visible across Basic/Shift page switches;
  pressing F1 SHIFT opens the Controller Editor **Shift** page carrying the
  Keys/Steps sequencer and base device controls.
- **Session controls (isolated Shift CC map / Track Controls / Device Controls / Mixer)**: a native 4x4 Live session window (one-track/one-scene
  encoder navigation; `BROWSE`+encoder vertical), Clip Grid that always
  launches/restarts clips under Live launch quantization with clip color and
  state mirroring on the RGB pads and creates an empty 1-bar MIDI clip when
  pressing an empty slot pad; clip-grid modifiers add scene launch (`BROWSE`+
  pad), clip duplicate (`CAPTURE`+pad), and clip delete (`REVERSE`+pad with
  Basic REVERSE undo), Track Controls pads (Arm, Solo, Track
  Activator, Select Track in Ableton colors), `S1-S4` lane stop buttons with
  LEDs plus `S1-S4`+encoder lane pan, `ENCODER_PUSH` Stop All, `REVERSE`
  Clip/Device detail-view toggle, paired Session <-> Track/Device modes with
  `TYPE` K/F override, Device Controls with depth-first device navigation
  (`SIZE`+encoder) and parameter banks (`CAPTURE`+encoder), and Mixer faders
  for visible volumes plus send-slot knobs (`SIZE`+encoder selects Send A/B/...)
  with value scaling and full display/status feedback.
- **Live-show safeguards**: callback exception boundaries and deferred
  refreshes, 8 s stale-input watchdog, `TYPE` + `ENCODER_PUSH` panic release,
  disconnect note cleanup, bridge helper startup timeout/restart and
  rediscovery, recording arm restoration, contextual idle display and latched
  error codes (`90`-`99`).
- **Context device controls**: K1-K4/F1-F4 control 8 real parameters per bank
  of the selected/context device. Utility entries (`Device On`, `Device Active`)
  are filtered out. Melodic tracks fall back to the first device with real
  control parameters when no blue-hand device is selected (so selected tracks
  and instrument racks work immediately). Drift has three curated personal
  banks first (`Osc 1 +
  Amp Env`, `Filter + Filter Env`, `Osc 2 + Character`) with both Drift ADSR
  envelopes on the faders, followed by compacted default banks for the
  remaining parameters; other devices use automatic default banks. Hold
  `CAPTURE` + turn the encoder to switch banks (wrapping; bank number/name on
  display/status). Banks are remembered per track and device. Knob/fader
  takeover uses value scaling; continuous values show 0-127, quantized values
  step through options with display option number and status name.
- **Live status feedback**: short `F1: ...` informational messages, including
  pending page-copy hints and SIZE/Gate/step edit feedback; errors/blocked
  controls use the package-prefixed error status (`F1HidMain: ...` in the
  HID-native package; the legacy `F1Main` package keeps its own prefix).
- **F1Bridge**: small note bridge using a bundled Swift CoreMIDI child helper
  to send audition and recording notes to IAC `from_python` with valid
  timestamps (Live ignores timestamp-0 control-surface output on IAC and its
  embedded Python lacks `ctypes`).
- **TB-303 Acid Rack**: User Library Instrument Rack preset wrapping Drift with
  macros 1-8 mapped to the F1 device controls (Cutoff, Resonance, Env Mod,
  Filter Decay, Accent, Glide, Drive, Volume) and additional hidden macros.

## Documentation

- [F1HidMain setup and installation](docs/f1hidmain-setup.md) — HID helper
  build, installing the new package, F1 native mode, disabling
  NIHardwareAgent, Input Monitoring, IAC `Bus 1`/`from_python` routing,
  Live `F1HidMain` Control Surface row (`IAC Driver (Bus 1)` / Output
  `None`), expected logs, debug modes, 30 Hz fallback, error codes, and
  migration from old `F1Main`.
- [F1HidMain verification checklist](docs/f1hidmain-verification-checklist.md)
  — recorded hardware/helper evidence and the complete manual Live/F1
  checklist for all layers, editing, recording, safeguards, and errors.
- [F1HidMain performance measurements](docs/f1hidmain-performance.md) —
  helper CPU/RSS, 60 Hz/30 Hz frame delivery, coalescing burst, and Python
  controller microbenchmark methodology/results.
- [Current F1 Sequencer Reference](docs/current-features.md) — authoritative
  current control map, Steps/page-copy/gate semantics, Shift page (session
  window, clip grid, track controls, device/mixer layers), status messages,
  and TB-303 rack mapping. Supersedes older baseline statements in the
  documents below. (Describes the legacy `F1Main` package; `F1HidMain`
  layers preserve the same domain behavior with HID-native transport and
  `F1HidMain:` error prefixes. Section 9 documents the F1HidMain Humanization
  and Settings Menu additions.)
- [F1HidMain Humanization and Settings Menu](docs/f1hidmain-humanization.md)
  — Velocity Variation, Chords layer Strum and Voicing Tilt (baked values),
  the hold-BROWSE Settings Menu entries/ranges/off states and display
  conventions, and `settings.json` persistence.
- [Glossary](GLOSSARY.md) — canonical terms for the Basic and Shift pages.
- [Controller Editor template guide](docs/controller-editor-template.md) — how
  to generate/import the `.nckf1` template, avoid the `.ncs`/`.nckf1` traps,
  and keep all pad LEDs Indexed.
- [HID mode setup](docs/hid-mode.md) — native HID helper build, macOS setup,
  IAC input routing, and current HID limits.
- [Setup and user guide](docs/setup.md) — installation, Controller Editor
  template and LED setup, Live preferences/routing, baseline V1/V2 reference.
  See the notice at the top for items superseded by the current reference.
- [Manual verification checklist](docs/manual-verification-checklist.md) —
  baseline V1/V2 checklist plus appended checklist for current post-V2
  features. Hardware execution is pending.
- [Control framework and quick reference](docs/control-framework.md) — baseline
  V2 control ownership, overlay, scale catalog/bank, formula, and palette
  reference. See the notice at the top for current changes.
- [V1 Sequencer page specification](docs/specs/kontrol-f1-sequencer-v1.md)
- [Ableton 12 Lite + F1/X1 feasibility research](docs/research/ableton12-lite-ni-kontrol-feasibility.md)

## Packages and tests

- `F1HidMain/` — HID-native Remote Script package (four SHIFT-menu layers,
  fixed helper input map, exact RGB/display feedback, 60 Hz helper output)
  plus its Rust helper in `F1HidMain/helper`. Build the helper with
  `bash F1HidMain/build_helper.sh`; the binary `F1HidMain/f1-hid-helper` is
  gitignored. Run helper tests with `cd F1HidMain/helper && cargo test`.
- `F1Main/` — legacy main Remote Script (Basic Keys/Steps page and Shift
  page); remains untouched and available as the old MIDI/HID-mode package.
- `F1Bridge/` — note-bridge Remote Script plus bundled macOS Swift CoreMIDI
  helper. Build locally with `bash F1Bridge/build_helper.sh`; the compiled
  binary is gitignored.
- `spikes/` — reference-only verification spikes (do not install them).
- Run the headless unit tests with:
  `PYTHONDONTWRITEBYTECODE=1 python3.11 -m unittest discover -s tests -v`
