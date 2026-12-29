"""Decides where in the Quran a phrase stands that sounds the same in several places.

The sound cannot tell (three words end 75:34 and 75:35), but the way of the recitation can: a reciter goes on from the
word just said, finishes a verse before leaving it, and begins one at its first word. Every break in that has a price,
and the places are taken that make the whole recitation cheapest.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from itertools import pairwise

from projectq_engine.listening.likelihood.leaping import NO_LEAP, held
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import GAPS, LEAPS, RETURNS, SEARCH, Word, in_time
from projectq_engine.listening.writing import rows

_BREAK = 5.0
"""The price of going on somewhere else, the same as in the search. No reason is known for the other prices."""
_UNFINISHED, _NOT_AT_THE_BEGINNING = 2.0, 2.0
"""More for a verse that is left before its end, and for one that is entered after its first word."""
_ONE_WORD = 1.0
"""For a word that stands alone."""
_LEFT_OUT, _FEW, _ONE_MORE, _MANY = 1.5, 2, 1.0, 6
"""For a word of the verse that is left out; for each beyond so many; and no more than this are left out of a verse."""
_MOVED = 0.01
"""Of two ways that cost the same, the one stays that the search found."""
_WORTH_IT = 1.5
"""How much cheaper it must become."""

_BREATH, _NEW_VERSE, _FLOW = 1.0, 0.5, 0.5
"""Seconds between two words of a run, of one verse and of two; and after which going on proves nothing, since who cuts
a video together leaps there too."""
_SHORT = 2
"""Words. So short a run stands in too many places: it only moves to one that joins it to its neighbours."""
_MOST_PLACES, _MOST_IN_ALL = 8, 12
_LESS_LIKELY, _AROUND = 4.0, 0.4
"""How much less likely the sound may be with other weak letters, and the seconds around it that are asked."""
_ONE_SURAH, _ENOUGH = 0.75, 20
"""If this part of at least so many words is of one surah, nothing moves from there to another."""
_BY_SOUND = {SEARCH, GAPS, LEAPS}
"""Nothing but the sound speaks for these words. What a model wrote letter by letter only moves to the same letters."""


def at_likely_places(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    runs = _runs(words, recording)
    if len(runs) < 2:
        return words
    way = _Way(runs, [word.middle for word in words if recording.quran.is_formula(word.number)], recording)
    for run, first in zip(runs, way.cheapest(), strict=True):
        if recording.quran.verse(first) != recording.quran.verse(run[0].number):
            for n, word in enumerate(run):
                word.number = first + n
    return words


def _runs(words: Iterable[Word], recording: Recording) -> list[list[Word]]:
    """Words that follow each other in the text, soon after one another."""
    quran, runs = recording.quran, list[list[Word]]()
    last: Word | None = None
    for word in words:
        if quran.is_formula(word.number):
            last = None
            continue
        if last and word.number == last.number + 1 and quran.same_surah(word.number, last.number):
            apart = _BREATH if quran.verse(word.number) == quran.verse(last.number) else _NEW_VERSE
            goes_on = word.start - last.end <= apart
        else:
            goes_on = False
        if goes_on:
            runs[-1].append(word)
        else:
            runs.append([word])
        last = word
    return runs


class _Way:
    """The prices of the ways through the places of all runs."""

    def __init__(self, runs: list[list[Word]], formulas: Sequence[float], recording: Recording) -> None:
        """formulas: a time in each word of a formula."""
        self._runs, self._recording, self._quran = runs, recording, recording.quran
        self._now = [run[0].number for run in runs]
        self._after_formula = [False] + [
            any(before[-1].end - 0.05 <= time <= run[0].start + 0.05 for time in formulas)
            for before, run in pairwise(runs)
        ]
        self._by_sound = [all(word.by in _BY_SOUND for word in run) for run in runs]

    def cheapest(self) -> list[int]:
        """The first word of each run."""
        places = _Places(self._runs, self._by_sound, self._recording).of_all()
        if all(len(some) == 1 for some in places):
            return self._now
        found = self._found(places)
        price = self._price(found)
        if self._price(self._now) - price < _WORTH_IT:
            return self._now
        # Each run that moves must be worth it by itself.
        return [
            first if first == now or self._price([*found[:n], now, *found[n + 1 :]]) - price >= _WORTH_IT else now
            for n, (first, now) in enumerate(zip(found, self._now, strict=True))
        ]

    def _found(self, places: Sequence[list[int]]) -> list[int]:
        """The Viterbi algorithm, with the place of a run as its state."""

        def moved(n: int, first: int) -> float:
            return 0.0 if first == places[n][0] else _MOVED

        prices = {first: moved(0, first) + self._first(first) + self._alone(0) for first in places[0]}
        came: list[dict[int, int]] = []
        for n in range(1, len(places)):
            best, before = {}, {}
            for first in places[n]:
                ways = {one: price + self._step(n, one, first) for one, price in prices.items()}
                before[first] = min(ways, key=ways.__getitem__)
                best[first] = ways[before[first]] + (moved(n, first) + self._alone(n))
            prices = best
            came.append(before)
        found = [min(prices, key=prices.__getitem__)]
        for before in reversed(came):
            found.append(before[found[-1]])
        return found[::-1]

    def _price(self, firsts: Sequence[int]) -> float:
        steps = (self._step(n, before, first) + self._alone(n) for n, (before, first) in enumerate(pairwise(firsts), 1))
        return sum(steps, self._first(firsts[0]) + self._alone(0))

    def _alone(self, n: int) -> float:
        return _ONE_WORD if len(self._runs[n]) == 1 else 0.0

    def _first(self, first: int) -> float:
        return 0.0 if self._begins(first) else _NOT_AT_THE_BEGINNING

    def _begins(self, number: int) -> bool:
        return self._quran.places[number].word == 1

    def _ends(self, number: int) -> bool:
        place = self._quran.places[number]
        return place.word == self._quran.length[place.verse]

    def _step(self, n: int, before: int, first: int) -> float:
        """From the run before this one, if it begins there, to this one."""
        last = before + len(self._runs[n - 1]) - 1
        if self._after_formula[n] and self._begins(first) and self._quran.places[first].ayah == 1:
            return 0.0
        if first == last + 1 and self._quran.same_surah(first, last):
            paused = self._runs[n][0].start - self._runs[n - 1][-1].end > _FLOW
            proven = self._ends(last) or not (self._by_sound[n] and self._by_sound[n - 1])
            return _BREAK + _UNFINISHED if paused and not proven else 0.0
        missing = first - last - 1
        if self._quran.verse(first) == self._quran.verse(last) and 0 < missing <= _MANY:
            return _LEFT_OUT * min(missing, _FEW) + _ONE_MORE * max(0, missing - _FEW)
        return _BREAK + (0.0 if self._ends(last) else _UNFINISHED) + self._first(first)


class _Places:
    """Where in the Quran the words of each run could stand, by how they sound."""

    def __init__(self, runs: list[list[Word]], by_sound: Sequence[bool], recording: Recording) -> None:
        self._runs, self._by_sound, self._recording = runs, by_sound, recording
        self._surah = _surah_of_all(runs, recording)
        self._likelihoods: dict[tuple[int, int], float] = {}

    def of_all(self) -> list[list[int]]:
        """Of each run its first word there, that of now first. Two rounds: a place that one run could have can join
        its neighbour to another."""
        places = [[run[0].number] for run in self._runs]
        for _ in range(2):
            places = [self._of(n, places) for n in range(len(self._runs))]
        return places

    def _of(self, n: int, places: Sequence[list[int]]) -> list[int]:
        run = self._runs[n]
        now, count = run[0].number, len(run)
        if count == 1 or any(word.by == RETURNS for word in run):
            return [now]
        after = [first + len(self._runs[n - 1]) for first in places[n - 1]] if n else []
        before = [first - count for first in places[n + 1]] if n + 1 < len(self._runs) else []
        joined = [first + left_out for first in after for left_out in range(_MANY + 1)]
        joined += [first - left_out for first in before for left_out in range(_MANY + 1)]
        found = [now]
        found += [first for first in dict.fromkeys(joined) if first != now and self._could_be(n, first)]
        if count > _SHORT:
            texts = self._recording.texts
            for others in (texts.written_as(now), texts.heard_as(now)):
                same = [first for first in others if first != now and self._is_like(n, first)]
                if len(same) <= _MOST_PLACES:
                    found += [first for first in same if first not in found and self._could_be(n, first)]
        return found[:_MOST_IN_ALL]

    def _is_like(self, n: int, first: int) -> bool:
        """Is each word written as there, or is it only different in letters that are not heard?"""
        run = self._recording.quran.run(first, len(self._runs[n]))
        if run is None:
            return False
        pairs = [(word.number, number) for word, number in zip(self._runs[n], run, strict=True)]
        texts = self._recording.texts
        return all(self._recording.writing.same_letters(*pair) for pair in pairs) or (
            self._by_sound[n] and all(texts.same_when_heard(*pair) for pair in pairs)
        )

    def _could_be(self, n: int, first: int) -> bool:
        if not self._is_like(n, first):
            return False
        quran, now = self._recording.quran, self._runs[n][0].number
        if self._surah and quran.places[now].surah == self._surah != quran.places[first].surah:
            return False
        same = all(self._recording.writing.same_letters(word.number, first + m) for m, word in enumerate(self._runs[n]))
        return same or self._likely(n, first) >= self._likely(n, now) - _LESS_LIKELY

    def _likely(self, n: int, first: int) -> float:
        """That these are the words of the run, by its sound."""
        if (n, first) not in self._likelihoods:
            run = self._runs[n]
            since, until = rows(run[0].start - _AROUND, run[-1].end + _AROUND)
            stretch = self._recording.numbers[since:until]
            letters = [self._recording.writing.letters(first + m) for m in range(len(run))]
            self._likelihoods[n, first] = held(stretch, letters, NO_LEAP).likelihood if len(stretch) >= 4 else -1e9
        return self._likelihoods[n, first]


def _surah_of_all(runs: Iterable[list[Word]], recording: Recording) -> int:
    """That almost all words are of, or 0."""
    counts = Counter(recording.quran.places[word.number].surah for run in runs for word in run)
    ((surah, count),) = counts.most_common(1)
    total = counts.total()
    return surah if count >= _ONE_SURAH * total and total >= _ENOUGH else 0
