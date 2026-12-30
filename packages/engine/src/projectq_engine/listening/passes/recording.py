"""What the passes know of a recording, and what several of them ask of its words."""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from copy import copy

import numpy as np

from projectq_engine.listening.decoding.first import First
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.likelihood.fit import Fit
from projectq_engine.listening.likelihood.spots import Spots
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.passes.readings import Readings
from projectq_engine.listening.passes.runs import Runs
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import GAPS, READ, SEARCH, UNITS, Word, in_time
from projectq_engine.listening.writing import ROW, Symbols
from projectq_engine.quran import Verse

_AROUND = 0.12
"""Seconds on both sides of a word that are its own."""
_MOST_FILLED = 4
UNIT_PAUSE = 0.25
"""Seconds. Units of sound are what lies between pauses of at least this length."""
BREATH = 0.2
"""Seconds. The shortest pause after which a reciter may say again what was just said."""
_SOON = 8.0
"""Seconds. No reason is known for the number."""
WRITTEN = {READ, UNITS}
"""Words that are there because a model wrote them."""
HEARD_BY_MAIN = {SEARCH, GAPS}
"""Words that the main model heard clearly enough to stand on their own."""


class Recording:
    def __init__(
        self,
        tables: Tables,
        heard: Heard,
        asked: Asked,
        first_words: Iterable[Word],
        seed: int,
        of_one: Sequence[Verse] = (),
        is_hard: bool = False,
    ) -> None:
        """seed: for what a pass takes by chance. It comes from the sound: the same sound gives the same words.
        of_one, is_hard: see `First`."""
        self.surah, self.is_hard = of_one[0][0] if of_one else None, is_hard
        self.seed = seed
        self.quran, self.writing, self.texts = tables.quran, tables.writing, tables.texts
        self.candidates = tables.candidates
        self.flow = heard.flow
        self.numbers: Numbers = heard.numbers
        """The main model's."""
        self.beside_formulas: Numbers = heard.beside_formulas
        """The same, with nothing in them where a formula is said."""
        self.fit, self.spots = Fit(self.writing.stream), Spots(self.writing.stream)
        self.runs = Runs(self.quran, self.writing, self.spots)
        self.readings = Readings(asked, self._times(first_words), self.writing)
        self.asked = asked
        self._read_as = tables.read_as

    def after(self, first: First) -> "Recording":
        """For another round of the passes, which begins with other words. What is known of the sound stays known."""
        again = copy(self)
        again.surah, again.is_hard = first.of_one[0][0] if first.of_one else None, first.is_hard
        again.readings = self.readings.after(self._times(first.words))
        return again

    def _times(self, words: Iterable[Word]) -> list[Interval]:
        return [(word.start, word.end) for word in self.recited(words)]

    @property
    def second(self) -> Numbers:
        """What the second model says, for the same rows."""
        return self.asked.second()

    @property
    def length(self) -> float:
        return len(self.numbers) * ROW

    def recited(self, words: Iterable[Word]) -> list[Word]:
        """Those that are of the Quran, and not of a formula."""
        return [word for word in words if not self.quran.is_formula(word.number)]

    def surah_of(self, words: Sequence[Word]) -> int:
        """The one that most of them are of."""
        return Counter(self.quran.verse(word.number)[0] for word in words).most_common(1)[0][0]

    def read_as(self, numbers: Iterable[int]) -> str:
        """These words, as the reading model would write them."""
        return " ".join(self._read_as[number] for number in numbers)

    def unit_of(self, start: float, end: float, within: float = 0.05) -> Interval | None:
        """The unit of sound in which these seconds are. within: how far they may reach out of it."""
        units = self.flow.units(UNIT_PAUSE)
        return next(((a, b) for a, b in units if a - within <= start and end <= b + within), None)

    def letters_as_in_text(self, numbers: Iterable[int]) -> Symbols:
        """Of these words, but those of a formula with the alef that stands in the text (ٱ). The main model hardly ever
        writes it: it writes ا. It is a fault of engine1-fork's in two passes, kept while its code is moved
        (docs/engine.md)."""
        formula = self.quran.is_formula
        letters = [
            self.writing.letters_in(self.quran.words[n]) if formula(n) else self.writing.letters(n) for n in numbers
        ]
        return np.concatenate([np.zeros(0, np.int32), *letters])

    def without_word(self, words: Iterable[Word], before: float, after: float, shortest: float) -> list[Interval]:
        """The stretches of sound without a word, in time. before, after: what belongs to a word around its times."""
        taken = [(word.start - before, word.end + after) for word in words]
        found = []
        for unit in self.flow.units(UNIT_PAUSE):
            left = [unit]
            for since, until in taken:
                left = [part for piece in left for part in _outside(piece, since, until)]
            found += [(start, end) for start, end in left if end - start >= shortest]
        return sorted(found)

    def filled(self, words: Iterable[Word], shortest: float, find: "Find") -> list[Word]:
        """The words, and those that are found in stretches without one. After each find it begins again, because what
        is found shows where the next ones are. In 4 stretches at most, however long the recording is, as in
        engine1-fork (docs/engine.md)."""
        words = in_time(words)
        for _ in range(_MOST_FILLED):
            for stretch in self.without_word(words, _AROUND, _AROUND, shortest):
                new = find(stretch, words, self)
                if new:
                    words = in_time([*words, *new])
                    break
            else:
                break
        return words

    def goes_on(self, start: float, end: float) -> bool:
        """Is there no breath from shortly before this time to shortly after that one? Then a word that stands on both
        sides was said once."""
        return not self.flow.pauses_in(start - 0.1, end + 0.25, BREATH)

    def said_beside(self, numbers: Iterable[int], words: Sequence[Word], start: float, end: float) -> bool:
        """Is one of these words among the others less than 8 s before or after this stretch, and no breath between? A
        reciter who repeats takes one."""
        for number in numbers:
            ends = [w.end for w in words if w.number == number and w.end <= start + 0.2 and start - w.end < _SOON]
            if ends and self.goes_on(max(ends), start):
                return True
            starts = [w.start for w in words if w.number == number and w.start >= end - 0.2 and w.start - end < _SOON]
            if starts and not self.flow.pauses_in(end - 0.25, min(starts) + 0.1, BREATH):
                return True
        return False


Find = Callable[[Interval, Sequence[Word], Recording], list[Word]]
"""Words in a stretch of sound without one, given those around it."""


def last_before(words: Iterable[Word], time: float) -> Word | None:
    """Of the words that have ended by then, the one that ended last."""
    ended = sorted((word for word in words if word.end <= time), key=lambda word: word.end)
    return ended[-1] if ended else None


def first_after(words: Iterable[Word], time: float) -> Word | None:
    return min((word for word in words if word.start >= time), key=lambda word: word.start, default=None)


def _outside(piece: Interval, since: float, until: float) -> list[Interval]:
    start, end = piece
    if until <= start or since >= end:
        return [piece]
    return ([(start, since)] if since > start else []) + ([(until, end)] if until < end else [])
