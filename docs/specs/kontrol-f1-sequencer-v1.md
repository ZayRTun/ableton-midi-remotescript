# Kontrol F1 MIDI Remote Script — V1 Sequencer Page Specification

Status: draft, agreed from the design grilling session (Q1–Q32).
Date: 2026-12-18.
Target: Ableton Live 12 Lite on macOS (verified on Live 12.1.11; Live 12.1.10 before
the auto-update), one Native Instruments Traktor Kontrol F1 (mk1).

Related: [research notes](../research/ableton12-lite-ni-kontrol-feasibility.md).
The verification spike lives in `spikes/F1SpikeMain` and `spikes/F1SpikeBridge` and is
temporary; the final scripts use separate package names.

## 1. Scope

V1 is the **Sequencer page** (Controller Editor Page 1). It is one Remote Script plus a tiny
note-bridge Remote Script.

V1 does:

- edit notes in the selected Session clip slot of the selected track,
- act as a drum step sequencer when the selected track contains a Drum Rack,
- act as a melodic / chord step sequencer when the selected track contains another MIDI
  instrument,
- use the Live Set's global scale for note and diatonic-chord generation,
- give live audition and native Live record/overdub in Select mode through an in-Live
  bridge and an IAC virtual MIDI port.

Out of scope for V1 (deferred):

