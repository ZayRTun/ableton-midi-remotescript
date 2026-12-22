# Ratchet Velocity Patterns: Research Notes

Research date: 2026-12-22

## Question

When a step is ratcheted into repeated hits, how should velocity be applied so
the result sounds musical, and what default/alternatives fit the F1 step
sequencer?

## Primary-source facts

### Roland TR-8S Reference Manual

Source: Roland TR-8S Reference Manual (English), Roland support/manuals,
https://static.roland.com/assets/media/pdf/TR-8S_eng03_W.pdf

- A step can be subdivided into **Sub Steps 1/2, 1/3, or 1/4** (2, 3, or 4
  hits per step). This is the drum-machine substep/ratchet control; it does
  not offer 8 subdivisions in this mode.
- **Flam** is a separate two-hit effect with an adjustable `Flam Spacing`
  pattern setting. Spacing 0 disables the flam.
- **Accents** and **Weak Beats** are separate step-level volume states:
  accents add a user-set accent level to a step; weak beats alternate between
  normal and weak sound states. These are step-level dynamics, not a built-in
  per-ratchet velocity curve.

Relevant manual sections: "Inputting Sub Steps", "Specifying a Flam",
"Specifying Accents", "Inputting Weak Beats", "Performing a Roll", and
"Specifying the Flam Spacing".

### Ableton Live 12 Manual

Source: Ableton Live 12 Manual, "Editing MIDI", section 11.5.13 "Editing
Probabilities" and 11.5.12 "Editing Velocities",
https://www.ableton.com/en/live-manual/12/editing-midi/

- Live stores/edits velocity per MIDI note. Note Probability/Chance is a
  separate per-note property in full Live 12; it is not a ratchet velocity
  control.
- Live 12 Lite on the test machine exposes only Velocity and Release Velocity
  in the Note Editor lane selector; Chance/Probability is not available there
  (local hardware/UI verification, 2026-12-22).

## Production conventions (practice, not manufacturer specs)

These are common sequencing/sound-design practices rather than claims about a
specific device's built-in curve:

1. **Decay / diminuendo ramp** — the most common musical default for rolls and
   ratchets. First hit carries the base/accent velocity; each following hit is
   softer, giving the repeated hits a natural bounce or "throw" instead of a
   flat machine-gun level. Linear or exponential decay both work; for a short
   2–4 hit ratchet a linear ramp is predictable and easy to control.
   Examples for 4 hits:
   - Mild decay (last hit ~75%): `100, 92, 83, 75`
   - Medium decay (last hit ~50%): `100, 83, 67, 50`
   - Strong decay (last hit ~25%): `100, 75, 50, 25`
2. **Accent first hit, softer repeats** — first hit full or accented, remaining
   hits at a constant lower level (for example `100, 65, 65, 65`). Common for
   trap-style hi-hat rolls and percussive stutters: the first hit marks the
   rhythmic position, while the tail stays audible without dominating.
3. **Flat / constant** — all hits use the same velocity (`100, 100, 100, 100`).
   Tight, mechanical, and useful when the timing/subdivision should be the
   effect rather than a dynamic shape. This should stay the off/zero state so
   existing ratchets are unchanged.
4. **Crescendo / rising ramp** — soft to loud (`40, 60, 80, 100` or inverse of
   decay). Useful for rolls leading into a bar line, fill, or drop, but less
   common as a default because repeating every bar can sound like a crescendo
   loop.
5. **Alternating accents** — strong-weak alternation (`100, 65, 100, 65`).
   Good for hand-drum rolls/flams or when two alternating hits should feel
   like left/right strokes; can sound like a two-level gate on a single drum
   sample, so it is a secondary mode rather than the default.
6. **Slight random variation** — small per-hit velocity changes (`±5–10`) for
   humanization. Better handled by randomization/humanization features than
   by a ratchet shape; without randomization, deterministic curves are easier
   to predict and undo.

### Drums vs. melodic/chords

- **Drums / percussion**: decay or accent-first + softer repeats usually
  sounds best. Shortening hit durations helps keep repeated samples from
  smearing; the first hit is usually the strongest.
- **Melodic notes/chords**: gentle decay or flat is safer. Deep velocity decay
  on velocity-sensitive synth patches changes both loudness and timbre/filter
  per hit, and on chords it can make the chord feel uneven if the decay is too
  strong. All voices of a chord should follow the same curve together.

### Musical counts

For a 1/16 step, 2, 3, and 4 hits are the common musical subdivisions
(1/32, triplet, 1/64). Higher counts become buzz/effect material, especially
at moderate tempos; TR-8S likewise offers 1/2, 1/3, 1/4 sub steps in its step
subdivision mode. The F1 already uses 1–4.

## Recommendation for F1

Recommended default design for an optional ratchet velocity shape:

- Add one numeric per-step parameter, e.g. **Ratchet Decay** (`0–99%`), default
  `0` = flat (current behavior unchanged).
- Base Velocity continues to set the first hit's velocity. Decay `D` scales
  each subsequent hit down toward `base × (1 - D/100)`, spread evenly across
  the hits. For 4 hits:
  - `D=0`: `100, 100, 100, 100`
  - `D=50`: `100, 83, 67, 50`
  - `D=75`: `100, 75, 50, 25`
- Leave a minimum velocity floor (e.g. 1) so notes never become accidental
  zero-velocity/off notes.
- Keep a flat ratchet (`D=0`) as the default; expose decay with the same
  held-step encoder/preset/undo model. Presets could be `0 / 33 / 66 / 99` or
  `0 / 25 / 50 / 75`.
- If adding a direction/mode later, a crescendo or accent+repeat preset is a
  good secondary option; alternating accents and random humanization are lower
  priority.

## Caveats

- Publisher manuals for some hardware were not accessible during this quick
  research pass; the TR-8S manual facts above and the production conventions
  are the basis for the recommendation. Treat the velocity-curve shapes as
  sound-design conventions to verify by ear on the actual F1 + Live set.


## Implementation decision (2026-12-22)

Implemented the recommended optional **Ratchet Decay** parameter: 0-99% default
0 (flat), linear ramp from base first-hit velocity down to
`base * (1 - decay/100)` with floor 1, presets 0/33/66/99, encoder ±1%, status
`F1: Ratchet decay off` / `F1: Ratchet decay N%`, draft/edit/undo/page-copy
rules matching other held-step parameters, readback only for matching linear
decay shapes, Velocity edits preserving decay, and Ratchet count changes
preserving decay.
