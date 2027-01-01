"""Which verses could be recited. Only words of these can be found by the search, so it is better to name too many."""

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Sequence

import numpy as np

from projectq_engine.listening.decoding.retrieval import Consonants, Formula, Retrieval, Window
from projectq_engine.listening.models import ROW
from projectq_engine.listening.writing import Writing, Written
from projectq_engine.quran import Quran, Verse

_MOST = 40
"""Verses, those with the most votes."""
_LEAST_VOTES = 3
_NEARLY_BEST = 0.7
"""Of the most votes. Verses that share a phrase have nearly as many, and none is left out for being the 41st."""
_MOST_OF_THOSE = 300
_NEIGHBOURS = 2
"""Verses before and after each. engine1-fork gives no reason for the number."""

_PART, _PART_STEP = 240, 120
"""Consonants. In a recording of an hour most verses are not among the 40 (surah 113, transcribed without a mistake,
was once lost so). Then the best six of each part of the text are taken too, if they have half the votes of its best."""
_MOST_OF_PART, _HALF = 6, 0.5

_SEEKS_REFUGE: Verse = (16, 98)
"""\"... seek refuge in God from Satan the accursed": the isti'adha is a part of this verse. So the verse is meant only
where seven of its words are heard."""
_REALLY_THAT_VERSE = 7

_SPAN, _SPAN_STEP = 12.0, 6.0
"""Seconds of the text that are looked up letter by letter, and from one such span to the next."""
_SEED = 5
_TOO_COMMON = 400
_BAND = 12
"""Letters. Votes for places so close to each other are votes for one place."""
_LEAST_LETTER_VOTES = 8
_BEST_PLACES = 24


class Candidates:
    def __init__(self, quran: Quran, writing: Writing, retrieval: Retrieval) -> None:
        self._quran, self._writing, self.retrieval = quran, writing, retrieval
        self._at = {verse: n for n, verse in enumerate(quran.verses)}
        self._word = np.repeat(np.arange(quran.count), [len(writing.letters(n)) for n in range(quran.count)])
        """For each letter of the Quran, the number of its word."""
        places: defaultdict[bytes, list[int]] = defaultdict(list)
        letters = writing.stream
        for at in range(len(letters) - _SEED + 1):
            places[letters[at : at + _SEED].tobytes()].append(at)
        self._places = {seed: at for seed, at in places.items() if len(at) <= _TOO_COMMON}

    def of(
        self,
        text: Sequence[Written],
        consonants: Consonants,
        formulas: Sequence[Formula],
        named: Collection[Verse] = (),
    ) -> list[Verse]:
        """The verses that this text could be from, in the order of the Quran. named: others that it could be from."""
        found = self.by_consonants(consonants, formulas)
        is_that_verse = _SEEKS_REFUGE in found
        verses = self.with_neighbours(found | self._by_letters(text) | {*named})
        if is_that_verse:
            verses = sorted([*verses, _SEEKS_REFUGE], key=self._at.__getitem__)
        return verses

    def by_consonants(self, consonants: Consonants, formulas: Sequence[Formula], most: int = _MOST) -> set[Verse]:
        """The same without their neighbours. most: how many are taken by their votes."""
        found = self._voted(self.retrieval.windows(consonants.letters, 8), most)
        words_of_that_verse = 0
        for passage in self.retrieval.passages(consonants, formulas):
            if passage.formula:
                continue
            first, last = self._quran.verse(passage.first), self._quran.verse(passage.last)
            found |= {first, last}
            if first == last == _SEEKS_REFUGE:
                words_of_that_verse = max(words_of_that_verse, passage.last - passage.first + 1)
        if words_of_that_verse < _REALLY_THAT_VERSE:
            found.discard(_SEEKS_REFUGE)
        return found

    def with_neighbours(self, verses: Iterable[Verse]) -> list[Verse]:
        near = {n + step for n in map(self._at.__getitem__, verses) for step in range(-_NEIGHBOURS, _NEIGHBOURS + 1)}
        all_verses = self._quran.verses
        return [all_verses[n] for n in sorted(near) if 0 <= n < len(all_verses) and all_verses[n] != _SEEKS_REFUGE]

    def _voted(self, windows: Sequence[Window], most: int) -> set[Verse]:
        votes: Counter[Verse] = Counter()
        parts: defaultdict[int, Counter[Verse]] = defaultdict(Counter)
        for window in windows:
            for offset, count in window.offsets:
                verse = self._quran.verse(self.retrieval.word_in_the_middle(window, offset))
                votes[verse] += count
                for part in range(max(0, (window.first - _PART) // _PART_STEP + 1), window.first // _PART_STEP + 1):
                    parts[part][verse] += count
        if not votes:
            return set()
        enough = max(_LEAST_VOTES, _NEARLY_BEST * max(votes.values()))
        found = {verse for verse, count in votes.most_common(most) if count >= _LEAST_VOTES}
        found |= {verse for verse, count in votes.most_common(_MOST_OF_THOSE) if count >= enough}
        if most >= _MOST and sum(count >= _LEAST_VOTES for count in votes.values()) > _MOST:
            for part_votes in parts.values():
                enough = max(_LEAST_VOTES, _HALF * max(part_votes.values()))
                found |= {verse for verse, count in part_votes.most_common(_MOST_OF_PART) if count >= enough}
        return found

    def _by_letters(self, text: Sequence[Written]) -> set[Verse]:
        """The three best verses for each span of the text, with all its letters, alefs too. This finds what the
        consonants alone do not, where words run into each other or are garbled."""
        found: set[Verse] = set()
        for n in range(int(text[-1].first * ROW // _SPAN_STEP) + 1 if text else 0):
            since = n * _SPAN_STEP
            here = [word.text for word in text if since <= word.first * ROW < since + _SPAN]
            found |= {verse for verse, _ in self.places_of("".join(here))[:3]}
        return found

    def places_of(self, text: str, least: int = _LEAST_LETTER_VOTES) -> list[tuple[Verse, int]]:
        """The verses with the most votes that a text could be from, eight at most, and how many votes they have.
        least: votes that a verse needs."""
        letters = self._writing.letters_in(text)
        if len(letters) < _SEED + 4:
            return []
        votes: Counter[int] = Counter()
        for at in range(len(letters) - _SEED + 1):
            for place in self._places.get(letters[at : at + _SEED].tobytes(), ()):
                votes[(place - at) // _BAND] += 1
        verses: dict[Verse, int] = {}
        for band, count in votes.most_common(_BEST_PLACES):
            if count >= least:
                middle = min(len(self._word) - 1, max(0, band * _BAND + len(letters) // 2))
                verses.setdefault(self._quran.verse(int(self._word[middle])), count)
        return list(verses.items())[:8]
