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

    after: float
    begins: float
    ends: float


def silences(at: Seconds, lengths: Seconds) -> tuple[list[Silence], float]:
    """Where the clock runs on and there is no sound. With it: by how many seconds a word may still be early or late.

    at: when each block is played, from where the file begins; nan where it does not say. At a jump the sound catches up
    with the clock, and so with what was lost little by little before it; there is never more silence than the clock is
    ahead. A clock that is set back takes nothing away, and a jump that is taken back was none: the time of a whole
    piece of the file was wrong."""
    after = np.concatenate([[0.0], np.cumsum(lengths)[:-1]])
    ahead = _filled(at - after)
    jumps = np.flatnonzero(np.abs(np.diff(ahead)) > SLACK) + 1
    clock, off = [_Stretch(0.0, 0.0, 0.0)], 0.0
    for first, end in pairwise([0, *jumps.tolist(), len(at)]):
        one = _Stretch(float(after[first]), float(ahead[first]), float(ahead[end - 1]))
        if end - first < _FEW:
            continue
        if abs(one.ends - one.begins) > SLACK + _DRIFT * (after[end - 1] - one.after):
            off = max(off, abs(one.ends - one.begins))
            continue
        if len(clock) > 1 and _same(clock[-2].ends, one.begins):
            clock.pop()
        if _same(clock[-1].ends, one.begins):
            clock[-1] = _Stretch(clock[-1].after, clock[-1].begins, one.ends)
        else:
            clock.append(one)
    found, put_in, off = [], 0.0, max(off, abs(clock[0].ends))
    for before, now in pairwise(clock):
        if now.begins > before.ends and now.begins - put_in > SLACK:
            found.append(Silence(now.after, now.begins - put_in))
            put_in = now.begins
        off = max(off, abs(now.begins - put_in), abs(now.ends - put_in))
    return found, off


def _same(one: float, other: float) -> bool:
    return abs(one - other) <= SLACK


def _filled(ahead: Seconds) -> Seconds:
    """A block without a time follows on from the one before it."""
    known = np.where(np.isnan(ahead), 0, np.arange(len(ahead)))
    return np.nan_to_num(ahead[np.maximum.accumulate(known)])
