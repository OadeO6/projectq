"""Where a long sound can be cut."""

import numpy as np

from projectq_engine.listening.sound import RATE, Samples


def quiet_place(sound: Samples, at: int, within: int) -> int:
    """The sample in the middle of the quietest 0.1 s, near this one."""
    step = int(0.02 * RATE)
    first, end = max(0, at - within), min(len(sound), at + within)
    loud = np.array([float(np.mean(sound[n : n + step] ** 2)) for n in range(first, max(first, end - step), step)])
    if len(loud) < 6:
        return at
    around = np.convolve(loud, np.ones(5) / 5, mode="same")[2:-2]
    return first + (int(np.argmin(around)) + 2) * step + step // 2
