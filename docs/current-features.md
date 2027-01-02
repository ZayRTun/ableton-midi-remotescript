# Current F1 Sequencer Reference

This is the authoritative reference for the behaviour implemented after the
V1/V2 baseline. Where it conflicts with `control-framework.md`
or the baseline V1/V2 summaries, this document wins. (The legacy `F1Main`
package this document originally described, and its Controller Editor
template, were removed in the 2026-12-27 cleanup; passages that mention them
describe the historical V2 implementation and are kept as design reference.)

## 1. Runtime and routing

- `F1HidMain` is the control surface attached to the Traktor Kontrol F1
  (native HID transport; no Controller Editor template is used).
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
  slot's track. Selecting a track header switches back to the selected track,
  and the clip target resolves to the same scene slot on that track (Live's
  highlighted clip slot is synchronized for F1 track selections).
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
  without having their scale overwritten. An explicit 1-bar clip created by
  pressing an empty session Clip Grid pad never inherits a longer pending loop
  length; it stays exactly 1 bar (4 beats, 16 steps).
- Live 12.4 has no settable Chromatic scale. Selecting Chromatic runs an
  F1-local 12-tone mode tied to the selected clip identity; it exits on clip
  change, external clip scale change, or selecting another scale.
- Periodic polling re-reads clip scale, loop length, and playback state.
  Informational feedback uses `F1: ...` in Live's status bar; errors and blocked
  actions use `F1HidMain: ...` in the legacy `F1Main` script and `F1HidMain: ...`
  in `F1HidMain` (see section 9).

## 3. Control map

### Global controls

The Basic page uses Controller Editor page 1. The Shift page (Controller Editor
SHIFT page) has an isolated CC map on the same MIDI channel 13 (zero-based 12)
and switches Live between Basic and Shift context as soon as a Shift/Basic CC
arrives; Basic mode state is preserved while Shift is active. See section 8.

| Control | Behaviour |
|---|---|
| `BROWSE` | Tap: toggle Keys <-> Steps. LED bright in Steps. Hold 0.5 s from Keys or Steps: open the Settings Menu (tap exits the menu). |
| `TYPE` | Melodic Keys mode only: tap toggles Notes <-> Chords; hold 0.5 s opens Scale/Key overlay (TYPE LED stays bright while open). Unavailable otherwise. |
| `SIZE` | Cycles armed held-step parameter and shows parameter code + status message. |
| `CAPTURE` | Tap (on release): Keys mode record/overdub into selected slot; Steps mode unavailable status. Hold + encoder turn: change device parameter bank (never toggles record). |
| `QUANT` | Cycles recording quantization. |
| `SYNC` | Play/stop transport; LED follows `Song.is_playing`. |
| `REVERSE` | Live undo. |
| `ENCODER_PUSH` | Keys/Steps: audition active selection. Steps with `S1` held: copy extended pages. Blocked in overlay. |
| `K1-K4`, `F1-F4` | Context device real parameters 1-8 of the current bank; values shown on the display. |
| `S1-S4` | Context-sensitive; see Keys and Steps sections. |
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
  parameter count changes clamp to the last valid bank. Bank memory is
  in-session only, except for locked Device Targets: a target slot
  persists its bank with the lock and restores it across Live restarts
  (ADR 0005).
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
  `F1HidMain: failed to set device parameter`.
- Bank feedback: display shows the bank number `1`-`N`; status shows
  `F1: Parameter bank N/M — <bank name> — K: <names>; F: <names>`, e.g.
  `F1: Parameter bank 2/5 — Filter + Filter Env — K: ...; F: ...` or
  `Default 1`. Partial last banks list only assigned controls; unused controls
  (including missing personal-bank slots) are inert.
- `CAPTURE` toggles recording on release when tapped without turning the
  encoder; pressing and holding `CAPTURE` does not toggle recording.
- Device controls remain live in Keys mode, Steps mode, and the Scale/Key overlay.

### Keys mode

- Pads pick and audition the active selection: Drum voice, melodic note, or
  diatonic chord. In `F1HidMain`, played pad notes and encoder-push auditions
  carry Velocity Variation; the **Chords layer** also applies Voicing Tilt and
  low-to-high Strum (see section 9 and
  [f1hidmain-humanization.md](f1hidmain-humanization.md)).
- Melodic Notes/Chords 16-pad window: pad 1 defaults to the octave-3 scale
  root (**C3 / MIDI 60** for root C), ascending consecutive scale degrees
  left-to-right, bottom-to-top. The window scrolls across the full MIDI
  0–127 range as the encoder moves beyond pad 1 or pad 16 (no page limit).
- Melodic scale-role colours (Notes, and Chords outside Chromatic): tonic
  chord tones are highlighted by role (root warm yellow, third red, fifth
  fuchsia, seventh violet); brightness shows presence in the selected clip
  (bright = present, dim = absent). Active selection remains bright white.
  Non-role pads are dim blue. The role rule is hybrid: 7+ note scales use
  tertian degrees 1/3/5/7; 5-6 note/pentatonic/blues scales use chord-tone
  intervals; Chromatic Notes uses root, major/minor third, perfect fifth,
  minor/major seventh. See [scale-role-highlighting.md](scale-role-highlighting.md).
- Chromatic Chords interval guidance (ADR 0009): with the Chords layer and an
  active Chromatic scale, chord root pads are coloured by semitone interval
  family relative to the key root: root (0, warm yellow), third (3/4, red),
  fourth (5, azure blue), fifth (7, fuchsia), sixth (8/9, orange), seventh
  (10/11, violet); offsets 1, 2, and 6 stay dim blue. Brightness still shows
  clip presence and the active selection stays white. The Notes layer keeps
  its existing role colours and non-Chromatic Chord scales keep their
  existing role colour behaviour.
