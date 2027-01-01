"""Which words of the Quran, one after the other, stand in a stretch of sound? Several runs are tried, and the one that
stands out most is taken."""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from projectq_engine.listening.likelihood.spots import FEWER, Spots, above_chance, spotted
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import LAST_LETTER, Timed, times
from projectq_engine.listening.writing import ROW, Writing, rows
from projectq_engine.quran import Quran

_LONGEST_RUN = 8
"""Words. No reason is known for the number."""
_FASTEST, _AT_LEAST = 22, 3
"""Letters in a second, and three more. No reason is known: a recitation seldom has more than 7.7."""
_LONG_SOUND, _LIKELY_THERE = 4.0, -2.2
"""Seconds. In a longer stretch any letters find a better place, so they must be more likely."""
_LONG_RUN, _CLEAR_THERE = 8, 4.0
"""Letters. And a longer run must stand out more."""
_NEARER, _FAR = 0.12, 20
"""What a word of distance from the words around takes from a run, up to 20 words. It decides between words that sound
the same, like the two `wa-la` of 5:2. No reason is known for the numbers."""

SLOWEST, FASTEST = 1.0, 14.0
"""Letters in a second that a pass believes, which are more than anybody recites: the edges of a stretch are uncertain.
No reason is known for the two."""

LEAST_TIME = 0.12
"""Seconds for a word that is put where nobody hears its letters. No reason is known for the number."""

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

    def times(self) -> list[Timed]:
        return times(self.words, self.letters, self.rows)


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
                found += [(words, missing) for missing in self.begun(first)]
        return found

    def begun(self, first: int) -> tuple[int, ...]:
        """How many letters of this first word of a run may be missing, because it is sung or cut, if it has five or
        more."""
        return (0, 2, 3) if len(self._writing.letters(first)) >= 5 else (0,)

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
        first, stop = rows(start, end)
        stretch = numbers[first:stop]
        if len(stretch) < 8:
            return None
        seconds = len(stretch) * ROW
        likely_enough = max(bar.likely, _LIKELY_THERE) if bar.stricter and seconds > _LONG_SOUND else bar.likely
        by_chance: dict[int, tuple[float, float]] = {}
        best: Match | None = None
        most = 0.0
        for words, missing in runs:
            parts = [self._writing.letters(number) for number in words]
            parts[0] = parts[0][missing:]
            count = sum(map(len, parts))
            if not 3 <= count <= most_letters(seconds):
                continue
            likely, found = spotted(stretch, np.concatenate(parts))
            if likely < likely_enough:
                continue
            even = round(count / 2) * 2
            if even not in by_chance:
                by_chance[even] = self._spots.by_chance(stretch, even, FEWER)
            stands_out = above_chance(likely, by_chance[even])
            clear_enough = max(bar.stands_out, _CLEAR_THERE) if bar.stricter and count > _LONG_RUN else bar.stands_out
            away = min((abs(edge - word) for word in near for edge in (words[0], words[-1])), default=0)
            worth = stands_out - _NEARER * min(away, _FAR)
            if stands_out >= clear_enough and (best is None or worth > most):
                best = Match(words, likely, stands_out, [len(p) for p in parts], [first + row for row in found])
                most = worth
        return best


def most_letters(seconds: float) -> int:
    """With which words are looked for in so much sound."""
    return int(_FASTEST * seconds) + _AT_LEAST


_FEW = 4
"""Letters. Fewer are never too many: between two or three there may be only 0.1 s."""


def too_many_letters(numbers: Sequence[int], seconds: float, writing: Writing) -> bool:
    """Would these words be faster than anybody recites?"""
    letters = len(writing.letters_of(numbers))
    return letters >= _FEW and letters / seconds > FASTEST


def by_letters(words: Iterable[int], start: float, seconds: float, writing: Writing) -> list[Timed]:
    """Nobody hears where they are: one after the other, each with a part of the time by its letters."""
    words = list(words)
    letters = [len(writing.letters(number)) for number in words]
    found = []
    for number, count in zip(words, letters, strict=True):
        length = seconds * count / sum(letters)
        found.append((number, start, start + length))
        start += length
    return found


def inside(timed: Iterable[Timed], room: Interval) -> list[Timed]:
    """No earlier and no later than there is room for them."""
    return [(number, max(start, room[0]), min(end, room[1])) for number, start, end in timed]


def inside_or_a_letter(timed: Iterable[Timed], room: Interval) -> list[Timed]:
    """The same, but a word that begins at the very end of the room has the time of a letter."""
    return [(number, max(start, room[0]), max(min(end, room[1]), start + LAST_LETTER)) for number, start, end in timed]
