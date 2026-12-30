"""Keeps the times of words to what a reciter can do."""

from collections.abc import Sequence
from dataclasses import replace

from projectq_engine.listening.decoding.heard import PAUSE
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.words import Word, in_time
from projectq_engine.listening.writing import Writing
from projectq_engine.quran import Quran

_SHORTEST = 0.06
_TOUCHES = 0.4
"""Seconds. The first word of a verse that begins so soon after the last one, without a pause, and ends so soon after
its own beginning at a pause, was found in the held end of the verse before. (So it was in all such cases among 551
recordings.)"""
_SHORT_PAUSE = 0.12

_LONGEST, _LONGEST_BY_LETTER, _ANY = 1.0, 0.3, 2.5
"""Seconds. A word is held for 1 s and 0.3 s more for each letter at most, but any word may last 2.5 s. What goes on
after that is not explained by it, and later passes look at it. (One "word" of 9.5 s once hid a whole sung phrase.)"""


def outside_pauses(words: Sequence[Word], flow: Flow, quran: Quran) -> list[Word]:
    """No word begins in a pause or goes on into one."""
    pauses = [pause for pause in flow.pauses if pause.length >= PAUSE]
    ordered = in_time(words)
    found: list[Word] = []
    for n, old in enumerate(ordered):
        word = replace(old)
        if word.breathes:
            found.append(word)
            continue
        after = ordered[n + 1] if n + 1 < len(ordered) else None
        if found and after and _first_of_verse(word, quran) and word.start - found[-1].end < _TOUCHES:
            if not flow.pauses_in(found[-1].end, word.start, _SHORT_PAUSE) and after.number == word.number + 1:
                for pause in pauses:
                    if (
                        0 < pause.start - word.start <= _TOUCHES
                        and word.end <= pause.start + 0.06
                        and after.start > pause.end + 0.06
                    ):
                        word.start, word.end = pause.end, after.start - 0.02
                        break
        for pause in pauses:
            if word.start < pause.start - 0.05 and word.end > pause.start + 0.05:
                word.end = max(word.start + _SHORTEST, pause.start)
            elif pause.start - 0.05 <= word.start < pause.end and word.end > pause.end:
                word.start = min(word.end - _SHORTEST, pause.end)
        found.append(word)
    return found


def _first_of_verse(word: Word, quran: Quran) -> bool:
    return not quran.is_formula(word.number) and quran.begins_verse(word.number)


def not_held_too_long(words: Sequence[Word], quran: Quran, writing: Writing) -> list[Word]:
    found = []
    for word in words:
        longest = longest_held(word.number, writing)
        too_long = word.length > longest and not quran.is_formula(word.number)
        found.append(replace(word, end=word.start + longest) if too_long else word)
    return found


def longest_held(number: int, writing: Writing) -> float:
    return max(_ANY, _LONGEST + _LONGEST_BY_LETTER * len(writing.letters(number)))
