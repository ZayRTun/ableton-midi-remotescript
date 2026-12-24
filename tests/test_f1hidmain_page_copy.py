"""Page copy and loop extension tests for F1HidMain (ticket 31).

Covers the pure tiling/copy/hint/signature helpers, S1+encoder loop length
and pending-copy baseline tracking (including external loop changes,
shrinking, clip identity, and reload loss), the S1+encoder-push page copy
gesture and tiling maps, note field/drum/chord/ratchet/nudge preservation,
atomic target replacement with overlap preservation, empty/partial source
rules, recording/queued guards, failure rollback, copy undo validation and
pending restoration, and status reminders.
"""

import unittest
from dataclasses import replace

from F1HidMain.backend import ClipKind, ClipNote, LomLiveBackend
from F1HidMain.controller import (
    ERROR_CODE_CLIP,
    UNDO_FAILED_MESSAGE,
    HidController,
)
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
    PadPress,
    PadRelease,
    Refresh,
)
from F1HidMain.page_copy import (
    PAGE_BEATS,
    build_copied_notes,
    clip_notes_signature,
    copy_status_message,
    extension_state_update,
    page_index_for_note,
    pages_from_steps,
    partition_notes,
    pending_copy_hint,
    tiling_map,
)
from F1HidMain.sequencer_steps import (
    AUDIO_CLIP_MESSAGE,
    COPY_EMPTY_SOURCE_MESSAGE,
    COPY_FAILED_MESSAGE,
    COPY_NOTHING_MESSAGE,
    COPY_RECORDING_MESSAGE,
    NON_MIDI_CLIP_MESSAGE,
    NO_TARGET_CLIP_MESSAGE,
)
from F1HidMain.sequencer_state import NO_TRACK_MODE_MESSAGE
from tests.fakes.f1hid import FakeSurfaceOutput
from tests.fakes.live import FakeDevice, FakeSong, FakeTrack, make_drum_rack
from tests.fakes.surface import FakeNoteBridge


class FakeClock:
    def __init__(self, now=0.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def note(pitch, start, duration=0.25, velocity=100, probability=1.0):
    return {
        "pitch": pitch,
        "start_time": start,
        "duration": duration,
        "velocity": velocity,
        "probability": probability,
    }


def clip_notes(clip):
    return [
        (
            n.pitch,
            round(n.start_time, 6),
            round(n.duration, 6),
            n.velocity,
            round(n.probability, 6),
        )
        for n in sorted(clip.notes, key=lambda item: (item.start_time, item.pitch))
    ]


def make_melodic_song(clip_length=None, notes=None, clip_slots=1):
    device = FakeDevice(name="Drift")
    track = FakeTrack(
        name="Synth", devices=[device], clip_slots_count=clip_slots
    )
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=0,
        scale_name="Major",
        scale_intervals=(0, 2, 4, 5, 7, 9, 11),
        scale_catalog=[
            ("Major", [0, 2, 4, 5, 7, 9, 11]),
            ("Minor", [0, 2, 3, 5, 7, 8, 10]),
        ],
    )
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes({"notes": list(notes)})
    return song, track, device


def make_drum_song(clip_length=None, notes=None):
    rack = make_drum_rack((36, 38))
    track = FakeTrack(name="Drums", devices=[rack], clip_slots_count=1)
    song = FakeSong(tracks=[track])
    song.select_track(track)
    if clip_length is not None:
        track.clip_slots[0].create_clip(clip_length)
        if notes:
            track.clip_slots[0].clip.add_new_notes({"notes": list(notes)})
    return song, track, rack


class StepsPageCopyTestCase(unittest.TestCase):
    def make_controller(self, song=None, with_bridge=True, backend=None,
                        clock=None):
        if song is None:
            song = make_melodic_song(4.0, [note(60, 0.0)])[0]
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = clock if clock is not None else FakeClock()
        self.backend = (
            backend if backend is not None else LomLiveBackend(song)
        )
        self.controller = HidController(
            backend=self.backend,
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
        )
        self.bridge = None
        if with_bridge:
            self.bridge = FakeNoteBridge()
            self.controller.set_bridge(self.bridge)
        return self.controller

    @property
    def steps(self):
        return self.controller._handlers["SEQUENCER"]._steps

    def enter_steps(self):
        self.controller.handle(ButtonPress(name="SHIFT"))
        self.controller.handle(PadPress(index=3))
        self.controller.handle(ButtonRelease(name="SHIFT"))
        self.controller.handle(ButtonPress(name="BROWSE"))
        self.controller.handle(ButtonRelease(name="BROWSE"))
        self.assertEqual(self.controller.active_layer, "SEQUENCER")
        self.surface.statuses.clear()
        self.surface.displays.clear()

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def encoder(self, delta):
        self.controller.handle(EncoderDelta(delta=delta))

    def pad_tap(self, index):
        self.controller.handle(PadPress(index=index))
        self.controller.handle(PadRelease(index=index))

    def extend(self, delta):
        self.press("S1")
        self.encoder(delta)
        self.release("S1")

    def copy(self):
        self.press("S1")
        self.tap("ENCODER_PUSH")
        self.release("S1")

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None

    def clip_for(self, track, slot_index=0):
        return track.clip_slots[slot_index].clip


