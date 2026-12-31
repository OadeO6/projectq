"""Each pass by itself, on a made-up voice and words with a mistake that the pass is for. That real recordings give
engine1-fork's words is shown by `python -m tests.parity steps` and `side_by_side.py` (docs/engine.md)."""

from dataclasses import replace

import pytest
from projectq_engine.failure import trouble as no_model
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.passes.alone import with_joined_words_split, with_words_alone
from projectq_engine.listening.passes.edges import with_edges_complete
from projectq_engine.listening.passes.gaps import with_words_in_gaps
from projectq_engine.listening.passes.given_back import with_time_given_back
from projectq_engine.listening.passes.leaps import without_leaps
from projectq_engine.listening.passes.openings import with_openings, without_lone_fatiha
from projectq_engine.listening.passes.order import corrected
from projectq_engine.listening.passes.read import with_read_words
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.room import with_half_read_words
from projectq_engine.listening.passes.runs import Bar, Run, Runs
from projectq_engine.listening.passes.skips import with_words_passed_over
from projectq_engine.listening.passes.sung import with_sung_words
from projectq_engine.listening.passes.units import with_whole_units
from projectq_engine.listening.recited import recited
from projectq_engine.listening.words import (
    EDGES,
    FORMULAS,
    GAPS,
    LEAPS,
    LETTERS,
    READ,
    SEARCH,
    SUNG,
    UNITS,
    Given,
    Word,
)
from projectq_engine.listening.writing import ROW
from voices import Answers, Voice, after, at_the_times_of, new, places, without

from tests.parity.quran import letters

# What several passes ask


@pytest.mark.parametrize(
    ("breath", "apart", "beside"), [(0, 0.5, True), (0.4, 0.5, False), (0, 9, False)], ids=["at once", "breath", "far"]
)
@pytest.mark.parametrize("earlier", [True, False])
def test_a_word_is_said_twice_only_with_a_breath_between(
    tables: Tables, earlier: bool, breath: float, apart: float, beside: bool
) -> None:
    voice, word = Voice(tables), tables.quran.start[(36, 12)]
    if earlier:
        voice.words([word]).hold(apart)
        if breath:
            voice.pause(breath)
    start = voice.now
    voice.hold(1)
    end = voice.now
    if not earlier:
        if breath:
            voice.pause(breath)
        voice.hold(apart).words([word])
    recording = Recording(tables, voice.heard, Answers(voice), [], seed=1)
    assert recording.said_beside([word], voice.said, start, end) is beside
    assert not recording.said_beside([word + 1], voice.said, start, end)


# leaps


@pytest.mark.parametrize(
    ("words", "breath", "held", "to", "mended"),
    [
        (1, 0, 0, (36, 11, 1), True),
        (3, 0, 0, (36, 11, 1), True),
        (1, 0.5, 0, (36, 11, 1), False),  # after a breath he may go back
        (4, 0, 0, (36, 11, 1), False),  # so many words are no slip of the search
        (1, 0, 3.2, (36, 11, 1), False),  # too far from the word before
        (1, 0, 0, (36, 12, 10), False),  # a leap on
    ],
)
def test_a_short_leap_back_without_a_breath_is_the_words_that_were_missed(
    tables: Tables, words: int, breath: float, held: float, to: tuple[int, int, int], mended: bool
) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3)
    if breath:
        voice.pause(breath)
    voice.hold(held).verse(36, 12, 4)
    given = list(voice.said)
    first = tables.quran.start[to[:2]] + to[2] - 1
    given[3 : 3 + words] = [replace(word, number=first + n) for n, word in enumerate(given[3 : 3 + words])]
    found = after(without_leaps, voice, given)
    if mended:
        assert places(voice, found) == places(voice, voice.said)
        assert at_the_times_of(new(found, LEAPS), voice.said[3 : 3 + words])
    else:
        assert [word.number for word in found] == [word.number for word in given]


def test_a_leap_back_that_is_heard_stays(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).verse(36, 11, 1, 1).verse(36, 12, 5)
    assert places(voice, after(without_leaps, voice, voice.said)) == places(voice, voice.said)


# gaps


def test_a_clause_that_is_said_again_is_found(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).pause(0.5).verse(36, 12, 3, 6).pause(0.5).verse(36, 12, 7)
    found = after(with_words_in_gaps, voice, without(voice, 6, 7, 8, 9))
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, GAPS), voice.said[6:10])


