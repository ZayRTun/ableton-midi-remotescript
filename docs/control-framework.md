# Control Framework and Quick Reference (V2)

This reference defines the F1 control layers, ownership rules, TYPE
tap/hold gesture, modal Scale/Key overlay, scale banks and catalog codes,
blocked-control feedback, and numeric display codes. It applies to the
`F1Main` Remote Script.

> **Implementation status.** Ticket #16 delivered the control-framework
> dispatch, button-release forwarding, TYPE tap/hold gesture, the Scale/Key
> overlay with root-note selection, overlay colours, overlay modality, and
> safe root-note writes. Ticket #17 delivered the defensive Live scale
> catalog, three scale banks, overlay encoder scale cycling, S3/S4 bank
> switching, and safe scale-name writes. Ticket #18 delivered the Harmonizer
> chord formula selector for scale-bound and Chromatic scales, S1 formula
> cycling and LED, S2 shared inversion, formula voicing, and
> formula/inversion-aware presence hints and Steps matching. Ticket #19
> delivers the final role-based pad colours for Melodic Notes/Chords
> (warm-yellow tonic/root pads, dim warm yellow for present-but-inactive
> tonics), the overlay root selector palette, and this quick reference.

## 1. Control layers

The F1 has one owner for each control in each state:

- **Global controls** stay predictable across pages and overlays:
  - `SYNC` (CC 12) toggles Live play/stop; LED bright while playing.
  - `CAPTURE` (CC 14) toggles Select-mode recording (reports the existing
    Steps-mode unavailable status in Steps).
  - `QUANT` (CC 13) cycles record quantization.
  - `REVERSE` (CC 15) calls Live undo.
  - `SIZE` (CC 17) cycles the armed step parameter in normal mode and is
    blocked in the overlay.
  - Knobs K1-K4 (CC 2-5) and faders F1-F4 (CC 6-9) control the context
    device parameters and stay live in the overlay.
  - `S3`/`S4` (CC 39-40) change device banks in normal mode and switch scale
    banks cyclically in the overlay.
- **Page control:** `BROWSE` (CC 18) toggles Select and Steps. Its LED is
  bright in Steps and off in Select.
- **Select page:** pads choose and audition; the encoder scrolls the active
  selection; `TYPE` tap toggles Notes and Chords, and `TYPE` hold opens the
  Scale/Key overlay; `S1` cycles the chord formula with wrap-around in
  Chords and shows its 1-based formula index; `S2` cycles chord inversion.
- **Steps page:** pads toggle steps; a held pad plus encoder edits the armed
  step parameter; encoder with no held step scrolls the selection; `TYPE`,
  `S1`, and `S2` remain unavailable with their existing status messages.
- **Modal Scale/Key overlay:** pads 1-12 select root notes C-B; pads 13-16
  are off and inert; encoder turn cycles scales in the current bank with
  wrap-around; `S3`/`S4` switch scale banks cyclically, skipping empty banks
  and selecting the first scale in the destination bank; `TYPE` tap exits;
  `TYPE` hold has no further action. Transport, capture, quantize, undo,
  knobs, and faders stay live. `BROWSE`, `SIZE`, `S1`, `S2`, and encoder
  push are blocked and report the overlay-active status message.

The overlay opens only from Melodic Select, in either Notes or Chords. It is
not available from Drum Select or from Steps mode.

## 2. Control ownership matrix

| Control | Select (Drum) | Select (Melodic Notes/Chords) | Steps | Scale/Key overlay |
|---|---|---|---|---|
| BROWSE | Toggle to Steps | Toggle to Steps | Toggle to Select | Blocked with status |
| TYPE tap | Unavailable status | Toggle Notes <-> Chords | Unavailable status | Exit overlay |
| TYPE hold | Unavailable status | Open overlay | Unavailable status | No further action |
| S1 | Unavailable status | Chord formula cycle with wrap; unavailable in Notes | Unavailable status | Blocked with status |
| S2 | Unavailable status | Inversion cycle in Chords; unavailable in Notes | Unavailable status | Blocked with status |
| S3/S4 | Device bank -/+ | Device bank -/+ | Device bank -/+ | Scale bank -/+ (skip empty banks, select first scale) |
| SIZE | Armed step parameter | Armed step parameter | Armed step parameter | Blocked with status |
| CAPTURE | Record toggle | Record toggle | Existing Steps unavailable status | Live |
| SYNC / QUANT / REVERSE | Live | Live | Live | Live |
| Pads | Drum picker/audition | Note/chord picker/audition | Step toggle / held step | Pads 1-12 root C-B; 13-16 inert |
| Encoder turn | Scroll active drum pad | Scroll active selection | Scroll selection or edit held step | Cycle scale in current bank with wrap |
| Encoder push | Audition active selection | Audition active selection | Audition active selection | Blocked with status |
| Knobs/faders | Device parameters | Device parameters | Device parameters | Device parameters |

