"""The passes that change the times of words, or say that they stand somewhere else in the Quran."""

from dataclasses import replace

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.passes.overlaps import without_overlaps
from projectq_engine.listening.passes.places import at_likely_places
from projectq_engine.listening.passes.stubs import with_own_sound
from projectq_engine.listening.words import READ, RETURNS, SEARCH, Word
from voices import Voice, after, at_the_times_of, places, without


def at(voice: Voice, n: int, start: float, end: float) -> list[Word]:
    """The words of the voice, one of them at another time."""
    return [replace(word, start=start, end=end) if m == n else word for m, word in enumerate(voice.said)]


# stubs


def test_a_stub_gets_the_sound_after_it(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).hold(1).verse(36, 12, 5, 7)
    fourth, fifth = voice.said[3:5]
    found = after(with_own_sound, voice, at(voice, 3, fourth.start, fourth.start + 0.1))
    assert found[3].start == fourth.start and found[3].end == pytest.approx(fifth.start - 0.05)


def test_a_stub_does_not_take_the_sound_before_a_leap(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).hold(0.5).verse(36, 12, 8, 10)
    end = voice.said[4].start - 0.5
    found = after(with_own_sound, voice, at(voice, 3, end - 0.1, end))
    assert found[3].end <= end + 1e-9 and found[3].start < end - 0.2, "its sound is before it"


def test_a_stub_in_a_pause_gets_the_next_sound(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).pause(0.6).verse(36, 12, 4).pause(1)
    fourth = voice.said[3]
    found = after(with_own_sound, voice, at(voice, 3, fourth.start - 0.3, fourth.start - 0.2))
    assert found[3].start == pytest.approx(fourth.start, abs=0.02) and found[3].end > fourth.end - 0.05


def test_stubs_get_back_what_the_word_before_was_held_over(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 8)
    words = [replace(word) for word in voice.said]
    third, fourth, fifth = words[2:5]
    third.end = fifth.end - 0.4
    fourth.start, fourth.end = third.end, third.end + 0.1
    fifth.start = fifth.end - 0.1
    assert at_the_times_of(after(with_own_sound, voice, words), voice.said)


def test_a_stub_takes_the_sound_before_it_at_the_usual_pace(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).pause(0.5).hold(2)
    end = voice.now
    voice.verse(36, 12, 5, 7)
    stub = Word(voice.said[2].number + 1, end - 0.12, end - 0.02)
    found = after(with_own_sound, voice, [*voice.said[:3], stub, *voice.said[3:]])
    letters = len(tables.writing.letters(stub.number))
    assert found[3].end == stub.end and found[3].length == pytest.approx(letters / 6)


@pytest.mark.parametrize(
    ("place", "length", "before_itself", "stays"),
    [
        ((2, 254, 3), 0.1, False, False),  # a stub of another place
        ((2, 254, 3), 0.4, False, True),
        ((36, 12, 8), 0.1, True, False),  # it only announces the word
        ((36, 12, 6), 0.06, True, False),  # and so does a short one
        ((36, 12, 6), 0.12, True, True),
    ],
)
def test_a_stub_that_is_no_word_goes(
    tables: Tables, place: tuple[int, int, int], length: float, before_itself: bool, stays: bool
) -> None:
    number = tables.quran.start[place[:2]] + place[2] - 1
    voice = Voice(tables).verse(36, 12, 1, place[2] - 1 if before_itself else 4).hold(0.5)
    stub = Word(number, voice.now - length - 0.1, voice.now - 0.1)
    voice.verse(36, 12, place[2] if before_itself else 5, 10)
    found = after(with_own_sound, voice, sorted([*voice.said, stub], key=lambda word: word.start))
    assert (len(found) == len(voice.said) + 1) is stays


# overlaps


def test_a_held_word_ends_where_the_next_one_begins(tables: Tables) -> None:
    voice = Voice(tables).verse(112, 1).verse(112, 2)
    found = after(without_overlaps, voice, at(voice, 3, voice.said[3].start, voice.said[3].end + 0.3))
    assert found[3].end == voice.said[4].start


@pytest.mark.parametrize(("gap", "length", "stays"), [(1, 0.3, False), (1, 0.1, True), (4, 0.3, True)])
def test_a_word_between_two_that_follow_each_other_goes(tables: Tables, gap: float, length: float, stays: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4)
    start = voice.now + 0.1
    voice.hold(gap).verse(36, 12, 5, 8)
    island = Word(tables.quran.start[(2, 254)], start, start + length)
    found = after(without_overlaps, voice, sorted([*voice.said, island], key=lambda word: word.start))
    assert (len(found) == len(voice.said) + 1) is stays


def test_of_two_words_over_one_sound_the_one_stays_that_goes_on(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3)
    last = voice.said[-1]
    other = Word(tables.quran.start[(2, 254)] + 3, last.start + 0.05, last.end + 0.05)
    assert at_the_times_of(after(without_overlaps, voice, [*voice.said, other]), voice.said, 0)
    alone = after(without_overlaps, voice, [last, other])
    assert len(alone) == 2, "nothing says which of the two it is"


