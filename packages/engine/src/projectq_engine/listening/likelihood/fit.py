"""Are these letters in this stretch of sound? Held against chance: letters from anywhere in the Quran, as many, in the
same stretch. So the answer does not depend on how sure the model is of itself there, which noise and echo change.
"""

import hashlib
from collections.abc import Sequence

import numpy as np
from numba import njit
from numpy.typing import NDArray

from projectq_engine.listening.models.main import Numbers
from projectq_engine.listening.writing import Symbols

Letters = Symbols | Sequence[int]

NOT_THERE = -9.0
"""For fewer than three letters, or more than the stretch has room for."""


class Fit:
    """For one recording: it remembers what chance gives in a stretch, because the same ones are asked about often."""

    def __init__(self, stream: Symbols) -> None:
        """stream: all letters of the Quran."""
        self._stream = stream
        self._chance: dict[tuple[bytes, int], tuple[float, float]] = {}

    def stands_out(self, numbers: Numbers, letters: Letters) -> float:
        """By how many standard deviations the letters fit better than others would. 4 is as good as sure."""
        count = len(letters)
        if count < 3:
            return NOT_THERE
        mean, deviation = self._by_chance(numbers, count)
        return float((likelihoods(numbers, [letters])[0] / count - mean) / max(deviation, 0.05))

    def _by_chance(self, numbers: Numbers, count: int) -> tuple[float, float]:
        """For each letter, of 40 stretches of the Quran that are always the same for a number of letters."""
        rows = np.ascontiguousarray(numbers, dtype=np.float32)
        key = hashlib.blake2b(rows.data, digest_size=16).digest(), count
        if key not in self._chance:
            starts = np.random.RandomState(7 + count).randint(0, len(self._stream) - count - 1, size=40)
            fits = likelihoods(rows, [self._stream[start : start + count] for start in starts]) / count
            self._chance[key] = float(fits.mean()), float(fits.std())
        return self._chance[key]


def likelihoods(numbers: Numbers, candidates: Sequence[Letters]) -> NDArray[np.float32]:
    """For each candidate the logarithm of how likely the stretch is when exactly these symbols are in it, whatever
    their places (the CTC forward algorithm). 0 for one that has no room."""
    if not len(numbers):
        return np.zeros(len(candidates), np.float32)
    symbols = np.zeros((len(candidates), max(len(c) for c in candidates)), np.int64)
    lengths = np.array([len(c) for c in candidates], np.int64)
    for n, candidate in enumerate(candidates):
        symbols[n, : len(candidate)] = candidate
    found = np.empty(len(candidates))
    _forward(np.exp(np.asarray(numbers, dtype=np.float64)), symbols, lengths, found)
    found[~np.isfinite(found)] = 0.0
    return found.astype(np.float32)


@njit(cache=True, nogil=True)
def _forward(chances, symbols, lengths, found):  # type: ignore[no-untyped-def]
    rows = chances.shape[0]
    most = 2 * symbols.shape[1] + 1
    now, then, states = np.zeros(most), np.zeros(most), np.zeros(most, np.int64)
    for n in range(symbols.shape[0]):
        count = 2 * lengths[n] + 1
        for s in range(count):
            states[s] = symbols[n, s // 2] if s & 1 else 0
            now[s] = 0.0
        now[0] = chances[0, 0]
        if count > 1:
            now[1] = chances[0, states[1]]
        largest = max(now[0], now[1]) if count > 1 else now[0]
        if largest <= 0.0:
            found[n] = -np.inf
            continue
        for s in range(min(count, 2)):
            now[s] /= largest
        total = np.log(largest)  # each row is brought back to 1, or the numbers would become too small to be told apart
        for row in range(1, rows):
            first = max(0, count - 2 * (rows - row))  # before it, a state cannot reach the end any more
            end = min(count, 2 * row + 2)  # from here on, it cannot have been reached yet
            largest = 0.0
            for s in range(first, end):
                chance = now[s]
                if s > 0:
                    chance += now[s - 1]
                    if (s & 1) and s > 1 and states[s - 2] != states[s]:
                        chance += now[s - 2]
                chance *= chances[row, states[s]]
                then[s] = chance
                if chance > largest:
                    largest = chance
            if largest <= 0.0:
                break
            inverse = 1.0 / largest
            for s in range(first, end):
                now[s] = then[s] * inverse
            for s in range(0, first):
                now[s] = 0.0
            total += np.log(largest)
        if largest <= 0.0:
            found[n] = -np.inf
            continue
        last = now[count - 1] + (now[count - 2] if count > 1 else 0.0)
        found[n] = total + np.log(last) if last > 0.0 else -np.inf


def spotted(numbers: Numbers, letters: Symbols) -> list[int]:
    """The row of each letter, where all of them are most likely in their order. Letters that are held or weak are found
    too, because nothing is asked of what lies between them. Empty when there is no room."""
    if len(numbers) < len(letters):
        return []
    rows = _spot(np.ascontiguousarray(numbers, dtype=np.float32), np.asarray(letters, np.int32))
    return [int(row) for row in rows]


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
    return found[first:]
