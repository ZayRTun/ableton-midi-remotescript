"""Humanization engine seam tests for F1HidMain (tickets 37 and 39).

The engine is pure: settings values and note data plus an injected random
generator in; final velocities out. These tests assert the Velocity Variation
model at that seam: relative scaling of the offset range to the base velocity,
the symmetric discrete triangular distribution, the minimum +/-1 range for low
bases at any VEL above zero, MIDI velocity clamping to 1-127, exact
base-velocity identity with no RNG draws when VEL is 0, seeded repeatability,
and module purity (no Live/bridge/surface dependencies). Voicing Tilt tests
assert deterministic target selection (top note for positive tilt, true root
pitch through inversions and octave-doubled roots for negative tilt), unison
and single-note bypass, lowering without raising, and tilt-before-variation
composition.
"""

import ast
import inspect
import random
import unittest

from F1HidMain import humanization
from F1HidMain.humanization import (
    ChordVoicing,
    HumanizationEngine,
    max_velocity_offset,
    tilt_base_velocities,
)
from tests.fakes.humanization import NoDrawRng, ScriptedRng


class VelocityVariationOffsetRangeTests(unittest.TestCase):
    def test_max_offset_scales_relative_to_base_and_has_minimum_one(self):
        # Default VEL 8: 8% of base, rounded, with a +/-1 floor.
        self.assertEqual(max_velocity_offset(5, 8), 1)
        self.assertEqual(max_velocity_offset(12, 8), 1)
        self.assertEqual(max_velocity_offset(32, 8), 3)
        self.assertEqual(max_velocity_offset(64, 8), 5)
        self.assertEqual(max_velocity_offset(96, 8), 8)
        self.assertEqual(max_velocity_offset(100, 8), 8)
        self.assertEqual(max_velocity_offset(127, 8), 10)

    def test_low_base_velocity_keeps_minimum_one_for_every_nonzero_vel(self):
        for variation in range(1, 16):
            self.assertEqual(max_velocity_offset(1, variation), 1)
            self.assertEqual(max_velocity_offset(5, variation), 1)
        self.assertGreaterEqual(max_velocity_offset(100, 1), 1)
        self.assertEqual(max_velocity_offset(100, 15), 15)

    def test_zero_velocity_variation_has_no_offset_range(self):
        self.assertEqual(max_velocity_offset(100, 0), 0)
        self.assertEqual(max_velocity_offset(127, 0), 0)


class TriangularDistributionTests(unittest.TestCase):
    def test_offset_is_symmetric_discrete_triangular_centered_on_zero(self):
        # Base 50 at VEL 8 gives max offset 4. Feeding every ordered pair of
        # uniform draws 0..4 has P(offset=k) = (5 - |k|) / 25.
        draws = []
        for low in range(5):
            for high in range(5):
                draws.extend((low, high))
        rng = ScriptedRng(draws)
        engine = HumanizationEngine(rng)

        counts = {}
        for _ in range(25):
            offset = engine.velocity_offset(50, 8)
            counts[offset] = counts.get(offset, 0) + 1

        self.assertEqual(
            counts,
            {0: 5, 1: 4, 2: 3, 3: 2, 4: 1, -1: 4, -2: 3, -3: 2, -4: 1},
        )
        self.assertEqual(rng.calls, 50)

    def test_low_bases_vary_less_than_high_bases(self):
        low_engine = HumanizationEngine(random.Random(1234))
        high_engine = HumanizationEngine(random.Random(1234))
        low_offsets = [
            low_engine.velocity_offset(32, 8) for _ in range(2000)
        ]
        high_offsets = [
            high_engine.velocity_offset(127, 8) for _ in range(2000)
        ]

        self.assertLessEqual(max(abs(value) for value in low_offsets), 3)
        self.assertLessEqual(max(abs(value) for value in high_offsets), 10)
        self.assertGreater(
            max(abs(value) for value in high_offsets),
            max(abs(value) for value in low_offsets),
        )
        low_spread = sum(abs(value) for value in low_offsets) / len(
            low_offsets
        )
        high_spread = sum(abs(value) for value in high_offsets) / len(
            high_offsets
        )
        self.assertGreater(high_spread, low_spread)

    def test_minimum_offset_range_produces_plus_and_minus_one(self):
        rng = ScriptedRng([1, 0, 0, 1, 1, 1])
        engine = HumanizationEngine(rng)
        offsets = [engine.velocity_offset(5, 1) for _ in range(3)]
        self.assertEqual(offsets, [1, -1, 0])


