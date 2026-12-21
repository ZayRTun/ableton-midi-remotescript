# Current F1 Sequencer Reference

This is the authoritative reference for the behaviour implemented after the
V1/V2 baseline. Where it conflicts with `setup.md`, `control-framework.md`,
`manual-verification-checklist.md`, or the baseline V1/V2 summaries, this
document wins.

## 1. Runtime and routing

- `F1Main` is the control surface attached to the Traktor Kontrol F1 input and
  output ports.
- `F1Bridge` has Input=None and Output=None. It uses the bundled Swift CoreMIDI
  helper to send audition/note output to the IAC bus because Live ignores
  timestamp-0 packets from control-surface outputs and Live's embedded Python
  has no `ctypes`.
- Build the local helper with `bash F1Bridge/build_helper.sh`; the compiled
  binary is gitignored.
- In Live, enable Track input for `IAC Driver (from_python)` and arm/monitor the
  instrument track receiving it.
- Device parameters are filtered to remove utility entries (`Device On`,
  `Device Active`). K1-K4 and F1-F4 control 8 real parameters per bank of the
  selected/context device. Drift has three curated personal banks followed by
  compacted default banks; other devices use default banks. Hold `CAPTURE` +
  turn the encoder to change banks; banks are remembered per track + device.
  Knob/fader takeover uses value scaling; continuous values show 0-127 on the
  display, quantized values show their option number and name.

## 2. Track and clip context

- The selected track normally comes from `Song.view.selected_track`.
- Creating/selecting a clip on another track can leave `selected_track` stale;
  therefore an explicit highlighted-clip-slot event switches F1 context to that
  slot's track. Selecting a track header switches back to the selected track.
- At startup F1 starts from the selected track, not from a stale highlighted
  slot.
- Track modes:
  - **Drum**: MIDI track containing a Drum Rack, including a Drum Rack nested
    inside an Instrument Rack.
  - **Melodic**: MIDI track with any other device.
  - **None**: audio or empty MIDI track.
- Device queries are defensive: Live raises `Only drum racks can have pads!`
  for `has_drum_pads` on non-drum devices; the backend treats that as false.
- Per-clip scale/root is the source of truth. F1 reads and writes
  `Clip.root_note`, `Clip.scale_name`, and clip scale intervals. The F1 never
  writes the global `Song.root_note`/`Song.scale_name`.
- Empty/non-MIDI slots retain an F1 pending working root/scale; new empty MIDI
  clips inherit it before notes are added. Existing MIDI clips are adopted
  without having their scale overwritten.
- Live 12.4 has no settable Chromatic scale. Selecting Chromatic runs an
  F1-local 12-tone mode tied to the selected clip identity; it exits on clip
  change, external clip scale change, or selecting another scale.
- Periodic polling re-reads clip scale, loop length, and playback state.
  Informational feedback uses `F1: ...` in Live's status bar; errors and blocked
  actions use `F1Main: ...`.

## 3. Control map

### Global controls

| Control | Behaviour |
|---|---|
| `BROWSE` | Toggle Select <-> Steps. LED bright in Steps. |
| `TYPE` | Melodic Select only: tap toggles Notes <-> Chords; hold 0.5 s opens Scale/Key overlay. Unavailable otherwise. |
| `SIZE` | Cycles armed held-step parameter and shows parameter code + status message. |
| `CAPTURE` | Tap (on release): Select mode record/overdub into selected slot; Steps mode unavailable status. Hold + encoder turn: change device parameter bank (never toggles record). |
| `QUANT` | Cycles recording quantization. |
| `SYNC` | Play/stop transport; LED follows `Song.is_playing`. |
| `REVERSE` | Live undo. |
| `ENCODER_PUSH` | Select/Steps: audition active selection. Steps with `S1` held: copy extended pages. Blocked in overlay. |
| `K1-K4`, `F1-F4` | Context device real parameters 1-8 of the current bank; values shown on the display. |
| `S1-S4` | Context-sensitive; see Select and Steps sections. |
| Pads | Context-sensitive picker, steps, and overlay roots. |

### Device controls and parameter banks

- Context device: Melodic = selected (blue-hand) device, or when none is
  selected the first track device with real control parameters (including a
  device nested inside a paramless rack); Drum = first device in the active
  drum pad's first chain; no device/parameters = idle. Selecting a track and
  turning K/F therefore controls its instrument/rack macros even without
  clicking the device first.
