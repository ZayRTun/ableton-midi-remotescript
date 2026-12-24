import os
import tempfile
import time
import unittest
from unittest import mock

from F1Main.feedback import LedState, PadColour
from F1Main.hid_transport import (
    F1HidHelper,
    F1HidOutput,
    pad_colour_rgb,
)
from F1Main.palette import (
    F1BaseColour,
    IndexedPadColour,
    PadFlashState,
)
from tests.fakes.framework import (
    FakeCInstance,
    install_fake_framework,
    reset_fake_framework,
)
from tests.fakes.live import FakeSong

install_fake_framework()


class FakeHelper:
    def __init__(self):
        self.lines = []
        self.running = True
        self.closed = 0
        self.starts = 0

    def is_running(self):
        return self.running

    def start(self):
        self.starts += 1
        self.running = True
        return True

    def send_line(self, line):
        if not self.running:
            return False
        self.lines.append(line)
        return True

    def close(self):
        self.closed += 1
        self.running = False


class PadColourRgbTests(unittest.TestCase):
    def test_off_is_black(self):
        self.assertEqual(pad_colour_rgb(PadColour.OFF), (0, 0, 0))

    def test_bright_is_brighter_than_dim(self):
        for dim, bright in (
            (PadColour.DIM_GREEN, PadColour.BRIGHT_GREEN),
            (PadColour.DIM_CYAN, PadColour.CYAN),
            (PadColour.DIM_VIOLET, PadColour.BRIGHT_VIOLET),
        ):
            dim_rgb = pad_colour_rgb(dim)
            bright_rgb = pad_colour_rgb(bright)
            self.assertGreater(max(bright_rgb), max(dim_rgb))
            self.assertGreater(sum(bright_rgb), sum(dim_rgb))

    def test_indexed_pad_colour_uses_base_rgb_and_state(self):
        bright = pad_colour_rgb(
            IndexedPadColour(F1BaseColour.RED, PadFlashState.BRIGHT)
        )
        dim = pad_colour_rgb(
            IndexedPadColour(F1BaseColour.RED, PadFlashState.DIM)
        )
        black = pad_colour_rgb(
            IndexedPadColour(F1BaseColour.BLACK, PadFlashState.BRIGHT)
        )
        self.assertGreater(bright[0], dim[0])
        self.assertEqual(bright[1], bright[2])
        self.assertEqual(black, (0, 0, 0))

    def test_rgb_values_stay_in_seven_bit_range(self):
        for colour in PadColour:
            for channel in pad_colour_rgb(colour):
                self.assertGreaterEqual(channel, 0)
                self.assertLessEqual(channel, 127)


