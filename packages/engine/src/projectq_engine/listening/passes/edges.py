"""Completes passages at their edges, where a word is often held and its letters are weak.

What is missing between two passages of one surah was recited, if there is sound for it (`_between`). Beyond the last
word of a passage, and before its first one, a few words more are looked for (`_beyond`).
"""

from collections.abc import Sequence

from projectq_engine.listening.passes.recording import HEARD_BY_MAIN, UNIT_PAUSE, Recording
from projectq_engine.listening.passes.runs import LAST_LETTER, Bar, Match
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import EDGES, READ, Passage, Word, as_passages, in_time

_MOST_MISSING, _FURTHEST = 6, 8.0
"""Words and seconds between two passages. No reason is known for the numbers."""
_ROOM, _SOUND = 0.15, 0.12
"""Seconds for each missing word between the passages, and of sound in it."""
_BAR = Bar(likely=-5.5, stands_out=1.0)
"""Low, because the text speaks for them."""
_ONLY_BY_TEXT, _READ = 3, 0.25
"""From three words on, that nobody hears, one of the two models that write words must write a quarter of their letters.
(Four words once stood in the held vowel and the noise at the end of 7:31, which the reciter had cut short.)"""

_MOST_BEYOND, _REACH, _LEAST_ROOM = 4, 4.5, 0.5
"""Words, and seconds in which they are looked for. No reason is known for the numbers."""
_LIKELY, _PLAIN, _SAID_AGAIN = -3.5, 2.5, 1.8
"""What words beyond an edge must reach. It is less for those that the neighbouring passage has too: a clause that is
said twice has the same words at both edges."""


def with_edges_complete(words: list[Word], recording: Recording) -> list[Word]:
    quran = recording.quran
    passages = as_passages(words, quran)
    found = list(words)
    joined_to_next = set()
    for n, (passage, following) in enumerate(zip(passages, passages[1:], strict=False)):
        between = _between(passage.words[-1], following.words[0], recording)
        if between:
            found += between
            joined_to_next.add(n)
    for n, passage in enumerate(passages):
        first, last = passage.words[0], passage.words[-1]
        if quran.is_formula(first.number):
            continue
        earlier = passages[n - 1] if n else None
        later = passages[n + 1] if n + 1 < len(passages) else None
        if n not in joined_to_next and last.by in HEARD_BY_MAIN:
            found += _after(last, later, recording)
        if n - 1 not in joined_to_next and first.by in HEARD_BY_MAIN:
            found += _before(first, earlier, recording)
    return in_time(found)


# Between two passages


def _between(last: Word, first: Word, recording: Recording) -> list[Word]:
    quran, flow = recording.quran, recording.flow
    if quran.is_formula(last.number) or quran.is_formula(first.number):
        return []
    if not quran.same_surah(last.number, first.number):
        return []
    if {last.by, first.by} & {READ, EDGES}:
        return []  # what was put in is no ground to build on
    count = first.number - last.number - 1
    start, end = last.end + 0.02, first.start - 0.02
    if not 1 <= count <= _MOST_MISSING or not _ROOM * count <= end - start <= _FURTHEST:
        return []
    missing = range(last.number + 1, first.number)
    sound = [(max(a, start), min(b, end)) for a, b in flow.units(0.12) if min(b, end) > max(a, start)]
    if sum(b - a for a, b in sound) < _SOUND * count:
        return []
    begun = (0, 2, 3) if len(recording.writing.letters(missing[0])) >= 5 else (0,)
    runs = [(missing, letters) for letters in begun]
    match = recording.runs.best(recording.beside_formulas, start, end, runs, _BAR)
    if match:
        return _words(match, (start, end))
    if count >= _ONLY_BY_TEXT:
        everything = range(last.number, first.number + 1)
        if max(recording.readings.beyond_others(everything, missing, last.start, first.end)) < _READ:
            return []
    return _spread(missing, [(a, b) for a, b in sound if b - a > 0.05])


def _spread(words: range, sound: Sequence[Interval]) -> list[Word]:
    """Nobody hears where they are: each gets as much of the sound."""
    each = sum(b - a for a, b in sound) / len(words)

    def at(seconds: float) -> float:
        """The time at which so much of the sound has passed."""
        passed = 0.0
        for a, b in sound:
            if seconds <= passed + (b - a):
                return a + (seconds - passed)
            passed += b - a
        return sound[-1][1]

    times = [(number, at(n * each), at((n + 1) * each)) for n, number in enumerate(words)]
    return [Word(number, start, max(end, start + LAST_LETTER), EDGES) for number, start, end in times]


# Beyond the edges of a passage


def _after(last: Word, later: Passage | None, recording: Recording) -> list[Word]:
    start = last.end + 0.05
    end = start + _REACH
    pause = recording.flow.pause_after(last.end - 0.05, UNIT_PAUSE)
    if pause:
        end = min(end, pause.start)
    if later:
        end = min(end, later.start - 0.1)
    said_again = range(0)
    if later and later.words[0].number <= last.number < later.words[-1].number:
        if not recording.quran.is_formula(later.words[0].number):
            said_again = range(last.number + 1, later.words[-1].number + 1)
    runs = [recording.quran.run(last.number + 1, count) for count in range(1, _MOST_BEYOND + 1)]
    match = _beyond((start, end), runs, {*said_again}, recording)
    return _words(match, (start, end + 0.1)) if match else []


def _before(first: Word, earlier: Passage | None, recording: Recording) -> list[Word]:
    pause = recording.flow.pause_before(first.start + 0.05, UNIT_PAUSE)
    start = max(pause.end if pause else 0.0, first.start - _REACH, earlier.end + 0.1 if earlier else 0.0)
    end = first.start + 0.05
    said_before = {word.number for word in earlier.words} if earlier else set()
    runs = [recording.quran.run(first.number - count, count) for count in range(1, _MOST_BEYOND + 1)]
    match = _beyond((start, end), runs, said_before, recording)
    return _words(match, (start, end)) if match else []


def _beyond(room: Interval, runs: Sequence[range | None], said_twice: set[int], recording: Recording) -> Match | None:
    best = None
    for run in runs if room[1] - room[0] >= _LEAST_ROOM else ():
        if run is None:
            break
        bar = Bar(_LIKELY, _SAID_AGAIN if said_twice.issuperset(run) else _PLAIN)
        match = recording.runs.best(recording.beside_formulas, *room, [(run, 0)], bar)
        if match and (best is None or match.stands_out > best.stands_out):
            best = match
    return best


def _words(match: Match, room: Interval) -> list[Word]:
    """No earlier and no later than there is room for them."""
    times = [(number, max(start, room[0]), min(end, room[1])) for number, start, end in match.times()]
    return [Word(number, start, max(end, start + LAST_LETTER), EDGES) for number, start, end in times]