All unavailable or blocked actions use the existing status path: the message
is stored on the controller, logged with `log_message`, and shown in Live's
status bar with `show_message`. Errors and blocked controls never use the
numeric 7-segment display.

## 3. Explicit state

The controller keeps page, picker, overlay, scale catalog, and chord modifier
state separate:

- `PadMode`: `SELECT` or `STEPS`.
- `MelodicPickerMode`: `NOTES` or `CHORDS`.
- `OverlayMode`: `NONE` or `SCALE_KEY`.
- Scale catalog state: the normalized catalog built from Live plus fallback,
  the active scale name, the active scale's bank, and the overlay's current
  bank index. The overlay opens in the active scale's bank and re-synchronizes
  its bank when Live reports an external scale change.
- Chord formula state: separate retained formula indices for the
  scale-bound family (8 formulas, default Triad) and Chromatic family
  (15 formulas, default Major), plus shared inversion (`0`, `1`, `2`,
  default root). The active family is derived from the active scale:
  intervals `0`-`11` select Chromatic, other scales select scale-bound.
  Formula indices and inversion are retained across TYPE, track, clip,
  root, and scale changes, and reset only when the script reloads.
- TYPE gesture state: press timestamp, hold threshold (`TYPE_HOLD_SECONDS =
  0.5`), and whether the hold already fired.

Event dispatch routes each event through the active page/overlay rules:

- Pad press/release: overlay root selection while `SCALE_KEY`, otherwise the
  active Select or Steps pad behavior.
- Button press: `TYPE` enters the gesture state machine; in the overlay,
  `S3`/`S4` switch scale banks, blocked controls report one status, and
  global/device controls run normally.
- Button release: `TYPE` resolves tap/hold; other button releases are
  ignored.
- Encoder turn: cycles scales within the current bank in the overlay;
  otherwise the active Select/Steps selection behavior.
- Knobs and faders: always live.
- Refresh: re-reads Live and keeps the overlay open while still in Melodic
  mode, including after external scale/root changes, and rebuilds the scale
  catalog and synchronized overlay bank.
- Tick: besides playback feedback and TYPE hold timing, the shell's periodic
  tick polls Live's root note, scale name, and scale intervals in Melodic
  mode. An external change takes the same refresh/reset path as an explicit
  refresh and keeps an open overlay synchronized, so detection does not
  depend on optional Song scale listeners.

## 4. TYPE tap and hold rules

`TYPE` uses press and release events plus the controller clock/tick path:

1. Pressing `TYPE` in Melodic Select starts tracking; it does not toggle the
   picker yet.
2. Releasing before 0.5 s is a **tap** and toggles Notes <-> Chords.
3. Holding for at least 0.5 s, detected on `tick()` (the 50 ms playback poll
   and song-time listener), opens the Scale/Key overlay once.
4. Releasing after a hold does nothing; the overlay stays open.
5. In the overlay, a short `TYPE` tap exits back to the previous picker and
   active selection. Holding `TYPE` in the overlay does nothing.
6. In Drum mode or Steps mode, pressing `TYPE` reports
   `F1Main: TYPE requires Melodic Select mode`; tap and hold do not change
   state or enter the overlay.
7. No other button has a long-press gesture. Button releases other than
   `TYPE` are ignored.

## 5. Scale catalog, banks, and Scale/Key overlay behavior

### 5.1 Live scale catalog

The controller reads the available scale catalog through the Live backend
adapter. The adapter calls Live's song scale catalog API
(`Song.get_all_scales_ordered()`, with a defensive fallback lookup on
`Live.Song`) and never lets a missing or failing call crash the script.

Catalog normalization rules:

- Accept name/interval entries with a non-empty name and a non-empty,
  sorted, duplicate-free list of integer 12-TET intervals in `0`-`11` that
  includes `0`. Arrays that are unsorted, contain duplicates, miss `0`, or
  contain non-integers are malformed.
- Keep the first occurrence of duplicate names (case-insensitive,
  preserving the first spelling) and discard malformed entries.
