"""The first words of a surah. Nobody begins a surah with its second word, so where a passage does, the words before it
were said, or the recording begins there. Then there is no sound in front of it.

So these words need the least evidence of all: sound that no word explains, about as long as they take, in which their
letters are not out of the question.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from projectq_engine.listening.decoding.times import outside_pauses
from projectq_engine.listening.likelihood.evidence import LESS_SURE
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound.flow import Interval, of_these, seconds_of, together
from projectq_engine.listening.words import OPENING, Timed, Word, in_time

_WITH_LETTERS = {
    *(2, 3, 7, 10, 11, 12, 13, 14, 15, 19, 20, 26, 27, 28, 29),
    *(30, 31, 32, 36, 38, 40, 41, 42, 43, 44, 45, 46, 50, 68),
}
"""The surahs that open with the names of letters."""
_SHORT_VERSE = 3
"""Words of a first verse that counts as the opening of the second one."""


@dataclass(frozen=True)
class _Bar:
    stands_out: float
    adjacent: float
    """Seconds from the sound to the words after it."""
    back: float = 6.0
    """Seconds before these words in which it is looked for."""


_WORDS = _Bar(stands_out=1.5, adjacent=0.5)
_VERSE = _Bar(stands_out=3.0, adjacent=1.5)
"""For a whole verse. Of 78 passages that begin with a second verse only 2 had the first one before them, and both stood
out by 3.9 or more. All quotations are below 3."""
_LETTERS = _Bar(stands_out=-1.0, adjacent=2.0, back=12.0)
"""Between a basmala and a second verse there can be nothing but the names of the letters. So the models need only not
contradict them."""

_AS_LONG = 0.45
"""The logarithm of by how much the pace may differ from that of the words around."""
_FASTER = 1.6
"""Whoever holds a word or a letter may take any time, but not less than at this times the pace."""
_ONE_SOUND, _AT_LEAST = 0.8, 0.08
"""Seconds between parts of a sound that belong together, and of a word."""
_AROUND = 0.05
_UNSURE = 3.0
"""Words that stand out less get a note."""


def with_surahs_from_the_first_word(words: list[Word], recording: Recording) -> list[Word]:
    # As they will be shown: a basmala that is held over a breath would hide the sound behind it.
    shown = in_time(outside_pauses(words, recording.flow, recording.quran))
    recited = recording.recited(shown)
    found = list(words)
    for n, word in enumerate(recited):
        opening = _before(word, recited[n - 1] if n else None, recited, shown, recording)
        if opening is None:
            continue
        timed, stands_out = opening
        new = [Word(number, round(start, 3), round(end, 3), OPENING) for number, start, end in timed]
        new = [w for w in new if not any(w.number == o.number and abs(w.start - o.start) < 0.01 for o in words)]
        found += new
        if round(stands_out, 1) < _UNSURE:
            recording.inferred += [(word.number, word.start, word.end) for word in new]
    return in_time(found)


def _before(
    word: Word, last: Word | None, recited: Sequence[Word], shown: Sequence[Word], recording: Recording
) -> tuple[list[Timed], float] | None:
    """The words from the beginning of the surah to this one, and how much they stand out."""
    quran, writing = recording.quran, recording.writing
    surah, ayah, place = quran.places[word.number]
    whole_verse = ayah == 2 and place == 1 and quran.length[(surah, 1)] <= _SHORT_VERSE
    if not whole_verse and (ayah != 1 or place == 1):
        return None
    if last and quran.same_surah(last.number, word.number) and last.end <= word.start:
        return None
    missing = range(quran.start[(surah, 1)], word.number)
    basmala = _basmala(word, last, shown, recording) if _are_letters(missing, surah, recording) else None
    bar = _LETTERS if basmala else _VERSE if whole_verse else _WORDS

    taken = [(w.start, w.end) for w in shown]
    ended = [w.end for w in shown if w.end <= word.start + 1e-6 and (w.start, w.end) != (word.start, word.end)]
    parts = recording.free(taken, max([word.start - bar.back, 0.0, *ended]), word.start)
    sounds = [sound for sound in together(parts, _ONE_SOUND) if word.start - sound[1] <= bar.adjacent]
    if not sounds:
        return None
    start, end = sounds[-1]
    parts = [part for part in of_these(parts, sounds[-1:]) if word.start - part[1] <= bar.adjacent]
    pace = recording.pace(recited, word.start)
    if pace is None:
        return None
    faster = len(writing.letters_of(missing)) / seconds_of(parts) / pace
    if faster > _FASTER if whole_verse or basmala else abs(math.log(max(faster, 1e-3))) >= _AS_LONG:
        return None

    by_main, timed = recording.main_hearing.in_parts(missing, parts, _AROUND)
    by_second, _ = recording.second_hearing.in_parts(missing, parts, _AROUND)
    if not timed:
        return None
    stands_out = max(by_main, by_second - LESS_SURE)
    if basmala:
        if not _letters_are_heard(missing, basmala, (start, end), seconds_of(parts), recording):
            return None
        if len(missing) == 1:  # it is held all the time, and not only where its consonants are
            timed = [(missing[0], start, min(end, word.start))]
    too_short = any(until - since < _AT_LEAST for _, since, until in timed)
    if stands_out < bar.stands_out or too_short or timed[-1][2] > word.start + 1e-6:
        return None
    return timed, stands_out


# Only the names of letters


def _are_letters(missing: range, surah: int, recording: Recording) -> bool:
    start = recording.quran.start
    names = [start[(surah, 1)], start[(42, 2)]] if surah == 42 else [start[(surah, 1)]]
    return surah in _WITH_LETTERS and all(number in names for number in missing)


def _basmala(word: Word, last: Word | None, shown: Sequence[Word], recording: Recording) -> Word | None:
    """The last word of the one that was said right before."""
    said = [w for w in shown if w.number in recording.quran.formulas["basmala"] and w.end <= word.start + 1e-6]
    basmala = max(said, key=lambda w: w.end, default=None)
    if basmala is None or word.start - basmala.end > _LETTERS.back:
        return None
    return basmala if last is None or last.end <= basmala.start + 1e-6 else None


_SOON, _MORE, _MORE_BY = 2.0, 1.5, 2
_LONG_ENOUGH, _DENSE = 1.6, 0.25
"""Seconds from the basmala to the letters. By how much more consonants may be heard than they have. Seconds that they
take at least, and consonants in each second of them: a breath or a cough has none. No reason is known for the numbers.
"""


def _letters_are_heard(missing: range, basmala: Word, sound: Interval, seconds: float, recording: Recording) -> bool:
    """Is one of their consonants among those that the main model writes, and are these about as many? An announcement
    between the basmala and the second verse has more."""
    start, end = sound
    heard = [c for _, c in recording.consonants_in(start - 0.1, end + 0.1)]
    own = {consonant for number in missing for consonant in recording.quran.skeletons[number]}
    most = _MORE * len(recording.writing.letters_of(missing)) + _MORE_BY
    return (
        start - basmala.end <= _SOON
        and max(1, _DENSE * seconds) <= len(heard) <= most
        and seconds >= _LONG_ENOUGH
        and any(consonant in own for consonant in heard)
    )
