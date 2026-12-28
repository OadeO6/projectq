"""Each pass by itself, on a made-up voice and words with a mistake that the pass is for. That real recordings give
engine1-fork's words is shown by `python -m tests.parity steps` and `side_by_side.py` (docs/engine.md)."""

from collections.abc import Iterable, Sequence
from dataclasses import replace

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.passes import order
from projectq_engine.listening.passes.alone import with_joined_words_split, with_words_alone
from projectq_engine.listening.passes.edges import with_edges_complete
from projectq_engine.listening.passes.gaps import with_words_in_gaps
from projectq_engine.listening.passes.leaps import without_leaps
from projectq_engine.listening.passes.openings import without_lone_fatiha
from projectq_engine.listening.passes.order import Pass, corrected
from projectq_engine.listening.passes.read import with_read_words
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.room import with_half_read_words
from projectq_engine.listening.passes.sung import with_sung_words
from projectq_engine.listening.passes.units import with_whole_units
from projectq_engine.listening.recited import recited
from projectq_engine.listening.words import EDGES, GAPS, LEAPS, READ, SUNG, UNITS, Word
from voices import Answers, Voice, letters, places


def after(one: Pass, voice: Voice, words: Iterable[Word], reads: str = "", second: Voice | None = None) -> list[Word]:
    """The words after this pass. words: those before it. reads, second: see Answers."""
    words = list(words)
    recording = Recording(voice.tables, voice.heard, Answers(voice, second, reads=reads), words)
    return one([replace(word) for word in words], recording)


def without(voice: Voice, *said: int) -> list[Word]:
    """The words of the voice but some, by their places in what was said."""
    gone = {range(len(voice.said))[n] for n in said}
    return [word for n, word in enumerate(voice.said) if n not in gone]


def new(words: Iterable[Word], by: str) -> list[Word]:
    return [word for word in words if word.by == by]


def at_the_times_of(words: Sequence[Word], said: Sequence[Word], within: float = 0.15) -> bool:
    return [w.number for w in words] == [s.number for s in said] and all(
        abs(w.start - s.start) <= within and abs(w.end - s.end) <= within for w, s in zip(words, said, strict=True)
    )


# leaps


@pytest.mark.parametrize("breath", [False, True])
def test_a_leap_back_without_a_breath_is_the_words_that_were_missed(tables: Tables, breath: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3)
    if breath:
        voice.pause(0.5)
    voice.verse(36, 12, 4)
    words = list(voice.said)
    words[3] = replace(words[3], number=tables.quran.start[(36, 11)])  # it leaps back
    found = after(without_leaps, voice, words)
    if breath:
        assert [word.number for word in found] == [word.number for word in words]
    else:
        assert places(voice, found) == places(voice, voice.said)
        assert at_the_times_of(new(found, LEAPS), [voice.said[3]])


# gaps


def test_a_clause_that_is_said_again_is_found(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).pause(0.5).verse(36, 12, 3, 6).pause(0.5).verse(36, 12, 7)
    found = after(with_words_in_gaps, voice, without(voice, 6, 7, 8, 9))
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, GAPS), voice.said[6:10])


def test_nothing_is_found_where_nothing_is_said(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).pause(0.5).talk("مرحبا بكم").hold(1).pause(0.5).verse(36, 12, 7)
    assert places(voice, after(with_words_in_gaps, voice, voice.said)) == places(voice, voice.said)


def test_words_are_found_in_four_stretches_of_a_recording(tables: Tables) -> None:
    """As in engine1-fork, however long it is. docs/engine.md has it on the list of what to mend."""
    voice = Voice(tables)
    repeated = []
    for ayah in range(12, 18):
        voice.verse(36, ayah, 1, 4).pause(0.5)
        repeated += [len(voice.said), len(voice.said) + 1, len(voice.said) + 2]
        voice.verse(36, ayah, 2, 4).pause(0.5)
    found = after(with_words_in_gaps, voice, without(voice, *repeated))
    clauses = {tables.quran.verse(word.number)[1] for word in new(found, GAPS)}
    assert {12, 13, 14, 15} <= clauses and 17 not in clauses


# read


