# Creating and Importing the F1 Controller Editor Template

This note records the working procedure and pitfalls for the Traktor Kontrol F1
Controller Editor template used by `F1Main`. Other agents should read this
before modifying or regenerating the template.

## Canonical files

- **Committed template file**: `templates/F1Main_Sequencer.nckf1`
- **Validator test**: `tests/test_controller_template.py`
- **Device mapping reference**: `docs/setup.md` section 7.7,
  `docs/current-features.md` section 7

The committed `.nckf1` is a single-template file that imports into Controller
Editor with **Templates → Edit → Open…**. It has the physical pages swapped so
F1 starts on session controls:

| Controller Editor page | Startup | Script context | CC map |
|---|---|---|---|
| Basic | Yes | Session (internal "Shift page") | K 44–47, F 48–51, pads top-left→bottom-right 52–67, top buttons 68–74, S1–S4 75–78, encoder turn 79 / push 80, display 81 |
| Shift | Physical F1 SHIFT | Step/Select (internal "Basic page") | K 2–5, F 6–9, pads 32–35 / 28–31 / 24–27 / 20–23, top buttons 12–18, S1–S4 37–40, encoder push 41 / turn 42, display 43 |

All inputs are on MIDI channel 13 (zero-based 12). Every one of the 16 pads on
both pages must have all three LED entries (`...B`, `...H`, `...S`) configured
as Indexed mode, matching the factory Basic page:

```xml
<display type="0">
  <unit color-type="1" color-mode="3" color-on-index="2" color-off-index="1" />
</display>
```

`color-mode="3"` is **Indexed**. `color-mode="0"` is **Single**, which gives
the pad a fixed color and ignores script LED feedback — this was the cause of
"pads not updating / empty pads staying lit" bugs.

## File formats: `.ncs` vs `.nckf1`

Controller Editor uses two related XML formats:

1. **`.ncs` — controller configuration / working data**
   - Path: `~/Library/Application Support/Native Instruments/Controller Editor/`
   - Files seen for one F1: `TraktorKontrolF1.ncs` plus per-device
     `TraktorKontrolF1-1.ncs`, `-2.ncs`, `-3.ncs`.
   - Root contains configuration-only tags such as root `<wrapmode>` and
     `<current_index>`, and can contain several `<midi-map>` templates.
   - Controller Editor may overwrite these files on launch/connect/quit. Do
     not edit them while Controller Editor is running; back them up first.
   - `File → Open` in the menu bar is not the template import path.

2. **`.nckf1` — single trailer template file (import/export)**
   - Root is `<ni-controller-midi-map version="1">` containing **exactly one**
     `<midi-map name="F1Main_Sequencer" port="internal" type="TraktorKontrolF1">`
     and no configuration-only root tags.
   - Inside the map: `<shiftmode>1</shiftmode>`, `<controls/>`, and `<pages>`
     with `<current_index>0</current_index>` and two `<page>` elements
     (`Basic`, `Shift`).
   - Strip `wrapmode` and `version="1"` attributes from the source `.ncs`
     template and do not include `<wrapmode>`/`<current_index>` siblings at
     root. Match the factory format at
     `/Library/Application Support/Native Instruments/Controller Editor/Templates/FL Studio.nckf1`.
   - If a `.nckf1` is built incorrectly (for example by just copying a full
     `.ncs` or trimming only the list of templates), Controller Editor may
     import it as a **blank template row** with no name or mappings.

## Generating `templates/F1Main_Sequencer.nckf1` from a `.ncs`

If you need to regenerate the template from a working `.ncs`, take the
`F1Main_Sequencer` `<midi-map>`, remove the config-only root tags, remove the
map-level `<wrapmode>`, remove `version` attributes from child controls, and
write it as one map:

```python
import xml.etree.ElementTree as ET

source = ET.parse("/path/to/working/TraktorKontrolF1.ncs").getroot()
midi_map = next(
    m for m in source.findall("midi-map")
    if m.attrib.get("name") == "F1Main_Sequencer"
)
for child in list(midi_map):
    if child.tag == "wrapmode":
        midi_map.remove(child)
for element in midi_map.iter():
    if element is not midi_map:
        element.attrib.pop("version", None)
root = ET.Element("ni-controller-midi-map", {"version": "1"})
root.append(midi_map)
ET.ElementTree(root).write(
    "templates/F1Main_Sequencer.nckf1",
    encoding="UTF-8",
    xml_declaration=True,
)
```

