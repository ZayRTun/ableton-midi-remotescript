# ableton-midi-remotescript

Custom Ableton Live MIDI Remote Scripts for using a **Native Instruments
Traktor Kontrol F1 (mk1)** as a step sequencer in **Ableton Live 12 Lite** on
macOS.

V1 implements the Controller Editor **Page 1 (Sequencer)**:

- Drum, melodic-note, and diatonic-chord step sequencing into the selected
  MIDI clip slot (1/16 steps, first bar / 16 steps);
- automatic Drum Rack / melodic / no-op mode detection from the selected track;
- Select and Steps pad modes, live audition through a small in-Live note
  bridge (`F1Bridge`) with a bundled macOS CoreMIDI child helper (Live
  ignores timestamp-0 IAC packets from Control Surface outputs);
- device parameter banks via the four knobs and faders, held-step editing of
  Velocity/Gate/Pitch/Nudge, native Live record/overdub with quantization
  cycle, transport, undo, and playhead/display feedback.

V2 completes the F1 Sequencer with per-clip scale/root control, a
Harmonizer chord-formula selector, and role-based pad colours. V2 stage 1
adds the explicit control framework and Scale/Key overlay: TYPE is a
tap/hold gesture (tap toggles Notes/Chords, hold opens the overlay), and
overlay pads 1-12 select root notes C-B through safe selected-clip root
writes (or an F1 pending working root when no MIDI clip is selected), with
numeric root codes and overlay pad colours. New empty MIDI clips inherit
the F1 working root/scale; existing clips are adopted without overwriting
their scale/notes; the global Song scale is never changed by the F1. V2
stage 2 adds the defensive Live scale catalog (normalization, fallback,
Chromatic synthesis, and unknown active-scale injection), three scale banks
(Main, Pentatonic/Blues/Symmetric, Other) with 1-based global scale index
codes, overlay encoder scale cycling with wrap-around, S3/S4 bank switching,
and safe clip scale-name writes with failure/retry and external clip-change
synchronization. Live 12.4 has no settable Chromatic scale, so synthesized
Chromatic runs as an F1-local 12-tone mode. Successful actions also report
short `F1: ...` informational messages to Live's status bar. V2 stage 3 adds the Harmonizer chord formula selector:
scale-bound formulas (Triad, Seventh, Ninth, Sus4, Fifth, Third, 1-4-7,
Octave) and Chromatic fixed-semitone formulas (Major through Trichord), with
S1 formula cycling/display/LED, S2 shared inversion, retained formula family
indices, MIDI-safe 16-pad voicing/inversion fallback, and formula-aware
audition, presence hints, and Steps add/remove matching. The final V2 stage
adds role-based Melodic pad colours: active selection bright green always
wins; Melodic Notes tonic/root pads are bright warm yellow and present-in-clip
tonics dim warm yellow; Melodic Chords tonic chord-root pads (degree 1 across
octaves) use the same warm-yellow roles based on the complete current chord
voicing; non-tonic pads use dim blue and dim green for clip presence; the
overlay root selector uses bright warm yellow for the selected root and dim
blue for other roots, with pads 13-16 off. Drum and Steps colours and
precedence stay unchanged from V1.

## Documentation

- [Setup and user guide](docs/setup.md) — installation, Controller Editor
  template and LED setup, Live preferences and routing, full V1/V2 behaviour
  reference (control framework, Scale/Key overlay, scale banks and catalog
  codes, root selection/write/reset/error behaviour, chord formulas and
  S1/S2, final pad colour roles, F1 Indexed palette values, numeric display
  codes), pending hardware verification items, and troubleshooting.
- [Final manual end-to-end verification checklist](docs/manual-verification-checklist.md)
  — checkbox checklist covering every V1 flow and error state plus V2
  TYPE tap/hold, overlay modality, root/scale writes, formula cycles,
  role-based colour precedence, display-code transients, and V1 no-regression
  checks. **Pending human execution on Live 12.1.11 with F1 hardware.**
- [V1 Sequencer page specification](docs/specs/kontrol-f1-sequencer-v1.md)
- [Control framework and quick reference](docs/control-framework.md) —
  control ownership matrix, layer and overlay modality rules, TYPE tap/hold
  rules, status-message behavior, Scale/Key overlay, scale catalog/bank
  ordering and numeric scale index codes, chord formula tables and indices,
  inversion codes, blocked controls, final pad colour role table and
  precedence, and numeric display code tables.
- [Ableton 12 Lite + F1/X1 feasibility research](docs/research/ableton12-lite-ni-kontrol-feasibility.md)

## Packages and tests

- `F1Main/` — main Sequencer page Remote Script.
- `F1Bridge/` — tiny note-bridge Remote Script. Build its bundled CoreMIDI
  helper with `bash F1Bridge/build_helper.sh`; it sends notes to IAC
  `from_python` with valid timestamps (the compiled binary is local).
- `spikes/` — reference-only verification spikes (do not install them; remove
  any copies from the Live User Library as described in the setup guide).
- Run the pure-Python unit tests with:
  `python3 -m unittest discover -s tests -v`
