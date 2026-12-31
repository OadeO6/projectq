"""The first words: all that the sound itself says clearly. The passes that follow complete and correct them."""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from functools import partial

from projectq_engine.listening.decoding.again import Understood, added
from projectq_engine.listening.decoding.compared import Comparison
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.decoding.labels import place_phrases, place_verses, place_words
from projectq_engine.listening.decoding.prior import likely_verses
from projectq_engine.listening.decoding.spotted import Spotting
from projectq_engine.listening.decoding.times import not_held_too_long, outside_pauses
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.likelihood.evidence import Evidence
from projectq_engine.listening.likelihood.fit import Fit
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.sound.enhanced import enhanced
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import measured
from projectq_engine.listening.words import Passage, Word, in_time
from projectq_engine.listening.writing import ROW
from projectq_engine.quran import Verse

Second = Callable[[], Numbers]

_COPY = "clearer copy"
"""As it is named among what failed."""


@dataclass(frozen=True)
class First:
    """What a round of the passes begins with."""

    words: list[Word]
    verses: set[Verse]
    """Among which the words were looked for."""
    of_one: Sequence[Verse]
    """The verses of the one surah that the words seem to be from, if there is one."""
    is_hard: bool
    """Much of the sound was not understood."""


class FirstWords:
    """Of one recording. They can be looked for again, among more verses. What was learned of the recording the first
    time is kept: which surah it is, whether it is talk, and what is heard in a clearer copy."""

    def __init__(self, heard: Heard, asked: Asked, tables: Tables, failures: Failures) -> None:
        self._heard, self._asked, self._tables = heard, asked, tables
        self._failures, self._fit = failures, Fit(tables.writing.stream)
        self._of_one: Sequence[Verse] = ()
        self._is_talk: bool | None = None
        self._clearer: tuple[Numbers, list[Passage]] | None = None

    def found(self, named: Collection[Verse] = ()) -> First:
        """named: verses that the recording could be from beside those that the main model's text names."""
        heard, tables = self._heard, self._tables
        quran, writing, flow = tables.quran, tables.writing, heard.flow
        verses = heard.verses(named)
        passages, self._of_one, looked_among = self._read(heard, verses, self._asked.second, self._of_one)
        understood = Understood(passages, self._of_one, heard.text, flow, quran)
        is_hard = understood.too_little()
        if self._is_talk is None:
            self._is_talk = is_hard and understood.is_talk(writing)
        if is_hard and not self._is_talk and _COPY not in self._failures.of:  # it would fail again
            passages = self._failures.unless_it_fails(_COPY, passages, partial(self._with_copy, passages))

        words = in_time(word for passage in passages for word in passage.words)
        words = not_held_too_long(outside_pauses(words, flow, quran), quran, writing)
        place_verses(words, quran)
        place_words(words, quran, writing)
        place_phrases(words, quran, writing)
        return First(words, looked_among, self._of_one, is_hard)

    def _with_copy(self, passages: list[Passage]) -> list[Passage]:
        tables, of_one = self._tables, self._of_one
        if self._clearer is None:
            copy = enhanced(self._heard.sound)
            again = Heard(tables, copy, self._asked.of_copy(copy), Flow(measured(copy)))
            self._clearer = again.numbers, self._read(again, again.verses(), None, of_one)[0]
        numbers, clearer = self._clearer
        evidence = Evidence(self._fit, numbers, self._asked.second)
        return added(passages, clearer, of_one, evidence, self._heard.flow, tables.quran, tables.writing)

    def _read(
        self, heard: Heard, verses: Sequence[Verse], second: Second | None, of_one: Sequence[Verse]
    ) -> tuple[list[Passage], Sequence[Verse], set[Verse]]:
        """The passages that were recited; the verses of the one surah that they seem to be from, if there is one; and
        all verses among which they were looked for. of_one: those of the one surah, if they are known already."""
        quran, writing = self._tables.quran, self._tables.writing
        passages = heard.words(verses)
        looked_among = {*verses}
        of_one = of_one or likely_verses(passages, len(heard.numbers) * ROW, quran)
        if of_one:
            evidence = Evidence(self._fit, heard.numbers, second)
            bound = heard.words(self._tables.candidates.with_neighbours(of_one))
            looked_among |= {*of_one} if bound else set()
            passages, only_bound = Comparison(of_one, evidence, heard.flow, quran, writing).one_reading(passages, bound)
            passages = Spotting(of_one, evidence, heard.flow, quran, writing).with_verses(passages, only_bound)
        return passages, of_one, looked_among
