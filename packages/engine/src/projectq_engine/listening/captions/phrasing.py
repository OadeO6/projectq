"""What is known of the words of the Quran beside their sound, for the cuts: three facts about each word, and the model
that learned where people cut."""

import json
from pathlib import Path

from projectq_engine.listening.captions.likely import Trees
from projectq_engine.quran import Quran


class Phrasing:
    def __init__(self, quran: Quran, words: Path, bound: Path, trees: Path) -> None:
        """words: for each verse two strings with a digit for each word: `punctuation`, and 1 for one without English.
        bound: one such string, with 1 for a verb whose subject is the next word."""
        facts: dict[str, list[str]] = json.loads(words.read_text(encoding="utf-8"))
        pairs: dict[str, str] = json.loads(bound.read_text(encoding="utf-8"))
        names = [f"{surah}:{ayah}" for surah, ayah in quran.verses]
        self._punctuation = [int(digit) for name in names for digit in facts[name][0]]
        self._without_english = [digit == "1" for name in names for digit in facts[name][1]]
        self._bound = [digit == "1" for name in names for digit in pairs[name]]
        for known in (self._punctuation, self._without_english, self._bound):
            if len(known) != quran.count:
                raise ValueError(f"{words} or {bound} has {len(known)} words, and the text {quran.count}")
        self.trees = Trees(trees)

    # A word of a formula is no word of a verse, and has none of the three.

    def punctuation(self, number: int) -> int:
        """What follows it in the English text: 0 nothing, 1 a comma, 2 a colon, a semicolon or a dash, 3 the end of a
        sentence."""
        return self._punctuation[number] if number < len(self._punctuation) else 0

    def has_english(self, number: int) -> bool:
        """Has it words of its own there? Some are said in English by the words beside them."""
        return number >= len(self._without_english) or not self._without_english[number]

    def is_bound(self, number: int) -> bool:
        """Is it a verb, and the next word its subject?"""
        return number < len(self._bound) and self._bound[number]
