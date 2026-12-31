"""When a caption is on the screen: from the first sound of its first word until its last word is over.

A word is not over with its last letter. The last vowel is held, sinks and is taken up again, and no letter is written
then. After it the caption stays a little longer, for half of the pause that follows.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import pairwise

import numpy as np

from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound.flow import Flow, Pause
from projectq_engine.listening.sound.held import QUIETER
from projectq_engine.listening.sound.measured import STEP, in_a_row
from projectq_engine.listening.words import Word
from projectq_engine.listening.writing import ROW

_PAUSE = 0.12
"""Seconds of a dip that is the end of a sound."""
_OF_PAUSE, _STAYS = 0.5, 0.6
"""The part of the pause for which a caption stays, and the most seconds."""
_NEAR, _BEFORE_NEXT = 0.05, 0.03
_NO_PAUSE = 0.5
"""Seconds. Taken for the pause where the recording ends without one."""
_AT_LEAST = 0.1

_LONGEST_TAIL, _LONG_TAIL = 10.0, 3.0
"""Seconds after the last letter. Of 15,712 captions the longest had 9.0, and 99.9 in 100 less than 4.4."""
_VOICED, _AFTER_VOICE = 0.6, 0.6
"""How steady a voice is at least (echo and noise have 0.2), and seconds that a long tail goes on after it."""
_SPEECH, _SPEECH_WITHIN = 5, 2.0
"""Letters, and seconds. So many in so short a time are somebody speaking."""

_LOUDER, _LOUD, _REACH = 10.0, 20, 2.0
"""Decibels above the words, frames of 10 ms, and seconds in which a much louder sound may follow."""
_QUIET, _TAKEN_OUT = 15, 3.0
"""Frames in which the end has faded, and seconds of the louder sound."""


@dataclass(eq=False, slots=True)
class Shown:
    """The words of a caption, and from when to when it is on the screen."""

    words: list[Word]
    start: float
    end: float


def shown(words: Sequence[Word], captions: Sequence[range], recording: Recording) -> list[Shown]:
    """captions: the places of the words of each."""
    held = recording.held_sound
    found: list[Shown] = []
    for places in captions:
        own = [replace(words[n]) for n in places]
        after = words[places.stop].start if places.stop < len(words) else None
        found.append(Shown(own, own[0].start, _end(own, after, recording)))
    for before, caption in zip([None, *found], found, strict=False):
        begins = held.since(caption.start, before.end + _NEAR if before else 0.0)
        if begins < caption.start - 0.1:
            caption.start = caption.words[0].start = begins
    for before, caption in pairwise(found):
        if caption.start < before.end:
            before.end = max(before.start + _AT_LEAST, caption.start)
    return found


def _end(words: Sequence[Word], after: float | None, recording: Recording) -> float:
    """after: when the next word begins, if there is one."""
    flow, start, last = recording.flow, words[0].start, words[-1]
    latest = recording.length if after is None else after - _NEAR
    last_moment = math.inf if after is None else after - _BEFORE_NEXT
    pause = flow.pause_from(last.end - _NEAR, _PAUSE)
    if pause and (after is None or pause.start < after - 0.02):
        over, room = max(pause.start, last.start + _AT_LEAST), pause.length if after is None else after - pause.start
    else:
        over, room = (last.end + 0.3, _NO_PAUSE) if after is None else (after - _NEAR, 0.0)
    if not (pause and pause.start < last.end):
        over = max(over, last.end + _NEAR)
    end = min(over + _stay(room), last_moment)

    held_until = recording.held_sound.until(start, last.end, latest, over, after)
    if held_until > over + _NEAR:
        room = _room(flow.pause_from(held_until - _NEAR, _PAUSE), held_until, after)
        end = max(end, min(held_until + _stay(room), last_moment))
    louder = _end_before_louder(start, last.end, latest, flow)
    if louder is not None:
        end = max(end, louder)
    return min(recording.length, max(_without_long_tail(last.end, end, recording), last.end + _AT_LEAST))


def _stay(room: float) -> float:
    return min(_STAYS, _OF_PAUSE * room) if room > 0 else 0.0


def _room(pause: Pause | None, over: float, after: float | None) -> float:
    if after is None:
        return pause.length if pause else _NO_PAUSE
    return min(max(0.0, after - over), pause.length if pause else math.inf)


def _end_before_louder(start: float, end: float, latest: float, flow: Flow) -> float | None:
    """Pauses are measured against the loudest sound around. So beside a much louder one (a jingle, a clap) the held
    end of a recitation counts as silence. None if there is no such sound. Otherwise the end without it."""
    level = flow.measured.level
    first, stop = int(end * 100), int(min(end + _REACH, latest) * 100)
    if end - start < 0.2 or stop - first < _LOUD:
        return None
    loud = float(np.percentile(level[int(start * 100) : first + 1], 75))
    # The last frame is left out here and below, as in engine1-fork.
    at = in_a_row(level[first:stop][:-1] > loud + _LOUDER, _LOUD)
    if at is None:
        return None
    begins = (first + at) * STEP
    without = level.copy()
    without[first + at : int(min(begins + _TAKEN_OUT, latest) * 100)] = float(np.percentile(level, 5))
    pause = Flow(replace(flow.measured, level=without)).pause_from(end - _NEAR, _PAUSE)
    over = pause.start if pause else begins
    faded = in_a_row(level[first : first + at][:-1] < loud - QUIETER, _QUIET)
    if faded is not None:
        over = min(over, (first + faded) * STEP)
    return min(max(over, end), begins - 0.02)


def _without_long_tail(last: float, end: float, recording: Recording) -> float:
    """Never long after the last word: a caption once stayed for minutes, over all that nothing explained. last: when
    the last word ends."""
    end = min(end, last + _LONGEST_TAIL)
    if end - last > _LONG_TAIL:
        steadiness = recording.flow.measured.steadiness
        first = int((last + 0.3) * 100)
        voiced = np.flatnonzero(steadiness[first : int(end * 100) + 1] >= _VOICED)
        end = min(end, (first + int(voiced[-1])) * STEP + _AFTER_VOICE if len(voiced) else last + _AFTER_VOICE)
    if end - last > _LONG_TAIL:
        letters = recording.held_sound.letters_in(int((last + 0.3) / ROW), int(end / ROW) + 1)
        for begins, fifth in zip(letters, letters[_SPEECH - 1 :], strict=False):
            if (fifth - begins) * ROW <= _SPEECH_WITHIN:
                end = min(end, begins * ROW)
                break
    return max(end, last)
