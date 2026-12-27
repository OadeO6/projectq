"""Makes passages of words with times of what the search went through: what noise put there goes, and what belongs
together is joined."""

from collections.abc import Sequence

import numpy as np

from projectq_engine.listening.decoding.search import Stretch
from projectq_engine.listening.likelihood.aligned import aligned
from projectq_engine.listening.models.main import Numbers
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.words import Passage, Word
from projectq_engine.listening.writing import ROW, Writing
from projectq_engine.quran import Quran

_ENOUGH = 4
"""Words that are believed on their own, and two of a formula. A shorter stretch needs one of these near it, in the text
and in time: noise reads like a word or two of any verse."""
_ENOUGH_OF_FORMULA = 2
_NEAR_WORDS, _NEAR_SECONDS = 8, 4.0
_SAME_PASSAGE = 6.0
"""Seconds between two words that follow each other in the Quran."""
_MOST_MISSING = 5
"""Words that are put in between two words of a verse, when there are at most 0.9 s for each: they were nearly surely
recited."""
_AGAIN_WORDS, _AGAIN_SECONDS, _BREATH = 2, 1.0, 0.2
"""Going back by so little, so soon and without a pause of 0.2 s is the search's own unrest. After a pause it is a
reciter who repeats."""

_MOST_ADDED, _ADDED_WITHIN, _HEARD = 6, 2.0, 0.35
"""Words that are added at an edge, one after the other, the seconds in which each is looked for, and how likely its
symbols must be on average. engine1-fork gives no reason for the three."""


def passages(stretches: Sequence[Stretch], flow: Flow, quran: Quran) -> list[Passage]:
    joined: list[list[Word]] = []
    for stretch in _believed(stretches, quran):
        words = [Word(said.number, said.first * ROW, (said.last + 1) * ROW) for said in stretch.words]
        if joined:
            before, first = joined[-1], words[0]
            last = before[-1]
            gap, further = first.start - last.end, first.number - last.number
            if not quran.is_formula(first.number):
                if further == 1 and gap <= _SAME_PASSAGE:
                    before += words
                    continue
                missing = further - 1
                same_verse = quran.verse(first.number) == quran.verse(last.number)
                if 1 <= missing <= _MOST_MISSING and same_verse and 0 <= gap <= 0.9 * (missing + 1) + 0.4:
                    each = gap / (missing + 1)
                    before += [
                        Word(last.number + 1 + n, last.end + n * each + ROW, last.end + (n + 1) * each)
                        for n in range(missing)
                    ]
                    before += words
                    continue
                again = -_AGAIN_WORDS <= further <= 0 and gap <= _AGAIN_SECONDS
                if again and not flow.pauses_in(last.start, first.start, _BREATH):
                    before += [word for word in words if word.number > last.number]
                    continue
        joined.append(words)
    return [Passage(words) for words in joined]


def _believed(stretches: Sequence[Stretch], quran: Quran) -> list[Stretch]:
    def enough(stretch: Stretch) -> bool:
        formula = quran.is_formula(stretch.words[0].number)
        return len(stretch.words) >= (_ENOUGH_OF_FORMULA if formula else _ENOUGH)

    def near(one: Stretch, other: Stretch) -> bool:
        first, last = one.words[0].number, one.words[-1].number
        if quran.is_formula(first) or quran.is_formula(other.words[0].number):
            return False
        return (
            one.first * ROW - other.last * ROW <= _NEAR_SECONDS
            and other.first * ROW - one.last * ROW <= _NEAR_SECONDS
            and first <= other.words[-1].number + _NEAR_WORDS
            and last >= other.words[0].number - _NEAR_WORDS
        )

    believed = {n for n, stretch in enumerate(stretches) if enough(stretch)}
    found = believed
    while found:  # what is near to a believed one is believed, and then what is near to that
        found = {
            n
            for n in range(len(stretches))
            if n not in believed and any(near(stretches[n], stretches[m]) for m in found)
        }
        believed |= found
    return [stretches[n] for n in sorted(believed)]


def with_edges(found: list[Passage], numbers: Numbers, quran: Quran, writing: Writing) -> None:
    """Adds the words of the same verse before the first and after the last word of each passage that are there but were
    too weak for the search."""
    for n, passage in enumerate(found):
        words = passage.words
        if quran.is_formula(words[0].number):
            continue
        since = found[n - 1].end if n else 0.0
        until = found[n + 1].start if n + 1 < len(found) else len(numbers) * ROW
        verse = quran.numbers(quran.verse(words[0].number))
        for number in range(words[0].number - 1, max(verse.start - 1, words[0].number - 1 - _MOST_ADDED), -1):
            start = words[0].start
            word = _heard(numbers, writing, number, max(since + 0.05, start - _ADDED_WITHIN), start - 0.02)
            if not word:
                break
            words.insert(0, word)
        verse = quran.numbers(quran.verse(words[-1].number))
        for number in range(words[-1].number + 1, min(verse.stop, words[-1].number + 1 + _MOST_ADDED)):
            end = words[-1].end
            word = _heard(numbers, writing, number, end + 0.02, min(until - 0.05, end + _ADDED_WITHIN))
            if not word:
                break
            words.append(word)


def _heard(numbers: Numbers, writing: Writing, number: int, since: float, until: float) -> Word | None:
    """This word between these times, if its symbols are likely enough there."""
    begin, end = int(max(0, since) / ROW), min(len(numbers), int(until / ROW))
    symbols = writing.written(number).tolist()
    if end - begin < 10 or end - begin < len(symbols) // 2:
        return None
    rows = aligned(numbers[begin:end], symbols)
    likely = [float(np.exp(numbers[begin + at[0], symbol])) for symbol, at in zip(symbols, rows, strict=True) if at]
    first = rows[0][0] if rows[0] else -1  # without room for all symbols, the first ones have no row
    last = rows[-1][1] if rows[-1] else -1
    word = Word(number, (begin + first) * ROW, (begin + last + 1) * ROW)
    if not likely or float(np.mean(likely)) < _HEARD or word.length > _ADDED_WITHIN:
        return None
    return word
