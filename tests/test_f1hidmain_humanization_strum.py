"""Controller event-seam tests for Chords-layer Strum (ticket 40).

Drives HidController with a fake bridge, fake Live, fake surface and FakeClock.
The Chords layer played pad note-ons and encoder-push auditions are staggered
low-to-high by the STRM setting (default 12 ms per note, range 0-25 ms): the
lowest note sounds on press, each later note on the tick where its deadline
is due. Deadlines are processed on both the controller tick (50 ms poll) and
the fast Keys note tick (~16 ms). STRM 0 bypasses scheduling entirely. Early
pad release, Keys/Steps mode switch, layer switch/SHIFT overlay, and the
TYPE+ENCODER_PUSH panic gesture cancel pending note-ons, release fired notes,
and never sound late or stuck notes. With CAPTURE recording armed, bridge and
recorded clip notes preserve the stagger.
"""

import random
import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import HidController
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    PadPress,
    PadRelease,
)
from F1HidMain.sequencer_keys import keys_pad_index
from F1HidMain.settings import SettingsStore
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import (
    FakeDevice,
    FakeDeviceParameter,
    FakeSong,
    FakeTrack,
)
from tests.fakes.surface import FakeNoteBridge


def make_melodic_song(clip_slots_count=1):
    device = FakeDevice(
        name="Drift",
        parameters=[
            FakeDeviceParameter(
                name="P%d" % index, value=0.5, min=0.0, max=1.0
            )
            for index in range(8)
        ],
    )
    track = FakeTrack(
        name="Synth",
        devices=[device],
        clip_slots_count=clip_slots_count,
    )
    track.view.selected_device = device
    song = FakeSong(
        tracks=[track],
        root_note=0,
        scale_name="Major",
        scale_intervals=(0, 2, 4, 5, 7, 9, 11),
    )
    song.select_track(track)
    return song, track


class StrumBridge(FakeNoteBridge):
    def __init__(self):
        super(StrumBridge, self).__init__()
        self.release_all_calls = 0

    def release_all_notes(self):
        self.release_all_calls += 1
        self.events.append(("release_all",))


class RecordingStrumBridge(StrumBridge):
    def __init__(self, song, track):
        super(RecordingStrumBridge, self).__init__()
        self._song = song
        self._track = track

    def send_note_on(self, note, velocity=100, channel=0):
        super(RecordingStrumBridge, self).send_note_on(
            note, velocity, channel
        )
        if not (self._song.session_record and self._track.arm):
            return
        slot = self._track.clip_slots[0]
        clip = slot.clip
        if clip is None:
            return
        clip.add_new_notes(
            {
                "notes": [
                    {
                        "pitch": int(note),
                        "start_time": 0.0,
                        "duration": 0.25,
                        "velocity": int(velocity),
                    }
                ]
            }
        )


class StrumTestCase(unittest.TestCase):
    def make_controller(
        self,
        song=None,
        track=None,
        strum_ms=None,
        velocity_variation=0,
        voicing_tilt=0,
        rng=None,
        bridge=None,
    ):
        if song is None:
            song, track = make_melodic_song()
        self.song = song
        self.track = track
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = FakeClock()
        self.settings = SettingsStore(path=None)
        self.settings.set("VEL", velocity_variation)
        self.settings.set("TILT", voicing_tilt)
        if strum_ms is not None:
            self.settings.set("STRM", strum_ms)
        self.controller = HidController(
            backend=LomLiveBackend(song),
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
            settings=self.settings,
            rng=rng,
        )
        self.bridge = bridge if bridge is not None else StrumBridge()
        self.controller.set_bridge(self.bridge)
        self.chord_pad = keys_pad_index(0)
        return self.controller

    @property
    def sequencer(self):
        return self.controller._handlers["SEQUENCER"]

    @property
    def keys(self):
        return self.sequencer._keys

    def press(self, name):
        self.controller.handle(ButtonPress(name=name))

    def release(self, name):
        self.controller.handle(ButtonRelease(name=name))

    def tap(self, name):
        self.press(name)
        self.release(name)

    def pad_press(self, hardware_index):
        self.controller.handle(PadPress(index=hardware_index))

    def pad_release(self, hardware_index):
        self.controller.handle(PadRelease(index=hardware_index))

    def tick(self, seconds=0.0):
        if seconds:
            self.clock.advance(seconds)
        self.controller.tick()

    def fast_tick(self, seconds=0.0):
        if seconds:
            self.clock.advance(seconds)
        self.controller.tick_keys_notes()

    def enter_sequencer(self):
        self.press("SHIFT")
        self.pad_press(3)
        self.pad_release(3)
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "SEQUENCER")

    def enter_chords(self):
        self.tap("TYPE")
        self.assertIn(
            "Chords picker",
            self.surface.statuses[-1] if self.surface.statuses else "",
        )


