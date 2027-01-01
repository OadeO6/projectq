"""What was recited and when, while it is being worked out."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise

from projectq_engine.listening.writing import ROW
from projectq_engine.quran import Quran

CONTINUES = 6.0
"""Seconds. Two words that follow each other in the Quran belong together if there is no more time between them."""
LAST_LETTER = 0.06
"""Seconds that a word goes on after the row of its last letter. A shorter word is none."""

SEARCH, LEAPS, GAPS, READ, UNITS, SUNG, EDGES = "search", "leaps", "gaps", "read", "units", "sung", "edges"
LETTERS, FORMULAS, LOST, CUT = "letters", "formulas", "lost", "cut"
RETURNS, QUOTED, EXPECTED, OPENING = "returns", "quoted", "expected", "opening"
MISSING, REPEATED, STRAY = "missing", "repeated", "stray"
JOINS, SKIPPED, READERS, IN_FORMULA = "joins", "skipped", "readers", "in formula"
"""What finds words: the search, and the passes after it that put words in (`passes/order.py`)."""


@dataclass(eq=False, frozen=True, slots=True)
class Given:
    """Time that a word gave to new ones beside it, which take it with them if they go again."""

    before: tuple[float, float]
    """When the word began and ended before that."""
    after: tuple[float, float]
    at_start: bool
    """The new words stand before it. The times do not say so: where there was room, it gave nothing."""


@dataclass(eq=False, slots=True)
class Word:
    """A word of the Quran, and when it is heard. Two of them are never equal: the same word may be said twice."""

    number: int
    start: float
    end: float
    """Seconds."""
    by: str = SEARCH
    """What found it, or the name of the formula that it is a word of."""
    took: "Given | None" = None
    """Of the word beside it, when it was put in."""
    gave: tuple["Given", ...] = ()
    breathes: bool = False
    """It goes on after a pause: the reciter takes a breath inside it."""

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
    """Which one, if it is one."""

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
        passages.append(Passage([word], quran.formula_of(word.number)))
    return passages


def runs_of(words: Iterable[Word], goes_on: Callable[[Word, Word], bool] = lambda *_: True) -> list[list[Word]]:
    """The words, in the order in which they are given, as runs in which each one is the next in the Quran. goes_on:
    what else must be true of a word and the one after it."""
    runs: list[list[Word]] = []
    for word in words:
        last = runs[-1][-1] if runs else None
        if last and word.number == last.number + 1 and goes_on(last, word):
            runs[-1].append(word)
        else:
            runs.append([word])
    return runs


def one_after_the_other(words: Iterable[Word]) -> list[list[Word]]:
    """The words, in time, as runs of words that belong together."""
    return runs_of(in_time(words), lambda last, word: word.start - last.end <= CONTINUES)


def follow_each_other(words: Sequence[Word]) -> bool:
    return all(b.number == a.number + 1 for a, b in pairwise(words))


def without(passages: Iterable[Passage], dropped: set[Word]) -> list[Passage]:
    left = [Passage([w for w in passage.words if w not in dropped], passage.formula) for passage in passages]
    return [passage for passage in left if passage.words]


# Words that are looked for by their letters

Timed = tuple[int, float, float]
"""The number of a word, and when it begins and ends."""

_HELD = 0.6
"""Seconds. No reason is known for the number."""


def times(words: Iterable[int], letters: Iterable[int], rows: Sequence[int]) -> list[Timed]:
    """Of each word: from its first letter to its last. letters: how many each has. rows: of each letter."""
    found, at = [], 0
    for number, count in zip(words, letters, strict=True):
        found.append((number, rows[at] * ROW, rows[at + count - 1] * ROW + LAST_LETTER))
        at += count
    return found


def times_held(words: Iterable[int], letters: Iterable[int], at: Sequence[float]) -> list[Timed]:
    """The same, but a word is held until the next one, if that comes soon. at: when each letter is heard."""
    numbers, first, last, end = list(words), [], [], 0
    for count in letters:
        first.append(at[end])
        end += count
        last.append(at[end - 1])
    found = []
    for n, number in enumerate(numbers):
        soon = n + 1 < len(numbers) and first[n + 1] - last[n] <= _HELD
        found.append((number, first[n], first[n + 1] if soon else last[n] + LAST_LETTER))
    return found


def as_words(timed: Iterable[Timed], by: str) -> list[Word]:
    """None of them shorter than a letter."""
    return [Word(number, start, max(end, start + LAST_LETTER), by) for number, start, end in timed]
