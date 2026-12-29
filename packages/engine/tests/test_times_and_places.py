"""The passes that change the times of words, or say that they stand somewhere else in the Quran."""

from collections.abc import Iterable
from dataclasses import replace

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.passes.overlaps import without_overlaps
from projectq_engine.listening.passes.places import _Way, at_likely_places
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.stubs import with_own_sound
from projectq_engine.listening.words import READ, RETURNS, SEARCH, Word, in_time
from voices import Answers, Voice, after, at_the_times_of, places, without


def at(voice: Voice, n: int, start: float, end: float) -> list[Word]:
    """The words of the voice, one of them at another time."""
    return [replace(word, start=start, end=end) if m == n else word for m, word in enumerate(voice.said)]


Said = tuple[tuple[int, int, int], float, float]
"""A word of the Quran by its place, and when it is said."""


def as_said(tables: Tables, said: Iterable[Said]) -> list[Word]:
    return [Word(tables.quran.start[place[:2]] + place[2] - 1, start, end) for place, start, end in said]


def here(n: int, start: float, end: float) -> Said:
    return (36, 12, n), start, end


def there(n: int, start: float, end: float) -> Said:
    return (2, 254, n), start, end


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


STUBS: dict[str, tuple[list[Said], bool]] = {
    "of another place": ([here(4, 0, 0.5), there(3, 1, 1.1), here(5, 2, 2.5)], False),
    "of another place, but no stub": ([here(4, 0, 0.5), there(3, 1, 1.4), here(5, 2, 2.5)], True),
    "that goes on": ([here(6, 0, 0.5), here(7, 1, 1.1), here(9, 3, 3.5)], True),
    "that goes on after a long time": ([here(6, 0, 0.5), here(7, 2.1, 2.2), here(9, 5, 5.5)], False),
    "that leads on": ([here(5, 0, 0.5), here(7, 1, 1.1), here(8, 1.5, 2)], True),
    "that leads on after a long time": ([here(5, 0, 0.5), here(7, 1, 1.1), here(8, 2.7, 3.2)], False),
    "right before the word itself": ([here(6, 0, 0.5), here(7, 1, 1.1), here(7, 1.3, 2)], False),
    "a while before the word itself": ([here(6, 0, 0.5), here(7, 1, 1.1), here(7, 1.8, 2.3)], True),
    # Words of two letters
    "a short one before itself": ([here(5, 0, 0.5), here(6, 1, 1.06), here(6, 1.5, 2)], False),
    "a short one before another": ([here(5, 0, 0.5), here(6, 1, 1.06), here(7, 1.5, 2)], True),
    "a short one that is no stub": ([here(5, 0, 0.5), here(6, 1, 1.12), here(6, 1.5, 2)], True),
    "a short one long before itself": ([here(5, 0, 0.5), here(6, 1, 1.06), here(6, 2.7, 3)], True),
    "a short one before one as short": ([here(5, 0, 0.5), here(6, 1, 1.06), here(6, 1.5, 1.6)], True),
}


@pytest.mark.parametrize("name", STUBS)
def test_a_stub_that_is_no_word_goes(tables: Tables, name: str) -> None:
    given, stays = STUBS[name]
    found = after(with_own_sound, Voice(tables).hold(6).pause(1), as_said(tables, given))
    assert [word.number for word in found] == [
        w.number for n, w in enumerate(as_said(tables, given)) if stays or n != 1
    ]


@pytest.mark.parametrize(
    ("held", "following", "after_it"),
    [
        (0.5, 5, True),
        (0.15, 5, False),  # that is not worth it
        (0.5, 8, False),  # he leaps on, and the sound may be that of the words between
        (1.2, 8, True),  # but not so much of it
    ],
)
def test_the_sound_after_a_stub_is_its_own(tables: Tables, held: float, following: int, after_it: bool) -> None:
    voice = Voice(tables).verse(36, 12, 3, 3).pause(0.6)
    start = voice.now
    voice.hold(0.15 + held)
    stub = Word(voice.said[0].number + 1, start, start + 0.15)
    voice.verse(36, 12, following, 10)
    found = after(with_own_sound, voice, [voice.said[0], stub, *voice.said[1:]])
    assert (found[1].end == pytest.approx(voice.said[1].start - 0.05)) is after_it


