"""Which passages are quotations. Each limit has a case on both sides of it."""

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.quotations import quotations
from projectq_engine.listening.words import Passage, Word
from projectq_engine.quran import Quran, Verse

Part = tuple[Verse, float, float] | tuple[Verse, float, float, Verse]
"""A passage: its verse, when it begins and ends, and its last verse if that is another one."""
ALL = [(0.0, 400.0)]
"""There is sound all the time."""


def said(quran: Quran, part: Part) -> Passage:
    verse, start, end = part[:3]
    last = part[3] if len(part) == 4 else verse
    numbers = range(quran.start[verse], quran.numbers(last)[-1] + 1)
    each = (end - start) / len(numbers)
    return Passage([Word(number, start + n * each, start + (n + 1) * each) for n, number in enumerate(numbers)])


V4, V5, V6 = (24, 4), (24, 5), (24, 6)
CASES: dict[str, tuple[list[Part], list[tuple[float, float]], list[list[int]]]] = {
    "a verse in a talk": ([(V4, 50, 60)], ALL, [[0]]),
    "six seconds of talk on both sides": ([(V4, 50, 60)], [(43.9, 66.1)], [[0]]),
    "less before it": ([(V4, 50, 60)], [(44.1, 400)], []),
    "less after it": ([(V4, 50, 60)], [(0, 65.9)], []),
    "talk that is further away": ([(V4, 50, 60)], [(0, 44), (50, 400)], [[0]]),
    "talk that is too far away": ([(V4, 50, 60)], [(0, 43.9), (50, 400)], []),
    # How long
    "45 s of one text": ([(V4, 50, 94.9)], ALL, [[0]]),
    "longer: it is recited": ([(V4, 50, 95.1)], ALL, []),
    "several texts may be longer": ([(V4, 50, 80), ((3, 89), 80, 110)], [(0, 50), (110, 400)], [[0, 1]]),
    "but not than three minutes": ([(V4, 50, 140), ((3, 89), 140, 230.1)], [(0, 50), (230.1, 400)], []),
    # Where a surah begins
    "a surah from its beginning": ([((36, 1), 50, 60, (36, 2))], ALL, []),
    "only its first verse": ([((36, 1), 50, 60)], ALL, [[0]]),
    "the first surah, whose first verse was silent": ([((1, 2), 50, 60)], ALL, []),
    "another part of the first surah": ([((1, 3), 50, 60)], ALL, [[0]]),
    # What is around
    "the recitation goes on on both sides": ([((24, 3), 50, 60), (V4, 70, 80), (V5, 90, 100)], ALL, [[0], [2]]),
    "two verses on": ([((24, 3), 50, 60), (V4, 70, 80), (V6, 90, 100)], ALL, [[0], [2]]),
    "three verses on": ([((35, 3), 50, 60), ((35, 6), 70, 80), ((35, 7), 90, 100)], ALL, [[0], [1], [2]]),
    "only on one side": ([((36, 3), 50, 60), (V4, 70, 80), (V5, 90, 100)], ALL, [[0], [1], [2]]),
    # What is one quotation. Six seconds are left beside it, and between two there may be less than that.
    "a hole in the text": ([(V4, 50, 60), (V5, 66, 76)], ALL, [[0, 1]]),
    "too far apart": ([(V4, 50, 60), (V5, 66.1, 76.1)], ALL, [[0], [1]]),
    "back in the text after a hole": ([(V5, 50, 60), (V4, 65.9, 76)], ALL, []),
    "another surah right after it": ([(V4, 50, 60), ((3, 89), 61.5, 70)], [(0, 60), (61.5, 400)], [[0, 1]]),
    "another surah a little later": ([(V4, 50, 60), ((3, 89), 61.6, 70)], [(0, 60), (61.6, 400)], []),
    "a short sound between them": ([(V4, 50, 60), ((3, 89), 61.5, 70)], [(0, 60.7), (61.5, 400)], [[0, 1]]),
    "a word between them": ([(V4, 50, 60), ((3, 89), 61.5, 70)], [(0, 60.9), (61.5, 400)], []),
}


@pytest.mark.parametrize("name", CASES)
def test_what_is_a_quotation(tables: Tables, name: str) -> None:
    parts, units, found = CASES[name]
    passages = [said(tables.quran, part) for part in parts]
    explained = [(word.start, word.end) for passage in passages for word in passage.words]
    assert quotations(passages, explained, units, 400, tables.quran) == found
