"""Controller event-seam tests for Keys mode humanization (tickets 37, 39).

Drives HidController with a fake bridge, fake Live and fake surface. With a
fixed seeded RNG and VEL 8 the outgoing bridge note-on velocities are exact:
Keys Melodic/Drum/Chords pad presses and encoder-push auditions each draw
their own triangular offset around PAD_VELOCITY 100. VEL 0 restores the
previous fixed 100 velocity and draws nothing from the RNG. Notes recorded on
an armed track travel through the fake Live clip with the varied velocities
the bridge emitted. Voicing Tilt tests assert exact played and auditioned
chord velocities for positive tilt, negative tilt through inversions and
octave-doubled roots, default TILT +6, and TILT 0 bypass.
"""

import random
import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import HidController
from F1HidMain.events import (
    ButtonPress,
    ButtonRelease,
    EncoderDelta,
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
    make_drum_rack,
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


def make_drum_song(populated=(36, 38, 40)):
    rack = make_drum_rack(populated)
    track = FakeTrack(name="Drums", devices=[rack], clip_slots_count=1)
    song = FakeSong(tracks=[track])
    song.select_track(track)
    return song, track


class ForbiddenRng:
    """RNG stub that fails if anything draws while VEL is 0."""

    def __init__(self):
        self.calls = 0

    def randint(self, low, high):
        self.calls += 1
        raise AssertionError("RNG drawn while VEL is 0")

    def random(self):
        self.calls += 1
        raise AssertionError("RNG drawn while VEL is 0")


class RecordingNoteBridge(FakeNoteBridge):
    """Test fake of Live's MIDI capture through the armed-track bridge.

    Live records the notes emitted by F1Bridge when session recording is
    armed and the selected track is armed; this fake appends each note-on to
    the armed clip with the exact velocity it received.
    """

    def __init__(self, song, track):
        super(RecordingNoteBridge, self).__init__()
        self._song = song
        self._track = track

    def send_note_on(self, note, velocity=100, channel=0):
        super(RecordingNoteBridge, self).send_note_on(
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


class HumanizationKeysTestCase(unittest.TestCase):
    def make_controller(
        self,
        song,
        velocity_variation=8,
        voicing_tilt=0,
        rng=None,
        bridge=None,
    ):
        self.song = song
        self.surface = FakeSurfaceOutput()
        self.logs = []
        self.clock = FakeClock()
        self.settings = SettingsStore(path=None)
        self.settings.set("VEL", velocity_variation)
        # Chord velocity tests exercise immediate chord notes; strum is
        # covered by the dedicated Chords-layer strum tests.
        self.settings.set("STRM", 0)
        if voicing_tilt is not None:
            self.settings.set("TILT", voicing_tilt)
        self.controller = HidController(
            backend=LomLiveBackend(song),
            surface=self.surface,
            log_message=self.logs.append,
            clock=self.clock,
            settings=self.settings,
            rng=rng,
        )
        self.bridge = bridge if bridge is not None else FakeNoteBridge()
        self.controller.set_bridge(self.bridge)
        return self.controller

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

    def encoder(self, delta):
        self.controller.handle(EncoderDelta(delta=delta))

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

    def last_status(self):
        return self.surface.statuses[-1] if self.surface.statuses else None


class KeysPadVelocityVariationTests(HumanizationKeysTestCase):
    def test_keys_melodic_pad_press_varies_velocity_with_fixed_seed(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_sequencer()
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.assertEqual(self.bridge.events, [("on", 60, 105, 0)])
        self.pad_release(pad)
        self.assertEqual(
            self.bridge.events,
            [("on", 60, 105, 0), ("off", 60, 0)],
        )

        # A repeated press draws a fresh offset for the same note.
        self.pad_press(pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 105, 0),
                ("off", 60, 0),
                ("on", 60, 101, 0),
            ],
        )

    def test_keys_drum_pad_press_sends_varied_velocity(self):
        song, _track = make_drum_song()
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_sequencer()
        self.bridge.events.clear()

        self.pad_press(keys_pad_index(0))
        self.assertEqual(self.bridge.events, [("on", 36, 105, 0)])
        self.pad_release(keys_pad_index(0))
        self.assertIn(("off", 36, 0), self.bridge.events)

        # Next note uses the next independent offset (base 100, +1).
        self.bridge.events.clear()
        self.pad_press(keys_pad_index(2))
        self.assertEqual(self.bridge.events, [("on", 38, 101, 0)])

    def test_keys_chord_pad_press_varies_each_note_independently(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 105, 0),
                ("on", 64, 101, 0),
                ("on", 67, 102, 0),
            ],
        )
        self.pad_release(pad)
        self.assertEqual(
            self.bridge.events[-3:],
            [("off", 60, 0), ("off", 64, 0), ("off", 67, 0)],
        )


