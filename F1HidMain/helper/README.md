# F1HidMain dumb HID helper (Rust)

`f1-hid-helper` owns the Traktor Kontrol F1 over USB HID and bridges it to
the `F1HidMain` script. The helper is deliberately dumb: it owns device
enumeration, input decoding, hotplug, frame writing and debug CLI modes.
All layers, SHIFT state, mappings, display glyphs and feedback semantics
live in the Python script, except that short Keys playback note pulses are
scheduled ahead with the helper's 60 Hz loop so they stay beat-synced while
Live's Python timer updates slower.

- **Input:** HID reports are decoded and sent as MIDI CCs on the fixed
  single map below (default channel 12 zero-based) to a CoreMIDI
  destination (default `IAC Driver Bus 1`). SHIFT is a normal button.
  Knobs and faders are sent as 14-bit MSB/LSB CC pairs; pads, buttons and
  the encoder are 7-bit.
- **Output:** the script writes line commands to the helper's stdin. The
  helper keeps one 81-byte output frame, coalesces dirty updates onto the
  configured frame deadline (default 60 Hz; `--fps 30` fallback if the
  hardware flickers), resends the frame after every input report, and
  writes a keepalive every second. Stdin commands wake the run loop, and
  the wait is clamped to at most 10 ms for exit/signal latency.

Build with:

```sh
bash F1HidMain/build_helper.sh
```

That compiles the crate and copies the binary to `F1HidMain/f1-hid-helper`
(gitignored). `F1HidMain` launches it automatically when Live loads the
script.

## Modes and options

```sh
F1HidMain/f1-hid-helper                     # bridge mode (default)
F1HidMain/f1-hid-helper --midi "IAC Driver Bus 2"
F1HidMain/f1-hid-helper --fps 30            # 30 Hz fallback
F1HidMain/f1-hid-helper --watch             # print decoded input only (no MIDI/frames)
F1HidMain/f1-hid-helper --list
F1HidMain/f1-hid-helper --test-lights
```

Options: `--bridge` (explicit default mode), `--seize`, `--channel 0-15`
(default 12), `--fps 1-240` (default 60), `--interval-ms` (test-lights
delay), `--verbose`, `--help`.

Bridge mode prints `READY midi=<destination>` on stdout after setup. It
then reads line commands from stdin and exits when stdin closes, on
`quit`, or on SIGINT/SIGTERM — clearing all lights first. Hotplug is
handled internally: the helper waits for the F1, attaches when present,
releases held CCs (sends CC 0 for any pressed pads/buttons) on removal,
and resumes when it reconnects. Watch mode is pure observation: it decodes
and prints input, sends no MIDI, and never writes HID output frames
(no attach/input resends, keepalive, or exit clear); it exits cleanly on
SIGINT/SIGTERM.

### macOS Input Monitoring permission

macOS requires **Input Monitoring** permission for HID input reports to be
delivered. If it is not granted, the helper prints this warning on stderr:

```text
warning: Input Monitoring is not granted. Grant it in System Settings > Privacy & Security > Input Monitoring.
```

`--list`, `--test-lights` and bridge output-frame writing can still work
without that permission, but physical control input (`--watch` and bridge
mode MIDI input) may be silent. Grant permission to the helper binary's
parent (Live or the terminal application) and restart it.

### Live launcher and 30 Hz fallback

`F1HidMain` starts the helper automatically with default options (60 Hz).
To use the 30 Hz fallback inside Live, pass `args=["--fps", "30"]` to
`F1HidHelper(...)` in the installed `F1HidMain/main.py` and restart Live
(see `docs/f1hidmain-setup.md`). For standalone testing,
`F1HidMain/f1-hid-helper --fps 30` starts bridge mode at 30 Hz.

## Fixed input CC map (channel 12 zero-based)