Then run `python3.11 -m unittest tests.test_controller_template` to check the
name, both page maps, channel 12, pad LED CCs, and that all 48 pad LED units
per page are Indexed (`color-mode=3`).

## Importing into Controller Editor (the only reliable UI path)

1. Put the F1 in MIDI mode (`SHIFT + BROWSE`) and connect it. The **Connect**
   button in Controller Editor lights **orange** when the F1 is connected in
   MIDI mode.
2. Open **Templates** in the right Inspector.
3. Click the **Edit** dropdown under the template list → **Open…**.
   - Do **not** use top menu `File → Open` — that is a different operation.
   - The dialog accepts `.nckf1`; `.ncs` files may be hidden/not accepted.
4. Select `templates/F1Main_Sequencer.nckf1` (or a copy in Downloads).
   `F1Main_Sequencer` should be appended to the template list with its name
   visible. Click it to select/load it.
5. Verify in the editor:
   - Basic page shows knob `Filter1` = CC 44, pads 52–67, display 81.
   - Shift page shows knob `Filter1` = CC 2, pads 32–35/28–31/24–27/20–23,
     display 43.
   - Click a Shift pad (e.g. `PadA2`); Assign tab must show
     **Color Mode = Indexed**. Repeat for `PadA1`.
6. Keep Controller Editor open and connected and test F1 immediately:
   Basic page should control session clips, and F1 SHIFT should switch to the
   step/select page. If it works, quit Controller Editor normally so the
   template persists.

Deleting all old/blank templates first is safe and avoids selecting a stale
entry. If a template appears as a blank row, it is malformed — fix the
`.nckf1` structure rather than selecting it.

## Important hardware/software behavior learned the hard way

- **Controller Editor caches device state**: the F1 hardware keeps its last
  template/page state. Opening Controller Editor offline may show the file,
  but when it connects to the F1 it can read the old template back and
  overwrite the `.ncs` files. Loading the template via **Templates → Edit →
  Open** while the Connect button is orange and the F1 is in MIDI mode pushes
  the template to the hardware.
- **Active device file matters**: besides `TraktorKontrolF1.ncs`, Controller
  Editor uses per-device files `TraktorKontrolF1-1.ncs` etc. If editing files
  directly while Controller Editor is closed, patch/backup all of them and
  verify them. Never edit while Controller Editor is open; quit it first.
- **`.ncs` vs `.nckf1` extension matters** to the Open dialog and the import
  parser. Use a proper single-map `.nckf1` for Templates → Edit → Open.
- **All pad LEDs must be Indexed**: `Color Mode = Single` hard-codes a color
  and makes F1Main LED feedback appear ignored even when input CCs are
  correct. Check all 16 pads (48 LED units) on both pages, not just one pad.
- **Page names vs script contexts**: after the template page swap, the
  Controller Editor page named `Basic` carries the session CC map and is the
  hardware startup page; the page named `Shift` carries step/select CCs.
  `F1Main` detects contexts by incoming CC map, not by page name.
- **Startup preview**: `F1Main` activates the session context at script load
  and shows the native 4×4 session highlight/pad colors before any input event;
  the first step-page CC event switches to Basic step feedback while keeping
  the session highlight visible across page switches (the hardware sends no
  MIDI event when changing pages). The session highlight uses
  `ControlSurface._set_session_highlight` / `c_session.set_session_highlight`.

## Verification checklist for any template edit

- [ ] `tests/test_controller_template.py` passes.
- [ ] Template imports with name `F1Main_Sequencer` (not blank).
- [ ] Basic page CCs match session map 44–81; Shift page matches step map 2–43.
- [ ] Pad LEDs on both pages all Indexed (48 units each).
- [ ] With Controller Editor connected, loading the template while the F1 is in
      MIDI mode updates the hardware immediately.
- [ ] Test both pages on the F1 after touching several controls, then quit and
      reopen Controller Editor to confirm the template persists.
