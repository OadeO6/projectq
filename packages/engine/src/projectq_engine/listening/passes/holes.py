"""Puts back words that are missing between two words of a surah, where the sound has them.

Nobody leaves out words in the middle of a verse. So where they are missing, an earlier pass took them out, or the
search heard only a part of one, or took them for words of another verse. They need less evidence than words that
nothing speaks for.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum, auto

from projectq_engine.listening.decoding.times import longest_held
from projectq_engine.listening.likelihood.evidence import LESS_SURE
from projectq_engine.listening.passes.hearing import Hearing
from projectq_engine.listening.passes.recording import LONG_PAUSE, Recording
from projectq_engine.listening.passes.runs import FASTEST
from projectq_engine.listening.passes.too_early import MOST_FOR_THIRD
from projectq_engine.listening.sound.flow import Interval, of_these, seconds_of, together
from projectq_engine.listening.words import MISSING, Timed, Word, in_time

_MOST_MISSING, _MOST_STRAYS = 40, 2
"""Words. No reason is known for the numbers in this file."""
AROUND, SHORTEST = 0.05, 0.08
_FEW = 4
"""Letters. Fewer are never too fast."""
ENOUGH = 2.0
"""How much the missing words must stand out."""
KEEPS = 1.0
"""By how much less the word beside may stand out in the time that is left to it."""
_STRAY = 1.0
"""And by how much more a word of another place may stand out that is there now."""


@dataclass(frozen=True)
class Hole:
    before: Word
    missing: range
    after: Word
    strays: list[Word]
    """Words of other places that stand between the two."""


@dataclass(frozen=True)
class Filled:
    timed: list[Timed]
    until: float
    """When the word before them ends now."""


Fill = Callable[[Hole, Sequence[Word], Sequence[Word], Recording], Filled | None]
"""Given a hole, all words, and those that are recited: what is in it."""


def with_holes_filled(words: list[Word], recording: Recording, fill: Fill) -> list[Word]:
    words = in_time(words)
    recited = recording.recited(words)
    gone, found = set[Word](), list[Word]()
    for n, before in enumerate(recited[:-1]):
        if before in gone:
            continue
        for count in range(min(_MOST_STRAYS + 1, len(recited) - n - 1)):
            hole = _hole(before, recited[n + 1 : n + 1 + count], recited[n + 1 + count], recording)
            filled = fill(hole, words, recited, recording) if hole else None
            if hole and filled:
                before.end = round(filled.until, 3)
                found += [Word(m, round(start, 3), round(end, 3), MISSING) for m, start, end in filled.timed]
                gone |= {*hole.strays}
                break
    return in_time([*(word for word in words if word not in gone), *found])


def _hole(before: Word, strays: list[Word], after: Word, recording: Recording) -> Hole | None:
    missing = range(before.number + 1, after.number)
    if not recording.quran.same_surah(before.number, after.number) or not 1 <= len(missing) <= _MOST_MISSING:
        return None
    if after.start < before.start or any(
        word.number in missing or word.start < before.start or word.end > after.end for word in strays
    ):
        return None
    return Hole(before, missing, after, strays)


# By what the models hear


class _Not(Enum):
    HERE = auto()
    """Another word is there, or the one before needs its time."""
    SOUNDING = auto()
    """They would be in a pause."""
    CLEAR = auto()


def by_ear() -> Fill:
    """All three models. The third one is asked once for each word before a hole."""
    asked: dict[Word, Hearing | None] = {}

    def fill(hole: Hole, words: Sequence[Word], recited: Sequence[Word], recording: Recording) -> Filled | None:
        main, before = recording.main_hearing, hole.before

        def by_both(numbers: Sequence[int], start: float, end: float) -> float:
            return recording.stands_out(numbers, start, end, ENOUGH)

        found = _heard(hole, main, by_both, recording)
        if isinstance(found, Filled) or found is _Not.HERE:
            return found if isinstance(found, Filled) else None
        in_parts = _in_parts(hole, words, recited, recording)
        if in_parts:
            timed, stands_out = in_parts
            if not any(by_both([s.number], s.start, s.end) > stands_out + _STRAY for s in hole.strays):
                return Filled(timed, before.end)
        # Where the main model is deaf it squeezes the words too, so this holds for what it finds too fast as well.
        last = recited[min(recited.index(before) + 1 + _MOST_STRAYS, len(recited) - 1)]
        if found is _Not.SOUNDING or last.end - before.start >= MOST_FOR_THIRD:
            return None
        if before not in asked:
            asked[before] = recording.third_hearing.of(before.start - AROUND, last.end + AROUND)
        third = asked[before]
        found = _heard(hole, third, third.stands_out, recording) if third else _Not.CLEAR
        return found if isinstance(found, Filled) else None

    return fill


def _heard(
    hole: Hole, hearing: Hearing, judged: Callable[[Sequence[int], float, float], float], recording: Recording
) -> Filled | _Not:
    """Together with the words on both sides. The one before gives back the time that its own letters do not need."""
    before, after, writing = hole.before, hole.after, recording.writing
    everything = [before.number, *hole.missing, after.number]
    timed = [
        (number, start, min(end, after.start, start + longest_held(number, writing)))
        for number, start, end in hearing.placed(everything, before.start - AROUND, after.end + AROUND)[1:-1]
    ]
    if not timed or any(end - start < SHORTEST for _, start, end in timed):
        return _Not.CLEAR
    timed = sounding(timed, recording)
    if not timed:
        return _Not.SOUNDING
    numbers, (start, end) = [number for number, _, _ in timed], (timed[0][1], timed[-1][2])
    if too_fast(numbers, end - start, recording):
        return _Not.CLEAR
    until = min(before.end, start)
    if until - before.start < SHORTEST or (
        until < before.end - 1e-6
        and hearing.stands_out([before.number], before.start, until)
        < hearing.stands_out([before.number], before.start, before.end) - KEEPS
    ):
        return _Not.HERE
    stands_out = judged(numbers, start, end)
    if stands_out < ENOUGH:
        return _Not.CLEAR
    if any(judged([stray.number], stray.start, stray.end) > stands_out + _STRAY for stray in hole.strays):
        return _Not.HERE
    return Filled(timed, until)


def _in_parts(
    hole: Hole, words: Sequence[Word], recited: Sequence[Word], recording: Recording
) -> tuple[list[Timed], float] | None:
    """In the sound that no word explains, and nowhere else: a pause, or the held end of a word, may be in the hole
    too. Each part of it is tried by itself, and then all of them."""
    before, after = hole.before, hole.after
    parts = recording.free(taken_beside(hole, words, recording), before.end, after.start)
    sounds = together(parts, LONG_PAUSE)
    best: tuple[list[Timed], float] | None = None
    for tried in [*([sound] for sound in sounds), *([sounds] if len(sounds) > 1 else [])]:
        inside: list[Interval] = of_these(parts, tried)
        if too_fast(hole.missing, max(seconds_of(inside), 1e-3), recording):
            continue
        stands_out, timed = recording.main_hearing.in_parts(hole.missing, inside, AROUND)
        if not timed:
            continue
        if stands_out < ENOUGH:
            by_second, other = recording.second_hearing.in_parts(hole.missing, inside, AROUND)
            if other and by_second - LESS_SURE > stands_out:
                stands_out, timed = by_second - LESS_SURE, other
        timed = [(n, start, min(end, start + longest_held(n, recording.writing))) for n, start, end in timed]
        too_short = any(end - start < SHORTEST for _, start, end in timed)
        if too_short or timed[0][1] < before.end - 1e-6 or timed[-1][2] > after.start + 1e-6:
            continue
        if stands_out >= ENOUGH and (best is None or stands_out > best[1]):
            best = timed, stands_out
    return best


def taken_beside(hole: Hole, words: Sequence[Word], recording: Recording) -> list[Interval]:
    """When there are words that nothing may be laid over. Strays go when something is found in the hole."""
    return [(w.start, w.end) for w in words if w not in hole.strays and recording.owns_its_sound(w)]


def too_fast(numbers: Sequence[int], seconds: float, recording: Recording) -> bool:
    letters = len(recording.writing.letters_of(numbers))
    return letters >= _FEW and letters / seconds > FASTEST


def sounding(timed: list[Timed], recording: Recording, at_start: bool = True, at_end: bool = True) -> list[Timed]:
    """Without the words at the ends of a run that would be in a pause."""
    first, last = 0, len(timed)
    while at_end and last > first and recording.is_silent(*timed[last - 1][1:]):
        last -= 1
    while at_start and first < last and recording.is_silent(*timed[first][1:]):
        first += 1
    return timed[first:last]
