# Setup: F1 Sequencer Remote Scripts (tickets #2–#12)

This covers the minimum setup to load `F1Main` and `F1Bridge` in Ableton Live
12 Lite (macOS), verify the pad → controller → bridge → IAC → Live track
path, and use the Drum and Melodic Select pickers and Steps grids. Later
tickets extend this document.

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
automatically; other MIDI instrument tracks enter Melodic mode. Audio tracks
and MIDI tracks with no instrument devices remain a safe no-op (no picker, no
notes triggered) until an instrument is loaded or another track is selected.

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

### Melodic Notes picker behaviour

When the selected MIDI track contains an instrument other than a Drum Rack,
`F1Main` enters Melodic mode:

- The scale comes from Live's global scale (`Song.root_note`,
  `Song.scale_name`, `Song.scale_intervals`). Empty or invalid
  `scale_intervals` fall back to the major scale; scales with fewer than 7
  notes (for example pentatonic) wrap their degrees consistently.
- Pads 1–16 map to 16 consecutive notes of the active scale starting at the
  current root and ascending in pad order, wrapping into higher octaves
  (about 2⅓ octaves for a 7-note scale).
- Octave numbers follow Ableton Live's convention where C3 is MIDI note 60.
  The default picker starts at octave 3 (root note 60 + root pitch class);
  the degree-1 root at pad 1 is the default active selection.
- In Select mode, pressing a pad selects its note, shows the note's scale
  degree (`1`–`7`, or `1`–`N` for an N-note scale) on the display, and
  auditions the note through the bridge (held Note On on press / Note Off on
  release). A missing bridge is safe: selection and display still work.
- Turning the encoder in Melodic Select shifts the starting octave of the
  picker and shows the current octave number on the display. The octave is
  clamped to `0`–`8` and further limited so every generated picker note stays
  within MIDI 0–127.
- Pad colours in Select mode: active pad bright green; pads whose note appears
  in the selected clip show the dim green presence hint; other valid pads are
  dim blue; out-of-range/empty pads are off.
- In Steps mode the active melodic note toggles at the 1/16 step with
  duration 0.25 beat and velocity 100, exactly like a drum voice; turning a
  step ON auditions it briefly through the bridge and turning it OFF is
  silent.
- Changing Live's root note or scale updates the picker when observed (the
  script listens to `Song.root_note`, `scale_name` and `scale_intervals`
  where those LOM listeners exist) and on any track/scene refresh hook
  otherwise.

### Melodic Chords picker behaviour

In Melodic Select mode, press **TYPE** to toggle the picker between Notes and
Chords. The TYPE LED is bright in Chords and off in Notes. TYPE is a no-op in
Drum mode and in Steps mode.

- Chords are built from Live's global scale: the triad for degree d uses scale
  degrees d, d+2 and d+4, wrapping modulo the scale length across octaves. The
  current Select octave sets the root octave, and Live root/scale changes
  update the chords.
- Pads 1–7 present the diatonic triads by degree I–vii for a 7-note scale.
  Scales with N < 7 notes present N degree pads (displayed `1`–`N`) with the
  remaining pads off; scales with N > 7 show degrees 1–7. Wrapped triads
  always contain three distinct pitches.
- The default active selection in Chords sub-mode is the degree 1 triad.
  Pressing a chord pad selects the whole triad, shows its degree `1`–`7` (or
  `1`–`N`) on the display, and auditions all chord tones together through the
  bridge: Note On (velocity 100) for every tone on press, Note Off for every
  tone on release. A missing bridge is safe: selection and display still work.
- Pad colours in Select mode: active chord bright green; degree pads whose
  complete triad appears at any of the first 16 steps get the dim green
  presence hint; other degree pads are dim blue; pads beyond the available
  degrees are off.
- Turning the encoder in Chords Select shifts the starting octave and shows the
  current octave number, keeping the selected degree.
- Press **S1** (STOP 1) to toggle a diatonic seventh for the chord picker
  (triad ↔ degrees d, d+2, d+4, d+6, wrapping modulo the scale length across
  octaves, ascending and duplicate-free). The S1 LED is bright while the
  seventh is enabled and off otherwise.
