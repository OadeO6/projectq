"""Finds a word that the beginning or the end of the recording cuts in half.

Too little of it is left for the main model. But only one word can stand there, the next one of the text, so two models
are asked about it: whether the letters that are left whole go on from the others, and how likely the word is.
"""

import re

import numpy as np

from projectq_engine.listening.passes.judged import FILLER, after, before
from projectq_engine.listening.passes.recording import UNIT_PAUSE, Recording
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import CUT, Word, in_time
from projectq_engine.listening.writing import rows

_ENOUGH = 3
"""Words that the recording must have. No reason is known for this number and the next five."""
_SHORTEST, _LONGEST = 0.25, 1.2
"""Seconds of what is left of the word."""
_TOUCHES, _AWAY = 0.25, 4.0
"""Seconds to the edge of the recording, and to the other words."""
_PAUSE = 0.15

_WHOLE = 3
"""Letters of the word that were not cut: its first or its last ones."""
_GOES_ON, _GOES_ON_A_LITTLE = 3.0, 1.5
"""How much better these go on than others would (`Fit.of_more`)."""
_LIKELY, _LIKELY_BEFORE = -12.0, -6.5
_OTHERS = 40
"""Words that the cut one must be more likely than, if its letters are not heard. In 96 cases that were made by cutting,
38 in 100 words were found, and 1.8 in 100 wrong ones."""


def with_cut_words(words: list[Word], recording: Recording) -> list[Word]:
    recited = in_time(recording.recited(words))
    if len(recited) < _ENOUGH:
        return list(words)
    found = [_at_the_end(recited, recording), _at_the_beginning(recited, recording)]
    return in_time([*words, *(word for word in found if word)])


def _at_the_end(recited: list[Word], recording: Recording) -> Word | None:
    last, length = recited[-1], recording.length
    units = [
        (start, end)
        for start, end in recording.flow.units(UNIT_PAUSE)
        if last.end + _PAUSE <= start <= last.end + _AWAY and end >= length - _TOUCHES and _is_a_piece((start, end))
    ]
    number = last.number + 1
    if not units or not _is_next(number, last, recording):
        return None
    if any(word.number == number and word.start >= last.end for word in recited):
        return None
    start, end = units[0]
    if not _is_speech(start, end, recording):
        return None
    known = [word for word in recited if word.end <= last.end + 1e-6][-3:]
    until = min(length, end + 0.02)
    chance = np.random.RandomState(recording.seed % 100000 + int(start * 100))
    others = [chance.randint(0, recording.quran.count - 1) for _ in range(_OTHERS)]
    texts = [recording.read_as([number]), FILLER, *(recording.read_as([other]) for other in others)]
    likely, filler, *by_chance = after(known, until, texts, recording)
    heard = _goes_on(number, known, (max(0.0, known[0].start - 0.2), until), True, recording)
    if likely < filler or not (heard >= _GOES_ON or (likely >= _LIKELY and likely > max(by_chance))):
        return None
    return Word(number, round(start, 3), round(min(length, end), 3), CUT)


def _at_the_beginning(recited: list[Word], recording: Recording) -> Word | None:
    """No pause is needed after it: the next word mostly follows at once. (At the end of a recording a held vowel would
    else look like a word.)"""
    first = recited[0]
    units = [
        (start, min(end, first.start))
        for start, end in recording.flow.units(UNIT_PAUSE)
        if start <= _TOUCHES and (end > first.start - 0.05 - 1e-9 or end <= first.start - _PAUSE)
    ]
    units = [unit for unit in units if _is_a_piece(unit) and first.start - unit[1] <= _AWAY]
    number = first.number - 1
    if not units or not _is_next(number, first, recording):
        return None
    if any(word.number == number and word.end <= first.start for word in recited):
        return None
    start, end = units[-1]
    if not _is_speech(start, end, recording):
        return None
    known = [word for word in recited if word.start >= first.start - 1e-6][:2]
    # Its first letters are cut, so that nobody can write it: how much more likely are the others with it than alone?
    likely, filler = before(start, known, [recording.read_as([number]), FILLER], recording)
    room = max(0.0, start), min(recording.length, known[-1].end + 0.1)
    heard = _goes_on(number, known, room, False, recording)
    if likely < filler or not (heard >= _GOES_ON or (heard >= _GOES_ON_A_LITTLE and likely >= _LIKELY_BEFORE)):
        return None
    return Word(number, round(start, 3), round(end, 3), CUT)


def _is_a_piece(unit: Interval) -> bool:
    return _SHORTEST <= unit[1] - unit[0] <= _LONGEST


def _is_next(number: int, word: Word, recording: Recording) -> bool:
    return 0 <= number < recording.quran.count and recording.quran.same_surah(number, word.number)


def _is_speech(start: float, end: float, recording: Recording) -> bool:
    text = recording.readings.of_part(max(0.0, start - 0.1), min(recording.length, end + 0.05))
    letters, filler = (re.sub("[^ء-ي]", "", written) for written in (text, FILLER))
    return len(letters) >= 2 and letters != filler


def _goes_on(number: int, known: list[Word], room: Interval, at_end: bool, recording: Recording) -> float:
    letters = recording.writing.letters(number)
    others = recording.writing.letters_of(word.number for word in known)
    first, stop = rows(*room)
    stretch = recording.beside_formulas[first:stop]
    if len(letters) <= _WHOLE or len(stretch) < len(others) + _WHOLE + 2:
        return -np.inf
    return recording.fit.of_more(stretch, others, letters[:_WHOLE] if at_end else letters[-_WHOLE:], at_end)
