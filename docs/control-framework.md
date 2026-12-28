# Control Framework and Quick Reference (V2)

> **Current implementation notice.** This baseline V2 reference is retained
> for historical context (TYPE gesture, Scale/Key overlay, scale banks,
> chord formulas, palette roles). Several details are superseded by the
> [Current F1 Sequencer Reference](current-features.md): device banks switch
> with CAPTURE + encoder (per-track/device memory, value scaling, display
> parameters); S3/S4 jump the whole 16-note window by an octave in Melodic and Drum Select / are overlay scale-bank selectors
> / Steps page buttons; Steps mode has 64 steps, page copy, event editing,
> mode-dependent SIZE defaults, Gate sub-steps 25/50/75 and Slide; track
> context follows highlighted clip slots with startup selected-track
> precedence; and the TB-303 rack preset documents rack macro controls. The
> **Session controls** (isolated CC 44–81, Session/Track/Device/Mixer layers,
> native session window, clip color/state mirroring, lane pan/stop,
> detail-view toggle) are documented in current-features.md section 7 and
> setup.md section 7.7. In the current template these live on the Controller
> Editor Basic page (F1 startup), while the step/select controls (CC 2–43)
> live on the Controller Editor Shift page.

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
  - `CAPTURE` (CC 14) toggles Select-mode recording on tap/release; hold +
    encoder changes device parameter banks (reports the existing Steps-mode
    unavailable status on a Steps tap).
  - `QUANT` (CC 13) cycles record quantization.
  - `REVERSE` (CC 15) calls Live undo.
  - `SIZE` (CC 17) cycles the armed step parameter in normal mode and is
    blocked in the overlay.
  - Knobs K1-K4 (CC 2-5) and faders F1-F4 (CC 6-9) control the current
    context device parameter bank with value scaling, show normalized values
    on the display, and stay live in the overlay.
  - `CAPTURE` + encoder changes device parameter banks; `S3`/`S4` (CC 39-40)
    are Select octave / overlay scale-bank / Steps page controls.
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
| S3/S4 | Whole 16-note window octave down/up | Whole 16-pad window octave down/up | Page 1–4 select | Scale bank -/+ (skip empty banks, select first scale) |
| SIZE | Armed step parameter | Armed step parameter | Armed step parameter | Blocked with status |
| CAPTURE | Record toggle on release tap | Record toggle on release tap | Existing Steps unavailable status on tap | Record toggle on tap; hold + encoder switches device bank |
| SYNC / QUANT / REVERSE | Live | Live | Live | Live |
| Pads | Drum picker/audition | Note/chord picker/audition | Step toggle / held step | Pads 1-12 root C-B; 13-16 inert |
| Encoder turn | Scroll active drum pad | Scroll active selection | Scroll selection or edit held step | Cycle scale in current bank with wrap |
| Encoder push | Audition active selection | Audition active selection | Audition active selection | Blocked with status |
| Knobs/faders | Context device bank (value scaling, display value) | Context device bank (value scaling, display value) | Context device bank (value scaling, display value) | Context device bank (value scaling, display value) |
| CAPTURE + encoder | Device bank +/- | Device bank +/- | Device bank +/- | Device bank +/- |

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
  its bank when the active clip or pending scale changes.
- Per-clip scale state: when a MIDI clip is selected, the active scale and
  root come from that clip (`Clip.root_note`, `Clip.scale_name`,
  `Clip.scale_intervals`). When no MIDI clip is selected, the controller keeps
  a working/pending root and scale (seeded from the global Song scale on
  first load). Selecting clips adopts their scale into the working state;
  newly created empty clips inherit the working scale. The global Song scale
  and root are never modified by the overlay.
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
  mode, including after external selected-clip scale/root changes, and
  rebuilds the scale catalog and synchronized overlay bank.
- Tick: besides playback feedback and TYPE hold timing, the shell's periodic
  tick polls the selected clip's scale state (or the pending working state)
  in Melodic mode. An external clip scale/root change or newly created clip
  takes the same refresh/reset path as an explicit refresh and keeps an open
  overlay synchronized. Song scale listeners are no longer required.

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
- When the catalog does not expose `Chromatic`, synthesize it with intervals
  `0`-`11` so the Chromatic chord-formula family remains reachable. Live
  12.4's global scale list has no settable `Chromatic` entry; selecting the
  synthesized Chromatic in the overlay keeps it as an F1-local 12-tone mode
  (Live's root note still supplies the root; Live's global scale name and
  intervals remain unchanged) and selecting any Live scale exits that local
  mode. An external Live scale change also exits it; an external root change
  updates the root and keeps Chromatic active. Log message when entering
  local mode: `F1Main: Chromatic scale active locally; Live global scale
  unchanged`.
