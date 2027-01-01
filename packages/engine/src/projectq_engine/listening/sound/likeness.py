"""Does one stretch of a recording sound like another?

Who says the same words again says them in the same voice, in the same room and at nearly the same pace. So both sound
alike, also where echo and noise make every model deaf. No model is asked here: the energy in 40 bands of pitch, for
each 20 ms, is laid along that of the other stretch, a little faster or slower where that fits better.
"""

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
from numba import njit
from numpy.typing import NDArray

from projectq_engine.listening.sound import RATE, Samples
from projectq_engine.listening.sound.flow import Interval

FRAME = 0.02
"""Seconds from one frame to the next."""
_HOP, _WIDTH, _BANDS = 320, 400, 40
_LOWEST, _HIGHEST = 60.0, 7600.0
_AT_ONCE = 6000
"""Frames that are reckoned together, so that a long recording needs no more memory than a short one."""
_SHORTEST = 20
_APART = 0.6
"""Seconds between two ends that count as two places."""

Frames = NDArray[np.float32]


@dataclass(frozen=True)
class Same:
    """A place that sounds like an example."""

    start: float
    end: float
    unlike: float
    """0 when each frame is the same, 1 when they have nothing in common."""
    example: NDArray[np.int64]
    place: NDArray[np.int64]
    """Frames of the recording that belong together, one of the example and one of the place each."""

    def times(self, start: float, end: float) -> Interval:
        """Where these seconds of the example are in the place."""
        last = len(self.example) - 1
        since = int(np.searchsorted(self.example, int(round(start / FRAME)), side="left"))
        until = int(np.searchsorted(self.example, int(round(end / FRAME)), side="right")) - 1
        first, end_at = (min(max(at, 0), last) for at in (since, until))
        return float(self.place[first]) * FRAME, float(self.place[end_at] + 1) * FRAME


class Likeness:
    def __init__(self, sound: Samples) -> None:
        self._frames = _measured(sound)

    def same(self, example: Interval, room: Interval, most: int = 1) -> list[Same]:
        """The places between these seconds that sound most like the example, the best one first."""
        first, room_first = int(example[0] / FRAME), int(room[0] / FRAME)
        said = self._frames[first : int(example[1] / FRAME)]
        there = self._frames[room_first : min(int(room[1] / FRAME), len(self._frames))]
        if len(said) < _SHORTEST or len(there) < len(said) // 2:
            return []
        unlike, steps = _laid_along((1.0 - said @ there.T).astype(np.float32))
        by_end = unlike[-1] / len(said)
        usual = float(np.median(by_end))
        found: list[tuple[int, Same]] = []
        for at in np.argsort(by_end).tolist():
            if len(found) >= most or by_end[at] >= usual:
                break
            if any(abs(at - other) * FRAME < _APART for other, _ in found):
                continue
            begins, ours, theirs = _way(steps, len(said) - 1, at)
            start, end = round((room_first + begins) * FRAME, 2), round((room_first + at + 1) * FRAME, 2)
            by = round(float(by_end[at]), 3)
            found.append((at, Same(start, end, by, first + np.array(ours), room_first + np.array(theirs))))
        return [same for _, same in found]

    def by_chance(
        self, example: Interval, beside: Iterable[Interval], units: Iterable[Interval], times: int, length: float
    ) -> tuple[float, float] | None:
        """How unlike the example the best places in other parts of the recording are, and the standard deviation of
        that. beside: where it is not looked for. length: of each part. None if there are too few parts with sound."""
        random = np.random.RandomState(1)
        beside, units = list(beside), list(units)
        found: list[float] = []
        for _ in range(60):
            if len(found) >= times:
                break
            start = random.uniform(0, max(0.1, len(self._frames) * FRAME - length))
            end = start + length
            if any(start < until and end > since for since, until in beside):
                continue
            if sum(max(0, min(b, end) - max(a, start)) for a, b in units) < 0.5 * length:
                continue
            found += [same.unlike for same in self.same(example, (start, end))]
        return (float(np.mean(found)), float(np.std(found))) if len(found) >= 3 else None


def _measured(sound: Samples) -> Frames:
    """The logarithm of the energy in each band, less what is the same in every frame (the room, the noise), and each
    frame as loud as any other."""
    count = 1 + (len(sound) - _WIDTH) // _HOP
    if count <= 0:
        return np.zeros((0, _BANDS), np.float32)
    frames = np.empty((count, _BANDS), np.float32)
    fade, bands = np.hanning(_WIDTH).astype(np.float32), _bands()
    windows = np.lib.stride_tricks.sliding_window_view(np.asarray(sound, np.float32), _WIDTH)[::_HOP]
    for first in range(0, count, _AT_ONCE):
        energy = np.abs(np.fft.rfft(windows[first : first + _AT_ONCE] * fade, axis=1)) ** 2
        frames[first : first + _AT_ONCE] = np.log(energy @ bands.T + 1e-8)
    frames -= np.median(frames, axis=0, keepdims=True)
    return np.asarray(frames / (np.linalg.norm(frames, axis=1, keepdims=True) + 1e-6), np.float32)


def _bands() -> Frames:
    """How much of each pitch is in each band: triangles on the mel scale."""

    def mel(pitch: float) -> float:
        return float(2595 * np.log10(1 + pitch / 700.0))

    edges = 700 * (10 ** (np.linspace(mel(_LOWEST), mel(_HIGHEST), _BANDS + 2) / 2595.0) - 1)
    pitch = np.linspace(0, RATE / 2, _WIDTH // 2 + 1)
    bands = np.zeros((_BANDS, len(pitch)), np.float32)
    for n, (low, middle, high) in enumerate(zip(edges, edges[1:], edges[2:], strict=False)):
        bands[n] = np.clip(np.minimum((pitch - low) / (middle - low), (high - pitch) / (high - middle)), 0, None)
    return bands


@njit(cache=True)
def _laid_along(unlike):  # type: ignore[no-untyped-def]
    """The least sum of a way from the first frame of the example to each pair of frames, and its last step: 1 when both
    go on by a frame, 2 when the place goes on by two, 3 when the example does."""
    count, places = unlike.shape
    best = np.full((count, places), np.float32(1e9), np.float32)
    steps = np.zeros((count, places), np.int8)
    for at in range(places):
        best[0, at] = unlike[0, at]
    for n in range(1, count):
        for at in range(1, places):
            least, step = best[n - 1, at - 1], 1
            if at >= 2 and best[n - 1, at - 2] < least:
                least, step = best[n - 1, at - 2], 2
            if n >= 2 and best[n - 2, at - 1] < least:
                least, step = best[n - 2, at - 1], 3
            best[n, at] = unlike[n, at] + least
            steps[n, at] = step
    return best, steps


_STEPS = {1: (1, 1), 2: (1, 2), 3: (2, 1)}


def _way(steps: NDArray[np.int8], n: int, at: int) -> tuple[int, list[int], list[int]]:
    """Where the place begins, and the pairs of frames up to this one, in order."""
    ours, theirs = [n], [at]
    while n > 0:
        back, back_there = _STEPS.get(int(steps[n, at]), (2, 1))
        n, at = n - back, at - back_there
        if at < 0:
            return 0, ours[::-1], theirs[::-1]
        ours.append(n)
        theirs.append(at)
    return at, ours[::-1], theirs[::-1]
