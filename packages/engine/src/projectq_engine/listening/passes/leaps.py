"""The search may leap back where the reciter goes on: it takes the next words of a verse for some that sound like them
in the verse before, and then has to leap over the words that it missed (17:14:2 was once found as 17:13:11).

A reciter who goes back takes a breath first. So a short passage that leaps back without one, and is followed by a leap
on, is held against the words that were leapt over.
"""

from projectq_engine.listening.passes.recording import UNIT_PAUSE, Recording
from projectq_engine.listening.passes.runs import LAST_LETTER, joined
from projectq_engine.listening.words import LEAPS, Word, as_passages, in_time
from projectq_engine.listening.writing import ROW

_SHORT = 3
"""Words of a passage that is doubted."""
_MOST_MISSED = 8
"""Words leapt over. No reason is known for the number."""
_NEAR = 3.0
"""Seconds between the passage and its neighbours."""
_LIKELY, _STANDS_OUT = -2.8, 2.5
"""What the words that were leapt over must reach in its place (`Spot`). It is less than elsewhere (3.5), because the
text speaks for them."""
_OTHERS = 24


def without_leaps(words: list[Word], recording: Recording) -> list[Word]:
    quran, numbers = recording.quran, recording.beside_formulas
    passages = as_passages(words, quran)
    found, wrong = [], set()
    for before, passage, after in zip(passages, passages[1:], passages[2:], strict=False):
        last, first, following = before.words[-1], passage.words[0], after.words[0]
        if len(passage.words) > _SHORT or any(quran.is_formula(word.number) for word in (last, first, following)):
            continue
        missed = quran.run(last.number + 1, following.number - last.number - 1)
        if first.number > last.number or missed is None or not 1 <= len(missed) <= _MOST_MISSED:
            continue
        if recording.flow.pauses_in(last.end, first.start, UNIT_PAUSE):
            continue
        start, end = passage.start - 0.1, passage.end + 0.1
        if start - last.end > _NEAR or following.start - end > _NEAR:
            continue
        best, best_words = None, missed
        for count in range(1, len(missed) + 1):  # the words just before those that follow
            candidate = missed[-count:]
            letters = joined(recording.runs.letters(candidate))
            spot = recording.spots.between(numbers, start, end, letters, _OTHERS)
            if spot.likely >= _LIKELY and spot.stands_out >= _STANDS_OUT:
                if best is None or spot.stands_out > best.stands_out:
                    best, best_words = spot, candidate
        if best:
            at = 0
            for number in best_words:
                count = len(recording.writing.letters(number))
                begins = best.rows[at] * ROW
                ends = best.rows[at + count - 1] * ROW + LAST_LETTER
                found.append(Word(number, begins, max(ends, begins + LAST_LETTER), LEAPS))
                at += count
            wrong |= {_named(word) for word in passage.words}
    # By number and time, as in engine1-fork. So a new word goes too if the old passage had it at the same moment
    # (docs/engine.md).
    return in_time(word for word in [*words, *found] if _named(word) not in wrong)


def _named(word: Word) -> tuple[int, float]:
    return word.number, round(word.start, 3)
