"""Native HID transport for F1Main: helper process plus SurfaceOutput adapter.

The helper owns the F1 USB HID device and emulates the existing two-page
Controller Editor CC protocol on an IAC destination. F1Main keeps using its
MIDI input translation; feedback is sent to the helper over its stdin pipe.
"""

from __future__ import absolute_import

import os
import select
import subprocess
import time

from .control_map import (
    BUTTON_CCS_BY_PAGE,
    PAGE_BASIC,
    PAGE_SHIFT,
    PAD_COUNT,
    flip_pad_rows,
)
from .feedback import (
    PAD_COLOUR_MIDI_VALUES,
    LedState,
    PadColour,
)
from .palette import (
    F1_BASE_COLOUR_RGB,
    F1BaseColour,
    IndexedPadColour,
)

DEFAULT_DESTINATION = "IAC Driver Bus 1"
HELPER_FILENAME = "f1-hid-helper"
HELPER_STARTUP_TIMEOUT_SECONDS = 5.0
HELPER_RESTART_INTERVAL_SECONDS = 2.0

PAD_DIM_FACTOR = 0.25
LED_BRIGHTNESS = {
    LedState.OFF: 0,
    LedState.DIM: 20,
    LedState.BRIGHT: 127,
}


def _scale_channel(channel, factor):
    value = channel / 255.0 * 127.0 * factor
    return max(0, min(127, int(round(value))))


def _base_rgb_and_brightness(colour):
    if isinstance(colour, IndexedPadColour):
        base = colour.base
        bright = (int(colour.state) & 2) != 0
        return F1_BASE_COLOUR_RGB.get(base, 0), bright
    value = PAD_COLOUR_MIDI_VALUES.get(colour, 0)
    base = value & ~3
    bright = (value & 2) != 0
    try:
        base_colour = F1BaseColour(base)
    except ValueError:
        base_colour = F1BaseColour.BLACK
    return F1_BASE_COLOUR_RGB.get(base_colour, 0), bright


def pad_colour_rgb(colour):
    """Convert a semantic pad colour to 7-bit (red, green, blue) values."""
    rgb, bright = _base_rgb_and_brightness(colour)
    if rgb == 0:
        return (0, 0, 0)
    factor = 1.0 if bright else PAD_DIM_FACTOR
    red = _scale_channel((rgb >> 16) & 0xFF, factor)
    green = _scale_channel((rgb >> 8) & 0xFF, factor)
    blue = _scale_channel(rgb & 0xFF, factor)
    return (red, green, blue)


class F1HidHelper:
    """Owns the helper subprocess and its stdin/stdout pipe."""

    def __init__(
        self,
        helper_path,
        destination=DEFAULT_DESTINATION,
        log_message=None,
        startup_timeout=HELPER_STARTUP_TIMEOUT_SECONDS,
    ):
        self._helper_path = helper_path
        self._destination = destination
        self._log_message = (
            log_message if log_message is not None else (lambda message: None)
        )
        self._startup_timeout = startup_timeout
        self._process = None
        self._destination_name = destination

    @property
    def destination_name(self):
        return self._destination_name

    def is_running(self):
        return self._process is not None and self._process.poll() is None

    def start(self):
        if self.is_running():
            return True
        if not os.path.isfile(self._helper_path):
            return False
        try:
            process = subprocess.Popen(
                [self._helper_path, "--midi", self._destination],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
            )
        except Exception as error:
            self._log_message("F1Main: helper launch failed: %s" % error)
            return False
        try:
            ready, _, _ = select.select(
                [process.stdout], [], [], self._startup_timeout
            )
        except Exception:
            ready = []
        if not ready:
            self._stop_process(process)
            self._log_message("F1Main: helper startup timed out")
            return False
        line = process.stdout.readline()
        text = line.decode("utf-8", "replace").strip() if line else ""
        if not text.startswith("READY"):
            error = ""
            try:
                if process.stderr is not None:
                    error = process.stderr.read().decode(
                        "utf-8", "replace"
                    ).strip()
            except Exception:
                pass
            self._stop_process(process)
            self._log_message(
                "F1Main: helper startup failed: %s %s" % (text, error)
            )
            return False
        if "midi=" in text:
            parsed = text.split("midi=", 1)[1].strip()
            if parsed and parsed != "none":
                self._destination_name = parsed
        self._process = process
        return True

    def send_line(self, line):
        process = self._process
        if process is None or process.poll() is not None:
            return False
        data = (line + "\n").encode("ascii")
        try:
            process.stdin.write(data)
            process.stdin.flush()
            return True
        except Exception:
            self._stop_process(process)
            self._process = None
            return False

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

    def close(self):
        process = self._process
        self._process = None
        self._stop_process(process)


class F1HidOutput:
    """SurfaceOutput implementation that sends commands to the helper."""

    __module__ = __name__

    def __init__(
        self,
        helper,
        show_status=None,
        log_message=None,
        restart_interval=HELPER_RESTART_INTERVAL_SECONDS,
    ):
        self._helper = helper
        self._show_status = (
            show_status if show_status is not None else (lambda message: None)
        )
        self._log_message = (
            log_message if log_message is not None else (lambda message: None)
        )
        self._restart_interval = restart_interval
        self._last_restart_attempt = -restart_interval
        self._down = False

    def _send(self, line):
        if self._helper is None or self._down:
            return
        if not self._helper.send_line(line):
            self._down = True
            try:
                self._helper.close()
            except Exception:
                pass
            self._log_message(
                "F1Main: HID helper send failed; restart pending"
            )

    def set_pad_colour(self, index, colour, page=PAGE_BASIC):
        if not 0 <= index < PAD_COUNT:
            return
        if page not in (PAGE_BASIC, PAGE_SHIFT):
            return
        if page == PAGE_BASIC:
            target = flip_pad_rows(index)
        else:
            target = index
        red, green, blue = pad_colour_rgb(colour)
        self._send(
            "pad %s %d %d %d %d"
            % (page, target, red, green, blue)
        )

    def set_button_led(self, button_name, state, page=PAGE_BASIC):
        if page not in (PAGE_BASIC, PAGE_SHIFT):
            return
        if button_name not in BUTTON_CCS_BY_PAGE[page]:
            return
        value = LED_BRIGHTNESS.get(state)
        if value is None:
            return
        self._send(
            "btn %s %s %d"
            % (page, button_name.lower(), value)
        )

    def show_display(self, value, page=PAGE_BASIC):
        if value is None:
            return
        if page not in (PAGE_BASIC, PAGE_SHIFT):
            return
        try:
            numeric = int(value) & 0x7F
        except (TypeError, ValueError):
            return
        self._send("display %s %d" % (page, numeric))

    def show_status(self, message):
        self._show_status(message)

    def poll(self):
        """Restart a dead helper (rate-limited).

        Returns True after a successful restart so the caller can resend the
        full feedback state.
        """
        if self._helper is None:
            return False
        if self._helper.is_running():
            return False
        now = time.monotonic()
        if now - self._last_restart_attempt < self._restart_interval:
            return False
        self._last_restart_attempt = now
        if self._helper.start():
            self._down = False
            self._log_message("F1Main: HID helper restarted")
            return True
        return False

    def close(self):
        if self._helper is None:
            return
        try:
            self._helper.close()
        except Exception:
            pass
