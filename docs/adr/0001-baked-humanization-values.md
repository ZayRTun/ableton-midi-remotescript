# Baked humanization values

The F1 pads are not velocity sensitive, so every pad press and step placement
would otherwise write a fixed velocity. We decided to bake humanized velocity
values directly into the notes at write time (pad placement, S-preset
application, and Keys-mode note-ons), rather than use Live's
`velocity_deviation` note expression or an MPC-style playback-time velocity
scaling. Live 12 Lite on the test machine does not expose `velocity_deviation`
(it always reads 0.0), so expression-based humanization would silently do
nothing, and playback scaling does not survive clip export. Baked values work
everywhere, remain editable with the existing Velocity encoder, and manual
edits after placement are exact.

## Considered Options

- **Live `velocity_deviation` note expression**: re-randomizes on every
  playback pass, but unsupported on Live 12 Lite (the test machine) — rejected.
- **Per-track playback percentage (MPC 2500 "V%")**: does not alter stored
  notes; variation is lost on export — rejected.
- **Baked values (chosen)**: frozen into notes, so each loop pass replays
  identical values; accepted because the values stay editable and portable.
