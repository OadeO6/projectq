"""Goes on where a chain of words stops in the middle of what is said, and before its first word in the same way."""

from collections.abc import Callable, Sequence

from projectq_engine.listening.decoding.times import longest_held
from projectq_engine.listening.passes.hearing import Hearing
from projectq_engine.listening.passes.holes import (
    AROUND,
    KEEPS,
    SHORTEST,
    by_ear,
    sounding,
    with_holes_filled,
)
from projectq_engine.listening.passes.recording import Judge, Recording
from projectq_engine.listening.passes.runs import FASTEST, too_many_letters
from projectq_engine.listening.passes.too_early import APART, MOST_FOR_THIRD, SOON
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import MISSING, Timed, Word, in_time

_ROOM, _REACH = 1.2, 60.0
"""Seconds of sound that there must be, and in which the words are looked for. No reason is known for the numbers in
this file."""
_ENOUGH, _ENOUGH_FOR_THIRD = 5.0, 4.0
"""How much the new words must stand out: more than in a hole, because the text says less."""
_VERSES, _MOST = 2, 60
"""Verses beyond this one, and words, that are tried."""
_AS_GOOD, _AS_GOOD_BY = 0.5, 0.05
"""Words that nobody said take 2 and more from how much a run stands out. So of runs that differ by less than this, or
this part of it, the longest is right."""


def with_missing_words(words: list[Word], recording: Recording) -> list[Word]:
    """Between two words of a surah, and then beyond the words at which the text breaks off."""
    return _continued(with_holes_filled(words, recording, by_ear()), recording)


def _continued(words: list[Word], recording: Recording) -> list[Word]:
    def beyond(word: Word, words: Sequence[Word], at_end: bool, room: Interval) -> list[Word]:
        if room[1] - room[0] < _ROOM or recording.sound_in(*room) < _ROOM:
            return []
        return _beyond(word, words, at_end, room, recording)

    return with_words_beyond(words, _REACH, beyond, recording)


Beyond = Callable[[Word, Sequence[Word], bool, Interval], list[Word]]
"""Given a word at an edge, all words, whether it is the last one there or the first, and the time that is free beyond
it: what is said there."""


def with_words_beyond(words: list[Word], reach: float, beyond: Beyond, recording: Recording) -> list[Word]:
    """Asks at each word where the text breaks off, and finds the first words of a chain after its last ones. reach:
    seconds from the word."""
    done: set[tuple[bool, Word]] = set()
    for _ in range(2):  # what is found at one edge may be the edge of more
        for at_end in (True, False):
            words = in_time(words)
            places = _places(words)
            for word in recording.recited(words):
                room = None if (at_end, word) in done else _room_beyond(places[word], words, at_end, reach, recording)
                new = beyond(word, words, at_end, room) if room else []
                if new:
                    words = in_time([*words, *new])
                    places = _places(words)
                    done.add((at_end, word))
    return words


def _places(words: Sequence[Word]) -> dict[Word, int]:
    """Where each is in the list. To look for each of them there would take minutes in a recording of three hours."""
    return {word: n for n, word in enumerate(words)}


def _room_beyond(
    place: int, words: Sequence[Word], at_end: bool, reach: float, recording: Recording
) -> Interval | None:
    """The time from the word at this place to the next one, or to the one before. None if it is no edge: the text goes
    on there, or words are missing between the two, which is a hole."""
    word, n = words[place], place + (1 if at_end else -1)
    other = words[n] if 0 <= n < len(words) else None
    if other:
        further = other.number - word.number if at_end else word.number - other.number
        in_order = other.start >= word.start if at_end else other.end <= word.end
        if further == 1 or (further > 1 and in_order and recording.quran.same_surah(other.number, word.number)):
            return None
    if at_end:
        return word.end, min(other.start if other else recording.length, word.end + reach)
    return max(other.end if other else 0.0, word.start - reach), word.start


def _beyond(word: Word, words: Sequence[Word], at_end: bool, room: Interval, recording: Recording) -> list[Word]:
    runs = _runs(word, words, at_end, room, recording)
    if not runs:
        return []

    judged = recording.judge(_ENOUGH)

    main = recording.main_hearing
    placed = [_placed(word, run, at_end, room, main, judged, _ENOUGH, recording) for run in runs]
    start, end = (word.start, room[1]) if at_end else (room[0], word.end)
    if not any(placed) and recording.is_hard and end - start < MOST_FOR_THIRD:
        third = recording.third_hearing.of(start, end)
        if third:
            placed = [
                _placed(word, run, at_end, room, third, third.stands_out, _ENOUGH_FOR_THIRD, recording) for run in runs
            ]
    found = [one for one in placed if one]
    if not found:
        return []
    stands_out = max(one[0] for one in found)
    _, timed, edge = max((one for one in found if one[0] >= _nearly(stands_out)), key=lambda one: len(one[1]))
    if at_end:
        word.end = round(edge, 3)
    else:
        word.start = round(edge, 3)
    return [Word(number, round(since, 3), round(until, 3), MISSING) for number, since, until in timed]


