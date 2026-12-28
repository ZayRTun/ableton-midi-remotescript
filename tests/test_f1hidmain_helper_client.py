"""F1HidHelper subprocess client and F1HidSurface frame-command tests.

Covers the helper process lifecycle (startup/READY handshake, line delivery,
quit/disconnect, restart) and the frame-command encoding the surface sends
over the helper's stdin (pad RGB, button brightness, bottom halves, display
masks, raw poke, clear, resend, ping).
"""

import os
import tempfile
import time
import unittest
from unittest import mock

from F1HidMain.feedback import LedState, PadColour
from F1HidMain.helper_client import F1HidHelper, F1HidSurface
from tests.fakes.f1hid import FakeHidHelper

FAKE_HELPER_SCRIPT = """#!/bin/sh
printf 'READY midi=IAC Driver Bus 1\\n'
while IFS= read -r line; do
  printf '%s\\n' "$line" >> '${LOG}'
  case "$line" in
    ping) printf 'PONG\\n' ;;
    quit) exit 0 ;;
    die) exit 0 ;;
  esac
done
"""


def write_fake_helper(directory, name="fake-helper", log_name="lines.log",
                      ready="READY midi=IAC Driver Bus 1", script=None):
    log_path = os.path.join(directory, log_name)
    if script is None:
        script = FAKE_HELPER_SCRIPT
    body = script.replace("${LOG}", log_path)
    if ready is not None:
        body = body.replace(
            "READY midi=IAC Driver Bus 1", ready, 1
        )
    path = os.path.join(directory, name)
    with open(path, "w") as handle:
        handle.write(body)
    os.chmod(path, 0o755)
    return path, log_path


def read_log_lines(log_path, minimum=1, timeout=2.0):
    deadline = time.monotonic() + timeout
    lines = []
    while time.monotonic() < deadline:
        if os.path.exists(log_path):
            with open(log_path) as handle:
                lines = handle.read().splitlines()
        if len(lines) >= minimum:
            break
        time.sleep(0.02)
    return lines