class StrumSchedulingTests(StrumTestCase):
    def test_default_strm_staggers_chord_notes_low_to_high_on_tick(self):
        self.make_controller()
        self.assertEqual(self.settings.strum_ms, 12)
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])

        self.tick(0.011)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])

        self.tick(0.001)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 100, 0), ("on", 64, 100, 0)],
        )

        self.tick(0.011)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 100, 0), ("on", 64, 100, 0)],
        )

        self.tick(0.001)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
            ],
        )

        # Note-offs are never delayed by the strum.
        self.pad_release(self.chord_pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
                ("off", 60, 0),
                ("off", 64, 0),
                ("off", 67, 0),
            ],
        )
        self.tick(1.0)
        self.assertEqual(len(self.bridge.events), 6)

    def test_custom_strm_uses_fast_keys_tick_path(self):
        self.make_controller(strum_ms=5)
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])

        self.fast_tick(0.005)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 100, 0), ("on", 64, 100, 0)],
        )
        self.fast_tick(0.005)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
            ],
        )
        self.pad_release(self.chord_pad)
        self.assertEqual(
            self.bridge.events[-3:],
            [("off", 60, 0), ("off", 64, 0), ("off", 67, 0)],
        )

    def test_audition_strum_orders_and_staggers_short_notes(self):
        self.make_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.tap("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events, [("short", 60, 100, 0, 0.25)]
        )

        self.tick(0.012)
        self.assertEqual(
            self.bridge.events,
            [("short", 60, 100, 0, 0.25), ("short", 64, 100, 0, 0.25)],
        )
        self.tick(0.012)
        self.assertEqual(
            self.bridge.events,
            [
                ("short", 60, 100, 0, 0.25),
                ("short", 64, 100, 0, 0.25),
                ("short", 67, 100, 0, 0.25),
            ],
        )

    def test_strm_zero_sends_chord_and_audition_immediately(self):
        self.make_controller(strum_ms=0)
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
            ],
        )
        self.tick(1.0)
        self.fast_tick(1.0)
        self.assertEqual(len(self.bridge.events), 3)
        self.pad_release(self.chord_pad)
        self.assertEqual(
            self.bridge.events[-3:],
            [("off", 60, 0), ("off", 64, 0), ("off", 67, 0)],
        )

        self.bridge.events.clear()
        self.tap("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events,
            [
                ("short", 60, 100, 0, 0.25),
                ("short", 64, 100, 0, 0.25),
                ("short", 67, 100, 0, 0.25),
            ],
        )


