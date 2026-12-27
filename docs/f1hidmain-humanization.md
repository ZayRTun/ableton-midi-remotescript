# F1HidMain Humanization and Settings Menu

Current behaviour of the HID-native `F1HidMain` Humanization feature set:
**Velocity Variation**, **Strum**, **Voicing Tilt**, and the encoder-driven
**Settings Menu**. The legacy `F1Main` package is untouched and does not have
these features. Rationale and decisions are recorded in
[ADR 0001: Baked humanization values](adr/0001-baked-humanization-values.md)
and [ADR 0002: Encoder settings menu](adr/0002-encoder-settings-menu.md);
vocabulary follows the [Glossary](../GLOSSARY.md).

## 1. Summary

- The F1 pads are not velocity sensitive, so humanization varies the velocity
  written into each note and staggers the notes of a **Chords layer** voicing.
- **Velocity Variation** applies a small random velocity offset per note,
  scaled relative to that note's base velocity.
- **Strum** plays a **Chords layer** chord low-to-high with a per-note time
  stagger.
- **Voicing Tilt** dynamically emphasizes a chord's top note (positive) or
  true root pitch (negative) by lowering the other notes, never by boosting
  above the base velocity.
- The three amounts live in the **Settings Menu**, opened by holding `BROWSE`
  0.5 s, and persist in a small JSON file next to the script.
- Setting any amount to its neutral `0` value is that setting's off state;
  the three settings are independent and there is no separate toggle.

## 2. Baked values (ADR 0001)

Humanized velocities are **baked directly into the notes** at write time:

- Keys mode pad presses and encoder-push auditions send the humanized velocity
  to `F1Bridge`; Live records that emitted velocity when the target track is
  armed and CAPTURE recording is active.
- Steps mode step placement and Velocity preset application write the
  humanized velocity into the clip notes themselves.
- Voicing Tilt shapes the deterministic base velocities first; Velocity
  Variation then draws each note's random offset relative to that shaped base.
- There is **no** Live `velocity_deviation` note expression (Live 12 Lite
  always reads it as 0.0) and **no** playback-time velocity scaling.
- Each loop pass replays the same stored values. Manual velocity edits after
  placement are exact and are never re-randomized.
- Keys Strum only staggers the note-ons; note-offs are never delayed. In
  Steps mode Strum bakes low-to-high start-time offsets inside the chord's
  own step cell while the lowest note stays on the step start; note-offs and
  step grid cells are never delayed.

## 3. Settings Menu (ADR 0002)

### Gestures

| Action | Effect |
|---|---|
| Hold `BROWSE` for 0.5 s from Keys mode or Steps mode | Opens the Settings Menu at the first entry (`VEL`). Releasing the hold keeps the menu open. |
| Quick `BROWSE` tap (less than 0.5 s) outside the menu | Normal Keys ↔ Steps toggle, unchanged. |
| Turn the encoder while browsing | Scrolls entries with wrap-around (`VEL` → `STRM` → `TILT`). Resets the entry's code display. |
| Push the encoder while browsing | Enters edit mode on the current entry, showing its live value. |
| Turn the encoder while editing | Changes the pending value by 1 per step, clamped to the entry's range. |
| Push the encoder while editing | Confirms the value, commits it to memory, saves `settings.json`, and returns to browse mode on that entry. |
| Tap `BROWSE` while the menu is open | Exits the menu from browse or edit mode; an unconfirmed edit is discarded and not saved. Returns to the current Keys/Steps view (`KE` or `St`). |

While the menu is open, the pads are ignored and unlit, knobs/faders and
layer-owned buttons (`TYPE`, `SIZE`, `S1`-`S4`) are ignored, and the `BROWSE`
LED is bright. Shared layer-independent jobs (`SYNC`, `QUANT`, `CAPTURE`,
`REVERSE`) stay live, and pressing `SHIFT` opens the layer menu and closes
the Settings Menu.

### Entries

| Entry | Display code | Range | Default | Unit | Neutral / off value |
|---|---|---:|---:|---|---:|
| `VEL` | `VE` | 0–15 | 8 | % | 0 (Velocity Variation off) |
| `STRM` | `Sr` | 0–25 | 12 | ms | 0 (Strum off; chords fire immediately) |
| `TILT` | `tL` | -12…+12 | +6 | — | 0 (Voicing Tilt off) |

Entries are generic declarative data (code, inclusive range, default, step,
unit). Future settings are new entries in the list, not new menu mechanisms.

### Display and status

The F1 display has two 7-segment digits, so the Settings Menu uses them as
follows:

- **Browsing:** opening the menu or scrolling to an entry shows the entry's
  two-character code (`VE`, `Sr`, `tL`) as a normal ~2 s transient. After the
  transient expires, idle refresh ticks alternate the formatted value and the
  code each second (for example `08` then `VE`).
- **Editing:** the display shows the live pending value immediately
  (`08`, `12`, `06`, etc.).
