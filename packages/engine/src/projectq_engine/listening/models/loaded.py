"""The four models of a folder."""

from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from projectq_contracts.recognition import Mode

from projectq_engine.listening.models.together import Models
from projectq_engine.listening.sound import Samples

if TYPE_CHECKING:
    from projectq_engine.listening.models.main import MainModel
    from projectq_engine.listening.models.reading import ReadingModel
    from projectq_engine.listening.models.second import SecondModel
    from projectq_engine.listening.models.third import ThirdModel


class Loaded:
    """Each is loaded when it is first asked for, and its library with it, unless `load` was called. They are large, and
    who has other answers does not need them."""

    def __init__(self, folder: Path, symbols: dict[str, int], mode: Mode) -> None:
        """symbols: those of the main model, in whose rows the second and the third give their numbers. mode: with `gpu`
        all but the second compute on it."""
        self._folder, self._symbols, self._mode = folder, symbols, mode

    def load(self) -> None:
        """All of them. What is missing, or has no room in memory, is noticed here and not in a recording."""
        _ = self.main, self.second, self.third, self.reading

    def on(self, sound: Samples) -> Models:
        return Models(sound, self.main, self.second, self.third, self.reading)

    @cached_property
    def main(self) -> "MainModel":
        from projectq_engine.listening.models.device import device_of
        from projectq_engine.listening.models.main import MainModel

        return MainModel(self._folder / "main", device_of(self._mode))

    @cached_property
    def second(self) -> "SecondModel":
        """Always on the processor, with whole numbers for weights: in 32 bits on a GPU it changed the words of 3 of 729
        recordings for the worse (engine1-fork docs/ISSUES.md)."""
        from projectq_engine.listening.models.second import SecondModel

        return SecondModel(self._folder / "second", self._symbols)

    @cached_property
    def third(self) -> "ThirdModel":
        from projectq_engine.listening.models.device import device_of
        from projectq_engine.listening.models.third import ThirdModel

        return ThirdModel(self._folder / "third", self._symbols, device_of(self._mode))

    @cached_property
    def reading(self) -> "ReadingModel":
        from projectq_engine.listening.models.device import device_of
        from projectq_engine.listening.models.reading import ReadingModel

        return ReadingModel(self._folder / "reading", device_of(self._mode))
