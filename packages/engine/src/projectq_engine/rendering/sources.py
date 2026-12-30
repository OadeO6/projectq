"""The translations, and what is known of each verse of one. The files are made by tests/parity/make_sources.py.

A translation says a verse in other words and in another order than the Arabic. What part of it belongs to some words of
the verse was learned from both texts beforehand; here are the numbers that this gave, for each verse.
"""

import hashlib
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from projectq_engine.failure import trouble
from projectq_engine.quran import Quran, Verse
from projectq_engine.runtime.models import checked

LIST = "sources.json"
"""In the folder of Sources: the sha256 of every other file in it."""
SEEN_OFTEN = 3
"""What was learned of an Arabic word that the Quran has less often than this may be an accident of its one verse."""

ENDS_CLAUSE = re.compile(r"[,;:.\-—–!?\"”»।॥۔،؛؟]$")
ENDS_CLAUSE_IN_BRACKETS = re.compile(r"[,;:.\-—–!?\"”»।॥۔،؛؟][)\]]+$")
STOPS = re.compile(r"[.?!:;,\"”)\]।۔]$")
ENDS_SENTENCE = re.compile(r"[.?!।۔][\"”')\]]*$")
CLOSES = re.compile(r"^[,;:.\-—!?\"”)\]।॥۔،؛؟]+$")
"""A piece of writing that is no word and belongs to the one before it."""

_LETTER_SHAPES = re.compile("[\ufb50-\ufdf9\ufe70-\ufeff]+")
"""Arabic letters as a typesetter once wrote them, by their shape."""
_ONE_LETTER = str.maketrans(
    {"\u064a": "\u06cc", "\u0649": "\u06cc", "\u0643": "\u06a9", "\u0640": None, "’": "'", "‘": "'"}
)
"""Persian and Urdu texts write ya and kaf now in the Arabic way and now in their own."""


@lru_cache(maxsize=65536)
def letters(token: str) -> str:
    """What a word is known by, in any script: small letters, their marks and digits, without what stands around it."""
    plain = _LETTER_SHAPES.sub(lambda shapes: unicodedata.normalize("NFKC", shapes[0]), token).lower()
    return "".join(c for c in plain.translate(_ONE_LETTER) if c == "'" or unicodedata.category(c)[0] in "LMN")


def has_word(text: str) -> bool:
    return any(character.isalnum() for character in text)


@dataclass(frozen=True)
class Kinds:
    """Words of a translation by what they can do, each by its letters."""

    cannot_end: frozenset[str]
    """They belong to the word after them ("the", "of", "and"), so no caption ends on one."""
    cannot_start: frozenset[str]
    """They belong to the word before them, as in Hindi and Turkish."""
    opens: frozenset[str]
    """A clause begins with them."""
    light: frozenset[str]
    """What they say has no Arabic word of its own ("is", "the", "to")."""
    never_ends: frozenset[str]
    """Those of `cannot_end` of which this holds whatever the Arabic says."""
    auxiliary: frozenset[str]
    """They complete the verb before them, whatever the Arabic says."""

    def is_light(self, word: str) -> bool:
        """word: its letters. A piece of writing without any is light too."""
        return not word or word in self.light


@dataclass(frozen=True)
class Known:
    """What is known of one verse. Words of the Quran and of the translation (tokens) are counted from 0 here."""

    tokens: list[str]
    explained: list[list[float]]
    """[token][word]: how well this Arabic word explains that one of the translation. Above 0 speaks for it."""
    through: list[list[float]]
    """The same, learned in another way."""
    key: list[int]
    """The same number for words that count as the same. 0: no word."""
    meaning: list[list[int]]
    """For each Arabic word, the numbers of what it means word by word, where that is known."""
    ends: list[int]
    """For each Arabic word: up to which token the translation goes along with it, if it kept the Arabic order. The
    numbers were made with 8 tokens a word at most, so a verse of two words that is translated by nineteen has tokens
    left at its end that go along with none (`recited_to`)."""
    inner: list[int]
    """The same in the inner English text."""
    strength: list[int]
    """How closely a token is bound to the one before it: 2 as "the" to its noun, 1 a little, 0 not."""
    joins: list[bool]
    """"and", "when": a clause begins here."""
    attaches: list[bool]
    """Whether a token belongs to the one before it (`Kinds.cannot_start`)."""
    object_of: list[int]
    """For a pronoun that is an object ("them"): the token of its verb. Otherwise -1."""
    grammar: list[bool]
    """Articles, pronouns and the like: with which Arabic word they go is no evidence."""
    leads: list[int]
    word_leads: list[int]
    """In English, whether a token, or the meaning of an Arabic word, begins with a link like "and" (1), a preposition
    (2), or neither (0)."""
    often: list[bool]
    """Whether the Quran has an Arabic word often enough to have learned something of it."""
    light: list[bool]
    letters: list[str]
    depth: list[int]
    """How many brackets of the translator's are open before each token, and at the end."""

    def says(self, token: int) -> bool:
        """Whether it has a meaning that can be that of an Arabic word."""
        return self.key[token] != 0 and not self.light[token]

    def recited_to(self, word: int) -> "Known":
        """The same for a recitation that stops before this word. With the last word goes all that is left of the
        translation, or its end would be shown nowhere (102:1). Without it that end belongs to nobody, and the words
        that are recited may have what fits them."""
        if word < len(self.ends) or self.ends[-1] == len(self.tokens):
            return self
        return replace(self, ends=[*self.ends[:-1], len(self.tokens)])


