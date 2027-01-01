"""Puts back words that a neighbour was laid over.

When somebody recites fast, the search may prefer to hold one word over the sound of several whose letters the main
model heard a little wrong. Then three to twelve words are missing, and there is no time for them between the two words
beside the gap. So the sound of these two is asked whether it holds the others too. The text alone is no reason here.
"""

from projectq_engine.listening.likelihood.fit import gained
from projectq_engine.listening.likelihood.spots import spotted
from projectq_engine.listening.passes.recording import WRITTEN, Recording
from projectq_engine.listening.words import EDGES, LAST_LETTER, Word, in_time, times
from projectq_engine.listening.writing import rows

_FEWEST, _MOST, _APART = 3, 12, 6.0
"""Words, and seconds between the two beside the gap. No reason is known for the numbers."""
_COSTS, _STANDS_OUT = -2.0, 5.0
"""What the words may cost for each letter, and by how much they must stand out. In 54 such gaps the words that were
said cost at most 0.7 and stood out by 6.5 or more. Where the reciter had leapt, they cost 8 and stood out by 1.6 at
most."""
_NEAR, _AROUND = 8.0, 0.1


def with_swallowed_words(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    n = 0
    while n + 1 < len(words):
        end = n + 1
        # Words that were read, and put behind the held one, have no time of their own: they are placed again.
        while (
            end + 1 < len(words)
            and words[end].by in WRITTEN
            and words[end].number == words[end - 1].number + 1
            and words[end + 1].number > words[end].number
        ):
            end += 1
        new = _between(words, n, end, recording)
        if new:
            words[n + 1 : end] = new
            n += len(new)
        n += 1
    return in_time(words)


def _between(words: list[Word], first: int, last: int, recording: Recording) -> list[Word]:
    quran, writing = recording.quran, recording.writing
    before, after = words[first], words[last]
    missing = range(before.number + 1, after.number)
    if not _FEWEST <= len(missing) <= _MOST or after.start - before.end > _APART:
        return []
    if quran.is_formula(before.number) or not quran.same_surah(before.number, after.number):
        return []
    middle = 0.5 * (before.start + after.end)
    placed_again = words[first + 1 : last]
    if {*missing} <= {w.number for w in words if abs(w.middle - middle) <= _NEAR and w not in placed_again}:
        return []  # they are there, in another order or said twice

    since, until = rows(before.start - _AROUND, after.end + _AROUND)
    stretch = recording.beside_formulas[since:until]
    everything = [before.number, *missing, after.number]
    beside, inside = (writing.letters(before.number), writing.letters(after.number)), writing.letters_of(missing)
    letters = writing.letters_of(everything)
    if len(stretch) < len(letters) or len(inside) < 3:
        return []
    if gained(stretch, writing.letters_of([before.number, after.number]), letters) < _COSTS:
        return []
    if recording.fit.between(stretch, *beside, inside) < _STANDS_OUT:
        return []
    _, found = spotted(stretch, letters)
    if not found:
        return []
    timed = times(everything, [len(writing.letters(n)) for n in everything], [since + row for row in found])
    before.end = max(before.start + LAST_LETTER, min(before.end, timed[0][2]))
    now, new = before.end, []
    for number, start, end in timed[1:-1]:
        start = max(start, now)
        now = max(end, start + LAST_LETTER)
        new.append(Word(number, start, now, EDGES))
    after.start = min(max(after.start, now, timed[-1][1]), after.end - LAST_LETTER)
    return new
