# Kontrol F1 Remote Script

Terms for the Traktor Kontrol F1 controller workflow in Ableton Live.
The F1 runs the native HID script: one fixed control map, no Controller
Editor pages. The legacy V2 template terms (Basic page, Shift page,
Session mode, Track/Device mode) are history only.

## Controller Layers

**Session layer**:
The layer whose pads are the **Clip Grid** and whose knobs and faders mix the lanes: by default knobs control lane sends for the active **Send Slot** and faders control **Lane Volume**. In **Device-control mode**, knobs drive the active **Device Target**'s **Parameter Bank** positions 1-4, faders stay **Lane Volume**, and holding BROWSE returns the knobs to lane sends; the BROWSE LED is the mode lamp. The layer remembers its own device-control engagement and active target in-session.
_Avoid_: Session mode, Session page

**Mixer/Track layer**:
The layer whose pads are the **Track Controls** columns and whose knobs and faders mix the lanes: by default knobs control **Lane Pan** and faders control **Lane Volume**. In **Device-control mode**, knobs drive the active **Device Target**'s **Parameter Bank** positions 1-4, faders stay **Lane Volume**, and holding BROWSE returns the knobs to lane pan; the BROWSE LED is the mode lamp. The layer remembers its own device-control engagement and active target in-session. The hardware display shows "Mixer/Track".
_Avoid_: Mixer layer, Track/Device mode

**Device layer**:
The layer whose knobs and faders control the parameters of the **Device Selection** through **Parameter Banks**.
_Avoid_: Device Controls layer

**Sequencer layer**:
The layer hosting **Keys mode** and **Steps mode**.
_Avoid_: Keys page, Steps page