def test_a_short_word_is_no_stub(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 5, 5).verse(36, 12, 6, 6).hold(1).verse(36, 12, 7, 8)
    given = at(voice, 1, voice.said[1].start, voice.said[1].start + 0.05)
    assert after(with_own_sound, voice, given)[1].length == pytest.approx(0.05)


@pytest.mark.parametrize("pause", [0.6, 1.2])
def test_a_stub_far_from_any_sound_stays(tables: Tables, pause: float) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3)
    start = voice.now
    voice.pause(0.2 + pause).hold(1).verse(36, 12, 5, 7)
    stub = Word(voice.said[2].number + 1, start + 0.1, start + 0.2)
    found = after(with_own_sound, voice, [*voice.said[:3], stub, *voice.said[3:]])
    assert (found[3].length > 0.5) is (pause < 0.8)


def test_the_sound_before_a_stub_that_goes_on_from_nothing_is_not_its_own(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 8, 9).hold(1.5)
    stub = Word(voice.said[0].number - 4, voice.now - 0.12, voice.now - 0.02)
    voice.verse(36, 12, 5, 7)
    found = after(with_own_sound, voice, [*voice.said[:2], stub, *voice.said[2:]])
    assert (found[2].start, found[2].end) == (stub.start, stub.end)


# overlaps

