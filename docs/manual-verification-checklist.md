# Manual End-to-End Verification Checklist — Kontrol F1 Sequencer V1/V2

> **Current implementation notice.** Sections 0-14 are the baseline V1/V2
> checklist. Current post-V2 behaviour to verify is in section 15 at the end,
> and the authoritative behaviour reference is
> [Current F1 Sequencer Reference](current-features.md).
>
> **Status: pending human execution on Ableton Live 12.1.11 with F1 hardware.**
> This checklist cannot be executed in the development environment (no Live or
> F1 hardware). It is intended to be complete enough to run top to bottom
> after completing the [setup guide](setup.md). Record pass/fail, observed
> colours/display values, and Log.txt excerpts for any failure; palette and
> LOM-call checks feed back into the setup guide's “Pending hardware
> verification items” section.

## How to run

1. Complete setup guide sections 2–7: install `F1Main`/`F1Bridge` (build
   `F1Bridge`'s helper with `bash F1Bridge/build_helper.sh`), remove spikes
   and old scripts, enable IAC Driver port `from_python`, configure the two
   Control Surface rows (`F1Main` F1 ports; `F1Bridge` Input/Output None) and
   MIDI ports (Input from_python Track ON), prepare the target track from
   `IAC Driver (from_python)`, and set up the Controller Editor Page 1
   template (channel 13, pads Indexed, button LEDs).
2. Put the F1 in **MIDI mode** (SHIFT + BROWSE; SHIFT LED lit). Keep
   Controller Editor closed (or ensure it leaves the F1 in MIDI mode) while
   testing.
3. Build a small test Set in Live 12 Lite (limits: 8 tracks, 16 scenes, 2
   returns):
   - **Track A (Drum)**: MIDI track with a **Drum Rack** (populated pads;
     at least one pad with a chain device, e.g. a Simpler), MIDI From =
     `IAC Driver (from_python)` / All Channels, Monitor = In, Armed, audible.
   - **Track B (Melodic)**: MIDI track with a non-Drum-Rack instrument
     (e.g. Drift or Simpler), same MIDI From/Monitor, Armed, audible;
     select a device so it is the blue-hand device.
   - **Track C (Audio)**: audio track with an audio clip in the selected
     clip slot (for audio-clip/track error states).
   - **Track D (Empty MIDI)**: MIDI track with no devices (for None mode).
4. Open the log at
   `~/Library/Preferences/Ableton/Live 12.1.11/Log.txt` (adapt version
   folder if different) and keep it visible. Also keep a MIDI monitor handy
   for the template checks.
5. Start in Select mode on Track A. Work through the sections in order. Tick
   `- [ ]` only when actual behaviour matches the expected result. Record the
   observed palette indices / LOM behaviour in the final section when asked.

---

## 0. Load, log, and template checks

- [ ] **L1 — Load without errors**: Load `F1Main` and `F1Bridge`; select
  Track A. Expected: Log.txt contains `F1Main loaded` and `F1Bridge loaded`
  and **no Python traceback**; status bar briefly shows both loaded
  messages; no old spike/2024 script rows or log entries. Also confirm
  Log.txt contains `F1Bridge: helper output ready -> IAC Driver from_python`
  and no `helper init failed` line.
- [ ] **L2 — Only final rows/scripts active**: Control Surface rows contain
  only `F1Main` (Input/Output = F1 ports) and `F1Bridge` (Input = None,
  Output = None), with Input `IAC Driver (from_python)` Track ON. Expected:
  no `F1SpikeMain`, `F1SpikeBridge`, `AAA_KF1_SEQ`, `F1Bsp`, or `KontrolF1`
  rows/folders in the User Library, and no extra relay LaunchAgent.
- [ ] **L3 — Template channel 13 / CC map** (MIDI monitor, if available):
  With F1 in MIDI mode, press/touch each control and confirm status byte
  `0xBC` (channel 13) and CC numbers:
  - [ ] knobs K1–K4 = CC 2–5, values 0–127
  - [ ] faders F1–F4 = CC 6–9, values 0–127
  - [ ] pads 1–16 = CC 20–35 on channel 13; press value > 0, release 0;
    physical rows top→bottom: 32–35, 28–31, 24–27, 20–23. Select reads
    bottom-left → top-right (pad 1 = CC 20); Steps reads top-left →
    bottom-right (step 1 = CC 32, step 16 = CC 23)
  - [ ] SYNC 12, QUANT 13, CAPTURE 14, REVERSE 15, TYPE 16, SIZE 17,
    BROWSE 18; press > 0, release 0
  - [ ] S1–S4 (STOP 1–4) = CC 37–40; press > 0, release 0
  - [ ] encoder push = CC 41; press > 0, release 0
  - [ ] encoder turn = CC 42, relative (values 1–63 clockwise, 65–127
    counter-clockwise; 0/64 no move)
  - [ ] (pending hardware check) display = CC 43 output from Live/script;
    confirm display updates in the functional checks below
  If any control is not on channel 13 or uses a different CC, stop and fix
  the template or `F1Main/control_map.py` per setup guide.
- [ ] **L4 — LED modes**: Pads are Action = Momentary, `LED On = For MIDI
  In`, `Color Mode = Indexed`; BROWSE, TYPE, CAPTURE, SYNC, S1 have
  `LED On = For MIDI In` (or observe script-driven LEDs in checks below).
- [ ] **L5 — Output/LED feedback path**: Press BROWSE (Select→Steps) and
  observe BROWSE LED and pad colours change, then press BROWSE again.
  Expected: LED bright in Steps / off in Select; pads repaint; Log.txt shows
  no errors.

## 1. Mode detection and initial state

- [ ] **M1 — Drum mode**: Select Track A (Drum Rack) and a clip slot.
  Expected: starts in Select mode (BROWSE LED off); the default active pad is
  **C1 / note 36** (bottom-left pad 1, bright green if populated; off if that
  pad is empty); other populated rack pads in the 36–51 window are dim blue,
  empty rack pads are off; no notes are required in the clip yet.
- [ ] **M2 — Melodic mode**: Select Track B (non-Drum-Rack instrument) and a
  clip slot. Expected: Melodic Notes picker appears; pads 1–16 are 16
  consecutive scale degrees of Live's global scale starting at the root in
  octave 3 (C3 = MIDI 60 convention); the default active pad 1 (degree 1
  root) is bright green; other pads show scale-role colours dim when absent
  (root warm yellow, third cyan, fifth fuchsia, seventh violet), non-role
  in-scale pads dim blue, out-of-range pads off.
- [ ] **M3 — Audio track**: Select Track C. Expected: pads off; controls are
  safe no-ops; status/log reports `F1Main: selected track has no MIDI
  instrument (audio or empty track)` when refreshed/used; no crash, no
  notes, no edits.
- [ ] **M4 — Empty MIDI track**: Select Track D (MIDI track with no devices).
  Expected: same safe None/no-op behaviour and `NO_TRACK_MODE_MESSAGE`
  status/log; no crash, no notes.
- [ ] **M5 — Track switching re-evaluates mode**: Cycle through Track A →
  Track B → Track C → Track D → Track A. Expected: each selection updates
  pads, default active selection, button LEDs, context device/bank, and
  playhead safely; no stale colours from the previous mode.

## 2. Select mode — Drum Rack (Track A)

- [ ] **D1 — Default active voice**: On Track A, observe pad 1 (bottom-left,
  note 36 / C1) active. Expected: even if note 36 is empty, it is the default
  active pad (off if empty); select a populated pad to audition/place notes.
- [ ] **D2 — Select pad audition (held Note On/Off)**: Press and hold a
  populated pad other than the active one. Expected: it becomes active
  (bright green; previous active becomes dim blue/dim-green as
  appropriate); its local pad number `1`–`16` flashes on the display; its drum
  note sounds while held (Log.txt: `F1Bridge note on note=<pad note> vel=100
  ch=0`) and stops on release (Log.txt: `F1Bridge note off note=<pad note>
  ch=0`).
- [ ] **D3 — Empty rack pad**: Press an unpopulated Drum Rack pad. Expected:
  no selection change, no note/audition, status/log
  `F1Main: drum pad is empty`.
- [ ] **D4 — Presence hint**: Put a note for a populated voice into the
  selected clip (via Steps or directly in Live). Return to Select. Expected:
  that voice's pad (when not active) shows the dim green presence hint;
  active voice remains bright green; empty pads stay off.
- [ ] **D5 — Select Drum encoder within page**: In Drum Select turn the
  encoder. Expected: it moves one MIDI note at a time through the current
  16-note page, including empty pads; wraps inside the page (`pad 16 → pad 1`
  and `pad 1 → pad 16`), so populated pads on the page stay visible/selectable.
  Display shows the local pad number `1`–`16` (bottom-left = 1, top-right =
  16), not the MIDI note number. Counter-clockwise from C1/36 (pad 1) wraps to
  pad 16/note 51 on the same page. Default selection stays C1/36.
- [ ] **D5b — Drum page jump (Select and Steps)**: In Drum Select, hold `S3`
  or `S4` and turn the encoder clockwise/counter-clockwise. Expected: each
  step jumps one 16-note page (36↔52↔68↔84↔100↔116↔4↔20↔36 order; page 116
  wraps pads 13–16 to notes 0–3), keeping the same local pad position (e.g.
  pad 3 note 38 → note 54 pad 3). During page jump display shows the **new
  page start note** (36↔52↔68↔84↔100↔116↔4↔20; 100/116 use dot convention)
  and keeps it until the next action; the next within-page encoder turn or
  pad press returns to local pad numbers `1`–`16`. Pages wrap; plain encoder
  again works only within the new page boundary. Releasing the held button
  does not show `OCTAVE_UNAVAILABLE` or jump an octave. Enter Steps: without
  a held step, plain Drum encoder also wraps within the current page showing
  pad numbers `1`–`16`, and `S3`/`S4` + encoder jumps drum pages showing the
  new page start note until next action while suppressing the step-page
  select tap on release.
- [ ] **D5c — Drum octave jump**: In Drum Select with default C1 start
  (window 36–51, pad 1 note 36), tap `S4` (press and release). Expected:
  window shifts to 48–63, pad 1 is note 48, same local pad position, display
  shows 48 until next action, status `Octave up`, no `OCTAVE_UNAVAILABLE`.
  Tap `S3` to return to 36–51. Tap `S3` from default: window 24–39, active
  note 24, display 24, status `Octave down`. Move to another local pad (e.g.
  pad 3 note 38), tap `S4`: pad 3 becomes note 50 while display shows 48.
  Tap `S3` repeatedly from window 0 to confirm wrap to 116–127 + 0–3.
  Plain encoder moves within the shifted 16-note window only; `S3`/`S4` +
  encoder continues to jump 16 notes relative to the shifted window start.
- [ ] **D6 — Encoder push audition**: Press the encoder push on Track A.
  Expected: active drum voice sounds once as a short fixed audition
  (~0.25 s; Log.txt `F1Bridge note on` then `note off`); selection does not
  change.
- [ ] **D7 — Empty Drum Rack / no populated pads**: On a Drum Rack track
  with no populated pads (or temporarily remove pad contents), turn the
  encoder: it cycles empty MIDI notes within page 36–51 (pad numbers 1–16),
  display shows the local pad number, active selection has no notes, and pads
  stay off. Empty pad press or encoder-push audition reports
  `EMPTY_DRUM_PAD_MESSAGE`; no crash.
- [ ] **D8 — Drum context device (optional here, covered in §8)**: Active
  pad changes to a pad with a chain device; K1–K4/F1–F4 should follow that
  pad's first chain device (verify in section 8).

## 3. Select mode — Melodic Notes (Track B)

- [ ] **N1 — Scale picker layout**: Select Track B (Notes picker; TYPE LED
  off). Expected: pads 1–16 are 16 consecutive scale degrees of Live's global
  scale from the root at octave 3, ascending in pad order and wrapping into
  higher octaves; pad 1 is active bright green; other pads show dim role
  colours when absent (root warm yellow, third cyan, fifth fuchsia, seventh
  violet), non-role in-scale pads dim blue; out-of-range pads off.
- [ ] **N2 — Select note audition**: Press and hold a valid pad. Expected:
  its note sounds while held (bridge Note On velocity 100 on press, Note Off
  on release in Log.txt); it becomes active bright green; previous active
  returns to its inactive role colour (bright/dim role colour by clip
  presence; dim green for present non-role notes, dim blue for absent
  non-role notes); display flashes its scale degree `1`–`7`
  (or `1`–`N` for non-7-note scales).
- [ ] **N3 — Presence hint**: With a note for a pad's pitch in the selected
  clip, return to Select. Expected: role pads (root/third/fifth/seventh)
  become bright role-coloured when pitch is present and dim when absent;
  non-role pads whose pitch is in the clip show dim green; active pad shows
  bright green regardless of role/presence.
- [ ] **N3b — Octave window jump**: In Melodic Select Notes, start with active
  pad 1 C3 in the C3-D5 default window. Press S4. Expected: pads 1-16 show
  C4-D6 and pad 1 is C4 (same pad position); display shows degree 1 and status
  `Octave up`. Press S3. Expected: window returns to C3-D5 with pad 1 C3.
  Repeat S4 until the MIDI limit: window stops at the limit, no wrap.
  Switch to Chords and repeat: the whole chord-root window and active chord
  root jump one octave while keeping formula/inversion and pad position.
- [ ] **N4 — Full-range note scroll**: Turn the encoder in Melodic Select.
  Expected: active selection moves by whole scale degrees; display flashes
  the new scale degree; moving past pad 16 or pad 1 scrolls the 16-degree
  pad window by degrees so the active note stays on a pad; continuing to the
  ends clamps at the highest/lowest in-scale notes within MIDI 0–127.
- [ ] **N5 — Scale/root change**: Change Live's global root note and/or
  scale (while observing the picker). Expected: picker updates to the new
  scale, window resets to the octave-3 root, default selection returns to
  degree 1/scale root, pads repaint; a pentatonic/short scale wraps degrees
  with no crash and displays `1`–`N`.
- [ ] **N6 — Encoder push audition**: Press the encoder push on Track B.
  Expected: active note sounds once briefly through the bridge; selection
  unchanged.
- [ ] **N7 — BROWSE from Melodic Select**: Press BROWSE. Expected: BROWSE
  LED becomes bright; Steps grid appears; press BROWSE again to return and
  confirm picker colours return.

## 4. Select mode — Melodic Chords (Track B)

- [ ] **C1 — TYPE tap toggles Notes ↔ Chords**: In Melodic Select, tap TYPE
  (press and release before 0.5 s). Expected: TYPE LED lights; **all 16
  pads** present diatonic chords in scale-degree order across octaves
  (pads 1–7 = degrees I–vii in the first octave, pads 8–14 = degrees 1–7 in
  the next octave, etc.; invalid out-of-range chords off); default
  degree-1 triad bright green; other pads show scale-role colours by chord
  root (dim when the complete current voicing is absent; non-role pads dim
  blue); display unchanged until a pad press. Tap TYPE again: TYPE LED off and Notes picker returns. Holding
  TYPE for 0.5 s instead opens the Scale/Key overlay (V1–V10 below).
- [ ] **C2 — Chord audition (held together)**: In Chords, press and hold a
  chord pad. Expected: all chord tones sound together (Log.txt shows a
  Note On for every chord tone, velocity 100, channel 0), hold until
  release, then all tones receive Note Off; chord becomes active bright
  green; display flashes chord degree `1`–`7`/`1`–`N`.
- [ ] **C3 — Chord presence hint**: With a complete triad at a step
  anywhere in the selected clip (including beyond the first bar), return to
  Select Chords. Expected: a non-role complete degree chord pad shows dim
  green when inactive; role pads (root/third/fifth/seventh by chord root)
  show bright role colour when the complete current voicing is present and
  dim when absent; active chord bright green. A partial chord does not
  brighten role colours and does not turn non-role pads dim green.
- [ ] **C4 — Encoder scroll in Chords**: Turn encoder in Select Chords.
  Expected: active chord root moves by whole scale degrees across octaves;
  the 16-pad chord window scrolls to keep it visible; display flashes the
  new root degree; chord presentation, audition, and presence hints use the
  new chord voicing.
- [ ] **C5 — S1 scale-bound formula cycle**: In Chords Select on a
  non-Chromatic scale, press S1 repeatedly through all eight formulas.
  Expected: display flashes the 1-based index `1`–`8`; active chord voicing
  follows the scale-bound table in setup guide §8.4 (`1` Triad, `2` Seventh,
  `3` Ninth, `4` Sus4, `5` Fifth, `6` Third, `7` 1-4-7, `8` Octave); S1 LED
  is bright only for indices 2, 3, and 7 and off for the others; the next
  press after `8` wraps to `1` Triad and LED off; audition and presence
  hints use the selected formula.
- [ ] **C6 — S2 inversion cycle + display**: In Chords Select, press S2
  repeatedly. Expected: active chord cycles root → 1st inversion → 2nd
  inversion → root; display flashes `1`, then `2`, then `0`; voicing is
  ascending/duplicate-free; audition and presence use the inverted voicing;
  no crash if a high-octave chord must fall back to root position. S2 has no
  LED requirement.
- [ ] **C7 — S1/S2 no-op outside Chords Select**: Press S1 and S2 in Drum
  mode, in Melodic Notes sub-mode, and in Steps mode. Expected: no chord
  state change, no S2 inversion number displayed in those modes; status/log
  reports `F1Main: S1/S2 require Melodic Chords Select mode`; S1 LED keeps
  reflecting retained state. (S1/S2 state is retained when returning to
  Chords Select.)
- [ ] **C8 — Short-scale chord formulas/inversion**: With a pentatonic or
  short scale (fewer than 7 notes), confirm all 16 pads continue the scale's
  chord-degree cycle across octaves (out-of-range pads off), every formula
  voicing has strictly ascending duplicate-free pitches within MIDI 0–127,
  inversions remain MIDI-safe and distinct across formulas, and no crash.
- [ ] **C9 — TYPE no-op outside Melodic Select**: Tap and hold TYPE on a
  Drum Rack track and in Steps mode. Expected: picker mode does not change,
  no overlay opens, status/log reports `F1Main: TYPE requires Melodic Select
  mode`; TYPE LED reflects the retained Melodic picker state (off in Drum;
  retained state in Steps while picker is Chords).

## 5. Steps mode (Drum, Melodic Notes, Chords)

- [ ] **ST1 — BROWSE Select ↔ Steps LED**: On Track A with an empty MIDI
  slot selected, press BROWSE. Expected: BROWSE LED bright; Steps grid shown
  for the active voice (empty steps off); press BROWSE again: LED off,
  Select picker returns.
- [ ] **ST1c — Clip Grid launch sets Step/Select target**: Highlight a stopped
  clip 1 on Track A in the session page, then press the Clip Grid pad for clip
  2 on the same track. Expected: clip 2 launches and Live's highlighted clip
  immediately moves to clip 2; switching to the step/select page in Steps mode
  already targets clip 2 (grid/scale/playhead) without pressing BROWSE or
  another control first; the F1 step-page pads should already show clip 2's
  step grid on page switch and the playhead should move with the playing clip
  even if Steps mode was already latched while on the session page (no extra
  button press required). Pressing an empty clip pad does not change the
  highlighted clip.
- [ ] **ST2 — First step ON creates 1-bar clip + notes (silent)**: On an
  empty MIDI clip slot, enter Steps, press step 1 (top-left pad, CC 32).
  Expected: a 1-bar (4-beat) clip is created in the slot; active voice note
  is added at beat 0, duration 0.25 beat, velocity 100; the held pad shows
  cyan while pressed and step 1 turns bright green on release; no sound is
  produced and no `F1Bridge note on/off` is logged; other pads remain off.
  (General rule: any held step pad is cyan while held; after release it
  shows ON green, playhead, dim blue-grey, or off.)
- [ ] **ST3 — Step grid timing and other steps**: Toggle steps 2 and 16 ON in
  the same clip. Expected: notes at beats 0.25 and 3.75 respectively (first
  bar, 1/16 grid); steps 2 and 16 bright green (after release); other steps
  remain off; clip length remains 4 beats.
- [ ] **ST4 — Step OFF is silent and leaves other notes untouched**: Press an
  ON step for the active voice. Expected: only that voice's note at that
  step is removed; no audition sound; no `F1Bridge note on` logged for the
  toggle-OFF; other voices' notes at that step and other steps remain.
- [ ] **ST5 — Other voices/steps untouched**: Put notes for another drum
  voice at the same step (e.g. via Select picker on that voice or in Live).
  Toggle the active voice OFF/ON at that step: expected the other voice's
  note remains unchanged. In Steps with a different active voice (or a
  partial chord/other notes), that step's pad shows dim blue-grey, while the
  active voice's ON step is bright green; only truly empty steps are off.
- [ ] **ST6 — Existing MIDI clip / first 16 steps only**: Use an existing
  MIDI clip longer than 1 bar (or add a note beyond beat 4). Toggle first-bar
  steps. Expected: first 16 steps toggle normally; clip length/resolution do
  not change; notes outside the first bar remain untouched.
- [ ] **ST7 — Partial chord completion (Chords Steps)**: On Track B in
  Chords Select, enter Steps and toggle a chord step ON; then manually
  remove one chord tone in Live (or start with a partial chord at that step)
  and press the step pad. Expected: missing chord tone(s) are added at the
  step start without duplicating existing tones; step becomes ON only when
  all active chord tones exist.
- [ ] **ST8 — Chords Steps toggle as unit / old voicing**: In Chords Steps,
  toggle step ON then OFF. Expected: ON adds all active chord tones together
  with shared start/duration 0.25/velocity 100 and no sound; OFF removes only
  that chord's tones at that step, silently, leaving other notes untouched. Change the S1 formula or S2 inversion and revisit a step placed with the
  old voicing: the old notes show as other notes (dim blue-grey), not as ON
  for the new voicing; toggling ON uses the new voicing without touching
  other notes.
- [ ] **ST9 — Melodic Notes Steps**: On Track B in Notes mode, use Steps
  mode: toggling steps creates/removes the active melodic note at the step
  silently (no audition in Steps); other notes untouched; presence behaviour
  as above.
- [ ] **ST10 — Steps encoder (no step held) scrolls selection**: With no
  step held, turn the encoder in Steps mode:
  - [ ] Drum: cycles MIDI notes within the current 16-note page including
    empty, wrapping pad 16 ↔ pad 1; `S3`/`S4` + encoder jumps drum pages
    (display page start note until next action); grid repaints for active
    voice, normal display shows local pad number `1`–`16`, stays in Steps.
  - [ ] Melodic Notes: moves active note by whole scale degrees across full
    range (window scrolls in Select), grid repaints, display flashes scale
    degree (`1`–`N`), stays in Steps.
  - [ ] Melodic Chords: moves active chord root degree-by-degree across the
    full range (window scrolls in Select), grid repaints, display flashes
    root degree, stays in Steps.
- [ ] **ST11 — Steps encoder + held step is edit, not selection cycle**:
  Hold a step pad and turn the encoder: confirm it edits the held step's
  armed parameter (section 7) and does **not** change the active selection.
- [ ] **ST11b — Multi-step toggle**: In Steps, press and hold two or more
      step pads together (e.g. steps 1 and 3) before touching encoder/SIZE/S:
      all held pads cyan. Pressing encoder/SIZE/S1 shows
      `F1: Multi-step toggle — release step pads before editing` and does not
      edit or cycle. Release one pad first: batch remains pending with other
      pads cyan and clip unchanged; release the last pad: all selected empty
      steps add the active voice/note/chord and occupied steps clear it in one
      undo group, status `F1: Steps 1, 3 added/cleared/toggled — REVERSE to
      restore`. Mixed add+clear works; empty clip creates once in the same undo
      group; add failure restores cleared notes. Hold one step + edit with
      encoder first, then press a second pad: second pad is ignored until
      release and only the first step commits.

- [ ] **ST12 — Steps mode is silent regardless of bridge**: With the bridge
  present or disabled/missing, toggling steps ON/OFF creates/removes
  clip/notes and updates pad colour with no sound and no bridge note log. If
  the bridge is disabled/missing, Select-mode pad presses and encoder push
  show the missing-bridge status instead.

## 6. Encoder push and navigation summary

- [ ] **E1 — Encoder push in Select (Drum/Notes/Chords)**: Expected: short
  audition of the active selection through the bridge (~0.25 s Note On/Off);
  no clip or selection change; no display code flash (unless a prior
  transient was active).
- [ ] **E2 — Encoder push in Steps**: Expected: short audition of the active
  selection; does not toggle any step or change selection.
- [ ] **E3 — Encoder push with no active selection** (e.g. audio/empty track
  or no selection): Expected: no sound, status/log
  `F1Main: no active selection`. On an empty Drum Rack the default selection
  is C1 with no notes, so encoder push is simply silent.
- [ ] **E4 — Encoder turn on audio/empty track**: Expected: safe no-op with
  `F1Main: selected track has no MIDI instrument (audio or empty track)`;
  no crash.

## 7. SIZE and held-step parameter editing

- [ ] **P1 — SIZE cycle codes (Melodic)**: On Track B in Melodic Select (or
  Steps), press SIZE four times from startup. Expected display flashes:
  `1` (Velocity) → `2` (Gate/Length) → `3` (Pitch) → `4` (Nudge) → `1`.
  SIZE does not change existing clip notes.
- [ ] **P2 — SIZE cycle codes (Drum)**: On Track A, press SIZE from startup.
  Expected display flashes `1` (Velocity) → `2` (Gate/Length) → `4` (Nudge)
  → `1` (Pitch is skipped in Drum).
- [ ] **P3 — Entering Drum while Pitch armed falls back**: On Track B arm
  Pitch (`3`), then switch to Track A (Drum). Expected: armed parameter
  falls back to Velocity; pressing SIZE next flashes `2` (Gate, since code
  1→2 in Drum order), then `4`, then `1`.
- [ ] **P4 — Held-step Velocity**: On Track B Steps, toggle a step OFF→ON and
  keep holding; select Velocity (`1`) with SIZE. Turn encoder
  clockwise/counter-clockwise. Expected: all target notes at that step
  change velocity by 1 per tick (default 100), held pad cyan; other steps
  untouched; display shows raw velocity (at 100 expect `00`+dot on hardware,
  101 → `01`+dot, 127 → `27`+dot, 0 → `00`); clamps at 0 and 127.
- [ ] **P5 — Held-step Gate**: Select Gate (`2`) with SIZE, hold a fresh ON
  step, turn encoder. Expected: duration changes in 1-step increments (0.25
  beat each), range 1–16 steps, default 1; display shows steps `1`–`16`;
  clamps at 1 and 16; other steps untouched. Verify note duration in clip
  view (1 step = 0.25 beat; 16 = 4 beats).
- [ ] **P6 — Held-step Pitch (Melodic)**: Select Pitch (`3`) with SIZE on
  Track B, hold a fresh ON step, turn encoder. Expected: note pitch (or all
  chord tones for chords) moves by one scale degree per tick, staying in
  Live's scale; display shows resulting note/chord-root scale degree `1`–`N`;
  chord tones remain distinct and ascending. Move attempts beyond MIDI
  0/127 clamp at the boundary: movement stops at the furthest common
  scale-degree shift that keeps every moved tone inside MIDI 0–127, with no
  out-of-range MIDI notes and no scale breakage; display shows the resulting
  degree.
- [ ] **P7 — Held-step Nudge**: Select Nudge (`4`) with SIZE, hold a fresh ON
  step, turn encoder. Expected: note start deliberately shifts late by 1% of
  one step per tick (0–99%; 99% = 0.2475 beat after step start); display
  shows `0`–`99`; `0` is on grid; clamps at 0 and 99; the nudged note remains
  in the same step cell so the pad stays ON and pressing it again toggles it
  OFF normally.
- [ ] **P8 — Held-step edit affects only held step**: After editing a held
  step (any parameter), release; confirm identical notes at other steps were
  not changed and changing SIZE afterwards never rewrites existing notes.
- [ ] **P9 — Editing an already-ON step**: Press an ON step (it toggles OFF
  and removes its notes), keep it held and turn the encoder. Expected: the
  removed notes are restored/re-added with the edited parameter (Velocity,
  Gate, Pitch, or Nudge; Drum, Melodic Notes, or Chords); the held pad stays
  cyan and becomes bright green after release; display shows the new value;
  the restore edit opens one undo group for that encoder tick. Releasing
  without turning the encoder leaves the step OFF as before. A genuinely
  missing target reports `F1Main: no held step notes to edit` and leaves the
  display unchanged.
- [ ] **P10 — Missing bridge still edits**: With `F1Bridge` unavailable,
  repeat a held-step edit. Expected: clip notes still change and display still
  updates; only audition is silent.

## 8. Device controls (K1–K4, F1–F4) and parameter banks (CAPTURE + encoder)

- [ ] **V1 — Drift personal banks**: Select the Drift instrument track. Move
      K1-F4. Expected: Bank 1 `Osc 1 + Amp Env` maps K1 Osc 1 Wave, K2 Osc 1
      Oct, K3 Osc 1 Shape, K4 Osc 1 Gain, and F1-F4 Env 1 ADSR; Drift power
      remains on. `CAPTURE+encoder` moves to Bank 2 `Filter + Filter Env` (K1
      LP Freq, K2 LP Res, K3 HP Freq, K4 LP Mod Amt 1; F1-F4 Env 2 ADSR) and
      Bank 3 `Osc 2 + Character` (K1 Osc 2 Wave, K2 Osc 2 Oct, K3 Osc 2
      Detune, K4 Osc 2 Gain; F1 Noise Gain, F2 LP Type, F3 Key > LPF, F4 LP
      Mod Amt 2). Move a control on each and confirm the named parameter
      changes.
- [ ] **V1b — Default remainder banks**: Continue `CAPTURE+encoder` to Bank 4
      (`Default 1`) and later. Expected: remaining real Drift params in
      original order compacted 8 per bank, with none of the personal-bank
      params duplicated; status names the bank and parameters. If Drift lacks
      an optional mapped param, only that slot is inert.
- [ ] **V2 — Context device**: Melodic mode targets the blue-hand device; if
      none is selected, it falls back to the first track device with real
      control parameters (for example an Analog Piano Instrument Rack's
      macros) without needing to click the device first. Drum mode targets the
      first device of the active pad's first chain. Move K1–F4 and confirm
      parameters 1–8 of that device change.
- [ ] **V3 — Bank navigation**: With a device having >8 parameters, hold
      CAPTURE and turn the encoder clockwise, then counterclockwise. Expected:
      bank wraps (display `2`, then `1` or `2/2`); status shows
      `F1: Parameter bank N/M — <bank name> — K: ...; F: ...`; K/F control
      the new bank's parameters; bank change writes no parameter. Release
      CAPTURE: record state must not change.
- [ ] **V4 — CAPTURE tap**: Press and release CAPTURE without turning the
      encoder. Expected: Select record/overdub toggles on release; pressing
      and holding CAPTURE alone does not toggle record. In Steps, tap reports
      `F1Main: record is only available in Select mode` on release.
- [ ] **V5 — Bank memory per track+device**: On Track 1/Drift select bank 2.
      Switch to Track 2, adjust its controls, then return to Track 1/Drift.
      Expected: bank 2 is restored, and K1 still targets bank-2 parameter 1.
      Switch to another device on the same track and back: each device keeps
      its own bank.
- [ ] **V6 — Value scaling takeover**: After a bank, device, or track change,
      move a knob/fader starting away from the parameter value. Expected:
      the parameter changes immediately without pickup wait; movement is
      scaled and converges smoothly, then tracks 1:1 near the rail. No jump
      on the first movement; first CC after startup only seeds position.
- [ ] **V7 — Parameter value display/status**: While turning K1–K4/F1–F4,
      continuous parameters show normalized 0–127 on the display and
      `F1: <name> — <value>` in status. Quantized parameters (Osc 1 Wave,
      Osc 2 Wave, LP Type) step cleanly through options; display shows the
      1-based option number and status shows option name. Repeating the same
      option is inert. Failed writes leave display/status unchanged apart
      from `F1Main: failed to set device parameter`.
- [ ] **V8 — Controls in Select/Steps/overlay**: Repeat K/F moves and bank
      navigation in Select, Steps, and with Scale/Key overlay open. Expected:
      device controls work in all modes; CAPTURE+encoder takes precedence over
      overlay scale cycling and Steps loop/selection.

## 9. Record/overdub and QUANT

- [ ] **R1 — CAPTURE on empty MIDI slot**: Select Track B and an empty MIDI
  clip slot; note Live's current MIDI record quantization. Press CAPTURE.
  Expected: selected track arms; Live's Session Record enables; Live's
  record quantization becomes the active F1 choice (default `1/16`); a
  1-bar clip is created in the slot and recording starts; CAPTURE LED bright.
  *Pending Live 12.1.11 check: verify `fire(record_length=4.0)` path creates
  and records as expected (setup guide §9 item 3).*
- [ ] **R2 — Live overdub with pads**: While recording, play and hold
  Select-mode pads (Drum, Notes, or Chords). Expected: notes sound (bridge
  Note On/Off), Live records them into the target clip with held durations
  and velocity 100; chord tones record together; releasing pads sends Note
  Off.
- [ ] **R3 — CAPTURE off restores Live quantization**: Press CAPTURE again.
  Expected: Session Record turns off; CAPTURE LED off; the clip/transport are
  left as-is (no stop/deletion); track arm left as-is; Live's previous
  record quantization is restored; the F1's chosen QUANT persists for the
  next record.
- [ ] **R4 — Overdub into existing MIDI clip**: Select a slot with an
  existing MIDI clip and press CAPTURE. Expected: record starts into the
  existing clip (overdub) without replacing it; new held pad notes are added;
  CAPTURE off restores quantization and leaves the clip/transport intact.
  *Pending Live 12.1.11 check: verify existing-clip `slot.fire()` overdubs
  rather than replaces.*
- [ ] **R5 — QUANT cycle order and display**: Starting from the default
  `1/16`, press QUANT repeatedly. Expected display sequence: `116` (`16•`) →
  `32` → `0` → `4` → `8` → `108` (`08`+dot = `8•`) → `16`. Each press
  flashes its code ~0.8 s. While stopped, Live's quantization does not
  change; while recording, each QUANT press immediately applies the selected
  choice to Live's record quantization. After Record OFF the previous Live
  value returns while the F1 choice persists.
- [ ] **R6 — Restore of non-cycle Live values**: Set Live's record
  quantization to `1/8+1/8T` or `1/16+1/16T` (values not in the F1 cycle),
  arm record then stop. Expected: that exact previous value is restored on
  Record OFF. *Pending Live 12.1.11 check: verify runtime
  `Live.Song.RecordingQuantization` member resolution (setup guide §9 item
  4).*
- [ ] **R7 — CAPTURE in Steps ignored**: In Steps mode press CAPTURE.
  Expected: no recording change; status/log reports `F1Main: record is only
  available in Select mode`.
- [ ] **R8 — Entering Steps while recording stops record**: Start record in
  Select, then press BROWSE to Steps. Expected: Record turns off, Session
  Record off, quantization restored, CAPTURE LED off, clip left intact.
- [ ] **R9 — Track/clip-slot change while recording**: Start record in
  Select on Track B/slot 1; switch selected track or clip slot. Expected:
  Record turns off safely, Session Record off, previous quantization
  restored, clip left intact; no crash.
- [ ] **R10 — Invalid record states**: Press CAPTURE on Track C (audio), on
  Track D (empty MIDI), with no clip slot selected, or on an audio clip slot.
  Expected: no crash, record stays off; status/log reports
  `F1Main: record requires a selected MIDI track clip slot`.
- [ ] **R11 — Missing bridge during record**: With `F1Bridge` unavailable
  (reload F1Main without bridge row), press CAPTURE on a valid slot. Expected:
  record still toggles/CAPTURE LED lights (backend state updates) but pad
  presses are silent and no notes are recorded; missing-bridge status is
  logged/shown; invalid backend failures restore state and report
  `F1Main: failed to update Live recording state`.

## 10. Transport, undo, and state resets

- [ ] **T1 — SYNC toggle + LED**: Press SYNC while stopped. Expected: Live
  song starts playing; SYNC LED bright. Press again while playing: playback
  stops; SYNC LED off. Start/stop from Live's own transport controls:
  SYNC LED follows within ~50 ms (and immediately if the transport listener
  is available). No error logged; if backend fails, a safe no-op status
  `F1Main: failed to toggle Song transport` is shown.
- [ ] **T2 — REVERSE undo of empty-slot step ON**: On an empty MIDI slot in
  Steps, press a step ON (creates clip + note in one undo group). Press
  REVERSE once. Expected: the whole action is undone (note and clip/creation
  as Live's undo group resolves); pads refresh; no partial leftover.
- [ ] **T3 — REVERSE undo of existing-clip step ON/OFF**: Add a step to an
  existing clip, then REVERSE; then remove a step and REVERSE. Expected: one
  undo reverses each toggle as a unit (chord tones together); clip returns to
  previous note state.
- [ ] **T4 — REVERSE undo of held-step edits**: Edit a held step with one
  encoder tick, release, and REVERSE. Expected: that tick is one undo group;
  repeat with multiple ticks to confirm each tick is its own group. A clamped
  tick that changes nothing opens no group. Chord Pitch edit transposes all
  tones in one group. For an existing ON step edited while held (P9), the
  toggle-OFF removal and the restoring edit are separate undo groups; the
  restore with the edited parameter is one group, and REVERSE undoes that
  restore.
- [ ] **T5 — Invalid edits open no undo group**: Toggle a step in an audio
  clip slot, turn encoder with no held target, press pad with no selection,
  or trigger a failed edit where possible. Expected: no partial undo group,
  status/log message; no crash.
- [ ] **T6 — Track change resets state (Steps + Select)**: In Steps mode
  with bank 2 selected, a held step and a pending transient/playhead, change
  selected track (Drum → Melodic → audio/empty → back). Expected: mode
  recomputed, default selection chosen, context device resolved with bank 1
  for a new context (or its remembered bank when returning) and value scaling
  re-engaged, held step cleared, playhead/transient cleared, pads/
  display/button LEDs (including SYNC) refreshed; Record is off if it was
  active in Select before the track change, with previous quantization
  restored; audio/empty enters safe None mode.
- [ ] **T7 — Track type change re-evaluates mode**: Load/remove a Drum Rack
  on the selected MIDI track (or remove its instrument) while F1Main is
  loaded. Expected: within the next refresh/fallback poll, mode and pads update
  appropriately (Drum↔Melodic↔None); no crash or stale pad colours.
- [ ] **T8 — Clip-slot change on same track**: In Steps on a MIDI track,
  change the selected clip slot (e.g. different scene's slot) while a step
  is held and bank 2 is selected. Expected: Steps grid refreshes for the new
  slot, held step clears, active selection/bank stay on the track; if
  recording, Record stops and quantization restores. If selected slot
  switching does not refresh, check Log.txt for the clip-slot observer
  warning and use section 12/X9 / setup guide section 9 item 5.
- [ ] **T9 — Scale/root change resets Melodic picker**: Change Live's global
  scale/root on Track B. Expected: picker follows new scale, octave resets to
  3, default selection returns to degree 1/scale root; no crash on short
  scales.

## 11. Playback feedback: playhead, current-step display, LEDs

- [ ] **F1 — Playhead highlight**: On a MIDI track with a non-empty MIDI
  clip in the selected slot, enter Steps, start the selected clip playing and
  start the transport (SYNC or Live). Expected: the current step pad shows the
  yellow playhead colour and moves across pads 1–16 in top-left → bottom-right reading order at
  1/16-note speed; wrap repeats every 4 beats; the 7-segment display does not
  count steps.
- [ ] **F2 — Playhead precedence**: While playhead passes, set some steps ON
  for the active selection and have other-notes/empty steps too. Expected:
  playhead colour overrides bright-green ON, dim blue-grey other-notes, and
  off; pads return to their normal colour after the playhead passes. Holding
  a step while the playhead is on that same pad shows cyan (held) and returns
  to playhead colour on release. Same in Drum, Melodic Notes, and Chords
  Steps.
- [ ] **F3 — Playhead requires playing selected MIDI clip**: Stop transport
  or stop the clip; select an empty slot, audio clip, audio track, or empty
  track while transport keeps playing. Expected: no stale playhead highlight;
  audio/empty/no-clip selection shows no playhead; the display does not run
  steps. Select the playing clip again to restore highlight promptly (within
  ~20 ms poll). In Select mode, confirm no playhead colour is ever shown.
- [ ] **F4 — Transient display behaviour**: While playing, trigger transients
  (e.g. press SIZE, QUANT, S2, turn encoder for selection/octave, press
  S3/S4, edit held step). Expected: transient value appears immediately for
  ~2.0 s, latest value wins and restarts the timer; while a button/pad is held
  the value stays until release, then settles to context; otherwise after
  expiry the display keeps
  that last value; the display never shows a running step count. When
  stopped, the last shown value remains (display never sends a blanking
  value).
- [ ] **F5 — Display conventions/hardware values**: Confirm numeric display
  matches setup guide §7.6: 0–99 literal, 100–127 as `00`–`27` + top-left
  dot; no letters; bank numbers intended `01`–`NN` (script sends 1–NN);
  display CC 43 output works. Record any mismatch (setup guide §9 item 1/5).
- [ ] **F6 — Button LEDs**: Confirm BROWSE bright in Steps/off in Select;
  TYPE off in Notes, bright in Chords, dim in the Scale/Key overlay
  (retained on entering Steps); S1 bright when the active chord formula
  includes a seventh/extended harmony, off otherwise; CAPTURE bright while
  recording/off; SYNC bright while playing/off, following external
  transport. S2/S3/S4/QUANT/REVERSE/SIZE/encoder push LEDs are sent OFF (0)
  when configured For MIDI In.
- [ ] **F7 — Pad palette/colour mapping (pending hardware confirmation)**:
  Confirm `Color Mode = Indexed`, `LED On = For MIDI In`, then observe every
  semantic state: active bright green, tonic/root inactive not in clip
  bright warm yellow, tonic/root present in clip dim warm yellow, non-tonic
  presence dim green, non-tonic valid dim blue, Steps other-notes dim
  blue-grey, held cyan, playhead colour distinct from held/on, empty off.
  Record the actual raw CC values/colours observed for each semantic and
  compare with setup guide §7.4; if different, update
  `F1Main/feedback.py` (`PAD_COLOUR_MIDI_VALUES`) and the docs table.

## 12. Error states and troubleshooting verification

- [ ] **X1 — Audio clip slot**: Select Track C with an audio clip in the
  selected slot, press BROWSE to enter Steps and/or press a step pad.
  Expected: pads off/no edits; status/log
  `F1Main: selected clip is an audio clip; Steps mode edits are disabled`;
  no crash. If a non-MIDI/unsupported clip can be produced, verify
  `NON_MIDI_CLIP_MESSAGE` similarly.
- [ ] **X2 — Audio/empty track**: Select Track C or Track D and use pads,
  encoder, buttons, CAPTURE, step toggles. Expected: safe no-ops where
  applicable with `NO_TRACK_MODE_MESSAGE`; no notes, no crashes, no recorded
  notes; selection/display remain stable.
- [ ] **X3 — Missing bridge (load-time)**: Disable/remove the `F1Bridge`
  row, then reload `F1Main` (toggle its row off/on or restart Live). Expected:
  load succeeds; status/log `F1Main: F1Bridge control surface not found; pad
  audition will be silent`; pad selection/display/colours still work but no
  sound and no `F1Bridge note on` lines; Steps toggles still create/remove
  notes with no audition; encoder push silent; CAPTURE toggles but records no
  notes. Re-enable `F1Bridge` row (and reload if needed): notes sound again.
- [ ] **X4 — Missing helper / routing**: Keep `F1Bridge` loaded, but stop or
  rename `F1Bridge/f1bridge-midi-helper` (then reload F1Bridge), or disable
  Input `IAC Driver (from_python)` Track in Live Preferences, or take
  `from_python` offline in Audio MIDI Setup. Expected: log shows
  `helper init failed` / `helper output unavailable` (or `F1Bridge` notes
  emitted but target track receives nothing/no sound); no script crash.
  Restoring the helper (`bash F1Bridge/build_helper.sh` and reload) and
  Input from_python Track fixes sound and recording.
- [ ] **X5 — Missing context device/invalid device state**: On Track A
  active pad with no chain/device, or Track B with no blue-hand device
  selected, move K1–K4/F1–F4 or use CAPTURE+encoder. Expected:
  `NO_CONTEXT_DEVICE` status/log; no parameter writes; no crash; CAPTURE
  release after the failed bank gesture does not toggle recording.
- [ ] **X6 — TYPE/S1/S2/CAPTURE misuse**: Tap or hold TYPE in Drum/Steps,
  S1/S2 outside Melodic Chords Select, CAPTURE in Steps. Expected:
  respective status/log messages (`TYPE_UNAVAILABLE_MESSAGE`,
  `MODIFIER_UNAVAILABLE_MESSAGE`, `RECORD_STEPS_MODE_MESSAGE`); no state
  changes/unintended edits; no crash.
- [ ] **X7 — Empty/no active selection**: Empty Drum Rack (16 slots, no
  populated pads): encoder cycles empty MIDI notes showing `36`, `37`, ...
  with no notes/audition and pads staying off; empty pad press or encoder
  push on an empty selected pad reports `EMPTY_DRUM_PAD_MESSAGE`;
  `NO_ACTIVE_SELECTION_MESSAGE` only before any selection context exists;
  no crash.
- [ ] **X8 — Log.txt troubleshooting path**: With Log.txt open at the path in
  “How to run”, confirm it records the loaded lines, status messages, and
  `F1Bridge note on/off` lines; confirm error messages also appear in Live's
  status bar via `show_message`. Confirm no Python tracebacks throughout the
  run. Record any failures and the corresponding Log.txt excerpt.
- [ ] **X9 — Clip-slot observer availability**: With the Set stopped and no
  other action, click through different clip slots on the same track and
  check whether the Steps grid refreshes immediately. Search Log.txt for
  `F1Main: could not observe Song.view.highlighted_clip_slot`. Expected: if
  the observer is available, the grid refreshes; if the warning appears,
  record it (slot changes may then need a scene/track refresh or a follow-up
  refresh trigger per setup guide section 9 item 5).

## 13. V2 control framework, Scale/Key overlay, scale banks, and chord formulas (Track B)

These checks exercise the ticket #16 overlay/control ownership, ticket #17
Live scale catalog, three scale banks, overlay encoder cycling, and S3/S4
bank switching, ticket #18 chord formulas with S1/S2, and ticket #19 final
role-based pad colours (warm-yellow tonic/root pads, dim warm yellow tonic
presence, bright green active selection precedence, and the final overlay
root selector palette).

- [ ] **V1 — TYPE tap/hold gesture**: On Track B in Melodic Select, press
  TYPE briefly (<0.5 s) and release. Expected: the picker toggles only on
  release (press alone does not toggle); TYPE LED follows Notes off / Chords
  bright. Press and hold TYPE for at least 0.5 s. Expected: the Scale/Key
  overlay opens once while held, TYPE LED becomes dim, and releasing after
  the hold keeps the overlay open without toggling again.
- [ ] **V2 — Overlay held-audition release**: Hold a valid note or chord pad
  so it auditions through `F1Bridge`, keep it held, and hold TYPE for 0.5 s
  to enter the overlay. Expected: all held notes receive Note Off, no note
  stays stuck, and releasing the pad does not send a second Note Off.
- [ ] **V3 — Overlay root pads, codes, and colours**: In the overlay press
  pads 1–12 in Select order. Expected: pad 1 writes C (root code `1`), pad 2
  C#/Db (`2`), through pad 12 B (`12`); display flashes the root code
  transiently; selected root pad is bright warm yellow (the same root hue as
  tonic pads in Melodic Notes/Chords, and distinct from the Steps playhead
  yellow), all other root pads are dim blue; pads 13–16 are off and pressing
  them changes nothing.
- [ ] **V4 — Overlay same-root no-op**: With an active root already set,
  press its overlay pad again. Expected: the root code flashes, the clip or
  pending root is not rewritten, the picker/active selection is not reset,
  and the overlay stays open.
- [ ] **V5 — Overlay root write resets picker without editing clip notes**:
  Put notes in the selected MIDI clip, move the active selection away from
  degree 1 (and in Chords set S1/S2 voicing if desired), enter the overlay,
  and press a different root pad. Expected: the selected clip's
  `Clip.root_note` updates (or the F1 pending root with no MIDI clip);
  `Song.root_note` and other clips stay unchanged; the overlay stays open;
  Melodic Notes resets to the octave-3 new root and Chords resets to the
  degree-1 chord with retained formula/inversion; pad colours and presence
  hints update; every existing clip note keeps its exact
  pitch/start/duration.
- [ ] **V6 — Overlay root write failure (if reproducible)**: Block or fail
  `Clip.root_note` writes (or simulate in a test environment) and press a
  different root pad. Expected: status/log
  `F1Main: failed to set clip root note`; clip/Live and F1 root/selection
  state stay unchanged; overlay stays open for retry; no clip notes change.
- [ ] **V7 — Overlay modality: blocked controls**: With the overlay open,
  press BROWSE, SIZE, S1, S2, and encoder push, and press pads 13–16.
  Expected: each blocked button reports
  `F1Main: Scale/Key overlay is active; tap TYPE to exit`, changes no
  page/step/parameter/selection/voicing state, and opens no clip edits; pads
  13–16 are inert.
- [ ] **V8 — Overlay live controls**: With the overlay open, use SYNC,
  CAPTURE, QUANT, REVERSE, knobs K1–K4, and faders F1–F4. Expected: all
  remain live and the overlay stays open. Confirm plain S3/S4 and encoder turn
  change scale banks/scales as in V12–V13 below, with no device-bank change
  or normal selection scroll and no MIDI note output. Separately, hold
  CAPTURE + turn encoder: device bank changes with feedback, overlay scale
  stays unchanged.
- [ ] **V9 — Overlay TYPE exit restores state**: Move the picker selection
  away from degree 1, enter the overlay without changing root, then tap
  TYPE briefly. Expected: overlay closes, previous Notes/Chords picker and
  active selection return, TYPE LED returns to Notes off / Chords bright.
  Holding TYPE in the overlay does nothing.
- [ ] **V10 — External root/scale change while overlay open**: With the
  overlay open on a MIDI clip, change the selected clip's root note
  externally (or via a test harness) and trigger refresh or wait for the
  ~50 ms playback poll, which must also detect the change without Song scale
  listeners. Expected: the overlay stays open, the new root pad is bright
  warm yellow, other root pads dim blue, and the picker resets to degree 1 at
  the new root. Then change the selected clip's scale externally (or select a
  different clip with its own scale) and refresh or wait for the poll.
  Expected: the overlay stays open, its current bank follows the newly active
  scale, and the next encoder/S3/S4 action renders the synchronized state.
  Changing the global `Song` scale alone does not rewrite the F1 working or
  clip scale.
- [ ] **V11 — Overlay scale entry code**: On Track B in Melodic Select,
  enter the Scale/Key overlay. Expected: the display flashes the active
  scale's 1-based global catalog index code (Major = `1`, Minor = `2`,
  Dorian = `3`, … Chromatic = `16` when the curated entries are present; see
  `docs/control-framework.md` section 7.2; Other scales start at `17`).
- [ ] **V12 — Encoder cycles scales within bank with wrap**: With the
  overlay open on Major (Main bank), turn the encoder clockwise. Expected:
  the selected clip's `Clip.scale_name` changes to Minor (or, with an empty
  slot selected, the F1 pending scale changes) and `Clip.scale_intervals`
  matches Minor when a clip is selected; `Song.scale_name` stays unchanged;
  display shows `2`, overlay stays open, and Melodic Notes/Chords reset to
  the octave-3 root/degree-1 default selection while retaining
  formula/inversion state and existing clip pitches. Turn counter-clockwise
  past Major. Expected: it wraps to Melodic Minor (code `9`) within Main and
  never visits Penta/Other scales until changed by S3/S4.