class FrameCommandTests(unittest.TestCase):
    def setUp(self):
        self.helper = FakeHidHelper("/fake/f1-hid-helper")
        self.helper.running = True
        self.statuses = []
        self.logs = []
        self.surface = F1HidSurface(
            self.helper,
            show_status=self.statuses.append,
            log_message=self.logs.append,
        )

    def test_pad_colour_sends_rgb_command(self):
        self.surface.set_pad_colour(0, PadColour.LAYER_SESSION)
        self.surface.set_pad_colour(15, PadColour.OFF)
        self.assertEqual(
            self.helper.lines,
            ["pad 0 0 127 0", "pad 15 0 0 0"],
        )

    def test_pad_colour_accepts_raw_rgb_tuple(self):
        self.surface.set_pad_colour(3, (10, 20, 30))
        self.assertEqual(self.helper.lines, ["pad 3 10 20 30"])

    def test_flash_pulse_schedule_sends_replace_and_pulse_commands(self):
        sent = self.surface.schedule_flash_pulses(
            [
                (3, 125, 50, 0, 127, 0),
                (15, 0, 50, 0, 127, 0),
                (99, 10, 50, 0, 127, 0),
            ]
        )
        self.assertTrue(sent)
        self.assertEqual(
            self.helper.lines,
            [
                "pulsereplace",
                "pulse 3 125 50 0 127 0",
                "pulse 15 0 50 0 127 0",
            ],
        )
        self.assertTrue(self.surface.schedule_flash_pulses([]))
        self.assertTrue(self.surface.clear_flash_pulses())
        self.assertEqual(
            self.helper.lines[-2:],
            ["pulsereplace", "pulseclear"],
        )

    def test_led_and_button_pulse_commands_and_scoped_clears(self):
        self.assertTrue(
            self.surface.append_led_pulses([(2, 375, 250, 127)])
        )
        self.assertTrue(
            self.surface.append_button_pulses(
                [("sync", 250, 100, 127)]
            )
        )
        self.assertEqual(
            self.helper.lines,
            ["ledpulse 2 375 250 127", "btnpulse sync 250 100 127"],
        )
        # Scoped clears only drop their own segment; all keeps the bare
        # legacy command shape.
        self.assertTrue(
            self.surface.clear_flash_pulses(("pads",))
        )
        self.assertEqual(self.helper.lines[-1], "pulseclear pads")
        self.assertTrue(
            self.surface.clear_flash_pulses(("buttons",))
        )
        self.assertEqual(self.helper.lines[-1], "pulseclear buttons")
        self.assertTrue(self.surface.clear_flash_pulses())
        self.assertEqual(self.helper.lines[-1], "pulseclear")
        # Invalid pulse targets are dropped silently.
        self.assertTrue(
            self.surface.append_led_pulses([(9, 0, 50, 127)])
        )
        self.assertTrue(
            self.surface.append_button_pulses(
                [("nope", 0, 50, 127)]
            )
        )
        self.assertEqual(self.helper.lines[-1], "pulseclear")

    def test_flash_pulse_append_queues_without_replacing(self):
        self.assertTrue(
            self.surface.append_flash_pulses([(3, 125, 50, 0, 127, 0)])
        )
        self.assertTrue(
            self.surface.append_flash_pulses([(15, 0, 50, 0, 127, 0)])
        )
        self.assertEqual(
            self.helper.lines,
            ["pulse 3 125 50 0 127 0", "pulse 15 0 50 0 127 0"],
        )

    def test_pad_colour_ignores_out_of_range_index(self):
        self.surface.set_pad_colour(-1, PadColour.WHITE)
        self.surface.set_pad_colour(16, PadColour.WHITE)
        self.assertEqual(self.helper.lines, [])

    def test_button_led_sends_lowercase_name_and_brightness(self):
        self.surface.set_button_led("SYNC", LedState.BRIGHT)
        self.surface.set_button_led("shift", LedState.DIM)
        self.surface.set_button_led("S4", LedState.OFF)
        self.assertEqual(
            self.helper.lines,
            ["btn sync 127", "btn shift 20", "btn s4 0"],
        )

    def test_button_led_ignores_unknown_button(self):
        self.surface.set_button_led("NOPE", LedState.BRIGHT)
        self.assertEqual(self.helper.lines, [])

    def test_bottom_leds_send_halves(self):
        self.surface.set_bottom_leds(1, LedState.DIM, LedState.OFF)
        self.surface.set_bottom_leds(4, LedState.BRIGHT, LedState.BRIGHT)
        self.assertEqual(
            self.helper.lines,
            ["bottom 1 20 0", "bottom 4 127 127"],
        )

    def test_bottom_leds_ignores_out_of_range_index(self):
        self.surface.set_bottom_leds(0, LedState.DIM, LedState.DIM)
        self.surface.set_bottom_leds(5, LedState.DIM, LedState.DIM)
        self.assertEqual(self.helper.lines, [])

    def test_display_sends_segment_masks_with_dots_and_brightness(self):
        # K = segments b,c,e,f,g; E = a,d,e,f,g (independent literals:
        # b=4, c=2, e=32, f=16, g=1 -> 55; a=8, d=64 -> 121).
        self.surface.show_display("K", "E")
        self.assertEqual(self.helper.lines, ["disp 55 121 0 0 127"])

    def test_display_dots_and_brightness(self):
        self.surface.show_display(
            "S", "t", left_dot=True, right_dot=True, brightness=60
        )
        self.assertEqual(self.helper.lines, ["disp 91 113 1 1 60"])

    def test_display_accepts_digit_characters(self):
        self.surface.show_display("1", "6")
        self.assertEqual(self.helper.lines, ["disp 6 123 0 0 127"])

    def test_display_clamps_brightness_and_masks(self):
        self.surface.show_display("-", "-", brightness=200)
        self.assertEqual(self.helper.lines, ["disp 1 1 0 0 127"])

    def test_clear_and_resend(self):
        self.surface.clear()
        self.surface.resend()
        self.assertEqual(self.helper.lines, ["clear", "resend"])

    def test_poke_raw_sends_offset_and_value(self):
        self.surface.poke_raw(21, 64)
        self.assertEqual(self.helper.lines, ["raw 21 64"])

    def test_poke_raw_ignores_out_of_range(self):
        self.surface.poke_raw(0, 64)
        self.surface.poke_raw(81, 64)
        self.surface.poke_raw(21, 128)
        self.surface.poke_raw(21, -1)
        self.assertEqual(self.helper.lines, [])

    def test_status_messages_are_forwarded(self):
        self.surface.show_status("F1: hello")
        self.assertEqual(self.statuses, ["F1: hello"])

    def test_repeated_frame_commands_are_deduplicated_until_changed(self):
        self.surface.set_pad_colour(0, PadColour.WHITE)
        self.surface.set_pad_colour(0, PadColour.WHITE)
        self.surface.set_pad_colour(0, PadColour.OFF)
        self.surface.set_button_led("SYNC", LedState.BRIGHT)
        self.surface.set_button_led("SYNC", LedState.BRIGHT)
        self.surface.set_button_led("SYNC", LedState.DIM)
        self.surface.set_bottom_leds(1, LedState.DIM, LedState.OFF)
        self.surface.set_bottom_leds(1, LedState.DIM, LedState.OFF)
        self.surface.set_bottom_leds(2, LedState.BRIGHT, LedState.DIM)
        self.surface.show_display("K", "E")
        self.surface.show_display("K", "E")
        self.surface.show_display("S", "t")
        self.assertEqual(
            self.helper.lines,
            [
                "pad 0 127 127 127",
                "pad 0 0 0 0",
                "btn sync 127",
                "btn sync 20",
                "bottom 1 20 0",
                "bottom 2 127 20",
                "disp 55 121 0 0 127",
                "disp 91 113 0 0 127",
            ],
        )
        self.surface.clear()
        # Clear resets the cache so the next state command is sent again.
        self.surface.set_pad_colour(0, PadColour.OFF)
        self.assertEqual(
            self.helper.lines[-2:], ["clear", "pad 0 0 0 0"]
        )

    def test_control_status_is_throttled_and_poll_flushes_latest(self):
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic",
            side_effect=[10.0, 10.01, 10.05],
        ):
            self.surface.show_control_status("F1: P0 — 10")
            self.surface.show_control_status("F1: P0 — 20")
            self.assertEqual(self.statuses, ["F1: P0 — 10"])
            self.surface.poll()
        self.assertEqual(
            self.statuses, ["F1: P0 — 10", "F1: P0 — 20"]
        )


