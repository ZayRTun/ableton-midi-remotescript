"""Immutable step-cell index for one clip's notes.

Step matching, chord-presence checks, long-note continuation inference and
Keys clip-flash preparation all ask the same question repeatedly: which notes
start in a given 1/16 cell, which pitches occur there, and which earlier cell
still sounds into a later cell. Building those views once per clip revision
keeps render/tick work independent of how many notes the clip contains.
"""

import math

from .backend import MAX_SEQUENCE_STEPS, STEP_BEATS


def _finite_float(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(default)
    if number != number or abs(number) == float("inf"):
        return float(default)
    return number


class ClipContentIndex:
    """Read-only per-step note buckets and continuation map for one clip."""

    __module__ = __name__

    def __init__(
        self,
        notes=(),
        max_steps=MAX_SEQUENCE_STEPS,
        tolerance=1e-3,
    ):
        try:
            limit = max(1, int(max_steps))
        except (TypeError, ValueError):
            limit = MAX_SEQUENCE_STEPS
        self._max_steps = limit
        tolerance = max(0.0, _finite_float(tolerance, 1e-3))
        buckets = [[] for _ in range(limit)]
        ordered = []
        for note in notes or ():
            start = _finite_float(getattr(note, "start_time", 0.0), 0.0)
            cell_float = (start + tolerance) / STEP_BEATS
            if not math.isfinite(cell_float):
                continue
            cell = int(math.floor(cell_float))
            if 0 <= cell < limit:
                buckets[cell].append(note)
                ordered.append(note)
        for bucket in buckets:
            bucket.sort(
                key=lambda note: (
                    int(getattr(note, "pitch", 0)),
                    _finite_float(
                        getattr(note, "start_time", 0.0), 0.0
                    ),
                )
            )
        self._notes_by_step = tuple(tuple(bucket) for bucket in buckets)
        self._pitches_by_step = tuple(
            frozenset(int(getattr(note, "pitch", 0)) for note in bucket)
            for bucket in self._notes_by_step
        )
        continuation = [None] * limit
        for note in ordered:
            start = _finite_float(
                getattr(note, "start_time", 0.0), 0.0
            )
            duration = _finite_float(
                getattr(note, "duration", 0.0), 0.0
            )
            if duration <= 0.0:
                continue
            start_cell = int(
                math.floor((start + tolerance) / STEP_BEATS)
            )
            if start_cell < 0 or start_cell >= limit:
                continue
            end_bound = start + duration - tolerance
            cell = start_cell + 1
            while (
                cell < limit
                and cell * STEP_BEATS < end_bound
            ):
                existing = continuation[cell]
                if existing is None or start_cell > existing:
                    continuation[cell] = start_cell
                cell += 1
        self._continuation = tuple(continuation)

    @property
    def max_steps(self):
        return self._max_steps

    def notes_at(self, step_index):
        try:
            index = int(step_index)
        except (TypeError, ValueError):
            return ()
        if not 0 <= index < self._max_steps:
            return ()
        return self._notes_by_step[index]

    def pitches_at(self, step_index):
        try:
            index = int(step_index)
        except (TypeError, ValueError):
            return frozenset()
        if not 0 <= index < self._max_steps:
            return frozenset()
        return self._pitches_by_step[index]

    def continuation_source(self, step_index):
        try:
            index = int(step_index)
        except (TypeError, ValueError):
            return None
        if not 0 <= index < self._max_steps:
            return None
        return self._continuation[index]

    def chord_present(self, pitches, step_count):
        target = frozenset(int(pitch) for pitch in (pitches or ()))
        if not target:
            return False
        try:
            limit = int(step_count)
        except (TypeError, ValueError):
            limit = self._max_steps
        limit = max(0, min(limit, self._max_steps))
        for index in range(limit):
            if target.issubset(self._pitches_by_step[index]):
                return True
        return False