# ---------------------------------------------------------------------------
# Pure helper seam
# ---------------------------------------------------------------------------


class PageCopyPureHelperTests(unittest.TestCase):
    def test_pages_from_steps_clamps_to_one_to_four(self):
        self.assertEqual(pages_from_steps(0), 1)
        self.assertEqual(pages_from_steps(16), 1)
        self.assertEqual(pages_from_steps(32), 2)
        self.assertEqual(pages_from_steps(48), 3)
        self.assertEqual(pages_from_steps(64), 4)
        self.assertEqual(pages_from_steps(999), 4)
        self.assertEqual(pages_from_steps(None), 1)
        self.assertEqual(pages_from_steps("bad"), 1)

    def test_page_index_for_note_uses_page_beats_and_tolerance(self):
        self.assertEqual(
            page_index_for_note(ClipNote(60, 0.0, 0.25), 1e-3), 0
        )
        self.assertEqual(
            page_index_for_note(ClipNote(60, PAGE_BEATS, 0.25), 1e-3), 1
        )
        self.assertEqual(
            page_index_for_note(ClipNote(60, 15.0, 0.25), 1e-3), 3
        )
        # A note nudged slightly before a page boundary still maps to it.
        self.assertEqual(
            page_index_for_note(ClipNote(60, 3.9995, 0.25), 1e-3), 1
        )

    def test_tiling_map_covers_all_supported_extensions(self):
        self.assertEqual(tiling_map(1, 2), ((1, 0, 4.0),))
        self.assertEqual(
            tiling_map(1, 3), ((1, 0, 4.0), (2, 0, 8.0))
        )
        self.assertEqual(
            tiling_map(2, 4), ((2, 0, 8.0), (3, 1, 8.0))
        )
        self.assertEqual(tiling_map(3, 4), ((3, 0, 12.0),))
        self.assertEqual(tiling_map(1, 1), ())
        self.assertEqual(tiling_map(2, 2), ())

    def test_build_copied_notes_preserves_fields_and_page_relative_timing(self):
        source_notes = [
            [
                ClipNote(
                    60,
                    0.0,
                    0.25,
                    velocity=100,
                    probability=0.5,
                    note_id=7,
                ),
                ClipNote(
                    64,
                    3.75,
                    1.5,
                    velocity=77,
                    probability=1.0,
                    note_id=8,
                ),
            ],
            [ClipNote(65, 4.25, 0.375, velocity=88)],
        ]
        copied = build_copied_notes(source_notes, 2, 4)
        self.assertEqual(
            copied,
            (
                ClipNote(60, 8.0, 0.25, 100, 0.5),
                ClipNote(64, 11.75, 1.5, 77, 1.0),
                ClipNote(65, 12.25, 0.375, 88),
            ),
        )
        self.assertTrue(
            all(item.note_id is None for item in copied)
        )

    def test_partition_notes_splits_source_and_target_pages(self):
        notes = (
            ClipNote(60, 0.0, 0.25),
            ClipNote(62, 3.75, 1.5),
            ClipNote(64, 4.0, 0.25),
            ClipNote(65, 7.0, 0.25),
            ClipNote(67, 8.5, 0.25),
            ClipNote(69, 12.0, 0.25),
        )
        source, target = partition_notes(notes, 2, 3, 1e-3)
        self.assertEqual(
            source,
            [[notes[0], notes[1]], [notes[2], notes[3]]],
        )
        self.assertEqual(target, [notes[4]])

    def test_pending_copy_hint_and_success_status_labels(self):
        self.assertIsNone(pending_copy_hint(None, 2))
        self.assertIsNone(pending_copy_hint(2, 2))
        self.assertEqual(
            pending_copy_hint(1, 2),
            "S1 + Encoder Push copies P1 into P2",
        )
        self.assertEqual(
            pending_copy_hint(1, 3),
            "S1 + Encoder Push copies P1 into P2, P3",
        )
        self.assertEqual(
            pending_copy_hint(2, 4),
            "S1 + Encoder Push copies P1-P2 into P3, P4",
        )
        self.assertEqual(
            pending_copy_hint(3, 4),
            "S1 + Encoder Push copies P1-P3 into P4",
        )
        self.assertEqual(
            copy_status_message(1, 2), "F1: Copied P1 into P2"
        )
        self.assertEqual(
            copy_status_message(1, 3),
            "F1: Copied P1 into P2, P3",
        )
        self.assertEqual(
            copy_status_message(2, 4),
            "F1: Copied P1-P2 into P3, P4",
        )

    def test_extension_state_update_tracks_increase_shrink_and_clear(self):
        known = {}
        pending = {}
        extension_state_update(known, pending, "clip-a", 1)
        self.assertEqual(known["clip-a"], 1)
        self.assertNotIn("clip-a", pending)

        extension_state_update(known, pending, "clip-a", 2)
        self.assertEqual(pending["clip-a"], 1)
        extension_state_update(known, pending, "clip-a", 3)
        self.assertEqual(pending["clip-a"], 1)

        extension_state_update(known, pending, "clip-a", 2)
        self.assertEqual(pending["clip-a"], 1)
        extension_state_update(known, pending, "clip-a", 1)
        self.assertNotIn("clip-a", pending)
        self.assertEqual(known["clip-a"], 1)

    def test_clip_notes_signature_tracks_note_fields(self):
        base = ClipNote(60, 0.0, 0.25, 100, 0.5)
        self.assertEqual(
            clip_notes_signature([base]),
            ((60, 0.0, 0.25, 100, 0.5),),
        )
        changed = [
            replace(base, pitch=61),
            replace(base, start_time=0.1),
            replace(base, duration=0.5),
            replace(base, velocity=90),
            replace(base, probability=0.75),
        ]
        for variant in changed:
            self.assertNotEqual(
                clip_notes_signature([variant]),
                clip_notes_signature([base]),
            )


