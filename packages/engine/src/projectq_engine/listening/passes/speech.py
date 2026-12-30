"""Takes out words that are no recitation but speech.

A sermon, a prayer or a talk shares phrases with the Quran, and the search finds them. No list of such texts is needed:
each group of words is held against what the main model writes by itself in that sound, and beside it. Other words that
are written there speak against the group.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from projectq_engine.listening.decoding.times import outside_pauses
from projectq_engine.listening.likelihood.fit import likelihoods
from projectq_engine.listening.passes.recording import SPEECH, UNIT_PAUSE, Recording
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.texts import alike
from projectq_engine.listening.words import Word, in_time
from projectq_engine.listening.writing import ROW, Symbols, read, rows

_TOGETHER = 0.8
"""Seconds between two words of a group, at most."""
_AROUND = 0.15
_NEIGHBOURS = 8
"""Words of the text before and after a group that would explain what is written there. No reason is known for the
numbers up to here, nor for those below, unless one is given."""


def without_speech(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    # Judged at the times that will be shown: no word goes on into a pause.
    shown = outside_pauses(words, recording.flow, recording.quran)
    of = dict(zip(shown, words, strict=True))
    groups = _groups(shown, recording)
    against = _against([_Written(group, groups, recording) for group in groups])
    gone = set[Word]()
    for group in (group for group, wrong in zip(groups, against, strict=True) if wrong):
        recording.remove(SPEECH, group, group)
        gone |= {of[word] for word in group}
    return [word for word in words if word not in gone]


def _groups(words: Sequence[Word], recording: Recording) -> list[list[Word]]:
    groups: list[list[Word]] = []
    for word in words:
        last = groups[-1][-1] if groups else None
        if (
            last
            and word.number == last.number + 1
            and recording.quran.same_surah(word.number, last.number)
            and word.start - last.end < _TOGETHER
            and not recording.flow.pauses_in(last.end, word.start, UNIT_PAUSE)
        ):
            groups[-1].append(word)
        else:
            groups.append([word])
    return groups


@dataclass(frozen=True)
class _Letter:
    symbol: int
    time: float
    chance: float
    """That it is this one."""


def _letters(start: float, end: float, recording: Recording) -> list[_Letter]:
    """What the main model writes there by itself."""
    first, stop = int(start / ROW), rows(start, end)[1]
    stretch, writing = recording.beside_formulas[first:stop], recording.writing
    if not len(stretch):
        return []
    found = []
    for word in read(stretch, writing):
        for sign, begins, _ in word.signs:
            symbol = writing.symbols[sign]
            if writing.is_letter[symbol]:
                found.append(_Letter(symbol, start + begins * ROW, float(np.exp(stretch[begins, symbol]))))
    return found


def _symbols(letters: Sequence[_Letter]) -> Symbols:
    return np.array([letter.symbol for letter in letters], np.int32)


class _Written:
    """What is written in the sound of a group and beside it, against the words of the group."""

    def __init__(self, group: list[Word], groups: Sequence[list[Word]], recording: Recording) -> None:
        quran, letters_of = recording.quran, recording.letters_as_in_text
        self.first, self.last = group[0].number, group[-1].number
        self.start, self.end = group[0].start, group[-1].end
        room = max(0.0, self.start - _AROUND), self.end + _AROUND
        written = _letters(*room, recording)
        own, inside = letters_of(word.number for word in group), _symbols(written)
        self.own, self.written = len(own), len(inside)
        self.sure = float(np.mean([letter.chance for letter in written])) if written else 0.0
        """How clearly the model hears what it writes. Crisp speech has nearly 1."""
        explained, self.cost = 0, 0.0
        if len(own) and len(inside) and int((room[1] - room[0]) / ROW) >= max(len(own), len(inside)):
            explained = alike(own, inside).count
            first, stop = rows(*room)
            of_group, of_text = likelihoods(recording.beside_formulas[first:stop], [own, inside])
            self.cost = (float(of_text) - float(of_group)) / max(len(own), len(inside), 1)
        self.explains = explained / max(1, len(inside))
        """The part of the written letters that are the group's."""

        unit = recording.unit_of(self.start, self.end) or (self.start, self.end)
        others = [(other[0].start - 0.1, other[-1].end + 0.1) for other in groups if other is not group]
        surah = quran.places[self.first].surah
        before = [n for n in range(max(1, self.first - _NEIGHBOURS), self.first) if quran.places[n].surah == surah]
        after = [
            n
            for n in range(self.last + 1, min(self.last + 1 + _NEIGHBOURS, len(quran.words)))
            if (surah > 0 and not quran.is_formula(n)) or quran.places[n].surah == surah
        ]
        self.others = 0
        """Letters beside it, in one breath with it, that are no other group and not what the text has there."""
        if self.start - _AROUND > unit[0] + 0.1:
            beside = max(0.0, unit[0] - 0.1), self.start - _AROUND
            self.others += _unexplained(beside, others, letters_of(before), recording)
        if unit[1] - self.end > 0.25:
            beside = self.end + _AROUND, unit[1] + 0.1
            self.others += _unexplained(beside, others, letters_of(after), recording)