class Shared:
    """What all Sources of a folder have in common."""

    def __init__(self, folder: Path) -> None:
        text = folder / "quran.txt"
        self.quran = Quran(text)
        self.checksum = hashlib.sha256(text.read_bytes()).hexdigest()[:12]
        """Of the text, as a Recognition names it: its words have the numbers of that text."""
        self.surahs: dict[str, str] = json.loads((folder / "surahs.json").read_text(encoding="utf-8"))
        self.inner: list[int] = np.load(folder / "inner.npy").tolist()
        if len(self.inner) != self.quran.count:
            raise ValueError(f"{folder}: inner.npy is not about this text")
        times = Counter(self.quran.skeletons[: self.quran.count])
        self.often = [times[skeleton] >= SEEN_OFTEN for skeleton in self.quran.skeletons]


class Source:
    """One published translation."""

    def __init__(self, folder: Path, shared: Shared) -> None:
        about = json.loads((folder / "about.json").read_text(encoding="utf-8"))
        self.shared = shared
        self.id: str = about["id"]
        self.named = {name: about[name] for name in ("id", "language", "direction", "translator", "credit")}
        """As a reader must see it named (R15)."""
        self.formulas: dict[str, str] = {name: about[name] for name in ("basmala", "istiadha")}
        self.brackets: tuple[str, str] | None = tuple(about["brackets"]) if about["brackets"] else None
        """Around what the translator put in."""
        self.quotes: list[tuple[str, str]] = [(first, last) for first, last in about["quotes"]]
        """Quotation marks that are never anything else."""
        self.kinds = Kinds(**{kind: frozenset(words) for kind, words in about["words"].items()})
        verses = json.loads((folder / "verses.json").read_text(encoding="utf-8"))
        self.texts: dict[Verse, str] = dict(zip(shared.quran.verses, verses, strict=True))
        self._explained: NDArray[np.float64] = np.load(folder / "explained.npy", mmap_mode="r")
        self._through: NDArray[np.float64] = np.load(folder / "through.npy", mmap_mode="r")
        with np.load(folder / "numbers.npz") as numbers:
            self._numbers: dict[str, NDArray[Any]] = dict(numbers)
        self._before: dict[Verse, tuple[int, int]] = {}
        """How many tokens, and how many numbers of a token with a word, the verses before it have."""
        tokens = cells = 0
        for verse, text in self.texts.items():
            self._before[verse] = tokens, cells
            count = len(text.split())
            tokens, cells = tokens + count, cells + count * shared.quran.length[verse]
        sizes = dict.fromkeys(("key", "strength", "joins", "object_of", "grammar", "leads"), tokens)
        sizes |= dict.fromkeys(("ends", "word_leads", "meanings"), shared.quran.count)
        sizes |= {"meaning": int(self._numbers["meanings"].sum())}
        found = {name: len(numbers) for name, numbers in self._numbers.items()}
        if found != sizes or not cells == len(self._explained) == len(self._through):
            raise ValueError(f"{folder}: the numbers are not those of its text")
        self._meanings = np.concatenate([[0], np.cumsum(self._numbers["meanings"], dtype=np.int64)])
        self.known = lru_cache(maxsize=64)(self._known)
        """What is known of a verse. The captions of one recitation ask for the same few again and again."""

    def _known(self, verse: Verse) -> Known:
        tokens = self.texts[verse].split()
        first_token, first_cell = self._before[verse]
        words = self.shared.quran.numbers(verse)
        shape = len(tokens), len(words)
        cells = slice(first_cell, first_cell + shape[0] * shape[1])
        of_tokens, of_words = slice(first_token, first_token + len(tokens)), slice(words.start, words.stop)
        from_, numbers = self._meanings[words.start : words.stop + 1].tolist(), self._numbers
        depth = [0]
        for token in tokens:
            opened = token.count(self.brackets[0]) - token.count(self.brackets[1]) if self.brackets else 0
            depth.append(depth[-1] + opened)
        written = [letters(token) for token in tokens]
        return Known(
            tokens=tokens,
            explained=self._explained[cells].reshape(shape).tolist(),
            through=self._through[cells].reshape(shape).tolist(),
            key=numbers["key"][of_tokens].tolist(),
            meaning=[numbers["meaning"][a:b].tolist() for a, b in pairwise(from_)],
            ends=numbers["ends"][of_words].tolist(),
            inner=self.shared.inner[of_words],
            strength=[*numbers["strength"][of_tokens].tolist(), 0],
            joins=numbers["joins"][of_tokens].astype(bool).tolist(),
            attaches=[word in self.kinds.cannot_start for word in written],
            object_of=numbers["object_of"][of_tokens].tolist(),
            grammar=numbers["grammar"][of_tokens].astype(bool).tolist(),
            leads=numbers["leads"][of_tokens].tolist(),
            word_leads=numbers["word_leads"][of_words].tolist(),
            often=self.shared.often[of_words],
            light=[self.kinds.is_light(word) for word in written],
            letters=written,
            depth=[max(0, open_) for open_ in depth],
        )


class Sources:
    """A folder of them. All are read at once, and nothing of the folder is looked for later: it is good, or this
    raises. Little memory is used, because the large files are only looked into."""

    def __init__(self, folder: Path) -> None:
        self.name = checked(folder, LIST)
        """Under one name a folder has the same content, to the bit."""
        shared = Shared(folder)
        self._all = {about.parent.name: Source(about.parent, shared) for about in sorted(folder.glob("*/about.json"))}
        self.ids = list(self._all)

    def __getitem__(self, name: str) -> Source:
        """Which Sources may be asked for is decided before (R14). One that is missing here is this machine's trouble:
        another one may have it."""
        if name not in self._all:
            raise trouble(f"there is no Source {name!r} here")
        return self._all[name]
