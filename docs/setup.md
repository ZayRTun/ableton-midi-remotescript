# Setup and User Guide: Kontrol F1 Sequencer Remote Scripts (V1/V2)

> **Current implementation notice.** The baseline setup/routing and V1/V2
> documentation below is retained, but several behaviours have changed or
> expanded since it was written. See
> [Current F1 Sequencer Reference](current-features.md) for the authoritative
> current behaviour: device utility parameters are filtered and banks switch
> with CAPTURE + encoder (remembered per track+device, value scaling, display
> values); Select S3/S4 jump the whole 16-note Melodic/Drum window down/up one octave (same pad position); Steps mode now has
> 64 steps/pages, auto-follow, loop-length control, explicit page-copy tiling,
> per-step event editing/clear semantics, mode-dependent SIZE defaults,
> Gate sub-steps 25/50/75 and Slide, status-bar hints, and the TB-303 rack
> preset. The session controls (isolated CC 44-81, native 4x4 session window,
> Clip Grid, Track Controls, Device Controls, Mixer, lane pan/stop,
> Clip/Device view toggle) now live on the Controller Editor **Basic page** so
> F1 starts on session controls; F1 SHIFT opens the step/select sequencer
> page. See section 7.7 and current-features.md section 7. Routing and
> installation instructions below remain valid for the legacy MIDI mode.
>
> **HID mode notice.** `F1Main` now prefers a native HID transport when the
> bundled Rust helper is built (`bash F1Main/build_helper.sh`). In that mode
> the F1 is in native mode, NIHardwareAgent is disabled, and the `F1Main`
> Control Surface input is `IAC Driver (Bus 1)` instead of the F1 MIDI port.
> See [HID mode setup](hid-mode.md). The Controller Editor template and F1
> MIDI-port instructions below remain the fallback MIDI path.

This is the complete setup and behaviour guide for the **V1 Sequencer page**
and the V2 control framework, Scale/Key overlay, scale banks, chord formulas,
and role-based pad colours of the Kontrol F1 MIDI Remote Scripts: Ableton
Live 12 Lite on macOS with one Native Instruments Traktor Kontrol F1 (mk1).

Related documents:

- [Kontrol F1 MIDI Remote Script — V1 Sequencer Page Specification](specs/kontrol-f1-sequencer-v1.md)
- [Control framework and quick reference](control-framework.md)
- [Ableton 12 Lite + F1/X1 feasibility research](research/ableton12-lite-ni-kontrol-feasibility.md)
- [Final manual end-to-end verification checklist](manual-verification-checklist.md)

