# Session/Mixer device-control mode

Previously, selecting a Device Target made the Session/Mixer knobs and faders
drive that device, and leaving Session/Mixer reset device-control mode on
return. In live jam sessions that reset was a trap: choosing a layer cleared
the layer's device-control flag but kept the target active, so a quick Steps
edit silently turned filter knobs back into send knobs while the target pad
still showed active, and the first short press then unselected the still-active
target instead of re-engaging it. The behavior was also invisible on the
hardware, so nothing said whether the knobs controlled the lanes or the locked
device.

We decided to make a locked Device Target a stable jam setup:

- **Per-layer memory**: the Session and Mixer/Track layers each
  remember their own device-control engagement and active target. Choosing a
  layer in the SHIFT overlay restores exactly what was left instead of
  resetting to defaults. Deliberate exits (layer-pad toggle, target unselect)
  update the stored state rather than discarding it. Layer entries, bank
  selections, and mode toggles never erase the shared Device/Sequencer target
  redirection; only an explicit target unselect or a slot clear does. The
  targets and both layer memories persist across Live restarts by name
  identity (ADR 0005).
- **Layer-pad toggle**: pressing the current layer's pad in the SHIFT overlay
  is a symmetric toggle: engaged to default, default to engaged. Engaging
  requires a stored active target; without one the press shows the current
  layer info as before. Target pads keep their assign/select/unselect/
  2-second-clear semantics; in Session and Mixer/Track, unselecting the
  active target also drops device-control mode, so the knobs return to the
  layer's lane controls and the lamp goes off (in Device/Keys/Steps control
  returns to the current Live device, as before).
- **Control split while engaged**: plain knobs K1-K4 drive the active
  target/current device parameter bank positions 1-4; faders F1-F4 stay lane
  volume; holding BROWSE plus a knob gives the knob's default lane job
  (Session: lane send to the active Send Slot; Mixer/Track: lane pan).
  The BROWSE+knob ride is forgiving: it also works in default mode, so a
  wrong mode guess never blocks a live send or pan move (the plain knob
  already does the same job there, so no new meaning is added). SIZE
  keeps cycling Send Slots in Session (default and device-control mode);
  Mixer/Track SIZE stays reserved. Banks are effectively 4-wide in
  device-control mode (fader positions 5-8 are unreachable there); the Device
  layer keeps its full 8-parameter K/F mapping. BROWSE+fader and other
  undefined modifier combos stay safe no-ops; their status is best-effort
  because it rides the 40 ms control-status floor.
- **Mode visibility**: in Session and Mixer/Track the BROWSE LED is the mode
  lamp — bright while that layer's device-control mode is engaged and off
  otherwise, with the existing active-modifier bright-while-held rendering
  still applying. While SHIFT is held, overlay layer pads render the mode:
  bright white for the engaged current layer, dim white for other engaged
  layers, the solid layer colour for a current layer in default mode, and
  dim layer colours elsewhere — so both the mode about to be restored and
  the current layer are readable at the moment of layer choice.
- **Deferred in-layer target switching**: no in-layer fast target-switching
  gesture is added yet; TYPE+encoder is the reserved candidate if rehearsal
  shows overlay switching is too slow.

## Considered Options

- **Reset on leaving Session/Mixer (previous behavior)**: rejected — knob
  meaning changed silently while the target still appeared active, and
  re-engaging took two presses.
- **One shared device-control mode for both layers**: rejected — the two
  layers have different default knob jobs (send vs pan), so a shared state
  would make the knobs unpredictable when switching layers.
- **Dedicated mode button or gesture**: rejected — the layer-pad toggle and
  BROWSE lamp reuse the existing SHIFT overlay and button feedback without
  spending another combo; BROWSE tap stays inert in Session/Mixer.
- **In-layer target cycling now (TYPE+encoder)**: deferred — the locked-target
  workflow is unproven in rehearsal, and no surface combo should grow before
  it is shown to be too slow.

## Consequences

- The documented "leaving Session/Mixer resets device-control mode" behavior
  is superseded; README, setup, glossary, current features, and verification
  checklist describe the per-layer memory, toggle, split, and lamp instead.
- Unchanged behaviors: SIZE send-slot cycling in Session (default and
  device-control mode), BROWSE+pad scene launch, CAPTURE/REVERSE pad
  modifiers, target-pad semantics, Sequencer and Device layer target
  redirection, and stale-target cleanup.
- Changed behaviors: BROWSE+fader is now a safe no-op with status in
  Mixer/Track too (Session was already a no-op; previously Mixer/Track
  BROWSE+fader moved lane volume). Value-scaling takeover re-seeds when
  entering Session/Mixer or switching device-control mode so restored mode
  never jumps a parameter or lane value on first touch; Device/Sequencer
  takeover behavior is unchanged.
- The lamp and overlay pad indication ride the existing feedback render paths
  with dirty-only writes; no new high-rate feedback is introduced.
- Keys/Steps interaction is untouched (ADR 0003 freeze), and no memory or
  target lock is persisted to disk.
