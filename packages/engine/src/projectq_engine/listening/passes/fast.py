"""Takes out words that are there faster than anybody recites.

In a sung word the main model writes letters that the search reads as further words, and `with_words_passed_over` then
fills in what seems to be missing. The reading model is asked about the sound of the whole group: a word that it does
not write goes, if it writes another one of the group, so that the text is of this sound at all.
"""

from collections.abc import Sequence

from projectq_engine.listening.decoding.plausible import fast_places
from projectq_engine.listening.likelihood.fit import likelihoods
from projectq_engine.listening.passes.recording import UNIT_PAUSE, WRITTEN, Recording
from projectq_engine.listening.texts import shares
from projectq_engine.listening.words import Word, in_time
from projectq_engine.listening.writing import rows

_AROUND = 0.1
_NOT_WRITTEN, _CLEARLY_WRITTEN = 0.34, 0.6
"""The part of its letters with less than which a word is not in the text, and with which another one is."""
_FEWEST_LETTERS = 4
_A_LETTER = 0.055
"""Seconds. Of the right words 99 in 100 have more for each letter. Such a word has a place of its own, and goes only if
the main model does not hear it there either."""
_ABSENT = -5.0
"""How much less likely the sound becomes with a word that is not in it, for each of its letters. One that is there
costs about nothing."""
_NEIGHBOURS, _NEAR = 4, 4.0
"""Words on each side with which it is asked, and seconds to them."""

_BACK, _SOON = 3, 0.6
"""Words that an excursion goes back at least, and seconds before and after it."""
_SILENT_SKIP, _IN_ONE_FLOW = 9, 0.35
"""A word stays if without it so many words at most are left out, in so many seconds."""


def without_words_too_fast(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    recited = recording.recited(words)
    fast = {n + m for n in fast_places(recited, recording.writing) for m in range(3)}
    excursions = _excursions(recited, recording)
    gone: set[Word] = set()
    group: list[int] = []
    for n in sorted(fast | excursions):
        if group and n != group[-1] + 1:
            gone |= _wrong(group, recited, _is_excursion(group, fast), gone, recording)
            group = []
        group.append(n)
    if group:
        gone |= _wrong(group, recited, _is_excursion(group, fast), gone, recording)
    return [word for word in words if word not in gone]


def _is_excursion(group: Sequence[int], fast: set[int]) -> bool:
    return not any(n in fast for n in group)


def _excursions(recited: Sequence[Word], recording: Recording) -> set[int]:
    """One word or two that jump back, after which the text goes on at once where it was. Nobody recites so: whoever
    goes back goes on from there. (One such case in 4,000 steps from word to word.)"""
    quran, found = recording.quran, set[int]()
    for n in range(1, len(recited) - 1):
        for count in (1, 2):
            if n + count >= len(recited):
                continue
            before, inside, after = recited[n - 1], recited[n : n + count], recited[n + count]
            if (
                all(quran.same_surah(word.number, before.number) for word in (*inside, after))
                and inside[0].number <= before.number - _BACK
                and after.number >= before.number + 1
                and after.number != inside[-1].number + 1
                and inside[0].start - before.end < _SOON
                and after.start - inside[-1].end < _SOON
                and not recording.flow.pauses_in(before.end, after.start, UNIT_PAUSE)
            ):
                found |= {*range(n, n + count)}
    return found


def _wrong(
    places: Sequence[int], recited: Sequence[Word], excursion: bool, gone: set[Word], recording: Recording
) -> set[Word]:
    """The words of this group, by their places, that are not said."""
    group = [recited[n] for n in places]
    writing = recording.writing

    def has_its_place(n: int) -> bool:
        word = recited[n]
        return word.length >= _A_LETTER * len(writing.letters(word.number)) and not _is_absent(n, recited, recording)

    if not excursion and all(has_its_place(n) for n in places if recited[n].by not in WRITTEN):
        return set()  # nothing could go
    start, end = max(0.0, group[0].start - _AROUND), _until(group, recited, recording) + _AROUND
    plain, whole = recording.readings.whole_part(start, end)
    letters = [writing.letters(word.number) for word in group]
    text = writing.letters_in(plain)
    if len(text) < (1 if excursion else _FEWEST_LETTERS):
        return set()
    written = shares(letters, text)
    if max(written) >= _NOT_WRITTEN if excursion else max(written) < _CLEARLY_WRITTEN:
        return set()
    wrong = [
        word
        for word, share in zip(group, written, strict=True)
        if share < _NOT_WRITTEN and word.by not in WRITTEN  # one that was read in another part keeps that witness
    ]
    if not wrong or _leaves_a_skip(group, wrong, recited, gone, recording):
        return set()
    if not excursion:  # the plain text may stop half way
        complete = shares(letters, writing.letters_in(whole))
        stays = {
            word
            for n, word, share in zip(places, group, complete, strict=True)
            if (
                plain != whole
                and share >= _NOT_WRITTEN
                and word.length >= _A_LETTER * len(writing.letters(word.number))
            )
            or has_its_place(n)
        }
        wrong = [word for word in wrong if word not in stays]
    return {*wrong}


def _until(group: Sequence[Word], recited: Sequence[Word], recording: Recording) -> float:
    """The end of its sound: the next word, or the end of the unit. The times of its own words may be wrong."""
    end = group[-1].end
    unit = next((b for a, b in recording.flow.units(UNIT_PAUSE) if a - 0.05 <= end <= b + 0.05), None)
    after = next((word.start for word in recited if word.start >= end - 1e-6 and word not in group), None)
    if unit is None:
        return end
    return max(end, unit if after is None else min(unit, after))


def _is_absent(n: int, recited: Sequence[Word], recording: Recording) -> bool:
    """Is the sound much less likely with this word between its neighbours than without it?"""
    word = recited[n]
    before = [w for w in recited[max(0, n - _NEIGHBOURS) : n] if w.end > word.start - _NEAR]
    after = [w for w in recited[n + 1 : n + 1 + _NEIGHBOURS] if w.start < word.end + _NEAR]
    start = before[0].start if before else word.start - 0.3
    end = after[-1].end if after else word.end + 0.3
    first, stop = rows(start - 0.15, end + 0.15)
    stretch = recording.beside_formulas[first:stop]
    letters_of = recording.writing.letters_of
    others = letters_of(w.number for w in (*before, *after))
    together = letters_of(w.number for w in (*before, word, *after))
    if len(others) < 3 or len(stretch) < len(together):
        return False
    without, with_it = likelihoods(stretch, [others, together])
    return bool(float((with_it - without) / max(1, len(together) - len(others))) <= _ABSENT)


def _leaves_a_skip(
    group: Sequence[Word], wrong: Sequence[Word], recited: Sequence[Word], gone: set[Word], recording: Recording
) -> bool:
    """Would words be missing in one flow without the wrong ones?"""
    left = [word for word in recited if word not in wrong and word not in gone]
    before = [word for word in left if word.end <= group[0].start + 1e-6][-1:]
    after = [word for word in left if word.start >= group[-1].end - 1e-6][:1]
    beside = [*before, *(word for word in group if word not in wrong), *after]
    return any(
        recording.quran.same_surah(one.number, other.number)
        and 1 < other.number - one.number <= _SILENT_SKIP
        and other.start - one.end < _IN_ONE_FLOW
        for one, other in zip(beside, beside[1:], strict=False)
    )
