# Per-Set sequencer state

Chord formula indices, inversion, the Scale/Key picker layer, and the working
root and scale live in memory and reset on script or Live reload. Reopening a
Set loses the performer's chord vocabulary and keyboard position even though
the Set already carries the device targets from ADR 0005. The performer wants
the F1 to remember the previous state for each project after restart.

## Decision

- Persist the sequencer state per Live Set in a new sidecar file
  `F1HidMain/sequencer_state.json`, using `SequencerStateStore` with the same
  `song_set_key()` identity as `device_targets.json`: Set file path, else Set
  name, else one shared bucket for unsaved Sets. The file is versioned; loads
  start clean on missing, corrupt, or unknown-version data, and saves are
  best-effort and never raise into the control-surface loop. Global
  preferences (`VE`, `Sr`, `tL`) remain in `settings.json`.
- Persist these fields: working root and scale, picker layer (Notes or Chords),
  active chord set, formula index per family (scale-bound, Chromatic, Dub),
  chord inversion, Rootless, Octave Spread, and melodic window position. The
  window position is stored as the bottom-left pad pitch, not an internal
  degree index, so it converts through the active scale on restore. Selection,
  held pads, and pitch edits stay transient.
- Restore loads once at the first model refresh before the first scale
  resolution. Saved fields are validated at the boundary: root must be 0-11,
  scale intervals must be a valid sorted interval tuple containing 0, enum
  values must be known, and index fields are clamped. Invalid fields fall back
  to defaults. Restored working root and scale seed the no-clip and pending
  path only; a selected MIDI clip's own scale still wins. Restored window
  pitch converts to the active scale's degree and clamps to available bounds.
- Discrete state changes write through. Melodic window movement during
  encoder scroll is throttled and flushed on a model tick so the hot path does
  not write the JSON file on every encoder step.

## Considered Options

- **Global `settings.json` bucket**: rejected. Chord vocabulary and keyboard
  position belong to the project, and two Sets would overwrite each other.
- **Extend `device_targets.json`**: rejected. Separate stores keep ownership
  and corrupt-file isolation; a corrupt sequencer state does not drop device
  target locks.
- **Store embedded in the `.als`**: not available through the LOM.
- **Persist Steps edit state (page, loop length, step values, copy memory)**:
  deferred. It is a separate surface and the current pending-copy memory is
  explicitly session-only.

## Consequences

- The same Set identity trade-offs as ADR 0005 apply: Save As starts a new
  identity, moving or renaming the `.als` loses the saved sequencer state, and
  unsaved Sets share one bucket.
- Direct controller construction in tests keeps `sequencer_store=None`, so
  existing tests and their default startup state stay unchanged. The shell in
  `main.py` injects the JSON store.
- This ADR records state restoration that supersedes the startup-state
  assumptions of ADR 0003 for the Keys layer without changing the interaction
  design itself. `docs/current-features.md`, `docs/f1hidmain-setup.md`, and
  the verification checklist document the saved fields.