- If the normalized result is empty, use the built-in fallback catalog. The
  fallback contains Chromatic and every Main and Pentatonic/Blues/Symmetric
  bank scale with standard intervals.
- Synthesize `Chromatic` with intervals `0`-`11` when the catalog does not
  expose it.
- If Live's active scale name and intervals are valid but the name is
  missing from the catalog, inject that active scale into the Other bank so
  it stays selectable and has a code.

### 5.2 Three scale banks and global indices

The catalog is ordered into three banks:

1. **Main:** Major, Minor, Dorian, Phrygian, Lydian, Mixolydian, Locrian,
   Harmonic Minor, Melodic Minor.
2. **Pentatonic/Blues/Symmetric:** Major Pentatonic, Minor Pentatonic, Minor
   Blues, Whole Tone, Half-whole Diminished, Whole-half Diminished,
   Chromatic.
3. **Other:** every remaining catalog scale sorted case-insensitively by
   name, plus an injected unknown active scale.

Curated entries not present in the catalog are skipped. Every catalog scale
appears in exactly one bank. The global scale index is 1-based across the
ordered banks: Main entries, then Pentatonic/Blues/Symmetric entries, then
Other entries. The active scale's bank is derived from its catalog entry; an
unrecognized or injected active scale belongs to Other.

### 5.3 Overlay root and scale selection

- Entry is only from Melodic Select. Entering releases any held pad audition
  notes safely through the bridge and clears held pad/step state, then shows
  the active scale's global index code transiently.
- Pads 1-12 select root pitch classes C through B in normal Select pad order
  (bottom-left pad 1 = C, top-right pad 12 = B). Pads 13-16 are off and
  inert.
- Selecting a root shows its numeric code `1`-`12` transiently. Selecting
  the already-active root shows its code without writing Live and without
  resetting the picker window or active selection.
- Encoder turn cycles scales within the current bank with wrap-around.
  Positive delta moves forward, negative delta moves backward. Each selected
  scale shows its global index code transiently.
- `S3`/`S4` switch to the previous/next bank cyclically, skip empty banks,
  and select the first scale in the destination bank. The new scale's global
  index code is shown transiently.
- Selecting the already-active scale shows its code without writing Live
  and without resetting the picker window or active selection.
- Root and scale changes write Live through the safe backend operations
  (`set_song_root_note` and `set_song_scale_name`), which validate and read
  back the value. Success refreshes the controller from Live, resets the
  Melodic picker window to the octave-3 root and the default selection
  (scale root in Notes, degree-1 chord in Chords), and re-renders pads, LEDs,
  and presence hints. Chord formula family indices and shared inversion are
  retained and existing clip notes are never transposed or rewritten. On
  very short scales the octave-3 root stays the window start and default
  pad 0; pads whose notes fall outside MIDI `0`-`127` are off and
  unavailable.
- A failed root write reports
  `F1Main: failed to set song root note`. A failed scale write reports
  `F1Main: failed to set song scale name`. Both leave Live and the F1
  scale/root and selection state unchanged and keep the overlay open for
  retry; no attempted code is shown.
- External Live scale or root changes observed through Live scale
  listeners, an explicit refresh, or the periodic tick poll apply the same
  reset behavior. If the overlay is open it stays open and re-synchronizes
  its current bank and scale; the next user action renders the new state.
- Overlay colours: selected root pad bright warm yellow
  (`BRIGHT_WARM_YELLOW`), other root pads dim blue (`DIM_BLUE`), pads
  13-16 off.
- Exiting with no root or scale change restores the previous picker,
  selection, and pad colours.

## 6. Blocked controls and status messages

| Situation | Message |
|---|---|
| Overlay active; `BROWSE`, `SIZE`, `S1`, `S2`, or encoder push pressed | `F1Main: Scale/Key overlay is active; tap TYPE to exit` |
| Root write to Live failed | `F1Main: failed to set song root note` |
| Scale write to Live failed | `F1Main: failed to set song scale name` |
| `TYPE` pressed in Drum mode or Steps mode | `F1Main: TYPE requires Melodic Select mode` |
| `S1`/`S2` outside Melodic Chords Select | `F1Main: S1/S2 require Melodic Chords Select mode` |

Overlay live controls keep their normal behavior: `SYNC`, `CAPTURE`, `QUANT`,
`REVERSE`, knobs, and faders. `CAPTURE` in the overlay still starts/stops
Select-mode recording without closing the overlay. Overlay `S3`/`S4` and
encoder turn belong to the overlay scale controls and never fall through to
device banks or normal selection scrolling.

