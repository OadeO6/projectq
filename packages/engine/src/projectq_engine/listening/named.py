"""Which verses are in the sound that no word explains?

The reading model is asked: it knows the Quran, and makes words of letters that say nothing to the search. If it names
verses among which nobody looked, the words are looked for once more, with these.
"""

from collections.abc import Sequence

import numpy as np

from projectq_engine.listening.decoding.retrieval import consonants_of
from projectq_engine.listening.models import ROW
from projectq_engine.listening.passes.readings import QUICKLY
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import Passage
from projectq_engine.listening.writing import NOTHING
from projectq_engine.quran import Verse

_ITS_OWN = 0.3
"""Seconds around a passage."""
_ONE_STRETCH, _SHORTEST = 51, 100
"""Rows: letters that are no more than a second apart are of one stretch, and it is one if it has 2 s."""
_AROUND = 0.5
_MOST = 3
"""Verses that are taken by their votes."""
_FEWEST = 3
"""Words of a text or of a passage in it. No reason is known for the numbers up to here."""
_ALIKE = 8
"""Verses that share a phrase. Often only a phrase is heard that many share (`He created man from ...`, 16:4, 55:14,
96:2), and the search has to choose."""


def named(passages: Sequence[Passage], recording: Recording) -> set[Verse]:
    """passages: what was found in the recording."""
    found = set[Verse]()
    for start, end in _without_words(passages, recording):
        text = recording.asked.read(start - _AROUND, end + _AROUND, QUICKLY)
        found |= _verses_of(text.split(), recording)
    return found


def _without_words(passages: Sequence[Passage], recording: Recording) -> list[Interval]:
    """The stretches in which the main model hears letters and no passage is."""
    letters = recording.beside_formulas[:, NOTHING] < np.log(0.5)
    for passage in passages:
        first, end = int(max(0.0, passage.start - _ITS_OWN) / ROW), int((passage.end + _ITS_OWN) / ROW)
        letters[first:end] = False
    rows = np.flatnonzero(letters)
    stretches = np.split(rows, np.flatnonzero(np.diff(rows) > _ONE_STRETCH) + 1)
    return [(int(s[0]) * ROW, int(s[-1]) * ROW) for s in stretches if len(s) and s[-1] - s[0] >= _SHORTEST]


def _verses_of(words: Sequence[str], recording: Recording) -> set[Verse]:
    if len(words) < _FEWEST:
        return set()
    quran, candidates = recording.quran, recording.candidates
    text = consonants_of(words)
    found = candidates.by_consonants(text, candidates.retrieval.formulas(text.letters), _MOST)
    for passage in candidates.retrieval.passages(text, []):
        if passage.last - passage.first + 1 < _FEWEST:
            continue
        found |= {quran.verse(passage.first), quran.verse(passage.last)}
        for first in range(passage.first, min(passage.first + 3, passage.last - 1)):
            alike = recording.texts.elsewhere(range(first, first + 3))
            found |= {quran.verse(number) for number in alike[:_ALIKE]}
    return found
