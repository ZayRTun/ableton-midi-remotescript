import unittest

from F1Main.scale import FALLBACK_SCALE_DEFINITIONS, Scale, ScaleRole, scale_note_role


FALLBACK_ROLE_EXPECTATIONS = {
    "Major": {0: ScaleRole.ROOT, 4: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 11: ScaleRole.SEVENTH},
    "Minor": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 10: ScaleRole.SEVENTH},
    "Dorian": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 10: ScaleRole.SEVENTH},
    "Phrygian": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 10: ScaleRole.SEVENTH},
    "Lydian": {0: ScaleRole.ROOT, 4: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 11: ScaleRole.SEVENTH},
    "Mixolydian": {0: ScaleRole.ROOT, 4: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 10: ScaleRole.SEVENTH},
    "Locrian": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 6: ScaleRole.FIFTH, 10: ScaleRole.SEVENTH},
    "Harmonic Minor": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 11: ScaleRole.SEVENTH},
    "Melodic Minor": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 11: ScaleRole.SEVENTH},
    "Major Pentatonic": {0: ScaleRole.ROOT, 4: ScaleRole.THIRD, 7: ScaleRole.FIFTH},
    "Minor Pentatonic": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 10: ScaleRole.SEVENTH},
    "Minor Blues": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 7: ScaleRole.FIFTH, 10: ScaleRole.SEVENTH},
    "Whole Tone": {0: ScaleRole.ROOT, 4: ScaleRole.THIRD, 8: ScaleRole.FIFTH, 10: ScaleRole.SEVENTH},
    "Half-whole Dim.": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 6: ScaleRole.FIFTH, 9: ScaleRole.SEVENTH},
    "Whole-half Dim.": {0: ScaleRole.ROOT, 3: ScaleRole.THIRD, 6: ScaleRole.FIFTH, 9: ScaleRole.SEVENTH},
    "Chromatic": {
        0: ScaleRole.ROOT,
        3: ScaleRole.THIRD,
        4: ScaleRole.THIRD,
        7: ScaleRole.FIFTH,
        10: ScaleRole.SEVENTH,
        11: ScaleRole.SEVENTH,
    },
}


class ScaleRoleTests(unittest.TestCase):
    def test_all_fallback_scales_follow_the_verified_role_rule(self):
        by_name = {definition.name: definition for definition in FALLBACK_SCALE_DEFINITIONS}
        for name, expected in FALLBACK_ROLE_EXPECTATIONS.items():
            with self.subTest(scale=name):
                intervals = by_name[name].intervals
                actual = {}
                for offset in range(12):
                    role = scale_note_role(intervals, offset)
                    if role is not None:
                        actual[offset] = role
                self.assertEqual(actual, expected)

    def test_short_and_exotic_scales_highlight_only_present_roles(self):
        self.assertEqual(
            {0: ScaleRole.ROOT},
            {
                offset: scale_note_role((0, 2), offset)
                for offset in range(12)
                if scale_note_role((0, 2), offset) is not None
            },
        )
        self.assertEqual(
            {0: ScaleRole.ROOT, 7: ScaleRole.FIFTH},
            {
                offset: scale_note_role((0, 7), offset)
                for offset in range(12)
                if scale_note_role((0, 7), offset) is not None
            },
        )
        self.assertEqual(
            {0: ScaleRole.ROOT, 4: ScaleRole.THIRD},
            {
                offset: scale_note_role((0, 2, 4), offset)
                for offset in range(12)
                if scale_note_role((0, 2, 4), offset) is not None
            },
        )
        # Blues has both b5 (6) and P5 (7): only the perfect fifth is a chord tone.
        self.assertIsNone(scale_note_role((0, 3, 5, 6, 7, 10), 6))
        self.assertEqual(scale_note_role((0, 3, 5, 6, 7, 10), 7), ScaleRole.FIFTH)
        # Diminished-fifth fallback when no perfect fifth exists.
        self.assertEqual(scale_note_role((0, 3, 6), 6), ScaleRole.FIFTH)
        # Out-of-scale offsets never have a role.
        self.assertIsNone(scale_note_role((0, 4, 7), 2))

    def test_scale_role_for_pitch_uses_root_relative_offset(self):
        scale = Scale(root_note=2, intervals=(0, 2, 3, 5, 7, 8, 10))
        self.assertEqual(scale.role_for_pitch(62), ScaleRole.ROOT)
        self.assertEqual(scale.role_for_pitch(65), ScaleRole.THIRD)
        self.assertEqual(scale.role_for_pitch(69), ScaleRole.FIFTH)
        self.assertEqual(scale.role_for_pitch(72), ScaleRole.SEVENTH)
        self.assertIsNone(scale.role_for_pitch(63))


if __name__ == "__main__":
    unittest.main()
