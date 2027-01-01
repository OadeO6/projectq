"""Finds passages that the search missed, by the letters that the main model wrote.

Somebody who recites very slowly holds each word for seconds. The search finds some of the words, and the passes take
these for strays. But all letters are there, and one after the other they show the passage (`retrieved`). In 180 short
recitations the right passages were likelier than -0.14 for each row; the only one that was found in 160 pieces of
ordinary Arabic had two words, and -1.54.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from projectq_engine.listening.decoding.plausible import too_long
from projectq_engine.listening.likelihood.aligned import laid
from projectq_engine.listening.likelihood.evidence import ENOUGH_LETTERS, SURE, Evidence
from projectq_engine.listening.models import ROW
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.retrieved import AROUND, may_be_laid, retrieved
from projectq_engine.listening.passes.runs import FASTEST
from projectq_engine.listening.sound.flow import left_over, seconds_of
from projectq_engine.listening.words import Passage, Word
from projectq_engine.listening.writing import Written, read

_FEWEST, _ALIKE, _LIKELY = 3, 0.8, -0.3
_APART = 4.0
"""Seconds between two words of one passage. In 448 words there were 3.6 at most. (A spoken basmala and the Fatiha
eight seconds after it were one passage once.)"""
_BESIDE, _AROUND = 0.3, 0.1
_NEW = 0.6
"""Seconds of new words that there must be. At its edges a passage is squeezed into rows without a letter."""
_THE_SAME = 0.75
"""Seconds by which a word may lie elsewhere in the passage than where it was found."""


def with_rescued_passages(passages: Sequence[Passage], recording: Recording) -> list[Passage]:
    text = read(recording.numbers, recording.writing)
    shown = list(passages)
    for found in retrieved(text, recording):
        if found.formula or found.alike < _ALIKE or not may_be_laid(found, text, recording):
            continue
        numbers = range(found.first, found.last + 1)
        for words in _laid(numbers, text[found.first_written], text[found.last_written], recording):
            rescued = _Rescued(words, shown, recording).passage()
            if rescued:
                shown = [*(p for p in shown if not _is_near(p, rescued.words)), rescued]
    return sorted(shown, key=lambda passage: passage.start)


def _laid(numbers: range, first: Written, last: Written, recording: Recording) -> list[list[Word]]:
    """The words of a passage over its sound, in parts where there is too much time between two."""
    since, until = max(0, first.first - AROUND), min(len(recording.numbers), last.end + AROUND)
    timed, likelihood = laid(recording.numbers, since, until, numbers, recording.writing, marks=True)
    if len(timed) < _FEWEST or likelihood / max(1, until - since) < _LIKELY:
        return []
    parts: list[list[Word]] = []
    for word in (Word(*one) for one in timed):
        if parts and word.start - parts[-1][-1].end <= _APART:
            parts[-1].append(word)
        else:
            parts.append([word])
    return parts


def _is_near(passage: Passage, words: Sequence[Word]) -> bool:
    return words[0].start - _BESIDE < passage.end and words[-1].end + _BESIDE > passage.start


@dataclass(frozen=True)
class _Rescued:
    """Words that the letters show, and the passages that were found before."""

    words: list[Word]
    shown: list[Passage]
    recording: Recording

    def passage(self) -> Passage | None:
        """None if it adds nothing, or nothing that is sure."""
        quran = self.recording.quran
        if len(self.words) < _FEWEST or too_long(self.words, self.recording.writing):
            return None
        if all(quran.verse(word.number) == (1, 1) for word in self.words):
            return None  # that is for the pass that finds the basmala
        there = [word for p in self.shown if _is_near(p, self.words) for word in p.words]
        words = self._proven(there)
        if len(words) < _FEWEST:
            return None
        near = [passage for passage in self.shown if _is_near(passage, words)]
        return Passage(words) if not near or self._adds_to([w for p in near for w in p.words], words) else None

    def _proven(self, there: Sequence[Word]) -> list[Word]:
        """The words that were there, and of the others those runs that the sound proves."""
        known = {word.number for word in there}
        words, left = self.words, list[Word]()
        first = 0
        while first < len(words):
            end = first + 1
            if words[first].number not in known:
                while end < len(words) and words[end].number not in known:
                    end += 1
                if not self._is_proven(first, end, there):
                    first = end
                    continue
            left += words[first:end]
            first = end
        return left

    def _is_proven(self, first: int, end: int, there: Sequence[Word]) -> bool:
        """Between two words that were found, the text speaks for the new ones, if there is room for them. Others need
        as much evidence as a verse that nothing speaks for: a word of the next surah was laid over a spoken `amen`."""
        letters = self.recording.writing.letters_of(word.number for word in self.words[first:end])
        if first > 0 and end < len(self.words):
            return self._has_room(self.words[first - 1], self.words[end], len(letters), there)
        numbers, second = self.recording.numbers, self.recording.asked.second
        since = max(0, int((self.words[first].start - _AROUND) / ROW))
        until = int((self.words[end - 1].end + _AROUND) / ROW) + 1
        if len(letters) < ENOUGH_LETTERS or until - since < len(letters):
            return False
        return Evidence(self.recording.fit, numbers, second).stands_out(since, until, letters) >= SURE

    def _has_room(self, before: Word, after: Word, letters: int, there: Sequence[Word]) -> bool:
        """Is there sound between the two that is not theirs? Who leaves out words leaves no sound for them."""
        first, last = (
            min((word for word in there if word.number == one.number), key=lambda word: abs(word.start - one.start))
            for one in (before, after)
        )
        if last.start <= first.end:
            return False
        held = self.recording.held_sound.between((first.start, first.end), (last.start, last.end))
        units = self.recording.flow.units()
        free = seconds_of(left_over(units, held, (first.end, last.start), 0.0))
        return free > 0 and letters / free <= FASTEST

    def _adds_to(self, there: Sequence[Word], words: Sequence[Word]) -> bool:
        """Does it have all words that were there, in their places, and enough new ones?"""
        start, end = words[0].start - _BESIDE, words[-1].end + _BESIDE
        if len(there) >= len(words) or not all(
            words[0].number <= w.number <= words[-1].number and start <= w.start and w.end <= end for w in there
        ):
            return False
        for word in there:
            same = [one for one in words if one.number == word.number]
            if same and not any(
                abs(one.start - word.start) <= _THE_SAME and abs(one.end - word.end) <= _THE_SAME for one in same
            ):
                return False
        known = {word.number for word in there}
        return sum(word.length for word in words if word.number not in known) >= _NEW
