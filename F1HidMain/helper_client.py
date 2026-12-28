"""Helper subprocess client and frame-command surface for F1HidMain.

``F1HidHelper`` owns the dumb Rust HID helper process: it launches the
binary (no ``--midi``; the helper sends input to the fixed IAC destination
by default), waits for the ``READY midi=<destination>`` handshake on
stdout, and forwards frame commands over stdin.

``F1HidSurface`` implements the ``SurfaceOutput`` protocol by encoding
frame commands, and owns helper restart rate limiting: ``poll()`` returns
True after a successful restart so the controller can resend full
feedback.
"""

from __future__ import absolute_import

import os
import select
import subprocess
import time
from collections import deque

from .display import glyph_mask
from .feedback import BUTTON_LED_BRIGHTNESS, LedState

DEFAULT_DESTINATION = "IAC Driver Bus 1"
HELPER_FILENAME = "f1-hid-helper"
HELPER_STARTUP_TIMEOUT_SECONDS = 5.0
HELPER_RESTART_INTERVAL_SECONDS = 2.0
HELPER_PING_TIMEOUT_SECONDS = 1.0
CONTROL_STATUS_MIN_INTERVAL_SECONDS = 0.04

# Button LED names accepted by the helper's ``btn`` command.
BUTTON_LED_NAMES = frozenset(
    (
        "browse",
        "size",
        "type",
        "reverse",
        "shift",
        "capture",
        "quant",
        "sync",
        "s1",
        "s2",
        "s3",
        "s4",
    )
)

PAD_COUNT = 16
OUTPUT_REPORT_BYTES = 80


def _pulse_scope_tokens(scopes):
    """Normalize a pulse-clear scope to helper ``pulseclear`` tokens."""
    if isinstance(scopes, str):
        scopes = (scopes,)
    tokens = []
    for scope in scopes or ():
        token = str(scope).lower()
        if token not in ("all", "pads", "leds", "buttons"):
            continue
        if token == "all":
            return ()
        tokens.append(token)
    if scopes is None:
        return ()
    return tuple(tokens)


def _clamp7(value):
    return max(0, min(127, int(value)))


def _display_token_mask(token):
    if isinstance(token, int):
        token = str(token)
    if len(token) != 1:
        raise ValueError("display token must be one character")
    return glyph_mask(token)