class F1HidOutputTests(unittest.TestCase):
    def setUp(self):
        self.helper = FakeHelper()
        self.statuses = []
        self.logs = []
        self.output = F1HidOutput(
            self.helper,
            show_status=self.statuses.append,
            log_message=self.logs.append,
            restart_interval=0.0,
        )

    def test_pad_colour_sends_page_and_rgb_command(self):
        self.output.set_pad_colour(0, PadColour.BRIGHT_GREEN)
        self.output.set_pad_colour(15, PadColour.DIM_BLUE, page="shift")

        self.assertEqual(len(self.helper.lines), 2)
        first = self.helper.lines[0].split()
        self.assertEqual(first[0:3], ["pad", "basic", "12"])
        r, g, b = (int(value) for value in first[3:6])
        self.assertTrue(0 <= r <= 127 and 0 <= g <= 127 and 0 <= b <= 127)
        self.assertEqual(self.helper.lines[1].split()[0:3], ["pad", "shift", "15"])

    def test_basic_page_pad_indices_flip_vertically_for_hid(self):
        self.output.set_pad_colour(0, PadColour.OFF, page="basic")
        self.output.set_pad_colour(12, PadColour.OFF, page="basic")
        self.output.set_pad_colour(3, PadColour.OFF, page="basic")
        self.output.set_pad_colour(0, PadColour.OFF, page="shift")
        targets = [
            (line.split()[1], line.split()[2]) for line in self.helper.lines
        ]
        self.assertEqual(
            targets,
            [
                ("basic", "12"),
                ("basic", "0"),
                ("basic", "15"),
                ("shift", "0"),
            ],
        )

    def test_pad_colour_ignores_bad_index_and_page(self):
        self.output.set_pad_colour(-1, PadColour.BRIGHT_GREEN)
        self.output.set_pad_colour(16, PadColour.BRIGHT_GREEN)
        self.output.set_pad_colour(0, PadColour.BRIGHT_GREEN, page="other")
        self.assertEqual(self.helper.lines, [])

    def test_button_led_sends_lowercase_name_and_brightness(self):
        self.output.set_button_led("BROWSE", LedState.BRIGHT)
        self.output.set_button_led("S4", LedState.DIM, page="shift")
        self.output.set_button_led("S1", LedState.OFF, page="shift")
        self.output.set_button_led("NOPE", LedState.BRIGHT)
        self.output.set_button_led("SHIFT", LedState.BRIGHT)

        self.assertEqual(
            self.helper.lines,
            [
                "btn basic browse 127",
                "btn shift s4 20",
                "btn shift s1 0",
            ],
        )

    def test_display_sends_page_value_and_ignores_none(self):
        self.output.show_display(16)
        self.output.show_display(None)
        self.output.show_display(0, page="shift")

        self.assertEqual(
            self.helper.lines,
            ["display basic 16", "display shift 0"],
        )

    def test_status_messages_are_forwarded(self):
        self.output.show_status("hello")
        self.assertEqual(self.statuses, ["hello"])

    def test_send_failure_marks_down_and_poll_restarts(self):
        self.helper.running = False
        self.output.set_pad_colour(0, PadColour.BRIGHT_GREEN)
        self.assertTrue(self.output._down)
        self.assertEqual(self.helper.closed, 1)
        self.assertEqual(self.logs[-1], "F1Main: HID helper send failed; restart pending")

        self.assertTrue(self.output.poll())
        self.assertFalse(self.output._down)
        self.assertEqual(self.helper.starts, 1)
        self.assertEqual(self.logs[-1], "F1Main: HID helper restarted")

        self.output.set_pad_colour(0, PadColour.BRIGHT_GREEN)
        self.assertEqual(len(self.helper.lines), 1)
        self.assertFalse(self.output.poll())

    def test_poll_restart_is_rate_limited(self):
        output = F1HidOutput(
            self.helper,
            log_message=self.logs.append,
            restart_interval=2.0,
        )
        self.helper.running = False
        with mock.patch(
            "F1Main.hid_transport.time.monotonic", return_value=10.0
        ):
            self.assertTrue(output.poll())
        self.assertEqual(self.helper.starts, 1)
        self.helper.running = False
        with mock.patch(
            "F1Main.hid_transport.time.monotonic", return_value=11.0
        ):
            self.assertFalse(output.poll())
        self.assertEqual(self.helper.starts, 1)
        with mock.patch(
            "F1Main.hid_transport.time.monotonic", return_value=13.0
        ):
            self.assertTrue(output.poll())
        self.assertEqual(self.helper.starts, 2)

    def test_close_closes_helper(self):
        self.output.close()
        self.assertEqual(self.helper.closed, 1)


class F1HidHelperProcessTests(unittest.TestCase):
    def test_missing_helper_path_fails_quickly(self):
        helper = F1HidHelper("/nonexistent/f1-hid-helper")
        self.assertFalse(helper.start())

    def test_starts_reads_ready_sends_lines_and_closes(self):
        with tempfile.TemporaryDirectory() as directory:
            log_path = os.path.join(directory, "lines.txt")
            script_path = os.path.join(directory, "fake-helper")
            script = (
                "#!/bin/sh\n"
                "printf 'READY midi=IAC Driver Bus 1\\n'\n"
                "while IFS= read -r line; do\n"
                f"  printf '%s\\n' \"$line\" >> '{log_path}'\n"
                "done\n"
            )
            with open(script_path, "w") as handle:
                handle.write(script)
            os.chmod(script_path, 0o755)

            logs = []
            helper = F1HidHelper(
                script_path,
                destination="IAC Driver Bus 1",
                log_message=logs.append,
            )
            self.assertTrue(helper.start())
            self.assertTrue(helper.is_running())
            self.assertEqual(helper.destination_name, "IAC Driver Bus 1")
            self.assertTrue(helper.send_line("ping"))
            self.assertTrue(helper.send_line("display basic 12"))

            deadline = time.monotonic() + 2.0
            lines = []
            while time.monotonic() < deadline:
                if os.path.exists(log_path):
                    with open(log_path) as handle:
                        lines = handle.read().splitlines()
                if len(lines) >= 2:
                    break
                time.sleep(0.02)
            self.assertEqual(lines, ["ping", "display basic 12"])
            helper.close()
            self.assertFalse(helper.is_running())