class StrumCancellationTests(StrumTestCase):
    def test_early_pad_release_cancels_pending_and_releases_fired(self):
        self.make_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.tick(0.012)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 100, 0), ("on", 64, 100, 0)],
        )

        # Release before the final note's 24 ms deadline.
        self.pad_release(self.chord_pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("off", 60, 0),
                ("off", 64, 0),
            ],
        )
        self.assertFalse(self.sequencer.has_held_state())

        # No late notes or stray note-offs on later ticks.
        self.tick(0.1)
        self.fast_tick(0.1)
        self.assertEqual(len(self.bridge.events), 4)
        self.assertNotIn(("on", 67, 100, 0), self.bridge.events)
        self.assertNotIn(("off", 67, 0), self.bridge.events)

    def test_immediate_pad_release_before_any_tick_cancels_remaining(self):
        self.make_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])
        self.pad_release(self.chord_pad)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 100, 0), ("off", 60, 0)],
        )
        self.tick(0.1)
        self.fast_tick(0.1)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 100, 0), ("off", 60, 0)],
        )

    def test_mode_switch_cancels_pending_strum_notes(self):
        self.make_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])

        self.tap("BROWSE")
        self.assertEqual(self.sequencer.mode, "STEPS")
        self.assertIn(("off", 60, 0), self.bridge.events)
        self.assertNotIn(("on", 64, 100, 0), self.bridge.events)
        self.assertNotIn(("on", 67, 100, 0), self.bridge.events)
        self.assertNotIn(("off", 64, 0), self.bridge.events)
        self.assertNotIn(("off", 67, 0), self.bridge.events)

        events_before = list(self.bridge.events)
        self.tick(0.1)
        self.fast_tick(0.1)
        self.assertEqual(self.bridge.events, events_before)

    def test_audition_mode_switch_cancels_pending_audition_notes(self):
        self.make_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.tap("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events, [("short", 60, 100, 0, 0.25)]
        )

        self.tap("BROWSE")
        self.assertEqual(self.sequencer.mode, "STEPS")
        events_before = list(self.bridge.events)
        self.tick(0.1)
        self.fast_tick(0.1)
        self.assertEqual(self.bridge.events, events_before)
        self.assertNotIn(
            ("short", 64, 100, 0, 0.25), self.bridge.events
        )
        self.assertNotIn(
            ("short", 67, 100, 0, 0.25), self.bridge.events
        )

    def test_layer_switch_and_shift_overlay_cancel_pending_strum(self):
        self.make_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])

        # Opening SHIFT discards held state, then pad 0 switches to SESSION.
        self.press("SHIFT")
        self.assertIn(("off", 60, 0), self.bridge.events)
        self.pad_press(0)
        self.pad_release(0)
        self.release("SHIFT")
        self.assertEqual(self.controller.active_layer, "SESSION")
        self.assertNotIn(("on", 64, 100, 0), self.bridge.events)
        self.assertNotIn(("on", 67, 100, 0), self.bridge.events)

        events_before = list(self.bridge.events)
        self.tick(0.1)
        self.fast_tick(0.1)
        self.assertEqual(self.bridge.events, events_before)

    def test_panic_cancels_pending_strum_and_releases_all(self):
        self.make_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.release_all_calls = 0
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])

        self.press("TYPE")
        self.press("ENCODER_PUSH")
        self.assertEqual(self.bridge.release_all_calls, 1)
        self.assertIn(("off", 60, 0), self.bridge.events)
        self.assertIn(("release_all",), self.bridge.events)
        self.assertNotIn(("on", 64, 100, 0), self.bridge.events)
        self.assertNotIn(("on", 67, 100, 0), self.bridge.events)
        self.assertFalse(self.sequencer.has_held_state())

        events_before = list(self.bridge.events)
        self.tick(0.1)
        self.fast_tick(0.1)
        self.assertEqual(self.bridge.events, events_before)
        self.release("ENCODER_PUSH")
        self.release("TYPE")


