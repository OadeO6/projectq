"""What was recited and when, while it is being worked out."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(eq=False, slots=True)
class Word:
    """A word of the Quran, and when it is heard. Two of them are never equal: the same word may be said twice."""

    number: int
    start: float
    end: float
    """Seconds."""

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


def without(passages: Iterable[Passage], dropped: set[Word]) -> list[Passage]:
    left = [Passage([w for w in passage.words if w not in dropped], passage.formula) for passage in passages]
    return [passage for passage in left if passage.words]
