"""Finds the first or last words of a chain that are lost, by how much better the sound is explained with them.

A real word costs its letters nothing, and makes the chain stand out more; one that was not said costs 3 to 12 for each
letter. That holds however sung or noisy the sound is, because the chain is held against itself. For what is still
open the reading model is asked, as a judge of given words and not as a writer.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import pairwise

import numpy as np

from projectq_engine.listening.likelihood.fit import likelihoods
from projectq_engine.listening.likelihood.leaping import NO_LEAP, held
from projectq_engine.listening.likelihood.spots import spotted
from projectq_engine.listening.passes import judged
from projectq_engine.listening.passes.recording import UNIT_PAUSE, Recording
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.texts import alike
from projectq_engine.listening.words import LAST_LETTER, LOST, Timed, Word, in_time, times
from projectq_engine.listening.writing import ROW, rows

_CHAIN = 1.5
"""Seconds between two words of a chain, at most."""
_AT_THE_EDGE = 5
"""Words of the chain that are looked at with the new ones."""
_MOST_BEFORE, _MOST_AFTER = 3, 4
_ROOM, _BEYOND = 2.5, 0.3
"""Seconds before or after the chain in which the new words are looked for, and around the words at its edge."""
_QUIET = 0.15
"""Seconds beyond a unit of sound. No reason is known for the numbers up to here."""
_SPIKE, _SPIKE_NEAR = 0.06, 0.3
"""Seconds of a word that is only a spike in the model's numbers, if no neighbour of the text is so near. It bounds no
chain."""


def with_lost_edges(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    explained: list[Interval] = []
    for edge in _by_worth(_edges(words, recording), recording):
        start, end = edge.new[0][1], edge.new[-1][2]
        if any(start < until and end > since for since, until in explained):
            continue  # two chains never claim the same sound
        placed = _placed(edge, words, recording)
        if placed is not None:
            words = placed
            explained.append((start, end))
    return words


@dataclass(frozen=True)
class _Edge:
    chain: Interval
    beside: range
    """The words of the chain at this edge."""
    numbers: range
    """The new ones."""
    at_end: bool
    timed: list[Timed]
    """All of them, in the order of the text."""
    gain: float
    """How much more likely the sound is with the new words, for each of their letters."""

    @property
    def new(self) -> list[Timed]:
        return [timed for timed in self.timed if timed[0] in self.numbers]


def _spikes(words: Sequence[Word]) -> set[Word]:
    """words: in time."""
    return {
        word
        for n, word in enumerate(words)
        if word.length < _SPIKE
        and not any(
            abs(other.number - word.number) == 1
            and other.start - word.end <= _SPIKE_NEAR
            and word.start - other.end <= _SPIKE_NEAR
            for other in words[max(0, n - 2) : n + 3]
            if other is not word
        )
    }


def _chains(words: Sequence[Word], recording: Recording) -> list[list[Word]]:
    chains: list[list[Word]] = [[words[0]]] if words else []
    for last, word in pairwise(words):
        follows = word.number == last.number + 1 and recording.quran.same_surah(word.number, last.number)
        if follows and word.start - last.end <= _CHAIN:
            chains[-1].append(word)
        else:
            chains.append([word])
    return chains


# Which words are lost

_FEWEST_LETTERS = 6
_MOST_LETTERS, _AND_MORE = 25, 3
"""Letters in a second that a stretch can hold, and three more."""
_SURE = 6.0
"""How much the chain must stand out itself. No word is added to a doubtful one."""
_A_LETTER, _SOUNDING = 0.07, 0.7
"""Seconds that each new letter must have, and the part of them in which there is sound."""
_AT_THE_LIMIT = 0.04
"""Seconds from the end of the room. A word that is pressed against it was not found there."""
_FAR = 8.0
_NEXT, _NEXT_VERSE = 3.0, 6.0
"""Seconds to the next word in time. If it is one of the new ones, it is not lost: only a pause lies between. A verse
may begin 6 s after the one before (23:63 did in echo)."""

_GAIN, _MORE_SO = -3.0, 3.0
"""Enough by the main model alone (`Fit.of_more` for the second). Of words that were taken out of 94 videos it brings
back 59 in 100, and takes 1.7 in 100 others of the same length."""
_GAIN_TO_A_VERSE, _STANDS_OUT_MORE = -1.0, 1.5
"""Enough if the chain then begins or ends with its verse. After a pause 66 of 100 captions begin with the first word
of a verse, and none with the second."""
_GAIN_IF_READ, _MORE_SO_IF_READ, _READ = -5.0, 1.5, 0.7
"""Enough if so much of the words is read next to the chain (3.0 of 100 others pass)."""
_GAIN_IF_JUDGED, _MOST_JUDGED = -15.0, 2
"""Enough to ask the reading model as a judge, about one word or two."""


def _edges(words: Sequence[Word], recording: Recording) -> list[_Edge]:
    judge = _Judge(recording)
    spikes = _spikes(words)
    words = [word for word in words if word not in spikes]
    found = []
    for chain in _chains(recording.recited(words), recording):
        others = [word for word in words if word not in chain]
        start, end = chain[0].start, chain[-1].end
        before = max((word.end for word in others if word.end <= start + 0.05), default=0.0)
        after = min((word.start for word in others if word.start >= end - 0.05), default=recording.length)
        for at_end in (False, True):
            edge = _edge(chain, at_end, (max(0.0, before), after), others, judge, recording)
            if edge:
                found.append(edge)
    return found


def _edge(
    chain: list[Word], at_end: bool, room: Interval, others: Sequence[Word], judge: "_Judge", recording: Recording
) -> _Edge | None:
    """With as many words as go on well, one after the other."""
    edge = chain[-1].end if at_end else chain[0].start
    units = [(a, b) for a, b in recording.flow.units(UNIT_PAUSE) if a - 0.05 <= edge <= b + 0.05]
    if at_end:
        beside = chain[-_AT_THE_EDGE:]
        start, end = max(beside[0].start - _BEYOND, room[0]), min(edge + _ROOM, room[1], recording.length)
        end = min(end, units[-1][1] + _QUIET) if units else end
    else:
        beside = chain[:_AT_THE_EDGE]
        start, end = max(room[0], edge - _ROOM), min(beside[-1].end + _BEYOND, room[1])
        start = max(start, units[0][0] - _QUIET) if units else start
    if end - start < 0.5:
        return None

    best = None
    for count in range(1, (_MOST_AFTER if at_end else _MOST_BEFORE) + 1):
        new = recording.quran.run(beside[-1].number + 1 if at_end else beside[0].number - count, count)
        if new is None or not recording.quran.same_surah(new[0], beside[0].number):
            break
        tried = _tried(beside, new, at_end, (start, end), recording)
        if tried is None:
            break
        if tried.is_lost(edge, units, others, judge):
            best = tried
        elif best:
            break
    if best is None:
        return None
    numbers = range(beside[0].number, beside[-1].number + 1)
    return _Edge((round(chain[0].start, 2), round(chain[-1].end, 2)), numbers, best.new, at_end, best.timed, best.gain)


@dataclass(frozen=True)
class _Tried:
    """What the main model says of some new words at the edge of a chain."""

    beside: list[Word]
    new: range
    at_end: bool
    room: Interval
    timed: list[Timed]
    letters: int
    """Of the new words."""
    chain_stands_out: float
    stands_out: float
    """With the new words."""
    gain: float
    goes_on: float
    """How much better than others would (`Fit.of_more`)."""
    recording: Recording

    def is_lost(self, edge: float, units: Sequence[Interval], others: Sequence[Word], judge: "_Judge") -> bool:
        """units: those in which the edge of the chain is."""
        placed = [timed for timed in self.timed if timed[0] in self.new]
        start, end = placed[0][1], placed[-1][2]
        sounding = sum(max(0.0, min(b, end) - max(a, start)) for a, b in self.recording.flow.units(UNIT_PAUSE))
        if (
            self.chain_stands_out < _SURE
            or self._is_there(edge, units, others)
            or end - start < _A_LETTER * self.letters
            or sounding / max(0.05, end - start) < _SOUNDING
        ):
            return False
        since, until = self.room
        # The reading model judges the sound and no place in it, so it is asked also about words at the limit.
        at_limit = end > until - _AT_THE_LIMIT if self.at_end else start < since + _AT_THE_LIMIT and since > 0
        if not at_limit and self._is_heard(units):
            return True
        return self.gain >= _GAIN_IF_JUDGED and len(self.new) <= _MOST_JUDGED and judge.holds(self)

    def _is_there(self, edge: float, units: Sequence[Interval], others: Sequence[Word]) -> bool:
        """Was one of them found in the same sound, or as the next word in time?"""
        if any(
            word.number in self.new and abs(word.middle - edge) < _FAR and any(a <= word.middle <= b for a, b in units)
            for word in others
        ):
            return True
        quran = self.recording.quran
        near = _NEXT_VERSE if any(quran.places[number].word == 1 for number in self.new) else _NEXT
        if self.at_end:
            following = next((word for word in others if word.start >= edge - 0.05), None)
            return following is not None and following.number in self.new and abs(following.start - edge) <= near
        last = next((word for word in reversed(others) if word.end <= edge + 0.05), None)
        return last is not None and last.number in self.new and abs(last.end - edge) <= near

    def _is_heard(self, units: Sequence[Interval]) -> bool:
        if self.gain >= _GAIN and self.goes_on >= _MORE_SO:
            return True
        quran = self.recording.quran
        if self.at_end:
            last = quran.places[self.new[-1]]
            whole = last.word == quran.length[last.verse]
        else:
            whole = quran.places[self.new[0]].word == 1
        if whole and self.gain >= _GAIN_TO_A_VERSE and self.stands_out - self.chain_stands_out >= _STANDS_OUT_MORE:
            return True
        if self.gain < _GAIN_IF_READ or self.goes_on < _MORE_SO_IF_READ or not units:
            return False
        text = self.recording.writing.letters_in(self.recording.readings.of_unit(units[0])).tolist()
        return _read_beside(text, self, self.recording) >= _READ


def _tried(beside: list[Word], new: range, at_end: bool, room: Interval, recording: Recording) -> _Tried | None:
    writing, numbers = recording.writing, recording.numbers
    start, end = room
    stretch = numbers[int(start / ROW) : rows(start, end)[1]]
    chain = [word.number for word in beside]
    order = [*chain, *new] if at_end else [*new, *chain]
    letters, all_letters, new_letters = (writing.letters_of(run) for run in (chain, order, new))
    if len(stretch) < 10 or len(letters) < _FEWEST_LETTERS:
        return None
    if not len(new_letters) or len(all_letters) > int(_MOST_LETTERS * (end - start)) + _AND_MORE:
        return None
    _, found = spotted(stretch, all_letters)
    if len(found) != len(all_letters):
        return None
    first = int(start / ROW)
    timed = [
        (number, round(since, 3), round(until, 3))
        for number, since, until in times(
            order, [len(writing.letters(number)) for number in order], [first + row for row in found]
        )
    ]
    without, with_new = likelihoods(stretch, [letters, all_letters])
    return _Tried(
        beside,
        new,
        at_end,
        room,
        timed,
        len(new_letters),
        recording.fit.stands_out(stretch, letters),
        recording.fit.stands_out(stretch, all_letters),
        float((with_new - without) / len(new_letters)),
        recording.fit.of_more(stretch, letters, new_letters, at_end, least=1),
        recording,
    )


def _read_beside(text: list[int], tried: _Tried, recording: Recording) -> float:
    """The part of the new words' letters that a text has beyond those of the three words at the edge."""
    if len(text) < 6:
        return 0.0
    three = tried.beside[-3:] if tried.at_end else tried.beside[:3]
    known = recording.writing.letters_of(word.number for word in three).tolist()
    same = SequenceMatcher(None, known, text, autojunk=False).find_longest_match(0, len(known), 0, len(text))
    if same.size < 4:
        return 0.0
    if tried.at_end:
        left = text[same.b + len(known) - same.a :]
    else:
        left = text[: max(0, same.b - same.a)]
    if len(left) < 2:
        return 0.0
    wanted = recording.writing.letters_of(tried.new)
    return alike(wanted, np.array(left, np.int32)).count / max(1, min(len(wanted), len(left) + 1))