- Encoder turn scrolls the active selection.
- Drum Keys:
  - 16 pads show a 16-note Drum Rack page (pad 1 bottom-left = page start
    note, ascending). Pages are anchored at C1=36 in cyclic 16-note groups:
    `36-51, 52-67, 68-83, 84-99, 100-115, 116-127 + 0-3, 4-19, 20-35`.
    Default page starts at 36 (C1-D#2) with pad 1 = C1/note 36.
  - Default selection is C1 / MIDI note 36, even when empty.
  - Plain encoder moves one MIDI note at a time **within the current 16-note
    page**, including empty pads; it wraps inside that page (pad 16 -> pad 1
    and pad 1 -> pad 16) rather than leaving the page. During normal pad
    navigation/presses the display shows the **local pad number `1-16`**
    (bottom-left = 1, top-right = 16).
  - Empty pads are selectable by the encoder: selection has no notes, pad
    color stays off, pressing/auditioning reports
    `F1HidMain: drum pad is empty`. Existing populated pad presses select and
    audition; active populated pad bright green, other populated pads dim blue
    / dim green presence hint.
  - **Page jump**: hold `S3` or `S4` and turn the encoder to jump 16 notes
    (one page) per encoder step; clockwise advances the page, counter-clockwise
    goes back. The same local pad position is kept (C1 pad 1 -> note 52 pad 1;
    pad 3 note 38 -> note 54 pad 3). During a page jump the display shows the
    **new page start note** (`36, 52, 68, 84, 100, 116, 4, 20`; 100-116 use the
    standard >99 dot display) and keeps it until the next action; the next
    within-page encoder turn or pad press returns to local pad numbers `1-16`.
    Page jumps wrap through all 8 cyclic pages. After an octave jump, page
    jumps remain 16 notes relative to the shifted window start.
  - **Octave jump**: tap `S3` or `S4` alone in Drum Keys to shift the whole
    16-note drum window down/up one octave (12 MIDI notes), preserving the
    local pad position. Windows wrap modulo MIDI 0–127 (for example 36 →
    24 on S3, 36 → 48 on S4, 0 → 116 on S3). Display shows the new window
    start note until the next action; status reports `F1: Octave down/up —
    Drum <note>`.
  - Steps mode no-step Drum encoder behaves the same: single-note cycling and
    wrap **within the current 16-note page** (display local pad number `1-16`),
    and `S3`/`S4` + encoder jumps drum pages (display new page start note until
    next action; suppress that press's step-page select on release).
- Melodic Keys:
  - **Chord Set**: Scale (the active scale's derived formulas: 1-8
    scale-bound, 1-15 in Chromatic) or Dub (the TS Dub Techno workbook's
    eleven fixed-semitone shapes: 1 Minor Triad (Safe), 2 Power Chord
    (Open), 3 Sus2 (Floating), 4 Sus4 (Restless), 5 Minor 7th (Soulful),
    6 Add9 (Friction), 7 Minor 9th (Cinematic), 8 Major 7th (Bittersweet),
    9 Quartal (Cold), 10 Cluster (Sculptural), 11 Diminished (Tension)).
    The Dub Chord Set requires Chromatic: enabling Dub from a non-Chromatic
    scale remembers that scale, switches the active scale to Chromatic at
    the same root (clip write or pending state, with local-Chromatic
    fallback when the clip rejects the write), and then enables Dub. Root
    selection on overlay pads 1-12 stays free while Dub is on and keeps
    Chromatic, Dub, and the remembered scale. Disabling Dub on Chromatic
    restores the remembered scale at the current root and clears the
    memory; with no remembered scale (including after a restart) Chromatic
    stays active. Shapes with 4+ notes light the extended bottom LED.
  - `S1`: chord formula cycle for the active Chord Set, with LED and display
    1-8/1-15/1-11; status includes the formula's vibe when it has one, for
    example `F1: Chord formula 3 Sus2 (Floating) — E Minor`.
  - While Dub is on the active scale is Chromatic, so the Notes layer pads
    are chromatic semitones and Steps pitch editing moves chromatically.
    Disabling Dub restores the previous scale and the Notes pad grid and
    scale-bound chord family return.
  - Dub Chords pad-press status names the interval and formula:
    `F1: Chord <note> — <interval label> — <formula name> (<vibe>) —
    <scale summary>`, for example
    `F1: Chord F3 — 4th (iv/IV) — Sus2 (Floating) — C Chromatic (scale 5, root 1)`.
    The display still shows the Chromatic degree code (offset+1). Non-Dub
    Chords and Notes pad-press status keep the existing
    `F1: <selection> — <scale summary>` format.
  - `S2`: shared chord inversion cycle 0-1-2.
  - **Rootless**: removes the chord root from the played voicing.
  - **Octave Spread**: raises the chord's third (offset 3 or 4) by one
    octave, or the first note above the root when the chord has no third;
    collisions retry a further octave and a target near MIDI 127 stays
    unchanged. Voicing order is root position, Rootless, Octave Spread,
    then Inversion, so inversion positions stay distinct with Rootless on.
    Both toggles apply to every Chord Set.
  - `S3`: jump the whole 16-pad window down one octave; keep the same local
    pad position (C3-D5 -> C2-D4, active pad 1 C3 -> C2).
  - `S4`: jump the whole 16-pad window up one octave; keep the same local pad
    position (C3-D5 -> C4-D6, active pad 1 C3 -> C4). Same window jump in the
    Chords layer, moving the chord root by an octave while retaining formula,
    inversion and voicing toggles. Clamps at MIDI limits; no wrap.
  - S button LEDs (`S1`-`S4`) are the bottom LED halves owned by the Keys
    view. Holding any S button lights its bottom LED bright immediately;
    releasing returns `S1` to the extended-chord-formula indicator and
    `S2`-`S4` off. S modifiers never send a top-button `btn sN` command, so
    release, consumed-modifier, and Keys/Steps or layer switches cannot leave
    a stale lit LED.
- Formula indices are retained separately per family (scale-bound, Chromatic,
  Dub); with inversion, voicing toggles, Chord Set, picker layer, working
  root/scale and melodic window position they persist per Live Set across
  restarts (see section 10).

### Scale/Key overlay

- Opened by holding `TYPE` 0.5 s from Melodic Keys.
- Pads 1-12 select root notes C-B. Pad 13 toggles the Dub Chord Set
  (`F1: Dub chord set on/off — <scale summary>`), pad 14 toggles Rootless
  (`F1: Rootless on/off — <scale summary>`), and pad 15 toggles Octave
  Spread (`F1: Octave Spread on/off — <scale summary>`); an active toggle
  lights its pad root-yellow and an inactive toggle is dim blue. Pad 16 is
  off and inert. The three toggles work regardless of the Notes/Chords
  picker layer, report their on/off status and leave the overlay open.
  Toggling Dub re-syncs the overlay scale bank to the active scale, so the
  next encoder turn acts on the current bank (Chromatic sits in the
  Pentatonic bank). If the active scale changes away from Chromatic while
  Dub is on (overlay encoder, `S3`/`S4` bank switch, clip/track change,
  external Live scale change, or a refresh), Dub auto-disables once, the
  remembered scale clears, the new scale stays, and status reports
  `F1: Dub chord set off — <scale summary>`. When no melodic scale is
  resolved (Drum or None track mode), Dub is left alone.
- Encoder turn cycles scales in the active bank with wrap-around.
- `S3`/`S4` switch scale banks cyclically through Main,
  Pentatonic/Blues/Symmetric, and Other.
- `TYPE` tap exits; the `TYPE` LED stays bright for the whole open overlay,
  including after the opening hold releases and across ticks. `BROWSE`,
  `SIZE`, `S1`, `S2`, and encoder push are blocked with the overlay-active
  status; transport/record/quantize/undo and device controls stay live.
- Root changes write the selected clip root (or pending root for no MIDI clip).
  Scale changes write the selected clip scale (or pending scale). Scale-bank
  numbers are 1-based global indices across the ordered banks.

## 4. Steps mode

### Pages, loop length, and navigation

- 4 pages x 16 steps = 64 steps. Page 1 is steps 1-16, page 2 is 17-32, etc.
- In Steps mode, pad order is top-left -> bottom-right: step 1 is CC 32,
  step 16 is CC 23 (`flip_pad_rows` maps from Keys order).
- `S1`-`S4` tap (on release) selects page 1-4 and shows the selected page
  number `1`-`4` on the display.
  - S1-S4 LEDs are the bottom LED halves owned by the Steps view. They show
    the page the playhead is running on (bright), plus temporary bright
    feedback while an S button is held (page selection or S+encoder
    loop-length gesture). Released buttons return to the running-page state
    or off; with no playhead running, all S LEDs are off after release. The
    selected page is conveyed by the display and pad grid, not by a
    permanently lit selected-page LED, and held/released S buttons never send
    a top-button `btn sN` command.
  - The selected page persists across `BROWSE` and track/clip changes.
  - A manual page tap turns auto-follow OFF.
- Hold `S1` + encoder turn changes loop length in pages: 16/32/48/64 steps.
  It clamps, does not wrap, and keeps the currently selected page.
  - Loop length is the clip loop region (`Clip.loop_end`, `looping`, extended
    `end_marker` as needed).
  - Pending loop length on an empty slot is inherited by newly created
    clips and `CAPTURE` recording.
- All four S buttons together (no step held) toggle auto-follow; default is
  OFF. Auto-follow follows the playing page only on a page transition and is
  locked while a step pad is held, so the draft step and visible pad remain
  stable until release.
- The playhead is a global step 1-64, wrapping at the current loop length. In
  `F1HidMain` the running yellow playhead is scheduled as helper pulses (one
  per step boundary, lit for one full 16th step, ~0.75 s lookahead, tempo
  drift rebase above 15 ms) so it moves at the helper's 60 Hz clock instead
  of Live's ~10 Hz Python tick; recording red stays underneath it and a held
  white step stays white. The
  7-segment display never counts running steps.
- **Clip Grid launch sets the Step/Keys target**: Keys/Steps normally
  target Live's highlighted clip slot. Successfully launching (or relaunching)
  a clip from the session Clip Grid immediately highlights that launched slot
  in Live and refreshes the Basic Keys/Steps context, so the launched clip is
  already the target when you later switch to Steps mode or Keys mode. Manual
  clip selection in Live always wins; empty/failed launches never change the
  highlighted slot. While the session page remains active in Steps mode, each
  playhead step change continues pre-rendering the hidden Basic step pads and
  run-page LEDs on disjoint Basic CCs, so the playhead is already moving on the
  physical step page without needing a step-page event first.

### Step cells and editing

- **Melodic Notes/Chords:** a step cell is one event containing all notes
  starting in that step window (single note or chord). All notes at the step
  edit/remove together.
- **Drum:** a step can contain multiple layered hits. The active drum voice is
  the one toggled/edited/cleared; other hits remain.
- **Press an empty step / an absent active drum hit:** adds the current active
  selection at the step start with defaults (velocity 100, gate 1 step, nudge
  0) and captures that new event for editing while held. In `F1HidMain`, new
  placements use Velocity Variation around base 100 (baked into the note);
  manual velocity edits stay exact.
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
    `F1HidMain: failed to edit the selected clip` (context/mode changes simply
    discard the draft). Pitch-follow active selection changes only after a
    successful commit.
  - **Multi-step toggle**: pressing additional step pads before any encoder,
    SIZE, or S-preset interaction enters batch toggle mode. All held pads are
    cyan; encoder/SIZE/S1-S4 are ignored with status
    `F1: Multi-step toggle — release step pads before editing`. Releasing pads
    leaves the batch pending until all held pads release, then toggles each
    affected step for the active voice/selection in one undo group: empty
    steps add the active event, occupied steps clear it, mixed add/clear is
    supported. Empty clip creation happens once inside the same undo group;
    add failure restores cleared notes. Batch status is
    `F1: Steps 1, 3 added/cleared/toggled — REVERSE to restore`.
  - Once a single held step has been edited (encoder/preset/SIZE), a second
    pad press is ignored until release, preserving single-step edit safety.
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
- Step audio is silent for Steps presses (Keys pads/encoder push audition).

### Armed parameter (`SIZE`)

Defaults depend on track mode:

- Drum track: **Velocity**; cycle Velocity -> Gate -> Ratchet -> Nudge.
- Melodic Notes/Chords track: **Pitch**; cycle Velocity -> Gate -> Pitch ->
  Ratchet -> Nudge.
- Defaults reset when track type/mode changes (including startup); moving
  between tracks of the same type preserves the current armed parameter.
- `SIZE` shows parameter code 1-5 (stable identities: 1 Velocity, 2 Gate,
  3 Pitch, 4 Nudge, 5 Ratchet) and status
  `F1: SIZE parameter — Velocity/Gate/Length/Pitch/Ratchet/Nudge`.

Held-step encoder and presets:

| Parameter | Encoder | S1 | S2 | S3 | S4 |
|---|---|---|---|---|---|
| Velocity | +/-1, clamp 0-127 | 32 | 64 | 96 | 127 |
| Gate | see Gate below | 1 step | 2 steps | 4 steps | Slide (Melodic Notes); 16 steps (Chords/Drum) |
| Pitch (Melodic only) | +/-1 scale degree, clamp MIDI 0-127 | -2 oct | -1 oct | +1 oct | +2 oct |
| Ratchet | +/-1, clamp 1-4 | 1x | 2x | 3x | 4x |
| Nudge | +/-1%, clamp 0-99% | 0% | 33% | 66% | 99% |

- In `F1HidMain`, Velocity S1-S4 presets humanize each note relative to the
  preset level (32/64/96/127) and re-applying a preset draws fresh values;
  ratcheted steps humanize each ramp hit around its ramp base. Manual `K1`
  Velocity edits are written exactly as dialed. All values are baked into the
  clip notes (ADR 0001).
- Held-step knobs `K1-K4` are absolute by knob position: moving a knob
  while a step is held sets that step's value from the knob's physical
  position, so the same position gives the same value for any held step.
  Holding a step without moving a knob leaves it unchanged. `K1` maps
  0-127 to Velocity 0-127, `K3` spreads Nudge 0-99 across the full turn,
  `K4` spreads Ratchet 1-4 evenly across the full turn, and `K2` uses the
  center detent for 1 step: the left 45% holds 25/50/75 evenly, the band
  around the detent holds 1 step, and the right side holds whole steps 2-16
  with Slide at the right end (Melodic Notes) or 16 (Chords/Drum). The
  display shows the selected value on every knob move (ADR 0006).

- Pitch transposes the step event diatonically, stays in scale, and updates the
  active selection to the new root pitch/degree (and shifts the melodic window
  so it stays visible in Keys). While Dub is on the active scale is
  Chromatic, so pitch edits move chromatically. If an event contains notes
  outside the active scale, pitch editing reports
  `F1: Step N pitch unavailable outside scale` and keeps the notes.
- Root resolution for chords uses the active selection root when the event
  matches it, otherwise searches the active Chord Set's formulas across
  inversions 0-2 and Rootless/Octave Spread variants, then falls back to the
  lowest note. A recognized match syncs the formula index, inversion and
  the matched Rootless/Octave Spread flags. Scale-bound/Chromatic
  untransformed matches keep their existing priority. Dub on always means
  Chromatic, so the exact workbook shapes are in scale and recognition works
  with the active DUB family; existing clips or steps holding Dub shapes
  while Dub is off and the scale is non-Chromatic fall back to the active
  Scale set recognition as before.
- `Nudge` offsets all notes in the step event within the step up to 99%.

### Ratchet

- **Ratchet**: repeat count `1-4`; default 1 (normal), encoder `±1`, presets
  1/2/3/4. Display shows count; status `F1: Ratchet off` for 1 or
  `F1: Ratchet Nx`.
  - Repeats every pitch in the held event N times at evenly spaced starts
    inside the 1/16 step:
    `start = step_start + nudge_fraction * (STEP_BEATS / N) + i * (STEP_BEATS / N)`,
    so all hits remain inside the current step. Nudge 0-99% shifts the whole
    ratchet pattern within the first ratchet slot.
  - Each hit duration is `gate_duration / N`, capped at one ratchet interval
    (`STEP_BEATS / N`), so hits never overlap. Reading Gate back multiplies
    the first hit duration by N; ratchet therefore caps effective Gate at
    1 step (Slide/2-step gates read back as 1 step while ratcheted).
  - N=1 keeps ordinary Gate/Nudge behaviour unchanged.
  - Scope: Melodic Notes repeats all notes; Chords repeats all chord voices
    together per hit; Drum repeats only the active drum hit. Velocity, Pitch
    and Nudge edits apply to all copies.
  - Readback infers ratchet only when every pitch in the step has the same
    repeat count (2-4) at matching evenly spaced starts inside the step;
    otherwise existing/manual notes read as Ratchet 1.
  - Changing ratchet count replaces the held event notes in one undo group on
    release; failure rolls back and keeps original notes. Page copy, signature
    checks, note updates, and undo validation preserve all ratchet copies and
    other Live note fields.
- **Velocity on ratcheted steps**: `Velocity` sets the first-hit base and
  automatically applies a fixed linear ramp to 50% of base at the last hit:
  hit `i` of N = `round(base × (1 - 0.5 × i/(N-1)))` with floor 1 (except
  base 0). Examples: 2 hits base 100 -> `100, 50`; 3 hits -> `100, 75, 50`;
  4 hits -> `100, 83, 67, 50`; 4 hits base 64 -> `64, 53, 43, 32`. Creating
  or changing Ratchet count applies the same ramp automatically; collapsing to
  1 hit keeps the base velocity. Reading Velocity on a ratcheted step shows
  the first hit's base. Other edits (Gate/Pitch/Nudge/Ratchet count) preserve
  the existing per-hit velocities. Held-step draft/undo/page-copy rules match
  other parameters.
- Note: Live 12 Lite does not expose or honour note Probability/Chance, so the
  F1 exposes Ratchet instead; backend note edits still preserve any existing
  Live note probability field on untouched notes.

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
- Failure: reports `F1HidMain: failed to copy step pages`, attempts to restore
  original target notes, and keeps pending for retry. Rollback occurs inside
  the same undo group.
- Recording guard: refuses while the selected clip slot is recording with
  `F1HidMain: cannot copy pages while the selected clip slot is recording`.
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
  00-27 with the dot. Two-character status/entry codes and negative values
  (minus on the left digit, right dot for two-digit magnitudes) are covered in
  section 9.
- Transient display ~2.0 s (`DISPLAY_TRANSIENT_SECONDS`); latest value wins.
  While a button or pad is held, transient feedback does not expire; releasing
  the held control settles promptly to the active context. This applies to all
  hold gestures (S+encoder pan/loop length, BROWSE/SCALE/CAPTURE/SIZE+encoder,
  held step/pad editing, etc.). After expiry the display settles to the active
  context instead of keeping stale values forever.
- Startup display: when `F1HidMain` loads, `HidController` shows the active
  startup layer number (Session = `01`, layers `1`-`4`) as the initial 2.0 s
  transient, so the display is never blank until playback or the first input.
  After the transient expires normal layer idle behavior applies (Session send
  slot when sends exist, or the last-transient fallback when Session has no
  idle value).
- Contextual idle display after a transient has appeared: Basic Keys shows
  the active selection code; Steps shows the current step page 1-4; overlay
  shows the active root code 1-12; Shift Mixer shows the selected send slot
  1-N; Shift Device Controls shows the current bank number 1-N. When no
  context value exists the last transient remains. While the global Idle
  Beat Readout below applies it replaces these contextual idle values; once
  the cold-start beat appears, these contextual idle values become eligible
  again.
- Global Idle Beat Readout (ADR 0010): after 5.0 s
  (`IDLE_BEAT_TIMEOUT_SECONDS`) with no controller input while
  `Song.is_playing` is true, the display idle value becomes the global song
  beat as a single right digit 1-4 with the left digit blank (`" 1"` to
  `" 4"`), computed as
  `beat = floor(max(0.0, Song.current_song_time)) % 4 + 1`. It is global
  across every layer and mode, including Session, Mixer/Track, Device,
  Sequencer Keys/Steps and the idle Settings Menu, and follows the song
  transport rather than the selected clip or layer page. It takes over once
  any active 2.0 s transient has expired and the 5 s quiet period is met;
  latched error codes and display holds keep precedence and never get hidden.
  The beat also follows a cold start: the startup layer transient shows
  first, then normal layer idle after 2.0 s, then the beat once the 5 s quiet
  period is met (including when transport is already playing at launch). It is
  also allowed before any transient or button press has been shown; once it
  appears, normal contextual idle values become eligible, so transport stop or
  an input restores the layer idle display (for example Session send slot
  `01`). Any
  controller input (pad/button press/release, encoder turn, knob/fader) or
  layer switch returns the normal or interaction display and restarts the
  5 s timer; while any control is held the timer keeps resetting so the quiet
  period starts after release. Transport start resets the timer, transport
  stop removes the beat immediately and restores normal idle, and a seek
  (large `Song.current_song_time` jump relative to expected advance) resets
  it while normal song-time jitter/advance does not. Updates use the existing
  Python controller display refresh tick (no helper protocol change), so
  the digit changes on the next refresh after the beat boundary.
- Error codes latch on the active display after the transient (or immediately
  when no transient is active) and clear on the next display action:
  `90` bridge unavailable; `91` parameter/root/scale/loop write failure;
  `93` clip create/edit/copy failure; `94` recording failure; `95`
  transport/undo failure; `96` panic/stale-input release; `99` other failed
  status.
- Codes: root 1-12; global scale index 1-N; chord formula 1-8 scale-bound,
  1-15 Chromatic, or 1-11 Dub; Dub pad selection shows the Chromatic degree
  code (offset+1); inversion 0-2; SIZE parameter code 1-5; loop
  length 16/32/48/64; record
  quantization codes; Velocity 0-127; Gate 25/50/75 or 1-16 or Slide 127;
  Pitch degree 1-N; Ratchet 1-4; Nudge 0-99; page 1-4; device parameter bank
  1-N; continuous device parameter value 0-127; quantized device parameter
  option number 1-N; Settings Menu codes `VE`/`Sr`/`tL` with values
  `VEL 0-15`, `STRM 0-25`, `TILT -12…+12`.
- Informational status uses `F1: ...`; errors use `F1HidMain: ...` in `F1HidMain` (for example
  `F1HidMain: failed to save settings`, section 9).
- `SIZE` status:
  `F1: SIZE parameter — Velocity/Gate/Length/Pitch/Ratchet/Nudge`.
- Scale/selection status: `F1: Clip/Pending scale — ...`;
  `F1: <selection> — <scale summary>` for Notes and non-Dub Chords; and
  `F1: Chord <note> — <interval label> — <formula name> (<vibe>) —
  <scale summary>` for Dub Chords.
- Page status: `F1: Page N/4 — steps X-Y` with inactive/auto-follow suffixes.
- Chord voicing toggle status: `F1: Dub chord set on/off — <scale summary>`
  (also used for the one-time Dub auto-disable when the active scale leaves
  Chromatic), `F1: Rootless on/off — <scale summary>`, and
  `F1: Octave Spread on/off — <scale summary>`.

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

## 7. Shift page (Session, Track Controls, Device Controls, Mixer)

The session controls use a fully isolated Shift CC map on MIDI channel 13
(zero-based 12). In the current `F1Main_Sequencer` Controller Editor template
the pages are **swapped physically** so F1 starts on session controls:

- Controller Editor **Basic page** (default at startup) = session map (CC 44–81)
- Controller Editor **Shift page** (physical SHIFT) = Keys/Steps/scale map
  (CC 2–43)

The script identifies the active context by incoming CC map, not by page name.
On project/script load it proactively activates the session view so the native
4x4 session highlight and clip pad colors render before any hardware control
is touched. The first step-page event stops the session preview feedback and
switches to Basic step feedback, but keeps Live's native 4x4 session highlight
visible so it does not disappear between physical page switches. Feedback is
routed to the active page's CCs; page switches force a full refresh of the
newly active page.

When this document says "Shift page" below it refers to the session-control
context/layers (now on the Controller Editor Basic page after the template
swap); "Basic page" refers to Keys/Steps/step device controls (now on the
Controller Editor Shift page).

### 7.1 Shift page CC map

| Control | Shift CC | Basic CC |
|---|---:|---:|
| K1-K4 | 44-47 | 2-5 |
| F1-F4 | 48-51 | 6-9 |
| Pads top-left -> bottom-right | 52-67 | 20-35 (bottom-up) |
| SYNC / QUANT / CAPTURE / REVERSE / TYPE / SIZE / BROWSE | 68 / 69 / 70 / 71 / 72 / 73 / 74 | 12-18 |
| S1-S4 | 75-78 | 37-40 |
| Encoder turn | 79 | 42 |
| Encoder push | 80 | 41 |
| Display | 81 | 43 |

The Controller Editor template `F1Main_Sequencer` has this map on its
**Basic page** (startup page); its **Shift page** carries the step/Keys CC
map 2–43. All 16 pads on both pages use Indexed LED mode. Backups are kept
beside `TraktorKontrolF1.ncs`.

### 7.2 Modes and layers

- Default mode: **Session mode** = Clip Grid pads + Mixer K/F.
- **BROWSE** tap switches paired modes:
  - Session mode (Clip Grid + Mixer)
  - Track/Device mode (Track Controls + Device Controls)
- **TYPE** tap overrides the K/F layer independently (Device Controls <-> Mixer)
  without changing the pad layer.
- LEDs: BROWSE dim in Clip Grid / bright in Track Controls; TYPE off in Mixer /
  bright in Device Controls; SIZE bright while held, off otherwise (F1 buttons
  are binary off/on in MIDI mode).
- Basic Keys/Steps/overlay state is untouched while Shift is active.

### 7.3 Session Window and navigation

- Live's native 4x4 session highlight is shown for the Shift session window
  (track/scene offsets, 4 columns x 4 rows, returns excluded) and stays visible
  across Basic/step-page activity and physical page switches; it is hidden on
  disconnect. Physical page switches send no MIDI event, so keeping the box
  visible avoids it disappearing until the next session control action. If
  there are no tracks or scenes it hides safely; while Basic page is active,
  Live refresh events still keep the box aligned/clamped to the current window.
- Regular tracks only; return tracks and master are excluded. The window
  starts at track 1 / scene 1 and remembers offsets in-session across
  Basic/Shift switches.
- Plain encoder turn moves horizontally **one track** per step; clockwise
  right, counter-clockwise left.
- Hold `BROWSE` + encoder turn moves vertically **one scene row** per step;
  clockwise down, counter-clockwise up. Holding BROWSE suppresses the pad-layer
  toggle for that press.
- Movement clamps at edges; no wrapping. Offsets clamp when tracks/scenes are
  added/removed or shrink.
- No automatic following of Live's selected track/scene. Selecting a track in
  Track Controls selects it in Live and updates context without recentering
  the window.
- Navigation display shows the new window start track/scene (1-based);
  status shows e.g. `F1: Session window — tracks 2-5 of 8, scenes 1-4 of 16`.

### 7.4 Clip Grid layer

- 16 pads map to the 4x4 visible clip slots: row 0 = top scene row, column 0 =
  left track lane.
- Pressing a Clip Pad with a clip **always launches/restarts that clip from its
  beginning** under Live's global launch quantization; it never toggles stop.
  Pressing the same pad again relaunches it; pressing another clip on the same
  track uses normal Live replacement behavior. Existing MIDI and audio clips
  launch. Pressing an **empty Clip Pad on a MIDI track creates an empty 1-bar
  (4-beat) MIDI clip** in that slot in one undo group without launching it or
  stopping a clip already playing on the track, and immediately targets it for
  Keys/Steps; in `F1HidMain` it also arms that track exclusively (disarming
  other armed tracks). Empty slots on non-MIDI tracks report
  `F1HidMain: failed to create a clip in the selected clip slot`; missing window cells report
  `F1: no clip slot at this position`; other clips are never deleted/edited.
  Status examples: `F1: Launched Track 1 / Scene 1 — ClipName`,
  `Relaunched ...`, `F1: Created 1-bar clip — Track 1 / Scene 2`.
- Clip Grid modifier actions (held modifier + Clip Pad; only in Clip Grid):
  - Hold `BROWSE` + any Clip Pad in row R: launches scene
    `scene_offset + R` with Live's native `Scene.fire()` across **all regular
    tracks** (not only the 4 visible lanes), always launch/relaunch, never
    toggle stop. Does not change Basic selected track or highlighted clip
    target. Display shows the 1-based scene index; status
    `F1: Launched scene N — <name>` or `F1: Launched scene N`; missing scene
    `F1: no scene at this position`; failure `F1HidMain: failed to launch scene`.
  - Hold `CAPTURE` + populated Clip Pad: duplicates the clip to the first
    empty same-track slot scanning forward from source scene + 1 and wrapping
    once to scene 0; never creates scenes. Copies notes/loop/color in one undo
    group, leaves the copy stopped and the source/playing clip untouched,
    focuses/highlights the new slot, refreshes Basic target context, shows the
    target scene index on display, and reports
    `F1: Duplicated clip — Track 1 / Scene 2 → Scene 3 — Name`. Refuses empty
    source (`F1: clip slot is empty`), recording/queued-to-record source
    (`F1: cannot change a recording clip`), no empty slot
    (`F1: no empty clip slot on this track`), and failure
    (`F1HidMain: failed to duplicate clip`).
  - Hold `REVERSE` + populated Clip Pad: deletes the clip in one undo group
    (also refused while recording/queued to record); allowed for stopped,
    playing, or triggered clips. Playing deletion stops playback; Basic target
    context refreshes and an empty highlighted slot stays empty. Status
    `F1: Deleted clip — Track 1 / Scene 2 — Name`; empty source
    `F1: clip slot is empty`; failure `F1HidMain: failed to delete clip`.
  - Consumed modifiers suppress their normal release action even when the
    clip action fails (`BROWSE` layer toggle, `CAPTURE` record toggle,
    `REVERSE` detail-view toggle). Multiple held clip modifiers show
    `F1: use one Clip Grid modifier at a time`; modifiers with Track Controls
    pads show `F1: Clip actions require Clip Grid`; both are safe no-ops with
    modifier release suppressed. No modifier preview colors/modes.
- After a successful Clip Pad launch or empty-slot clip creation, that slot
  becomes Live's highlighted clip slot (and the Basic Keys/Steps target), so
  switching to Steps mode or Keys mode already has the clip selected without
  an extra BROWSE/control press. Basic pad/button feedback is also pre-rendered on
  the disjoint Basic page CCs so the hidden step page shows the updated grid on
  page switch (no Basic display feedback is sent during Shift activity), and
  hidden session-page feedback pre-renders while the step page is active.
  Failed launches or failed creations leave the existing highlighted slot
  intact.
- Clip colors: map Live's clip color RGB (or `color_index` via Live's 70-color
  RGB palette) to the nearest F1 Indexed base colour; if the clip has no usable
  color, fall back to the track color, then default blue.
- Clip state encoding: empty/off; stopped = dim clip colour; playing = bright
  clip colour; triggered/queued = beat-synced blink bright clip colour ↔ off
  delivered as helper pulses at the 60 Hz clock while the transport runs
  (Python free-running blink only as the stopped-transport fallback)
  synced to the playing song's beats (bright on the first half of each beat,
  off on the second half; free-running 0.25 s half-period fallback while
  transport is stopped); triggered recording = red blink bright ↔ off;
  recording = red blink bright ↔ off (red blinks also ride the helper pulse
  pipeline while the transport runs). Tick refresh updates pad colors/blink
  phase as Live's clip state and beat position change.

