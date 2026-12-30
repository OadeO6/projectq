"""What is said before the verses begin.

A reciter may begin with the isti'adha, then the basmala, and then the names of letters that open some surahs. All
three are short, and the search looks for verses. So the sound before a recitation is explained from the back, by what
can stand there: first the letters, if the verse is one that they come before, then the basmala, then the isti'adha.
"""

import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise

from projectq_engine.listening.likelihood.spots import Spot
from projectq_engine.listening.passes.recording import UNIT_PAUSE, WRITTEN, Recording
from projectq_engine.listening.passes.runs import by_letters
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.texts import alike
from projectq_engine.listening.words import (
    FORMULAS,
    LETTERS,
    Word,
    as_passages,
    as_words,
    in_time,
    times,
)
from projectq_engine.listening.writing import ROW, Symbols
from projectq_engine.quran import Quran

# The first word of the first surah, alone

_SOON, _AFTER_BASMALA = 1.5, 6.0
"""Seconds. No reason is known for the two."""


def without_lone_fatiha(words: list[Word], recording: Recording) -> list[Word]:
    """After a basmala the search goes on with the first surah, whose second verse begins `al-hamdu`. The names of
    letters that begin other surahs sound like that: `Ha-Mim` (41:1) was captioned so. Whoever recites the first surah
    says the next word too. So where it does not follow, the word stays only if both models that write words write it.
    """
    quran = recording.quran
    al_hamdu = quran.start[(1, 2)]
    recited = in_time(recording.recited(words))
    wrong = set()
    for n, word in enumerate(recited):
        after = recited[n + 1] if n + 1 < len(recited) else None
        if word.number != al_hamdu or word.by in WRITTEN:
            continue
        if after and after.number == al_hamdu + 1 and after.start - word.end <= _SOON:
            continue
        basmala = [w for w in recited[max(0, n - 5) : n] if quran.verse(w.number) == (1, 1)]
        if any(0 <= word.start - w.end <= _AFTER_BASMALA for w in basmala) and not recording.readings.are_written(
            [word.number], [0], word.start, word.end
        ):
            wrong.add(word)
    return [word for word in in_time(words) if word not in wrong]


# What stands before a recitation

_ENOUGH = 3
"""Words of a part that is a recitation."""
_NEW, _LOOKED_AT = 3.0, 45.0
"""Seconds without a word before a recitation that begins anew, and how many of them are looked at. No reason is known
for the three."""
_NO_BASMALA = 9
"""The surah that begins without one."""


def with_openings(words: list[Word], recording: Recording) -> list[Word]:
    quran = recording.quran
    passages = as_passages(words, quran)
    known = [passage for passage in passages if passage.formula]
    parts = [part for passage in passages if not passage.formula for part in _by_surah(passage.words, quran)]
    parts = [part for part in parts if len(part) >= _ENOUGH]
    found = list(words)
    end_before = 0.0
    surah_before = None
    for part in parts:
        first, start = part[0].number, part[0].start
        surah, ayah, word = quran.places[first]
        # The basmala between two surahs is looked for also when no time is left for it: the word before may hide it.
        opens = ayah == 1 and word <= 2 and surah_before not in (None, surah)
        if end_before == 0 or start - end_before >= _NEW or opens:
            since = max(end_before, start - _LOOKED_AT)
            formulas = [passage for passage in known if since - 0.5 <= passage.start < start]
            units = [
                (a, b)
                for a, b in recording.flow.units(UNIT_PAUSE)
                if since + 0.2 < b <= start + 0.1
                and not a <= start + 0.05 <= b + 0.1  # the verse's own
                and not any(formula.start - 0.1 <= (a + b) / 2 <= formula.end + 0.1 for formula in formulas)
            ]
            if units:
                before = _Before(first, start, since, units, {formula.formula for formula in formulas})
                found = _explained(before, found, recording)
        end_before, surah_before = part[-1].end, surah
    return in_time(found)


