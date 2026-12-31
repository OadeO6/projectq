"""Where in a stretch of sound do these letters stand, and do they stand there better than others would?

Unlike `fit`, it looks only at the best row for each letter and asks nothing of what lies between them. So it finds
letters that are weak because a word is sung or held, and it is quick; but it does not mind a sound that no letter of
these explains.
"""

from dataclasses import dataclass

import numpy as np
from numba import njit

from projectq_engine.listening.models import Numbers
from projectq_engine.listening.writing import Symbols, rows

_NEVER = -99.0


@dataclass(frozen=True)
class Spot:
    likely: float
    """The mean logarithm of how likely each letter is in its row."""
    stands_out: float
    """By how many standard deviations that is better than for other letters. 3.5 is much."""
    rows: list[int]
    """Of each letter. Empty when there is no room."""


FEWER = 24
"""Other stretches that letters are held against where many words or places are tried, which takes a while. Elsewhere it
is 40. No reason is known for the two."""

NOWHERE = Spot(_NEVER, -9.0, [])


class Spots:
    def __init__(self, stream: Symbols) -> None:
        """stream: all letters of the Quran."""
        self._stream = np.ascontiguousarray(stream, np.int32)
        self._others = np.random.RandomState(12345).randint(0, len(stream) - 100, size=4000)
        """Where in it others are taken from, always the same ones."""

    def find(self, numbers: Numbers, letters: Symbols, others: int = 40, least: int = 2) -> Spot:
        """least: fewer letters are not looked for, because one letter is nearly everywhere."""
        if len(letters) < least or len(numbers) < len(letters):
            return NOWHERE
        likely, rows = spotted(numbers, letters)
        return Spot(likely, self.stands_out(numbers, likely, len(letters), others), rows)

    def between(
        self, numbers: Numbers, start: float, end: float, letters: Symbols, others: int = 40, least: int = 2
    ) -> Spot:
        """In these seconds of a recording. The rows are those of the recording."""
        first, stop = rows(start, end)
        found = self.find(numbers[first:stop], letters, others, least)
        return Spot(found.likely, found.stands_out, [first + row for row in found.rows])

    def stands_out(self, numbers: Numbers, likely: float, count: int, others: int) -> float:
        return above_chance(likely, self.by_chance(numbers, count, others))

    def by_chance(self, numbers: Numbers, count: int, others: int) -> tuple[float, float]:
        """The mean of `likely` for so many other stretches with as many letters, and its standard deviation."""
        rows = np.ascontiguousarray(numbers, dtype=np.float32)
        found = _best_of_each(rows, self._stream, self._others[:others], count)
        return float(found.mean()), float(found.std())


def above_chance(likely: float, by_chance: tuple[float, float]) -> float:
    """By how many standard deviations. One counts as 0.25 at least: where all stretches fit alike it would be next to
    nothing. No reason is known for the number."""
    mean, deviation = by_chance
    return (likely - mean) / max(deviation, 0.25)


def spotted(numbers: Numbers, letters: Symbols) -> tuple[float, list[int]]:
    """How likely the letters are where all of them are most likely in their order, as in `Spot`, and their rows."""
    if not len(letters) or len(numbers) < len(letters):
        return _NEVER, []
    best, rows = _spot(np.ascontiguousarray(numbers, dtype=np.float32), np.asarray(letters, np.int32))
    return float(best) / len(letters), [int(row) for row in rows]


@njit(cache=True)
def _spot(numbers, letters):  # type: ignore[no-untyped-def]
    rows, count = numbers.shape[0], letters.shape[0]
    never = np.float32(-1e9)
    best = np.full((count + 1, rows + 1), never, np.float32)
    taken = np.zeros((count + 1, rows + 1), np.int8)  # does the best way so far end with this letter in this row?
    best[0, :] = 0.0
    for n in range(1, count + 1):
        for row in range(1, rows + 1):
            without = best[n, row - 1]
            before = best[n - 1, row - 1]
            here = before + numbers[row - 1, letters[n - 1]] if before > never / 2 else never
            if here >= without:
                best[n, row] = here
                taken[n, row] = 1
            else:
                best[n, row] = without
    found = np.empty(count, np.int64)
    n, row, first = count, rows, count
    while n > 0 and row > 0:
        if taken[n, row] == 1:
            first -= 1
            found[first] = row - 1
            n -= 1
        row -= 1
    return best[count, rows], found[first:]


@njit(cache=True)
def _best_of_each(numbers, stream, starts, count):  # type: ignore[no-untyped-def]
    """`likely` of the letters stream[start : start + count] for each start: `_spot` without the rows."""
    rows = numbers.shape[0]
    never = np.float32(-1e9)
    found = np.empty(starts.shape[0], np.float64)
    by_symbol = np.empty((numbers.shape[1], rows), np.float32)
    for row in range(rows):
        for symbol in range(numbers.shape[1]):
            by_symbol[symbol, row] = numbers[row, symbol]
    before, now = np.empty(rows + 1, np.float32), np.empty(rows + 1, np.float32)
    for n in range(starts.shape[0]):
        length = min(count, stream.shape[0] - starts[n])
        if length <= 0 or rows < length:
            found[n] = _NEVER
            continue
        before[:] = 0.0
        for at in range(length):
            likely = by_symbol[stream[starts[n] + at]]
            best = never
            now[: at + 1] = best
            for row in range(at, rows):
                here = np.float32(before[row] + likely[row]) if before[row] > never / 2 else never
                if here >= best:
                    best = here
                now[row + 1] = best
            before, now = now, before
        found[n] = np.float64(before[rows]) / length
    return found
