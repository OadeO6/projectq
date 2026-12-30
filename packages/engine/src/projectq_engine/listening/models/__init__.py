"""What each model says of a stretch of sound. Four of them hear the same sound in their own way: `main` hears all of
it, and the others are asked about places."""

import numpy as np
from numpy.typing import NDArray

Numbers = NDArray[np.float32]
"""What the first two hear: a row for each 20 ms, and in it for each symbol the logarithm of how likely it is. The first
symbol is no letter."""

ALMOST_NEVER = -30.0
"""For a symbol that cannot be there."""

THREADS = 2
"""How many cores a model takes. It is no setting: with four, the main model gives slightly other numbers (tested), and
the same sound must not be heard in other words on another machine."""