def _by_surah(words: Sequence[Word], quran: Quran) -> list[list[Word]]:
    """A passage may go on into the next surah. The basmala of that one stands between them."""
    parts = [[words[0]]]
    for last, word in pairwise(words):
        if quran.same_surah(last.number, word.number):
            parts[-1].append(word)
        else:
            parts.append([word])
    return parts


@dataclass
class _Before:
    """The sound before a recitation."""

    first: int
    """The word that the recitation begins with."""
    start: float
    since: float
    units: list[Interval]
    """What is not explained yet."""
    known: set[str]
    """The formulas that were found in it before."""


def _explained(before: _Before, words: list[Word], recording: Recording) -> list[Word]:
    """Words that were found in the sound of a formula are misheard, and go. engine1-fork means to spare those of the
    recitation before, and does not: they go too, if no pause is between them and the formula (docs/engine.md)."""
    quran = recording.quran

    def without_misheard(start: float, end: float) -> list[Word]:
        return [
            word
            for word in words
            if quran.is_formula(word.number) or word.by == LETTERS or not start - 0.2 <= word.start <= end
        ]

    letters = _letters_before(before.first, quran)
    if letters is not None and not _is_there([letters], before.since, before, words):
        said = _letters_heard(letters, before, recording) or _letters_read(letters, before, recording)
        if said:
            words = [*words, said]

    surah, ayah = quran.verse(before.first)
    if "basmala" not in before.known and surah != _NO_BASMALA and (surah, ayah) != (1, 1) and before.units:
        last = before.units[-1][1]
        formula = _formula_heard("basmala", [(start, last) for start, _ in before.units], recording)
        if formula:
            words = [*without_misheard(*formula.room), *formula.words]
            before.units = [unit for unit in before.units if unit[0] < formula.room[0]]
        else:
            formula = _formula_read("basmala", before.units, _READ, recording)
            if formula:
                words = [*without_misheard(*formula.room), *formula.words]
                before.units = [unit for unit in before.units if unit != formula.room]

    if "istiadha" not in before.known and before.units:
        rooms = [(start, end) for n, (start, _) in enumerate(before.units) for _, end in reversed(before.units[n:])]
        formula = _formula_heard("istiadha", rooms, recording)
        if not formula:
            basmala = _is_there(quran.formulas["basmala"], before.since - 0.5, before, words)
            formula = _formula_read("istiadha", _right_before(basmala, before.units), _READ_WEAKLY, recording)
        if formula:
            words = [*without_misheard(*formula.room), *formula.words]
    return words


def _is_there(numbers: Iterable[int], since: float, before: _Before, words: Sequence[Word]) -> list[Word]:
    """Those of these words that were found before the recitation."""
    return [word for word in words if word.number in numbers and since <= word.start < before.start]


# The letters that open a surah

_NAMES = {
    "ا": "ألف",
    "ل": "لام",
    "م": "ميم",
    "ر": "را",
    "ص": "صاد",
    "ك": "كاف",
    "ه": "ها",
    "ي": "يا",
    "ع": "عين",
    "ط": "طا",
    "س": "سين",
    "ح": "حا",
    "ق": "قاف",
    "ن": "نون",
}
"""How each of them is said."""
_ONE_WORD = {"يس": "ياسين"}
"""The model writes these two names as one word too."""
_SURAHS = [2, 3, 7, *range(10, 16), 19, 20, *range(26, 33), 36, 38, *range(40, 47), 50, 68]
"""Those that begin with letters. The 42nd has them in its second verse too."""

_OTHERS = 24
"""Stretches of the Quran that letters are held against (`Spots`)."""
_STAND_OUT, _LIKELY = 2.5, -4.0
"""What the names must reach. No reason is known for the two."""
_SHORTEST = 0.5
_LONGEST, _RIGHT_BEFORE = 6.0, 1.7
"""Seconds of a unit, and to the verse after it, with which the unit is the letters even if the names are not heard
well: nothing else is said there."""
_AWAY = 3.0
"""Seconds. In echo and noise the quiet end of a held letter is lost, and the verse seems further away."""
_APART, _LONGEST_ROW = 1.0, 20.0
"""Seconds between two names that are said with a pause, and of all of them."""
_QUIET = 0.8
"""Seconds around a unit in which the quiet beginning and end of a held letter may lie: the same letters stand out by
0.5 in a unit, and by 2.9 with this around it."""
_LONGEST_READ = 12.0


