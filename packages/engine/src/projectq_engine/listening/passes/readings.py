"""What the two models that write words made of a stretch of the recording, each stretch read once."""

from collections.abc import Callable, Iterable
from functools import cache

from projectq_engine.listening.models.reading import ReadingModel
from projectq_engine.listening.models.second import SecondModel
from projectq_engine.listening.sound import RATE, Samples
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.writing import Writing

Read = Callable[[float, float, int], str]
"""From, to, and how many ways the reading model follows (`ReadingModel.read`)."""
ReadSecond = Callable[[float, float], str]

AROUND = 0.3
"""Seconds around a unit of sound that are read with it."""
_CAREFULLY, _QUICKLY = 5, 1
_SHORT = 8.0
"""Seconds. The second model reads a unit that is shorter, if the search found a word in it: it reads that better. In
others (talk, a prayer that quotes a verse) the reading model is the one that the passes were made for."""
_A_WORD_IN_IT = 0.2
_DENSE = 3.0
"""Letters in a second. If the second model writes fewer, it left out words, and the reading model reads the unit."""


def of_sound(sound: Samples, reading: ReadingModel, second: SecondModel) -> tuple[Read, ReadSecond]:
    def cut(start: float, end: float) -> Samples:
        first = min(int(max(0, start) * RATE), len(sound))
        return sound[first : max(first, min(int(end * RATE), len(sound)))]

    return (
        lambda start, end, ways: reading.read(cut(start, end), ways),
        lambda start, end: second.read(cut(start, end)),
    )


class Readings:
    def __init__(self, read: Read, read_second: ReadSecond, first_words: Iterable[Interval], writing: Writing) -> None:
        """first_words: when the words of the Quran are heard that were found before any pass."""
        self._read, self._read_second = read, read_second
        self._first_words, self._writing = list(first_words), writing
        self._of_stretch: dict[tuple[str, str], str] = {}
        self._of_unit: dict[tuple[str, str], str] = {}
        self.second = cache(read_second)

    def of_stretch(self, start: float, end: float) -> str:
        """By the reading model, with care."""
        key = _named(start, end)
        if key not in self._of_stretch:
            self._of_stretch[key] = self._read(start, end, _CAREFULLY)
        return self._of_stretch[key]

    def of_unit(self, unit: Interval) -> str:
        """By the one of the two models that is better at a unit of sound like this."""
        start, end = unit
        length = end - start
        if length < _SHORT and any(
            min(until, end) - max(since, start) >= _A_WORD_IN_IT for since, until in self._first_words
        ):
            text = self.second(start - AROUND, end + AROUND)
            if len(self._writing.letters_in(text)) >= _DENSE * length:
                return text
        return self.of_unit_by_reading_model(unit)

    def of_unit_by_reading_model(self, unit: Interval) -> str:
        key = _named(*unit)
        if key not in self._of_unit:
            start, end = unit
            self._of_unit[key] = self._read(start - AROUND, end + AROUND, _QUICKLY)
        return self._of_unit[key]


def _named(start: float, end: float) -> tuple[str, str]:
    """Two stretches that begin and end at the same hundredth of a second are one: the second is not read again."""
    return f"{start:.2f}", f"{end:.2f}"