class F1HidHelper:
    """Owns the helper subprocess and its stdin/stdout pipes."""

    def __init__(
        self,
        helper_path,
        log_message=None,
        startup_timeout=HELPER_STARTUP_TIMEOUT_SECONDS,
        restart_interval=HELPER_RESTART_INTERVAL_SECONDS,
        args=None,
    ):
        self._helper_path = helper_path
        self._log_message = (
            log_message if log_message is not None else (lambda message: None)
        )
        self._startup_timeout = startup_timeout
        self.restart_interval = restart_interval
        self._args = list(args) if args else []
        self._process = None
        self._destination_name = DEFAULT_DESTINATION
        self._read_buffer = b""
        self._lines = deque()
        self._stdout_open = False

    @property
    def destination_name(self):
        return self._destination_name

    def is_running(self):
        process = self._process
        if process is None:
            return False
        if process.poll() is None:
            return True
        # The helper died: reap it and release its pipes.
        self._stop_process(process)
        if self._process is process:
            self._process = None
        return False

    def start(self):
        """Launch the helper and wait for its READY handshake."""
        if self.is_running():
            return True
        previous = self._process
        self._process = None
        if previous is not None:
            self._stop_process(previous)
        if not os.path.isfile(self._helper_path):
            self._log_message(
                "F1HidMain: HID helper not found at %s" % self._helper_path
            )
            return False
        try:
            process = subprocess.Popen(
                [self._helper_path] + self._args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
            )
        except Exception as error:
            self._log_message("F1HidMain: helper launch failed: %s" % error)
            return False
        self._process = process
        self._read_buffer = b""
        self._lines = deque()
        self._stdout_open = True
        line = self._wait_line(self._startup_timeout)
        if line is None:
            exited = not self._stdout_open or process.poll() is not None
            if exited:
                detail = self._startup_exit_detail(process)
                self._stop_process(process)
                self._process = None
                self._log_message(
                    "F1HidMain: helper startup failed: %s" % detail
                )
            else:
                error = self._read_stderr(process)
                self._stop_process(process)
                self._process = None
                message = "F1HidMain: helper startup timed out"
                if error:
                    message += ": %s" % error
                self._log_message(message)
            return False
        if not line.startswith("READY"):
            error = self._read_stderr(process)
            detail = " ".join(
                part for part in (line.strip(), error.strip()) if part
            )
            self._stop_process(process)
            self._process = None
            self._log_message(
                "F1HidMain: helper startup failed: %s" % detail
            )
            return False
        if "midi=" in line:
            parsed = line.split("midi=", 1)[1].strip()
            if parsed and parsed != "none":
                self._destination_name = parsed
        return True

    def send_line(self, line):
        process = self._process
        if process is None or process.poll() is not None:
            return False
        data = (line + "\n").encode("ascii", "replace")
        try:
            process.stdin.write(data)
            process.stdin.flush()
            return True
        except Exception:
            self._stop_process(process)
            if self._process is process:
                self._process = None
            return False

    def read_line(self, timeout=0.0):
        """Return the next stdout line, waiting up to ``timeout`` seconds."""
        return self._wait_line(timeout)

    def close(self):
        process = self._process
        self._process = None
        self._stop_process(process)

    def _wait_line(self, timeout):
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            self._drain_stdout()
            if self._lines:
                return self._lines.popleft()
            if not self._stdout_open:
                return None
            process = self._process
            if process is not None and process.poll() is not None:
                # The helper exited; drain any buffered stdout before
                # reporting failure instead of waiting out the timeout.
                self._drain_stdout()
                if self._lines:
                    return self._lines.popleft()
                self._stdout_open = False
                return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self._select_stdout(min(remaining, 0.05))

    def _select_stdout(self, timeout):
        process = self._process
        if process is None or not self._stdout_open:
            return
        try:
            ready, _, _ = select.select(
                [process.stdout], [], [], timeout
            )
        except Exception:
            self._stdout_open = False
            return
        if ready:
            self._drain_stdout()

    def _drain_stdout(self):
        process = self._process
        if process is None or not self._stdout_open:
            return
        while True:
            try:
                ready, _, _ = select.select([process.stdout], [], [], 0)
                if not ready:
                    return
                chunk = os.read(process.stdout.fileno(), 4096)
            except (OSError, ValueError, TypeError):
                self._stdout_open = False
                return
            if not chunk:
                # EOF: the helper exited.
                self._stdout_open = False
                return
            self._read_buffer += chunk
            self._split_lines()

    def _split_lines(self):
        while b"\n" in self._read_buffer:
            line, _, rest = self._read_buffer.partition(b"\n")
            self._read_buffer = rest
            text = line.decode("utf-8", "replace").strip()
            if text:
                self._lines.append(text)

    def _startup_exit_detail(self, process):
        """Describe a helper that exited/closed stdout before READY."""
        exit_code = process.poll()
        if exit_code is None:
            try:
                exit_code = process.wait(timeout=0.2)
            except Exception:
                exit_code = None
        error = self._read_stderr(process)
        if error:
            if exit_code not in (None, 0):
                return "%s (exit code %s)" % (error, exit_code)
            return error
        if exit_code is not None:
            return "helper exited before READY (exit code %s)" % exit_code
        return "helper closed stdout before READY"

    def _read_stderr(self, process):
        if process is None or process.stderr is None:
            return ""
        chunks = []
        deadline = time.monotonic() + 0.2
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                ready, _, _ = select.select(
                    [process.stderr], [], [], min(remaining, 0.05)
                )
                if not ready:
                    break
                data = os.read(process.stderr.fileno(), 4096)
                if not data:
                    break
                chunks.append(data)
        except Exception:
            pass
        return b"".join(chunks).decode("utf-8", "replace").strip()

    def _stop_process(self, process):
        if process is None:
            return
        for stream_name in ("stdin", "stdout", "stderr"):
            try:
                stream = getattr(process, stream_name, None)
                if stream is not None:
                    stream.close()
            except Exception:
                pass
        try:
            process.wait(timeout=0.5)
        except Exception:
            try:
                process.terminate()
                process.wait(timeout=0.5)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
        self._stdout_open = False


