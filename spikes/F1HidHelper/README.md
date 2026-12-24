# F1 HID helper spike

Throwaway spike on branch `spike/f1-hid-helper` to test the Kontrol F1's native
HID protocol on this Mac before writing the production helper and rewiring
`F1Main`.

It builds one binary, `f1-hid-helper`, with no third-party crates. It can:

- list matching F1 HID interfaces
- run a quick visual LED/display test (`--test-lights`)
- decode HID input and print it, optionally forwarding it as MIDI to a CoreMIDI
  destination such as an IAC port (`--watch`)
- act as a minimal bridge: read LED/display commands from stdin and send input
  as MIDI (`--bridge`)

It does not touch the Ableton remote scripts. Nothing is wired into `F1Main`.

## Before testing

1. **Put the F1 in native mode.** Press **SHIFT + BROWSE** if it is currently
   in MIDI mode. Close Traktor and Controller Editor.
2. **Disable NIHardwareAgent** in System Settings > General > Login Items, or
   run the helper with `--seize`. NIHardwareAgent competes for the F1 and can
   overwrite the lights.
3. **Grant Input Monitoring** so the helper can receive HID input. When you run
   it from Terminal, grant **Terminal** in System Settings > Privacy &
   Security > Input Monitoring and restart Terminal. A login-item helper would
   need its own grant.
4. For the MIDI test, create an IAC port in Audio MIDI Setup (for example
   `f1_hid_in`) or use an existing IAC destination. The helper looks up
   destinations by matching name substring.

## Build and unit tests

```sh
cd spikes/F1HidHelper
cargo test
cargo build --release
```

Binary: `spikes/F1HidHelper/target/release/f1-hid-helper`

## Test 1: enumeration

```sh
./target/release/f1-hid-helper --list
```