- If Live's active scale name and intervals are valid but the name is
  missing from the catalog, inject that active scale into the Other bank so
  it stays selectable and has a code.

### 5.2 Three scale banks and global indices

The catalog is ordered into three banks:

1. **Main:** Major, Minor, Dorian, Phrygian, Lydian, Mixolydian, Locrian,
   Harmonic Minor, Melodic Minor.
2. **Pentatonic/Blues/Symmetric:** Major Pentatonic, Minor Pentatonic, Minor
   Blues, Whole Tone, Half-whole Dim., Whole-half Dim.,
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
- With a MIDI clip selected, root and scale changes write that clip through
  the safe backend operations (`set_selected_clip_root_note` and
  `set_selected_clip_scale_name`), which validate and read back the value.
  With an empty slot or non-MIDI slot selected, the change updates the F1
  working/pending scale without writing Live. Success resets the Melodic
  picker window to the octave-3 root and the default selection (scale root in
  Notes, degree-1 chord in Chords), and re-renders pads, LEDs, and presence
  hints. Chord formula family indices and shared inversion are retained and
  existing clip notes are never transposed or rewritten. On very short scales
  the octave-3 root stays the window start and default pad 0; pads whose
  notes fall outside MIDI `0`-`127` are off and unavailable.
- **Pending/clip inheritance:** selecting an existing MIDI clip adopts its
  root/scale into the working scale without overwriting it. When a new empty
  MIDI clip is created while the F1 working scale differs (F1 Steps/CAPTURE
  creation or an externally created empty clip in the selected slot), the
  working root/scale is written into the new clip before notes are added;
  the picker then uses that clip scale. Selecting another existing clip with
  notes never overwrites that clip. `Song.root_note` and `Song.scale_name`
  are never changed by these operations.
- Selecting a synthesized `Chromatic` when Live rejects the clip scale write
  activates F1-local Chromatic mode instead of reporting a scale-write
  failure: the overlay stays open, shows Chromatic's catalog code, leaves the
  clip's raw Live scale unchanged, and resets the picker to octave-3 root /
  degree 1 as for any other scale change. Selecting another scale writes the
  clip (or pending state) and leaves local mode; an external clip scale
  change leaves it too. With no MIDI clip selected, Chromatic is held as the
  pending local scale for the next clip.
- A failed clip root write reports
  `F1Main: failed to set clip root note`. A failed non-Chromatic clip scale
  write reports `F1Main: failed to set clip scale name`. Both leave Live/clip
  and F1 selection state unchanged and keep the overlay open for retry; no
  attempted code is shown.
- External selected-clip scale or root changes observed through an explicit
  refresh or the periodic tick poll apply the same reset behavior. If the
  overlay is open it stays open and re-synchronizes its current bank and
  scale; the next user action renders the new state.
- Overlay colours: selected root pad bright warm yellow
  (`BRIGHT_WARM_YELLOW`), other root pads dim blue (`DIM_BLUE`), pads
  13-16 off.
- Exiting with no root or scale change restores the previous picker,
  selection, and pad colours.

## 6. Blocked controls and status messages

| Situation | Message |
|---|---|
| Overlay active; `BROWSE`, `SIZE`, `S1`, `S2`, or encoder push pressed | `F1Main: Scale/Key overlay is active; tap TYPE to exit` |
| Clip root write failed | `F1Main: failed to set clip root note` |
| Clip scale write failed | `F1Main: failed to set clip scale name` |
| `TYPE` pressed in Drum mode or Steps mode | `F1Main: TYPE requires Melodic Select mode` |
| `S1`/`S2` outside Melodic Chords Select | `F1Main: S1/S2 require Melodic Chords Select mode` |

Overlay live controls keep their normal behavior: `SYNC`, `CAPTURE`, `QUANT`,
`REVERSE`, knobs, and faders. A `CAPTURE` tap in the overlay still
starts/stops Select-mode recording without closing the overlay; `CAPTURE` held
plus encoder turn changes device parameter banks. Plain overlay `S3`/`S4` and
encoder turn belong to the overlay scale controls and never fall through to
device banks or normal selection scrolling.

### 6.1 Informational status-bar messages

Successful state changes also write a short informational message to Live's
status bar via `ControlSurface.show_message`, independent of the persistent
error/blocked `status_message` path and never to the 7-segment display.
Examples:

