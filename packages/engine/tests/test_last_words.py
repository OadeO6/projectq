"""The passes after the words are held to the pauses, and the passages that they leave."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.passes.by_room import with_words_by_room
from projectq_engine.listening.passes.foreign import without_words_of_other_surahs
from projectq_engine.listening.passes.left_out import with_words_left_out
from projectq_engine.listening.passes.one_sound import (
    with_formulas_in_verses,
    without_unannounced_surahs,
    without_words_in_words,
)
from projectq_engine.listening.passes.only_read import with_words_only_read
from projectq_engine.listening.passes.quotes import without_unheard_quotations
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.swallowed import with_swallowed_words
from projectq_engine.listening.recited import passages_of
from projectq_engine.listening.words import (
    EDGES,
    FORMULAS,
    LETTERS,
    MISSING,
    QUOTED,
    READERS,
    SKIPPED,
    UNITS,
    Word,
    in_time,
)
from voices import (
    SOME,
    Answers,
    Said,
    Voice,
    after,
    as_said,
    at_the_times_of,
    here,
    make_folder,
    make_tables,
    new,
    places,
    there,
    without,
)

TALK = "شكرا جزيلا لكم جميعا على حضوركم في هذا المكان"

# Words of another surah


def in_36(tables: Tables, words: list[Word], voice: Voice, **answers: Any) -> list[Word]:
    recording = Recording(tables, voice.heard, Answers(voice, **answers), words, seed=1, of_one=[(36, 12)])
    return without_words_of_other_surahs(words, recording)


@pytest.mark.parametrize(
    ("first", "last", "seconds", "by", "reads", "stays"),
    [
        (3, 5, 1, "search", TALK, False),
        (3, 9, 1, "search", TALK, True),
        (3, 5, 9, "search", TALK, True),
        (3, 5, 1, QUOTED, TALK, True),
        (3, 5, 1, UNITS, TALK, False),
        (3, 5, 1, "search", "", True),
    ],
    ids=["a few", "seven", "far away", "found by its letters", "read before", "written by both"],
)
def test_a_few_words_of_another_surah_are_misheard(
    tables: Tables, first: int, last: int, seconds: float, by: str, reads: str, stays: bool
) -> None:
    voice = Voice(tables).verse(36, 12).pause(seconds).verse(2, 254, first, last).pause(seconds).verse(36, 13)
    words = [replace(w, by=by) if tables.quran.verse(w.number)[0] == 2 else w for w in voice.said]
    found = in_36(tables, words, voice, reads=reads)
    assert (len(found) == len(words)) is stays


def test_a_whole_verse_of_another_surah_was_recited(tables: Tables) -> None:
    voice = Voice(tables).verse(112, 2).pause(1).verse(36, 12)
    assert len(in_36(tables, voice.said, voice, reads=TALK)) == len(voice.said)
    assert len(in_36(tables, voice.said[1:], voice, reads=TALK)) == len(voice.said) - 2
    assert len(after(without_words_of_other_surahs, voice, voice.said[1:], reads=TALK)) == len(voice.said) - 1, (
        "nobody knows of which surah it is"
    )


# Words that a neighbour was laid over


def test_words_under_a_long_one_come_back_with_their_times(tables: Tables) -> None:
    voice = Voice(tables).verse(24, 4)
    held = [*voice.said[:4], replace(voice.said[4], end=voice.said[9].start), *voice.said[9:]]
    found = after(with_swallowed_words, voice, held)
    assert at_the_times_of(found, voice.said) and len(new(found, EDGES)) == 4
    late = [*voice.said[:5], replace(voice.said[9], start=voice.said[5].start), *voice.said[10:]]
    assert at_the_times_of(after(with_swallowed_words, voice, late), voice.said)


@pytest.mark.parametrize("missing", [2, 13])
def test_not_for_two_words_nor_for_thirteen(tables: Tables, missing: int) -> None:
    voice = Voice(tables).verse(24, 4)
    held = [voice.said[0], replace(voice.said[1], end=voice.said[2 + missing].start), *voice.said[2 + missing :]]
    assert len(after(with_swallowed_words, voice, held)) == len(held)


def test_nor_when_he_leapt(tables: Tables) -> None:
    voice = Voice(tables).verse(24, 4, 1, 4).hold(2).verse(24, 4, 9)
    assert len(after(with_swallowed_words, voice, voice.said)) == len(voice.said)


# Words that only the room speaks for


@pytest.mark.parametrize(
    ("first", "last", "seconds", "found"),
    [(6, 6, 0.4, True), (6, 7, 0.9, True), (6, 7, 0.2, False), (6, 7, 4.5, False), (4, 8, 2.4, False)],
    ids=["one", "two", "no room", "too much", "five words"],
)
def test_a_masked_word_was_said_if_there_is_room(
    tables: Tables, first: int, last: int, seconds: float, found: bool
) -> None:
    voice = Voice(tables).verse(36, 12, 1, first - 1).mumble(seconds).verse(36, 12, last + 1)
    recording = Recording(tables, voice.heard, Answers(voice), voice.said, seed=1)
    words = with_words_by_room([*voice.said], recording)
    assert places(voice, new(words, MISSING)) == (f"36:12:{first}-{last}" if found else "")
    assert [number for number, _, _ in recording.inferred] == [word.number for word in new(words, MISSING)]


def test_not_if_a_pause_or_a_talk_is_there(tables: Tables) -> None:
    for voice in (
        Voice(tables).verse(36, 12, 1, 5).pause(0.9).verse(36, 12, 8),
        Voice(tables).verse(36, 12, 1, 5).talk("شكر جزل").verse(36, 12, 8),
        Voice(tables).verse(36, 12, 1, 5).sing(1.2).verse(36, 12, 8),
        Voice(tables).verse(36, 12, 1, 5).hold(0.9).verse(36, 12, 8),  # no letter: the next word sings into it
    ):
        assert len(after(with_words_by_room, voice, voice.said)) == len(voice.said)


@pytest.mark.parametrize(("formula", "found"), [("istiadha", "36:12:6-7"), ("basmala", "")])
def test_words_are_laid_over_an_istiadha_but_not_over_a_basmala(tables: Tables, formula: str, found: str) -> None:
    """A fault of engine1-fork's that is kept: it forgets that the isti'adha is a formula too."""
    voice = Voice(tables).verse(36, 12, 1, 5).mumble(0.9).verse(36, 12, 8)
    number, start = tables.quran.formulas[formula], voice.said[4].end + 0.1
    said = [Word(n, start + 0.15 * m, start + 0.15 * (m + 1), FORMULAS) for m, n in enumerate(number)]
    words = after(with_words_by_room, voice, in_time([*voice.said, *said]))
    assert places(voice, new(words, MISSING)) == found and len(new(words, FORMULAS)) == len(said)


def test_words_between_two_verses_may_be_masked_too(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 11, 12).mumble(1.1).pause(1).verse(36, 13)
    assert places(voice, new(after(with_words_by_room, voice, voice.said), MISSING)) == "36:12:13-14"


def test_the_edge_of_a_verse_may_be_masked_too(tables: Tables) -> None:
    """He goes back to another verse there, so that only the words of this one say what is missing."""
    voice = Voice(tables).verse(36, 12, 1, 12).mumble(1.1).pause(1).verse(36, 2)
    assert places(voice, new(after(with_words_by_room, voice, voice.said), MISSING)) == "36:12:13-14"
    voice = Voice(tables).verse(36, 20).pause(1).mumble(0.7).verse(36, 12, 3)
    assert places(voice, new(after(with_words_by_room, voice, voice.said), MISSING)) == "36:12:1-2"
    alone = Voice(tables).verse(36, 12, 11, 12).mumble(1.1).pause(1).verse(36, 2)
    assert len(after(with_words_by_room, alone, alone.said)) == len(alone.said), "two words are no chain"


# Words that the reciter left out


def left_out(voice: Voice, words: list[Word]) -> tuple[str, int, int]:
    """And how many of them are said to be left out, and to be in the sound of a neighbour."""
    recording = Recording(voice.tables, voice.heard, Answers(voice), words, seed=1)
    found = with_words_left_out([replace(word) for word in words], recording)
    return places(voice, new(found, SKIPPED)), len(recording.left_out), len(recording.inferred)


@pytest.mark.parametrize(
    ("say", "found"),
    [
        (lambda v: v.verse(36, 12, 1, 5).verse(36, 12, 7), "36:12:6-6"),
        (lambda v: v.verse(36, 12, 1, 5).verse(36, 12, 8), "36:12:6-7"),
        (lambda v: v.verse(36, 12, 1, 5).verse(36, 12, 9), ""),
        (lambda v: v.verse(36, 12, 1, 5).pause(1).verse(36, 12, 7), ""),
        (lambda v: v.verse(36, 12, 5, 5).verse(36, 12, 7), ""),
        (lambda v: v.verse(36, 12, 1, 7).verse(36, 12, 9).pause(1).verse(36, 12, 8, 10), ""),
        (lambda v: v.verse(36, 12, 1, 13).pause(1).verse(36, 13), "36:12:14-14"),
        (lambda v: v.verse(36, 12, 1, 13).pause(5).verse(36, 13), ""),
        (lambda v: v.verse(36, 12).pause(1).verse(36, 13, 2), "36:13:1-1"),
        (lambda v: v.verse(36, 12).pause(1).verse(36, 13, 4), ""),
        (lambda v: v.verse(36, 11).pause(1).verse(36, 13, 2), ""),
    ],
    ids=[
        *("one", "two", "three", "a pause", "one word is no chain", "it is said near by"),
        *("the end of a verse", "a long time", "the beginning", "three at the beginning", "another verse before it"),
    ],
)
def test_one_or_two_words_that_were_left_out_are_shown(tables: Tables, say: Any, found: str) -> None:
    voice = say(Voice(tables))
    numbers = len(new(after(with_words_left_out, voice, voice.said), SKIPPED))
    assert left_out(voice, voice.said) == (found, numbers, 0)


def test_a_word_that_was_stretched_over_the_missing_one_gives_it_time(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    stretched = replace(voice.said[5], end=voice.said[7].start)
    words = [*voice.said[:5], stretched, *voice.said[7:]]
    assert left_out(voice, words) == ("36:12:7-7", 0, 1)


def test_nothing_is_shown_where_another_verse_has_another_word(tmp_path: Path) -> None:
    """7:61 and 7:67 differ only there: "there is no error in me", "there is no folly in me"."""
    for number, (verses, found) in enumerate({((7, 61),): "7:61:5-5", ((7, 61), (7, 67)): ""}.items()):
        (tmp_path / str(number)).mkdir()
        some = [*SOME, *((surah, ayah, ayah) for surah, ayah in verses)]
        few = make_tables(make_folder(tmp_path / str(number), some))
        voice = Voice(few).verse(7, 61, 1, 4).verse(7, 61, 6)
        assert left_out(voice, voice.said)[0] == found


# Words that only the other models hear


@pytest.mark.parametrize(
    ("reads", "found"), [("", "36:13:1-8"), (TALK, ""), ("شكرا " + TALK, "")], ids=["both", "talk", "other talk"]
)
def test_what_both_models_write_is_put_in(tables: Tables, reads: str, found: str) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).verse(36, 13, clear=0.0)
    known = len(tables.quran.numbers((36, 12)))
    words = after(with_words_only_read, voice, voice.said[:known], reads=reads, third=voice)
    last = tables.quran.length[(36, 13)]
    assert places(voice, new(words, READERS)) == (f"36:13:1-{last}" if found else "")


def test_the_third_model_says_when_they_are_said(tables: Tables) -> None:
    dull, clear = (Voice(tables).verse(36, 12).pause(1).verse(36, 13, clear=c) for c in (0.0, 0.95))
    words = after(with_words_only_read, dull, dull.said[:14], third=clear)
    assert at_the_times_of(words, clear.said, 0.35)


# Quotations


def test_in_a_quotation_every_word_is_heard(tables: Tables) -> None:
    voice = Voice(tables).talk(TALK).talk(TALK).verse(24, 4, 1, 6).talk(TALK).talk(TALK)
    start = voice.said[-1].end
    more = [Word(voice.said[-1].number + n, start + 0.4 * (n - 1), start + 0.4 * n) for n in (1, 2, 3)]
    found = after(without_unheard_quotations, voice, [*voice.said, *more])
    assert at_the_times_of(found, voice.said, 0)
    recited = Voice(tables).verse(24, 4, 1, 6).talk(TALK).talk(TALK)
    assert len(after(without_unheard_quotations, recited, [*recited.said, *more])) == len(recited.said) + 3, (
        "there is no talk before it"
    )


def test_two_words_are_no_quotation_but_a_short_verse_is(tables: Tables) -> None:
    for (surah, ayah, last), stays in (((24, 4, 2), False), ((112, 2, 2), True), ((24, 4, 3), True)):
        voice = Voice(tables).talk(TALK).talk(TALK).verse(surah, ayah, 1, last).talk(TALK).talk(TALK)
        assert (len(after(without_unheard_quotations, voice, voice.said)) == len(voice.said)) is stays


# Words that cannot stand where they are


def test_the_end_of_16_98_is_no_istiadha(tables: Tables) -> None:
    voice = Voice(tables).verse(16, 98)
    formula = tables.quran.formulas["istiadha"]
    words = [replace(w, number=formula[n - 3]) if n >= 4 else w for n, w in enumerate(voice.said)]
    assert at_the_times_of(after(with_formulas_in_verses, voice, words), voice.said, 0)
    alone = Voice(tables).verse(16, 98, 1, 1).formula("istiadha")
    assert at_the_times_of(after(with_formulas_in_verses, alone, alone.said), alone.said, 0)


def test_a_word_inside_another_one_is_the_same_sound(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    long, short = here(8, 3.4, 4.2), there(3, 3.6, 3.7)
    words = as_said(tables, [long, short, there(4, 4.15, 4.3)])
    assert places(voice, after(without_words_in_words, voice, words)) == "36:12:8-8 2:254:4-4"
    words[1].by = QUOTED
    assert len(after(without_words_in_words, voice, words)) == 3
    wide: list[Said] = [((36, 1, 1), 1, 3), there(3, 1.5, 2.5)]
    opening, over = as_said(tables, wide)
    assert len(after(without_words_in_words, voice, [opening, over])) == 2
    assert len(after(without_words_in_words, voice, [replace(opening, by=LETTERS), over])) == 1


def test_no_surah_begins_right_after_another_one_without_the_basmala(tables: Tables) -> None:
    voice = Voice(tables).verse(111, 5).verse(112, 1)
    added = [replace(w, by=MISSING) if tables.quran.verse(w.number)[0] == 112 else w for w in voice.said]
    found = after(without_unannounced_surahs, voice, added)
    assert {tables.quran.verse(word.number)[0] for word in found} == {111}
    assert len(after(without_unannounced_surahs, voice, voice.said)) == len(voice.said), "the search found it"
    heard = Voice(tables).verse(111, 5).formula("basmala").verse(112, 1)
    words = [replace(w, by=MISSING) if tables.quran.verse(w.number)[0] == 112 else w for w in heard.said]
    recited = [word for word in words if not tables.quran.is_formula(word.number)]
    assert len(after(without_unannounced_surahs, heard, recited)) == len(recited)


# The passages


def passages(voice: Voice, words: list[Word]) -> list[str]:
    recording = Recording(voice.tables, voice.heard, Answers(voice), words, seed=1)
    failures = Failures()
    found = [places(voice, p.words) for p in passages_of([replace(word) for word in words], recording, failures)]
    assert not failures.of
    return found


def test_the_basmala_belongs_to_the_first_surah(tables: Tables) -> None:
    voice = Voice(tables).formula("basmala").pause(1).verse(1, 2)
    assert passages(voice, voice.said) == ["1:1:1-4", "1:2:1-4"]
    voice = Voice(tables).formula("basmala").pause(1).verse(112, 1)
    assert passages(voice, voice.said) == ["0:1:1-4", "112:1:1-4"]


@pytest.mark.parametrize("known", [[], [0, 1], [3, 4, 5]], ids=["nothing", "two words", "words in the middle"])
def test_a_passage_that_the_search_missed_is_found_by_its_letters(tables: Tables, known: list[int]) -> None:
    voice = Voice(tables).verse(36, 12)
    assert passages(voice, [voice.said[n] for n in known]) == ["36:12:1-14"]


def test_words_that_were_found_elsewhere_are_not_moved(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    moved = [replace(word, start=word.start + 1.5, end=word.end + 1.5) for word in voice.said[2:4]]
    assert passages(voice, moved) == [places(voice, moved)]


def test_what_was_left_out_is_not_rescued(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).verse(36, 12, 9)
    assert "36:12:1-14" not in passages(voice, in_time(without(voice)))
