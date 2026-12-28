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
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.likelihood.evidence import Evidence
from projectq_engine.listening.likelihood.fit import Fit
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Asked
from projectq_engine.listening.sound import Samples
from projectq_engine.listening.sound.enhanced import enhanced
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import measured
from projectq_engine.listening.words import Passage, Word, in_time
from projectq_engine.listening.writing import ROW
from projectq_engine.quran import Verse

Second = Callable[[], Numbers]


def first_words(sound: Samples, heard: Heard, asked: Asked, tables: Tables, failures: Failures) -> list[Word]:
    """heard: the sound as the main model heard it."""
    quran, writing, flow = tables.quran, tables.writing, heard.flow
    fit, second = Fit(writing.stream), cache(asked.second)  # it takes long, and is asked for in several places
    passages, verses = _read(heard, second, fit, tables)
    understood = Understood(passages, verses, heard.text, flow, quran)
    if understood.too_little() and not understood.is_talk(writing):

        def with_copy() -> list[Passage]:
            copy = enhanced(sound)
            again = Heard(tables, asked.of_copy(copy), Flow(measured(copy)))
            clearer, _ = _read(again, None, fit, tables, verses)
            evidence = Evidence(fit, again.numbers, second)
            return added(passages, clearer, verses, evidence, flow, quran, writing)

        passages = failures.unless_it_fails("clearer copy", passages, with_copy)

    words = in_time(word for passage in passages for word in passage.words)
    words = not_held_too_long(outside_pauses(words, flow, quran), quran, writing)
    place_verses(words, quran)
    place_words(words, quran, writing)
    place_phrases(words, quran, writing)
    return words


def _read(
    heard: Heard, second: Second | None, fit: Fit, tables: Tables, verses: Sequence[Verse] = ()
) -> tuple[list[Passage], Sequence[Verse]]:
    """The passages that were recited, and the verses of the one surah that they seem to be from, if there is one.
    verses: those, if they are known already."""
    quran, writing = tables.quran, tables.writing
    passages = heard.words(heard.verses())
    verses = verses or likely_verses(passages, len(heard.numbers) * ROW, quran)
    if verses:
        evidence = Evidence(fit, heard.numbers, second)
        bound = heard.words(tables.candidates.with_neighbours(verses))
        passages, only_bound = Comparison(verses, evidence, heard.flow, quran, writing).one_reading(passages, bound)
        passages = Spotting(verses, evidence, heard.flow, quran, writing).with_verses(passages, only_bound)
    return passages, verses
