"""Fills in words that were passed over in one flow.

Whoever leaves out a part of a clause takes a breath there. So where two words follow each other without one, and one
to three words of the Quran are missing between them, these were said, unless there is no room for them or the main
model clearly hears something else.
"""

from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.runs import LEAST_TIME, by_letters
from projectq_engine.listening.sound.flow import BREATH
from projectq_engine.listening.words import SEARCH, UNITS, Word, in_time

_MOST = 3
_NOT_AGAINST = -2.0
"""How much the letters of the words must stand out: what is far below others is not what is heard."""


def with_words_passed_over(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    n = 0
    while n < len(words):
        word = words[n]
        after = next((m for m in range(n + 1, len(words)) if not recording.quran.is_formula(words[m].number)), None)
        if after is None:
            break
        if recording.quran.is_formula(word.number):
            n += 1
            continue
        new = _between(word, words[after], recording)
        if new:
            words = in_time([*words, *new])
            n = words.index(word) + 1 + len(new)
        else:
            n = after
    return words


def _between(word: Word, following: Word, recording: Recording) -> list[Word]:
    """If the end of the first word is not what the search found, it was made to reach the next one. Then it shares the
    time with the new words."""
    missing = range(word.number + 1, following.number)
    if not 1 <= len(missing) <= _MOST or following.start < word.start:
        return []
    if not recording.quran.same_surah(word.number, following.number):
        return []
    shares = word.by != SEARCH
    start, end = word.start if shares else word.end, following.start
    if recording.flow.pauses_in(start + 0.05, end - 0.02, BREATH):
        return []
    numbers = range(word.number if shares else missing[0], following.number)
    counts = [len(recording.writing.letters(number)) for number in numbers]
    # Of the time itself, and not from beginning to end of a word: at just 0.12 s the last digit decides, and it is
    # another one after the time was added to the beginning.
    if (end - start) * min(counts) / sum(counts) < LEAST_TIME:
        return []
    timed = by_letters(numbers, start, end - start, recording.writing)
    slots = timed[-len(missing) :]
    letters = recording.writing.letters_of(missing)
    if recording.spots.between(recording.beside_formulas, slots[0][1], slots[-1][2], letters).stands_out < _NOT_AGAINST:
        return []
    if shares:
        word.end = round(timed[0][2] - 0.02, 3)
    return [Word(number, round(since + 0.02, 3), round(until - 0.02, 3), UNITS) for number, since, until in slots]
