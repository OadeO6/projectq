"""The four models of a folder."""

from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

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

    def __init__(self, folder: Path, symbols: dict[str, int]) -> None:
        """symbols: those of the main model, in whose rows the second and the third give their numbers."""
        self._folder, self._symbols = folder, symbols

    def load(self) -> None:
        """All of them. What is missing, or has no room in memory, is noticed here and not in a recording."""
        _ = self.main, self.second, self.third, self.reading

    def on(self, sound: Samples) -> Models:
        return Models(sound, self.main, self.second, self.third, self.reading)

    @cached_property
    def main(self) -> "MainModel":
        from projectq_engine.listening.models.main import MainModel

        return MainModel(self._folder / "main")

    @cached_property
    def second(self) -> "SecondModel":
        from projectq_engine.listening.models.second import SecondModel

        return SecondModel(self._folder / "second", self._symbols)

    @cached_property
    def third(self) -> "ThirdModel":
        from projectq_engine.listening.models.third import ThirdModel

        return ThirdModel(self._folder / "third", self._symbols)

    @cached_property
    def reading(self) -> "ReadingModel":
        from projectq_engine.listening.models.reading import ReadingModel

        return ReadingModel(self._folder / "reading")