class FinalVelocityTests(unittest.TestCase):
    def test_final_velocity_adds_offset_to_base(self):
        engine = HumanizationEngine(ScriptedRng([7, 2, 0, 4]))
        self.assertEqual(engine.final_velocity(100, 8), 105)
        self.assertEqual(engine.final_velocity(100, 8), 96)

    def test_final_velocity_clamps_to_midi_bounds(self):
        engine = HumanizationEngine(ScriptedRng([0, 1, 19, 0]))
        self.assertEqual(engine.final_velocity(1, 15), 1)
        self.assertEqual(engine.final_velocity(127, 15), 127)

        low_base = HumanizationEngine(ScriptedRng([0, 1]))
        self.assertEqual(low_base.final_velocity(2, 15), 1)
        high_base = HumanizationEngine(ScriptedRng([19, 0]))
        self.assertEqual(high_base.final_velocity(126, 15), 127)

    def test_zero_velocity_variation_is_exact_identity_without_draws(self):
        rng = NoDrawRng()
        engine = HumanizationEngine(rng)

        self.assertEqual(engine.final_velocity(32, 0), 32)
        self.assertEqual(engine.final_velocity(100, 0), 100)
        self.assertEqual(engine.final_velocity(127, 0), 127)
        self.assertEqual(
            engine.final_velocities((32, 64, 96, 100, 127), 0),
            (32, 64, 96, 100, 127),
        )
        self.assertEqual(rng.calls, 0)

    def test_final_velocities_draws_independently_per_note(self):
        engine = HumanizationEngine(
            ScriptedRng([7, 2, 4, 3, 6, 4])
        )
        self.assertEqual(
            engine.final_velocities((100, 100, 100), 8),
            (105, 101, 102),
        )

    def test_final_velocities_stays_within_bounds_for_any_seed(self):
        engine = HumanizationEngine(random.Random(2024))
        bases = (1, 2, 5, 32, 64, 96, 125, 126, 127)
        for _ in range(200):
            for velocity in engine.final_velocities(bases, 15):
                self.assertGreaterEqual(velocity, 1)
                self.assertLessEqual(velocity, 127)

    def test_seeded_rng_repeats_identical_velocities(self):
        bases = (32, 64, 96, 127)
        first = HumanizationEngine(random.Random(555)).final_velocities(
            bases, 8
        )
        second = HumanizationEngine(random.Random(555)).final_velocities(
            bases, 8
        )
        self.assertEqual(first, second)
        self.assertNotEqual(first, bases)


