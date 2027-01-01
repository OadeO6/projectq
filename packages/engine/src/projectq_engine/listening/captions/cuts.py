"""Where one caption ends and the next begins.

A clear pause, the end of a verse and a leap always end a caption. Between them the cuts are chosen together, so that
the whole is most likely: by what the voice does between two words (`likely.py`), and by how long captions are that
people cut. The text has a say in two things only: a verb is not torn from its noun without need, and no caption
has only words that English gives to their neighbours.
"""

import math
from collections.abc import Callable, Sequence
from itertools import groupby, pairwise

import numpy as np
from numpy.typing import NDArray

from projectq_engine.listening.captions.attack import attacks_again
from projectq_engine.listening.captions.between import Placed
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import Word

_PAUSE, _LONG_PAUSE = 0.5, 0.9
"""Seconds of silence that end a caption: the shorter one does not, where a caption of one word would be left."""
_GAP, _LONG_GAP, _LIKELY = 1.5, 5.0, 0.5
"""Seconds between two words. That is mostly a held vowel and no silence, so it ends a caption only where the model
says so too. From the longer one on it always does: somebody may have spoken there."""
_AROUND = 0.05

_BREATH, _TORN = 0.3, 3.0
"""Between a verb and the noun that belongs to it: seconds of a pause that may stand there, and by how much less likely
a cut is otherwise (in natural logarithms of the odds). Before a subject people cut in 12 of 524 places. Before an
object nobody has counted."""

_CUT_BY_PEOPLE = {
    1: 10,
    2: 46,
    3: 66,
    4: 72,
    5: 65,
    6: 32,
    7: 17,
    8: 9,
    9: 3,
    10: 2,
    11: 1,
    12: 2,
    13: 1,
    14: 1,
    15: 1,
    16: 1,
}
"""Captions of so many words, in recitations that people captioned."""
_LONGEST, _MOST_WORDS = 12.0, 12
"""Seconds, and words. One word alone may take longer."""
_MORE_CUTS = 1.0
"""By how much likelier each cut is taken to be than the model says. No reason is known for the number."""
_WITHOUT_ENGLISH, _MOST_WITHOUT = 40.0, 8
"""What a caption costs whose words have no English of their own, and the words from which on it is not looked at."""
_NEVER = 1e-3
ALWAYS = 1.0


def cuts(
    words: Sequence[Placed],
    likely: NDArray[np.float64],
    recording: Recording,
    is_bound: Callable[[int], bool],
    has_english: Callable[[int], bool],
) -> tuple[list[range], list[float]]:
    """The words of each caption, by their places, and for each word but the last how likely a caption ends after it:
    ALWAYS, or less where that depends on what is around it, so that others can cut again (docs/recognition-format.md).

    likely: that a phrase ends there, as the model says. is_bound: does a verb belong with the next word?
    has_english: has a word English of its own?"""
    if not words:
        return [], []
    likely = _without_torn(words, likely, recording, is_bound)
    sure = _sure(words, likely, recording)
    breaks = [ALWAYS if n in sure else min(float(one), 1 - _NEVER) for n, one in enumerate(likely)]
    return _best(words, likely, sure, recording, has_english), breaks


def _without_torn(
    words: Sequence[Placed], likely: NDArray[np.float64], recording: Recording, is_bound: Callable[[int], bool]
) -> NDArray[np.float64]:
    """Where the model is not sure and nobody breathes, a cut between a verb and its noun is less likely."""
    likely = likely.copy()
    for n, (word, after) in enumerate(_pairs(words)):
        if (
            likely[n] < _LIKELY
            and after.number == word.number + 1
            and recording.quran.verse(word.number) == recording.quran.verse(after.number)
            and is_bound(word.number)
            and not _pauses(word, after, recording, _BREATH)
        ):
            odds = np.log(max(likely[n], _NEVER) / (1 - min(likely[n], 1 - _NEVER)))
            likely[n] = 1 / (1 + np.exp(-(odds - _TORN)))
    return likely