## 7. Numeric display code tables

The display is numeric only. Transients last about 0.8 s; the latest value
wins and the last value remains after expiry. Errors and blocked controls do
not use display codes.

### 7.1 Overlay root pitch codes

| Code | Root | Code | Root |
|---:|---|---:|---|
| 1 | C | 7 | F# / Gb |
| 2 | C# / Db | 8 | G |
| 3 | D | 9 | G# / Ab |
| 4 | D# / Eb | 10 | A |
| 5 | E | 11 | A# / Bb |
| 6 | F | 12 | B |

Pad number and root code match in the overlay: pad 1 is C / code `1`,
through pad 12 is B / code `12`.

### 7.2 Scale catalog index codes

Overlay entry, encoder scale selection, and bank switching show the scale's
1-based global index across the ordered catalog (Main, then
Pentatonic/Blues/Symmetric, then Other sorted case-insensitively). With the
built-in fallback catalog or a Live catalog containing every curated entry,
the codes are:

| Code | Bank | Scale | Code | Bank | Scale |
|---:|---|---|---:|---|---|
| 1 | Main | Major | 9 | Main | Melodic Minor |
| 2 | Main | Minor | 10 | Penta/Sym | Major Pentatonic |
| 3 | Main | Dorian | 11 | Penta/Sym | Minor Pentatonic |
| 4 | Main | Phrygian | 12 | Penta/Sym | Minor Blues |
| 5 | Main | Lydian | 13 | Penta/Sym | Whole Tone |
| 6 | Main | Mixolydian | 14 | Penta/Sym | Half-whole Diminished |
| 7 | Main | Locrian | 15 | Penta/Sym | Whole-half Diminished |
| 8 | Main | Harmonic Minor | 16 | Penta/Sym | Chromatic |

Any Live scales not in the curated banks occupy the Other bank from code 17
onward in case-insensitive alphabetical order, for example a catalog with
one extra scale `Zeta` gives `Zeta` code `17`. If Live's catalog omits a
curated scale, later codes shift down accordingly. An injected unknown
active scale joins Other in alphabetical order for as long as it is active.
Selecting the already-active scale still shows its code.

### 7.3 Other V1/V2 numeric codes (current)

| Event | Display value | Meaning |
|---|---|---|
| Select pad press or encoder scroll (Drum) | `1`-`16` | Local pad number in the 16-pad window |
| Select pad press or encoder scroll (Melodic) | `1`-`N` | Scale degree of the note or chord root |
| `S1` in Chords Select | `1`-`8` or `1`-`15` | 1-based formula index within the active family (scale-bound 1-8, Chromatic 1-15); wraps to `1` |
| `S2` in Chords Select | `0`, `1`, `2` | Chord inversion: root, first, second |
| `SIZE` | `1`, `2`, `3`, `4` | Armed step parameter: Velocity, Gate/Length, Pitch (Melodic only), Nudge |
| `QUANT` | `0`, `4`, `8`, `108`, `16`, `116`, `32` | Off, 1/4, 1/8, 1/8T, 1/16, 1/16T, 1/32 |
| `S3`/`S4` outside overlay | `1`-`NN` | Device parameter bank number |
| Overlay scale entry, scale cycle, bank switch | `1`-`NN` | 1-based global scale catalog index |
| Held-step edit | Parameter value | Velocity 0-127, Gate 1-16, Pitch degree 1-N, Nudge 0-99 |

### 7.4 Chord formula indices (S1 in Chords Select)

`S1` cycles the active family's formulas in the order below with
wrap-around and shows the 1-based formula index transiently (scale-bound
`1`-`8`; Chromatic `1`-`15`). Each family retains its own selected index;
inversion is shared. A fresh script load starts on scale-bound `1 Triad` and
Chromatic `1 Major` with inversion `0`.

Scale-bound formulas (offsets are scale degrees above the chord root; `N`
is the scale degree count):

| Index | Formula | Offsets | S1 LED |
|---:|---|---|---|
| 1 | Triad | `0, 2, 4` | Off |
| 2 | Seventh | `0, 2, 4, 6` | Bright |
| 3 | Ninth | `0, 2, 4, 6, 8` | Bright |
| 4 | Sus4 | `0, 3, 4` | Off |
| 5 | Fifth | `0, 4` | Off |
| 6 | Third | `0, 2` | Off |
| 7 | 1-4-7 | `0, 3, 6` | Bright |
| 8 | Octave | `0, N` | Off |