- [ ] **V13 — S3/S4 bank switching, wrap, and empty-bank skipping**: With
  the overlay open in Main, press S4 then S3. Expected: S4 switches to the
  Pentatonic/Blues/Symmetric bank and selects its first available scale
  (Major Pentatonic = `10` when present), S3 returns to Main and selects
  Major (`1`); display shows the newly selected scale's global index code
  each time; the selected clip/pending scale updates; `Song.scale_name`
  stays unchanged; overlay stays open. Verify bank cycling wraps across Other
  and skips an empty bank when the current Live catalog has no scales in one
  bank. Confirm device parameter bank does not change during overlay S3/S4.
- [ ] **V14 — Same-scale no-op and scale write failure**: With the overlay
  open on the active scale, cycle the encoder or switch banks until the
  active scale is selected again (or use a single-scale bank). Expected: its
  code flashes, the clip/pending scale is not rewritten, and the picker
  window/active selection are not reset. If a clip scale write failure can
  be simulated, select a different scale. Expected: status/log
  `F1Main: failed to set clip scale name`, clip/Live and F1 scale state
  remain unchanged, no attempted code is shown, the overlay stays open, and
  retry works after the failure clears.
- [ ] **V15 — Unknown active scale and fallback catalog**: Set Live's scale
  externally to a valid scale name not in `get_all_scales_ordered()` (or
  exercise with a test/fake catalog) with valid intervals, then enter the
  overlay. Expected: the active scale appears in the Other bank sorted by
  name and has a scale code; encoder cycling includes it. If the scale
  catalog API is unavailable/fails, confirm the script still loads and the
  fallback Main/Penta/Chromatic banks allow root selection, scale cycling,
  and chord/tone operation.

