# Ableton 12 Lite + Traktor Kontrol F1 / X1 mk1: custom MIDI Remote Script feasibility

Research date: 2026-12-18. Scope: Ableton Live 12 Lite on macOS, two Native Instruments
Traktor Kontrol X1 (mk1) and one Traktor Kontrol F1 (mk1), custom Python MIDI Remote
Scripts. Sources are linked inline; claims marked **Unverified** could not be confirmed from
a primary source.

## TL;DR

- Both controllers can be used as generic MIDI controllers by putting them in **MIDI mode**
  (a Native Instruments mode) and configuring them in **Controller Editor**. Traktor's
  proprietary high-resolution NHL protocol is not available to Ableton; MIDI mode is
  7-bit only.
- Live 12 Lite can load custom Python **Remote Scripts** from the User Library. Ableton gives
  no edition restriction for third-party Remote Scripts; community reports confirm them on
  Live 12 Lite. Treat that as "works in practice, verify on this machine".
- Everything you described is technically possible: an F1 page that edits steps into Session
  MIDI clips, an F1 page that launches clips/scenes and mixes, and X1s that launch scenes and
  control the selected track's devices.
- The real constraints are the hardware I/O: F1 pads are **not velocity sensitive**, the X1
  has **no display and only monochrome (off/dim/bright) LEDs**, the F1 has only a **2-digit
  7-segment display**, and F1 RGB pad colours need specific Controller Editor settings
  (Indexed or HSB mode, `LED On = For MIDI In`).
- Live 12 Lite is capped at **8 tracks, 16 scenes, 2 return tracks**, has **no Max for Live**
  and **no Extensions SDK**. All three devices fit in Live's limit of six simultaneous
  control surfaces.

## 1. The two links

### 1.1 github.com/gluon/AbletonLive12_MIDIRemoteScripts

- Unofficial repository of Ableton Live 12.4 MIDI Remote Script sources (Julien Bayle /
  Structure Void). 147 top-level folders including `_Framework`, `ableton`, `Push`, `Push2`,
  `pushbase`, `Launchpad`, `APC40`, `_UserScript`, etc. (README and repo tree).
- There is **no** Traktor Kontrol X1 or F1 script in the repo. The only NI scripts are
  Komplete Kontrol, KONTROL49, microKONTROL and padKONTROL. There is no ready-made script to
  reuse for these devices; the value is as a reference for the framework and components
  (session grid, device component, note editing, etc.).
- README: "NO support given, ONLY source files" and "Don't contact Ableton for support about
  this repository".
- Companion documentation: midiremotescripts.structure-void.com.

### 1.2 midiremotescripts.structure-void.com

- Unofficial documentation for the Live Object Model (LOM) for Live 9 → 12 and for the
  control-surface framework (`_Framework`, `ableton.v2`, `ableton.v3`), plus guides
  (architecture, first script, idea-to-script, components/layers/modes, cookbook) and a
  browser-based script generator.
- The site documents the API surface extracted from bytecode. Clean decompilation is no
  longer possible for Live 12 (Python 3.11); Live 11 (Python 3.7) remains the readable
  reference.
- Key framing: a Remote Script sits inside Live's embedded Python, is event-driven, and talks
  to the LOM (`Live` module) on one side and to hardware MIDI via Control Elements on the
  other. Three framework generations exist in modern Live: `_Framework` (Live 9–11, still
  loads on 12), `ableton.v2.control_surface`, `ableton.v3.control_surface` (declarative,
  used by Live 12 factory devices).
