"""Takes out words that nobody said.

A reciter who breaks off in a verse and goes back leaves the search free to lay the rest of the verse, or the next one,
into the moment before, or over a held vowel. Such words are faster than anybody recites, or stand where the sound
cannot hold them. For each the sound is asked: how much less likely does it become with the word than without it?

It runs twice: before the repetitions are looked for, so that no example has words that were never said, and once more
when the words are held to the pauses.
"""

import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace

from projectq_engine.listening.decoding.heard import PAUSE
from projectq_engine.listening.likelihood.fit import gained
from projectq_engine.listening.passes.recording import NEVER_SAID, SPEECH, WRITTEN, Recording
from projectq_engine.listening.words import STRAY, Word, in_time
from projectq_engine.listening.writing import rows

_SQUEEZED = 0.045
"""Seconds for each letter. Of the words that are right, 99 in 100 have 0.055 at least."""
_NOT_SAID = -5.0
"""What a word that is not in the sound costs at least for each letter (`gained`). In 551 results the squeezed ones that
were said cost 3.2 at most, and those that were not 5.4 and more, but for the first halves of two words."""
_CONTEXT, _REACH = 4, 4.0
"""Words on each side that are laid over the sound too, and the seconds within which they must be. No reason is known
for the numbers from here on, unless one is given."""
_AROUND, _WITHOUT_NEIGHBOUR = 0.15, 0.3

_NEAR, _LESS_SQUEEZED = 0.6, 0.10
"""Seconds from a word that was never said within which its neighbours are doubted too, if they have less than this for
each letter."""
_ONE_BY_ONE = 12
"""Neighbours that may go, one after the other."""
_IN_NOTE = 0.2
"""Seconds that a held note must have lasted before a word that begins in it."""
_LESS_DOUBT = 2.0
"""By how much less such a word may cost."""
_WORDS_IN_NOTE = 3
"""Words that lie in one held note. It is the long vowel of the first of them. Of 766 such notes 60 had one whole word,
one had two, and none had three."""

_TOGETHER = 3.0
_BETTER, _EXPECTED = 1.0, -3.0
"""By how much less the word that the text expects must cost than the one that is there, and what it may cost."""


