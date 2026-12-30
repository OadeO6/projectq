"""Rules for words that cannot stand where they are, or not as what they are, whatever put them there."""

import unicodedata
from collections.abc import Sequence
from dataclasses import replace

from projectq_engine.listening.passes.foreign import PROVEN
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import GAPS, IN_FORMULA, LEAPS, LETTERS, OPENING, SEARCH, Passage, Word, in_time
from projectq_engine.listening.writing import ROW, read
from projectq_engine.quran import Verse

_IN_27 = (27, 30)
_WITH_FORMULA: dict[Verse, tuple[str, int, int]] = {_IN_27: ("basmala", 0, 5), (16, 98): ("istiadha", 1, 5)}
"""The two verses in which words of a formula stand: which one, how many of its words come before those of the verse,
and the place in the verse of the first."""
_SOON = 8.0
"""Seconds from the words before them. No reason is known for the numbers in this file, unless one is given."""


def with_formulas_in_verses(words: list[Word], recording: Recording) -> list[Word]:
    """What was found as a formula is the end of the verse, if at least two of the words before it are there. The passes
    that complete a verse lay its own words over the same sound."""
    quran = recording.quran
    recited = recording.recited(words)
    gone, found = set[Word](), list[Word]()
    for verse, (name, before, place) in _WITH_FORMULA.items():
        head = [w for w in recited if quran.verse(w.number) == verse and quran.places[w.number].word < place]
        if len(head) < 2:
            continue
        last = max(head, key=lambda word: word.start)
        formula, first = quran.formulas[name], quran.start[verse] + place - 1
        said = in_time(word for word in words if word.number in formula)
        in_verse = [
            word
            for word in said
            if word.number - formula[0] >= before and last.start + 0.2 <= word.start <= last.end + _SOON
        ]
        for word in in_verse:
            number = first + word.number - formula[0] - before
            there = [w.start for w in (*recited, *found) if w.number == number]
            if not any(word.start - 1.0 <= start <= word.end + 1.0 for start in there):
                found.append(Word(number, word.start, word.end, IN_FORMULA))
        if not in_verse:
            continue
        gone |= {*in_verse}
        gone |= {
            word  # it is a word of the verse that was heard twice
            for word in said
            if word.number - formula[0] < before and any(word.shared_with(other) >= 0.5 * word.length for other in head)
        }
        begins = min(word.start for word in in_verse)
        for word in head:
            if word.start < begins < word.end:
                gone.add(word)
                found.append(replace(word, end=begins))
                recited = [*(other for other in recited if other is not word), found[-1]]
    return in_time([*(word for word in words if word not in gone), *found]) if gone else words


_SHORT, _LONG, _INSIDE = 0.15, 0.4, 0.6
"""Seconds of a word that is no word inside one of so many, and the part of it that is inside."""


def without_words_in_words(words: list[Word], recording: Recording) -> list[Word]:
    """A word of another verse that lasts a tenth of a second inside a long one is the same sound, heard twice. And
    where the names of letters were found, what the main model wrote there is their sound."""
    words = in_time(words)
    recited = recording.recited(words)
    gone = set[Word]()

    def of_another_verse(word: Word) -> list[Word]:
        verse = recording.quran.verse(word.number)
        return [w for w in recited if w not in gone and recording.quran.verse(w.number) != verse]

    for word in recited:
        if word.length >= _LONG and word not in gone:
            gone |= {
                other
                for other in of_another_verse(word)
                if other.by not in PROVEN
                and 0 < other.length < _SHORT
                and other.shared_with(word) >= _INSIDE * other.length
            }
    for word in recited:
        if word.by in (LETTERS, OPENING):
            gone |= {
                other
                for other in of_another_verse(word)
                if other.by in (SEARCH, GAPS, LEAPS)
                and other.length > 0
                and other.shared_with(word) >= _INSIDE * other.length
            }
    return [word for word in words if word not in gone]


_NO_BASMALA = 9
_IN_BASMALA = "بسم"


def without_unannounced_surahs(words: list[Word], recording: Recording) -> list[Word]:
    """Nobody goes on from one surah into the next without the basmala. So words that a pass added there, because the
    text goes on, were not said. (After the end of the second surah the imam bowed, and 3:1-2 was captioned.)"""
    quran = recording.quran
    words = in_time(words)
    gone = set[Word]()
    for n, word in enumerate(words):
        surah, ayah, place = quran.places[word.number]
        if word.by == SEARCH or word in gone or surah <= 1 or surah == _NO_BASMALA or (ayah, place) != (1, 1):
            continue
        last = next((w for w in reversed(words[:n]) if w not in gone and quran.places[w.number].surah >= 0), None)
        if last is None or last.number != word.number - 1 or _is_announced(last, word, recording):
            continue
        gone |= _added_from(n, words, recording)
    return [word for word in words if word not in gone]


def _is_announced(last: Word, word: Word, recording: Recording) -> bool:
    stretch = recording.numbers[max(0, int(last.start / ROW)) : int((word.start + 0.3) / ROW)]
    text = "".join(word.text for word in read(stretch, recording.writing)) if len(stretch) else ""
    return _IN_BASMALA in "".join(sign for sign in text if unicodedata.category(sign).startswith("L"))


def _added_from(first: int, words: Sequence[Word], recording: Recording) -> set[Word]:
    """The first word and those of its surah after it that passes added."""
    run = [words[first]]
    for word in words[first + 1 :]:
        same = recording.quran.same_surah(word.number, run[0].number)
        if word.by == SEARCH or not same or word.number < run[-1].number:
            break
        run.append(word)
    return {*run}


# The basmala, once more

_BEFORE_FATIHA, _BEFORE_REST = 4.0, 1.5


def with_basmala_as_verse(passages: list[Passage], recording: Recording) -> list[Passage]:
    """It is the first verse of the first surah where that goes on, and the end of 27:30 after its other words."""
    quran = recording.quran
    basmala = quran.formulas["basmala"]
    for n, passage in enumerate(passages):
        if passage.words[0].number not in basmala:
            continue
        before, after = passages[n - 1] if n else None, passages[n + 1] if n + 1 < len(passages) else None
        first = None
        if after and after.words[0].number == quran.start[(1, 2)] and after.start - passage.end < _BEFORE_FATIHA:
            first = quran.start[(1, 1)]
        elif (
            before and before.words[-1].number == quran.start[_IN_27] + 3 and passage.start - before.end < _BEFORE_REST
        ):
            first = quran.start[_IN_27] + 4
        if first is not None:
            passage.formula = ""
            for place, word in enumerate(passage.words):
                word.number = first + place
    return passages
