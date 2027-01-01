"""All models on one recording."""

from collections.abc import Sequence
from functools import cached_property
from typing import TYPE_CHECKING, Protocol

from projectq_engine.failure import trouble_if_it_fails
from projectq_engine.listening.models import Numbers, OnPart, rows_of
from projectq_engine.listening.sound import Samples, part

if TYPE_CHECKING:  # their libraries are large, and who has other answers does not need them
    from projectq_engine.listening.models.main import MainModel
    from projectq_engine.listening.models.reading import ReadingModel
    from projectq_engine.listening.models.second import SecondModel
    from projectq_engine.listening.models.third import ThirdModel


BESIDE = 1.0
"""Seconds that the third model hears before and after what it is asked about."""


def beside(start: float, end: float) -> tuple[float, float]:
    """These seconds, and what the third model should hear on both sides of them."""
    return max(0.0, start - BESIDE), end + BESIDE


def heard_by_third(start: float, end: float) -> tuple[float, float]:
    """The seconds that the third model hears when it is asked about these."""
    since, until = beside(start, end)
    return round(since, 1), round(until, 1)


class Asked(Protocol):
    """What is asked of the models about one recording."""

    def main(self, on_part: OnPart) -> Numbers:
        """What the main model hears in the whole of it. Asked first, and once: it takes two thirds of all the time."""

    def of_copy(self, copy: Samples) -> Numbers:
        """What the main model hears in a clearer copy."""

    def second(self) -> Numbers:
        """What the second model hears in the whole of it. It is asked for in many places, so whoever answers this
        remembers it."""

    def read(self, start: float, end: float, ways: int) -> str:
        """What the reading model writes of these seconds (`ReadingModel.read`)."""

    def read_whole(self, start: float, end: float, ways: int) -> tuple[str, str]:
        """The same, and then without a part that is missing in it (`ReadingModel.read_whole`)."""

    def read_by_second(self, start: float, end: float) -> str: ...

    def third(self, start: float, end: float) -> tuple[Numbers, float]:
        """What the third model hears in these seconds and a little around them, and when its first row begins. No rows
        when that is too short for it."""

    def likely(
        self, start: float, end: float, texts: Sequence[str], after: str = "", backwards: bool = False
    ) -> list[float]:
        """How likely the reading model finds each of these texts (`ReadingModel.likely`). backwards: for the sound from
        its end to its beginning, as loud and as high, but no word is in it."""


class Models:
    """The real answers."""

    def __init__(
        self,
        sound: Samples,
        main: "MainModel",
        second: "SecondModel",
        third: "ThirdModel",
        reading: "ReadingModel",
    ) -> None:
        self._sound = sound
        self._main, self._second, self._third, self._reading = main, second, third, reading

    def main(self, on_part: OnPart) -> Numbers:
        with trouble_if_it_fails("the main model"):
            return self._main.hear(self._sound, on_part)

    def of_copy(self, copy: Samples) -> Numbers:
        with trouble_if_it_fails("the main model"):
            return self._main.hear(copy)

    def second(self) -> Numbers:
        return self._by_second

    @cached_property
    def _by_second(self) -> Numbers:
        with trouble_if_it_fails("the second model"):
            return self._second.hear(self._sound, rows_of(self._sound))

    def third(self, start: float, end: float) -> tuple[Numbers, float]:
        since, until = heard_by_third(start, end)
        with trouble_if_it_fails("the third model"):
            return self._third.hear(part(self._sound, since, until)), since

    def read(self, start: float, end: float, ways: int) -> str:
        with trouble_if_it_fails("the reading model"):
            return self._reading.read(part(self._sound, start, end), ways)

    def read_whole(self, start: float, end: float, ways: int) -> tuple[str, str]:
        with trouble_if_it_fails("the reading model"):
            return self._reading.read_whole(part(self._sound, start, end), ways)

    def read_by_second(self, start: float, end: float) -> str:
        with trouble_if_it_fails("the second model"):
            return self._second.read(part(self._sound, start, end))

    def likely(
        self, start: float, end: float, texts: Sequence[str], after: str = "", backwards: bool = False
    ) -> list[float]:
        sound = part(self._sound, start, end)
        with trouble_if_it_fails("the reading model"):
            return self._reading.likely(sound[::-1].copy() if backwards else sound, texts, after)
