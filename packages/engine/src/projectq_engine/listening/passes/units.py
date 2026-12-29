"""Completes the words of each unit of sound with what a model reads of the whole unit.

The search loses the first or the last word of a clause that is said twice: at the end of one breath and again at the
beginning of the next. The text that is read of a unit shows which words it begins and ends with. Where they are, the
main model says: the new words and the one beside them are laid over the sound together, and a word that was held over
the sound of another gives it back.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto

import numpy as np

from projectq_engine.listening.passes.recording import HEARD_BY_MAIN, UNIT_PAUSE, Recording
from projectq_engine.listening.passes.runs import FASTEST
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.texts import InText
from projectq_engine.listening.words import LAST_LETTER, READ, UNITS, Given, Word, in_time
from projectq_engine.listening.writing import ROW

_SHORTEST = 1.0
_FEWEST_LETTERS = 8
_FURTHER = 8
"""Words before and after those of the unit among which its text is looked for. No reason is known for the three."""
_LEAST_HITS = 4
_STRONG = [(8, 0.5), (12, 0.4)]
"""Hits, and the part of the text they explain, of a reading that may add words that are read badly themselves."""
_ONE_IS_ENOUGH = 12
"""Hits with which one word that the main model heard is enough to believe the reading. Otherwise there must be two."""
_READ_WELL = 0.6
_MOST_BEFORE, _MOST_AFTER = 4, 3
"""Words that are added. No reason is known for the numbers."""
_SAME = 0.45
"""Seconds from the edge of a unit within which a word is the same one, and not said again: the length of a pause that
no word goes through. (With 0.25 a word was captioned twice; with 0.35 and 0.6 nothing else changes.)"""
_OVERSHOT = 4
"""Words by which one that the reading model put in may be outside of what is read here, to be taken out again."""


def with_whole_units(words: list[Word], recording: Recording) -> list[Word]:
    quran = recording.quran
    found = list(words)
    for unit in recording.flow.units(UNIT_PAUSE):
        start, end = unit
        if end - start < _SHORTEST:
            continue
        inside = [word for word in recording.recited(found) if start - 0.05 <= word.middle <= end + 0.05]
        heard = [word for word in inside if word.by in HEARD_BY_MAIN]
        if not heard:
            continue
        text = recording.writing.letters_in(recording.readings.of_unit(unit))
        if len(text) < _FEWEST_LETTERS:
            continue
        surah = recording.surah_of(heard)
        numbers = [word.number for word in heard if quran.verse(word.number)[0] == surah]
        whole = quran.surah(numbers[0])
        around = max(whole[0], min(numbers) - _FURTHER), min(whole[-1], max(numbers) + _FURTHER)
        run = _best_run(recording.texts.runs(text, *around, _LEAST_HITS), numbers, len(text))
        if run is None:
            continue

        in_run = [word for word in heard if run[0] <= word.number <= run[-1]]
        there = {word.number for word in inside}
        first = min(in_run, key=lambda word: (word.number, word.start))
        last = min(in_run, key=lambda word: (-word.number, -word.end))
        recited = recording.recited(found)
        at_start = {w.number for w in recited if w.end > start - _SAME and w.start < start + 0.45}
        at_end = {w.number for w in recited if w.end > end - 0.45 and w.start < end + _SAME}
        before = range(max(run[0], first.number - _MOST_BEFORE), first.number)
        after = range(last.number + 1, min(run[-1], last.number + _MOST_AFTER) + 1)
        if before and not there.union(at_start).intersection(before) and quran.run(before[0], len(before)):
            found += _added(before, first, unit, found, recording)
        if after and not there.union(at_end).intersection(after) and quran.run(after[0], len(after)):
            found += _added(after, last, unit, found, recording)

        # What the reading model put in here from a longer stretch, and is not read of this unit.
        wrong = {
            word
            for word in inside
            if word.by == READ
            and word.number not in run
            and quran.verse(word.number)[0] == surah
            and run[0] - _OVERSHOT <= word.number <= run[-1] + _OVERSHOT
        }
        found = [word for word in found if word not in wrong]
    return in_time(found)


def _best_run(runs: Sequence[InText], numbers: Sequence[int], letters: int) -> range | None:
    """The words that are read, if enough of them are among those that the main model heard."""
    best, most = None, 0
    for run in runs:
        first, last = run.first, run.last
        share = run.hits / max(1, letters - 2)
        strong = any(run.hits >= hits and share >= part for hits, part in _STRONG)
        heard = {number for number in numbers if first <= number <= last}
        if len(heard) < 2 and not (heard and strong and run.hits >= _ONE_IS_ENOUGH):
            continue
        if not strong:  # it may add only words that are read well themselves
            if any(run.covered.get(number, 0) < _READ_WELL for number in range(first, min(heard))):
                first = min(heard)
            if any(run.covered.get(number, 0) < _READ_WELL for number in range(max(heard) + 1, last + 1)):
                last = max(heard)
            if first == min(heard) and last == max(heard):
                continue
        if best is None or len(heard) > most:
            best, most = range(first, last + 1), len(heard)
    return best


# Where the new words are

_NEEDED = 0.2
"""Seconds that there must be for them and the word beside them."""
_EDGE = 0.1
"""Seconds around the unit in which a letter may still be."""
_HELD = 0.6
"""Seconds to the next word that belong to the one before."""
_FEW = 4
"""Letters. Fewer are never too fast: between two or three there may be only 0.1 s."""
_STANDS_OUT = 1.5
_ONE_LETTER = 0.3
"""How likely a word of one letter must be (the names of letters that begin a surah). No other test is possible."""
_LOSES = 1.0
"""By how much less the word beside may stand out in what is left to it. (Of 123 groups of words that were read at an
edge, all were right. These tests alone would have refused 13 of them, for which `_beside` is there.)"""


@dataclass(frozen=True)
class _Placed:
    new: list[tuple[int, float, float]]
    beside: Interval
    """What is left to the word beside them."""


class _Not(Enum):
    CLEAR = auto()
    """The letters are too weak there to say."""
    POSSIBLE = auto()


def _added(new: range, beside: Word, unit: Interval, words: Sequence[Word], recording: Recording) -> list[Word]:
    """The new words, which stand before the word beside them or after it. That one may lose time to them."""
    quran = recording.quran
    start, end = unit
    at_start = new[-1] < beside.number
    same_verse = [w for w in words if w is not beside and quran.verse(w.number) == quran.verse(beside.number)]
    if at_start:
        limits = [
            w.end for w in same_verse if w.number < new[0] and w.start >= start - 0.05 and w.end <= beside.start + 0.05
        ]
        room = max([min(start, beside.start), *limits]), beside.end
    else:
        limits = [
            w.start for w in same_verse if w.number > new[-1] and w.start >= beside.end - 0.05 and w.end <= end + 0.05
        ]
        room = beside.start, min([end, *limits])
    placed: _Placed | _Not = _Not.CLEAR
    if room[1] - room[0] > _NEEDED:
        placed = _aligned(new, beside, room, at_the_edge=not limits, recording=recording)
    if placed is _Not.CLEAR and not _alone_beside(unit, at_start, words, recording):
        placed = _beside(new, beside, unit, recording) or placed
    if isinstance(placed, _Placed):
        given = Given((beside.start, beside.end), placed.beside)
        beside.gave += (given,)
        beside.start, beside.end = placed.beside
        return [Word(*timed, UNITS, given) for timed in placed.new]
    return [Word(*timed, UNITS) for timed in _cut_in_half(new, beside, unit, recording)]


def _aligned(new: range, beside: Word, room: Interval, at_the_edge: bool, recording: Recording) -> _Placed | _Not:
    """Where the letters of all of them are most likely together."""
    numbers, spots, writing = recording.beside_formulas, recording.spots, recording.writing
    at_start = new[-1] < beside.number
    all_words = [*new, beside.number] if at_start else [beside.number, *new]
    parts = [writing.letters(number) for number in all_words]
    around = _EDGE if at_the_edge else 0.0
    start, end = room[0] - (around if at_start else 0.0), room[1] + (0.0 if at_start else around)
    rows = spots.between(numbers, start, end, writing.letters_of(all_words)).rows
    if not rows:
        return _Not.POSSIBLE
    ends: list[int] = np.cumsum([len(part) for part in parts]).tolist()
    first = [rows[last - len(part)] * ROW for part, last in zip(parts, ends, strict=True)]
    last = [rows[last - 1] * ROW for last in ends]

    def until(n: int) -> float:
        """A word is held until the next one, if that comes soon."""
        soon = n + 1 < len(first) and first[n + 1] - last[n] <= _HELD
        return first[n + 1] if soon else last[n] + LAST_LETTER

    if at_start:
        placed = [(number, first[n], until(n)) for n, number in enumerate(new)]
        left = first[-1], beside.end
    else:
        placed = [(number, first[n], min(room[1], until(n))) for n, number in enumerate(new, 1)]
        left = beside.start, min(beside.end, first[1]) if beside.end > beside.start else until(0)

    letters, letters_beside = writing.letters_of(new), writing.letters(beside.number)
    if left[1] <= left[0] or any(end <= start for _, start, end in placed):
        return _Not.POSSIBLE
    if len(letters_beside) >= _FEW and len(letters_beside) / (left[1] - left[0]) > FASTEST:
        return _Not.POSSIBLE
    since, till = placed[0][1], placed[-1][2]
    if len(letters) >= _FEW and len(letters) / (till - since) > FASTEST:
        return _Not.POSSIBLE
    if len(letters) == 1:
        row = round(since / ROW)
        if float(np.exp(numbers[max(0, row - 1) : row + 2, letters[0]].max())) < _ONE_LETTER:
            return _Not.CLEAR
    elif spots.between(numbers, since, till, letters).stands_out < _STANDS_OUT:
        return _Not.CLEAR
    now = spots.between(numbers, *left, letters_beside, 20).stands_out
    if now < spots.between(numbers, beside.start, beside.end, letters_beside, 20).stands_out - _LOSES:
        return _Not.POSSIBLE
    return _Placed(placed, left)


_A_WORD, _LEAST_TIME = 0.6, 0.12
"""Seconds for a word that nobody hears, at most and at least."""
_TAKEN = 0.45
"""The part of its time that the word beside may lose for that, if it keeps 0.15 s."""


def _beside(new: range, beside: Word, unit: Interval, recording: Recording) -> _Placed | None:
    """Side by side between the edge of the unit and the word beside them. In noise and echo the letters are too weak to
    say where the words are, though they were read."""
    start, end = unit
    at_start = new[-1] < beside.number
    room = beside.start - start if at_start else end - beside.end
    needed, taken = _LEAST_TIME * len(new), 0.0
    if room < needed:
        taken = min(_TAKEN * beside.length, needed - room + 0.05)
        if beside.length - taken < 0.15:
            taken = 0.0
        room += taken
    letters = len(recording.writing.letters_of(new))
    if room < needed or (letters >= _FEW and letters / room > FASTEST):
        return None
    length = min(_A_WORD, max(0.12, room / len(new)))
    if at_start:
        left = beside.start + taken, beside.end
        return _Placed(_before(new, left[0], length, start), left)
    left = beside.start, beside.end - taken
    return _Placed(_after(new, left[1], length, end), left)


_TOUCHES = 0.15
"""Seconds from the beginning or the end of the recording."""


def _cut_in_half(new: range, beside: Word, unit: Interval, recording: Recording) -> list[tuple[int, float, float]]:
    """One word at the very beginning or end of a recording that cuts it in half. Too little of it is left for the main
    model, so the reading is the only witness."""
    start, end = unit
    at_start = new[-1] < beside.number
    room = beside.start - start if at_start else end - beside.end
    touches = start <= _TOUCHES if at_start else end >= recording.length - _TOUCHES
    if not touches or len(new) > 1 or room < _LEAST_TIME:
        return []
    length = min(_A_WORD, max(_LEAST_TIME, room))
    return _before(new, beside.start, length, start) if at_start else _after(new, beside.end, length, end)


def _before(new: range, end: float, length: float, earliest: float) -> list[tuple[int, float, float]]:
    found = []
    for number in reversed(new):
        start = max(earliest, end - length)
        found.append((number, start, end))
        end = start
    return found[::-1]


def _after(new: range, start: float, length: float, latest: float) -> list[tuple[int, float, float]]:
    found = []
    for number in new:
        end = min(latest, start + length)
        found.append((number, start, end))
        start = end
    return found


def _alone_beside(unit: Interval, at_start: bool, words: Sequence[Word], recording: Recording) -> bool:
    """Is there a short unit without a word next to this one? Then the words are there, and `with_words_alone` finds
    them."""
    units = recording.flow.units(UNIT_PAUSE)
    n = units.index(unit) + (-1 if at_start else 1)
    if not 0 <= n < len(units):
        return False
    start, end = units[n]
    apart = unit[0] - end if at_start else start - unit[1]
    if apart > 1.2 or not 0.4 <= end - start <= 2.0:
        return False
    return not any(word.start < end - 0.1 and word.end > start + 0.1 for word in words)
