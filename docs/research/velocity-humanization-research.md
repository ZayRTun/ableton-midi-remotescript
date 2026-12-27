# Velocity Humanization: Research Notes

Research date: 2026-12-24

## Question

The F1 pads are not velocity sensitive: every pad press and step placement
writes a fixed velocity (`PAD_VELOCITY = 100`). How should the script vary
velocity (and chord note timing) so Keys-mode playing, recording, and
Steps-mode patterns sound human? What amounts and models do well-known
devices and production practice use?

## Primary-source facts

### Ableton Push 2 (Ableton Manual, "Using Push 2")

Source: https://www.ableton.com/en/manual/using-push-2/

- Pads are velocity sensitive; the Setup menu exposes **Pad Sensitivity**,
  **Pad Gain**, and **Pad Dynamics** (default 5 each), which reshape the
  input-force-to-velocity curve.
- **Accent** locks all played and step-sequenced notes to full velocity 127 —
  the inverse feature of ours: a deliberate "sound like a machine" override.
- **16 Velocities layout**: the bottom-right 16 pads become 16 fixed velocity
  levels; tapping one enters steps at that velocity. Manual velocity entry on
  a grid is an established pattern (our Velocity S-presets 32/64/96/127 are
  the same idea).

### Novation Launchpad Pro [MK3] (Novation User Guides)

Sources:
- Sequencer guide: https://userguides.novationmusic.com/hc/en-gb/articles/25494505907346
- Setup page guide: https://userguides.novationmusic.com/hc/en-gb/articles/25494545308306

- Step velocity is edited in a dedicated **Velocity view**: the top two rows
  become a 16-level slider for the selected step ("accents per step").
- The **Setup menu** is opened by holding the Setup button; it has five pages
  (LED, Velocity, Aftertouch, MIDI, Fader Behaviour) navigated with Track
  Select buttons. Precedent for a settings-menu system on a grid controller
  with no text display.

### Akai MPC family (Akai manuals)

Sources:
- MPC 2500 Operator's Manual (Track window "V%"):
  https://www.manualslib.com/manual/354030/Akai-Mpc-2500.html
- MPC X/Live/One User Guide v2.7.2 (Full Level/Half Level, Hardware settings):
  https://cdn.inmusicbrands.com/akai/AKMUWBYS/MPC-User-Guide-v2.7.2.pdf

- MPC 2500 has a per-track velocity percentage (**V%**) applied at playback
  only; it does not alter recorded note velocities. Above 100% has no effect
  when the note is already at 127.
- Modern MPCs keep **Full Level/Half Level** (fixed-velocity overrides) and
  hardware-level Pad Threshold/Pad Sensitivity settings. No built-in random
  velocity humanization was found in any stock MPC.

### Elektron Digitone (Elektron manual OS 1.44; Modwerk; Elektronauts)

Sources:
- Digitone User Manual: https://www.elektron.se/media/2026/10/Digitone-User-Manual_ENG_OS1.44_260930.pdf
- Modwerk community firmware mods: https://modwerk.app/
- Elektronauts threads on trig velocity randomness and micro timing.

- Stock Elektron sequencers have **per-trig velocity** and **micro timing**
  (per-step offset ahead/behind the beat, stored in the pattern) but **no
  random velocity humanization**; users emulate it with S&H LFOs or MIDI
  loopback.
- The Modwerk community firmware adds exactly our feature, named **Velocity
  Humanise**: "Per track, every trig's velocity gets a random offset of up to
  ±N" (set with FUNC + VEL on the TRIG page). This validates the
  amount-based ±N model at the track level.
- Elektron micro timing is deliberately **deterministic and stored per
  trig** — random timing is not offered even there; timing offsets live in
  the pattern data.

### Ableton Live 12 (already verified in docs/ratchet-velocity-research.md)

- Live 12 Lite on the test machine exposes only Velocity and Release Velocity
  per note; `velocity_deviation` always reads 0.0 there. Expression-based
  humanization would silently do nothing on the test machine.

## Production conventions (practice, not manufacturer specs)

Sources: Loopcloud drum programming tips; SampleFocus humanization guide;
Soundbridge humanize workflow; MusicProductionWiki "Humanization"; KAN
Samples rhythm guide; getrhythmm humanization guide.

1. **Velocity amounts**: consensus is small random offsets:
   - Loopcloud: max ±4% relative change.
   - SampleFocus: 5–10% randomization; hi-hats 10–15%, kick/snare 5–8%.
   - Soundbridge: snare ±5–12, kick ±3–6 units.
   - MusicProductionWiki: ±8–15 units general, ±10–20 drums; 2–5 ms timing on
     selected notes (getrhythmm) up to 10–20 ms (KAN Samples DAW humanize).
2. **Relative scaling preserves accent architecture**: a fixed ±10 on a
   velocity-30 ghost note overwhelms it, while ±10 on 127 is barely audible.
   Professional implementations scale the offset as a percentage of the
   note's programmed velocity so accents vary more in absolute terms than
   ghost notes.
3. **Timing**: 2–20 ms random offsets are the cited range; timing variation
   should be narrow enough that the groove stays readable. Higher tempos
   need smaller offsets.
4. **Chord voicing** (piano pedagogy: Practising the Piano, Pianist Magazine,
   curionode.com, Vienna Piano School): within a hand-played chord, the **top
   note carries the melody and should sound louder** than the inner/lower
   notes. "Voicing" a chord means giving its notes different loudness with
   the top note emphasized. Strums and arpeggios roll low → high (guitar
   down-strums and piano rolls both travel bottom to top).

## Conclusions for the F1 design

- **±N random offset per event** is the validated model (Modwerk ships it;
  production sources converge on 5–15 units / 5–10%).
- **Scale the offset relative to the base velocity** (percentage) so
  S-preset ghost levels (32) vary less than accents (127).
- **Bake values into notes** (per-track playback scaling like MPC V% would
  not survive export, and Live 12 Lite has no velocity_deviation).
- **Keep Steps on the grid**: even Elektron keeps timing offsets
  deterministic and pattern-stored; our 1e-3-beat step matching cannot
  tolerate off-grid starts.
- **Chords**: top-note emphasis (voicing) plus a low→high strum offset
  matches both piano pedagogy and instrument behavior.
- **Settings menu**: Launchpad Pro [MK3]'s hold-Setup menu is the closest
  control-surface precedent (grid controller, minimal display, paged
  settings).
