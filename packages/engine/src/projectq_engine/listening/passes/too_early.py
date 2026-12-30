"""Places words again that stand where nobody says them.

In a hall with much echo the letters of nine words of 41:30 were found within five seconds, while the reciter went on
with them for twenty more. Nothing is missing then: the words are there, too early, and the sound that is theirs has
none.
"""

from collections.abc import Callable, Sequence

from projectq_engine.listening.decoding.times import longest_held
from projectq_engine.listening.passes.hearing import Hearing
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.runs import FASTEST
from projectq_engine.listening.words import Timed, Word, in_time

_UNEXPLAINED = 3.0
"""Seconds of sound without a word after the last one. A chain has no longer gap, or it is two."""
_FEWEST, _MOST, _FEWEST_LETTERS = 3, 30, 8
"""Words, and letters, that are placed together. No reason is known for the numbers in this file."""
_BADLY, _WELL, _BETTER = 2.0, 3.0, 2.5
"""How much the words stand out where they are, at least where they belong, and by how much more."""
_REACH = 60.0
MOST_FOR_THIRD = 45.0
"""Seconds. The third model is not asked about longer parts."""
_SOON, _APART = 6.0, 3.5
"""Seconds to the first word that is placed, and between two of them."""

_Judge = Callable[[Sequence[int], float, float], float]


def with_early_words_later(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    for chain in _chains(recording.recited(words), recording):
        last = chain[-1]
        others = [word for word in words if word not in chain]
        after = next((word.start for word in others if word.start >= last.end - 1e-6), recording.length)
        room = min(after, last.end + _REACH)
        if len(chain) < _FEWEST or recording.sound_in(last.end, room) < _UNEXPLAINED:
            continue
        for word, (_, start, end) in _placed(chain, words, room, recording):
            word.start, word.end = round(start, 3), round(end, 3)
    return in_time(words)


def _chains(recited: Sequence[Word], recording: Recording) -> list[list[Word]]:
    chains: list[list[Word]] = []
    for word in recited:
        last = chains[-1][-1] if chains else None
        if (
            last
            and word.number == last.number + 1
            and recording.quran.same_surah(word.number, last.number)
            and word.start - last.end < _UNEXPLAINED
        ):
            chains[-1].append(word)
        else:
            chains.append([word])
    return chains


def _placed(chain: list[Word], words: Sequence[Word], room: float, recording: Recording) -> list[tuple[Word, Timed]]:
    """So many words from the end of the chain as gain most, each with its new time."""

    def judged(numbers: Sequence[int], start: float, end: float) -> float:
        if recording.is_hard:
            return recording.stands_out(numbers, start, end, _WELL)
        return recording.main_hearing.stands_out(numbers, start, end)

    runs: list[tuple[list[Word], float]] = []
    """And from when on there is room for them."""
    for count in range(min(len(chain), _MOST), _FEWEST - 1, -1):
        run = chain[-count:]
        numbers = [word.number for word in run]
        if len(recording.writing.letters_of(numbers)) < _FEWEST_LETTERS:
            continue
        start, end = run[0].start, run[-1].end
        ended = [word.end for word in words if word.end <= start + 1e-6 and word not in run]
        since = max([0.0, *ended])
        if room - since > (end - start) + 1.0 and judged(numbers, start, end) < _BADLY:
            runs.append((run, since))
    if not runs:
        return []
    found = _best(runs, room, recording.main_hearing, judged, recording)
    since = min(since for _, since in runs)
    if not found and room - since < MOST_FOR_THIRD:
        third = recording.third_hearing.of(since, room)
        if third:
            found = _best(runs, room, third, third.stands_out, recording)
    return found


def _best(
    runs: Sequence[tuple[list[Word], float]], room: float, hearing: Hearing, judged: _Judge, recording: Recording
) -> list[tuple[Word, Timed]]:
    best: list[tuple[Word, Timed]] = []
    most = 0.0
    for run, since in runs:
        numbers = [word.number for word in run]
        timed = _laid(numbers, since, room, hearing, recording)
        if not timed:
            continue
        now = judged(numbers, run[0].start, run[-1].end)
        then = judged(numbers, timed[0][1], timed[-1][2])
        if then >= _WELL and then >= now + _BETTER and then - now > most:
            best, most = list(zip(run, timed, strict=True)), then - now
    return best


def _laid(numbers: Sequence[int], since: float, room: float, hearing: Hearing, recording: Recording) -> list[Timed]:
    writing = recording.writing
    timed = []
    for number, start, end in hearing.placed(numbers, since, room):
        start = max(start, since)
        timed.append((number, start, min(end, room, start + longest_held(number, writing))))
    if not timed or any(end - start < 0.06 for _, start, end in timed):
        return []
    if len(writing.letters_of(numbers)) / (timed[-1][2] - timed[0][1]) > FASTEST or timed[0][1] - since > _SOON:
        return []
    if any(start - end > _APART for (_, _, end), (_, start, _) in zip(timed, timed[1:], strict=False)):
        return []
    return [] if any(recording.is_silent(start, end) for _, start, end in timed) else timed
