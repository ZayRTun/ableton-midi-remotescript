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
        self.status_messages = []

    def set_pad_colour(self, index, colour):
        self.pad_colours[index] = colour

    def set_button_led(self, button_name, state):
        self.button_leds[button_name] = state

    def show_display(self, value):
        self.displays.append(value)

    def show_status(self, message):
        self.status_messages.append(message)
