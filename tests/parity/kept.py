"""What the models said when the reference ran, in the place of the models.

It is quick, and compares the code apart from the models. And it shows a mistake that would else be hard to see: when
the package asks about a part of a recording about which engine1-fork never asked, there is no answer.
"""

import json
import math
from collections.abc import Callable
from functools import cached_property
from pathlib import Path

import numpy as np
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.passes.readings import AROUND
from projectq_engine.listening.sound import RATE, Samples, part
from projectq_engine.listening.spelling import everyday
from projectq_engine.listening.writing import ROW

from tests.parity.results import COPY_NUMBERS, MAIN_NUMBERS

ReadNow = Callable[[Samples], str]


class NotKept(OSError):
    """An answer is not there. As trouble of the machine does, this ends the recording: it says nothing about the pass
    that asked."""


class Kept:
    """The answers for one recording."""

    def __init__(self, results: Path, name: str, sound: Samples, read_by_second: ReadNow | None) -> None:
        """results: the reference's folder of results. read_by_second: for the readings of the second model that
        engine1-fork makes and does not keep."""
        self._folder, self._sound, self._read_by_second = results / name, sound, read_by_second
        about = json.loads((self._folder / "result.json").read_text(encoding="utf-8"))["about"]
        work, key = results.parent / "tree/work", about["key"]
        self._of_second = work / "ear2p" / f"{key}.npy"
        self._units, self._parts = (_texts(work / kind / f"{key}.json") for kind in ("whisper_u1", "whisper_regions"))

    def main(self) -> Numbers:
        return kept_numbers(self._folder / MAIN_NUMBERS, self._sound)

    def of_copy(self, copy: Samples) -> Numbers:
        return kept_numbers(self._folder / COPY_NUMBERS, copy)

    def second(self) -> Numbers:
        return self._by_second

    @cached_property
    def _by_second(self) -> Numbers:
        if not self._of_second.exists():
            raise NotKept(f"the reference never asked its second model: {self._of_second} is not there")
        return np.asarray(np.load(self._of_second), np.float32)

    def read(self, start: float, end: float, ways: int) -> str:
        texts, key = (self._units, _unit(start, end)) if ways == 1 else (self._parts, f"{start:.2f}-{end:.2f}")
        if key not in texts:
            raise NotKept(f"the reference never read {key} s with {ways} ways")
        return texts[key]

    def read_by_second(self, start: float, end: float) -> str:
        key = f"fc:{_unit(start, end)}"
        if key in self._units:
            return everyday(self._units[key])
        if self._read_by_second is None:
            raise NotKept(f"the second model is needed for {start:.2f}-{end:.2f} s: its reading was not kept")
        return self._read_by_second(part(self._sound, start, end))


def _unit(start: float, end: float) -> str:
    """engine1-fork names what it read of a unit by the unit, without what is read around it."""
    return f"{start + AROUND:.2f}-{end - AROUND:.2f}"


def _texts(file: Path) -> dict[str, str]:
    texts: dict[str, str] = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    return texts


def kept_numbers(file: Path, sound: Samples) -> Numbers:
    """What the reference's main model gave for this sound. That it is the same sound nobody knows here, but for its
    length."""
    numbers: Numbers = np.load(file)
    if len(numbers) != (rows := math.ceil(len(sound) / RATE / ROW)):
        raise ValueError(f"{file} has {len(numbers)} rows, and this sound needs {rows}: it is of another one")
    return numbers