### 7.5 Track Controls layer

Vertical lane columns, bottom -> top pads:

| Pad row (physical) | Action | Colors |
|---|---|---|
| Bottom (row 3) | Arm | bright red armed, dim red off |
| Second bottom (row 2) | Solo | bright blue solo, dim blue off |
| Third bottom (row 1) | Track Activator | bright yellow active (not muted), dim yellow inactive |
| Top (row 0) | Select Track | bright cyan selected, dim blue unselected |

- Pressing toggles/acts immediately; release does nothing. Missing lane/track
  is inert with status.
- Select Track sets Live's `Song.view.selected_track`, updates the selected
  track context for Device Controls and Basic page, and keeps the Session
  Window offsets unchanged.
- Status examples: `F1: Track 2 Arm ON`, `F1: Track 2 Solo ON`,
  `F1: Track 2 Track Activator OFF`, `F1: Selected track — Track 2`.
- External track state changes update pad colors on tick/refresh.

### 7.6 Device Controls layer

- Target is the selected track's selected (blue-hand) device; if none is
  selected, the first device with real control parameters (same fallback as
  Basic). `Song.view.select_device` selects devices so Live's blue-hand and
  Basic page stay aligned.
- Knobs/faders use the same Device Controls implementation as Basic: Drift
  curated personal banks, compacted default remainder banks, value scaling,
  quantized option stepping, normalized display 0-127 / option number 1-N,
  and `F1: <name> — <value>` status.