def test_nothing_is_found_where_nothing_is_said(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).pause(0.5).talk("مرحبا بكم").hold(1).pause(0.5).verse(36, 12, 7)
    assert places(voice, after(with_words_in_gaps, voice, voice.said)) == places(voice, voice.said)


def test_a_sound_after_a_pause_belongs_to_the_word_that_follows(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).pause(0.5)
    begins = voice.now
    voice.hold(0.6).verse(36, 12, 3, 6).pause(0.5).verse(36, 12, 7)
    (first, *_) = new(after(with_words_in_gaps, voice, without(voice, 6, 7, 8, 9)), GAPS)
    assert first.number == voice.said[6].number and first.start == pytest.approx(begins, abs=0.05)


def test_weak_words_of_a_long_stretch_are_found_between_its_dips(tables: Tables) -> None:
    """In four seconds and more any letters find a place, so there words must be clearer than these."""
    for dip, there in ((0.16, True), (0, False)):
        voice = Voice(tables).verse(36, 12, 1, 6).pause(0.5).hold(3)
        if dip:
            voice.pause(dip)
        voice.verse(36, 12, 3, 6, clear=0.08).pause(0.5).verse(36, 12, 7)
        found = after(with_words_in_gaps, voice, without(voice, 6, 7, 8, 9))
        assert bool(new(found, GAPS)) is there


def test_who_found_a_word_first_is_forgotten_but_not_that_it_is_of_a_formula(tables: Tables) -> None:
    voice = Voice(tables).formula("istiadha").formula("basmala").verse(36, 12)
    given = [replace(word, by=LEAPS) for word in voice.said]
    found = after(with_words_in_gaps, voice, given)
    # The two formulas are one passage when one follows the other at once, and have the name of the first.
    assert [word.by for word in found[:9]] == ["istiadha"] * 9 and {word.by for word in found[9:]} == {SEARCH}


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


def test_words_that_are_read_must_have_the_time_that_they_need(tables: Tables) -> None:
    read = " ".join(letters(tables.quran.words[n]) for n in tables.quran.numbers((36, 12))[5:9])
    for seconds, there in ((1, False), (2.5, True)):
        voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6).hold(seconds).pause(0.6).verse(36, 12, 10)
        found = new(after(with_read_words, voice, voice.said, reads=read), READ)
        assert [word.number for word in found] == ([*tables.quran.numbers((36, 12))[5:9]] if there else [])


def test_what_was_said_just_before_is_not_said_again_without_a_breath(tables: Tables) -> None:
    """The reading model writes the held word before the stretch too."""
    numbers = tables.quran.numbers((36, 12))
    read = " ".join(letters(tables.quran.words[n]) for n in numbers[4:9])
    voice = Voice(tables).verse(36, 12, 1, 5).hold(2)
    held = replace(voice.said[4], end=voice.now)
    voice.verse(36, 12, 6, 9, clear=0).pause(0.6).verse(36, 12, 10)
    given = [held if n == 4 else word for n, word in enumerate(voice.said) if n not in (5, 6, 7, 8)]
    found = after(with_read_words, voice, given, reads=read)
    assert [word.number for word in new(found, READ)] == [*numbers[5:9]]


def test_words_that_begin_right_after_the_one_before_begin_there(tables: Tables) -> None:
    """The first half second after a word is taken for its end, unless the next words are heard in it."""
    voice = Voice(tables).verse(36, 12, 1, 9).pause(0.6).verse(36, 12, 10)
    found = after(with_read_words, voice, without(voice, 5, 6, 7, 8))
    assert at_the_times_of(new(found, READ), voice.said[5:9], 0.15)


def test_of_two_verses_with_the_same_words_the_one_that_goes_on_is_taken(tables: Tables) -> None:
    """109:5 is the same as 109:3, and stands two verses later."""
    voice = Voice(tables).verse(109, 1).pause(0.6).verse(109, 2).pause(0.6).verse(109, 3).pause(0.6).verse(109, 4)
    first = len(voice.said)
    voice.pause(0.6).verse(109, 5, clear=0).pause(0.6).verse(109, 6)
    sung = tables.quran.numbers((109, 5))
    read = " ".join(letters(tables.quran.words[n]) for n in sung)
    found = after(with_read_words, voice, without(voice, *range(first, first + len(sung))), reads=read)
    assert [word.number for word in new(found, READ)] == [*sung]


