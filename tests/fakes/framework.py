"""Tiny `_Framework` test double so the Live shells can be exercised headlessly.

It models only the pieces the F1 scripts use: ControlSurface, ButtonElement,
InputControlElement constants, and a recording Task/TaskGroup.
"""

import sys
import types

_STATE = {"active_surface": None, "surfaces": []}


class FakeTask:
    def __init__(self, steps=()):
        self.steps = list(steps)
        self.is_killed = False

    @staticmethod
    def run(action):
        return FakeTask([("run", action)])

    @staticmethod
    def wait(duration):
        return FakeTask([("wait", float(duration))])

    @staticmethod
    def sequence(*tasks):
        steps = []
        for task in tasks:
            steps.extend(task.steps)
        return FakeTask(steps)

    @staticmethod
    def loop(*tasks):
        steps = []
        for task in tasks:
            steps.extend(task.steps)
        return FakeTask(steps)

    def kill(self):
        self.is_killed = True

    def execute(self):
        if self.is_killed:
            return
        for kind, value in self.steps:
            if kind == "run":
                value()


class FakeTaskGroup:
    def __init__(self, *args, **kwargs):
        self.tasks = []

    def add(self, task):
        self.tasks.append(task)
        return task

    def clear(self):
        for task in self.tasks:
            task.kill()
        self.tasks = []

    def run_all(self):
        for task in list(self.tasks):
            task.execute()
        self.tasks = [task for task in self.tasks if not task.is_killed]


class _ComponentGuard:
    def __init__(self, surface):
        self._surface = surface
        self._previous = None

    def __enter__(self):
        self._previous = _STATE["active_surface"]
        _STATE["active_surface"] = self._surface
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        _STATE["active_surface"] = self._previous
        return False


class FakeControlSurface:
    def __init__(self, c_instance):
        self._c_instance = c_instance
        self.controls = []
        self._tasks = FakeTaskGroup()
        _STATE["surfaces"].append(self)

    def song(self):
        return self._c_instance.song

    def component_guard(self):
        return _ComponentGuard(self)

    def request_rebuild_midi_map(self):
        pass

    def log_message(self, message):
        self._c_instance.log_message(message)

    def show_message(self, message):
        self._c_instance.show_message(message)

    def _send_midi(self, midi_event_bytes, optimized=False):
        self._c_instance.send_midi(tuple(midi_event_bytes))
        return True

    def _control_surfaces(self):
        return list(_STATE["surfaces"])

    def _on_selected_track_changed(self):
        pass

    def _on_selected_scene_changed(self):
        pass

    def disconnect(self):
        if self in _STATE["surfaces"]:
            _STATE["surfaces"].remove(self)


class FakeButtonElement:
    def __init__(self, is_momentary, msg_type, channel, identifier):
        self.is_momentary = is_momentary
        self._msg_type = msg_type
        self._channel = channel
        self._identifier = identifier
        self.name = ""
        self._listeners = []
        surface = _STATE["active_surface"]
        if surface is not None:
            surface.controls.append(self)

    def add_value_listener(self, listener, identify_sender=False):
        self._listeners.append((listener, identify_sender))

    def message_type(self):
        return self._msg_type

    def message_identifier(self):
        return self._identifier

    def message_channel(self):
        return self._channel

    def receive_value(self, value):
        for listener, identify_sender in self._listeners:
            if identify_sender:
                listener(value, self)
            else:
                listener(value)

    def send_value(self, value, force=False, channel=0):
        pass

    def set_light(self, value):
        pass


class FakeCInstance:
    def __init__(self, song):
        self.song = song
        self.sent_midi = []
        self.logs = []
        self.messages = []
        self.session_highlights = []

    def set_session_highlight(
        self,
        track_offset,
        scene_offset,
        width,
        height,
        include_return_tracks=False,
    ):
        self.session_highlights.append(
            (
                track_offset,
                scene_offset,
                width,
                height,
                bool(include_return_tracks),
            )
        )

    def log_message(self, message):
        self.logs.append(str(message))

    def show_message(self, message):
        self.messages.append(str(message))

    def send_midi(self, midi_bytes):
        self.sent_midi.append(tuple(midi_bytes))


def reset_fake_framework():
    _STATE["active_surface"] = None
    _STATE["surfaces"].clear()


def install_fake_framework():
    existing = sys.modules.get("_Framework")
    if existing is not None and getattr(existing, "_is_test_double", False):
        return

    framework = types.ModuleType("_Framework")
    framework.__path__ = []
    framework._is_test_double = True

    task_mod = types.ModuleType("_Framework.Task")
    task_mod.Task = FakeTask
    task_mod.TaskGroup = FakeTaskGroup
    task_mod.wait = FakeTask.wait
    task_mod.run = FakeTask.run
    task_mod.sequence = FakeTask.sequence
    task_mod.loop = FakeTask.loop

    control_surface_mod = types.ModuleType("_Framework.ControlSurface")
    control_surface_mod.ControlSurface = FakeControlSurface
    control_surface_mod.get_control_surfaces = lambda: list(_STATE["surfaces"])

    button_mod = types.ModuleType("_Framework.ButtonElement")
    button_mod.ButtonElement = FakeButtonElement

    input_mod = types.ModuleType("_Framework.InputControlElement")
    input_mod.MIDI_CC_TYPE = 0
    input_mod.MIDI_NOTE_TYPE = 1

    framework.Task = task_mod
    framework.ControlSurface = control_surface_mod
    framework.ButtonElement = button_mod
    framework.InputControlElement = input_mod

    sys.modules["_Framework"] = framework
    sys.modules["_Framework.Task"] = task_mod
    sys.modules["_Framework.ControlSurface"] = control_surface_mod
    sys.modules["_Framework.ButtonElement"] = button_mod
    sys.modules["_Framework.InputControlElement"] = input_mod


def disable_f1bridge_coremidi(testcase):
    """Force shell tests onto the FakeCInstance fallback MIDI output."""
    from F1Bridge import bridge as bridge_module

    original = bridge_module.HelperMidiOutput
    bridge_module.HelperMidiOutput = None
    testcase.addCleanup(
        setattr, bridge_module, "HelperMidiOutput", original
    )


def disable_f1hid_helper(testcase):
    """Force shell tests onto the MIDI output fallback (no helper process)."""
    from F1Main import main as main_module

    original_helper = main_module.F1HidHelper
    original_output = main_module.F1HidOutput
    main_module.F1HidHelper = None
    main_module.F1HidOutput = None

    def restore():
        main_module.F1HidHelper = original_helper
        main_module.F1HidOutput = original_output

    testcase.addCleanup(restore)
