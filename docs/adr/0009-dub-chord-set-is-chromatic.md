# Dub chord set is Chromatic

The Dub Chord Set carries the TS Dub Techno workbook's eleven exact
fixed-semitone shapes (Minor Triad, Power Chord, Sus2, Sus4, Minor 7th, Add9,
Minor 9th, Major 7th, Quartal, Cluster, Diminished). Played as fixed semitones
over a diatonic scale, most shapes fall outside the scale, and the pad grid,
Notes layer, and Steps pitch editing disagree with the chord that sounds. The
performer wants the workbook progressions playable directly from the pads with
the grid and Steps aligned, while keeping root choice free.

## Decision

- The Dub Chord Set is available only in the Chromatic scale. Enabling Dub on
  a non-Chromatic melodic scale first remembers the current effective scale
  (name and intervals), switches the active scale to Chromatic at the same
  root using the same clip/pending write and local-Chromatic fallback as a
  manual Chromatic selection, and then enables Dub. Enabling Dub while the
  active scale is already Chromatic changes no scale and clears the remembered
  scale.
- Root selection stays free. Overlay root pads 1-12 change the root at any
  time while Dub is on, keeping Chromatic, Dub, and the remembered scale.
- Disabling Dub manually on Chromatic with a remembered scale restores that
  scale at the current root (clip write or pending state), clears the memory,
  keeps Dub off, and restores the scale-bound Chord Set. With no remembered
  scale, Chromatic stays active.
- If the active scale changes away from Chromatic while Dub is on (overlay
  encoder, S3/S4 bank switch, clip/track change, external Live scale change,
  or a refresh), the invariant auto-disables Dub, clears the remembered scale,
  keeps the new scale, and reports `F1: Dub chord set off — <scale summary>`
  once. Steps and Notes then return to the new scale.
- When no melodic scale is resolved (Drum or None track mode), the invariant is
  suspended and Dub is left alone.
- Per-Set persistence saves the chord set and working scale as before. A saved
  Dub state is valid only when the working scale is Chromatic with no clip, or
  the selected clip's own scale is Chromatic. A restored Dub that meets a
  non-Chromatic winning clip scale (including when local Chromatic is not
  available on reload) is auto-disabled through the same invariant and the
  corrected state is persisted. The remembered previous scale is in-session
  only and is not saved.
- In the Chords layer with a Chromatic active scale, chord root pads show
  interval families relative to the key root instead of only scale roles:
  root, third, fourth, fifth, sixth, seventh, with the remaining semitones as
  dim blue. Brightness still encodes clip presence and active selection stays
  white. Dub pad presses report the note, interval name, formula name with
  vibe, and scale summary.
- The overlay scale bank index is re-synced whenever toggling Dub changes the
  scale while the overlay is open, so the next encoder turn acts on the
  current bank (Chromatic sits in the Pentatonic bank).

## Considered Options

- **Fixed shapes in any active scale (ADR 0007)**: rejected. Out-of-scale
  chord notes leave pad roots, Notes gate, Steps pitch editing, and scale
  display inconsistent with what sounds, and row colours cannot explain the
  chromatic intervals.
- **Fit-to-scale snapping**: rejected. Snapping the workbook shapes into
  diatonic intervals changes their sound and breaks their identity as the
  workbook's fixed-semitone chords.
- **Degree templates keyed per scale**: rejected. It would need per-scale
  chord catalogs and still change the shapes away from the workbook.
- **Root filtering by scale membership**: rejected. It hides pads and blocks
  the chromatic roots the workbook progressions need.
- **Ask the performer for a dedicated user scale**: rejected. Live 12.4 does
  not expose a settable Chromatic scale and a user-defined scale adds setup
  for the same result as Chromatic.
- **Keep Dub in any scale and only annotate intervals**: rejected. It leaves
  Notes, Steps, and pad roots disagreeing with the sounding chords.

## Consequences

- Toggling Dub on a clip writes the clip's scale to Chromatic (or enters local
  Chromatic mode when Live rejects the write) and toggling it off writes the
  previous scale back. Empty slots carry the same switch through pending state.
- While Dub is on, the Notes layer shows all twelve semitones and Steps pitch
  editing moves chromatically, because the active scale is Chromatic.
- In-session restore of the previous scale relies on the remembered scale
  memory; after a restart a valid Dub state has no remembered scale, so
  disabling Dub leaves Chromatic active. A clip that rejects the Chromatic
  write uses local Chromatic mode and restores its own scale when Dub turns
  off; after reload local Chromatic is not re-established for a non-Chromatic
  clip, so restored Dub auto-disables.
- Cross-clip or external scale changes away from Chromatic auto-disable Dub
  and persist the corrected chord set.
- Old Steps events holding Dub shapes while Dub is off and the scale is
  non-Chromatic fall back to the active Scale set's recognition as before.
  Dub recognition still searches the active DUB family across inversions and
  Rootless/Octave Spread variants, now with Chromatic as the active scale.
- This ADR supersedes ADR 0007 in part for the "any active scale" rule and
  the out-of-scale Steps recognition description. The Dub formula catalog,
  voicing order, overlay toggles, and general recognition code stand.