def test_the_reading_model_is_asked_24_times_in_ten_minutes(tables: Tables) -> None:
    voice = Voice(tables)
    for _ in range(26):
        voice.verse(36, 12, 1, 1).pause(0.5).hold(1).pause(0.5)
    asked = Answers(voice, reads="x")
    with_read_words([replace(word) for word in voice.said], Recording(tables, voice.heard, asked, voice.said, seed=1))
    assert asked.times["reading"] == 24


def test_the_name_of_god_that_is_read_in_noise_is_no_verse(tables: Tables) -> None:
    """The reading model writes the basmala wherever a recitation could begin. Here somebody says other words of it."""
    voice = Voice(tables).verse(36, 12).pause(10).verse(1, 1, 2).pause(1)
    basmala = " ".join(letters(tables.quran.words[n]) for n in tables.quran.numbers((1, 1)))
    found = after(with_read_words, voice, voice.said[:14], reads=basmala)
    assert places(voice, found) == places(voice, voice.said[:14])


def test_the_place_is_taken_where_more_of_what_is_heard_stands(tables: Tables) -> None:
    """The reading model writes three words that stand in both, and one more from the wrong verse."""
    voice = Voice(tables).verse(36, 12).pause(10).verse(26, 7, 7).pause(1)
    wrong = tables.quran.numbers((2, 266))[5:17]
    found = after(
        with_read_words, voice, voice.said[:14], reads=" ".join(letters(tables.quran.words[n]) for n in wrong)
    )
    assert places(voice, found) == places(voice, voice.said)


def test_the_word_before_what_is_read_is_there_if_its_letters_are(tables: Tables) -> None:
    """The reading model garbles the first word of what it reads. Its letters show that there is one, and the main model
    must find it in the sound."""
    numbers = tables.quran.numbers((36, 12))
    garbled = "ظ" * len(tables.writing.letters(numbers[5]))
    read = " ".join([garbled, *(letters(tables.quran.words[n]) for n in numbers[6:9])])
    voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6).verse(36, 12, 6, 9).pause(0.6).verse(36, 12, 10)
    found = after(with_read_words, voice, without(voice, 5, 6, 7, 8), reads=read)
    assert at_the_times_of(new(found, READ), voice.said[5:9], 0.3)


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
    (given,), (added,) = gave_back.gave, new(found, UNITS)
    assert added.took is given and given.before == (held.start, held.end)
    assert given.after == (gave_back.start, gave_back.end)


def test_in_noise_a_word_that_is_read_stands_beside_the_others(tables: Tables) -> None:
    """Its letters are too weak to say where it is. It gets the room, or some of the time of the word beside it. But if
    a short sound stands alone next to it, the word is there."""
    for alone in (0, 0.8, 0.9, 1.0, 1.2, 1.4):
        voice = Voice(tables).verse(36, 11).pause(0.6)
        if alone:
            voice.hold(alone).pause(0.6)
        voice.words(tables.quran.numbers((36, 12))[:1], clear=0).verse(36, 12, 2)
        missing = tables.quran.length[(36, 11)]
        whole = " ".join(letters(tables.quran.words[n]) for n in tables.quran.numbers((36, 12)))
        found = after(with_whole_units, voice, without(voice, missing), reads=whole)
        assert [word.number for word in new(found, UNITS)] == ([] if alone else [voice.said[missing].number])


def test_a_word_that_was_read_of_a_longer_stretch_goes_if_the_unit_does_not_have_it(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).hold(0.6).pause(0.6).verse(36, 13)
    end = voice.said[5].end
    given = [*voice.said, Word(voice.said[5].number + 1, end + 0.1, end + 0.5, READ)]
    assert places(voice, after(with_whole_units, voice, given)) == places(voice, voice.said)


@pytest.mark.parametrize("whole", [True, False])
def test_in_a_text_with_much_else_the_new_word_must_be_read_well(tables: Tables, whole: bool) -> None:
    voice = Voice(tables).verse(36, 11).pause(0.6).verse(36, 12, 4, 8).pause(0.6)
    *others, last = (letters(tables.quran.words[word.number]) for word in voice.said[-5:])
    read = " ".join(["خشضظ" * 9, *others, last if whole else last[:4] + "ظظظظ"])
    found = new(after(with_whole_units, voice, without(voice, -1), reads=read), UNITS)
    assert [word.number for word in found] == ([voice.said[-1].number] if whole else [])


def test_a_word_that_the_recording_cuts_in_half_is_known_by_the_reading_alone(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).hold(0.2)
    read = " ".join(letters(tables.quran.words[n]) for n in tables.quran.numbers((36, 12))[:7])
    found = new(after(with_whole_units, voice, voice.said, reads=read), UNITS)
    assert [word.number for word in found] == [voice.said[5].number + 1]
    later = Voice(tables).verse(36, 12, 1, 6).hold(0.2).pause(2)
    assert new(after(with_whole_units, later, later.said, reads=read), UNITS) == []


