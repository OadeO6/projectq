"""Looks for words in every stretch of sound that has none: a repetition, a new beginning after a breath, or words that
the search lost.

The words around say where to look in the Quran. Of the repetitions that the makers of 34 videos show, 16 in all, the
search alone finds one, and with this pass six.
"""

from projectq_engine.listening.passes.recording import UNIT_PAUSE, Recording, first_after, last_before
from projectq_engine.listening.passes.runs import LAST_LETTER, Bar, Match
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import GAPS, SEARCH, Word, as_passages, in_time

_AROUND = 0.12
"""Seconds on both sides of a word that are its own."""
_SHORTEST = 0.5
_MOST_FOUND = 4
"""Stretches in which words are found, for a whole recording however long it is (docs/engine.md)."""
_BACK, _ON = 8, 7
"""The words that a run may begin with: from 7 before the last word to the one after it, and the 8 before the next one.
No reason is known for the numbers."""
_BAR = Bar(likely=-2.8, stands_out=3.5)
"""Of 926 stretches in which it was known what is said, the best run over this bar began with the right word in 94 of
100, and in 2 of 100 earlier."""
_DIP = 0.12
"""Seconds. Where nothing is found in a stretch, it is tried between such dips, the longest part first."""
_HELD_BEGINNING = 1.3
"""Seconds of sound after a pause that belong to the first word, before its first letter."""


def with_words_in_gaps(words: list[Word], recording: Recording) -> list[Word]:
    quran, flow = recording.quran, recording.flow
    # From here on it is forgotten what the pass before put in, as in engine1-fork.
    for passage in as_passages(words, quran):
        for word in passage.words:
            word.by = passage.formula or SEARCH
    words = in_time(words)
    for _ in range(_MOST_FOUND):
        for stretch in recording.without_word(words, _AROUND, _AROUND, _SHORTEST):
            before, after = last_before(words, stretch[0] + 0.5), first_after(words, stretch[1] - 0.5)
            starts: set[int] = set()
            near = []
            if before and not quran.is_formula(before.number):
                starts |= {*range(before.number - _ON, before.number + 2)}
                near.append(before.number + 1)
            if after and not quran.is_formula(after.number):
                starts |= {*range(after.number - _BACK, after.number)}
                near.append(after.number - 1)
            found = _found(stretch, starts, near, recording) if starts else None
            if not found:
                continue
            match, (start, end) = found
            times = [(number, max(s, start - 0.1), min(e, end + 0.1)) for number, s, e in match.times()]
            after_pause = flow.pause_at(start - 0.05) or any(
                abs(pause.end - start) < 0.15 for pause in flow.pauses if pause.length >= UNIT_PAUSE
            )
            if after_pause and times[0][1] - start <= _HELD_BEGINNING:
                times[0] = times[0][0], start, times[0][2]
            words = in_time([*words, *(Word(n, s, max(e, s + LAST_LETTER), GAPS) for n, s, e in times)])
            break
        else:
            break
    return words


def _found(stretch: Interval, starts: set[int], near: list[int], recording: Recording) -> tuple[Match, Interval] | None:
    """The best run, and where in the stretch it is."""
    start, end = stretch
    runs, numbers = recording.runs, recording.beside_formulas
    candidates = runs.beginning(starts)
    match = runs.best(numbers, start - 0.1, end + 0.1, candidates, _BAR, near)
    if match:
        return match, stretch
    edges = [start, *(edge for p in recording.flow.pauses_in(start, end, _DIP) for edge in (p.start, p.end)), end]
    parts = [(a, b) for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a >= _SHORTEST]
    for part in sorted(parts, key=lambda part: part[0] - part[1]):
        if part[1] - part[0] < (end - start) - 0.05:
            match = runs.best(numbers, part[0] - 0.05, part[1] + 0.1, candidates, _BAR, near)
            if match:
                return match, part
    return None
