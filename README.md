# ableton-midi-remotescript

Custom Ableton Live MIDI Remote Scripts for using a **Native Instruments
Traktor Kontrol F1 (mk1)** as a step sequencer in **Ableton Live 12 Lite** on
macOS.

V1 implements the Controller Editor **Page 1 (Sequencer)**:

- Drum, melodic-note, and diatonic-chord step sequencing into the selected
  MIDI clip slot (1/16 steps, first bar / 16 steps);
- automatic Drum Rack / melodic / no-op mode detection from the selected track;
- Select and Steps pad modes, live audition through a small in-Live note
  bridge (`F1Bridge`) and the macOS IAC Driver bus;
- device parameter banks via the four knobs and faders, held-step editing of
  Velocity/Gate/Pitch/Nudge, native Live record/overdub with quantization
  cycle, transport, undo, and playhead/display feedback.

V2 stage 1 adds the explicit control framework and Scale/Key overlay: TYPE
is a tap/hold gesture (tap toggles Notes/Chords, hold opens the overlay), and
overlay pads 1-12 select root notes C-B through safe Live song-root writes
with numeric root codes and overlay pad colours. V2 stage 2 adds the
defensive Live scale catalog (normalization, fallback, Chromatic synthesis,
and unknown active-scale injection), three scale banks (Main,
Pentatonic/Blues/Symmetric, Other) with 1-based global scale index codes,
overlay encoder scale cycling with wrap-around, S3/S4 bank switching,
and safe Live scale-name writes with failure/retry and external-change
synchronization. V2 stage 3 adds the Harmonizer chord formula selector:
scale-bound formulas (Triad, Seventh, Ninth, Sus4, Fifth, Third, 1-4-7,
Octave) and Chromatic fixed-semitone formulas (Major through Trichord), with
S1 formula cycling/display/LED, S2 shared inversion, retained formula family
indices, MIDI-safe 16-pad voicing/inversion fallback, and formula-aware
audition, presence hints, and Steps add/remove matching. Final role-based
pad colours (warm-yellow tonic pads) remain a later V2 stage.

## Documentation

- [Setup and user guide](docs/setup.md) — installation, Controller Editor
  template and LED setup, Live preferences and routing, full V1 behaviour
  reference, pending hardware verification items, and troubleshooting.
- [Final manual end-to-end verification checklist](docs/manual-verification-checklist.md)
  — checkbox checklist covering every V1 flow and error state. **Pending
  human execution on Live 12.1.11 with F1 hardware.**
- [V1 Sequencer page specification](docs/specs/kontrol-f1-sequencer-v1.md)
- [Control framework and quick reference](docs/control-framework.md) —
  control ownership matrix, TYPE tap/hold rules, Scale/Key overlay, scale
  catalog/bank ordering and numeric scale index codes, chord formula tables
  and indices, blocked controls, pad colour roles, and numeric display code
  tables.
- [Ableton 12 Lite + F1/X1 feasibility research](docs/research/ableton12-lite-ni-kontrol-feasibility.md)

## Packages and tests

- `F1Main/` — main Sequencer page Remote Script.
- `F1Bridge/` — tiny note-bridge Remote Script (Output = `IAC Driver (Bus 1)`).
- `spikes/` — reference-only verification spikes (do not install them; remove
  any copies from the Live User Library as described in the setup guide).
- Run the pure-Python unit tests with:
  `python3 -m unittest discover -s tests -v`