- `Device On` and `Device Active` are filtered from the parameter list; raw
  LOM parameter indexes are preserved for writes. K1 starts on the first real
  parameter (for example Drift Cutoff or Rack Macro 1).
- Bank size is 8: K1-K4 = positions 1-4, F1-F4 = positions 5-8; banks wrap.
- **Curated Drift personal banks** are matched by normalized parameter name
  (not raw LOM order), then remaining real Drift parameters follow in original
  Live order, compacted 8 per bank as `Default 1`, `Default 2`, ...:
  - `Osc 1 + Amp Env`: K `Osc 1 Wave`, `Osc 1 Oct`, `Osc 1 Shape`,
    `Osc 1 Gain`; F `Env 1 Attack`, `Env 1 Decay`, `Env 1 Sustain`,
    `Env 1 Release`.
  - `Filter + Filter Env`: K `LP Freq`, `LP Res`, `HP Freq`,
    `LP Mod Amt 1`; F `Env 2 Attack`, `Env 2 Decay`, `Env 2 Sustain`,
    `Env 2 Release`.
  - `Osc 2 + Character`: K `Osc 2 Wave`, `Osc 2 Oct`, `Osc 2 Detune`,
    `Osc 2 Gain`; F `Noise Gain`, `LP Type`, `Key > LPF`, `LP Mod Amt 2`.
  - Parameters in personal banks are excluded from all default banks.
    Missing optional Drift parameters leave only that control unassigned.
    Devices without a matching curated layout keep the automatic 8-parameter
    default banks.
- Hold `CAPTURE` + turn encoder clockwise/counterclockwise to change bank.
  The gesture takes precedence over overlay scale cycling, Steps selection,
  held-step editing, and `S1`+encoder loop-length control. Bank changes do not
  write parameters.
- Each track + device remembers its last bank. Switching away and back
  restores that bank; first visit and new devices start at bank 1. Device
  parameter count changes clamp to the last valid bank. Memory is in-session
  only and resets on script/Live reload.
- Knob/fader takeover uses value scaling, not pickup. After a bank, device,
  or track change, movement changes the new parameter immediately, scaled
  toward the nearest rail until physical and parameter positions converge;
  it then follows 1:1. The first CC after startup seeds the physical position
  without a jump. Changing bank/context re-engages value scaling without
  jumping or writing.
- Quantized/selector parameters (`Osc 1 Wave`, `Osc 2 Wave`, `LP Type`,
  switches, etc.) step through their discrete options using the parameter's
  `value_items` (or integer range); repeated CC values for the same option are
  ignored. The display shows the 1-based option number; status shows the
  option name (e.g. `F1: Osc 1 Wave — Saw`).
- Each successful continuous parameter write shows its normalized value
  0-127 on the display while it changes; status shows
  `F1: <parameter name> — <value>` (e.g. `F1: LP Res — 78`). Write failures
  leave display/status unchanged by the write and report
  `F1Main: failed to set device parameter`.
- Bank feedback: display shows the bank number `1`-`N`; status shows
  `F1: Parameter bank N/M — <bank name> — K: <names>; F: <names>`, e.g.
  `F1: Parameter bank 2/5 — Filter + Filter Env — K: ...; F: ...` or
  `Default 1`. Partial last banks list only assigned controls; unused controls
  (including missing personal-bank slots) are inert.
- `CAPTURE` toggles recording on release when tapped without turning the
  encoder; pressing and holding `CAPTURE` does not toggle recording.
- Device controls remain live in Select, Steps, and the Scale/Key overlay.

### Select mode

- Pads pick and audition the active selection: Drum voice, melodic note, or
  diatonic chord.
- Encoder turn scrolls the active selection.
- Melodic Select:
  - `S1`: chord formula cycle (1-8 scale-bound, 1-15 Chromatic), with LED.
  - `S2`: shared chord inversion cycle 0-1-2.
  - `S3`: octave down.
  - `S4`: octave up.
- Drum Select: `S3`/`S4` report `F1Main: octave requires Melodic Select mode`.
- Formula/inversion indices are retained separately per family and reset only
  on script reload.

### Scale/Key overlay