def without_what_was_never_said(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    squeezed = _squeezed(words, recording)
    words = _without_doubted([word for word in words if word not in squeezed], squeezed, recording)
    words = _without_lone_basmala(words, recording)
    return _without_strays(words, recording)


def without_more_that_was_never_said(words: list[Word], recording: Recording) -> list[Word]:
    """Once more, when the words are held to the pauses."""
    return without_what_was_never_said(words, recording)


@dataclass(frozen=True)
class _Context:
    """Words around a place."""

    before: list[Word]
    after: list[Word]
    start: float
    end: float

    def gained(self, less: Sequence[Word], more: Sequence[Word], recording: Recording) -> float | None:
        """What the words of `more` cost beyond those of `less`, both between these. None if nobody can say it."""
        letters_of = recording.writing.letters_of
        first, stop = rows(self.start - _AROUND, self.end + _AROUND)
        stretch = recording.beside_formulas[first:stop]
        known = letters_of(word.number for word in (*self.before, *self.after))
        with_more = letters_of(word.number for word in (*self.before, *more, *self.after))
        if len(known) < 3 or len(stretch) < len(with_more):
            return None
        with_less = letters_of(word.number for word in (*self.before, *less, *self.after))
        return gained(stretch, with_less, with_more)


def _around(first: int, end: int, recited: Sequence[Word]) -> _Context:
    """Of the words from the first of these places up to the second."""
    start, stop = recited[first].start, recited[end - 1].end
    before = [word for word in recited[max(0, first - _CONTEXT) : first] if word.end > start - _REACH]
    after = [word for word in recited[end : end + _CONTEXT] if word.start < stop + _REACH]
    return _Context(
        before,
        after,
        before[0].start if before else start - _WITHOUT_NEIGHBOUR,
        after[-1].end if after else stop + _WITHOUT_NEIGHBOUR,
    )


def _are_written(doubted: Collection[Word], around: Sequence[Word], recording: Recording) -> bool:
    """By both models that write words. Then they were said, whatever the main model hears."""
    places = [n for n, word in enumerate(around) if word in doubted]
    numbers = [word.number for word in around]
    return recording.readings.are_written(numbers, places, around[0].start, around[-1].end)


# Words that are squeezed together


def _squeezed(words: list[Word], recording: Recording) -> set[Word]:
    recited = recording.recited(words)
    count = [len(recording.writing.letters(word.number)) for word in recited]
    gone = set[Word]()
    first = 0
    while first < len(recited):
        end = first + 1
        while (
            end < len(recited)
            and recited[end].end - recited[first].start <= _SQUEEZED * sum(count[first : end + 1])
        ):  # fmt: skip
            end += 1
        if end - first < 2:
            first += 1
            continue
        gone |= _never_said(recited[first:end], _around(first, end, recited), recording)
        first = end
    return gone


def _never_said(run: list[Word], context: _Context, recording: Recording) -> set[Word]:
    """From the end of the run back, up to the first word that is in the sound: he broke off there."""
    said = len(run)
    while said:
        cost = context.gained(run[: said - 1], run[:said], recording)
        if cost is None:
            return set()
        if cost > _NOT_SAID:
            break
        said -= 1
    wrong = {word for word in run[said:] if word.by not in WRITTEN}
    if not wrong:
        return set()
    if _are_written(wrong, [*context.before[-2:], *run, *context.after[:2]], recording):
        # The word after them was laid over their sound.
        after = [word for word in context.after[:1] if word.number == run[-1].number + 1]
        share_time([*run, *after], run[0].start, [*run, *after][-1].end, recording)
        return set()
    recording.remove(NEVER_SAID, run, [word for word in run if word in wrong])
    return wrong


def share_time(words: Sequence[Word], start: float, end: float, recording: Recording) -> None:
    """Gives these words the time that they have together: as the third model hears them, or else by their letters."""
    numbers = [word.number for word in words]
    third = recording.third_hearing.of(max(0.0, start - 0.2), end + 0.2)
    begins = third.beginnings(numbers, start, end) if third else []
    if not begins or any(b - a < 0.15 for a, b in zip(begins, [*begins[1:], end], strict=True)):
        # As `by_letters`, but added up in another order, and so with other last digits, as in engine1-fork.
        letters = [len(recording.writing.letters(number)) for number in numbers]
        begins = [start + (end - start) * sum(letters[:n]) / sum(letters) for n in range(len(words))]
    for word, since, until in zip(words, begins, [*begins[1:], end], strict=True):
        word.start, word.end = round(since, 3), round(until, 3)


# Their neighbours, and words where the sound cannot hold one


def _without_doubted(words: list[Word], squeezed: Collection[Word], recording: Recording) -> list[Word]:
    recited = in_time(recording.recited(words))
    never_said = [(r.start, r.end) for r in recording.removed if r.why != SPEECH and r.end > r.start]
    never_said += [(word.start, word.end) for word in squeezed]
    gone = _in_one_note(recited, recording)
    recited = [word for word in recited if word not in gone]
    pauses = [pause for pause in recording.flow.pauses if pause.length >= PAUSE]
    said = set[Word]()
    costs: dict[Word, tuple[float | None, _Context]] = {}

    def is_near(word: Word) -> bool:
        return any(start - _NEAR <= word.end and word.start <= end + _NEAR for start, end in never_said)

    def is_impossible(word: Word) -> bool:
        """It begins in a note that was held already, or lies in a silence."""
        in_note = any(a <= word.start - _IN_NOTE and word.end <= b + 0.1 for a, b in recording.flow.held_notes)
        return in_note or any(p.start - 0.05 <= word.start and word.end <= p.end + 0.05 for p in pauses)

    for _ in range(_ONE_BY_ONE):
        worst: tuple[float, int] | None = None
        for n, word in enumerate(recited):
            if word in said or word.by in WRITTEN or word.breathes:
                continue
            impossible = is_impossible(word)
            fast = word.length < _LESS_SQUEEZED * len(recording.writing.letters(word.number))
            if not impossible and not (fast and is_near(word)):
                continue
            if word not in costs:
                context = _around(n, n + 1, recited)
                enough = len(context.before) + len(context.after) >= 2
                costs[word] = context.gained([], [word], recording) if enough else None, context
            cost, _ = costs[word]
            beyond = math.inf if cost is None else cost - (_NOT_SAID + (_LESS_DOUBT if impossible else 0.0))
            if beyond <= 0 and (worst is None or beyond < worst[0]):
                worst = beyond, n
        if worst is None:
            break
        word = recited[worst[1]]
        _, context = costs[word]
        if _are_written([word], [*context.before[-2:], word, *context.after[:2]], recording):
            said.add(word)
            continue
        gone.add(word)
        never_said.append((word.start, word.end))
        recording.remove(NEVER_SAID, [word], [word])
        del recited[worst[1]]
        for other in recited[max(0, worst[1] - _CONTEXT - 1) : worst[1] + _CONTEXT + 1]:
            costs.pop(other, None)  # it has other words around it now
    return [word for word in words if word not in gone]


def _in_one_note(recited: Sequence[Word], recording: Recording) -> set[Word]:
    """The words after the first one, where three or more lie in one held note."""
    gone = set[Word]()
    for start, end in recording.flow.held_notes:
        inside = [w for w in recited if w.start >= start - 0.05 and w.end <= end + 0.1 and w not in gone]
        rest = [word for word in inside[1:] if word.by not in WRITTEN and not word.breathes]
        if len(inside) < _WORDS_IN_NOTE or not rest or _are_written(inside[1:], inside, recording):
            continue
        gone |= {*rest}
        recording.remove(NEVER_SAID, rest, rest)
    return gone


# Words that stand alone


def _without_lone_basmala(words: list[Word], recording: Recording) -> list[Word]:
    """A word from the middle of 1:1 without a neighbour is a call to God, or a part of a sentence. (The basmala before
    another surah is a formula, and not these words.)"""
    quran, ordered = recording.quran, in_time(words)

    def is_alone(word: Word) -> bool:
        n = ordered.index(word)
        before, after = ordered[n - 1] if n else None, ordered[n + 1] if n + 1 < len(words) else None
        return not (
            (before and before.number == word.number - 1 and word.start - before.end <= _TOGETHER)
            or (after and after.number == word.number + 1 and after.start - word.end <= _TOGETHER)
        )

    return [word for word in words if quran.verse(word.number) != (1, 1) or not is_alone(word)]


def _without_strays(words: list[Word], recording: Recording) -> list[Word]:
    """One word that goes on from nothing, and nothing from it, after a verse that is not finished: if the next word of
    that verse fits its sound better, it is that one."""
    quran = recording.quran
    recited = recording.recited(words)
    instead: dict[Word, Word] = {}
    for n in range(1, len(recited) - 1):
        before, word, after = recited[n - 1], recited[n], recited[n + 1]
        if (
            word.number in (before.number, before.number + 1, after.number - 1)
            or word.by in WRITTEN
            or quran.verse(word.number) == (1, 1)
            or word.start - before.end > _TOGETHER
            or quran.ends_verse(before.number)
        ):
            continue
        context = _around(n, n + 1, recited)
        if len(context.before) + len(context.after) < 2:
            continue
        expected = replace(word, number=before.number + 1, by=STRAY)
        now, then = (context.gained([], [one], recording) for one in (word, expected))
        if now is not None and then is not None and then > now + _BETTER and then > _EXPECTED:
            recording.remove(NEVER_SAID, [word], [word])
            instead[word] = recited[n] = expected
    return [instead.get(word, word) for word in words]