- [ ] **V16 — Scale-bound formula cycle and S1 LED**: In Melodic Chords
  Select on a non-Chromatic scale (e.g. Major), press S1 repeatedly from the
  default Triad. Expected: display flashes formula indices `1`–`8` with
  wrap `8` → `1`; active degree-1 chord notes match the scale-bound offsets
  in setup guide §8.4; S1 LED is bright for Seventh (`2`), Ninth (`3`), and
  1-4-7 (`7`) and off for Triad, Sus4, Fifth, Third, and Octave; audition
  and presence hints follow the selected formula.
- [ ] **V17 — Chromatic formula cycle and S1 LED**: Switch the active scale
  to Chromatic (e.g. via the Scale/Key overlay) while retaining a
  scale-bound formula selection, then enter Melodic Chords Select. On Live
  12.4, which has no settable global Chromatic scale, selecting the
  synthesized Chromatic keeps it as an F1-local 12-tone mode: overlay stays
  open, display shows its catalog code, Live's global scale remains
  unchanged (log notes the local mode); selecting a Live scale or changing
  Live's scale externally exits local mode. Expected:
  Chromatic starts at its own retained index (default `1` Major with notes
  `0, 4, 7` semitones above the root, independent of the scale-bound
  selection). Press S1 through all 15 formulas with wrap `15` → `1`; verify
  display indices `1`–`15` and voicings against the Chromatic table in setup
  guide §8.4; S1 LED is bright for Major 7, Minor 7, Dominant 7, Dominant 9,
  Minor 7b5, Diminished 7, and Quartal and off otherwise. On Live 12.4,
  selecting Chromatic leaves the clip/Live raw scale unchanged and keeps the
  local mode while that clip is selected; selecting another clip exits local
  mode and adopts that clip's scale.
