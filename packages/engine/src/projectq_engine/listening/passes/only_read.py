"""Puts in what both models that write words write, and the main model does not hear at all.

It is deaf to some voices: 37:9 and 70:1 were recited clearly, and no letter of them was in its numbers. So every longer
stretch without a word is read by the second model. If that is a run of words of the Quran and little else, the reading
model must write it too. Two models that are built differently do not make the same mistake.
"""

from collections.abc import Sequence

from projectq_engine.listening.passes.never_said import share_time
from projectq_engine.listening.passes.readings import AROUND
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.texts import alike, shares
from projectq_engine.listening.words import READERS, Word, in_time
from projectq_engine.listening.writing import Symbols

_SHORTEST, _LONGEST, _TOGETHER = 2.0, 28.0, 0.8
"""Seconds of a stretch, and between two parts of one. No reason is known for the numbers in this file, unless one is
given."""
_BESIDE = 0.3
"""Seconds on both sides of a word that are its own."""
_FEWEST_LETTERS, _VERSES, _FURTHER, _VOTES = 12, 4, 6, 5
_BY_SECOND, _BY_READING = 0.75, 0.7
"""The part of the letters of a run that each model must write."""
_BEGINS = 3
_MORE = 0.6
"""And of a word beside the run, which then belongs to it. The beginning of a verse is what a viewer reads first."""
_FEWEST, _OF_TEXT, _OF_EACH_WORD = 4, 0.7, 0.5
"""Words of a run, the part of the text that it must be, and the part of each word that must be written. A prayer
("make the great Quran the spring of our hearts") had 0.27 of its text in common with 15:87, and what was recited 0.73
at least. A takbir that was said twice gave three words of 29:45."""


def with_words_only_read(words: list[Word], recording: Recording) -> list[Word]:
    found = list(words)
    for start, end in _stretches(words, recording):
        numbers = _read(start, end, recording) if end - start >= _SHORTEST else None
        if numbers:
            new = [Word(number, start, end, READERS) for number in numbers]
            share_time(new, start, end, recording)
            found += new
    return in_time(found)


def _stretches(words: Sequence[Word], recording: Recording) -> list[Interval]:
    """Of sound without a word. No word may be between two parts of one."""
    taken = [(word.start - _BESIDE, word.end + _BESIDE) for word in words]
    found: list[Interval] = []
    for start, end in recording.without_word(words, _BESIDE, _BESIDE, 0.0):
        if words and end - start <= _BESIDE:
            continue
        if found:
            since, until = found[-1]
            free = not any(a < start and b > until for a, b in taken)
            if start - until < _TOGETHER and end - since < _LONGEST and free:
                found[-1] = since, end
                continue
        found.append((start, end))
    return found


def _read(start: float, end: float, recording: Recording) -> Sequence[int] | None:
    text = recording.readings.by_second(max(0.0, start - AROUND), end + AROUND)
    letters = recording.writing.letters_in(text)
    if len(letters) < _FEWEST_LETTERS:
        return None
    run = _best_run(text, letters, recording)
    if run is None:
        return None
    by_reading = recording.writing.letters_in(recording.readings.of_part(max(0.0, start - AROUND), end + AROUND))
    if _written(run, by_reading, recording) < _BY_READING * len(recording.writing.letters_of(run)):
        return None
    run = _with_neighbours(run, letters, recording)
    each = shares([recording.writing.letters(number) for number in run], letters)
    if len(run) < _FEWEST or min(each) < _OF_EACH_WORD:
        return None
    return run if _written(run, letters, recording) >= _OF_TEXT * len(letters) else None


def _written(run: Sequence[int], text: Symbols, recording: Recording, in_a_row: int = 2) -> int:
    """How many of its letters are in the text, so many in a row at least."""
    return alike(recording.writing.letters_of(run), text, in_a_row).count


def _best_run(text: str, letters: Symbols, recording: Recording) -> range | None:
    quran = recording.quran
    best, most = None, 0
    for verse, _ in recording.candidates.places_of(text, _VOTES)[:_VERSES]:
        numbers = quran.numbers(verse)
        for found in recording.texts.runs(letters, numbers.start - _FURTHER, numbers.stop + _FURTHER, _VOTES):
            run = range(found.first, found.last + 1)
            count = _written(run, letters, recording)
            enough = count >= max(_FEWEST_LETTERS, _BY_SECOND * len(recording.writing.letters_of(run)))
            if len(run) >= _BEGINS and enough and count > most:
                best, most = run, count
    return best


def _with_neighbours(run: range, letters: Symbols, recording: Recording) -> range:
    """The words before it and after it too, as long as most of their letters are written."""
    for step in (-1, 1):
        while True:
            number = run[0] - 1 if step < 0 else run[-1] + 1
            if not 0 <= number < len(recording.quran.words) or not recording.quran.same_surah(number, run[0]):
                break
            more = range(run.start - (step < 0), run.stop + (step > 0))
            gained = _written(more, letters, recording, 1) - _written(run, letters, recording, 1)
            if gained < _MORE * len(recording.writing.letters(number)):
                break
            run = more
    return run