- Scripts live in the User Library: `~/Music/Ableton/User Library/Remote Scripts/<Name>/`
  on macOS, or `\Users\<you>\Documents\Ableton\User Library\Remote Scripts\` on Windows. The
  folder name appears in Live's Control Surface dropdown. Entry point is
  `create_instance(c_instance)` in `__init__.py`. No hot reload; new folders are only found
  at startup; `Log.txt` at `~/Library/Preferences/Ableton/Live 12/Log.txt` holds tracebacks.

## 2. Hardware: what the controllers offer

### 2.1 Traktor Kontrol F1 (mk1)

From the Controller Editor manual ("Using Your TRAKTOR KONTROL F1", ch. 13) and the Traktor
Kontrol F1 manual:

- Hardware: 16 RGB pads (4×4), 4 knobs, 4 faders, 11 buttons (SYNC, QUANT, CAPTURE,
  REVERSE, TYPE, SIZE, BROWSE, bottom row 1–4), 1 push encoder, 1 two-digit 7-segment
  display.
- Modes: Application mode (NHL, Traktor only) or **MIDI mode** (SHIFT + BROWSE, SHIFT LED
  lit). In MIDI mode it sends ordinary MIDI.
- Controller Editor: templates and **Pages**; SHIFT switches pages (Gate or Toggle mode).
  The SHIFT button itself is not assignable. Templates cannot be switched from the device;
  that is done in Controller Editor.
- Default MIDI-mode control-element assignments shown in Controller Editor (names as printed
  there): knobs CC 2–5, faders CC 6–9, SYNC CC 12, QUANT CC 13, CAPTURE CC 14, INVERSE CC 15,
  TYPE CC 16, SIZE CC 17, BROWSE CC 18, pads CC 20–35 (rows of 4), bottom row CC 37–40,
  encoder (push) CC 41. Everything except SHIFT is freely assignable (Type: Note, Control
  Change, Poly/Channel Pressure, Program Change, Pitchbend, etc.).
- Pad LEDs: RGB. Controller Editor offers **Single**, **Dual**, **HSB**, **Indexed**. HSB
  and Indexed require `LED On = For MIDI In` (the target controls the LED). HSB uses three
  MIDI values for hue/saturation/brightness on MIDI channels 1/2/3 (device 1), channels 4–6
  (device 2), 7–9 (device 3), 10–12 (device 4). Indexed uses a single MIDI value: the top
  2 bits set the dim state, the low 5 bits select one of 32 colours. HSB at high rate can
  overload the MIDI bus; Indexed is the single-message option.
- 7-segment display: shows the value of an assigned MIDI Note velocity or CC (0–127), shown
  as 0–99, or 00–27 with a top-left dot for 100–127. Numbers only.
- Pads are **not velocity sensitive** (Traktor Kontrol F1 reviews, e.g. EARMILK and
  DJTechTools; also the Mixxx HID spec reports pads as single bits). In MIDI mode a pad is
  an on/off control; velocity cannot come from the pad itself.
- No screen beyond the 7-segment display, no touch strip, no aftertouch-style expression
  exposed via MIDI.
- Multiple units: Controller Editor supports up to four F1 units; each needs a distinct
  device name (e.g. `Traktor Kontrol F1 - 1`) in Controller Editor preferences.

### 2.2 Traktor Kontrol X1 (mk1)

From the Traktor Kontrol X1 manual and Controller Editor manual (ch. 11):

- Hardware assignable elements: **24 buttons, 8 knobs, 4 push encoders**. Layout: per deck a
  loop section (loop push encoder, LOOP IN/OUT), browse push encoder, transport
  (PLAY, SYNC, CUE, CUP, BEAT left/right), plus the shared FX section (8 high-res knobs and
  8 FX buttons, 4 FX assign buttons). No display.
- Modes: native NHL or **MIDI mode** (SHIFT + HOTCUE; HOTCUE LED lights green). In MIDI
  mode it sends ordinary MIDI. Default Controller Editor MIDI-mode assignments are CC-based
  (Mixxx's X1 mapping shows CC numbers 0x00–0x4f across the standard and shift pages).
- Controller Editor: templates and Pages (SHIFT gate/toggle); SHIFT and HOTCUE buttons are
  not assignable. Everything else is freely assignable.
- Button LEDs: single-colour with three states: off, dimmed, bright. No RGB, no LED ring
  feedback for knobs, no touch strip on mk1.
- Multiple units: Controller Editor supports up to four X1 units; give each a distinct
  device name before connecting more than one (unplug/replug after renaming).
- X1 MK2 is a different product (adds touch strip, RGB cue/sample buttons, LCD-ish; not what
  you own).

### 2.3 Implication for both

A Remote Script sees only the MIDI messages the controller sends in MIDI mode (CCs/notes,
7-bit) and can only send back what Controller Editor lets the LEDs display. Everything
"Push-like" must be built on top of that with the LOM.

## 3. Ableton Live 12 Lite constraints

Official Ableton figures (Upgrade Live comparison, as parsed by ok2ju/ableton-mcp research;
also sendsandreturnaudio summary):

- Audio and MIDI tracks: **8**
- Scenes: **16**
- Send/return tracks: **2**
- Instruments in Lite: **Impulse, Instrument Rack, Simpler, Drift, Drum Rack**
  (Drum Rack is included; Operator, Wavetable, Analog, Sampler are not)
- 16 audio effects; 5 instruments; no Max for Live; Extensions SDK not available in
  Lite/Standard/Intro (beta, Suite only as of the research date).
- `Application.get_variant()` reports the edition; `unavailable_features` exists.
- **Remote Scripts**: Ableton's KB documents creating a `Remote Scripts` folder in the User
  Library since Live 10.1.13 and says third-party scripts there appear in Preferences → MIDI,
  with no edition restriction. Ableton has not stated explicitly that Lite loads them;
  community evidence (ahujasid/ableton-mcp issue #138) shows a third-party Remote Script
  running on Live 12 Lite 12.4.6. Treat as community-confirmed: probe on this machine first.
- Live 12.1+ embeds Python 3.11.6 (Live 11 used 3.7). `.pyc` needs recompiling; `.py` user
  scripts are loaded as source.
- Live 12 allows **up to six control surfaces** simultaneously (Live 12 manual §35.1.1).
- Lite feature set: Session View, Arrangement, comping, group tracks, time signatures,
  MIDI sequencing, MIDI output, Link, VST/AU are present. Note Chance is not in Lite (the
  note API `probability` field exists but whether Lite honours it is Unverified).

## 4. What a MIDI Remote Script can do in Live 12

All via the `Live` module (LOM) plus standard Python in Live's embedded interpreter. Key
verified capabilities:

### 4.1 Session, scenes, transport

- `Song.create_midi_track/create_audio_track/create_scene`, `delete_*`, `duplicate_*`.
- Transport: `start_playing`, `stop_playing`, `continue_playing`, `stop_all_clips`,
  `tap_tempo`; properties `is_playing`, `tempo`, `metronome`, `loop`, `record_mode`,
  `session_record`, `current_song_time`, `signature_numerator/denominator`.
- Scenes: `Scene.fire()`; `Scene` properties include `clip_slots`, `name`, `color`,
  `is_empty`, `is_triggered`, `tempo`.
- `SongView.selected_track` / selected scene selection; `Track` has `clip_slots`, `devices`,
  `view.selected_device`, `arm`, `mute`, `solo`, `name`, `color`, etc.
- Scale/keys (Live 12): `Song.root_note`, `scale_name`, `scale_intervals`, `scale_mode`.

### 4.2 Clips and notes (the step-sequencer foundation)

- `ClipSlot.create_clip(length_in_beats)` on an empty MIDI slot; `ClipSlot.fire()`, `stop()`,
  `delete_clip()`, `duplicate_clip_to(target)`. Verified working on Live 12.4.16 Lite by the
  ok2ju/ableton-mcp research.
- `Clip.add_new_notes({"notes": [...]})` with `Live.Clip.MidiNoteSpecification` objects
  (pitch, start_time, duration in beats; optional velocity, mute, probability,
  velocity_deviation, release_velocity). Live 11+.
- Read/edit: `get_notes_extended`, `get_all_notes_extended`, `get_selected_notes_extended`,
  `get_notes_by_id`; `apply_note_modifications`, `remove_notes_extended`,
  `remove_notes_by_id`, `duplicate_notes_by_id`, `duplicate_region`.
- Clip properties: `name`, `color`, `length`, `looping`, `loop_start`, `loop_end`,
  `launch_mode`, `launch_quantization`, `signature_numerator/denominator`, `muted`.
- `Clip.quantize(quantization_grid, amount)` (enum values to look up in the Python runtime).
- `Clip` envelope automation: `create_automation_envelope`, `clear_envelope`,
  `insert_step` (Session clips only; verified on Lite by ok2ju research).

### 4.3 Devices and browser

- `Device.parameters` → `DeviceParameter` with `value`, `min`, `max`, `name`, `is_quantized`,
  `value_items`, `display_value`; listenable for feedback. Setting `value` works in raw
  parameter units.
- `RackDevice.chains`, `drum_pads`, `visible_drum_pads`, `has_drum_pads`; `DrumPad.note`,
  `name`, `mute`, `solo`, `chains`; `DrumChain.in_note` (12.3+).
- `Track.insert_device(name)` (12.3+, native devices only), `Chain.insert_device(...)`.
- `Application.browser` (Python-only): roots like `instruments`, `audio_effects`, `drums`,
  `sounds`, `samples`, `packs`, `plugins`, `user_library`; `Browser.load_item(item)`,
  `preview_item`, `hotswap_target`; `BrowserItem.children`, `iter_children`, `is_loadable`,
  `uri`. **No search API**; tree walks must be bounded/cached.

### 4.4 Undo

- `Song.undo()`, `Song.redo()`, `can_undo`, `can_redo`, `begin_undo_step()`,
  `end_undo_step()` (the latter undocumented semantics but used by Push code).

### 4.5 What the LOM cannot do

- Save the Set, export/render audio, or open/create another Set (no functions).
- Search the browser; only tree traversal.
- Inject live notes into an instrument. There is no `play_note`/`send_note` in the LOM.
  Live pad performance must come from the controller's MIDI messages going into a track's
  MIDI input (`MIDI From`), not from a LOM call. A MIDI port can be enabled as both a
  Control Surface input and a Track input at the same time.
- Create audio sample content, load VST/AU by name (browser `load_item` only), or insert
  M4L devices by name.
- Max for Live and Extensions are not available in Lite.

## 5. Feasibility of the requested designs

### 5.1 F1, page 1 — drum / MIDI step sequencer

Possible. Core loop:

1. The script targets the selected MIDI track's clip slot (or creates a clip with
   `ClipSlot.create_clip(4.0)` / chosen length).
2. Pad presses toggle step notes in that clip: add with `Clip.add_new_notes`, remove with
   `remove_notes_extended`/`remove_notes_by_id`. Read back with `get_notes_extended` to draw
   pad states.
3. Pad colours come from F1 RGB pads via Controller Editor Indexed mode (one CC per pad, with
   the value encoding dim state + one of 32 colours). Playhead colour can be updated from a
   timer polled against `Song.current_song_time` (or a listener).
4. The 4 knobs and 4 faders can drive parameters of the step being edited or the sequencer:
   velocity, gate length, pitch, step resolution/page, quantize amount, loop length, octave,
   etc. Absolute faders need value-catch/takeover logic in the script if parameter
   values change externally.
5. Drums: resolve the selected Drum Rack's pad notes with `RackDevice.drum_pads` and
   `DrumPad.note`; the 4×4 grid can be "voice × steps" or 16 steps of one voice with a
   voice-selection control. Instrument track: choose a pitch row/octave (scale-aware using
   `Song.scale_name`/`scale_intervals`) or use the 4 rows as 4 pitches.
6. Page 1 vs page 2: in Controller Editor give Page 1 and Page 2 different CC assignments
   (SHIFT toggles the page on the device); the script simply sees different CC numbers and
   keeps two separate modes. Alternatively use a spare button in the script as a mode
   switch and keep one CC map. The script does not see the SHIFT button itself.

Caveats:
- F1 pads do not report velocity (fixed on/off). Velocity must be set by knob/fader or fixed.
- No pads to trigger notes live from the script. If you also want finger-drumming, configure
  the pads as MIDI Notes (Controller Editor) and enable the F1 MIDI port as a Track input on
  the drum track; the same messages still reach the script. Fixed velocity only.
- Writing notes on every pad press while the clip is playing is a burst of LOM edits; keep
  edits small and guard with `begin_undo_step()/end_undo_step()` if you want one undo per
  action.
- Step editing and clip playhead feedback rely on LOM observation; polling `current_song_time`
  with `schedule_message` is the usual approach.

### 5.2 F1, page 2 — Session / mixer control

Possible. With 16 pads and 4 faders/4 knobs:

- 16 pads = a 4×4 clip grid (4 tracks × 4 scenes) or 8 tracks × 2 scenes per page; bank
  navigation via buttons or knob. Lite's 8 tracks / 16 scenes are the outer limits, so a grid
  must be banked/scrolled (e.g. 4 tracks × 4 scenes, pages for tracks 1–4/5–8 and scenes
  1–4, 5–8, ...).
- 4 faders = track volumes for 4 tracks; 4 knobs = sends/pan or device macros/parameters.
- Buttons = scene launch (`Scene.fire()`), stop clips (`ClipSlot.stop()`), record/arm,
  page/track bank navigation; the 7-segment display can show scene number or page number
  (numbers only).
- Clip state feedback: `ClipSlot.is_playing`, `ClipSlot.is_recording`, `ClipSlot.has_clip`
  etc. drive pad colours.

### 5.3 X1 (×2) — scene launch and selected-track device control

Possible, with monochrome feedback:

- Scene launch: map buttons to `Scene.fire()` / `SongScene` selection; use `Scene.is_triggered`
  / clip-slot state to light LEDs. Browse push encoders can navigate scenes or tracks.
- Selected device control: `DeviceComponent` in `_Framework`/v3 maps 8 knobs to 8 parameters
  of the "blue hand" appointed device, and follows selection; or custom code reading
  `song.view.selected_track.devices[selected].parameters`. The 8 FX knobs / 8 FX buttons
  / 4 assign buttons / loop + transport buttons give plenty of controls for page/bank
  switching, device on/off, parameter pages, scene selection, transport.
- Two X1s: give each a different role (e.g. one scene/transport/navigation, one device/mixer)
  by two script packages or two rows; each row picks its own X1 MIDI port. LED feedback is
  only off/dim/bright; no RGB, no screens.
- X1 Push encoders can navigate banks; knobs are 7-bit absolute CC or configured as
  incremental in Controller Editor.

### 5.4 Push-like features scorecard

| Push feature | Achievable here | Notes |
|---|---|---|
| Launch clips / scenes, stop | Yes | `ClipSlot.fire/stop`, `Scene.fire` |
| Transport, tempo, metronome, loop | Yes | `Song` properties/functions |
| Device parameter banks | Yes | `Device.parameters`, `DeviceComponent` |
| Device on/off, page switching | Yes | device parameters / custom mapping |
| Step sequencer (notes in clips) | Yes | `Clip.add_new_notes`, `get_notes_extended`, `remove_notes_extended`; verified on Lite |
| Loop length / clip length, quantize | Yes | `Clip.loop_*`, `Clip.quantize` |
| Scale-aware pad layouts | Yes | `Song.root_note`, `scale_name`, `scale_intervals` |
| RGB pad feedback, playhead | F1 only via Controller Editor Indexed/HSB; X1 no | Indexed = one MIDI message per pad; HSB = three |
| Parameter name/value display | No (F1 7-seg numbers only; X1 none) | 0–99 / 00–27-dot |
| Velocity-sensitive pads / aftertouch / MPE | No | F1 hardware not velocity sensitive; MIDI mode has no such data |
| Finger drumming pads | Partial: pads as MIDI Notes via Controller Editor + Track input | Fixed velocity; port can be both Remote and Track input |
| Note repeat / hardware-style live note injection | Not directly | No LOM play-note; write repetitions into clips; pad notes still just go where the track input routes them |
| Browser / preset / sample loading | Possible in principle (`Application.browser`, `load_item`), poor UX | No search API; no screen to show names; slow tree walk |
| Undo / redo | Yes | `Song.undo()`, `begin/end_undo_step()` |
| Save/export/open Set | No | Not in LOM |
| Max for Live / Extensions | No in Lite | Not available |

## 6. Options

1. **Custom Python Remote Script(s)** — recommended; the only route that gives step
   sequencing, RGB feedback, stateful pages and device control. Two packages
   (e.g. `KontrolF1`, `KontrolX1`) in `~/Music/Ableton/User Library/Remote Scripts/`. Use
   `_Framework` (works on Live 9–12, simpler, documented in the guides) or
   `ableton.v3.control_surface` (declarative, matches Live 12 factory scripts). Reuse
   factory scripts as references: `Push`/`Push2`/`pushbase` for note editing/step sequencing,
   `Launchpad`/`APC64`/`Launch_Control` for pad matrices and device/session components,
   `Komplete_Kontrol_*` for NI MIDI idioms. The structure-void generator and guides cover
   the skeleton, elements, components, layers, modes, and MIDI message flow.
2. **Live's built-in MIDI mapping + Controller Editor** — no Python: MIDI-map knobs/faders
   to parameters, pads to clip/device targets in Live; Controller Editor sets fixed pad
   colours and CCs. Quick for static performance layouts; no dynamic pad state, no step
   sequencer, no clip-state colors, no conditional logic.
3. **Legacy `UserConfiguration.txt` user script** — Live's documented "create your own
   control surface" mechanism; only basic device/track/transport mapping; not enough for the
   requested step sequencer or session grid.
4. **Max for Live / Extensions SDK** — not usable in Lite.
5. **Generate a base script** with the structure-void generator (8 knobs + transport +
   clip grid), then extend it with the step sequencer and F1 colour handling. Or hire/borrow
   patterns from open-source scripts; none exist for X1/F1 specifically.

## 7. Practical setup checklist (before writing code)

1. Install Native Instruments **Controller Editor** (and the X1/F1 drivers/hardware service
   as required). Put each device into MIDI mode: X1 = SHIFT+HOTCUE (HOTCUE green), F1 =
   SHIFT+BROWSE (SHIFT lit). Starting Controller Editor also switches connected NI
   controllers to MIDI mode.
2. For the two X1s, rename them in Controller Editor preferences (Device Name, e.g.
   `Traktor Kontrol X1 - 1`, `- 2`), unplug/replug, so their templates/pages and MIDI
   assignment sets are distinct.
3. In Controller Editor, define templates/pages: choose CC (or Note) numbers per control;
   for F1 pads choose `LED On = For MIDI In` and Color Mode = Indexed (recommended) or HSB;
   set pad action (Momentary/Gate or Toggle) to suit the script; optionally set pads to send
   Notes for live pad playing.
4. In Ableton Live 12 Lite: drop a minimal script folder into
   `~/Music/Ableton/User Library/Remote Scripts/`, restart Live, select it in Preferences →
   Link, Tempo & MIDI → Control Surface, choose Input/Output ports. Watch
   `~/Library/Preferences/Ableton/Live 12/Log.txt` for tracebacks and status-bar messages.
5. Confirm the three MIDI ports appear; add up to three control surface rows (Live allows
   six). Enable the F1/X1 port as a Track input too if you want pad notes to play an
   instrument.
6. Probe on this Lite install: script loads; `ClipSlot.create_clip(4.0)` and
   `Clip.add_new_notes` work; scenes fire; device parameters set; F1 RGB pad values render
   with the chosen Indexed mode; 7-segment display displays a CC value.
7. Remember Lite limits: 8 tracks, 16 scenes, 2 return tracks; no Max for Live; no Extensions.

## 8. Boundaries and open items to verify on this machine

- Community-confirmed only: third-party Remote Scripts loading in Live 12 Lite (test with a
  hello-world script first).
- Whether Lite honours `probability` / note chance values written through the note API
  (Unverified; do not rely on it in Lite).
- Exact way the two renamed X1 units appear as MIDI ports in Live; Controller Editor's
  device-renaming is NI's documented way of distinguishing them.
- Whether F1 pads configured as Notes in MIDI mode send Note On/Off with which fixed
  velocity and whether release/velocity ranges matter for your drum rack.
- `Clip.quantize` grid enum values; check at runtime.
- Any behaviour of F1/X1 MIDI-mode templates when Controller Editor is not running (whether
  templates persist after unplug/replug); test once with Ableton only.

## 9. Sources

- https://github.com/gluon/AbletonLive12_MIDIRemoteScripts (README, repo tree)
- https://midiremotescripts.structure-void.com/ and guides: what-it's-for, architecture,
  first-script, idea-to-script, components-layers-modes, v2-vs-v3, lom-map
- https://docs.native-instruments.com/pdf-guides/traktor/traktor_kontrol_x1_manual_english.pdf
- https://docs.native-instruments.com/pdf-guides/traktor/traktor_kontrol_f1_manual_english.pdf
- https://docs.native-instruments.com/pdf-guides/CONTROLLER_EDITOR_Manual_English.pdf
  (ch. 11 X1, ch. 13 F1, ch. 24 multiple units, ch. 25.6.2/25.6.5/25.6.11 assignments,
  Color Control / HSB / Indexed modes)
- https://www.mixxx.org/wiki/doku.php/native_instruments_traktor_kontrol_f1 (HID spec)
- https://raw.githubusercontent.com/mixxxdj/mixxx/main/res/controllers/Traktor%20Kontrol%20X1.midi.xml
- https://www.ableton.com/en/upgrade-live/ and
  https://www.sendandreturnaudio.com/ableton-live-editions/lite (Lite limits)
- https://www.ableton.com/en/live-manual/12/midi-and-key-remote-control/ (§35 control
  surfaces, six simultaneous)
- https://help.ableton.com/hc/en-us/articles/209072009-Installing-third-party-remote-scripts
- https://help.ableton.com/hc/en-us/articles/206240184-Creating-your-own-Control-Surface-script
- https://github.com/ok2ju/ableton-mcp/blob/main/docs/ableton-mcp-research.md (Lite facts,
  LOM verification on 12.4.16 Lite, Remote Script-on-Lite evidence)
- https://docs.cycling74.com/apiref/lom/ (Clip, ClipSlot, Scene, DrumPad, DeviceParameter)
- https://earmilk.com/gear-reviews/native-instruments-kontrol-f1/ and
  https://djtechtools.com/2012/05/29/review-native-instruments-kontrol-f1-and-traktor-25/
  (F1 pads not velocity sensitive)