# ---------------------------------------------------------------------------
# Loop extension, pending baseline state and status reminders
# ---------------------------------------------------------------------------


class PageCopyLoopExtensionTests(StepsPageCopyTestCase):
    def test_s1_encoder_clamps_no_wrap_keeps_page_and_writes_loop_region(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.tap("S2")
        self.assertEqual(self.steps.step_page, 2)

        self.press("S1")
        self.encoder(-1)
        self.assertEqual(self.steps.sequence_steps, 16)
        self.assertEqual(clip.loop_end, 4.0)
        self.encoder(1)
        self.assertEqual(self.steps.sequence_steps, 32)
        self.assertEqual(clip.loop_end, 8.0)
        self.assertEqual(clip.end_marker, 8.0)
        self.assertTrue(clip.looping)
        self.encoder(1)
        self.encoder(1)
        self.assertEqual(self.steps.sequence_steps, 64)
        self.assertEqual(clip.loop_end, 16.0)
        self.assertEqual(clip.end_marker, 16.0)
        self.encoder(1)
        self.assertEqual(self.steps.sequence_steps, 64)
        self.encoder(-10)
        self.assertEqual(self.steps.sequence_steps, 16)
        self.assertEqual(clip.loop_end, 4.0)
        self.assertEqual(clip.end_marker, 16.0)
        self.release("S1")
        self.assertEqual(self.steps.step_page, 2)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 0.0)],
        )

    def test_extend_status_includes_copy_hint_for_each_map(self):
        # 16 -> 32
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.press("S1")
        self.encoder(1)
        self.assertEqual(
            self.last_status(),
            "F1: Loop length 32 steps (2 bars) — clip — "
            "S1 + Encoder Push copies P1 into P2",
        )
        self.release("S1")

        # 32 -> 64
        song, track, _device = make_melodic_song(
            8.0, [note(60, 0.0), note(62, 4.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.press("S1")
        self.encoder(2)
        self.assertEqual(
            self.last_status(),
            "F1: Loop length 64 steps (4 bars) — clip — "
            "S1 + Encoder Push copies P1-P2 into P3, P4",
        )
        self.release("S1")

        # 16 -> 48 (two turns)
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.press("S1")
        self.encoder(1)
        self.encoder(1)
        self.assertEqual(
            self.last_status(),
            "F1: Loop length 48 steps (3 bars) — clip — "
            "S1 + Encoder Push copies P1 into P2, P3",
        )
        self.release("S1")

        # 48 -> 64
        song, track, _device = make_melodic_song(
            12.0, [note(60, 0.0), note(62, 4.0), note(64, 8.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.press("S1")
        self.encoder(1)
        self.assertEqual(
            self.last_status(),
            "F1: Loop length 64 steps (4 bars) — clip — "
            "S1 + Encoder Push copies P1-P3 into P4",
        )
        self.release("S1")

    def test_pending_loop_on_empty_slot_does_not_arm_copy_until_clip_exists(self):
        song, track, _device = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        slot = track.clip_slots[0]

        self.press("S1")
        self.encoder(1)
        self.encoder(1)
        self.assertEqual(
            self.last_status(),
            "F1: Loop length 48 steps (3 bars) — pending clip",
        )
        self.release("S1")
        self.assertEqual(self.steps.sequence_steps, 48)
        self.assertFalse(slot.has_clip)

        # No MIDI clip yet: copy requires an existing target clip.
        self.copy()
        self.assertEqual(self.last_status(), NO_TARGET_CLIP_MESSAGE)
        self.assertFalse(slot.has_clip)

        # Creating the clip inherits the pending loop but arms no copy.
        self.pad_tap(0)
        self.assertTrue(slot.has_clip)
        clip = slot.clip
        self.assertEqual(clip.length, 12.0)
        self.copy()
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)
        self.assertEqual(len(clip.notes), 1)

        # Extending the now-existing clip arms the copy from its 48 steps.
        self.extend(1)
        self.assertIn(
            "S1 + Encoder Push copies P1-P3 into P4",
            self.last_status(),
        )
        self.copy()
        self.assertEqual(
            sorted(
                (round(n.start_time, 6), n.pitch) for n in clip.notes
            ),
            [(0.0, 60), (12.0, 60)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1-P3 into P4"
        )

    def test_external_loop_change_tracks_pending_and_shrink(self):
        # External extension creates pending copy.
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        clip.loop_end = 8.0
        clip.end_marker = 8.0
        self.controller.tick()
        self.assertEqual(self.steps.sequence_steps, 32)
        self.copy()
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in clip.notes],
            [(60, 0.0), (60, 4.0)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1 into P2"
        )

        # External extension then partial shrink keeps pending above baseline.
        song, track, _device = make_melodic_song(
            8.0, [note(60, 0.0), note(62, 4.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        clip.loop_end = 16.0
        clip.end_marker = 16.0
        self.controller.tick()
        self.assertEqual(self.steps.sequence_steps, 64)
        clip.loop_end = 12.0
        clip.end_marker = 12.0
        self.controller.tick()
        self.assertEqual(self.steps.sequence_steps, 48)
        self.copy()
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (60, 8.0), (62, 4.0)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1-P2 into P3"
        )

        # External shrink to the baseline clears pending.
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(2)
        self.assertEqual(self.steps.sequence_steps, 48)
        clip.loop_end = 4.0
        clip.end_marker = 4.0
        self.controller.tick()
        self.assertEqual(self.steps.sequence_steps, 16)
        self.copy()
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)
        self.assertEqual(len(clip.notes), 1)

    def test_shrink_keeps_pending_until_baseline_then_clears(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(2)  # 16 -> 48
        clip.add_new_notes(
            {
                "notes": [
                    note(65, 4.0),
                    note(67, 8.0),
                ]
            }
        )
        self.extend(-1)  # 48 -> 32; pending stays (above baseline)
        self.copy()
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (60, 4.0), (67, 8.0)],
        )
        self.extend(-1)  # 32 -> 16; pending clears
        self.copy()
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (60, 4.0), (67, 8.0)],
        )

    def test_pending_copy_is_per_clip_identity_and_shows_return_hint(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)], clip_slots=2
        )
        slot_b = track.clip_slots[1]
        slot_b.create_clip(4.0)
        clip_b = slot_b.clip
        clip_b.add_new_notes({"notes": [note(65, 0.0)]})
        self.make_controller(song=song)
        self.enter_steps()
        clip_a = track.clip_slots[0].clip
        self.extend(1)  # extend clip A to 32

        song.select_track(track, clip_slot_index=1)
        self.controller.handle(Refresh())
        self.assertEqual(self.steps.sequence_steps, 16)
        self.copy()
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip_b.notes],
            [(65, 0.0)],
        )

        song.select_track(track, clip_slot_index=0)
        self.controller.handle(Refresh())
        self.assertEqual(self.steps.sequence_steps, 32)
        self.assertEqual(
            self.last_status(),
            "F1: Pending page copy — "
            "S1 + Encoder Push copies P1 into P2",
        )
        self.copy()
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip_a.notes
            ),
            [(60, 0.0), (60, 4.0)],
        )
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip_b.notes],
            [(65, 0.0)],
        )

    def test_pending_copy_memory_is_lost_on_script_reload(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        self.assertEqual(self.steps.sequence_steps, 32)
        # New controller simulates a script reload: same clip/loop length,
        # but no in-memory pending baseline.
        self.make_controller(song=song)
        self.enter_steps()
        self.assertEqual(self.steps.sequence_steps, 32)
        self.copy()
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)
        self.assertEqual(len(clip.notes), 1)

    def test_copy_then_extend_uses_new_baseline(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)  # 16 -> 32
        self.copy()
        self.assertEqual(len(clip.notes), 2)
        # Make page 2 distinct, then extend 32 -> 64 from the new baseline.
        next(
            n for n in clip.notes if abs(n.start_time - 4.0) < 1e-6
        ).pitch = 65
        self.extend(2)  # 32 -> 64
        self.copy()
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (60, 8.0), (65, 4.0), (65, 12.0)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1-P2 into P3, P4"
        )


