"""Recording fakes for the controller's bridge and hardware-surface outputs."""


class FakeNoteBridge:
    is_f1_note_bridge = True

    def __init__(self):
        self.events = []

    def send_note_on(self, note, velocity=100, channel=0):
        self.events.append(("on", note, velocity, channel))

    def send_note_off(self, note, channel=0):
        self.events.append(("off", note, channel))

    def send_note(self, note, velocity=100, channel=0, duration=0.25):
        self.events.append(("short", note, velocity, channel, duration))


class FakeSurfaceOutput:
    def __init__(self):
        self.pad_colours = {}
        self.button_leds = {}
        self.displays = []
        self.shift_pad_colours = {}
        self.shift_button_leds = {}
        self.shift_displays = []
        self.status_messages = []

    def _target(self, page):
        if page == "shift":
            return (
                self.shift_pad_colours,
                self.shift_button_leds,
                self.shift_displays,
            )
        return self.pad_colours, self.button_leds, self.displays

    def set_pad_colour(self, index, colour, page="basic"):
        self._target(page)[0][index] = colour

    def set_button_led(self, button_name, state, page="basic"):
        self._target(page)[1][button_name] = state

    def show_display(self, value, page="basic"):
        self._target(page)[2].append(value)

    def show_status(self, message):
        self.status_messages.append(message)