- `SIZE` + encoder cycles devices on the selected track depth-first, including
  devices nested in rack chains, with wrap-around. Status e.g.
  `F1: Device 2/3 — Drift`; display shows the 1-based device index.
- `SIZE` tap shows current device/bank without changing it (display shows
  device index; status includes device N/M and bank number/name, or
  `no parameters`).
- `CAPTURE` + encoder switches parameter bank only in Device Controls layer
  (display bank number; status shows `F1: Parameter bank N/M — <name> — K: ...;
  F: ...`). In Mixer layer it is a safe no-op with status
  `F1: Parameter bank requires Device Controls layer`; CAPTURE tap still toggles
  record on release when no encoder turn occurred.
- In Mixer layer `SIZE` + encoder is a no-op; `SIZE` tap cycles the send slot.
- Missing selected-track devices/banks report safe statuses (no devices,
  no context device parameter, device select failure).

### 7.7 Mixer layer

- F1-F4 = volume of the four visible lane tracks 1-4, with value-scaling
  takeover (first CC seeds; movement scales toward nearest rail; then 1:1).
  Track-volume faders are **capped at 108**: physical CC values above 108
  clamp the written normalized volume to `108/127` (~0.8504), display/status
  also cap at 108, and 108..127 all map to that ceiling. This cap applies only
  to mixer volume faders; send knobs, pan and Device Controls faders are
  uncapped. Status `F1: <Track> Volume — <0-108>`; display 0-108 for volume.
