# Scale Role Highlighting: Definition and Verification

Date: 2026-12-22

## Purpose

Melodic Notes and Chords pads highlight the tonic chord-tone roles of the
active scale using distinct colours:

| Role | Colour |
|---|---|
| Root / tonic | warm yellow |
| Third | cyan |
| Fifth | mint |
| Seventh | violet |
| Other in-scale note | dim blue (dim green when present in clip) |
| Active selection | bright green (always wins) |

For role colours, brightness encodes presence in the selected clip:
**bright = present, dim = absent**. Other in-scale notes keep dim green when
present and dim blue when absent.

## What "important note" means here

The definition is **tertian chord tones built on the tonic** (root, third,
fifth, seventh), not an informal "sounds good" label.

Primary theory references:

- Open Music Theory, "Triads and seventh chords"
  (https://openmusictheory.github.io/triads.html): a triad is a three-note
  chord whose pitch classes can be arranged as thirds; its members are the
  root, a third above the root, and a fifth above the root. Seventh chords
  extend the same tertian stack.
- Open Music Theory, "Scales and scale degrees"
  (https://openmusictheory.github.io/scales.html): scale degrees name a
  pitch's position in a scale; the third/fifth/seventh of a scale come from
  that scale's degree structure.

## Rule used (hybrid)

A single fixed interval rule is not correct for every scale, so the role
lookup depends on the scale's construction:

1. **7+ note scales (heptatonic/octatonic/modal)**:
   Highlight scale degrees **1, 3, 5, 7** — the tertian stack on the tonic.
   This automatically handles mode qualities: Dorian gives a minor third and
   minor seventh; Locrian gives a diminished fifth; diminished scales give a
   diminished seventh. Degrees beyond the scale's degree count are absent.
2. **Chromatic (12 semitones)**:
   Highlight root `0`, both third qualities `3/4`, perfect fifth `7`, and
   both seventh qualities `10/11`.
3. **5–6 note scales (pentatonic, blues, whole-tone)**:
   Use chord-tone intervals from the root because scale-degree stacking is not
   tertian in these scales (for example, major pentatonic degree 5 is the
   sixth, not the fifth):
   - Root: `0`
   - Third: `+3` or `+4`
   - Fifth: `+7`; if the scale has no perfect fifth, use augmented fifth `+8`
     for major-third scales or diminished fifth `+6` for minor-third scales
   - Seventh: `+10` or `+11`
4. **Very short/exotic scales**:
   Use only the chord-tone intervals that actually exist in the scale; if a
   role is absent, that pad is not highlighted as a role.

## Verification against the fallback scale catalog

`tests/test_scale_roles.py` asserts the exact role table for every scale in
`F1Main.scale.FALLBACK_SCALE_DEFINITIONS`:

| Scale | Highlighted intervals (root-relative) |
|---|---|
| Major | `0 root, 4 third, 7 fifth, 11 seventh` |
| Minor / Dorian / Phrygian | `0 root, 3 third, 7 fifth, 10 seventh` |
| Lydian | `0 root, 4 third, 7 fifth, 11 seventh` |
| Mixolydian | `0 root, 4 third, 7 fifth, 10 seventh` |
| Locrian | `0 root, 3 third, 6 fifth, 10 seventh` |
| Harmonic / Melodic Minor | `0 root, 3 third, 7 fifth, 11 seventh` |
| Major Pentatonic | `0 root, 4 third, 7 fifth` |
| Minor Pentatonic / Minor Blues | `0 root, 3 third, 7 fifth, 10 seventh` |
| Whole Tone | `0 root, 4 third, 8 fifth, 10 seventh` |
| Half-whole / Whole-half Dim. | `0 root, 3 third, 6 fifth, 9 seventh` |
| Chromatic | `0 root, 3/4 third, 7 fifth, 10/11 seventh` |

Examples of the reasoning verified by tests:

- Major pentatonic has no seventh degree/interval, so only root/third/fifth
  highlight.
- Minor blues has both a blue b5 (`6`) and perfect fifth (`7`); only the
  perfect fifth is a standard chord tone and highlights as fifth.
- Locrian has no perfect fifth but has diminished fifth `6`; degree 5 is
  highlighted as the altered fifth.
- Whole Tone has no perfect fifth; its augmented fifth `8` is highlighted as
  the fifth, matching the augmented triad/whole-tone dominant colour.
- Diminished scales produce a diminished-seventh stack `0, 3, 6, 9`.

The tests check role presence/absence directly, and colour tests check
bright/dim presence and active-selection precedence on F1 pads.