class FakeSpawnedHelper:
    instances = []

    def __init__(self, helper_path, destination, log_message=None):
        self.helper_path = helper_path
        self.destination = destination
        self.destination_name = "IAC Driver Bus 1"
        self.lines = []
        self.running = True
        self.closed = 0
        self.starts = 0
        self.log_message = log_message
        FakeSpawnedHelper.instances.append(self)

    def start(self):
        self.starts += 1
        self.running = True
        return True

    def is_running(self):
        return self.running

    def send_line(self, line):
        if not self.running:
            return False
        self.lines.append(line)
        return True

    def close(self):
        self.closed += 1
        self.running = False


class F1MainHidShellTests(unittest.TestCase):
    def setUp(self):
        reset_fake_framework()
        import F1Bridge
        import F1Main
        from F1Bridge import bridge as bridge_module
        from F1Main import main as main_module

        self.bridge_module = bridge_module
        self.main_module = main_module
        self._original_bridge_helper = bridge_module.HelperMidiOutput
        self._original_hid_helper = main_module.F1HidHelper
        self._original_hid_output = main_module.F1HidOutput
        bridge_module.HelperMidiOutput = None
        main_module.F1HidHelper = FakeSpawnedHelper
        FakeSpawnedHelper.instances = []
        self.addCleanup(
            setattr, bridge_module, "HelperMidiOutput", self._original_bridge_helper
        )
        self.addCleanup(
            setattr, main_module, "F1HidHelper", self._original_hid_helper
        )
        self.addCleanup(
            setattr, main_module, "F1HidOutput", self._original_hid_output
        )
        self.create_main = F1Main.create_instance
        self.c_instance = FakeCInstance(FakeSong())

    def test_shell_uses_hid_output_and_sends_both_pages(self):
        from F1Main.hid_transport import F1HidOutput

        main = self.create_main(self.c_instance)
        self.assertIsInstance(main._output, F1HidOutput)
        self.assertEqual(len(FakeSpawnedHelper.instances), 1)
        helper = FakeSpawnedHelper.instances[0]
        self.assertIn("F1Main: transport=hid destination='IAC Driver Bus 1'", self.c_instance.logs)
        helper.lines.clear()
        main._controller.resend_all_feedback()
        self.assertTrue(any(line.startswith("pad basic ") for line in helper.lines))
        self.assertTrue(any(line.startswith("pad shift ") for line in helper.lines))
        self.assertTrue(any(line.startswith("btn basic ") for line in helper.lines))
        self.assertTrue(any(line.startswith("btn shift ") for line in helper.lines))
        main.disconnect()
        self.assertEqual(helper.closed, 1)

    def test_poll_restarts_helper_and_resends_full_feedback(self):
        main = self.create_main(self.c_instance)
        helper = FakeSpawnedHelper.instances[0]
        main._controller._show_display(5)
        main._controller._shift_display.show(7)
        helper.lines.clear()
        helper.running = False
        main._output._restart_interval = 0.0
        # Make the next send fail and trigger the down state, then poll.
        main._output.set_pad_colour(0, PadColour.BRIGHT_GREEN)
        self.assertEqual(helper.lines, [])
        main._poll_playback()
        self.assertEqual(helper.starts, 2)
        self.assertTrue(any(line.startswith("pad basic ") for line in helper.lines))
        self.assertTrue(any(line.startswith("pad shift ") for line in helper.lines))
        self.assertIn("display basic 5", helper.lines)
        self.assertIn("display shift 7", helper.lines)
        main.disconnect()

    def test_falls_back_to_midi_output_when_helper_start_fails(self):
        class FailingHelper(FakeSpawnedHelper):
            def start(self):
                self.starts += 1
                return False

        self.main_module.F1HidHelper = FailingHelper
        main = self.create_main(self.c_instance)
        from F1Main.midi_output import F1MidiOutput

        self.assertIsInstance(main._output, F1MidiOutput)
        self.assertTrue(
            any(
                "HID helper unavailable" in message
                for message in self.c_instance.logs
            )
        )
        main.disconnect()



if __name__ == "__main__":
    unittest.main()