The code is implemented and unit-tested headlessly. The final manual run on
**Live 12.1.11 with F1 hardware** is still pending human execution — see
[Pending hardware verification items](#9-pending-hardware-verification-items-live-12111)
and the [manual checklist](manual-verification-checklist.md).

## 1. Environment and prerequisites

| Requirement | Details |
|---|---|
| Ableton Live | Live 12 Lite on macOS (target: Live 12.1.11; earlier spike on 12.1.10). |
| Hardware | Native Instruments Traktor Kontrol F1 (mk1), connected and recognised by macOS. |
| NI software | Controller Editor installed (needed to inspect/assign the Page 1 template). |
| macOS MIDI | `IAC Driver` enabled with one port named `from_python` in Audio MIDI Setup. |
| Scripts | The two Remote Script packages in this repo (`F1Main`, `F1Bridge`); `F1Bridge` includes a compiled macOS CoreMIDI child helper. |

Live 12 Lite limits relevant to V1: **8 tracks, 16 scenes, 2 return tracks**;
**no Max for Live** and **no Extensions SDK**. V1 does not need either — it
uses one main Remote Script plus one tiny bridge Remote Script. Live's Control
Surface output sends MIDI with CoreMIDI timestamp 0; Live ignores timestamp-0
IAC packets, so `F1Bridge` launches a bundled macOS CoreMIDI child helper that
sends notes directly to IAC `from_python` with valid host timestamps. Live
embeds Python 3.11 and loads user Remote Scripts as plain `.py` packages from
`~/Music/Ableton/User Library/Remote Scripts/<Name>/`. There is no hot reload.
Live allows up to six simultaneous Control Surface rows; V1/V2 use two.

V1 scope in one line: Controller Editor **Page 1 (Sequencer)** edits the
selected clip slot on the selected track at 1/16 resolution (first 16 steps /
first bar); the Controller Editor **Shift page** (formerly Page 2) is now
implemented as the Session/Track/Device/Mixer page (section 7.7).

## 2. Install the final Remote Script packages

Copy the two package folders from this repository into Live's User Library
Remote Scripts folder:

```
~/Music/Ableton/User Library/Remote Scripts/F1Main
~/Music/Ableton/User Library/Remote Scripts/F1Bridge
```

Copy the **folders themselves** (including all `.py` files, not just
`__init__.py`); each package's `__init__.py` exposes
`create_instance(c_instance)`. The folder names become the Control Surface
names in Live and must be exactly `F1Main` and `F1Bridge`.

Before copying `F1Bridge`, build its bundled CoreMIDI child helper on macOS:

```
bash F1Bridge/build_helper.sh
```

This compiles `F1Bridge/helper/f1bridge_midi_helper.swift` into
`F1Bridge/f1bridge-midi-helper` using `swiftc` (Xcode Command Line Tools).
Copy the whole `F1Bridge` folder including that binary into the User Library.
`F1Bridge` starts the helper as a child process when Live loads the script and
stops it when the script disconnects; there is no LaunchAgent or separate
install step. The helper defaults to an IAC destination containing
`from_python`.

Restart Live after installing or changing any script file (Live has no hot
reload), or toggle the Control Surface row off and on in Preferences after a
change. The log file is:

```
~/Library/Preferences/Ableton/Live <version>/Log.txt
# for example: ~/Library/Preferences/Ableton/Live 12.1.11/Log.txt
```

After loading, the log should contain the `F1Main loaded` line (it includes a
`controls=<n>` count) and `F1Bridge loaded`, with no Python traceback. Live's
status bar also briefly shows `F1Main loaded` / `F1Bridge loaded`.

## 3. Remove temporary spike scripts and old 2024 scripts

The verification spikes and the old 2024 scripts must not run alongside V1 or
be left in the Control Surface rows:

1. In Live **Preferences → Link, Tempo & MIDI → Control Surface**, remove or
   disable any rows that reference `F1SpikeMain`, `F1SpikeBridge`,
   `AAA_KF1_SEQ`, `F1Bsp`, or `KontrolF1`.
2. Delete (or move out of the User Library) these folders from
   `~/Music/Ableton/User Library/Remote Scripts/`:
   - `F1SpikeMain`
   - `F1SpikeBridge`
   - `AAA_KF1_SEQ`
   - `F1Bsp`
   - `KontrolF1`
3. Keep only the final two package folders and rows: `F1Main` (Input and
   Output = the F1 port) and `F1Bridge` (Input = None, Output = None).
   `F1Bridge` launches its own bundled CoreMIDI child helper automatically; no
   extra Control Surface row or LaunchAgent is needed.
4. Restart Live or toggle the remaining rows so the old scripts are unloaded.

The `spikes/F1SpikeMain` and `spikes/F1SpikeBridge` folders in this repository
are **reference-only** verification artifacts — they are not part of the
final installation and must not be copied to the User Library for V1/V2. The
final package names must be `F1Main` and `F1Bridge` and must not collide with
the old `KontrolF1` folder.

## 4. macOS IAC Driver setup

The setup needs one IAC bus named `from_python`:

1. Open **Audio MIDI Setup** → **Window → Show MIDI Studio**.
2. Double-click **IAC Driver**.
3. Ensure **Device is online** is checked.
4. Ensure a port named **from_python** exists (click `+` to add one and
   rename it if needed). Live shows it as `IAC Driver (from_python)`.
   An existing `Bus 1` port is no longer needed for F1Bridge and may be
   removed or left unused.
5. Recheck after macOS reboots if the IAC device was offline.

Without the online `from_python` port, `F1Bridge` logs a helper init error
and falls back to Control Surface output, but Live still ignores those
timestamp-0 packets and tracks receive nothing. `F1Bridge` normally fixes this
by using its bundled child helper to send to `from_python` with valid host
timestamps.

## 5. Ableton Live MIDI preferences

Open **Preferences → Link, Tempo & MIDI**.

### Control Surface rows

Add two rows (row order is recommended but not critical — `F1Main` finds the
bridge by scanning Live's control surfaces for the `is_f1_note_bridge` flag):

| Row | Control Surface | Input | Output |
|---|---|---|---|
| 1 | `F1Main` | F1 input port — `Traktor Kontrol F1 - 1 Input` (Live may display `Traktor Kontrol F1 (Input)` depending on the Controller Editor device name) | F1 output port — `Traktor Kontrol F1 - 1 Output` (or `Traktor Kontrol F1 (Output)`) |
| 2 | `F1Bridge` | `None` | `None` |

`F1Main` reads the F1 CCs on its Input port and sends all pad/button/display
feedback through its Output port. `F1Bridge` has no controls of its own; its
Output port is the note destination, and `F1Main` calls it directly inside
Live.

### MIDI ports

- **Input `IAC Driver (from_python)` → enable `Track` only.** This is the
  receiving bus for the F1Bridge helper's timestamp-corrected notes. Use it
  as the track's MIDI source in section 6.
- **Leave all output routing unchecked** for IAC (Track, Sync, Remote, Clock
  off). `F1Bridge`'s helper owns the `from_python` destination directly.
- **Do not enable `Track` (or other remotes) on the F1 input port.** Pads
  stay control-surface CCs; all audible notes go through the bridge helper,
  so Steps-mode pad presses cannot leak sounds and there is no double routing.
  The F1 port is used only through the `F1Main` Control Surface row.
- Leave other MIDI ports' Remote checkboxes off unless you deliberately use
  them; Live's six-slot Control Surface limit is shared.

If `IAC Driver (from_python)` is not listed under Inputs, fix section 4 first.

## 6. Target MIDI track setup

Create or select a MIDI track with an instrument loaded (Drift, Simpler,
Drum Rack, etc. — Lite includes these) and set:

- **MIDI From**: `IAC Driver (from_python)` / `All Channels`
- **Monitor**: `In`
- **Arm**: enabled (the `CAPTURE` control also arms the selected track)
- Track volume/output audible.

The F1Bridge helper targets the IAC destination containing `from_python`;
use the same bus for the track's MIDI From.

Select both the track and a Session clip slot before playing the F1.

### Automatic mode detection

`F1Main` derives the mode from the **selected track** and its devices:

| Selected track | Mode | Behaviour |
|---|---|---|
| MIDI track containing a device with drum pads (Drum Rack; `can_have_drum_pads` / `has_drum_pads`), including a Drum Rack nested inside an Instrument Rack chain | **Drum** | 16 pads = Drum Rack pads; drum step sequencing and Drum Select picker. |
| MIDI track containing at least one device but no Drum Rack | **Melodic** | 16 pads = scale notes or diatonic chords; melodic/chord step sequencing. |
| MIDI track with no devices | **None** | Safe no-op; status/log message (`NO_TRACK_MODE_MESSAGE`). |
| Audio track (or track without MIDI input) | **None** | Safe no-op; status/log message. |

Mode re-evaluates when the selected track changes, when the selected track's
device list changes (detected on the 50 ms fallback playback poll and on refresh), and
on scale/root changes. Default active selection: C1 (MIDI note 36) in Drum
mode even if that rack pad is empty, scale root / degree 1 at octave 3 in
Melodic Notes, or degree-1 triad in Melodic Chords.

The target clip is the **selected clip slot** on the selected track. An empty
MIDI slot gets a 1-bar (4-beat) clip on the first Step toggle ON. Existing
MIDI clips are edited only in their first 16 steps (first bar); clip length
and resolution are never changed. Audio clips/non-MIDI clips are safe no-ops
with a status/log message.

## 7. Traktor Kontrol F1: MIDI mode and Controller Editor template

### 7.1 MIDI mode

Put the F1 into **MIDI mode** with **SHIFT + BROWSE** (the SHIFT LED lights).
Opening Controller Editor also switches connected F1 units to MIDI mode. The
SHIFT button itself is not visible to the script; it is reserved for switching
Controller Editor pages. In the current template the **Basic page** carries
the session CC map (CC 44–81) and the **Shift page** carries the step/select
CC map (CC 2–43); see section 7.7.

### 7.2 Controller Editor Page 1 template — MIDI channel 13

All controls must be on **Controller Editor Page 1** and send on **MIDI
channel 13 (one-based)**, which is **zero-based channel 12** in the script.
This matches `F1Main/control_map.py`. All buttons and pads should be
**Momentary** (a press sends a value > 0 and release sends 0); knobs and
faders are absolute CCs; the encoder turn is relative/endless.

| Control | CC | Type / Action | Notes and expected hardware behaviour |
|---|---:|---|---|
| Knobs K1–K4 | 2–5 | CC, absolute 0–127 | K1–K4 control device parameters 1–4 of the current bank. |
| Faders F1–F4 | 6–9 | CC, absolute 0–127 | F1–F4 control device parameters 5–8 of the current bank. |
| SYNC | 12 | Button, Momentary | Toggles Live play/stop; LED bright while playing. |
| QUANT | 13 | Button, Momentary | Cycles record quantization; display flashes its code. |
| CAPTURE | 14 | Button, Momentary | Toggles Select-mode record; LED bright while recording. |
| REVERSE | 15 | Button, Momentary | Calls `Song.undo()`. |
| TYPE | 16 | Button, Momentary | Melodic Select: tap (release before 0.5 s) toggles Notes ↔ Chords; hold 0.5 s opens the Scale/Key overlay; short tap in the overlay exits. LED off in Notes, bright in Chords, dim in the overlay. |
| SIZE | 17 | Button, Momentary | Cycles armed step parameter (Velocity/Gate/Pitch/Ratchet/Nudge); display flashes code. |
| BROWSE | 18 | Button, Momentary | Toggles Select ↔ Steps; LED bright in Steps. |
| Pads 1–16 | 20–35 | Pad, Momentary | 4×4 grid; LED On = For MIDI In, Color Mode = Indexed. Physical rows top→bottom: 32–35, 28–31, 24–27, 20–23. Select order is bottom-left → top-right (pad 1 = CC 20, pad 16 = CC 35); Steps order is top-left → bottom-right (step 1 = CC 32, step 16 = CC 23). In the Scale/Key overlay pads 1–12 select roots C–B and pads 13–16 are off/inert. |
| Bottom row S1–S4 (STOP 1–4) | 37–40 | Button, Momentary | S1 = chord formula cycle (scale-bound 1–8, Chromatic 1–15; LED bright for seventh/extended formulas); S2 = inversion cycle (root/1st/2nd, display 0/1/2); S3 = bank −; S4 = bank +. In the Scale/Key overlay S3/S4 switch scale banks cyclically, skipping empty banks and selecting the first scale in the target bank. |
| Encoder push | 41 | Button, Momentary | Auditions the active selection (short note/chord/drum hit); blocked with status in the Scale/Key overlay. |
| Encoder turn | 42 | CC, relative/endless | 1–63 = clockwise/next; 65–127 = counter-clockwise/previous (`value − 128`); 0/64 = no move. In the Scale/Key overlay it cycles scales within the current bank with wrap-around. |
| 7-segment display | 43 | Output / display value CC | Script sends CC 43 values on channel 13 (`0xB0 | 12 = 0xBC`). Confirm display assignment on hardware. |

Important template details:

- **Pad physical order**: the `F1Main_Sequencer` Controller Editor template
  assigns the physical rows top→bottom as CC 32–35, 28–31, 24–27, 20–23.
  **Select mode** reads bottom-left → top-right (CC 20 = pad 1, lowest
  note/root/degree; CC 35 = pad 16). **Steps mode** reads top-left →
  bottom-right (CC 32 = step 1 at beat 0; CC 23 = step 16 at beat 3.75),
  flipping the rows relative to Select. If you reassign CCs in Controller
  Editor, keep `F1Main/control_map.py` (`PAD_CCS`) in sync with the physical
  layout.
- **Registering requirement**: Live only forwards MIDI to a Remote Script for
  controls the script has registered. `F1Main` registers every CC in the
  table above on zero-based channel 12 (pads, knobs, faders, all buttons,
  encoder turn, and display CC). A control on another CC/channel will not
  reach the script.
- **Encoder push and turn**: CC 41 and CC 42 are the Page 1 assignments in
  `control_map.py`; the display output is CC 43. Encoder turn and display
  assignments are specific to this template — verify them (section 7.3) and
  adjust `F1Main/control_map.py` / `F1Main/midi_translation.py` if your
  Controller Editor template uses different CCs or encoding.
- Configure the **Shift page** with the isolated CC map in section 7.7; all
  Shift input/LED controls stay on channel 13, and Shift display feedback is
  CC 81.

### 7.3 How to verify the template on hardware

`F1Main` does not log every incoming raw CC (unlike the temporary spike).
Verify the template with an external MIDI monitor and/or the functional
checks in the manual checklist:

1. **Put the F1 in MIDI mode** (SHIFT + BROWSE; SHIFT LED lit).
2. **MIDI monitor**: open a macOS MIDI monitor (for example MIDI Monitor /
   MIDIView) and watch the F1's input port. Confirm every message uses MIDI
   channel 13 (status byte `0xBC` for Control Change), then exercise each
   control and confirm the CC number in the table above:
   - pads: press gives a non-zero CC value, release gives 0;
   - knobs/faders: values move across 0–127 as you turn/move them;
   - buttons (SYNC, QUANT, CAPTURE, REVERSE, TYPE, SIZE, BROWSE, S1–S4,
     encoder push): press gives a non-zero value (usually 127), release 0;
   - encoder turn: small positive/negative relative values (1–63 clockwise,
     65–127 counter-clockwise, 0/64 ignored); confirm it is set to
     relative/endless rather than absolute;
   - controller 43 is **output-only** from the script; see display checks
     below.
   If a control is wrong, fix its CC/channel/type in Controller Editor and,
   only if you intentionally change CCs, update `F1Main/control_map.py`
   (and `F1Main/midi_translation.py` for relative encoding).
3. **Controller Editor**: confirm Page 1 assignments and channel 13 for all
   rows, pads Action = Momentary, `LED On = For MIDI In`, `Color Mode =
   Indexed` (section 7.4), and button LEDs configured as in section 7.5.
4. **Functional check in Live** (also covered by the manual checklist):
   - `Log.txt` contains `F1Main loaded` and `F1Bridge loaded` with no
     traceback.
   - Press a pad: the status bar/display updates and, with a target track
     routed, the bridge note sounds; toggle BROWSE and observe pad colours
     and the BROWSE LED change.
   - Press SIZE/QUANT/S2 and observe the display codes in section 7.6; turn
     the encoder in Select and observe the active-selection scroll and display.
   - If nothing reaches the script at all, check the channel/CC match, Page 1
     is the active page, the F1 is in MIDI mode, and F1Main's Input is the
     F1 port.

### 7.4 Pad LED configuration (Indexed mode)

In Controller Editor, each of the 16 pads must be configured:

- **Action**: `Momentary` (F1 pads are not velocity sensitive; press sends a
  non-zero value, release sends 0).
- **LED On**: `For MIDI In` (the script controls the LED).
- **Color Mode**: `Indexed` (single CC value per pad — the recommended
  one-message mode; do not use Single/Dual/HSB for this template).

Indexed encoding (as implemented): the Controller Editor manual's Indexed
table assigns each of the 18 colours four consecutive MIDI values — dim,
dim-flash, bright, flash: black 0, red 4, orange 8, light orange 12, warm
yellow 16, yellow 20, lime 24, green 28, mint 32, cyan 36, turquoise 40,
blue 44, plum 48, violet 52, purple 56, magenta 60, fuchsia 64, white 68.
For time-based blinking (queued clip launch, pending stop, recording), the
script toggles between the bright colour value and 0 (off) rather than relying
on a built-in flash bit. While `Song.is_playing` is true the phase is synced to
the song's beat position (`Song.current_song_time`, in beats): bright during
the first half of each beat and off during the second half (so it follows the
set tempo). With transport stopped it falls back to a free-running 0.25 s
half-period clock. This keeps visual feedback simple without a timer thread:
the 50 ms poll / song-time tick advances the phase.
The values below are from `F1Main/feedback.py` (`PAD_COLOUR_MIDI_VALUES`):

| PadColour semantic | Used in V1/V2 UI for | Raw value | F1 Indexed colour / state |
|---|---|---:|---|
| `OFF` | Empty pad / steps off / unavailable or out-of-range pad / overlay pads 13–16 | 0 | black dim (off) |
| `DIM_BLUE` | Melodic non-role in-scale pads not present in clip; Drum other populated pads; overlay non-selected root pads | 44 | blue dim |
| `DIM_GREEN` | Melodic non-role in-scale pads present in clip; Drum populated present pads | 28 | green dim |
| `DIM_WARM_YELLOW` | Melodic root-role pads absent from clip (Notes root pitch; Chords chord-root degree 1 complete voicing absent) | 16 | warm yellow dim |
| `DIM_CYAN` | Melodic third-role pads absent from clip | 36 | cyan dim |
| `DIM_FUCHSIA` | Melodic fifth-role pads absent from clip | 64 | fuchsia dim |
| `DIM_VIOLET` | Melodic seventh-role pads absent from clip | 52 | violet dim |
| `DIM_BLUE_GREY` | Steps mode: step not ON for the active selection but containing notes (other/partial) | 68 | white dim (grey) |
| `BRIGHT_GREEN` | Select mode active selection; Steps ON step | 30 | green bright |
| `BRIGHT_WHITE` | Defined in palette; not emitted | 70 | white bright |
| `BRIGHT_WARM_YELLOW` | Melodic root-role pads present in clip; Scale/Key overlay selected root pad | 18 | warm yellow bright |
| `BRIGHT_FUCHSIA` | Melodic fifth-role pads present in clip | 66 | fuchsia bright |
| `BRIGHT_VIOLET` | Melodic seventh-role pads present in clip | 54 | violet bright |
| `CYAN` | Steps mode held step; Melodic third-role pads present in clip | 38 | cyan bright |
| `PLAYHEAD` | Steps mode playhead step | 22 | yellow bright |

The script sends each pad's colour as
`(0xBC, PAD_CC, raw_value)` — CC on zero-based channel 12, pad CC 20–35.
If the colours look wrong, first confirm `LED On = For MIDI In` and `Color
Mode = Indexed`; then update `PAD_COLOUR_MIDI_VALUES` in
`F1Main/feedback.py` to the measured values and update this table.

Semantics and precedence (what each colour means in the UI) are described in
section 8 and the [control-framework quick reference](control-framework.md)
section 8. Active selection and active Steps use `BRIGHT_GREEN`; the
playhead uses `PLAYHEAD`. For Melodic Notes/Chords, tonic chord-tone roles
use bright role colours when present in the clip and dim role colours when
absent; the Scale/Key overlay selected root pad uses `BRIGHT_WARM_YELLOW`;
active selection always uses `BRIGHT_GREEN`. `BRIGHT_WHITE` remains reserved.

### 7.5 Button LED configuration

Button LEDs are driven by sending a CC value **to the button's own CC
number** on channel 13: `OFF = 0`, `DIM = 1`, `BRIGHT = 127` (from
`BUTTON_LED_MIDI_VALUES`; the script uses OFF, DIM, and BRIGHT). Buttons
whose LED state the script drives need **LED On = `For MIDI In`**:

| Button | LED behaviour |
|---|---|
| BROWSE | Bright in Steps mode, off in Select mode. |
| TYPE | Off in Melodic Notes, bright in Melodic Chords, dim while the Scale/Key overlay is active (reflects retained picker mode otherwise). |
| CAPTURE | Bright while recording, off otherwise. |
| SYNC | Bright while `Song.is_playing`, off otherwise (follows external transport changes too). |
| S1 | Bright when the active chord formula includes a seventh or extended harmony (scale-bound Seventh, Ninth, 1-4-7; Chromatic Major 7, Minor 7, Dominant 7, Dominant 9, Minor 7b5, Diminished 7, Quartal), off otherwise. |
| SIZE | Bright while held (press feedback), off otherwise. |
| S2, S3, S4, QUANT, REVERSE, encoder push | No LED state in V1; the script sends OFF (0) to every mapped button's CC on each render, so only enable `For MIDI In` on these if you want them script-forced dark. |

At minimum configure `LED On = For MIDI In` on BROWSE, TYPE, CAPTURE, SYNC,
and S1. (S2 has no required LED state; if left unconfigured its hardware LED
behaviour is whatever Controller Editor specifies.)

### 7.6 7-segment display conventions and numeric codes

The F1's two-digit 7-segment display has no letters. The script drives it
through **CC 43** on channel 13 (`0xBC, 43, value`), sending integer values
0–127. Hardware convention: **0–99 display as `0–99`; 100–127 display as
`00–27` plus a dot at the top-left corner** (for example 108 displays as
`08` with dot, 116 as `16` with dot). Confirm the display value assignment on
hardware; if the display is assigned to a different CC or to note velocity,
update `F1Main/control_map.py` (`DISPLAY_CC`) and `F1Main/midi_output.py`
(`show_display`).

Display behaviour:

1. **Transient messages** (~2.0 s, `DISPLAY_TRANSIENT_SECONDS`): any control
   action that flashes a value shows it; latest message wins and restarts the
   timer. While any mapped button or pad is held, transient display feedback is
   held (never expires); releasing the held control settles the display to the
   active context. This covers all hold gestures: S+encoder pan/loop length,
   BROWSE/SIZE/CAPTURE+encoder, overlay/hold buttons, and held-step/pad edits.
2. **Idle**: the display does **not** count running steps while playback runs
   (the pads show the moving playhead instead). Steps page selection flashes
   and idles on the selected page `1`-`4`; S1-S4 LEDs show the page where the
   playhead is running (bright on that page, all off when stopped) and provide
   temporary bright press feedback while an S button is held (page select or
   S+encoder loop length).
   After a transient has appeared
   and expires, the display settles on context: Basic Select = active
   selection code; Steps = current page 1-4; overlay = active root 1-12;
   Shift Mixer = selected send slot 1-N; Shift Device Controls = current bank
   number 1-N. With no context value the last transient remains. Before the
   first transient the display is blank.
3. **Errors/health** use latched numeric codes when no transient is active
   (and appear after a transient expires): `90` bridge unavailable, `91`
   parameter/root/scale/loop write failure, `93` clip create/edit/copy
   failure, `94` recording failure, `95` transport/undo failure, `96`
   panic/stale-input release, `99` other failed status. A new display action
   clears the latched code. No-op/availability statuses (for example TYPE
   unavailable) remain status/log-only and do not change the display.

Numeric codes sent by the script:

| Event | Sent value(s) | Meaning / notes |
|---|---|---|
| SIZE press | `1`, `2`, `3`, `4` | Armed step parameter: `1` Velocity, `2` Gate/Length, `3` Pitch (Melodic only), `4` Nudge. Drum mode cycles `1` → `2` → `4`. |
| QUANT press | `0`, `4`, `8`, `108`, `16`, `116`, `32` | Quantization: `0` Off, `4` 1/4, `8` 1/8, `108` 1/8T (`08`+dot = `8•`), `16` 1/16, `116` 1/16T (`16`+dot), `32` 1/32. Default is `16`. |
| Overlay root pad 1–12 | `1`–`12` | Selected root pitch code: 1 C, 2 C#/Db, 3 D, 4 D#/Eb, 5 E, 6 F, 7 F#/Gb, 8 G, 9 G#/Ab, 10 A, 11 A#/Bb, 12 B. Selecting the active root still shows its code. |
| Overlay entry / scale selection / S3/S4 bank switch | `1`–`NN` | 1-based global scale catalog index in the ordered banks (Main, then Pentatonic/Blues/Symmetric, then Other sorted case-insensitively). With the fallback or full curated Live catalog: 1 Major, 2 Minor, 3 Dorian, 4 Phrygian, 5 Lydian, 6 Mixolydian, 7 Locrian, 8 Harmonic Minor, 9 Melodic Minor, 10 Major Pentatonic, 11 Minor Pentatonic, 12 Minor Blues, 13 Whole Tone, 14 Half-whole Dim., 15 Whole-half Dim., 16 Chromatic; Other scales follow from 17. Selecting the active scale still shows its code. See [control-framework.md](control-framework.md) section 7.2. |
| S1 press (Chords Select only) | `1`–`8` or `1`–`15` | 1-based chord formula index in the active family: scale-bound `1` Triad … `8` Octave; Chromatic `1` Major … `15` Trichord. Wraps to `1`; see section 8.4 and [control-framework.md](control-framework.md) section 7.4. |
| S2 press (Chords Select only) | `1`, `2`, `0` | New inversion after cycling: first press `1`, second `2`, third wraps to `0` (root). |
| Select pad press / encoder selection cycle | `1`–`16` or `1`–`N` | Drum local pad number `1`–`16` within the current 16-note page (page jump shows the new page start note, e.g. `52`, `116` as `16`+dot, until next action); melodic note scale degree `1`–`N` (usually `1`–`7`); chord root degree `1`–`N`. |
| `CAPTURE` + encoder (device bank) | `1`–`N` | Device parameter bank number; status shows bank name and control names (Drift has three curated personal banks before `Default 1`, `Default 2`, ...). |
| Held-step parameter edit | See table below | Armed parameter's current value on every encoder tick. |

Held-step edit values:

| Parameter | Display sends | Notes |
|---|---|---|
| Velocity | raw MIDI `0`–`127` | Values 100–127 appear as `00`–`27` plus top-left dot on hardware (e.g. 100 → `00`+dot). |
| Gate/Length | `1`–`16` | Duration in steps. |
| Pitch (Melodic only) | `1`–`N` | Resulting scale degree of the note or chord root (usually `1`–`7`). |
| Nudge | `0`–`99` | Percent of one step late; 0 = on grid. |

Inversion display codes (`S2` in Chords Select):

| Code | Inversion | Notes |
|---:|---|---|
| `0` | Root position | Default; shown when S2 wraps from second inversion back to root |
| `1` | First inversion | Lowest chord tone raised by an octave |
| `2` | Second inversion | Two lowest chord tones raised by octaves |

All numeric code tables (root pitch codes `1`–`12`, global scale catalog
index codes, formula family indices `1`–`8` / `1`–`15`, and inversion codes
`0`–`2`) are collected in the
[control-framework quick reference](control-framework.md) section 7.

### 7.7 Controller Editor template pages (session default, step sequencer on SHIFT)

The current `F1Main_Sequencer` template swaps the physical page contents so
F1 starts on session controls:

- **Controller Editor Basic page** (default at startup): session map CC 44–81
  (K1–K4 44–47, F1–F4 48–51, pads top-left→bottom-right 52–67, SYNC–BROWSE
  68–74, S1–S4 75–78, encoder turn 79, push 80, display 81).
- **Controller Editor Shift page** (physical SHIFT): original step/select map
  CC 2–43 (K1–K4 2–5, F1–F4 6–9, pads top-left→bottom-right 32–35/28–31/
  24–27/20–23, SYNC–BROWSE 12–18, S1–S4 37–40, encoder push 41, turn 42,
  display 43).

All controls are on MIDI channel 13 (zero-based 12). **All 16 pads on both
pages must use `LED On = For MIDI In` and `Color Mode = Indexed`** (48 LED
units per page: B/H/S). `F1Main` registers both CC maps. On project load the
script activates the session context proactively so the session box and clip
pad colors appear before any input; the first Shift-page (step CC) event
switches to step feedback while keeping the native session highlight box
visible across page switches. Backups of prior template revisions are beside
`TraktorKontrolF1.ncs`.

The committed importable template is `templates/F1Main_Sequencer.nckf1`.
Import it in Controller Editor via **Templates → Edit → Open…** while the F1 is
connected in MIDI mode (Connect button orange) — do not use the menu bar's
File → Open. See [controller-editor-template.md](controller-editor-template.md)
for the exact XML format, `.ncs` vs `.nckf1` pitfalls, per-device file behavior,
and verification steps.

## 8. Behaviour reference (V1/V2)

### 8.1 BROWSE: Select ↔ Steps

Press **BROWSE** (CC 18) to latch between **Select** and **Steps** modes. The
BROWSE LED is bright in Steps and off in Select. Entering Steps clears any
held-step edit state and turns Record off (restoring Live's quantization) if
it was active. Returning to Select restores the picker colours and
behaviour.

Select and Steps always target Live's highlighted clip slot; manual clip
selection in Live is never overridden. However, launching or relaunching a
clip from the session page's Clip Grid immediately makes that launched slot
Live's highlighted clip slot and refreshes the Basic Select/Steps context.
Thus if you highlight a stopped clip in the session page and then launch
another clip with a clip pad, the launched clip is already the Select/Steps
target when you switch to the step/select page. The Basic pad/button LEDs are
pre-rendered on their disjoint Basic CCs at that moment (no Basic display CC
is sent while the Shift page is active), so the step-page grid is ready on
page switch. While the session page stays active in Steps mode, every playhead
step change keeps pre-rendering the hidden Basic step pads/page LEDs, so the
playhead moves on the physical step page without waiting for a step-page
event.

Switching to Steps with an audio/non-MIDI clip or on an audio/empty track
reports the corresponding status message safely.

### 8.2 Select mode: Drum Rack

When the selected track contains a Drum Rack, Select mode is a Drum picker:

- The 16 pads show a **16-note MIDI page** of the Drum Rack in Select order:
  pad 1 (bottom-left) = page start note, ascending left-to-right and
  bottom-to-top to pad 16 (top-right). Pages are anchored at C1=36 in cyclic
  16-note groups: `36-51, 52-67, 68-83, 84-99, 100-115, 116-127 + 0-3, 4-19,
  20-35`. The initial page is 36–51 (C1–D#2) with pad 1 = C1/note 36.
- Default active pad is **note 36 (C1)**, even if that rack pad is empty;
  active selection exists with no notes until a populated pad is selected or
  the encoder reaches one.
- Pad colours: active populated voice bright green; other populated pads dim
  blue; populated pads whose note has steps anywhere in the selected clip dim
  green presence hint; empty rack pads off. An active empty pad stays off.
- Pressing a populated pad selects that voice (highlights it, shows its MIDI
  note number `0`–`127` on the display) and auditions its drum note through
  `F1Bridge` (Note On velocity 100 on press, Note Off on release; channel 0).
  Pressing an empty rack pad does not select or audition and reports
  `EMPTY_DRUM_PAD_MESSAGE`.
- Plain encoder turn moves **one MIDI note at a time within the current
  16-note page**, including empty pads, wrapping inside that page
  (`pad 16 → pad 1` and `pad 1 → pad 16`). During pad navigation/presses the
  display shows the **local pad number `1`–`16`** (bottom-left = 1, top-right
  = 16). Empty-pad selection produces no notes/audition; pressing/auditioning
  it reports `EMPTY_DRUM_PAD_MESSAGE`.
- **Page jump**: hold `S3` or `S4` and turn the encoder to jump 16 notes (one
  page) per encoder step; clockwise advances, counter-clockwise goes back.
  The local pad position is preserved and page jumps wrap through all cyclic
  pages. During a page jump the display shows the **new page start note**
  (`36, 52, 68, 84, 100, 116, 4, 20`, with the standard >99 dot convention)
  and keeps it until the next action; the next within-page encoder turn or pad
  press returns to local pad numbers `1`–`16`. In Drum Steps mode the same
  page jump applies when no step is held (`S3`/`S4` held + encoder),
  suppressing that press's step-page select on release.
- **Octave jump**: tap `S3` or `S4` alone in Drum Select to shift the whole
  16-note drum window down/up one octave (12 MIDI notes) while keeping the
  same local pad position. The window wraps modulo MIDI 0–127 (36 → 24 on
  S3, 36 → 48 on S4, 0 → 116 on S3). During the jump the display shows the
  new window start note until the next action, and the status reads
  `F1: Octave down/up — Drum <note>`. After an octave jump, `S3`/`S4` +
  encoder page jumps remain 16 notes relative to the shifted window start,
  and plain encoder turns remain bounded to the current 16-note window.
- Encoder push auditions the active voice as a short note (section 8.6);
  pushing on an empty selected drum pad reports `EMPTY_DRUM_PAD_MESSAGE`.
- Drum Rack context device for K1–K4/F1–F4 is the first device in the first
  chain of the active drum pad (section 8.7).

### 8.3 Select mode: Melodic Notes

When the selected track is a non-Drum-Rack MIDI instrument:

- Scale comes from the selected MIDI clip (`Clip.root_note`,
  `Clip.scale_name`, `Clip.scale_intervals`). With an empty/non-MIDI slot
  selected, the F1 uses its working/pending scale (seeded from the global
  Song scale on first load, updated by clip selection or overlay changes).
  Invalid/empty intervals fall back to the major scale; scales with fewer
  than 7 notes wrap degrees consistently. The F1 never modifies the global
  `Song.root_note` / `Song.scale_name`.
- The 16 pads show a **16-degree window** of consecutive scale notes: pad 1
  (bottom-left) is the window's starting scale degree, ascending
  left-to-right and bottom-to-top across octaves. The initial window starts
  at the scale root in octave 3 (C3 = MIDI 60 convention). The window scrolls
  across the full scale range that fits MIDI 0–127 as the active note moves
  outside it.
- Pressing a pad selects its note, shows its scale degree (`1`–`N`, usually
  `1`–`7`) on the display, and auditions the note through the bridge as a
  held Note On (velocity 100) on press / Note Off on release. A missing
  bridge is safe: selection and display still work.
- Pad colours (precedence: active selection > scale role > clip presence >
  other in-scale > off): active selection always bright green.
  Tonic-chord-tone roles are highlighted by colour: root warm yellow, third
  cyan, fifth fuchsia, seventh violet; role colour is **bright when the note is
  present in the clip and dim when absent**. Rendered non-role in-scale pads
  are dim green when present and dim blue when absent; out-of-range/off-scale
  pads off. Role lookup uses the verified hybrid rule in
  [scale-role-highlighting.md](scale-role-highlighting.md): 7+ note scales use
  tertian degrees 1/3/5/7; 5-6 note scales use chord-tone intervals (with
  altered fifth fallback only when no perfect fifth exists); Chromatic uses
  root, major/minor third, perfect fifth, minor/major seventh. Changing root
  or scale recomputes roles dynamically.
- Encoder turn in Select **moves the active note by whole scale degrees**
  across the full in-scale MIDI range (one tick = one scale degree, clamped
  at the lowest/highest in-scale notes within MIDI 0–127). When the active
  note moves past pad 16 or pad 1, the pad window scrolls by degrees to keep
  it visible; the display shows the new degree. Steps-mode no-step cycling
  uses the same full-range scroll.
- Changing the selected clip's root note/scale updates the picker when
  observed by refresh hooks or the 50 ms tick poll. A scale/root change
  resets the window to the octave-3 root and the default selection (scale
  root or Chords degree 1). Selecting a different clip adopts that clip's
  scale; creating a new empty MIDI clip writes the F1 working/pending scale
  into it first. In V2 you can change both the root note and scale from the
  F1 Scale/Key overlay (section 8.12); a root or scale change never
  transposes existing clip notes or other clips.
- `S3`/`S4` jump the whole 16-pad melodic window (Notes and Chords) down/up
  one octave while keeping the same local pad position: C3-D5 -> C2-D4 on S3
  (pad 1 C3 -> C2) and C3-D5 -> C4-D6 on S4 (pad 1 C3 -> C4). Chord mode moves
  the chord root by the same octave and retains formula/inversion. Repeated
  presses clamp at MIDI limits with no wrap.
- Encoder push auditions the active selection as a short note.

### 8.4 Select mode: Melodic Chords

In Melodic Select mode, **tap TYPE** (CC 16; press and release before the
0.5 s hold threshold) to toggle the picker between Notes and Chords. The TYPE
LED is bright when the Chords picker is active, off in Notes, and dim while
the Scale/Key overlay is active. **Hold TYPE for 0.5 s** in Melodic Select
to open the Scale/Key overlay (section 8.12). TYPE is unavailable in Drum
mode and in Steps mode (tap or hold reports `TYPE_UNAVAILABLE_MESSAGE`) and
retains the current picker mode. Releasing TYPE after a hold has no further
action.

- Chord formulas come from the active scale family. A scale is **Chromatic**
  when its intervals are the 12-semitone scale `0`–`11`; every other scale
  uses the **scale-bound** family. Live root/scale changes update the chords
  without transposing existing clip notes.
- **Scale-bound formulas** use scale-degree offsets above the chord root
  (`N` is the scale degree count):

  | S1 index | Formula | Offsets | S1 LED |
  |---:|---|---|---|
  | 1 | Triad | `0, 2, 4` | Off |
  | 2 | Seventh | `0, 2, 4, 6` | Bright |
  | 3 | Ninth | `0, 2, 4, 6, 8` | Bright |
  | 4 | Sus4 | `0, 3, 4` | Off |
  | 5 | Fifth | `0, 4` | Off |
  | 6 | Third | `0, 2` | Off |
  | 7 | 1-4-7 | `0, 3, 6` | Bright |
  | 8 | Octave | `0, N` | Off |

- **Chromatic formulas** use fixed semitone offsets above the chord root:

  | S1 index | Formula | Offsets | S1 LED |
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

- All **16 pads** present 16 consecutive chord roots in scale-degree order
  across octaves: pads 1–7 are degrees I–vii in the window's first octave,
  pads 8–14 continue degrees 1–7 in the next octave, and so on. Short scales
  (N < 7) simply repeat their degree cycle across the 16 pads. Pads whose
  root-position voicing cannot fit within MIDI 0–127 are unavailable/off.
- Default active selection in Chords sub-mode is the degree-1 chord at the
  octave-3 root using the retained current formula and inversion. Pressing a
  chord pad selects the whole chord, shows its root scale degree `1`–`N` on
  the display, and auditions all chord tones together through the bridge:
  Note On (velocity 100) for each tone on press, Note Off for each tone on
  release. Missing bridge still allows selection/display. Pressing an
  unavailable chord pad reports `F1Main: no active selection` and does not
  audition or change selection.
- Pad colours (precedence: active selection > scale role > clip presence >
  other in-scale > off): active chord bright green. Inactive chord-root pads
  are coloured by the root's scale role (root warm yellow, third cyan, fifth
  fuchsia, seventh violet), **bright when the complete current formula/inversion
  voicing appears anywhere in the selected clip and dim when absent**.
  Non-role in-scale chord roots are dim green when the complete current
  voicing is present and dim blue when absent; out-of-range/unavailable pads
  off. Presence is always evaluated against the current formula and inversion,
  so changing S1 or S2 repaints role brightness/presence hints for the new
  voicing.
- Encoder turn moves the active chord root by whole scale degrees across the
  full range, scrolling the 16-pad window by degrees to keep it visible; the
  display shows the new root degree. The selected formula and inversion apply
  to every pad.
- **S1 (STOP 1, CC 37)** cycles the active family's chord formula with
  wrap-around and flash-shows its 1-based formula index (`1`–`8` scale-bound,
  `1`–`15` Chromatic). The scale-bound and Chromatic families retain separate
  formula indices; the fresh-script defaults are scale-bound `1 Triad` and
  Chromatic `1 Major`. S1 LED is bright when the current formula has a
  seventh or extended harmony (the Bright rows in the tables above) and off
  otherwise.
- **S2 (STOP 2, CC 38)** cycles the shared chord inversion root → 1st → 2nd
  → root and briefly shows the new number on the display (`1`, `2`, then `0`
  when wrapping back). First inversion raises the lowest chord tone by an
  octave; second inversion raises the two lowest chord tones by an octave;
  resulting notes are re-sorted ascending. If a raised tone would collide with
  another chord tone on a short scale, it is raised further octaves until
  unique. If any tone would exceed MIDI 127, the chord falls back to its
  root-position voicing at the selected octave, keeping every note ascending,
  duplicate-free, and within MIDI 0–127. If root position is outside range,
  that pad is unavailable/off. S2 has no LED state requirement.
- Formula indices and inversion are retained across TYPE Notes/Chords
  toggles, track and clip changes, and root/scale changes (switching families
  restores the target family's retained formula index); they reset only when
  the script reloads. Changing formula/inversion keeps the active pad index
  when its new voicing is valid, else falls back to pad 1 when valid, else
  clears the active selection. They affect the active chord, its Select-mode
  press audition, pad presence hints, and Steps matching. Changing voicing
  never rewrites existing clip notes or steps, so a step matches/removes only
  the current voicing's notes.
- S1 and S2 are no-ops outside Chords Select (Drum mode, Melodic Notes
  sub-mode, and Steps mode) and report `MODIFIER_UNAVAILABLE_MESSAGE`; in
  particular S2 shows no inversion number there.
- In Steps mode the active chord toggles as one unit: turning a step ON adds
  all active chord tones at that step with shared start time, duration
  0.25 beat, velocity 100 (completing an existing partial chord without
  duplicating tones); Steps-mode pad presses are silent. Turning the step
  OFF removes only that chord's tones at that step, silently, leaving other
  notes untouched. A step is ON only when all active chord tones exist at the step
  start.
- Encoder push auditions the active chord as a short chord stab.

### 8.5 Steps mode

In Steps mode the 16 pads are steps 1–16 of the **active selection** of the
selected clip slot at 1/16 resolution (first bar): step 1 (top-left pad,
CC 32) starts at beat 0, step 2 at beat 0.25, … step 16 (bottom-right pad,
CC 23) at beat 3.75, reading left-to-right and row by row downward.

- **Press OFF step → ON**:
  - If the selected slot is empty and the track is MIDI, creates a 1-bar
    (4-beat) clip (`clip_slot.create_clip(4.0)`), then adds the active
    selection notes at the step start with duration 0.25 beat and velocity
    100 (Nudge 0, Pitch offset 0). Clip creation and note additions are in one
    undo group.
  - If the slot already has a MIDI clip, adds the active selection notes at
    the step start; existing clip length and resolution are unchanged and
    notes outside the first bar are untouched.
  - For chords, all chord tones are added together (missing tones only, never
    duplicates).
  - Steps-mode pad presses are **silent**: no note is sent through the
    bridge. (Select-mode pads and encoder push still audition; if `F1Bridge`
    is missing those auditions are silent and the missing-bridge status is
    shown.)
- **Press ON step → OFF**: removes only the active selection's notes whose
  start time falls at/in that step (within tolerance; chord tones together)
  and is silent. Other voices/notes at that step and at other steps are
  untouched. One undo group. The removed notes are remembered while the pad
  is held so turning the encoder restores them with the edited parameter
  (section 8.8); releasing without turning leaves the step OFF.
- **Step ON state**: a step is ON for the active selection when the clip has
  notes for every pitch of the selection within that step's start-time
  window (`step_start − 0.001` inclusive up to `step_start + 0.25 − 0.001`),
  so nudged notes remain owned by their step. A step holding only some of the
  selection's pitches (or unrelated notes) is not ON and renders dim
  blue-grey.
- **Steps mode pad colours** (highest precedence first):
  1. held step: cyan (`CYAN`);
  2. playhead while the selected clip plays: playhead colour (`PLAYHEAD`,
     bright yellow); overrides active/other/off;
  3. active selection ON step: bright green;
  4. step not ON for the active selection but containing any notes (other
     voices/notes, or only a partial chord/subset): dim blue-grey;
  5. truly empty step: off.
  Select mode is unaffected by the playhead.
- **No step held + encoder turn**: cycles the active selection without
  leaving Steps mode (Drum: all 16 pads including empty; Melodic Notes: the
  16 picker notes; Chords: available chord degrees) and shows the selection
  code on the display. Stops/restarts selection context accordingly.
- **Step held + encoder turn**: edits the armed step parameter of that held
  step (section 8.8).
- **Encoder push**: auditions the active selection (section 8.6).
- Audio clip slot or non-MIDI/unsupported clip: no edits, all pads off,
  status/log message (`AUDIO_CLIP_MESSAGE` or `NON_MIDI_CLIP_MESSAGE`). No
  clip target or no active selection: safe no-op (`NO_TARGET_CLIP_MESSAGE`).
- Selecting a different track or clip slot refreshes the grid through the
  Live track/scene refresh hooks (`_on_selected_track_changed`,
  `_on_selected_scene_changed`) and the `Song.view.highlighted_clip_slot`
  observer where Live provides it (see section 9 for observer caveats).
- Steps always targets Live's highlighted clip slot. Launching or relaunching
  a clip from the session-page Clip Grid immediately highlights that launched
  slot in Live and refreshes the Basic context (section 8.1), so the launched
  clip is already ready for step sequencing when you switch pages. Manual clip
  selection in Live always wins.

### 8.6 Encoder turn and encoder push

Encoder turn CC 42 is interpreted as relative two's-complement steps: values
1–63 are clockwise/next positive deltas, values 65–127 are counter-clockwise
negative deltas (`value − 128`), and values 0 and 64 are no-move
(`F1Main/midi_translation.py:encoder_turn_delta`). Context-sensitive
behaviour:

| Context | Encoder turn | Display |
|---|---|---|
| Select mode, Drum | Cycles the active drum note previous/next one MIDI note at a time within the current 16-note page, including empty pads; wraps inside the page (`pad 16 → pad 1`, `pad 1 → pad 16`). | Local pad number `1`–`16`. |
| Select mode, Drum + `S3` or `S4` held | Jumps 16 notes (one page) per encoder step; clockwise advances, counter-clockwise goes back; local pad position preserved. After an octave jump, pages are relative to the shifted window start. | New page start note (`36, 52, 68, 84, 100, 116, 4, 20`, >99 dot convention) until next action. |
| Select mode, Drum, `S3`/`S4` tapped | Shifts the whole 16-note drum window down/up one octave (12 MIDI notes, wrapping modulo 0–127), preserving local pad position. | New window start note until next action; status `F1: Octave down/up — Drum <note>`. |
| Select mode, Melodic (Notes and Chords) | Moves the active note/chord root by whole scale degrees across the full in-scale MIDI range, clamping at the range ends; the 16-degree window scrolls to keep it visible. | Scale degree of the note / chord root `1`–`N`. |
| Steps mode, no step held | Drum: single-note scroll within current 16-note page (wrap pad 16 ↔ pad 1); `S3`/`S4` + encoder jumps 16-note drum page. Melodic Notes/Chords: full-range scale scroll. | Drum local pad number `1`–`16` (page jump shows new page start note until next action) or melodic/chord degree `1`–`N`. |
| Steps mode, step held | Edits armed parameter of that held step (Velocity/Gate/Pitch/Nudge). | Armed parameter's current value. |
| Audio/empty track | Safe no-op with status message. | Unchanged. |

**Encoder push (CC 41)** auditions the active selection (note, chord, or drum
voice) through the bridge as a short Note On/Off (~0.25 s), in Select and
Steps modes. With no active selection it reports `NO_ACTIVE_SELECTION_MESSAGE`;
with no bridge it reports the missing-bridge status (silent).

### 8.7 Device controls K1–K4 / F1–F4, banks, value scaling

The four knobs (K1–K4, CC 2–5) and four faders (F1–F4, CC 6–9) control the
**context device's** real parameters in Select, Steps, and the Scale/Key
overlay. This is independent of the armed step parameter.

- **Parameter filtering**: `Device On` / `Device Active` utility entries are
  removed from the mapped list; raw Live parameter indexes are preserved for
  writes. K1 maps to the first real parameter (Drift Cutoff, Rack Macro 1,
  etc.).
- **Bank layout**: 8 real parameters per bank; K1–K4 control positions 1–4
  of the current bank, F1–F4 positions 5–8. Bank count =
  `ceil(parameter_count / 8)`.
- **Context device**: Drum mode = first device in the active drum pad's first
  chain; Melodic mode = the selected ("blue hand") device on the selected
  track, or if none is selected the first device with real control parameters
  (including a device nested in a paramless rack). Selecting a track therefore
  maps its instrument/rack even without clicking the device first. No
  device/parameter = idle.
- **Curated Drift performance banks**: Drift uses three personal banks
  matched by parameter name before its default banks:
  `Osc 1 + Amp Env` (Osc 1 Wave/Oct/Shape/Gain on K; Env 1 ADSR on F),
  `Filter + Filter Env` (LP Freq, LP Res, HP Freq, LP Mod Amt 1 on K; Env 2
  ADSR on F), and `Osc 2 + Character` (Osc 2 Wave/Oct/Detune/Gain on K;
  Noise Gain, LP Type, Key > LPF, LP Mod Amt 2 on F). Remaining real Drift
  parameters then appear in original order as compacted `Default 1`,
  `Default 2`, ... banks, excluding parameters already in personal banks.
  Other devices use default banks from bank 1.
- **Bank navigation**: hold `CAPTURE` and turn the encoder clockwise/next or
  counter-clockwise/previous; banks wrap. The display shows bank `1`–`N` and
  status shows `F1: Parameter bank N/M — <bank name> — K: <names>; F: <names>`.
  Pressing and holding `CAPTURE` does not toggle recording; a tap on release
  still toggles record/overdub in Select (Steps unavailable status).
- **Bank memory**: each track + device keeps its last bank; switching away
  and back restores it. First visit starts at bank 1. In-session only.
- **Value scaling**: after a bank/device/track change, movement immediately
  changes the parameter and scales smoothly toward the nearest rail until
  physical and parameter positions converge, then tracks 1:1. The first CC
  after startup seeds the physical position; no pickup wait is required.
- **Display/status**: successful continuous writes show the parameter's
  normalized value 0–127 on the display and `F1: <name> — <value>` in status.
  Quantized/selector parameters (Osc 1 Wave, Osc 2 Wave, LP Type, switches)
  step through their value items; the display shows the 1-based option number
  and status shows the option name (e.g. `F1: LP Type — Bandpass`). A failed
  write reports `PARAMETER_WRITE_FAILED_MESSAGE` and leaves the display
  unchanged. Unassigned controls (partial banks/missing layout slots) are
  inert; no context device reports `NO_CONTEXT_DEVICE_MESSAGE`.

### 8.8 SIZE and held-step parameter editing

**SIZE** (CC 17) cycles the armed step parameter; it works in Select and
Steps modes and never rewrites existing steps. Default armed parameter is
Velocity. In Melodic modes (Notes and Chords):

`Velocity → Gate/Length → Pitch → Ratchet → Nudge`
(codes `1 → 2 → 3 → 5 → 4`)

Drum mode skips Pitch:

`Velocity → Gate/Length → Ratchet → Nudge`
(codes `1 → 2 → 5 → 4`)

Each SIZE press flashes the stable parameter code on the display (`1`–`5`:
1 Velocity, 2 Gate, 3 Pitch, 4 Nudge, 5 Ratchet). Entering Drum mode while
Pitch is armed falls back to Velocity.

#### Editing a held step

Hold a step pad in Steps mode and turn the encoder to edit that held step's
armed parameter. The held pad shows its cyan (`CYAN`) held-step colour while
held.

- Edit target is the active selection's notes in the held step's 1/16 cell
  (`step_start − ε` to `step_start + 0.25 − ε` beat, ε = 0.001); only those
  notes change; notes at other steps are untouched.
- Pressing an OFF step toggles it ON and creates notes with the defaults
  below; keeping that pad held and turning the encoder shapes the freshly
  placed step. Pressing an already ON step toggles it OFF and removes its
  notes, but its active-selection notes are captured before removal: while
  that pad is still held, turning the encoder restores/re-adds those notes
  with the edited parameter (works for Velocity/Gate/Pitch/Nudge in Drum,
  Melodic Notes, and Chords). Releasing without turning leaves the step OFF
  as before. The restore displays the edited value and each encoder tick
  opens one undo group (the initial toggle-OFF removal is its own prior
  group). Only when there is truly no target (e.g. empty selection/step) is
  the turn a safe no-op with `STEP_PARAMETER_NO_TARGET_MESSAGE` and unchanged
  display.
- The display shows the armed parameter's current value on every encoder
  tick. Missing bridge only affects audition; editing and display still work.
- Each encoder tick that changes the held step is one undo group. Changing
  the armed parameter with SIZE affects only subsequent held-step edits, not
  existing notes.
- **Multi-step toggle**: press and hold multiple step pads before any edit
  interaction (encoder/SIZE/S preset) to enter batch toggle mode. All held
  pads show cyan; encoder/SIZE/S1-S4 show
  `F1: Multi-step toggle — release step pads before editing` and are ignored.
  Empty steps add the active selection event, occupied steps clear the active
  event for the active drum voice; mixed add/clear is supported. Releasing any
  pad keeps the batch pending until all pressed pads release, then commits
  everything in one undo group (creating an empty clip once if needed;
  add-failure restores cleared notes). Success status is
  `F1: Steps 1, 3 added/cleared/toggled — REVERSE to restore`. If a single
  held step is edited first, additional pad presses are ignored until release.

| Parameter | Range / default | Edit and display |
|---|---|---|
| Velocity | 0–127, default 100 | Non-ratcheted target notes get the raw MIDI velocity (`±1` per tick, clamped). On a ratcheted step it sets the first-hit base and automatically ramps hits linearly to 50% of base at the last hit (`round(base × (1 - 0.5 × i/(N-1)))`, floor 1). Display raw value 0–127 (100–127 appear as `00`–`27` + dot on F1 hardware). |
| Gate/Length | 1–16 steps, default 1 | Duration = steps × 0.25 beat (`±1` step per tick, clamped). Display steps `1`–`16`. Current steps derived by rounding `duration / 0.25` and clamping to 1–16. |
| Pitch | scale degrees; default offset 0 | **Melodic only**; skipped/unavailable in Drum. Moves the held step's note or all chord tones by one scale degree per tick, staying in the selected clip's scale (or the F1 pending scale when no clip exists). For chords every tone and the chord root are transposed diatonically; the scale-degree mapping is strictly increasing, so tones stay distinct and ascending (including formula/inversion voicings). Movement **clamps at the MIDI 0–127 boundary**: an out-of-range move stops at the furthest common scale-degree shift that keeps every moved tone (and root) inside MIDI 0–127, so notes stay in scale with no out-of-range MIDI notes. Display resulting scale degree of the note/chord root `1`–`7` (or `1`–`N`). |
| Ratchet | 1–4, default 1 | Repeats every pitch in the held event N times at evenly spaced starts inside the 1/16 step, with Nudge shifting the pattern within the first slot and duration `gate_duration / N` capped at one ratchet interval. Display 1–4; status `F1: Ratchet off` for 1 or `F1: Ratchet Nx`; presets 1/2/3/4. Drum repeats only the active hit; Chords repeats all voices per hit. Changing count replaces the held event notes in one undo group; Gate readback multiplies back by N so ratchet caps effective Gate at 1 step. |
| Nudge | 0–99 (% of one step), default 0 | `start_time = step_start + (nudge / 100) × 0.25` beat; 0 = on grid, 99 = delayed 99% of a step (`±1` per tick, clamped). With Ratchet N>1, Nudge is a percentage of the first ratchet slot (`STEP_BEATS / N`) so all hits stay in the step. Display `0`–`99`. The nudged note remains in its step's ownership window (`99%` is below the `0.25 − 0.001` cell end), so its pad stays ON and pressing it again toggles it OFF normally. |

New step notes always start with Velocity 100, Gate 1 step (0.25 beat),
Ratchet 1, Nudge 0 (on grid), and Pitch offset 0 (the selection's own
pitch(es)). Note: Live 12 Lite does not expose or honour note Probability /
Chance, so Probability is not an F1 SIZE parameter; other existing Live note
fields are still preserved by backend note edits.

### 8.9 Record/overdub and record quantization

**CAPTURE** (CC 14) toggles record in **Select** mode only. The CAPTURE LED
is bright while recording and off otherwise.

- **Record ON**: the selected track is armed (`Track.arm = True`), Live's
  current `Song.midi_recording_quantization` is read and stored, the active
  F1 QUANT choice is applied to
  `Song.midi_recording_quantization`, `Song.session_record` is enabled, and
  recording starts in the highlighted clip slot:
  - empty MIDI slot: `ClipSlot.fire(record_length=4.0)` (one bar) with the
    track armed and Session Record enabled, creating a 1-bar clip and
    recording into it (falls back to `slot.fire()` if `record_length` is
    rejected with `TypeError`);
  - existing MIDI clip: `ClipSlot.fire()` with Session Record enabled, which
    records new notes into the playing clip (overdub);
  - audio/unsupported clip, audio/empty MIDI track, or no selected clip slot:
    safe no-op with status/log message (`RECORD_UNAVAILABLE_MESSAGE`).
- **Record OFF**: `Song.session_record` is disabled, the previous Live
  `Song.midi_recording_quantization` is restored, and the clip/transport are
  left as-is (no stop, no deletion). If the track was unarmed before CAPTURE,
  its arm state is restored to off; a track that was already armed stays
  armed. Failed begin/start paths restore arm, quantization, and session
  record. If Live's recording quantization cannot be read or written, a
  diagnostic is logged (`F1Main: records: ...`) and recording continues with
  the current quantization instead of failing start; specific begin failures
  log the exact stage. If stopping/restoring fails, reports
  `RECORD_FAILED_MESSAGE`. The F1's own chosen quantization choice persists
  across record on/off.
- **Steps mode**: CAPTURE is ignored (`RECORD_STEPS_MODE_MESSAGE`). Entering
  Steps while recording turns Record off and restores quantization.
- **Leaving Select / changing track / changing clip slot** while recording
  turns Record off and restores quantization safely, leaving the clip
  intact. If recording context becomes invalid (e.g. track loses its
  instrument or clip becomes audio), Record also stops safely.
- **Pads while recording**: Select-mode pad presses send Note On (velocity
  100) through `F1Bridge`, and releases send Note Off, so notes/chords are
  recorded with held durations. If `F1Bridge` is missing, record still
  toggles but produces no sound; missing-bridge message is logged/status.

**QUANT** (CC 13) cycles the seven-value record quantization list in order:

| Choice | Display code | Notes |
|---|---:|---|
| Off | `0` | |
| 1/4 | `4` | |
| 1/8 | `8` | |
| 1/8T | `108` | `8•` (triplet; 108 renders `08`+dot) |
| 1/16 | `16` | **default** |
| 1/16T | `116` | `16•` (116 renders `16`+dot) |
| 1/32 | `32` | |

Each QUANT press flashes the new choice's code on the display. Starting from
the default `1/16`, presses cycle `116` (1/16T), `32` (1/32), `0` (Off), `4`
(1/4), `8` (1/8), `108` (1/8T), back to `16`. While recording, the selected
choice is applied immediately to Live's `midi_recording_quantization`; while
stopped, QUANT only changes the F1's stored choice and does not modify Live's
quantization. `1/8+1/8T` and `1/16+1/16T` are intentionally not in the cycle,
but a previous Live value of either is still restored on Record OFF.

#### LOM calls implemented (verify on Live 12.1.11)

Implemented in `LomLiveBackend` (`F1Main/backend.py`):

- arm: `Song.view.selected_track.arm = True`;
- quantization read/write:
  `Song.midi_recording_quantization = Live.Song.RecordingQuantization.<member>`;
  the controller uses neutral `RecordQuantization` enum values in
  `F1Main/backend.py`; `LomLiveBackend` resolves the Live member against
  `LIVE_RECORDING_QUANTIZATION_ALIASES`, normalized member names, then the
  documented nine-value order `Off`, `1/4`, `1/8`, `1/8T`, `1/8+1/8T`,
  `1/16`, `1/16T`, `1/16+1/16T`, `1/32` (see section 9);
- session recording: `Song.session_record = True/False`;
- start recording: `Song.view.highlighted_clip_slot.fire(record_length=4.0)`
  for an empty slot (falls back to `slot.fire()` on `TypeError`) and
  `slot.fire()` for an existing clip.

### 8.10 Playback feedback: playhead highlight

While the selected clip is playing, the Steps grid shows a yellow playhead
colour on the current step pad (moving left-to-right, row by row downward).
Launching a clip from the session Clip Grid highlights it immediately
(section 8.1), so the launched clip is already the Steps target and shows the
playhead when you switch to the step page. The 7-segment display does not
count steps during playback; it only shows transient values.

- **Playback evaluation** happens only while `Song.is_playing` is true. The
  selected clip's playing state comes from `ClipSlot.is_playing`, with
  fallback to `Clip.is_playing`, then `Song.is_playing` if unavailable. The
  selected slot must contain a clip.
- **Position source**: `Clip.playing_position` when available and
  non-negative, else `Song.current_song_time`.
- **Step calculation**:
  `step = clamp(floor((position mod 4 beats) / 0.25 beat), 0, 15) + 1`,
  giving 1–16 on the 1/16 grid over the first 4-beat bar. Positions wrap
  modulo 4 beats, so looping or longer clips repeat the 16-step playhead.
- **Highlight conditions**: requires a MIDI clip on a Drum or Melodic track
  (the same targets Steps mode edits); `Song.is_playing` true and selected
  clip actually playing. Stopped transport, non-playing/empty slot, audio
  clip, or audio/empty track show no playhead highlight. Select mode never
  shows the playhead colour.
- **Event-driven updates + fallback poll**: `F1Main` registers a
  `Song.current_song_time` listener (when available) that calls
  `SequencerController.tick()` on each time update, so playhead movement is
  driven by Live's transport updates rather than by a timer alone. A 50 ms
  `_Framework` looping task (`PLAYBACK_POLL_INTERVAL = 0.05`) remains as a
  fallback for mode changes, SYNC LED, display transient expiry, and
  environments without the listener; both are cleaned up on `disconnect()`.
  `_render_pads()` only sends CCs for pads whose colour actually changed, so
  a playhead step transition sends two pad CCs (old step, new step) instead
  of all 16. Track/clip-slot refresh hooks and the transport listener (where
  available) also refresh state so stale highlights clear on changes. The
  playback poll also checks the selected clip's root note, scale name, and
  scale intervals (or the pending working scale) in Melodic mode, so
  external clip scale/root changes and newly created clips refresh without
  Song scale listeners.
- **Display** (also section 7.6): transient messages (~0.8 s; latest wins and
  restarts timer); otherwise the last value is kept. Running steps are not
  shown on the display.
- **Steps pad precedence**: held cyan > playhead > active ON bright green >
  other-notes dim blue-grey > off. Held-step cyan remains distinct from the
  playhead when both target the same pad.
- Playhead works the same in Drum, Melodic Notes, and Chords Steps.
- `disconnect()` kills the poll task, removes listeners, and releases any
  held pad notes via Note Off.

### 8.11 Transport, undo, and state safety

- **SYNC** (CC 12) toggles Live's transport: `Song.start_playing()` when
  stopped, `Song.stop_playing()` when playing. SYNC LED is bright while
  `Song.is_playing` and off while stopped. The LED follows external transport
  changes on every playback poll (50 ms fallback) and via the
  `Song.is_playing` listener when Live provides one. A failed backend call
  is a safe no-op with `TRANSPORT_FAILED_MESSAGE` logged/shown.
- **REVERSE** (CC 15) calls `Song.undo()`. After a successful undo the
  controller clears any held-step edit target, re-reads selected clip
  state/notes and playback state, and repaints pads/display. A failed call is
  a safe no-op with `UNDO_FAILED_MESSAGE` logged/shown.
- **Undo grouping**: each user clip mutation is wrapped in one undo group via
  `Song.begin_undo_step()` / `Song.end_undo_step()` (safe `try/finally`
  transaction; end call runs even on failure):

| Action | One undo group contains |
|---|---|
| Step toggle ON on empty slot | clip creation (`create_clip(4.0)`) **and** the new note(s) |
| Step toggle ON on existing MIDI clip | the new note(s) (all chord tones in one add) |
| Step toggle OFF | removal of all notes of the active selection at that step (chord tones together) |
| Existing ON step edit (press ON step, keep held, turn encoder) | removal from the toggle-OFF is its own prior group; the restoring note add with the edited parameter is one group for that tick, and each further tick updates in its own group |
| Held-step parameter change | all note updates for that single encoder change; each subsequent tick is its own group |
| Chord Pitch edit | all transposed chord tones in one update/group |

  Invalid/no-op actions (audio clip, no active selection, held step with no
  notes, clamped parameter that changes nothing, failed edit) do not open a
  group; failed edits still close any group they opened and log/show
  `STEP_EDIT_FAILED_MESSAGE`. `CLIP_CREATE_FAILED_MESSAGE` reports a failed
  clip creation.

- **Selected track/mode changes** recompute Drum/Melodic/None mode, pick a
  safe default active selection (Drum = C1 / note 36 even if empty, Melodic =
  scale root at octave 3, Chords = degree-1 triad), reset context
  context device and its remembered bank (new contexts start at bank 1;
  value scaling re-engages for knob/fader takeover), stop Record and restore
  Live's previous quantization if active, clear held step, recompute/clear playhead
  and pending display transient, and repaint pads, display, and button LEDs
  (including SYNC). Audio/empty tracks enter None mode with no active
  selection: controls are safe no-ops.
- **Track type changes** (adding/removing a Drum Rack or instrument) are
  re-evaluated on refresh and on the playback poll so mode/pads/context
  follow the selected track's current devices.
- **Selected clip-slot changes** refresh clip state/notes and Steps grid,
  clear the held step, turn Record off safely (restoring quantization) when
  active, keep the active selection (rebuilt for the new slot) and current
  bank on the same track. In Steps mode an audio/unsupported clip slot is
  reported with `AUDIO_CLIP_MESSAGE` / `NON_MIDI_CLIP_MESSAGE` when entering
  Steps or pressing a step and leaves the pads off with no edits; an
  audio/empty track reports `NO_TRACK_MODE_MESSAGE` on refresh.
- **Scale/root changes** detected through listeners, refresh, or the
  playback poll refresh the Melodic picker, reset the window to the
  octave-3 root, and return to the default selection (scale root or Chords
  degree 1). Existing clip notes are never transposed or rewritten. Chord
  formula family indices and shared inversion are retained. If the Scale/Key overlay is open when
  an external root or scale change arrives, it stays open and synchronizes
  its current bank and scale to the new Live state.
- All no-op/error feedback goes through one helper: log with `log_message`,
  show in Live's status bar with `show_message`, and store `status_message`.
  No numeric error codes are shown on the 7-segment display (the display
  keeps its current value). See section 10 for the message table.

### 8.12 Scale/Key overlay and control framework (V2)

The control ownership matrix, tap/hold rules, blocked controls, and numeric
display code tables are documented in
[control-framework.md](control-framework.md).

- **Entering and exiting**: hold TYPE for 0.5 s in Melodic Select (Notes or
  Chords) to open the Scale/Key overlay. Entering releases any held pad
  audition notes safely through the bridge and clears held pad/step state.
  A short TYPE tap in the overlay exits back to the previous picker and
  active selection; releasing after a TYPE hold does nothing.
- **Root selection**: overlay pads 1–12 select roots C–B in Select pad order
  (`pad 1 = C / code 1` through `pad 12 = B / code 12`); pads 13–16 are off
  and inert. Selected root pad is bright warm yellow (`BRIGHT_WARM_YELLOW`),
  other root pads are dim blue (`DIM_BLUE`), pads 13–16 are off
  (`OFF`); this matches the tonic root hue used by Melodic Notes/Chords.
  Selecting a root flashes its numeric code `1`–`12` transiently.
- **Root writes**: with a MIDI clip selected, selecting a different root
  writes `Clip.root_note` through the safe backend operation; with an empty
  or non-MIDI slot it updates the F1 pending/working root without writing
  Live. Success resets the picker window to the octave-3 root and the default
  selection (scale root in Notes, degree-1 chord in Chords), and re-renders
  pads, LEDs, and presence hints; chord formula family indices and shared
  inversion are retained and existing clip notes and other clips are
  untouched. Selecting the already-active root shows its code without
  writing Live or resetting selection. A failed write reports
  `ROOT_WRITE_FAILED_MESSAGE`, leaves state unchanged, keeps the overlay
  open, and allows retry.
- **Scale catalog**: the script reads Live's available scales through
  `Song.get_all_scales_ordered()` (with a defensive fallback lookup on
  `Live.Song`) and normalizes them. Entries need a non-empty name and a
  non-empty sorted duplicate-free integer interval list in `0`–`11` that
  includes `0`; duplicate names keep the first entry (case-insensitive,
  preserving the first spelling) and malformed entries are dropped. If the call is missing, fails, or produces no valid entries,
  the built-in fallback catalog supplies Chromatic and every Main and
  Pentatonic/Blues/Symmetric scale with standard intervals. Chromatic is
  synthesized with intervals `0`–`11` when Live omits it. If Live's active
  scale name and intervals are valid but missing from the catalog, the
  active scale is injected into the Other bank. Live 12.4's scale list has
  no settable Chromatic entry; when `set_selected_clip_scale_name` rejects
  Chromatic, the F1 keeps Chromatic as a local 12-tone mode for the selected
  clip (or as pending local mode with no clip: Live root/scale stays
  unchanged, and selecting any Live scale or an external clip scale change
  exits local mode). All reads are defensive and never crash the script.
- **Scale banks and indices**: scales are ordered into Main (Major, Minor,
  Dorian, Phrygian, Lydian, Mixolydian, Locrian, Harmonic Minor, Melodic
  Minor), Pentatonic/Blues/Symmetric (Major Pentatonic, Minor Pentatonic,
  Minor Blues, Whole Tone, Half-whole Dim., Whole-half Dim.,
  Chromatic), and Other (all remaining Live scales sorted case-insensitively
  by name, plus an injected unknown active scale). Missing curated entries
  are skipped, every catalog scale appears in exactly one bank, and global
  indices are 1-based across the ordered banks as listed in
  [control-framework.md](control-framework.md) section 7.2. The overlay opens
  in the bank that contains the active scale and shows its scale index code.
- **Scale selection**: encoder turn cycles scales within the current bank
  with wrap-around. `S3`/`S4` switch banks cyclically, skip empty banks, and
  select the first scale in the destination bank. Scale and bank changes
  show the selected scale's index code transiently. Selecting the
  already-active scale shows its code without writing Live or resetting the
  picker. A different scale writes the selected clip's `Clip.scale_name`
  through the safe backend operation, or updates the F1 pending/working
  scale when no MIDI clip is selected, then refreshes; success resets the
  picker window to the octave-3 root and default selection (very short
  scales keep the octave-3 root at pad 0 with out-of-range pads off),
  re-renders pads, LEDs, and presence hints, retains chord formula family
  indices and shared inversion, and never changes existing clip notes or
  other clips. A failed non-Chromatic clip write reports
  `SCALE_WRITE_FAILED_MESSAGE`, leaves clip and F1 scale/selection state
  unchanged, and keeps the overlay open for retry. Selecting synthesized
  Chromatic on Live 12.4 activates F1-local Chromatic mode instead (see
  "Scale catalog" above); selecting any Live scale or an external clip scale
  change exits local mode. External clip scale changes detected by refresh
  or the playback poll apply the same reset and keep an open overlay
  synchronized.
- **Pending scale inheritance**: the working/pending scale follows the most
  recently selected MIDI clip or overlay choice and survives empty slots and
  track switches. When a new empty MIDI clip is created (F1 Steps/CAPTURE or
  externally in the selected slot), its root and scale are written from the
  pending working scale before notes are added. Existing clips with notes
  are adopted and never overwritten. This lets each clip/song in one Live Set
  keep its own scale while new clips in the same working song stay in the
  same key.
- **Status bar info**: successful actions also send short `F1: ...` messages
  to Live's status bar via `show_message` (overlay scale/root, picker
  changes, formula/inversion, selected note/chord, clip/pending scale and
  new-clip inheritance). Errors remain `F1Main: ...` messages and override
  the info message for that action; info messages are not logged to
  Log.txt.
- **Overlay modality**: `SYNC`, `CAPTURE`, `QUANT`, `REVERSE`, knobs, and
  faders remain live. `BROWSE`, `SIZE`, `S1`, `S2`, and encoder push are
  blocked with `OVERLAY_ACTIVE_MESSAGE`. `S3`/`S4` and plain encoder turn
  control scale banks and scale cycling in the overlay and never fall through
  to normal selection scrolling; `CAPTURE` + encoder is the device-bank
  modifier and takes precedence while CAPTURE is held.
- **TYPE LED**: off in Melodic Notes, bright in Melodic Chords, dim in the
  Scale/Key overlay.

### 8.13 Shift page (current)

The Shift page is the Controller Editor SHIFT page with the isolated CC map in
section 7.7. Authoritative detailed behaviour is in
[current-features.md](current-features.md) section 7:

- Paired modes: **Session mode** (Clip Grid pads + Mixer K/F) and
  **Track/Device mode** (Track Controls pads + Device Controls K/F); `BROWSE`
  switches paired modes, `TYPE` overrides K/F independently.
- Native 4x4 Live session highlight; plain encoder moves one track, holding
  `BROWSE` + encoder moves one scene row, both clamp at edges.
- Clip pads always launch/restart clips from the beginning (never toggle stop);
  colors mirror clip color with dim/bright states; queued/triggered pads
  software-blink bright ↔ off on the playing song's beat (first half of each
  beat bright, second half off; 0.25 s fallback while stopped), and
  recording/triggered recording blink red bright ↔ off; audio and MIDI clips
  launch. Pressing an empty Clip Pad on a MIDI track creates an empty
  1-bar (4-beat) MIDI clip in that slot (one undo group, not launched, playing
  clip on the track unaffected) and targets it for Select/Steps; empty slots
  on non-MIDI tracks report `CLIP_CREATE_FAILED_MESSAGE`; missing slots report
  `NO_CLIP_SLOT_MESSAGE`. A successful launch or creation immediately
  highlights the slot in Live so it is already the Basic Select/Steps target
  when switching to the step/select page.
- Clip Grid modifiers (hold + Clip Pad): `BROWSE` + pad launches that pad's
  scene across all regular tracks via native `Scene.fire()` without changing
  Basic selected track/highlighted target; `CAPTURE` + populated pad duplicates
  the clip to the next empty same-track slot (forward scan, wrap once, one
  undo group, stopped copy, new slot targeted); `REVERSE` + populated pad
  deletes the clip in one undo group. Recording/queued-to-record sources are
  refused. Consumed modifiers suppress their normal release toggle even on
  failure; multiple modifiers or Track Controls pads are safe no-ops.
- Track Controls pads bottom -> top: Arm (red), Solo (blue), Track Activator
  (yellow), Select Track (cyan selected / dim blue). Selecting a track updates
  Live's selected track without recentering the window.
- Device Controls: selected track's blue-hand device (fallback first real
  device), `SIZE`+encoder cycles devices depth-first including rack chains,
  `CAPTURE`+encoder switches banks in Device Controls layer only; Basic Drift
  banks/value scaling/feedback apply.
- Mixer: faders = visible track volumes, **capped at 108** (`108/127` normalized
  volume; values above 108 clamp to 108 and status/display cap at 108; cap
  applies only to track-volume faders, not sends/pan/device controls); knobs =
  send level for selected send slot (`SIZE` tap cycles Send A/B/... with wrap;
  `SIZE`+encoder is a no-op in Mixer layer);
  `S1`-`S4`+encoder = lane pans in
  all Shift layers; value scaling on faders and send knobs; `S1`-`S4` tap stops
  the lane's clip on release if encoder not turned (S LED blinks bright ↔ off
  synced to the song's beat while the stop is pending with
  `fired_slot_index == -2`); `ENCODER_PUSH` stops all clips.
