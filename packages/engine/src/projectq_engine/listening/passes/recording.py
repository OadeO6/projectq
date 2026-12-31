"""What the passes know of a recording, and what several of them ask of its words."""

import math
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass
from functools import cached_property, partial
from typing import Any

import numpy as np

from projectq_engine.listening.decoding.first import First
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.likelihood.aligned import laid
from projectq_engine.listening.likelihood.evidence import LESS_SURE
from projectq_engine.listening.likelihood.fit import Fit
from projectq_engine.listening.likelihood.spots import Spots
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.passes.hearing import Hearing, ThirdHearing
from projectq_engine.listening.passes.readings import Readings
from projectq_engine.listening.passes.runs import Runs
from projectq_engine.listening.sound.flow import Interval, left_over
from projectq_engine.listening.sound.held import HeldSound
from projectq_engine.listening.sound.likeness import Likeness
from projectq_engine.listening.words import GAPS, READ, SEARCH, UNITS, Timed, Word, in_time
from projectq_engine.listening.writing import NOTHING, ROW, Symbols
from projectq_engine.quran import Verse, skeleton

_AROUND = 0.12
"""Seconds on both sides of a word that are its own."""
_MOST_FILLED = 4
UNIT_PAUSE = 0.25
"""Seconds. Units of sound are what lies between pauses of at least this length."""
BREATH = 0.2
"""Seconds. The shortest pause after which a reciter may say again what was just said."""
_SOON = 8.0
"""Seconds. No reason is known for the number."""
WRITTEN = {READ, UNITS}
"""Words that are there because a model wrote them."""
HEARD_BY_MAIN = {SEARCH, GAPS}
"""Words that the main model heard clearly enough to stand on their own."""


_SOUNDING, LONG_PAUSE = 0.5, 0.8
"""The part of a word's time that has sound, and seconds. A breath between two words may take 0.6 s."""
_BESIDE = 0.05
"""Seconds on both sides of a word that belong to it."""
_USUAL, _NEAR_AND_FAR, _ENOUGH = (0.15, 1.5), (20.0, 60.0), 3
"""Seconds of a word that shows how fast somebody recites, seconds around a time in which such words are looked for, and
how many are enough. No reason is known for the numbers."""

TOO_FAST, SPEECH, NEVER_SAID = "too fast", "speech", "never said"
"""Why words were taken out."""


@dataclass(frozen=True)
class Removed:
    """Words that a pass took out of a group, because they are not said there. A later pass may ask."""

    why: str
    start: float
    end: float
    """Of the group."""
    words: list[int]


