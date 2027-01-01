"""The text of the Quran as the engine needs it: its words, their numbers and their letters.

A word is known by its number: its place among all 77,429 words of the Quran, from 0. After them come the nine words of
the two formulas that are said before a recitation and are not part of a surah. The text is Tanzil's (decision 0012).
"""

import hashlib
import re
import unicodedata
from collections import defaultdict
from functools import cache
from pathlib import Path
from typing import NamedTuple

EDITION = "tanzil uthmani 1.1"
"""The text, as a Recognition names it (docs/recognition-format.md)."""

Verse = tuple[int, int]
"""Surah and ayah."""


class Place(NamedTuple):
    surah: int
    """0 for the basmala and -1 for the isti'adha."""
    ayah: int
    word: int
    """From 1, in its verse."""

    @property
    def verse(self) -> Verse:
        return self.surah, self.ayah


FORMULAS = {
    "istiadha": (-1, "أَعُوذُ بِٱللَّهِ مِنَ ٱلشَّيْطَـٰنِ ٱلرَّجِيمِ".split()),
    "basmala": (0, "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ".split()),
}
"""\"I seek refuge in God from Satan the accursed" and "in the name of God, the Merciful, the Compassionate"."""

_SECTION = "۞"
SIGNS = set("ۖۗۘۙۚۛۜ۩")
"""Of a pause or a prostration. Tanzil writes them after a space, as if they were words."""
_COUNT_AS_ONE = {(2, 181): 3, (8, 6): 4, (13, 37): 8, (37, 130): 3}
"""In these verses this word and the next one, which Tanzil writes apart, have one number (decision 0012)."""
NO_BASMALA = 9
"""The surah that begins without one."""
_BEGIN_WITH_LETTERS = {2, 3, 7, *range(10, 16), 19, 20, *range(26, 33), 36, 38, *range(40, 47), 50, 68}
"""Surahs whose first word is the names of letters. The 42nd has such a word in its second verse too."""


class Quran:
    def __init__(self, text: Path) -> None:
        """text: Tanzil's file, Uthmani, with pause marks."""
        self.checksum = hashlib.sha256(text.read_bytes()).hexdigest()[:12]
        """Which text it is. The numbers of the words are true of this one."""
        self.words: list[str] = []
        """As they are written, each with the signs that follow it."""
        self.shown: list[str] = []
        """The same as a caption writes them: the sign of a pause close to its word, that of a section before it."""
        self.places: list[Place] = []
        self.start: dict[Verse, int] = {}
        """The number of a verse's first word."""
        self.length: dict[Verse, int] = {}
        """How many words a verse has."""
        for line in text.read_text(encoding="utf-8").splitlines():
            if line[:1].isdigit():  # after the text comes the licence
                surah, ayah, verse = line.split("|")
                self._add((int(surah), int(ayah)), *_words_of((int(surah), int(ayah)), verse))
        self.verses = list(self.start)
        """In their order."""
        self._last_verse = dict(self.verses)
        self.count = len(self.words)
        """How many words there are, without the formulas."""
        self.formulas: dict[str, range] = {}
        """The numbers of a formula's words."""
        for name, (number, formula) in FORMULAS.items():
            self.formulas[name] = range(len(self.words), len(self.words) + len(formula))
            self.words += formula
            self.shown += formula
            self.places += [Place(number, 1, word) for word in range(1, len(formula) + 1)]
        self._named = {f"{surah}:{ayah}": self.numbers((surah, ayah)) for surah, ayah in self.verses} | self.formulas
        self.skeletons = [skeleton(word) for word in self.words]
        self.twins = _twins({verse: [self.words[n] for n in self.numbers(verse)] for verse in self.verses})
        """The verses that sound like a verse, if there are any."""

    def _add(self, verse: Verse, words: list[str], shown: list[str]) -> None:
        self.start[verse], self.length[verse] = len(self.words), len(words)
        self.words += words
        self.shown += shown
        self.places += [Place(*verse, word) for word in range(1, len(words) + 1)]

    def formula_of(self, word: int) -> str:
        """The name of the formula that it is a word of, or ""."""
        return next((name for name, words in self.formulas.items() if word in words), "")

    def ref(self, number: int) -> str:
        """How a Recognition names a word (docs/recognition-format.md): 17:9:4, or basmala:2."""
        surah, ayah, word = self.places[number]
        return f"{self.formula_of(number) or f'{surah}:{ayah}'}:{word}"

    def number(self, ref: str) -> int:
        """The word of that name. ValueError when there is none, such as 19:99:1: surah 19 has 98 verses."""
        verse, _, word = ref.rpartition(":")
        words = self._named.get(verse, range(0))
        if not word.isdecimal() or not 1 <= int(word) <= len(words):
            raise ValueError(f"the Quran has no word {ref!r}")
        return words[int(word) - 1]

    def is_formula(self, number: int) -> bool:
        return number >= self.count

    def verse(self, number: int) -> Verse:
        return self.places[number].verse

    def numbers(self, verse: Verse) -> range:
        return range(self.start[verse], self.start[verse] + self.length[verse])

    def surah(self, number: int) -> range:
        """All words of the surah in which this word stands."""
        surah = self.places[number].surah
        last = self._last_verse[surah]
        return range(self.start[(surah, 1)], self.start[(surah, last)] + self.length[(surah, last)])

    def run(self, first: int, count: int) -> range | None:
        """So many words from this one on, if they are all in one surah."""
        if first < 0 or first + count > self.count or self.places[first].surah != self.places[first + count - 1].surah:
            return None
        return range(first, first + count)

    def begins_verse(self, number: int) -> bool:
        return self.places[number].word == 1

    def ends_verse(self, number: int) -> bool:
        place = self.places[number]
        return place.word == self.length[place.verse]

    def is_letters(self, number: int) -> bool:
        """Is this word the letters that open a surah? They are said by their names."""
        surah, ayah, word = self.places[number]
        return word == 1 and ((surah, ayah) == (42, 2) or (ayah == 1 and surah in _BEGIN_WITH_LETTERS))

    def same_surah(self, one: int, other: int) -> bool:
        return self.places[one].surah == self.places[other].surah