- K1-K4 = send level of the visible lane tracks 1-4 for the selected **Send
  Slot** (Send A, Send B, ... dynamically for all return tracks; Lite normally
  has 2). `SIZE` tap cycles send slots forward with wrap (`F1: Send slot N/M —
  Send A`); display shows 1-based slot index. `SIZE` + encoder is a no-op in
  Mixer layer (it still cycles devices in Device Controls layer).
  Knobs use value scaling and reset scaling on send-slot/track-window changes.
  Status `F1: <Track> <Send X> — <0-127>`. No return tracks/sends: safe status
  `F1: no sends available`.
- `S1`-`S4` + encoder adjusts lane pan for visible tracks 1-4 in every Shift
  page layer: relative incremental, clockwise right, counter-clockwise left,
  clamped; display 0-127 (center 64); status `F1: <Track> Pan — <0-127>`.
  Pan changes never stop clips; all held S buttons are marked as encoder-used.
- Horizontal navigation changes which tracks occupy lanes 1-4; faders, knobs,
  S pan buttons, and stop LEDs follow the new visible tracks.
- Write failures report `F1HidMain: failed to set mixer control` / `failed to set
  track pan`.

### 7.8 S1-S4 stop buttons and Stop All

- Tap `S1`-`S4` stops whatever clip is playing on visible lane tracks 1-4
  (release-time; suppressed if the encoder was turned while held). Safe no-op
  with status when the lane has no active clip; missing lane inert.
