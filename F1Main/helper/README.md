# F1Main native HID helper (Rust)

`f1-hid-helper` owns the Traktor Kontrol F1 over USB HID and bridges it to
`F1Main` through two paths:

- **Input:** HID reports are decoded and sent as MIDI CCs to a CoreMIDI
  destination (default `IAC Driver Bus 1`), matching the existing two-page
  Controller Editor CC maps so `F1Main`'s MIDI translation stays unchanged.
- **Output:** `F1Main` writes frame commands to the helper's stdin. The helper
  keeps one 81-byte output frame per page (`basic`, `shift`), writes the active
  page to the F1 at up to 30 Hz, and resends after input reports and every
  second as a keepalive.

The helper source lives in `F1Main/helper`; build it with:

```sh
bash F1Main/build_helper.sh
```

That compiles the Rust crate and copies the binary to `F1Main/f1-hid-helper`
(gitignored). `F1Main` launches this helper automatically when Live loads the
script.

## Modes

```sh
F1Main/f1-hid-helper --midi "IAC Driver Bus 1"     # bridge mode (default with --midi)
F1Main/f1-hid-helper --watch --midi "IAC Driver Bus 1"
F1Main/f1-hid-helper --list
F1Main/f1-hid-helper --test-lights
```

Options: `--seize`, `--channel 0-15` (default 12), `--verbose`, `--help`.

Bridge mode prints `READY midi=<destination>` on stdout after setup. It then
reads line commands from stdin and exits when stdin closes, on `quit`, or on
SIGINT/SIGTERM, clearing the LEDs first. Hotplug is handled internally: the
helper waits for the F1, attaches it when present, releases held CCs on removal,
and resumes when it reconnects.

## Pages and input CC maps

The F1 starts on the **shift** page (session controls). Pressing the physical
SHIFT button toggles the emulated page; the helper also drives the SHIFT LED
(bright on the **basic** step/select page, off on **shift**). The SHIFT button
itself sends no MIDI, matching the Controller Editor template.

Inputs are sent on MIDI channel 12 zero-based by default:

| Control | basic page CC | shift page CC |
|---|---:|---:|
| Pads (top-left to bottom-right) | 32-35, 28-31, 24-27, 20-23 | 52-67 |
| Knobs K1-K4 | 2-5 | 44-47 |
| Faders F1-F4 | 6-9 | 48-51 |
| SYNC / QUANT / CAPTURE / REVERSE / TYPE / SIZE / BROWSE | 12 / 13 / 14 / 15 / 16 / 17 / 18 | 68 / 69 / 70 / 71 / 72 / 73 / 74 |
| S1-S4 | 37-40 | 75-78 |
| Encoder push | 41 | 80 |
| Encoder turn (relative) | 42 | 79 |

Pads and buttons keep their press-time CC for release even if SHIFT changes the
page while held. Knobs and faders are scaled from 12-bit HID values to 0-127.

## Stdin frame commands

`page` is `basic` or `shift`; each page has its own frame buffer and display.

| Command | Meaning |
|---|---|
| `pad <page> <0-15> <r> <g> <b>` | set one pad, each 0-127; index 0 is top-left, row-major |
| `btn <page> <name> <0-127>` | set one button LED; top buttons and `s1`..`s4` |
| `bottom <page> <1-4> <led_a> <led_b>` | set the two LEDs of a bottom button |
| `seg <page> <left\|right> <dot\|g\|c\|b\|a\|f\|e\|d> <0-127>` | set one display segment |
| `glyph <page> <left\|right> <char\|space> <0-127>` | draw a glyph (`0-9 A b C d E F H L n o P r S t U y -`) |
| `display <page> <0-127>` | draw a number: 00-99 padded, 100-127 as 00-27 with the right dot |
| `raw <page> <1-80> <0-127>` | poke one output byte for calibration |
| `clear [page\|all]` | clear one page or both |
| `page <basic\|shift>` | force the active page |
| `resend` | mark a frame write pending |
| `ping` | print `PONG` on stdout |
| `quit` | exit after clearing lights |

`btn` names are `browse`, `size`, `type`, `reverse`, `capture`, `quant`, `sync`,
`s1`..`s4` (or `bottom1`..`bottom4`). The SHIFT LED is owned by the helper.

## HID output layout

Report ID `0x80`, 81 bytes; bytes 1-80 are brightness 0-127.

| Offsets | Meaning |
|---|---|
| 1-8 | right digit: dot, g, c, b, a, f, e, d |
| 9-16 | left digit: dot, g, c, b, a, f, e, d |
| 17-24 | browse, size, type, reverse, shift, capture, quant, sync |
| 25-72 | pads 0-15, 3 bytes each in blue, red, green order |
| 73-80 | bottom buttons: 4, 4, 3, 3, 2, 2, 1, 1 (two LEDs each) |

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

Verified on F1 serial `E56F529B`: pad RGB order, pad orientation, display
segments, top buttons, bottom LED halves, input decoding, encoder wrap, and
CoreMIDI delivery on `IAC Driver Bus 1`.

## Tests

```sh
cd F1Main/helper
cargo test
```
