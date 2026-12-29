"""In-memory fake Live Object Model objects for headless tests.

The fake mirrors the small subset of LOM that the F1 sequencer uses. Extend it
in the same LOM-shaped style as later tickets need more of the API.
"""

from dataclasses import dataclass, field, replace
from enum import IntEnum

from F1HidMain.backend import LomLiveBackend
from F1HidMain.scale import normalize_scale_catalog


class RecordingQuantization(IntEnum):
    OFF = 0
    QUARTER = 1
    EIGHTH = 2
    EIGHTH_TRIPLET = 3
    EIGHTH_PLUS_EIGHTH_TRIPLET = 4
    SIXTEENTH = 5
    SIXTEENTH_TRIPLET = 6
    SIXTEENTH_PLUS_SIXTEENTH_TRIPLET = 7
    THIRTY_SECOND = 8


@dataclass
class FakeNote:
    pitch: int
    start_time: float
    duration: float
    velocity: int = 100
    mute: bool = False
    probability: float = 1.0
    velocity_deviation: float = 0.0
    release_velocity: float = 64.0
    id: int = 0

    @property
    def note_id(self):
        return self.id


def _note_spec_value(spec, name, default=None):
    if isinstance(spec, dict):
        value = spec.get(name)
        if value is None and name == "note_id":
            value = spec.get("id")
    else:
        value = getattr(spec, name, None)
        if value is None and name == "note_id":
            value = getattr(spec, "id", None)
    return default if value is None else value


@dataclass
class FakeUndoGroup:
    """Mutations performed between begin_undo_step and end_undo_step."""

    mutations: list = field(default_factory=list)


