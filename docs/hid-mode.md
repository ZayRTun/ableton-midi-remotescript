# F1Main native HID mode setup

`F1Main` now prefers the F1's native HID transport when the bundled helper
binary is present. The helper is built from `F1Main/helper` (Rust) and started
automatically by the remote script when Live loads, so there is no manual
helper launch step during normal use.

## What changed

- **Output:** `F1Main` sends pad colours, button LEDs, and display values to the
  helper over a pipe. The helper writes the 81-byte HID output frame at up to
  30 Hz. Pad colours use the F1 RGB anchors, buttons have dim/bright levels,
  and the 2-digit display renders numbers directly (`00`-`99`, and `00`-`27`
  with a dot for `100`-`127`).
- **Input:** the helper decodes HID reports and sends the existing two-page
  Controller Editor CC maps on MIDI channel 12 to the CoreMIDI destination
  `IAC Driver Bus 1`. `F1Main`'s MIDI translation and controller logic are
  unchanged.
- **Pages:** the helper emulates the template's page behavior. It starts on the
  session page (the `shift` CC map, CC 44-81). Pressing SHIFT toggles to the
  step/select page (the `basic` CC map, CC 2-43) and is not sent to the script.
  The SHIFT LED is bright on the step/select page and off on the session page.
- **Fallback:** if the helper binary is missing or fails to start, `F1Main`
  logs `F1Main: HID helper unavailable; using MIDI output` and keeps the
  legacy MIDI output path.

## Install

1. Build the helper (requires a Rust toolchain with `cargo`):

   ```sh
   bash F1Main/build_helper.sh
   ```

   This creates `F1Main/f1-hid-helper`. Copy the whole `F1Main` folder
   (including that binary) to Live's User Library Remote Scripts folder.
   Keep building `F1Bridge` as before; the two helpers serve different jobs.

2. Put the F1 in **native mode**. If the F1 is in MIDI mode (for example after
   using Controller Editor), press **SHIFT + BROWSE** once to return to native
   mode.

3. Quit Controller Editor and Traktor. Disable **NIHardwareAgent** in System
   Settings > General > Login Items; it competes for the F1 and can overwrite
   the lights. (For debugging only, the helper also accepts `--seize`.)

4. Make sure an IAC destination matching `IAC Driver Bus 1` exists in Audio
   MIDI Setup. `IAC Driver from_python` remains the destination for
   `F1Bridge`; do not rename it.

5. In Live **Preferences > Link, Tempo & MIDI > Control Surface**, change the
   `F1Main` row:

   - **Input:** `IAC Driver (Bus 1)`
   - **Output:** `None` (feedback goes through the helper pipe)

   In the MIDI Ports list, enable `IAC Driver (Bus 1)` as an input so it is
   available to the Control Surface row; leave its Track routing off. Keep
   `F1Bridge` and `IAC Driver (from_python)` as documented in `setup.md`.

6. Restart Live. In `Log.txt`, expect:

   ```text
   F1Main: transport=hid destination='IAC Driver Bus 1'
   F1Main loaded controls=76
   ```

   If the helper fails, the log shows the reason and the fallback message. The
   status bar continues to show `F1Main loaded`.

## Testing the helper by hand

```sh
F1Main/f1-hid-helper --list
F1Main/f1-hid-helper --test-lights
F1Main/f1-hid-helper --watch --midi "IAC Driver Bus 1"
F1Main/f1-hid-helper --bridge --midi "IAC Driver Bus 1" --verbose
```

See [F1Main/helper/README.md](../F1Main/helper/README.md) for the stdin
command list, CC maps, and HID layouts.

## Notes and current limits

- HID input still arrives at 7-bit CC resolution in the script; the helper's
  12-bit knob/fader values are scaled to 0-127 for the existing map. Sending
  14-bit values to the script is a future improvement.
- The display is rendered numerically by the helper; letters and animation are
  not used yet, though the helper protocol supports `seg` and `glyph` commands.
- Keep SHIFT and BROWSE from being held together, since that hardware
  combination toggles the F1 between native and MIDI modes.
- The Controller Editor template and template tests remain for the MIDI
  fallback path, but the HID path does not read the template.