def test_two_verses_that_stand_in_each_others_way_are_told_apart_by_their_length(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 4, 9)
    first, second = voice.said[2:4]
    start = tables.quran.start[(2, 254)] + 3
    stray = [Word(start, first.end - 0.2, first.end + 0.15), Word(start + 1, second.end - 0.2, second.end + 0.15)]
    found = after(without_overlaps, voice, sorted([*voice.said, *stray], key=lambda word: word.start))
    assert places(voice, found) == places(voice, voice.said)


@pytest.mark.parametrize(("neighbours", "goes"), [(1, False), (2, True)])
def test_the_only_word_of_a_verse_goes_only_if_the_other_one_is_sure(
    tables: Tables, neighbours: int, goes: bool
) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3)
    second = voice.said[1]
    only = Word(tables.quran.start[(36, 1)], second.start + 0.1, second.end - 0.1)
    given = [*voice.said[:2], only, *voice.said[2:]] if neighbours == 2 else [*voice.said[:2], only]
    assert (len(after(without_overlaps, voice, given)) < len(given)) is goes


@pytest.mark.parametrize("again", [False, True])
def test_a_word_that_is_held_over_earlier_ones_stands_after_them(tables: Tables, again: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 8).pause(1)
    held = Word(voice.said[-1].number, voice.said[4].start - 0.03, voice.said[6].end)
    given = [*voice.said[:4], held, *voice.said[4:7], *(voice.said[7:] if again else [])]
    assert at_the_times_of(after(without_overlaps, voice, given), voice.said)


def test_what_two_words_share_is_divided(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5)
    third, fourth = voice.said[2:4]
    given = [replace(word) for word in voice.said]
    given[2] = replace(third, start=fourth.start - 0.1, end=fourth.start + 0.4)
    given[3] = replace(fourth, number=fourth.number + 1)
    found = after(without_overlaps, voice, given[:4])
    assert found[2].end == found[3].start == pytest.approx(fourth.start + 0.2)


# places


def labelled(voice: Voice, first: int, count: int, place: tuple[int, int, int], by: str = SEARCH) -> list[Word]:
    """The words of the voice, some of them with the numbers of another place."""
    words = [replace(word) for word in voice.said]
    number = voice.tables.quran.start[place[:2]] + place[2] - 1
    for n, word in enumerate(words[first : first + count]):
        word.number, word.by = number + n, by
    return words


@pytest.mark.parametrize(("by", "moved"), [(SEARCH, True), (READ, True), (RETURNS, False)])
def test_a_verse_with_a_twin_stands_where_the_recitation_goes_on(tables: Tables, by: str, moved: bool) -> None:
    voice = Voice(tables).verse(109, 2).verse(109, 3).verse(109, 4)
    found = after(at_likely_places, voice, labelled(voice, 4, 5, (109, 5, 1), by))
    assert (places(voice, found) == places(voice, voice.said)) is moved


def test_a_verse_that_is_said_twice_is_not_moved(tables: Tables) -> None:
    voice = Voice(tables).verse(109, 3).pause(1).verse(109, 3)
    assert places(voice, after(at_likely_places, voice, voice.said)) == places(voice, voice.said)


@pytest.mark.parametrize(
    ("said", "by", "moved"),
    [
        ((35, 7, 6), SEARCH, True),
        ((35, 7, 6), READ, False),  # who wrote it down heard no waw
        ((103, 3, 2), SEARCH, False),  # nor does the main model
    ],
)
def test_two_words_that_differ_in_a_weak_letter_move_if_the_sound_allows_it(
    tables: Tables, said: tuple[int, int, int], by: str, moved: bool
) -> None:
    first = tables.quran.start[said[:2]] + said[2] - 1
    voice = Voice(tables).verse(35, 7, 1, 5).words(range(first, first + 2)).verse(35, 7, 8, 12)
    found = after(at_likely_places, voice, labelled(voice, 5, 2, (103, 3, 2), by))
    assert (places(voice, found) == "35:7:1-12") is moved


def test_one_word_is_never_moved(tables: Tables) -> None:
    voice = Voice(tables).verse(101, 2).verse(101, 3)
    words = [word for word in labelled(voice, 1, 1, (101, 1, 1)) if word.number != voice.said[0].number]
    assert [w.number for w in after(at_likely_places, voice, words)] == [w.number for w in words]


def test_almost_a_whole_recitation_of_one_surah_stays_in_it(tables: Tables) -> None:
    long = Voice(tables).verse(24, 4).pause(2).verse(24, 5).pause(2).verse(3, 90)
    assert places(long, after(at_likely_places, long, long.said)) == places(long, long.said)
    short = Voice(tables).verse(24, 5).pause(2).verse(3, 90)
    assert places(short, after(at_likely_places, short, short.said)) == "3:89:1-11 3:90:1-14"
    assert len(without(short)) == len(short.said)
