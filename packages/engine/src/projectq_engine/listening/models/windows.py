"""How the second and the third model hear a long sound: 30 s at a time."""

from collections.abc import Sequence

import numpy as np

from projectq_engine.listening.models import Numbers
from projectq_engine.listening.sound import RATE, Samples

_WINDOW, _STEP, _EDGE = 30 * RATE, 28 * RATE, 1.0
"""Of each window but the first, the first second is not used, and of each but the last, the last one: at an edge a
model lacks what comes before or after."""
_LAST_STEP = 4 * RATE
"""A window that would begin in the last 4 s is not needed: another one that ends with the recording takes its place."""
_ROW = 0.04
"""Seconds that each row of their numbers stands for. Twice that of the main model."""


def windows(sound: Samples) -> list[tuple[int, Samples]]:
    """Each with its first sample."""
    starts = [0]
    if len(sound) > _WINDOW:
        starts = list(range(0, max(1, len(sound) - _LAST_STEP), _STEP))
        if starts[-1] + _WINDOW < len(sound):
            starts.append(len(sound) - _WINDOW)
    return [(start, sound[start : start + _WINDOW]) for start in starts]


def joined(sound: Samples, heard: Sequence[Numbers], unheard: Numbers) -> Numbers:
    """The numbers of the windows of this sound, each where it belongs: a row for each `_ROW`. unheard: the numbers of a
    row that no window has."""
    count = int(np.ceil(len(sound) / RATE / _ROW))
    numbers = np.tile(np.asarray(unheard, np.float32), (count, 1))
    starts, edge = [start for start, _ in windows(sound)], int(_EDGE / _ROW)
    for n, (start, window) in enumerate(zip(starts, heard, strict=True)):
        begin = round(start / RATE / _ROW)
        first = 0 if n == 0 else edge
        end = min(len(window) - (0 if n == len(starts) - 1 else edge), count - begin)
        if end > first:
            numbers[begin + first : begin + end] = window[first:end]
    return numbers


def in_rows_of_main(numbers: Numbers) -> Numbers:
    """Each row twice. And rounded to 16 bits: what engine1-fork kept of these two models, and so used, was."""
    return np.repeat(numbers, 2, axis=0).astype(np.float16).astype(np.float32)
