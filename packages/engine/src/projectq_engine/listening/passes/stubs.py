"""Gives a word its own sound, when the search left it hardly any.

The search puts a word where its last letters are. Of a sung word a few hundredths of a second are left then, and the
rest of its sound is explained by nothing, or a stub stands in a pause where nothing sounds at all.
"""

from collections.abc import Iterable, Sequence

from projectq_engine.listening.likelihood.spots import spotted
from projectq_engine.listening.passes.overlaps import SHORTEST
from projectq_engine.listening.passes.recording import BREATH, UNIT_PAUSE, Recording
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import LAST_LETTER, Passage, Word, in_time, times
from projectq_engine.listening.writing import rows

_FEWEST_LETTERS = 4
_A_LETTER = 0.6 * 0.07
"""Seconds. A word with less for each letter is a stub: 0.07 s is the fastest that anybody recites."""


def with_own_sound(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    recited = recording.recited(words)
    gone = {word for n, word in enumerate(recited) if _is_no_word(n, recited, recording)}
    words = [word for word in words if word not in gone]
    recited = recording.recited(words)
    for n, word in enumerate(recited):
        if _is_stub(word, recording):
            _reach_on(word, recited[n + 1] if n + 1 < len(recited) else None, recording)
    _reach_back(in_time(recited), recording)
    return in_time(words)


def _is_stub(word: Word, recording: Recording) -> bool:
    letters = len(recording.writing.letters(word.number))
    return letters >= _FEWEST_LETTERS and word.length < _A_LETTER * letters


_NEXT_TO, _BEFORE_ITSELF = 1.5, 0.5
"""Seconds to a neighbour of the text, and to the same word."""
_SHORT_LETTER = 0.05
"""Seconds for a letter of a word of two or three."""


def _is_no_word(n: int, recited: Sequence[Word], recording: Recording) -> bool:
    """A stub that no word of the text stands beside, or that is right before the same word, which it announces."""
    word = recited[n]
    before = recited[n - 1] if n else None
    after = recited[n + 1] if n + 1 < len(recited) else None
    letters = len(recording.writing.letters(word.number))
    same_follows = after is not None and after.number == word.number
    if 2 <= letters < _FEWEST_LETTERS:
        return bool(
            after
            and same_follows
            and word.length < _SHORT_LETTER * letters
            and after.start - word.end < _NEXT_TO
            and after.length >= 2 * word.length
        )
    if not _is_stub(word, recording):
        return False
    goes_on = before is not None and before.number == word.number - 1 and word.start - before.end <= _NEXT_TO
    leads = after is not None and after.number == word.number + 1 and after.start - word.end <= _NEXT_TO
    return not (goes_on or leads) or bool(after and same_follows and after.start - word.end < _BEFORE_ITSELF)


def without_lone_stubs(passages: Iterable[Passage], recording: Recording) -> list[Passage]:
    """At the end of a round, a stub that is a passage by itself is not shown."""
    return [
        passage
        for passage in passages
        if passage.formula
        or len(passage.words) > 1
        or not (passage.words[0].length < SHORTEST or _is_stub(passage.words[0], recording))
    ]


# Its sound is after it

_REACH = 0.8
_HELD = 0.25
"""Seconds that a word must win."""


def _reach_on(word: Word, after: Word | None, recording: Recording) -> None:
    """On to the end of the unit of sound that it stands in, or of the next one if it stands in a pause, but not into
    the next word."""
    until = after.start if after else recording.length
    if after and after.number != word.number + 1 and until - word.end < _REACH:
        return  # he goes somewhere else: the sound between may be that of words that are missing
    unit = recording.unit_of(word.start, word.end, 0.02)
    start, held_from = word.start, word.end
    if unit is None:
        unit = next(
            (
                (a, b)
                for a, b in recording.flow.units(UNIT_PAUSE)
                if -0.05 <= a - word.end <= _REACH and a < until - 0.2
            ),
            None,
        )
        if unit is None:
            return
        start = held_from = unit[0]
    end = min(unit[1], until - 0.05)
    if end - max(held_from, start) >= _HELD and end > word.end + 0.05:
        word.start, word.end = start, end


# Its sound is before it

_USUAL = 6.0
"""Letters in a second: half of all words have 5.6 or less."""
_SMALLEST = 0.15


def _reach_back(recited: Sequence[Word], recording: Recording) -> None:
    """The stubs that are left stand right before another word or a pause. Several in a row share the sound between them
    and the word before, if they go on from it."""
    n = 0
    while n < len(recited):
        if not _is_stub(recited[n], recording):
            n += 1
            continue
        end = n + 1
        while (
            end < len(recited)
            and _is_stub(recited[end], recording)
            and recited[end].number == recited[end - 1].number + 1
        ):
            end += 1
        if n and recited[n].number == recited[n - 1].number + 1:
            after = recited[end] if end < len(recited) else None
            if not _share_by_letters(recited[n - 1], recited[n:end], after, recording):
                _share_by_pace(recited[n - 1], recited[n:end], recording)
        n = end


def _share_by_letters(before: Word, stubs: Sequence[Word], after: Word | None, recording: Recording) -> bool:
    """The word before and the stubs are laid over their sound together, so that the word before gives back what it was
    held over."""
    start = before.start - 0.05
    end = after.start - 0.04 if after else min(recording.length, stubs[-1].end + 0.5)
    if recording.flow.pauses_in(start + 0.3, stubs[0].start, UNIT_PAUSE) or end - start <= 0.5:
        return False
    chain = [before, *stubs]
    counts = [len(recording.writing.letters(word.number)) for word in chain]
    first, stop = rows(start, end)
    stretch = recording.beside_formulas[first:stop]
    if len(stretch) < sum(counts) + 2:
        return False
    _, found = spotted(stretch, recording.writing.letters_of(word.number for word in chain))
    placed = [
        (since, until) for _, since, until in times([w.number for w in chain], counts, [first + r for r in found])
    ]
    placed[-1] = placed[-1][0], max(placed[-1][1], stubs[-1].end)
    if (
        abs(placed[0][0] - before.start) > 0.35
        or any(until - since < 0.04 * count for (since, until), count in zip(placed, counts, strict=True))
        or any(one[1] > other[0] + 0.07 for one, other in zip(placed, placed[1:], strict=False))
        or (after and placed[-1][1] > after.start + 0.02)
    ):
        return False
    for word, (since, until) in zip(stubs, placed[1:], strict=True):
        word.start, word.end = since, max(until, since + LAST_LETTER)
    if placed[0][1] < before.end:
        before.end = min(before.end, max(placed[0][1], before.start + LAST_LETTER))
    return True


def _share_by_pace(before: Word, stubs: Sequence[Word], recording: Recording) -> None:
    """Each takes what a word of its length has at the usual pace, from the last one back."""
    since = max([before.end, *(pause.end for pause in recording.flow.pauses_in(before.end, stubs[0].start, BREATH))])
    until = stubs[-1].end
    taken: list[tuple[Word, Interval]] = []
    for word in reversed(stubs):
        wanted = len(recording.writing.letters(word.number)) / _USUAL
        start = max(since + 0.02, until - wanted)
        if until - start < max(0.5 * wanted, _SMALLEST) or not recording.unit_of(start, until):
            break
        taken.append((word, (start, until)))
        until = start - 0.02
    for word, (start, end) in taken:
        word.start, word.end = start, end