class FakeClip:
    def __init__(
        self,
        length=4.0,
        song=None,
        root_note=None,
        scale_name=None,
        scale_intervals=None,
        name="Clip",
        color=None,
        color_index=None,
        is_audio_clip=False,
    ):
        length = float(length)
        self._start_marker = 0.0
        self._end_marker = length
        self._loop_start = 0.0
        self._loop_end = length
        self._looping = True
        self.name = str(name)
        self.color = color
        self.color_index = color_index
        self.is_audio_clip = bool(is_audio_clip)
        self.is_midi_clip = not self.is_audio_clip
        self.notes = []
        self.playing_position = 0.0
        self._next_note_id = 1
        self._song = song
        if root_note is None and song is not None:
            root_note = getattr(song, "root_note", 0)
        self._root_note = int(root_note if root_note is not None else 0)
        if scale_name is None and song is not None:
            scale_name = getattr(song, "scale_name", "Major")
        self._scale_name = str(scale_name if scale_name is not None else "Major")
        if scale_intervals is None and song is not None and scale_name == getattr(song, "scale_name", None):
            scale_intervals = getattr(song, "scale_intervals", None)
        if scale_intervals is None:
            scale_intervals = (0, 2, 4, 5, 7, 9, 11)
        self._scale_intervals = list(scale_intervals)

    @property
    def length(self):
        if self._looping:
            return max(0.0, self._loop_end - self._loop_start)
        return max(0.0, self._end_marker - self._start_marker)

    @property
    def looping(self):
        return self._looping

    @looping.setter
    def looping(self, value):
        self._looping = bool(value)

    @property
    def loop_start(self):
        return self._loop_start

    @loop_start.setter
    def loop_start(self, value):
        self._loop_start = float(value)

    @property
    def loop_end(self):
        return self._loop_end

    @loop_end.setter
    def loop_end(self, value):
        self._loop_end = float(value)

    @property
    def start_marker(self):
        return self._start_marker

    @start_marker.setter
    def start_marker(self, value):
        self._start_marker = float(value)

    @property
    def end_marker(self):
        return self._end_marker

    @end_marker.setter
    def end_marker(self, value):
        self._end_marker = float(value)

    @property
    def root_note(self):
        return self._root_note

    @root_note.setter
    def root_note(self, value):
        if isinstance(value, bool):
            return
        try:
            candidate = int(value)
        except (TypeError, ValueError):
            return
        if candidate != value or not 0 <= candidate <= 11:
            return
        self._root_note = candidate

    @property
    def scale_name(self):
        return self._scale_name

    @scale_name.setter
    def scale_name(self, value):
        if not isinstance(value, str) or not value:
            return
        catalog = None
        if self._song is not None:
            catalog = getattr(self._song, "scale_catalog", None)
        if catalog is not None:
            matched = None
            for entry in normalize_scale_catalog(catalog):
                if entry.name == value:
                    matched = entry
                    break
            if matched is None:
                return
            self._scale_intervals = list(matched.intervals)
        self._scale_name = value

    @property
    def scale_intervals(self):
        return self._scale_intervals

    @scale_intervals.setter
    def scale_intervals(self, value):
        self._scale_intervals = [int(item) for item in value]

    def _record_mutation(self, mutation):
        if self._song is not None:
            self._song.record_mutation(mutation)

    def add_new_notes(self, notes):
        if isinstance(notes, dict):
            notes = notes.get("notes", ())
        specs = list(notes)
        for spec in specs:
            self.notes.append(self._note_from_spec(spec))
        self.notes.sort(key=lambda note: (note.start_time, note.pitch))
        self._record_mutation(
            (
                "add_notes",
                tuple(
                    int(_note_spec_value(spec, "pitch")) for spec in specs
                ),
            )
        )

    def _note_from_spec(self, spec, note_id=None):
        assigned_id = self._next_note_id if note_id is None else int(note_id)
        note = FakeNote(
            pitch=int(_note_spec_value(spec, "pitch")),
            start_time=float(_note_spec_value(spec, "start_time")),
            duration=float(_note_spec_value(spec, "duration")),
            velocity=int(_note_spec_value(spec, "velocity", 100)),
            mute=bool(_note_spec_value(spec, "mute", False)),
            probability=float(_note_spec_value(spec, "probability", 1.0)),
            velocity_deviation=float(
                _note_spec_value(spec, "velocity_deviation", 0.0)
            ),
            release_velocity=float(
                _note_spec_value(spec, "release_velocity", 64.0)
            ),
            id=assigned_id,
        )
        if note_id is None:
            self._next_note_id += 1
        else:
            self._next_note_id = max(self._next_note_id, assigned_id + 1)
        return note

    def get_notes_extended(
        self, from_time=0.0, from_pitch=0, time_span=None, pitch_span=128
    ):
        if time_span is None:
            time_span = self.length
        end_time = from_time + time_span
        end_pitch = from_pitch + pitch_span
        return [
            replace(note)
            for note in self.notes
            if from_time <= note.start_time < end_time
            and from_pitch <= note.pitch < end_pitch
        ]

    def get_all_notes_extended(self):
        return [replace(note) for note in self.notes]

    def get_notes_by_id(self, note_ids):
        wanted = set(note_ids)
        return [replace(note) for note in self.notes if note.id in wanted]

    def remove_notes_extended(
        self, from_time=0.0, from_pitch=0, time_span=None, pitch_span=128
    ):
        if time_span is None:
            time_span = self.length
        end_time = from_time + time_span
        end_pitch = from_pitch + pitch_span
        removed = tuple(
            note.pitch
            for note in self.notes
            if from_time <= note.start_time < end_time
            and from_pitch <= note.pitch < end_pitch
        )
        self.notes = [
            note
            for note in self.notes
            if not (
                from_time <= note.start_time < end_time
                and from_pitch <= note.pitch < end_pitch
            )
        ]
        if removed:
            self._record_mutation(("remove_notes", removed))

    def remove_notes_by_id(self, note_ids):
        wanted = set(note_ids)
        removed = tuple(
            note.pitch for note in self.notes if note.id in wanted
        )
        self.notes = [note for note in self.notes if note.id not in wanted]
        if removed:
            self._record_mutation(("remove_notes", removed))

    def apply_note_modifications(self, notes):
        specs = list(notes)
        replacements = {}
        for spec in specs:
            note_id = _note_spec_value(spec, "note_id")
            if note_id is None:
                continue
            replacements[int(note_id)] = spec
        recorded = []
        for spec in specs:
            note_id = _note_spec_value(spec, "note_id")
            if note_id is None:
                continue
            original = next(
                (note for note in self.notes if note.id == int(note_id)),
                None,
            )
            recorded.append(
                (
                    int(note_id),
                    int(
                        _note_spec_value(
                            spec,
                            "pitch",
                            original.pitch if original is not None else 0,
                        )
                    ),
                    float(
                        _note_spec_value(
                            spec,
                            "start_time",
                            original.start_time
                            if original is not None
                            else 0.0,
                        )
                    ),
                    float(
                        _note_spec_value(
                            spec,
                            "duration",
                            original.duration
                            if original is not None
                            else 0.25,
                        )
                    ),
                    int(
                        _note_spec_value(
                            spec,
                            "velocity",
                            original.velocity
                            if original is not None
                            else 100,
                        )
                    ),
                )
            )
        updated = []
        for note in self.notes:
            spec = replacements.pop(note.id, None)
            if spec is None:
                updated.append(note)
                continue
            updated.append(
                FakeNote(
                    pitch=int(_note_spec_value(spec, "pitch", note.pitch)),
                    start_time=float(
                        _note_spec_value(spec, "start_time", note.start_time)
                    ),
                    duration=float(
                        _note_spec_value(spec, "duration", note.duration)
                    ),
                    velocity=int(
                        _note_spec_value(spec, "velocity", note.velocity)
                    ),
                    mute=bool(_note_spec_value(spec, "mute", note.mute)),
                    probability=float(
                        _note_spec_value(spec, "probability", note.probability)
                    ),
                    velocity_deviation=float(
                        _note_spec_value(
                            spec, "velocity_deviation", note.velocity_deviation
                        )
                    ),
                    release_velocity=float(
                        _note_spec_value(
                            spec, "release_velocity", note.release_velocity
                        )
                    ),
                    id=note.id,
                )
            )
        for spec in replacements.values():
            note_id = _note_spec_value(spec, "note_id")
            updated.append(self._note_from_spec(spec, note_id=note_id))
        self.notes = updated
        self.notes.sort(key=lambda note: (note.start_time, note.pitch))
        if recorded:
            self._record_mutation(("update_notes", tuple(recorded)))

    def deselect_all_notes(self):
        pass

    def clone(self):
        new = FakeClip(
            self._end_marker,
            song=self._song,
            root_note=self._root_note,
            scale_name=self._scale_name,
            scale_intervals=list(self._scale_intervals),
            name=self.name,
            color=self.color,
            color_index=self.color_index,
            is_audio_clip=self.is_audio_clip,
        )
        new._start_marker = self._start_marker
        new._end_marker = self._end_marker
        new._loop_start = self._loop_start
        new._loop_end = self._loop_end
        new._looping = self._looping
        new.notes = [replace(note) for note in self.notes]
        new._next_note_id = self._next_note_id
        new.playing_position = self.playing_position
        return new


