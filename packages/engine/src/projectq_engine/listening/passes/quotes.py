"""Takes words out of quotations that nobody hears.

A quotation in a prayer is no recitation that goes on, so what a pass completed there by the text has no ground: an imam
prayed "... in the mosque of al-Aqsa", and six words of 17:1 were laid over it. In 238 words of such quotations only one
that was said stood out by less than 2, and all 21 wrong ones did.
"""

from collections.abc import Iterable, Sequence

from projectq_engine.listening.passes.recording import UNIT_PAUSE, Recording
from projectq_engine.listening.quotations import HOLE, TOGETHER, quotations
from projectq_engine.listening.words import Passage, Word, in_time

_HEARD, _AROUND = 2.0, 0.05
_IN_A_ROW = 2
"""Words that nobody hears. One alone stays, if the words beside it do: the first word of a quotation is often weak."""
_FEWEST = 3
"""Words that are heard of a verse. Fewer are ordinary Arabic, but for a whole verse."""
_OVERLAP = 0.1


def without_unheard_quotations(words: list[Word], recording: Recording) -> list[Word]:
    passages = [Passage(run) for run in _runs(in_time(recording.recited(words)), recording)]
    explained = [(word.start, word.end) for word in words]
    units = recording.flow.units(UNIT_PAUSE)
    gone = set[Word]()
    for group in quotations(passages, explained, units, recording.length, recording.quran):
        heard: set[Word] = set()
        left: list[Word] = []
        for n in group:
            heard |= {word for word in passages[n].words if _is_heard(word, recording)}
            left += _without_unheard(passages[n].words, heard)
            gone |= {*passages[n].words} - {*left}
        for piece in _pieces(left, recording):
            if sum(word in heard for word in piece) < _FEWEST and not _is_whole_verse(piece, heard, recording):
                gone |= {*piece}
    return [word for word in words if word not in gone]


def _runs(recited: Sequence[Word], recording: Recording) -> list[list[Word]]:
    runs: list[list[Word]] = []
    for word in recited:
        last = runs[-1][-1] if runs else None
        if last and _is_next(last, word, recording) and word.start - last.end <= TOGETHER:
            runs[-1].append(word)
        else:
            runs.append([word])
    return runs


def _is_next(word: Word, after: Word, recording: Recording) -> bool:
    return after.number == word.number + 1 and recording.quran.same_surah(word.number, after.number)


def _is_heard(word: Word, recording: Recording) -> bool:
    letters = recording.writing.letters(word.number)
    if len(letters) < 2:
        return True  # nobody can say it of one letter
    start, end = word.start - _AROUND, word.end + _AROUND
    return recording.spots.between(recording.beside_formulas, start, end, letters).stands_out >= _HEARD


def _without_unheard(run: Sequence[Word], heard: Iterable[Word]) -> list[Word]:
    left: list[Word] = []
    unheard: list[Word] = []
    for word in run:
        if word not in heard:
            unheard.append(word)
            continue
        left += [*(unheard if len(unheard) < _IN_A_ROW else []), word]
        unheard = []
    return left + (unheard if len(unheard) < _IN_A_ROW else [])


def _pieces(words: Iterable[Word], recording: Recording) -> list[list[Word]]:
    """Of text that goes on. A prayer pauses in the middle of a verse, so there may be more time between two words."""
    pieces: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.start, w.number)):
        before = [
            piece
            for piece in pieces
            if _is_next(piece[-1], word, recording) and -_OVERLAP <= word.start - piece[-1].end <= HOLE
        ]
        if before:
            max(before, key=lambda piece: piece[-1].end).append(word)
        else:
            pieces.append([word])
    return pieces


def _is_whole_verse(piece: Sequence[Word], heard: set[Word], recording: Recording) -> bool:
    quran = recording.quran
    verse = quran.verse(piece[0].number)
    whole = quran.begins_verse(piece[0].number) and len(piece) == quran.length[verse]
    return whole and all(word in heard for word in piece)
