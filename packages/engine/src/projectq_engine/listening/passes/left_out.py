"""Shows a word or two that the reciter left out.

A slip is not followed (the owner's rule): where a recitation goes on, one or two words that are missing from a verse
are shown, so that the caption and its translation are the whole verse, and the result says that they were not heard.
Only where nothing else can be meant: both neighbours belong to chains, these words stand nowhere else in the Quran with
others between them, and the missing ones are not said near by.
"""

from projectq_engine.listening.passes.recording import LONG_PAUSE, Recording
from projectq_engine.listening.passes.runs import by_letters
from projectq_engine.listening.sound.flow import Interval, seconds_of
from projectq_engine.listening.words import SKIPPED, Word, in_time

_MOST = 2
_CHAIN, _APART = 3, 3.0
"""Words on each side that must follow each other, if the verse has so many there, and seconds between two of them. No
reason is known for the numbers in this file."""
_LOOKED_UP = 6
_SQUEEZED = 0.03
"""Seconds for each letter. On a word with less nothing is built."""
_NEAR, _NEAR_A_WHOLE_VERSE = 30.0, 8.0
"""Seconds in which the missing words are said too: then it is a repetition, and nothing was left out. A verse that is
said twice is there twice, so beside a whole one it must be nearer."""
_BETWEEN_VERSES, _LITTLE_SOUND = 4.0, 0.4
"""Seconds between two verses, and of sound without a word there."""
_SHORTEST, _EACH, _LONGEST = 0.08, 0.10, 4.0
"""Seconds of a missing word, and of all of them."""
_HELD, _HELD_BY = 1.5, 0.25
"""A word is stretched over the sound of others if it lasts longer than its letters take at so many times the usual
pace, and this many seconds more."""


def with_words_left_out(words: list[Word], recording: Recording) -> list[Word]:
    return _LeftOut(in_time(words), recording).filled()