- `REVERSE` toggles Clip/Device detail view on release on Shift page (LED dim
  Clip, bright Device, off hidden); when held with a Clip Grid pad it deletes
  the clip and suppresses the view toggle. Basic page REVERSE remains undo.

### 8.14 Runtime safeguards

- If any held pad, step, button, or audition note remains with no input event
  for 8 seconds (`INPUT_STALE_TIMEOUT_SECONDS`), the controller releases all
  held inputs/notes and reports `F1Main: released stale input state`.
- Hold `TYPE` and press `ENCODER_PUSH` for immediate panic release on either
  page: all held inputs/audition notes are released, the TYPE tap/hold action
  is suppressed, and status reports `F1: Panic — released held controls`. On
  the session page it does not stop all clips.
- Disconnect/reload sends Note Off for held pads and active F1Bridge notes
  before closing the helper. The bridge helper has a 5 s startup timeout and a
  failed helper send attempts a rate-limited restart (2 s minimum) before the
  control-surface fallback; F1Main rediscovers a reloaded bridge after
  disconnect.
- Live callback exceptions are logged with rate limiting instead of escaping
  into Live; nested refresh requests are deferred until the current event or
  refresh finishes.
- Playhead timing subtracts `Clip.loop_start` when looping and
  `Clip.start_marker` when non-looping.