class FakeClipSlot:
    def __init__(self):
        self._clip = None
        self._track = None
        self.is_playing = False
        self.is_recording = False
        self.is_triggered = False
        self.will_record_on_start = False
        self.fire_calls = []

    @property
    def canonical_parent(self):
        return self._track

    @property
    def has_clip(self):
        return self._clip is not None

    @property
    def clip(self):
        return self._clip

    def create_clip(self, length):
        if self._clip is not None:
            raise RuntimeError("Clip slot already contains a clip")
        song = getattr(self._track, "_song", None) if self._track is not None else None
        self._clip = FakeClip(length, song=song)
        if song is not None:
            song.record_mutation(("create_clip", float(length)))

    def delete_clip(self):
        removed = self._clip
        if removed is None:
            return
        if (
            self.is_playing
            or self.is_recording
            or self.is_triggered
            or self.will_record_on_start
        ):
            self.stop()
        self._clip = None
        song = (
            getattr(self._track, "_song", None)
            if self._track is not None
            else None
        )
        if song is not None:
            song.record_mutation(("delete_clip", removed.name))
            song.push_undo(
                lambda removed=removed: setattr(self, "_clip", removed)
            )

    def duplicate_clip_to(self, target_slot):
        if self._clip is None:
            raise RuntimeError("Clip slot has no clip to duplicate")
        if target_slot is None or getattr(target_slot, "has_clip", True):
            raise RuntimeError("Target clip slot is not empty")
        target_slot._clip = self._clip.clone()
        target_slot.is_playing = False
        target_slot.is_recording = False
        target_slot.is_triggered = False
        target_slot.will_record_on_start = False
        song = (
            getattr(self._track, "_song", None)
            if self._track is not None
            else None
        )
        if song is not None:
            song.record_mutation(
                (
                    "duplicate_clip",
                    self._slot_index(),
                    target_slot._slot_index(),
                )
            )
            song.push_undo(
                lambda target_slot=target_slot: setattr(
                    target_slot, "_clip", None
                )
            )

    def _slot_index(self):
        track = self._track
        if track is None:
            return -1
        for index, slot in enumerate(track.clip_slots):
            if slot is self:
                return index
        return -1

    def fire(self, *args, **kwargs):
        self.fire_calls.append((args, dict(kwargs)))
        self.is_playing = True
        self.is_triggered = True
        index = self._slot_index()
        if self._track is not None and index >= 0:
            self._track.playing_slot_index = index
            self._track.fired_slot_index = index
        record_length = kwargs.get("record_length")
        if record_length is None and args:
            record_length = args[0]
        song = getattr(self._track, "_song", None) if self._track is not None else None
        recording = bool(
            song is not None
            and getattr(song, "session_record", False)
            and getattr(self._track, "arm", False)
        )
        if recording:
            self.is_recording = True
            self.will_record_on_start = False
            if self._clip is None and record_length is not None:
                self.create_clip(float(record_length))

    def stop(self):
        self.is_playing = False
        self.is_triggered = False
        self.is_recording = False
        self.will_record_on_start = False
        index = self._slot_index()
        if self._track is not None and index >= 0:
            if getattr(self._track, "playing_slot_index", -1) == index:
                self._track.playing_slot_index = -1
            if getattr(self._track, "fired_slot_index", -1) == index:
                self._track.fired_slot_index = -1