- Opened by holding `TYPE` 0.5 s from Melodic Select.
- Pads 1-12 select root notes C-B; pads 13-16 off/inert.
- Encoder turn cycles scales in the active bank with wrap-around.
- `S3`/`S4` switch scale banks cyclically through Main,
  Pentatonic/Blues/Symmetric, and Other.
- `TYPE` tap exits. `BROWSE`, `SIZE`, `S1`, `S2`, and encoder push are blocked
  with the overlay-active status; transport/record/quantize/undo and device
  controls stay live.
- Root changes write the selected clip root (or pending root for no MIDI clip).
  Scale changes write the selected clip scale (or pending scale). Scale-bank
  numbers are 1-based global indices across the ordered banks.

## 4. Steps mode

### Pages, loop length, and navigation

- 4 pages x 16 steps = 64 steps. Page 1 is steps 1-16, page 2 is 17-32, etc.
- In Steps mode, pad order is top-left -> bottom-right: step 1 is CC 32,
  step 16 is CC 23 (`flip_pad_rows` maps from Select order).
- `S1`-`S4` tap (on release) selects page 1-4.
  - Selected page LED is bright; a different playing page LED is dim.
  - The selected page persists across `BROWSE` and track/clip changes.
  - A manual page tap turns auto-follow OFF.
- Hold `S1` + encoder turn changes loop length in pages: 16/32/48/64 steps.
  It clamps, does not wrap, and keeps the currently selected page.
  - Loop length is the clip loop region (`Clip.loop_end`, `looping`, extended
    `end_marker` as needed).
  - Pending loop length on an empty slot is inherited by newly created
    clips and `CAPTURE` recording.
- All four S buttons together (no step held) toggle auto-follow; default is
  OFF. Auto-follow follows the playing page only on a page transition.
- The playhead is a global step 1-64, wrapping at the current loop length. The
  7-segment display never counts running steps.

### Step cells and editing

- **Melodic Notes/Chords:** a step cell is one event containing all notes
  starting in that step window (single note or chord). All notes at the step
  edit/remove together.
- **Drum:** a step can contain multiple layered hits. The active drum voice is
  the one toggled/edited/cleared; other hits remain.
- **Press an empty step / an absent active drum hit:** adds the current active
  selection at the step start with defaults (velocity 100, gate 1 step, nudge
  0) and captures that new event for editing while held.
- **Press an occupied step:** does not delete or modify the Live clip. It
  captures the event (all event notes for Melodic/Chords; active drum hit for
  Drum) as an in-memory original/draft.
  - While held, encoder changes and S1-S4 presets update only the draft; the
    Live clip remains untouched until release.
  - Releasing without any edit/control interaction clears the event (or just
    the active drum hit), with one undo action and status
    `F1: Step N cleared — REVERSE to restore`.
  - Releasing after edits commits the final draft to the clip in one
    `update_clip_notes` call and one undo group. Intermediate encoder values
    are never written to Live.
  - Any encoder, preset, `SIZE`, or other button interaction while held marks
    the session as interacted; releasing then keeps/commits the event.
  - A failed release-time update, external note change, missing clip identity,
    or context change keeps the original clip notes intact and reports
    `F1Main: failed to edit the selected clip` (context/mode changes simply
    discard the draft). Pitch-follow active selection changes only after a
    successful commit.
  - A second pad press while one step is held is ignored until release.
  - Empty steps and absent active drum hits are also drafted in memory: the
    clip is created (if needed) and final notes are added only on release, so
    the whole press-edit-release gesture is one undo action.
  - Track/clip changes during a hold discard the uncommitted draft; the clip
    is unchanged.
- Pad colours in Steps:
  - Held: bright cyan.
  - Active-loop playhead: yellow bright.
  - Occupied and matching the active selection: bright green.
  - Occupied with other notes: dim green.
  - Empty: off.
  - Occupied but outside current loop: dim blue-grey; editable and stored.
- Step audio is silent for Steps presses (Select pads/encoder push audition).

### Armed parameter (`SIZE`)

Defaults depend on track mode:

- Drum track: **Velocity**; cycle Velocity -> Gate -> Nudge.
- Melodic Notes/Chords track: **Pitch**; cycle Velocity -> Gate -> Pitch ->
  Nudge.
- Defaults reset when track type/mode changes (including startup); moving
  between tracks of the same type preserves the current armed parameter.