- Session-created 1-bar clips never inherit longer pending loop lengths;
  auto-follow page changes are locked while a step is held; selecting a track
  resolves its clip target to the same scene slot and syncs Live's highlight.

## 9. Pending hardware verification items (Live 12.1.11)

The scripts load and the full pure-Python unit test suite (stdlib
`unittest`) passes outside Live, but the following hardware/Live 12.1.11
details must be confirmed in the manual run. Each lists where to adjust code
if the hardware/Live differs.

| # | Item | Implemented assumption | What to verify on Live 12.1.11 / F1 | If different, adjust |
|---|---|---|---|---|
| 1 | Controller Editor encoder turn and display CCs | Encoder turn = CC 42, relative/endless: values 1–63 = clockwise/next, 65–127 = counter-clockwise/previous (`value − 128`), 0/64 = no move. Display = CC 43 output on channel 13 (script sends `0xBC, 43, value`). | Use a MIDI monitor plus the functional checklist: turning the encoder changes selection/octave/parameter; display shows transient/parameter values (no running-step display). Confirm CC 42/43 assignments in Controller Editor. | Update `ENCODER_TURN_CC` / `DISPLAY_CC` in `F1Main/control_map.py`; if the F1's relative format differs (e.g. absolute or a different relative encoding), update `encoder_turn_delta` in `F1Main/midi_translation.py`; if the display is Note-velocity-driven or different, update `F1MidiOutput.show_display` in `F1Main/midi_output.py`. Keep `REGISTERED_CCS` in sync if input CCs change. |
| 2 | Indexed pad palette and dim bits | `Color Mode = Indexed`, `LED On = For MIDI In`; Controller Editor manual Indexed values in `F1Main/feedback.py`: `OFF=0`, `DIM_BLUE=44`, `DIM_GREEN=28`, `DIM_WARM_YELLOW=16`, `DIM_CYAN=36`, `DIM_FUCHSIA=64`, `DIM_VIOLET=52`, `DIM_BLUE_GREY=68`, `BRIGHT_GREEN=30`, `BRIGHT_WHITE=70`, `BRIGHT_WARM_YELLOW=18`, `BRIGHT_FUCHSIA=66`, `BRIGHT_VIOLET=54`, `CYAN=38`, `PLAYHEAD=22`. | Observe pad colours in Select and Steps modes (active bright green, root/third/fifth/seventh role colours bright when present/dim when absent, non-role presence dim green, other pads dim blue, on/off, held cyan, playhead) and confirm each semantic is visually distinct and matches section 7.4's intent. | Update `PAD_COLOUR_MIDI_VALUES` in `F1Main/feedback.py` and the table in section 7.4; no controller logic change needed. If Indexed mode behaves differently, measure the raw values sent by the script for each semantic and map them accordingly. |
| 3 | Live 12.1.11 recording LOM call | Empty slot: `slot.fire(record_length=4.0)` (fallback `slot.fire()` on `TypeError`). Existing MIDI clip: `slot.fire()` with `Song.session_record = True` overdubs. Track armed first. | CAPTURE on empty MIDI slot creates a 1-bar clip and records pads; CAPTURE on existing clip overdubs without replacing; check clip/transport state. | Adjust `LomLiveBackend.start_recording_into_selected_slot` in `F1Main/backend.py`. If `record_length` is ignored or rejected, or Live needs `slot.create_clip(4.0)` before firing on an empty slot, implement that. If existing-clip fire replaces rather than overdubs, switch to the appropriate Live session-record/arm path (e.g. Push's `session_recording_component` pattern) there. |
| 4 | Live 12.1.11 `RecordingQuantization` enum names | `Live.Song.RecordingQuantization` (fallback `Live.RecordingQuantization`, then type of current value) with aliases in `LIVE_RECORDING_QUANTIZATION_ALIASES` and documented order `Off`, `1/4`, `1/8`, `1/8T`, `1/8+1/8T`, `1/16`, `1/16T`, `1/16+1/16T`, `1/32`. | Set QUANT choices while recording and confirm Live's `midi_recording_quantization` follows; Record OFF restores the previous value (including `1/8+1/8T` / `1/16+1/16T` if set before). Check Log.txt for errors. | Inspect the runtime enum member names in Live 12.1.11 and add correct alias spellings to `LIVE_RECORDING_QUANTIZATION_ALIASES` in `F1Main/backend.py` (and update the order only if Live's order differs). |
| 5 | Additional hardware observations | Display formats values 0–99 literally and 100–127 as `00`–`27` + dot; bank display sends integer 1–NN; `Song.view.add_highlighted_clip_slot_listener` / `highlighted_clip_slot` observer is attempted at startup. | Confirm display formatting for 100–127 (QUANT `108`/`116`, velocity 100–127) and bank numbers; watch Log.txt for `F1Main: could not observe Song.view.highlighted_clip_slot`; confirm selecting another clip slot refreshes the Steps grid (the listener, scene/track hooks, or playback poll should trigger refresh). | If display formatting differs, adjust `show_display`/code mapping in `F1Main/midi_output.py`; if the clip-slot observer is unavailable in Live 12.1.11, add a suitable refresh trigger in `F1Main/main.py` (or document that selecting a slot can require a scene/track refresh) and update the checklist note. |
| 6 | V2 TYPE hold gesture and Scale/Key overlay root write | TYPE tap toggles on release before 0.5 s; holding TYPE for 0.5 s (detected on the 50 ms poll / song-time tick) opens the overlay; with a MIDI clip selected `Clip.root_note` is written and read back through `LomLiveBackend.set_selected_clip_root_note`, or the F1 pending root is updated when no MIDI clip is selected. Overlay pads 1–12 map C–B to root codes 1–12, selected root bright warm yellow (`BRIGHT_WARM_YELLOW`), other roots dim blue, pads 13–16 off; blocked buttons report `OVERLAY_ACTIVE_MESSAGE`; failed writes report `ROOT_WRITE_FAILED_MESSAGE` and keep the overlay open. | On Live 12.4 with F1 hardware, verify button release CC 0 is delivered for TYPE and other buttons, tap vs hold feel at ~0.5 s, overlay entry/exit, root pad map and colours, transient codes `1`–`12`, successful clip root write resetting the picker without changing clip notes, pending root changes on empty slots, failed write behavior (if testable), and that overlay blocked/live controls match the matrix. | If Live does not deliver button release values or the display hold timing differs, adjust `F1Main/midi_translation.py` / `TYPE_HOLD_SECONDS` in `F1Main/controller.py`; if `Clip.root_note` write/readback differs, adjust `LomLiveBackend.set_selected_clip_root_note` in `F1Main/backend.py`; update setup/checklist accordingly. |
| 7 | V2 Live scale catalog, banks, and clip scale-name write | Catalog read tries `Song.get_all_scales_ordered()` then `Live.Song.get_all_scales_ordered()`, normalizes name/interval pairs, keeps first duplicate, drops malformed entries, and falls back to the built-in catalog when missing/failing/empty. Live 12.4 names the diminished entries `Half-whole Dim.` and `Whole-half Dim.` and has no settable Chromatic scale; Chromatic is synthesized and selected as an F1-local mode when Live rejects the scale write. Unknown active scales are injected into Other. `Clip.scale_name` is written/read back through `LomLiveBackend.set_selected_clip_scale_name`, or the F1 pending scale is updated when no MIDI clip exists; `Clip.root_note`/`Clip.scale_name`/`Clip.scale_intervals` are read on the 50 ms poll. Overlay encoder cycles within the current bank with wrap, `S3`/`S4` cycle banks skipping empty banks and selecting the first scale; entry and changes show 1-based global scale index codes; failed non-Chromatic writes report `SCALE_WRITE_FAILED_MESSAGE` and keep the overlay open. | On Live 12.4, confirm the catalog method name/available return shape, that the normalized bank ordering and index code table match the scales Live exposes (Main 1–9, Penta/Sym 10–16 including synthesized Chromatic, Other from 17), that overlay entry/encoder/S3/S4 write the selected clip's scale or pending state, that Chromatic activates local mode without changing clip/Live scale, that successful changes reset the picker while retaining chord formula/inversion and leave clip notes/other clips unchanged, that new empty clips inherit pending scale, that same-scale selection is a no-op, and that external clip changes synchronize an open overlay. | If the LOM call spelling/return shape differs, adjust `LomLiveBackend._raw_scale_catalog` / normalization in `F1Main/backend.py` and `F1Main/scale.py`; if `Clip.scale_name` write/readback differs, adjust `LomLiveBackend.set_selected_clip_scale_name`; update the code table and checklist if Live's catalog contents differ. |
| 8 | V2 Harmonizer chord formulas with S1/S2 | Scale-bound formulas (1–8) for non-Chromatic scales and fixed-semitone Chromatic formulas (1–15) for 12-semitone scales; separate retained formula indices per family, shared inversion 0–2; S1 cycles with wrap and shows 1-based index; S2 cycles root/1st/2nd; S1 LED bright for seventh/extended formulas; 16 pads are consecutive scale-degree roots across octaves; formula/inversion drive active voicing, presence hints, bridge audition, and Steps matching, with MIDI 0–127 voicing validation, collision resolution, root fallback, and unavailable pads off. | On Live 12.1.11/F1, verify S1 display indices and wrap in both families, S1 LED bright/off exactly per the formula tables, S2 inversion numbers and auditions, retention across TYPE/track/clip/root/scale changes and reset on reload, presence hints requiring the complete current voicing, Steps add/remove matching the current formula/inversion, high-pad unavailability/selection fallback, and that formula/inversion changes leave existing clip pitches untouched. | If formula offsets/order or LED rows differ from `F1Main/scale.py`, update the tables and controller tests; if MIDI-bound voicing/fallback or active-selection fallback needs adjustment, update `Scale.chord_voicing_with_formula` or `SequencerController._refresh_active_chord_voicing` and the checklist. |
| 9 | V2 final role-based Melodic pad colours | Precedence active selection > tonic/root > clip presence > normal in-scale > unavailable/off. Melodic Notes tonic degree-1 pads: bright warm yellow (`BRIGHT_WARM_YELLOW=18`) when not in clip, dim warm yellow (`DIM_WARM_YELLOW=16`) when present and inactive; non-tonic in-scale `DIM_BLUE=44`, non-tonic present `DIM_GREEN=28`. Melodic Chords tonic chord-root degree-1 pads bright/dim warm yellow by complete current tonic voicing presence; non-tonic pads `DIM_BLUE`/`DIM_GREEN` by complete current formula/inversion voicing presence; unavailable off. Overlay selected root `BRIGHT_WARM_YELLOW`, other roots `DIM_BLUE`, pads 13–16 off. Drum and Steps colours/precedence unchanged. | On Live 12.1.11/F1 hardware, verify every role visually in Melodic Notes and Chords across octaves (tonic pads 1 and 8 in the default window, warm yellow bright/dim), active selection always bright green over tonic and presence, non-tonic clip-present notes/chords dim green, partial chord voicings not dim green, tonic present-in-clip dim warm yellow, formula/inversion changes repainting tonic/presence hints, overlay root selector colours, and that Drum/Steps colours and precedence are unchanged. | If a semantic colour appears wrong, confirm `LED On = For MIDI In` and `Color Mode = Indexed`, then update `PAD_COLOUR_MIDI_VALUES` in `F1Main/feedback.py` and section 7.4; if tonic degree detection or precedence differs from the role table, update `SequencerController._melodic_pad_colour`, `_chord_pad_colour`, `_overlay_pad_colour`, or `_is_tonic_degree` and the controller tests. |
| 10 | F1Bridge CoreMIDI child helper (macOS) | Live ignores IAC packets with CoreMIDI timestamp 0; `F1Bridge` launches its bundled `f1bridge-midi-helper` child process (built with `swiftc`) and writes 3-byte notes to its stdin. The helper sends to IAC destination `from_python` with `mach_absolute_time()` timestamps; Live Input `IAC Driver (from_python)` Track ON supplies track input. F1Bridge Control Surface Output is `None`. | On macOS Live 12, confirm `F1Bridge: helper output ready -> IAC Driver from_python` in Log.txt, Select pad audition reaches the armed track via `from_python`, helper exits when F1Bridge disconnects, and missing destination shows the fallback log without crashing. | Rebuild with `bash F1Bridge/build_helper.sh`; adjust `DEFAULT_IAC_DESTINATION` in `F1Bridge/bridge.py` and the helper argument/default in `F1Bridge/helper/f1bridge_midi_helper.swift` if port names change; update docs/setup.md and checklist. |

