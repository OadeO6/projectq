"""Puts in words that nobody hears, because the text needs them and the sound has room for them.

A cough, a pop or echo may hide a word from every model. A reciter leaves no word out of a verse; and if one did, there
would be no time for it. So where one to four words of a verse are missing, and the sound without a word there lasts as
long as they take at the pace of the words around, they were said. Their captions get a note.
"""

from collections.abc import Iterable, Sequence

from projectq_engine.listening.passes.holes import AROUND, SHORTEST, Filled, Hole, taken_beside, with_holes_filled
from projectq_engine.listening.passes.onward import room_beyond
from projectq_engine.listening.passes.recording import LONG_PAUSE, Recording
from projectq_engine.listening.sound.flow import Interval, of_these, seconds_of, time_after, together
from projectq_engine.listening.words import MISSING, Timed, Word, in_time

_MOST, _MOST_LETTERS = 4, 18
"""Words, and their letters. No reason is known for the numbers in this file."""
_LEAST, _MUCH, _LONGER = 0.55, 2.2, 1.5
"""The sound may be so much shorter or longer than the words take, or this many seconds longer in a hole."""
_HEARD = 0.5
"""The part of the usual pace at which the main model writes letters there. If it is more, somebody says something else.
"""
_ANOTHER, _DENIED = 2.0, -3.0
"""How much a word of another place stands out that is really there, and how little the missing ones may."""
_NEAR, _REACH = 1.0, 60.0
"""Seconds from the edge of a chain to the sound, and in which it is looked for."""
_ANCHORED = 0.05
_FOLLOWS = 3.0


def with_words_by_room(words: list[Word], recording: Recording) -> list[Word]:
    """In the holes, and then at the edges of the chains, up to the edge of the verse."""
    recited, there = in_time(recording.recited(words)), {*words}
    words = with_holes_filled(words, recording, _in_hole)
    _note((word for word in words if word not in there), recording)
    done: set[tuple[bool, Word]] = set()
    for _ in range(2):
        for at_end in (True, False):
            words = in_time(words)
            for word in recording.recited(words):
                timed = _at_edge(word, words, recited, at_end, recording) if (at_end, word) not in done else []
                if timed:
                    done.add((at_end, word))
                    new = [Word(number, round(start, 3), round(end, 3), MISSING) for number, start, end in timed]
                    _note(new, recording)
                    words = in_time([*words, *new])
    return words


def _note(words: Iterable[Word], recording: Recording) -> None:
    recording.inferred += [(word.number, word.start, word.end) for word in words]


def _in_hole(hole: Hole, words: Sequence[Word], recited: Sequence[Word], recording: Recording) -> Filled | None:
    before, after = hole.before, hole.after
    if not _is_anchored(before, recited, -1, 1) or not _is_anchored(after, recited, 1, 1):
        return None
    held = recording.held_sound.between((before.start, before.end), (after.start, after.end))
    parts = recording.free([*taken_beside(hole, words, recording), *held], before.end, after.start)
    sounds = together(parts, LONG_PAUSE)
    most = max((seconds_of(of_these(parts, [sound])) for sound in sounds), default=0.0)
    sound = next((s for s in sounds if seconds_of(of_these(parts, [s])) == most), None)
    if sound is None:
        return None
    middle = 0.5 * (before.end + after.start)
    timed = _spread(hole.missing, of_these(parts, [sound]), middle, recited, recording, _LONGER)
    if not timed or any(
        recording.stands_out([stray.number], stray.start, stray.end, _BY_MAIN) >= _ANOTHER for stray in hole.strays
    ):
        return None
    return Filled(timed, before.end) if _is_not_denied(timed, recording) else None


_BY_MAIN = 2.0
"""If the main model finds words so good, the second one is not asked."""


def _at_edge(
    word: Word, words: Sequence[Word], recited: Sequence[Word], at_end: bool, recording: Recording
) -> list[Timed]:
    quran = recording.quran
    verse = quran.numbers(quran.verse(word.number))
    missing = range(word.number + 1, verse[-1] + 1) if at_end else range(verse[0], word.number)
    room = room_beyond(word, words, at_end, _REACH, recording)
    if not missing or room is None or room[1] - room[0] < 0.2:
        return []
    if not _is_anchored(word, recited, -1 if at_end else 1, 2):
        return []
    since, until = (word.start, room[1]) if at_end else (room[0], word.end)
    if any(w.number in missing and since - AROUND <= w.start <= until + AROUND for w in words):
        return []
    parts = recording.free([(w.start, w.end) for w in words], *room)
    sounds = together(parts, LONG_PAUSE)
    sound = (sounds[0] if at_end else sounds[-1]) if sounds else None
    if sound is None or (sound[0] - room[0] if at_end else room[1] - sound[1]) > _NEAR:
        return []
    time = word.end if at_end else word.start
    timed = _spread(missing, of_these(parts, [sound]), time, recited, recording, 0.0)
    return timed if timed and _is_not_denied(timed, recording) else []


def _is_anchored(word: Word, recited: Sequence[Word], step: int, count: int) -> bool:
    """Do so many words follow it on that side, and is no other word at the same time? A lone word may be misheard, and
    then nothing is missing beside it."""
    if word not in recited:
        return False  # it was put in here
    place = recited.index(word)
    for n in range(1, count + 1):
        at = place + step * n
        if not 0 <= at < len(recited) or recited[at].number != word.number + step * n:
            return False
        apart = recited[at].start - word.end if step > 0 else recited[at].end - word.start
        if abs(apart) > _FOLLOWS:
            return False
    return not any(other is not word and other.shared_with(word) > _ANCHORED for other in recited)


def _spread(
    missing: range, parts: list[Interval], time: float, recited: Sequence[Word], recording: Recording, longer: float
) -> list[Timed]:
    """Each word has a part of the sound by its letters, if they fit. time: at which the pace counts."""
    letters = [len(recording.writing.letters(number)) for number in missing]
    count, seconds = sum(letters), seconds_of(parts)
    pace = recording.pace(recited, time) if len(missing) <= _MOST and count <= _MOST_LETTERS else None
    if pace is None:
        return []
    fit = seconds * pace / count
    if fit < _LEAST or (fit > _MUCH and not (longer and seconds <= count / pace + longer)):
        return []
    if len(recording.consonants_in(parts[0][0], parts[-1][1])) > _HEARD * pace * seconds:
        return []
    timed, passed = [], 0.0
    for number, own in zip(missing, letters, strict=True):
        start = time_after(parts, seconds * passed / count, 1e-9)
        passed += own
        timed.append((number, start, time_after(parts, seconds * passed / count, 1e-9)))
    return [] if any(end - start < SHORTEST for _, start, end in timed) else timed


def _is_not_denied(timed: Sequence[Timed], recording: Recording) -> bool:
    numbers = [number for number, _, _ in timed]
    return recording.stands_out(numbers, timed[0][1], timed[-1][2], _BY_MAIN) >= _DENIED