- `SIZE` shows parameter code 1-4 and status
  `F1: SIZE parameter — Velocity/Gate/Length/Pitch/Nudge`.

Held-step encoder and presets:

| Parameter | Encoder | S1 | S2 | S3 | S4 |
|---|---|---|---|---|---|
| Velocity | +/-1, clamp 0-127 | 32 | 64 | 96 | 127 |
| Gate | see Gate below | 1 step | 2 steps | 4 steps | Slide (Melodic Notes); 16 steps (Chords/Drum) |
| Pitch (Melodic only) | +/-1 scale degree, clamp MIDI 0-127 | -2 oct | -1 oct | +1 oct | +2 oct |
| Nudge | +/-1%, clamp 0-99% | 0% | 33% | 66% | 99% |

- Pitch transposes the step event diatonically, stays in scale, and updates the
  active selection to the new root pitch/degree (and shifts the melodic window
  so it stays visible in Select). If an event contains notes outside the active
  scale, pitch editing reports
  `F1: Step N pitch unavailable outside scale` and keeps the notes.
- Root resolution for chords uses the active selection root when the event
  matches it, otherwise searches chord formulas/inversions for a matching
  voicing, then falls back to the lowest note.
- `Nudge` offsets all notes in the step event within the step up to 99%.

### Gate length and sub-steps

- Gate encoder order ascending:
  `25% -> 50% -> 75% -> 1 -> 2 ... 16 steps -> Slide` (Slide only in Melodic
  Notes; Chords/Drum clamp at 16 steps).
- Sub-step meanings relative to one 1/16 step:
  - `75` = 3/4 step = 75% of 1/16 (0.1875 beat)
  - `50` = half step = 1/32 note (0.125 beat)
  - `25` = quarter step = 1/64 note (0.0625 beat)
- Display shows whole-step counts `1`-`16`, or percent codes `25`, `50`, `75`
  for sub-steps. Status shows `Gate 1/64`, `Gate 1/32`, `Gate 3/4 step`, or
  `Gate Slide`.
- Slide is `127`, duration 1.5 steps (0.375 beat), overlapping the next step
  start by half a step for legato/glide patches; it displays as `27` + dot and
  status `Gate Slide`.
- S1-S4 Gate presets remain 1 step, 2 steps, 4 steps, Slide/16 steps.
- Existing notes are read back to the nearest gate code: below 0.375 step ->
  25%; below 0.625 -> 50%; below 0.875 -> 75%; otherwise rounded whole steps.
- **Same-pitch overlap behaviour:** Live removes/trims a later note with the
  same pitch when a committed note extends into that later note's start. F1
  does not cap Gate values to prevent this.
  - While the pad is held, Gate sweeps are drafts; no Live write occurs, so
    later steps are never deleted progressively while turning toward Slide.
  - On release, the final draft is committed once. If the final Gate/Slide
    duration overlaps a later same-pitch note, Live removes the conflicting
    note as part of the commit (user-selected policy). The undo action for
    that held gesture restores the clip.
  - Step 1 before the held note remains; repeated identical notes after a
    long/slide gate can be removed by Live only at final commit. For an
    audible Slide, use a different pitch in the next step.

### Page copy

- Explicit action only: extending loop length leaves new pages empty.
- Prepare: hold `S1` and turn the encoder to extend (e.g. 16 -> 48). While S1
  is still held, press the encoder push (or later hold S1 + encoder push).
  This works only in Steps mode with no held step pad, S1 only (no other S
  buttons), and not chord-consumed.
- Source pages are the loop pages from before the first extension since the
  last copy. Target pages are all pages added since that baseline, up to the
  current loop length.
- Tiling map:
  - `16->32`: `P1 -> P2`
  - `16->48`: `P1 -> P2, P3`
  - `32->64`: `P1 -> P3`, `P2 -> P4`
  - `48->64`: `P1 -> P4`
- Multiple extensions before copy accumulate from the original baseline
  (`16->32->48` before copy fills P2 and P3 from P1). Pending state is stored
  per clip identity and retained while switching clips/tracks.
- Copy preserves every note's pitch/chords, drum layers, velocity, gate/slide,
  nudge/start offset, and duration; page-relative times are offset by whole
  pages.
- Target pages are replaced atomically: all notes starting in each target page
  are removed (by batch note IDs), then all copied notes are added in one undo
  group. Notes from an earlier page that merely overlap into the target page
  are untouched.