- Press **S2** (STOP 2) to cycle the chord inversion root → 1st → 2nd → root.
  Each press advances the inversion and briefly shows the new number on the
  display (`1`, `2`, then `0` when wrapping back to root). First inversion
  raises the lowest chord tone by an octave; second inversion raises the two
  lowest chord tones by an octave; the resulting notes are re-sorted
  ascending. If a raised tone would collide with another chord tone on a very
  short scale, it is raised further octaves until unique. If any tone would
  exceed MIDI 127, the chord falls back to its root-position voicing at the
  selected octave, keeping every note ascending, duplicate-free and within
  MIDI 0–127.
- Seventh and inversion state apply to every degree chord in the picker:
  selecting another chord pad keeps them. The active chord, its Select press
  audition, Steps ON audition and presence hints all use the resulting
  voicing. Switching the voicing changes only the active selection and never
  rewrites existing clip steps, so a step matches/removes only the current
  voicing's notes.
- S1 and S2 are no-ops outside Chords sub-mode (Drum mode, Melodic Notes
  sub-mode and Steps mode); in particular S2 shows no inversion number there.
- In Steps mode the active chord toggles as one unit: turning a step ON adds
  all triad tones at that step with shared start time, duration 0.25 beat and
  velocity 100 (completing an existing partial chord without duplicating its
  tone) and auditions the chord briefly; turning the step OFF removes only
  that chord's tones at that step, silently, leaving other notes untouched.
  A step is ON only when all triad tones exist at the step start.

### Drum Steps behaviour

Press **BROWSE** to latch between Select mode and Steps mode. The BROWSE LED is
bright in Steps mode and off in Select mode.

In Steps mode the 16 pads are steps 1–16 of the selected clip slot at 1/16
resolution: pad 1 starts at beat 0, pad 2 at beat 0.25, … pad 16 at beat 3.75.
The active drum voice is the voice selected in Select mode (or cycled with the
encoder while in Steps mode).

- Pressing an off step on an empty MIDI clip slot creates a one-bar (4-beat)
  clip in that slot, adds the active voice note at the step start with duration
  0.25 beat and velocity 100, and briefly auditions the voice through the
  bridge (a short fixed-duration note).
- Existing MIDI clips are edited in their first 16 steps only; clip length and
  resolution are not changed. Notes outside the first bar are untouched.
- Pressing an on step removes only the active voice's notes matching that
  step's start time (within a small tolerance) and is silent. Other voices and
  notes at other steps remain untouched.
- A step is on for the active voice when the clip has that voice's note at the
  step start (within a small tolerance).
- Pad colours in Steps mode: active-voice on steps are bright green, steps
  containing other voices' notes are dim blue-grey, and empty steps are off.
- An audio clip in the selected slot (or a non-MIDI clip) is safely ignored:
  no edits are made, all pads are off, and a message is logged/displayed.
  Audio and empty tracks are safe no-ops.
- If the bridge is missing, step edits still work but the audition is silent.
- Pressing BROWSE again returns to the Select picker colours and behaviour.
- Selecting a different track or scene/clip slot refreshes the Steps grid via
  the Live shell refresh hooks.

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
7. Select an empty MIDI clip slot on the Drum Rack track and press BROWSE: the
   BROWSE LED should light bright and all pads should be off. Press step 1
   (pad 1): a 1-bar MIDI clip should be created, the voice should sound once,
   and pad 1 should turn bright green. Release the pad: no held note-off
   sequence should remain (the audition is short and fixed-duration).
8. Press step 2 while another rack voice is not active, then select the other
   voice in Select mode and return to Steps: the other voice's step should be
   dim blue-grey, its own steps bright green once toggled, and empty steps off.
   Pressing an on step should remove only that voice's note at that step,
   silently, leaving other voices intact.
9. Add notes beyond beat 4 or use an existing longer clip: editing steps 1–16
   should not change clip length/resolution or notes outside the first bar.
10. Select an audio clip slot (or audio track): no edits and no crashes should
    occur, with a safe status/log message. Pressing BROWSE again should return
    to Select mode and its picker colours.