## 10. Troubleshooting

### Logs and status messages

- Live log: `~/Library/Preferences/Ableton/Live <version>/Log.txt` (for
  example `~/Library/Preferences/Ableton/Live 12.1.11/Log.txt`). Search for
  `F1Main`, `F1Bridge`, and Python tracebacks.
- Live status bar shows `show_message` texts (`F1Main loaded`,
  `F1Bridge loaded`, `F1: ...` informational status messages, and the error
  status messages below). Error messages are logged to Log.txt; informational
  `F1: ...` messages are not logged individually.
- `F1Main` logs/statuses errors and no-ops with the exact message text; it
  does not log raw incoming CCs. `F1Bridge` logs `F1Bridge note on note=…`
  and `F1Bridge note off note=…` for every emitted note (useful to distinguish
  bridge activity from routing problems).

### Common problems

| Symptom | Likely cause | Fix |
|---|---|---|
| `F1Main` / `F1Bridge` missing from Control Surface dropdown | Folder copied to wrong path, package structure wrong (no `__init__.py`), or Live not restarted. | Verify `~/Music/Ableton/User Library/Remote Scripts/F1Main/__init__.py` and `F1Bridge/__init__.py`; restart Live. Ensure you copied the folders, not their contents. |
| Log has Python traceback after loading | Partial copy, old mixed files, or Python incompatibility. | Recopy all files of both packages from the repo, remove spikes/old scripts (`AAA_KF1_SEQ`, `F1Bsp`, `KontrolF1`), restart Live. Live 12 uses Python 3.11; the packages use standard Python 3 syntax. |
| `F1Main: F1Bridge control surface not found; pad audition will be silent` | `F1Bridge` row absent/disabled, bridge package missing/not loaded, or helper missing. | Add/enable row 2: `F1Bridge`, Input = None, Output = None; confirm `F1Bridge loaded` in Log.txt; toggle row off/on. Selection/display/step editing still work without the bridge. |
| Nothing sounds in Select/record | Missing bridge, IAC `from_python` offline, F1Bridge helper not built/found, wrong input Track routing, target track not routed/armed/audible. | Check in order: `F1Bridge loaded` and `F1Bridge note on/off` lines in Log.txt → log contains `F1Bridge: helper output ready -> IAC Driver from_python` (rebuild helper with `bash F1Bridge/build_helper.sh` if missing/failed) → Audio MIDI Setup IAC Driver online with port `from_python` → Live Input `IAC Driver (from_python)` Track ON → target track MIDI From `IAC Driver (from_python)` / All Channels, Monitor In, Armed, instrument loaded, volume up → F1Bridge Control Surface Input/Output both None. |
| `F1Bridge note on/off` is logged, but the track receives nothing | F1Bridge helper failed/not running or wrong IAC destination, or Input `from_python` Track is off / track MIDI From is wrong. | Check Log.txt for `F1Bridge: helper init failed` or `helper output unavailable`; confirm `F1Bridge/f1bridge-midi-helper` exists and is executable, rebuild with `bash F1Bridge/build_helper.sh`, and confirm IAC port `from_python` exists. Keep Input `IAC Driver (from_python)` Track ON and track MIDI From `IAC Driver (from_python)`/All Ins. |
| Notes emitted but no sound; or F1 pad presses produce no behaviour at all | Helper/IAC routing vs Controller Editor channel/CC mismatch. | If Log.txt shows `F1Bridge note on`, the script is emitting; verify the helper route above (`F1Bridge` → helper → IAC `from_python` with valid timestamp). If F1 actions don't change state or log, check F1 is in MIDI mode (SHIFT LED), Page 1 active, all controls on MIDI channel 13 (zero-based 12), and CCs match section 7.2; verify with an external MIDI monitor. `F1Main` only registers its mapped CCs. |
| Wrong control triggers / controls swapped | Controller Editor template CC/channel mismatch or old template/page active. | Compare each control in section 7.2 with Controller Editor and MIDI monitor; remember Page 1 vs Page 2 and SHIFT. If you intentionally change CCs, update `F1Main/control_map.py` (and `F1Main/midi_translation.py`/tests as needed). |
| Pad LEDs don't follow the script (fixed colours, all off, or wrong colour) | `LED On` not `For MIDI In`, or Color Mode not `Indexed`, or palette/dim bits mismatch on hardware. | Set pads `LED On = For MIDI In`, `Color Mode = Indexed`. Palette/dim values in section 7.4 are the verified Indexed mappings in `F1Main/feedback.py`; if a role looks wrong on hardware, confirm the LED/Color Mode settings, then measure and update `PAD_COLOUR_MIDI_VALUES`. Ensure the F1 input/output in the Control Surface row are the F1 ports (feedback is sent on the row's Output). |
| Button LEDs wrong | Button `LED On` not `For MIDI In`, or button LED polarity/config differs. | Set `LED On = For MIDI In` on BROWSE, TYPE, CAPTURE, SYNC, S1. TYPE is off in Notes, bright in Chords, and dim in the Scale/Key overlay. S1 is bright when the active chord formula includes a seventh or extended harmony, off otherwise. Buttons without script LED state (S2/S3/S4/QUANT/REVERSE/SIZE/encoder push) receive OFF (0) from the script; leave their `LED On` unconfigured if you want fixed LEDs. F1 button LEDs in MIDI mode are binary (0 off / >0 on); DIM is not distinguishable from BRIGHT, so session-page TYPE uses OFF in Mixer and BRIGHT in Device Controls. |
| Display blank or wrong values | Display assignment not CC 43/channel 13, wrong output port, or display value source different. | Confirm display CC 43 on channel 13 in Controller Editor and that `F1Main` Output is the F1 output port. The script only sends values on changes/transients; display never blanks. For 100–127 expect `00`–`27` + dot; if display uses Note velocity or another CC/channel, update `DISPLAY_CC` / `F1MidiOutput.show_display`. |
| Encoder turns wrong direction / does nothing | Encoder turn configured absolute or different relative format. | Set encoder turn CC 42 on channel 13, type relative/endless; expected values 1–63 clockwise, 65–127 counter-clockwise, 0/64 ignored. Adjust `encoder_turn_delta` in `F1Main/midi_translation.py` if the F1 encoding differs. |
| Knob/fader changes don't move device parameter | No context device (Drum pad chain empty / no blue-hand device), parameter write failed, or partial last bank slot unused. | Check status messages `NO_CONTEXT_DEVICE_MESSAGE` / `PARAMETER_WRITE_FAILED_MESSAGE`; ensure Melodic track has a device selected (blue hand) or Drum active pad has a device in its first chain. Value scaling moves the parameter immediately; the first CC after script startup only seeds the physical control position. Check the display value while moving. |
| CAPTURE + encoder doesn't change device bank | No context device/parameters, or only one bank (display/status still shows bank `1/1`). | Check status `F1: Parameter bank N/M — ...` and `NO_CONTEXT_DEVICE_MESSAGE`; bank state is remembered per track+device during the session. Hold CAPTURE while turning encoder; a CAPTURE tap on release still toggles record. |
| S3/S4 do nothing | In Select on a track with no Drum or Melodic context, or in the overlay Live's catalog call failed or the destination bank repeats the current scale. | In Melodic and Drum Select S3/S4 jump the whole 16-note window down/up one octave keeping the same pad position; in Steps they select pages 1–4; in overlay they switch scale banks (skipping empty banks). Device banks are switched with CAPTURE + encoder. |
| Scale does not change from the overlay | Selected clip scale write/readback failed, pending update while no clip, or selected scale already active. | Check status message: `F1Main: failed to set clip scale name` means the clip write failed and the overlay stays open for retry; no message and no change on an already-active scale is the documented no-op. Confirm `get_all_scales_ordered()` availability in Log.txt if the catalog fell back. |
| CAPTURE doesn't record / no clip | In Steps mode, audio/unsupported slot, no track/slot, bridge missing, or Live LOM recording call needs adjustment. | Press CAPTURE in Select mode on a valid MIDI track+slot; confirm status isn't `RECORD_UNAVAILABLE_MESSAGE`/`RECORD_FAILED_MESSAGE`. Ensure bridge/IAC routed. Verify `slot.fire(record_length=4.0)` / overdub behavior on Live 12.1.11 and adjust `start_recording_into_selected_slot` if needed (section 9, item 3). |
| QUANT doesn't change Live's value | QUANT pressed while stopped (by design) or recording quantization enum mapping failed. | While stopped, QUANT only stores the F1 choice; it applies to Live on Record ON (or immediately if already recording). Check Log.txt for `RECORD_FAILED_MESSAGE`; verify enum aliases (section 9, item 4). |
| Mode is Melodic on a Drum track, or no mode on an empty track | Mode detection uses the **selected track's** devices, including devices nested inside Rack chains: any Drum Rack (`can_have_drum_pads`/`has_drum_pads`) gives Drum; any other device on a MIDI track gives Melodic; no device or audio track gives None. | Select the intended track; load Drum Rack on its track (or inside a Rack chain) for Drum mode or another instrument for Melodic. Remove/none devices = safe no-op is expected. |
| Step edits do nothing | Selected slot is audio/non-MIDI, no active selection, track None, or slot not MIDI. | Check status message (`AUDIO_CLIP_MESSAGE`, `NON_MIDI_CLIP_MESSAGE`, `NO_TARGET_CLIP_MESSAGE`, `NO_TRACK_MODE_MESSAGE`). Use a MIDI track with a MIDI clip slot; empty slot creates a 1-bar clip on first ON step. |
| Pressing an empty Clip Grid pad does nothing / reports failure | The lane track has no MIDI input (`has_midi_input` false), the slot is missing, or `create_clip` failed. | Use a MIDI track and an existing empty scene slot. Expected: `F1: Created 1-bar clip — <Track> / Scene N`; the new clip is 4 beats, stopped, and becomes the highlighted Select/Steps target; any playing clip on the track keeps playing. |
| Pressing an ON step then turning encoder does nothing | The slot is audio/non-MIDI, no active selection, or the pressed step had no captured notes; otherwise pressing an ON step toggles it OFF/removes notes and, while still held, turning the encoder restores them with the edited parameter. | Keep the ON step pad held while turning; releasing without turning leaves it OFF. For genuinely missing targets the script reports `STEP_PARAMETER_NO_TARGET_MESSAGE` and leaves display unchanged. |
| Undo reverses wrong/too little | One undo group per action; ensure Live focused on the Set and that the action actually opened a group. | REVERSE calls `Song.undo()`; step toggles (including clip creation) and each held-step encoder tick are grouped. Invalid no-ops do not open groups. Check `UNDO_FAILED_MESSAGE` if backend undo unavailable. |
| Playhead highlight missing | Transport stopped, selected clip not playing, selected slot empty/audio, track None, or playhead only shown in Steps mode. | Start/fire the selected clip (SYNC only toggles global transport, not the clip). Ensure selected clip is playing and MIDI; switch to Steps (playhead never shows in Select). Clip position wraps modulo 4 beats over first bar. |
| Clip-slot selection doesn't refresh Steps grid | `Song.view.highlighted_clip_slot` observer unavailable in this Live version. | Check Log.txt for `F1Main: could not observe Song.view.highlighted_clip_slot`; trigger a refresh via scene/track selection or wait for the playback poll. See section 9 item 5 for adding a refresh trigger if needed. |
| Steps targets stopped clip while another clip plays | Normal if the stopped clip is highlighted in Live. F1 always targets Live's highlighted clip slot and does not override manual selection. | Launch the playing clip from the session Clip Grid (which highlights it immediately) or highlight the playing clip in Live before switching to the step page. |