def test_words_that_only_the_reading_model_hears_go_on_from_those_before(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6).verse(36, 12, 6, 9, clear=0).pause(0.6).verse(36, 12, 10)
    found = after(with_read_words, voice, without(voice, 5, 6, 7, 8))
    assert places(voice, found) == places(voice, voice.said)
    start, end = voice.said[5].start, voice.said[8].end
    assert all(start - 0.1 <= word.start < word.end <= end + 0.6 for word in new(found, READ))


def test_what_is_read_far_from_all_others_must_be_heard_by_the_main_model_too(tables: Tables) -> None:
    for clear, there in ((0.95, True), (0, False)):
        voice = Voice(tables).verse(112, 1).pause(1).verse(36, 20, clear=clear).pause(1).verse(112, 2)
        found = after(with_read_words, voice, [*voice.said[:4], *voice.said[-2:]])
        assert ("36:20:" in places(voice, found)) is there


# units


@pytest.mark.parametrize("at_start", [True, False])
def test_the_word_that_is_missing_at_the_edge_of_a_unit_is_added(tables: Tables, at_start: bool) -> None:
    voice = Voice(tables).verse(36, 11).pause(0.6).verse(36, 12).pause(0.6).verse(36, 13)
    first = tables.quran.length[(36, 11)]
    missing = first if at_start else first + tables.quran.length[(36, 12)] - 1
    words = without(voice, missing)
    beside = words[missing] if at_start else words[missing - 1]
    held = (
        replace(beside, start=voice.said[missing].start) if at_start else replace(beside, end=voice.said[missing].end)
    )
    words[words.index(beside)] = held  # over the sound of the one that is missing
    found = after(with_whole_units, voice, words)
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, UNITS), [voice.said[missing]], 0.2)
    (gave_back,) = [word for word in found if word.number == beside.number]
    assert at_the_times_of([gave_back], [beside], 0.2)


def test_a_reading_that_says_the_same_changes_nothing(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 11).pause(0.6).verse(36, 12)
    assert at_the_times_of(after(with_whole_units, voice, voice.said), voice.said, 0)


# alone


def test_a_long_word_with_a_pause_in_it_is_two(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 3).pause(0.5).verse(36, 20, 3)
    joined = replace(voice.said[2], end=voice.said[3].end)
    found = after(with_joined_words_split, voice, [*voice.said[:2], joined, *voice.said[4:]])
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, UNITS), [voice.said[3]])


def test_a_long_word_is_one_if_it_is_read_once(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 3).pause(0.5).verse(36, 20, 4)
    long = replace(voice.said[2], end=voice.said[3].end)
    words = [*voice.said[:2], long, *voice.said[4:]]
    assert at_the_times_of(after(with_joined_words_split, voice, words), words, 0)


def test_a_word_alone_between_two_breaths_is_found_if_it_is_read(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 3).pause(0.5).verse(36, 20, 4, 4).pause(0.5).verse(36, 20, 5)
    words = without(voice, 3)
    found = after(with_words_alone, voice, words)
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, UNITS), [voice.said[3]])
    assert places(voice, after(with_words_alone, voice, words, reads="مرحبا بكم")) == places(voice, words)


# room


def test_a_word_that_is_half_read_is_added_where_there_is_room_for_it(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 6).pause(0.6)
    words = without(voice, 5)
    whole = [letters(tables.quran.words[word.number]) for word in voice.said]
    half = " ".join([*whole[:-1], whole[-1][: max(2, len(whole[-1]) - 1)]])
    found = after(with_half_read_words, voice, words, reads=half)
    assert [word.number for word in new(found, UNITS)] == [voice.said[5].number]
    unread = " ".join(whole[:-1])
    assert places(voice, after(with_half_read_words, voice, words, reads=unread)) == places(voice, words)


# sung


def test_words_of_a_long_sung_stretch_are_found_by_how_far_they_stand_out(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6).verse(36, 12, 6, 9, clear=0.05).pause(0.6)
    words = without(voice, 5, 6, 7, 8)
    assert not new(after(with_words_in_gaps, voice, words), GAPS), "or another pass finds them"
    found = after(with_sung_words, voice, words)
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, SUNG), voice.said[5:9], 0.3)


