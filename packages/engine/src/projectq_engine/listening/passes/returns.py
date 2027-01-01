"""Words that seem to leap on in a verse and then come back.

Nobody recites so. The search took the sound of the next words for others that sound like them further on (51:25: the
sound of 51:25:5 was read as the seventh word). So the sound of such a group is held against the words that go on from
the one before it.
"""

from collections.abc import Sequence

from projectq_engine.listening.decoding.plausible import too_fast
from projectq_engine.listening.likelihood.evidence import SURE, Evidence
from projectq_engine.listening.likelihood.spots import spotted
from projectq_engine.listening.passes.recording import WRITTEN, Recording
from projectq_engine.listening.sound.flow import UNIT_PAUSE
from projectq_engine.listening.words import RETURNS, Word, as_words, in_time, times
from projectq_engine.listening.writing import rows

_AWAY, _TOGETHER, _BACK_AFTER = 1.5, 0.45, 2.0
"""Seconds from the word before to the group, between its words, and to the word that comes back. No reason is known for
the three."""
_MOST = 4
_BETTER = 2.0
"""How much more the words that go on must stand out than those of the group."""


def without_leaps_on(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    evidence = Evidence(recording.fit, recording.numbers, lambda: recording.second)
    recited, n = recording.recited(words), 0
    while n < len(recited) - 2:
        group = _leapt_to(recited, n, recording)
        new = _instead(recited[n], group, recited[n + 1 + len(group)], evidence, recording) if group else []
        if new:
            words = in_time([*(word for word in words if word not in group), *new])
            recited, n = recording.recited(words), 0
        else:
            n += 1
    return words


def _leapt_to(recited: Sequence[Word], n: int, recording: Recording) -> list[Word]:
    """The words after this one, if they leave some out and the next one comes back behind them."""
    quran, word, first = recording.quran, recited[n], recited[n + 1]
    if quran.verse(word.number) != quran.verse(first.number) or first.number < word.number + 2:
        return []
    if first.start - word.end > _AWAY or recording.flow.pauses_in(word.end, first.start, UNIT_PAUSE):
        return []
    group = [first]
    for other in recited[n + 2 :]:
        if other.number == group[-1].number + 1 and other.start - group[-1].end < _TOGETHER:
            group.append(other)
            continue
        back = quran.verse(other.number) == quran.verse(first.number) and other.number < first.number
        written = any(w.by in WRITTEN for w in group)  # that is a witness of its own
        return group if back and not written and other.start - group[-1].end <= _BACK_AFTER else []
    return []


def _instead(word: Word, group: Sequence[Word], back: Word, evidence: Evidence, recording: Recording) -> list[Word]:
    going_on = range(word.number + 1, min(back.number, word.number + 1 + _MOST))
    if not going_on:
        return []
    letters_of = recording.writing.letters_of
    end = group[-1].end + 0.1
    letters = letters_of(going_on)
    stands_out = evidence.stands_out(*rows(word.end, end), letters)
    there = evidence.stands_out(*rows(group[0].start - 0.1, end), letters_of(w.number for w in group))
    if stands_out < SURE or stands_out < there + _BETTER:
        return []
    first, stop = rows(word.end, end)
    _, found = spotted(recording.numbers[first:stop], letters)
    if len(found) != len(letters):
        return []
    counts = [len(recording.writing.letters(number)) for number in going_on]
    new = as_words(times(going_on, counts, [first + row for row in found]), RETURNS)
    return [] if too_fast(new, recording.writing) else new
