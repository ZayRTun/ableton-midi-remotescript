# Control Framework and Quick Reference (V2)

This reference defines the F1 control layers, ownership rules, TYPE
tap/hold gesture, modal Scale/Key overlay, blocked-control feedback, and
numeric display codes. It applies to the `F1Main` Remote Script.

> **Implementation status.** Ticket #16 delivers the control-framework
> dispatch, button-release forwarding, TYPE tap/hold gesture, the Scale/Key
> overlay with root-note selection, overlay colours, overlay modality, and
> safe root-note writes. Scale catalog/bank switching (encoder turn and
> S3/S4 in the overlay) and chord formulas arrive in later V2 tickets. Until
> then those overlay controls are deliberate safe no-ops. In Chords Select,
> S1 still toggles the diatonic seventh until the formula selector replaces
> it.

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
  - `S3`/`S4` (CC 39-40) change device banks in normal mode and become scale
    bank navigation in the overlay (safe no-ops until the scale-bank ticket).
- **Page control:** `BROWSE` (CC 18) toggles Select and Steps. Its LED is
  bright in Steps and off in Select.
- **Select page:** pads choose and audition; the encoder scrolls the active
  selection; `TYPE` tap toggles Notes and Chords, and `TYPE` hold opens the
  Scale/Key overlay; `S1` toggles the chord seventh (later: chord formula);
  `S2` cycles chord inversion.
- **Steps page:** pads toggle steps; a held pad plus encoder edits the armed
  step parameter; encoder with no held step scrolls the selection; `TYPE`,
  `S1`, and `S2` remain unavailable with their existing status messages.
- **Modal Scale/Key overlay:** pads 1-12 select root notes C-B; pads 13-16
  are off and inert; encoder turn cycles scales in the current bank (later);
  `S3`/`S4` switch scale banks (later); `TYPE` tap exits; `TYPE` hold has no
  further action. Transport, capture, quantize, undo, knobs, and faders stay
  live. `BROWSE`, `SIZE`, `S1`, `S2`, and encoder push are blocked. Encoder
  push is inert before auditioning.

The overlay opens only from Melodic Select, in either Notes or Chords. It is
not available from Drum Select or from Steps mode.

## 2. Control ownership matrix

| Control | Select (Drum) | Select (Melodic Notes/Chords) | Steps | Scale/Key overlay |
|---|---|---|---|---|
| BROWSE | Toggle to Steps | Toggle to Steps | Toggle to Select | Blocked with status |
| TYPE tap | Unavailable status | Toggle Notes <-> Chords | Unavailable status | Exit overlay |
| TYPE hold | Unavailable status | Open overlay | Unavailable status | No further action |
| S1 | Unavailable status | Chord seventh toggle (later: formula); unavailable in Notes | Unavailable status | Blocked with status |
| S2 | Unavailable status | Inversion cycle in Chords; unavailable in Notes | Unavailable status | Blocked with status |
| S3/S4 | Device bank -/+ | Device bank -/+ | Device bank -/+ | Scale bank -/+ (safe no-op until scale-bank ticket) |
| SIZE | Armed step parameter | Armed step parameter | Armed step parameter | Blocked with status |
| CAPTURE | Record toggle | Record toggle | Existing Steps unavailable status | Live |
| SYNC / QUANT / REVERSE | Live | Live | Live | Live |
| Pads | Drum picker/audition | Note/chord picker/audition | Step toggle / held step | Pads 1-12 root C-B; 13-16 inert |
| Encoder turn | Scroll active drum pad | Scroll active selection | Scroll selection or edit held step | Cycle scale in bank (safe no-op until scale-bank ticket) |
| Encoder push | Audition active selection | Audition active selection | Audition active selection | Blocked with status |
| Knobs/faders | Device parameters | Device parameters | Device parameters | Device parameters |

All unavailable or blocked actions use the existing status path: the message
is stored on the controller, logged with `log_message`, and shown in Live's
status bar with `show_message`. Errors and blocked controls never use the
numeric 7-segment display.

## 3. Explicit state

The controller keeps page, picker, overlay, and chord modifier state separate:

- `PadMode`: `SELECT` or `STEPS`.
- `MelodicPickerMode`: `NOTES` or `CHORDS`.
- `OverlayMode`: `NONE` or `SCALE_KEY`.
- Chord modifier state: seventh flag and inversion (`0`, `1`, `2`).
- TYPE gesture state: press timestamp, hold threshold (`TYPE_HOLD_SECONDS =
  0.5`), and whether the hold already fired.

Event dispatch routes each event through the active page/overlay rules:

- Pad press/release: overlay root selection while `SCALE_KEY`, otherwise the
  active Select or Steps pad behavior.
- Button press: `TYPE` enters the gesture state machine; in the overlay,
  blocked controls report one status, the S3/S4 and encoder placeholders are
  inert, and global/device controls run normally.
- Button release: `TYPE` resolves tap/hold; other button releases are
  ignored.
- Encoder turn: inert in the overlay, otherwise the active Select/Steps
  selection behavior.
- Knobs and faders: always live.
- Refresh: re-reads Live and keeps the overlay open while still in Melodic
  mode, including after external scale/root changes.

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

