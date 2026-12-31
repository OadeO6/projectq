"""Words that sound the same stand in several places of the Quran. Which place is meant, only the words around them
show. Here nothing but the numbers of words changes: the words, their letters and their times stay as they are."""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from projectq_engine.listening.words import Word, in_time
from projectq_engine.listening.writing import Writing
from projectq_engine.quran import Quran, Verse

_NEAR_CHAIN = 3.0
"""Seconds between a chain of verses and the words that show where it is from."""
_NEAR = 4.0
"""Seconds between a word and its neighbour. engine1-fork gives no reason for the number."""
_LEAST_LETTERS = 8
"""Of a single word that is moved."""


@dataclass(frozen=True)
class _Run:
    """Neighbouring words of one verse."""

    verse: Verse | None
    """None: of a formula."""
    words: Sequence[Word]


def place_verses(words: Sequence[Word], quran: Quran) -> None:
    """A verse with twins is the one whose neighbour in the Quran is recited before or after it: between 24:4 and 24:6
    it is 24:5, and not 3:89."""
    ordered = in_time(words)
    runs = _runs(ordered, quran)
    for before, run, after in zip([None, *runs], runs, [*runs[1:], None], strict=False):
        twins = quran.twins.get(run.verse, []) if run.verse else []
        around = [near.verse for near in (before, after) if near and near.verse]
        if twins and run.verse and not any(_neighbours(verse, run.verse) for verse in around):
            fitting = [twin for twin in twins if any(_neighbours(verse, twin) for verse in around)]
            if len(fitting) == 1:
                _move(run, fitting[0], quran)
    _place_chains(_runs(ordered, quran), quran)


def _place_chains(runs: Sequence[_Run], quran: Quran) -> None:
    """The same for several verses in a row that all have twins, like the refrain of surah 26 (26:8-9, 103-104 ...)."""
    first = 0
    while first < len(runs):
        end = first + 1
        while end < len(runs) and _goes_on(runs[end - 1].verse, runs[end].verse):
            end += 1
        chain = runs[first:end]
        if len({run.verse for run in chain}) >= 2:
            before = runs[first - 1] if first else None
            after = runs[end] if end < len(runs) else None
            place = _place_of(chain, before, after, quran)
            for run, verse in zip(chain, place, strict=False):
                _move(run, verse, quran)
        first = end


def _place_of(chain: Sequence[_Run], before: _Run | None, after: _Run | None, quran: Quran) -> list[Verse]:
    """The one other place of the chain that goes on from the words before it, or leads to those after it. (Where it is,
    it does not: they would be a part of it.)"""

    def fits(verses: Sequence[Verse]) -> bool:
        (surah, ayah), (last_surah, last_ayah) = verses[0], verses[-1]
        leads = before and before.verse == (surah, ayah - 1) and len(before.words) >= 2
        follows = after and after.verse == (last_surah, last_ayah + 1) and len(after.words) >= 2
        return bool(
            (leads and before and chain[0].words[0].start - before.words[-1].end <= _NEAR_CHAIN)
            or (follows and after and after.words[0].start - chain[-1].words[-1].end <= _NEAR_CHAIN)
        )

    own = [run.verse for run in chain if run.verse]
    places = []
    for surah, ayah in quran.twins.get(own[0], []):
        verses = [(surah, verse[1] + ayah - own[0][1]) for verse in own]
        if any(near and near.verse in verses and len(near.words) >= 2 for near in (before, after)):
            continue  # then the chain stands where it belongs
        same = all(new == old or new in quran.twins.get(old, []) for new, old in zip(verses, own, strict=True))
        if same and fits(verses):
            places.append(verses)
    return places[0] if len(places) == 1 else []


def _runs(words: Sequence[Word], quran: Quran) -> list[_Run]:
    runs: list[tuple[Verse | None, list[Word]]] = []
    for word in words:
        verse = None if quran.is_formula(word.number) else quran.verse(word.number)
        if runs and runs[-1][0] == verse:
            runs[-1][1].append(word)
        else:
            runs.append((verse, [word]))
    return [_Run(verse, its) for verse, its in runs]


def _neighbours(one: Verse, other: Verse) -> bool:
    return one[0] == other[0] and abs(one[1] - other[1]) == 1


def _goes_on(one: Verse | None, other: Verse | None) -> bool:
    return bool(one and other) and one is not None and other == (one[0], one[1] + 1)


def _move(run: _Run, verse: Verse, quran: Quran) -> None:
    for word in run.words:
        word.number = quran.start[verse] + quran.places[word.number].word - 1


def place_words(words: Sequence[Word], quran: Quran, writing: Writing) -> None:
    """The same for a single word that continues neither of its neighbours: it is the word with the same letters that
    does (101:1 is the second word of 101:2 too)."""
    ordered = in_time(word for word in words if not quran.is_formula(word.number))
    for before, word, after in zip([None, *ordered], ordered, [*ordered[1:], None], strict=False):
        near_before = before is not None and word.start - before.end <= _NEAR
        near_after = after is not None and after.start - word.end <= _NEAR
        wanted = []
        if after and near_after:
            wanted.append(after.number - 1)
        if before and near_before:
            wanted.append(before.number + 1)
        if word.number not in wanted:
            for number in wanted:
                if 0 <= number < quran.count and writing.same_letters(number, word.number):
                    word.number = number
                    break


def place_phrases(words: Sequence[Word], quran: Quran, writing: Writing) -> None:
    """The same for the beginning of a verse: 2:254 and 2:267 begin with the same four words, and the fifth one shows
    which it is."""
    ordered = in_time(word for word in words if not quran.is_formula(word.number))
    for n, (last, after) in enumerate(pairwise(ordered)):
        if after.number == last.number + 1 or after.start - last.end > _NEAR:
            continue
        first = n
        while first and ordered[first].number == ordered[first - 1].number + 1:
            first -= 1
        phrase = ordered[first : n + 1]
        if quran.verse(phrase[0].number) != quran.verse(last.number):
            continue  # it goes on from the verse before: it is that verse
        numbers = range(after.number - len(phrase), after.number)
        if numbers[0] < 0 or any(quran.places[number].surah != quran.verse(after.number)[0] for number in numbers):
            continue
        if any(quran.verse(new) == quran.verse(word.number) for new, word in zip(numbers, phrase, strict=True)):
            continue  # in the same verse it is another word
        if len(phrase) < 2 and len(writing.letters(phrase[0].number)) < _LEAST_LETTERS:
            continue
        same = [writing.same_letters(new, word.number) for new, word in zip(numbers, phrase, strict=True)]
        if not all(same[:-1]) or (not same[-1] and len(phrase) < 3):
            continue
        # Where only the last word is another one, it stays, and a later pass compares it with the one in the text.
        for new, word in zip(numbers, phrase if same[-1] else phrase[:-1], strict=False):
            word.number = new
