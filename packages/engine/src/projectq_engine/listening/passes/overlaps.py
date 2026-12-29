"""Two words never share one sound.

Verses begin alike and repeat phrases, so that the search and the passes read the same few letters more than once. Of
two words of different verses the one goes that does not go on from the words around it. Two of one verse are both
said, and only their times are wrong.
"""

from collections.abc import Sequence
from itertools import pairwise

from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import LAST_LETTER, Word, in_time
from projectq_engine.listening.writing import ROW

SHORTEST = 0.2
"""Seconds. A single word that is shorter is an artefact: of 28 in 101 videos the two wrong ones had 0.12 and 0.14 s,
and the next one 0.36 s. They are taken out at the end, because until then they keep passages apart."""
_BARELY = 0.05
"""Seconds of an overlap that does not matter."""
_CLEARLY, _MOSTLY, _LEAST = 0.15, 0.6, 0.04
"""Seconds that two words share, or the part of the shorter one and seconds, to be in conflict."""
_NEAR = 1.5
"""Seconds to a neighbour that a word goes on from, or leads to."""
_INTO = 0.6
"""Seconds that it may reach into it, when two verses are laid over each other. No reason is known for the number."""
_KEPT, _LEAST_KEPT = 0.4, 0.1
"""The part of its time, and seconds, that a held word keeps."""


def without_overlaps(words: list[Word], recording: Recording) -> list[Word]:
    words = in_time(words)
    for word, after in pairwise(recording.recited(words)):
        if after.number == word.number + 1 and after.start - word.start >= LAST_LETTER:
            if word.end - after.start > _BARELY:
                word.end = after.start  # before anything is judged by whom a held word touches
    words = _without_islands(words, recording)
    words = _without_twins(words, recording)
    for word, after in _that_overlap(words, _BARELY, recording):
        if word.number != after.number and after.start - word.start >= max(_LEAST_KEPT, _KEPT * word.length):
            word.end = after.start
    words = _held_over_others_moved(words, recording)
    for word, after in _that_overlap(words, _CLEARLY, recording):
        middle = 0.5 * (after.start + word.end)  # nobody knows which of the two is wrong
        room = middle - word.start >= 0.05 and after.end - middle >= max(_LEAST_KEPT, _KEPT * after.length)
        if word.number < after.number and room:
            word.end = after.start = middle
    return in_time(words)


def _same_verse(one: Word, other: Word, recording: Recording) -> bool:
    return recording.quran.verse(one.number) == recording.quran.verse(other.number)


def _that_overlap(words: Sequence[Word], more_than: float, recording: Recording) -> list[tuple[Word, Word]]:
    """Two in a row, of one verse or where the text goes on from one to the next."""
    return [
        (word, after)
        for word, after in pairwise(in_time(recording.recited(words)))
        if (_same_verse(word, after, recording) or after.number == word.number + 1)
        and word.end - after.start > more_than
    ]


_ISLAND = 3.0
"""Seconds between two words of the text. No reason is known for the number."""


def _without_islands(words: list[Word], recording: Recording) -> list[Word]:
    """A word of another verse between two that follow each other in the text: nothing can come there."""
    while True:
        recited = recording.recited(words)
        for before, word, after in zip(recited, recited[1:], recited[2:], strict=False):
            if (
                after.number == before.number + 1
                and _same_verse(before, after, recording)
                and not _same_verse(before, word, recording)
                and after.start - before.end <= _ISLAND
                and word.length >= SHORTEST
            ):
                words = [other for other in words if other is not word]
                break
        else:
            return words


# Words of different verses


def _without_twins(words: list[Word], recording: Recording) -> list[Word]:
    while True:
        recited = recording.recited(words)
        wrong = next(
            (loser for pair in _in_conflict(recited, recording) if (loser := _loser(*pair, recited, recording))), None
        )
        if wrong is None:
            return words
        words = [word for word in words if word is not wrong]


