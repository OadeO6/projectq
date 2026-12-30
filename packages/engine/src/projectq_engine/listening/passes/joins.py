"""Reads the sound again where the words of a verse are not in order.

Where a reciter leaves out words, or a recording was cut, the search may go wrong around the join: a word takes the
number of another one that sounds the same (39:45:12 as 39:45:2), or the first letters of a word are taken for a short
word. So the sound is asked again, with a better question: which words of the verse does it hold, in their order, if
some may be left out for a price?
"""

from collections.abc import Sequence
from dataclasses import dataclass

from projectq_engine.listening.likelihood.leaping import NO_LEAP, held
from projectq_engine.listening.passes.recording import WRITTEN, Recording
from projectq_engine.listening.words import (
    EXPECTED,
    JOINS,
    LAST_LETTER,
    MISSING,
    OPENING,
    QUOTED,
    READERS,
    REPEATED,
    SKIPPED,
    Word,
    in_time,
)
from projectq_engine.listening.writing import ROW

_LEAP, _BETTER = 5.0, 15.0
"""What it costs to leave out words, as in the search; one that the sound does not hold costs 25 to 45. And by how much
the new reading must be more likely than the one that is there."""
_NOT_BY_LETTERS = {REPEATED, QUOTED, EXPECTED, OPENING, SKIPPED, MISSING, READERS, JOINS, *WRITTEN}
"""Words that are there for another reason than the main model's letters, which cannot judge them then."""

# No reason is known for the numbers from here on, unless one is given.

_CONTEXT, _MOST, _MOST_FOREIGN = 2, 30, 8
"""Words on each side of a join; words that are read again together, and among these of another surah."""
_APART, _APART_FROM_FOREIGN = 3.0, 6.0
"""Seconds between two words. Words of another surah stand in sound that the search could not read, so they are further
apart."""
_AROUND, _LONGEST = 0.4, 45.0
_VERSES, _VERSES_WITH_FOREIGN = 2, 3
_FURTHER, _MOST_TRIED = 14, 160
"""Words before and after those that are there, and all that are tried."""
_SAME_START, _SAME_END, _SAME = 0.4, 0.7, 0.5
"""Seconds by which a word may be elsewhere in the new reading, and be the same one."""
_SHORTEST, _FASTEST = 0.04, 0.045
"""Seconds of a word, and of each letter."""


