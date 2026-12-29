"""How a recitation flows: where its sound goes on, and where it pauses.

Everything is measured against its surroundings: a held note that fades, a quiet recording and one with music under it
have no level in common that would be "silent".
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from projectq_engine.listening.sound.measured import STEP, Measured

Levels = NDArray[np.float32]
Frames = NDArray[np.bool_]
"""Yes or no for each frame of 10 ms."""
Interval = tuple[float, float]
"""From and to, in seconds."""

_SHORTEST = 0.12
"""Seconds. The shortest dip that is a pause: a breath, or a new attack."""
_DEPTH = 14.0
"""Decibels below the surroundings that are silent in any recording."""
_PART_OF_RANGE, _LEAST_DEPTH, _LEAST_RANGE = 0.7, 6.0, 7.0
"""A loud recording that was compressed has shallow pauses. So less is enough there: this part of the range between the
floor and the surroundings, but 6 dB at least, and only where that range is 7 dB."""
_ABOVE_FLOOR = 5.0
"""Decibels above the floor that are still silent."""
_WIDE, _WIDE_DEPTH = 3000, 25.0
"""Frames, and decibels. In the middle of a long pause the surroundings are the pause itself, and nothing dips below
them. So what is 25 dB below the loudest of 30 s is silent too. (Four words once stood in a silence of 4.6 s.)"""


@dataclass(frozen=True)
class Pause:
    start: float
    end: float
    length: float
    """Counted in frames: `end - start` can differ from it in the last digit, and it is held against limits."""


class Flow:
    def __init__(self, measured: Measured) -> None:
        level = np.convolve(np.pad(measured.level, 2, mode="edge"), np.ones(5) / 5, mode="valid").astype(np.float32)
        self.level: Levels = level
        """Decibels, smoothed over 50 ms."""
        floor = _rolling(level, 1000, 5)
        around = _rolling(level, 300, 90)
        widely_around = _rolling(level, _WIDE, 90)
        spread = around - floor
        dips = (around - level >= np.clip(_PART_OF_RANGE * spread, _LEAST_DEPTH, _DEPTH)) & (spread >= _LEAST_RANGE)
        margin = np.where(spread > 12, _ABOVE_FLOOR, 0.25 * spread)
        near_floor = (level < floor + margin) & (spread > 8)
        long_silence = (widely_around - level >= _WIDE_DEPTH) & (widely_around - floor >= _WIDE_DEPTH)
        silent = _without_blips(dips | near_floor | long_silence)
        self.pauses = [
            Pause(first * STEP, end * STEP, (end - first) * STEP)
            for first, end, value in _runs(silent)
            if value and (end - first) * STEP >= _SHORTEST
        ]

    def pauses_in(self, start: float, end: float, shortest: float) -> list[Pause]:
        """Those that lie in this stretch, or reach into it."""
        return [p for p in self.pauses if p.end > start and p.start < end and p.length >= shortest]

    def pause_at(self, time: float) -> Pause | None:
        return next((p for p in self.pauses if p.start <= time <= p.end), None)

    def pause_after(self, time: float, shortest: float) -> Pause | None:
        """The first one that begins then or later."""
        return next((p for p in self.pauses if p.start >= time and p.length >= shortest), None)

    def pause_before(self, time: float, shortest: float) -> Pause | None:
        """The last one that has ended by then."""
        return next((p for p in reversed(self.pauses) if p.end <= time and p.length >= shortest), None)

    def units(self, shortest_pause: float) -> list[Interval]:
        """The sound between the pauses that are as long as this."""
        units, since = [], 0.0
        for pause in self.pauses:
            if pause.length >= shortest_pause:
                units.append((since, pause.start))
                since = pause.end
        units.append((since, len(self.level) * STEP))
        return [(start, end) for start, end in units if end - start > 0.15]

    def units_within(self, start: float, end: float, shortest_pause: float, longer_than: float = 0.0) -> list[Interval]:
        """The parts of them that are between these seconds."""
        parts = [(max(a, start), min(b, end)) for a, b in self.units(shortest_pause)]
        return [(a, b) for a, b in parts if b - a > longer_than]

    def explained(self, words: Iterable[Interval]) -> tuple[Frames, Frames]:
        """Where there is sound, and where a word is less than 0.3 s away."""
        count = len(self.level)
        sound, near = np.zeros(count, bool), np.zeros(count, bool)
        for start, end in self.units(0.25):
            if end - start >= 0.3:
                sound[int(start / STEP) : int(end / STEP) + 1] = True
        sound &= self.level >= -50.0  # digital silence and a dead line are no sound; what noise is, no level can tell
        for start, end in words:
            near[max(0, int((start - 0.3) / STEP)) : max(0, int((end + 0.3) / STEP) + 1)] = True
        return sound, near


def _rolling(level: Levels, width: int, percentile: int) -> Levels:
    """The percentile of the frames around each frame, reckoned for one frame in ten of the width and interpolated in
    between."""
    count, half = len(level), width // 2
    at = np.arange(0, count, max(1, width // 10))
    values = np.empty(len(at), np.float32)
    whole = (at - half >= 0) & (at + half + 1 <= count)
    if whole.any():
        windows = np.lib.stride_tricks.sliding_window_view(level, 2 * half + 1)
        values[whole] = np.percentile(windows[at[whole] - half], percentile, axis=1)
    for n in np.flatnonzero(~whole):  # cut off by the beginning or the end
        values[n] = np.percentile(level[max(0, at[n] - half) : at[n] + half + 1], percentile)
    return np.interp(np.arange(count), at, values).astype(np.float32)


def _runs(frames: Frames) -> list[tuple[int, int, bool]]:
    """From, to and the value, of stretches with one value."""
    edges: Sequence[int] = [0, *(np.flatnonzero(frames[1:] != frames[:-1]) + 1).tolist(), len(frames)]
    return [(a, b, bool(frames[a])) for a, b in zip(edges, edges[1:], strict=False) if b > a]


def _without_blips(silent: Frames) -> Frames:
    """Up to 40 ms of sound inside a pause belong to the pause, and less than 60 ms of silence inside sound to it."""
    cleaned, count = silent.copy(), len(silent)
    runs = [(a, b, value) for a, b, value in _runs(silent) if a > 0 and b < count]
    for first, end, value in runs:
        if not value and end - first <= 4:
            cleaned[first:end] = True
    for first, end, value in runs:
        if value and end - first < 6:
            cleaned[first:end] = False
    return cleaned
