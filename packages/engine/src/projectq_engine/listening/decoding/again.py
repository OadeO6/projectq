"""Listens a second time, to a clearer copy, where much of a recording was not understood."""

from collections.abc import Sequence

from projectq_engine.listening.decoding.plausible import FASTEST, too_long
from projectq_engine.listening.likelihood.evidence import ENOUGH_LETTERS, SURE, Evidence
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import STEP
from projectq_engine.listening.words import Passage, Word, in_time, one_after_the_other
from projectq_engine.listening.writing import ROW, Writing, Written
from projectq_engine.quran import Quran, Verse

_MUCH, _HALF = 12.0, 0.5
"""Seconds of sound without a word near it, and the part of all sound that they are."""
_COMPLETE = 0.875
"""Of the words between the first and the last one that was found. Recordings that a clearer copy helped had 0.72 to
0.85, clean ones 1.0."""
_SECONDS_A_WORD = 0.25
"""The shortest: more words than there is time for are not missing, but left out by the reciter."""
_FOLLOWED = 4.0
"""Letters in a second that the main model writes in the sound that is not understood. If there are more, it follows the
sound, and it is not a recitation: talk, for which a clearer copy does nothing. (In recitations there were 2.7 at most.)
"""
_NEAR = 0.15
"""Seconds around a word that are its own."""
_BRIDGED = 3.0
_BREATH = 0.25
_ENOUGH = 4
"""Words that are believed where it is not known which surah it is."""


class Understood:
    """How much of a recording its first words explain."""

    def __init__(
        self, passages: Sequence[Passage], verses: Sequence[Verse], text: Sequence[Written], flow: Flow, quran: Quran
    ) -> None:
        """verses: of the one surah that it seems to be. text: what the main model wrote of it."""
        self._words = [word for passage in passages for word in passage.words]
        self._verses, self._text, self._flow, self._quran = verses, text, flow, quran
        sound, near = flow.explained([(word.start, word.end) for word in self._words])
        self._unexplained = sound & ~near
        self._sound = float(sound.sum()) * STEP

    def too_little(self) -> bool:
        seconds = float(self._unexplained.sum()) * STEP
        return (seconds >= _MUCH and seconds >= _HALF * self._sound) or self._complete() < _COMPLETE

    def is_talk(self, writing: Writing) -> bool:
        """Does the main model follow what is not explained?"""
        if not self._unexplained.any():
            return False
        frames = round(ROW / STEP)
        letters = 0
        for word in self._text:
            frame = word.first * frames
            if frame < len(self._unexplained) and self._unexplained[frame]:
                letters += len(writing.letters_in(word.text))
        return letters / (float(self._unexplained.sum()) * STEP) >= _FOLLOWED

    def _complete(self) -> float:
        """The part that was found of the words that must have been said. A recording may begin and end in the middle of
        a verse, so only what lies between two words that were found can be missing."""
        if not self._verses:
            return 1.0
        surah = self._verses[0][0]
        words = in_time(word for word in self._words if self._quran.verse(word.number)[0] == surah)
        if not words:
            return 1.0
        found = {word.number for word in words}
        missing = 0.0
        for before, after in zip(words, words[1:], strict=False):
            between = sum(number not in found for number in range(before.number + 1, after.number))
            if not between or after.start < before.end:
                continue
            pauses = self._flow.pauses_in(before.end, after.start, _BREATH)
            silent = sum(min(p.end, after.start) - max(p.start, before.end) for p in pauses)
            missing += min(between, max(0.0, (after.start - before.end) - silent) / _SECONDS_A_WORD)
        return len(found) / (len(found) + missing)


def added(
    passages: Sequence[Passage],
    clearer: Sequence[Passage],
    verses: Sequence[Verse],
    evidence: Evidence,
    flow: Flow,
    quran: Quran,
    writing: Writing,
) -> list[Passage]:
    """The passages with what only the clearer copy has. A word that was there already is never replaced.

    clearer: the passages of the clearer copy. evidence: its numbers, and those of the second model for the recording.
    flow: of the recording."""
    words = in_time(word for passage in passages for word in passage.words)
    own = [(word.start - _NEAR, word.end + _NEAR) for word in words]
    new = [
        word
        for passage in clearer
        if not passage.formula
        for word in passage.words
        if not quran.is_formula(word.number) and not any(start < word.end and word.start < end for start, end in own)
    ]
    found = []
    for run in one_after_the_other(new):
        if verses and any(quran.verse(word.number) not in verses for word in run):
            continue
        start, end = run[0].start, run[-1].end
        before = next((word for word in reversed(words) if word.end <= start + _NEAR), None)
        after = next((word for word in words if word.start >= end - _NEAR), None)
        bridges = (
            before is not None
            and after is not None
            and before.number == run[0].number - 1
            and after.number == run[-1].number + 1
            and start - before.end <= _BRIDGED
            and after.start - end <= _BRIDGED
        )
        if bridges:  # it fills a hole in a recitation
            if not too_long(run, writing):
                found.append(Passage(run))
            continue
        if _against_the_text(run, before, after, flow, quran) or (not verses and len(run) < _ENOUGH):
            continue
        letters = writing.letters_of(word.number for word in run)
        rows = max(0, int((start - 0.1) / ROW)), int((end + 0.1) / ROW) + 1
        if (
            not too_long(run, writing)
            and len(letters) >= ENOUGH_LETTERS
            and len(letters) / max(end - start, 0.05) <= FASTEST
            and evidence.stands_out(*rows, letters) >= SURE
        ):
            found.append(Passage(run))
    return sorted([*passages, *found], key=lambda passage: passage.start)


def _against_the_text(run: Sequence[Word], before: Word | None, after: Word | None, flow: Flow, quran: Quran) -> bool:
    """Without a pause before or after it, and yet from a later verse than the next word, or from an earlier one than
    the word before: that is the end of a sung word, and not words of its own."""
    first, last = quran.verse(run[0].number), quran.verse(run[-1].number)
    joined_before = before is not None and not flow.pauses_in(before.end, run[0].start, _BREATH)
    joined_after = after is not None and not flow.pauses_in(run[-1].end, after.start, _BREATH)
    if after is not None and last > quran.verse(after.number) and (joined_after or joined_before):
        return True
    return before is not None and joined_before and first < quran.verse(before.number)