def test_a_word_that_stands_right_before_the_breath_is_not_added_after_it(
    tables: Tables, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is read of a unit may have the word before it, though there is room for a word where it begins."""
    voice = Voice(tables).verse(36, 12, 1, 6).pause(0.3)
    voice.loud[-20:] = [False] * 20  # 0.4 s: he is silent from the end of the word on
    begins = voice.now
    voice.hold(0.8).verse(36, 12, 7)
    read = " ".join(letters(tables.quran.words[word.number]) for word in voice.said[5:])
    asked = Answers(voice)
    monkeypatch.setattr(asked, "_text", lambda start, end: read if start > begins - 0.5 else "")
    words = [replace(word) for word in voice.said]
    found = with_whole_units(words, Recording(tables, voice.heard, asked, voice.said, seed=1))
    assert places(voice, found) == places(voice, voice.said) and sum(asked.times.values()) >= 2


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


def test_the_second_half_of_a_long_word_gets_the_time_back_that_the_word_gave(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 3).pause(0.5).verse(36, 20, 3)
    start, end = voice.said[2].start, voice.said[3].end
    joined = replace(voice.said[2], end=end - 0.1, gave=(Given((start, end), (start, end - 0.1), at_start=False),))
    halves = after(with_joined_words_split, voice, [*voice.said[:2], joined, *voice.said[4:]])
    assert places(voice, halves) == places(voice, voice.said) and halves[3].end == end - 0.1
    given_back = after(with_time_given_back, voice, halves)
    assert given_back[3].end == end and given_back[2].end == halves[2].end


def test_a_long_word_is_one_if_it_is_read_once(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 3).pause(0.5).verse(36, 20, 4)
    long = replace(voice.said[2], end=voice.said[3].end)
    words = [*voice.said[:2], long, *voice.said[4:]]
    assert at_the_times_of(after(with_joined_words_split, voice, words), words, 0)


def test_a_word_that_was_only_read_is_not_split(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 3).pause(0.5).verse(36, 20, 3)
    joined = replace(voice.said[2], end=voice.said[3].end, by=READ)
    words = [*voice.said[:2], joined, *voice.said[4:]]
    assert at_the_times_of(after(with_joined_words_split, voice, words), words, 0)


def test_a_word_alone_between_two_breaths_is_found_if_it_is_read(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 3).pause(0.5).verse(36, 20, 4, 4).pause(0.5).verse(36, 20, 5)
    words = without(voice, 3)
    found = after(with_words_alone, voice, words)
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, UNITS), [voice.said[3]])
    assert places(voice, after(with_words_alone, voice, words, reads="مرحبا بكم")) == places(voice, words)


def test_a_word_alone_after_a_breath_goes_on_from_the_one_before(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 3).pause(0.5).verse(36, 20, 4, 4)
    found = after(with_words_alone, voice, without(voice, 3))
    assert at_the_times_of(new(found, UNITS), [voice.said[3]])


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


def test_a_word_is_not_added_to_a_breath_that_has_it(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 3, 5).verse(36, 20, 3, 5).pause(0.6)
    words = voice.said[:-1]
    whole = [letters(tables.quran.words[word.number]) for word in voice.said]
    half = " ".join([*whole[:-1], whole[-1][:-1]])
    assert places(voice, after(with_half_read_words, voice, words, reads=half)) == places(voice, words)


def test_a_word_that_is_half_read_must_be_heard_too(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20, 1, 5).hold(0.7).pause(0.6)
    whole = [letters(tables.quran.words[word.number]) for word in voice.said]
    half = " ".join([*whole, letters(tables.quran.words[voice.said[-1].number + 1])[:3]])
    assert places(voice, after(with_half_read_words, voice, voice.said, reads=half)) == places(voice, voice.said)


# sung


def test_words_of_a_long_sung_stretch_are_found_by_how_far_they_stand_out(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6).verse(36, 12, 6, 9, clear=0.05).pause(0.6)
    words = without(voice, 5, 6, 7, 8)
    assert not new(after(with_words_in_gaps, voice, words), GAPS), "or another pass finds them"
    found = after(with_sung_words, voice, words)
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, SUNG), voice.said[5:9], 0.3)


@pytest.mark.parametrize("breath", [True, False])
def test_what_is_sung_right_before_the_same_words_is_not_said_twice(tables: Tables, breath: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6).verse(36, 12, 6, 9, clear=0.05)
    if breath:
        voice.pause(0.6)
    voice.verse(36, 12, 6, 9)
    assert bool(new(after(with_sung_words, voice, without(voice, 5, 6, 7, 8)), SUNG)) is breath


@pytest.mark.parametrize(("apart", "there"), [(0.6, True), (4, False)])
def test_what_only_the_second_model_hears_must_be_near_the_others(tables: Tables, apart: float, there: bool) -> None:
    def recitation(clear: float) -> Voice:
        return Voice(tables).verse(36, 12, 1, 5).pause(apart).verse(36, 12, 6, 9, clear=clear).pause(0.6)

    voice = recitation(0)
    found = after(with_sung_words, voice, without(voice, 5, 6, 7, 8), second=recitation(0.9))
    assert bool(new(found, SUNG)) is there


@pytest.mark.parametrize("fast", [True, False])
def test_what_only_the_second_model_hears_is_never_too_fast(tables: Tables, fast: bool) -> None:
    def recitation(clear: float) -> Voice:
        voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6)
        return voice.words(tables.quran.numbers((36, 12))[5:9], clear, fast).hold(1).pause(0.6)

    voice = recitation(0)
    found = after(with_sung_words, voice, without(voice, 5, 6, 7, 8), second=recitation(0.9))
    assert bool(new(found, SUNG)) is not fast


def test_words_in_a_part_of_a_long_sound_are_found_there(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6).verse(36, 12, 6, 9, clear=0.05).hold(4).pause(0.6)
    found = new(after(with_sung_words, voice, without(voice, 5, 6, 7, 8)), SUNG)
    assert at_the_times_of(found, voice.said[5:9], 0.3)


def test_a_long_sound_without_letters_gets_no_words(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).pause(0.6).hold(3).pause(0.6).verse(36, 12, 10)
    assert places(voice, after(with_sung_words, voice, voice.said)) == places(voice, voice.said)


# openings


@pytest.mark.parametrize(("reads", "stays"), [("حم", False), ("الحمد", True)])
def test_the_beginning_of_the_first_surah_alone_must_be_read(tables: Tables, reads: str, stays: bool) -> None:
    voice = Voice(tables).verse(1, 1).pause(0.6).verse(1, 2, 1, 1).pause(1).verse(36, 2)
    found = after(without_lone_fatiha, voice, voice.said, reads=reads)
    assert ("1:2:1-1" in places(voice, found)) is stays


def test_only_the_word_that_the_search_put_after_a_basmala_is_doubted(tables: Tables) -> None:
    voice = Voice(tables).verse(1, 1).pause(0.6).verse(1, 2, 1, 1).pause(1).verse(36, 2)
    read = [replace(word, by=READ) for word in voice.said]
    assert places(voice, after(without_lone_fatiha, voice, read, reads="حم")) == places(voice, voice.said)
    alone = Voice(tables).verse(1, 2, 1, 1).pause(1).verse(36, 2)
    assert places(alone, after(without_lone_fatiha, alone, alone.said, reads="حم")) == places(alone, alone.said)


def test_the_first_surah_that_goes_on_is_not_doubted(tables: Tables) -> None:
    voice = Voice(tables).verse(1, 1).pause(0.6).verse(1, 2)
    assert places(voice, after(without_lone_fatiha, voice, voice.said, reads="حم")) == places(voice, voice.said)


QUIETLY = 0.4


def before(recitation: Voice, beyond: int, reads: str = "") -> list[Word]:
    """What is found before the words of a recitation. beyond: how many words of the voice are not there yet."""
    known = recitation.said[beyond:]
    return [w for w in after(with_openings, recitation, known, reads=reads) if w.by in (LETTERS, FORMULAS)]


def test_both_formulas_before_a_recitation_are_found(tables: Tables) -> None:
    """They are not clear enough to be written, or the search would have found them."""
    voice = Voice(tables).formula("istiadha", QUIETLY).pause(0.6).formula("basmala", QUIETLY).pause(0.6)
    voice.verse(112, 1).verse(112, 2)
    assert at_the_times_of(before(voice, 9), voice.said[:9])
    one = Voice(tables).formula("basmala", QUIETLY).pause(0.6).verse(112, 1).verse(112, 2)
    assert at_the_times_of(before(one, 4), one.said[:4])


def test_the_first_surah_begins_with_the_basmala_itself(tables: Tables) -> None:
    voice = Voice(tables).formula("basmala", QUIETLY).pause(0.6).verse(1, 1).verse(1, 2)
    assert before(voice, 4) == []


def test_the_basmala_between_two_surahs_is_found_though_they_follow_closely(tables: Tables) -> None:
    voice = Voice(tables).verse(111, 4).verse(111, 5).pause(0.4).formula("basmala", QUIETLY).pause(0.4)
    first = len(voice.said)
    voice.verse(112, 1).verse(112, 2)
    basmala = voice.said[first - 4 : first]
    given = [word for word in voice.said if word not in basmala]
    found = new(after(with_openings, voice, given), FORMULAS)
    assert at_the_times_of(found, basmala)
    # In one surah nobody looks for it: so close to the word before, it is another word that was lost.
    again = Voice(tables).verse(112, 1).verse(112, 2).pause(0.4).formula("basmala", QUIETLY).pause(0.4)
    again.verse(112, 3)
    given = [word for word in again.said if not tables.quran.is_formula(word.number)]
    assert not new(after(with_openings, again, given), FORMULAS)


def test_words_in_one_breath_with_a_formula_after_them_go(tables: Tables) -> None:
    """A fault of engine1-fork's, kept while its code is moved."""
    for pause in (0.4, 0):
        voice = Voice(tables).verse(111, 4).pause(0.4).verse(111, 5)
        if pause:
            voice.pause(pause)
        fifth = voice.said[-tables.quran.length[(111, 5)] :]
        voice.formula("basmala", QUIETLY).pause(0.4).verse(112, 1).verse(112, 2)
        given = [word for word in voice.said if not tables.quran.is_formula(word.number)]
        found = after(with_openings, voice, given)
        assert len(new(found, FORMULAS)) == 4
        stay = [any(word.number == other.number for other in found) for word in fifth]
        assert all(stay) if pause else not any(stay)


def test_words_that_were_misheard_in_a_formula_go(tables: Tables) -> None:
    voice = Voice(tables).formula("basmala", QUIETLY).pause(0.6).verse(112, 1).verse(112, 2)
    misheard = [Word(tables.quran.start[(1, 3)] + n, voice.said[2 + n].start, voice.said[2 + n].end) for n in range(2)]
    found = after(with_openings, voice, [*misheard, *voice.said[4:]])
    assert [word.number for word in found] == [word.number for word in voice.said]


def test_a_formula_in_noise_is_known_by_what_is_read(tables: Tables) -> None:
    basmala = " ".join(letters(tables.quran.words[n]) for n in tables.quran.formulas["basmala"])
    voice = Voice(tables).formula("basmala", clear=0).pause(0.6).verse(112, 1).verse(112, 2)
    found = before(voice, 4, reads=basmala)
    assert [word.number for word in found] == [*tables.quran.formulas["basmala"]]
    assert found[0].start < 0.3 and found[-1].end == pytest.approx(voice.said[3].end, abs=0.4)
    assert before(voice, 4, reads="مرحبا بكم في هذا") == []


def test_half_an_istiadha_is_enough_right_before_a_basmala(tables: Tables) -> None:
    whole = [letters(tables.quran.words[n]) for n in tables.quran.formulas["istiadha"]]
    half = " ".join([*whole[:2], whole[3]])
    for basmala_after, there in ((0.6, True), (5, False)):
        voice = Voice(tables).formula("istiadha", clear=0.003).pause(basmala_after).formula("basmala").pause(0.6)
        voice.verse(112, 1).verse(112, 2)
        found = after(with_openings, voice, voice.said[5:], reads=half)
        assert ([word.number for word in new(found, FORMULAS)] == [*tables.quran.formulas["istiadha"]]) is there


YA_SIN = "ياسين"


def test_the_letters_that_open_a_surah_are_found_by_their_names(tables: Tables) -> None:
    voice = Voice(tables).talk(YA_SIN).pause(0.6).verse(36, 2).verse(36, 3)
    (word,) = before(voice, 0)
    assert word.number == tables.quran.start[(36, 1)] and word.by == LETTERS
    assert word.start == pytest.approx(0.05, abs=0.06) and word.end == pytest.approx(0.5, abs=0.15)
    other = Voice(tables).talk(YA_SIN).pause(0.6).verse(36, 3).verse(36, 4)
    assert before(other, 0) == [], "another verse stands before this one"


@pytest.mark.parametrize(
    ("held", "away", "there"),
    [(3, 0.6, True), (7, 0.6, False), (3, 2.2, False)],
)
def test_letters_that_nobody_hears_are_there_if_nothing_else_can_be(
    tables: Tables, held: float, away: float, there: bool
) -> None:
    voice = Voice(tables).hold(held).pause(away).verse(36, 2).verse(36, 3)
    assert [word.number for word in before(voice, 0, reads="x")] == ([tables.quran.start[(36, 1)]] if there else [])


def test_letters_with_a_pause_between_them_are_one_word(tables: Tables) -> None:
    voice = Voice(tables).talk("ياس").hold(0.6).pause(0.5).hold(0.6).talk("ين").pause(2).verse(36, 2).verse(36, 3)
    (word,) = before(voice, 0, reads="x")
    assert word.start < 0.3 and word.end > 2.2


def test_letters_in_noise_are_known_by_what_is_read(tables: Tables) -> None:
    voice = Voice(tables).hold(7).pause(0.6).verse(36, 2).verse(36, 3)
    (word,) = before(voice, 0, reads=YA_SIN)
    assert (word.start, word.end) == pytest.approx((0.05, 6.95), abs=0.1)


# edges


def test_what_is_missing_between_two_passages_is_filled_in(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    found = after(with_edges_complete, voice, without(voice, 4, 5))
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, EDGES), voice.said[4:6])


