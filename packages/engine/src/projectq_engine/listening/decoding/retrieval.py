"""Finds a text that the main model wrote in the Quran, by its consonants alone.

The model writes without knowing the Quran: words run into each other, and letters are missing or wrong. So the text is
taken as one string of consonants, and six of them in a row that occur in the Quran vote for the place.
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from itertools import pairwise

import numpy as np
from numpy.typing import NDArray

from projectq_engine.listening.models import ROW
from projectq_engine.listening.writing import Written
from projectq_engine.quran import FORMULAS, Quran, skeleton, skeleton_at

_SEED = 6
"""Consonants in a row that vote. Of those that occur more often than `_TOO_COMMON`, none does."""
_TOO_COMMON = 400
_WINDOW, _STEP = 24, 8
"""Consonants of the text that are looked up together, and from one such window to the next."""
_MASK = "ـ"
"""Stands for a consonant that is not to be found."""


@dataclass(frozen=True)
class Consonants:
    """The consonants of a text that the main model wrote."""

    letters: str
    word: NDArray[np.int64]
    """For each letter, which of the written words it is from."""
    rows: list[tuple[int, int]]
    """For each letter, its first row and the row after its last."""


def consonants(text: Sequence[Written]) -> Consonants:
    rows = [word.signs[at][1:] for word in text for _, at in skeleton_at(word.text)]
    return replace(consonants_of([word.text for word in text]), rows=rows)


def consonants_of(words: Sequence[str]) -> Consonants:
    """The same for words that another model wrote: it says nothing of their rows."""
    found = [(letter, n) for n, word in enumerate(words) for letter in skeleton(word)]
    return Consonants("".join(letter for letter, _ in found), np.array([n for _, n in found], np.int64), [])


@dataclass(frozen=True)
class Found:
    """A part of the text, from one written word to another, and the words of the Quran that it is."""

    first_written: int
    last_written: int
    first: int
    last: int
    """By their numbers."""
    alike: float
    """The part of its consonants that are the same."""
    formula: str = ""


@dataclass(frozen=True)
class Formula:
    name: str
    first: int
    end: int
    """Its consonants in the text: from this one up to, and without, that one."""
    alike: float


@dataclass(frozen=True)
class Window:
    first: int
    """Its first consonant in the text."""
    offsets: list[tuple[int, int]]
    """How far on in the Quran the same consonants stand, and how many votes that has. The most votes first."""


class Retrieval:
    def __init__(self, quran: Quran) -> None:
        self._quran = quran
        skeletons = quran.skeletons[: quran.count]
        self.letters = "".join(skeletons)
        """The consonants of the whole Quran."""
        self.word = np.repeat(np.arange(quran.count), [len(s) for s in skeletons])
        """For each of them, the number of its word."""
        self._places: defaultdict[str, list[int]] = defaultdict(list)
        for at in range(len(self.letters) - _SEED + 1):
            self._places[self.letters[at : at + _SEED]].append(at)
        self._formulas = {name: [skeleton(word) for word in words] for name, (_, words) in FORMULAS.items()}

    # Which places could it be?

    def windows(self, letters: str, most: int) -> list[Window]:
        """For each window of the text the places with the most votes, `most` of them at most."""
        found = []
        for first in range(0, max(1, len(letters) - _WINDOW + 1), _STEP):
            votes: Counter[int] = Counter()
            for at in range(first, min(first + _WINDOW, len(letters)) - _SEED + 1):
                places = self._places.get(letters[at : at + _SEED], [])
                if len(places) <= _TOO_COMMON:
                    votes.update((place - at) // 2 for place in places)  # one letter more or less is the same place
            found.append(Window(first, [(2 * pair, count) for pair, count in votes.most_common(most) if count >= 2]))
        return found

    def word_in_the_middle(self, window: Window, offset: int) -> int:
        """The number of the word that stands in the middle of a window there."""
        at = window.first + offset + _WINDOW // 2
        return int(self.word[min(len(self.word) - 1, max(0, at))])

    # The formulas

    def formulas(self, letters: str) -> list[Formula]:
        """Where each formula is most likely said, if three in four of its letters or so are there."""
        found = []
        for name, words in self._formulas.items():
            formula, best = "".join(words), None
            length = len(formula)
            for first in range(0, len(letters) - length + 8):
                for tried in (length - 3, length, length + 4):
                    part = letters[first : first + tried]
                    if len(part) < length - 4 or len(set(part[:3]) & set(formula[:3])) < 2:
                        continue
                    alike = SequenceMatcher(None, formula, part).ratio()
                    if alike >= 0.72 and (best is None or alike > best[0]):
                        best = alike, first, part
            if best:
                alike, first, part = best
                same = [block for block in SequenceMatcher(None, formula, part).get_matching_blocks() if block.size]
                found.append(Formula(name, first + same[0].b, first + same[-1].b + same[-1].size, alike))
        return found

    # The text as passages of the Quran

    def passages(self, consonants: Consonants, formulas: Sequence[Formula]) -> list[Found]:
        """What of the text is from where. Passages may be repeated, and jump."""
        letters = consonants.letters
        for formula in formulas:
            letters = letters[: formula.first] + _MASK * (formula.end - formula.first) + letters[formula.end :]
        found = []
        for first, end, offset in self._chain(letters):
            passage = self._trimmed(letters, consonants.word, first, end, offset)
            if passage and passage.alike >= 0.6 and passage.last_written - passage.first_written >= 2:
                found.append(passage)
        for formula in formulas:
            written = int(consonants.word[formula.first]), int(consonants.word[formula.end - 1])
            numbers = self._quran.formulas[formula.name]
            found.append(Found(*written, numbers[0], numbers[-1], formula.alike, formula.name))
        found.sort(key=lambda passage: passage.first_written)
        return _joined(found)

    def _chain(self, letters: str) -> list[tuple[int, int, int]]:
        """The most likely sequence of places, window by window: from, to and offset of each stretch with one offset.

        To go on at the same place costs nothing, to jump 1.2, to begin or end a passage 0.15; a window that is from
        nowhere counts as much as one in which 0.3 of the letters are the same.
        """
        windows = self.windows(letters, 5)
        options: list[list[tuple[int | None, float]]] = [
            [(None, 0.30), *((offset, self._same(letters, w.first, offset)) for offset, _ in w.offsets)]
            for w in windows
        ]
        best = [value for _, value in options[0]]
        came_from: list[list[int]] = []
        for before, here in pairwise(options):
            came, now = [], []
            for offset, value in here:
                ways = [so_far - _cost(old, offset) for so_far, (old, _) in zip(best, before, strict=True)]
                came.append(max(range(len(ways)), key=ways.__getitem__))
                now.append(ways[came[-1]] + value)
            came_from.append(came)
            best = now
        choice = int(np.argmax(best))
        path = [choice]
        for came in reversed(came_from):
            choice = came[choice]
            path.append(choice)

        stretches: list[tuple[int, int, int]] = []
        since_none = True
        for window, option, chosen in zip(windows, options, reversed(path), strict=True):
            offset = option[chosen][0]
            if offset is not None:
                if not since_none and abs(offset - stretches[-1][2]) <= 4:
                    stretches[-1] = stretches[-1][0], window.first + _WINDOW, offset
                else:
                    stretches.append((window.first, window.first + _WINDOW, offset))
            since_none = offset is None
        return stretches

    def _same(self, letters: str, first: int, offset: int) -> float:
        """The part of a window's letters that stand there in the Quran, two letters further on or back at most."""
        part, best = letters[first : first + _WINDOW], 0
        for shift in range(-2, 3):
            at = first + offset + shift
            if 0 <= at and at + _WINDOW <= len(self.letters):
                best = max(best, _equal(part, self.letters[at : at + _WINDOW]))
        return best / max(1, len(part))

    def _trimmed(self, letters: str, word: NDArray[np.int64], first: int, end: int, offset: int) -> Found | None:
        """A passage from the first to the last word in which most letters are the same. Where a letter differs, it goes
        on six letters further on or back at most, if four in a row are the same there."""
        first, end = max(0, first - 24), min(len(letters), end + 24)
        place = np.full(len(letters), -1)
        shift = offset
        for at in range(first, end):
            here = at + shift
            if 0 <= here < len(self.letters) and self.letters[here] == letters[at]:
                place[at] = here
                continue
            four = letters[at : at + 4]
            for other in (1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6):
                there = here + other
                if len(four) == 4 and there >= 0 and self.letters[there : there + 4] == four:
                    shift += other
                    place[at] = there
                    break
        same = place >= 0
        if same[first:end].sum() < 8:
            return None
        dense = np.convolve(same.astype(int), np.ones(8), "same") / 8 >= 0.5
        good = np.flatnonzero(dense & same)
        good = good[(good >= first) & (good < end)]
        if len(good) < 8:
            return None

        def mostly_same(at: int) -> bool:
            return bool(same[word == word[at]].mean() >= 0.6)

        begin, last = int(good[0]), int(good[-1])
        while begin <= last and not mostly_same(begin):
            begin = int(np.flatnonzero(word == word[begin])[-1]) + 1
            while begin <= last and not same[begin]:
                begin += 1
        while last >= begin and not mostly_same(last):
            last = int(np.flatnonzero(word == word[last])[0]) - 1
            while last >= begin and not same[last]:
                last -= 1
        if last - begin < 8:
            return None
        places = self._place(letters, begin, place, offset, 0, 10), self._place(letters, last, place, offset, 9, 1)
        first_word, last_word = (int(self.word[min(at, len(self.word) - 1)]) for at in places)
        alike = float(same[begin : last + 1].mean())
        return Found(int(word[begin]), int(word[last]), first_word, last_word, alike)

    def _place(self, letters: str, at: int, place: NDArray[np.int64], offset: int, before: int, after: int) -> int:
        """Where a letter of the text stands in the Quran, so that as many as possible of the letters around it are the
        same: `before` of them before it, and `after` with it."""
        near = int(place[at]) if place[at] >= 0 else at + offset
        first, end = max(0, at - before), min(len(letters), at + after)
        tried = []
        for shift in range(-10, 11):
            there = near + shift - (at - first)
            if there >= 0 and there + (end - first) <= len(self.letters):
                same = _equal(letters[first:end], self.letters[there : there + (end - first)])
                tried.append(((same, -abs(shift)), near + shift))
        return max(tried, key=lambda t: t[0])[1] if tried else near