def test_a_long_sound_without_letters_gets_no_words(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6).hold(3).pause(0.6).verse(36, 12, 10)
    assert places(voice, after(with_sung_words, voice, voice.said)) == places(voice, voice.said)


# openings


@pytest.mark.parametrize(("reads", "stays"), [("حم", False), ("الحمد", True)])
def test_the_beginning_of_the_first_surah_alone_must_be_read(tables: Tables, reads: str, stays: bool) -> None:
    voice = Voice(tables).verse(1, 1).pause(0.6).verse(1, 2, 1, 1).pause(1).verse(36, 2)
    found = after(without_lone_fatiha, voice, voice.said, reads=reads)
    assert ("1:2:1-1" in places(voice, found)) is stays


def test_the_first_surah_that_goes_on_is_not_doubted(tables: Tables) -> None:
    voice = Voice(tables).verse(1, 1).pause(0.6).verse(1, 2)
    assert places(voice, after(without_lone_fatiha, voice, voice.said, reads="حم")) == places(voice, voice.said)


# edges


def test_what_is_missing_between_two_passages_is_filled_in(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    found = after(with_edges_complete, voice, without(voice, 4, 5))
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, EDGES), voice.said[4:6])


@pytest.mark.parametrize(("reads", "there"), [("", True), ("مرحبا بكم في هذا", False)])
def test_three_words_that_nobody_hears_must_be_read(tables: Tables, reads: str, there: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).words(tables.quran.numbers((36, 12))[4:7], clear=0).verse(36, 12, 8)
    found = after(with_edges_complete, voice, without(voice, 4, 5, 6), reads=reads)
    assert [word.number for word in new(found, EDGES)] == ([w.number for w in voice.said[4:7]] if there else [])


def test_words_beyond_the_edges_of_a_passage_are_found(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    found = after(with_edges_complete, voice, voice.said[2:-2])
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, EDGES), [*voice.said[:2], *voice.said[-2:]], 0.2)


# All of them


def test_a_pass_that_fails_leaves_the_words_as_they_were(
    tables: Tables, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fails(words: list[Word], recording: Recording) -> list[Word]:
        words[0].end = 99
        words.clear()
        raise ValueError("no")

    def adds(words: list[Word], recording: Recording) -> list[Word]:
        return [*words, Word(7, 50, 51)]

    monkeypatch.setattr(order, "PASSES", [fails, adds])
    voice, failures, seen = Voice(tables).verse(36, 12), Failures(), []
    recording = Recording(tables, voice.heard, Answers(voice), voice.said)
    words = [replace(word) for word in voice.said]
    found = corrected(words, recording, failures, lambda step, words: seen.append((step, len(words))))
    assert at_the_times_of(found[:-1], voice.said, 0) and found[-1].number == 7
    assert failures.of == ["fails"] and "ValueError: no" in caplog.text
    assert seen == [("fails", len(voice.said)), ("adds", len(voice.said) + 1)]


@pytest.mark.parametrize("trouble", [MemoryError, OSError])
def test_trouble_of_the_machine_is_no_failure_of_a_pass(
    tables: Tables, monkeypatch: pytest.MonkeyPatch, trouble: type[Exception]
) -> None:
    """Another try may give the right words."""

    def fails(words: list[Word], recording: Recording) -> list[Word]:
        raise trouble

    monkeypatch.setattr(order, "PASSES", [fails])
    voice = Voice(tables).verse(36, 12)
    with pytest.raises(trouble):
        corrected([], Recording(tables, voice.heard, Answers(voice), []), Failures())


def test_a_recitation_with_a_repetition_and_a_sung_clause_is_found_whole(
    tables: Tables, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("projectq_engine.listening.decoding.first.enhanced", lambda sound: sound)  # it takes a minute
    voice = Voice(tables).verse(36, 11).pause(0.6).verse(36, 12, 1, 6).pause(0.5).verse(36, 12, 3, 6).pause(0.5)
    voice.verse(36, 12, 7, 10, clear=0.02).pause(0.5).verse(36, 12, 11).pause(0.6).verse(36, 13)
    asked, failures = Answers(voice, copy=voice), Failures()
    found = recited(voice.sound, voice.numbers, asked, tables, failures)
    assert places(voice, found) == places(voice, voice.said) and not failures.of
