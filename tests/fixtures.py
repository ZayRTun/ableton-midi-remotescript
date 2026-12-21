"""Shared controller test fixtures."""

from F1Main.controller import SequencerController
from tests.fakes.live import (
    FakeDevice,
    FakeDeviceParameter,
    FakeLomBackend,
    FakeSong,
    FakeTrack,
    make_drum_rack,
)
from tests.fakes.surface import FakeSurfaceOutput


class FakeClock:
    def __init__(self, now=0.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def build_controller(song=None, bridge=None, clock=None, session_highlight=None):
    if song is None:
        song = FakeSong()
    backend = FakeLomBackend(song)
    surface = FakeSurfaceOutput()
    logs = []
    controller = SequencerController(
        backend=backend,
        bridge=bridge,
        surface=surface,
        log_message=logs.append,
        clock=clock,
        session_highlight=session_highlight,
    )
    return controller, surface, logs, backend


def drum_song(populated=(36, 38), clip_slots_count=1):
    track = FakeTrack(
        name="Drums",
        devices=[make_drum_rack(populated)],
        clip_slots_count=clip_slots_count,
    )
    song = FakeSong(tracks=[track])
    song.select_track(track)
    return song, track


def melodic_song(
    root_note=0,
    scale_intervals=None,
    clip_slots_count=1,
    scale_name="Major",
    scale_catalog=None,
):
    track = FakeTrack(
        name="Synth",
        devices=[FakeDevice(name="Drift")],
        clip_slots_count=clip_slots_count,
    )
    song = FakeSong(
        tracks=[track],
        root_note=root_note,
        scale_name=scale_name,
        scale_intervals=scale_intervals,
        scale_catalog=scale_catalog,
    )
    song.select_track(track)
    return song, track


def make_device(name="Device", parameter_count=8, value=0.5):
    parameters = [
        FakeDeviceParameter(
            name="P%d" % index,
            value=value,
            min=0.0,
            max=1.0,
        )
        for index in range(parameter_count)
    ]
    return FakeDevice(name=name, parameters=parameters)


def melodic_device_song(
    device=None,
    value=0.5,
    root_note=0,
    clip_slots_count=1,
    selected_device=True,
):
    if device is None:
        device = make_device("Drift", parameter_count=8, value=value)
    track = FakeTrack(
        name="Synth",
        devices=[device],
        clip_slots_count=clip_slots_count,
    )
    if selected_device:
        track.view.selected_device = device
    song = FakeSong(tracks=[track], root_note=root_note)
    song.select_track(track)
    return song, track, device


def drum_pad_song(pads, devices=None):
    rack = FakeDevice(
        name="Drum Rack",
        drum_pads=list(pads),
        has_drum_pads=True,
        can_have_drum_pads=True,
    )
    track = FakeTrack(name="Drums", devices=list(devices or [rack]))
    song = FakeSong(tracks=[track])
    song.select_track(track)
    return song, track, rack