def _pauses(word: Word, after: Word, recording: Recording, shortest: float) -> list[float]:
    """How long they are, between the two words."""
    pauses = recording.flow.pauses_in(word.end - _AROUND, after.start + _AROUND, shortest)
    return [pause.length for pause in pauses]


def _sure(words: Sequence[Placed], likely: NDArray[np.float64], recording: Recording) -> set[int]:
    """The words that end a caption whatever is around them."""
    quran = recording.quran
    always, unless_alone = set[int](), dict[int, float]()
    for n, (word, after) in enumerate(_pairs(words)):
        gap = after.start - word.end
        pause = max(_pauses(word, after, recording, _PAUSE), default=0.0)
        if (
            words[n].passage != words[n + 1].passage
            or quran.verse(word.number) != quran.verse(after.number)
            or gap >= _LONG_GAP
            or (gap >= _GAP and likely[n] >= _LIKELY)
            or pause >= _LONG_PAUSE
        ):
            always.add(n)
        elif pause:
            unless_alone[n] = pause
        elif attacks_again(word, after, recording):
            unless_alone[n] = gap
    return always | _without_lone_words(always, unless_alone, len(words))


def _without_lone_words(always: set[int], unless_alone: dict[int, float], count: int) -> set[int]:
    """Of two such cuts around one word the one at the shorter pause goes."""
    left = dict(unless_alone)
    while True:
        ends = [-1, *sorted(always | left.keys()), count - 1]
        for before, end in pairwise(ends):
            around = [n for n in (before, end) if n in left]
            if end - before == 1 and around:
                del left[min(around, key=lambda n: left[n])]
                break
        else:
            return {*left}


def _best(
    words: Sequence[Placed],
    likely: NDArray[np.float64],
    sure: set[int],
    recording: Recording,
    has_english: Callable[[int], bool],
) -> list[range]:
    count = len(words)
    odds = np.clip(likely, _NEVER, 1 - _NEVER)
    odds = 1 / (1 + np.exp(-(np.log(odds / (1 - odds)) + _MORE_CUTS)))
    cut, uncut = np.log(odds), np.concatenate(([0], np.cumsum(np.log(1 - odds))))
    best, first_of = [0.0] + [-math.inf] * count, [0] * (count + 1)
    for end in range(1, count + 1):
        last = words[end - 1].word
        for first in range(end - 1, max(-1, end - _MOST_WORDS - 1), -1):
            if first < end - 1 and first in sure:
                break
            if last.end - words[first].word.start > _LONGEST and end - first > 1:
                continue
            if best[first] == -math.inf:
                continue
            value = best[first] + (uncut[end - 1] - uncut[first])
            value += cut[end - 1] if end < count and end - 1 not in sure else 0.0
            value += _usual(end - first)
            if _lacks_english(words[first:end], recording, has_english):
                value -= _WITHOUT_ENGLISH
            if value > best[end]:
                best[end], first_of[end] = value, first
    found, end = [], count
    while end > 0:
        found.append(range(first_of[end], end))
        end = first_of[end]
    return found[::-1]


def _usual(count: int) -> float:
    """How usual captions of so many words are: a logarithm."""
    return float(np.log((_CUT_BY_PEOPLE.get(count, 0) + 0.5) / (sum(_CUT_BY_PEOPLE.values()) + 20)))


def _lacks_english(words: Sequence[Placed], recording: Recording, has_english: Callable[[int], bool]) -> bool:
    """Of the words of one verse in it, has none any? The caption would show the English of its neighbour again."""
    if len(words) > _MOST_WITHOUT:
        return False
    verses = groupby((one.word.number for one in words), recording.quran.verse)
    return any(not any(recording.quran.is_formula(n) or has_english(n) for n in numbers) for _, numbers in verses)


def _pairs(words: Sequence[Placed]) -> list[tuple[Word, Word]]:
    return [(one.word, after.word) for one, after in pairwise(words)]