class SurfaceRestartTests(unittest.TestCase):
    def setUp(self):
        self.helper = FakeHidHelper("/fake/f1-hid-helper")
        self.helper.running = True
        self.logs = []
        self.surface = F1HidSurface(
            self.helper, log_message=self.logs.append
        )

    def test_send_failure_marks_down_and_poll_restarts(self):
        self.helper.running = False
        self.surface.set_pad_colour(0, PadColour.WHITE)
        self.assertEqual(self.helper.closed, 1)
        self.assertIn(
            "F1HidMain: HID helper send failed; restart pending",
            self.logs,
        )
        self.assertTrue(self.surface.poll())
        self.surface.set_pad_colour(0, PadColour.WHITE)
        self.assertEqual(self.helper.lines, ["pad 0 127 127 127"])
        self.assertFalse(self.surface.poll())

    def test_restart_clears_frame_cache_and_resends_same_state(self):
        surface = F1HidSurface(
            self.helper,
            log_message=self.logs.append,
            restart_interval=0.0,
        )
        surface.set_pad_colour(0, PadColour.WHITE)
        self.assertEqual(self.helper.lines, ["pad 0 127 127 127"])
        self.helper.running = False
        self.assertTrue(surface.poll())
        surface.set_pad_colour(0, PadColour.WHITE)
        self.assertEqual(
            self.helper.lines,
            ["pad 0 127 127 127", "pad 0 127 127 127"],
        )

    def test_poll_restart_is_rate_limited(self):
        surface = F1HidSurface(
            self.helper, log_message=self.logs.append, restart_interval=2.0
        )
        self.helper.running = False
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=10.0
        ):
            self.assertTrue(surface.poll())
        self.helper.running = False
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=11.0
        ):
            self.assertFalse(surface.poll())
        self.assertEqual(self.helper.starts, 1)
        with mock.patch(
            "F1HidMain.helper_client.time.monotonic", return_value=13.0
        ):
            self.assertTrue(surface.poll())
        self.assertEqual(self.helper.starts, 2)

    def test_close_sends_quit_and_closes_helper(self):
        self.surface.close()
        self.assertEqual(self.helper.lines, ["quit"])
        self.assertEqual(self.helper.closed, 1)