class AuditionVelocityVariationTests(HumanizationKeysTestCase):
    def test_keys_melodic_encoder_push_audition_sends_varied_velocity(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_sequencer()
        self.bridge.events.clear()

        self.press("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events, [("short", 60, 105, 0, 0.25)]
        )

    def test_keys_chord_audition_varies_each_note_independently(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.press("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events,
            [
                ("short", 60, 105, 0, 0.25),
                ("short", 64, 101, 0, 0.25),
                ("short", 67, 102, 0, 0.25),
            ],
        )

    def test_keys_drum_encoder_push_audition_sends_varied_velocity(self):
        song, _track = make_drum_song()
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_sequencer()
        self.bridge.events.clear()

        self.press("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events, [("short", 36, 105, 0, 0.25)]
        )


class VelocityVariationSettingTests(HumanizationKeysTestCase):
    def test_zero_velocity_variation_restores_fixed_velocity_no_draws(self):
        song, _track = make_melodic_song()
        rng = ForbiddenRng()
        self.make_controller(song, velocity_variation=0, rng=rng)
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
            ],
        )
        self.pad_release(pad)
        self.bridge.events.clear()

        self.press("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events,
            [
                ("short", 60, 100, 0, 0.25),
                ("short", 64, 100, 0, 0.25),
                ("short", 67, 100, 0, 0.25),
            ],
        )
        self.assertEqual(rng.calls, 0)

    def test_velocity_variation_setting_applies_to_later_notes(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song, velocity_variation=8, rng=random.Random(2024)
        )
        self.enter_sequencer()
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.assertEqual(self.bridge.events, [("on", 60, 105, 0)])
        self.pad_release(pad)
        self.bridge.events.clear()

        self.settings.set("VEL", 0)
        self.pad_press(pad)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])


class RecordedHumanizedVelocityTests(HumanizationKeysTestCase):
    def test_recorded_keys_chord_notes_carry_varied_velocities(self):
        song, track = make_melodic_song(clip_slots_count=2)
        bridge = RecordingNoteBridge(song, track)
        self.make_controller(
            song,
            velocity_variation=8,
            rng=random.Random(2024),
            bridge=bridge,
        )
        self.enter_sequencer()
        self.enter_chords()
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        self.assertTrue(song.session_record)
        self.assertTrue(track.arm)
        slot = track.clip_slots[0]
        self.assertTrue(slot.has_clip)
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.pad_release(pad)

        bridge_on_velocities = [
            event[2] for event in self.bridge.events if event[0] == "on"
        ]
        self.assertEqual(bridge_on_velocities, [105, 101, 102])
        recorded = sorted(slot.clip.notes, key=lambda note: note.pitch)
        self.assertEqual([note.pitch for note in recorded], [60, 64, 67])
        self.assertEqual(
            [note.velocity for note in recorded], bridge_on_velocities
        )


