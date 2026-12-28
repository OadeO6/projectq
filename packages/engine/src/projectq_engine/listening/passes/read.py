"""Asks the reading model about every stretch of sound that has no word: it hears words in long sung notes, where the
main model hears no letters.

What it writes is looked up near the words around the stretch first, and is taken when it goes on from them or leads to
them. Where nothing fits there, it only names verses, from anywhere in the Quran, and the main model must hear them.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from projectq_engine.listening.likelihood.spots import Spot
from projectq_engine.listening.passes.recording import Recording, first_after, last_before
from projectq_engine.listening.passes.runs import LAST_LETTER, Bar, Match, joined
from projectq_engine.listening.sound.flow import Interval
from projectq_engine.listening.texts import alike
from projectq_engine.listening.words import READ, Word, in_time
from projectq_engine.listening.writing import ROW, Symbols

_BEFORE, _HELD = 0.15, 0.5
"""Seconds before and after a word that are its own."""
_SHORTEST = 0.8
_MOST_IN_TEN_MINUTES = 24
_AROUND = 1.5
"""Seconds on both sides that are read with a stretch."""
_FEWEST_LETTERS = 8
"""No reason is known for this number and the two before it."""

_NEAR = 4.0
"""Seconds around what is read. The words that begin there say where to look: from 14 words before them to 25 after."""
_BACK, _ON = 14, 25
_LEAST_HITS = 5
_ENOUGH = [(9, 0.6), (6, 0.75), (12, 0.4)]
"""Hits, and the part of the text that they must explain. Twelve in a row are enough also where the rest is garbled."""
_MOST_WORDS = 14
_SLOWEST, _FASTEST = 1.0, 14.0
"""Letters in a second."""
_ONCE_MORE, _NOT_LATER = 4, 10
"""Words back from the last one. The text may begin with up to 4 that were found already; and a reciter goes back up to
10 when he repeats."""
_OTHERS = 24
"""Stretches that a match is held against (`Spots`)."""
_HEARD, _LIKELY, _HEARD_WELL = 1.0, -5.0, 3.0
"""How much words must stand out for their times to be taken from the main model, how likely they must be, and how much
they must stand out if they are not, because they are sung."""
_EARLIER_BY, _EARLIER_LIKELY = 1.0, 0.5
"""How much more words must stand out, and be likely, if they are to begin in the held end of the word before."""

_BASMALAS = {(1, 1), (27, 30)}
"""Verses that are found as a formula."""
_NAMED, _MOST_NAMED = 0.6, 4
"""Of the votes for the best verse, and verses. Verses that share a phrase have nearly the same votes, and a letter more
or less turns the order (98:8 and 20:75 had 16 each). So the main model decides between them."""
_BAR = Bar(likely=-4.0, stands_out=2.5, stricter=False)
_ONE_MORE = 3.0
"""How much better one word more must go on than others would (`Fit.of_more`)."""
_CLEARLY_BETTER = 1.0
"""How much more a place must stand out that was not named, but has the same first three words."""
_A_TIE = 0.3
"""If two places differ by less, the one with more votes is taken."""


def with_read_words(words: list[Word], recording: Recording) -> list[Word]:
    found = list(words)
    stretches = recording.without_word(words, _BEFORE, _HELD, _SHORTEST)
    seen = Counter[int]()
    for stretch in stretches:
        seen[int(stretch[0] // 600)] += 1  # so the end of a long recording is looked at like its beginning
        if seen[int(stretch[0] // 600)] > _MOST_IN_TEN_MINUTES:
            continue
        read = max(0.0, stretch[0] - _AROUND), min(recording.length, stretch[1] + _AROUND)
        text = recording.readings.of_stretch(*read)
        letters = recording.writing.letters_in(text)
        if len(letters) >= _FEWEST_LETTERS:
            new = _near_others(stretch, read, letters, found, recording) or _anywhere(stretch, text, letters, recording)
            found += [Word(*timed, READ) for timed in new]
    return in_time(found)


Timed = tuple[int, float, float]


# Near the words that are there


def _near_others(
    stretch: Interval, read: Interval, text: Symbols, words: Sequence[Word], recording: Recording
) -> list[Timed]:
    quran = recording.quran
    recited = recording.recited(words)
    near = [word for word in recited if read[0] - _NEAR <= word.start <= read[1] + _NEAR]
    if not near:
        return []
    surah = recording.surah_of(near)
    numbers = [word.number for word in near if quran.verse(word.number)[0] == surah]
    whole = quran.surah(numbers[0])
    first, last = max(min(numbers) - _BACK, whole[0]), min(max(numbers) + _ON, whole[-1])
    runs = [
        run
        for run in recording.texts.runs(text, first, last, _LEAST_HITS)
        if any(run.hits >= hits and run.share(text) >= share for hits, share in _ENOUGH)
    ]
    there = {word.number for word in words if read[0] - 0.2 <= word.start <= read[1] + 0.2}
    before, after = last_before(recited, stretch[0] + 0.3), first_after(recited, stretch[1] - 0.3)
    for run in sorted(runs, key=lambda run: -run.hits)[:2]:
        new = _first_part([number for number in range(run.first, run.last + 1) if number not in there][:_MOST_WORDS])
        if new and quran.run(new[0], len(new)):
            new = _placed(new, before, after, stretch, recording)
            letters = sum(len(recording.writing.letters(number)) for number in new)
            seconds = max(0.3, stretch[1] - stretch[0])
            if new and not recording.said_beside(new, words, *stretch) and _SLOWEST <= letters / seconds <= _FASTEST:
                timed = _timed(new, before, stretch, text, words, recording)
                return [(number, start, max(end, start + LAST_LETTER)) for number, start, end in timed]
    return []


def _first_part(numbers: list[int]) -> list[int]:
    """Up to the first word that is missing."""
    return [number for n, number in enumerate(numbers) if number == numbers[0] + n]


def _placed(
    new: list[int], before: Word | None, after: Word | None, stretch: Interval, recording: Recording
) -> list[int]:
    """The words as those around them want them: at the place nearest to them where the same words stand, without what
    was said just before. None if they go on from nothing and lead to nothing."""
    quran = recording.quran
    if len(new) >= 3 and (before or after):

        def away(first: int) -> float:
            """In words, from where they would go on or lead to."""
            found = [abs(first - before.number - 1)] if before and quran.same_surah(before.number, first) else []
            if after and quran.same_surah(after.number, first):
                found.append(abs(first + len(new) - after.number))
            return min(found, default=10**6)

        places = [new[0]]
        for first in recording.texts.elsewhere(new):
            run = quran.run(first, len(new))
            if run and all(recording.writing.same_letters(a, b) for a, b in zip(run, new, strict=True)):
                places.append(first)
        first = min(places, key=away)
        new = list(range(first, first + len(new)))
    one_sound = before is not None and recording.goes_on(before.end, stretch[0])
    if before and one_sound:
        while new and before.number - _ONCE_MORE <= new[0] <= before.number:
            new = new[1:]
    if not new or not quran.run(new[0], len(new)):
        return []
    if before and quran.same_surah(before.number, new[0]):
        if new[0] == before.number + 1 or (before.number - _NOT_LATER <= new[0] <= before.number and not one_sound):
            return new
    if after and quran.same_surah(after.number, new[0]):
        if new[-1] == after.number - 1 or new[0] <= after.number <= new[-1] + 1:
            return new
    return []


def _timed(
    new: list[int],
    before: Word | None,
    stretch: Interval,
    text: Symbols,
    words: Sequence[Word],
    recording: Recording,
) -> list[Timed]:
    with_one_before = _with_word_before(new, before, stretch, text, words, recording)
    if with_one_before:
        return with_one_before
    spot = _heard(new, before, stretch, recording)
    if spot.stands_out >= _HEARD and (spot.likely >= _LIKELY or spot.stands_out >= _HEARD_WELL):
        return _by_rows(new, spot.rows, recording)
    return _spread(new, stretch, recording)


def _heard(new: list[int], before: Word | None, stretch: Interval, recording: Recording) -> Spot:
    """Where the main model hears these words. Half a second after a word is taken for its end, but the next one may
    begin there: earlier beginnings are tried, and taken only if the words stand out much more so."""
    start, end = stretch
    numbers, letters = recording.beside_formulas, joined(recording.runs.letters(new))
    here = best = recording.spots.between(numbers, start - 0.1, end + 0.1, letters, _OTHERS, least=1)
    if not here.rows or not before or start - before.end <= 0.12:
        return here
    since = start - 0.2
    earliest = max(before.end - 0.05, start - 0.1 - _HELD - 0.2)
    first_row, best_first_row = int(max(0, start - 0.1) / ROW), int(max(0, start - 0.1) / ROW)
    while since >= earliest - 1e-9:
        spot = recording.spots.between(numbers, since, end + 0.1, letters, _OTHERS, least=1)
        if spot.stands_out > best.stands_out + 1e-9:
            best, best_first_row = spot, int(max(0, since) / ROW)
        since -= 0.1
    earlier = (
        best_first_row != first_row
        and best.stands_out >= here.stands_out + _EARLIER_BY
        and best.likely >= here.likely + _EARLIER_LIKELY
    )
    return best if earlier else here


def _with_word_before(
    new: list[int],
    before: Word | None,
    stretch: Interval,
    text: Symbols,
    words: Sequence[Word],
    recording: Recording,
) -> list[Timed]:
    """The reading model garbles the first word of a stretch, and then it is not among the words that were found. If the
    text has about as many letters more before these as the word before them has, and there is room for it in the sound,
    it was said (39:55:8, `min` before `qabli`)."""
    quran, writing, start = recording.quran, recording.writing, stretch[0]
    missing = new[0] - 1
    more = alike(joined(recording.runs.letters(new)), text).before
    if more < 2 or missing < 0 or quran.verse(missing) != quran.verse(new[0]):
        return []
    if before and before.number == missing and start - before.end < 1.0:
        return []
    for word in words:
        if word.number == missing:
            just_before = word.end <= start + 0.2 and start - word.end < 8.0 and recording.goes_on(word.end, start)
            if just_before or 0 <= word.start - start < 0.3:
                return []
    count = len(writing.letters(missing))
    if abs(more - count) > max(2, round(0.3 * count)):
        return []
    longer = [missing, *new]
    letters = joined(recording.runs.letters(longer))
    spot = recording.spots.between(recording.beside_formulas, start - 0.1, stretch[1] + 0.1, letters, _OTHERS)
    if not spot.rows:
        return []
    room = spot.rows[count] * ROW - start
    if spot.stands_out < _HEARD or not max(0.2, 0.1 * count) <= room <= 0.5 * count + 0.8:
        return []
    (number, begins, ends), *others = _by_rows(longer, spot.rows, recording)
    return [(number, min(begins, start + 0.1), ends), *others]


def _by_rows(words: Sequence[int], rows: Sequence[int], recording: Recording) -> list[Timed]:
    letters = [len(recording.writing.letters(number)) for number in words]
    return Match(range(words[0], words[-1] + 1), 0, 0, letters, [*rows]).times()


def _spread(words: Sequence[int], stretch: Interval, recording: Recording) -> list[Timed]:
    """Nobody hears where they are: they share the sound, by their letters."""
    start, end = stretch
    counts = [len(recording.writing.letters(number)) for number in words]
    parts = [(max(a, start), min(b, end)) for a, b in recording.flow.units(0.12) if min(b, end) - max(a, start) > 0.05]
    sound = sum(b - a for a, b in parts) or max(0.3, end - start)
    speed = max(3.0, min(10.0, sum(counts) / sound))
    seconds = min(sound, sum(counts) / speed)
    found = []
    now = start + 0.1
    for number, count in zip(words, counts, strict=True):
        length = seconds * count / sum(counts)
        found.append((number, now, now + length))
        now += length
    return found


# Anywhere in the Quran


@dataclass(frozen=True)
class _Named:
    match: Match
    votes: int


def _anywhere(stretch: Interval, text: str, letters: Symbols, recording: Recording) -> list[Timed]:
    """Several verses that the text could be from, and the one that the main model hears best."""
    quran = recording.quran
    named = recording.tables.candidates.places_of(text)
    if not named:
        return []
    found = []
    for verse, votes in [n for n in named if n[1] >= _NAMED * named[0][1]][:_MOST_NAMED]:
        if verse in _BASMALAS:
            continue
        numbers = quran.numbers(verse)
        first, last = max(quran.start[(verse[0], 1)], numbers.start - 3), numbers.stop + 3
        runs = sorted(recording.texts.runs(letters, first, last, 6), key=lambda run: -run.hits)
        if runs:
            words = quran.run(runs[0].first, min(_MOST_WORDS, runs[0].last - runs[0].first + 1))
            match = _best_part(words, stretch, recording) if words and len(words) >= 3 else None
            if match:
                found.append(_Named(match, votes))
    if not found:
        return []

    # The words may stand elsewhere too, and go on differently there: "He created man from ..." (16:4, 55:14, 96:2).
    best = max(found, key=lambda f: (f.match.stands_out, f.votes)).match
    if len(best.words) >= 3:
        for first in recording.texts.elsewhere(best.words):
            if first == best.words[0]:
                continue
            for count in range(len(best.words), min(_MOST_WORDS, len(best.words) + 6) + 1):
                words = quran.run(first, count)
                if words is None:
                    break
                other = _match([words], stretch, recording)
                if other and other.stands_out >= best.stands_out + _CLEARLY_BETTER:
                    found.append(_Named(other, 0))
    most = max(f.match.stands_out for f in found)
    tied = [f for f in found if f.match.stands_out >= most - _A_TIE]
    chosen = max(tied, key=lambda f: (f.votes, f.match.stands_out)).match
    start, end = stretch
    return [(number, max(s, start - 0.1), max(min(e, end + 0.1), s + LAST_LETTER)) for number, s, e in chosen.times()]


def _match(runs: Sequence[range], stretch: Interval, recording: Recording) -> Match | None:
    start, end = stretch[0] - 0.1, stretch[1] + 0.1
    return recording.runs.best(recording.beside_formulas, start, end, [(run, 0) for run in runs], _BAR)


def _best_part(words: range, stretch: Interval, recording: Recording) -> Match | None:
    """All of these words, or as many as are in this stretch: the text was read from more than it."""
    match = _match([words], stretch, recording)
    if match:
        return match
    count = len(words)
    parts = [words[i:j] for i in range(count) for j in range(i + min(3, count), count + 1)]
    match = _match(parts, stretch, recording)
    if not match:
        return None
    # A short part stands out most. It gets more words as long as each of them goes on better than others would.
    numbers, longer = recording.beside_formulas, match.words
    first, end = max(0, int((stretch[0] - 0.2) / ROW)), min(len(numbers), int((stretch[1] + 0.2) / ROW) + 1)
    while longer[-1] < words[-1]:
        so_far = joined(recording.runs.letters(longer))
        more = recording.writing.letters(longer[-1] + 1)
        if recording.fit.of_more(numbers[first:end], so_far, more, at_end=True) < _ONE_MORE:
            break
        longer = range(longer[0], longer[-1] + 2)
    return (_match([longer], stretch, recording) if longer != match.words else None) or match
