"""Recording test doubles for the F1HidMain feedback surface and helper.

``FakeSurfaceOutput`` records every SurfaceOutput call so headless
controller tests can assert on user-visible feedback. ``FakeHidHelper``
mimics the helper subprocess seam for shell tests (startup, restart,
disconnect, line delivery). ``FakeClock``, ``SpawnedFakeHidHelper`` and
``find_control`` are the shared test fixtures used across shell and layer
tests.
"""

from F1HidMain.feedback import BUTTON_LED_BRIGHTNESS, LedState


def _as_scope_list(scopes):
    if scopes is None:
        return ("all",)
    if isinstance(scopes, str):
        return (scopes,)
    return tuple(scopes)


class FakeClock:
    def __init__(self, now=0.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class FakeSurfaceOutput:
    """Recording SurfaceOutput: every call is appended to a list."""

    __module__ = __name__

    def __init__(self):
        self.pad_colours = {}
        self.pad_calls = []
        self.button_leds = {}
        self.button_calls = []
        self.bottom_leds = {}
        self.displays = []
        self.statuses = []
        self.control_statuses = []
        self.clears = 0
        self.resends = 0
        self.ping_results = []
        self.flash_pulses = []
        self.flash_pulse_schedules = []
        self.flash_pulse_appends = []
        self.led_pulses = []
        self.led_pulse_appends = []
        self.button_pulses = []
        self.button_pulse_appends = []
        # flash_pulse_clears counts clears that touched PAD pulses; the
        # scoped counters track the other segments independently.
        self.flash_pulse_clears = 0
        self.led_pulse_clears = 0
        self.button_pulse_clears = 0
        self.flash_pulse_clear_scopes = []

    # -- SurfaceOutput protocol -------------------------------------------

    def set_pad_colour(self, index, colour):
        self.pad_calls.append((index, colour))
        self.pad_colours[index] = colour

    def set_button_led(self, name, state):
        self.button_calls.append((name, state))
        self.button_leds[name] = state

    def set_bottom_leds(self, index, a, b):
        self.bottom_leds[index] = (a, b)

    def show_display(
        self, left, right, left_dot=False, right_dot=False, brightness=127
    ):
        self.displays.append(
            (left, right, bool(left_dot), bool(right_dot), brightness)
        )

    def show_status(self, message):
        self.statuses.append(message)

    def show_control_status(self, message):
        self.control_statuses.append(message)
        self.statuses.append(message)

    def clear(self):
        self.clears += 1

    def resend(self):
        self.resends += 1

    def ping(self):
        self.ping_results.append("ping")
        return True

    def schedule_flash_pulses(self, pulses):
        self.flash_pulses = list(pulses)
        self.flash_pulse_schedules.append(list(pulses))
        return True

    def append_flash_pulses(self, pulses):
        pulses = list(pulses)
        self.flash_pulses.extend(pulses)
        self.flash_pulse_appends.append(pulses)
        return True

    def append_led_pulses(self, pulses):
        pulses = list(pulses)
        self.led_pulses.extend(pulses)
        self.led_pulse_appends.append(pulses)
        return True

    def append_button_pulses(self, pulses):
        pulses = list(pulses)
        self.button_pulses.extend(pulses)
        self.button_pulse_appends.append(pulses)
        return True

    def clear_flash_pulses(self, scopes=None):
        scope_list = _as_scope_list(scopes)
        self.flash_pulse_clear_scopes.append(scope_list)
        if "all" in scope_list:
            self.flash_pulses = []
            self.led_pulses = []
            self.button_pulses = []
            self.flash_pulse_clears += 1
            self.led_pulse_clears += 1
            self.button_pulse_clears += 1
        else:
            if "pads" in scope_list:
                self.flash_pulses = []
                self.flash_pulse_clears += 1
            if "leds" in scope_list:
                self.led_pulses = []
                self.led_pulse_clears += 1
            if "buttons" in scope_list:
                self.button_pulses = []
                self.button_pulse_clears += 1
        return True

    # -- test helpers -----------------------------------------------------

    def pad_rgb(self, index):
        """Last pad colour as an RGB tuple (enum colours resolve .rgb)."""
        colour = self.pad_colours.get(index)
        if colour is None:
            return None
        rgb = getattr(colour, "rgb", colour)
        return tuple(rgb)

    def pad_history(self, index):
        """Every recorded colour for one pad, in call order."""
        return [
            colour for pad_index, colour in self.pad_calls if pad_index == index
        ]

    def pad_rgb_history(self, index):
        """Every recorded RGB for one pad, in call order."""
        history = []
        for colour in self.pad_history(index):
            rgb = getattr(colour, "rgb", colour)
            history.append(tuple(rgb))
        return history

    def button_brightness(self, name):
        state = self.button_leds.get(name)
        if state is None:
            return None
        return BUTTON_LED_BRIGHTNESS.get(state)

    def last_display(self):
        return self.displays[-1] if self.displays else None

    def is_bright(self, name):
        return self.button_leds.get(name) is LedState.BRIGHT

    def is_dim(self, name):
        return self.button_leds.get(name) is LedState.DIM

    def is_off(self, name):
        return self.button_leds.get(name) is LedState.OFF


class FakeHidHelper:
    """Scripted stand-in for the F1HidHelper subprocess client."""

    __module__ = __name__

    def __init__(self, helper_path, log_message=None, startup_timeout=5.0,
                 restart_interval=2.0, args=None):
        self.helper_path = helper_path
        self.log_message = (
            log_message if log_message is not None else (lambda m: None)
        )
        self.destination_name = "IAC Driver Bus 1"
        self.lines = []
        self.running = False
        self.starts = 0
        self.closed = 0
        self.fail_start = False

    def start(self):
        self.starts += 1
        if self.fail_start:
            return False
        self.running = True
        return True

    def is_running(self):
        return self.running

    def send_line(self, line):
        if not self.running:
            return False
        self.lines.append(line)
        return True

    def read_line(self, timeout=0.0):
        return None

    def close(self):
        self.closed += 1
        self.running = False


class SpawnedFakeHidHelper(FakeHidHelper):
    """FakeHidHelper subclass that records instances spawned by the shell."""

    instances = []

    def __init__(self, helper_path=None, *args, **kwargs):
        super(SpawnedFakeHidHelper, self).__init__(
            helper_path, *args, **kwargs
        )
        type(self).instances.append(self)


def find_control(surface, cc):
    for control in surface.controls:
        if control.message_identifier() == cc:
            return control
    raise AssertionError("No registered control for CC %d" % cc)
