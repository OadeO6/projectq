"""Where in a stretch of sound each of some given symbols is written."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from projectq_engine.listening.models import Numbers
from projectq_engine.listening.words import Timed
from projectq_engine.listening.writing import NOTHING, ROW, Writing

SURE = -1.9
"""The logarithm of 0.15. A row in which a symbol is less likely than that does not decide where it begins or ends."""
_NEVER = -1e30


@dataclass(frozen=True)
class Aligned:
    rows: list[tuple[int, int]]
    """The first and the last one of each symbol. Empty when the stretch is too short for all."""
    likelihood: float
    """The logarithm, of the whole way."""


def aligned(numbers: Numbers, symbols: Sequence[int]) -> Aligned:
    """The most likely way through all the symbols in their order.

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

    if max(best[-2:]) <= _NEVER / 2:
        return Aligned([], _NEVER)
    state = count - 1 if best[count - 1] >= best[count - 2] else count - 2
    state_at_end = state
    rows: list[list[int]] = [[] for _ in symbols]
    for row in range(len(numbers) - 1, -1, -1):
        if state % 2:
            rows[state // 2].append(row)
        state -= int(steps[row, state])
    found = []
    for symbol, its in zip(symbols, rows, strict=True):
        sure = [row for row in its if numbers[row, symbol] > SURE] or its
        found.append((sure[-1], sure[0]))
    return Aligned(found, float(best[state_at_end]))


def laid(
    numbers: Numbers, first: int, end: int, words: Iterable[int], writing: Writing, marks: bool = False
) -> tuple[list[Timed], float]:
    """The words over these rows of a recording, each from the first row of its first letter to the last row of its last
    one, and how likely that is. No words when there is no room. marks: also with the marks of the vowels, and with a
    gap between two words, as the main model writes them."""
    symbols: list[int] = []
    places = []
    for number in words:
        symbols += [writing.gap] if marks and symbols else []
        own = (writing.written(number) if marks else writing.letters(number)).tolist()
        places.append((number, len(symbols), len(symbols) + len(own) - 1))
        symbols += own
    stretch = numbers[first : max(first, end)]
    way = aligned(stretch, symbols) if symbols and len(stretch) >= len(symbols) else Aligned([], _NEVER)
    timed = [
        (number, (first + way.rows[begins][0]) * ROW, (first + way.rows[last][1] + 1) * ROW)
        for number, begins, last in (places if way.rows else [])
    ]
    return timed, way.likelihood