- [ ] **V18 — Formula/inversion retention and reload defaults**: Choose a
  non-default scale-bound formula (e.g. Ninth) and a Chromatic formula
  (e.g. Minor 7), and set S2 to 1st inversion. Expected: toggling TYPE
  Notes/Chords, changing tracks/clips, changing root/scale (including
  between scale-bound and Chromatic), and external refreshes restore the
  target family's retained formula index and the shared inversion; existing
  clip notes keep their exact pitches. Reloading `F1Main` resets both
  families to their defaults (scale-bound Triad, Chromatic Major) and
  inversion to root.
- [ ] **V19 — Voicing, presence, Steps, and unavailable pads**: In Chords
  Select verify all 16 pads are 16 consecutive scale-degree chord roots
  across octaves (short scales repeat their degree cycle); with high-octave
  or long formulas, out-of-range pads are off and pressing one reports
  `F1Main: no active selection` without audition or selection change. Change
  formula/inversion and verify the active pad stays on the same index when
  valid, falls back to pad `1` when valid, otherwise clears; verify
  inversions 1/2 raise the lowest tone(s), resolve collisions, and fall back
  to root position when raised tones would exceed MIDI 127. Put the complete
  current voicing at a step anywhere in the clip and confirm that a
  non-tonic degree's pad shows the dim green presence hint only for complete
  voicings, while a tonic chord-root pad (degree 1 across octaves) shows dim
  warm yellow when its complete current voicing is present and bright warm
  yellow when absent (inactive); enter Steps and confirm ON/OFF adds/removes
  exactly the current formula/inversion tones, leaves existing clip notes
  untouched, and shows old voicings as dim blue-grey other notes.
