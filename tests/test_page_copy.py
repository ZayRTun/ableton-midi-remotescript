import unittest

from F1Main.controller import (
    COPY_EMPTY_SOURCE_MESSAGE,
    COPY_FAILED_MESSAGE,
    COPY_NOTHING_MESSAGE,
    COPY_RECORDING_MESSAGE,
    PadMode,
)
from F1Main.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    PadPress,
    PadRelease,
    Refresh,
)
from F1Main.feedback import PadColour
from tests.fakes.live import FakeClip, FakeDevice, FakeSong, FakeTrack
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import FakeClock, build_controller


def _track(name="Synth"):
    return FakeTrack(
        name=name,
        devices=[FakeDevice(name="Drift")],
        clip_slots_count=2,
    )


def _clip_notes(clip):
    return [
        (n.pitch, round(n.start_time, 6), round(n.duration, 6), n.velocity)
        for n in sorted(clip.notes, key=lambda note: (note.start_time, note.pitch))
    ]


class PageCopyTests(unittest.TestCase):
    def _setup(self, length=4.0, notes=None):
        track = _track()
        song = FakeSong(tracks=[track], root_note=0)
        song.select_track(track, 0)
        slot = track.clip_slots[0]
        slot.create_clip(length)
        clip = slot.clip
        clip.add_new_notes({"notes": list(notes or ())})
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=FakeNoteBridge(), clock=clock
        )
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        return song, track, clip, controller, surface, logs, backend

    def _extend(self, controller, delta):
        controller.handle(ButtonPress(name="S1"))
        controller.handle(EncoderDelta(delta=delta))
        controller.handle(ButtonRelease(name="S1"))

    def _copy(self, controller):
        controller.handle(ButtonPress(name="S1"))
        controller.handle(ButtonPress(name="ENCODER_PUSH"))
        controller.handle(ButtonRelease(name="ENCODER_PUSH"))
        controller.handle(ButtonRelease(name="S1"))

    def test_extension_does_not_copy_until_explicit_gesture(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])

        self._extend(c, 1)
        self.assertEqual(c.sequence_steps, 32)
        self.assertEqual(_clip_notes(clip), [(60, 0.0, 0.25, 100)])
        self.assertEqual(c.pad_mode, PadMode.STEPS)
        self.assertIn(
            "S1 + Encoder Push copies P1 into P2",
            surface.status_messages[-1],
        )

        self._copy(c)
        self.assertEqual(
            _clip_notes(clip),
            [
                (60, 0.0, 0.25, 100),
                (60, 4.0, 0.25, 100),
            ],
        )
        self.assertIn("Copied P1 into P2", surface.status_messages[-1])
        self.assertEqual(c._info_message, "F1: Copied P1 into P2")
        self.assertEqual(c.sequence_steps, 32)

    def test_copy_preserves_note_properties_and_chords(self):
        notes = [
            {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            {"pitch": 64, "start_time": 0.0, "duration": 0.25, "velocity": 70},
            {"pitch": 67, "start_time": 0.0, "duration": 0.25, "velocity": 85},
            {"pitch": 62, "start_time": 0.5, "duration": 0.5, "velocity": 77},
            {"pitch": 64, "start_time": 3.5, "duration": 0.375, "velocity": 90},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(notes=notes)
        self._extend(c, 1)
        self._copy(c)

        copied = [
            (n.pitch, round(n.start_time, 6), round(n.duration, 6), n.velocity)
            for n in sorted(clip.notes, key=lambda n: (n.start_time, n.pitch))
        ]
        expected = sorted(
            [
                (60, 0.0, 0.25, 100),
                (64, 0.0, 0.25, 70),
                (67, 0.0, 0.25, 85),
                (62, 0.5, 0.5, 77),
                (64, 3.5, 0.375, 90),
                (60, 4.0, 0.25, 100),
                (64, 4.0, 0.25, 70),
                (67, 4.0, 0.25, 85),
                (62, 4.5, 0.5, 77),
                (64, 7.5, 0.375, 90),
            ],
            key=lambda item: (item[1], item[0]),
        )
        self.assertEqual(copied, expected)

    def test_copy_preserves_probability_and_ratchet_copies(self):
        notes = [
            {
                "pitch": 60,
                "start_time": 0.0,
                "duration": 0.125,
                "velocity": 100,
                "probability": 0.5,
            },
            {
                "pitch": 60,
                "start_time": 0.125,
                "duration": 0.125,
                "velocity": 100,
                "probability": 0.5,
            },
        ]
        song, track, clip, c, surface, logs, backend = self._setup(notes=notes)
        self._extend(c, 1)
        self._copy(c)

        copied = sorted(
            (
                n.pitch,
                round(n.start_time, 6),
                round(n.duration, 6),
                n.velocity,
                round(n.probability, 6),
            )
            for n in clip.notes
        )
        self.assertEqual(
            copied,
            [
                (60, 0.0, 0.125, 100, 0.5),
                (60, 0.125, 0.125, 100, 0.5),
                (60, 4.0, 0.125, 100, 0.5),
                (60, 4.125, 0.125, 100, 0.5),
            ],
        )

    def test_tiling_16_to_48_and_32_to_64(self):
        # 16 -> 48: P1 repeated into P2 and P3.
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        self._extend(c, 2)
        self.assertEqual(c.sequence_steps, 48)
        self._copy(c)
        self.assertEqual(
            _clip_notes(clip),
            [
                (60, 0.0, 0.25, 100),
                (60, 4.0, 0.25, 100),
                (60, 8.0, 0.25, 100),
            ],
        )
        self.assertIn("Copied P1 into P2, P3", surface.status_messages[-1])

        # 32 -> 64: P1/P2 repeated as P3/P4.
        notes = [
            {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            {"pitch": 65, "start_time": 4.0, "duration": 0.25, "velocity": 100},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(
            length=8.0, notes=notes
        )
        self._extend(c, 2)
        self.assertEqual(c.sequence_steps, 64)
        self._copy(c)
        self.assertEqual(
            _clip_notes(clip),
            [
                (60, 0.0, 0.25, 100),
                (65, 4.0, 0.25, 100),
                (60, 8.0, 0.25, 100),
                (65, 12.0, 0.25, 100),
            ],
        )
        self.assertIn("Copied P1-P2 into P3, P4", surface.status_messages[-1])

    def test_48_to_64_tiles_from_p1_into_p4(self):
        notes = [
            {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            {"pitch": 62, "start_time": 4.0, "duration": 0.25, "velocity": 100},
            {"pitch": 64, "start_time": 8.0, "duration": 0.25, "velocity": 100},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(
            length=12.0, notes=notes
        )
        self._extend(c, 1)
        self.assertEqual(c.sequence_steps, 64)
        self._copy(c)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in sorted(clip.notes, key=lambda n: n.start_time)],
            [(60, 0.0), (62, 4.0), (64, 8.0), (60, 12.0)],
        )

    def test_multiple_extensions_before_copy_accumulate_from_original_baseline(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])

        c.handle(ButtonPress(name="S1"))
        c.handle(EncoderDelta(delta=1))  # 16 -> 32
        c.handle(EncoderDelta(delta=1))  # 32 -> 48, still holding S1
        c.handle(ButtonPress(name="ENCODER_PUSH"))
        c.handle(ButtonRelease(name="ENCODER_PUSH"))
        c.handle(ButtonRelease(name="S1"))

        self.assertEqual(c.sequence_steps, 48)
        self.assertEqual(
            _clip_notes(clip),
            [
                (60, 0.0, 0.25, 100),
                (60, 4.0, 0.25, 100),
                (60, 8.0, 0.25, 100),
            ],
        )

    def test_copy_then_extend_uses_new_baseline(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        self._extend(c, 1)  # 16 -> 32
        self._copy(c)
        self.assertEqual(len(clip.notes), 2)

        # Make P2 distinct, then extend 32 -> 64. Baseline is now 2 pages.
        clip.notes[1].pitch = 65
        self._extend(c, 2)  # 32 -> 64
        self._copy(c)
        self.assertEqual(
            sorted((n.pitch, n.start_time) for n in clip.notes),
            [(60, 0.0), (60, 8.0), (65, 4.0), (65, 12.0)],
        )

    def test_replace_target_notes_and_undo_restores_pending_copy(self):
        notes = [
            {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
            {"pitch": 64, "start_time": 3.75, "duration": 1.5, "velocity": 100},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(notes=notes)
        self._extend(c, 1)
        # Existing target note plus an overlapping tail from P1 (must remain).
        clip.add_new_notes(
            {"notes": [{"pitch": 67, "start_time": 4.5, "duration": 0.25, "velocity": 88}]}
        )
        before_copy = list(clip.notes)
        song.clear_undo_log()
        song.push_undo(lambda: setattr(clip, "notes", list(before_copy)))

        self._copy(c)
        self.assertIn("Copied P1 into P2", surface.status_messages[-1])
        # Overlap from P1 remains; target 67 is gone; P1 notes copied into P2.
        self.assertEqual(
            [(n.pitch, n.start_time) for n in sorted(clip.notes, key=lambda n: (n.start_time, n.pitch))],
            [(60, 0.0), (64, 3.75), (60, 4.0), (64, 7.75)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(song.begin_undo_step_calls, 1)
        kinds = [kind for kind, _payload in song.undo_groups[0].mutations]
        self.assertIn("remove_notes", kinds)
        self.assertIn("add_notes", kinds)

        # REVERSE restores original target notes and pending copy state.
        c.handle(ButtonPress(name="REVERSE"))
        c.handle(ButtonRelease(name="REVERSE"))
        self.assertEqual(
            sorted(
                ((round(n.start_time, 6), n.pitch) for n in clip.notes)
            ),
            [(0.0, 60), (3.75, 64), (4.5, 67)],
        )
        self._copy(c)
        self.assertNotIn(
            (67, 4.5),
            [(n.pitch, round(n.start_time, 6)) for n in clip.notes],
        )
        self.assertEqual(
            sorted(
                ((round(n.start_time, 6), n.pitch) for n in clip.notes)
            ),
            [(0.0, 60), (3.75, 64), (4.0, 60), (7.75, 64)],
        )

    def test_empty_source_pages_do_nothing_and_keep_target_notes(self):
        song, track, clip, c, surface, logs, backend = self._setup()
        self._extend(c, 1)
        clip.add_new_notes(
            {"notes": [{"pitch": 67, "start_time": 4.5, "duration": 0.25, "velocity": 88}]}
        )
        song.clear_undo_log()

        self._copy(c)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes], [(67, 4.5)]
        )
        self.assertEqual(surface.status_messages[-1], COPY_EMPTY_SOURCE_MESSAGE)
        self.assertEqual(song.undo_groups, [])

    def test_empty_source_page_in_multi_page_pattern_clears_mapped_target(self):
        notes = [
            {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100},
        ]
        song, track, clip, c, surface, logs, backend = self._setup(
            length=8.0, notes=notes
        )
        self._extend(c, 2)  # 32 -> 64, baseline P1/P2 (P2 empty)
        clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 67, "start_time": 8.5, "duration": 0.25, "velocity": 80},
                    {"pitch": 69, "start_time": 12.5, "duration": 0.25, "velocity": 80},
                ]
            }
        )
        self._copy(c)
        self.assertEqual(
            sorted((n.pitch, round(n.start_time, 6)) for n in clip.notes),
            [(60, 0.0), (60, 8.0)],
        )
        self.assertIn("Copied P1-P2 into P3, P4", surface.status_messages[-1])

    def test_no_pending_extension_is_noop(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        self._copy(c)
        self.assertEqual(_clip_notes(clip), [(60, 0.0, 0.25, 100)])
        self.assertEqual(surface.status_messages[-1], COPY_NOTHING_MESSAGE)

    def test_external_loop_length_change_creates_pending_copy(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        clip.loop_end = 8.0
        clip.end_marker = 8.0
        c.handle(Refresh())
        self.assertEqual(c.sequence_steps, 32)
        self._copy(c)
        self.assertEqual(
            _clip_notes(clip),
            [
                (60, 0.0, 0.25, 100),
                (60, 4.0, 0.25, 100),
            ],
        )

    def test_shrink_keeps_pending_until_baseline_then_clears(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        self._extend(c, 2)  # 16 -> 48
        # Add notes in P2 and P3, then shrink to 32 before copying.
        clip.add_new_notes(
            {
                "notes": [
                    {"pitch": 65, "start_time": 4.0, "duration": 0.25, "velocity": 100},
                    {"pitch": 67, "start_time": 8.0, "duration": 0.25, "velocity": 100},
                ]
            }
        )
        self._extend(c, -1)  # 48 -> 32
        self._copy(c)
        # P2 replaced by P1; inactive P3 stored note stays untouched.
        self.assertEqual(
            sorted((n.pitch, n.start_time) for n in clip.notes),
            [(60, 0.0), (60, 4.0), (67, 8.0)],
        )

        self._extend(c, -1)  # 32 -> 16; pending clears
        self._copy(c)
        self.assertEqual(surface.status_messages[-1], COPY_NOTHING_MESSAGE)
        self.assertEqual(
            sorted((n.pitch, n.start_time) for n in clip.notes),
            [(60, 0.0), (60, 4.0), (67, 8.0)],
        )

    def test_pending_copy_is_per_clip(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        track = _track()
        song = FakeSong(tracks=[track], root_note=0)
        song.select_track(track, 0)
        track.clip_slots[0].create_clip(4.0)
        clip_a = track.clip_slots[0].clip
        clip_a.add_new_notes({"notes": [note]})
        track.clip_slots[1].create_clip(4.0)
        clip_b = track.clip_slots[1].clip
        clip_b.add_new_notes(
            {"notes": [{"pitch": 65, "start_time": 0.0, "duration": 0.25, "velocity": 100}]}
        )
        clock = FakeClock()
        c, surface, logs, backend = build_controller(
            song=song, bridge=FakeNoteBridge(), clock=clock
        )
        c.handle(ButtonPress(name="BROWSE"))
        self._extend(c, 1)  # extend clip A to 32

        song.select_track(track, clip_slot_index=1)
        c.handle(Refresh())
        self.assertEqual(c.sequence_steps, 16)
        song.select_track(track, clip_slot_index=0)
        c.handle(Refresh())
        self.assertEqual(c.sequence_steps, 32)
        self._copy(c)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in sorted(clip_a.notes, key=lambda n: n.start_time)],
            [(60, 0.0), (60, 4.0)],
        )
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip_b.notes], [(65, 0.0)]
        )

    def test_returning_to_clip_with_pending_copy_shows_hint(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        track = _track()
        song = FakeSong(tracks=[track], root_note=0)
        song.select_track(track, 0)
        track.clip_slots[0].create_clip(4.0)
        clip_a = track.clip_slots[0].clip
        clip_a.add_new_notes({"notes": [note]})
        track.clip_slots[1].create_clip(4.0)
        clip_b = track.clip_slots[1].clip
        clip_b.add_new_notes({"notes": [note]})
        clock = FakeClock()
        c, surface, logs, backend = build_controller(
            song=song, bridge=FakeNoteBridge(), clock=clock
        )
        c.handle(ButtonPress(name="BROWSE"))
        self._extend(c, 1)

        song.select_track(track, clip_slot_index=1)
        c.handle(Refresh())
        song.select_track(track, clip_slot_index=0)
        c.handle(Refresh())
        self.assertIn(
            "Pending page copy", surface.status_messages[-1]
        )
        self.assertIn(
            "copies P1 into P2", surface.status_messages[-1]
        )

    def test_copy_with_step_held_or_other_s_buttons_does_not_run(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        self._extend(c, 1)

        # Held step: S1 is preset interaction, encoder push must not copy.
        c.handle(PadPress(index=0))
        c.handle(ButtonPress(name="S1"))
        c.handle(ButtonPress(name="ENCODER_PUSH"))
        c.handle(ButtonRelease(name="ENCODER_PUSH"))
        c.handle(ButtonRelease(name="S1"))
        c.handle(PadRelease(index=0))
        self.assertEqual(len(clip.notes), 1)

        # S1 plus another S button is not the copy chord either.
        c.handle(ButtonPress(name="S1"))
        c.handle(ButtonPress(name="S2"))
        c.handle(ButtonPress(name="ENCODER_PUSH"))
        c.handle(ButtonRelease(name="ENCODER_PUSH"))
        c.handle(ButtonRelease(name="S1"))
        c.handle(ButtonRelease(name="S2"))
        self.assertEqual(len(clip.notes), 1)

        # Clean gesture still works.
        self._copy(c)
        self.assertEqual(len(clip.notes), 2)

    def test_s1_release_after_copy_does_not_jump_page(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        self._extend(c, 1)
        c.handle(ButtonPress(name="S2"))
        c.handle(ButtonRelease(name="S2"))
        self.assertEqual(c.step_page, 2)

        c.handle(ButtonPress(name="S1"))
        c.handle(ButtonPress(name="ENCODER_PUSH"))
        c.handle(ButtonRelease(name="ENCODER_PUSH"))
        c.handle(ButtonRelease(name="S1"))
        self.assertEqual(c.step_page, 2)
        self.assertEqual(len(clip.notes), 2)

    def test_recording_guard_keeps_pending(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        self._extend(c, 1)
        track.clip_slots[0].is_recording = True
        self._copy(c)
        self.assertEqual(surface.status_messages[-1], COPY_RECORDING_MESSAGE)
        self.assertEqual(len(clip.notes), 1)

        track.clip_slots[0].is_recording = False
        self._copy(c)
        self.assertEqual(len(clip.notes), 2)

    def test_copy_failure_restores_target_notes_and_keeps_pending(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        self._extend(c, 1)
        clip.add_new_notes(
            {"notes": [{"pitch": 67, "start_time": 4.5, "duration": 0.25, "velocity": 88}]}
        )
        original_add = backend.add_clip_notes
        calls = []

        def flaky_add(notes):
            calls.append(list(notes))
            if len(calls) == 1:
                return False
            return original_add(notes)

        backend.add_clip_notes = flaky_add
        self._copy(c)
        self.assertEqual(surface.status_messages[-1], COPY_FAILED_MESSAGE)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in clip.notes],
            [(60, 0.0), (67, 4.5)],
        )
        self.assertEqual(len(calls), 2)  # failed copy add + target restore
        backend.add_clip_notes = original_add

        # Pending survived the failure, so a retry copies successfully.
        self._copy(c)
        self.assertEqual(
            sorted(
                ((round(n.start_time, 6), n.pitch) for n in clip.notes)
            ),
            [(0.0, 60), (4.0, 60)],
        )

    def test_remove_failure_keeps_target_notes_and_pending(self):
        note = {"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}
        song, track, clip, c, surface, logs, backend = self._setup(notes=[note])
        self._extend(c, 1)
        clip.add_new_notes(
            {"notes": [{"pitch": 67, "start_time": 4.5, "duration": 0.25, "velocity": 88}]}
        )
        backend.remove_clip_notes_by_ids = lambda note_ids: False
        self._copy(c)
        self.assertEqual(surface.status_messages[-1], COPY_FAILED_MESSAGE)
        self.assertEqual(
            sorted((n.pitch, round(n.start_time, 6)) for n in clip.notes),
            [(60, 0.0), (67, 4.5)],
        )


if __name__ == "__main__":
    unittest.main()