11. Select a non-Drum-Rack MIDI instrument track (for example Drift): pads
    1–16 should lay out 16 consecutive notes of Live's current scale from the
    root, starting at octave 3 (C3 = MIDI 60). Press pads to hear held notes
    and see scale degrees 1–7. Change Live's root note/scale and confirm the
    layout updates. Turn the encoder in Select mode: the display shows the
    new octave number and the layout shifts, clamping near MIDI 0/127. Press
    BROWSE and toggle melodic notes at 1/16 steps, then return to Select to
    confirm presence hints.

12. On a non-Drum-Rack MIDI track in Select mode, press TYPE: the TYPE LED
    should light and pads 1–7 should present the diatonic triads of Live's
    scale with pad 1 bright green (default degree 1 triad). Press a chord pad:
    all tones should sound together and release together, and the display
    should show the chord degree. Change Live's root/scale (including a
    pentatonic scale) and confirm the chords follow and non-degree pads stay
    off. Press S1: the S1 LED should light and the active chord should gain
    its diatonic seventh (audition and presence hints follow). Press S2: the
    display should show `1`, `2`, then `0` while the active chord cycles
    through root, first and second inversion; confirm the voicing is
    ascending and MIDI 0–127 safe at high octaves. Press BROWSE to Steps and
    toggle a step: all active chord tones (including seventh/inversion)
    should be added/removed together; return to Select and confirm presence
    hints reflect the current voicing. Confirm S1/S2 do nothing in Drum mode,
    Melodic Notes sub-mode and Steps mode.

Manual verification in Live with the F1 hardware is still pending.

## 6. Device controls and parameter banks

The four knobs (K1–K4, CC 2–5) and four faders (F1–F4, CC 6–9) always control
the **context device's** parameters in both Select and Steps modes:

- K1–K4 control parameters 1–4 of the current bank; F1–F4 control parameters
  5–8.
- **Drum mode**: the context device is the first device in the first chain of
  the active drum pad (`DrumPad.chains[0].devices[0]`). If the active pad has
  no chain or no device, the controls are idle.
- **Melodic mode**: the context device is the track's selected ("blue hand")
  device (`Track.view.selected_device`). If no device is selected, the
  controls are idle.
- Device selection is re-resolved on active-pad/device/track changes. Changing
  the context device or selected track resets the bank to bank 1.

### Banks and S3/S4

- Bank size is 8 parameters. Bank count = `ceil(parameter_count / 8)` (a
  device with parameters has at least one bank).
- **S3** (STOP 3, CC 39) selects the previous bank; **S4** (STOP 4, CC 40)
  selects the next bank. Both wrap around across all banks.
- Pressing S3/S4 briefly shows the new bank number (`1`–`NN`, intended as
  two-digit `01`–`NN` on the F1 display; the script sends the integer 1–NN on
  the display CC).
- With only one bank (or no context device) S3/S4 are no-ops.
- Bank changes do not write any parameter.

### Pickup / takeover

Parameter values are mapped from the absolute knob/fader CC 0–127 to the
parameter's raw range: `value = min + (cc / 127) * (max - min)`.

After a context device, bank, or selected-track change—and on initial load—
each knob/fader is unlatched. While unlatched its movement is ignored until
the control catches the parameter's current normalized position: the incoming
CC must be within one CC step of the current position or cross it (relative to
the previous CC from that control). Catching the position latches the control
without writing a jump to the parameter; subsequent movement then maps
absolutely and reaches the full `min`/`max` range at CC 0/127. Pickup state is
tracked per control, so using K1 does not latch F1. Refreshing with the same
context device (for example on a scene or scale change) keeps latched
controls latched.

Manual verification in Live of device parameters, banks, and pickup behaviour
with the F1 hardware is still pending.

## 7. Step parameter editing (SIZE and held-step encoder)

**SIZE** (CC 17) cycles the armed step parameter; it works in Select and
Steps modes and never rewrites existing steps. In Melodic modes (Notes and
Chords) the order is:

Velocity → Gate/Length → Pitch → Nudge

Drum mode skips Pitch:

Velocity → Gate/Length → Nudge