@pytest.mark.parametrize("why", ["read", "no sound"])
def test_nothing_is_filled_in_beside_what_was_read_or_without_a_sound(tables: Tables, why: str) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5)
    if why == "no sound":
        voice.pause(1).verse(36, 12, 8)
        given = voice.said
    else:
        voice.words(tables.quran.numbers((36, 12))[5:7], clear=0).verse(36, 12, 8)
        given = [replace(word, by=READ) if n == 4 else word for n, word in enumerate(voice.said) if n not in (5, 6)]
    assert not new(after(with_edges_complete, voice, given), EDGES)


@pytest.mark.parametrize(("reads", "there"), [("", True), ("مرحبا بكم في هذا", False)])
def test_three_words_that_nobody_hears_must_be_read(tables: Tables, reads: str, there: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).words(tables.quran.numbers((36, 12))[4:7], clear=0).verse(36, 12, 8)
    found = after(with_edges_complete, voice, without(voice, 4, 5, 6), reads=reads)
    assert [word.number for word in new(found, EDGES)] == ([w.number for w in voice.said[4:7]] if there else [])


def test_nothing_is_looked_for_beyond_a_breath_or_beside_a_word_that_was_only_read(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 10).pause(0.5).verse(36, 12, 11)
    assert not new(after(with_edges_complete, voice, voice.said[:10]), EDGES)
    given = [replace(voice.said[2], by=UNITS), *voice.said[3:]]
    assert not new(after(with_edges_complete, voice, given), EDGES)