def rows_of_formula(
    consonants: Consonants, formula: Formula, paused: Callable[[float, float], bool]
) -> tuple[int, int]:
    """From the first row of a formula to the row after its last.

    The model often writes it in one word with the verse before or after it, and the match may borrow a few letters
    there. So the letters are taken apart where more than a second and a pause lie between two of them, and a group of
    three, or of a quarter of the formula, is not the formula's.
    """
    rows = consonants.rows[formula.first : formula.end]
    groups = [[rows[0]]]
    for before, after in pairwise(rows):
        if (after[0] - before[1]) * ROW > 1.0 and paused(before[1] * ROW, after[0] * ROW):
            groups.append([])
        groups[-1].append(after)
    own = [group for group in groups if len(group) > max(3, 0.25 * len(rows))] or [max(groups, key=len)]
    return own[0][0][0], own[-1][-1][1]


def _equal(one: str, other: str) -> int:
    return sum(a == b for a, b in zip(one, other, strict=False))


def _cost(before: int | None, after: int | None) -> float:
    if before is None or after is None:
        return 0.0 if before == after else 0.15
    apart = abs(after - before)
    return 0.04 * apart if apart <= 4 else 1.2


def _joined(passages: list[Found]) -> list[Found]:
    """Passages that continue each other, in the text and in the Quran, are one."""
    joined: list[Found] = []
    for passage in passages:
        if joined and not passage.formula and not joined[-1].formula:
            last = joined[-1]
            if (
                last.first <= passage.first <= last.last + 4
                and passage.last > last.last
                and passage.first_written <= last.last_written + 3
            ):
                written = max(last.last_written, passage.last_written)
                alike = (last.alike + passage.alike) / 2
                joined[-1] = replace(last, last=passage.last, last_written=written, alike=alike)
                continue
            inside = passage.last <= last.last and passage.first >= last.first
            if inside and passage.first_written <= last.last_written:
                continue
        joined.append(passage)
    return joined