@dataclass
class FakeChain:
    devices: list = field(default_factory=list)


@dataclass
class FakeDrumPad:
    note: int
    name: str = ""
    chains: list = field(default_factory=list)
    mute: bool = False
    solo: bool = False

    @classmethod
    def populated(cls, note, name=""):
        return cls(note=note, name=name or "Pad %d" % note, chains=[FakeChain()])


@dataclass
class FakeDeviceParameter:
    name: str
    value: float
    min: float = 0.0
    max: float = 1.0
    is_quantized: bool = False
    value_items: list = field(default_factory=list)

    @property
    def display_value(self):
        return str(self.value)


class FakeDevice:
    def __init__(
        self,
        name="Device",
        parameters=None,
        drum_pads=None,
        has_drum_pads=False,
        can_have_drum_pads=None,
    ):
        self.name = name
        self.parameters = list(parameters or ())
        self.drum_pads = list(drum_pads or ())
        if can_have_drum_pads is None:
            can_have_drum_pads = bool(has_drum_pads or self.drum_pads)
        self.can_have_drum_pads = bool(can_have_drum_pads)
        self.has_drum_pads = bool(has_drum_pads or self.drum_pads)
        self.visible_drum_pads = list(self.drum_pads)
        self.chains = []


def make_drum_rack(populated_notes, empty_notes=()):
    populated = {int(note) for note in populated_notes}
    explicit_notes = populated | {int(note) for note in empty_notes}
    visible_notes = explicit_notes | set(range(36, 52))
    pads = [
        FakeDrumPad.populated(note)
        if note in populated
        else FakeDrumPad(note=note)
        for note in sorted(visible_notes)
    ]
    return FakeDevice(
        name="Drum Rack",
        drum_pads=pads,
        has_drum_pads=True,
        can_have_drum_pads=True,
    )


class FakeMixerParameter:
    def __init__(self, value=0.0, min=0.0, max=1.0):
        self.value = float(value)
        self.min = float(min)
        self.max = float(max)