- the **Session page** (Controller Editor Page 2): clip grid, scene launch, mixer, etc.;
- multiple pattern lengths, step resolutions other than 1/16, and multi-bar clips;
- arpeggiators, progression presets, voice-leading, note probability/chance;
- F1 metronome button (use Live's control bar);
- 1/8+1/8T and 1/16+1/16T recording quantization values (add later);
- X1 controllers, Push-like clip editing beyond the above.

## 2. Verified hardware and environment facts

- F1 mk1 hardware: 16 RGB pads (4×4), 4 knobs, 4 vertical faders, 11 buttons
  (SYNC, QUANT, CAPTURE, REVERSE, TYPE, SIZE, BROWSE, and 4 bottom STOP buttons),
  1 push encoder, 1 two-digit 7-segment display. SHIFT switches Controller Editor pages
  and is not visible to the script.
- F1 pads are **not velocity sensitive**; in MIDI mode they send an on value and 0.
- MIDI mode: SHIFT + BROWSE; the SHIFT LED is lit while in MIDI mode. Opening Controller
  Editor also switches connected F1 units to MIDI mode.
- The current Controller Editor template sends on **MIDI channel 13** (one-based);
  the script must use zero-based channel **12**.
- Observed Controller Editor assignments (current template, channel 13): knobs CC 2–5,
  faders CC 6–9, pads CC 20–35, bottom STOP row CC 37–40, SYNC CC 12, CAPTURE CC 14;
  pads observed sending CC 24 and CC 25. **Still to verify/assign**: QUANT/REVERSE/TYPE/
  SIZE/BROWSE CCs (expected 13, 15, 16, 17, 18), encoder turn and push CCs, and the
  display CC/value assignment. The final setup can adjust Controller Editor freely.
- The F1 7-segment display shows a MIDI CC/note value: 0–99 as `0–99`; 100–127 as
  `00–27` plus a dot at the top-left corner. It has no letters.
- F1 RGB pads in Controller Editor **Indexed mode** take one MIDI value per pad: the top
  2 bits set the dim state and the low 5 bits select one of 32 colours. This requires
  `LED On = For MIDI In` and `Color Mode = Indexed` (or HSB) in Controller Editor. Button
  LEDs likewise need `LED On = For MIDI In` where the script drives them. The 32-colour
  table is still to be mapped experimentally.
- Live only forwards MIDI messages to a Remote Script for controls the script has
  **registered** (the spike received nothing until it registered ButtonElements for the
  used CCs). The script must register every knob, fader, button, encoder CC, and pad CC
  it listens to, on the template's channel (zero-based 12).
- Live 12 Lite limits: 8 tracks, 16 scenes, 2 return tracks; no Max for Live, no
  Extensions SDK.
- Live 12's embedded Python is 3.11; user Remote Scripts are plain `.py` packages under
  `~/Music/Ableton/User Library/Remote Scripts/<Name>/`. No hot reload: restart Live or
  toggle the Control Surface row. Log is
  `~/Library/Preferences/Ableton/Live <version>/Log.txt`.
- macOS has the `IAC Driver` enabled with `IAC Driver Bus 1` (and `IAC Driver
  from_python`).
- Live's recording quantization enum values: `Off`, `1/4`, `1/8`, `1/8T`, `1/8+1/8T`,
  `1/16`, `1/16T`, `1/16+1/16T`, `1/32` (`Live.Song.RecordingQuantization`).
- Scale data is available in `Song.root_note`, `Song.scale_name`,
  `Song.scale_intervals`; clips can be written with `Clip.add_new_notes`,
  `get_notes_extended`, `remove_notes_extended` / `apply_note_modifications`;
  `ClipSlot.create_clip(beats)`, `ClipSlot.fire()`, `Song.current_song_time`,
  `Song.undo()`, etc.

## 3. Architecture

```
F1 pad (CC, channel 13)
  → main script (Control Surface row: Input = F1, Output = F1)
      computes the current pad → notes/chords map
      on Select press, calls F1Bridge
  → F1Bridge (second Control Surface row: Input = None, Output = IAC Driver Bus 1)
      sends MIDI Note On/Off through its output port
  → IAC Driver Bus 1 loopback (Track input enabled in Live)
  → armed MIDI track (MIDI From = IAC Driver Bus 1, Monitor = In, instrument loaded)
      → audible live audition and native Live session recording/overdub
```

- The bridge is a Remote Script, not an external process. The main script finds it via
  `self._control_surfaces()` and calls a method on the detected bridge instance (marked
  with a class flag such as `is_f1_note_bridge = True`).
- The F1 port is **not** enabled as a Track input for auditioning. Pads stay CCs for the
  script; all audible notes go through IAC, so Steps-mode presses cannot leak sounds.
- Scripts use the `_Framework` (Live's classic framework) or `ableton.v2` control-surface
  framework; the spike used `_Framework` and it works on 12.1.11. Use whatever is cleanest
  for the final implementation, likely `_Framework`.
- Proposed package names (working names, avoid the old 2024 scripts):
  - `F1Main` — the main Sequencer page script; Control Surface row: Input = F1 port,
    Output = F1 port.
  - `F1Bridge` — tiny bridge script; Control Surface row: Input = None, Output =
    `IAC Driver Bus 1`.
  - Both installed under the User Library Remote Scripts folder.
- The old scripts `AAA_KF1_SEQ`, `F1Bsp`, `KontrolF1` are ignored; do not use them as a
  base.

## 4. Core model

### 4.1 Target clip

- The target is the **currently selected clip slot** on the **selected track**
  (`Song.view.selected_track`, `Song.view.highlighted_clip_slot`).
- If the selected slot is empty and the track is a MIDI track, the first step toggle
  creates a **1-bar (4-beat) clip** in that slot.
- If the selected slot contains an audio clip, the script does nothing and reports an
  error (display/log).
- Steps are 16 slots at 1/16 resolution: pad 1 = step 1 at beat 0, pad 2 = step 2 at
  beat 0.25, … pad 16 = step 16 at beat 3.75. For existing longer clips, V1 edits only
  the first 16 steps; it does not change clip length/resolution.
- Default step note length is one step (0.25 beat); default velocity 100.

### 4.2 Auto mode from selected track

- **Drum mode**: selected track contains a Drum Rack (device with drum pads /
  `can_have_drum_pads`). V1 treats Drum Rack only as drums; other devices are melodic.
- **Melodic mode**: selected track contains any other MIDI instrument.
- Audio or empty tracks: the sequencer does nothing (safe no-op). No manual lock in V1.
- Mode re-evaluates on selected-track change; selected clip slot changes re-render the
  steps.
- Active selection defaults: in Drum mode, the lowest Drum Rack pad (if any); in Melodic
  mode, the scale root (degree 1); in Chords sub-mode, degree 1 triad.

### 4.3 Active selection

The 16 pads have two functions:

- **Select mode**: pads choose the **active selection**:
  - Drum mode: one of the 16 Drum Rack pads (voice).
  - Melodic Notes sub-mode: one of 16 consecutive notes of the active scale starting at
    the current root (pad 1 = root, pad 2 = next scale degree, … wrapping into higher
    octaves; about 2⅓ octaves for a 7-note scale).
  - Melodic Chords sub-mode: the diatonic chord of a scale degree (pads present degrees
    I–vii; see §6.2). Choosing a chord makes the whole chord the active selection.
- **Steps mode**: 16 pads are steps 1–16 of the active selection, toggling those
  selection notes at/from that step.
- The active selection is a note set: one drum note, one melodic note, or a chord's
  several notes. Steps may contain notes from several selections; the Steps grid shows
  the active selection's steps brightly and other steps with a dim hint colour.

### 4.4 Scale and chord generation

- Source of truth: Live's global scale: `Song.root_note`, `Song.scale_name`,
  `Song.scale_intervals`. No scale editing from the F1 in V1.
- Diatonic chords: chord built on scale degree d uses that degree and alternating scale
  degrees above it. Triad = degrees d, d+2, d+4 (mod scale length, across octaves).
  `S1` 7th toggle adds degree d+6. `S2` inversion cycles root → 1st inversion →
  2nd inversion (the 4-note chord's 3rd inversion is not required in V1; document any
  clamp). Octave comes from the Select octave setting.
- Handle scales with fewer than 7 notes (e.g., pentatonic) by wrapping degrees
  consistently; no crash.

## 5. Sequencer page control map (Controller Editor Page 1)

Physical names are used; Traktor's printed labels are ignored. Final Controller Editor
CCs are documented in the setup section.

| Control | Behaviour |
|---|---|
| **BROWSE** | Toggle **Select ↔ Steps** (latching). LED bright in Steps, dim/off in Select. |
| **TYPE** | Melodic Select only: toggle **Notes ↔ Chords** picker. LED lit in Chords. No-op in Drum mode or Steps mode. |
| **SIZE** | Cycle armed step parameter: Velocity → Gate/Length → Pitch → Nudge (Drum mode skips Pitch: Velocity → Gate → Nudge). Display flashes the parameter code `1`, `2`, `3`, `4`. |
| **CAPTURE** | **Record** toggle for Select-mode live overdub. Arms selected track, enables Session Record, applies selected quantization, starts recording into the selected clip slot (creating a 1-bar clip if empty). LED bright while recording. In Steps mode it is ignored; switching to Steps turns Record off. |
| **QUANT** | Cycle record quantization through the 7-value list in §8; display flashes its code. |
| **SYNC** | **Play / Stop** transport toggle. LED follows `Song.is_playing`. |
| **REVERSE** | **Undo** (`Song.undo()`). |
| **S1** (STOP 1) | Chords only: **7th toggle** (triad ↔ diatonic 7th). LED on = 7th. |
| **S2** (STOP 2) | Chords only: **Inversion** cycle root → 1st → 2nd. Display shows `0` / `1` / `2`. No LED state required in V1 (or dim/bright for root vs inverted). |
| **S3** (STOP 3) | **Device bank −**. |
| **S4** (STOP 4) | **Device bank +**. |
| **Encoder push** | **Audition** the active selection through the bridge (short note/chord/drum hit). |
| **K1–K4** | Context device parameters 1–4 of the current bank. |
| **F1–F4** | Context device parameters 5–8 of the current bank. |
| **Pads 1–16** | Select picker / Steps 1–16 / LEDs (see §6, §7, §9). |
| **Encoder turn** | Context-sensitive (see §6.1 / §6.2 / §7). |
| **SHIFT** | Hardware Controller Editor page toggle (Sequencer page ↔ Session page). Not visible to the script. |

Removed from the earlier draft: dedicated S3 Audition (moved to encoder push) and S4
Metronome (dropped from F1 in V1).

## 6. Detailed behaviours

### 6.1 Select mode

**BROWSE** toggles the pad mode. In Select mode the 16 pads pick the active selection;
presses also audition through the bridge.

- **Drum mode picker**: pads 1–16 map 1:1 to the 16 visible Drum Rack pads in Live's 4×4
  order (bottom-left = lowest note, note 36, ascending). Empty rack pads are dim; the
  active voice is highlighted. Pressing a populated pad selects that voice and sends its
  drum note (from `DrumPad.note`) to the bridge for audition. Pads with steps already in
  the selected clip show the "has steps" colour hint.
- **Melodic Notes picker**: pads 1–16 are 16 consecutive notes of the active scale from
  the current root, ascending in pad order. Pressing a pad selects that note; pressing
  sends the note via the bridge (held = Note On until release = Note Off). Display shows
  the selected note's scale degree `1–7` briefly.
- **Melodic Chords picker**: pads present the diatonic chords by degree I–vii (pads 1–7
  in the simple V1 layout; remaining pads empty/off unless we later map sevenths to
  pads). Choosing a pad selects that chord (root degree d, with S1 7th and S2 inversion
  applied); pressing sends all chord notes via the bridge. The active chord is
  highlighted; chords already present in the clip get the presence hint. Display shows the
  chord degree `1–7` briefly.
- **Encoder turn in Select (Melodic)**: shifts the starting octave of the picker (Notes
  and Chords). Display shows the octave number.
- **Encoder turn in Select (Drum)**: cycles the active drum pad previous/next across the
  16 pads. Display shows pad number `1–16`.
- **S1 (7th)** and **S2 (inversion)** affect the Chords picker's chord voicing. They
  apply to the active chord and the chord picker's audible/placed notes. In Drum mode and
  Notes sub-mode they are no-ops.
- **TYPE** toggles Notes ↔ Chords in Melodic Select (LED lit in Chords); no-op in Drum
  mode and Steps mode.

### 6.2 Steps mode

- 16 pads are steps 1–16 of the active selection.
- A pad is **on** for the active selection if the selected clip has the selection's notes
  at that step (for a chord, all chord tones at that step). Pressing an off step adds the
  active selection notes at that step's start time; pressing an on step removes those
  notes. Other notes in the clip are untouched.
- New notes use: start = step start + nudge offset; duration = gate length (default
  0.25 beat = one step); velocity = current/default velocity (100); pitch(es) from the
  active selection; for chords all chord tones at the same start/duration/velocity.
- **Step audition**: turning a step ON sends the active selection (note, chord, or drum
  note) to the bridge for a short sound; turning a step OFF is silent.
- **Encoder, step held**: turn edits the armed parameter of that step (Velocity, Gate/
  Pitch/Nudge; see §7). The display shows the parameter's value while turning.
- **Encoder, no step held**: turn changes the active selection (prev/next drum voice,
  scale note, or chord degree) without leaving Steps mode; display briefly shows the new
  selection (degree 1–7 / drum pad 1–16).
- Steps are laid on the 16-step grid for the first bar; only the selection's notes are
  created/removed.
- The colour semantics are in §9.

### 6.3 Armed parameter editing (encoder)

**SIZE** cycles the armed parameter. In Melodic modes the order is Velocity → Gate/Length
→ Pitch → Nudge; Drum mode skips Pitch: Velocity → Gate/Length → Nudge. Pressing SIZE
flashes the code on the display:

| Code | Parameter | Range / default | Display while editing |
|---|---|---|---|
| `1` | Velocity | 0–127, default 100 | raw MIDI value (100–127 appear as 00–27 + dot per F1 hardware) |
| `2` | Gate/Length | 1–16 steps, default 1 | number of steps `1–16` |
| `3` | Pitch (Melodic only) | move the step's note/chord by scale degrees (stays in scale); clamp to MIDI 0–127 | resulting scale degree of the note (or chord root) `1–7` |
| `4` | Nudge | delay 0–99% of one step, default 0; 0 = on grid | `0–99` |

- Editing a parameter only affects the held step; existing steps are never rewritten when
  the armed parameter changes.
- Velocity: send 0–127 raw; Gate: duration in steps; Pitch: transposes the step's active
  selection notes diatonically; Nudge: offsets `start_time` within the step.

### 6.4 Device controls (K1–K4, F1–F4) and banks

- These 8 continuous controls always control the **context device's** parameters:
  - **Drum mode**: the first device in the active drum pad's chain (`DrumPad.chains[0].
    devices[0]`). If the active pad has no chain/device, the controls are idle.
  - **Melodic mode**: the selected ("blue hand") device on the selected track; if none,
    idle.
- K1–K4 = parameters 1–4 of the current bank; F1–F4 = parameters 5–8.
- Bank size = 8 parameters. **S3 = previous bank, S4 = next bank**, wrapping around
  across `ceil(parameter_count / 8)` banks. Pressing shows the bank number (`01`–`NN`)
  on the display briefly. Bank resets to 1 when the context device changes or the
  selected track changes. If the device has only one bank, S3/S4 are no-ops.
- Knob/fader values are absolute CC 0–127 mapped to the parameter's raw normalized
  range; implement pickup/takeover so switching device/bank does not jump parameter
  values.
- Works the same in Select and Steps modes.

### 6.5 Record and overdub

- Record is only available in Select mode. CAPTURE toggles it; if pressed in Steps mode
  it is ignored. Leaving Select mode turns Record off.
- Record ON:
  - arm the selected track (`track.arm = True`),
  - store the previous `Song.midi_recording_quantization`, set it to the active
    quantization choice,
  - enable `Song.session_record`,
  - ensure the selected clip slot / transport is recording into the target clip; if the
    slot is empty, recording creates a 1-bar clip; if it has a clip, Live records new
    notes into the playing clip (overdub).
- Record OFF: disable session recording; restore the previous quantization; keep the
  clip/transport as is.
- Live records the notes the F1 bridge emits in Select mode; pad press/release emits
  Note On/Off (chords emit all notes together), so sustained notes have held duration.
  Fixed velocity 100 (pads are not velocity sensitive).
- Changing selected track or clip slot while Record is on turns Record off.
- Default quantization = 1/16. QUANT cycles:
  `Off` (`0`) → `1/4` (`4`) → `1/8` (`8`) → `1/8T` (`8•`) → `1/16` (`16`) →
  `1/16T` (`16•`) → `1/32` (`32`) → wrap. The dot is the F1's top-left dot (send
  values 104/108/116 so the display shows the base number with dot); 1/16 is the default.
  (1/8+T and 1/16+T are intentionally omitted in V1.)
- The exact LOM calls to start/stop recording into an empty vs existing Session slot
  should be verified during implementation (Live 12.1.11). Push's
  `session_recording_component` and `ClipSlot.fire(record_length=...)` are starting
  points.

### 6.6 Transport, undo

- **SYNC** toggles `Song.start_playing()` / `Song.stop_playing()`; LED follows
  `Song.is_playing`.
- **REVERSE** calls `Song.undo()`. Step edits and clip creation should each be wrapped in
  undo steps where practical (`begin_undo_step`/`end_undo_step`).

## 7. Display conventions

Two-digit 7-segment; numeric only; 100–127 show as 00–27 + dot.

- Transient messages (duration ~0.8 s, latest wins):
  - SIZE press: armed parameter code `1` Velocity, `2` Gate, `3` Pitch, `4` Nudge.
  - QUANT press: `0`, `4`, `8`, `8•`, `16`, `16•`, `32` (dot = triplet).
  - S2 press (Chords): inversion `0`, `1`, `2`.
  - Encoder octave shift (Select Melodic): current octave number.
  - Encoder selection cycle (Select Drum / Steps no-step): drum pad number `1–16` or
    scale/chord degree `1–7`.
  - Select pad press: scale degree `1–7` (chord/note) or drum pad `1–16`.
  - S3/S4 bank change: bank number `01`–`NN`.
  - Editing a held step: armed parameter value: Velocity raw 0–127; Gate 1–16; Pitch
    resulting scale degree 1–7; Nudge 0–99.
- Idle: while transport is playing, show the current step `01`–`16`; when stopped, show
  the last transient value (or blank if the display cannot be cleared).
- Errors/no-ops (no track, audio clip, missing device, no bridge) are logged with
  `log_message` and briefly indicated on the display if a numeric code is available.

## 8. Colour and LED semantics

F1 pads use Controller Editor Indexed mode (one value per pad; palette indices are
chosen experimentally later). Semantics:

- **Select mode**
  - active selection pad: bright white/green;
  - pads that contain steps in the selected clip: green (dim hint);
  - other pads: dim blue;
  - Drum empty rack pads: off.
- **Steps mode**
  - steps of the active selection that are on: bright green;
  - playhead (current step while playing and clip is playing): bright yellow/white
    (overrides the on colour);
  - held step: cyan/white;
  - steps containing other notes/chords (not the active selection): dim blue-grey;
  - empty steps: off/very dim.
- **Chords sub-mode**: active chord bright; chords already present in the clip dim green;
  other degree pads dim blue.
- Button LED states: BROWSE bright in Steps; TYPE lit in Chords; CAPTURE bright while
  recording; SYNC lit while playing; S1 lit when 7th enabled; S2 optional; QUANT/others
  per button map.
- Exact colour indices from the 32-colour table and dim-state bits are implementation
  details (map after testing the F1's Indexed mode).

## 9. Mode/state edge rules

- Changing selected track: recompute Drum/Melodic mode, active selection default, context
  device/bank reset, record off if active, refresh pads/display. Selected clip slot
  changes refresh the Steps grid.
- Changing selected clip slot while recording: record off (safety).
- Track type changes (e.g., newly added Drum Rack) re-evaluate mode.
- If the selected track is audio/empty: pads/controls are safe no-ops; display/log a
  message where useful.
- Selecting TYPE in non-Melodic or Steps mode: no-op.
- Selecting S1/S2 outside Chords sub-mode: no-op (S2 display not shown).
- Modifying parameters while no step is held: no-op (except the armed parameter code
  flash on SIZE).
- If the bridge is not loaded: live audition/record produce no sound; step editing still
  works; the script logs a clear bridge-not-found message and shows a status message.
  Encoder push Audition and Select pad presses simply do nothing audible.
- Clip creation only on the first ON step; if the clip exists, edits use existing notes.
- Undo grouping: one step toggle / parameter change = one undo step.

## 10. Setup and installation

1. Controller Editor **Page 1 (Sequencer)** for the F1:
   - Confirm/assign all controls on MIDI channel 13: knobs CC 2–5, faders CC 6–9,
     SYNC CC 12, QUANT CC 13, CAPTURE CC 14, REVERSE CC 15, TYPE CC 16, SIZE CC 17,
     BROWSE CC 18, pads CC 20–35, bottom row CC 37–40.
   - Assign the encoder's turn and push actions to dedicated CCs; assign the 7-segment
     display to its CC/value control (exact CCs documented in the final setup).
   - Set F1 pads: momentary, `LED On = For MIDI In`, `Color Mode = Indexed` (so the
     script can drive RGB colours with one value per pad).
   - Set buttons whose LEDs the script drives to `LED On = For MIDI In`.
   - Keep Page 2 (Session) unassigned for V1 (it will be defined in V2).
2. macOS: IAC Driver is enabled (`IAC Driver Bus 1` present).
3. Install the two script packages in
   `~/Music/Ableton/User Library/Remote Scripts/F1Main` and `F1Bridge`, restart Live.
4. Live Preferences → Link, Tempo & MIDI:
   - Control Surface row 1: `F1Main`, Input = `Traktor Kontrol F1 - 1 Input`,
     Output = `Traktor Kontrol F1 - 1 Output`.
   - Control Surface row 2: `F1Bridge`, Input = `None`,
     Output = `IAC Driver (Bus 1)`.
   - MIDI Ports: enable `IAC Driver (Bus 1)` Input → **Track**. Avoid enabling IAC
     output routing (prevents feedback loops). The F1 port does not need Track enabled
     for V1.
5. Target track: MIDI track with an instrument (Drift, Simpler, Drum Rack, etc.);
   **MIDI From** = `IAC Driver (Bus 1)` / All Channels; **Monitor** = In; track **Armed**
   for audition/record. Track volume/output audible.
6. Start Live, select the track and an empty or existing MIDI clip slot; the script starts
   in Select mode. BROWSE toggles to Steps.
7. The old scripts in the User Library and the spike folders should be removed from the
   Live Control Surface rows; final package names must not collide with the old
   `KontrolF1` folder.

## 11. Build plan and verification

Suggested implementation order:

1. Package skeleton, constants, MIDI registration for all controls on channel 13,
   device bridge integration, logging/show_message.
2. Track/mode detection, selected clip slot handling, scale source, active selection,
   encoder context map, pad event handling (Select/Steps), display transient system.
3. Clip editing: create 1-bar clip, add/remove step notes, read clip notes for step
   state, velocity/gate/pitch/nudge edits, chord generation with 7th/inversion, undo
   grouping.
4. Pad colour feedback via Indexed mode; button LED feedback; map colour indices.
5. Bridge audition for Select pads (held Note On/Off), Steps ON toggle short audition,
   encoder push audition; verify track routing.
6. Record/overdub: CAPTURE toggle, arm/session record, quantization set/restore, start
   recording on empty slot / overdub on existing clip; verify with Live 12.1.11.
7. Device controls: context device selection, banks via S3/S4, parameter mapping with
   pickup; verify K/F values and display codes.
8. Transport/undo, edge rules, error handling, setup docs, and manual test checklist.
9. Pure-Python unit tests for scale/chord/degree calculations, quantization codes, display
   encoding, note matching/editing logic (run outside Live with a stub LOM).
10. Clean up spike scripts from the User Library once final scripts are installed.

## 12. Decision log (Q1–Q32)

- Q1 edit target: selected clip slot; auto-create 1-bar clip on first step; audio clip
  no-op.
- Q2 pad model: MPC-style 16 pads = 16 steps of the active selection; same pads double
  as Select picker.
- Q3 pages: Controller Editor Pages switched by SHIFT; Page 1 Sequencer, Page 2 Session
  (V2).
- Q4 auto mode: Drum Rack ⇒ Drum; other MIDI instrument ⇒ Melodic; audio/empty ⇒ no-op;
  automatic on selected track.
- Q5 scale: Live global scale/root (`Song.root_note`, `scale_name`, `scale_intervals`).
- Q6 chords: diatonic triads by degree; 7th toggle + inversion; progressions later.
- Q7 V1 = Sequencer page only; Session page V2.
- Q8 dedicated latching Select ↔ Steps toggle; BROWSE.
- Q9 Melodic Select = 16 ascending scale notes from current root; encoder shifts octave.
- Q10 Chords sub-mode in Select; pad picks degree chord; Steps places/toggles chord as a
  unit.
- Q11 Drum Select = 1:1 to 16 Drum Rack pads (4×4 order, lowest note 36).
- Q12 encoder held-step editing of armed parameter; later expanded by Q32.
- Q13 new clip 1 bar = 4 beats = 16 steps of 1/16; default step length 1/16; edit first
  16 steps of existing clips.
- Q14/Q19/Q20 live audition/record via in-Live bridge script + IAC (Path C); verified by
  spike.
- Q16 Select-mode record/overdub = Live native session recording; quantization set by
  script; default 1/16; changeable from F1.
- Q17 Steps mode toggle-on auditions active selection; toggle-off silent.
- Q18 start clean; ignore old 2024 scripts.
- Q21 button map (updated by Q31): BROWSE Select↔Steps, TYPE Notes↔Chords, SIZE armed
  parameter cycle, CAPTURE record, QUANT quantization cycle, SYNC play/stop, REVERSE
  undo, S1 7th, S2 inversion, S3 bank −, S4 bank +, encoder push audition.
- Q22/Q28/Q29 K1–K4 + F1–F4 always control the context device's 8 params (K = 1–4,
  F = 5–8) in both Select and Steps; context device: active drum pad chain device
  (Drum) or selected device on selected track (Melodic).
- Q23/Q27 encoder: Select Melodic turn = octave; Select Drum turn = cycle active drum pad;
  Steps with step held = edit armed parameter; Steps no step = cycle active selection;
  push = audition (Q31).
- Q24 display scheme (see §7).
- Q25 colour semantics (see §8).
- Q26/Q30 quantization cycle: 7 values, default 1/16, codes 0/4/8/8•/16/16•/32.
- Q31 banks of 8, S3/S4 prev/next, wrap, display bank number, reset on device change,
  encoder push = audition, no F1 metronome in V1.
- Q32 armed parameter order/semantics: Velocity, Gate, Pitch (Melodic only), Nudge;
  codes 1–4; Velocity 0–127 default 100; Gate 1–16 steps default 1; Pitch in scale
  degrees with resulting scale degree display; Nudge late 0–99% of a step; editing a
  held step only.
