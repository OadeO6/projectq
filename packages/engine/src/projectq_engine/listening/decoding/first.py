"""The first words: all that the sound itself says clearly. The passes that follow complete and correct them."""

from collections.abc import Callable, Sequence
from functools import cache

from projectq_engine.listening.decoding.again import Understood, added
from projectq_engine.listening.decoding.compared import Comparison
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.decoding.labels import place_phrases, place_verses, place_words
from projectq_engine.listening.decoding.prior import likely_verses
from projectq_engine.listening.decoding.spotted import Spotting
from projectq_engine.listening.decoding.times import not_held_too_long, outside_pauses
from projectq_engine.listening.likelihood.evidence import Evidence
from projectq_engine.listening.likelihood.fit import Fit
from projectq_engine.listening.models.main import Numbers
from projectq_engine.listening.sound import Samples
from projectq_engine.listening.sound.enhanced import enhanced
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import measured
from projectq_engine.listening.words import Passage, Word, in_time
from projectq_engine.listening.writing import ROW
from projectq_engine.quran import Verse

Second = Callable[[], Numbers]


class FirstWords:
    def __init__(self, tables: Tables, hear: Callable[[Samples], Numbers]) -> None:
        """hear: the main model, for the clearer copy of a recording that needs one."""
        self._tables, self._hear = tables, hear

    def find(self, sound: Samples, numbers: Numbers, flow: Flow, second: Second) -> list[Word]:
        """numbers: what the main model says of the sound. second: lets the second one hear it, for the same rows. That
        takes long, and is done when its numbers are needed for the first time, once."""
        quran, writing = self._tables.quran, self._tables.writing
        second = cache(second)
        fit = Fit(writing.stream)
        heard = Heard(self._tables, numbers, flow)
        passages, verses = self._read(heard, second, fit)
        understood = Understood(passages, verses, heard.text, flow, quran)
        if understood.too_little() and not understood.is_talk(writing):
            copy = enhanced(sound)
            again = Heard(self._tables, self._hear(copy), Flow(measured(copy)))
            clearer, _ = self._read(again, None, fit, verses)
            evidence = Evidence(fit, again.numbers, second)
            passages = added(passages, clearer, verses, evidence, flow, quran, writing)

        words = in_time(word for passage in passages for word in passage.words)
        words = not_held_too_long(outside_pauses(words, flow, quran), quran, writing)
        place_verses(words, quran)
        place_words(words, quran, writing)
        place_phrases(words, quran, writing)
        return words

    def _read(
        self, heard: Heard, second: Second | None, fit: Fit, verses: Sequence[Verse] = ()
    ) -> tuple[list[Passage], Sequence[Verse]]:
        """The passages that were recited, and the verses of the one surah that they seem to be from, if there is one.
        verses: those, if they are known already."""
        quran, writing = self._tables.quran, self._tables.writing
        passages = heard.words(heard.verses())
        verses = verses or likely_verses(passages, len(heard.numbers) * ROW, quran)
        if verses:
            evidence = Evidence(fit, heard.numbers, second)
            bound = heard.words(self._tables.candidates.with_neighbours(verses))
            passages, only_bound = Comparison(verses, evidence, heard.flow, quran, writing).one_reading(passages, bound)
            passages = Spotting(verses, evidence, heard.flow, quran, writing).with_verses(passages, only_bound)
        return passages, verses
