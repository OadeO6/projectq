"""When each word begins and ends on the screen."""

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import replace
from itertools import pairwise

import numpy as np

from projectq_engine.listening.models import ROW
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound.measured import in_a_row
from projectq_engine.listening.words import LAST_LETTER, Word
from projectq_engine.listening.writing import read

_ROOM, _BESIDE = 0.2, 0.02
"""Seconds to the next word in which more letters may be, and that stay free beside it."""
_FEWEST = 2
_SILENT, _SILENT_FRAMES = 25.0, 15
"""Decibels below a word, and frames of 10 ms: letters behind such a silence are not of that word."""

_SEEN, _WELL_SEEN = 0.12, 0.3
"""Seconds. A word that is on the screen for less than the first is hardly seen, and gets up to the second."""

Letter = tuple[int, float, float]
"""The symbol, and when it begins and ends."""


def with_heard_edges(words: Sequence[Word], recording: Recording) -> list[Word]:
    """A word is not over while the main model still writes the rest of it, and has begun when it writes its first
    letters. So where the letters between a word and its neighbour are just its last ones, or its first, they are its
    own. The words are copies."""
    writing, level = recording.writing, recording.flow.measured.level
    heard: list[Letter] = [
        (writing.symbols[sign], first * ROW, end * ROW)
        for written in read(recording.numbers, writing)
        for sign, first, end in written.signs
        if writing.is_letter[writing.symbols[sign]]
    ]
    begins = [start for _, start, _ in heard]

    def between(start: float, end: float) -> list[Letter]:
        return heard[bisect_left(begins, start + _BESIDE) : bisect_left(begins, end - _BESIDE)]

    def is_silent(word: Word, start: float, end: float) -> bool:
        if end - start < _SILENT_FRAMES / 100:
            return False
        first = int(word.start * 100)
        loud = float(np.percentile(level[first : max(first + 1, int(word.end * 100))], 75))
        return in_a_row(level[int(start * 100) : int(end * 100)] < loud - _SILENT, _SILENT_FRAMES) is not None

    words = [replace(word) for word in words]
    for n, word in enumerate(words):
        if recording.quran.is_formula(word.number):
            continue
        own = writing.letters(word.number).tolist()
        after = words[n + 1].start if n + 1 < len(words) else recording.length
        before = words[n - 1].end if n else 0.0
        if after - word.end >= _ROOM:
            more = between(word.end, after)
            is_rest = _FEWEST <= len(more) < len(own) and [symbol for symbol, _, _ in more] == own[-len(more) :]
            if is_rest and not is_silent(word, word.end, more[-1][1]):
                word.end = max(word.end, round(min(more[-1][2] + LAST_LETTER, after - _BESIDE), 3))
        if word.start - before >= _ROOM:
            more = between(before, word.start)
            is_beginning = _FEWEST <= len(more) < len(own) and [symbol for symbol, _, _ in more] == own[: len(more)]
            if is_beginning and not is_silent(word, more[0][1], word.start):
                word.start = min(word.start, round(max(more[0][1] - _BESIDE, before + _BESIDE), 3))
    return words


def as_shown(words: Sequence[Word], end: float) -> list[Word]:
    """The words of a caption that is on the screen until then, one after the other, and each long enough to be seen:
    a short one before a long vowel was lit for one picture of the video. In hundredths of a second."""
    words = [replace(word) for word in words]
    for word, after in pairwise(words):
        if after.start < word.end:
            word.end = max(word.start, after.start)
    for n, word in enumerate(words):
        until = words[n + 1].start if n + 1 < len(words) else end
        if word.end - word.start < _SEEN and until > word.end:
            word.end = min(until, word.start + _WELL_SEEN)
        if word.end - word.start < _SEEN and n:
            start = max(words[n - 1].start + _SEEN, word.end - _SEEN)
            if start < word.start:
                word.start = start
                words[n - 1].end = min(words[n - 1].end, start)
    return [replace(word, start=round(float(word.start), 2), end=round(float(word.end), 2)) for word in words]