class VoicingTiltShapingTests(unittest.TestCase):
    def test_positive_tilt_keeps_top_note_and_lowers_others(self):
        self.assertEqual(
            tilt_base_velocities((60, 64, 67), (100, 100, 100), 6),
            (94, 94, 100),
        )
        # The highest pitch selects the target even when the voicing is
        # inverted and the root is raised to the top.
        self.assertEqual(
            tilt_base_velocities((64, 67, 72), (100, 100, 100), 6),
            (94, 94, 100),
        )

    def test_positive_tilt_lowers_and_clamps_at_one_without_raising(self):
        self.assertEqual(
            tilt_base_velocities((60, 64, 67), (5, 3, 100), 12),
            (1, 1, 100),
        )
        # Tied highest notes all keep base; lowered notes never drop below 1
        # and no note is ever raised above its base.
        self.assertEqual(
            tilt_base_velocities((60, 72, 72), (1, 2, 100), 12),
            (1, 2, 100),
        )

    def test_negative_tilt_keeps_root_pitch_and_lowers_others(self):
        self.assertEqual(
            tilt_base_velocities(
                (60, 64, 67), (100, 100, 100), -6, root_pitch=60
            ),
            (100, 94, 94),
        )
        # When no note carries the root pitch class, every note is lowered.
        self.assertEqual(
            tilt_base_velocities(
                (64, 67), (100, 100), -6, root_pitch=60
            ),
            (94, 94),
        )

    def test_negative_tilt_tracks_true_root_through_inversions(self):
        # First inversion C major: (64, 67, 72); root 60 is raised to 72.
        self.assertEqual(
            tilt_base_velocities(
                (64, 67, 72), (100, 100, 100), -6, root_pitch=60
            ),
            (94, 94, 100),
        )
        # Second inversion: root 72 sits between 67 and 76.
        self.assertEqual(
            tilt_base_velocities(
                (67, 72, 76), (100, 100, 100), -6, root_pitch=60
            ),
            (94, 100, 94),
        )

    def test_negative_tilt_emphasizes_octave_doubled_roots_together(self):
        # Octave formula: root 60 plus root+octave 72 both carry root pitch.
        self.assertEqual(
            tilt_base_velocities(
                (60, 72), (100, 100), -6, root_pitch=60
            ),
            (100, 100),
        )
        # With another chord tone, both root pitches stay while it lowers.
        self.assertEqual(
            tilt_base_velocities(
                (60, 64, 72), (100, 100, 100), -6, root_pitch=60
            ),
            (100, 94, 100),
        )

    def test_negative_tilt_clamps_lowered_notes_at_one_without_raising(self):
        self.assertEqual(
            tilt_base_velocities(
                (64, 67, 72), (1, 2, 3), -12, root_pitch=60
            ),
            (1, 1, 3),
        )

    def test_single_note_and_unison_selections_skip_tilt(self):
        self.assertEqual(
            tilt_base_velocities((60,), (100,), 6, root_pitch=60), (100,)
        )
        self.assertEqual(
            tilt_base_velocities((60,), (100,), -6, root_pitch=60), (100,)
        )
        # Unison: every note has the same pitch, so tilt skips entirely.
        self.assertEqual(
            tilt_base_velocities((64, 64), (100, 80), 6), (100, 80)
        )
        self.assertEqual(
            tilt_base_velocities(
                (64, 64), (100, 80), -6, root_pitch=64
            ),
            (100, 80),
        )

    def test_zero_tilt_disables_shaping(self):
        self.assertEqual(
            tilt_base_velocities(
                (60, 64, 67), (100, 80, 64), 0, root_pitch=60
            ),
            (100, 80, 64),
        )
        self.assertEqual(
            tilt_base_velocities(
                (64, 67, 72), (100, 80, 64), 0, root_pitch=60
            ),
            (100, 80, 64),
        )

    def test_negative_tilt_without_root_pitch_skips_shaping(self):
        self.assertEqual(
            tilt_base_velocities((60, 64, 67), (100, 100, 100), -6),
            (100, 100, 100),
        )

    def test_tilt_never_raises_any_note_above_its_base_velocity(self):
        cases = (
            ((60, 64, 67), (1, 2, 100), 12, None),
            ((67, 72, 76), (1, 2, 3), -12, 60),
            ((60, 64, 67), (100, 80, 64), 6, None),
            ((64, 67, 72), (100, 80, 64), -6, 60),
        )
        for notes, bases, tilt, root_pitch in cases:
            shaped = tilt_base_velocities(
                notes, bases, tilt, root_pitch=root_pitch
            )
            for base, velocity in zip(bases, shaped):
                self.assertLessEqual(velocity, base)


class VoicingTiltCompositionTests(unittest.TestCase):
    def test_tilt_shapes_bases_before_velocity_variation_draws(self):
        # Tilt +12 shapes bases (5, 100) to (1, 100) before the VEL 8 draws.
        # Note 60 draws +1 around its shaped base 1 -> 2; variation first
        # would draw +1 around base 5 -> 6 then tilt it down to 1.
        engine = HumanizationEngine(ScriptedRng([1, 0, 3, 2]))
        self.assertEqual(
            engine.final_chord_velocities(
                ChordVoicing((60, 67), (5, 100)), 8, 12
            ),
            (2, 101),
        )

    def test_tilt_before_variation_order_with_fixed_seed(self):
        # Same boundary case with seeded RNG: shaped base 1 draws +1 -> 2;
        # variation-first would clamp the lowered note to 1.
        engine = HumanizationEngine(random.Random(2024))
        self.assertEqual(
            engine.final_chord_velocities(
                ChordVoicing((60, 67), (5, 100)), 8, 12
            ),
            (2, 101),
        )

    def test_velocity_variation_zero_still_applies_tilt_without_draws(self):
        rng = NoDrawRng()
        engine = HumanizationEngine(rng)
        self.assertEqual(
            engine.final_chord_velocities(
                ChordVoicing((60, 64, 67), (100, 100, 100)), 0, 6
            ),
            (94, 94, 100),
        )
        self.assertEqual(
            engine.final_chord_velocities(
                ChordVoicing(
                    (64, 67, 72), (100, 100, 100), root_pitch=60
                ),
                0,
                -6,
            ),
            (94, 94, 100),
        )
        self.assertEqual(rng.calls, 0)

    def test_zero_tilt_matches_plain_velocity_variation_for_same_seed(self):
        notes = (60, 64, 67)
        bases = (100, 100, 100)
        tilted = HumanizationEngine(random.Random(2024))
        plain = HumanizationEngine(random.Random(2024))
        result = tilted.final_chord_velocities(
            ChordVoicing(notes, bases), 8, 0
        )
        self.assertEqual(result, (105, 101, 102))
        self.assertEqual(result, plain.final_velocities(bases, 8))