The default armed parameter is Velocity. Each SIZE press flashes the parameter
code on the display: `1` Velocity, `2` Gate/Length, `3` Pitch, `4` Nudge
(Drum mode only yields `1`, `2`, `4`). Entering Drum mode while Pitch is armed
falls back to Velocity.

### Editing a held step

Hold a step pad in Steps mode and turn the encoder to edit that held step's
armed parameter. The held pad shows its cyan held-step colour while editing.

- The edit target is the active selection's notes whose pitch is in the active
  selection and whose start time falls in the held step's 1/16 cell
  (`step_start - ε` to `step_start + 0.25 - ε` beat; ε = 0.001). Only those
  notes change; notes at all other steps are untouched.
- Pressing an OFF step toggles it ON and creates notes with the defaults below;
  holding that pad and turning the encoder shapes the freshly placed step.
- If no notes for the active selection exist at the held step (for example the
  step was already ON, so pressing it toggled it OFF and removed its notes),
  encoder turns are a safe no-op and the display does not change.
- The display shows the armed parameter's current value on every encoder tick.
  Missing bridge only affects audition; editing and display still work.

Parameter semantics (one unit per encoder tick, boundaries clamped):

| Parameter | Range / default | Edit and display |
|---|---|---|
| Velocity | 0–127, default 100 | All target notes get the raw MIDI velocity. Display shows the raw value (100–127 appear as `00`–`27` plus the top-left dot on the F1 hardware). |
| Gate/Length | 1–16 steps, default 1 | Duration = steps × 0.25 beat. Display shows the number of steps `1`–`16`. The current step count is derived by rounding `duration / 0.25` and clamping to 1–16. |
| Pitch | scale degrees; default offset 0 | Melodic modes only; unavailable/skipped in Drum. Moves the held step's note or all chord tones by one scale degree per tick, staying in Live's global scale. For chords every tone and the chord root are transposed diatonically; the scale-degree mapping is strictly increasing, so chord tones stay distinct and ascending (including seventh/inversion voicings). If any moved tone (or the root) would leave MIDI 0–127, the step is left unchanged. Display shows the resulting scale degree of the note (or chord root) `1`–`7`, or `1`–`N` for an N-note scale. |
| Nudge | 0–99 (% of one step), default 0 | `start_time = step_start + (nudge / 100) × 0.25` beat; `0` is on grid and `99` delays by 99% of a step. Display shows `0`–`99`. The nudged note is still owned by its step cell, so its pad stays ON and pressing it again toggles it OFF normally. |

