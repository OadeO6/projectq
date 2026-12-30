"""How far does the sound of a word go beyond its letters?

A reciter holds the last vowel of a phrase, or sings into the first word of one, and the main model writes no letter
then. That sound belongs to the word: its caption stays until it is over, and no other word is there.
"""

from collections.abc import Sequence

import numpy as np

from projectq_engine.listening.models import Numbers
from projectq_engine.listening.sound.flow import Flow, Interval
from projectq_engine.listening.sound.measured import STEP
from projectq_engine.listening.writing import ROW

_STEADY, _QUIETER = 0.8, 15.0
"""How steady a held sound is at least, and by how many decibels it may be quieter than the words before it: a slow fade
is, the echo of a hall is not. No reason is known for the numbers in this file, unless one is given."""
_BRIDGED, _DIP, _GLITCH = 0.6, 0.12, 8
"""Seconds of a break after which the sound may go on (the stop of a hamza, a breath), and of one that is a new attack.
And frames that are no break."""
_LEAST, _LEAST_AFTER_DIP = 25, 1.0
"""Frames of a part of the sound, and seconds of one that begins after a dip: a short sound there is another one."""
_LETTERS, _MOST_LETTERS = 2.5, 4
"""In a second, and in all: more, and it is another word."""
_SINGS, _LEADS_BY, _LOUD = 0.2, 3.0, 0.7
"""Seconds of a sound before a word that are its beginning, and the part of them that must be as loud as the word."""
_SOON = 0.6


class HeldSound:
    def __init__(self, flow: Flow, numbers: Numbers) -> None:
        """numbers: the main model's."""
        self._flow, self._level, self._steadiness = flow, flow.measured.level, flow.measured.steadiness
        self._letters = (1 - np.exp(numbers[:, 0])).astype(np.float16)
        """For each row, how likely there is any letter."""

    def between(self, before: Interval, after: Interval) -> list[Interval]:
        """The sound between two words that belongs to one of them. Each word: when it begins and ends."""
        (start, end), (since, _) = before, after
        limit = since - 0.05
        until = max(self.until(max(0.0, start - 1.5), end, limit, end, since), self._note_until(end, limit))
        found = [(end, min(until, since))] if until > end + 0.05 else []
        sings = self.since(since, end)
        return [*found, (max(sings, end), since)] if sings < since - 0.1 else found

    def until(self, start: float, end: float, limit: float, now: float, after: float | None) -> float:
        """When the sound of a word is over that begins and ends then, or words that do. limit: when it is over at the
        latest. now: when it is over by its pauses, which is the least. after: when the next word begins."""
        first, last = int(start * 100), int(end * 100)
        if last <= first + 3:
            return now
        loud = float(np.percentile(self._level[first:last], 75))
        held = (self._steadiness >= _STEADY) & (self._level >= loud - _QUIETER)
        over: float | None = None
        for since, until in self._flow.units(0.25):
            if until < end - 0.05:
                continue
            has_next = after is not None and since - 0.05 <= after <= until + 0.05
            has_word = since - 0.05 <= end <= until + 0.05
            if has_next and not has_word:
                break  # the attack of the next word
            if since - (end if over is None else over) > _BRIDGED:
                break
            stop = min(int(until * 100) + 1, len(held), int(limit * 100))
            if has_next and has_word and after is not None:
                stop = min(stop, int((after - 0.05) * 100))
            parts = [part for part in _parts(held, max(int(since * 100), last), stop) if part[1] - part[0] >= _LEAST]
            if over is None:
                begins = next((n for n, part in enumerate(parts) if part[0] * STEP - end <= _BRIDGED), None)
                chain = [] if begins is None else _chain(parts[begins:], end, not has_word)
                if not chain:
                    continue
            else:
                near = [part for part in parts if part[0] * STEP - max(since, over) <= _BRIDGED]
                chain = _chain(near, over, True)
                if not chain:
                    break
            reaches = chain[-1][1] * STEP
            if over is not None and reaches <= over + 0.02:
                break
            over = reaches if over is None else max(over, reaches)
            if has_next:
                break
        if over is None:
            return now
        letters = self.letters_in(int(end / ROW), int(over / ROW) + 1)
        if len(letters) / max(over - end, 0.2) > _LETTERS and len(letters) > _MOST_LETTERS:
            over = min(over, letters[2] * ROW)
        return max(now, over)

    def since(self, start: float, earliest: float) -> float:
        """When the sound of a word begins whose first letter is heard then. earliest: when the last one is over."""
        unit = next((u for u in self._flow.units(0.25) if u[0] - 0.05 <= start <= u[1] + 0.05), None)
        if unit is None:
            return start
        begins = max(unit[0], earliest)
        first, last = int(begins * 100), int(start * 100)
        if not _SINGS <= start - begins <= _LEADS_BY or last - first < int(_SINGS * 100) or last > len(self._level):
            return start
        word = self._level[last : int(min(unit[1], start + 1.5) * 100)]
        if len(word) < 10:
            return start
        if float(np.mean(self._level[first:last] >= float(np.percentile(word, 75)) - _QUIETER)) < _LOUD:
            return start
        letters = self.letters_in(int(begins / ROW), int(start / ROW) + 1)
        return start if len(letters) / max(start - begins, 0.2) > _LETTERS else begins

    def _note_until(self, end: float, limit: float) -> float:
        """Of a note on one pitch that begins soon after the word: the main model may write letters in it."""
        for start, until in self._flow.notes_between(max(0.0, end - 1.0), limit):
            if until > end + 0.05 and start <= end + _SOON:
                return min(until, limit)
        return end

    def letters_in(self, first: int, end: int) -> list[int]:
        """The rows in which a letter is most likely."""
        likely = np.asarray(self._letters[first:end], np.float32)
        if len(likely) < 3:
            return []
        before, here, after = likely[:-2], likely[1:-1], likely[2:]
        return [first + 1 + int(n) for n in np.flatnonzero((here > 0.5) & (here >= before) & (here > after))]


Part = tuple[int, int]
"""Frames of 10 ms, from and to."""


def _parts(held: np.ndarray[tuple[int], np.dtype[np.bool_]], first: int, end: int) -> list[Part]:
    found: list[Part] = []
    at = first
    while at < end:
        if not held[at]:
            at += 1
            continue
        since = at
        while at < end and held[at]:
            at += 1
        if found and since - found[-1][1] <= _GLITCH:
            found[-1] = found[-1][0], at
        else:
            found.append((since, at))
    return found


def _chain(parts: Sequence[Part], end: float, after_dip: bool) -> list[Part]:
    """The parts that go on from there. after_dip: a dip before the first one counts too."""
    chain: list[Part] = []
    for part in parts:
        dip = part[0] * STEP - (chain[-1][1] * STEP if chain else end)
        if dip > _BRIDGED:
            break
        if dip > _DIP and (chain or after_dip) and (part[1] - part[0]) * STEP < _LEAST_AFTER_DIP:
            break
        chain.append(part)
    return chain
