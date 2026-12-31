"""How the main model writes: its symbols, every word of the Quran in them, and what it wrote of a sound by itself."""

import json
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from projectq_engine.listening.models import ALMOST_NEVER, Numbers
from projectq_engine.quran import FORMULAS, Quran

ROW = 0.02
"""Seconds of sound that a row of the numbers stands for."""
NOTHING = 0
"""The symbol for "no letter here"."""

Symbols = NDArray[np.int32]
"""Symbols of the main model by their number, one after the other."""


def rows(start: float, end: float) -> tuple[int, int]:
    """The first of these seconds, and the one after the last. A recording may have fewer."""
    return max(0, int(start / ROW)), int(end / ROW) + 1


def silence(numbers: Numbers, where: slice | NDArray[np.bool_]) -> None:
    """Makes these rows as if there were no letter in them."""
    numbers[where] = ALMOST_NEVER
    numbers[where, NOTHING] = 0.0


def of_each_word[T](quran: Quran, verses: Mapping[str, Sequence[T]], file: Path) -> list[T]:
    """What a table says of every word of the Quran, by the word's number. verses: for each verse, what it says of its
    words. file: where that is from.

    Each verse must have as many words as in the text. Of a table that was made for another text only the total may be
    right, and then every word behind the first difference would be taken for its neighbour, without an error.
    """
    found: list[T] = []
    for surah, ayah in quran.verses:
        words = verses.get(f"{surah}:{ayah}", ())
        if len(words) != quran.length[(surah, ayah)]:
            raise ValueError(f"{file}: {surah}:{ayah} has {len(words)} words, and {quran.length[(surah, ayah)]} here")
        found += words
    return found


def spelled(quran: Quran, spelling: Path) -> list[str]:
    """Every word of the Quran in another spelling. spelling: the words of each verse."""
    return of_each_word(quran, json.loads(spelling.read_text(encoding="utf-8")), spelling)


class Writing:
    def __init__(self, quran: Quran, symbols: Path, spelling: Path) -> None:
        """symbols: the main model's own list of them. spelling: each verse in the everyday spelling it was trained on,
        a string for each word."""
        self.symbols: dict[str, int] = json.loads(symbols.read_text(encoding="utf-8"))
        self.signs = {number: sign for sign, number in self.symbols.items()}
        self.gap = self.symbols["|"]
        """The symbol between two words."""
        self.not_written = {NOTHING, self.symbols["<s>"], self.symbols["</s>"], self.symbols["<unk>"]}
        self.is_letter = np.zeros(max(self.signs) + 1, bool)
        """Which symbols are letters, and not marks of a vowel. The line that joins letters (ـ) counts as one."""
        for number, sign in self.signs.items():
            self.is_letter[number] = len(sign) == 1 and unicodedata.category(sign).startswith("L")

        words = spelled(quran, spelling)
        words += [word.replace("ٱ", "ا") for _, formula in FORMULAS.values() for word in formula]
        self._written = [self._symbols_of(word) for word in words]
        self._letters = [written[self.is_letter[written]] for written in self._written]
        self.stream = np.concatenate(self._letters[: quran.count])
        """All letters of the Quran in their order."""

    def _symbols_of(self, word: str) -> Symbols:
        return np.array([self.symbols[c] for c in word if c in self.symbols and c != "|"], np.int32)

    def written(self, word: int) -> Symbols:
        """A word of the Quran, by its number, with letters and marks."""
        return self._written[word]

    def letters(self, word: int) -> Symbols:
        return self._letters[word]

    def letters_of(self, words: Iterable[int]) -> Symbols:
        return np.concatenate([np.zeros(0, np.int32), *(self._letters[word] for word in words)])

    def same_letters(self, one: int, other: int) -> bool:
        return np.array_equal(self._letters[one], self._letters[other])

    def letters_in(self, text: str) -> Symbols:
        """Those of a text that the main model or another one wrote."""
        found = [self.symbols[c] for c in text if c in self.symbols and self.is_letter[self.symbols[c]]]
        return np.array(found, np.int32)


@dataclass(frozen=True)
class Written:
    """A word as the main model writes it when nobody tells it that this is the Quran."""

    signs: tuple[tuple[str, int, int], ...]
    """Each letter and mark with its first row and the row after its last."""

    @property
    def text(self) -> str:
        return "".join(sign for sign, _, _ in self.signs)

    @property
    def first(self) -> int:
        return self.signs[0][1]

    @property
    def end(self) -> int:
        """The row after its last."""
        return self.signs[-1][2]


def read(numbers: Numbers, writing: Writing) -> list[Written]:
    """The most likely symbol of each row, and what stands several times in a row once."""
    best = numbers.argmax(1)
    begins = [0, *(np.flatnonzero(best[1:] != best[:-1]) + 1).tolist(), len(best)]
    words: list[Written] = []
    signs: list[tuple[str, int, int]] = []
    for first, end in pairwise(begins):
        symbol = int(best[first])
        if symbol == writing.gap:
            words += [Written(tuple(signs))] if signs else []
            signs = []
        elif symbol not in writing.not_written:
            signs.append((writing.signs[symbol], first, end))
    return words + ([Written(tuple(signs))] if signs else [])