# The reading model as a judge

_IN_TEN_MINUTES = 10
"""Questions: each takes the model more than a second."""
_LEAST_LIKELY = {1: -12.0, 2: -16.0}
_BETTER_THAN_FILLER = 3.0
_OTHERS = 40
"""Words of the Quran with as many letters. The new ones must be more likely than each of them."""
_BETTER_THAN_OTHERS, _FROM_THE_SOUND, _CLEARLY = 2.0, 4.0, 12.0
"""By how much, and how much more likely they must be than in the same sound backwards. What a text would go on with is
likely without any sound, but then the sound adds nothing (2.0 for one that was not said, 18 to 23 for some that were).
If the sound adds very much, they need not be much better than the others."""


class _Judge:
    def __init__(self, recording: Recording) -> None:
        self._recording = recording
        self._left = int(_IN_TEN_MINUTES * max(1.0, recording.length / 600.0))
        self._by_length: dict[int, list[int]] = {}

    def holds(self, tried: _Tried) -> bool:
        if not self._left:
            return False
        self._left -= 1
        recording, new = self._recording, tried.new
        wanted = recording.read_as(new)
        likely, filler = self._likely(tried, [wanted, judged.FILLER])
        if likely < _LEAST_LIKELY[len(new)] or likely - filler < _BETTER_THAN_FILLER:
            return False
        best_other = max(self._likely(tried, self._others(new)))
        if best_other > likely:
            return False
        (backwards,) = self._likely(tried, [wanted], backwards=True)
        from_the_sound = likely - backwards
        return from_the_sound >= _FROM_THE_SOUND and (
            likely - best_other >= _BETTER_THAN_OTHERS or from_the_sound >= _CLEARLY
        )

    def _likely(self, tried: _Tried, texts: Sequence[str], backwards: bool = False) -> list[float]:
        start, end = tried.room
        if tried.at_end:
            return judged.after(tried.beside[-3:], end, texts, self._recording, backwards)
        return judged.before(start, tried.beside[:2], texts, self._recording, backwards)

    def _others(self, new: range) -> list[str]:
        """Always the same ones for the same words of the same sound."""
        recording = self._recording
        if not self._by_length:
            for number in range(recording.quran.count):
                self._by_length.setdefault(len(recording.writing.letters(number)), []).append(number)
        columns = []
        for n, number in enumerate(new):
            count = len(recording.writing.letters(number))
            among = self._by_length.get(count) or self._by_length[min(self._by_length, key=lambda c: abs(c - count))]
            chance = np.random.RandomState((recording.seed % 100000 + new[0]) * 31 + n)
            chosen = chance.choice(len(among), size=min(_OTHERS, len(among)), replace=False)
            columns.append([among[int(place)] for place in chosen if among[int(place)] != number])
        return [recording.read_as(together) for together in zip(*columns, strict=False)]


