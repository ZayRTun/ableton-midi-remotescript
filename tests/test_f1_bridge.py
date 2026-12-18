import unittest

from tests.fakes.framework import (
    FakeCInstance,
    install_fake_framework,
    reset_fake_framework,
)
from tests.fakes.live import FakeSong

install_fake_framework()


class F1BridgeShellTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        import F1Bridge

        self.create_instance = F1Bridge.create_instance
        self.c_instance = FakeCInstance(FakeSong())
        self.bridge = self.create_instance(self.c_instance)

    def test_bridge_marks_itself_for_discovery(self):
        self.assertTrue(self.bridge.is_f1_note_bridge)

    def test_send_note_on_and_off_use_output_port(self):
        self.bridge.send_note_on(60, velocity=100, channel=0)
        self.bridge.send_note_off(60, channel=0)

        self.assertEqual(self.c_instance.sent_midi, [(0x90, 60, 100), (0x80, 60, 0)])

    def test_send_note_on_respects_channel_and_clamps_values(self):
        self.bridge.send_note_on(200, velocity=200, channel=2)
        self.bridge.send_note_on(-5, velocity=0, channel=1)

        self.assertEqual(
            self.c_instance.sent_midi,
            [(0x92, 127, 127), (0x91, 0, 1)],
        )

    def test_send_note_schedules_fixed_duration_note_off(self):
        self.bridge.send_note(62, velocity=90, channel=0, duration=0.25)

        self.assertEqual(self.c_instance.sent_midi, [(0x90, 62, 90)])
        self.assertEqual(len(self.bridge._tasks.tasks), 1)

        self.bridge._tasks.run_all()

        self.assertEqual(
            self.c_instance.sent_midi,
            [(0x90, 62, 90), (0x80, 62, 0)],
        )


if __name__ == "__main__":
    unittest.main()
