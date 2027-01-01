"""Takes out a few words of another surah in a recitation of one surah.

In noise the search hears words that sound like those of the surah (5:7 for ten seconds of 35:22). In 607 recordings of
one surah whose words are known, every such caption was wrong.
"""

from collections import defaultdict
from collections.abc import Sequence

from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import (
    EXPECTED,
    OPENING,
    QUOTED,
    READERS,
    REPEATED,
    SKIPPED,
    Word,
    in_time,
)

PROVEN = {QUOTED, EXPECTED, OPENING, REPEATED, SKIPPED, READERS}
"""Words that are there for a reason of their own: a quotation that was found by its letters, or the text around them.
What the reading model wrote is none: of noise it writes verses that sound like it."""
_MOST, _APART, _NEAR = 6, 3.0, 8.0
"""Words, the seconds between two of them, and those to the surah's own words, on one side at least. No reason is known
for the numbers."""


def without_words_of_other_surahs(words: list[Word], recording: Recording) -> list[Word]:
    if recording.surah is None:
        return words
    words = in_time(words)
    recited = recording.recited(words)
    is_own = [recording.quran.verse(word.number)[0] == recording.surah for word in recited]
    gone = set[Word]()
    first = 0
    while first < len(recited):
        end = first + 1
        if is_own[first]:
            first = end
            continue
        while end < len(recited) and not is_own[end] and recited[end].start - recited[end - 1].end <= _APART:
            end += 1
        run = recited[first:end]
        is_near = (first > 0 and run[0].start - recited[first - 1].end <= _NEAR) or (
            end < len(recited) and recited[end].start - run[-1].end <= _NEAR
        )
        if is_near and _is_misheard(run, recording):
            gone |= {*run}
        first = end
    return [word for word in words if word not in gone]


def _is_misheard(run: Sequence[Word], recording: Recording) -> bool:
    if len(run) > _MOST or any(word.by in PROVEN for word in run) or _has_whole_verse(run, recording):
        return False
    return not recording.readings.are_a_part([word.number for word in run], run[0].start, run[-1].end)


def _has_whole_verse(run: Sequence[Word], recording: Recording) -> bool:
    """Then it was recited: the first surah before another one in a prayer."""
    there = defaultdict(set)
    for word in run:
        there[recording.quran.verse(word.number)].add(word.number)
    return any(len(numbers) == recording.quran.length[verse] for verse, numbers in there.items())