- Empty overall source pages: no-op with `F1: Nothing to copy — source pages are
  empty`; target notes are not erased. If only some source pages are empty,
  their mapped target pages are cleared to preserve the pattern shape.
- No pending extension: `F1: Nothing to copy — no extended pages`.
- Shrinking before copy: if length is still above the baseline, pending remains
  for the active target pages; shrinking to/below the baseline clears pending.
- External clip loop-length changes are tracked the same way as F1 length
  changes.
- After a successful copy, the current loop length becomes the baseline for the
  next extension. Immediate `REVERSE` restores the old target notes and the
  pending-copy state, validated by the copy's note signature.
- Failure: reports `F1Main: failed to copy step pages`, attempts to restore
  original target notes, and keeps pending for retry. Rollback occurs inside
  the same undo group.
- Recording guard: refuses while the selected clip slot is recording with
  `F1Main: cannot copy pages while the selected clip slot is recording`.
- Success status: `F1: Copied P1 into P2` / `F1: Copied P1 into P2, P3` /
  `F1: Copied P1-P2 into P3, P4`.
- Status reminders:
  - Extending shows the copy hint, e.g.
    `F1: Loop length 32 steps (2 bars) — clip — S1 + Encoder Push copies P1 into P2`.
  - Returning to a clip with pending copy while in Steps mode shows
    `F1: Pending page copy — S1 + Encoder Push copies P1 into P2`.
- Limitations: pending copy memory is controller state and is not persisted
  across a Live/script restart; extending an empty clip slot's pending loop
  length does not arm page copy until a MIDI clip exists.

## 5. Display and status summary

- Two-digit numeric display; values 0-99 literal; values 100-127 shown as
  00-27 with the dot.
- Transient display ~0.8 s; latest value wins and persists.
- Codes: root 1-12; global scale index 1-N; chord formula 1-8 or 1-15;
  inversion 0-2; SIZE parameter 1-4; loop length 16/32/48/64; record
  quantization codes; Velocity 0-127; Gate 25/50/75 or 1-16 or Slide 127;
  Pitch degree 1-N; Nudge 0-99; page 1-4; device parameter bank 1-N;
  continuous device parameter value 0-127; quantized device parameter option
  number 1-N.
- Informational status uses `F1: ...`; errors use `F1Main: ...`.
- `SIZE` status: `F1: SIZE parameter — Velocity/Gate/Length/Pitch/Nudge`.
- Scale/selection status: `F1: Clip/Pending scale — ...` and
  `F1: <selection> — ...`.
- Page status: `F1: Page N/4 — steps X-Y` with inactive/auto-follow suffixes.

## 6. TB-303 Drift rack preset

- Preset: `~/Music/Ableton/User Library/Presets/Instruments/Instrument Rack/TB-303 Acid Rack.adg`
  (the old direct Drift `.adv` was removed).
- It is an Instrument Rack containing Drift with macro mappings for the F1
  context controls:
  - Macro 1 Cutoff -> Filter_Frequency (80-8000 Hz)
  - Macro 2 Resonance -> Filter_Resonance
  - Macro 3 Env Mod -> Filter_ModAmount1
  - Macro 4 Filter Decay -> Envelope2_Decay
  - Macro 5 Accent -> Filter_ModAmount2
  - Macro 6 Glide -> Global_Glide
  - Macro 7 Drive -> Mixer_OscillatorGain1
  - Macro 8 Volume -> rack chain mixer Volume
- Hidden macros 9-16: Shape, Noise, Drift, HP, Release, Res Mod, Tracking,
  Attack.
- Drift sound: Shark Tooth oscillator, slight noise, Type II low-pass at
  250 Hz/60% resonance, filter envelope + velocity accent, mono/legato, 50 ms
  glide. Use Slide Gate in Melodic Notes for TB-303 legato slides.

## 7. Testing

- Headless unit tests: `PYTHONDONTWRITEBYTECODE=1 python3.11 -m unittest discover -s tests`
  (485 tests).
- Tests cover controller logic against fake Live objects, backend mapping,
  display/MIDI translation, recording/transport, frame shells, page copy,
  gate sub-steps, and step editing robustness.
- Hardware verification is still required for the current features; see the
  appended checklist section in `docs/manual-verification-checklist.md`.
