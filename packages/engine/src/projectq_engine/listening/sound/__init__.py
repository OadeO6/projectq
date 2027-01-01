"""The sound as everything in `listening` takes it."""

from pathlib import Path

import numpy as np
import soundfile
from numpy.typing import NDArray

RATE = 16_000
"""Samples a second, in one channel: what `prepare` writes."""

Samples = NDArray[np.float32]
"""From -1 to 1."""


def read(sound: Path) -> Samples:
    samples, rate = soundfile.read(sound, dtype="float32")
    if rate != RATE or samples.ndim != 1:
        raise ValueError(f"{sound} is not a sound that `prepare` made: {rate} samples a second, {samples.shape}")
    return np.asarray(samples, np.float32)


def part(sound: Samples, start: float, end: float) -> Samples:
    """These seconds of it, as far as there are any."""
    first = int(max(0, start) * RATE)
    return sound[first : max(first, int(end * RATE))]