def _letters_before(first: int, quran: Quran) -> int | None:
    """The word of letters that is said right before this one, or before the word that was lost before it."""
    surah, ayah, word = quran.places[first]
    if word > 2:
        return None
    verse = (surah, ayah - 1) if ayah > 1 else (surah, 1)
    if ayah > 1 and quran.length[verse] > 1 or ayah == 1 and word == 1:
        return None
    letters = quran.start[verse]
    return letters if is_letters(letters, quran) else None


def is_letters(number: int, quran: Quran) -> bool:
    """Is this word the letters that open a surah? They are said by their names."""
    surah, ayah, word = quran.places[number]
    opens = word == 1 and ((surah, ayah) == (42, 2) or (surah in _SURAHS and ayah == 1))
    return opens and set(_bare(quran.words[number])) <= _NAMES.keys()


def _bare(word: str) -> str:
    return "".join(c for c in word if unicodedata.category(c).startswith("L"))


def _spelled(number: int, recording: Recording) -> list[Symbols]:
    """The ways in which the model may write a word of letters."""
    bare = _bare(recording.quran.words[number])
    written = ["".join(_NAMES[letter] for letter in bare), bare]
    written += [_ONE_WORD[bare]] if bare in _ONE_WORD else []
    return [recording.writing.letters_in(text) for text in written]


def _letters_heard(number: int, before: _Before, recording: Recording) -> Word | None:
    units, verse = before.units, before.start
    start, end = units[-1]
    if end - start < _SHORTEST:
        return None

    def spot(since: float, until: float) -> Spot:
        spots = [
            recording.spots.between(recording.beside_formulas, since, until, letters, _OTHERS)
            for letters in _spelled(number, recording)
        ]
        return max(spots, key=lambda spot: spot.stands_out)

    def placed(spot: Spot, start: float) -> Word:
        first, last = spot.rows[0] * ROW, spot.rows[-1] * ROW + 0.1
        return Word(number, min(first, start + 0.05) if first - start < 1.0 else first, max(last, first + 0.3), LETTERS)

    def enough(spot: Spot) -> bool:
        return bool(spot.rows) and spot.stands_out >= _STAND_OUT and spot.likely >= _LIKELY

    here = spot(start, end)
    if enough(here):
        before.units = units[:-1]
        return placed(here, start)
    if end - start <= _LONGEST and verse - end <= _RIGHT_BEFORE and (not here.rows or here.stands_out >= 0):
        before.units = units[:-1]
        return Word(number, start + 0.05, end - 0.05, LETTERS)
    if verse - end > _AWAY:
        return None
    # With the quiet around it, and then as a row of names with pauses between them.
    n = len(units) - 1
    while n > 0 and units[n][0] - units[n - 1][1] <= _APART and end - units[n - 1][0] <= _LONGEST_ROW:
        n -= 1
    for first in sorted({len(units) - 1, n}, reverse=True):
        start = units[first][0]
        around = spot(max(before.since, start - _QUIET), min(verse - 0.05, end + _QUIET))
        if enough(around):
            before.units = units[:first]
            return placed(around, start)
    return None


def _letters_read(number: int, before: _Before, recording: Recording) -> Word | None:
    """In a held and noisy opening the names are not found, but one of the models that write words may write them."""
    start, end = before.units[-1]
    if not 1.0 <= end - start <= _LONGEST_READ or before.start - end > _AWAY:
        return None
    ways = [letters for letters in _spelled(number, recording) if len(letters) >= 2]
    for text in recording.readings.of_unit_by_both((start, end)):
        written = recording.writing.letters_in(text)
        if len(written) >= 2 and any(_READ.holds(letters, written) for letters in ways):
            before.units = before.units[:-1]
            return Word(number, start + 0.05, end - 0.05, LETTERS)
    return None


# The two formulas

