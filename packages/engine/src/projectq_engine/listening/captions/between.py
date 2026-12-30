"""What is measured between two words that follow each other: does a phrase end there?

Most of it is about the voice: how long it pauses, how it falls, how long the last word is held. The rest is about the
text: the signs of a pause that are printed in it, and which words begin or end a phrase.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from projectq_engine.listening.passes.recording import UNIT_PAUSE
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import STEP
from projectq_engine.listening.words import Word
from projectq_engine.quran import Quran

MEASURES = (
    *("pause_before", "pause_after", "pause_rank", "silent_before", "silent_after", "silent_rank"),
    *("silence_before", "silence_after", "silence_rank", "is_function", "next_is_function", "gap", "pause"),
    *("silence", "silent", "lowest", "length", "usual_length", "length_of_letter", "reset", "slope", "ends_verse"),
    *("ends_passage", "sign_go_on", "sign_stop", "sign_either", "sign_one_of_two", "sign_must", "sign_other", "place"),
    *("words_left", "next_connects", "next_and", "punctuation", "is_last", "tail", "sound", "fall", "rise"),
    *("dip", "depth", "dips", "held", "breathes", "drop", "cadence", "is_long", "goes_back"),
)
"""In the order in which the model learned them (`likely.py`)."""

_CONNECTS = set(
    "و ف ثم ان اذا لو ولو ولقد لقد ام ا يا قل ما من الذين ومن وان اذ كذلك بل الا لا ولا فان فاذا حتي لكن ولكن او اولءك"
    " هم انه وهو هو ذلك فلا".split()
)
"""Words that often begin a phrase, by their consonants. Those with an alef or a hamza are never found, because the
consonants have none: a fault of engine1-fork's. The model learned without them, so they stay as they are."""
_FUNCTION = set("من في علي الي ب ل و ف ان ما لا ثم او عن مع بل قد لقد".split())
"""Small words that belong to the next one. The same is true of them."""
_SIGNS = {"ۖ": "sign_go_on", "ۗ": "sign_stop", "ۚ": "sign_either", "ۛ": "sign_one_of_two", "ۘ": "sign_must"}
"""The signs of a pause in the text."""
_OTHER_SIGNS = {"ۙ", "ۜ"}

_QUIET = 20
"""The part of the recording's frames, in 100, that count as silent here."""
_VOICE = (75.0, 480.0)
"""Hertz."""
_FADES = 12.0
"""Decibels below the loudest of a word at which it is over."""
_LONG_WORD, _LONGEST_HELD = 2.0, 4.0


@dataclass(frozen=True)
class Placed:
    """A word, and which passage it is in."""

    word: Word
    passage: int


def between(
    words: Sequence[Placed], flow: Flow, quran: Quran, punctuation: Callable[[int], int]
) -> NDArray[np.float64]:
    """A row for each word but the last one: what is measured between it and the next. punctuation: what follows a word
    in the English text: 0 nothing, 1 a comma, 2 a colon, a semicolon or a dash, 3 the end of a sentence."""
    return np.array([[row[name] for name in MEASURES] for row in _Between(words, flow, quran, punctuation).rows()])