LAST_OF_112_1, FIRST_OF_112_2 = (112, 1, 4), (112, 2, 1)
OVERLAPS: dict[str, tuple[list[Said], list[Said] | None]] = {
    "held over the next one": ([here(1, 0, 2), here(2, 0.3, 0.5)], [here(1, 0, 0.3), here(2, 0.3, 0.5)]),
    "hardly touching it": ([here(1, 0, 0.54), here(2, 0.5, 1)], None),
    "begun almost together": ([here(1, 0, 1), here(2, 0.03, 0.5)], None),
    "the same word twice": ([here(1, 0, 1), here(1, 0.6, 1.5)], None),
    "held over a later one": ([here(3, 0, 1), here(5, 0.6, 1.5)], [here(3, 0, 0.6), here(5, 0.6, 1.5)]),
    "nobody knows which is wrong": ([here(3, 0, 1), here(5, 0.2, 1.5)], [here(3, 0, 0.6), here(5, 0.6, 1.5)]),
    "too little would be left": ([here(3, 0, 1), here(5, 0.2, 0.7)], None),
    "a step back": ([here(5, 0, 1), here(3, 0.2, 1.5)], None),
    "of two verses, and neither goes on": ([here(1, 0, 1), there(3, 0.5, 2)], None),
    "where the next verse begins": (
        [((112, 1, 3), 0, 0.9), (LAST_OF_112_1, 1, 2), (FIRST_OF_112_2, 1.03, 2.5)],
        [((112, 1, 3), 0, 0.9), (LAST_OF_112_1, 1, 1.515), (FIRST_OF_112_2, 1.515, 2.5)],
    ),
    "between two that leave a word out": ([here(1, 0, 0.5), there(3, 0.6, 1), here(3, 1.1, 1.5)], None),
    "between two verses": ([(LAST_OF_112_1, 0, 0.5), there(3, 0.6, 1), (FIRST_OF_112_2, 1.1, 1.5)], None),
    # What is shared by words of two verses, one of which goes on from the word before
    "a little of a long one": ([here(1, 0, 0.5), here(2, 0.5, 1.5), there(3, 1.4, 2.5)], None),
    "most of a short one": (
        [here(1, 0, 0.5), here(2, 0.5, 1.5), there(3, 1.37, 1.58)],
        [here(1, 0, 0.5), here(2, 0.5, 1.5)],
    ),
    "all of a stub": ([here(1, 0, 0.5), here(2, 0.5, 1.5), there(3, 0.7, 0.85)], [here(1, 0, 0.5), here(2, 0.5, 1.5)]),
    "most of a stub": ([here(1, 0, 0.5), here(2, 0.5, 1.5), there(3, 1.42, 1.54)], None),
    "a stub of a stub": ([here(1, 0, 0.5), here(2, 0.5, 1.5), there(3, 0.7, 0.73)], None),
    # A neighbour is the next word, of the same verse, and near
    "a word left out before it": (
        [here(1, 0, 0.5), here(3, 0.6, 1.2), there(3, 0.7, 1.3), there(4, 1.4, 1.8)],
        [here(1, 0, 0.5), there(3, 0.7, 1.3), there(4, 1.4, 1.8)],
    ),
    "the end of a verse before it": (
        [(LAST_OF_112_1, 0, 0.5), (FIRST_OF_112_2, 0.6, 1.2), there(3, 0.7, 1.3), there(4, 1.4, 1.8)],
        [(LAST_OF_112_1, 0, 0.5), there(3, 0.7, 1.3), there(4, 1.4, 1.8)],
    ),
    "a long time before it": (
        [here(2, 0, 0.5), here(3, 2.6, 3.2), there(3, 2.7, 3.3), there(4, 3.4, 3.8)],
        [here(2, 0, 0.5), there(3, 2.7, 3.3), there(4, 3.4, 3.8)],
    ),
    # One verse stands in the way of the other: the longer one stays
    "two verses in turns": (
        [here(1, 0, 0.2), here(2, 0.2, 0.4), here(3, 0.4, 0.6), there(3, 0.7, 0.85), there(4, 1.05, 1.55)]
        + [here(4, 1.06, 1.25)],
        [here(1, 0, 0.2), here(2, 0.2, 0.4), here(3, 0.4, 0.6), there(3, 0.7, 0.85), here(4, 1.06, 1.25)],
    ),
    "two verses in turns, and one of them far away": (
        [here(1, 0, 0.2), here(2, 0.2, 0.4), here(3, 0.4, 0.6), there(3, 2, 2.15), there(4, 2.35, 2.85)]
        + [here(4, 2.36, 2.55)],
        [here(1, 0, 0.2), here(2, 0.2, 0.4), here(3, 0.4, 0.6), there(3, 2, 2.15), there(4, 2.35, 2.85)],
    ),
}


@pytest.mark.parametrize("name", OVERLAPS)
def test_two_words_that_share_a_sound(tables: Tables, name: str) -> None:
    given, left = OVERLAPS[name]
    found = after(without_overlaps, Voice(tables).hold(4).pause(1), as_said(tables, given))
    wanted = as_said(tables, given if left is None else left)
    assert at_the_times_of(found, wanted, 1e-9), found


@pytest.mark.parametrize(("gap", "length", "stays"), [(1, 0.3, False), (1, 0.1, True), (4, 0.3, True)])
def test_a_word_between_two_that_follow_each_other_goes(tables: Tables, gap: float, length: float, stays: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4)
    start = voice.now + 0.1
    voice.hold(gap).verse(36, 12, 5, 8)
    island = Word(tables.quran.start[(2, 254)], start, start + length)
    found = after(without_overlaps, voice, in_time([*voice.said, island]))
    assert (len(found) == len(voice.said) + 1) is stays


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


