"""What was recited and when, while it is being worked out."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from projectq_engine.quran import Quran

CONTINUES = 6.0
"""Seconds. Two words that follow each other in the Quran belong together if there is no more time between them."""
SEARCH, LEAPS, GAPS, READ, UNITS, SUNG, EDGES = "search", "leaps", "gaps", "read", "units", "sung", "edges"
"""What finds words: the search, and the passes after it that put words in (`passes/order.py`)."""


@dataclass(eq=False, slots=True)
class Word:
    """A word of the Quran, and when it is heard. Two of them are never equal: the same word may be said twice."""

    number: int
    start: float
    end: float
    """Seconds."""
    by: str = SEARCH
    """What found it, or the name of the formula that it is a word of."""

    @property
    def middle(self) -> float:
        return (self.start + self.end) / 2

    @property
    def length(self) -> float:
        return self.end - self.start

    def shared_with(self, other: "Word") -> float:
        """Seconds in which both are heard. Negative when there is time between them."""
        return min(self.end, other.end) - max(self.start, other.start)


@dataclass(eq=False, slots=True)
class Passage:
    """Words that were recited one after the other."""

    words: list[Word]
    formula: str = ""
    """Which one, if it was found as a formula."""

    @property
    def start(self) -> float:
        return self.words[0].start

    @property
    def end(self) -> float:
        return self.words[-1].end


def in_time(words: Iterable[Word]) -> list[Word]:
    return sorted(words, key=lambda word: word.start)


def as_passages(words: Iterable[Word], quran: Quran) -> list[Passage]:
    """The words, which are in time, as passages of words that belong together. A formula is one however slowly it is
    said, and the isti'adha and a basmala that follows it at once are one."""
    passages: list[Passage] = []
    for word in words:
        last = passages[-1].words[-1] if passages else None
        if last and word.number == last.number + 1:
            of_formula, last_of_formula = quran.is_formula(word.number), quran.is_formula(last.number)
            soon = word.start - last.end <= CONTINUES
            if (soon and of_formula == last_of_formula) or (of_formula and quran.same_surah(word.number, last.number)):
                passages[-1].words.append(word)
                continue
        formula = next((name for name, its in quran.formulas.items() if word.number in its), "")
        passages.append(Passage([word], formula))
    return passages


def one_after_the_other(words: Iterable[Word]) -> list[list[Word]]:
    """The words, in time, as runs of words that belong together."""
    runs: list[list[Word]] = []
    for word in in_time(words):
        last = runs[-1][-1] if runs else None
        if last and word.number == last.number + 1 and word.start - last.end <= CONTINUES:
            runs[-1].append(word)
        else:
            runs.append([word])
    return runs


def follow_each_other(words: Sequence[Word]) -> bool:
    return all(b.number == a.number + 1 for a, b in zip(words, words[1:], strict=False))


def without(passages: Iterable[Passage], dropped: set[Word]) -> list[Passage]:
    left = [Passage([w for w in passage.words if w not in dropped], passage.formula) for passage in passages]
    return [passage for passage in left if passage.words]