class FakeMixerDevice:
    def __init__(self, send_count=0):
        self.volume = FakeMixerParameter(0.75, 0.0, 1.0)
        self.panning = FakeMixerParameter(0.0, -1.0, 1.0)
        self.sends = [
            FakeMixerParameter(0.0, 0.0, 1.0)
            for _ in range(max(0, int(send_count)))
        ]

    def ensure_sends(self, count):
        count = max(0, int(count))
        while len(self.sends) < count:
            self.sends.append(FakeMixerParameter(0.0, 0.0, 1.0))
        if len(self.sends) > count:
            del self.sends[count:]


class FakeScene:
    def __init__(self, name="Scene", song=None):
        self.name = str(name)
        self._song = song
        self.fire_calls = []

    def fire(self, *args, **kwargs):
        self.fire_calls.append((args, dict(kwargs)))
        song = self._song
        if song is None:
            return
        try:
            scene_index = list(song.scenes).index(self)
        except (ValueError, TypeError):
            return
        for track in list(song.tracks):
            slots = getattr(track, "clip_slots", ()) or ()
            if not 0 <= scene_index < len(slots):
                continue
            slot = slots[scene_index]
            if getattr(slot, "has_clip", False):
                slot.fire()


class FakeTrackView:
    def __init__(self):
        self.selected_device = None


class FakeTrack:
    def __init__(
        self,
        name="Track",
        has_midi_input=True,
        devices=None,
        clip_slots_count=1,
    ):
        self.name = name
        self.has_midi_input = bool(has_midi_input)
        self.has_audio_input = not self.has_midi_input
        self.arm = False
        self.auto_arm = False
        self.mute = False
        self.solo = False
        self.color = None
        self.color_index = None
        self.devices = list(devices or ())
        self._song = None
        self.clip_slots = []
        for _ in range(clip_slots_count):
            slot = FakeClipSlot()
            slot._track = self
            self.clip_slots.append(slot)
        self.view = FakeTrackView()
        self.mixer_device = FakeMixerDevice()
        self.playing_slot_index = -1
        self.fired_slot_index = -1
        self.stop_all_calls = 0

    def stop_all_clips(self):
        self.stop_all_calls += 1
        for slot in list(self.clip_slots):
            if (
                slot.is_playing
                or slot.is_recording
                or slot.is_triggered
                or getattr(self, "playing_slot_index", -1) >= 0
                or getattr(self, "fired_slot_index", -1) >= 0
            ):
                slot.stop()
        self.playing_slot_index = -1
        self.fired_slot_index = -1


class FakeSongView:
    def __init__(self):
        self.selected_track = None
        self._highlighted_clip_slot = None
        self._highlighted_clip_slot_listeners = []
        self.selected_scene = None
        self.detail_clip = None

    @property
    def highlighted_clip_slot(self):
        return self._highlighted_clip_slot

    @highlighted_clip_slot.setter
    def highlighted_clip_slot(self, value):
        self._highlighted_clip_slot = value
        for callback in list(self._highlighted_clip_slot_listeners):
            callback()

    def add_highlighted_clip_slot_listener(self, callback):
        self._highlighted_clip_slot_listeners.append(callback)

    def remove_highlighted_clip_slot_listener(self, callback):
        if callback in self._highlighted_clip_slot_listeners:
            self._highlighted_clip_slot_listeners.remove(callback)

    def select_device(self, device, force=False):
        track = self.selected_track
        if track is not None and getattr(track, "view", None) is not None:
            track.view.selected_device = device


class FakeApplicationView:
    def __init__(self):
        self.visible_views = set()
        self.show_calls = []
        self.hide_calls = []

    def is_view_visible(self, view_name):
        return view_name in self.visible_views

    def show_view(self, view_name):
        self.show_calls.append(view_name)
        if view_name == "Detail/Clip":
            self.visible_views.discard("Detail/DeviceChain")
        elif view_name == "Detail/DeviceChain":
            self.visible_views.discard("Detail/Clip")
        self.visible_views.add(view_name)

    def hide_view(self, view_name):
        self.hide_calls.append(view_name)
        self.visible_views.discard(view_name)
        if view_name == "Detail":
            self.visible_views.discard("Detail/Clip")
            self.visible_views.discard("Detail/DeviceChain")


