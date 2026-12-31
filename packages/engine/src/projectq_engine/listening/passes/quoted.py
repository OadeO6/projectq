"""Finds whole verses that the main model writes letter by letter and nobody found.

A short verse that is quoted in a talk, or that many others resemble, can be heard without a mistake and still be lost:
the search lets all candidates compete word by word, and what is left of the verse is too little. Here every stretch of
sound with few words is held against whole verses.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import cached_property

from projectq_engine.listening.decoding.retrieval import consonants_of
from projectq_engine.listening.likelihood.fit import gained
from projectq_engine.listening.likelihood.spots import FEWER
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.retrieved import retrieved
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import QUOTED, Timed, Word, in_time
from projectq_engine.listening.writing import ROW, read
from projectq_engine.quran import Quran, Verse

_UNITS, _APART = 3, 1.2
"""So many units of sound, so many seconds apart at most, are one stretch. No reason is known for the numbers in this
file, unless one is given."""
_SHORTEST, _LONGEST = 1.5, 30.0
_WITH_WORDS = 0.4
"""The part of a stretch that may have words already."""

_SEED = 4
_FEWEST, _TRIED = 10, 40
"""Consonants of a text, and verses that share most of its seeds."""
_ALIKE = 0.85
_LONGER, _LONGER_BY = 3, 0.2
"""Consonants that a text may have more or fewer than the verse, or this part of the verse's."""

_NEAR, _NEAR_THE_FATIHA = 30.0, 10.0
_STANDS_OUT = 6.0
_THERE = -3.0
"""What a word that is in the sound costs at most for each letter (`gained`)."""
_EDGE = 0.3
_RETRIEVED = 0.8


def with_quoted_verses(words: list[Word], recording: Recording) -> list[Word]:
    quran = recording.quran
    found, gone = list[Word](), set[Word]()
    explained: list[Interval] = []
    stretches = sorted(_written(words, recording), key=lambda w: (-w.alike[0][0], -len(w.text), w.start))
    passages = _passages(recording) if stretches else []
    for written in stretches:
        start, end = written.start, written.end
        if any(start < until and end > since for since, until in explained):
            continue
        inside = {
            word
            for word in recording.recited(words)
            if word.shared_with(Word(0, start, end)) >= 0.5 * word.length and word.start >= start - _EDGE
        }
        outside = in_time(word for word in recording.recited(words) if word not in inside)
        verse = _which(written, outside, recording)
        if verse is None:
            continue
        numbers = quran.numbers(verse)
        if verse != (1, 1) and any(
            {*numbers} < {*passage} and since < end and until > start for passage, since, until in passages
        ):
            continue  # more than this verse is there, and a later step finds all of it
        # The sound of a word that reaches into the stretch stays its own.
        begins = max([start - 0.1, *(w.end for w in outside if w.start < end and w.end > start - 0.1)])
        timed = _heard(numbers, inside, (begins, end + 0.1), written, recording)
        if timed:
            explained.append((start, end))
            gone |= inside
            labels = _labels(verse, outside, end, quran)
            found += [
                Word(label, round(max(0.0, since), 3), round(until, 3), QUOTED)
                for label, (_, since, until) in zip(labels, timed, strict=True)
            ]
    return in_time([*(word for word in words if word not in gone), *found]) if found else words


def _passages(recording: Recording) -> list[tuple[range, float, float]]:
    """That the letters of the whole recording show."""
    text = read(recording.beside_formulas, recording.writing)
    return [
        (
            range(passage.first, passage.last + 1),
            text[passage.first_written].first * ROW,
            text[passage.last_written].end * ROW,
        )
        for passage in retrieved(text, len(recording.beside_formulas), recording)
        if not passage.formula and passage.alike >= _RETRIEVED
    ]


@dataclass(frozen=True)
class _Written:
    """A stretch that is written like a verse."""

    start: float
    end: float
    text: str
    alike: list[tuple[float, Verse]]
    """Verses, by how much of them is the same. The best one first."""


def _written(words: Sequence[Word], recording: Recording) -> list[_Written]:
    units = recording.flow.units()
    verses = _Verses(recording.quran)
    found = []
    for first in range(len(units)):
        for last in range(first, min(first + _UNITS, len(units))):
            if last > first and units[last][0] - units[last - 1][1] > _APART:
                break
            start, end = units[first][0], units[last][1]
            if not _SHORTEST <= end - start <= _LONGEST:
                continue
            here = Word(0, start, end)
            if sum(max(0.0, word.shared_with(here)) for word in words) > _WITH_WORDS * (end - start):
                continue
            stretch = recording.beside_formulas[int(start / ROW) : int(end / ROW)]
            text = consonants_of([word.text for word in read(stretch, recording.writing)]).letters
            alike = verses.like(text)
            if alike:
                found.append(_Written(start, end, text, alike))
    return found