# ---------------------------------------------------------------------------
# Copy tiling, note preservation, atomic replacement and empty/partial source
# ---------------------------------------------------------------------------


class PageCopyTilingAndPreservationTests(StepsPageCopyTestCase):
    def test_extension_does_not_copy_until_explicit_gesture(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)

        self.extend(1)
        self.assertEqual(self.steps.sequence_steps, 32)
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 0.0)],
        )
        self.assertIn(
            "S1 + Encoder Push copies P1 into P2", self.last_status()
        )

        self.bridge.events.clear()
        self.copy()
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in clip.notes],
            [(60, 0.0), (60, 4.0)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1 into P2"
        )
        self.assertEqual(self.bridge.events, [])
        self.assertEqual(self.steps.sequence_steps, 32)

    def test_tiling_16_to_48_and_32_to_64(self):
        # 16 -> 48: P1 repeated into P2 and P3.
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(2)
        self.assertEqual(self.steps.sequence_steps, 48)
        self.copy()
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in clip.notes],
            [(60, 0.0), (60, 4.0), (60, 8.0)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1 into P2, P3"
        )

        # 32 -> 64: P1/P2 repeated as P3/P4.
        song, track, _device = make_melodic_song(
            8.0, [note(60, 0.0), note(65, 4.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(2)
        self.assertEqual(self.steps.sequence_steps, 64)
        self.copy()
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in clip.notes],
            [(60, 0.0), (65, 4.0), (60, 8.0), (65, 12.0)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1-P2 into P3, P4"
        )

    def test_tiling_48_to_64_tiles_from_p1_into_p4(self):
        song, track, _device = make_melodic_song(
            12.0,
            [note(60, 0.0), note(62, 4.0), note(64, 8.0)],
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        self.assertEqual(self.steps.sequence_steps, 64)
        self.copy()
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (60, 12.0), (62, 4.0), (64, 8.0)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1-P3 into P4"
        )

    def test_multiple_extensions_before_copy_accumulate_from_baseline(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)

        self.press("S1")
        self.encoder(1)  # 16 -> 32
        self.encoder(1)  # 32 -> 48, still holding S1
        self.tap("ENCODER_PUSH")
        self.release("S1")

        self.assertEqual(self.steps.sequence_steps, 48)
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in clip.notes],
            [(60, 0.0), (60, 4.0), (60, 8.0)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1 into P2, P3"
        )

    def test_copy_preserves_chords_velocity_gate_nudge_ratchet_probability(self):
        notes = [
            note(60, 0.0, 0.25, 100, 0.5),
            note(64, 0.0, 0.25, 70, 1.0),
            note(67, 0.0, 0.375, 85, 1.0),
            note(60, 1.0, 0.083333, 100, 1.0),
            note(60, 1.083333, 0.083333, 75, 1.0),
            note(60, 1.166667, 0.083333, 50, 1.0),
            note(62, 2.05, 0.25, 77, 1.0),
            note(64, 3.0, 0.375, 90, 0.8),
        ]
        song, track, _device = make_melodic_song(4.0, notes)
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        self.copy()

        source = sorted(
            (
                n.pitch,
                round(n.start_time, 6),
                round(n.duration, 6),
                n.velocity,
                round(n.probability, 6),
            )
            for n in clip.notes
            if n.start_time < 4.0 - 1e-6
        )
        copied = sorted(
            (
                n.pitch,
                round(n.start_time - 4.0, 6),
                round(n.duration, 6),
                n.velocity,
                round(n.probability, 6),
            )
            for n in clip.notes
            if n.start_time >= 4.0 - 1e-6
        )
        self.assertEqual(len(source), len(notes))
        self.assertEqual(copied, source)

    def test_copy_preserves_drum_layers(self):
        notes = [
            note(36, 0.0),
            note(38, 0.0, velocity=85),
            note(38, 0.5, velocity=80),
            note(41, 3.0, 0.375, 70),
        ]
        song, track, _rack = make_drum_song(4.0, notes)
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        self.copy()
        source = sorted(
            (
                n.pitch,
                round(n.start_time, 6),
                round(n.duration, 6),
                n.velocity,
            )
            for n in clip.notes
            if n.start_time < 4.0 - 1e-6
        )
        copied = sorted(
            (
                n.pitch,
                round(n.start_time - 4.0, 6),
                round(n.duration, 6),
                n.velocity,
            )
            for n in clip.notes
            if n.start_time >= 4.0 - 1e-6
        )
        self.assertEqual(copied, source)
        self.assertEqual(
            sorted({n.pitch for n in clip.notes}), [36, 38, 41]
        )

    def test_target_pages_replaced_atomically_and_overlap_untouched(self):
        notes = [note(60, 0.0), note(64, 3.75, 1.5)]
        song, track, _device = make_melodic_song(4.0, notes)
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        clip.add_new_notes(
            {"notes": [note(67, 4.5, 0.25, 88)]}
        )
        song.clear_undo_log()

        self.copy()
        self.assertIn("Copied P1 into P2", self.last_status())
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6))
                for n in sorted(
                    clip.notes, key=lambda n: (n.start_time, n.pitch)
                )
            ],
            [(60, 0.0), (64, 3.75), (60, 4.0), (64, 7.75)],
        )
        self.assertEqual(len(song.undo_groups), 1)
        self.assertEqual(song.begin_undo_step_calls, 1)
        self.assertEqual(song.end_undo_step_calls, 1)
        kinds = [
            kind for kind, _payload in song.undo_groups[0].mutations
        ]
        self.assertIn("remove_notes", kinds)
        self.assertIn("add_notes", kinds)

    def test_target_replacement_falls_back_per_note_without_ids(self):
        calls = []

        class NoNoteIdBackend(LomLiveBackend):
            def __init__(self, song):
                super().__init__(song)

            def selected_clip_state(self):
                state = super().selected_clip_state()
                if state.kind is ClipKind.MIDI:
                    return replace(
                        state,
                        notes=tuple(
                            replace(note_item, note_id=None)
                            for note_item in state.notes
                        ),
                    )
                return state

            def remove_clip_notes_by_ids(self, note_ids):
                calls.append(("by_ids", tuple(note_ids)))
                return super().remove_clip_notes_by_ids(note_ids)

            def remove_clip_notes(self, pitch, start_time, tolerance):
                calls.append(("single", pitch, round(start_time, 6)))
                return super().remove_clip_notes(
                    pitch, start_time, tolerance
                )

        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        backend = NoNoteIdBackend(song)
        self.make_controller(song=song, backend=backend)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        clip.add_new_notes(
            {"notes": [note(67, 4.5, 0.25, 88)]}
        )
        calls.clear()

        self.copy()
        self.assertIn("Copied P1 into P2", self.last_status())
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6))
                for n in sorted(
                    clip.notes, key=lambda n: (n.start_time, n.pitch)
                )
            ],
            [(60, 0.0), (60, 4.0)],
        )
        self.assertEqual(
            calls, [("single", 67, 4.5)]
        )

    def test_empty_source_pages_do_nothing_and_keep_target_notes(self):
        song, track, _device = make_melodic_song(4.0)
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        clip.add_new_notes(
            {"notes": [note(67, 4.5, 0.25, 88)]}
        )
        song.clear_undo_log()

        self.copy()
        self.assertEqual(
            [(n.pitch, round(n.start_time, 6)) for n in clip.notes],
            [(67, 4.5)],
        )
        self.assertEqual(
            self.last_status(), COPY_EMPTY_SOURCE_MESSAGE
        )
        self.assertEqual(song.undo_groups, [])

    def test_partial_empty_source_page_clears_mapped_target(self):
        song, track, _device = make_melodic_song(
            8.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(2)  # 32 -> 64, baseline P1/P2 (P2 empty)
        clip.add_new_notes(
            {
                "notes": [
                    note(67, 8.5, 0.25, 80),
                    note(69, 12.5, 0.25, 80),
                ]
            }
        )
        self.copy()
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (60, 8.0)],
        )
        self.assertIn("Copied P1-P2 into P3, P4", self.last_status())

    def test_no_pending_extension_is_noop(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        song.clear_undo_log()
        self.copy()
        self.assertEqual(
            [(n.pitch, n.start_time) for n in clip.notes],
            [(60, 0.0)],
        )
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)
        self.assertEqual(song.undo_groups, [])