New step notes always start with Velocity 100, Gate 1 step (0.25 beat),
Nudge 0 (on grid), and Pitch offset 0 (the selection's own pitch(es)).
Editing the armed parameter only affects the held step; changing the armed
parameter with SIZE never alters existing notes.

Manual verification in Live of SIZE cycling and held-step parameter editing
with the F1 hardware is still pending.

## 8. Record/overdub and record quantization

**CAPTURE** (CC 14) toggles record in **Select** mode only. The CAPTURE LED is
bright while recording and off otherwise.

### Behaviour

- **Record ON**: the selected track is armed (`Track.arm = True`), the current
  Live recording quantization is read and stored, the active F1 QUANT choice is
  applied to `Song.midi_recording_quantization`, `Song.session_record` is
  enabled, and recording starts in the highlighted clip slot:
  - empty slot: `ClipSlot.fire(record_length=4.0)` (one bar) with the armed
    track and Session Record enabled, so Live creates a 1-bar clip and records
    into it;
  - existing MIDI clip: `ClipSlot.fire()` with Session Record enabled, which
    records new notes into the playing clip (overdub);
  - an audio/unsupported clip, an audio or empty MIDI track, or no selected
    clip slot is a safe no-op with a status/log message.
- **Record OFF**: `Song.session_record` is disabled, the previous Live
  `Song.midi_recording_quantization` is restored, and the clip/transport are
  left as is (no stop and no clip deletion); the armed state is left as is.
  The F1's chosen quantization persists across record on/off.
- **Steps mode**: CAPTURE is ignored. Entering Steps while recording turns
  Record off and restores quantization. Leaving Select, changing the selected
  track, or changing the selected clip slot turns Record off and restores
  quantization safely.
- **Pads while recording**: Select-mode pad presses still send Note On
  (velocity 100) through `F1Bridge`, and pad releases send Note Off, so notes
  and chords are recorded with held durations. If `F1Bridge` is missing,
  recording still toggles but produces no sound; a bridge-not-found message is
  logged and shown.
- **QUANT** (CC 13) cycles the seven-value record quantization list in order:

  | Choice | Display code | Notes |
  |---|---|---|
  | Off | `0` | |
  | 1/4 | `4` | |
  | 1/8 | `8` | |
  | 1/8T | `108` | `8•` (dot = triplet) |
  | 1/16 | `16` | default |
  | 1/16T | `116` | `16•` |
  | 1/32 | `32` | |

  The display flashes the new choice's code on each QUANT press. While
  recording, the selected choice is applied immediately to Live's
  `midi_recording_quantization`; it does not change Live's quantization while
  stopped. `1/8+1/8T` and `1/16+1/16T` are intentionally not in the cycle, but
  a previous Live value of either is still restored on record off.

### LOM calls and what to verify in Live 12.1.11

Chosen calls are implemented in `LomLiveBackend` (`F1Main/backend.py`):

- selected track arm: `Song.view.selected_track.arm = True`;
- quantization: read `Song.midi_recording_quantization`, write
  `Song.midi_recording_quantization = Live.Song.RecordingQuantization.<member>`;
  the controller uses a neutral `RecordQuantization` enum and
  `LomLiveBackend` resolves the Live member defensively against the documented
  nine-value order `Off`, `1/4`, `1/8`, `1/8T`, `1/8+1/8T`, `1/16`, `1/16T`,
  `1/16+1/16T`, `1/32`. Candidate member names are listed in
  `LIVE_RECORDING_QUANTIZATION_ALIASES` (for example `q_no_quantization`,
  `q_quarter`, `q_eighth`, …); **verify the actual enum member names in Live
  12.1.11 and update the aliases if they differ**;
- session recording: `Song.session_record = True/False`;
- start recording: `Song.view.highlighted_clip_slot.fire(record_length=4.0)`
  for an empty slot (falls back to `slot.fire()` if the keyword is rejected)
  and `slot.fire()` for an existing clip.

Verify in Live 12.1.11:

1. That `fire(record_length=4.0)` on an empty slot with the track armed and
   `Song.session_record = True` creates a 1-bar clip and records into it. If
   Live instead needs an explicit `slot.create_clip(4.0)` before firing, add
   that fallback in `LomLiveBackend.start_recording_into_selected_slot`.
2. That firing an existing clip slot with `session_record = True` enters
   overdub rather than replacing the clip; if Live needs a different call
   (for example the Push `session_recording_component` path), adjust
   `start_recording_into_selected_slot` accordingly.
3. That the runtime `Live.Song.RecordingQuantization` member names match the
   aliases (or document the real names) and that setting/restoring the enum
   changes Live's record quantization as expected.

### Manual verification

1. Select a MIDI track with an instrument and an empty clip slot. Note Live's
   current record quantization. Press **CAPTURE**: the track arms, Session
   Record lights, a 1-bar clip appears in the slot, the CAPTURE LED is bright,
   and Live's record quantization becomes `1/16`.
2. Play and hold pads in Select mode (drum, note, or chord): the notes sound,
   release sends Note Off, and Live records them into the clip with held
   durations. Press **CAPTURE** again: Session Record turns off, the clip and
   transport remain, the CAPTURE LED turns off, and Live's previous
   quantization is restored.
3. Select a slot with an existing MIDI clip and press **CAPTURE** again:
   notes overdub into the existing clip without replacing it; turning Record
   off restores the quantization again.
4. Press **QUANT** repeatedly and confirm the display flashes `116`, `32`,
   `0`, `4`, `8`, `108`, `16` from the default `1/16`. While recording, confirm
   Live's quantization follows the selected choice; after Record off, confirm
   Live's previous value returns while the F1's choice persists on the next
   Record ON.
5. Press **BROWSE** to enter Steps mode and press **CAPTURE**: nothing
   happens. Start recording in Select, then press **BROWSE** or change the
   selected track or clip slot: Record turns off, Session Record turns off,
   and quantization is restored safely, leaving the clip intact.
6. Select an audio track, an empty MIDI track, or no clip slot and press
   **CAPTURE**: no crash, a status/log message appears, and record stays off.
   Disable the `F1Bridge` row and press **CAPTURE**: recording toggles but no
   notes sound; the missing-bridge message is logged and shown.

## 9. Playback feedback: playhead highlight and current-step display

While the selected clip is playing, the Steps grid shows a playhead colour on
the current step pad, and the 2-digit display shows the current step `01`–`16`
when no transient message is active.

### Playhead step calculation

- Playback is evaluated only while `Song.is_playing` is true.
- The selected clip's playing state comes from `ClipSlot.is_playing` (with a
  defensive fallback to `Clip.is_playing`, then `Song.is_playing` when those
  attributes are unavailable). The selected slot must contain a clip.
