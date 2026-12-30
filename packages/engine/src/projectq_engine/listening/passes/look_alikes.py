"""Puts right a recitation that seems to leave its surah and come back.

Nobody quotes another verse in the middle of one and goes on where it was. So where two runs of words of a surah have
words of another place between them, the words that the text has there are tried on the same sound. In 551 results what
was misheard fits them as well or better (0 to 4.5 for each letter), and what was really said much worse (-10).
"""

from collections.abc import Sequence

from projectq_engine.listening.likelihood.fit import gained, likelihoods
from projectq_engine.listening.passes.recording import Recording, Removed
from projectq_engine.listening.words import EXPECTED, LAST_LETTER, Word, in_time
from projectq_engine.listening.writing import rows

_RUN, _RUNS_FURTHER = 3, 4
"""Words of a run, and how many runs further the second one may be. No reason is known for the numbers in this file,
unless one is given."""
_MOST, _LONGEST = 40, 40.0
"""Words that are expected between them, and seconds."""
_FEWER, _MORE, _TWO = 0.4, 2.5, 2
_FEWER_LETTERS, _MORE_LETTERS = 0.7, 1.4
"""What was misheard has about as many words, and letters, as what was said."""
_BACK, _ON, _FROM_HERE = 60, 3, 0.3
"""Words before the first run and after the second one, of which this part of the others may be: more, and he repeats
something or goes back."""
_OTHERS, _OTHERS_SHARE = 3, 0.2
"""Consonants beside the words between them. If there are more, somebody talks."""
_BESIDE = 0.2
_CONTEXT = 4
_WORSE = -0.2
"""By how much less likely the expected words may be, for each letter."""
_THERE = -2.0
"""And what they may cost at most themselves (`gained`)."""


def without_look_alikes(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    recited = recording.recited(words)
    place = {word: n for n, word in enumerate(recited)}
    runs: list[list[Word]] = []
    for word in recited:
        if runs and word.number == runs[-1][-1].number + 1:
            runs[-1].append(word)
        else:
            runs.append([word])
    runs = [run for run in runs if len(run) >= _RUN]
    gone, found = set[Word](), list[Word]()
    for n, before in enumerate(runs):
        for after in runs[n + 1 : n + 1 + _RUNS_FURTHER]:
            shown = recited[place[before[-1]] + 1 : place[after[0]]]
            if gone.intersection([before[-1], *shown, after[0]]):
                continue
            expected = _expected(before, shown, after, recording)
            if expected:
                gone |= {*shown}
                found += expected
                break
    return in_time([*(word for word in words if word not in gone), *found])


def _expected(before: list[Word], shown: list[Word], after: list[Word], recording: Recording) -> list[Word]:
    """The words of the text between these two runs, if the sound is theirs and not that of the words shown."""
    last, first = before[-1], after[0]
    words = range(last.number + 1, first.number)
    if not recording.quran.same_surah(last.number, first.number) or not 1 <= len(words) <= _MOST or not shown:
        return []
    if first.start - last.end > _LONGEST or first.start < last.end - 0.05:
        return []
    taken = [r for r in recording.removed if r.start >= last.end - 0.3 and r.end <= first.start + 0.3]
    count = len(shown) + sum(len(removed.words) for removed in taken)
    numbers = [word.number for word in shown]
    if not _FEWER * len(words) <= count <= _MORE * len(words) + _TWO or numbers == list(words):
        return []
    around = sum(last.number - _BACK <= number <= first.number + _ON for number in numbers) / len(numbers)
    if around > _FROM_HERE and sorted(numbers) != list(words):
        return []
    if not _is_as_long(words, shown, taken, (last.end, first.start), recording):
        return []
    if not _is_as_likely(words, before[-_CONTEXT:], numbers, after[:_CONTEXT], recording):
        return []
    timed = recording.laid(words, last.end + 0.02, first.start - 0.02)
    return [
        Word(number, round(start, 3), round(max(end, start + LAST_LETTER), 3), EXPECTED) for number, start, end in timed
    ]


def _is_as_long(
    words: range, shown: Sequence[Word], taken: Sequence[Removed], room: tuple[float, float], recording: Recording
) -> bool:
    """taken: words that an earlier pass took out there. Their sound is no other talk."""
    letters_of = recording.writing.letters_of
    letters = len(letters_of(word.number for word in shown)) + sum(len(letters_of(r.words)) for r in taken)
    if not _FEWER_LETTERS <= len(letters_of(words)) / max(1, letters) <= _MORE_LETTERS:
        return False
    known = [(word.start - _BESIDE, word.end + _BESIDE) for word in shown]
    known += [(removed.start - _BESIDE, removed.end + _BESIDE) for removed in taken]
    heard = recording.consonants_in(*room)
    others = sum(not any(start <= time <= end for start, end in known) for time, _ in heard)
    return others <= _OTHERS + _OTHERS_SHARE * letters


def _is_as_likely(
    words: range, before: Sequence[Word], shown: Sequence[int], after: Sequence[Word], recording: Recording
) -> bool:
    letters_of = recording.writing.letters_of
    ahead, behind = [word.number for word in before], [word.number for word in after]
    since, until = rows(before[0].start - 0.1, after[-1].end + 0.1)
    stretch = recording.beside_formulas[since:until]
    with_expected, with_shown = letters_of([*ahead, *words, *behind]), letters_of([*ahead, *shown, *behind])
    if len(stretch) < max(len(with_expected), len(with_shown)):
        return False
    expected, other = likelihoods(stretch, [with_expected, with_shown])
    if float(expected - other) / max(1, len(letters_of(words))) < _WORSE:
        return False
    if letters_of(words).tolist() == letters_of(shown).tolist():
        return True  # the sound cannot tell, and the text can
    return gained(stretch, letters_of([*ahead, *behind]), with_expected) >= _THERE