# ---------------------------------------------------------------------------
# Recording guards, rollback and undo validation
# ---------------------------------------------------------------------------


class PageCopyGuardsUndoTests(StepsPageCopyTestCase):
    def test_recording_and_will_record_guards_keep_pending(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        slot = track.clip_slots[0]
        self.extend(1)
        song.clear_undo_log()

        slot.is_recording = True
        self.copy()
        self.assertEqual(self.last_status(), COPY_RECORDING_MESSAGE)
        self.assertEqual(len(clip.notes), 1)
        self.assertEqual(song.undo_groups, [])

        slot.is_recording = False
        slot.will_record_on_start = True
        self.copy()
        self.assertEqual(self.last_status(), COPY_RECORDING_MESSAGE)
        self.assertEqual(len(clip.notes), 1)

        slot.will_record_on_start = False
        self.copy()
        self.assertEqual(len(clip.notes), 2)
        self.assertEqual(
            self.last_status(), "F1: Copied P1 into P2"
        )

    def test_copy_failure_restores_target_and_keeps_pending_for_retry(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        clip.add_new_notes(
            {"notes": [note(67, 4.5, 0.25, 88)]}
        )
        original_add = self.backend.add_clip_notes
        calls = []

        def flaky_add(notes):
            calls.append(list(notes))
            if len(calls) == 1:
                return False
            return original_add(notes)

        self.backend.add_clip_notes = flaky_add
        song.clear_undo_log()
        self.copy()
        self.assertEqual(self.last_status(), COPY_FAILED_MESSAGE)
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (67, 4.5)],
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(song.undo_groups), 1)

        self.backend.add_clip_notes = original_add
        self.copy()
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (60, 4.0)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1 into P2"
        )

    def test_remove_failure_keeps_target_and_pending(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        clip.add_new_notes(
            {"notes": [note(67, 4.5, 0.25, 88)]}
        )
        original_remove = self.backend.remove_clip_notes_by_ids
        self.backend.remove_clip_notes_by_ids = lambda note_ids: False
        self.copy()
        self.assertEqual(self.last_status(), COPY_FAILED_MESSAGE)
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (67, 4.5)],
        )
        self.backend.remove_clip_notes_by_ids = original_remove
        self.copy()
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (60, 4.0)],
        )

    def test_copy_failure_latches_clip_error_code(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.extend(1)
        self.settle_display()
        self.backend.add_clip_notes = lambda notes: False
        self.copy()
        self.assertEqual(self.last_status(), COPY_FAILED_MESSAGE)
        self.clock.advance(2.5)
        self.controller.tick()
        self.assertEqual(self.controller.display_value, ERROR_CODE_CLIP)

    def test_undo_restores_old_target_notes_and_pending_copy(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0), note(64, 3.75, 1.5)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        clip.add_new_notes(
            {"notes": [note(67, 4.5, 0.25, 88)]}
        )
        before_copy = list(clip.notes)
        song.clear_undo_log()
        song.push_undo(lambda: setattr(clip, "notes", list(before_copy)))
        self.copy()
        self.assertEqual(
            [
                (n.pitch, round(n.start_time, 6))
                for n in sorted(
                    clip.notes, key=lambda n: (n.start_time, n.pitch)
                )
            ],
            [(60, 0.0), (64, 3.75), (60, 4.0), (64, 7.75)],
        )

        self.tap("REVERSE")
        self.assertEqual(self.last_status(), "F1: Undo")
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (64, 3.75), (67, 4.5)],
        )
        # Pending copy is restored: copying again replaces P2 again.
        self.copy()
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0), (60, 4.0), (64, 3.75), (64, 7.75)],
        )
        self.assertEqual(
            self.last_status(), "F1: Copied P1 into P2"
        )

    def test_undo_failure_preserves_status_and_copy_undo_metadata(self):
        class ToggleUndoBackend(LomLiveBackend):
            def __init__(self, song):
                super().__init__(song)
                self.fail_undo = True

            def undo(self):
                if self.fail_undo:
                    return False
                return super().undo()

        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        backend = ToggleUndoBackend(song)
        self.make_controller(song=song, backend=backend)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        before_copy = list(clip.notes)
        song.push_undo(lambda: setattr(clip, "notes", list(before_copy)))
        self.copy()
        self.assertEqual(len(clip.notes), 2)

        self.tap("REVERSE")
        self.assertEqual(self.last_status(), UNDO_FAILED_MESSAGE)
        self.assertEqual(len(clip.notes), 2)

        backend.fail_undo = False
        self.tap("REVERSE")
        self.assertEqual(self.last_status(), "F1: Undo")
        self.assertEqual(len(clip.notes), 1)
        self.copy()
        self.assertEqual(len(clip.notes), 2)
        self.assertEqual(
            self.last_status(), "F1: Copied P1 into P2"
        )

    def test_stale_copy_undo_metadata_dropped_after_note_change(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        before_copy = list(clip.notes)
        song.push_undo(lambda: setattr(clip, "notes", list(before_copy)))
        self.copy()
        # External note change makes the recorded copy signature stale.
        clip.add_new_notes({"notes": [note(72, 6.0)]})
        self.tap("REVERSE")
        self.assertEqual(
            sorted(
                (n.pitch, round(n.start_time, 6)) for n in clip.notes
            ),
            [(60, 0.0)],
        )
        self.copy()
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)
        self.assertEqual(len(clip.notes), 1)

    def test_successful_step_edit_clears_copy_undo_metadata(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        before_copy = list(clip.notes)
        song.push_undo(lambda: setattr(clip, "notes", list(before_copy)))
        self.copy()
        self.pad_tap(1)  # add step 2
        self.assertIn("F1: Step 2 added", self.last_status())
        self.tap("REVERSE")
        # Copy undo metadata was cleared by the edit; pending not restored.
        self.copy()
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)

    def test_copy_gesture_suppresses_s1_release_and_never_auditions(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.tap("S2")
        self.assertEqual(self.steps.step_page, 2)
        self.bridge.events.clear()

        self.press("S1")
        self.encoder(1)  # 16 -> 32 while S1 is held
        self.tap("ENCODER_PUSH")
        self.release("S1")

        self.assertEqual(self.steps.step_page, 2)
        self.assertEqual(self.bridge.events, [])
        self.assertEqual(
            self.last_status(), "F1: Copied P1 into P2"
        )

    def test_copy_with_held_step_or_other_s_buttons_does_not_run(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)

        # Held step: S1 is preset interaction, encoder push must not copy.
        self.controller.handle(PadPress(index=0))
        self.press("S1")
        self.tap("ENCODER_PUSH")
        self.release("S1")
        self.controller.handle(PadRelease(index=0))
        self.assertEqual(len(clip.notes), 1)

        # S1 plus another S button is not the copy chord either, and never
        # falls through to selection audition.
        self.bridge.events.clear()
        self.press("S1")
        self.press("S2")
        self.tap("ENCODER_PUSH")
        self.release("S1")
        self.release("S2")
        self.assertEqual(len(clip.notes), 1)
        self.assertEqual(self.bridge.events, [])

        self.copy()
        self.assertEqual(len(clip.notes), 2)

    def test_copy_requires_existing_midi_clip_and_reports_kind_errors(self):
        # Audio clip
        song, track, _device = make_melodic_song(4.0, [note(60, 0.0)])
        clip = self.clip_for(track)
        clip.is_audio_clip = True
        clip.is_midi_clip = False
        self.make_controller(song=song)
        self.enter_steps()
        self.copy()
        self.assertEqual(self.last_status(), AUDIO_CLIP_MESSAGE)

        # Unsupported clip
        song, track, _device = make_melodic_song(4.0, [note(60, 0.0)])
        clip = self.clip_for(track)
        clip.is_midi_clip = False
        self.make_controller(song=song)
        self.enter_steps()
        self.copy()
        self.assertEqual(self.last_status(), NON_MIDI_CLIP_MESSAGE)

        # Empty slot: no existing MIDI clip
        song, track, _device = make_melodic_song()
        self.make_controller(song=song)
        self.enter_steps()
        self.copy()
        self.assertEqual(self.last_status(), NO_TARGET_CLIP_MESSAGE)

        # No track mode
        empty_track = FakeTrack(name="Empty", devices=[])
        song = FakeSong(tracks=[empty_track])
        song.select_track(empty_track)
        self.make_controller(song=song)
        self.enter_steps()
        self.copy()
        self.assertEqual(self.last_status(), NO_TRACK_MODE_MESSAGE)

    def test_stale_copy_undo_metadata_dropped_on_clip_change(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)], clip_slots=2
        )
        other_slot = track.clip_slots[1]
        other_slot.create_clip(4.0)
        other_slot.clip.add_new_notes({"notes": [note(65, 0.0)]})
        self.make_controller(song=song)
        self.enter_steps()
        clip_a = track.clip_slots[0].clip
        self.extend(1)
        self.copy()
        self.assertEqual(len(clip_a.notes), 2)

        song.select_track(track, clip_slot_index=1)
        self.controller.handle(Refresh())
        self.tap("REVERSE")
        # Switch back to clip A: stale copy undo must not restore pending.
        song.select_track(track, clip_slot_index=0)
        self.controller.handle(Refresh())
        self.copy()
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)
        self.assertEqual(len(clip_a.notes), 2)

    def test_type_s_preset_gesture_does_not_trigger_copy(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        clip = self.clip_for(track)
        self.extend(1)
        self.bridge.events.clear()

        self.press("TYPE")
        self.press("S1")
        self.tap("ENCODER_PUSH")
        self.release("S1")
        self.release("TYPE")
        self.assertEqual(len(clip.notes), 1)
        self.assertEqual(self.bridge.events, [])

    def test_toggling_back_to_steps_with_pending_copy_shows_reminder(self):
        song, track, _device = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        self.make_controller(song=song)
        self.enter_steps()
        self.extend(1)
        self.tap("BROWSE")
        self.assertEqual(
            self.controller._handlers["SEQUENCER"].mode, "KEYS"
        )
        self.tap("BROWSE")
        self.assertEqual(
            self.last_status(),
            "F1: Pending page copy — "
            "S1 + Encoder Push copies P1 into P2",
        )

    def test_pending_copy_survives_track_switching(self):
        song, track_a, _device_a = make_melodic_song(
            4.0, [note(60, 0.0)]
        )
        device_b = FakeDevice(name="Drift")
        track_b = FakeTrack(
            name="Other", devices=[device_b], clip_slots_count=1
        )
        track_b.view.selected_device = device_b
        track_b.clip_slots[0].create_clip(4.0)
        track_b.clip_slots[0].clip.add_new_notes(
            {"notes": [note(65, 0.0)]}
        )
        song.tracks.append(track_b)
        self.make_controller(song=song)
        self.enter_steps()
        clip_a = track_a.clip_slots[0].clip
        self.extend(1)

        song.select_track(track_b)
        self.controller.handle(Refresh())
        self.assertEqual(self.steps.sequence_steps, 16)
        self.copy()
        self.assertEqual(self.last_status(), COPY_NOTHING_MESSAGE)

        song.select_track(track_a)
        self.controller.handle(Refresh())
        self.assertEqual(self.steps.sequence_steps, 32)
        self.assertEqual(
            self.last_status(),
            "F1: Pending page copy — "
            "S1 + Encoder Push copies P1 into P2",
        )
        self.copy()
        self.assertEqual(len(clip_a.notes), 2)

    def settle_display(self):
        self.surface.displays.clear()
        self.clock.advance(2.1)
        self.controller.tick()


if __name__ == "__main__":
    unittest.main()
