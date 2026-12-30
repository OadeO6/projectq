"""Gives a word back the time that new words took from it, when these are gone.

`with_whole_units` puts words beside others at the edge of a unit of sound, and may take time from the one beside them.
A later pass may take the new words out again, or join them to another. Then the word goes on where it did.
"""

from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import LAST_LETTER, Word, in_time

_THE_SAME = 1e-3


def with_time_given_back(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    there = {word.took for word in words}
    for word in recording.recited(words):
        gave, word.gave = word.gave, ()
        others = [other for other in words if other is not word]
        for given in gave:
            if given in there:
                continue
            (start, end), (new_start, new_end) = given.before, given.after
            if new_start != start:
                if abs(word.start - new_start) < _THE_SAME:
                    before = max((o.end for o in others if o.end <= word.start + 1e-6), default=0.0)
                    word.start = min(max(start, before) if start < word.start else word.start, word.end - LAST_LETTER)
            elif abs(word.end - new_end) < _THE_SAME:
                after = min((o.start for o in others if o.start >= word.end - 1e-6), default=1e9)
                word.end = max(min(end, after) if end > word.end else word.end, word.start + LAST_LETTER)
    return words
