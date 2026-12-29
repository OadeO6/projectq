"""When a sound is played, by the clock of its file.

Each piece of a video says when it is played. Where nothing is, before a sound that begins late or where a recorder
was interrupted, ffmpeg goes on without a pause, and every word after it would come too early. So the clock is read
here, and the silence is put in afterwards: the decoding itself is not touched.

What is looked at are the blocks that come out of the decoder. How many samples each holds is exact, while the lengths
that a file gives of its packets are rounded, or made up: added over an hour they are off by most of a minute.
"""

from dataclasses import dataclass
from itertools import pairwise

import numpy as np
from numpy.typing import NDArray

SLACK = 0.05
"""Seconds from which on a difference counts. A block of HE-AAC is 46 ms, and the clock of a browser trembles."""
_FEW = 3
"""Blocks: fewer in a row do not make a clock. One damaged byte can set a single one hours ahead."""
_DRIFT = 0.05
"""So much faster or slower than the sound a clock may run. One that stands still or races is none."""
_LONG = 6.0
"""Seconds of sound. What the clock says of more than that is no damaged byte: a piece of a file for which the time
stands once is 5 s long, as ffmpeg writes it."""

Seconds = NDArray[np.float64]


@dataclass(frozen=True)
class Silence:
    after: float
    """Seconds of sound that come before it."""
    seconds: float


@dataclass(frozen=True)
class _Stretch:
    """Blocks in a row between which the clock does not jump. How far it is ahead of the sound, at both ends: it may run
    a little faster or slower, which is followed and is no silence."""

    first: int
    """The number of its first block."""
    begins: float
    ends: float


def silences(at: Seconds, lengths: Seconds) -> tuple[list[Silence], float]:
    """Where the clock runs on and there is no sound. With it: by how many seconds words may still be early or late.

    at: when each block is played, from where the file begins; nan where it does not say. At a jump the sound catches up
    with the clock, and so with what was lost little by little before it; there is never more silence than the clock is
    ahead. A clock that is set back takes nothing away, and a jump that is taken back was none: the time of a whole
    piece of the file was wrong. That alone is no reason to doubt the words, unless it lasts for _LONG."""
    after = np.concatenate([[0.0], np.cumsum(lengths)[:-1]])
    ahead = _filled(at - after)
    jumps = np.flatnonzero(np.abs(np.diff(ahead)) > SLACK) + 1
    clock, counts = [_Stretch(0, 0.0, 0.0)], np.zeros(len(at), np.bool)
    for first, end in pairwise([0, *jumps.tolist(), len(at)]):
        one = _Stretch(first, float(ahead[first]), float(ahead[end - 1]))
        if end - first < _FEW:
            continue
        counts[first:end] = True
        if abs(one.ends - one.begins) > SLACK + _DRIFT * (after[end - 1] - after[first]):
            continue
        taken_back = len(clock) > 1 and _same(clock[-1].begins - clock[-2].ends, clock[-1].ends - one.begins)
        if taken_back:
            counts[clock.pop().first : first] = False
        if taken_back or _same(clock[-1].ends, one.begins):
            clock[-1] = _Stretch(clock[-1].first, clock[-1].begins, one.ends)
        else:
            clock.append(one)
    found, put_in = [], 0.0
    for before, now in pairwise(clock):
        if now.begins > before.ends and now.begins - put_in > SLACK:
            found.append(Silence(float(after[now.first]), now.begins - put_in))
            put_in = now.begins
    off = np.abs(ahead - _put_in(found, after))
    noise = _within(found, after + ahead)
    return found, max(float(off[counts].max(initial=0)), _for_long(off[~noise], lengths[~noise]))


def between(silent: list[Silence], begins: float, ends: float) -> tuple[list[Silence], float]:
    """What is heard of the silences from one time of the clock to another. With it: how much of them comes before."""
    found, before, put_in = [], 0.0, 0.0
    for one in silent:
        since, until = one.after + put_in, one.after + put_in + one.seconds
        put_in += one.seconds
        before += max(0.0, min(until, begins) - since)
        if (seconds := min(until, ends) - max(since, begins)) > 0:
            found.append(Silence(one.after - (begins - before), seconds))
    return found, before


def _put_in(found: list[Silence], after: Seconds) -> Seconds:
    """How much silence comes before each block."""
    so_far = np.cumsum([0.0, *(one.seconds for one in found)])
    return so_far[np.searchsorted([one.after for one in found], after, side="right")]


def _within(found: list[Silence], at: Seconds) -> NDArray[np.bool]:
    """Which blocks are played, by the clock, where silence was put in. A recorder that sends nothing in a pause still
    sends one now and then, of the noise in the room: that one comes too early, and no word does."""
    ends = np.cumsum([one.seconds for one in found]) + [one.after for one in found]
    begins = ends - [one.seconds for one in found]
    return np.searchsorted(begins, at, side="right") > np.searchsorted(ends, at, side="right")


def _for_long(off: Seconds, lengths: Seconds) -> float:
    """By how much more than _LONG of the sound is off, whatever the clock looks like there."""
    most_first = np.argsort(-off)
    long = np.flatnonzero(np.cumsum(lengths[most_first]) > _LONG)
    return float(off[most_first[long[0]]]) if len(long) else 0.0


def _same(one: float, other: float) -> bool:
    return abs(one - other) <= SLACK


def _filled(ahead: Seconds) -> Seconds:
    """A block without a time follows on from the one before it."""
    known = np.where(np.isnan(ahead), 0, np.arange(len(ahead)))
    return np.nan_to_num(ahead[np.maximum.accumulate(known)])
