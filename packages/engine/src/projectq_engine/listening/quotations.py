"""Which passages are quotations, in a talk or a prayer?

They keep their captions, but they are no recitation that goes on: a pass must not complete them by the text alone, and
whoever shows them can tell them apart. What they are is seen from what is around them and from the order of the text.
There is no list of prayers.
"""

from collections.abc import Sequence

from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.words import Passage
from projectq_engine.quran import Quran

TOGETHER, _LITTLE_SOUND = 1.5, 0.8
"""Seconds between passages that belong together, and of sound without a word between them. No reason is known for the
numbers in this file, unless one is given."""
HOLE = 6.0
"""Seconds between them if the text goes on: something is missing there."""
_LONGEST, _LONGEST_OF_SEVERAL = 45.0, 180.0
"""Of one text that goes on, and of verses from several places (a prayer that quotes 2:201, 3:192-194 and 2:286)."""
_BESIDE, _SPEECH = 12.0, 6.0
"""Seconds on both sides of a quotation in which somebody speaks, and how many of them must have sound without a word.
It is much, because a recitation beside a hole must not be taken for a quotation."""
_NEXT = 2
"""Verses to the one with which the text still goes on."""


def quotations(
    passages: Sequence[Passage], explained: Sequence[Interval], units: Sequence[Interval], length: float, quran: Quran
) -> list[list[int]]:
    """The passages, by their places, that are one quotation each. explained: sound that has words. units: all sound.
    length: of the recording."""

    def unexplained(start: float, end: float) -> float:
        seconds = 0.0
        for a, b in units:
            since, until = max(a, start), min(b, end)
            if until > since:
                words = sum(max(0.0, min(until, y) - max(since, x)) for x, y in explained)
                seconds += max(0.0, (until - since) - words)
        return seconds

    groups: list[list[int]] = []
    for n, passage in enumerate(passages):
        if groups:
            last = passages[n - 1]
            apart = passage.start - last.end
            near = apart <= TOGETHER and unexplained(last.end, passage.start) < _LITTLE_SOUND
            if near or (apart <= HOLE and not _jumps(last, passage, quran)):
                groups[-1].append(n)
                continue
        groups.append([n])

    found = []
    for group in groups:
        start, end = passages[group[0]].start, passages[group[-1]].end
        if not _may_be_quoted(group, passages, quran):
            continue
        before = unexplained(max(0.0, start - _BESIDE), start)
        if before >= _SPEECH and unexplained(end, min(length, end + _BESIDE)) >= _SPEECH:
            found.append(group)
    return found


def _may_be_quoted(group: Sequence[int], passages: Sequence[Passage], quran: Quran) -> bool:
    """Not a long recitation, nor one from the beginning of a surah, nor a part of one that goes on on both sides."""
    first, last = passages[group[0]], passages[group[-1]]
    length = last.end - first.start
    of_one_text = not any(_jumps(passages[n], passages[n + 1], quran) for n in group[:-1])
    if length > _LONGEST_OF_SEVERAL or (of_one_text and (length > _LONGEST or _opens_a_surah(first, quran))):
        return False
    inside = group[0] > 0 and group[-1] + 1 < len(passages)
    return not (
        inside and _goes_on(passages[group[0] - 1], first, quran) and _goes_on(last, passages[group[-1] + 1], quran)
    )


def _jumps(one: Passage, other: Passage, quran: Quran) -> bool:
    """To another surah, or back."""
    (surah, ayah), (then, there) = quran.verse(one.words[-1].number), quran.verse(other.words[0].number)
    return then != surah or there < ayah


def _goes_on(one: Passage, other: Passage, quran: Quran) -> bool:
    (surah, ayah), (then, there) = quran.verse(one.words[-1].number), quran.verse(other.words[0].number)
    return then == surah and 0 <= there - ayah <= _NEXT


def _opens_a_surah(passage: Passage, quran: Quran) -> bool:
    """With any word of its first verse, if it goes on into the second one. The first surah also with the second verse,
    because its first one is often said silently."""
    (surah, ayah), (last, last_ayah) = quran.verse(passage.words[0].number), quran.verse(passage.words[-1].number)
    return (ayah == 1 and last == surah and last_ayah >= 2) or (surah, ayah) == (1, 2)
