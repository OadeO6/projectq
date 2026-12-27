"""Where in a stretch of sound each of some given symbols is written."""

from collections.abc import Sequence

import numpy as np

from projectq_engine.listening.models.main import Numbers
from projectq_engine.listening.writing import NOTHING

SURE = -1.9
"""The logarithm of 0.15. A row in which a symbol is less likely than that does not decide where it begins or ends."""
_NEVER = -1e30


def aligned(numbers: Numbers, symbols: Sequence[int]) -> list[tuple[int, int] | None]:
    """The first and the last row of each symbol, on the most likely way through all of them in their order. None: that
    way has no row for it, because the stretch is too short.

    It is the Viterbi algorithm for CTC. The states are the symbols with "nothing" before, between and after them; from
    one row to the next, the way stays, goes one state on, or leaves out a "nothing" between two different symbols.
    """
    states = np.full(2 * len(symbols) + 1, NOTHING, np.int64)
    states[1::2] = symbols
    count = len(states)
    may_leap = np.zeros(count, bool)
    may_leap[2:] = (states[2:] != NOTHING) & (states[2:] != states[:-2])

    best = np.full(count, np.float32(_NEVER), np.float64)
    best[:2] = numbers[0, states[:2]]
    steps = np.zeros((len(numbers), count), np.int8)  # how many states the best way to a state came on
    for row in range(1, len(numbers)):
        one_on = np.concatenate(([_NEVER], best[:-1]))
        leap = np.where(may_leap, np.concatenate(([_NEVER, _NEVER], best[:-2])), _NEVER)
        ways = np.stack([best, one_on, leap])
        steps[row] = ways.argmax(0)
        best = ways.max(0) + numbers[row, states]

    state = count - 1 if best[count - 1] >= best[count - 2] else count - 2
    rows: list[list[int]] = [[] for _ in symbols]
    for row in range(len(numbers) - 1, -1, -1):
        if state % 2:
            rows[state // 2].append(row)
        state -= int(steps[row, state])
    found: list[tuple[int, int] | None] = []
    for symbol, its in zip(symbols, rows, strict=True):
        sure = [row for row in its if numbers[row, symbol] > SURE] or its
        found.append((sure[-1], sure[0]) if sure else None)
    return found
