"""Two readings of one recording: a free one, of all verses that it could be, and a bound one, of the verses of the one
surah that it seems to be. Where they differ, the sound decides, and where the sound cannot, the surah."""

from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass

from projectq_engine.listening.decoding.plausible import FASTEST, SLOWEST, out_of_place
from projectq_engine.listening.likelihood.evidence import ENOUGH_LETTERS, SURE, Evidence
from projectq_engine.listening.likelihood.fit import likelihoods
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.words import Passage, Word, in_time, without
from projectq_engine.listening.writing import ROW, Writing
from projectq_engine.quran import Quran, Verse

_PHRASE = 3
"""Words that must be the same before a phrase is taken for the one in the other verse."""
_TOGETHER = 0.3
"""Seconds. Words that are closer than this are judged together."""
_AROUND = 0.1
"""Seconds of sound on each side of words that are judged."""
BETTER = 2.0
"""By how much the logarithm of a reading's likelihood must be higher."""
_CONTINUES = 6.0
"""Seconds between two words that follow each other in the Quran, as when passages are made."""
_ENOUGH = 4
"""Words at the speed of a recitation that are believed without a look at how well they fit."""


@dataclass(frozen=True)
class _Difference:
    """Words that only one of the readings has, or each another one, close to each other in time."""

    free: list[Word]
    bound: list[Word]
    start: float
    end: float


class Comparison:
    def __init__(
        self, verses: Collection[Verse], evidence: Evidence, flow: Flow, quran: Quran, writing: Writing
    ) -> None:
        """verses: those of the one surah."""
        self._verses, self._surah = set(verses), next(iter(verses))[0]
        self._evidence, self._flow, self._quran, self._writing = evidence, flow, quran, writing

    def one_reading(self, free: Sequence[Passage], bound: Sequence[Passage]) -> tuple[list[Passage], set[Word]]:
        """The free reading with what is better in the bound one, and which words only the bound one had."""
        quran = self._quran
        ours = [w for p in free if not p.formula for w in p.words if not quran.is_formula(w.number)]
        theirs = [w for p in bound if not p.formula for w in p.words if quran.verse(w.number)[0] == self._surah]
        self._take_same_phrases(ours, theirs)
        pairs = [(a, b) for a in ours for b in theirs if a.number == b.number and _at_one_time(a, b)]
        in_both = {a for a, _ in pairs}
        others = {b for _, b in pairs}
        differences = _differences([w for w in ours if w not in in_both], [w for w in theirs if w not in others])

        only_bound = [w for d in differences if not d.free for w in d.bound]
        only_bound = [w for w in only_bound if not any(w.shared_with(other) > 0 for other in in_both)]
        spans = [(p.start, p.end) for p in free if not p.formula]
        added = {w for words in _one_after_the_other(only_bound) if self._believed(words, spans, ours) for w in words}

        better = [
            d for d in differences if d.free and d.bound and self._is_better(d, [w for w in ours if w in in_both])
        ]
        taken, dropped = self._chosen(better, [*ours, *(w for w in theirs if w in added)])
        kept = without(free, dropped)
        new = without(bound, {w for passage in bound for w in passage.words if w not in added | taken})
        return sorted([*kept, *new], key=lambda passage: passage.start), added

    @staticmethod
    def _chosen(better: Sequence[_Difference], words: list[Word]) -> tuple[set[Word], set[Word]]:
        """Which words come from the bound reading, and which go for them. Three words or more that follow each other
        do. Others must go on from the words around them, as these are by then: a word of another verse between them is
        no reading."""
        taken: set[Word] = set()
        dropped: set[Word] = set()
        certain = [len(d.bound) >= _PHRASE and _follow_each_other(d.bound) for d in better]
        rounds = [[d for d, sure in zip(better, certain, strict=True) if sure is it] for it in (True, False)]
        for n in range(3):  # the second round of the uncertain ones: what is around them may have changed
            waiting = []
            for difference in rounds[min(n, 1)]:
                after = [*(w for w in words if w not in difference.free), *difference.bound]
                if n == 0 or _continue_their_neighbours(difference.bound, in_time(after)):
                    words = after
                    taken |= set(difference.bound)
                    dropped |= set(difference.free)
                else:
                    waiting.append(difference)
            if n:
                rounds[1] = waiting
        return taken, dropped

    def _take_same_phrases(self, ours: Sequence[Word], theirs: Sequence[Word]) -> None:
        """The end of 35:11 is word for word all of 22:70. A phrase from a verse outside the surah, that the bound
        reading has in the same place with the same letters, gets the numbers it has there."""
        theirs = in_time(theirs)
        for run in _runs_in_a_verse(in_time(ours), self._quran):
            if len(run) < _PHRASE or self._quran.verse(run[0].number) in self._verses:
                continue
            mates = [
                next((b for b in theirs if _at_one_time(a, b) and self._same_letters(a, b.number)), None) for a in run
            ]
            for first, end, offset in self._same_phrases(mates):
                while first > 0 and self._could_be(run[first - 1], first - 1 + offset, theirs):
                    first -= 1
                while end < len(run) and self._could_be(run[end], end + offset, theirs):
                    end += 1
                for n in range(first, end):
                    run[n].number = n + offset

    def _same_phrases(self, mates: Sequence[Word | None]) -> Iterator[tuple[int, int, int]]:
        """From, to, and what to add to a place to get the number of its word."""
        first = 0
        for n in range(len(mates) + 1):
            mate = mates[n] if n < len(mates) else None
            fits = mate is not None and self._quran.verse(mate.number) in self._verses
            before = mates[n - 1] if n > first else None
            if fits and mate and (n == first or (before and mate.number == before.number + 1)):
                continue
            if n - first >= _PHRASE and before:
                yield first, n, before.number - (n - 1)
            first = n if fits else n + 1

    def _could_be(self, word: Word, number: int, theirs: Sequence[Word]) -> bool:
        """At the edge of a phrase one letter may differ (29:8 and 31:15): it is that word too if the bound reading has
        it there."""
        if self._quran.verse(number) not in self._verses:
            return False
        return self._same_letters(word, number) or any(
            b.number == number and b.start <= word.end + _TOGETHER and b.end >= word.start - _TOGETHER for b in theirs
        )

    def _same_letters(self, word: Word, number: int) -> bool:
        return self._writing.same_letters(word.number, number)

    def _is_better(self, difference: _Difference, in_both: Sequence[Word]) -> bool:
        """Does what the bound reading has here explain the sound better, or equally well and is in the surah?"""
        start, end = difference.start - _AROUND, difference.end + _AROUND
        around = [w for w in in_both if start <= w.middle <= end]
        ours, theirs = (
            self._writing.letters_of(w.number for w in in_time([*words, *around]))
            for words in (difference.free, difference.bound)
        )
        stretch = self._evidence.numbers[max(0, int(start / ROW)) : int(end / ROW) + 1]
        if min(len(ours), len(theirs)) < 2 or len(stretch) < max(len(ours), len(theirs)):
            return False
        if ours.tolist() == theirs.tolist():
            return any(self._quran.verse(word.number) not in self._verses for word in difference.free)
        of_ours, of_theirs = likelihoods(stretch, [ours, theirs])
        return bool(of_theirs > of_ours + BETTER)

    def _believed(self, words: Sequence[Word], spans: Sequence[tuple[float, float]], ours: Sequence[Word]) -> bool:
        """Are these words there, which only the bound reading has?"""
        start, end = words[0].start, words[-1].end
        letters = self._writing.letters_of(word.number for word in words)
        speed = len(letters) / max(end - start, 0.05)
        if speed > FASTEST or any(since <= start and end <= until for since, until in spans):
            return False  # inside a passage they would be words that it leaves out: later passes look for those
        if len(words) >= _ENOUGH and speed >= SLOWEST:
            return True
        if len(letters) < ENOUGH_LETTERS:
            return False
        rows = max(0, int((start - _AROUND) / ROW)), int((end + _AROUND) / ROW) + 1
        if self._evidence.stands_out(*rows, letters) < SURE:
            return False
        only_by_second = self._evidence.has_second and self._evidence.by_main(*rows, letters) < SURE
        return not (only_by_second and out_of_place(words, ours, self._flow, self._quran, self._writing))


