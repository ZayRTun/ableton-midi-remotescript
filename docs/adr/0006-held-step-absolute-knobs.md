# Held-step knobs are absolute by knob position

`F1HidMain/sequencer_steps.py` edited held-step parameters with relative knob
deltas: the 7-bit knob position difference was applied as parameter index
steps. The F1 knobs are 12-bit absolute controls and the code used only the
7-bit MSB. Velocity (0-127) and Nudge (0-99) matched that resolution, but the
short discrete lists did not: Gate's 20 values fit in about 16% of the knob
travel (2.3 degrees per value) and Ratchet's 4 values in 4 MSB steps. Coalesced
16 ms knob events and hand jitter skipped several values, so gate length was
hard to dial in.

A first fix scaled the relative mapping to six CC steps per Gate/Ratchet value,
removing the jumpiness. Hardware testing then showed the remaining problem:
the knob was still relative to each held step's current value, so the same
knob position produced different values on different steps. That is
unpredictable in performance, where the performer expects a physical knob
position to mean one value.

## Decision

Held-step knobs K1-K4 are absolute by 7-bit CC knob position. A knob event
while a step is held sets the parameter from the knob's current position
(`step_editing.knob_absolute_value` + `set_held_step_value`). Holding a step
without moving a knob changes nothing; the first knob movement applies the
absolute value. The display and status show the selected value on every knob
move, including when the value is unchanged.

- **K1 Velocity**: knob position 0-127 maps directly to Velocity 0-127.
- **K2 Gate**: the hardware center detent (CC 58-72, around the 64-65
  indent) is 1 step. The left 45% holds 25/50/75 evenly (CC 0-19, 20-38,
  39-57). The right side holds whole steps 2-16 in equal buckets, with Slide
  at the right end in Melodic Notes (last bucket) or 16 steps in Chords/Drum.
- **K3 Nudge**: Nudge 0-99 spread evenly across the full knob turn.
- **K4 Ratchet**: Ratchet 1-4 spread evenly in four equal quarters across the
  full knob turn (1 at the left end, 4 at the right end).

The encoder still edits Pitch incrementally, and S1-S4 presets stay absolute
and unchanged. Manual Velocity edits from K1 remain exact with no
humanization.

## Considered Options

- **One 7-bit CC step per parameter index (previous behavior)**: rejected.
  Gate and Ratchet jumped multiple values on small movements, and the whole
  gate list occupied a small slice of the knob.
- **Relative mapping scaled per parameter (six CC steps per Gate/Ratchet
  value)**: rejected after hardware testing. It fixed jumpiness but kept
  values relative to the held step's starting value, so the same knob
  position gave different results per step.
- **Absolute mapping with pickup/latch**: rejected. The user asked for the
  knob position itself to determine the value; pickup would leave the knob
  dead until it crossed the held step's current value.
- **Duration-proportional Gate layout**: rejected. It gives whole steps more
  travel, but leaves 25/50/75 crowded in a small left slice. The chosen
  center-detent layout matches the hardware indent and the default 1-step
  gate.
- **Even buckets across Gate's 20 values**: rejected. It ignores the center
  detent; the chosen layout anchors 1 step on the physical indent.

## Consequences

- Partially supersedes ADR 0003 (Keys and Steps design freeze) for held-step
  knob editing only. The rest of the Keys/Steps freeze stands. The affected
  checklist item B8 was re-verified on real F1 hardware on 2026-12-29.
- `sequencer_steps.py` no longer keeps per-knob position caches or fractional
  accumulators; `step_editing.knob_absolute_value` owns the position map and
  `set_held_step_value` owns the absolute write.
- Knob resolution is the 7-bit CC position (`raw >> 7`); the 14-bit LSB does
  not change the selected value. Each discrete bucket is at least about 3 CC
  steps wide, and the Gate center band is 15 CC steps wide around the detent.
- `docs/current-features.md` (held-step knobs bullet) and
  `docs/f1hidmain-verification-checklist.md` (B8 and section C) are the
  behavior reference and hardware regression surface.