- [ ] **V20 — S1/S2 context and overlay blocking with formulas**: With S1
  and S2 in both Chords Select and the Scale/Key overlay, press S1/S2 in
  Drum Select, Melodic Notes Select, Steps mode, and with the overlay open.
  Expected: outside Chords Select they report
  `F1Main: S1/S2 require Melodic Chords Select mode`; in the overlay they
  report `F1Main: Scale/Key overlay is active; tap TYPE to exit`; formula
  and inversion state do not change in either case, and S1 LED continues to
  reflect the retained formula state.
- [ ] **V21 — Melodic Notes scale-role colours and brightness**: On Track B
  in Melodic Notes Select with Major scale/root C, confirm active pad 1
  (root) is bright green; inactive root pads are dim warm yellow, third pads
  dim cyan, fifth pads dim fuchsia, seventh pads dim violet, other in-scale pads
  dim blue, out-of-range pads off. Put root, third, fifth, and seventh notes
  in the selected clip: those role pads become bright (warm yellow, cyan,
  fuchsia, violet); non-role clip note stays dim green; active selection remains
  bright green over any role/presence. Change root/scale: roles recompute
  (major/minor/modes, pentatonic/blues, whole tone, diminished, Chromatic as
  documented in `scale-role-highlighting.md`); short/exotic scales highlight
  only roles present in the scale.
