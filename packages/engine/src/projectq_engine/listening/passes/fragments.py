"""Takes out words that nothing around them speaks for, if the sound does not prove them.

A few words of a verse that stand alone are a quotation, or a phrase of a prayer that sounds like the verse: "by Your
mercy, O Most Merciful" was taken for 7:151 three times. Of the four such fragments in 551 recordings none was right.
"""

from collections.abc import Sequence

from projectq_engine.listening.decoding.labels import place_phrases
from projectq_engine.listening.likelihood.fit import gained
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import Word, in_time
from projectq_engine.listening.writing import rows

_MOST = 5
_TOGETHER, _AT_THE_EDGE = 3.0, 1.5
"""Seconds between two words, and to the beginning or the end of the recording, which may cut a verse."""
_AROUND, _LOOKED_AT = 20.0, 8
"""Seconds, and words, in which nothing of this verse or its neighbours is said."""
_NOT_SAID, _STANDS_OUT = -4.0, 3.0
"""What a word may cost for each letter (`gained`; words that are said cost up to 3.2, others 5 and more), and how much
the fragment must stand out."""


def without_unproven_fragments(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    recited = recording.recited(words)
    gone: set[Word] = set()
    first = 0
    while first < len(recited):
        end = first + 1
        while end < len(recited) and _goes_on(recited[end - 1], recited[end], recording):
            end += 1
        around = recited[max(0, first - _LOOKED_AT) : first] + recited[end : end + _LOOKED_AT]
        fragment = recited[first:end]
        if _stands_alone(fragment, around, recording) and not _is_proven(fragment, recording):
            gone |= {*fragment}
        first = end
    return [word for word in words if word not in gone]


def _goes_on(last: Word, word: Word, recording: Recording) -> bool:
    quran = recording.quran
    same = word.number == last.number + 1 and quran.verse(word.number) == quran.verse(last.number)
    return same and word.start - last.end < _TOGETHER


def _stands_alone(fragment: Sequence[Word], around: Sequence[Word], recording: Recording) -> bool:
    quran, first, last = recording.quran, fragment[0], fragment[-1]
    if len(fragment) > _MOST or (quran.begins_verse(first.number) and quran.ends_verse(last.number)):
        return False
    if first.start < _AT_THE_EDGE or last.end > recording.length - _AT_THE_EDGE:
        return False
    surah, ayah = quran.verse(first.number)
    return not any(
        quran.places[word.number].surah == surah
        and abs(quran.places[word.number].ayah - ayah) <= 1
        and word.end > first.start - _AROUND
        and word.start < last.end + _AROUND
        for word in around
    )


def _is_proven(fragment: Sequence[Word], recording: Recording) -> bool:
    since, until = rows(fragment[0].start - 0.1, fragment[-1].end + 0.1)
    stretch = recording.beside_formulas[since:until]
    numbers = [word.number for word in fragment]
    letters_of = recording.writing.letters_of
    together = letters_of(numbers)
    if len(stretch) < len(together):
        return False
    if len(numbers) > 1:
        for n in range(len(numbers)):
            if gained(stretch, letters_of(numbers[:n] + numbers[n + 1 :]), together) <= _NOT_SAID:
                return False
    return recording.fit.stands_out(stretch, together) >= _STANDS_OUT


def without_words_in_formulas(words: list[Word], recording: Recording) -> list[Word]:
    """A word in the time of a word of a formula is misheard. (The letters that open a surah were not found once,
    because words stood in the basmala before them.) Then phrases are placed again: words around them have changed."""
    quran = recording.quran
    formulas = [(word.start, word.end) for word in words if quran.is_formula(word.number)]
    left = [
        word
        for word in words
        if quran.is_formula(word.number) or not any(start < word.middle < end for start, end in formulas)
    ]
    place_phrases(left, quran, recording.writing)
    return left