# In which order they are taken, and where they go


def _by_worth(edges: Sequence[_Edge], recording: Recording) -> list[_Edge]:
    """Those that gain most first. Of several that want the same sound, the one whose words fit it best: the gain is
    reckoned beside another chain for each, and took the wrong one once."""
    groups: list[list[_Edge]] = []
    for edge in edges:
        together = [group for group in groups if any(_overlap(edge, other) for other in group)]
        groups = [group for group in groups if group not in together]
        groups.append([*(other for group in together for other in group), edge])
    worth: dict[int, tuple[float, float]] = {}
    for group in groups:
        most = max(edge.gain for edge in group)
        start = max(0.0, min(edge.new[0][1] for edge in group) - 0.1)
        end = max(edge.new[-1][2] for edge in group) + 0.1
        first, stop = rows(start, end)
        for edge in group:
            letters = [recording.writing.letters(number) for number in edge.numbers]
            alone = len(group) == 1
            fits = 0.0 if alone else held(recording.numbers[first:stop], letters, NO_LEAP).likelihood
            worth[id(edge)] = -most, -fits
    return sorted(edges, key=lambda edge: worth[id(edge)])


def _overlap(one: _Edge, other: _Edge) -> bool:
    return one.new[0][1] < other.new[-1][2] and other.new[0][1] < one.new[-1][2]


