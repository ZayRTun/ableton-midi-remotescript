"""Child-process CoreMIDI helper used by F1Bridge.

Live's embedded Python does not ship ctypes, so F1Bridge launches a tiny
compiled helper as a child process. The helper owns a CoreMIDI output client
and sends the 3-byte MIDI messages written to its stdin with valid host
timestamps.
"""

from __future__ import absolute_import

import os
import select
import subprocess

DEFAULT_DESTINATION = "from_python"
HELPER_FILENAME = "f1bridge-midi-helper"
HELPER_STARTUP_TIMEOUT_SECONDS = 5.0


class HelperMidiOutput:
    def __init__(self, helper_path, destination=DEFAULT_DESTINATION):
        if not os.path.isfile(helper_path):
            raise RuntimeError("helper not found: %s" % helper_path)
        self._destination = destination
        self._destination_name = destination
        self._process = subprocess.Popen(
            [helper_path, destination],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        try:
            ready, _, _ = select.select(
                [self._process.stdout], [], [], HELPER_STARTUP_TIMEOUT_SECONDS
            )
        except Exception:
            ready = []
        if not ready:
            try:
                self._process.kill()
                self._process.wait()
            except Exception:
                pass
            raise RuntimeError("helper startup timed out")
        line = self._process.stdout.readline()
        text = line.decode("utf-8", "replace").strip() if line else ""
        if not text.startswith("READY "):
            try:
                self._process.kill()
                self._process.wait()
            except Exception:
                pass
            error = ""
            try:
                error = self._process.stderr.read().decode("utf-8", "replace").strip()
            except Exception:
                pass
            raise RuntimeError("helper startup failed: %s %s" % (text, error))
        self._destination_name = text[len("READY "):].strip() or destination

    @property
    def destination_name(self):
        return self._destination_name

    def send_message(self, midi_bytes):
        if self._process is None or self._process.poll() is not None:
            raise RuntimeError("helper process is not running")
        data = bytes(int(value) & 0xFF for value in midi_bytes)
        if len(data) != 3:
            raise ValueError("F1Bridge helper expects 3-byte MIDI messages")
        try:
            self._process.stdin.write(data)
            self._process.stdin.flush()
        except Exception as error:
            raise RuntimeError("helper write failed: %s" % error)

    def close(self):
        process = self._process
        self._process = None
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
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