**SHIFT overlay**:
The layer menu shown while SHIFT is held: the top pad row selects the layer (its pads show each layer's **Device-control mode** engagement), the second row holds the four **Device Targets**, the bottom two rows select **Parameter Banks**, and S1-S4 select window tracks.
_Avoid_: session overlay, layer menu overlay

**Device-control mode**:
A per-layer mode of the Session and Mixer/Track layers in which the knobs drive the active **Device Target**'s **Parameter Bank** positions 1-4 instead of lane knobs, while faders stay **Lane Volume** and holding BROWSE restores the layer's default knob job (lane send in Session, lane pan in Mixer/Track). Selecting a target or bank in the **SHIFT overlay** engages it, and pressing the current layer's pad there toggles it on (when a target is active) or off. The BROWSE LED is bright while engaged, and overlay layer pads show which layers will restore it. Each layer remembers its own engagement and active target in-session only (reset on script reload).
_Avoid_: device mode, device controls mode, track-controls override

**Lane**:
One of the four vertical track columns of the Session window, aligned across the pads, knobs, faders, and stop buttons.

## Pad Layouts

**Clip Grid**:
The Session layer pad layout: sixteen pads as the four-by-four **Session Window** of clip slots.
_Avoid_: Clip Grid layer

**Track Controls**:
The Mixer/Track layer pad layout: four lane columns of Arm, Solo, **Track Activator**, and **Select Track** pads, bottom row to top.
_Avoid_: Track Controls layer

**Device Target**:
A locked track/device pair, captured from the current context device into a SHIFT overlay slot. While a target is the active one, the Sequencer and Device layer knobs and faders follow its device, and **Device-control mode** in Session and Mixer/Track drives its parameter banks.

## Session Window

**Session Window**:
The four-by-four viewport of regular track columns and scene rows shown by the Shift page.
_Avoid_: Session box, clip window

**Session Offset**:
The track and scene position of the top-left corner of the Session Window.

**Clip Pad**:
A pad in the Clip Grid layer that represents one Session clip slot.

**Clip Launch**:
Starting the clip in a clip slot from its beginning under Live's launch quantization. Pressing the same Clip Pad again launches that clip again from the beginning rather than stopping it.
_Avoid_: Clip toggle, clip stop

**Stop Track Clip**:
The S1–S4 action that stops the playing clip on the corresponding visible track lane.
_Avoid_: Mute track, stop all

**Stop All Clips**:
The Shift page action that stops every playing clip.
_Avoid_: Panic, stop transport

## Track State

**Track Activator**:
Live's per-track on/off control; the Track Controls pad that enables or disables a track's output.
_Avoid_: Mute, activate

**Select Track**:
The Track Controls pad that selects its lane's track in Live and makes it the current selected track.

## Mixer

**Send Slot**:
One send bus of Live's return tracks selected in the Session layer for K1-K4 to control on the visible lane tracks.

**Lane Pan**:
The panning position of a lane's visible track, controlled by that lane's knob in the Mixer/Track layer.
_Avoid_: Pan knob

**Lane Volume**:
The volume of a lane's visible track, controlled by that lane's fader.
_Avoid_: Track gain

## Devices

**Parameter Bank**:
A group of up to eight device parameters controlled by the layer knobs and faders.
_Avoid_: Parameter page

**Device Selection**:
The active device in the Device layer, which follows Live's selected track and blue-hand device.

## View

**Clip/Device View**:
Live's bottom detail view, toggled by the TYPE button between Clip View and Device View.
_Avoid_: Detail panel

## Display

**Idle Beat Readout**:
The global display idle value after 5.0 s without controller input while the
song transport is playing: the current song beat as a single right digit 1-4
(left digit off, `" 1"`-`" 4"`). It appears in every layer and mode when idle,
and any controller input, transport stop, display transient, error latch, or
held control returns or keeps normal feedback.
_Avoid_: beat counter, idle metronome

## Sequencer Modes

**Keys mode**:
The sequencer mode where the sixteen pads play the current selection's notes, used for live playing, auditioning, and recording.
_Avoid_: Select mode, keys page

**Notes layer**:
The **Keys mode** pad layer, for melodic tracks, where each pad picks a single scale note.
_Avoid_: note picker

**Chords layer**:
The **Keys mode** pad layer, for melodic tracks, where each pad picks a chord built from the active **Chord Formula** rooted at a scale degree.
_Avoid_: chord mode, chord picker

**Chord Set**:
The collection of **Chord Formulas** offered on the **Chords layer**: either the scale-derived formulas of the active scale or the **Dub Chord Set**.
_Avoid_: chord bank, chord mode

**Chord Formula**:
A chord shape defined as offsets above its root; the active formula sets the notes each **Chords layer** pad plays.
_Avoid_: chord type

**Chord Inversion**:
A rearrangement of a chord that places a note other than the root at the bottom by moving the lowest note or notes up an octave.

**Dub Chord Set**:
The eleven fixed-semitone chord shapes of the TS Dub Techno workbook — Minor Triad, Power Chord, Sus2, Sus4, Minor 7th, Add9, Minor 9th, Major 7th, Quartal, Cluster, Diminished — offered on the **Chords layer** only on the Chromatic scale, with the chord root freely selectable from the pads.
_Avoid_: dub chords, dub bank

**Interval Guidance**:
The Chromatic **Chords layer** colouring and pad-press wording that identify each chord root pad by its semitone interval family from the key root (root, third, fourth, fifth, sixth, seventh) and name the interval when the **Dub Chord Set** is on.
_Avoid_: interval colours, degree guide

**Rootless**:
A **Chords layer** voicing toggle that removes the chord root from the notes the pad plays.
_Avoid_: no-root

**Octave Spread**:
A **Chords layer** voicing toggle that raises a chord's third by one octave, or its first note above the root when the chord has no third.
_Avoid_: spread

**Scale/Key overlay**:
The overlay opened from melodic **Keys mode** for choosing the active root, scale, and chord set.

**Steps mode**:
The sequencer mode where the sixteen pads represent the steps of the target clip's loop.
_Avoid_: step mode, sequencer mode

## Humanization

**Velocity Variation**:
The per-note random offset around a note's base velocity, scaled relative to that base so quiet notes vary less than accents.
_Avoid_: velocity deviation, humanize amount

**Strum**:
The low-to-high time stagger applied to the notes of a **Chords layer** selection.
_Avoid_: arpeggiation, chord spread

**Voicing Tilt**:
The emphasis of a chord's top note (positive) or its root pitch (negative), applied by lowering the other notes of the voicing rather than raising the target note.
_Avoid_: velocity curve, chord boost

## Configuration

**Settings Menu**:
The flat, encoder-driven menu of script settings, opened by holding BROWSE.
_Avoid_: setup menu, settings overlay

## Safety

**Panic gesture**:
Holding `TYPE` and pressing `ENCODER_PUSH` releases all held inputs and notes immediately, cancels pending **Strum** notes, and reports `F1: Panic — released held controls`.
_Avoid_: panic button, stop all