def with_joins_read_again(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    recited = recording.recited(words)
    gone, found = set[Word](), list[Word]()
    for first, last in _joins(recited, recording):
        cluster = recited[first : last + 1]
        read = _read_again(cluster, recording)
        if read:
            gone |= read.removed
            found += read.added
    return in_time([*(word for word in words if word not in gone), *found])


def _joins(recited: Sequence[Word], recording: Recording) -> list[tuple[int, int]]:
    """The first and the last word, by their places, of each part in which the text jumps, with the words around it."""
    joined: list[tuple[int, int]] = []
    for first, last in sorted([*_jumps(recited, recording), *_excursions(recited, recording)]):
        first, last = max(0, first - _CONTEXT), min(len(recited) - 1, last + _CONTEXT)
        if joined and first <= joined[-1][1] + 1:
            joined[-1] = joined[-1][0], max(joined[-1][1], last)
        else:
            joined.append((first, last))
    return [(first, last) for first, last in joined if _may_be_judged(recited[first : last + 1], recording)]


def _jumps(recited: Sequence[Word], recording: Recording) -> list[tuple[int, int]]:
    """Not back to words that are then said again, one after the other. That is a repetition, and echo may hide it from
    the main model."""
    found = []
    for n, (word, after) in enumerate(zip(recited, recited[1:], strict=False)):
        back = after.number <= word.number and n + 2 < len(recited) and recited[n + 2].number == after.number + 1
        same = recording.quran.same_surah(word.number, after.number)
        if same and after.start - word.end <= _APART and after.number != word.number + 1 and not back:
            found.append((n, n + 1))
    return found


def _excursions(recited: Sequence[Word], recording: Recording) -> list[tuple[int, int]]:
    """A few words of another surah between words of one (97:5 in the middle of 98:1), with the words beside them."""
    surah = [recording.quran.verse(word.number)[0] for word in recited]
    found = []
    for first in range(1, len(recited) - 1):
        for end in range(first + 1, min(first + _MOST_FOREIGN, len(recited) - 1) + 1):
            inside = {*surah[first:end]}
            if surah[first - 1] != surah[end] or surah[end] in inside or len(inside) != 1:
                continue
            if _are_near(recited[first - 1 : end + 1], _APART_FROM_FOREIGN):
                found.append((first - 1, end))
                break
    return found


def _are_near(words: Sequence[Word], apart: float) -> bool:
    return all(after.start - word.end <= apart for word, after in zip(words, words[1:], strict=False))


def _may_be_judged(cluster: Sequence[Word], recording: Recording) -> bool:
    same = [recording.quran.same_surah(word.number, cluster[0].number) for word in cluster]
    apart = _APART if all(same) else _APART_FROM_FOREIGN
    return (
        len(cluster) <= _MOST
        and same[-1]
        and same.count(False) <= _MOST_FOREIGN
        and _are_near(cluster, apart + 1.0)
        and not any(word.by in _NOT_BY_LETTERS for word in cluster)
    )


@dataclass(frozen=True)
class _Read:
    removed: set[Word]
    added: list[Word]


def _read_again(cluster: Sequence[Word], recording: Recording) -> _Read | None:
    """What changes between the first and the last word of the cluster, which must stay where they are."""
    letters = recording.writing.letters
    new = _new_reading(cluster, recording)
    first, last = cluster[0], cluster[-1]
    if len(new) < 2 or any(word.length < _SHORTEST for word in new):
        return None
    if not all(any(_is_anchor(word, one) for word in new) for one in (first, last)):
        return None
    inside = [
        word
        for word in new
        if word.start >= first.end - 0.05
        and word.end <= last.start + 0.05 + 0.3
        and not any(_is_at(word, one, _SAME_START) for one in (first, last))
    ]
    stay = [word for word in cluster[1:-1] if any(_is_at(word, one, _SAME) for one in inside)]
    removed = [word for word in cluster[1:-1] if word not in stay]
    added = [word for word in inside if not any(_is_at(word, one, _SAME) for one in stay)]
    if not removed and not added:
        return None
    if not _fit_between(new, [first, last, *stay], recording) or any(
        word.length < _FASTEST * len(letters(word.number)) for word in added if len(letters(word.number)) > 1
    ):
        return None
    # A word that comes back with another number but the same letters: nobody who reads letters can object to that.
    renamed = {letters(word.number).tobytes() for word in added}
    lost = [n for n, word in enumerate(cluster) if word in removed and letters(word.number).tobytes() not in renamed]
    if lost and recording.readings.are_written([word.number for word in cluster], lost, first.start, last.end):
        return None
    return _Read({*removed}, added)


def _new_reading(cluster: Sequence[Word], recording: Recording) -> list[Word]:
    """The words of the text that the sound holds. Empty when that is not clearly more likely than what is there."""
    quran, letters, numbers = recording.quran, recording.writing.letters, recording.beside_formulas
    here = [word.number for word in cluster]
    same = [number for number in here if quran.same_surah(number, here[0])]
    surah = quran.verse(here[0])[0]
    ayahs = [quran.verse(number)[1] for number in same]
    if max(ayahs) - min(ayahs) > (_VERSES if len(same) == len(here) else _VERSES_WITH_FOREIGN):
        return []
    text = range(
        max(quran.start[(surah, min(ayahs))], min(same) - _FURTHER),
        min(quran.numbers((surah, max(ayahs)))[-1], max(same) + _FURTHER) + 1,
    )
    start, end = max(0.0, cluster[0].start - _AROUND), min(recording.length, cluster[-1].end + _AROUND)
    stretch = numbers[int(start / ROW) : int(end / ROW) + 1]
    if len(text) > _MOST_TRIED or end - start > _LONGEST or len(stretch) < 8:
        return []
    now = held(stretch, [letters(number) for number in here], NO_LEAP, NO_LEAP)
    leaps = sum(after != before + 1 for before, after in zip(here, here[1:], strict=False))
    then = held(stretch, [letters(number) for number in text], _LEAP)
    if then.likelihood - (now.likelihood - _LEAP * leaps) < _BETTER:
        return []
    return [
        Word(text[n], round(start + first * ROW, 3), round(start + last * ROW + LAST_LETTER, 3), JOINS)
        for n, first, last in then.words
    ]


def _is_at(one: Word, other: Word, within: float) -> bool:
    return one.number == other.number and abs(one.start - other.start) <= within


def _is_anchor(word: Word, anchor: Word) -> bool:
    return _is_at(word, anchor, _SAME_START) and abs(word.end - anchor.end) <= _SAME_END


def _fit_between(new: Sequence[Word], stay: Sequence[Word], recording: Recording) -> bool:
    """Shortens each new word to the time between those that stay, and says whether every one has enough."""
    ordered = []
    for word in sorted(new, key=lambda w: (w.start, w.number)):
        ordered.append(next((one for one in stay if _is_at(one, word, _SAME)), word))
    fits = True
    for n, word in enumerate(ordered):
        if word in stay:
            continue
        if n and word.start < ordered[n - 1].end:
            word.start = round(ordered[n - 1].end, 3)
        if n + 1 < len(ordered) and word.end > ordered[n + 1].start:
            word.end = round(ordered[n + 1].start, 3)
        if word.length < max(_SHORTEST, _FASTEST * len(recording.writing.letters(word.number))):
            fits = False
    return fits
