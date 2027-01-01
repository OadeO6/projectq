"""What each model says of a stretch of sound. Four of them hear the same sound in their own way: `main` hears all of
it, and the others are asked about places."""

import math
from collections.abc import Callable

import numpy as np
from numpy.typing import NDArray

from projectq_engine.listening.sound import RATE, Samples

Numbers = NDArray[np.float32]
"""What the first two hear: a row for each 20 ms, and in it for each symbol the logarithm of how likely it is. The first
symbol is no letter."""

OnPart = Callable[[float], None]
"""Is told how much is done, from 0 to 1."""

ALMOST_NEVER = -30.0
"""For a symbol that cannot be there."""

THREADS = 2
"""How many cores a model takes. It is no setting: with four, the main model gives slightly other numbers (tested), and
the same sound must not be heard in other words on another machine."""


def rows_of(sound: Samples) -> int:
    """How many rows the first two give for it."""
    return math.ceil(
        len(sound) / RATE / 0.02
    )  # in this order: for some lengths it is one more than the 20 ms there are
