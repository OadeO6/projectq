"""Finds whole verses of the one surah in sound that the search could not explain.

In noise the main model is unsure of everything, and then no way through the verses is likely enough for the search. How
much better a verse fits than chance does not depend on that.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from projectq_engine.listening.decoding.compared import BETTER
from projectq_engine.listening.decoding.plausible import FASTEST, SLOWEST, out_of_place, too_long
from projectq_engine.listening.likelihood.evidence import ENOUGH_LETTERS, SURE, Evidence
from projectq_engine.listening.likelihood.fit import likelihoods
from projectq_engine.listening.likelihood.spots import spotted
from projectq_engine.listening.models.main import Numbers
from projectq_engine.listening.sound.flow import Flow, Interval
from projectq_engine.listening.words import Passage, Word, in_time, without
from projectq_engine.listening.writing import ROW, Symbols, Writing
from projectq_engine.quran import Quran, Verse

_EXPLAINED = 0.3
"""The part of a unit of sound that its words must fill."""
_JOINED = 0.8
"""Seconds. In a slow verse the pauses between words are shorter than this, and those between verses longer."""
_SHORTEST, _SHORT = 0.9, 1.5
"""Seconds. Below 1.5 s only a verse with enough letters is looked for, below 0.9 s none."""
_LEAST_LETTERS = 4
_AHEAD_OF_NEXT = 1.0
"""By how much more than the next one a verse must stand out."""
_AHEAD_OF_WORDS = 2.0
"""And, if the main model alone was not sure, than the words that it would replace."""
_LAST_LETTER = 0.06
"""Seconds that a word goes on after its last letter, and the shortest word."""


@dataclass(frozen=True)
class _Fit:
    stands_out: float
    verse: Verse
    by_second: bool
    """The second model hears it better than the main one."""


class Spotting:
    def __init__(
        self, verses: Collection[Verse], evidence: Evidence, flow: Flow, quran: Quran, writing: Writing
    ) -> None:
        self._evidence, self._flow, self._quran, self._writing = evidence, flow, quran, writing
        self._letters = {verse: writing.letters_of(quran.numbers(verse)) for verse in verses}

    def with_verses(self, passages: Sequence[Passage], fragments: Collection[Word]) -> list[Passage]:
        """The passages, and each verse that is found where they explain too little. fragments: words that do not count
        as an explanation, because only the bound reading had them: the whole verse may be there."""
        words = [word for passage in passages if not passage.formula for word in passage.words]
        dropped: set[Word] = set()
        added = []
        for start, end in self._unexplained([word for word in words if word not in fragments]):
            if end - start < _SHORTEST:
                continue
            inside = _inside(words, start, end)
            verse = self._verse(start, end, inside, words)
            if verse:
                dropped |= set(inside)
                added.append(Passage(verse))
        return sorted([*without(passages, dropped), *added], key=lambda passage: passage.start)

    def _unexplained(self, words: Sequence[Word]) -> list[Interval]:
        found: list[Interval] = []
        for start, end in self._flow.units(0.25):
            filled = sum(min(w.end, end) - max(w.start, start) for w in _inside(words, start, end))
            if filled >= _EXPLAINED * (end - start):
                continue
            if found and start - found[-1][1] <= _JOINED:
                found[-1] = found[-1][0], end
            else:
                found.append((start, end))
        return found

    def _verse(self, start: float, end: float, inside: Sequence[Word], words: Sequence[Word]) -> list[Word] | None:
        """The words of the verse that is said here, if one clearly is."""
        first, stop = max(0, int((start - 0.1) / ROW)), int((end + 0.1) / ROW) + 1
        stretch = self._evidence.numbers[first:stop]
        length = end - start
        possible = {
            verse: letters
            for verse, letters in self._letters.items()
            if _LEAST_LETTERS <= len(letters) <= len(stretch)
            and SLOWEST <= len(letters) / length <= FASTEST
            and (length >= _SHORT or len(letters) >= ENOUGH_LETTERS)
        }
        if len(possible) < 2:
            return None
        by_main = [_Fit(self._evidence.by_main(first, stop, possible[verse]), verse, False) for verse in possible]
        by_main.sort(key=_order, reverse=True)
        clear = by_main[0].stands_out >= SURE and by_main[0].stands_out - by_main[1].stands_out >= _AHEAD_OF_NEXT
        numbers = None if clear else self._evidence.second()
        second = None if numbers is None else numbers[first:stop]
        fits = by_main if second is None else [self._by_both(fit, second, possible[fit.verse]) for fit in by_main]
        best = self._best(sorted(fits, key=_order, reverse=True), stretch, second, possible)
        if not best:
            return None

        if second is not None and inside:
            there = self._writing.letters_of(word.number for word in in_time(inside))
            if len(there) >= 3 and len(stretch) >= len(there):
                if best.stands_out < self._evidence.stands_out(first, stop, there) + _AHEAD_OF_WORDS:
                    return None
        heard_in = second if best.by_second and second is not None else stretch
        _, rows = spotted(heard_in, possible[best.verse])
        found = self._placed(best.verse, first, rows)
        if too_long(found, self._writing):
            return None
        if second is not None and out_of_place(found, words, self._flow, self._quran, self._writing, inside):
            return None
        others = (w for w in words if w not in inside)
        if any(w.end > found[0].start - 0.05 and w.start < found[-1].end + 0.05 for w in others):
            return None  # only a part was unexplained: the verse would double the words of the other part
        return found

    def _by_both(self, fit: _Fit, second: Numbers, letters: Symbols) -> _Fit:
        stands_out = self._evidence.by_second(second, 0, len(second), letters)
        return _Fit(max(fit.stands_out, stands_out), fit.verse, stands_out > fit.stands_out)

    def _best(
        self, fits: Sequence[_Fit], stretch: Numbers, second: Numbers | None, letters: dict[Verse, Symbols]
    ) -> _Fit | None:
        """The verse that stands out most, if it does so clearly. If another one is close to it, often one is a part of
        the other (101:1 of 101:2). Then the likelihood decides: the longer one must explain the sound better."""
        best = fits[0]
        if best.stands_out < SURE:
            return None
        if best.stands_out - fits[1].stands_out >= _AHEAD_OF_NEXT:
            return best
        close = [f for f in fits if best.stands_out - f.stands_out < _AHEAD_OF_NEXT and f.stands_out >= SURE]
        likely = likelihoods(stretch, [letters[f.verse] for f in close])
        if second is not None:  # it has a row for 40 ms, and here each one twice
            likely = likely + 0.5 * likelihoods(second, [letters[f.verse] for f in close])
        order = sorted(range(len(close)), key=lambda n: -likely[n])
        if len(order) < 2 or likely[order[0]] - likely[order[1]] < BETTER:
            return None
        return close[order[0]]

    def _placed(self, verse: Verse, first: int, rows: Sequence[int]) -> list[Word]:
        """The words of a verse whose letters stand in these rows."""
        words = []
        at = 0
        for number in self._quran.numbers(verse):
            count = len(self._writing.letters(number))
            start = (first + rows[at]) * ROW
            end = (first + rows[at + count - 1]) * ROW + _LAST_LETTER
            words.append(Word(number, start, max(end, start + _LAST_LETTER)))
            at += count
        return words


def _order(fit: _Fit) -> tuple[float, Verse]:
    return fit.stands_out, fit.verse


def _inside(words: Sequence[Word], start: float, end: float) -> list[Word]:
    return [word for word in words if start - 0.05 <= word.middle <= end + 0.05]