- LEDs bright when that lane's track has a playing/recording/triggered clip;
  if a stop is pending (`Track.fired_slot_index == -2`, e.g. waiting for launch
  quantization to stop the clip), the S LED blinks bright ↔ off beat-synced
  via helper LED pulses at the 60 Hz clock while the transport runs (Python
  blink as the stopped-transport fallback; same in the Mixer layer)
  synced to the playing song's beats (bright first half of each beat, off
  second half; 0.25 s half-period fallback while transport is stopped); off
  otherwise and once the stop completes. Updated on launch/stop and tick.
- `ENCODER_PUSH` stops all clips (`Song.stop_all_clips()`), status
  `F1: Stopped all clips` or failure status.

### 7.9 Clip/Device detail view (REVERSE)

- On the Shift page `REVERSE` tap toggles Live's bottom detail view on
  release: hidden -> Clip View if the highlighted slot has a clip else Device
  View; Clip View -> Device View; Device View -> Clip View. Moving the toggle
  to release lets `REVERSE` serve as a Clip Grid delete modifier; a consumed
  modifier press suppresses the detail-view toggle.
- Reverse LED: off hidden, dim Clip View, bright Device View.
- Status `F1: Detail view — Clip View` / `Device View`; backend failure reports
  `F1HidMain: failed to toggle Clip/Device view`.
- Basic page `REVERSE` still performs undo.

### 7.10 Shift global buttons and edge behavior

- `SYNC`: play/stop with LED tracking `Song.is_playing`.
- `QUANT`: cycles record quantization with the same shared RecordingSession and
  displays the code on the Shift display CC 81.
- `CAPTURE`: tap on release (when no encoder turn) toggles recording; LED
  tracks `Song.session_record`. Hold + encoder behavior depends on K/F layer
  as above.
- `TYPE` / `BROWSE` / `REVERSE`: release-time toggles; holding BROWSE with
  encoder or a Clip Grid pad, CAPTURE with a Clip Grid pad, or REVERSE with a
  Clip Grid pad suppresses that press's tap toggle.
- `SIZE`: in Device Controls tap shows device/bank context and hold + encoder cycles devices; in Mixer tap cycles the send slot and hold + encoder is a no-op.
- Shift page buttons/LEDs/display are fully page-isolated from Basic page
  feedback CCs; status bar messages are shared.
- The Shift page layout and window offsets survive Basic/Shift switching;
  removing tracks/scenes clamps offsets and hides the session highlight when no
  tracks/scenes remain. Unknown/empty/out-of-range controls are safe.

## 7.11 Runtime safeguards and live-show hardening

- **Callback boundaries**: Live callbacks, control events, transport events,
  song-time ticks, and the playback poll are wrapped at the `F1Main` shell
  boundary. Exceptions are logged (rate-limited per source) instead of
  escaping into Live.
- **Reentrancy**: `SequencerController` defers nested `Refresh` requests while
  handling an input event or running `_refresh_state`, then processes the
  pending refresh once the current operation finishes. This prevents Live
  listeners fired by slot/track writes from mutating state mid-operation.
- **Input watchdog**: if any held pad/step/button state remains with no input
  event for 8 seconds (`INPUT_STALE_TIMEOUT_SECONDS`), all held inputs and
  audition notes are released and `STALE_INPUT_MESSAGE` is reported.
- **Panic gesture**: holding `TYPE` and pressing `ENCODER_PUSH` releases all
  held notes/inputs immediately on either page, suppresses the TYPE action,
  and reports `F1: Panic — released held controls`. On the session page it does
  not stop all clips.
- **Disconnect cleanup**: controller/bridge release sends Note Off for held
  pads and active helper notes before closing the helper process.
