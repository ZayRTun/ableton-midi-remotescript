# Setup: F1 Sequencer Remote Scripts (ticket #2 walking skeleton)

This covers the minimum setup to load `F1Main` and `F1Bridge` in Ableton Live
12 Lite (macOS) and verify the pad → controller → bridge → IAC → Live track
path. Later tickets extend this document.

## 1. Install the Remote Script packages

Copy the two package folders from this repo into the Live User Library:

```
~/Music/Ableton/User Library/Remote Scripts/F1Main
~/Music/Ableton/User Library/Remote Scripts/F1Bridge
```

Each package has an `__init__.py` exposing `create_instance(c_instance)`.
Restart Live after installing or changing the packages (Live has no hot
reload), or toggle the Control Surface row off/on in Preferences.

Log file for errors: `~/Library/Preferences/Ableton/Live 12.1.11/Log.txt`.

## 2. Ableton Live MIDI preferences

Open **Preferences → Link, Tempo & MIDI**.

### Control Surface rows

Add two control surfaces:

| Row | Control Surface | Input | Output |
|---|---|---|---|
| 1 | `F1Main` | `Traktor Kontrol F1` (Input) | `Traktor Kontrol F1` (Output) |
| 2 | `F1Bridge` | `None` | `IAC Driver (Bus 1)` |

`F1Main` finds `F1Bridge` through Live's control-surface registry (the bridge
instance is marked with `is_f1_note_bridge = True`) and sends notes through the
bridge's output port.

### MIDI ports

- Enable `IAC Driver (Bus 1)` **Input → Track**: this loops the bridge's notes
  back into Live as track input.
- Do **not** enable IAC Driver output routing (prevents feedback loops).
- The F1 port does **not** need **Track** enabled: pads are read by the script
  as control-surface CCs, and all audible notes go through IAC. This keeps
  Steps-mode pad presses from leaking sounds.

## 3. Target MIDI track

Create or select a MIDI track with an instrument loaded (Drift, Simpler, Drum
Rack, etc.) and set:

- **MIDI From**: `IAC Driver (Bus 1)` / All Channels
- **Monitor**: `In`
- **Arm**: enabled (track arm button lit)
- Track output/volume audible.

With the track and a MIDI clip slot selected, pressing a mapped F1 pad in
Select mode sends Note On (velocity 100) through the bridge; releasing sends
Note Off.

## 4. Traktor Kontrol F1

### MIDI mode

Put the F1 into MIDI mode: **SHIFT + BROWSE** (the SHIFT LED lights). Opening
Controller Editor also switches connected F1 units to MIDI mode. The SHIFT
button itself is not visible to the script.

### Controller Editor template (Page 1, MIDI channel 13)

The template sends on **MIDI channel 13 (one-based)**; the script listens on
zero-based channel **12**. Assign all controls on channel 13:

| Control | CC | Notes |
|---|---|---|
| Knobs K1–K4 | 2–5 | |
| Faders F1–F4 | 6–9 | |
| SYNC | 12 | |
| QUANT | 13 | |
| CAPTURE | 14 | |
| REVERSE | 15 | |
| TYPE | 16 | |
| SIZE | 17 | |
| BROWSE | 18 | |
| Pads 1–16 | 20–35 | |
| Bottom row S1–S4 | 37–40 | STOP 1–4 |
| Encoder push | 41 | |
| Encoder turn | 42 | **Provisional**; confirm in Controller Editor |
| 7-segment display | 43 | **Provisional**; confirm in Controller Editor |

Encoder turn is interpreted as relative two's-complement steps: CC values
1–63 are clockwise steps, 65–127 are counter-clockwise steps (0 and 64 are
no-move).

Pad settings in Controller Editor:

- **Action**: Momentary (pads send an on value and 0).
- **LED On**: `For MIDI In`.
- **Color Mode**: `Indexed` (one CC value per pad; top 2 bits dim state, low
  5 bits palette index). Exact 32-colour palette indices are provisional and
  will be confirmed on hardware.

Buttons whose LEDs the script drives (BROWSE, TYPE, CAPTURE, SYNC, S1, S2) also
need **LED On = `For MIDI In`**.

## 5. Quick verification

1. Start Live, select the armed IAC target track and a clip slot. The main
   script starts in Select mode with the default active selection (lowest
   populated Drum Rack pad for a Drum Rack track; scale root for a melodic
   track).
2. Press a mapped F1 pad: the armed track should sound the selection note and
   release it when the pad is released. The F1 display briefly shows the
   selection code (`1` for the default selection) and the active pad lights.
3. Disable the `F1Bridge` control surface row and press a pad: Live's status
   bar and `Log.txt` should show a clear bridge-not-found message, the script
   should stay loaded, and pad presses should not raise errors.

Manual verification in Live with the F1 hardware is still pending.
