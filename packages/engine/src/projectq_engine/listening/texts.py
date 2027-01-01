"""Finds a text that one of the models wrote among the words of a part of the Quran.

The text is garbled here and there, and may hold a repetition. So it is not laid along the words as a whole: three
letters in a row that both have are a hit, and hits that go on in both at about the same distance are one run.
"""

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import cached_property

import numpy as np

from projectq_engine.listening.writing import Symbols, Writing
from projectq_engine.quran import Quran, firm_letters

_SEED = 3
_BAND = 6
"""Letters by which the distance may change from one hit to the next."""
_FURTHEST = 10
"""Letters of the text from one hit to the next."""
_HALF = 0.5
"""The part of its letters that must be hit of a word at the edge of a run, or it would reach into the next word."""


_MOST_BETWEEN = 4


@dataclass(frozen=True)
class InText:
    """Words that a part of the text is."""

    first: int
    last: int
    hits: int
    covered: dict[int, float]
    """For each word the part of its letters that was hit."""

    def share(self, text: Symbols) -> float:
        """The part of the text that it explains."""
        return self.hits / max(1, len(text) - (_SEED - 1))


class Texts:
    def __init__(self, quran: Quran, writing: Writing) -> None:
        self._quran, self._writing = quran, writing

    @cached_property
    def _word(self) -> np.ndarray[tuple[int], np.dtype[np.int64]]:
        """For each letter of the Quran, the number of its word."""
        count = self._quran.count
        return np.repeat(np.arange(count), [len(self._writing.letters(number)) for number in range(count)])

    @cached_property
    def _of_three(self) -> dict[tuple[bytes, ...], list[int]]:
        """Where each three words in a row stand that are written so."""
        places = defaultdict(list)
        letters = [self._writing.letters(number).tobytes() for number in range(self._quran.count)]
        for first in range(self._quran.count - 2):
            if self._quran.run(first, 3):
                places[tuple(letters[first : first + 3])].append(first)
        return places

    @cached_property
    def _written(self) -> dict[bytes, list[int]]:
        """Where each word stands that is written so."""
        places = defaultdict(list)
        for number in range(self._quran.count):
            places[self._writing.letters(number).tobytes()].append(number)
        return places

    @cached_property
    def _heard(self) -> dict[str, list[int]]:
        """The same, when nobody hears the weak letters."""
        places = defaultdict(list)
        for number, letters in enumerate(self._firm):
            places[letters].append(number)
        return places

    @cached_property
    def _firm(self) -> list[str]:
        return [firm_letters(word) for word in self._quran.words[: self._quran.count]]

    def written_as(self, word: int) -> list[int]:
        """All words with the same letters, also this one."""
        return self._written[self._writing.letters(word).tobytes()]

    def heard_as(self, word: int) -> list[int]:
        """All words that differ only in weak letters, also this one."""
        return self._heard[self._firm[word]]

    def same_when_heard(self, one: int, other: int) -> bool:
        return self._firm[one] == self._firm[other]

    def elsewhere(self, words: Sequence[int]) -> list[int]:
        """All words of the Quran from which the same first three words are written, also this one."""
        return self._of_three.get(tuple(self._writing.letters(number).tobytes() for number in words[:3]), [])

    @cached_property
    def _beginning(self) -> dict[str, list[int]]:
        """Where each word stands that has the same consonants."""
        places = defaultdict(list)
        for number, consonants in enumerate(self._quran.skeletons):
            places[consonants].append(number)
        return places

    def have_others_between(self, before: range, after: range) -> bool:
        """Do the same words stand in another place too, with other words between the two runs, four at most? Then
        nobody can say from the runs what is missing between them."""
        consonants = self._quran.skeletons
        first, last = consonants[before.start : before.stop], consonants[after.start : after.stop]
        between = consonants[before.stop : after.start]
        if before.start < 0 or after.stop > len(consonants):
            return True
        for start in self._beginning[first[0]]:
            end = start + len(first)
            if start == before.start or consonants[start:end] != first:
                continue
            for then in range(end, end + _MOST_BETWEEN + 1):
                if consonants[then : then + len(last)] == last and consonants[end:then] != between:
                    return True
        return False

    def runs(self, text: Symbols, first: int, last: int, least: int) -> list[InText]:
        """The runs of at least so many hits among these words, in the order of the Quran. Words that are said twice are
        found twice."""
        first, last = max(0, first), min(len(self._quran.words) - 1, last)
        if len(text) < _SEED + 3 or last <= first:
            return []
        begin = int(np.searchsorted(self._word, first, side="left"))
        end = int(np.searchsorted(self._word, last, side="right"))
        letters, word = self._writing.stream[begin:end], self._word[begin:end]
        places: defaultdict[bytes, list[int]] = defaultdict(list)
        for at in range(len(letters) - _SEED + 1):
            places[letters[at : at + _SEED].tobytes()].append(at)
        hits = [
            (at, place)
            for at in range(len(text) - _SEED + 1)
            for place in places.get(np.ascontiguousarray(text[at : at + _SEED], letters.dtype).tobytes(), ())
        ]
        found, used = [], [False] * len(hits)
        for n in range(len(hits)):
            if used[n]:
                continue
            chain = _chain(hits, used, n)
            if len(chain) < least:
                continue
            for m in chain:
                used[m] = True
            run = self._covering([hits[m][1] for m in chain], word)
            if run:
                found.append(run)
        return sorted(found, key=lambda run: (run.first, run.last, run.hits))

    def _covering(self, hits: list[int], word: np.ndarray[tuple[int], np.dtype[np.int64]]) -> InText | None:
        """The words that these hits, by their places among the letters, are in."""
        hit = {at + n for at in hits for n in range(_SEED)}
        letters, letters_hit = Counter(word.tolist()), Counter(word[at] for at in hit if at < len(word))
        first, last = int(word[min(hits)]), int(word[min(len(word) - 1, max(hits) + _SEED - 1)])
        covered = {number: letters_hit[number] / max(1, letters[number]) for number in range(first, last + 1)}
        while first <= last and covered[first] < _HALF:
            first += 1
        while last >= first and covered[last] < _HALF:
            last -= 1
        if last < first:
            return None
        return InText(first, last, len(hits), {n: round(covered[n], 2) for n in range(first, last + 1)})