class F1HidSurface:
    """SurfaceOutput implementation that sends frame commands to the helper."""

    __module__ = __name__

    def __init__(
        self,
        helper,
        show_status=None,
        log_message=None,
        restart_interval=None,
        ping_timeout=HELPER_PING_TIMEOUT_SECONDS,
    ):
        self._helper = helper
        self._show_status = (
            show_status if show_status is not None else (lambda message: None)
        )
        self._log_message = (
            log_message if log_message is not None else (lambda message: None)
        )
        if restart_interval is None:
            restart_interval = getattr(
                helper, "restart_interval", HELPER_RESTART_INTERVAL_SECONDS
            )
        self._restart_interval = restart_interval
        self._ping_timeout = ping_timeout
        self._last_restart_attempt = -restart_interval
        self._last_failure_log_at = -restart_interval
        self._down = False
        self._last_control_status_at = -CONTROL_STATUS_MIN_INTERVAL_SECONDS
        self._pending_control_status = None
        self._pad_cache = {}
        self._button_cache = {}
        self._bottom_cache = {}
        self._display_cache = None

    def _reset_frame_cache(self):
        self._pad_cache.clear()
        self._button_cache.clear()
        self._bottom_cache.clear()
        self._display_cache = None

    def note_initial_start_failure(self):
        """Record a failed startup attempt so the first restart is rate-limited."""
        self._down = True
        self._last_restart_attempt = time.monotonic()
        self._last_failure_log_at = self._last_restart_attempt

    def _log_failure(self, message):
        now = time.monotonic()
        if now - self._last_failure_log_at < self._restart_interval:
            return
        self._last_failure_log_at = now
        self._log_message(message)
        self._show_status(message)

    def _mark_down(self):
        self._down = True
        self._reset_frame_cache()
        try:
            self._helper.close()
        except Exception:
            pass

    def _send(self, line):
        if self._helper is None or self._down:
            return False
        try:
            sent = self._helper.send_line(line)
        except Exception as error:
            self._mark_down()
            self._log_message(
                "F1HidMain: HID helper send failed; restart pending: %r"
                % (error,)
            )
            self._show_status(
                "F1HidMain: HID helper send failed; restart pending"
            )
            return False
        if not sent:
            self._mark_down()
            self._log_message(
                "F1HidMain: HID helper send failed; restart pending"
            )
            self._show_status(
                "F1HidMain: HID helper send failed; restart pending"
            )
            return False
        return True

    # -- SurfaceOutput protocol -------------------------------------------

    def set_pad_colour(self, index, colour):
        if not 0 <= index < PAD_COUNT:
            return False
        rgb = colour.rgb if hasattr(colour, "rgb") else tuple(colour)
        if len(rgb) != 3:
            return False
        red, green, blue = (_clamp7(channel) for channel in rgb)
        line = "pad %d %d %d %d" % (index, red, green, blue)
        if self._pad_cache.get(index) == line:
            return True
        sent = self._send(line)
        if sent:
            self._pad_cache[index] = line
        return sent

    def set_button_led(self, name, state):
        token = str(name).lower()
        if token not in BUTTON_LED_NAMES:
            return False
        value = BUTTON_LED_BRIGHTNESS.get(state)
        if value is None:
            return False
        line = "btn %s %d" % (token, value)
        if self._button_cache.get(token) == line:
            return True
        sent = self._send(line)
        if sent:
            self._button_cache[token] = line
        return sent

    def set_bottom_leds(self, index, a, b):
        if not 1 <= index <= 4:
            return False
        first = BUTTON_LED_BRIGHTNESS.get(a)
        second = BUTTON_LED_BRIGHTNESS.get(b)
        if first is None or second is None:
            return False
        line = "bottom %d %d %d" % (index, first, second)
        if self._bottom_cache.get(index) == line:
            return True
        sent = self._send(line)
        if sent:
            self._bottom_cache[index] = line
        return sent

    def show_display(
        self,
        left,
        right,
        left_dot=False,
        right_dot=False,
        brightness=127,
    ):
        try:
            left_mask = _display_token_mask(left)
            right_mask = _display_token_mask(right)
        except (KeyError, ValueError):
            return False
        line = "disp %d %d %d %d %d" % (
            left_mask,
            right_mask,
            1 if left_dot else 0,
            1 if right_dot else 0,
            _clamp7(brightness),
        )
        if self._display_cache == line:
            return True
        sent = self._send(line)
        if sent:
            self._display_cache = line
        return sent

    def show_status(self, message):
        self._pending_control_status = None
        self._show_status(message)

    def show_control_status(self, message):
        """Throttle high-rate knob/fader value updates to the Live status bar."""
        now = time.monotonic()
        if (
            now - self._last_control_status_at
            >= CONTROL_STATUS_MIN_INTERVAL_SECONDS
        ):
            self._last_control_status_at = now
            self._pending_control_status = None
            self._show_status(message)
        else:
            self._pending_control_status = message

    def _flush_control_status(self):
        pending = self._pending_control_status
        if pending is None:
            return
        now = time.monotonic()
        if (
            now - self._last_control_status_at
            < CONTROL_STATUS_MIN_INTERVAL_SECONDS
        ):
            return
        self._pending_control_status = None
        self._last_control_status_at = now
        self._show_status(pending)

    def _pulse_line(self, pulse):
        try:
            index, delay_ms, duration_ms, red, green, blue = pulse
            index = int(index)
            delay_ms = max(0, min(10000, int(delay_ms)))
            duration_ms = max(1, min(2000, int(duration_ms)))
            red = _clamp7(red)
            green = _clamp7(green)
            blue = _clamp7(blue)
        except (TypeError, ValueError):
            return None
        if not 0 <= index < PAD_COUNT:
            return None
        return "pulse %d %d %d %d %d %d" % (
            index,
            delay_ms,
            duration_ms,
            red,
            green,
            blue,
        )

    def _send_flash_pulses(self, pulses):
        sent = True
        for pulse in pulses or ():
            line = self._pulse_line(pulse)
            if line is None:
                continue
            sent = self._send(line) and sent
            if not sent:
                break
        return sent

    def schedule_flash_pulses(self, pulses):
        """Replace pending helper-scheduled pad flashes.

        ``pulses`` is an iterable of ``(pad_index, delay_ms, duration_ms,
        r, g, b)``. Pending future pulses are replaced; already-active pulses
        keep running until their own deadline, so high-rate note schedules
        do not cut off a flash that just started.
        """
        if not self._send("pulsereplace"):
            return False
        return self._send_flash_pulses(pulses)

    def append_flash_pulses(self, pulses):
        """Queue new helper-scheduled pad flashes without clearing pending ones."""
        return self._send_flash_pulses(pulses)

    def append_led_pulses(self, pulses):
        """Queue helper-scheduled bottom-LED brightness pulses."""
        sent = True
        for pulse in pulses or ():
            line = self._led_pulse_line(pulse)
            if line is None:
                continue
            sent = self._send(line) and sent
            if not sent:
                break
        return sent

    def append_button_pulses(self, pulses):
        """Queue helper-scheduled top-button LED brightness pulses."""
        sent = True
        for pulse in pulses or ():
            line = self._button_pulse_line(pulse)
            if line is None:
                continue
            sent = self._send(line) and sent
            if not sent:
                break
        return sent

    def _button_pulse_line(self, pulse):
        try:
            name, delay_ms, duration_ms, value = pulse
            name = str(name).lower()
            delay_ms = max(0, min(10000, int(delay_ms)))
            duration_ms = max(1, min(2000, int(duration_ms)))
            value = _clamp7(value)
        except (TypeError, ValueError):
            return None
        if name not in (
            "sync",
            "quant",
            "capture",
            "reverse",
            "type",
            "size",
            "browse",
            "shift",
        ):
            return None
        return "btnpulse %s %d %d %d" % (
            name,
            delay_ms,
            duration_ms,
            value,
        )

    def _led_pulse_line(self, pulse):
        try:
            led, delay_ms, duration_ms, value = pulse
            led = int(led)
            delay_ms = max(0, min(10000, int(delay_ms)))
            duration_ms = max(1, min(2000, int(duration_ms)))
            value = _clamp7(value)
        except (TypeError, ValueError):
            return None
        if not 1 <= led <= 4:
            return None
        return "ledpulse %d %d %d %d" % (
            led,
            delay_ms,
            duration_ms,
            value,
        )

    def clear_flash_pulses(self, scopes=None):
        tokens = _pulse_scope_tokens(scopes)
        if not tokens:
            return self._send("pulseclear")
        return self._send("pulseclear " + " ".join(tokens))

    def clear(self):
        sent = self._send("clear")
        if sent:
            self._reset_frame_cache()
        return sent

    def resend(self):
        return self._send("resend")

    def ping(self):
        """Send ``ping`` and wait for the helper's ``PONG`` reply."""
        if self._helper is None:
            return False
        try:
            sent = self._helper.send_line("ping")
        except Exception:
            sent = False
        if not sent:
            return False
        deadline = time.monotonic() + self._ping_timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            line = self._helper.read_line(remaining)
            if line is None:
                return False
            if line == "PONG":
                return True

    # -- helper lifecycle --------------------------------------------------

    def poke_raw(self, offset, value):
        """Poke one output report byte (1-80) for calibration."""
        if not 1 <= offset <= OUTPUT_REPORT_BYTES:
            return False
        if not 0 <= value <= 127:
            return False
        return self._send("raw %d %d" % (offset, int(value)))

    def poll(self):
        """Restart a dead helper (rate-limited).

        Returns True after a successful restart so the caller can resend
        the full feedback state.
        """
        self._flush_control_status()
        if self._helper is None:
            return False
        try:
            running = self._helper.is_running()
        except Exception as error:
            self._log_failure(
                "F1HidMain: HID helper status check failed: %r" % (error,)
            )
            running = False
        if running:
            return False
        now = time.monotonic()
        if now - self._last_restart_attempt < self._restart_interval:
            return False
        self._last_restart_attempt = now
        try:
            restarted = self._helper.start()
        except Exception as error:
            self._log_failure(
                "F1HidMain: HID helper restart failed: %r" % (error,)
            )
            return False
        if restarted:
            self._down = False
            self._reset_frame_cache()
            self._log_message("F1HidMain: HID helper restarted")
            return True
        self._log_failure("F1HidMain: HID helper restart failed")
        return False

    def close(self):
        """Ask the helper to clear its lights and exit, then close it."""
        if self._helper is None:
            return
        try:
            self._helper.send_line("quit")
        except Exception:
            pass
        try:
            self._helper.close()
        except Exception:
            pass