Chromatic formulas (scale intervals `0`-`11`; offsets are fixed semitone
intervals above the chord root):

| Index | Formula | Offsets | S1 LED |
|---:|---|---|---|
| 1 | Major | `0, 4, 7` | Off |
| 2 | Minor | `0, 3, 7` | Off |
| 3 | Sus4 | `0, 5, 7` | Off |
| 4 | Major 7 | `0, 4, 7, 11` | Bright |
| 5 | Minor 7 | `0, 3, 7, 10` | Bright |
| 6 | Dominant 7 | `0, 4, 7, 10` | Bright |
| 7 | Dominant 9 | `0, 4, 7, 10, 14` | Bright |
| 8 | Minor 7b5 | `0, 3, 6, 10` | Bright |
| 9 | Diminished 7 | `0, 3, 6, 9` | Bright |
| 10 | Augmented | `0, 4, 8` | Off |
| 11 | Octave | `0, 12` | Off |
| 12 | Perfect 4 | `0, 5` | Off |
| 13 | Perfect 5 | `0, 7` | Off |
| 14 | Quartal | `0, 5, 10, 15` | Bright |
| 15 | Trichord | `0, 5, 11` | Off |

`S1` LED is bright exactly for the seventh/extended rows marked Bright and
off for all other rows. `S2` keeps cycling root -> 1st -> 2nd -> root and
shows `0`/`1`/`2`.

### 7.5 Inversion display codes (S2 in Chords Select)

| Code | Inversion | Voicing rule |
|---:|---|---|
| `0` | Root position | Notes in formula order as written |
| `1` | First inversion | Lowest chord tone raised by an octave; collisions resolved by raising further octaves; falls back to root position if the raised voicing exceeds MIDI `0`-`127` |
| `2` | Second inversion | Two lowest chord tones raised by octaves with collision resolution; falls back to root position if the raised voicing exceeds MIDI `0`-`127` |

`S2` cycles `0` -> `1` -> `2` -> `0` and shows each new code transiently.
The inversion is shared by both formula families and retained across TYPE,
track, clip, root, and scale changes; it resets to `0` only on script reload.
It is not shown outside Melodic Chords Select.

### 7.6 Chord voicing rules

- The 16 Chords pads are 16 consecutive scale-degree chord roots across
  octaves; short scales repeat their degree cycle. Pads whose root-position
  voicing cannot fit MIDI `0`-`127` are unavailable/off.
- Formula notes are strictly ascending and duplicate-free. Inversion `1`
  raises the lowest chord tone by an octave; inversion `2` raises the two
  lowest chord tones by an octave, resolving collisions by raising further
  octaves. If the raised voicing cannot fit MIDI `0`-`127`, the voicing
  falls back to root position. If root position itself is outside range,
  the pad is unavailable/off.
- Changing formula or inversion keeps the active pad index when its new
  voicing is valid, otherwise falls back to pad `0` when valid, otherwise
  clears the active selection. Pressing an unavailable chord pad reports
  `F1Main: no active selection` and does not audition or change selection.
- The active chord voicing, pad colours/presence hints (complete current
  voicing at a step anywhere in the selected clip), bridge audition, and
  Steps add/remove matching all use the current formula and inversion.
  Existing clip notes are never rewritten or transposed by formula,
  inversion, root, or scale changes.

## 8. Pad colour roles and precedence

Palette values are the verified F1 Indexed mappings in
`F1Main/feedback.py` (`PAD_COLOUR_MIDI_VALUES`). No arbitrary RGB values are
used.

### 8.1 Role precedence

For Melodic Select, role precedence is:

**active selection > tonic/root > clip presence > normal in-scale > unavailable/off.**

The active selection is always bright green and overrides tonic and presence
colours. Tonic/root semantics use the scale degree number, not every pad that
happens to share the root pitch class: a pad is tonic when its absolute scale
degree has degree number `1` (across all octaves and degree cycles).

- **Melodic Notes:** tonic/root pitch pads (scale degree 1 across octaves)
  use bright warm yellow when inactive and not present in the clip; tonic
  pads present in the clip but inactive use dim warm yellow; non-tonic
  in-scale pads use dim blue; non-tonic clip-present pads use dim green;
  out-of-range pads are off.
