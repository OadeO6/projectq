"""Where words stand in what a model hears.

The main model hears the whole recording, the second one too. The third one is asked about short parts.
"""

from collections.abc import Iterable, Sequence

import numpy as np

from projectq_engine.listening.decoding.again import FOLLOWED
from projectq_engine.listening.likelihood.spots import NOWHERE, Spots, spotted
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import Timed, times_held
from projectq_engine.listening.writing import ROW, Writing, read, rows, silence

_SHORTEST = 0.05
_AROUND = 0.04
"""Seconds around a part of the sound in which its letters may be written too."""


class Hearing:
    def __init__(self, numbers: Numbers, spots: Spots, writing: Writing, since: float = 0.0) -> None:
        """since: when the first row of the numbers begins."""
        self._numbers, self._since, self._spots, self._writing = numbers, since, spots, writing

    def stands_out(self, words: Iterable[int], start: float, end: float) -> float:
        """How well their letters fit these seconds (`Spot`)."""
        if end - start <= _SHORTEST:
            return NOWHERE.stands_out
        letters = self._writing.letters_of(words)
        return self._spots.between(self._numbers, start - self._since, end - self._since, letters).stands_out

    def placed(self, words: Sequence[int], start: float, end: float) -> list[Timed]:
        """Where they stand most likely in these seconds, all of them together. Empty when there is no room."""
        first, stop = rows(start - self._since, end - self._since)
        _, found = spotted(self._numbers[first:stop], self._writing.letters_of(words))
        return self._timed(words, [(first + row) * ROW + self._since for row in found])

    def beginnings(self, words: Sequence[int], start: float, end: float) -> list[float]:
        """Of each word, when they stand there together."""
        first, stop = rows(start - self._since, end - self._since)
        _, found = spotted(self._numbers[first:stop], self._writing.letters_of(words))
        # Counted from `start`, and not from the row in which it is, as in engine1-fork: up to 0.02 s later.
        return [since for _, since, _ in self._timed(words, [start + row * ROW for row in found])]

    def in_parts(self, words: Sequence[int], parts: Iterable[Interval], around: float) -> tuple[float, list[Timed]]:
        """How well they fit these parts of the sound, and where they stand in them. Between the parts no letter can
        be. around: seconds that are looked at before the first part and after the last one."""
        parts = [(start - self._since, end - self._since) for start, end in parts]
        first, stop = rows(parts[0][0] - around, parts[-1][1] + around)
        stretch = np.array(self._numbers[first:stop], np.float32)
        outside = np.ones(len(stretch), bool)
        for start, end in parts:
            outside[max(0, int((start - _AROUND) / ROW) - first) : max(0, int((end + _AROUND) / ROW) + 1 - first)] = (
                False
            )
        silence(stretch, outside)
        found = self._spots.find(stretch, self._writing.letters_of(words))
        # Added in this order: in another one the last digit of a time may differ, and with it what is too short.
        at = [row * ROW + first * ROW + self._since for row in found.rows]
        return found.stands_out, self._timed(words, at)

    def _timed(self, words: Sequence[int], at: Sequence[float]) -> list[Timed]:
        return times_held(words, [len(self._writing.letters(number)) for number in words], at) if at else []


_MOST_ASKED, _USUAL_LENGTH = 240.0, 600.0
"""Seconds that the third model is asked about in a recording of this length, and as many more in a longer one. A
recording that needs more is too far gone."""
_BESIDE = 2.0
"""Seconds that it hears on both sides of what it is asked about."""


class ThirdHearing:
    """The third model needs a second for each second. It hears best in echo and noise, where the others fail."""

    def __init__(self, asked: Asked, numbers: Numbers, spots: Spots, writing: Writing) -> None:
        """numbers: the main model's."""
        self._asked, self._numbers, self._spots, self._writing = asked, numbers, spots, writing
        self._seconds = 0.0

    def of(self, start: float, end: float) -> Hearing | None:
        """What it hears there. None where the main model follows the sound, or when it was asked too much already."""
        first, stop = rows(start, end)
        part = self._numbers[first:stop]
        letters = (
            sum(len(self._writing.letters_in(word.text)) for word in read(part, self._writing)) if len(part) else 0
        )
        if letters / max(end - start, 0.1) >= FOLLOWED:
            return None
        if self._seconds + (end - start) > _MOST_ASKED * max(1.0, len(self._numbers) * ROW / _USUAL_LENGTH):
            return None
        self._seconds += end - start + _BESIDE
        numbers, since = self._asked.third(start, end)
        return Hearing(numbers, self._spots, self._writing, since) if len(numbers) else None