- The playing position comes from `Clip.playing_position` when it is
  available and non-negative; otherwise the backend falls back to
  `Song.current_song_time`.
- Step calculation: `step = clamp(floor((position mod 4 beats) / 0.25 beat),
  0, 15) + 1`, giving `1`–`16` on the 1/16 grid over the first 4-beat bar.
  Positions wrap modulo 4 beats, so a looping clip or a clip longer than one
  bar repeats the same 16-step playhead.
- The highlight requires a MIDI clip on a Drum or Melodic track (the same
  targets that Steps mode edits). Stopped transport, a selected clip that is
  not playing, an empty slot, an audio clip, or an audio/empty track shows no
  playhead highlight.
- The shell polls playback state every 50 ms (`PLAYBACK_POLL_INTERVAL`) with a
  `_Framework` looping task that calls `SequencerController.tick()`. The task
  is killed on `disconnect()`. Track and clip-slot refresh hooks also
  recompute playback state so stale highlights clear on changes.

### Pad colours in Steps mode

Precedence, highest first:

1. Held step: cyan (`PadColour.CYAN`).
2. Playhead step while the selected clip plays: playhead colour
   (`PadColour.PLAYHEAD`, bright yellow/white; Indexed value is provisional).
   This overrides active (bright green), other-notes (dim blue-grey) and empty
   steps.
3. On step for the active selection: bright green.
4. Step with other notes only: dim blue-grey.
5. Empty step: off.

Select mode is unaffected by the playhead (its picker colours still apply).
Held-step cyan remains distinct from the playhead colour when a step is held
while the playhead is on that same pad. The playhead renders the same way in
Drum, Melodic Notes and Melodic Chords Steps.

### Display priority and transients

1. **Transient messages** (~0.8 s; latest wins, restarting the timer): any
   control action that flashes a numeric value (selection code, octave,
   inversion, bank number, parameter value/code, quantization code, etc.)
   overrides the idle display until it expires.
2. **Idle while transport is playing**: the current step `1`–`16` (sent as an
   integer so the F1 shows two-digit `01`–`16`). If the selected clip is not
   playing, the step is derived from `Song.current_song_time` modulo 4 beats.
3. **Idle when stopped**: the last transient value if one has been shown;
   otherwise the last value already on the display is kept (the script never
   sends a blanking message). If nothing has been displayed yet, the display
   stays blank.

All timing uses an injectable clock (`SequencerController(..., clock=...)`)
so tests advance a fake clock and call `tick()`/`Refresh` without sleeping.
Mid-playback, a new pad press/encoder turn/bank change etc. flashes its
transient immediately and the current step display resumes after ~0.8 s.

### Manual check steps

1. Load `F1Main` and `F1Bridge`, select a MIDI track with a MIDI clip in a
   clip slot, and press **BROWSE** to enter Steps mode.