## 5. Scale/Key overlay behavior

- Entry is only from Melodic Select. Entering releases any held pad audition
  notes safely through the bridge and clears held pad/step state.
- Pads 1-12 select root pitch classes C through B in normal Select pad order
  (bottom-left pad 1 = C, top-right pad 12 = B). Pads 13-16 are off and
  inert.
- Selecting a root shows its numeric code `1`-`12` transiently. Selecting
  the already-active root shows its code without writing Live and without
  resetting the picker window or active selection.
- A root change writes Live's song root through the safe backend operation.
  Success refreshes the controller from Live, resets the Melodic picker
  window to the octave-3 root and the default selection (scale root in Notes,
  degree-1 chord in Chords), and re-renders pads, LEDs, and presence hints.
  Existing clip notes are never transposed or rewritten.
- A failed root write reports
  `F1Main: failed to set song root note`, leaves Live and the F1 scale/root
  and selection unchanged, and keeps the overlay open for retry.
- External Live root changes observed through listeners or refresh apply the
  same reset behavior; if the overlay is open it stays open.
- Overlay colours: selected root pad bright warm yellow
  (`BRIGHT_YELLOW`), other root pads dim blue (`DIM_BLUE`), pads 13-16 off.
- Exiting with no root change restores the previous picker, selection, and
  pad colours.

## 6. Blocked controls and status messages

| Situation | Message |
|---|---|
| Overlay active; `BROWSE`, `SIZE`, `S1`, `S2`, or encoder push pressed | `F1Main: Scale/Key overlay is active; tap TYPE to exit` |
| Root write to Live failed | `F1Main: failed to set song root note` |
| `TYPE` pressed in Drum mode or Steps mode | `F1Main: TYPE requires Melodic Select mode` |
| `S1`/`S2` outside Melodic Chords Select | `F1Main: S1/S2 require Melodic Chords Select mode` |

Overlay live controls keep their normal behavior: `SYNC`, `CAPTURE`, `QUANT`,
`REVERSE`, knobs, and faders. `CAPTURE` in the overlay still starts/stops
Select-mode recording without closing the overlay.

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

### 7.2 Other V1/V2 numeric codes (current)

| Event | Display value | Meaning |
|---|---|---|
| Select pad press or encoder scroll (Drum) | `1`-`16` | Local pad number in the 16-pad window |
| Select pad press or encoder scroll (Melodic) | `1`-`N` | Scale degree of the note or chord root |
| `S2` in Chords Select | `0`, `1`, `2` | Chord inversion: root, first, second |
| `SIZE` | `1`, `2`, `3`, `4` | Armed step parameter: Velocity, Gate/Length, Pitch (Melodic only), Nudge |
| `QUANT` | `0`, `4`, `8`, `108`, `16`, `116`, `32` | Off, 1/4, 1/8, 1/8T, 1/16, 1/16T, 1/32 |
| `S3`/`S4` outside overlay | `1`-`NN` | Device parameter bank number |
| Held-step edit | Parameter value | Velocity 0-127, Gate 1-16, Pitch degree 1-N, Nudge 0-99 |

Scale catalog indices (overlay entry and encoder scale cycling) and chord
formula family indices (S1 in Chords Select) will be added to this quick
reference with the scale-bank and chord-formula tickets.

## 8. Pad colour role table (current)

Palette values are the verified F1 Indexed mappings in
`F1Main/feedback.py`.

| Role | Colour semantic | Where used |
|---|---|---|
| Inactive, available | `DIM_BLUE` | Select note/chord pads, drum pads, overlay other roots |
| Clip presence, inactive | `DIM_GREEN` | Select note/chord pads and drum pads whose voice is present in clip |
| Active selection | `BRIGHT_GREEN` | Select active note/chord/drum pad; Steps ON step |
| Root selection | `BRIGHT_YELLOW` | Scale/Key overlay selected root pad |
| Held step | `CYAN` | Steps held pad |
| Playhead | `PLAYHEAD` | Steps current playing step |
| Other/partial step notes | `DIM_BLUE_GREY` | Steps with notes for other voicings |
| Off/unavailable | `OFF` | Empty pads, out-of-range pads, overlay pads 13-16 |

Active selection takes precedence over root and presence colours. Steps and
Drum non-overlay colours keep their V1 meanings. Tonic/root-note colouring
for Melodic Notes/Chords pads and the final V2 role palette are delivered in
the final colour/docs ticket.

## 9. Verification

The controller seam tests in `tests/test_control_framework.py` cover the TYPE
gesture, overlay entry/exit and held-audition release, overlay root mapping,
colours, codes, same-root no-op, failure/retry, external refresh, overlay
modality, and clip-note preservation. The MIDI translation and shell seams
cover button release forwarding (`tests/test_midi_translation.py`,
`tests/test_live_shell.py`), and `tests/test_fake_live.py` covers safe root
write validation/readback. Manual Live 12.1.11 / F1 hardware verification for
the TYPE hold threshold, overlay gesture, root colours, and display codes is
listed in the [manual verification checklist](manual-verification-checklist.md).