def _unexplained(room: Interval, others: Sequence[Interval], text: Symbols, recording: Recording) -> int:
    letters = [letter for letter in _letters(*room, recording) if not any(a <= letter.time <= b for a, b in others)]
    return len(letters) - alike(_symbols(letters), text).count if letters else 0


# What speaks against a group

_FAR_MORE, _AT_LEAST_MORE, _MOST_EXPLAINED = 1.8, 6, 0.55
"""Times as many letters as the group has, and at least so many more, are written, and this part of them is its own."""
_LETTERS, _HEARD = 6, 0.8
"""Letters of a group that can be judged, and the part of as many that must be written."""
_HALF, _HALF_COST = 0.5, 3.0
_THIRD, _THIRD_COST = 0.35, 2.0
"""The group explains so little, and its letters are so much less likely than what is written: about 0 for a group that
is recited."""
_SHORT, _BESIDE, _BESIDE_COST, _BESIDE_EXPLAINS = 30, 5, 2.0, 0.75
"""A short group in the middle of other speech, that does not fit perfectly itself."""
_CLEAR, _FITS, _FITTING_LETTERS = 0.85, 0.75, 5
"""How clearly the model must hear a recording, in the groups that fit: 0.98 is usual, and noise, a second voice and
heavy singing have 0.6 to 0.87. There, what it writes speaks against nothing."""

_BETWEEN = 3.0
_WEAK, _NEAR, _CLOSE = 8, 1.0, 3
"""Letters of a fragment, seconds to the group beside it, and words of the text from one to the other."""
_DOUBTED_COST, _DOUBTED = 2.0, 0.7


def _against(groups: Sequence[_Written]) -> list[bool]:
    """Which groups are no recitation: by what is written in them, and then by those beside them."""
    fitting = [group for group in groups if group.explains >= _FITS and group.own >= _FITTING_LETTERS]
    if fitting:
        weights = np.array([group.own for group in fitting], float)
        if float((weights * np.array([group.sure for group in fitting])).sum() / weights.sum()) < _CLEAR:
            return [False] * len(groups)
    by_itself = [_is_other_text(group) for group in groups]
    by_place = [not wrong and _is_in_speech(group) for group, wrong in zip(groups, by_itself, strict=True)]
    _accept_what_is_between(groups, by_itself, by_place)
    wrong = [one or other for one, other in zip(by_itself, by_place, strict=True)]
    for _ in range(2):
        for n, group in enumerate(groups):
            if not wrong[n] and (group.own <= _WEAK or group.written < 0.5 * group.own):
                wrong[n] = _is_a_stray_fragment(n, groups, wrong)
    return wrong


def _is_other_text(group: _Written) -> bool:
    much_more = group.written >= max(_FAR_MORE * group.own, group.own + _AT_LEAST_MORE)
    if much_more and group.explains <= _MOST_EXPLAINED:
        return True
    return (group.own >= _LETTERS and group.written >= _HEARD * group.own) and (
        (group.explains <= _HALF and group.cost >= _HALF_COST)
        or (group.explains <= _THIRD and group.cost >= _THIRD_COST)
    )


def _is_in_speech(group: _Written) -> bool:
    fits_badly = group.cost >= _BESIDE_COST or group.explains < _BESIDE_EXPLAINS
    return group.own <= _SHORT and group.others >= _BESIDE and fits_badly


def _accept_what_is_between(groups: Sequence[_Written], by_itself: Sequence[bool], by_place: list[bool]) -> None:
    """Groups in a row that are doubted only for the speech around them, and are exactly the text between two that are
    recited, are no quotation: none falls so. (51:21 was recited while somebody else spoke.)"""

    def goes_on(one: int, other: int) -> bool:
        before, after = groups[one], groups[other]
        return after.first == before.last + 1 and after.start - before.end < _BETWEEN

    n = 0
    while n < len(groups):
        if not by_place[n]:
            n += 1
            continue
        end = n + 1
        while end < len(groups) and by_place[end] and goes_on(end - 1, end):
            end += 1
        beside = [m for m in (n - 1, end) if 0 <= m < len(groups) and not by_itself[m] and not by_place[m]]
        if len(beside) == 2 and goes_on(n - 1, n) and goes_on(end - 1, end):
            by_place[n:end] = [False] * (end - n)
        n = end


def _is_a_stray_fragment(n: int, groups: Sequence[_Written], wrong: Sequence[bool]) -> bool:
    """Only a group that the text goes on with can speak for a fragment, or against it."""
    group = groups[n]
    pairs = [
        (m, *((groups[m], group) if m < n else (group, groups[m]))) for m in (n - 1, n + 1) if 0 <= m < len(groups)
    ]
    near = [(m, one, other) for m, one, other in pairs if other.start - one.end < _NEAR]
    going_on = [m for m, one, other in near if 1 <= other.first - one.last <= _CLOSE]
    if going_on:
        return all(wrong[m] for m in going_on) or (
            _is_doubted(group) and all(wrong[m] or _is_doubted(groups[m]) for m in going_on)
        )
    return not near and 2 <= group.written < 0.5 * group.own and group.explains <= _HALF


def _is_doubted(group: _Written) -> bool:
    return group.own <= _WEAK and group.cost >= _DOUBTED_COST and group.explains < _DOUBTED