| Shift page controls show right feedback but pads don't reset after page switch | Controller Editor Shift page CCs don't match section 7.7 or Shift pad LEDs not configured with channel 13 / Indexed mode. | Confirm `F1Main_Sequencer` Shift page map matches section 7.7; in MIDI Monitor Shift controls must send `0xBC` on CC 44–80, Shift display feedback is CC 81. Pads must be `LED On = For MIDI In`, `Color Mode = Indexed`, channel 13. |
| Shift page Mixer knobs/faders don't move or jump | Mixer layer not active (`TYPE` toggles K/F layer; Session mode default = Mixer), no sends on the Set, or value scaling seeded at first CC. | Confirm `TYPE` LED off (Mixer) and status shows `F1: ... Volume/Send`; first CC after startup/window/send change only seeds physical position; with no return tracks status says `F1: no sends available`. Track-volume faders intentionally cap at 108 in the display/status and write at most `108/127` normalized; values above 108 all map to 108. |
| Shift page `CAPTURE` + encoder doesn't switch banks | K/F layer is Mixer rather than Device Controls, or selected track/device has no context parameters. | Switch to Track/Device or press `TYPE` until Device Controls LED is bright; status otherwise says `Parameter bank requires Device Controls layer` or `no context device parameter available`. |

### Status/log message reference