def _at_one_time(one: Word, other: Word) -> bool:
    return one.shared_with(other) > 0.5 * min(one.length, other.length)


def _differences(free: Sequence[Word], bound: Sequence[Word]) -> list[_Difference]:
    found: list[_Difference] = []
    ours = set(free)
    for word in in_time([*free, *bound]):
        if not found or word.start > found[-1].end + _TOGETHER:
            found.append(_Difference([], [], word.start, word.end))
        last = found[-1]
        (last.free if word in ours else last.bound).append(word)
        found[-1] = _Difference(last.free, last.bound, last.start, max(last.end, word.end))
    return found


def _one_after_the_other(words: Sequence[Word]) -> list[list[Word]]:
    found: list[list[Word]] = []
    for word in in_time(words):
        last = found[-1][-1] if found else None
        if last and word.number == last.number + 1 and word.start - last.end <= _CONTINUES:
            found[-1].append(word)
        else:
            found.append([word])
    return found


def _runs_in_a_verse(words: Sequence[Word], quran: Quran) -> list[list[Word]]:
    runs: list[list[Word]] = []
    for word in words:
        last = runs[-1][-1] if runs else None
        if last and word.number == last.number + 1 and quran.verse(word.number) == quran.verse(last.number):
            runs[-1].append(word)
        else:
            runs.append([word])
    return runs


def _follow_each_other(words: Sequence[Word]) -> bool:
    return all(b.number == a.number + 1 for a, b in zip(words, words[1:], strict=False))


def _continue_their_neighbours(new: Sequence[Word], words: Sequence[Word]) -> bool:
    """Is each of the new words the next one after the word before it, or the one before the next, or a repetition?"""
    at = {word: n for n, word in enumerate(words)}
    for word in new:
        n = at[word]
        goes_on = n > 0 and words[n - 1].number in (word.number - 1, word.number)
        if not goes_on and not (n + 1 < len(words) and words[n + 1].number in (word.number + 1, word.number)):
            return False
    return True