- `F1: Scale/Key overlay — C Major (scale 1, root 1) (tap TYPE to exit)`
- `F1: Root D (3) — clip` or `F1: Root D (3) — pending clip`
- `F1: Scale Minor (2) — clip` / `— pending clip` / `— local mode`
- `F1: Chords picker — C Major (scale 1, root 1)`
- `F1: Chord formula 2 Seventh — C Major (scale 1, root 1)`
- `F1: Chord inversion 1 (first inversion)`
- `F1: Note D3 (degree 2) — C Major (scale 1, root 1)`
- `F1: Clip scale — C Minor (scale 2, root 1)` / `F1: Pending scale — ...`
- `F1: New clip inherited C Minor`
- `F1: Chromatic (16) local mode — clip scale unchanged`

Errors and blocked controls still go through `_report_status` and are the
last status-bar message for that action. Informational messages are not
logged individually to `Log.txt`; the persistent `status_message` remains
the error/blocked status.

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
| 6 | Main | Mixolydian | 14 | Penta/Sym | Half-whole Dim. |
| 7 | Main | Locrian | 15 | Penta/Sym | Whole-half Dim. |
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
| `CAPTURE` + encoder (device bank) | `1`-`N` | Device parameter bank number (status shows curated/default bank name and parameter names) |
| Knob/fader continuous write | `0`-`127` | Normalized device parameter value (status `F1: <name> — <value>`) |
| Knob/fader quantized write | `1`-`N` | 1-based option in the parameter's `value_items` (status shows option name) |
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
case-insensitive duplicate scale merging, clip scale write failure/retry,
successful scale reset with retained chord
formula/inversion state and untouched clip notes, short-scale reset with
off out-of-range pads, arbitrary interval counts, and refresh/tick-driven
external clip scale synchronization. `tests/test_clip_scale.py` covers
selected-clip root/scale writes without touching Song or other clips,
adoption of existing clips, pending scale across empty slots/tracks, new
clip inheritance for Steps/CAPTURE/external creation, local Chromatic for
pending clips, external clip changes, and informational status-bar
messages. The MIDI translation and shell seams cover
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
and display codes was listed in the manual verification checklist
(removed in the 2026-12-27 F1Main cleanup; see git history).


## 9. Shift page ownership matrix (current)

The Shift page had its own isolated CC map (legacy F1Main setup guide,
removed 2026-12-27) and feedback
page (Shift CS 44–81). This matrix summarizes ownership; see
current-features.md section 7 for full details and status messages.

| Control | Session mode (default) | Track/Device mode (BROWSE) | TYPE override |
|---|---|---|---|
| Pads | Clip Grid: launch/restart existing clip from start; clip colors/state | Track Controls: Arm, Solo, Track Activator, Select Track | Pads stay on current pad layer |
| F1–F4 | Mixer: visible lane track volumes (value scaling) | Device Controls: selected device parameters 5–8 | K/F layer changes only |
| K1–K4 | Mixer: selected send slot for visible lanes (value scaling) | Device Controls: selected device parameters 1–4 | K/F layer changes only |
| Encoder turn | Session Window horizontally one track | Same horizontal navigation | Same horizontal navigation |
| BROWSE + encoder | Session Window vertically one scene; suppresses BROWSE tap | Same vertical navigation | Same vertical navigation |
| BROWSE tap | Switch to Track/Device mode (pads + K/F pair) | Switch to Session mode (pads + K/F pair) | Pairs/overrides layers |
| TYPE tap | Override K/F to Device Controls | Override K/F to Mixer | Toggle K/F layer |
| SIZE + encoder | Cycle send slot (Send A/B/...); wrap | Cycle devices depth-first incl. rack chains; wrap | Context is current K/F layer |
| SIZE tap | Show current send slot | Show current device + bank | Context is current K/F layer |
| CAPTURE + encoder | Safe no-op with layer status; suppresses record tap | Previous/next parameter bank; suppresses record tap | Context is current K/F layer |
| CAPTURE tap release | Toggle recording | Toggle recording | Toggle recording |
| S1–S4 tap release | Stop lane track clip (if encoder not turned) | Same | Same |
| S1–S4 + encoder | Lane pan for visible tracks 1–4 | Lane pan for visible tracks 1–4 | Lane pan in all layers |
| ENCODER_PUSH | Stop All Clips | Stop All Clips | Stop All Clips |
| REVERSE tap | Clip/Device detail view toggle (LED off/dim/bright) | Same | Basic REVERSE remains undo |
| SYNC / QUANT | Play-stop / record quantization (Shift display CC 81) | Same | Same |
