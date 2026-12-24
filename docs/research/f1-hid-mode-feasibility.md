# Kontrol F1 native HID mode for F1Main: feasibility and trade-offs

Research date: 2026-12-24. Scope: replacing the MIDI-mode / Controller Editor
transport of `F1Main` with the F1's native (vendor HID) protocol on Ableton
Live 12 Lite for macOS. No code was changed for this note.

## TL;DR

- **Feasible, and technically better on several axes**, but it is not a
  drop-in switch. Live's Remote Script Python cannot open HID devices
  directly, so the change requires a **helper process** (the project already
  uses that pattern for `F1Bridge`) plus a small transport adapter inside the
  Remote Script.
- The native protocol exposes much more than MIDI mode: **true 7-bit-per-channel
  RGB pads**, **per-segment brightness for both 7-segment digits**, **brightness
  for every button LED** (and two independent LEDs per bottom button), **12-bit
  knobs/faders**, an **8-bit free-running encoder counter**, and **SHIFT and all
  buttons as real inputs** with no Controller Editor page layer.
- The costs are real: a helper binary, a macOS **Input Monitoring** permission,
  turning off or seizing from **NIHardwareAgent**, switching the F1 to native
  mode, no more Controller Editor / `.nckf1`, and some reverse-engineered
  protocol quirks (byte-order conflicts, LED resend after input, report-on-change).
- Most of `F1Main`'s logic does **not** need rewriting. `feedback.SurfaceOutput`
  is already an output interface; the main work is replacing the MIDI CC
  transport/maps, the display encoder, and adding the HID helper + input bridge.
- Hardware limits remain: the F1 still has only a **2-digit 7-segment display**,
  pads with **no velocity/aftertouch**, 4 knobs, 4 faders, 16 pads, 13 buttons.

## 1. What "HID mode" is

The F1 has two operating modes:

1. **Native mode (vendor HID)** - the default protocol used by Traktor. It is a
   custom HID device, not MIDI. Toggle with **SHIFT + BROWSE**; Controller
   Editor can also force MIDI mode. (NI support article; Mixxx wiki)
2. **MIDI mode** - configured by Controller Editor templates; every input is a
   MIDI CC and LED feedback is MIDI CC as well. This is what `F1Main` uses today.

Native-mode USB identity: vendor `0x17CC`, product `0x1120`, vendor HID usage
page `0x1FF`, usage `0x01`, interface 1 (Mixxx mapping).

### Report format (from the protocol reverse-engineering)