class EnginePurityTests(unittest.TestCase):
    def test_engine_module_has_no_live_bridge_or_surface_imports(self):
        tree = ast.parse(inspect.getsource(humanization))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                imported.add(module.split(".")[0])
        self.assertLessEqual(imported, {"random"})


class StrumScheduleTests(unittest.TestCase):
    def test_strum_delays_start_at_zero_and_step_by_ms(self):
        self.assertEqual(
            humanization.strum_delays_seconds(0, 12), ()
        )
        self.assertEqual(
            humanization.strum_delays_seconds(1, 12), (0.0,)
        )
        default = humanization.strum_delays_seconds(4, 12)
        self.assertEqual(len(default), 4)
        for actual, expected in zip(
            default, (0.0, 0.012, 0.024, 0.036)
        ):
            self.assertAlmostEqual(actual, expected)
        custom = humanization.strum_delays_seconds(3, 5)
        for actual, expected in zip(custom, (0.0, 0.005, 0.010)):
            self.assertAlmostEqual(actual, expected)

    def test_strum_delays_zero_ms_are_all_zero_and_negative_clamps(self):
        self.assertEqual(
            humanization.strum_delays_seconds(3, 0), (0.0, 0.0, 0.0)
        )
        self.assertEqual(
            humanization.strum_delays_seconds(2, -10), (0.0, 0.0)
        )
        self.assertEqual(
            humanization.strum_delays_seconds(-3, 12), ()
        )

    def test_strum_schedule_orders_notes_low_to_high(self):
        schedule = humanization.strum_schedule((67, 60, 64), 12)
        self.assertEqual(
            tuple(note for note, _delay in schedule), (60, 64, 67)
        )
        for (_note, delay), expected in zip(
            schedule, (0.0, 0.012, 0.024)
        ):
            self.assertAlmostEqual(delay, expected)

    def test_strum_schedule_zero_ms_and_single_note_have_zero_delay(self):
        self.assertEqual(
            humanization.strum_schedule((67, 60, 64), 0),
            ((60, 0.0), (64, 0.0), (67, 0.0)),
        )
        self.assertEqual(
            humanization.strum_schedule((60,), 25),
            ((60, 0.0),),
        )
        self.assertEqual(humanization.strum_schedule((), 12), ())


class StepStrumOffsetTests(unittest.TestCase):
    def test_offsets_are_low_to_high_milliseconds_at_tempo(self):
        offsets = humanization.step_strum_offsets(
            (60, 64, 67), 12, 120.0, 0.25
        )
        self.assertEqual(len(offsets), 3)
        self.assertAlmostEqual(offsets[0], 0.0)
        self.assertAlmostEqual(offsets[1], 0.024)
        self.assertAlmostEqual(offsets[2], 0.048)
        # 12 ms at 90 BPM is fewer beats than at 120 BPM.
        slow = humanization.step_strum_offsets(
            (60, 64, 67), 12, 90.0, 0.25
        )
        self.assertAlmostEqual(slow[1], 0.018)
        self.assertAlmostEqual(slow[2], 0.036)

    def test_offsets_preserve_input_order_and_group_unisons(self):
        offsets = humanization.step_strum_offsets(
            (67, 60, 64, 60), 12, 120.0, 0.25
        )
        self.assertAlmostEqual(offsets[0], 0.048)
        self.assertAlmostEqual(offsets[1], 0.0)
        self.assertAlmostEqual(offsets[2], 0.024)
        self.assertAlmostEqual(offsets[3], 0.0)

    def test_offsets_clamp_total_spread_inside_step_cell(self):
        # 25 ms per note at 360 BPM would span 0.30 beats for a triad;
        # the cap keeps it at 75% of the 0.25-beat step.
        offsets = humanization.step_strum_offsets(
            (60, 64, 67), 25, 360.0, 0.25
        )
        self.assertAlmostEqual(offsets[0], 0.0)
        self.assertAlmostEqual(offsets[1], 0.09375)
        self.assertAlmostEqual(offsets[2], 0.1875)
        self.assertLess(offsets[-1], 0.25)

    def test_zero_strum_single_and_unison_are_zero(self):
        self.assertEqual(
            humanization.step_strum_offsets((60, 64, 67), 0, 120.0, 0.25),
            (0.0, 0.0, 0.0),
        )
        self.assertEqual(
            humanization.step_strum_offsets((60,), 25, 120.0, 0.25),
            (0.0,),
        )
        self.assertEqual(
            humanization.step_strum_offsets((60, 60), 25, 120.0, 0.25),
            (0.0, 0.0),
        )


if __name__ == "__main__":
    unittest.main()
