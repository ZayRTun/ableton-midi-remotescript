# Dub Techno chord set and voicing toggles

> Superseded in part by ADR 0009: the Dub Chord Set now requires Chromatic
> instead of being playable in any active scale. The formula catalog, voicing
> order, overlay toggles, and general Steps recognition remain.

The Chords layer in `F1HidMain` offers scale-derived chord formulas: eight
scale-bound formulas in diatonic scales and fifteen fixed-semitone formulas in
Chromatic. The dub techno workbook (TS-DUB-TECHNO-CHORDS-AND-PROGRESSIONS-
WORKBOOK-V1-2026) supplies eleven fixed-semitone chord shapes and four voicing
techniques. The performer wants those shapes playable from the F1 pads in any
active scale, with Rootless and Octave Spread voicings available alongside the
existing inversion cycle.

## Decision

- Add the workbook's eleven shapes as `DUB_CHORD_FORMULAS` in `scale.py` in
  workbook order with the workbook names and one-word vibe. Add
  `ChordFormulaFamily.DUB` and a `vibe` field on `ChordFormula`.
- The Chords layer gains an active **Chord Set** toggle (`SCALE` or `DUB`),
  plus **Rootless** and **Octave Spread** toggles. The active Dub set uses the
  same shared formula index cycle as today (`S1` cycles the eleven shapes) and
  the same inversion cycle (`S2`, positions 0-2). Rootless and Octave Spread
  apply to all chord sets. Formula indices are retained per family, including
  DUB, for the life of the model.
- Voicing construction runs in one order: root-position formula notes, then
  Rootless removes the root, then Octave Spread raises the third (offset 3 or
  4) by one octave, or the first note above the root when the chord has no
  third, then Inversion rotates the lowest note or notes up an octave.
  Voicing-first order keeps the three inversion positions distinct when
  Rootless is on.
- The Scale/Key overlay uses pads 13-15 as toggles: pad 13 for the Dub Chord
  Set, pad 14 for Rootless, and pad 15 for Octave Spread. Active toggles show
  a lit pad and inactive toggles a dim pad. Pad 16 stays inert.
- `S1` cycles the active chord set's formulas. Status adds the vibe word when
  a formula has one, for example
  `F1: Chord formula 3 Sus2 (Floating) — E Minor`.
- Steps-mode chord recognition (`find_chord_event_match` and
  `_chord_root_for_event`) searches the active chord set across inversions,
  Rootless, and Octave Spread variants. It matches fixed-semitone voicings;
  ADR 0009 later requires Chromatic for Dub, so those shapes are in scale
  while Dub is on, and old Dub steps fall back to Scale recognition when Dub
  is off on a non-Chromatic scale. A recognized match syncs
  the formula index, inversion, and voicing toggles, matching the existing
  formula and inversion sync.

No progression feature is added. The performer plays the workbook's
progressions by choosing chord roots from the pads.

## Considered Options

- **Append the missing shapes to the Chromatic family**: rejected. The shapes
  only appear after selecting the Chromatic scale, which changes the Notes
  layer and every pad root to all twelve semitones.
- **Replace the scale-bound formulas with the workbook list**: rejected. It
  removes the existing diatonic chord picking that the performer uses.
- **Inversion before voicing transforms**: rejected. Under Rootless,
  inversion 1 and inversion 2 collapse to the same notes.
- **Steps recognition only for scale-compatible chords**: rejected. Cluster,
  Diminished, and other Dub shapes would sound from pads but fail root
  tracking and copy in Steps mode.

## Consequences

- The existing scale-bound and Chromatic formula lists, indices, and behavior
  stay unchanged while the Dub Chord Set is off.
- Steps chord recognition searches more variants and no longer uses scale
  membership to bound candidate roots, so recognition work grows. The
  producer notes remain the performance budget.
- This ADR supersedes ADR 0003 only for Scale/Key overlay pads 13-15, the
  chord formula catalog and active chord set, Rootless and Octave Spread
  voicing state, and Steps chord recognition. The rest of the Keys and Steps
  freeze stands and checklist entries B6 and B9 gain the new checks.
