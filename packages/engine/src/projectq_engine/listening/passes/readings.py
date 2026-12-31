"""What the two models that write words made of parts of the recording, each part read once."""

from collections.abc import Collection, Iterable, Iterator, Sequence
from copy import copy
from functools import cache

from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.texts import alike
from projectq_engine.listening.writing import Writing

AROUND = 0.3
"""Seconds that are read on both sides of the part that is asked about."""
CAREFULLY, QUICKLY = 5, 1
"""Ways in which the reading model may go on that are followed at once."""
_SHORT = 8.0
"""Seconds. The second model reads a unit that is shorter, if the search found a word in it: it reads that better. In
others (talk, a prayer that quotes a verse) the reading model is the one that the passes were made for."""
_A_WORD_IN_IT = 0.2
_DENSE = 3.0
"""Letters in a second. If the second model writes fewer, it left out words, and the reading model reads the unit."""
_WRITTEN = 0.5
"""The part of their letters that a model must write of words that are doubted. Of those that were never said it wrote
none, or 0.23 at most, and all of a phrase to which the main model was deaf."""
_A_STRETCH, _MOSTLY = 3, 0.7
"""Letters in a row, and the part of all, that a model must write of words. (Of ten seconds of noise it wrote half of
the letters of five other words, two by two.)"""
_IN_A_ROW = 2
"""Letters. One alone is in nearly every text."""


class Readings:
    def __init__(self, asked: Asked, first_words: Iterable[Interval], writing: Writing) -> None:
        """first_words: when the words of the Quran are heard that were found before any pass."""
        self._first_words, self._writing = list(first_words), writing
        self.by_second = cache(asked.read_by_second)
        self._quickly = cache(lambda start, end: asked.read(start, end, QUICKLY))
        self._asked = asked
        self._parts: dict[tuple[str, str], str] = {}
        self._whole: dict[tuple[str, str], tuple[str, str]] = {}

    def after(self, first_words: Iterable[Interval]) -> "Readings":
        """For another round of the passes. What was read already is not read again."""
        again = copy(self)
        again._first_words = list(first_words)
        return again

    def of_part(self, start: float, end: float) -> str:
        """By the reading model, with care."""
        # Two parts that begin and end at the same hundredth of a second are one: the second is not read again.
        name = f"{start:.2f}", f"{end:.2f}"
        if name not in self._parts:
            self._parts[name] = self._asked.read(start, end, CAREFULLY)
        return self._parts[name]

    def whole_part(self, start: float, end: float) -> tuple[str, str]:
        """The same text, and then without a part that is missing in it."""
        name = f"{start:.2f}", f"{end:.2f}"
        if name not in self._whole:
            self._whole[name] = self._asked.read_whole(start, end, CAREFULLY)
        return self._parts.setdefault(name, self._whole[name][0]), self._whole[name][1]

    def of_unit(self, unit: Interval) -> str:
        """By the one of the two models that is better at a unit of sound like this."""
        start, end = unit
        length = end - start
        has_word = any(
            min(until, end) - max(since, start) >= _A_WORD_IN_IT
            for since, until in self._first_words
            if since < end and until > start
        )
        if length < _SHORT and has_word:
            text = self.by_second(start - AROUND, end + AROUND)
            if len(self._writing.letters_in(text)) >= _DENSE * length:
                return text
        return self.of_unit_by_reading_model(unit)

    def of_unit_by_reading_model(self, unit: Interval) -> str:
        start, end = unit
        return self._quickly(start - AROUND, end + AROUND)

    def of_unit_by_both(self, unit: Interval) -> Iterator[str]:
        """The same, and then what the second model writes, whatever kind of unit it is. The second one is only asked
        for if the first did not do."""
        yield self.of_unit(unit)
        yield self.by_second(unit[0] - AROUND, unit[1] + AROUND)

    def are_written(self, words: Sequence[int], doubted: Collection[int], start: float, end: float) -> bool:
        """Do both models write the doubted ones among these words, which are heard here? doubted: their places."""
        return all(share >= _WRITTEN for share in self.beyond_others(words, doubted, start, end))

    def are_a_part(self, words: Sequence[int], start: float, end: float) -> bool:
        """Do both models write these words, and not only letters of them here and there?"""
        start, end = max(0.0, start - AROUND), end + AROUND
        letters = self._writing.letters_of(words)
        return all(
            alike(letters, self._writing.letters_in(text(start, end)), _A_STRETCH).count >= _MOSTLY * len(letters)
            for text in (self.by_second, self.of_part)
        )

    def beyond_others(
        self, words: Sequence[int], doubted: Collection[int], start: float, end: float
    ) -> Iterator[float]:
        """For the second model and then the reading model: the part of the letters of the doubted words that it writes
        here beyond what the other words explain. So a word is not found in what was read of the same word beside it.
        A model is asked only when its answer is taken."""
        start, end = max(0.0, start - AROUND), end + AROUND
        every = self._writing.letters_of(words)
        others = self._writing.letters_of(word for n, word in enumerate(words) if n not in doubted)

        def beyond(text: str) -> float:
            written = self._writing.letters_in(text)
            more = alike(every, written, _IN_A_ROW).count - alike(others, written, _IN_A_ROW).count
            return more / max(1, len(every) - len(others))

        yield beyond(self.by_second(start, end))
        yield beyond(self.of_part(start, end))
