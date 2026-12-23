import unittest

from F1Main.controller import (
    OVERLAY_ACTIVE_MESSAGE,
    TYPE_HOLD_SECONDS,
    MelodicPickerMode,
    OverlayMode,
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
from tests.fakes.live import (
    FakeClip,
    FakeDevice,
    FakeSong,
    FakeTrack,
)
from tests.fakes.surface import FakeNoteBridge
from tests.fixtures import FakeClock, build_controller


class NoChromaticClip(FakeClip):
    @property
    def scale_name(self):
        return self._scale_name

    @scale_name.setter
    def scale_name(self, value):
        if value == "Chromatic":
            raise RuntimeError("Chromatic unsupported by Live clip")
        FakeClip.scale_name.fset(self, value)


CATALOG = [
    ("Major", [0, 2, 4, 5, 7, 9, 11]),
    ("Minor", [0, 2, 3, 5, 7, 8, 10]),
    ("Dorian", [0, 2, 3, 5, 7, 9, 10]),
    ("Major Pentatonic", [0, 2, 4, 7, 9]),
    ("Chromatic", list(range(12))),
]


def _make_song(tracks, root_note=0, scale_name="Major"):
    song = FakeSong(
        tracks=tracks,
        root_note=root_note,
        scale_name=scale_name,
        scale_intervals=dict(CATALOG)[scale_name],
        scale_catalog=CATALOG,
    )
    for track in tracks:
        track._song = song
    return song


def _make_track(name="Synth", slots=2):
    track = FakeTrack(name=name, devices=[FakeDevice(name="Drift")], clip_slots_count=slots)
    return track


def _tap_type(controller):
    controller.handle(ButtonPress(name="TYPE"))
    controller.handle(ButtonRelease(name="TYPE"))


def _enter_overlay(controller, clock):
    controller.handle(ButtonPress(name="TYPE"))
    clock.advance(TYPE_HOLD_SECONDS)
    controller.tick()
    controller.handle(ButtonRelease(name="TYPE"))


def _choose_chromatic(controller, clock):
    _enter_overlay(controller, clock)
    controller.handle(ButtonPress(name="S4"))
    controller.handle(EncoderDelta(delta=-1))


class ClipScaleSelectionTests(unittest.TestCase):
    def test_selected_clip_scale_and_root_are_written_without_touching_song_or_other_clip(self):
        track = _make_track(slots=2)
        clip_a = FakeClip(4.0, scale_name="Major", root_note=0)
        clip_b = FakeClip(4.0, scale_name="Dorian", root_note=2)
        track.clip_slots[0]._clip = clip_a
        track.clip_slots[1]._clip = clip_b
        song = _make_song([track], root_note=0, scale_name="Major")
        clip_a._song = song
        clip_b._song = song
        song.select_track(track, clip_slot_index=0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)

        self.assertEqual(controller.scale_name, "Major")
        self.assertEqual(controller.scale_root_note, 0)

        _enter_overlay(controller, clock)
        controller.handle(PadPress(index=4))
        controller.handle(PadRelease(index=4))
        self.assertEqual(clip_a.root_note, 4)
        self.assertEqual(song.root_note, 0)
        self.assertEqual(clip_b.root_note, 2)

        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(clip_a.scale_name, "Minor")
        self.assertEqual(controller.scale_name, "Minor")
        self.assertEqual(clip_b.scale_name, "Dorian")
        self.assertEqual(song.scale_name, "Major")

        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())
        self.assertEqual(controller.scale_name, "Dorian")
        self.assertEqual(controller.scale_root_note, 2)
        self.assertEqual(song.scale_name, "Major")

    def test_existing_clip_with_notes_is_adopted_not_overwritten(self):
        track = _make_track(slots=2)
        clip_a = FakeClip(4.0, scale_name="Minor", root_note=0)
        clip_a.add_new_notes({"notes": [{"pitch": 63, "start_time": 0.0, "duration": 0.25, "velocity": 100}]})
        clip_b = FakeClip(4.0, scale_name="Dorian", root_note=2)
        track.clip_slots[0]._clip = clip_a
        track.clip_slots[1]._clip = clip_b
        song = _make_song([track])
        clip_a._song = song
        clip_b._song = song
        song.select_track(track, clip_slot_index=0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        self.assertEqual(controller.scale_name, "Minor")

        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())
        self.assertEqual(controller.scale_name, "Dorian")
        song.select_track(track, clip_slot_index=0)
        controller.handle(Refresh())
        self.assertEqual(controller.scale_name, "Minor")
        self.assertEqual(clip_a.root_note, 0)
        self.assertEqual(clip_a.scale_name, "Minor")
        self.assertEqual([note.pitch for note in clip_a.notes], [63])


