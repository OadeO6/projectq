"""Two mistakes at the breaths of a reciter who says a clause again.

He sings its last word at the end of one breath and its first word alone before the next. The search then joins two of
them into one long word across the pause (`with_joined_words_split`), or finds nothing in the short sound that stands
alone (`with_words_alone`).
"""

from collections.abc import Sequence

from projectq_engine.listening.passes.recording import HEARD_BY_MAIN, UNIT_PAUSE, Recording, first_after, last_before
from projectq_engine.listening.passes.runs import joined
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.texts import Alike, alike
from projectq_engine.listening.words import UNITS, Word, in_time
from projectq_engine.listening.writing import Symbols

_LONG = 1.0
"""Seconds of a word that is doubted. No reason is known for the numbers of this pass."""
_PAUSE, _EACH_SIDE = 0.2, 0.25
"""Seconds of the pause in it, and of the word before and after that."""
_UNIT = 0.8
_LEAST_LETTERS = 4
_HEARD = 0.7
"""The part of the word's letters that both units must have."""


def with_joined_words_split(words: list[Word], recording: Recording) -> list[Word]:
    """A long word with a pause in it is two, if what is read of the sound before the pause ends with it, and what is
    read of the sound after it begins with it."""
    units = recording.flow.units(UNIT_PAUSE)
    found = []
    for word in recording.recited(words):
        letters = recording.writing.letters(word.number)
        if word.by not in HEARD_BY_MAIN or word.length < _LONG or len(letters) < _LEAST_LETTERS:
            continue
        pauses = [
            pause
            for pause in recording.flow.pauses
            if pause.length >= _PAUSE and pause.start - word.start >= _EACH_SIDE and word.end - pause.end >= _EACH_SIDE
        ]
        if not pauses:
            continue
        pause = max(pauses, key=lambda pause: pause.length)
        before = [unit for unit in units if unit[0] < pause.start <= unit[1] + 0.05]
        after = [unit for unit in units if unit[0] - 0.05 <= pause.end < unit[1]]
        if not before or not after or min(before[-1][1] - before[-1][0], after[0][1] - after[0][0]) < _UNIT:
            continue
        near = len(letters) + 3
        if (
            alike(letters, _read(before[-1], recording)[-near:]).share >= _HEARD
            and alike(letters, _read(after[0], recording)[:near]).share >= _HEARD
        ):
            found.append(Word(word.number, pause.end, word.end, UNITS))
            word.end = pause.start
    return in_time([*words, *found])


def _read(unit: Interval, recording: Recording) -> Symbols:
    return recording.writing.letters_in(recording.readings.of_unit(unit))


_SHORT, _LONGEST = 0.4, 2.0
"""Seconds of a unit that may be some words alone. No reason is known for the numbers of this pass."""
_MOST_WORDS = 3
_NEXT_TO = 1.2
"""Seconds between it and the word that these lead to, or go on from."""
_READ_WELL, _LETTERS = 0.75, 4
"""The part of the words' letters that must be read, and how many."""
_LEAST_TIME = 0.12
"""Seconds for a word."""


def with_words_alone(words: list[Word], recording: Recording) -> list[Word]:
    """A short unit without a word, right before a word or after one, holds the one to three words that stand there in
    the Quran, if they are what is read of it."""
    quran = recording.quran
    recited = recording.recited(words)
    found = in_time(words)
    for start, end in recording.flow.units(UNIT_PAUSE):
        if not _SHORT <= end - start <= _LONGEST:
            continue
        if any(word.start < end - 0.1 and word.end > start + 0.1 for word in found):
            continue
        after, before = first_after(recited, end - 0.05), last_before(recited, start + 0.05)
        text = _read((start, end), recording)
        if len(text) < _LETTERS:
            continue
        new = None
        if after and after.start - end <= _NEXT_TO:
            new = _best([quran.run(after.number - n, n) for n in range(1, _MOST_WORDS + 1)], after, text, recording)
        if new is None and before and start - before.end <= _NEXT_TO:
            new = _best([quran.run(before.number + 1, n) for n in range(1, _MOST_WORDS + 1)], before, text, recording)
        if new is None or end - start < _LEAST_TIME * len(new):
            continue
        counts = [len(recording.writing.letters(number)) for number in new]
        now = start
        for number, count in zip(new, counts, strict=True):
            length = (end - start) * count / sum(counts)
            found.append(Word(number, round(now, 3), round(now + length - 0.02, 3), UNITS))
            now += length
    return in_time(found)


def _best(candidates: Sequence[range | None], beside: Word, text: Symbols, recording: Recording) -> range | None:
    """The words that are read best, and of two that are as good the longer ones."""
    best: tuple[float, int] | None = None
    chosen = None
    for words in candidates:
        if words is None or not recording.quran.same_surah(words[0], beside.number):
            continue
        same: Alike = alike(joined(recording.runs.letters(words)), text)
        if same.share < _READ_WELL or same.count < _LETTERS or abs(same.count - len(text)) > max(2, 0.35 * len(text)):
            continue
        if best is None or (same.share, len(words)) > best:
            best, chosen = (same.share, len(words)), words
    return chosen