class RecordedStrumTests(StrumTestCase):
    def test_recorded_chord_preserves_strum_stagger_across_ticks(self):
        song, track = make_melodic_song(clip_slots_count=2)
        bridge = RecordingStrumBridge(song, track)
        self.make_controller(song=song, track=track, bridge=bridge)
        self.enter_sequencer()
        self.enter_chords()
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(song.session_record)
        self.assertTrue(track.arm)
        slot = track.clip_slots[0]
        self.assertTrue(slot.has_clip)
        self.assertEqual(slot.clip.notes, [])
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.assertEqual(
            [event for event in self.bridge.events if event[0] == "on"],
            [("on", 60, 100, 0)],
        )
        self.assertEqual(
            [note.pitch for note in slot.clip.notes], [60]
        )

        self.tick(0.012)
        self.assertEqual(
            [event for event in self.bridge.events if event[0] == "on"],
            [("on", 60, 100, 0), ("on", 64, 100, 0)],
        )
        self.assertEqual(
            [note.pitch for note in slot.clip.notes], [60, 64]
        )

        self.tick(0.012)
        self.assertEqual(
            [event for event in self.bridge.events if event[0] == "on"],
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
            ],
        )
        recorded = sorted(slot.clip.notes, key=lambda note: note.pitch)
        self.assertEqual(
            [note.pitch for note in recorded], [60, 64, 67]
        )
        self.assertEqual(
            [note.velocity for note in recorded], [100, 100, 100]
        )
        self.pad_release(self.chord_pad)
        self.assertIn(("off", 60, 0), self.bridge.events)
        self.assertIn(("off", 64, 0), self.bridge.events)
        self.assertIn(("off", 67, 0), self.bridge.events)


class StrumHumanizationCompositionTests(StrumTestCase):
    """Event-seam integration: Voicing Tilt + VEL + STRM together."""

    def make_humanized_controller(self):
        return self.make_controller(
            velocity_variation=8,
            voicing_tilt=6,
            rng=random.Random(2024),
        )

    def test_chord_pad_tilt_velocity_and_strum_apply_together(self):
        self.make_humanized_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        # Positive tilt 6 keeps the top note at 100 and lowers 60 and 64
        # to 94; VEL 8 then draws 99, 95, 102 with the fixed seed. Strum
        # schedules those shaped+varied velocities low-to-high.
        self.pad_press(self.chord_pad)
        self.assertEqual(self.bridge.events, [("on", 60, 99, 0)])

        self.tick(0.012)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 99, 0), ("on", 64, 95, 0)],
        )
        self.tick(0.012)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 99, 0),
                ("on", 64, 95, 0),
                ("on", 67, 102, 0),
            ],
        )

        # Note-offs are immediate for every fired note.
        self.pad_release(self.chord_pad)
        self.assertEqual(
            self.bridge.events[-3:],
            [("off", 60, 0), ("off", 64, 0), ("off", 67, 0)],
        )

    def test_chord_audition_tilt_velocity_and_strum_apply_together(self):
        self.make_humanized_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.tap("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events, [("short", 60, 99, 0, 0.25)]
        )
        self.tick(0.012)
        self.assertEqual(
            self.bridge.events,
            [("short", 60, 99, 0, 0.25), ("short", 64, 95, 0, 0.25)],
        )
        self.tick(0.012)
        self.assertEqual(
            self.bridge.events,
            [
                ("short", 60, 99, 0, 0.25),
                ("short", 64, 95, 0, 0.25),
                ("short", 67, 102, 0, 0.25),
            ],
        )

    def test_mixed_humanization_early_release_cancels_pending_strum(self):
        self.make_humanized_controller()
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.pad_press(self.chord_pad)
        self.tick(0.012)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 99, 0), ("on", 64, 95, 0)],
        )

        # Release before the top note's 24 ms deadline cancels it and
        # releases only the notes already fired.
        self.pad_release(self.chord_pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 99, 0),
                ("on", 64, 95, 0),
                ("off", 60, 0),
                ("off", 64, 0),
            ],
        )
        self.assertFalse(self.sequencer.has_held_state())

        events_before = list(self.bridge.events)
        self.tick(0.1)
        self.fast_tick(0.1)
        self.assertEqual(self.bridge.events, events_before)
        self.assertNotIn(("on", 67, 102, 0), self.bridge.events)
        self.assertNotIn(("off", 67, 0), self.bridge.events)


if __name__ == "__main__":
    unittest.main()