class VoicingTiltKeysTests(HumanizationKeysTestCase):
    def test_chord_pad_positive_tilt_emphasizes_top_note_fixed_seed(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=6,
            rng=random.Random(2024),
        )
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 99, 0),
                ("on", 64, 95, 0),
                ("on", 67, 102, 0),
            ],
        )
        self.pad_release(pad)
        self.assertEqual(
            self.bridge.events[-3:],
            [("off", 60, 0), ("off", 64, 0), ("off", 67, 0)],
        )

    def test_chord_audition_positive_tilt_emphasizes_top_note_fixed_seed(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=6,
            rng=random.Random(2024),
        )
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()

        self.press("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events,
            [
                ("short", 60, 99, 0, 0.25),
                ("short", 64, 95, 0, 0.25),
                ("short", 67, 102, 0, 0.25),
            ],
        )

    def test_chord_pad_press_negative_tilt_emphasizes_inverted_root(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=-6,
            rng=random.Random(2024),
        )
        self.enter_sequencer()
        self.enter_chords()
        self.tap("S2")
        self.tap("S2")
        self.assertIn("second inversion", self.last_status())
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        # Second inversion C major: (67, 72, 76) with true root 60 now
        # carried by 72 in the middle of the voicing.
        self.pad_press(pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 67, 99, 0),
                ("on", 72, 101, 0),
                ("on", 76, 96, 0),
            ],
        )
        self.pad_release(pad)

    def test_chord_audition_negative_tilt_emphasizes_inverted_root(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=-6,
            rng=random.Random(2024),
        )
        self.enter_sequencer()
        self.enter_chords()
        self.tap("S2")
        self.tap("S2")
        self.assertIn("second inversion", self.last_status())
        self.bridge.events.clear()

        self.press("ENCODER_PUSH")
        self.assertEqual(
            self.bridge.events,
            [
                ("short", 67, 99, 0, 0.25),
                ("short", 72, 101, 0, 0.25),
                ("short", 76, 96, 0, 0.25),
            ],
        )

    def test_chord_doubled_octave_roots_keep_velocity_together(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=-6,
            rng=random.Random(2024),
        )
        self.enter_sequencer()
        self.enter_chords()
        for _ in range(7):
            self.tap("S1")
        self.assertIn("Chord formula 8 Octave", self.last_status())
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        # Octave formula (60, 72): both root pitches keep the base velocity.
        self.pad_press(pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 105, 0),
                ("on", 72, 101, 0),
            ],
        )
        self.pad_release(pad)

    def test_recorded_chord_notes_carry_tilted_velocities(self):
        song, track = make_melodic_song(clip_slots_count=2)
        bridge = RecordingNoteBridge(song, track)
        self.make_controller(
            song,
            velocity_variation=8,
            voicing_tilt=6,
            rng=random.Random(2024),
            bridge=bridge,
        )
        self.enter_sequencer()
        self.enter_chords()
        self.tap("CAPTURE")
        self.assertTrue(self.controller.recording)
        slot = track.clip_slots[0]
        self.assertTrue(slot.has_clip)
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.pad_release(pad)

        bridge_on_velocities = [
            event[2] for event in self.bridge.events if event[0] == "on"
        ]
        self.assertEqual(bridge_on_velocities, [99, 95, 102])
        recorded = sorted(slot.clip.notes, key=lambda note: note.pitch)
        self.assertEqual([note.pitch for note in recorded], [60, 64, 67])
        self.assertEqual(
            [note.velocity for note in recorded], bridge_on_velocities
        )

    def test_default_tilt_emphasizes_top_note(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song,
            velocity_variation=0,
            voicing_tilt=None,
            rng=ForbiddenRng(),
        )
        self.assertEqual(self.settings.voicing_tilt, 6)
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 94, 0),
                ("on", 64, 94, 0),
                ("on", 67, 100, 0),
            ],
        )
        self.pad_release(pad)

    def test_single_note_selection_skips_tilt(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song,
            velocity_variation=0,
            voicing_tilt=12,
            rng=ForbiddenRng(),
        )
        self.enter_sequencer()
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.assertEqual(self.bridge.events, [("on", 60, 100, 0)])
        self.pad_release(pad)

    def test_tilt_setting_applies_to_later_chords(self):
        song, _track = make_melodic_song()
        self.make_controller(
            song,
            velocity_variation=0,
            voicing_tilt=0,
            rng=ForbiddenRng(),
        )
        self.enter_sequencer()
        self.enter_chords()
        self.bridge.events.clear()
        pad = keys_pad_index(0)

        self.pad_press(pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 100, 0),
                ("on", 67, 100, 0),
            ],
        )
        self.pad_release(pad)
        self.bridge.events.clear()

        self.settings.set("TILT", -6)
        self.pad_press(pad)
        self.assertEqual(
            self.bridge.events,
            [
                ("on", 60, 100, 0),
                ("on", 64, 94, 0),
                ("on", 67, 94, 0),
            ],
        )
        self.pad_release(pad)


if __name__ == "__main__":
    unittest.main()