class HelperProcessTests(unittest.TestCase):
    def test_missing_helper_path_fails_quickly(self):
        logs = []
        helper = F1HidHelper(
            "/nonexistent/f1-hid-helper", log_message=logs.append
        )
        self.assertFalse(helper.start())
        self.assertFalse(helper.is_running())
        self.assertTrue(logs)

    def test_start_reads_ready_and_parses_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            path, _ = write_fake_helper(directory)
            logs = []
            helper = F1HidHelper(path, log_message=logs.append)
            self.assertTrue(helper.start())
            self.assertTrue(helper.is_running())
            self.assertEqual(helper.destination_name, "IAC Driver Bus 1")
            helper.close()
            self.assertFalse(helper.is_running())

    def test_custom_destination_name_from_ready_line(self):
        with tempfile.TemporaryDirectory() as directory:
            path, _ = write_fake_helper(
                directory, ready="READY midi=VirtualOut"
            )
            helper = F1HidHelper(path)
            self.assertTrue(helper.start())
            self.assertEqual(helper.destination_name, "VirtualOut")
            helper.close()

    def test_start_failure_without_ready_line_is_logged(self):
        with tempfile.TemporaryDirectory() as directory:
            path, _ = write_fake_helper(
                directory, ready="BOOM something failed"
            )
            logs = []
            helper = F1HidHelper(path, log_message=logs.append)
            self.assertFalse(helper.start())
            self.assertFalse(helper.is_running())
            self.assertTrue(
                any("startup failed" in line for line in logs)
            )

    def test_immediate_exit_reports_stderr_promptly_without_timeout(self):
        script = (
            "#!/bin/sh\n"
            "printf 'error: no MIDI destination matches IAC Driver Bus 1\\n' >&2\n"
            "exit 1\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path, _ = write_fake_helper(directory, script=script)
            logs = []
            helper = F1HidHelper(
                path, log_message=logs.append, startup_timeout=5.0
            )
            started = time.monotonic()
            self.assertFalse(helper.start())
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 1.0)
            self.assertFalse(helper.is_running())
            self.assertTrue(
                any(
                    "helper startup failed" in line
                    and "no MIDI destination matches IAC Driver Bus 1"
                    in line
                    for line in logs
                ),
                logs,
            )
            self.assertFalse(
                any("timed out" in line for line in logs), logs
            )

    def test_empty_stdout_exit_is_reported_as_startup_failure(self):
        script = "#!/bin/sh\nexit 0\n"
        with tempfile.TemporaryDirectory() as directory:
            path, _ = write_fake_helper(directory, script=script)
            logs = []
            helper = F1HidHelper(
                path, log_message=logs.append, startup_timeout=5.0
            )
            started = time.monotonic()
            self.assertFalse(helper.start())
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 1.0)
            self.assertFalse(helper.is_running())
            self.assertTrue(
                any(
                    "helper startup failed" in line
                    and "exited before READY" in line
                    for line in logs
                ),
                logs,
            )
            self.assertFalse(
                any("timed out" in line for line in logs), logs
            )

    def test_non_ready_line_failure_log_includes_stderr(self):
        script = (
            "#!/bin/sh\n"
            "printf 'BOOM something failed\\n'\n"
            "printf 'error: MIDI destination unavailable\\n' >&2\n"
            "exit 1\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path, _ = write_fake_helper(directory, script=script)
            logs = []
            helper = F1HidHelper(
                path, log_message=logs.append, startup_timeout=5.0
            )
            started = time.monotonic()
            self.assertFalse(helper.start())
            self.assertLess(time.monotonic() - started, 1.0)
            self.assertFalse(helper.is_running())
            failure = [line for line in logs if "startup failed" in line]
            self.assertEqual(len(failure), 1, logs)
            self.assertIn("BOOM something failed", failure[0])
            self.assertIn(
                "error: MIDI destination unavailable", failure[0]
            )

    def test_valid_ready_handshake_is_not_blocked_by_exit_detection(self):
        with tempfile.TemporaryDirectory() as directory:
            path, _ = write_fake_helper(
                directory, ready="READY midi=IAC Driver Bus 1"
            )
            logs = []
            helper = F1HidHelper(
                path, log_message=logs.append, startup_timeout=5.0
            )
            self.assertTrue(helper.start())
            self.assertTrue(helper.is_running())
            self.assertEqual(helper.destination_name, "IAC Driver Bus 1")
            self.assertFalse(
                any("startup failed" in line for line in logs), logs
            )
            helper.close()

    def test_extra_args_are_passed_to_the_process(self):
        with tempfile.TemporaryDirectory() as directory:
            argv_log = os.path.join(directory, "argv.log")
            path, _ = write_fake_helper(directory)
            # Prepend an argv recorder by wrapping the fake helper.
            wrapper = os.path.join(directory, "wrapped-helper")
            with open(wrapper, "w") as handle:
                handle.write(
                    "#!/bin/sh\n"
                    "printf '%%s\\n' \"$*\" >> '%s'\n"
                    "exec '%s'\n" % (argv_log, path)
                )
            os.chmod(wrapper, 0o755)
            helper = F1HidHelper(
                wrapper, args=["--fps", "30"]
            )
            self.assertTrue(helper.start())
            helper.close()
            self.assertEqual(
                read_log_lines(argv_log), ["--fps 30"]
            )

    def test_send_line_reaches_helper_and_quit_stops_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path, log_path = write_fake_helper(directory)
            helper = F1HidHelper(path)
            self.assertTrue(helper.start())
            self.assertTrue(helper.send_line("pad 0 1 2 3"))
            self.assertTrue(helper.send_line("quit"))
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and helper.is_running():
                time.sleep(0.02)
            self.assertFalse(helper.is_running())
            self.assertEqual(
                read_log_lines(log_path, minimum=2), ["pad 0 1 2 3", "quit"]
            )

    def test_ping_sends_ping_and_waits_for_pong(self):
        with tempfile.TemporaryDirectory() as directory:
            path, log_path = write_fake_helper(directory)
            helper = F1HidHelper(path)
            surface = F1HidSurface(helper)
            self.assertTrue(helper.start())
            self.assertTrue(surface.ping())
            self.assertEqual(read_log_lines(log_path), ["ping"])
            helper.close()

    def test_ping_returns_false_without_pong_answer(self):
        with tempfile.TemporaryDirectory() as directory:
            path, _ = write_fake_helper(
                directory,
                script=FAKE_HELPER_SCRIPT.replace("ping) printf 'PONG\\n' ;;", ""),
            )
            helper = F1HidHelper(path)
            surface = F1HidSurface(helper, ping_timeout=0.3)
            self.assertTrue(helper.start())
            self.assertFalse(surface.ping())
            helper.close()

    def test_dead_helper_is_detected_and_restarted_by_poll(self):
        with tempfile.TemporaryDirectory() as directory:
            path, log_path = write_fake_helper(directory)
            logs = []
            helper = F1HidHelper(path, log_message=logs.append)
            surface = F1HidSurface(helper, log_message=logs.append)
            self.assertTrue(helper.start())
            self.assertTrue(helper.send_line("die"))
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and helper.is_running():
                time.sleep(0.02)
            self.assertFalse(helper.is_running())
            # A send to the dead helper fails and marks the surface down.
            self.assertFalse(surface.set_pad_colour(0, PadColour.WHITE))
            self.assertTrue(surface.poll())
            self.assertTrue(helper.is_running())
            self.assertTrue(surface.set_pad_colour(0, PadColour.WHITE))
            helper.close()


if __name__ == "__main__":
    unittest.main()
