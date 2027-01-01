"""Are these letters in this stretch of sound? Held against chance: letters from anywhere in the Quran, as many, in the
same stretch. So the answer does not depend on how sure the model is of itself there, which noise and echo change.
"""

import hashlib
from collections.abc import Sequence

import numpy as np
from numba import njit
from numpy.typing import NDArray

from projectq_engine.listening.models import Numbers
from projectq_engine.listening.writing import Symbols

Letters = Symbols | Sequence[int]

NOT_THERE = -9.0
"""For fewer than three letters, or more than the stretch has room for."""


class Fit:
    """For one recording: it remembers what chance gives in a stretch, because the same ones are asked about often."""

    def __init__(self, stream: Symbols) -> None:
        """stream: all letters of the Quran."""
        self._stream = stream
        self._chance: dict[tuple[bytes, int, int], tuple[float, float]] = {}

    def stands_out(self, numbers: Numbers, letters: Letters) -> float:
        """By how many standard deviations the letters fit better than others would. 4 is as good as sure."""
        count = len(letters)
        if count < 3:
            return NOT_THERE
        mean, deviation = self._by_chance(numbers, count, 40)
        return float((likelihoods(numbers, [letters])[0] / count - mean) / max(deviation, 0.05))

    def of_many(self, numbers: Numbers, candidates: Sequence[Letters]) -> list[float]:
        """The same for many, a little less exactly: chance is reckoned from 32 stretches, for an even number of letters
        only, and for four at least."""
        found = []
        for letters, likelihood in zip(candidates, likelihoods(numbers, candidates), strict=True):
            mean, deviation = self._by_chance(numbers, max(4, round(len(letters) / 2) * 2), 32)
            found.append(float((likelihood / len(letters) - mean) / max(deviation, 0.05)))
        return found

    def of_more(self, numbers: Numbers, letters: Letters, more: Letters, at_end: bool, least: int = 2) -> float:
        """How much better these letters go on with more ones, at their end or before their beginning, than with others
        from anywhere in the Quran. least: with fewer more it is not asked."""
        count = len(more)
        if count < least or len(letters) < 2 or len(numbers) < len(letters) + count:
            return NOT_THERE
        starts = np.random.RandomState(11 + count).randint(0, len(self._stream) - count - 1, size=40)
        others = [self._stream[start : start + count] for start in starts]
        longer = [np.concatenate([letters, o] if at_end else [o, letters]) for o in (more, *others)]
        alone, wanted, *by_chance = likelihoods(numbers, [letters, *longer])
        gained = (np.array(by_chance, np.float32) - alone) / count
        return float(((wanted - alone) / count - float(gained.mean())) / max(float(gained.std()), 0.3))

    def between(self, numbers: Numbers, before: Letters, after: Letters, more: Letters) -> float:
        """The same for more letters between two others."""
        count = len(more)
        starts = np.random.RandomState(7 + count).randint(0, len(self._stream) - count - 1, size=40)
        others = [self._stream[start : start + count] for start in starts]
        alone, wanted, *by_chance = likelihoods(
            numbers, [np.concatenate([before, inside, after]) for inside in (more[:0], more, *others)]
        )
        gains = (np.array(by_chance, np.float32) - alone) / count
        return (float((wanted - alone) / count) - float(gains.mean())) / max(float(gains.std()), 0.3)

    def _by_chance(self, numbers: Numbers, count: int, others: int) -> tuple[float, float]:
        """For each letter, of so many stretches of the Quran, which are always the same for a number of letters."""
        rows = np.ascontiguousarray(numbers, dtype=np.float32)
        key = hashlib.blake2b(rows.data, digest_size=16).digest(), count, others
        if key not in self._chance:
            starts = np.random.RandomState(7 + count).randint(0, len(self._stream) - count - 1, size=others)
            fits = likelihoods(rows, [self._stream[start : start + count] for start in starts]) / count
            self._chance[key] = float(fits.mean()), float(fits.std())
        return self._chance[key]


def gained(numbers: Numbers, letters: Letters, more: Letters) -> float:
    """How much more likely the numbers are with more letters than with these, for each one more. Letters that are in
    the sound cost about nothing, and others 5 and more."""
    alone, together = likelihoods(numbers, [letters, more])
    return float((together - alone) / max(1, len(more) - len(letters)))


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