- [ ] **V22 — Melodic Chords scale-role colours and voicing-aware
  brightness**: On Track B in Melodic Chords Select with Major/C, confirm
  chord-root pads show role colours dim when the complete current voicing is
  absent: root warm yellow, third cyan, fifth fuchsia, seventh violet; non-role
  pads dim blue; unavailable pads off. Put complete chords at steps (e.g.
  degree 2 triad, degree 3 triad, degree 1 triad): matching pads become dim
  green (non-role) or bright role colour (role pads). Change S1 formula/S2
  inversion: role brightness and non-role presence follow the new complete
  voicing; partial chords do not brighten. Active selection stays bright
  green. Verify pentatonic/blues/whole-tone/diminished/Chromatic role patterns
  against the research note.
- [ ] **V23 — Overlay, Drum, and Steps colour regression**: Open the Scale/Key
  overlay and confirm selected root pad bright warm yellow (`BRIGHT_WARM_YELLOW`),
  other root pads 1-12 dim blue, pads 13-16 off. On Track A (Drum) confirm
  populated active pad bright green, populated clip-present pads dim green,
  populated other pads dim blue, empty rack pads off, and no warm-yellow
  tonic colour appears. Enter Steps on Drum/Melodic Notes/Chords and confirm
  precedence held pad cyan > playhead yellow > active-selection ON step
  bright green > other/partial step notes dim blue-grey > empty step off; no
  warm-yellow tonic colour leaks into Steps.
- [ ] **V24 — Numeric display code transients**: Verify all code tables
  against [control-framework.md](control-framework.md) section 7: entering
  the overlay / cycling scales / switching banks flashes the 1-based global
  scale catalog index `1`–`NN` (Main 1–9, Penta/Sym 10–16, Other from 17
  when curated entries are present); pressing overlay root pads flashes root
  codes `1`–`12`; S1 in Chords Select flashes formula index `1`–`8`
  (scale-bound) or `1`–`15` (Chromatic); S2 flashes `1`, `2`, `0` and `0`
  again after wrapping. Confirm each transient lasts ~2.0 s, latest value
  wins and restarts the timer, the last value remains after expiry, the
  display does not count running steps, and failed/blocked controls show
  status-bar/log messages instead of numeric error codes. Confirm selecting
  the already-active root or scale still flashes its code without rewriting
  Live or resetting selection.
- [ ] **V25 — V1 no-regression smoke on the final build**: Re-run the V1
  checks in sections 0–12 after the V2 work and confirm no regressions or
  Log.txt tracebacks: load/log/template/MIDI mode; Drum/Melodic/None mode
  detection and track switching; Select pad audition via bridge and encoder
  push; Steps silent toggle ON/OFF, empty-slot clip creation (one undo
  group), existing-clip first-bar editing, held-step editing for
  Velocity/Gate/Pitch/Nudge including ON-step restore; playhead highlight and
  held-cyan precedence; encoder scroll/clamp; device context, banks,
  value scaling, and display values; CAPTURE record/overdub/quantization
  restore and QUANT cycle; SYNC,
  REVERSE undo grouping, state resets on track/clip/scale changes; transient
  display keeping its last value while idle; and all listed status/error
  messages including missing bridge/IAC routing.

- [ ] **V26 — Per-clip scale/pending inheritance and status bar**: Select a
  bass clip in C Minor, then select an empty clip slot on another MIDI track
  and create a clip (via F1 Steps or Live UI). Expected: the new clip receives
  root C / C Minor before notes are generated; global `Song.scale_name` remains
  unchanged; an existing clip with notes selected later keeps its own scale and
  notes. While working, confirm Live's status bar shows `F1: ...` info messages
  for overlay entry/root/scale changes, picker changes, chord formula and
  inversion, selected note/chord, clip/pending scale, and new-clip
  inheritance; errors/blocked controls (`F1Main: ...`) override the info
  message for that action.

## 14. Pending hardware/LOM confirmation record

Record findings from the Live 12.1.11 run here and adjust code/docs per
setup guide §9:

| Check | Observed on hardware/Live 12.1.11 | Action needed |
|---|---|---|
| Encoder turn CC 42 relative values/direction | | |
| Display CC 43 assignment and formatting (100–127 dot, bank digits) | | |
| Pad Indexed palette/dim-bit raw values per semantic colour | | |
| Empty-slot CAPTURE clip creation (`fire(record_length=4.0)` vs fallback) | | |
| Existing-clip CAPTURE overdub behavior | | |
| `RecordingQuantization` enum member names / set-restore | | |
| `highlighted_clip_slot` observer availability / slot-change refresh | | |
| V2 TYPE hold timing (~0.5 s) and button-release CC forwarding | | |
| V2 overlay root pad map/colours/codes and `Song.root_note` write/readback | | |
| V2 `Song.get_all_scales_ordered()` availability/return shape and fallback catalog | | |
| V2 scale bank ordering, global index codes, encoder wrap, S3/S4 bank switching | | |
| V2 `Song.scale_name` write/readback and external scale refresh while overlay open | | |
| V2 chord formula cycles/display indices/S1 LED in both families, S2 inversion | | |
| V2 formula/inversion retention across TYPE/track/clip/root/scale and reload defaults | | |
| V2 chord voicing bounds/inversion fallback, presence hints, Steps matching, unavailable pads | | |
| V2 final role-based Melodic Notes/Chords pad colours, tonic bright/dim warm yellow, active precedence, overlay root selector, and Drum/Steps colour regression | | |
| V2 numeric display code tables/transients (root 1–12, scale index, formula 1–8/1–15, inversion 0–2) match hardware and docs | | |
| V1 no-regression smoke checks in sections 0–12 | | |
| All other checklist failures | | |

Checklist status: **NOT YET RUN on Live 12.1.11 with F1 hardware** (pending
human execution).