2. Start playback of that clip (fire the clip or start the transport with
   Live's play control; the F1 SYNC button toggles the transport).
   The current step pad should turn the playhead colour and move across pads
   1–16 at 1/16-note speed; the display should follow the current step
   (`01`–`16`) when no transient is showing.
3. Toggle some steps on for the active voice: the playhead colour should
   override the bright-green on step as it passes, return to bright green
   after it moves on, and also override dim blue-grey (other notes) and off
   pads. Confirm the same in Melodic Notes and Chords Steps.
4. Hold a pad while the playhead is on that same step: it should show cyan
   (held) and return to the playhead colour on release.
5. While playing, turn the encoder or change bank (S3/S4): the display should
   show the transient value for about 0.8 s, keep the latest value if changed
   quickly, then resume showing the current step. Repeating the transient
   should restart the ~0.8 s timer.
6. Stop playback: the playhead highlight should clear, and the display should
   show the last transient value (or keep its last value if none was shown).
7. Fire a clip in another slot (or select a non-playing/empty slot) while the
   transport keeps playing: the selected slot's playhead highlight should
   disappear. Switch tracks and toggle Select/Steps mode: no stale playhead
   highlight should remain, and returning to the playing clip restores the
   highlight at the current step.
8. Switch between Drum, Melodic and Chords tracks and clips while playing:
   updates should be prompt (within the ~50 ms poll) with no stale pad colours
   or display values. Confirm Select mode never shows the playhead colour.

Manual verification in Live with the F1 hardware is still pending.

## 10. Transport, undo, and state safety

### SYNC and REVERSE

- **SYNC** (CC 12) toggles Live's Song transport: `Song.start_playing()` when
  stopped and `Song.stop_playing()` when playing. The SYNC button LED is bright
  while `Song.is_playing` and off while stopped.
- The SYNC LED follows external transport changes too: the controller updates
  it on every playback poll tick (50 ms), on Refresh/Refresh hooks, and via the
  shell's `Song.is_playing` listener when Live provides one. A failed backend
  call is a safe no-op with a logged status message (`TRANSPORT_FAILED_MESSAGE`).
- **REVERSE** (CC 15) calls `Song.undo()`. After a successful undo the
  controller clears any held-step edit target, re-reads the selected clip
  state/notes and playback state, and repaints the Steps grid and display. A
  failed call is a safe no-op with a logged status message
  (`UNDO_FAILED_MESSAGE`).

### Undo grouping

Clip mutations are wrapped in one Live undo step per user action using
`Song.begin_undo_step()` / `Song.end_undo_step()` through a safe
`try`/`finally` transaction helper: the end call runs even when an edit fails,
so a group is never left open.

| Action | One undo group contains |
|---|---|
| Step toggle ON on an empty slot | clip creation (`create_clip(4.0)`) **and** the new note(s) |
| Step toggle ON on an existing MIDI clip | the new note(s) (all chord tones in one add) |
| Step toggle OFF | removal of all notes of the active selection at that step (chord tones together) |
| Held-step parameter change (Velocity, Gate, Pitch, Nudge) | all note updates for that single encoder change; each subsequent encoder tick is its own group |
| Chord Pitch edit | all transposed chord tones in one update/group |

Invalid or no-op actions (audio clip, no active selection, held step with no
notes, clamped parameter that changes nothing, failed edit) do not open a
group; failed edits still close any group they opened and log/show
`STEP_EDIT_FAILED_MESSAGE`. The test fake records every group and its
mutations (`song.undo_groups`) so headless tests assert no partial groups.

### Selected-track and clip-slot changes

- **Selected track change** (or mode change on the same track, for example
  adding/removing a Drum Rack) recomputes Drum / Melodic / None mode, picks a
  safe default active selection (lowest populated Drum Rack pad, scale root
  note, or Chords degree 1 when the Chords picker is retained), resets the
  context device and bank to 1 (pickup unlatched), stops Record and restores
  Live's previous recording quantization if it was active, clears the held
  step, recomputes/clears the playhead and pending display transient, and
  repaints pads, display, and button LEDs (including SYNC). Audio and empty
  tracks enter None mode: controls are safe no-ops with no active selection.
- **Track type change** (new Drum Rack or removed instrument) is re-evaluated
  on Refresh and on the playback poll, so mode/pads/context follow the current
  selected track devices.
- **Selected clip-slot change** refreshes the clip state/notes and Steps grid,
  clears the held step, and turns Record off safely (restoring quantization)
  when active. It keeps the active selection (rebuilt for the new slot) and
  the current bank on the same track. Selecting an audio/unsupported clip in
  Steps reports `AUDIO_CLIP_MESSAGE` / `NON_MIDI_CLIP_MESSAGE` and leaves the
  pads off with no edits.
- Scale/root changes refresh the Melodic picker and return to the default
  selection (scale root or Chords degree 1).

### Safe no-op and error feedback

All status paths go through one controller helper: the message is logged with
`log_message` and shown in Live's status bar via `show_message`; the
controller's `status_message` holds the latest message. No numeric error codes
are added to the 7-segment display (the display keeps its current value on
no-ops; numeric display codes remain the documented transient values).

Logged/shown no-op and error cases include:

- audio clip slot or unsupported/non-MIDI clip (`AUDIO_CLIP_MESSAGE`,
  `NON_MIDI_CLIP_MESSAGE`, `NO_TARGET_CLIP_MESSAGE`);
- audio/empty track (`NO_TRACK_MODE_MESSAGE`), empty Drum Rack pad
  (`EMPTY_DRUM_PAD_MESSAGE`), Drum Rack with no populated pads
  (`NO_DRUM_VOICES_MESSAGE`), no active selection (`NO_ACTIVE_SELECTION_MESSAGE`);
- missing context device/parameter (`NO_CONTEXT_DEVICE_MESSAGE`,
  `PARAMETER_WRITE_FAILED_MESSAGE`), no parameter banks
  (`NO_BANK_MESSAGE`), bank unavailable on single-bank devices;
- missing `F1Bridge` (`MISSING_BRIDGE_MESSAGE`): audition/record are silent but
  selection and step/clip editing still work;
- unavailable actions: TYPE outside Melodic Select
  (`TYPE_UNAVAILABLE_MESSAGE`), S1/S2 outside Melodic Chords Select
  (`MODIFIER_UNAVAILABLE_MESSAGE`), CAPTURE in Steps
  (`RECORD_STEPS_MODE_MESSAGE`), parameter edits with no held step/notes
  (`STEP_PARAMETER_NO_TARGET_MESSAGE`);
- edit failures (`CLIP_CREATE_FAILED_MESSAGE`, `STEP_EDIT_FAILED_MESSAGE`,
  `RECORD_UNAVAILABLE_MESSAGE`, `RECORD_FAILED_MESSAGE`) and transport/undo
  failures (`TRANSPORT_FAILED_MESSAGE`, `UNDO_FAILED_MESSAGE`).

### Manual verification

1. With the F1 connected and `F1Main`/`F1Bridge` loaded, press **SYNC**: the
   song should start and the SYNC LED should light. Press again: playback stops
   and the LED goes off. Start/stop from Live's own transport controls: the
   F1 SYNC LED should follow within about 50 ms.
2. With a MIDI clip slot empty on a Drum Rack track, enter Steps and press an
   off step: a 1-bar clip is created with the note and the SYNC/other LEDs stay
   untouched. Press **REVERSE**: one undo should remove the note/clip edit
   (live undo removes the whole grouped action, not just the last note of a
   chord). Repeat with a chord step ON/OFF and a held-step encoder change to
   confirm one undo reverses each action as a unit, and no partial state
   remains.
3. Select a different track (Drum → Melodic → audio/empty) and confirm mode,
   default active selection, pads, bank (S4 then track change resets to bank
   1), capture LED/quantization restoration, held step, and display all follow
   safely. Select a different clip slot on the same track while in Steps:
   the grid refreshes, held step clears, and active selection/bank stay.
4. Load a Drum Rack onto a previously melodic track (or remove it) and wait for
   the next poll / trigger a refresh: mode and pads should re-evaluate.
5. Press S1/S2 outside Chords Select, TYPE outside Melodic Select, CAPTURE in
   Steps, knob/fader with no context device, S3/S4 with one bank, and a step in
   an audio clip slot: each should be a safe no-op logged in `Log.txt` and
   shown in Live's status bar, with no crash and no unintended parameter/clip
   change. Disable the `F1Bridge` row and confirm selection/step editing still
   works while audition is silent and the bridge message is logged/shown.

Manual verification in Live with the F1 hardware is still pending.