class _Between:
    def __init__(self, words: Sequence[Placed], flow: Flow, quran: Quran, punctuation: Callable[[int], int]) -> None:
        self._words, self._flow, self._quran, self._punctuation = words, flow, quran, punctuation
        self._level = flow.measured.level
        self._pitch = flow.measured.pitch
        self._silent_below = np.percentile(self._level, _QUIET)
        gaps = [after.word.start - one.word.end for one, after in zip(words, words[1:], strict=False)]
        self._gaps = gaps
        above = [gap for gap in gaps if gap > 0]
        self._usual_gap = np.median(above) if above else 0.1
        self._usual_length = np.median([one.word.end - one.word.start for one in words])

    def rows(self) -> list[dict[str, float]]:
        rows = []
        for n, (one, after) in enumerate(zip(self._words, self._words[1:], strict=False)):
            row = dict.fromkeys(MEASURES, 0.0)
            row |= {"gap": self._gaps[n], "pause": self._gaps[n] / max(self._usual_gap, 0.05)}
            if self._quran.is_formula(one.word.number) or self._quran.is_formula(after.word.number):
                row |= {"ends_verse": 1, "ends_passage": 1}
            else:
                row |= self._of_voice(one.word, after.word) | self._of_text(one, after)
            row |= self._of_flow(one.word, after.word)
            rows.append(row)
        for name in ("pause", "silent", "silence"):
            _with_neighbours(rows, name)
        return rows

    def _of_voice(self, word: Word, after: Word) -> dict[str, float]:
        level = self._level
        first = min(int(word.end * 100), len(level) - 1)
        gap = level[first : max(int(after.start * 100), first + 1)]
        silent = gap < self._silent_below
        ends = self._height(max(word.start, word.end - 0.25), word.end)
        middle = self._height(max(word.start, word.end - 0.6), max(word.start, word.end - 0.3))
        begins = self._height(after.start, after.start + 0.25)
        goes_on = self._height(word.end, min(word.end + 0.3, max(word.end + 0.05, after.start)))
        before = level[max(0, int(after.start * 100) - 30) : int(after.start * 100)]
        length = word.end - word.start
        letters = len(self._quran.skeletons[word.number])
        return {
            "silence": _longest(silent) * STEP,
            "silent": float(silent.mean()),
            "sound": 1.0 - float(silent.mean()),
            "lowest": float(gap.min()),
            "length": length,
            "usual_length": length / max(self._usual_length, 0.05),
            "length_of_letter": length / max(1, letters),
            "reset": _or_0(begins - ends),
            "slope": _or_0(ends - middle),
            "fall": _or_0(goes_on - ends),
            "tail": self._tail(word, after),
            "rise": float(before[-5:].mean() - before[:5].mean()) if len(before) >= 10 else 0.0,
        }

    def _tail(self, word: Word, after: Word) -> float:
        """Seconds for which it sounds beyond its last letter."""
        level, end = self._level, int(word.end * 100)
        first = min(int(word.start * 100), len(level) - 1)
        loudest = float(np.percentile(level[first : max(end, first + 1) + 1], 90))
        last = min(int(after.start * 100) if after.start > word.end else end, len(level))
        at = end
        while at < last and level[at] > loudest - _FADES:
            at += 1
        return (at - end) * STEP

    def _height(self, start: float, end: float) -> float:
        """Of the voice, in half tones."""
        found = _median_pitch(self._pitch[int(start * 100) : int(end * 100)])
        return found if math.isnan(found) else float(12 * np.log2(np.maximum(found, 1) / 100.0))

    def _of_text(self, one: Placed, after: Placed) -> dict[str, float]:
        quran, number, following = self._quran, one.word.number, after.word.number
        place = quran.places[number]
        consonants, next_consonants = quran.skeletons[number], quran.skeletons[following]
        sign = next((c for c in reversed(quran.words[number]) if c in _SIGNS or c in _OTHER_SIGNS), "")
        return {
            "ends_verse": quran.verse(number) != quran.verse(following),
            "ends_passage": one.passage != after.passage,
            **{name: sign == mark for mark, name in _SIGNS.items()},
            "sign_other": sign in _OTHER_SIGNS,
            "place": place.word,
            "words_left": quran.length[place.verse] - place.word,
            "is_last": quran.ends_verse(number),
            "is_function": consonants in _FUNCTION,
            "next_is_function": next_consonants in _FUNCTION,
            "next_connects": next_consonants in _CONNECTS,
            "next_and": next_consonants.startswith(("و", "ف")),
            "punctuation": self._punctuation(number),
        }

    def _of_flow(self, word: Word, after: Word) -> dict[str, float]:
        flow, end = self._flow, word.end
        since = end - 0.15
        pauses = flow.pauses_in(since, max(after.start + 0.05, since + 0.1), 0.1)
        longest = max(pauses, key=lambda pause: pause.length, default=None)
        over = flow.pause_from(end - 0.05, 0.1)
        sounds_until = over.start if over and over.start <= after.start + 0.05 else after.start
        middle = _median_pitch(_frames(self._pitch, end - 0.9, end - 0.5))
        last = _median_pitch(_frames(self._pitch, end - 0.4, end))
        loud_before, loud_after = _frames(flow.level, end - 0.45, end - 0.15), _frames(flow.level, end - 0.1, end + 0.1)
        return {
            "dip": longest.length if longest else 0.0,
            "depth": longest.depth if longest else 0.0,
            "dips": sum(pause.length for pause in pauses),
            "held": float(min(_LONGEST_HELD, max(0.0, sounds_until - end))),
            "breathes": longest is not None and longest.length >= UNIT_PAUSE,
            "drop": float(np.median(loud_before)) - float(np.median(loud_after)) if len(loud_after) else 0.0,
            "cadence": _or_0(float(12 * np.log2(last / middle))),
            "is_long": word.end - word.start >= _LONG_WORD,
            "goes_back": after.number <= word.number,
        }


def _with_neighbours(rows: Sequence[dict[str, float]], name: str) -> None:
    """The same of the gap before and of the one after, and how many of the three on both sides have less."""
    values = [row[name] for row in rows]
    for n, row in enumerate(rows):
        near = values[max(0, n - 3) : n] + values[n + 1 : n + 4]
        row[f"{name}_before"] = values[n - 1] if n else 0.0
        row[f"{name}_after"] = values[n + 1] if n + 1 < len(rows) else 0.0
        row[f"{name}_rank"] = float(np.mean([values[n] > other for other in near])) if near else 0.5


def _frames(measure: NDArray[np.float32], start: float, end: float) -> NDArray[np.float32]:
    """At least one, unless the recording is over."""
    first = int(max(0.0, start) / STEP)
    return measure[first : int(max(first + 1, end / STEP))]


def _median_pitch(pitch: NDArray[np.float32]) -> float:
    """Not a number where there is hardly any voice."""
    voiced = pitch[(pitch > _VOICE[0]) & (pitch < _VOICE[1])]
    return float(np.median(voiced)) if len(voiced) >= 3 else math.nan


def _or_0(value: float) -> float:
    return 0.0 if math.isnan(value) else value


def _longest(values: NDArray[np.bool_]) -> int:
    """How many frames in a row are so."""
    longest = here = 0
    for value in values:
        here = here + 1 if value else 0
        longest = max(longest, here)
    return longest