_FORMULA_STANDS_OUT, _FORMULA_LIKELY = 5.0, -5.5
_FORMULA_SHORTEST, _FORMULA_LONGEST = 1.5, 25.0
"""Seconds. No reason is known for the four."""
_TIMES_STAND_OUT, _TIMES_LIKELY = 1.5, -6.0
"""With which the times of a formula that was read are those that the main model gives, and not its letters' share."""
_LEAST_READ = 8
"""Letters of a text."""


@dataclass(frozen=True)
class _Bar:
    """When a text is a formula."""

    of_formula: float
    """The part of the formula's letters that must be in the text."""
    of_text: float
    """And the part of the text's letters that must be the formula's."""
    letters: int = 0
    stands_out: float | None = None
    """What the main model must say, if it is asked."""

    def holds(self, formula: Symbols, text: Symbols) -> bool:
        same = alike(formula, text)
        return same.share >= self.of_formula and same.count / len(text) >= self.of_text and same.count >= self.letters


_READ = _Bar(0.7, 0.7)
_READ_WEAKLY = _Bar(0.4, 0.6, letters=8, stands_out=0.5)
"""For the isti'adha right before a basmala, where nothing else is said. Of 514 units with verses none has so much of
it; the most was 0.42 of its letters."""
_BEFORE_BASMALA, _ISTIADHA_LONGEST = 3.5, 9.0
"""Seconds."""


@dataclass(frozen=True)
class _Formula:
    words: list[Word]
    room: Interval
    """The sound that it explains."""


def _formula_heard(name: str, rooms: Iterable[Interval], recording: Recording) -> _Formula | None:
    """Where the formula stands out most, if it is clear in one of these stretches."""
    letters = recording.letters_as_in_text(recording.quran.formulas[name])
    best = None
    for room in rooms:
        if _FORMULA_SHORTEST <= room[1] - room[0] <= _FORMULA_LONGEST:
            spot = recording.spots.between(recording.beside_formulas, *room, letters, _OTHERS)
            clear = spot.rows and spot.likely >= _FORMULA_LIKELY and spot.stands_out >= _FORMULA_STANDS_OUT
            if clear and (best is None or spot.stands_out > best[0].stands_out):
                best = spot, room
    return _Formula(_timed(name, best[0], recording), best[1]) if best else None


def _formula_read(name: str, units: Sequence[Interval], bar: _Bar, recording: Recording) -> _Formula | None:
    """In the last unit of which a model writes the formula."""
    formula = recording.quran.formulas[name]
    letters = recording.letters_as_in_text(formula)
    for start, end in reversed(units):
        if end - start < _FORMULA_SHORTEST:
            continue
        texts = map(recording.writing.letters_in, recording.readings.of_unit_by_both((start, end)))
        if not any(len(text) >= _LEAST_READ and bar.holds(letters, text) for text in texts):
            continue
        spot = recording.spots.between(recording.beside_formulas, start, end, letters, _OTHERS)
        if bar.stands_out is not None and not (spot.rows and spot.stands_out >= bar.stands_out):
            continue
        if spot.rows and spot.stands_out >= _TIMES_STAND_OUT and spot.likely >= _TIMES_LIKELY:
            return _Formula(_timed(name, spot, recording), (start, end))
        shared = by_letters(formula, start + 0.1, end - start - 0.2, recording.writing)
        return _Formula(as_words(shared, FORMULAS), (start, end))
    return None


def _timed(name: str, spot: Spot, recording: Recording) -> list[Word]:
    words = recording.quran.formulas[name]
    return as_words(times(words, [len(recording.letters_as_in_text([n])) for n in words], spot.rows), FORMULAS)


def _right_before(basmala: Sequence[Word], units: Sequence[Interval]) -> list[Interval]:
    """The last unit before it, if it may be the isti'adha."""
    if not basmala:
        return []
    begins = min(word.start for word in basmala)
    near = [
        (start, end)
        for start, end in units
        if -0.1 <= begins - end <= _BEFORE_BASMALA and _FORMULA_SHORTEST <= end - start <= _ISTIADHA_LONGEST
    ]
    return near[-1:]
