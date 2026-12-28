"""All models on one recording."""

from typing import TYPE_CHECKING, Protocol

from projectq_engine.listening.models import Numbers
from projectq_engine.listening.sound import Samples, part

if TYPE_CHECKING:  # their libraries are large, and who has other answers does not need them
    from projectq_engine.listening.models.main import MainModel
    from projectq_engine.listening.models.reading import ReadingModel
    from projectq_engine.listening.models.second import SecondModel


class Asked(Protocol):
    """What is asked of the models after the main one has heard the recording."""

    def of_copy(self, copy: Samples) -> Numbers:
        """What the main model hears in a clearer copy."""

    def second(self) -> Numbers:
        """What the second model hears, in as many rows as the main one has."""

    def read(self, start: float, end: float, ways: int) -> str:
        """What the reading model writes of these seconds (`ReadingModel.read`)."""

    def read_by_second(self, start: float, end: float) -> str: ...


class Models:
    """The real answers."""

    def __init__(
        self, sound: Samples, rows: int, main: "MainModel", second: "SecondModel", reading: "ReadingModel"
    ) -> None:
        """rows: how many the main model has for this sound."""
        self._sound, self._rows = sound, rows
        self._main, self._second, self._reading = main, second, reading

    def of_copy(self, copy: Samples) -> Numbers:
        return self._main.hear(copy)

    def second(self) -> Numbers:
        return self._second.hear(self._sound, self._rows)

    def read(self, start: float, end: float, ways: int) -> str:
        return self._reading.read(part(self._sound, start, end), ways)

    def read_by_second(self, start: float, end: float) -> str:
        return self._second.read(part(self._sound, start, end))
