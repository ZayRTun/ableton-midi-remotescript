import unittest

from tests.fakes.framework import (
    FakeCInstance,
    install_fake_framework,
    reset_fake_framework,
)
from tests.fakes.live import FakeSong

install_fake_framework()


class FakeHelperMidiOutput:
    instances = []

    def __init__(self, helper_path, destination_substring):
        self.helper_path = helper_path
        self.destination_substring = destination_substring
        self.destination_name = "IAC Driver " + destination_substring
        self.messages = []
        FakeHelperMidiOutput.instances.append(self)

    def send_message(self, message):
        self.messages.append(tuple(message))


class F1BridgeShellTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        FakeHelperMidiOutput.instances = []
        import F1Bridge
        from F1Bridge import bridge as bridge_module

        self.bridge_module = bridge_module
        self.original_coremidi = bridge_module.HelperMidiOutput
        self.create_instance = F1Bridge.create_instance
        self.c_instance = FakeCInstance(FakeSong())

    def tearDown(self):
        self.bridge_module.HelperMidiOutput = self.original_coremidi

    def test_bridge_marks_itself_for_discovery(self):
        self.bridge_module.HelperMidiOutput = None
        bridge = self.create_instance(self.c_instance)
        self.assertTrue(bridge.is_f1_note_bridge)

    def test_helper_output_is_used_when_available(self):
        self.bridge_module.HelperMidiOutput = FakeHelperMidiOutput
        bridge = self.create_instance(self.c_instance)

        self.assertEqual(len(FakeHelperMidiOutput.instances), 1)
        output = FakeHelperMidiOutput.instances[0]
        self.assertEqual(output.destination_substring, "from_python")

        bridge.send_note_on(60, velocity=100, channel=0)
        bridge.send_note_off(60, channel=0)

        self.assertEqual(
            output.messages,
            [(0x90, 60, 100), (0x80, 60, 0)],
        )
        self.assertEqual(self.c_instance.sent_midi, [])

    def test_helper_output_respects_channel_and_clamps_values(self):
        self.bridge_module.HelperMidiOutput = FakeHelperMidiOutput
        bridge = self.create_instance(self.c_instance)
        output = FakeHelperMidiOutput.instances[0]

        bridge.send_note_on(200, velocity=200, channel=2)
        bridge.send_note_on(-5, velocity=0, channel=1)

        self.assertEqual(
            output.messages,
            [(0x92, 127, 127), (0x91, 0, 1)],
        )

    def test_helper_send_note_schedules_fixed_duration_note_off(self):
        self.bridge_module.HelperMidiOutput = FakeHelperMidiOutput
        bridge = self.create_instance(self.c_instance)
        output = FakeHelperMidiOutput.instances[0]

        bridge.send_note(62, velocity=90, channel=0, duration=0.25)

        self.assertEqual(output.messages, [(0x90, 62, 90)])
        self.assertEqual(len(bridge._tasks.tasks), 1)

        bridge._tasks.run_all()

        self.assertEqual(
            output.messages,
            [(0x90, 62, 90), (0x80, 62, 0)],
        )
        self.assertEqual(self.c_instance.sent_midi, [])

    def test_falls_back_to_control_surface_output_when_coremidi_unavailable(self):
        self.bridge_module.HelperMidiOutput = None
        bridge = self.create_instance(self.c_instance)

        bridge.send_note_on(60, velocity=100, channel=0)
        bridge.send_note_off(60, channel=0)

        self.assertEqual(
            self.c_instance.sent_midi,
            [(0x90, 60, 100), (0x80, 60, 0)],
        )

    def test_send_note_schedules_fixed_duration_note_off_on_fallback(self):
        self.bridge_module.HelperMidiOutput = None
        bridge = self.create_instance(self.c_instance)

        bridge.send_note(62, velocity=90, channel=0, duration=0.25)

        self.assertEqual(self.c_instance.sent_midi, [(0x90, 62, 90)])
        self.assertEqual(len(bridge._tasks.tasks), 1)

        bridge._tasks.run_all()

        self.assertEqual(
            self.c_instance.sent_midi,
            [(0x90, 62, 90), (0x80, 62, 0)],
        )

    def test_disconnect_releases_active_notes_before_closing(self):
        self.bridge_module.HelperMidiOutput = FakeHelperMidiOutput
        bridge = self.create_instance(self.c_instance)
        output = FakeHelperMidiOutput.instances[0]

        bridge.send_note_on(60, velocity=100, channel=0)
        bridge.send_note_on(62, velocity=100, channel=1)
        bridge.send_note(64, velocity=100, channel=0, duration=0.25)
        bridge.disconnect()

        self.assertEqual(
            output.messages,
            [
                (0x90, 60, 100),
                (0x91, 62, 100),
                (0x90, 64, 100),
                (0x80, 60, 0),
                (0x80, 64, 0),
                (0x81, 62, 0),
            ],
        )

    def test_helper_send_failure_restarts_helper_once_and_retries(self):
        class FlakyHelperMidiOutput:
            instances = []

            def __init__(self, helper_path, destination_substring):
                self.helper_path = helper_path
                self.destination_substring = destination_substring
                self.destination_name = "IAC Driver " + destination_substring
                self.messages = []
                self.fail_next = len(FlakyHelperMidiOutput.instances) == 0
                FlakyHelperMidiOutput.instances.append(self)

            def send_message(self, message):
                if self.fail_next:
                    self.fail_next = False
                    raise RuntimeError("helper died")
                self.messages.append(tuple(message))

            def close(self):
                pass

        self.bridge_module.HelperMidiOutput = FlakyHelperMidiOutput
        bridge = self.create_instance(self.c_instance)
        self.assertTrue(bridge.is_available)

        bridge.send_note_on(60, velocity=100, channel=0)

        self.assertEqual(len(FlakyHelperMidiOutput.instances), 2)
        self.assertEqual(
            FlakyHelperMidiOutput.instances[1].messages,
            [(0x90, 60, 100)],
        )
        self.assertEqual(self.c_instance.sent_midi, [])
        self.assertIn("F1Bridge: helper restarted", self.c_instance.logs)

        bridge.disconnect()
        self.assertFalse(bridge.is_available)

    def test_coremidi_init_failure_logs_and_falls_back(self):
        class FailingHelperMidiOutput:
            def __init__(self, helper_path, destination_substring):
                raise RuntimeError("no IAC destination")

        self.bridge_module.HelperMidiOutput = FailingHelperMidiOutput
        bridge = self.create_instance(self.c_instance)

        self.assertIn(
            "F1Bridge: helper init failed: no IAC destination",
            self.c_instance.logs,
        )
        bridge.send_note_on(64, velocity=100, channel=0)
        self.assertEqual(self.c_instance.sent_midi, [(0x90, 64, 100)])


if __name__ == "__main__":
    unittest.main()