class Recording:
    def __init__(
        self,
        tables: Tables,
        heard: Heard,
        asked: Asked,
        first_words: Iterable[Word],
        seed: int,
        of_one: Sequence[Verse] = (),
        is_hard: bool = False,
    ) -> None:
        """seed: for what a pass takes by chance. It comes from the sound: the same sound gives the same words.
        of_one, is_hard: see `First`."""
        self.surah, self.is_hard = of_one[0][0] if of_one else None, is_hard
        self.removed: list[Removed] = []
        self.inferred: list[Timed] = []
        """Words of which the text says that they were recited, and no model that it hears them. They get a note."""
        self.left_out: list[Timed] = []
        """Words that the reciter left out, and that are shown all the same. They get another one."""
        self.seed = seed
        self.quran, self.writing, self.texts = tables.quran, tables.writing, tables.texts
        self.candidates = tables.candidates
        self.flow = heard.flow
        self.numbers: Numbers = heard.numbers
        """The main model's."""
        self.beside_formulas: Numbers = heard.beside_formulas
        """The same, with nothing in them where a formula is said."""
        self.fit, self.spots = Fit(self.writing.stream), Spots(self.writing.stream)
        self.runs = Runs(self.quran, self.writing, self.spots)
        self.readings = Readings(asked, self._times(first_words), self.writing)
        self.asked = asked
        self.sound = heard.sound
        self.main_hearing = Hearing(self.beside_formulas, self.spots, self.writing)
        self.third_hearing = ThirdHearing(asked, self.numbers, self.spots, self.writing)
        self._read_as = tables.read_as

    def after(self, first: First) -> "Recording":
        """For another round of the passes, which begins with other words. What is known of the sound stays known."""
        again = copy(self)
        again.removed, again.inferred, again.left_out = [], [], []
        again.surah, again.is_hard = first.of_one[0][0] if first.of_one else None, first.is_hard
        again.readings = self.readings.after(self._times(first.words))
        return again

    def _times(self, words: Iterable[Word]) -> list[Interval]:
        return [(word.start, word.end) for word in self.recited(words)]

    @property
    def second(self) -> Numbers:
        """What the second model says, for the same rows."""
        return self.asked.second()

    @cached_property
    def second_hearing(self) -> Hearing:
        return Hearing(self.second, self.spots, self.writing)

    @contextmanager
    def forgets_if_it_fails(self) -> Iterator[None]:
        """What a pass noted here is no more true than the words that it did not come to give."""
        noted: list[list[Any]] = [self.removed, self.inferred, self.left_out]
        counts = [len(notes) for notes in noted]
        try:
            yield
        except Exception:
            for notes, count in zip(noted, counts, strict=True):
                del notes[count:]
            raise

    def remove(self, why: str, group: Sequence[Word], wrong: Iterable[Word]) -> None:
        """Notes that a pass takes these words out of a group. It takes them out itself."""
        start, end = round(group[0].start, 2), round(group[-1].end, 2)
        self.removed.append(Removed(why, start, end, [word.number for word in self.recited(wrong)]))

    @cached_property
    def held_sound(self) -> HeldSound:
        return HeldSound(self.flow, self.beside_formulas)

    @cached_property
    def likeness(self) -> Likeness:
        return Likeness(self.sound)

    def stands_out(self, words: Sequence[int], start: float, end: float, enough: float) -> float:
        """How well the letters of these words fit these seconds, by the model that hears them better. The second one is
        asked if the main one does not find them good enough."""
        by_main = self.main_hearing.stands_out(words, start, end)
        if by_main >= enough:
            return by_main
        return max(by_main, self.second_hearing.stands_out(words, start, end) - LESS_SURE)

    def judge(self, enough: float) -> "Judge":
        """The same by the main model alone, unless the recording is hard."""
        return partial(self.stands_out, enough=enough) if self.is_hard else self.main_hearing.stands_out

    @property
    def length(self) -> float:
        return len(self.numbers) * ROW

    def recited(self, words: Iterable[Word]) -> list[Word]:
        """Those that are of the Quran, and not of a formula."""
        return [word for word in words if not self.quran.is_formula(word.number)]

    def owns_its_sound(self, word: Word) -> bool:
        """May no other word be laid over it? True of all but the words of an isti'adha: engine1-fork asks for the
        basmala only where it means both formulas. It is a fault, kept while its code is moved (docs/engine.md)."""
        return word.number not in self.quran.formulas["istiadha"]

    def surah_of(self, words: Sequence[Word]) -> int:
        """The one that most of them are of."""
        return Counter(self.quran.verse(word.number)[0] for word in words).most_common(1)[0][0]

    def read_as(self, numbers: Iterable[int]) -> str:
        """These words, as the reading model would write them."""
        return " ".join(self._read_as[number] for number in numbers)

    def laid(self, words: Iterable[int], start: float, end: float) -> list[Timed]:
        """These words over these seconds, all of them. Empty when there is no room."""
        first, stop = max(0, int(start / ROW)), max(0, int(end / ROW))
        return laid(self.beside_formulas, first, stop, words, self.writing)[0]

    def consonants_in(self, start: float, end: float) -> list[tuple[float, str]]:
        """What the main model writes there by itself, without alefs and marks: when, and which consonant."""
        first = max(0, int(start / ROW))
        best = self.beside_formulas[first : max(first, int(end / ROW))].argmax(1).tolist()
        found = []
        for row, (before, symbol) in enumerate(zip([NOTHING, *best], best, strict=False), first):
            if symbol not in (before, NOTHING):
                consonant = skeleton(self.writing.signs[symbol])
                if consonant:
                    found.append((row * ROW, consonant))
        return found

    def unit_of(self, start: float, end: float, within: float = 0.05) -> Interval | None:
        """The unit of sound in which these seconds are. within: how far they may reach out of it."""
        units = self.flow.units(UNIT_PAUSE)
        return next(((a, b) for a, b in units if a - within <= start and end <= b + within), None)

    def letters_as_in_text(self, numbers: Iterable[int]) -> Symbols:
        """Of these words, but those of a formula with the alef that stands in the text (ٱ). The main model hardly ever
        writes it: it writes ا. It is a fault of engine1-fork's in two passes, kept while its code is moved
        (docs/engine.md)."""
        formula = self.quran.is_formula
        letters = [
            self.writing.letters_in(self.quran.words[n]) if formula(n) else self.writing.letters(n) for n in numbers
        ]
        return np.concatenate([np.zeros(0, np.int32), *letters])

    def without_word(self, words: Iterable[Word], before: float, after: float, shortest: float) -> list[Interval]:
        """The stretches of sound without a word, in time. before, after: what belongs to a word around its times."""
        taken = [(word.start - before, word.end + after) for word in words]
        return left_over(self.flow.units(UNIT_PAUSE), taken, (0.0, math.inf), shortest)

    def filled(self, words: Iterable[Word], shortest: float, find: "Find") -> list[Word]:
        """The words, and those that are found in stretches without one. After each find it begins again, because what
        is found shows where the next ones are. In 4 stretches at most, however long the recording is, as in
        engine1-fork (docs/engine.md)."""
        words = in_time(words)
        for _ in range(_MOST_FILLED):
            for stretch in self.without_word(words, _AROUND, _AROUND, shortest):
                new = find(stretch, words, self)
                if new:
                    words = in_time([*words, *new])
                    break
            else:
                break
        return words

    def is_silent(self, start: float, end: float) -> bool:
        """Is there hardly any sound, in a pause that is longer than a breath? No word is there then."""
        units = self.flow.units(UNIT_PAUSE)
        if self.sound_in(start, end) / max(end - start, 1e-6) >= _SOUNDING:
            return False
        middle = 0.5 * (start + end)
        before = max((until for _, until in units if until <= middle), default=0.0)
        after = min((since for since, _ in units if since >= middle), default=math.inf)
        return after - before >= LONG_PAUSE

    def sound_in(self, start: float, end: float) -> float:
        """Seconds."""
        return sum(max(0.0, min(b, end) - max(a, start)) for a, b in self.flow.units(UNIT_PAUSE))

    def free(self, taken: Iterable[Interval], start: float, end: float, shortest: float = 0.2) -> list[Interval]:
        """The sound between these seconds beside what is taken."""
        taken = [(since - _BESIDE, until + _BESIDE) for since, until in taken]
        return left_over(self.flow.units(UNIT_PAUSE), taken, (start, end), shortest)

    def pace(self, words: Iterable[Word], time: float) -> float | None:
        """Letters in a second around this time. None when there are too few words to say it."""
        words = [word for word in words if _USUAL[0] <= word.length <= _USUAL[1]]
        for around in _NEAR_AND_FAR:
            near = [word for word in words if abs(word.middle - time) <= around]
            if len(near) >= _ENOUGH:
                return float(np.median([len(self.writing.letters(word.number)) / word.length for word in near]))
        return None

    def goes_on(self, start: float, end: float) -> bool:
        """Is there no breath from shortly before this time to shortly after that one? Then a word that stands on both
        sides was said once."""
        return not self.flow.pauses_in(start - 0.1, end + 0.25, BREATH)

    def said_beside(self, numbers: Iterable[int], words: Sequence[Word], start: float, end: float) -> bool:
        """Is one of these words among the others less than 8 s before or after this stretch, and no breath between? A
        reciter who repeats takes one."""
        for number in numbers:
            ends = [w.end for w in words if w.number == number and w.end <= start + 0.2 and start - w.end < _SOON]
            if ends and self.goes_on(max(ends), start):
                return True
            starts = [w.start for w in words if w.number == number and w.start >= end - 0.2 and w.start - end < _SOON]
            if starts and not self.flow.pauses_in(end - 0.25, min(starts) + 0.1, BREATH):
                return True
        return False


Judge = Callable[[Sequence[int], float, float], float]
"""How well the letters of these words fit these seconds."""
Find = Callable[[Interval, Sequence[Word], Recording], list[Word]]
"""Words in a stretch of sound without one, given those around it."""


def last_before(words: Iterable[Word], time: float) -> Word | None:
    """Of the words that have ended by then, the one that ended last."""
    ended = sorted((word for word in words if word.end <= time), key=lambda word: word.end)
    return ended[-1] if ended else None


def first_after(words: Iterable[Word], time: float) -> Word | None:
    return min((word for word in words if word.start >= time), key=lambda word: word.start, default=None)