- **Negative TILT:** the left digit shows the minus sign and the right digit
  shows the magnitude's ones digit (`-6` for -6, `-3` for -3). For two-digit
  magnitudes -10…-12 the right dot marks the two-digit form, keeping them
  distinct from -2…-0: `-0.` = -10, `-1.` = -11, `-2.` = -12. Non-negative
  values use the normal zero-padded two-digit display (`06`, `12`).
- **Status messages:** browsing shows `F1: Settings — VEL 8%`,
  `F1: Settings — STRM 12 ms`, `F1: Settings — TILT 6`; editing shows
  `F1: Edit VEL — 8%`, `F1: Edit STRM — 12 ms`, `F1: Edit TILT — -6`.

## 4. Velocity Variation

Each note gets an independent random velocity offset around its base velocity
(`PAD_VELOCITY` 100 for keys/step placement, or the preset/preset-ramp level in
Steps mode):

- The offset is a symmetric discrete triangular distribution centered on zero
  (difference of two uniform draws over `0..limit`).
- The range limit scales relative to the base: `round(base × VEL / 100)`,
  with a floor of ±1 whenever `VEL > 0` so quiet ghosts still vary.
- Final velocities are clamped to the MIDI range 1–127.
- At `VEL 0`, Velocity Variation is off: no random draw is made and each note
  keeps the base velocity produced by any other shaping stage. Single notes
  therefore stay at the fixed base 100 (or the S-preset level); chords still
  apply Voicing Tilt and Strum according to their own settings. Set `VEL 0`,
  `TILT 0`, and `STRM 0` for fully fixed, flat block chords.

Where it applies:

- **Keys mode** pad presses on the **Notes layer**, **Chords layer**, and Drum
  pages; each chord note varies independently.
- Encoder-push auditions in Keys mode and Steps mode.
- **Steps mode** placement of new steps (Melodic Notes/Chords including each
  chord note, and Drum voice retargets) around base 100.
- **Steps mode** Velocity S1–S4 presets (32/64/96/127): each note is humanized
  relative to the preset level, preserving the accent-to-ghost ratio.
  Re-applying the same preset draws fresh random values and commits them.
  Ratcheted steps keep their descending ramp, with each hit humanized around
  its ramp base.
- **Manual edits stay exact:** a velocity set afterwards with the `K1` knob in
  Steps mode is written exactly as dialed with no variation, and unrelated
  step edits (Gate, Pitch, Nudge, Ratchet) preserve baked velocities.

## 5. Voicing Tilt

Voicing Tilt applies to the **Chords layer** (selections that carry a true
root pitch).

- Positive `TILT` (+1…+12): the highest note of the final voicing keeps its
  base velocity; every other note is lowered by the tilt amount and clamped at
  1. This emphasizes the top note for melodic playing.
- Negative `TILT` (-1…-12): the note(s) carrying the chord's true root pitch
  keep the base velocity; every other note is lowered by the magnitude. Root
  matching is by pitch class, so it follows the true root through chord
  inversions and emphasizes doubled roots at the octave together. This gives
  punchy, rooted stabs.
- Single-note selections and unisons (all notes the same pitch) skip tilt
  entirely.
- Tilt never raises a note above its base velocity; lowering clamps at 1.
- `TILT 0` disables shaping. Because tilt only lowers non-target notes, full-
  velocity accents keep their dynamic headroom.

In **Steps mode**, Tilt is applied when placing a new Melodic chord step and
when applying a Velocity `S1`–`S4` preset to a held chord step. The chord's
true root comes from the active Chords selection or from formula/inversion
matching on existing clip notes, so inverted chord steps keep the correct
root. Tilt shapes the base (`100` on placement, or the preset level `32/64/96/
127`) before Velocity Variation, and each ratchet hit is shaped around its own
ramp base. Single-note drum/melodic steps and unisons skip Tilt. Manual `K1`
velocity edits remain exact; `TILT 0` disables Step Tilt as well.

## 6. Strum

Strum applies to the **Chords layer** only, with fixed low-to-high direction:

- `STRM` is the delay per note in milliseconds, 0–25 ms (default 12).
- The lowest note sounds immediately on pad press (0 ms delay); each later
  note in ascending pitch order is delayed by `i × STRM` ms (for example C-E-G
  at 12 ms fires C on press, E at 12 ms, G at 24 ms).
- Applies to Chords layer pad note-ons and encoder-push auditions (and
  therefore to recorded notes). Note-offs are immediate and never staggered.
  A strummed encoder audition flashes each moved chord-tone pad when its note
  actually fires; a held pad lights all chord tones immediately for the hold.
- `STRM 0` bypasses the scheduler entirely: all chord notes are sent
  immediately with no pending schedule.
- Scheduling rides the existing controller refresh ticks (the 50 ms controller
  poll and the ~16 ms Keys note-activity tick); no new timer mechanism is
  introduced. Because due note-ons fire on the next tick, the audible stagger
  is quantized to that tick cadence rather than sample-accurate milliseconds:
  for example at ~16 ms, `STRM 5` and `STRM 12` can both fire the second note
  on the first tick, while `STRM 12` and `STRM 24` separate across one and two
  ticks. The pure schedule/deadline values remain exact and unit-tested; the
  limitation is only the tick resolution of the audible dispatch.

