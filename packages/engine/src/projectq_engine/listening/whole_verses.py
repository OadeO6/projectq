"""Which verse is a text, if it is a whole one and written nearly without a mistake? By its consonants."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from difflib import SequenceMatcher
from functools import cached_property

from projectq_engine.quran import Quran, Verse

_SEED = 4
_FEWEST, _TRIED = 10, 40
"""Consonants of a text, and verses that share most of its seeds. No reason is known for the numbers in this file."""
ALIKE = 0.85
"""The part that is the same, at least, if one text may be the other."""
_LONGER, _LONGER_BY = 3, 0.2
"""Consonants that a text may have more or fewer than the verse, or this part of the verse's."""


class WholeVerses:
    def __init__(self, quran: Quran) -> None:
        self._quran = quran

    # Made when a recording first needs them, and then kept for the others: that takes 0.6 s.

    @cached_property
    def _texts(self) -> dict[Verse, str]:
        return {verse: consonants_in(self._quran.numbers(verse), self._quran) for verse in self._quran.verses}

    @cached_property
    def _with(self) -> dict[str, set[Verse]]:
        """For each four consonants in a row the verses that have them."""
        found: defaultdict[str, set[Verse]] = defaultdict(set)
        for verse, text in self._texts.items():
            for at in range(len(text) - _SEED + 1):
                found[text[at : at + _SEED]].add(verse)
        return found

    def like(self, text: str) -> list[tuple[float, Verse]]:
        """Verses that it may be, each with the part that is the same. The best one first."""
        if len(text) < _FEWEST:
            return []
        votes: Counter[Verse] = Counter()
        for at in range(len(text) - _SEED + 1):
            for verse in self._with.get(text[at : at + _SEED], ()):
                votes[verse] += 1
        found = []
        for verse, _ in votes.most_common(_TRIED):
            wanted = self._texts[verse]
            if abs(len(wanted) - len(text)) <= max(_LONGER, _LONGER_BY * len(wanted)):
                same = part_alike(text, wanted)
                if same >= ALIKE:
                    found.append((same, verse))
        return sorted(found, key=lambda one: (-one[0], one[1]))


def consonants_in(words: Iterable[int], quran: Quran) -> str:
    return "".join(quran.skeletons[number] for number in words)


def part_alike(one: str, other: str) -> float:
    """How much of them is the same, from 0 to 1."""
    return SequenceMatcher(None, one, other, autojunk=False).ratio()
