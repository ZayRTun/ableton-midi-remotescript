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


class RecordingNoteBridge(FakeNoteBridge):
    """FakeNoteBridge that records emitted note-ons into the armed clip.

    Live records the notes emitted by F1Bridge when session recording is
    armed and the selected track is armed; this fake appends each note-on to
    the armed clip with the exact velocity it received and tracks
    ``release_all_notes`` calls used by panic/watchdog cancellation paths.
    """

    def __init__(self, song, track):
        super(RecordingNoteBridge, self).__init__()
        self._song = song
        self._track = track
        self.release_all_calls = 0

    def send_note_on(self, note, velocity=100, channel=0):
        super(RecordingNoteBridge, self).send_note_on(
            note, velocity, channel
        )
        if not (self._song.session_record and self._track.arm):
            return
        slot = self._track.clip_slots[0]
        clip = slot.clip
        if clip is None:
            return
        clip.add_new_notes(
            {
                "notes": [
                    {
                        "pitch": int(note),
                        "start_time": 0.0,
                        "duration": 0.25,
                        "velocity": int(velocity),
                    }
                ]
            }
        )

    def release_all_notes(self):
        self.release_all_calls += 1
        self.events.append(("release_all",))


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