Expect one line with the F1 serial, product, `usage_page=0xFF01` (measured
on F1 serial `E56F529B`; the HID report descriptor starts with usage page
`0xFF01`, so the Mixxx preset's `0x1FF` value is not what this unit reports).

## Test 2: lights and display

```sh
./target/release/f1-hid-helper --test-lights
```

It cycles through these steps, printing each label:

1. all display segments on
2. display glyphs `L` / `r`
3. all pads red
4. all pads green
5. all pads blue
6. all pads white
7. corners only: top-left red, top-right green, bottom-left blue, bottom-right white
8. all 8 top buttons on
9. bottom buttons, LED `a` only
10. bottom buttons, LED `b` only
11. all off

Things to check and report:

- Pad colours: if "pads red" shows blue, the RGB byte order is wrong. The
  helper currently uses blue/red/green order from `f1bridge`; Mixxx documents
  red/green/blue. Use `raw` to calibrate.
- Pad orientation: pad 0 must be top-left.
- Display: left/right digits and segment names (`a` top, `b` upper right, `c`
  lower right, `d` bottom, `e` lower left, `f` upper left, `g` middle).
- Bottom buttons: which of the two LED bytes is left and which is right.

## Test 3: input decoding and MIDI

```sh
./target/release/f1-hid-helper --watch
```

Press pads and buttons, move knobs/faders and the encoder. Output is one line
per change, for example:

```
pad 0 down
btn shift down
knob 0 4095 (cc 127)
fader 0 2048 (cc 64)
encoder +1 (counter 42)
```

`pad 0` is top-left, row-major; buttons are named `sync`, `quant`, `capture`,
`reverse`, `type`, `size`, `browse`, `shift`, `s1`..`s4`, `encoder_push`.
Knob/fader lines show the raw 12-bit value and the 7-bit CC value.

To test the IAC path, add `--midi f1_hid_in` and watch the port with MIDI
Monitor or Live:

```sh
./target/release/f1-hid-helper --watch --midi f1_hid_in
```

The helper prints decoder errors if the destination is missing, including the
list of available destinations.

## Test 4: minimal bridge protocol

```sh
./target/release/f1-hid-helper --bridge --midi f1_hid_in
```

It prints:

```
READY midi=IAC Driver (f1_hid_in) serial=...
```

Then it reads one command per line on stdin. Interactive typing works. For
piped tests, keep the pipe open long enough for a frame to flush:

```sh
{
  echo "pad 0 127 0 0"
  echo "glyph left S 127"
  sleep 2
  echo "clear"
  sleep 1
} | ./target/release/f1-hid-helper --bridge
```

Closing stdin stops the helper and clears the LEDs. That is intentional for the
future Live-managed lifetime.

### Commands

| Command | Meaning |
|---|---|
| `pad <0-15> <r> <g> <b>` | set one pad, each 0-127; index 0 is top-left, row-major |
| `btn <name> <0-127>` | set one button LED; top buttons, `s1`..`s4` (both bottom LEDs) |
| `bottom <1-4> <led_a> <led_b>` | set the two LEDs of a bottom button |
| `seg <left\|right> <dot\|g\|c\|b\|a\|f\|e\|d> <0-127>` | set one display segment |
| `glyph <left\|right> <char\|space> <0-127>` | draw a glyph: `0-9 A b C d E F H L n o P r S t U y -` |
| `raw <1-80> <0-127>` | poke one output byte for calibration |
| `clear` | all output bytes to 0 |
| `resend` | mark the cached frame dirty |
| `ping` | write `PONG` to stdout |
| `quit` | stop the helper |

Frames are flushed at most every 33 ms (about 30 Hz). The helper also resends
the cached frame after every input report and every second as a keepalive.

## Output report layout used by the spike

Report ID `0x80`, 81 bytes; bytes 1-80 are brightness 0-127.

| Offsets | Meaning |
|---|---|
| 1-8 | right digit: dot, g, c, b, a, f, e, d |
| 9-16 | left digit: dot, g, c, b, a, f, e, d |
| 17-24 | browse, size, type, reverse, shift, capture, quant, sync |
| 25-72 | pads 0-15, 3 bytes each in blue, red, green order (to verify) |
| 73-80 | bottom buttons: 4, 4, 3, 3, 2, 2, 1, 1 (two LEDs each) |

## Input report layout used by the spike

Report ID `0x01`, 22 bytes.

| Bytes | Meaning |
|---|---|
| 1-2 | 16 pad bits, big-endian; pad 0 (top-left) is bit 15 |
| 3 | shift, reverse, type, size, browse, encoder push (bits 7-2) |
| 4 | bottom 1-4, sync, quant, capture (bits 7-1) |
| 5 | encoder free-running 8-bit counter |
| 6-13 | knobs 0-3, 16-bit little-endian, 12 bits used |
| 14-21 | faders 0-3, 16-bit little-endian, 12 bits used |

These layouts come from `f1bridge`, Mixxx and the hack-the-f1 notes; sources
disagree on pad RGB order and pad bit naming, so Test 2 is the authority.

## MIDI mapping used by `--watch --midi` and `--bridge --midi`

MIDI channel defaults to 12 zero-based (channel 13 one-based), change with
`--channel`. This is a provisional spike map, not the current Controller Editor
template map.

| Control | Message |
|---|---|
| pads 0-15 (top-left to bottom-right) | CC 20-35, 127 on press, 0 on release |
| knobs 0-3 | CC 2-5, 12-bit scaled to 0-127 |
| faders 0-3 | CC 6-9, 12-bit scaled to 0-127 |
| SYNC / QUANT / CAPTURE / REVERSE / TYPE / SIZE / BROWSE / SHIFT | CC 12 / 13 / 14 / 15 / 16 / 17 / 18 / 19 |
| S1-S4 (bottom buttons) | CC 37-40 |
| encoder push | CC 41 |
| encoder turn | CC 42, relative two's complement (1-63 / 65-127), delta clamped to +/-63 |

## Known spike limits

- No hotplug handling: connect the F1 before starting the helper.
- One device only; no serial-based multi-F1 support.
- No reconnect/restart loop, no Live script wiring, no LED feedback from Live.
- No Windows/Linux support.
- HID protocol details still need hardware confirmation (RGB order, pad order,
  display digit order, bottom LED halves).

## Confirmed on hardware (2026-12-24, F1 serial E56F529B)

- `--list` finds the F1 with `usage_page=0xFF01`, `product=Traktor Kontrol F1`.
- `--test-lights` step-by-step visual check passed: pad RGB order, pad
  orientation, display digits and segments, all top buttons, both bottom LED
  halves, and all-off on exit.
- `--watch` decoded representative controls correctly: pad 0 and pad 15,
  SHIFT, TYPE, S1, encoder push, knob 1 and knob 4 (12-bit values), fader 1
  (12-bit values), and encoder deltas including the 0 -> 255 counter wrap.
- `--watch --midi "IAC Driver Bus 1"` delivered the expected CCs on MIDI
  channel 12 (one-based 13), including relative CC 42 values for encoder turns.
- `--bridge --midi "IAC Driver Bus 1"` printed `READY` and `PONG`, and visual
  output followed the stdin commands (`SE`, pads, `clear`, `Lr`, pads, `clear`).
- Input worked while the helper still printed the Input Monitoring warning.
  Do not rely on that for the production helper; check permission when Live
  launches the helper.

Not yet measured:

- Every remaining pad, button, knob, and fader individually (only the
  representative set above was exercised).
- Round-trip latency into Live and chord ordering.
- Long-running 30 Hz frame stability and flicker under animation.

## Pass/fail checklist

- [x] `--list` finds the F1 (`usage_page=0xFF01`).
- [x] `--test-lights` lights every pad, segment, top button and both bottom
  halves in the right order and colour.
- [~] `--watch` reports input with correct names and values (representative
  controls verified; full sweep pending).
- [x] `--watch --midi <IAC>` reaches a CoreMIDI listener.
- [ ] `--watch --midi <IAC>` reaches a Live Remote Script control surface.
- [x] `--bridge` applies stdin LED commands and `READY`/`PONG` work.
- [ ] Input reaches Live with acceptable latency and chord ordering.
- [ ] 30 Hz frame updates are stable without flicker or dropped frames.

Next step is the production Rust helper with hotplug and restart handling,
plus a `SurfaceOutput` HID adapter and input translation in `F1Main`.