def _nearly(stands_out: float) -> float:
    return stands_out - max(_AS_GOOD, _AS_GOOD_BY * abs(stands_out))


def _runs(word: Word, words: Sequence[Word], at_end: bool, room: Interval, recording: Recording) -> list[list[int]]:
    """The rest of the verse, and the same with one verse more and with two. Each is tried by itself, because words that
    nobody said push the others out of their places."""
    quran, letters = recording.quran, recording.writing.letters
    surah, ayah = quran.verse(word.number)
    since, until = (word.start, room[1]) if at_end else (room[0], word.end)
    there = {w.number for w in words if since - AROUND <= w.start <= until + AROUND}
    most = int(FASTEST * (room[1] - room[0]))
    found: list[list[int]] = []
    for further in range(_VERSES + 1):
        verse = surah, ayah + further if at_end else ayah - further
        if verse not in quran.start:
            break
        if at_end:
            tried = list(range(word.number + 1, min(quran.numbers(verse)[-1], word.number + _MOST) + 1))
        else:
            tried = list(range(word.number - 1, max(quran.start[verse], word.number - _MOST) - 1, -1))
        run: list[int] = []
        count = 0
        for number in tried:  # away from the word
            count += len(letters(number))
            if count > most or number in there:
                break
            run.append(number)
        run = run if at_end else run[::-1]
        if run and run not in found:
            found.append(run)
    return found


def _placed(
    word: Word,
    run: list[int],
    at_end: bool,
    room: Interval,
    hearing: Hearing,
    judged: Judge,
    enough: float,
    recording: Recording,
) -> tuple[float, list[Timed], float] | None:
    """How much the new words stand out, their times, and where the word beside them ends or begins now."""
    writing = recording.writing
    since, until = (word.start, room[1]) if at_end else (room[0], word.end)
    timed = hearing.placed([word.number, *run] if at_end else [*run, word.number], since, until)
    if not timed:
        return None
    if at_end:
        left = word.start, min(word.end, timed[1][1])
        timed = [
            (n, max(start, since), min(end, until, start + longest_held(n, writing))) for n, start, end in timed[1:]
        ]
    else:
        left = max(word.start, timed[-1][1]), word.end
        timed = [(n, max(start, since), min(end, start + longest_held(n, writing))) for n, start, end in timed[:-1]]
    if left[1] - left[0] < SHORTEST:
        return None
    timed = _unbroken(timed, at_end)
    if not timed or recording.is_silent(*timed[0 if at_end else -1][1:]):
        return None
    timed = sounding(timed, recording, at_start=not at_end, at_end=at_end)
    if (timed[0][1] - word.end if at_end else word.start - timed[-1][2]) > SOON:
        return None

    tried = []
    for count in range(1, len(timed) + 1):
        part = timed[:count] if at_end else timed[-count:]
        numbers, (start, end) = [number for number, _, _ in part], (part[0][1], part[-1][2])
        if len(writing.letters_of(numbers)) >= 2 and not too_many_letters(numbers, end - start, writing):
            tried.append((judged(numbers, start, end), part))
    if not tried:
        return None
    bar = _nearly(max(stands_out for stands_out, _ in tried))
    stands_out, part = [one for one in tried if one[0] >= bar][-1]
    if stands_out < enough or (
        hearing.stands_out([word.number], *left) < hearing.stands_out([word.number], word.start, word.end) - KEEPS
    ):
        return None
    return stands_out, part, left[1] if at_end else left[0]


def _unbroken(timed: list[Timed], at_end: bool) -> list[Timed]:
    """Up to the first word, from the one beside them, that has no room or is too far away from the one before it."""
    ordered = timed if at_end else timed[::-1]
    found: list[Timed] = []
    for one in ordered:
        apart = 0.0
        if found:
            apart = one[1] - found[-1][2] if at_end else found[-1][1] - one[2]
        if one[2] - one[1] < SHORTEST or apart > APART:
            break
        found.append(one)
    return found if at_end else found[::-1]