- **Melodic Chords:** tonic chord-root pads (chord-root degree 1 across
  octaves) use bright warm yellow when inactive and the complete current
  tonic chord voicing is not in the clip; they use dim warm yellow when that
  voicing is present but inactive; non-tonic chord pads use dim blue;
  non-tonic chord pads whose complete current formula/inversion voicing is
  present use dim green; unavailable pads are off.
- **Scale/Key overlay root selector:** the selected root pad uses bright warm
  yellow, the other root pads 1-12 use dim blue, and pads 13-16 are off.
- **Drum Select and Steps:** colours and precedence are unchanged from V1.

### 8.2 Semantic palette table

| Role | Palette entry | Raw MIDI | Where used |
|---|---|---:|---|
| Off/unavailable | `OFF` | 0 | Empty pads, out-of-range or unavailable pads, overlay pads 13-16, empty Drum Rack pads |
| Normal in-scale / inactive available | `DIM_BLUE` | 44 | Melodic non-tonic in-scale pads; Drum other populated pads; overlay non-selected root pads |
| Non-tonic clip presence, inactive | `DIM_GREEN` | 28 | Melodic Notes non-tonic clip-present pads; Melodic Chords non-tonic pads with complete current voicing present; Drum populated present pads |
| Tonic/root present, inactive | `DIM_WARM_YELLOW` | 16 | Melodic Notes tonic pads present in clip; Melodic Chords degree-1 chord-root pads with complete current voicing present |
| Active selection / Steps ON | `BRIGHT_GREEN` | 30 | Select active note/chord/drum pad; Steps active selection ON step |
| Reserved | `BRIGHT_WHITE` | 70 | Defined in palette; not emitted |
| Tonic/root inactive, not present | `BRIGHT_WARM_YELLOW` | 18 | Melodic Notes tonic pads not in clip; Melodic Chords degree-1 chord-root pads without complete current voicing in clip; Scale/Key overlay selected root |
| Held step | `CYAN` | 38 | Steps held pad |
| Playhead | `PLAYHEAD` | 22 | Steps current playing step |
| Other/partial step notes | `DIM_BLUE_GREY` | 68 | Steps with notes not matching the active selection |

Steps precedence stays: held cyan > playhead > active ON bright green >
other-notes dim blue-grey > off. Drum precedence stays: active populated
voice bright green > populated present dim green > populated dim blue >
empty off (an active empty pad stays off).

## 9. Verification

The controller seam tests in `tests/test_control_framework.py` cover the TYPE
gesture, overlay entry/exit and held-audition release, overlay root mapping,
colours, codes, same-root no-op, failure/retry, refresh and tick-driven
external root changes, overlay modality, and clip-note preservation.
`tests/test_pad_colours.py` covers the
final role-based colour palette, Melodic Notes tonic/root and presence
precedence, short-scale degree cycles, Melodic Chords tonic chord-root roles
and current formula/inversion voicing presence, and active-selection
precedence; `tests/test_midi_output.py` covers the Indexed MIDI palette
mapping. `tests/test_scale_selection.py` covers
overlay scale entry codes, encoder cycling with wrap, S3/S4 bank switching
and empty-bank skipping, Other sorting, unknown active-scale injection,
case-insensitive duplicate scale merging, scale write failure/retry,
successful scale reset with retained chord
formula/inversion state and untouched clip notes, short-scale reset with
off out-of-range pads, arbitrary interval counts, and refresh/tick-driven
external scale synchronization. The MIDI translation and shell seams cover
button release forwarding and scale-listener plus tick-poll refresh
(`tests/test_midi_translation.py`, `tests/test_live_shell.py`).
`tests/test_fake_live.py` covers scale catalog retrieval, normalization,
duplicates, malformed entries, fallback, Chromatic synthesis, safe
scale-name writes, and root write validation/readback. `tests/test_chord_modifiers.py`
covers both formula families' exact order/offsets, 1-based display indices,
S1 wrap and LED rule, S2 inversion cycle, separate family index and shared
inversion retention across TYPE/track/clip/root/scale changes, reload
defaults, 16-pad consecutive-degree roots and short scales, MIDI-bound
voicing/inversion fallback and unavailable-pad status, presence hints,
Steps add/remove matching, and S1/S2 unavailability. Manual Live 12.1.11 /
F1 hardware verification for the TYPE hold threshold, overlay gesture, scale
banks/codes, scale writes, root colours, chord formulas, voicing/presence,
and display codes is listed in the
[manual verification checklist](manual-verification-checklist.md).
