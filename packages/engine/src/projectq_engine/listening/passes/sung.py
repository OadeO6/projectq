"""Finds words in a long sung stretch.

Its letters are so weak that no run reaches the bar of `gaps`, though the right words stand far above others from the
Quran. So here only that counts (`Fit`), over the whole stretch; and only words are tried that go on from those before
it, lead to those after it, or say the beginning of those after it once before.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from projectq_engine.listening.decoding.plausible import too_fast
from projectq_engine.listening.likelihood.evidence import LESS_SURE
from projectq_engine.listening.models import ROW, Numbers
from projectq_engine.listening.passes.recording import Recording, first_after, last_before
from projectq_engine.listening.passes.runs import FASTEST, SLOWEST, Bar, inside_or_a_letter, most_letters
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import SUNG, Word
from projectq_engine.listening.writing import rows

Kind = Literal["goes on", "leads", "repeats"]
_ENOUGH: dict[Kind, float] = {"goes on": 5.0, "leads": 5.0, "repeats": 6.5}
"""How much words must stand out. The right ones are 5 to 8 above others. A repetition has less that speaks for it."""

_SHORTEST = 1.5
_BACK, _BACK_FROM_NEXT, _ON_FROM_NEXT = 7, 8, 2
_MOST_WORDS = 8
"""No reason is known for the numbers up to here."""
_PART, _PART_STEP = 1.2, 0.5
"""Seconds. Words may fill only the beginning of a stretch or its end: parts of 1.2, 1.7, 2.2 s ... are tried, if the
whole stretch holds something."""
_SOMETHING = 2.5
_NEAR = 3.0
"""Seconds from the words around, for words that only the second model hears: 19 s after a word nothing goes on from
it."""
_STAYS, _ONE_MORE, _MOST_MORE = 1.0, 3.0, 2
"""How much better a word at the edge must go on than others would (`Fit.of_more`), to stay, and to be added; and how
many are added. Whether one or two words are sung is not seen in the fit of all together (57:18 has two that sound
nearly the same)."""
_FEWEST_LETTERS = 6
_ANY = Bar(likely=-99, stands_out=-99, stricter=False)


@dataclass(frozen=True)
class _Sung:
    words: range
    kind: Kind
    part: Interval
    stands_out: float
    by_second: bool
    """The second model hears it better."""

    @property
    def worth(self) -> tuple[bool, float]:
        return self.stands_out >= _ENOUGH[self.kind], self.stands_out


def with_sung_words(words: list[Word], recording: Recording) -> list[Word]:
    return recording.filled(words, _SHORTEST, _words_in)


def _words_in(stretch: Interval, words: Sequence[Word], recording: Recording) -> list[Word]:
    recited = recording.recited(words)
    before, after = last_before(recited, stretch[0] + 0.5), first_after(recited, stretch[1] - 0.5)
    candidates = _candidates(before, after, recording)
    best = _best([stretch], candidates, before, after, recording)
    start, end = stretch
    if best and end - start >= _PART + 0.6 and best.most >= _SOMETHING:
        count = int((end - start - _PART) / _PART_STEP) + 1
        ends = [start + _PART + _PART_STEP * n for n in range(count)]
        ends = [round(at, 2) for at in ends if at <= end - 0.3]
        parts = [*((start, at) for at in ends), *((round(end - (at - start), 2), end) for at in ends)]
        in_part = _best(parts, candidates, before, after, recording)
        if in_part and in_part.sung.worth > best.sung.worth:
            best = in_part
    if not best:
        return []

    sung = best.sung
    start, end = sung.part
    numbers = recording.second if sung.by_second else recording.numbers
    chosen = _with_right_edges(sung, numbers, after, recording)
    letters = len(recording.writing.letters_of(chosen))
    speed = letters / max(0.3, end - start)
    if not sung.worth[0] or letters < _FEWEST_LETTERS or not SLOWEST <= speed <= FASTEST:
        return []
    if sung.kind != "repeats":
        if recording.said_beside(chosen, words, start, end):
            return []
    elif after and after.start - end < 0.3 and not recording.flow.pauses_in(end - 0.1, after.start, 0.12):
        return []  # it touches what it would repeat
    match = recording.runs.best(numbers, start - 0.1, end + 0.1, [(chosen, 0)], _ANY)
    if not match:
        return []
    times = match.times()
    if sung.by_second and too_fast([Word(*timed) for timed in times], recording.writing):
        return []
    return [Word(*timed, SUNG) for timed in inside_or_a_letter(times, (start - 0.1, end + 0.1))]


def _candidates(before: Word | None, after: Word | None, recording: Recording) -> list[tuple[range, Kind]]:
    starts: set[int] = set()
    if before:
        starts |= {*range(before.number - _BACK, before.number + 2)}
    if after:
        starts |= {*range(after.number - _BACK_FROM_NEXT, after.number + _ON_FROM_NEXT + 1)}
    found: list[tuple[range, Kind]] = []
    for first in sorted(starts):
        for count in range(1, _MOST_WORDS + 1):
            words = recording.quran.run(first, count)
            if words is None:
                break
            if before and first == before.number + 1:
                found.append((words, "goes on"))
            elif after and words[-1] == after.number - 1:
                found.append((words, "leads"))
            elif after and first <= after.number <= words[-1] <= after.number + 1:
                found.append((words, "repeats"))
    return found


@dataclass(frozen=True)
class _Best:
    sung: _Sung
    most: float
    """How much any of the candidates stands out, also of those with a higher bar."""


def _best(
    parts: Iterable[Interval],
    candidates: Sequence[tuple[range, Kind]],
    before: Word | None,
    after: Word | None,
    recording: Recording,
) -> _Best | None:
    """Of those that reach their bar the one that stands out most, and if none does, of all."""
    best: _Sung | None = None
    most = -99.0
    for part in parts:
        first, stop = _rows(part)
        stretch = recording.numbers[first:stop]
        if len(stretch) < 10:
            continue
        longest = most_letters(len(stretch) * ROW)
        lettered = [(words, kind, recording.writing.letters_of(words)) for words, kind in candidates]
        lettered = [(words, kind, letters) for words, kind, letters in lettered if 3 <= len(letters) <= longest]
        if not lettered:
            continue
        every = [letters for _, _, letters in lettered]
        found = [
            _Sung(words, kind, part, stands_out, by_second=False)
            for (words, kind, _), stands_out in zip(lettered, recording.fit.of_many(stretch, every), strict=True)
        ]
        if not any(sung.worth[0] for sung in found):
            by_second = [each - LESS_SURE for each in recording.fit.of_many(recording.second[first:stop], every)]
            found = [
                _Sung(sung.words, sung.kind, part, stands_out, by_second=True)
                if stands_out > sung.stands_out and _is_near(sung, before, after)
                else sung
                for sung, stands_out in zip(found, by_second, strict=True)
            ]
        for sung in found:
            most = max(most, sung.stands_out)
            if best is None or sung.worth > best.worth:
                best = sung
    return _Best(best, most) if best else None


def _rows(part: Interval) -> tuple[int, int]:
    return rows(part[0] - 0.1, part[1] + 0.1)


def _is_near(sung: _Sung, before: Word | None, after: Word | None) -> bool:
    """Does it go on from a word right before it, or lead to one right after it?"""
    words, (start, end) = sung.words, sung.part
    if before and words[0] == before.number + 1 and start - before.end <= _NEAR:
        return True
    if after is None or after.start - end > _NEAR:
        return False
    return words[-1] == after.number - 1 or words[0] <= after.number <= words[-1] <= after.number + 1


def _with_right_edges(sung: _Sung, numbers: Numbers, after: Word | None, recording: Recording) -> range:
    """Without words at the edges that others would fit as well, and with the next ones that fit clearly better."""
    quran, writing = recording.quran, recording.writing
    first, stop = _rows(sung.part)
    stretch, words = numbers[first:stop], sung.words

    def goes_on(run: range, number: int, at_end: bool) -> float:
        return recording.fit.of_more(stretch, writing.letters_of(run), writing.letters(number), at_end)

    while len(words) > 1:
        of_last, of_first = goes_on(words[:-1], words[-1], at_end=True), goes_on(words[1:], words[0], at_end=False)
        if of_last < _STAYS and of_last <= of_first:
            words = words[:-1]
        elif of_first < _STAYS:
            words = words[1:]
        else:
            break
    most = most_letters(sung.part[1] - sung.part[0])
    for _ in range(_MOST_MORE if sung.kind != "leads" else 0):
        longer = quran.run(words[0], len(words) + 1)
        if longer is None or len(longer) > _MOST_WORDS + _MOST_MORE:
            break
        if sung.kind == "repeats" and after and longer[-1] > after.number + 1:
            break
        if len(writing.letters_of(longer)) > most or goes_on(words, longer[-1], at_end=True) < _ONE_MORE:
            break
        words = longer
    return words