def _chain(hits: list[tuple[int, int]], used: list[bool], first: int) -> list[int]:
    """The hits that go on from this one, by their numbers."""
    chain = [first]
    at, place = hits[first]
    for n in range(first + 1, len(hits)):
        next_at, next_place = hits[n]
        if used[n]:
            continue
        if next_at - at > _FURTHEST:
            break
        # One hit for each letter of the text, or a word would be followed in two places where the Quran repeats it.
        if next_at == at or next_place < place or abs((next_place - next_at) - (place - at)) > _BAND:
            continue
        chain.append(n)
        at, place = next_at, next_place
    return chain


@dataclass(frozen=True)
class Alike:
    """What of some letters stands in a text, in the same order."""

    count: int
    share: float
    """Of the letters."""
    before: int
    """How many letters more the text has before the first ones that are the same."""


def alike(letters: Symbols, text: Symbols, shortest: int = 1) -> Alike:
    """shortest: how many letters in a row count."""
    blocks = SequenceMatcher(None, letters.tolist(), text.tolist(), autojunk=False).get_matching_blocks()
    same = [block for block in blocks if block.size >= shortest]
    count = sum(block.size for block in same)
    return Alike(count, count / max(1, len(letters)), same[0].b - same[0].a if same else 0)


def shares(parts: Sequence[Symbols], text: Symbols) -> list[float]:
    """The same for several words together: the part of each one's letters that stands in the text."""
    together = np.concatenate(parts)
    there = np.zeros(len(together), bool)
    for block in SequenceMatcher(None, together.tolist(), text.tolist(), autojunk=False).get_matching_blocks():
        there[block.a : block.a + block.size] = True
    ends = np.cumsum([len(part) for part in parts]).tolist()
    return [int(there[end - len(part) : end].sum()) / max(1, len(part)) for part, end in zip(parts, ends, strict=True)]