class _LeftOut:
    def __init__(self, words: list[Word], recording: Recording) -> None:
        self._words, self._recording = words, recording
        self._recited = recited = recording.recited(words)
        self._behind, self._ahead = [0] * len(recited), [0] * len(recited)
        """How many words go before each one, and after it, that follow each other."""
        for n in range(1, len(recited)):
            if self._follow(n - 1):
                self._behind[n] = self._behind[n - 1] + 1
        for n in range(len(recited) - 2, -1, -1):
            if self._follow(n):
                self._ahead[n] = self._ahead[n + 1] + 1

    def _follow(self, n: int) -> bool:
        word, after = self._recited[n : n + 2]
        return after.number == word.number + 1 and after.start - word.end <= _APART

    def filled(self) -> list[Word]:
        found: list[Word] = []
        for n in range(len(self._recited) - 1):
            for fill in (self._inside, self._at_the_end, self._at_the_beginning):
                new = fill(n)
                if new:
                    found += new
                    break
        return in_time([*self._words, *found])

    # Three places

    def _inside(self, n: int) -> list[Word]:
        """Between two words of a verse, or of two verses, without a pause."""
        before, after = self._recited[n : n + 2]
        missing = range(before.number + 1, after.number)
        if (
            not self._recording.quran.same_surah(before.number, after.number)
            or after.start < before.start
            or not 1 <= len(missing) <= _MOST
            or after.start - before.end >= LONG_PAUSE
            or not self._is_chain_before(n)
            or not self._is_chain_after(n + 1)
            or not self._is_only_place(n)
            or self._are_said(missing, before.end, False)
            or self._has_formula(before.end, after.start)
        ):
            return []
        middle, needed = 0.5 * (before.end + after.start), len(missing) * _EACH
        start = max(before.start + _SHORTEST, min(before.end, middle - 0.5 * needed))
        end = min(after.end - _SHORTEST, max(after.start, middle + 0.5 * needed))
        inferred = False
        pace = self._recording.pace(self._recited, middle)
        if pace:
            wanted, gap = self._wanted(missing, pace), max(0.0, after.start - before.end)
            rest = max(0.0, wanted - gap)
            from_after = min(self._stretched(after, pace), rest)
            from_before = min(self._stretched(before, pace), rest - from_after)
            taken = from_after > 0 or from_before > 0
            if gap + from_after + from_before >= needed and (taken or gap >= wanted):
                start = min(before.end, after.start) - from_before
                end = max(before.end, after.start) + from_after
                inferred = taken
        return self._laid(missing, (start, end), before, after, inferred)

    def _at_the_end(self, n: int) -> list[Word]:
        """The last words of a verse, when the next one begins right after them."""
        before, after = self._recited[n : n + 2]
        quran = self._recording.quran
        verse = quran.verse(before.number)
        missing = range(before.number + 1, quran.numbers(verse)[-1] + 1)
        is_whole = self._behind[n] + 1 >= quran.places[before.number].word
        if (
            quran.start.get((verse[0], verse[1] + 1)) != after.number
            or not 1 <= len(missing) <= _MOST
            or self._ahead[n + 1] < 1
            or not self._is_solid(after)
            or not self._is_chain_before(n)
            or not self._is_between_verses(n)
            or self._are_said(missing, before.end, is_whole)
        ):
            return []
        gap, needed = after.start - before.end, len(missing) * _EACH
        if gap >= needed + 0.04:
            start = before.end + 0.01
            end = start + needed
        else:
            start = max(before.start + _SHORTEST, before.end - (needed + 0.04 - gap))
            end = min(after.start, start + needed)
            start = min(start, before.end)
        inferred = False
        pace = self._recording.pace(self._recited, before.end)
        if pace:
            wanted = self._wanted(missing, pace)
            in_gap = min(max(0.0, after.start - 0.02 - before.end), wanted)
            taken = min(self._stretched(before, pace), wanted - in_gap)
            if in_gap + taken >= needed:
                start = before.end - taken + (0.01 if taken == 0 else 0.0)
                end = start + in_gap + taken
                inferred = taken > 0
        return self._laid(missing, (start, end), before, None, inferred)

    def _at_the_beginning(self, n: int) -> list[Word]:
        """The first words of a verse, when the one before it was said to its end."""
        before, after = self._recited[n : n + 2]
        quran = self._recording.quran
        verse = quran.verse(after.number)
        missing = range(quran.start[verse], after.number)
        is_whole = self._ahead[n + 1] + 1 >= quran.length[verse] - quran.places[after.number].word + 1
        if (
            verse[1] == 1
            or before.number != missing.start - 1
            or not 1 <= len(missing) <= _MOST
            or self._behind[n] < 1
            or not self._is_solid(before)
            or not self._is_chain_after(n + 1)
            or not self._is_between_verses(n)
            or self._are_said(missing, after.start, is_whole)
        ):
            return []
        gap, needed = after.start - before.end, len(missing) * _EACH
        if gap >= needed + 0.04:
            end = after.start - 0.01
            start = end - needed
        else:
            start = min(before.end, after.start)
            end = min(after.end - _SHORTEST, max(after.start, start + needed))
        inferred = False
        pace = self._recording.pace(self._recited, after.start)
        if pace:
            wanted = self._wanted(missing, pace)
            in_gap = min(max(0.0, after.start - (before.end + 0.02)), wanted)
            taken = min(self._stretched(after, pace), wanted - in_gap)
            if in_gap + taken >= needed:
                end = after.start + taken - (0.01 if taken == 0 else 0.0)
                start = end - in_gap - taken
                inferred = taken > 0
        return self._laid(missing, (start, end), None, after, inferred)

    # What must hold

    def _is_chain_before(self, n: int) -> bool:
        """Does it end with this word? Two words are the least, also at the edge of a verse."""
        place = self._recording.quran.places[self._recited[n].number].word
        return self._behind[n] + 1 >= max(2, min(_CHAIN, place)) and self._is_solid(self._recited[n])

    def _is_chain_after(self, n: int) -> bool:
        place = self._recording.quran.places[self._recited[n].number]
        left = self._recording.quran.length[place.verse] - place.word + 1
        return self._ahead[n] + 1 >= max(2, min(_CHAIN, left)) and self._is_solid(self._recited[n])

    def _is_solid(self, word: Word) -> bool:
        return word.length >= _SQUEEZED * len(self._recording.writing.letters(word.number))

    def _is_only_place(self, n: int) -> bool:
        """Of these words and the ones after them."""
        before, after = self._recited[n].number, self._recited[n + 1].number
        behind, ahead = (min(_LOOKED_UP, more + 1) for more in (self._behind[n], self._ahead[n + 1]))
        return not self._recording.texts.have_others_between(
            range(before - behind + 1, before + 1), range(after, after + ahead)
        )

    def _is_between_verses(self, n: int) -> bool:
        before, after = self._recited[n : n + 2]
        if not 0 <= after.start - before.end <= _BETWEEN_VERSES or not self._is_only_place(n):
            return False
        taken = [(word.start, word.end) for word in self._words]
        return seconds_of(self._recording.free(taken, before.end, after.start)) < _LITTLE_SOUND

    def _are_said(self, missing: range, time: float, beside_a_whole_verse: bool) -> bool:
        near = _NEAR_A_WHOLE_VERSE if beside_a_whole_verse else _NEAR
        return any(word.number in missing and abs(word.start - time) <= near for word in self._recited)

    def _has_formula(self, start: float, end: float) -> bool:
        is_formula = self._recording.quran.is_formula
        return any(is_formula(word.number) and start - 0.05 <= word.start <= end + 0.05 for word in self._words)

    # The time for the words

    def _wanted(self, missing: range, pace: float) -> float:
        return min(_LONGEST, max(len(missing) * _EACH, len(self._recording.writing.letters_of(missing)) / pace))

    def _stretched(self, word: Word, pace: float) -> float:
        letters = len(self._recording.writing.letters(word.number))
        return max(0.0, word.length - (_HELD * letters / pace + _HELD_BY))

    def _laid(
        self, missing: range, room: Interval, before: Word | None, after: Word | None, inferred: bool
    ) -> list[Word]:
        """One after the other, each with a part of the time by its letters. before, after: the words that give them
        time. inferred: they were said, in the time of a neighbour."""
        start, end = room
        if end - start < len(missing) * _SHORTEST:
            return []
        timed = by_letters(missing, start, end - start, self._recording.writing)
        if before:
            before.end = min(before.end, round(start, 3))
        if after:
            after.start = max(after.start, round(end, 3))
        new = [Word(number, round(since, 3), round(until, 3), SKIPPED) for number, since, until in timed]
        notes = self._recording.inferred if inferred else self._recording.left_out
        notes += [(word.number, word.start, word.end) for word in new]
        return new
