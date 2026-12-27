# Kontrol F1 Remote Script

Terms for the Traktor Kontrol F1 controller workflow in Ableton Live.

## Controller Pages

**Basic page**:
The Controller Editor page shown when the F1 starts; in the current template it hosts the Session Window, clip launching, track controls, and the device/mixer layers.
_Avoid_: Page 1, main page

**Shift page**:
The Controller Editor page toggled by the F1 SHIFT button; in the current template it hosts Keys, Steps, scale/overlay, and step sequencer controls.
_Avoid_: Session page, page 2

## Shift Page Modes

**Session mode**:
The paired Shift page mode with Clip Grid pads and Mixer knobs/faders.

**Track/Device mode**:
The paired Shift page mode with Track Controls pads and Device Controls knobs/faders.

**Clip Grid layer**:
The Shift page pad layer where the sixteen pads represent the four-by-four Session Window of clip slots.

**Track Controls layer**:
The Shift page pad layer where each column represents a visible track and its pads control track state and selection.

**Device Controls layer**:
The Shift page knob/fader layer where the controls operate on parameters of a device on the selected track.

**Mixer layer**:
The Shift page knob/fader layer where the faders control visible track volumes, the knobs control a selected send, and the S buttons with the encoder control lane pan.
_Avoid_: Mixer mode

**Lane**:
One of the four vertical track columns shown by the Shift page, aligned across the pads, knobs, faders, and stop buttons.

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

## Track Controls

**Track Activator**:
Live's per-track on/off control; the Track Controls pad that enables or disables a track's output.
_Avoid_: Mute, activate

**Select Track**:
The Track Controls pad that selects its lane's track in Live and makes it the current selected track.

## Mixer

**Send Slot**:
One send bus of Live's return tracks selected in the Mixer layer for K1–K4 to control on the visible lane tracks.

**Lane Pan**:
The panning position of a lane's visible track, adjusted by holding that lane's S button and turning the encoder.
_Avoid_: Pan knob

**Lane Volume**:
The volume of a lane's visible track, controlled by that lane's fader.
_Avoid_: Track gain

## Devices

**Parameter Bank**:
A group of up to eight device parameters controlled by the Shift page knobs and faders.
_Avoid_: Parameter page

**Device Selection**:
The active device in the Device Controls layer, which follows Live's selected track and blue-hand device.

## View

**Clip/Device View**:
Live's bottom detail view, toggled on the Shift page by the REVERSE button between Clip View and Device View.
_Avoid_: Detail panel

## Sequencer Modes

**Keys mode**:
The sequencer mode where the sixteen pads play the current selection's notes, used for live playing, auditioning, and recording.
_Avoid_: Select mode, keys page

**Notes layer**:
The **Keys mode** pad layer, for melodic tracks, where each pad picks a single scale note.
_Avoid_: note picker

**Chords layer**:
The **Keys mode** pad layer, for melodic tracks, where each pad picks a diatonic chord.
_Avoid_: chord mode, chord picker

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
