"""One word or two?

Other passes put a second copy of a word beside the first, on weak evidence: a model writes a word that it only half
hears, and a doubled consonant leaves a gap that looks like a pause (`al-muttaqin`, 43:67). The main model decides: how
likely is the whole sound with the word once, and how likely with it twice? A held word can fill any time, but it does
not explain a second set of letters. Of 31 such pairs in 101 videos 28 were one word.
"""

from collections.abc import Sequence

import numpy as np

from projectq_engine.listening.likelihood.fit import likelihoods
from projectq_engine.listening.models import ROW
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import LAST_LETTER, Word, in_time
from projectq_engine.listening.writing import rows

_AROUND = 0.1
_APART = 8.0
"""Seconds from the beginning of one to the beginning of the other. (The end of a held word is not reliable.)"""
_STRAY = 0.4
"""Seconds. A shorter word of another verse between them is a misreading of the held sound."""
_ONE = 0.5
"""How much more likely it must be once than twice, for each letter and mark. For real repetitions it was -1.5 to -0.2,
and for others 1.5 to 13."""
_AFTER_A_PAUSE = 0.25
"""Seconds that the word must go on for the second copy to be a part of it, with a breath inside (40:40, `u-la'ika`)."""


def without_doubles(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    checked: set[tuple[Word, Word, float, float]] = set()
    while True:
        for one, other in _pairs(recording.recited(words), recording):
            pair = one, other, one.end, other.end
            if pair not in checked and _is_one(one, other, recording):
                break
            checked.add(pair)
        else:
            return words
        _join(one, other, recording)
        words = [word for word in words if word is not other]


def _pairs(recited: Sequence[Word], recording: Recording) -> list[tuple[Word, Word]]:
    """Of the same word, with no other word of its verse between them."""
    found = []
    for n, word in enumerate(recited):
        for other in recited[n + 1 :]:
            if other.start - word.start > _APART:
                break
            if recording.quran.verse(other.number) != recording.quran.verse(word.number):
                if other.length < _STRAY:
                    continue
                break
            if other.number == word.number:
                found.append((word, other))
            break
    return found


def _is_one(one: Word, other: Word, recording: Recording) -> bool:
    written = recording.writing.written(one.number)
    if len(written) < 2:
        return False
    first, stop = rows(one.start - _AROUND, other.end + _AROUND)
    stretch = recording.beside_formulas[first:stop]
    twice = np.concatenate([written, [recording.writing.gap], written])
    if len(stretch) < len(twice) + 1:
        return len(stretch) >= len(written) + 1  # no room for two
    of_one, of_two = likelihoods(stretch, [written, twice])
    return bool(float(of_one - of_two) / len(written) > _ONE)


def _join(one: Word, other: Word, recording: Recording) -> None:
    """It ends with its own last letter: the second copy may have been the beginning of another phrase."""
    letters = recording.writing.letters(one.number)
    spot = recording.spots.between(recording.beside_formulas, one.start - _AROUND, other.end + _AROUND, letters)
    last = spot.rows[-1] * ROW + LAST_LETTER if spot.rows else one.end
    end = min(other.end, max(one.end, last))
    one.end, one.breathes = end, end > one.end + _AFTER_A_PAUSE