class _Verses:
    def __init__(self, quran: Quran) -> None:
        self._quran = quran

    @cached_property
    def _texts(self) -> dict[Verse, str]:
        return {verse: _text(self._quran.numbers(verse), self._quran) for verse in self._quran.verses}

    @cached_property
    def _with(self) -> dict[str, set[Verse]]:
        """For each four consonants in a row the verses that have them."""
        found: defaultdict[str, set[Verse]] = defaultdict(set)
        for verse, text in self._texts.items():
            for at in range(len(text) - _SEED + 1):
                found[text[at : at + _SEED]].add(verse)
        return found

    def like(self, text: str) -> list[tuple[float, Verse]]:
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
                alike = _alike(text, wanted)
                if alike >= _ALIKE:
                    found.append((alike, verse))
        return sorted(found, key=lambda one: (-one[0], one[1]))


def _text(words: Iterable[int], quran: Quran) -> str:
    return "".join(quran.skeletons[number] for number in words)


def _alike(one: str, other: str) -> float:
    return SequenceMatcher(None, one, other, autojunk=False).ratio()


# Is it a verse, and which?


def _which(written: _Written, outside: Sequence[Word], recording: Recording) -> Verse | None:
    """Of verses with the same text the one that goes on from the words around it. None if the text only says again what
    is said near it, or goes on from there: the end of a verse may read like another, shorter one."""
    quran, start, end = recording.quran, written.start, written.end
    near = [word.number for word in outside if word.end >= start - _NEAR and word.start <= end + _NEAR]
    if _is_part(written.text, _text(near, quran)):
        return None
    before = next((word for word in reversed(outside) if word.end <= start + _EDGE), None)
    after = next((word for word in outside if word.start >= end - _EDGE), None)

    def away(verse: Verse) -> int:
        words = quran.numbers(verse)
        if before and words[0] == before.number + 1:
            return 0
        return 1 if after and words[-1] + 1 == after.number else 2

    best = written.alike[0][0]
    verse = min((verse for alike, verse in written.alike if alike >= best - 1e-9), key=lambda v: (away(v), v))
    words = quran.numbers(verse)
    if before and start - before.end <= _NEAR and _goes_on(written.text, words, before.number, 1, quran):
        return None
    if after and after.start - end <= _NEAR and _goes_on(written.text, words, after.number, -1, quran):
        return None
    return verse


def _is_part(text: str, longer: str) -> bool:
    """Nearly, and of about its length."""
    count = len(text)
    return bool(longer) and any(
        _alike(text, longer[at : at + length]) >= _ALIKE
        for length in (count, count + 2, max(1, count - 2))
        for at in range(max(1, len(longer) - length + 1))
    )


def _goes_on(text: str, words: range, word: int, step: int, quran: Quran) -> bool:
    """Is it what stands in the Quran right after this word, or before it, and not in the verse?"""
    numbers: list[int] = []
    number = word + step
    while (
        0 <= number < quran.count
        and quran.same_surah(number, word)
        and sum(len(quran.skeletons[n]) for n in numbers) < len(text) - 1
    ):
        numbers.append(number)
        number += step
    numbers.sort()
    if not numbers or _alike(text, _text(numbers, quran)) < _ALIKE:
        return False
    verse, count = list(words), len(numbers)
    return (numbers != verse[:count] and numbers != verse[-count:]) or not {*numbers} <= {*verse}


def _labels(verse: Verse, outside: Sequence[Word], end: float, quran: Quran) -> Sequence[int]:
    """The basmala is a verse only where the first surah goes on. Elsewhere it is a formula."""
    if verse == (1, 1):
        after = next((word for word in outside if word.start >= end - _EDGE), None)
        goes_on = after and after.start - end <= _NEAR_THE_FATIHA and after.number == quran.start[(1, 2)]
        return quran.numbers(verse) if goes_on else quran.formulas["basmala"]
    return quran.numbers(verse)


# Is all of it in the sound?


def _heard(
    verse: range, inside: Iterable[Word], room: Interval, written: _Written, recording: Recording
) -> list[Timed]:
    """Its words with their times, if the sound has every one of them, and no other word that was found there."""
    letters_of = recording.writing.letters_of
    stretch: Numbers = recording.beside_formulas[max(0, int(room[0] / ROW)) : int(room[1] / ROW)]
    letters, words = letters_of(verse), list(verse)
    if recording.spots.find(stretch, letters, FEWER).stands_out < _STANDS_OUT:
        return []
    if len(words) > 1 and any(
        gained(stretch, letters_of(words[:n] + words[n + 1 :]), letters) < _THERE for n in range(len(words))
    ):
        return []
    for word in inside:
        if word.number in verse:
            continue
        part = (word.middle - written.start) / max(written.end - written.start, 1e-6)
        places = {0, round(len(words) * max(0.0, min(1.0, part))), len(words)}
        with_it = [letters_of([*words[:at], word.number, *words[at:]]) for at in places]
        if max(gained(stretch, letters, longer) for longer in with_it) > _THERE:
            return []  # it is really said beside this verse
    return recording.laid(verse, *room)
