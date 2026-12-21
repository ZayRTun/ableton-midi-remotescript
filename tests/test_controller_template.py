import os
import unittest
import xml.etree.ElementTree as ET


TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "templates",
    "F1Main_Sequencer.nckf1",
)


def _expected_session_map():
    expected = {
        "7Segment": "81",
        "Browse": "74",
        "Capture": "70",
        "DialPush": "80",
        "DialTurn": "79",
        "Filter1": "44",
        "Filter2": "45",
        "Filter3": "46",
        "Filter4": "47",
        "Volume1": "48",
        "Volume2": "49",
        "Volume3": "50",
        "Volume4": "51",
        "Sync": "68",
        "Quant": "69",
        "Reverse": "71",
        "Type": "72",
        "Size": "73",
        "Mute1": "75",
        "Mute2": "76",
        "Mute3": "77",
        "Mute4": "78",
    }
    for row_index, row in enumerate("ABCD"):
        for col in range(1, 5):
            expected["Pad%s%d" % (row, col)] = str(
                52 + row_index * 4 + col - 1
            )
    return expected


def _expected_step_map():
    expected = {
        "7Segment": "43",
        "Browse": "18",
        "Capture": "14",
        "DialPush": "41",
        "DialTurn": "42",
        "Filter1": "2",
        "Filter2": "3",
        "Filter3": "4",
        "Filter4": "5",
        "Volume1": "6",
        "Volume2": "7",
        "Volume3": "8",
        "Volume4": "9",
        "Sync": "12",
        "Quant": "13",
        "Reverse": "15",
        "Type": "16",
        "Size": "17",
        "Mute1": "37",
        "Mute2": "38",
        "Mute3": "39",
        "Mute4": "40",
    }
    step_pad_ccs = [
        32, 33, 34, 35,
        28, 29, 30, 31,
        24, 25, 26, 27,
        20, 21, 22, 23,
    ]
    index = 0
    for row in "ABCD":
        for col in range(1, 5):
            expected["Pad%s%d" % (row, col)] = str(step_pad_ccs[index])
            index += 1
    return expected


class ControllerEditorTemplateTests(unittest.TestCase):
    def _load(self):
        self.assertTrue(os.path.exists(TEMPLATE_PATH))
        root = ET.parse(TEMPLATE_PATH).getroot()
        return root

    def test_template_file_is_single_named_f1_map_importable_format(self):
        root = self._load()
        self.assertEqual(root.tag, "ni-controller-midi-map")
        self.assertEqual(
            [child.tag for child in root], ["midi-map"]
        )
        maps = root.findall("midi-map")
        self.assertEqual(len(maps), 1)
        midi_map = maps[0]
        self.assertEqual(midi_map.attrib.get("name"), "F1Main_Sequencer")
        self.assertEqual(midi_map.attrib.get("port"), "internal")
        self.assertEqual(midi_map.attrib.get("type"), "TraktorKontrolF1")
        # Configuration-only tags must not be present in a .nckf1 template.
        self.assertIsNone(root.find("wrapmode"))
        self.assertIsNone(root.find("current_index"))
        self.assertIsNone(midi_map.find("wrapmode"))
        pages = midi_map.find("pages")
        self.assertEqual(
            [page.attrib.get("name") for page in pages.findall("page")],
            ["Basic", "Shift"],
        )

    def test_basic_page_is_session_map_and_shift_page_is_step_map(self):
        root = self._load()
        pages = root.find("midi-map/pages")
        by_name = {
            page.attrib.get("name"): page
            for page in pages.findall("page")
        }
        for page_name, expected in (
            ("Basic", _expected_session_map()),
            ("Shift", _expected_step_map()),
        ):
            page = by_name[page_name]
            controls = {}
            for element in page:
                if element.tag == "led":
                    continue
                controls[element.attrib.get("id")] = element.findtext(
                    "controller"
                )
            self.assertEqual(controls, expected, page_name)
            # All input controls use channel 13 (zero-based 12).
            for element in page:
                if element.tag == "led":
                    continue
                self.assertEqual(element.findtext("channel"), "12")
            # Every pad LED uses the corresponding pad CC on all three
            # component entries and is configured as Indexed mode.
            pad_modes = {}
            pad_units = 0
            for element in page.findall("led"):
                cid = element.attrib.get("id", "")
                if not cid.startswith("Pad"):
                    continue
                base_id = cid[:5]
                self.assertEqual(
                    element.findtext("controller"), expected[base_id]
                )
                unit = element.find("display/unit")
                self.assertIsNotNone(unit, cid)
                self.assertEqual(unit.attrib.get("color-type"), "1")
                self.assertEqual(
                    unit.attrib.get("color-mode"), "3", cid
                )
                self.assertEqual(
                    unit.attrib.get("color-on-index"), "2", cid
                )
                self.assertEqual(
                    unit.attrib.get("color-off-index"), "1", cid
                )
                mode = unit.attrib.get("color-mode")
                pad_modes[mode] = pad_modes.get(mode, 0) + 1
                pad_units += 1
            self.assertEqual(pad_units, 48, page_name)
            self.assertEqual(pad_modes, {"3": 48}, page_name)


if __name__ == "__main__":
    unittest.main()
