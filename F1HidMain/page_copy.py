"""Pure page-copy helpers for Sequencer Steps (ticket 31).

The Steps view extends clips in whole 16-step pages (16/32/48/64 steps).
Copying source pages into the extended target pages uses the tiling map
``target_page % baseline_pages``: 16->32 copies P1 into P2, 16->48 copies
P1 into P2/P3, 32->64 copies P1/P2 into P3/P4, and 48->64 copies P1 into P4.
Multiple extensions before a copy accumulate from the original baseline.

These helpers keep the tiling arithmetic, note partitioning, copy plan,
pending-copy hints, note signature and extension state machine pure so the
Steps controller only coordinates refresh, backend writes and undo.
"""

import math

from .backend import STEP_BEATS, ClipNote

STEPS_PER_PAGE = 16
STEP_PAGE_COUNT = 4
PAGE_BEATS = STEPS_PER_PAGE * STEP_BEATS

COPY_NOTHING_MESSAGE = "F1: Nothing to copy — no extended pages"
COPY_EMPTY_SOURCE_MESSAGE = (
    "F1: Nothing to copy — source pages are empty"
)
COPY_FAILED_MESSAGE = "F1HidMain: failed to copy step pages"
COPY_RECORDING_MESSAGE = (
    "F1HidMain: cannot copy pages while the selected clip slot is recording"
)
PENDING_COPY_PREFIX = "F1: Pending page copy — "
COPY_GESTURE_HINT_PREFIX = "S1 + Encoder Push copies "


def pages_from_steps(steps):
    """Clamp a step count to whole 16-step pages 1..4."""
    try:
        value = int(round(float(steps) / STEPS_PER_PAGE))
    except (TypeError, ValueError):
        value = 1
    return max(1, min(STEP_PAGE_COUNT, value))


def page_index_for_note(note, tolerance):
    """Return the zero-based page containing a note's start time."""
    try:
        start = float(note.start_time)
    except (TypeError, ValueError):
        return None
    return int(math.floor((start + tolerance) / PAGE_BEATS))


def tiling_map(baseline_pages, current_pages):
    """Return ``(target_page, source_page, offset_beats)`` tuples.

    ``baseline_pages`` is the loop length before the first extension since
    the last copy; ``current_pages`` is the current loop length. Target
    pages are ``baseline_pages .. current_pages - 1`` and wrap through the
    source pages from the original baseline.
    """
    baseline_pages = max(1, min(STEP_PAGE_COUNT, int(baseline_pages)))
    current_pages = max(1, min(STEP_PAGE_COUNT, int(current_pages)))
    if current_pages <= baseline_pages:
        return ()
    entries = []
    for target_page in range(baseline_pages, current_pages):
        source_page = target_page % baseline_pages
        offset = (target_page - source_page) * PAGE_BEATS
        entries.append((target_page, source_page, float(offset)))
    return tuple(entries)


def partition_notes(notes, baseline_pages, current_pages, tolerance):
    """Split clip notes into source-page buckets and target notes.

    Notes are assigned to a page by their start time; notes starting in
    target pages are returned for atomic replacement, while notes from
    earlier pages that merely overlap into target pages stay untouched.
    """
    source_notes = [[] for _ in range(max(1, int(baseline_pages)))]
    target_notes = []
    for note in notes:
        page = page_index_for_note(note, tolerance)
        if page is None:
            continue
        if 0 <= page < baseline_pages:
            source_notes[page].append(note)
        elif baseline_pages <= page < current_pages:
            target_notes.append(note)
    return source_notes, target_notes


def build_copied_notes(source_notes, baseline_pages, current_pages):
    """Build copied notes for every target page from source pages.

    Every note field carried by ``ClipNote`` (pitch/chord voice, start,
    duration, velocity, probability) is preserved; ``start_time`` is offset
    by whole pages so page-relative timing, nudge offsets, ratchet spacing
    and gate/slide durations stay intact.
    """
    copied = []
    for _target_page, source_page, offset in tiling_map(
        baseline_pages, current_pages
    ):
        if source_page >= len(source_notes):
            continue
        for note in source_notes[source_page]:
            copied.append(
                ClipNote(
                    pitch=int(note.pitch),
                    start_time=float(note.start_time) + offset,
                    duration=float(note.duration),
                    velocity=int(note.velocity),
                    probability=float(note.probability),
                    mute=bool(getattr(note, "mute", False)),
                    velocity_deviation=float(
                        getattr(note, "velocity_deviation", 0.0)
                    ),
                    release_velocity=float(
                        getattr(note, "release_velocity", 64.0)
                    ),
                )
            )
    return tuple(copied)


def clone_notes(notes):
    """Copy notes without Stable IDs for rollback re-adds."""
    return tuple(
        ClipNote(
            pitch=int(note.pitch),
            start_time=float(note.start_time),
            duration=float(note.duration),
            velocity=int(note.velocity),
            probability=float(note.probability),
            mute=bool(getattr(note, "mute", False)),
            velocity_deviation=float(
                getattr(note, "velocity_deviation", 0.0)
            ),
            release_velocity=float(
                getattr(note, "release_velocity", 64.0)
            ),
        )
        for note in notes
    )


def clip_notes_signature(notes):
    """Order-independent content signature used to validate copy undo."""
    return tuple(
        sorted(
            (
                int(note.pitch),
                round(float(note.start_time), 6),
                round(float(note.duration), 6),
                int(note.velocity),
                round(float(note.probability), 6),
            )
            for note in notes
        )
    )


def source_pages_label(baseline_pages):
    if baseline_pages <= 1:
        return "P1"
    return "P1-P%d" % baseline_pages


def target_pages_label(baseline_pages, current_pages):
    return ", ".join(
        "P%d" % (page + 1)
        for page in range(baseline_pages, current_pages)
    )


def pending_copy_hint(baseline_pages, current_pages):
    """Return the S1+encoder-push copy reminder, or ``None``."""
    if baseline_pages is None or current_pages <= baseline_pages:
        return None
    return "%s%s into %s" % (
        COPY_GESTURE_HINT_PREFIX,
        source_pages_label(baseline_pages),
        target_pages_label(baseline_pages, current_pages),
    )


def copy_status_message(baseline_pages, current_pages):
    return "F1: Copied %s into %s" % (
        source_pages_label(baseline_pages),
        target_pages_label(baseline_pages, current_pages),
    )


def extension_state_update(known_pages, pending_baselines, key, pages):
    """Track per-clip page counts and pending-copy baselines in memory.

    On an increase, the first not-yet-copied page count becomes the
    baseline; later increases keep it so multiple extensions accumulate
    from the original baseline. Shrinking clears pending only once the
    page count reaches or drops below the baseline.
    """
    previous = known_pages.get(key)
    if previous is None:
        known_pages[key] = pages
        return
    if pages > previous:
        if key not in pending_baselines:
            pending_baselines[key] = previous
    elif pages < previous:
        baseline = pending_baselines.get(key)
        if baseline is not None and pages <= baseline:
            pending_baselines.pop(key, None)
    known_pages[key] = pages