- **Bridge resilience**: helper startup has a 5 s timeout; a failed helper
  send closes it and attempts one rate-limited restart (2 s minimum interval)
  before falling back to the control-surface output. F1Bridge exposes
  `is_available`, and F1Main rediscovers a reloaded bridge after disconnect.
- **Recording arm restore**: CAPTURE remembers the track's previous arm state
  and restores it on stop/failure when the track was previously unarmed;
  pre-armed tracks stay armed. Recording context compares Live objects by
  pointer identity. If Live's recording-quantization read/write is unavailable,
  CAPTURE logs a diagnostic and continues with the current quantization instead
  of failing record start; specific record failures log their stage
  (`records: failed to arm...`, `failed to enable...`, `clip slot fire failed`).
- **Playback loop origin**: playhead calculation subtracts `Clip.loop_start`
  when looping and `Clip.start_marker` when non-looping, so shifted loop
  regions align to step 1.
- **Mixer performance**: high-rate track-volume, send-knob, and lane-pan CCs
  reuse the current session snapshot rather than rebuilding the full 4x4
  window each CC. Track active-clip detection uses `playing_slot_index` and
  `fired_slot_index` before falling back to slot scanning.

## 8. Testing

- Headless unit tests: `PYTHONDONTWRITEBYTECODE=1 python3.11 -m unittest discover -s tests`
  (646 tests).
- Tests cover controller logic against fake Live objects, backend mapping,
  display/MIDI translation, recording/transport, frame shells, page copy,
  gate sub-steps, and step editing robustness.
- Hardware verification is still required for the current features; see the
  checklist in `docs/f1hidmain-verification-checklist.md`.

## 9. Humanization and Settings Menu (F1HidMain)

This section documents the `F1HidMain` Humanization feature set (the legacy
`F1Main` package never had these features). Full details and rationale are in
[f1hidmain-humanization.md](f1hidmain-humanization.md). Vocabulary follows
`GLOSSARY.md` (Keys mode, Steps mode, Notes layer, Chords layer, Velocity
Variation, Strum, Voicing Tilt, Settings Menu).

- **Baked values (ADR 0001):** humanized velocities are written into note-ons
  and clip notes; there is no Live `velocity_deviation` expression and no
  playback-time velocity scaling. Each loop pass replays the same stored
  values, manual velocity edits remain exact, and recording captures the
  emitted velocities. Voicing Tilt shapes chord base velocities first, then
  Velocity Variation draws per note. In Steps mode, Tilt and chord Strum are
  baked into chord step notes at placement (Strum as low-to-high start offsets
  inside the step cell); the lowest chord note stays on the step start and
  step cells remain fixed grid windows.
- **Velocity Variation:** per-note symmetric discrete triangular random offset
  around the base velocity, scaled relative to the base (`VEL` percent, with a
  minimum range of ±1 and clamping to MIDI velocity 1-127). Applies at write
  events: Keys mode pad note-ons (Notes layer, Chords layer, Drum), encoder-push
  auditions in Keys and Steps, Steps-mode placements (including Chords notes
  and Drum voice retargets), and Velocity S1-S4 presets relative to each preset
  level. `VEL 0` disables random variation only (no random draw; single notes
  stay at base 100 and S presets keep their exact level), while `TILT` and
  `STRM` remain independent; set all three to `0` for flat block chords at
  the fixed base.
- **Voicing Tilt:** Chords layer only, signed `TILT -12…+12` (default +6,
  `0` off). Positive keeps the highest voiced note at base and lowers every
  other note by the tilt amount; negative keeps the notes carrying the true
  root pitch through inversions (doubled octave roots emphasized together) and
  lowers the others. Single-note selections and unisons skip tilt; no note is
  raised above its base. Values clamp at 1. In Steps mode, Tilt shapes new
  Melodic chord step placements and Velocity `S1`–`S4` presets on chord steps
  (including ratchet ramp hits) before Velocity Variation; root pitch is
  tracked through inversions and doubled roots; Drum and single-note steps
  skip tilt.
- **Strum:** Chords layer only, low-to-high by pitch, `STRM 0-25` ms per note
  (default 12; `0` bypasses scheduling and sends immediately). In Keys mode,
  the first note sounds on press; note `i` is delayed `i × STRM` ms and
  note-offs are never delayed. Pending note-ons are canceled on early pad
  release, Keys/Steps mode switch, layer switch/SHIFT overlay, and
  panic/release-all, with any already fired notes released immediately.
  Audible delays are quantized to the existing tick cadence (~16 ms fast Keys
  tick / 50 ms controller poll; no new timer), and recording captures the
  staggered notes. In Steps mode, Strum is baked into new Melodic chord step
  placements as low-to-high note start offsets: lowest note on the step start,
  higher notes delayed by pitch rank × `STRM` converted to beats at the current
  tempo and capped at 75% of one step so all notes start inside the step cell;
  `STRM 0` writes exact grid starts. Default placement trims delayed note
  durations to end at the step boundary so the next step stays off; Gate `<= 1`
  step keeps the same clamp, while Gate `2`+ steps and long-note gestures still
  continue into later cells. Gate/Pitch/Velocity edits, long notes, page copy,
  and undo preserve the offsets; Nudge reduces its maximum to keep the last
  note inside the cell; Ratchet preserves per-pitch offsets, scales them when
  repeats would overflow, and clamps hit ends inside the cell. Drum and
  single-note steps never strum.
- **Settings Menu (ADR 0002):** hold `BROWSE` 0.5 s from Keys or Steps to open
  a flat one-level encoder menu; releasing the hold keeps it open; `BROWSE`
  tap exits from browse or edit (discarding an unconfirmed edit); a quick
  `BROWSE` tap still toggles Keys/Steps. Encoder turn scrolls entries (wrap) or
  changes the value while editing; encoder push enters edit and confirms +
  saves. Entries are generic data (future settings are new entries):
  `VEL` (`VE`, 0-15%, default 8), `STRM` (`Sr`, 0-25 ms, default 12), `TILT`
  (`tL`, -12…+12, default +6). Neutral value (`0`) is each entry's off state.
  Browsing shows the two-character code transient (~2 s) then alternates the
  value and code each second on idle refresh ticks; editing shows the live
  value. Negative TILT shows `-` on the left digit with the magnitude's ones
  digit on the right (`-6`), and `-0.` / `-1.` / `-2.` with the right dot for
  -10/-11/-12; positive values use the normal zero-padded number (`06`).
  Status shows `F1: Settings — VEL 8%` or `F1: Edit VEL — 8%`; values persist
  to `settings.json` next to the script, loaded at startup, and a failed save
  reports `F1HidMain: failed to save settings` (latched code `99`) without
  raising into Live, keeping the confirmed in-memory value active.


## 10. Other F1HidMain updates

- **Per-Set sequencer state (ADR 0008, ADR 0009):** the Sequencer working
  root/scale, picker layer (Notes/Chords), active Chord Set, formula index per
  family (scale-bound, Chromatic, Dub), chord inversion, Rootless, Octave
  Spread and melodic window position (stored as the bottom-left pad MIDI
  pitch) persist per Live Set in `sequencer_state.json` next to the script,
  keyed by the same Set identity as `device_targets.json` (Set file path,
  else Set name; unsaved Sets share one bucket). Discrete changes
  (root/scale, Chord Set, formula, inversion, Rootless, Octave Spread, picker
  toggle, octave jump) write through immediately; melodic window movement
  from encoder scrolling/selection follows is throttled to at most one write
  per 0.5 s and flushed on the periodic tick. Restore runs once on the first
  refresh before scale resolution: a selected MIDI clip's own scale still
  wins, saved working root/scale drive the no-clip/pending path and new empty
  clip inheritance, restored window pitch converts through the active scale
  (an out-of-scale pitch leaves the default window), invalid fields fall back
  individually, and missing/corrupt/unknown-version files start clean. A
  restored Dub state is valid only with a saved Chromatic working scale and
  no clip, or a selected clip whose own scale is Chromatic; if a non-Chromatic
  clip scale wins (including when local Chromatic is not available on
  reload), the invariant auto-disables Dub and persists the corrected state.
  The previous-scale memory used by in-session Dub toggles is transient and
  is not persisted. Selection and held/pitch-edit state stay transient. Like
  `device_targets.json`, Save As starts a new identity and moving or renaming
  the `.als` loses the saved sequencer state. Global preferences stay in
  `settings.json`.