class PendingClipScaleTests(unittest.TestCase):
    def test_pending_scale_survives_empty_slots_and_new_clip_in_another_track_inherits_it(self):
        bass_track = _make_track("Bass", slots=1)
        chord_track = _make_track("Chords", slots=1)
        bass_clip = FakeClip(4.0, scale_name="Minor", root_note=0)
        bass_track.clip_slots[0]._clip = bass_clip
        song = _make_song([bass_track, chord_track])
        bass_clip._song = song
        song.select_track(bass_track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        self.assertEqual(controller.scale_name, "Minor")

        song.select_track(chord_track, 0)
        controller.handle(Refresh())
        self.assertEqual(controller.scale_name, "Minor")
        self.assertEqual(controller.working_scale_name, "Minor")

        chord_track.clip_slots[0].create_clip(4.0)
        new_clip = chord_track.clip_slots[0].clip
        self.assertEqual(new_clip.scale_name, "Major")
        controller.tick()
        self.assertEqual(new_clip.scale_name, "Minor")
        self.assertEqual(new_clip.root_note, 0)
        self.assertEqual(song.scale_name, "Major")

    def test_steps_clip_creation_writes_pending_scale_before_adding_notes(self):
        track = _make_track(slots=1)
        song = _make_song([track], root_note=0, scale_name="Major")
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        _enter_overlay(controller, clock)
        controller.handle(EncoderDelta(delta=1))
        self.assertEqual(controller.scale_name, "Minor")
        _tap_type(controller)

        controller.handle(PadPress(index=6))
        controller.handle(PadRelease(index=6))
        self.assertEqual(controller.active_selection.notes, (63,))
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(controller.pad_mode, PadMode.STEPS)
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))

        clip = track.clip_slots[0].clip
        self.assertEqual(clip.scale_name, "Minor")
        self.assertEqual(clip.root_note, 0)
        self.assertEqual(
            [(note.pitch, note.start_time) for note in clip.notes],
            [(63, 0.0)],
        )
        self.assertEqual(song.scale_name, "Major")

    def test_capture_recording_on_empty_slot_writes_pending_scale(self):
        track = _make_track(slots=1)
        song = _make_song([track], root_note=0, scale_name="Major")
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=FakeNoteBridge(), clock=clock
        )
        _enter_overlay(controller, clock)
        controller.handle(EncoderDelta(delta=1))
        _tap_type(controller)

        controller.handle(ButtonPress(name="CAPTURE"))
        controller.handle(ButtonRelease(name="CAPTURE"))
        clip = track.clip_slots[0].clip
        self.assertIsNotNone(clip)
        self.assertEqual(clip.scale_name, "Minor")
        self.assertEqual(clip.root_note, 0)

    def test_direct_selection_of_new_empty_clip_inherits_pending_scale(self):
        track_a = _make_track("A", slots=1)
        track_b = _make_track("B", slots=1)
        clip_a = FakeClip(4.0, scale_name="Minor", root_note=0)
        track_a.clip_slots[0]._clip = clip_a
        song = _make_song([track_a, track_b])
        clip_a._song = song
        song.select_track(track_a, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        self.assertEqual(controller.scale_name, "Minor")

        # Newly created clip in track B has Live's default Song scale.
        track_b.clip_slots[0].create_clip(4.0)
        new_clip = track_b.clip_slots[0].clip
        song.select_track(track_b, 0)
        controller.handle(Refresh())
        self.assertEqual(new_clip.scale_name, "Minor")
        self.assertEqual(controller.scale_name, "Minor")

    def test_pending_chromatic_without_clip_uses_local_mode_when_clip_is_created(self):
        track = _make_track(slots=1)
        song = _make_song([track], root_note=0, scale_name="Major")
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        _choose_chromatic(controller, clock)
        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual(controller.display_value, 5)
        _tap_type(controller)
        controller.handle(PadPress(index=9))
        controller.handle(PadRelease(index=9))

        controller.handle(ButtonPress(name="BROWSE"))
        controller.handle(PadPress(index=2))
        controller.handle(PadRelease(index=2))
        clip = track.clip_slots[0].clip
        self.assertIsNotNone(clip)
        # Live has no Chromatic scale; clip keeps song default raw scale.
        self.assertEqual(clip.scale_name, "Major")
        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual([note.pitch for note in clip.notes], [62])
        self.assertEqual(song.scale_name, "Major")


class LocalChromaticSelectionTests(unittest.TestCase):
    def test_switching_to_another_clip_with_same_raw_scale_exits_local_mode(self):
        track = _make_track(slots=2)
        clip_a = NoChromaticClip(4.0, scale_name="Major", root_note=0)
        clip_b = NoChromaticClip(4.0, scale_name="Major", root_note=0)
        clip_b.add_new_notes(
            {"notes": [{"pitch": 60, "start_time": 0.0, "duration": 0.25, "velocity": 100}]}
        )
        track.clip_slots[0]._clip = clip_a
        track.clip_slots[1]._clip = clip_b
        song = _make_song([track])
        clip_a._song = song
        clip_b._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        _choose_chromatic(controller, clock)
        self.assertEqual(controller.scale_name, "Chromatic")

        song.select_track(track, clip_slot_index=1)
        controller.handle(Refresh())
        self.assertEqual(controller.scale_name, "Major")

    def test_pending_chromatic_does_not_apply_to_existing_clip_with_notes(self):
        track_a = _make_track("A", slots=1)
        track_b = _make_track("B", slots=1)
        clip_b = FakeClip(4.0, scale_name="Dorian", root_note=2)
        clip_b.add_new_notes(
            {"notes": [{"pitch": 64, "start_time": 0.0, "duration": 0.25, "velocity": 100}]}
        )
        track_b.clip_slots[0]._clip = clip_b
        song = _make_song([track_a, track_b])
        clip_b._song = song
        song.select_track(track_a, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        _choose_chromatic(controller, clock)
        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual(controller.working_scale_name, "Chromatic")

        song.select_track(track_b, 0)
        controller.handle(Refresh())
        self.assertEqual(controller.scale_name, "Dorian")
        self.assertEqual(controller.scale_root_note, 2)


class LocatorWrapperIdentityTests(unittest.TestCase):
    def test_fresh_lom_slot_wrappers_with_same_ptr_do_not_clear_local_chromatic(self):
        class SlotWrapper:
            def __init__(self, ptr):
                self._live_ptr = ptr

        track = _make_track(slots=1)
        clip = FakeClip(4.0, scale_name="Major", root_note=0)
        track.clip_slots[0]._clip = clip
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        backend.selected_clip_slot = lambda: SlotWrapper(4242)
        controller.handle(Refresh())
        _choose_chromatic(controller, clock)
        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual(controller.display_value, 5)

        # Every refresh sees a new Python wrapper for the same Live slot.
        controller.handle(Refresh())
        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual(controller.display_value, 5)
        clip.root_note = 2
        controller.tick()
        self.assertEqual(controller.scale_name, "Chromatic")
        self.assertEqual(controller.scale_root_note, 2)


class ExternalClipChangeTests(unittest.TestCase):
    def test_external_clip_scale_and_root_change_detected_by_poll(self):
        track = _make_track(slots=2)
        clip = FakeClip(4.0, scale_name="Major", root_note=0)
        track.clip_slots[0]._clip = clip
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        self.assertEqual(controller.scale_name, "Major")

        clip.scale_name = "Dorian"
        clip.root_note = 2
        controller.tick()
        self.assertEqual(controller.scale_name, "Dorian")
        self.assertEqual(controller.scale_root_note, 2)
        self.assertEqual(controller.active_selection.notes, (62,))


class StatusBarInfoTests(unittest.TestCase):
    def test_actions_show_informational_status_messages(self):
        track = _make_track(slots=1)
        clip = FakeClip(4.0, scale_name="Major", root_note=0)
        track.clip_slots[0]._clip = clip
        song = _make_song([track])
        clip._song = song
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(
            song=song, bridge=FakeNoteBridge(), clock=clock
        )

        _tap_type(controller)
        self.assertIn("F1: Chords picker", surface.status_messages[-1])
        self.assertIn("C Major", surface.status_messages[-1])

        controller.handle(ButtonPress(name="S1"))
        self.assertIn("Chord formula 2 Seventh", surface.status_messages[-1])
        controller.handle(ButtonPress(name="S2"))
        self.assertIn("Chord inversion 1", surface.status_messages[-1])

        _enter_overlay(controller, clock)
        self.assertIn("Scale/Key overlay", surface.status_messages[-1])
        controller.handle(PadPress(index=1))
        controller.handle(PadRelease(index=1))
        self.assertIn("Root C# (2)", surface.status_messages[-1])
        controller.handle(ButtonPress(name="BROWSE"))
        self.assertEqual(surface.status_messages[-1], OVERLAY_ACTIVE_MESSAGE)

        _tap_type(controller)
        self.assertIn("Chords picker", surface.status_messages[-1])
        controller.handle(PadPress(index=0))
        controller.handle(PadRelease(index=0))
        self.assertIn("Chord F#2 (degree 4)", surface.status_messages[-1])
        self.assertIn("C# Major", surface.status_messages[-1])

    def test_new_clip_inheritance_message_and_error_precedence(self):
        track = _make_track(slots=1)
        song = _make_song([track])
        song.select_track(track, 0)
        clock = FakeClock()
        controller, surface, logs, backend = build_controller(song=song, clock=clock)
        _enter_overlay(controller, clock)
        controller.handle(EncoderDelta(delta=1))
        _tap_type(controller)
        clip = FakeClip(4.0, scale_name="Major", root_note=0)
        track.clip_slots[0]._clip = clip
        clip._song = song
        controller.tick()
        self.assertIn("New clip inherited", surface.status_messages[-1])
        self.assertIn("C Minor", surface.status_messages[-1])
        self.assertEqual(controller.scale_name, "Minor")


if __name__ == "__main__":
    unittest.main()