def test_less_is_asked_of_words_that_the_next_passage_says_too(tables: Tables, monkeypatch: pytest.MonkeyPatch) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).hold(2).pause(0.5).verse(36, 12, 1, 9)
    asked = {}

    def best(self: Runs, numbers: Numbers, start: float, end: float, runs: list[Run], bar: Bar) -> None:
        asked[runs[0][0]] = bar.stands_out

    monkeypatch.setattr(Runs, "best", best)
    after(with_edges_complete, voice, voice.said)
    first = voice.said[5].number + 1
    assert [asked[range(first, first + count)] for count in (1, 2, 3, 4)] == [1.8, 1.8, 1.8, 2.5]


def test_words_beyond_the_edges_of_a_passage_are_found(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    found = after(with_edges_complete, voice, voice.said[2:-2])
    assert places(voice, found) == places(voice, voice.said)
    assert at_the_times_of(new(found, EDGES), [*voice.said[:2], *voice.said[-2:]], 0.2)


# skips


@pytest.mark.parametrize(
    ("missing", "gap", "room", "there"),
    [
        (2, None, 1, True),
        (3, None, 1, True),
        (4, None, 1, False),  # too many
        (2, 0.4, 1, False),  # a breath, so he may have left them out
        (2, None, 0.04, False),  # no time for them
    ],
)
def test_words_that_are_passed_over_in_one_flow_were_said(
    tables: Tables, missing: int, gap: float | None, room: float, there: bool
) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3)
    if gap:
        voice.pause(gap)
    voice.hold(room).verse(36, 12, 4 + missing)
    found = new(after(with_words_passed_over, voice, voice.said), UNITS)
    assert [word.number for word in found] == ([voice.said[2].number + n + 1 for n in range(missing)] if there else [])
    assert all(voice.said[2].end <= w.start < w.end <= voice.said[3].start for w in found)