- **Session/Mixer device-control mode (ADR 0004, ADR 0005):** the Session
  and Mixer/Track layers each remember their own device-control engagement
  and active **Device Target**, and both persist per Live Set across
  restarts by track/device name (`device_targets.json` next to the
  script, keyed by the Set's file path or name; renamed or deleted
  tracks drop their locks silently, corrupt files start clean, other
  Sets never inherit a Set's locks).
  Selecting a target or bank pad in the SHIFT overlay enters
  device-control mode for the active layer; pressing the current layer's
  pad in the overlay toggles it off, or on again when a target is active;
  unselecting the active target also drops the mode (knobs back on lane
  controls, lamp off). While engaged, plain K1-K4 drive the active
  target/current device's parameter bank positions 1-4 and F1-F4 stay
  **Lane Volume**; holding `BROWSE` + knob gives the layer's default knob
  job (Session: lane send for the active Send Slot; Mixer/Track: lane
  pan), and the ride is forgiving — it works in default mode too, so a
  wrong mode guess never blocks the move. Banks are effectively 4-wide
  in device-control mode (the Device layer keeps its 8-parameter K/F
  mapping). In these two layers the BROWSE LED is the mode lamp (bright
  while engaged, off at rest otherwise, with the existing
  bright-while-held modifier rendering), and overlay layer pads render
  the mode while SHIFT is held: bright white for the engaged current
  layer, dim white for other engaged layers. `SIZE`
  send-slot cycling in Session, `BROWSE`+pad scene launch, `CAPTURE`/`REVERSE` pad
  modifiers, target-pad assign/select/clear semantics, and
  Sequencer/Device-layer target redirection are unchanged;
  value-scaling takeover re-seeds when entering Session/Mixer, switching
  device-control mode, or unselecting a target. Fast in-layer target
  switching is deferred (TYPE+encoder is the reserved candidate).
- **SHIFT overlay track select (`S1`–`S4`):** while `SHIFT` is held, `S1`–`S4`
  select the four lane tracks of the active layer's Session/Mixer track window
  (or the Session window when the active layer has none). Selecting a track
  keeps the current layer and Keys/Steps mode, focuses that track's currently
  playing MIDI clip (Drum or Melodic) so the Sequencer follows it after SHIFT
  is released, and arms that track exclusively (disarming other armed tracks).
  The display shows the 1-based track number and status
  `F1: Selected track — <name>`. During the SHIFT overlay only the selected
  lane's S LED is bright; selecting another track moves the lit LED, and
  releasing SHIFT restores the active layer's normal S LED states.
- **Session empty clip creation and arm:** tapping an empty MIDI slot creates
  the 1-bar clip, targets it for Keys/Steps, and arms that track exclusively;
  the status message stays `F1: Created 1-bar clip — <Track> / Scene <N>`.
- **Transport heartbeat (SYNC button):** while the song plays the SYNC LED
  beats on every beat boundary (dim base, bright 100 ms helper pulse per
  beat, 60 Hz clock); stopped stays off. The blink timeline ignores
  song-time read wobble (100 ms deadband) and rebases only on measured
  timing error above ~25 ms, so jittery reads cannot make it random. Pulse
  clears are scoped per segment (pads / bottom LEDs / buttons) so all
  pipeline schedulers share one helper queue without cross-wiping.
- **Global idle beat readout (ADR 0010):** while the song plays and the F1
  has had no controller input for 5.0 s, the display idle value becomes the
  current global song beat as a single right digit 1-4 with the left digit
  blank, in every layer/mode including the idle Settings Menu; at script load
  the startup layer number transient shows first, then normal idle after
  2.0 s, then the beat after 5 s quiet, and once shown normal layer idle
  values become eligible. Normal layer
  idle values return on any input, transport stop, held control, transient
  or error latch; transport start and seeks reset the quiet timer, held
  controls keep resetting it, and normal song-time jitter does not. The
  beat updates on the controller's Python display refresh tick (accepted
  boundary latency; helper protocol unchanged); `HidController` computes it
  before `DisplayState.refresh` without changing per-layer
  `display_idle_value` values.
- **Musical long-note breathing:** while the selected clip plays, Steps
  continuation-cell breathing runs one swell per bar locked to the clip's
  beat grid (low on the downbeat, peak mid-bar, tempo-following); with the
  transport or clip stopped the cells hold static at their lowest level
  (nothing is sounding, so nothing animates).
- **Beat-synced blinks on the pulse pipeline:** queued-clip pad blinks,
  recording/queued-recording red pad blinks, and pending-stop S LED blinks
  (Session and Mixer) are scheduled on the song beat grid as helper pulses
  (one per beat boundary, bright for the first half-beat, ~0.75 s lookahead,
  tempo-drift rebase) so their timing follows the 60 Hz helper clock instead
  of the ~10 Hz Python tick. The base frame stays off for blinking targets
  while the transport runs; with the transport stopped the layers fall back
  to the free-running Python blink. `ledpulse <1-4> <delay> <duration>
  <brightness>` extends the helper pulse protocol to the bottom LEDs.
- **Keys clip-playback flash reliability:** upcoming clip note onsets are
  tracked with a monotonic playback timeline that smooths stepped/frozen
  `clip.playing_position` updates, corrects meaningful phase drift (bumping a
  schedule revision so queued pulses are rebased), handles gradual tempo
  changes continuously, and resyncs on seeks/clip/loop changes. Each note
  occurrence is queued once to the helper (append-only `pulse` commands;
  `pulseclear` only on stop/seek/schedule changes), and the helper writes
  pulse start/end edges immediately even between 60 Hz frames, keeping fast
  hi-hat patterns evenly synced. Selection/held state never changes the pulse
  schedule key; SHIFT overlay round-trips and helper restarts invalidate and
  requeue pulses. Muted notes are skipped. Overflow beyond 64 queued pulses
  in one burst is retained and retimed on the next tick instead of dropped.
  Tempo changes update the tracker continuously; queued pulses are rebased
  when accumulated timing drift exceeds 15 ms. User-held/audition notes use
  green `(0,127,0)` while clip playback pulses use blue `(0,0,127)`; the
  active white pad remains guarded by the helper.
- **Keys/Steps performance cache and palette:** the shared Sequencer clip
  state builds an immutable step-cell note/continuation index once per clip
  revision; Keys chord presence and Steps event/continuation rendering use
  it, while Keys flash preparation caches its own filtered note list per
  clip revision and visible pad map. Keys flash scheduling only rebuilds
  events when the lookahead needs a refill or a schedule input changes. Steps
  render caches per-pad colours and paints only changed pads, with recording
  state and breathing level read once per render; invalidation covers
  SHIFT/layer/mode/Settings/helper-reset paths, and its playhead uses the
  monotonic tracker. A per-tick backend memo shares highlighted-slot,
  selected-track, mode and clip-slot resolution within one periodic tick or
  fast Keys tick; event-time lookups stay uncached. External clip note edits
  refresh on a 1 s bounded content poll. Palette keeps green for
  feedback/matched steps, replaces the old cyan third role with red, and
  uses blue for clip pulses.
