"""What a reciter can do. The search and the models know only which letters fit; a sung last word can read like a whole
verse."""

from collections.abc import Collection, Sequence

from projectq_engine.listening.sound.flow import UNIT_PAUSE, Flow
from projectq_engine.listening.words import Word
from projectq_engine.listening.writing import Writing
from projectq_engine.quran import Quran

SLOWEST, FASTEST = 2.0, 20.0
"""Letters in a second."""
_LONGEST_LETTER, _SHORT_WORD = 1.5, 2.0
"""Seconds. The slowest words measured have 1.35 s for each letter, and any word may last 2 s."""
_FASTEST_THREE_WORDS = 11.0
"""Letters in a second, over three words. In 100 recordings only one in a hundred is faster than 7.7."""


def too_long(words: Sequence[Word], writing: Writing) -> bool:
    """Is one of the words longer than anybody holds it? Then it was laid over a sound that is not it."""
    return any(w.length > max(_SHORT_WORD, _LONGEST_LETTER * len(writing.letters(w.number))) for w in words)


def fast_places(words: Sequence[Word], writing: Writing) -> list[int]:
    """Where three words after one another are faster than anybody recites: the place of the first of them."""
    counts = [len(writing.letters(word.number)) for word in words]
    return [
        n
        for n in range(len(words) - 2)
        if sum(counts[n : n + 3]) / max(words[n + 2].end - words[n].start, 0.05) > _FASTEST_THREE_WORDS
    ]


def too_fast(words: Sequence[Word], writing: Writing) -> bool:
    """Was a long text squeezed over a held note?"""
    return bool(fast_places(words, writing))


def out_of_place(
    found: Sequence[Word],
    words: Sequence[Word],
    flow: Flow,
    quran: Quran,
    writing: Writing,
    replaced: Collection[Word] = (),
) -> bool:
    """Would these words, which only the second model hears, be too fast, or begin two verses or more further on right
    after a word of the same surah, without a breath? `words` are those that were there, `replaced` some that go."""
    if too_fast(found, writing):
        return True
    start = found[0].start
    earlier = [w for w in words if not quran.is_formula(w.number) and w.end <= start + 0.05 and w not in replaced]
    if not earlier:
        return False
    before = max(earlier, key=lambda word: word.end)
    if start - before.end >= 1.0 or flow.pauses_in(before.end, start, UNIT_PAUSE):
        return False
    (surah, ayah), (surah_before, ayah_before) = quran.verse(found[0].number), quran.verse(before.number)
    return surah == surah_before and ayah >= ayah_before + 2