| Control | CC |
|---|---:|
| Pads 0-15 (top-left row-major) | 20-35 |
| SYNC, QUANT, CAPTURE, REVERSE, TYPE, SIZE, BROWSE, SHIFT | 40-47 |
| S1-S4 | 48-51 |
| Encoder push | 52 |
| Encoder turn (relative, two's complement 1-63 / 65-127) | 60 |
| Knobs K1-K4 14-bit MSB / LSB | 70-73 / 86-89 |
| Faders F1-F4 14-bit MSB / LSB | 74-77 / 90-93 |

Pads and buttons send value 127 on press and 0 on release; a control held
across a device removal is released with CC 0. Knob/fader values are the
12-bit HID value scaled to 14 bits (`raw12 << 2`), sent as an MSB + LSB CC
pair whenever the combined value changes.

## Stdin frame commands

| Command | Meaning |
|---|---|
| `pad <0-15> <r> <g> <b>` | pad RGB, 0-127 each; index 0 is top-left row-major |
| `btn <name> <0-127>` | button LED; names `browse`, `size`, `type`, `reverse`, `shift`, `capture`, `quant`, `sync`, `s1`..`s4` |
| `bottom <1-4> <led_a> <led_b>` | the two LED halves of bottom button S1-S4 |
| `disp <left_mask> <right_mask> <left_dot> <right_dot> <brightness>` | 7-segment display |
| `raw <1-80> <0-127>` | poke one output report byte for calibration |
| `pulse <pad> <delay_ms> <duration_ms> <r> <g> <b>` | schedule a temporary pad RGB pulse at 60 Hz; white base pads are not overridden |
| `pulsereplace` | drop pending future pulses while keeping active pulses |
| `pulseclear` | clear all pending and active pulses |
| `clear` | clear all pads, buttons, pulses and the display |
| `resend` | mark the frame dirty / write it now |
| `ping` | print `PONG` on stdout |
| `quit` | clear lights and exit |

## Display masks

`disp` masks are 7-bit segment bitmasks. The exact bit order is:

```
g = 1 << 0
c = 1 << 1
b = 1 << 2
a = 1 << 3
f = 1 << 4
e = 1 << 5
d = 1 << 6
```

Dots are separate 0/1 arguments. The dot LED (when on) uses the same
brightness value as the segments. Example: `disp 55 121 0 0 127` shows
`KE` at full brightness (K = b,c,e,f,g; E = a,d,e,f,g).

## HID output layout

Report ID `0x80`, 81 bytes; bytes 1-80 are brightness 0-127.

| Offsets | Meaning |
|---|---|
| 1-8 | right digit: dot, g, c, b, a, f, e, d |
| 9-16 | left digit: dot, g, c, b, a, f, e, d |
| 17-24 | browse, size, type, reverse, shift, capture, quant, sync |
| 25-72 | pads 0-15, 3 bytes each in blue, red, green order |
| 73-80 | bottom buttons: 4, 4, 3, 3, 2, 2, 1, 1 (two LEDs each) |

A `disp` mask bit `i` maps to report byte `digit_base + 1 + i` where the
digit base is 1 (right) or 9 (left).

## HID input layout

Report ID `0x01`, 22 bytes.

| Bytes | Meaning |
|---|---|
| 1-2 | 16 pad bits, big-endian; pad 0 (top-left) is bit 15 |
| 3 | shift, reverse, type, size, browse, encoder push (bits 7-2) |
| 4 | bottom 1-4, sync, quant, capture (bits 7-1) |
| 5 | encoder free-running 8-bit counter |
| 6-13 | knobs 0-3, 16-bit little-endian, 12 bits used |
| 14-21 | faders 0-3, 16-bit little-endian, 12 bits used |

## Tests

```sh
cd F1HidMain/helper
cargo test
```

The Rust suite covers HID input decoding, 14-bit scaling/pairing,
relative encoder encoding, frame command parsing/application, display
segment masks, bottom LED halves, frame interval and loop-wait deadline
scheduling, and watch mode never marking frames dirty or writing
frame/keepalive output. Hardware verification evidence and performance
measurements are in `docs/f1hidmain-verification-checklist.md` and
`docs/f1hidmain-performance.md`.