- **Input report ID 0x01, 22 bytes**:
  - 16 pad bits (row-major, big-endian 16-bit mask in the newest Swift
    implementation; Mixxx's parser names them differently - verify on hardware)
  - SHIFT, REVERSE, TYPE, SIZE, BROWSE, encoder push, bottom 1-4, SYNC, QUANT,
    CAPTURE bits
  - encoder as a free-running 8-bit counter
  - 4 knobs + 4 faders as 12-bit values in 16-bit little-endian fields
    (hardware tops out around 4087 in the Swift bridge; Mixxx notes 0-4092)
- **Output report ID 0x80, 81 bytes**, every byte a brightness `0x00`..`0x7F`:
  - 2 digits x 7 segments + decimal points, **each segment individually
    addressable**
  - 8 top-button LEDs (BROWSE, SIZE, TYPE, REVERSE, SHIFT, CAPTURE, QUANT, SYNC)
  - 16 pads x 3 bytes RGB (channel order is reported differently by sources:
    Mixxx says RGB, `f1bridge` says blue/red/green - calibrate with a test frame)
  - 4 bottom buttons x 2 LEDs each (left/right, orange) for a two-segment bar
- Practical quirks from the macOS `f1bridge` implementation:
  - the F1 **only reports on change** (no periodic input stream)
  - the F1 resets some LEDs after input, so the frame is **resent after every
    input report**
  - a full frame is re-sent about once a second as a keepalive; lights are
    refreshed at **30 Hz** in that bridge (higher rates untested)
  - frames are written with `IOHIDDeviceSetReport(..., 0x80, ...)`

Sources: Mixxx wiki
<https://github.com/mixxxdj/mixxx/wiki/Native-Instruments-Traktor-Kontrol-F1>,
Mixxx F1 HID mapping and script, `evanroth/f1bridge` (`Sources/F1Core/F1HID.swift`,
`Sources/f1bridge/main.swift`), `hack-the-f1` protocol projects, `tf1d` Linux
userspace driver.

## 2. Why a helper process is required

- Live 12 Lite's Remote Scripts run inside Live's embedded Python. The project's
  existing note and `F1Bridge/helper_output.py` confirm the embedded Python
  lacks `ctypes`; the installed Live 12 Lite `_Framework` / `ableton` remote
  script packages expose MIDI control elements only - there is no HID API for
  community Remote Scripts.
- Live 12 Lite has **no Max for Live**, so Max's `hid` object is not an option.
- There is an existing working macOS precedent: `evanroth/f1bridge` (MIT,
  Swift) opens the F1 with `IOHIDManager`, uses `IOHIDDeviceSetReport` for the
  81-byte output frame, and presents it to another app as **virtual CoreMIDI
  devices**. It requires macOS 13+, **Input Monitoring** permission, and
  asks the user to disable **NIHardwareAgent** (or open with
  `kIOHIDOptionsTypeSeizeDevice`).

A practical architecture for `F1Main`:

- **Helper (Swift `IOHIDManager` + CoreMIDI, or C/hidapi)**: owns the F1 native
  HID device, converts HID input to MIDI messages the script already understands
  (or a cleaner new CC/note scheme), and receives output commands from the
  script over a pipe (the exact `subprocess` + stdin/stdout pattern already
  proven by `F1Bridge`). The helper caches the 81-byte frame and writes it to
  HID, including resends and optional helper-side animation.
- **Input path**: HID -> helper -> virtual MIDI port or IAC bus -> Live control
  surface input -> Remote Script MIDI callbacks. This keeps input event-driven
  and low latency; polling a pipe from a Live `Task.loop` would add up to the
  tick interval (the current playback poll is 50 ms) and is not suitable for
  pad presses.
- **Output path**: script -> helper stdin pipe -> 81-byte HID frame. This avoids
  packing RGB/segment data into 7-bit MIDI CCs and avoids Live MIDI output
  timestamp quirks. The script can keep using the existing `SurfaceOutput`
  interface with a new `F1HidOutput`.
- **High-resolution knobs/faders**: the HID input is 12-bit, but the
  helper-to-Live link is MIDI. Carry 14-bit via paired CCs (MSB/LSB) and combine
  them in the script if the extra resolution is wanted; otherwise scale to
  7-bit for a minimal change.
- **Startup**: if a helper-created virtual MIDI port is used for input, it must
  exist when Live starts / prefs are selected; a launchd login item (the
  `f1bridge` approach) or an existing IAC bus avoids a chicken-and-egg problem.

## 3. MIDI mode limits vs native HID capabilities

| Area | Current MIDI mode (template/Indexed) | Native HID |
|---|---|---|
| Pads | 18 base colours x 4 states (dim/bright/flash), nearest-colour approximation for Live clip colours (`palette.py`) | 3 x 7-bit RGB brightness per pad (continuous, exact clip colours, custom fades) |
| Display | 2-digit numeric values only; 100-127 rendered as 00-27 + dot (`docs/current-features.md`) | 2 digits x 7 segments + dots, each segment dimmable and independently addressable (letters/abbreviations, dimming, blinking) |
| Button LEDs | CC values 0 / 1 / 127 (off / dim / bright) for the 8 top buttons | 0-127 brightness per top button; bottom buttons have left/right LEDs each |
| Knobs/faders | 7-bit CC (128 steps) | 12-bit (0-4087/4092) |
| Encoder | Relative MIDI CC per detent | Free-running 8-bit counter, diffed in the helper (fast spins do not lose counts) |
| SHIFT | Consumed by Controller Editor page switch (`shiftmode 1`), requiring two isolated CC pages and hidden-page feedback pre-rendering | Plain input bit; arbitrary layers, hold/tap/long-press/chords |
| Combo input | Separate MIDI messages; order races possible | One report with full button/pad bitfield |
| Template | `.nckf1` import, NI Controller Editor, Indexed LED setup; NI discontinued legacy-device support in Controller Editor 1.8.0 | None; mapping lives in helper + script |

Note: MIDI mode can do **HSB** pad colours (hue/saturation/brightness on
separate MIDI channels) as an alternative to Indexed; the repo's research note
warns HSB needs 3 messages per pad and can overload the MIDI bus. That is the
only MIDI-mode route to continuous colours, and it does not help the display,
button brightness, bottom-button halves, or control resolution.

## 4. Pros

1. **True RGB pads** - exact Live clip colours instead of 18 nearest colours;
   continuous brightness for velocity/presence; smooth dim/fade/pulse; richer
   scale/pitch-class colours; multi-state pads (clip colour + playhead pulse,
   etc.).
2. **Usable display** - segment-level control allows mode/parameter
   abbreviations, dots, dimming, blinking and simple animations; still only two
   characters.
3. **Better button feedback** - dim/fade/pulse states across all 8 top buttons;
   the 4 bottom buttons become 8 individually dimmable LED halves (coarse
   progress/level/position indicators).
4. **12-bit controls** - smoother device parameters, faders and mixer levels;
   finer takeover; more precise encoder navigation.
5. **Reliable input snapshots** - simultaneous chords are atomic, release state
   is exact, SHIFT becomes a general modifier; removes the two-page template
   duplication and hidden-page pre-rendering workaround.
6. **No NI software dependency** - no Controller Editor, no template import, no
   `.nckf1` validator/tests, no Indexed LED setup; more future-proof than
   discontinued legacy Controller Editor support.
7. **Helper-side animation** - LEDs/display can animate at helper rate (30 Hz+)
   without loading Live's script tick (currently 50 ms), e.g. pulse on queued
   clip, beat-synced blinking, smooth playhead sweep, busy spinner.
8. **Multi-unit/extension room** - helper can identify units by serial and
   switch multiple F1s, or also expose a virtual MIDI port for other apps.

## 5. Cons and risks

1. **New helper binary and more moving parts** - build/install/launch,
   crash/restart handling, unplug/replug, LED cleanup on exit, device discovery;
   `F1Bridge` already has this shape but HID adds bidirectional I/O.
2. **macOS permissions** - Input Monitoring must be granted for the helper
   (`kIOHIDRequestTypeListenEvent`); rebuilding an unsigned helper can require
   re-granting. A login item / launchd setup (with a stable path/bundle) is the
   proven approach.
3. **NIHardwareAgent conflict** - NI's agent competes for the F1 and overwrites
   lights; `f1bridge` instructs users to disable it in Login Items, or use
   exclusive seize. If other NI hardware (e.g. an X1 in MIDI mode) also needs
   NIHardwareAgent, this must be tested before committing. Turning it off also
   disables the current Controller Editor MIDI-mode workflow.
4. **Manual mode switch** - the F1 must be in native mode (SHIFT+BROWSE when
   needed); while in native mode it is not a MIDI device, so the old MIDI-mode
   script and the new HID bridge cannot both drive it at once. No easy fallback
   without keeping both code paths.
5. **Unofficial, reverse-engineered protocol** - stable since 2012 and used by
   Mixxx/f1bridge/tf1d, but unsupported by NI. Firmware or NI-software updates
   could interfere (though F1 is legacy hardware now).
6. **Protocol details need hardware calibration** - conflicting RGB byte order
   between Mixxx and f1bridge, differing pad bit-order descriptions, per-input
   LED resend, report-on-change, unknown real max refresh rate and display
   flicker behavior. A test-frame spike is needed.
7. **Extra I/O hop latency** - HID -> helper -> virtual MIDI/IAC -> Live adds a
   few milliseconds versus direct MIDI; should be measured. Output animation is
   helper-side so LED latency depends on script->pipe updates for state changes.
8. **Setup complexity** - virtual MIDI input port (launchd/login item or an IAC
   bus) + Live control-surface input selection replaces the F1 MIDI port; the
   old setup steps do not map 1:1.
9. **No hardware gain** - pads still have no velocity/aftertouch, display is
   still 2 digits, knobs/faders have no LED rings, and Live 12 Lite limits stay.

## 6. What does not need rewriting

- `backend.py`, `controller.py` (logic), `scale.py`, `step_editing.py`,
  `device_banks.py`, `device_controls.py`, `recording.py`, `playback.py`,
  `safety.py` are transport-independent.
- `feedback.py` already defines a `SurfaceOutput` protocol; add an
  `F1HidOutput` beside `F1MidiOutput`.
- Replace/adapt: `control_map.py`, `midi_translation.py`, `midi_output.py`,
  input registration/wiring in `main.py`, `display.py` (numeric -> segment
  renderer), and remove the Controller Editor templates, the `F1Main_Sequencer.nckf1`
  validator test, and the Shift-page CC duplication/pre-render layer.
- Update the pipeline tests that assert raw MIDI CC values.

## 7. Recommended next step

Before any full rewrite, time-box a spike that verifies on this Mac:

1. F1 native mode access via a tiny Swift `IOHIDManager` helper (seize vs
   non-seize) with NIHardwareAgent on/off.
2. Input Monitoring permission behavior and helper launch method (script child
   vs launchd login item).
3. Input path: HID -> virtual MIDI/IAC -> Live Remote Script latency and chord
   ordering.
4. Output path: script -> pipe -> 81-byte frame, RGB channel order, display
   segment map, LED resend-after-input, and a stable 30-60 Hz animation.
5. 12-bit knob/fader encoding over the MIDI bridge (14-bit CC pairs) and
   encoder diffing.
6. Whether NIHardwareAgent can stay enabled if the helper seizes, or whether
   other NI devices are affected.

If the spike passes, the rewrite is a transport replacement around existing
logic, not a rewrite of the sequencer itself.

## Sources

- NI support, Switching your controller to MIDI mode:
  <https://support.native-instruments.com/support/solutions/articles/69000880031-native-instruments-switching-your-controller-to-midi-mode>
- Mixxx wiki, Native Instruments Traktor Kontrol F1 (HID specification):
  <https://github.com/mixxxdj/mixxx/wiki/Native-Instruments-Traktor-Kontrol-F1>
- Mixxx HID mapping and script:
  <https://github.com/mixxxdj/mixxx/blob/main/res/controllers/Traktor%20Kontrol%20F1.hid.xml>,
  <https://github.com/mixxxdj/mixxx/blob/main/res/controllers/Traktor-Kontrol-F1-scripts.js>
- f1bridge (macOS native HID -> virtual MIDI): <https://github.com/evanroth/f1bridge>
- hack-the-f1 reverse engineering: <https://github.com/fatlimey/hack-the-f1>,
  <https://github.com/angryelectron/hack-the-f1>
- Emulating the Traktor Kontrol F1 (protocol/report sizes):
  <https://www.tunecrew.com/2013/06/24/emulating-the-traktor-kontrol-f1-part-1/>
- tf1d userspace driver: <https://github.com/crepererum/tf1d>
- Local repo references: `docs/current-features.md` (display, Indexed palette,
  CC maps), `F1Main/feedback.py`, `F1Main/palette.py`,
  `F1Bridge/helper_output.py`, `docs/setup.md`, and
  `docs/research/ableton12-lite-ni-kontrol-feasibility.md` (HSB, no Max for
  Live, no controller velocity).