def _in_conflict(recited: Sequence[Word], recording: Recording) -> list[tuple[Word, Word]]:
    found = []
    for n, word in enumerate(recited):
        for other in recited[n + 1 :]:
            if other.start >= word.end:
                break
            if _same_verse(word, other, recording) or abs(word.number - other.number) == 1:
                continue
            shared = word.shared_with(other)
            if shared > _CLEARLY or (shared > _LEAST and shared >= _MOSTLY * min(word.length, other.length)):
                found.append((word, other))
    return found


def _loser(one: Word, other: Word, recited: Sequence[Word], recording: Recording) -> Word | None:
    """The one that goes on from fewer of the words around it, if that is clear."""
    rest = [word for word in recited if word is not one and word is not other]

    def beside(word: Word) -> int:
        """Of the words right before it and after it in time, how many are its neighbours in the verse?"""
        order = in_time([*rest, word])
        n = order.index(word)
        pairs = [(order[n - 1], word)] if n else []
        pairs += [(word, order[n + 1])] if n + 1 < len(order) else []
        return sum(
            other.number == first.number + 1
            and _same_verse(first, other, recording)
            and other.start - first.end < _NEAR
            for first, other in pairs
        )

    def next_to(word: Word, step: int) -> list[tuple[float, Word]]:
        """Its neighbour in the verse, each copy of it that is near, with the time between them."""
        copies = [w for w in rest if w.number == word.number + step and _same_verse(w, word, recording)]
        apart = [(word.start - w.end if step < 0 else w.start - word.end, w) for w in copies]
        return [(time, w) for time, w in apart if -_INTO < time < _NEAR]

    def chain(word: Word) -> int:
        """How many words of its verse, one next to the other, stand with it?"""
        count = 1
        for step in (-1, 1):
            last = word
            while near := next_to(last, step):
                last = min(near, key=lambda copy: copy[0])[1]
                count += 1
        return count

    support = [beside(one), beside(other)]
    if support[0] != support[1]:
        near = [sum(bool(next_to(word, step)) for step in (-1, 1)) for word in (one, other)]
        chains = [chain(one), chain(other)] if near[0] == near[1] else support
        # Then they differ only in which of the two verses stands in the way of the other.
        support = chains if chains[0] != chains[1] else support
    if support[0] == support[1]:
        return None
    loser = one if support[0] < support[1] else other
    if recording.quran.length[recording.quran.verse(loser.number)] == 1 and max(support) < 2:
        return None
    # A shorter one goes at the end, if it stands alone.
    hidden = one.shared_with(other) >= 0.9 * loser.length and max(support) >= 1
    return loser if loser.length >= SHORTEST or hidden else None


# Words of one verse

_LOOKED_AT = 6.0
"""Seconds after the others in which a word is looked for."""
_FOUND = 4.0
_ROOM = 0.04
"""Seconds for each letter."""


def _held_over_others_moved(words: list[Word], recording: Recording) -> list[Word]:
    """A word that begins before earlier ones of its verse and is held over them. It was sung after them, and the search
    drew it out to its first letters."""
    recited = in_time(recording.recited(words))
    for word in list(recited):
        others = [other for other in recited if other is not word]
        under = [
            other
            for other in others
            if _same_verse(other, word, recording)
            and other.number < word.number
            and other.start > word.start
            and min(word.end, other.end) - other.start > _CLEARLY
        ]
        if not under:
            continue
        start = max(other.end for other in under)
        after = next((other.start + 0.1 for other in others if other.start >= start - 0.05), start + _LOOKED_AT)
        end = min(after, start + _LOOKED_AT)
        again = any(o.number == word.number and start - 0.05 <= o.start <= start + _LOOKED_AT for o in others)
        if word.length >= SHORTEST and again:
            words = [other for other in words if other is not word]
            recited = others
            continue
        letters = recording.writing.letters(word.number)
        if end - start < _ROOM * len(letters):
            continue
        spot = recording.spots.between(recording.beside_formulas, start, end, letters)
        if spot.stands_out >= _FOUND and len(spot.rows) >= 2:
            word.start, word.end = spot.rows[0] * ROW, spot.rows[-1] * ROW + LAST_LETTER
            recited = in_time(recited)
    return words