### Strum in Steps mode

Steps mode has no live note-on scheduling; clip notes carry their own start
times, so Strum is **baked into the chord step's note start times** at
placement:

- Only newly placed Melodic Chords steps are strummed. The lowest pitch stays
  exactly on the step start; higher pitches are delayed in ascending pitch
  order by `rank × STRM` milliseconds, converted to beats at the current Song
  tempo (`delay_beats = (ms / 1000) × (tempo / 60)`). Unisons share a rank.
- The whole spread is scaled down if needed to at most 75% of one 16th step,
  so every note remains inside the step's grid cell. Changing tempo later
  scales the baked beat offsets with the clip tempo, as with any clip note.
- Default placement uses a one-step Gate: each delayed note's duration is
  shortened to end exactly at the step-cell boundary (for example a triad at
  120 BPM and 12 ms gets starts 0 / 0.024 / 0.048 and durations
  0.25 / 0.226 / 0.202). This keeps the following step empty instead of
  lighting it as an inferred long-note continuation (or looping past the
  clip end on the last step).
- `STRM 0` writes all chord notes exactly on the step start. Existing placed
  steps are not re-strummed when `STRM` changes; only new placements use the
  current setting.
- The Step cell is a hard invariant: no note of a strummed chord may start in
  the next step cell. One-step Gates and sub-step Gates (`<= 1` step) clamp
  each delayed note's duration to the cell boundary, so Gate edits do not
  reintroduce bleed into the next step; Gates above one step (2-16 steps,
  Slide, and long-note gestures) still extend past the boundary on purpose and
  light the continuation cells. Nudge preserves the strum spread but its
  maximum is reduced for a strummed step so the last delayed note stays inside
  the cell. Ratchet detection works per pitch and preserves each pitch's strum
  offset; if repeats would overflow the cell, the offsets are scaled down and
  each hit's end is clamped inside the cell. Gate, Pitch, Velocity presets,
  manual velocity edits, long-note gestures, page copies, and undo/redo all
  preserve the baked start times.
- Step-pad occupancy, matching, clearing, and copy keep using the step's grid
  cell window, so strummed chord notes still belong to their original step.
- Drum and single-note Melodic steps never receive strum offsets.

### Strum cancellation

Pending strum note-ons are cancelled, and any chord notes already fired are
released immediately, on:

- early pad release before the strum finishes (no late notes sound, and only
  fired notes receive note-offs);
- a Keys ↔ Steps mode switch (`BROWSE` tap);
- leaving the Sequencer layer or opening the SHIFT overlay;
- the panic gesture (`TYPE` + `ENCODER_PUSH`), alongside the normal
  release-all (`release_all_notes`) behavior;
- stale-input watchdog release and disconnect cleanup.

After cancellation, later ticks never emit the remaining notes or stray
note-offs.

## 7. Persistence (ADR 0002)

Settings persist to a small JSON file next to the script:

```text
~/Music/Ableton/User Library/Remote Scripts/F1HidMain/settings.json
```

- The path is `settings.json` beside the `F1HidMain` Python modules
  (`default_settings_path()` / `DEFAULT_SETTINGS_PATH`), loaded at startup by
  the shell before the controller is created.
- File content is a flat JSON object with keys `VEL`, `STRM`, and `TILT`;
  `save()` writes sorted keys with 2-space indent and a trailing newline.
- Missing, unreadable, corrupt, or non-object files silently load the v1
  defaults. Individual values that are non-numeric fall back to that entry's
  default; out-of-range numbers clamp to the entry range. Loading never
  raises.
- Confirming an edit saves immediately. A failed save (for example an
  unwritable installed folder) is reported as
  `F1HidMain: failed to save settings` in the status bar/log, latches error
  code `99` after the transient, and keeps the confirmed in-memory value
  active; it never raises into Live's control-surface loop, and the controller
  remains responsive.
- Deleting `settings.json` resets all three entries to defaults on the next
  Live load.
- Direct `HidController` construction in tests defaults to an in-memory store
  (`path=None`) that never touches repository files.

## 8. Scope and verification

- Scope is the `F1HidMain` package only. In Steps mode, Velocity Variation,
  Voicing Tilt, and chord Strum are baked into clip notes; step cells remain
  fixed grid windows and the lowest note of a chord step stays on the step
  start.
- Out of scope: a Strum direction setting, humanization of note length/gate,
  probability/chance, or swing, per-track/per-pattern amounts, and any changes
  to the legacy `F1Main` package or Controller Editor template.
- Automated event-seam, engine-seam, and settings-store tests cover the
  behaviour headlessly. Hardware verification items (Settings Menu gestures,
  ranges/off states, persistence, velocity variation, tilt, strum cancellation,
  recorded stagger, and the tick-quantized by-ear Strum A/B at 5 ms vs 12–18 ms
  with a default adjustment if the ear decides otherwise) are in
  [f1hidmain-verification-checklist.md](f1hidmain-verification-checklist.md)
  section B12b.