@pytest.mark.parametrize(("row", "there"), [(519, True), (110, False)])
def test_at_the_least_time_the_last_digit_decides_as_in_engine1_fork(tables: Tables, row: int, there: bool) -> None:
    """Three words of 4, 5 and 2 letters in 0.66 s: the last one has 0.12 s. When its end is reckoned first, and its
    beginning taken from that, both cases turn round."""
    words = tables.quran.numbers((36, 31))
    known = [Word(words[6], (row - 25) * ROW, row * ROW), Word(words[10], (row + 33) * ROW, (row + 58) * ROW)]
    found = after(with_words_passed_over, Voice(tables).hold(12), known)
    assert [word.number for word in new(found, UNITS)] == (list(words[7:10]) if there else [])


def test_a_word_that_was_made_to_reach_the_next_one_shares_its_time(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 8)
    given = [replace(word, by=READ, end=voice.said[5].start) if n == 2 else word for n, word in enumerate(voice.said)]
    found = after(with_words_passed_over, voice, [word for n, word in enumerate(given) if n not in (3, 4)])
    assert [word.number for word in found] == [word.number for word in voice.said]
    assert found[2].end < found[3].start < found[3].end < found[4].start < found[4].end < found[5].start


def test_words_that_the_main_model_contradicts_are_not_filled_in(tables: Tables) -> None:
    voice = Voice(tables).verse(105, 5, 1, 1).talk("ولما لنا ما لا").verse(105, 5, 3)
    clear = Voice(tables).verse(105, 5)
    assert new(after(with_words_passed_over, clear, without(clear, 1)), UNITS)
    assert not new(after(with_words_passed_over, voice, voice.said), UNITS)


