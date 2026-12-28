"""Which words of the Quran, one after the other, stand in a stretch of sound? Several runs are tried, and the one that
stands out most is taken."""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from projectq_engine.listening.likelihood.spots import Spots, spotted
from projectq_engine.listening.models.main import Numbers
from projectq_engine.listening.writing import ROW, Symbols, Writing
from projectq_engine.quran import Quran

LAST_LETTER = 0.06
"""Seconds that a word goes on after the row of its last letter."""
_LONGEST_RUN = 8
"""Words. No reason is known for the number."""
_FASTEST, _AT_LEAST = 22, 3
"""Letters in a second, and three more. No reason is known: a recitation seldom has more than 7.7."""
_BEGUN = (0, 2, 3)
"""Letters of the first word that may be missing, because it is sung or cut, if it has five or more."""
_OTHERS = 24
"""Stretches of the Quran that a run is held against."""
_LONG_SOUND, _LIKELY_THERE = 4.0, -2.2
"""Seconds. In a longer stretch any letters find a better place, so they must be more likely."""
_LONG_RUN, _CLEAR_THERE = 8, 4.0
"""Letters. And a longer run must stand out more."""
_NEARER, _FAR = 0.12, 20
"""What a word of distance from the words around takes from a run, up to 20 words. It decides between words that sound
the same, like the two `wa-la` of 5:2. No reason is known for the numbers."""

Run = tuple[range, int]
"""Words, and how many letters of the first one are left out."""


@dataclass(frozen=True)
class Bar:
    """What a run must reach."""

    likely: float
    stands_out: float
    stricter: bool = True
    """In a long stretch, and for a long run, see above."""


@dataclass(frozen=True)
class Match:
    words: range
    likely: float
    stands_out: float
    letters: list[int]
    """How many each word has, of those that were looked for."""
    rows: list[int]
    """Of the recording, for each letter."""

    def times(self) -> list[tuple[int, float, float]]:
        """Of each word: from its first letter to its last."""
        found, at = [], 0
        for number, count in zip(self.words, self.letters, strict=True):
            found.append((number, self.rows[at] * ROW, self.rows[at + count - 1] * ROW + LAST_LETTER))
            at += count
        return found


class Runs:
    def __init__(self, quran: Quran, writing: Writing, spots: Spots) -> None:
        self._quran, self._writing, self._spots = quran, writing, spots

    def beginning(self, starts: Iterable[int]) -> list[Run]:
        """All runs that begin at one of these words, in the order of the text."""
        found = []
        for first in sorted(starts):
            for count in range(1, _LONGEST_RUN + 1):
                words = self._quran.run(first, count)
                if words is None:
                    break
                begun = _BEGUN if len(self._writing.letters(first)) >= 5 else (0,)
                found += [(words, missing) for missing in begun]
        return found

    def best(
        self,
        numbers: Numbers,
        start: float,
        end: float,
        runs: Iterable[Run],
        bar: Bar,
        near: Collection[int] = (),
    ) -> Match | None:
        """The run that stands out most in these seconds, if one is over the bar. near: words that would follow from
        the words around; of two that sound the same, the one nearer to these is taken."""
        first = max(0, int(start / ROW))
        stretch = numbers[first : min(len(numbers), int(end / ROW) + 1)]
        if len(stretch) < 8:
            return None
        seconds = len(stretch) * ROW
        likely_enough = max(bar.likely, _LIKELY_THERE) if bar.stricter and seconds > _LONG_SOUND else bar.likely
        by_chance: dict[int, tuple[float, float]] = {}
        best: Match | None = None
        most = 0.0
        for words, missing in runs:
            parts = self.letters(words, missing)
            count = sum(map(len, parts))
            if not 3 <= count <= int(_FASTEST * seconds) + _AT_LEAST:
                continue
            likely, rows = spotted(stretch, joined(parts))
            if likely < likely_enough:
                continue
            even = round(count / 2) * 2
            if even not in by_chance:
                by_chance[even] = self._spots.by_chance(stretch, even, _OTHERS)
            mean, deviation = by_chance[even]
            stands_out = (likely - mean) / max(deviation, 0.25)
            clear_enough = max(bar.stands_out, _CLEAR_THERE) if bar.stricter and count > _LONG_RUN else bar.stands_out
            away = min((abs(edge - word) for word in near for edge in (words[0], words[-1])), default=0)
            worth = stands_out - _NEARER * min(away, _FAR)
            if stands_out >= clear_enough and (best is None or worth > most):
                best = Match(words, likely, stands_out, [len(p) for p in parts], [first + row for row in rows])
                most = worth
        return best

    def letters(self, words: Iterable[int], missing: int = 0) -> list[Symbols]:
        """Of each word. missing: how many of the first are left out."""
        parts = [self._writing.letters(number) for number in words]
        return [parts[0][missing:], *parts[1:]]


def joined(parts: Sequence[Symbols]) -> Symbols:
    return np.concatenate(parts)