def _words_of(verse: Verse, text: str) -> tuple[list[str], list[str]]:
    """As they are written, and as a caption shows them."""
    words: list[str] = []
    shown: list[str] = []
    before = ""
    for part in text.split():
        if words and set(part) <= SIGNS:
            words[-1] += f" {part}"
            shown[-1] += part
        elif part == _SECTION:
            before = f"{part} "
        else:
            words.append(part)
            shown.append(before + part)
            before = ""
    for written in (words, shown):
        if verse[1] == 1 and verse[0] not in (1, NO_BASMALA):
            del written[:4]  # the basmala, which is a verse only of the first surah
        if joined := _COUNT_AS_ONE.get(verse):
            written[joined - 1 : joined + 1] = [" ".join(written[joined - 1 : joined + 1])]
    return words, shown


_NOT_PRONOUNCED = ("\u0648\u0670", "\u0648\u0654\u0670")
"""Waw under a small alef, which stands there for an alef."""
_ALEFS = set("اأإآٱء\u0670")
_SAME_LETTER = {"ؤ": "و", "ئ": "ي", "ى": "ي", "ة": "ه"}


@cache  # one word in four is another one
def skeleton(word: str) -> str:
    """The consonants of a word: without marks, and without hamzas and alefs, which one spelling has and another has
    not. So Uthmani and everyday spelling can be compared."""
    return "".join(letter for letter, _ in skeleton_at(word))


def skeleton_at(word: str) -> list[tuple[str, int]]:
    """The same, each letter with its place in the word."""
    characters = list(enumerate(word))
    for sequence in _NOT_PRONOUNCED:
        written = "".join(character for _, character in characters)
        gone = {m.start() + n for m in re.finditer(sequence, written) for n in range(len(sequence))}
        characters = [c for n, c in enumerate(characters) if n not in gone]
    # A space counts as a letter here, and so does the sign of a pause after it: then a last ya is not seen as the last
    # one. It is a fault of engine1-fork's, in 175 words, kept while its code is moved (docs/engine.md).
    letters = [(at, c) for at, c in characters if unicodedata.category(c) not in ("Mn", "Me", "Cf") and c != "ـ"]
    found = []
    for n, (at, character) in enumerate(letters):
        in_the_middle = character == "ى" and n < len(letters) - 1  # there it stands for an alef
        character = _SAME_LETTER.get(character, character)
        if character not in _ALEFS and not in_the_middle and "ء" <= character <= "ي":
            found.append((character, at))
    return found


_WEAK = "اويى"
"""Letters that a reciter may not pronounce: an elided ya, a lengthening alef or waw."""
_LONG_ENOUGH = 6
"""Words. Of a shorter verse, one that differs in a weak letter is another verse."""


def _twins(verses: dict[Verse, list[str]]) -> dict[Verse, list[Verse]]:
    """Verses that occur in more than one place, letter by letter (3:89 is 24:5), and those that differ only in letters
    that are not heard (27:81 and 30:53). No ear can tell them apart."""
    written: defaultdict[str, list[Verse]] = defaultdict(list)
    heard: defaultdict[str, list[Verse]] = defaultdict(list)
    for verse, words in verses.items():
        plain = [_plain_letters(word) for word in words]
        written[" ".join(plain)].append(verse)
        if len(plain) >= _LONG_ENOUGH:
            heard[" ".join(firm_letters(word) for word in words)].append(verse)
    twins: dict[Verse, list[Verse]] = {}
    for alike in [*written.values(), *heard.values()]:
        for verse in alike if len(alike) > 1 else ():
            known = twins.setdefault(verse, [])
            known += [other for other in alike if other != verse and other not in known]
    return twins


def firm_letters(word: str) -> str:
    """Those that every reciter pronounces."""
    return "".join(c for c in _plain_letters(word) if c not in _WEAK)


def _plain_letters(word: str) -> str:
    return without_marks(unicodedata.normalize("NFD", word))


def without_marks(text: str) -> str:
    """Only its letters, one after the other."""
    return "".join(c for c in text if unicodedata.category(c)[0] == "L")