## 15. Current post-V2 feature checks

These checks cover behaviour added after the baseline V1/V2 checklist. The
authoritative details are in [current-features.md](current-features.md).

### Context, startup, and device controls

- [ ] Start Live with the Drift/melodic instrument track selected. F1 loads
      without `Script could not be loaded`; log shows
      `F1Main: init context track=... mode=MELODIC` and
      `F1Main loaded controls=76`; Select pads light normally.
- [ ] Select a Drum Rack track, then double-click an empty slot on a Drift or
      Instrument Rack track. F1 switches to Melodic context for the new clip;
      no `F1Main: drum pad is empty` message appears.
- [ ] Select a track header while an old clip slot remains highlighted; F1
      follows the selected track. Highlight/select a clip slot on another
      track; F1 follows that slot's track.
- [ ] Select Track 3 with the `Analog Piano` Instrument Rack but do not click
      the device; turn K1-F4/F1-F4. Expected: controls target the rack macros
      with values/status; no `no context device parameter available` message.
      Clicking a specific device (e.g. inner Drift) switches to that device.
- [ ] Confirm device utility parameters (`Device On`/`Device Active`) are
      filtered: K1 starts on the first real parameter; banks switch with
      CAPTURE + encoder, persist per track+device, and use value scaling with
      parameter values on the display.
- [ ] Melodic Select and Drum Select S3/S4 jump the whole 16-note window
      down/up one octave keeping the same pad position; overlay S3/S4 still
      switch scale banks.

### Per-clip scale and status feedback

- [ ] Selecting clips with different root/scale adopts each clip's scale;
      global Song root/scale never changes.
- [ ] New empty clip slot inherits pending root/scale before notes are added;
      existing MIDI clips are not overwritten.
- [ ] Chromatic local-mode status/message appears when Live rejects clip
      scale write; exiting on clip/scale change works.
- [ ] `F1: ...` informational messages appear in the status bar for overlay,
      root/scale, picker, formula, octave, selection, SIZE, gate sub-step,
      step clear, and page copy.

### Steps pages, loop length, and auto-follow

- [ ] BROWSE enters Steps mode; with no clip playing all S1-S4 LEDs are off.
      When the selected clip plays, only the S button for the playhead's page
      is bright; the selected page is not separately lit by an S LED.
- [ ] Press/hold S1-S4: the pressed S button lights while held and turns off
      (or returns to the running-page state) on release. Hold S1 + encoder for
      loop length: S1 stays lit while held even as the encoder turns, then off
      on release.
- [ ] Tap S1-S4 selects pages 1-4; display shows the selected page number
      1-4 and page selection persists across BROWSE, track changes, and clip
      selection. A manual page tap turns auto-follow OFF.
- [ ] Hold S1 + encoder changes loop length 16/32/48/64, clamps, does not wrap,
      stays on selected page; display shows length; status shows
      `S1 + Encoder Push copies ...` hint when pages are extendable.
- [ ] All four S buttons toggle auto-follow ON/OFF; auto-follow follows only
      page transitions; manual page tap disables it.
- [ ] Steps playhead is global step 1-64 wrapping at loop length; display never
      counts running steps. Out-of-loop steps remain editable/stored dim
      blue-grey with no playhead.

### Step event editing, clearing, and undo

- [ ] Melodic/Chords: place notes/chord on steps; hold an occupied step and
      edit Velocity/Gate/Pitch/Nudge with encoder or S1-S4. Notes edit in place
      while held; releasing after an edit keeps them; `REVERSE` undoes one edit
      action and restores original event.
- [ ] Tap an occupied Melodic/Chords step and release without touching another
      control: clears the whole step event with
      `F1: Step N cleared — REVERSE to restore`; one `REVERSE` restores exact
      notes (pitch/chord, velocity, gate/slide, nudge).
- [ ] Press an occupied step, press SIZE or another control, then release:
      step is not cleared.
- [ ] Drum Steps: layer two different hits on one step. Holding/editing and
      tap-release clear affect only the active drum voice; the other hit
      remains. Pressing the step while active hit absent layers it.
- [ ] Pitch edit/follow: repitch held step (SIZE=Pitch) and release; pad stays
      lit, active selection follows new pitch/chord root, Select mode shows new
      note/chord. Out-of-scale event reports pitch unavailable and keeps notes.
- [ ] Failed update or external note change while held keeps the event; clip/
      track change while held keeps original notes.

### SIZE defaults and presets

- [ ] Drum track starts with SIZE = Velocity (code 1); Melodic Notes/Chords
      starts with SIZE = Pitch (code 3); status message shows parameter label.
- [ ] Switching between Drum and Melodic track types resets the default;
      switching between same-type tracks preserves current armed parameter.
- [ ] Presets match the table in current-features.md (Velocity 32/64/96/127,
      Gate 1/2/4/Slide or 16, Pitch -2/-1/+1/+2 octaves, Ratchet 1/2/3/4,
      Nudge 0/33/66/99).
- [ ] SIZE cycles include Ratchet (code 5) between Gate/Pitch and Nudge in
      both Drum and Melodic modes; status labels match.

### Ratchet

- [ ] Hold a step with SIZE=Ratchet: encoder/presets 1-4; display count;
      status `F1: Ratchet off` for 1 and `F1: Ratchet 2x/3x/4x`. While held,
      Live clip notes remain unchanged; on release one undo group replaces the
      event notes (or `REVERSE` restores it). Drum repeats only the active
      hit; Chords repeats all chord tones together.
- [ ] Ratchet 2 on a note at step 1 produces two hits inside the 1/16 step;
      Nudge shifts both within the first ratchet slot and reads back the same
      percentage; Gate divided by count reads back the same Gate (Gate/Slide
      above 1 step caps to 1 step while ratcheted).
- [ ] Ambiguous/manual multiple same-pitch notes not matching evenly spaced
      ratchet starts read as Ratchet 1. Page copy and duplicate preserve
      every ratchet copy and other note fields; ratchet commit failure keeps
      the original notes.
- [ ] Velocity on ratcheted steps: create a 4-hit ratchet from a Velocity 100
      note; hits ramp `100,83,67,50`. Hold the step with SIZE=Velocity; display
      reads 100 (first-hit base); S2 preset 64 sets base and ramps
      `64,53,43,32`; encoder ±1 changes base and rescales ramp; release commits
      velocities. Changing Ratchet 4->2 -> `100,50`, 2->1 -> `100`; a 2-hit
      ratchet ramps `100,50`; a 3-hit ramps `100,75,50`. Non-ratcheted steps
      keep flat velocity; Drum affects only active hit; undo, rollback, page
      copy and duplicate preserve per-hit velocities.

### Gate sub-steps and Slide

- [ ] SIZE=Gate, hold a step, encoder down from 1 step: 75 (3/4 step, 0.1875
      beat) -> 50 (1/32, 0.125 beat) -> 25 (1/64, 0.0625 beat) -> clamps at 25.
- [ ] Encoder up from 25 -> 50 -> 75 -> 1 step -> 2 ... 16 -> Slide in Melodic
      Notes; Chords/Drum clamp at 16 and S4 gives 16 steps.
- [ ] Displays show codes 75, 50, 25 (or 1-16 whole steps or 27+dot for Slide);
      status shows `Gate 3/4 step`, `Gate 1/32`, `Gate 1/64`, `Gate Slide`.
- [ ] Audibly short 25/50/75 triggers work; existing 1/32, 1/64, 3/4-step notes
      map back to codes when edited. S1-S4 Gate presets remain unchanged.
- [ ] Slide overlaps next step for consistent TB-303 legato with the rack.
- [ ] Repeated identical pitch/chord on steps 1-4: hold step 2 and turn Gate
      clockwise through 2..16 and Slide 127. While held, the Live clip notes
      remain unchanged (no progressive deletion). On release, one update is
      written for the final value; Live may remove the conflicting later
      same-pitch note(s) at commit, while step 1 remains. One `REVERSE`
      restores the clip state for the held gesture.
- [ ] Multi-turn gate/velocity/pitch/nudge edits while one pad is held commit
      once on release as one undo group; empty-step hold creates the clip and
      final notes only on release. Context/track/clip change while held leaves
      the clip untouched.

### Page copy

- [ ] Extend 16 -> 32 with S1+encoder; page 2 stays empty until copy. Hold S1 +
      encoder push; page 2 becomes a copy of page 1 with full note properties;
      status shows `Copied P1 into P2`; S1 release does not jump page.
- [ ] Extend 16 -> 48 and copy: P1 copied into P2 and P3. Extend 32 -> 64 and
      copy: P1->P3, P2->P4. Extend 48 -> 64: P1->P4.
- [ ] Multiple extensions before copy (`16->32->48`) fill P2 and P3 from P1.
      After copy, extend again and copy uses the new length baseline.
- [ ] Pending copy survives switching clips; status hint appears when returning
      to a pending clip in Steps mode.
- [ ] Target pages with existing notes are replaced; overlapping notes from an
      earlier page are preserved; one `REVERSE` restores replaced target notes
      and pending copy state.
- [ ] Empty overall source pages: copy does nothing, target notes remain,
      status says source pages empty. Mixed source pages: empty source page
      clears mapped target page.
- [ ] Shrinking before copy keeps pending while above baseline; shrinking to or
      below baseline clears pending; no pending shows no-extended-pages message.
- [ ] Copy is refused while a step pad or another S button is held; refused
      while selected clip slot is recording; failure reports error and keeps
      pending. Confirm pending memory is lost after script/Live restart as
      documented.

### TB-303 Acid Rack

- [ ] Load `TB-303 Acid Rack.adg` from User Library Instrument Racks; Drift
      loads inside Instrument Rack with expected acid sound.
- [ ] Select rack header; F1 K1-K4/F1-F4 control macros 1-8: Cutoff,
      Resonance, Env Mod, Filter Decay, Accent, Glide, Drive, Volume.
- [ ] Confirm macros 9-16 (Shape, Noise, Drift, HP, Release, Res Mod, Tracking,
      Attack) exist in Live rack UI.
- [ ] Verify Slide Gate from Melodic Notes produces audible glide/overlap with
      adjacent notes.

### Regression

- [ ] Existing V1/V2 flows in sections 0-14 still pass: audition, Select/Steps,
      recording/quantization, transport, overlay, scale banks, formulas,
      inversion, palette/display. Run full headless suite separately:
      `PYTHONDONTWRITEBYTECODE=1 python3.11 -m unittest discover -s tests`.

## 16. Shift page (current post-V2 feature)

### Template, page entry, and feedback isolation

- [ ] `F1Main_Sequencer` template page swap matches setup.md section 7.7:
      Controller Editor **Basic page** (startup) carries session CC 44–81
      (knobs 44–47, faders 48–51, pads top-left→bottom-right 52–67, top
      buttons 68–74, S1–S4 75–78, turn 79, push 80, display 81, channel 13);
      **Shift page** carries step/select CC 2–43 (display 43). Both pages'
      16 pads (48 LED units each) must be Color Mode = Indexed.
