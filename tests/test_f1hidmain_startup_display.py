"""Startup display: the F1 never boots blank.

When Ableton loads F1HidMain, ``HidController`` shows the startup layer
number (Session = 1 -> ``01``) as its initial transient. After the 2 s
transient expires the normal layer idle behavior applies: the Session send
slot when sends exist, or the last-transient fallback when Session has no
idle value.
"""

import unittest

from F1HidMain.backend import LomLiveBackend
from F1HidMain.controller import HidController
from F1HidMain.settings import SettingsStore
from tests.fakes.f1hid import FakeClock, FakeSurfaceOutput
from tests.fakes.live import FakeSong, FakeTrack

LAYER_SESSION_DISPLAY = ("0", "1", False, False)


class StartupDisplayTestCase(unittest.TestCase):
    def make_controller(self, with_sends=True):
        song = FakeSong(
            tracks=[FakeTrack(name="Synth", clip_slots_count=1)],
            return_tracks=(
                [FakeTrack(name="Return A", clip_slots_count=0)]
                if with_sends
                else []
            ),
        )
        self.song = song
        self.clock = FakeClock(0.0)
        self.surface = FakeSurfaceOutput()
        self.controller = HidController(
            backend=LomLiveBackend(song),
            surface=self.surface,
            log_message=lambda message: None,
            clock=self.clock,
            settings=SettingsStore(path=None),
        )
        return self.controller

    def display_parts(self):
        display = self.surface.last_display()
        return None if display is None else display[:4]


class StartupLayerDisplayTests(StartupDisplayTestCase):
    def test_construction_emits_session_layer_number_display(self):
        self.make_controller()
        self.assertEqual(self.display_parts(), LAYER_SESSION_DISPLAY)
        self.assertEqual(self.controller.display_value, 1)

    def test_no_sends_project_keeps_layer_number_after_transient(self):
        self.make_controller(with_sends=False)
        self.assertEqual(self.display_parts(), LAYER_SESSION_DISPLAY)
        self.clock.advance(3.0)
        self.controller.tick()
        self.assertEqual(self.display_parts(), LAYER_SESSION_DISPLAY)
        self.assertEqual(self.controller.display_value, 1)


if __name__ == "__main__":
    unittest.main()