@pytest.mark.parametrize(
    ("place", "over", "said", "moved"),
    [
        ((36, 12, 8), (36, 12, 4), (36, 12, 8), True),
        ((36, 12, 8), (36, 12, 4), (36, 12, 9), False),  # it is not there
        ((112, 2, 1), (112, 1, 3), (112, 2, 1), False),  # of another verse
        ((36, 12, 4), (36, 12, 8), (36, 12, 4), False),  # held over a later word
    ],
)
def test_only_a_word_over_earlier_ones_of_its_verse_is_looked_for_after_them(
    tables: Tables, place: tuple[int, int, int], over: tuple[int, int, int], said: tuple[int, int, int], moved: bool
) -> None:
    voice = Voice(tables).hold(0.1).verse(*over, over[2]).verse(*said, said[2]).pause(1)
    under = voice.said[0]
    (held,) = as_said(tables, [(place, 0, under.start + 0.5)])
    found = after(without_overlaps, voice, [held, under])
    assert (
        found[-1].number == held.number and found[-1].start == pytest.approx(voice.said[1].start, abs=0.05)
    ) is moved


def test_a_word_that_barely_reaches_an_earlier_one_stays(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 4, 4).verse(36, 12, 8, 8).pause(1)
    held = Word(voice.said[1].number, 0, 0.3)
    found = after(without_overlaps, voice, [held, replace(voice.said[0], start=0.2)])
    assert found[0].number == held.number and found[0].start == 0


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


@pytest.mark.parametrize(
    ("before", "after_it", "apart", "by", "price"),
    [
        ((36, 12, 1), (36, 12, 3), 0.3, SEARCH, 0),  # two words are said each time, and he goes on
        ((36, 12, 1), (36, 12, 3), 0.6, SEARCH, 7),  # after a pause that proves nothing
        ((36, 12, 1), (36, 12, 3), 0.6, READ, 0),
        ((36, 12, 13), (36, 13, 1), 0.6, SEARCH, 0),
        ((36, 12, 1), (36, 12, 4), 0.3, SEARCH, 1.5),
        ((36, 12, 1), (36, 12, 6), 0.3, SEARCH, 4),
        ((36, 12, 1), (36, 12, 9), 0.3, SEARCH, 7),
        ((36, 12, 1), (36, 12, 10), 0.3, SEARCH, 9),
        ((36, 12, 13), (36, 14, 1), 0.3, SEARCH, 5),
        ((36, 12, 1), (36, 14, 1), 0.3, SEARCH, 7),
        ((36, 12, 13), (36, 14, 2), 0.3, SEARCH, 7),
        ((36, 12, 5), (36, 12, 5), 0.3, SEARCH, 9),
        ((112, 4, 4), (113, 1, 1), 0.3, SEARCH, 5),  # the next surah is somewhere else
    ],
)
def test_what_it_costs_to_go_on(
    tables: Tables, before: tuple[int, int, int], after_it: tuple[int, int, int], apart: float, by: str, price: float
) -> None:
    (one,), (other,) = as_said(tables, [(before, 0, 1)]), as_said(tables, [(after_it, 0, 0)])
    runs = [
        [Word(one.number, 0, 1), Word(one.number + 1, 1, 2)],
        [Word(other.number, 2 + apart, 3 + apart, by), Word(other.number + 1, 3 + apart, 4 + apart, by)],
    ]
    voice = Voice(tables).hold(7)
    recording = Recording(tables, voice.heard, Answers(voice), [], seed=1)
    assert _Way(runs, [], recording)._step(1, one.number, other.number) == price
    # Right after a formula every surah may begin, but no other verse.
    begins = tables.quran.places[other.number][1:] == (1, 1)
    assert _Way(runs, [2 + apart / 2], recording)._step(1, one.number, other.number) == (0 if begins else price)


def test_two_words_move_only_to_a_place_beside_the_others(tables: Tables) -> None:
    """Elsewhere they would be the beginning of a verse (112:4), but that is said of too many pairs of words."""
    voice = Voice(tables).verse(36, 12).pause(2).verse(24, 6, 4, 5).pause(2).verse(36, 13)
    assert places(voice, after(at_likely_places, voice, voice.said)) == places(voice, voice.said)


def test_nothing_is_moved_where_nothing_is_said(tables: Tables) -> None:
    assert after(at_likely_places, Voice(tables).pause(1), []) == []
