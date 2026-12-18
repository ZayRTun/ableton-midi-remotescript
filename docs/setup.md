# Setup: F1 Sequencer Remote Scripts (tickets #2–#3)

This covers the minimum setup to load `F1Main` and `F1Bridge` in Ableton Live
12 Lite (macOS), verify the pad → controller → bridge → IAC → Live track
path, and use the Drum Select picker on a Drum Rack track. Later tickets extend
this document.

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

For the Drum Select picker, load a **Drum Rack** as the instrument on the
selected MIDI track. Tracks containing a Drum Rack enter Drum mode
automatically; other MIDI instrument tracks enter Melodic mode (placeholder
until the Melodic picker ticket); audio and empty tracks are safe no-ops.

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
| Encoder push | 41 | Page 1 assignment (`ENCODER_PUSH_CC`) |
| Encoder turn | 42 | Page 1 assignment (`ENCODER_TURN_CC`); type Control Change, relative/endless |
| 7-segment display | 43 | Output assignment (`DISPLAY_CC`, script → display) |

Encoder push (41) and encoder turn (42) are the Controller Editor Page 1
assignments used by `control_map.py`. Keep the encoder turn on MIDI channel 13
like the rest of the page and set its type to relative/endless (not absolute);
`midi_translation.py` interprets it as relative two's-complement steps: CC
values 1–63 are clockwise steps (next pad), 65–127 are counter-clockwise steps
(previous pad), and 0/64 are no-move. The display CC 43 is sent by the script
to the F1 display value control; confirm the display value assignment on
hardware (the 32-colour pad palette indices also remain to be confirmed
experimentally).

Pad settings in Controller Editor:

- **Action**: Momentary (pads send an on value and 0).
- **LED On**: `For MIDI In`.
- **Color Mode**: `Indexed` (one CC value per pad; top 2 bits dim state, low
  5 bits palette index). Exact 32-colour palette indices are provisional and
  will be confirmed on hardware.

Buttons whose LEDs the script drives (BROWSE, TYPE, CAPTURE, SYNC, S1, S2) also
need **LED On = `For MIDI In`**.

### Drum Select picker behaviour

When the selected track contains a Drum Rack, `F1Main` enters Drum mode in
Select mode:

- Pads 1–16 map 1:1 to the 16 visible Drum Rack pads in Live's 4×4 order:
  pad 1 (bottom-left) = note 36, ascending to pad 16 (top-right) = note 51.
- Populated rack pads are dim blue when inactive; the active voice is bright
  green; populated pads whose note has steps in the selected clip show the dim
  green presence hint; empty rack pads are off.
- Default active voice is the lowest populated Drum Rack pad (safe no-op if the
  rack has no populated pads).
- Pressing a populated pad selects that voice (highlights it and shows its pad
  number 1–16 on the display) and auditions its note through the bridge: Note
  On (velocity 100) on press, Note Off on release. Empty rack pads do not
  select or audition.
- Turning the encoder cycles the active voice previous/next across the
  populated pads, wrapping around; the display briefly shows the pad number
  1–16 (latest message wins). Encoder push is assigned for audition but its
  behaviour is not part of this ticket.

## 5. Quick verification

1. Start Live, select the armed IAC target track and a clip slot. The main
   script starts in Select mode with the default active selection (lowest
   populated Drum Rack pad for a Drum Rack track; scale root for a melodic
   track).
2. Press a mapped F1 pad: the armed track should sound the selection note and
   release it when the pad is released. The F1 display briefly shows the
   selection code (`1` for the default selection) and the active pad lights.
3. Select a MIDI track containing a Drum Rack. Populated pads should appear
   dim blue, empty rack pads off, and the lowest populated pad bright green.
   Press another populated pad: it should become the active voice (bright
   green), show its pad number 1–16, and audition its note until release.
   Press an empty rack pad: no highlight change and no sound. Turn the encoder:
   the active highlight should move to the previous/next populated pad with
   wrap-around and the display should show the pad number 1–16.
4. With a clip on the selected Drum Rack track containing a note for a drum
   voice, that voice's pad should show the dim green presence hint while
   inactive (bright green while active).
5. Select a non-Drum-Rack MIDI track, an audio track, or an empty MIDI track
   and turn/press controls: mode should re-evaluate safely and no notes should
   be triggered for audio/empty tracks.
6. Disable the `F1Bridge` control surface row and press a pad: Live's status
   bar and `Log.txt` should show a clear bridge-not-found message, the script
   should stay loaded, selection/highlighting should still work, and pad
   presses should not raise errors.

Manual verification in Live with the F1 hardware is still pending.
