"""Which of some words, in their order, does a stretch of sound hold, and where? Words may be left out, for a price."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numba import njit

from projectq_engine.listening.models import Numbers
from projectq_engine.listening.writing import Symbols

NO_LEAP = 1e6
"""A price that no sound is worth: all words between the first and the last one that are there must be there."""
_NEVER = -1e30


@dataclass(frozen=True)
class Held:
    likelihood: float
    """The logarithm, with the price of what was left out."""
    words: list[tuple[int, int, int]]
    """Each word that is there: which of them, and its first and last row."""


def held(numbers: Numbers, words: Sequence[Symbols], leap: float, outer: float = 0.0) -> Held:
    """On the most likely way. leap: what it costs to leave out one word or several between two others. outer: what each
    word costs that is left out before the first one that is there, or after the last."""
    states = [0]
    before, after = [], []
    for letters in words:
        before.append(len(states) - 1)
        for letter in letters.tolist():
            states += [letter, 0]
        after.append(len(states) - 1)
    symbols = np.array(states, np.int32)
    likelihood, path = _held(
        np.ascontiguousarray(numbers, np.float32),
        symbols,
        np.array(before, np.int32),
        np.array(after, np.int32),
        float(leap),
        float(outer),
    )
    found = []
    for n, (first, end) in enumerate(zip(before, after, strict=True)):
        rows = np.flatnonzero((path > first) & (path < end) & (symbols[path] != 0))
        if len(rows):
            found.append((n, int(rows[0]), int(rows[-1])))
    return Held(float(likelihood), found)


@njit(cache=True)
def _held(numbers, symbols, before, after, leap, outer):  # type: ignore[no-untyped-def]
    """The Viterbi algorithm for CTC. The states are the letters with "nothing" before, between and after them. before,
    after: the "nothing" before the first letter of each word, and after its last."""
    rows, states, words = numbers.shape[0], symbols.shape[0], before.shape[0]
    likely = np.full((rows, states), _NEVER)
    came = np.zeros((rows, states), np.int32)
    for word in range(words):
        price = -outer * word
        likely[0, before[word]] = price + numbers[0, 0]
        likely[0, before[word] + 1] = price + numbers[0, symbols[before[word] + 1]]
        came[0, before[word]] = came[0, before[word] + 1] = -1
    for row in range(1, rows):
        for state in range(states):
            best, best_from = likely[row - 1, state], state
            if state > 0 and likely[row - 1, state - 1] > best:
                best, best_from = likely[row - 1, state - 1], state - 1
            if state > 1 and symbols[state] != 0 and symbols[state] != symbols[state - 2]:
                if likely[row - 1, state - 2] > best:
                    best, best_from = likely[row - 1, state - 2], state - 2
            likely[row, state] = best + numbers[row, symbols[state]]
            came[row, state] = best_from
        # The best end of any word that is two or more before this one: from there the way may leap to it.
        end, end_from = _NEVER, -1
        for word in range(2, words):
            for back in range(2):
                state = after[word - 2] - back
                if likely[row - 1, state] > end:
                    end, end_from = likely[row - 1, state], state
            if end > _NEVER / 2 and end - leap + numbers[row, 0] > likely[row, before[word]]:
                likely[row, before[word]] = end - leap + numbers[row, 0]
                came[row, before[word]] = end_from
    best, state = _NEVER, -1
    for word in range(words):
        for back in range(2):
            last = after[word] - back
            here = likely[rows - 1, last] - outer * (words - 1 - word)
            if here > best:
                best, state = here, last
    path = np.zeros(rows, np.int32)
    for row in range(rows - 1, -1, -1):
        path[row] = state
        state = came[row, state]
        if state < 0:
            break
    return best, path