class FakeSong:
    DEFAULT_SCALE_INTERVALS = (0, 2, 4, 5, 7, 9, 11)

    def __init__(
        self,
        tracks=None,
        root_note=0,
        scale_name="Major",
        scale_intervals=None,
        scale_catalog=None,
        scenes=None,
        return_tracks=None,
        application_view=None,
        set_name="",
    ):
        self.tempo = 120.0
        # Set identity for per-Set persistence tests (LOM Song.name).
        self.name = str(set_name)
        self.file_path = ""
        self._root_note = int(root_note)
        self._scale_name = str(scale_name)
        self.scale_catalog = scale_catalog
        self._scale_intervals = list(
            scale_intervals
            if scale_intervals is not None
            else self.DEFAULT_SCALE_INTERVALS
        )
        self._scale_listeners = {
            "root_note": [],
            "scale_name": [],
            "scale_intervals": [],
        }
        self.scenes = list(scenes or ())
        self.return_tracks = list(return_tracks or ())
        self.master_track = FakeTrack(
            name="Master", has_midi_input=False, clip_slots_count=0
        )
        self.tracks = list(tracks or ())
        for scene in self.scenes:
            self._attach_scene(scene)
        for track in self.tracks:
            self._attach_track(track)
        for track in self.return_tracks:
            self._attach_track(track)
        self.view = FakeSongView()
        self.application_view = (
            application_view
            if application_view is not None
            else FakeApplicationView()
        )
        self.is_playing = False
        self._is_playing_listeners = []
        self._session_record = False
        self.midi_recording_quantization = RecordingQuantization.SIXTEENTH
        self._current_song_time = 0.0
        self._current_song_time_listeners = []
        self.undo_calls = 0
        self.begin_undo_step_calls = 0
        self.end_undo_step_calls = 0
        self._undo_actions = []
        self.undo_groups = []
        self.ungrouped_mutations = []
        self._open_undo_groups = []

    @property
    def is_playing(self):
        return getattr(self, "_is_playing", False)

    @is_playing.setter
    def is_playing(self, value):
        new_value = bool(value)
        previous = getattr(self, "_is_playing", False)
        self._is_playing = new_value
        if new_value != previous:
            for callback in list(
                getattr(self, "_is_playing_listeners", ())
            ):
                callback()

    def add_is_playing_listener(self, callback):
        self._is_playing_listeners.append(callback)

    def remove_is_playing_listener(self, callback):
        if callback in self._is_playing_listeners:
            self._is_playing_listeners.remove(callback)

    @property
    def current_song_time(self):
        return self._current_song_time

    @current_song_time.setter
    def current_song_time(self, value):
        self._current_song_time = float(value)
        for callback in list(self._current_song_time_listeners):
            callback()

    def add_current_song_time_listener(self, callback):
        self._current_song_time_listeners.append(callback)

    def remove_current_song_time_listener(self, callback):
        if callback in self._current_song_time_listeners:
            self._current_song_time_listeners.remove(callback)

    @property
    def root_note(self):
        return self._root_note

    @root_note.setter
    def root_note(self, value):
        self._root_note = value
        self._notify_scale_listeners("root_note")

    @property
    def scale_name(self):
        return self._scale_name

    @scale_name.setter
    def scale_name(self, value):
        self._scale_name = value
        intervals_changed = self._apply_scale_catalog_intervals(value)
        self._notify_scale_listeners("scale_name")
        if intervals_changed:
            self._notify_scale_listeners("scale_intervals")

    def _apply_scale_catalog_intervals(self, scale_name):
        catalog = self.scale_catalog
        if not catalog:
            return False
        for entry in normalize_scale_catalog(catalog):
            if entry.name != scale_name:
                continue
            self._scale_intervals = list(entry.intervals)
            return True
        return False

    def get_all_scales_ordered(self):
        if self.scale_catalog is None:
            return []
        return self.scale_catalog

    @property
    def scale_intervals(self):
        return self._scale_intervals

    @scale_intervals.setter
    def scale_intervals(self, value):
        self._scale_intervals = value
        self._notify_scale_listeners("scale_intervals")

    def _notify_scale_listeners(self, name):
        for callback in list(self._scale_listeners[name]):
            callback()

    def add_root_note_listener(self, callback):
        self._scale_listeners["root_note"].append(callback)

    def remove_root_note_listener(self, callback):
        if callback in self._scale_listeners["root_note"]:
            self._scale_listeners["root_note"].remove(callback)

    def add_scale_name_listener(self, callback):
        self._scale_listeners["scale_name"].append(callback)

    def remove_scale_name_listener(self, callback):
        if callback in self._scale_listeners["scale_name"]:
            self._scale_listeners["scale_name"].remove(callback)

    def add_scale_intervals_listener(self, callback):
        self._scale_listeners["scale_intervals"].append(callback)

    def remove_scale_intervals_listener(self, callback):
        if callback in self._scale_listeners["scale_intervals"]:
            self._scale_listeners["scale_intervals"].remove(callback)

    def _attach_scene(self, scene):
        if not hasattr(scene, "_song"):
            return
        try:
            scene._song = self
        except Exception:
            pass

    def _attach_track(self, track):
        try:
            track._song = self
        except Exception:
            pass
        mixer = getattr(track, "mixer_device", None)
        ensure_sends = getattr(mixer, "ensure_sends", None)
        if callable(ensure_sends):
            try:
                ensure_sends(len(self.return_tracks))
            except Exception:
                pass

    @property
    def visible_tracks(self):
        return list(self.tracks)

    @property
    def session_record(self):
        return self._session_record

    def stop_all_clips(self):
        for track in list(self.tracks):
            stopper = getattr(track, "stop_all_clips", None)
            if callable(stopper):
                try:
                    stopper()
                except Exception:
                    pass
        for track in list(self.return_tracks):
            for slot in getattr(track, "clip_slots", ()) or ():
                try:
                    slot.stop()
                except Exception:
                    pass
        return None

    @session_record.setter
    def session_record(self, value):
        self._session_record = bool(value)
        if self._session_record:
            return
        tracks = list(self.tracks)
        selected = getattr(self.view, "selected_track", None)
        if selected is not None and selected not in tracks:
            tracks.append(selected)
        for track in tracks:
            for slot in getattr(track, "clip_slots", ()) or ():
                try:
                    slot.is_recording = False
                except Exception:
                    pass

    def select_track(self, track, clip_slot_index=0):
        self._attach_track(track)
        self.view.selected_track = track
        if track is not None and track.clip_slots:
            self.view.highlighted_clip_slot = track.clip_slots[clip_slot_index]
        else:
            self.view.highlighted_clip_slot = None

    def start_playing(self):
        self.is_playing = True

    def stop_playing(self):
        self.is_playing = False

    def continue_playing(self):
        self.is_playing = True

    def undo(self):
        self.undo_calls += 1
        if self._undo_actions:
            self._undo_actions.pop()()

    def push_undo(self, action):
        self._undo_actions.append(action)

    def begin_undo_step(self):
        self.begin_undo_step_calls += 1
        group = FakeUndoGroup()
        self.undo_groups.append(group)
        self._open_undo_groups.append(group)

    def end_undo_step(self):
        self.end_undo_step_calls += 1
        if self._open_undo_groups:
            self._open_undo_groups.pop()

    def record_mutation(self, mutation):
        if self._open_undo_groups:
            self._open_undo_groups[-1].mutations.append(mutation)
        else:
            self.ungrouped_mutations.append(mutation)

    def clear_undo_log(self):
        self.undo_groups.clear()
        self.ungrouped_mutations.clear()
        self._open_undo_groups.clear()
        self.undo_calls = 0
        self.begin_undo_step_calls = 0
        self.end_undo_step_calls = 0

    def create_midi_track(self, index):
        track = FakeTrack(name="MIDI %d" % (index + 1))
        self._attach_track(track)
        self.tracks.insert(index, track)
        return track

class FakeLomBackend(LomLiveBackend):
    """LOM-adapter backend fixture over the in-memory FakeSong objects.

    This subclasses ``LomLiveBackend`` deliberately: tests exercise the
    production LOM-mapping adapter against FakeSong rather than a separate
    backend seam implementation.
    """

    def __init__(self, song=None):
        self.song = song if song is not None else FakeSong()
        super().__init__(self.song)

    @property
    def undo_groups(self):
        return self.song.undo_groups

    @property
    def ungrouped_mutations(self):
        return self.song.ungrouped_mutations