- [ ] On project/script load, before touching any control, the native 4×4
      session highlight and clip pad colors already show on the F1's Basic
      (session) page. Pressing SHIFT switches to the step sequencer page; using
      any step-page control (including the encoder) renders Basic step feedback
      and keeps the native 4×4 session highlight visible. Switching back to the
      session page shows the red session box immediately (no need to launch a
      clip or turn the encoder first), and session pad colors/controls resume.
- [ ] Shift page first event does not corrupt/alter Basic Select/Steps state.
- [ ] No Shift CC collides with Basic input/feedback (Basic pads 20–35, knobs
      2–5, faders 6–9, buttons 12–18/37–43 unaffected).

### Modes and Session Window navigation

- [ ] Default Shift mode is Session mode: Clip Grid pads + Mixer K/F; BROWSE LED
      dim, TYPE LED off. BROWSE tap opens Track/Device mode (Track Controls +
      Device Controls; both LEDs bright). TYPE tap overrides K/F independently
      (TYPE off in Mixer, bright in Device Controls). SIZE LED lights while
      held and turns off on release (both tap and SIZE+encoder).
- [ ] Plain encoder turn moves session window one track at a time left/right
      and clamps at first/last track page; display/status show new window.
- [ ] Hold BROWSE + encoder moves one scene row up/down and clamps at first/
      last scene page; releasing BROWSE does not toggle the pad layer.
- [ ] Session highlight box moves with the window and matches visible tracks/
      scenes; return tracks/master excluded; small sets clamp safely.
- [ ] Window offsets persist while switching Basic↔Shift; shrinking track or
      scene count clamps offsets and hides highlight if no tracks/scenes.

### Clip Grid launching and colors

- [ ] Press a Clip Pad with a MIDI clip: it launches from the beginning; press
      same pad again: it relaunches from the beginning (never toggles stop;
      verify under 1-bar launch quantization and with a free-running clip).
- [ ] Press another clip on the same track: Live replacement behavior starts
      new clip. Audio clips launch too.
- [ ] Press an empty Clip Pad on a MIDI track while another clip is playing
      on that track: expected an empty 1-bar (4-beat) MIDI clip is created in
      the slot, it is not launched/playing, the original playing clip keeps
      playing, status shows `F1: Created 1-bar clip`, and the new slot becomes
      the highlighted Select/Steps target (switch to step page; Steps grid is
      ready for the new empty clip and a first step press edits it). Pressing
      that slot's pad again now launches it. Empty slots on a non-MIDI track
      report `F1Main: failed to create a clip in the selected clip slot`; missing window
      cells report `F1: no clip slot at this position`.
- [ ] Scene launch: hold `BROWSE` and press any Clip Pad in a row → launches
      that scene across all regular tracks (including tracks outside the
      visible 4-lane window), always launch/relaunch; display shows 1-based
      scene index; status `F1: Launched scene N — Name`; Basic selected
      track/highlighted clip unchanged; releasing BROWSE does not toggle layer.
      Missing scene reports `F1: no scene at this position`; failure reports
      `F1Main: failed to launch scene`.
- [ ] Duplicate clip: hold `CAPTURE` and press a populated Clip Pad → copies
      clip into first empty same-track slot scanning forward with wrap;
      copy stopped, notes/loop/color preserved, new slot targeted/highlighted,
      source/playing clip unchanged, display shows target scene, status
      `F1: Duplicated clip — Track 1 / Scene 2 → Scene 3 — Name`; Basic
      REVERSE undoes. No empty slot, empty source, and recording/queued-to-
      record source refuse with statuses; releasing CAPTURE does not toggle
      record even on failure.
- [ ] Delete clip: hold `REVERSE` and press a populated Clip Pad → deletes clip
      in one undo group; status `F1: Deleted clip — Track 1 / Scene 2 — Name`;
      Basic target context refreshes (empty slot stays highlighted empty);
      playing clip stops; Basic REVERSE undoes. Empty/recording/queued sources
      refuse; releasing REVERSE does not toggle detail view.
- [ ] Modifier safety: holding multiple clip modifiers or using them in Track
      Controls is a safe no-op with status; consumed modifiers still suppress
      release toggle. Plain Shift REVERSE tap toggles detail view on release.
- [ ] Clip pads show pad colors: stopped dim clip color, playing bright clip
      color, triggered/queued software-blinks bright color ↔ off synced to the
      song's beat while waiting to launch, recording/triggered recording red
      bright ↔ off blink, empty off; track color fallback and default blue
      fallback. Live external color/play/stop changes refresh on tick.
- [ ] Queue a clip launch under launch quantization (while another clip plays)
      and confirm the queued clip's pad blinks in time with the song's beat
      (bright on the beat / first half, off on the second half) until it starts
      playing, then becomes steady bright. Change the set tempo and verify the
      blink rate follows; with transport stopped the 0.25 s half-period
      fallback applies.
- [ ] Confirm exact Indexed flash/dim values look distinct on hardware; adjust
      palette mapping only if controller Indexed table differs.

### Track Controls layer

- [ ] In Track Controls layer, bottom row toggles Arm (red bright/dim), second
      bottom toggles Solo (blue bright/dim), third bottom toggles Track
      Activator (yellow bright active / dim inactive), top selects track
      (cyan selected / dim blue otherwise).
- [ ] Selecting track updates Live selected track and Device Controls target;
      Session Window offsets do not recenter.
- [ ] External arm/solo/mute/selected changes update pad colors on tick.
- [ ] Missing lanes at window edge are inert with status; failures report
      `F1Main: failed to change track state` / `failed to select track`.

### Device Controls layer and device navigation

- [ ] Device Controls knobs/faders control selected track's blue-hand device
      with Drift curated banks/value scaling/quantized stepping/status display
      identical to Basic. Select a track with a rack/drift and verify feedback.
- [ ] `SIZE`+encoder cycles devices on selected track depth-first including
      devices inside rack chains, wraps, updates Live blue-hand device, status
      shows `F1: Device N/M — Name`; `SIZE` tap shows device/bank without change.
- [ ] `CAPTURE` tap toggles record on release; `CAPTURE`+encoder switches
      parameter bank only in Device Controls layer; in Mixer layer reports
      `F1: Parameter bank requires Device Controls layer` and never toggles
      record. No-device/single-bank/failure statuses are safe.

### Mixer layer

- [ ] F1–F4 control visible track volumes with value scaling (first CC seeds;
      movement converges without jumps; 1:1 after engage), display/status show
      `F1: Track N Volume — value`; changing window tracks re-seeds.
- [ ] Push an F1–F4 volume fader to the physical top: expected display and
      status cap at `108`, the track's normalized volume stops at `108/127`
      (~0.8504) instead of 1.0, and values 108–127 all produce the same capped
      volume with no jump. Moving back below 108 responds normally. Verify
      send knobs (`K1–K4`), lane pan (`S1–S4`+encoder), and Device Controls
      faders are not capped at 108.
- [ ] K1–K4 control selected Send Slot for visible tracks 1–4; `SIZE` tap
      cycles Send A/B/... forward with wrap; display and status show
      `Send slot N/M — Send A` and `F1: Track N Send A — value`.
      `SIZE`+encoder is a no-op in Mixer layer (still cycles devices in
      Device Controls layer).
      Value scaling re-seeds on send slot/track window change; no return tracks
      reports `F1: no sends available`.
- [ ] Hold S1–S4 + encoder adjusts lane pan in every Shift layer: clockwise
      right, counter-clockwise left, clamped 0–127 (center 64), status
      `F1: Track N Pan — value`; release does not stop clips.
- [ ] S1–S4 tap stops lane clip only on release and not when encoder was
      turned; LED bright when lane clip playing/recording/triggered, off
      otherwise; status for no clip/failure.
- [ ] With launch quantization active, tap S1 (or another S button) to stop a
      playing lane clip: the S LED blinks bright ↔ off synced to the song's
      beat while the stop is pending, then turns off when the clip actually
      stops. If the stop is canceled/fails, the LED returns to its steady
      state.
- [ ] `ENCODER_PUSH` stops all clips with status; failure safe.
- [ ] Mixer write failures report `F1Main: failed to set mixer control` /
      `failed to set track pan`.

### Runtime safeguards and display modes

- [ ] Hold a malformed/stuck pad or button state with no input events for 8 s:
      expected release of held notes/inputs and `F1Main: released stale input
      state` status/log; no stuck audition note.
- [ ] Hold `TYPE` then press `ENCODER_PUSH` (on Basic or Shift page): expected
      `F1: Panic — released held controls`, held notes/inputs released, TYPE
      action suppressed; on the session page clips are not stopped.
- [ ] Disconnect/reload during a held Select pad or short audition: expected
      Note Off is sent and no stuck note remains.
- [ ] Verify display after a transient expires: Basic Select shows active
      selection code, Steps shows current page 1-4, Mixer shows selected send
      slot, Device Controls shows bank number; failed parameter write latches
      `91` (and bridge loss after an action latches `90`), then clears on next
      display action.
- [ ] Hold S1 + turn encoder in Mixer for longer than 2 s without releasing:
      display holds the pan value while S1 remains held; on S1 release it
      settles promptly to the selected send slot. Verify the same hold rule on
      other held gestures (BROWSE/SIZE/CAPTURE + encoder, S+encoder loop length,
      held step/pad edit).
- [ ] CAPTURE in Select mode starts recording even if recording quantization
      cannot be applied; failed begins log the exact `F1Main: records: ...`
      stage, and normal begin/stop restores previous quantization and arm state.
- [ ] Verify session-created empty clip under a longer working loop stays
      4 beats / 16 steps; auto-follow does not change step page while a step
      pad is held; selecting another track moves both the highlight and Basic
      clip target to that track's same scene slot.
- [ ] Verify hidden session page pads/S LEDs update while on the step page;
      playhead aligns to shifted loop start; recording released track arm
      state when track was previously unarmed.

### Clip/Device detail view and global buttons

- [ ] Shift-page REVERSE plain tap toggles Live bottom detail view on release:
      hidden with highlighted clip → Clip View; hidden without clip → Device
      View; Clip ↔ Device toggles; REVERSE LED off hidden/dim Clip/bright
      Device; status `F1: Detail view — Clip View/Device View`.
- [ ] Basic page REVERSE still undoes; Shift-page failure reports
      `F1Main: failed to toggle Clip/Device view`.
- [ ] Shift SYNC toggles transport/LED; QUANT cycles quantization and displays
      code on Shift display (CC 81); CAPTURE LED follows session record.
- [ ] Confirm Live's `ClipSlot.fire()` relaunches an already-playing clip from
      its start under launch quantization; if not, adjust backend restart path
      and re-test this item.