# All of them


def test_a_pass_that_fails_leaves_the_words_as_they_were(tables: Tables, caplog: pytest.LogCaptureFixture) -> None:
    def fails(words: list[Word], recording: Recording) -> list[Word]:
        recording.remove("said twice", words[:2], words[:1])
        recording.inferred.append((8, 1, 2))
        recording.left_out += [(9, 1, 2)]
        words[0].end = 99
        words.clear()
        raise ValueError("no")

    def adds(words: list[Word], recording: Recording) -> list[Word]:
        return [*words, Word(7, 50, 51)]

    voice, failures, seen = Voice(tables).verse(36, 12), Failures(), []
    recording = Recording(tables, voice.heard, Answers(voice), voice.said, seed=1)
    recording.inferred.append((7, 1, 2))  # by a pass before it
    words = [replace(word) for word in voice.said]
    found = corrected([fails, adds], words, recording, failures, lambda step, words: seen.append((step, len(words))))
    assert at_the_times_of(found[:-1], voice.said, 0) and found[-1].number == 7
    assert failures.of == ["fails"] and "ValueError: no" in caplog.text
    assert seen == [("fails", len(voice.said)), ("adds", len(voice.said) + 1)]
    assert (recording.removed, recording.inferred, recording.left_out) == ([], [(7, 1, 2)], [])


@pytest.mark.parametrize("trouble", [MemoryError(), OSError(), no_model("no memory")], ids=repr)
def test_trouble_of_the_machine_is_no_failure_of_a_pass(tables: Tables, trouble: Exception) -> None:
    """Another try may give the right words."""

    def fails(words: list[Word], recording: Recording) -> list[Word]:
        raise trouble

    voice = Voice(tables).verse(36, 12)
    with pytest.raises(type(trouble)):
        corrected([fails], [], Recording(tables, voice.heard, Answers(voice), [], seed=1), Failures())


def test_a_recitation_with_a_repetition_and_a_sung_clause_is_found_whole(
    tables: Tables, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("projectq_engine.listening.decoding.first.enhanced", lambda sound: sound)  # it takes a minute
    voice = Voice(tables).verse(36, 11).pause(0.6).verse(36, 12, 1, 6).pause(0.5).verse(36, 12, 3, 6)
    voice.verse(36, 12, 7, 10, clear=0.02).pause(0.5).verse(36, 12, 11).pause(0.6).verse(36, 13)
    asked, failures = Answers(voice, copy=voice, likely=lambda *_: -30), Failures()
    found, _ = recited(voice.sound, voice.numbers, asked, tables, failures)
    assert places(voice, [w for passage in found for w in passage.words]) == places(voice, voice.said)
    assert not failures.of
