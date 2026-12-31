"""What both models together say about letters in a stretch of a recording."""

from collections.abc import Callable

from projectq_engine.listening.likelihood.fit import NOT_THERE, Fit, Letters
from projectq_engine.listening.models import Numbers

SURE = 4.0
"""By how much letters must stand out to be there on their own evidence. Of 393 true verses 97 in 100 reach it, or 99
with the second model, and 8 of 4,716 wrong ones of the same length (16 real recordings)."""
ENOUGH_LETTERS = 8
"""Fewer letters are too often there by chance."""
ENOUGH_WORDS = 4
"""Words in a row that are believed without a look at how well they fit."""
LESS_SURE = 1.0
"""What the second model says counts so much less, or it would find more of what is not there."""


class Evidence:
    """The two models are built differently and hard of hearing in different places: the second one is asked where the
    main one is not sure."""

    def __init__(self, fit: Fit, numbers: Numbers, second: Callable[[], Numbers] | None) -> None:
        """second: gives its numbers for the same rows."""
        self._fit, self.numbers, self._second = fit, numbers, second

    @property
    def has_second(self) -> bool:
        return self._second is not None

    def second(self) -> Numbers | None:
        return self._second() if self._second else None

    def stands_out(self, first: int, end: int, letters: Letters) -> float:
        """See Fit."""
        first, end = max(0, first), min(end, len(self.numbers))
        if end - first < len(letters):
            return NOT_THERE
        by_main = self.by_main(first, end, letters)
        second = self.second() if by_main < SURE else None
        return by_main if second is None else max(by_main, self.by_second(second, first, end, letters))

    def by_main(self, first: int, end: int, letters: Letters) -> float:
        return self._fit.stands_out(self.numbers[first:end], letters)

    def by_second(self, second: Numbers, first: int, end: int, letters: Letters) -> float:
        return self._fit.stands_out(second[first:end], letters) - LESS_SURE