All messages are logged with `log_message` and shown in Live's status bar via
`show_message` (except that missing-bridge handling on pad press/encoder
audition shows status without re-logging after load). Exact texts and triggers:

| Constant (`F1Main/controller.py`) | Message text | Trigger |
|---|---|---|
| `MISSING_BRIDGE_MESSAGE` | `F1Main: F1Bridge control surface not found; pad audition will be silent` | At load if no bridge, on CAPTURE record start, and status on silent audition attempts. |
| `AUDIO_CLIP_MESSAGE` | `F1Main: selected clip is an audio clip; Steps mode edits are disabled` | Selecting/entering Steps on an audio clip slot. |
| `NON_MIDI_CLIP_MESSAGE` | `F1Main: selected clip is not a MIDI clip; Steps mode edits are disabled` | Unsupported/non-MIDI clip slot. |
| `NO_TARGET_CLIP_MESSAGE` | `F1Main: no editable MIDI clip target in Steps mode` | Step press without a selection/clip target. |
| `CLIP_CREATE_FAILED_MESSAGE` | `F1Main: failed to create a clip in the selected clip slot` | `create_clip` failed on first ON step, or pressing an empty Clip Grid pad on a non-MIDI track/failing empty-slot creation. |
| `STEP_EDIT_FAILED_MESSAGE` | `F1Main: failed to edit the selected clip` | Add/remove/update note backend failure. |
| `PARAMETER_WRITE_FAILED_MESSAGE` | `F1Main: failed to set device parameter` | Device parameter write failed. |
| `RECORD_UNAVAILABLE_MESSAGE` | `F1Main: record requires a selected MIDI track clip slot` | CAPTURE on audio/empty track or invalid/no slot. |
| `RECORD_FAILED_MESSAGE` | `F1Main: failed to update Live recording state` | Arm/quantization/session-record/start-recording failure or stop/restore failure. |
| `TRANSPORT_FAILED_MESSAGE` | `F1Main: failed to toggle Song transport` | SYNC start/stop backend failure. |
| `UNDO_FAILED_MESSAGE` | `F1Main: failed to undo the last action` | REVERSE undo backend failure. |
| `NO_TRACK_MODE_MESSAGE` | `F1Main: selected track has no MIDI instrument (audio or empty track)` | Selected track is audio/empty MIDI with no devices, or controls used then. |
| `EMPTY_DRUM_PAD_MESSAGE` | `F1Main: drum pad is empty` | Pressing or encoder-push auditioning an empty Drum Rack pad in Drum Select. |
| `NO_ACTIVE_SELECTION_MESSAGE` | `F1Main: no active selection` | Encoder push or unavailable selection (e.g. no chord/notes). |
| `NO_CONTEXT_DEVICE_MESSAGE` | `F1Main: no context device parameter available` | Knob/fader moved or CAPTURE+encoder bank navigation attempted with no context device/parameter. |
| `TYPE_UNAVAILABLE_MESSAGE` | `F1Main: TYPE requires Melodic Select mode` | TYPE tap or hold pressed in Drum mode or Steps mode. |
| `OVERLAY_ACTIVE_MESSAGE` | `F1Main: Scale/Key overlay is active; tap TYPE to exit` | BROWSE, SIZE, S1, S2, or encoder push pressed while the Scale/Key overlay is open. |
| `ROOT_WRITE_FAILED_MESSAGE` | `F1Main: failed to set clip root note` | Overlay root selection failed to write/read back the selected clip root note; overlay stays open for retry. |
| `SCALE_WRITE_FAILED_MESSAGE` | `F1Main: failed to set clip scale name` | Overlay scale/bank selection failed to write/read back the selected clip scale name; overlay stays open for retry. |
| `MODIFIER_UNAVAILABLE_MESSAGE` | `F1Main: S1/S2 require Melodic Chords Select mode` | S1/S2 pressed outside Melodic Chords Select. |
| `RECORD_STEPS_MODE_MESSAGE` | `F1Main: record is only available in Select mode` | CAPTURE pressed in Steps mode. |
| `STEP_PARAMETER_NO_TARGET_MESSAGE` | `F1Main: no held step notes to edit` | Encoder turn with held step but no editable/captured target notes (e.g. empty selection or no notes at that step). |

## 11. Manual end-to-end verification checklist

The complete V1 flow and error-state checklist is in
[manual-verification-checklist.md](manual-verification-checklist.md). It is a
checkbox list with expected results, a short "how to run" pre-flight, and
covers Drum, Melodic Notes, Chords, Steps, encoder/parameter editing, devices
and banks, record/overdub/QUANT, playback/playhead/display priorities,
transport/undo/state resets, error states, and troubleshooting checks.

**Status: the Live 12.1.11 hardware run is pending human execution** — Live
and F1 hardware are not available in the development environment. Run the
checklist after completing sections 2–7 above, and record any palette or
LOM-call adjustments from section 9.