def _placed(edge: _Edge, words: Sequence[Word], recording: Recording) -> list[Word] | None:
    """The words with the new ones, and those beside them at the times that all have together. None if their neighbours
    leave no room."""
    recited = in_time(recording.recited(words))
    since, until = edge.chain
    beside = []
    for number in edge.beside:
        word = next((w for w in recited if w.number == number and since - 0.05 <= w.start <= until + 0.05), None)
        if word is None:
            return None
        beside.append(word)
    spikes = _spikes(recited)
    others = [word for word in recited if word not in beside and word not in spikes]
    after = min((word.start for word in others if word.start >= beside[-1].start - 0.05), default=1e9)
    before = max((word.end for word in others if word.end <= beside[0].end + 0.05), default=0.0)
    now = {number: (start, max(end, start + LAST_LETTER)) for number, start, end in edge.timed}
    last = edge.timed[-1][0]
    now[last] = now[last][0], min(now[last][1], after - 0.02)
    if now[edge.timed[0][0]][0] < max(0.0, before) or now[last][1] - now[last][0] < LAST_LETTER:
        return None
    for word in beside:
        word.start, word.end = now[word.number]
    gone = {
        word
        for number in edge.numbers
        for word in words
        if word.number == number
        and word.length < 0.3
        and word not in beside
        and _is_stub(word, now[number], edge.at_end)
    }
    new = [Word(number, *now[number], LOST) for number in edge.numbers]
    return in_time([*(word for word in words if word not in gone), *new])


def _is_stub(word: Word, placed: Interval, at_end: bool) -> bool:
    """The same word, badly timed, right beside its place."""
    start, end = placed
    return end - 0.3 <= word.start <= end + 1.5 if at_end else start - 1.5 <= word.end <= start + 0.3
